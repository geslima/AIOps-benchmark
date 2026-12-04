import asyncio
import json
import os
import re
import tempfile
import time
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from pydantic_ai import Agent, ModelRetry, capture_run_messages
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import ModelMessagesTypeAdapter, UserPromptPart
from pydantic_ai.toolsets import WrapperToolset
from pydantic_ai.usage import UsageLimits
from pydantic_graph import End

from .battery import Battery, Planned
from .check import list_mcp_tools, unsafe_mcp_tools
from .config import PROVIDER_KEYS, RESULTS_DIR, ConfigError, ModelEntry, env
from .providers import build_model, close_http_client, observability_toolset
from .usage import (
    configured_reasoning,
    cost,
    is_query_syntax_error,
    running_cost,
    tally,
    token_cost,
)

RETRYABLE = {"infra-error"}
MAX_ATTEMPTS = 3
MODEL_CALL_TIMEOUT_SECONDS = 600
MCP_TOOL_TIMEOUT_SECONDS = 120
TIME_UP_REMAINING_SECONDS = 600
TOKEN_CEILING_RATIO = 0.9
WARN_REQUESTS_LEFT = 5
WARN_TOOL_CALLS_LEFT = 10

TIME_UP_PROMPT = (
    "You have reached the tool and step budget for this investigation. No more tools are available. "
    "Do not output tool calls or queries. Write your final answer to the user now, based strictly on "
    "the evidence you have already gathered. If you could not confirm the root cause, state clearly "
    "what you found and what remains unknown."
)

DISCARDED_TOOL_MESSAGE = "Not executed: tool call budget for this investigation has been reached."
INTERRUPTED_REASON = "harness host interrupted before the run finished"

DIAGNOSIS_HEADINGS = ("what happened", "root cause", "evidence", "what to do")

DIAGNOSIS_HEADING_RE = re.compile(
    r"^[ \t]*(?:(?:#{1,6}|[-*+•]|\d+[.)]|\*\*|__|\*|_)[ \t]*)*"
    r"(" + "|".join(re.escape(heading) for heading in DIAGNOSIS_HEADINGS) + r")"
    r"(?![A-Za-z0-9])(?:\*\*|__|\*|_)?[ \t]*:?",
    re.IGNORECASE | re.MULTILINE,
)

MESSAGE_EXCERPT_CHARS = 300

DSML_RE = re.compile(r"[<＜]\s*/?\s*[｜|]{1,2}\s*DSML\s*[｜|]{1,2}", re.IGNORECASE)

CONTEXT_RE = re.compile(
    r"context[_ ]?(?:length|window)|maximum context|prompt is too long|input is too long"
    r"|exceed\w*\s+(?:the\s+)?(?:model'?s?\s+)?(?:maximum\s+)?context",
    re.IGNORECASE,
)

REFUSAL_RE = re.compile(
    r"content[_ ]filter|content[_ ]policy|prohibited[_ ]content"
    r"|safety[_ ](?:block|filter)|blocked (?:by|due to) safety"
    r"|finish[_ ]reason\s*[:=]\s*[\"']?(?:content[_ ]filter|refusal|safety)[\"']?"
    r"|[\"']refusal[\"']\s*:\s*[\"'][^\"']+[\"']"
    r"|\brefusal\s*=\s*[\"'][^\"']+[\"']",
    re.IGNORECASE,
)

EMPTY_RESPONSE_RE = re.compile(r"empty (?:model )?response|empty output|no content in (?:the )?response", re.IGNORECASE)

NETWORK_TEXT_RE = re.compile(
    r"connection refused|peer refused stream|all connection attempts failed",
    re.IGNORECASE,
)

INFRA_STATUS_CODES = frozenset({401, 402, 403, 404, 408, 429})

INFRA_ERROR_NAMES = frozenset({
    "APIConnectionError",
    "APITimeoutError",
    "AuthenticationError",
    "CloseError",
    "ConnectError",
    "ConnectTimeout",
    "ConnectionError",
    "InternalServerError",
    "LocalProtocolError",
    "NetworkError",
    "NotFoundError",
    "PermissionDeniedError",
    "PoolTimeout",
    "ProtocolError",
    "ProxyError",
    "RateLimitError",
    "ReadError",
    "ReadTimeout",
    "RemoteProtocolError",
    "ServerDisconnectedError",
    "TimeoutError",
    "TimeoutException",
    "TransportError",
    "WriteError",
    "WriteTimeout",
})


class ModelCallTimeoutError(Exception):
    pass


class MCPToolTimeoutError(Exception):
    pass


@dataclass
class RunState:
    started_monotonic: float = field(default_factory=time.monotonic)
    budget_reason: str | None = None
    budget_warning: dict | None = None
    time_up_sent: bool = False
    discarded_tool_calls: int = 0
    model_seconds: float = 0.0
    tool_seconds: float = 0.0
    tool_records: list[dict] = field(default_factory=list)
    turn_handled_tools: list[str] = field(default_factory=list)


def warning_text(requests_left: int, tool_calls_left: int) -> str:
    return (
        f"Note from the harness: you have {requests_left} requests and {tool_calls_left} tool calls left in your budget. "
        "Plan to finish your investigation and write your answer soon."
    )


def append_warning(result, note: str):
    if hasattr(result, "return_value"):
        result.return_value = append_warning(result.return_value, note)
        return result
    if isinstance(result, str):
        return f"{result}\n\n{note}"
    if isinstance(result, list):
        return [*result, note]
    if isinstance(result, dict):
        return {**result, "harness_note": note}
    return f"{result}\n\n{note}"


class BudgetToolset(WrapperToolset):
    def __init__(self, wrapped, limits, state: RunState, tool_timeout: float = MCP_TOOL_TIMEOUT_SECONDS):
        super().__init__(wrapped)
        self._limits = limits
        self._state = state
        self._tool_timeout = tool_timeout
        self._lock = asyncio.Lock()

    async def call_tool(self, name: str, tool_args: dict, ctx, tool):
        async with self._lock:
            self._state.turn_handled_tools.append(name)
            if len(self._state.tool_records) >= self._limits.tool_calls:
                self._state.discarded_tool_calls += 1
                self._state.budget_reason = self._state.budget_reason or "tool_calls"
                return DISCARDED_TOOL_MESSAGE
            slot = len(self._state.tool_records) + 1
            record = {
                "call": slot,
                "request": ctx.usage.requests,
                "tool": name,
                "seconds": 0.0,
                "syntax_error": False,
                "invalid_args": False,
                "timed_out": False,
            }
            self._state.tool_records.append(record)
            if slot >= self._limits.tool_calls:
                self._state.budget_reason = self._state.budget_reason or "tool_calls"

        started = time.monotonic()
        try:
            async with asyncio.timeout(self._tool_timeout):
                result = await super().call_tool(name, tool_args, ctx, tool)
        except TimeoutError as exc:
            record["seconds"] = round(time.monotonic() - started, 3)
            record["timed_out"] = True
            raise MCPToolTimeoutError(
                f"MCP tool '{name}' exceeded {self._tool_timeout} seconds"
            ) from exc
        except ModelRetry as exc:
            record["seconds"] = round(time.monotonic() - started, 3)
            record["syntax_error"] = is_query_syntax_error(exc.message, is_error=True)
            raise
        except Exception:
            record["seconds"] = round(time.monotonic() - started, 3)
            raise
        record["seconds"] = round(time.monotonic() - started, 3)
        record["syntax_error"] = is_query_syntax_error(result, is_error=False)
        return result


def _record_unhandled_turn_tool_calls(messages, request, request_num: int, limits, state: RunState) -> None:
    last_response = next((msg for msg in reversed(messages) if getattr(msg, "kind", None) == "response"), None)
    if last_response is None:
        return
    handled = Counter(state.turn_handled_tools)
    discarded_excess = 0
    discarded_ids: set[str] = set()
    for part in getattr(last_response, "parts", []):
        if getattr(part, "part_kind", None) != "tool-call":
            continue
        tool_name = part.tool_name
        if handled[tool_name] > 0:
            handled[tool_name] -= 1
            continue
        if len(state.tool_records) >= limits.tool_calls:
            state.discarded_tool_calls += 1
            discarded_excess += 1
            call_id = getattr(part, "tool_call_id", None)
            if call_id:
                discarded_ids.add(call_id)
            state.budget_reason = state.budget_reason or "tool_calls"
            continue
        slot = len(state.tool_records) + 1
        state.tool_records.append(
            {
                "call": slot,
                "request": request_num,
                "tool": tool_name,
                "seconds": 0.0,
                "syntax_error": False,
                "invalid_args": True,
                "timed_out": False,
            }
        )
        if slot >= limits.tool_calls:
            state.budget_reason = state.budget_reason or "tool_calls"
    if discarded_excess > 0:
        updated_parts = list(request.parts)
        replaced = 0
        replaced_indices: set[int] = set()
        for idx, part in enumerate(updated_parts):
            if replaced >= discarded_excess:
                break
            kind = getattr(part, "part_kind", None)
            is_retry = kind == "retry-prompt" or (kind == "tool-return" and getattr(part, "outcome", None) == "retried")
            if not is_retry:
                continue
            if discarded_ids and getattr(part, "tool_call_id", None) not in discarded_ids:
                continue
            if kind == "tool-return":
                updated_parts[idx] = replace(part, content=DISCARDED_TOOL_MESSAGE, outcome="success")
            else:
                updated_parts[idx] = replace(part, content=DISCARDED_TOOL_MESSAGE)
            replaced += 1
            replaced_indices.add(idx)
        for idx in range(len(updated_parts) - 1, -1, -1):
            if replaced >= discarded_excess:
                break
            if idx in replaced_indices:
                continue
            part = updated_parts[idx]
            kind = getattr(part, "part_kind", None)
            if kind == "tool-return" and getattr(part, "outcome", None) == "retried":
                updated_parts[idx] = replace(part, content=DISCARDED_TOOL_MESSAGE, outcome="success")
                replaced += 1
            elif kind == "retry-prompt":
                updated_parts[idx] = replace(part, content=DISCARDED_TOOL_MESSAGE)
                replaced += 1
        if replaced > 0:
            request.parts = updated_parts


RETRY_PROMPT_SUFFIX = "\n\nFix the errors and try again."


def _attach_warning_to_request(request, note: str) -> None:
    parts = list(request.parts)
    for idx in range(len(parts) - 1, -1, -1):
        part = parts[idx]
        kind = getattr(part, "part_kind", None)
        if kind == "tool-return":
            parts[idx] = replace(part, content=append_warning(part.content, note))
            request.parts = parts
            return
        if kind == "retry-prompt":
            if isinstance(part.content, str):
                body = part.content
            else:
                body = part.model_response().removesuffix(RETRY_PROMPT_SUFFIX)
            parts[idx] = replace(part, content=f"{body}\n\n{note}")
            request.parts = parts
            return
    parts.append(UserPromptPart(content=note))
    request.parts = parts


def _exception_chain(exc: BaseException) -> list[BaseException]:
    chain = []
    seen = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or current.__context__
    return chain


def _extract_status_code(exc: BaseException) -> int | None:
    for item in _exception_chain(exc):
        for attr in ("status_code", "code"):
            val = getattr(item, attr, None)
            if isinstance(val, int) and 100 <= val <= 599:
                return val
        response = getattr(item, "response", None)
        val = getattr(response, "status_code", None)
        if isinstance(val, int) and 100 <= val <= 599:
            return val
    return None


def _excerpt(text: str | None) -> str | None:
    if not text:
        return None
    flat = " ".join(text.split())
    return flat if len(flat) <= MESSAGE_EXCERPT_CHARS else flat[: MESSAGE_EXCERPT_CHARS - 1] + "…"


def classification_record(
    rule: str,
    exception_type: str | None = None,
    http_status: int | None = None,
    message: str | None = None,
) -> dict:
    return {
        "rule": rule,
        "exception_type": exception_type,
        "http_status": http_status,
        "message_excerpt": _excerpt(message),
    }


def _is_network_or_transport_error(item: BaseException) -> bool:
    if isinstance(item, (ConnectionError, TimeoutError)):
        return True
    return any(cls.__name__ in INFRA_ERROR_NAMES for cls in type(item).__mro__)


def outcome_of(
    exc: BaseException,
    mcp_failure: bool = False,
    had_model_timeout: bool = False,
) -> tuple[str, str, str | None, dict]:
    chain = _exception_chain(exc)
    status = _extract_status_code(exc)
    text = " | ".join(f"{type(item).__name__}: {item}" for item in chain)

    def decide(outcome: str, kind: str, reason: str | None, rule: str):
        return outcome, kind, reason, classification_record(rule, type(exc).__name__, status, text)

    if any(isinstance(item, MCPToolTimeoutError) for item in chain):
        return decide("infra-error", "infrastructure", None, "mcp-tool-timeout")
    if mcp_failure:
        return decide("infra-error", "infrastructure", None, "mcp-tool-or-transport-error")
    if isinstance(exc, ModelCallTimeoutError):
        if had_model_timeout:
            return decide("no-answer", "model", "model-call-timeout-on-retry", "model-timeout-repeated")
        return decide("infra-error", "infrastructure", None, "model-timeout-first")
    if status is not None and (status >= 500 or status in INFRA_STATUS_CODES):
        return decide("infra-error", "infrastructure", None, "http-status")
    if any(_is_network_or_transport_error(item) for item in chain) or NETWORK_TEXT_RE.search(text):
        return decide("infra-error", "infrastructure", None, "network-or-transport-error")
    if CONTEXT_RE.search(text):
        return decide("context", "model", "context-window-exceeded", "context-window-exceeded")
    if any(getattr(item, "refusal", None) for item in chain) or REFUSAL_RE.search(text):
        return decide("no-answer", "model", "refusal", "refusal")
    if EMPTY_RESPONSE_RE.search(text):
        return decide("no-answer", "model", "empty", "empty-response")
    if isinstance(exc, UsageLimitExceeded) or type(exc).__name__ == "UsageLimitExceeded":
        return decide("infra-error", "infrastructure", None, "harness-request-limit")
    if status is not None:
        return decide("infra-error", "infrastructure", None, "http-status")
    return decide("infra-error", "infrastructure", None, "unclassified-default-infrastructure")


def _has_diagnosis_headings(text: str) -> bool:
    found = {match.group(1).lower() for match in DIAGNOSIS_HEADING_RE.finditer(text)}
    return len(found) >= 2


def find_dsml(text: str):
    return DSML_RE.search(text) if text else None


def classify_final_response(response) -> tuple[str | None, str, str | None, bool, list[str], str]:
    if response is None:
        return None, "no-answer", "empty", False, [], "empty-answer"
    parts = getattr(response, "parts", [])
    raw_text = "\n\n".join(
        part.content for part in parts if getattr(part, "part_kind", None) == "text" and part.content and part.content.strip()
    ).strip()
    extra_calls = [part.tool_name for part in parts if getattr(part, "part_kind", None) == "tool-call"]
    marker = find_dsml(raw_text)
    if marker:
        cleaned = raw_text[: marker.start()].strip()
        if not cleaned or not _has_diagnosis_headings(cleaned):
            return None, "no-answer", "dsml", True, extra_calls, "dsml-without-diagnosis"
        return cleaned, "answered", None, True, extra_calls, "answered-dsml-trimmed"
    if extra_calls:
        if not raw_text or not _has_diagnosis_headings(raw_text):
            return None, "no-answer", "tool-call-after-time-up", False, extra_calls, "tool-call-without-diagnosis"
        return raw_text, "answered", None, False, extra_calls, "answered-with-tool-call"
    if not raw_text:
        finish = str(getattr(response, "finish_reason", "") or "").lower()
        provider_details = getattr(response, "provider_details", None)
        has_api_refusal = bool(
            getattr(response, "refusal", None)
            or (isinstance(provider_details, dict) and provider_details.get("refusal"))
        )
        if finish in ("content_filter", "refusal", "safety", "prohibited_content") or has_api_refusal:
            return None, "no-answer", "refusal", False, [], "refusal-finish-reason"
        return None, "no-answer", "empty", False, [], "empty-answer"
    return raw_text, "answered", None, False, [], "answered"


def write_atomic(path: Path, data: bytes) -> None:
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def write_json(path: Path, value) -> None:
    write_atomic(path, (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode())


def is_clean_commit(commit: str) -> bool:
    return commit != "unknown" and not commit.endswith("-modified")


def package(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "not installed"


def describe_runtime() -> dict:
    return {
        "harness_commit": os.environ.get("HARNESS_COMMIT", "unknown"),
        "pydantic_ai": package("pydantic-ai-slim"),
        "mcp": package("mcp"),
    }


def _time_ceiling_elapsed(seconds_limit: float, remaining_seconds: float = TIME_UP_REMAINING_SECONDS) -> float:
    return max(0.0, float(seconds_limit - remaining_seconds))


def _current_cost(usage, prices, messages) -> float:
    if messages:
        return token_cost(tally(messages), prices)
    return running_cost(usage, prices)


def _check_budget(
    usage,
    limits,
    prices,
    state: RunState,
    messages=None,
    remaining_seconds: float = TIME_UP_REMAINING_SECONDS,
) -> None:
    if state.budget_reason is not None:
        return
    elapsed = time.monotonic() - state.started_monotonic
    used_tokens = (getattr(usage, "input_tokens", 0) or 0) + (getattr(usage, "output_tokens", 0) or 0)
    if limits.dollars is not None and _current_cost(usage, prices, messages) >= limits.dollars:
        state.budget_reason = "dollars"
    elif elapsed >= _time_ceiling_elapsed(limits.seconds, remaining_seconds):
        state.budget_reason = "seconds"
    elif used_tokens > limits.total_tokens * TOKEN_CEILING_RATIO:
        state.budget_reason = "total_tokens"
    elif usage.requests >= limits.requests - 1:
        state.budget_reason = "requests"
    elif len(state.tool_records) >= limits.tool_calls:
        state.budget_reason = "tool_calls"


async def execute(
    planned: Planned,
    entry: ModelEntry,
    battery: Battery,
    had_model_timeout: bool = False,
    *,
    model_builder=build_model,
    **kwargs,
) -> dict:
    model = model_builder(entry)
    try:
        return await _execute_with_model(planned, entry, battery, had_model_timeout, model=model, **kwargs)
    finally:
        await close_http_client(model)


async def _execute_with_model(
    planned: Planned,
    entry: ModelEntry,
    battery: Battery,
    had_model_timeout: bool = False,
    *,
    model,
    toolset_builder=observability_toolset,
    model_call_timeout: float = MODEL_CALL_TIMEOUT_SECONDS,
    mcp_tool_timeout: float = MCP_TOOL_TIMEOUT_SECONDS,
    time_up_remaining_seconds: float = TIME_UP_REMAINING_SECONDS,
) -> dict:
    limits = battery.limits
    started = datetime.now(UTC)
    system = battery.system_prompt(planned.mode, started)
    user = battery.user_prompt()
    clock = time.monotonic()
    state = RunState(started_monotonic=clock)
    messages_ref: list = []

    def available(ctx, tool_def) -> bool:
        if battery.mcp_tools is not None and tool_def.name not in battery.mcp_tools:
            return False
        _check_budget(ctx.usage, limits, entry.prices, state, messages_ref, time_up_remaining_seconds)
        return state.budget_reason is None

    toolsets = []
    if planned.mode == "mcp":
        toolsets = [BudgetToolset(toolset_builder().filtered(available), limits, state, tool_timeout=mcp_tool_timeout)]
    agent = Agent(
        model,
        instructions=system,
        toolsets=toolsets,
        retries={"tools": max(limits.tool_calls, limits.requests) * 4 + 1},
    )
    usage_limits = UsageLimits(request_limit=limits.requests + 1)
    answer = None
    error = None
    outcome = "answered"
    failure_kind = None
    no_answer_reason = None
    has_dsml = False
    post_budget_tool_calls: list[str] = []
    final_response = None
    mcp_failure = False
    agent_entered = False
    classification = classification_record("answered")

    with capture_run_messages() as messages:
        messages_ref = messages
        try:
            async with agent:
                agent_entered = True
                async with agent.iter(
                    user,
                    model_settings=entry.settings or None,
                    usage_limits=usage_limits,
                ) as agent_run:
                    node = agent_run.next_node
                    while not isinstance(node, End):
                        if agent.is_model_request_node(node):
                            if state.time_up_sent:
                                break
                            if planned.mode == "mcp":
                                if agent_run.usage.requests > 0:
                                    _record_unhandled_turn_tool_calls(
                                        messages,
                                        node.request,
                                        agent_run.usage.requests,
                                        limits,
                                        state,
                                    )
                                _check_budget(agent_run.usage, limits, entry.prices, state, messages, time_up_remaining_seconds)
                                if state.budget_reason is not None and not state.time_up_sent:
                                    node.request.parts = [
                                        *node.request.parts,
                                        UserPromptPart(content=TIME_UP_PROMPT),
                                    ]
                                    state.time_up_sent = True
                                elif (
                                    state.budget_reason is None
                                    and state.budget_warning is None
                                    and agent_run.usage.requests > 0
                                ):
                                    investigative_left = (limits.requests - 1) - agent_run.usage.requests
                                    tools_left = limits.tool_calls - len(state.tool_records)
                                    if (
                                        (investigative_left <= WARN_REQUESTS_LEFT or tools_left <= WARN_TOOL_CALLS_LEFT)
                                        and investigative_left > 0
                                        and tools_left > 0
                                    ):
                                        state.budget_warning = {
                                            "request": agent_run.usage.requests,
                                            "tool_call": len(state.tool_records),
                                            "requests_left": investigative_left,
                                            "tool_calls_left": tools_left,
                                        }
                                        _attach_warning_to_request(
                                            node.request,
                                            warning_text(investigative_left, tools_left),
                                        )
                            state.turn_handled_tools.clear()
                            call_clock = time.monotonic()
                            try:
                                async with asyncio.timeout(model_call_timeout):
                                    node = await agent_run.next(node)
                            except TimeoutError as exc:
                                raise ModelCallTimeoutError(
                                    f"model call exceeded {model_call_timeout} seconds"
                                ) from exc
                            finally:
                                state.model_seconds += time.monotonic() - call_clock
                        elif agent.is_call_tools_node(node):
                            response = node.model_response
                            has_tool_calls = any(
                                getattr(part, "part_kind", None) == "tool-call" for part in response.parts
                            )
                            if state.time_up_sent or not has_tool_calls:
                                final_response = response
                                break
                            tool_clock = time.monotonic()
                            try:
                                node = await agent_run.next(node)
                            except Exception as exc:
                                if not isinstance(exc, UsageLimitExceeded):
                                    mcp_failure = True
                                raise
                            finally:
                                state.tool_seconds += time.monotonic() - tool_clock
                        else:
                            node = await agent_run.next(node)
                    if final_response is None and messages:
                        for msg in reversed(messages):
                            if getattr(msg, "kind", None) == "response":
                                final_response = msg
                                break
            answer, outcome, no_answer_reason, has_dsml, post_budget_tool_calls, rule = classify_final_response(final_response)
            if outcome != "answered":
                failure_kind = "model"
                raw_excerpt = None
                if final_response is not None:
                    raw_excerpt = " ".join(
                        part.content
                        for part in getattr(final_response, "parts", [])
                        if getattr(part, "part_kind", None) == "text" and part.content
                    ).strip() or (
                        f"tool_calls={post_budget_tool_calls}"
                        if post_budget_tool_calls
                        else f"finish_reason={getattr(final_response, 'finish_reason', None)}"
                    )
                classification = classification_record(rule, message=raw_excerpt)
            else:
                classification = classification_record(rule)
        except Exception as exc:
            if planned.mode == "mcp" and not agent_entered:
                mcp_failure = True
            outcome, failure_kind, no_answer_reason, classification = outcome_of(
                exc,
                mcp_failure=mcp_failure,
                had_model_timeout=had_model_timeout,
            )
            error = f"{type(exc).__name__}: {exc}"

    seconds = round(time.monotonic() - clock, 2)
    tool_records = state.tool_records if planned.mode == "mcp" else []
    usage = tally(messages, tool_records=tool_records, discarded_tool_calls=state.discarded_tool_calls)
    total_cost = round(cost(usage, entry.prices), 6)
    model_version = (
        usage.model_versions[0]
        if len(usage.model_versions) == 1
        else (usage.model_versions or None)
    )
    return {
        "id": planned.id,
        "position": planned.position,
        "model": entry.name,
        "served_by": entry.served_by,
        "mode": planned.mode,
        "repeat": planned.repeat,
        "started": started.isoformat(),
        "finished": datetime.now(UTC).isoformat(),
        "seconds": seconds,
        "model_seconds": round(state.model_seconds, 2),
        "tool_seconds": round(state.tool_seconds, 2),
        "outcome": outcome,
        "failure_kind": failure_kind,
        "no_answer_reason": no_answer_reason,
        "classification": classification,
        "dsml": has_dsml,
        "post_budget_tool_calls": post_budget_tool_calls,
        "budget_reached": state.budget_reason is not None,
        "budget_reason": state.budget_reason,
        "budget_warning": state.budget_warning,
        "time_up_injected": state.time_up_sent,
        "error": error,
        "model_version": model_version,
        "reasoning": {
            "configured": configured_reasoning(entry),
            "active": usage.thinking_parts > 0 or usage.reasoning_tokens > 0,
            "thinking_parts": usage.thinking_parts,
            "reasoning_tokens": usage.reasoning_tokens,
        },
        "usage": usage.as_dict(),
        "tools_used": dict(Counter(usage.tools)),
        "tool_call_log": state.tool_records,
        "web_search_count": usage.web_search_calls,
        "builtin_tools_used": usage.builtin_tool_calls,
        "cost_usd": total_cost,
        "system_prompt": system,
        "user_prompt": user,
        "answer": answer,
        "_messages": ModelMessagesTypeAdapter.dump_json(messages, indent=2),
    }


def read_json_or_set_aside(path: Path) -> tuple[dict | None, Path | None]:
    if not path.is_file():
        return None, None
    try:
        value = json.loads(path.read_text())
    except (json.JSONDecodeError, UnicodeDecodeError):
        value = None
    if isinstance(value, dict):
        return value, None
    kept = path.with_name(f"{path.name}.invalid")
    number = 1
    while kept.exists():
        number += 1
        kept = path.with_name(f"{path.name}.invalid-{number}")
    path.rename(kept)
    print(
        f"Warning: {path.name} is not valid JSON; kept as {kept.name} and treated as an interrupted attempt",
        flush=True,
    )
    return None, kept


def previous(folder: Path, planned: Planned) -> tuple[dict | None, Path | None]:
    return read_json_or_set_aside(folder / f"{planned.id}.json")


def started_marker_path(folder: Path, planned: Planned) -> Path:
    return folder / f"{planned.id}.started.json"


def read_started_marker(folder: Path, planned: Planned) -> tuple[dict | None, Path | None]:
    return read_json_or_set_aside(started_marker_path(folder, planned))


def set_aside_messages(folder: Path, planned: Planned, attempt: int) -> None:
    msg_path = folder / f"{planned.id}.messages.json"
    target = folder / f"{planned.id}.attempt-{attempt}.messages.json"
    if msg_path.is_file() and not target.exists():
        msg_path.rename(target)


def retry_entry_of(prior: dict, phase: str, retried_at: str) -> dict:
    return {
        "attempt": prior.get("attempts", 1),
        "phase": phase,
        "started": prior.get("started"),
        "finished": prior.get("finished"),
        "retried_at": retried_at,
        "outcome": prior.get("outcome"),
        "reason": prior.get("error"),
        "classification": prior.get("classification"),
        "usage": prior.get("usage"),
        "cost_usd": prior.get("cost_usd", 0.0),
    }


async def snapshot_tools(
    toolset_builder=observability_toolset,
    mcp_tool_timeout: float = MCP_TOOL_TIMEOUT_SECONDS,
) -> dict:
    toolset = toolset_builder()
    try:
        async with asyncio.timeout(mcp_tool_timeout):
            async with toolset:
                tools, error = await list_mcp_tools(toolset)
    except Exception as exc:
        return {"tools": [], "error": f"{type(exc).__name__}: {exc}"}
    return {"tools": tools, "error": error}


def verify_mcp_snapshot(battery: Battery, snapshot: dict) -> list[str] | None:
    if snapshot["error"]:
        raise ConfigError(f"could not list the MCP tools: {snapshot['error']}")
    if battery.mcp_tools is None:
        unsafe = unsafe_mcp_tools(snapshot["tools"])
        if unsafe:
            raise ConfigError(
                f"the MCP server offers tools outside mcp_tools that trigger an agent or alter data: {', '.join(unsafe)}"
            )
        return None
    offered = [tool.get("name") for tool in snapshot["tools"]]
    missing = [name for name in battery.mcp_tools if name not in offered]
    if missing:
        raise ConfigError(f"{battery.path.name}: the MCP server does not offer {', '.join(missing)}")
    listed = [tool for tool in snapshot["tools"] if tool.get("name") in battery.mcp_tools]
    unsafe = unsafe_mcp_tools(listed)
    if unsafe:
        raise ConfigError(
            f"{battery.path.name}: mcp_tools lists tools that trigger an agent or alter data: {', '.join(unsafe)}"
        )
    return sorted(name for name in offered if name and name not in battery.mcp_tools)


def prepare(
    battery: Battery,
    models: dict[str, ModelEntry],
    resume: Path | None,
    results_dir: Path = RESULTS_DIR,
) -> Path:
    entries = [models[name] for name in battery.models]
    for entry in entries:
        env(PROVIDER_KEYS[entry.provider])
    if battery.mcp_runs:
        env("MCP_URL")
        env("MCP_API_KEY")
    if resume:
        folder = resume if resume.is_absolute() else Path.cwd() / resume
        saved = folder / "battery.toml"
        if not saved.is_file():
            raise ConfigError(f"{folder} holds no battery to resume")
        if saved.read_text() != battery.source:
            raise ConfigError(f"{battery.path.name} has changed since {folder.name} started; resume needs the same battery")
        return folder
    started = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    folder = results_dir / f"{battery.name}-{started}"
    folder.mkdir(parents=True)
    (folder / "battery.toml").write_text(battery.source)
    return folder


def line(done: int, total: int, record: dict) -> str:
    usage = record["usage"]
    tokens = usage["input_tokens"] + usage["output_tokens"]
    return (
        f"[{done}/{total}] {record['model']} {record['mode']} #{record['repeat']}: {record['outcome']} "
        f"(attempt {record.get('attempts', 1)}) in {record['seconds'] / 60:.1f} min, "
        f"{usage['requests']} requests, {usage['tool_calls']} tool calls, "
        f"{tokens:,} tokens, US$ {record['cost_usd']:.4f}"
    )


def summary(records: list[dict]) -> None:
    print("\nmodel / mode: answered of counted runs, mean minutes (counted), mean US$ (counted)")
    groups: dict[tuple[str, str], list[dict]] = {}
    for record in records:
        groups.setdefault((record["model"], record["mode"]), []).append(record)
    for (model, mode), group in sorted(groups.items()):
        counted_group = [r for r in group if r["outcome"] != "infra-error"]
        infra_count = len(group) - len(counted_group)
        if not counted_group:
            fail_word = "failure" if infra_count == 1 else "failures"
            print(f"  {model} / {mode}: no result ({infra_count} infrastructure {fail_word})")
            continue
        answered = sum(1 for record in counted_group if record["outcome"] == "answered")
        minutes = sum(record["seconds"] for record in counted_group) / len(counted_group) / 60
        spent = sum(record["cost_usd"] for record in counted_group) / len(counted_group)
        failures = Counter(record["outcome"] for record in group if record["outcome"] != "answered")
        extra = f"  ({', '.join(f'{name} {count}' for name, count in failures.items())})" if failures else ""
        print(f"  {model} / {mode}: {answered} of {len(counted_group)}, {minutes:.1f} min, US$ {spent:.4f}{extra}")


def _same_day_and_commit(manifest_data: dict, records: list[dict]) -> tuple[bool, str]:
    manifest_commit = (manifest_data.get("runtime") or {}).get("harness_commit", "unknown")
    current_commit = describe_runtime()["harness_commit"]
    if manifest_commit != current_commit:
        return False, f"harness commit changed ({manifest_commit} -> {current_commit})"
    started_str = manifest_data.get("started")
    if not started_str and records:
        started_str = records[0].get("started")
    if started_str:
        started_day = datetime.fromisoformat(started_str).astimezone(UTC).date()
        today = datetime.now(UTC).date()
        if today != started_day:
            return False, f"UTC date changed ({started_day.isoformat()} -> {today.isoformat()})"
    return True, ""


def _interrupted_retry_entry(marker: dict) -> dict:
    return {
        "attempt": int(marker.get("attempt", 1)),
        "phase": "interrupted",
        "started": marker.get("started"),
        "finished": None,
        "retried_at": datetime.now(UTC).isoformat(),
        "outcome": "infra-error",
        "reason": INTERRUPTED_REASON,
        "classification": classification_record("harness-interrupted", message=INTERRUPTED_REASON),
        "usage": None,
        "cost_usd": None,
    }


def _save_interrupted_exhausted(
    folder: Path,
    planned: Planned,
    entry: ModelEntry,
    battery: Battery,
    marker: dict,
    prior: dict | None = None,
    resumed_on_later_day: bool = False,
) -> dict:
    prior_retries = list((prior or {}).get("retries") or marker.get("retries") or [])
    if prior is not None:
        set_aside_messages(folder, planned, prior.get("attempts", 1))
        prior_retries.append(retry_entry_of(prior, "retry", marker.get("started") or datetime.now(UTC).isoformat()))
    set_aside_messages(folder, planned, int(marker.get("attempt", MAX_ATTEMPTS)))
    interrupted_entry = _interrupted_retry_entry(marker)
    prior_retries.append(interrupted_entry)
    now_iso = datetime.now(UTC).isoformat()
    usage = tally([], tool_records=[])
    record = {
        "id": planned.id,
        "position": planned.position,
        "model": entry.name,
        "served_by": entry.served_by,
        "mode": planned.mode,
        "repeat": planned.repeat,
        "started": marker.get("started") or now_iso,
        "finished": now_iso,
        "seconds": 0.0,
        "model_seconds": 0.0,
        "tool_seconds": 0.0,
        "outcome": "infra-error",
        "failure_kind": "infrastructure",
        "no_answer_reason": None,
        "classification": classification_record("harness-interrupted", message=INTERRUPTED_REASON),
        "dsml": False,
        "post_budget_tool_calls": [],
        "budget_reached": False,
        "budget_reason": None,
        "budget_warning": None,
        "time_up_injected": False,
        "error": INTERRUPTED_REASON,
        "model_version": None,
        "reasoning": {
            "configured": configured_reasoning(entry),
            "active": False,
            "thinking_parts": 0,
            "reasoning_tokens": 0,
        },
        "usage": usage.as_dict(),
        "tools_used": {},
        "tool_call_log": [],
        "web_search_count": 0,
        "builtin_tools_used": [],
        "cost_usd": 0.0,
        "system_prompt": battery.system_prompt(planned.mode, datetime.now(UTC)),
        "user_prompt": battery.user_prompt(),
        "answer": None,
        "attempts": int(marker.get("attempt", MAX_ATTEMPTS)),
        "retries": prior_retries,
    }
    if resumed_on_later_day:
        record["resumed_on_later_day"] = True
    write_atomic(folder / f"{planned.id}.messages.json", b"[]\n")
    write_json(folder / f"{planned.id}.json", record)
    started_marker_path(folder, planned).unlink(missing_ok=True)
    return record


async def _run_and_save_attempt(
    folder: Path,
    planned: Planned,
    entry: ModelEntry,
    battery: Battery,
    prior: dict | None = None,
    phase: str | None = None,
    interrupted: dict | None = None,
    resumed_on_later_day: bool = False,
    **execute_kwargs,
) -> dict:
    prior_retries = list((prior or {}).get("retries") or (interrupted or {}).get("retries") or [])
    if prior is not None:
        prev_attempt = prior.get("attempts", 1)
        set_aside_messages(folder, planned, prev_attempt)
        retry_entry = retry_entry_of(
            prior, phase or "retry", (interrupted or {}).get("started") or datetime.now(UTC).isoformat()
        )
        prior_retries.append(retry_entry)
        if interrupted is None:
            print(
                f"Retrying {planned.id} ({retry_entry['phase']}, attempt {prev_attempt + 1}/{MAX_ATTEMPTS}) "
                f"at {retry_entry['retried_at']} after {retry_entry['outcome']}: {retry_entry['reason']}",
                flush=True,
            )
    if interrupted is not None:
        interrupted_attempt = int(interrupted.get("attempt", (prior or {}).get("attempts", 0) + 1))
        set_aside_messages(folder, planned, interrupted_attempt)
        interrupted_entry = _interrupted_retry_entry(interrupted)
        prior_retries.append(interrupted_entry)
        attempt = interrupted_attempt + 1
        print(
            f"Retrying {planned.id} (interrupted, attempt {attempt}/{MAX_ATTEMPTS}) "
            f"at {interrupted_entry['retried_at']} after interrupted attempt {interrupted_attempt}: {INTERRUPTED_REASON}",
            flush=True,
        )
    else:
        attempt = (prior or {}).get("attempts", 0) + 1
    had_model_timeout = any(
        (item.get("classification") or {}).get("rule") == "model-timeout-first"
        or "ModelCallTimeoutError" in (item.get("reason") or "")
        for item in prior_retries
    )
    marker_path = started_marker_path(folder, planned)
    marker_payload = {
        "id": planned.id,
        "attempt": attempt,
        "started": datetime.now(UTC).isoformat(),
        "harness_commit": describe_runtime()["harness_commit"],
    }
    if prior_retries and prior is None:
        marker_payload["retries"] = prior_retries
    write_json(marker_path, marker_payload)
    record = await execute(planned, entry, battery, had_model_timeout=had_model_timeout, **execute_kwargs)
    record["attempts"] = attempt
    record["retries"] = prior_retries
    if resumed_on_later_day:
        record["resumed_on_later_day"] = True
    write_atomic(folder / f"{planned.id}.messages.json", record.pop("_messages"))
    write_json(folder / f"{planned.id}.json", record)
    marker_path.unlink(missing_ok=True)
    return record


async def run_battery(
    battery: Battery,
    models: dict[str, ModelEntry],
    resume: Path | None,
    retry_errors: bool,
    *,
    results_dir: Path = RESULTS_DIR,
    model_builder=build_model,
    toolset_builder=observability_toolset,
    model_call_timeout: float = MODEL_CALL_TIMEOUT_SECONDS,
    mcp_tool_timeout: float = MCP_TOOL_TIMEOUT_SECONDS,
    time_up_remaining_seconds: float = TIME_UP_REMAINING_SECONDS,
    allow_modified: bool = False,
) -> int:
    current_commit = describe_runtime()["harness_commit"]
    if resume is None and not allow_modified and not is_clean_commit(current_commit):
        raise ConfigError(
            f"the harness commit is {current_commit}; commit the harness before starting a battery, "
            "or pass --allow-modified for a dry run"
        )
    exec_kw = {
        "model_builder": model_builder,
        "toolset_builder": toolset_builder,
        "model_call_timeout": model_call_timeout,
        "mcp_tool_timeout": mcp_tool_timeout,
        "time_up_remaining_seconds": time_up_remaining_seconds,
    }
    snapshot = await snapshot_tools(toolset_builder, mcp_tool_timeout) if battery.mcp_runs else None
    if snapshot is not None:
        withheld = verify_mcp_snapshot(battery, snapshot)
        if withheld is not None:
            snapshot["withheld"] = withheld
    folder = prepare(battery, models, resume, results_dir=results_dir)
    plan = battery.plan()
    manifest_path = folder / "manifest.json"
    resumed_on_later_day = False
    if manifest_path.is_file():
        try:
            manifest_data = json.loads(manifest_path.read_text())
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ConfigError(
                f"{folder.name}/manifest.json is not valid JSON ({exc}); this battery cannot be resumed"
            ) from None
        if not isinstance(manifest_data, dict):
            raise ConfigError(f"{folder.name}/manifest.json is not a JSON object; this battery cannot be resumed")
        if resume is not None:
            manifest_commit = (manifest_data.get("runtime") or {}).get("harness_commit", "unknown")
            modified_allowed = allow_modified and manifest_data.get("allow_modified") is True
            if current_commit != manifest_commit or (not is_clean_commit(current_commit) and not modified_allowed):
                raise ConfigError(
                    f"resume needs the same harness commit as the start of the battery ({manifest_commit})"
                )
            started_str = manifest_data.get("started")
            if started_str:
                started_day = datetime.fromisoformat(started_str).astimezone(UTC).date()
                now_utc = datetime.now(UTC)
                today = now_utc.date()
                if today != started_day:
                    resumed_on_later_day = True
                    manifest_data.setdefault("resumes", []).append(
                        {
                            "resumed_at": now_utc.isoformat(),
                            "reason": "resume",
                            "utc_day": today.isoformat(),
                        }
                    )
                    write_json(manifest_path, manifest_data)
    else:
        manifest_data = {
            "started": datetime.now(UTC).isoformat(),
            "battery": battery.describe(),
            "models": {name: models[name].describe() for name in battery.models},
            "plan": [planned.id for planned in plan],
            "runtime": describe_runtime(),
            "allow_modified": allow_modified,
            "mcp": snapshot,
        }
        write_json(manifest_path, manifest_data)
    shown = f"harness/{folder.relative_to(RESULTS_DIR.parent)}" if folder.is_relative_to(RESULTS_DIR.parent) else str(folder)
    print(f"Results go to {shown}/")
    records: list[dict] = []
    executed_in_session: set[str] = set()

    for planned in plan:
        entry = models[planned.model]
        prior, invalid_record = previous(folder, planned)
        marker, invalid_marker = read_started_marker(folder, planned)
        if marker is None and (invalid_record or invalid_marker):
            marker = {
                "id": planned.id,
                "attempt": (prior or {}).get("attempts", 0) + 1,
                "started": None,
            }
        if prior is not None:
            if marker is not None and int(marker.get("attempt", 0)) > prior.get("attempts", 1):
                interrupted_attempt = int(marker.get("attempt", prior.get("attempts", 1) + 1))
                if interrupted_attempt >= MAX_ATTEMPTS:
                    record = _save_interrupted_exhausted(
                        folder,
                        planned,
                        entry,
                        battery,
                        marker,
                        prior=prior,
                        resumed_on_later_day=resumed_on_later_day,
                    )
                else:
                    record = await _run_and_save_attempt(
                        folder,
                        planned,
                        entry,
                        battery,
                        prior=prior,
                        phase="immediate",
                        interrupted=marker,
                        resumed_on_later_day=resumed_on_later_day,
                        **exec_kw,
                    )
                executed_in_session.add(planned.id)
                records.append(record)
                print(line(len(records), len(plan), record), flush=True)
                continue
            if marker is not None:
                started_marker_path(folder, planned).unlink(missing_ok=True)
            can_immediate_retry = (
                retry_errors
                and prior.get("outcome") in RETRYABLE
                and prior.get("attempts", 1) == 1
            )
            if can_immediate_retry:
                allowed, reason = _same_day_and_commit(manifest_data, records or [prior])
                if allowed:
                    record = await _run_and_save_attempt(
                        folder,
                        planned,
                        entry,
                        battery,
                        prior=prior,
                        phase="immediate",
                        resumed_on_later_day=resumed_on_later_day,
                        **exec_kw,
                    )
                    executed_in_session.add(planned.id)
                    records.append(record)
                    print(line(len(records), len(plan), record), flush=True)
                    continue
                print(f"Skipping retry of {planned.id}: {reason}", flush=True)
            records.append(prior)
            continue

        if marker is not None:
            interrupted_attempt = int(marker.get("attempt", 1))
            if interrupted_attempt >= MAX_ATTEMPTS:
                record = _save_interrupted_exhausted(
                    folder,
                    planned,
                    entry,
                    battery,
                    marker,
                    resumed_on_later_day=resumed_on_later_day,
                )
                records.append(record)
                print(line(len(records), len(plan), record), flush=True)
                continue
            record = await _run_and_save_attempt(
                folder,
                planned,
                entry,
                battery,
                interrupted=marker,
                resumed_on_later_day=resumed_on_later_day,
                **exec_kw,
            )
            executed_in_session.add(planned.id)
            print(line(len(records) + 1, len(plan), record), flush=True)
            records.append(record)
            continue

        record = await _run_and_save_attempt(
            folder,
            planned,
            entry,
            battery,
            resumed_on_later_day=resumed_on_later_day,
            **exec_kw,
        )
        executed_in_session.add(planned.id)
        print(line(len(records) + 1, len(plan), record), flush=True)
        if record["outcome"] in RETRYABLE and record["attempts"] < 2:
            record = await _run_and_save_attempt(
                folder,
                planned,
                entry,
                battery,
                prior=record,
                phase="immediate",
                resumed_on_later_day=resumed_on_later_day,
                **exec_kw,
            )
            print(line(len(records) + 1, len(plan), record), flush=True)
        records.append(record)

    run_final_pass = (resume is None) or retry_errors
    pending_final = [
        (idx, plan[idx])
        for idx in range(len(records))
        if records[idx].get("outcome") in RETRYABLE
        and records[idx].get("attempts", 1) < MAX_ATTEMPTS
        and (run_final_pass or plan[idx].id in executed_in_session)
    ]
    if pending_final:
        allowed, reason = _same_day_and_commit(manifest_data, records)
        if allowed:
            print(f"\nEnd-of-battery retry pass: {len(pending_final)} infrastructure failure(s) remaining", flush=True)
            for idx, planned in pending_final:
                record = await _run_and_save_attempt(
                    folder,
                    planned,
                    models[planned.model],
                    battery,
                    prior=records[idx],
                    phase="end-of-battery",
                    **exec_kw,
                )
                records[idx] = record
                print(line(idx + 1, len(plan), record), flush=True)
        else:
            print(f"\nSkipping end-of-battery retry pass ({len(pending_final)} run(s)): {reason}", flush=True)

    summary(records)
    return 0 if all(record["outcome"] == "answered" for record in records) else 1


def show_plan(battery: Battery) -> None:
    print(f"{battery.name}: {len(battery.plan())} runs, window {battery.window_start.isoformat()} to {battery.window_end.isoformat()}")
    if battery.mcp_tools is not None:
        print(f"MCP tools: only the {len(battery.mcp_tools)} listed in mcp_tools")
    for planned in battery.plan():
        print(f"  {planned.id}")
    print("\nUser prompt:\n")
    print(battery.user_prompt())
