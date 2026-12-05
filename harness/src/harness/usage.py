import json
import re
from dataclasses import asdict, dataclass, field

from .config import ModelEntry, Prices

SYNTAX_ERROR_PATTERNS = (
    re.compile(r"\bparsing_exception\b", re.IGNORECASE),
    re.compile(r"\bparse_exception\b", re.IGNORECASE),
    re.compile(r"\bfailed to parse query\b", re.IGNORECASE),
    re.compile(r"\bsyntax[_ ]error\b", re.IGNORECASE),
    re.compile(r"\bparse error\b", re.IGNORECASE),
    re.compile(
        r"\bline\s+\d+:\d+:\s*(?:mismatched input|extraneous input|no viable alternative|token recognition error)",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:mismatched input|extraneous input|no viable alternative at input|token recognition error at)\b", re.IGNORECASE),
    re.compile(r"\b(?:unexpected token|unrecognized token)\b", re.IGNORECASE),
    re.compile(r"\bverification_exception\b", re.IGNORECASE),
)

REJECTED_QUERY_PATTERNS = (
    re.compile(r"\b(?:parsing_exception|parse_exception|verification_exception)\b", re.IGNORECASE),
    re.compile(r"\bKQLSyntaxError\b"),
    re.compile(r"\bExpected\b[^\n]*\bbut\b[^\n]*\bfound\.\n[\s\S]*\n-*\^\s*$"),
)


@dataclass
class Tally:
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    thinking_parts: int = 0
    tool_calls: int = 0
    mcp_calls: int = 0
    invalid_args: int = 0
    discarded_tool_calls: int = 0
    tool_retries: int = 0
    syntax_errors: int = 0
    syntax_error_rate: float = 0.0
    largest_request_input_tokens: int = 0
    web_search_calls: int = 0
    tools: list[str] = field(default_factory=list)
    served_by: list[str] = field(default_factory=list)
    model_versions: list[str] = field(default_factory=list)
    builtin_tool_calls: list[dict] = field(default_factory=list)
    per_request: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def _as_text(payload) -> str:
    if isinstance(payload, str):
        return payload
    try:
        return json.dumps(payload, ensure_ascii=False)
    except TypeError:
        return repr(payload)


def _looks_like_error_payload(payload, is_error: bool) -> bool:
    if is_error:
        return True
    if isinstance(payload, dict):
        if payload.get("isError") or payload.get("is_error") or "error" in payload:
            return True
        status = payload.get("statusCode") or payload.get("status")
        if isinstance(status, int) and status >= 400:
            return True
        if "columns" in payload and "values" in payload:
            return False
    text = _as_text(payload).lstrip()
    if text.startswith(("Error", "error", "{")) and '"values"' not in text:
        return True
    return False


def _mcp_results(payload) -> list | None:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            return None
    if isinstance(payload, dict) and isinstance(payload.get("results"), list):
        return payload["results"]
    return None


def _is_rejected_query_result(item) -> bool:
    if not isinstance(item, dict) or item.get("type") != "error":
        return False
    data = item.get("data")
    message = data.get("message") if isinstance(data, dict) else data
    if not isinstance(message, str):
        return False
    return any(pattern.search(message) for pattern in REJECTED_QUERY_PATTERNS)


def is_query_syntax_error(payload, is_error: bool = False) -> bool:
    results = _mcp_results(payload)
    if results is not None:
        return any(_is_rejected_query_result(item) for item in results)
    text = _as_text(payload)
    if not _looks_like_error_payload(payload, is_error):
        return bool(
            re.search(
                r"\b(?:parsing_exception|parse_exception|verification_exception)\b|\bline\s+\d+:\d+:\s*(?:mismatched input|extraneous input|no viable alternative)",
                text,
                re.IGNORECASE,
            )
        )
    return any(pattern.search(text) for pattern in SYNTAX_ERROR_PATTERNS)


def _extract_reasoning_tokens(usage) -> int:
    if usage is None:
        return 0
    details = getattr(usage, "details", None) or {}
    if isinstance(details, dict):
        for key in ("reasoning_tokens", "thoughts_tokens", "thinking_tokens"):
            val = details.get(key)
            if isinstance(val, int) and val > 0:
                return val
    return 0


def _extract_grounding_queries(provider_details: dict | None, provider_name: str | None) -> list[dict]:
    if not isinstance(provider_details, dict):
        return []
    found = []
    grounding = provider_details.get("grounding_metadata") or provider_details.get("groundingMetadata")
    if isinstance(grounding, dict):
        queries = grounding.get("web_search_queries") or grounding.get("webSearchQueries") or []
        for query in queries:
            found.append({"tool": "web_search", "args": {"query": query}, "provider": provider_name})
    return found


def tally(messages, tool_records: list[dict] | None = None, discarded_tool_calls: int = 0) -> Tally:
    result = Tally(discarded_tool_calls=discarded_tool_calls)
    for message in messages:
        if getattr(message, "kind", None) == "response":
            result.requests += 1
            usage = getattr(message, "usage", None)
            reasoning_toks = _extract_reasoning_tokens(usage)
            request = {
                key: getattr(usage, key, 0) or 0
                for key in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
            }
            if reasoning_toks:
                request["reasoning_tokens"] = reasoning_toks
            result.per_request.append(request)
            result.input_tokens += request["input_tokens"]
            result.output_tokens += request["output_tokens"]
            result.cache_read_tokens += request["cache_read_tokens"]
            result.cache_write_tokens += request["cache_write_tokens"]
            result.reasoning_tokens += reasoning_toks
            result.largest_request_input_tokens = max(result.largest_request_input_tokens, request["input_tokens"])
            model_name = getattr(message, "model_name", None)
            if model_name and model_name not in result.served_by:
                result.served_by.append(model_name)
            provider_details = getattr(message, "provider_details", None)
            if isinstance(provider_details, dict):
                version_value = provider_details.get("model_version") or provider_details.get("modelVersion")
                if version_value and str(version_value) not in result.model_versions:
                    result.model_versions.append(str(version_value))
            result.builtin_tool_calls.extend(
                _extract_grounding_queries(provider_details, getattr(message, "provider_name", None))
            )
        for part in getattr(message, "parts", []):
            kind = getattr(part, "part_kind", None)
            if kind == "thinking":
                if getattr(part, "content", None):
                    result.thinking_parts += 1
            elif kind == "builtin-tool-call":
                result.builtin_tool_calls.append(
                    {
                        "tool": getattr(part, "tool_name", "unknown"),
                        "args": getattr(part, "args", None),
                        "provider": getattr(part, "provider_name", None),
                    }
                )
            elif kind == "tool-call" and tool_records is None:
                result.tool_calls += 1
                result.tools.append(part.tool_name)
            elif kind == "retry-prompt" and getattr(part, "tool_name", None):
                result.tool_retries += 1
                if tool_records is None and is_query_syntax_error(getattr(part, "content", ""), is_error=True):
                    result.syntax_errors += 1
            elif kind == "tool-return" and tool_records is None:
                if is_query_syntax_error(getattr(part, "content", ""), is_error=False):
                    result.syntax_errors += 1
    if tool_records is not None:
        result.tool_calls = len(tool_records)
        result.invalid_args = sum(1 for item in tool_records if item.get("invalid_args"))
        result.mcp_calls = result.tool_calls - result.invalid_args
        result.tools = [item["tool"] for item in tool_records]
        result.syntax_errors = sum(1 for item in tool_records if item.get("syntax_error"))
    else:
        result.mcp_calls = result.tool_calls
    if not result.model_versions and result.served_by:
        result.model_versions = list(result.served_by)
    result.web_search_calls = sum(
        1 for call in result.builtin_tool_calls if "search" in str(call.get("tool") or "").lower()
    )
    if result.mcp_calls > 0:
        result.syntax_error_rate = round(result.syntax_errors / result.mcp_calls, 4)
    return result


def configured_reasoning(entry: ModelEntry) -> dict:
    settings = entry.settings or {}
    for key in (
        "openai_reasoning_effort",
        "reasoning_effort",
        "anthropic_thinking",
        "google_thinking_config",
        "thinking",
    ):
        if key in settings:
            return {"mode": "configured", "setting": key, "value": settings[key]}
    return {"mode": "provider-default", "setting": None, "value": None}


def token_cost(usage: Tally, prices: Prices) -> float:
    total = 0.0
    for request in usage.per_request:
        rates = prices.for_request(request["input_tokens"])
        cached = request["cache_read_tokens"] + request["cache_write_tokens"]
        uncached = max(request["input_tokens"] - cached, 0)
        total += (
            uncached * rates.input
            + request["cache_read_tokens"] * rates.cache_read
            + request["cache_write_tokens"] * rates.cache_write
            + request["output_tokens"] * rates.output
        )
    return total / 1_000_000


def cost(usage: Tally, prices: Prices) -> float:
    return token_cost(usage, prices)


def running_cost(usage, prices: Prices) -> float:
    read = getattr(usage, "cache_read_tokens", 0) or 0
    write = getattr(usage, "cache_write_tokens", 0) or 0
    uncached = max((getattr(usage, "input_tokens", 0) or 0) - read - write, 0)
    output = getattr(usage, "output_tokens", 0) or 0
    return (uncached * prices.input + read * prices.cache_read + write * prices.cache_write + output * prices.output) / 1_000_000
