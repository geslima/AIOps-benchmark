import asyncio
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic_ai import Agent, capture_run_messages
from pydantic_ai.messages import ModelMessagesTypeAdapter
from pydantic_ai.usage import UsageLimits

from .config import PROVIDER_KEYS, RESULTS_DIR, ConfigError, ModelEntry, env
from .providers import build_model, close_http_client, observability_toolset
from .usage import Tally, cost, tally

STEP_TIMEOUT_SECONDS = 180
STEP_LIMITS = UsageLimits(request_limit=6, tool_calls_limit=4)

REPLY_PROMPT = "Reply with the single word READY and nothing else."
TOOL_PROMPT = "Use the add_numbers tool to add 17 and 25, then reply with the result only."
MCP_CHECK_TOOLS = ("platform_core_list_indices", "platform.core.list_indices", "list_indices")

UNSAFE_TOOL_TOKENS = frozenset({
    "agent",
    "agents",
    "converse",
    "workflow",
    "workflows",
    "case",
    "cases",
    "create",
    "update",
    "delete",
    "remove",
    "insert",
    "upsert",
    "write",
    "put",
    "patch",
    "drop",
    "truncate",
    "trigger",
    "enable",
    "disable",
})


@dataclass
class Step:
    name: str
    ok: bool
    detail: str
    seconds: float
    usage: Tally
    cost_usd: float
    output: str | None
    messages: bytes


def _tool_is_unsafe(tool: dict) -> bool:
    annotations = tool.get("annotations") or {}
    if annotations.get("destructiveHint") is True or annotations.get("readOnlyHint") is False:
        return True
    name = str(tool.get("name") or "").lower()
    tokens = [part for chunk in name.replace("-", ".").replace("_", ".").split(".") if (part := chunk.strip())]
    return any(token in UNSAFE_TOOL_TOKENS for token in tokens)


def unsafe_mcp_tools(tools: list[dict], allowed: tuple[str, ...] | None = None) -> list[str]:
    permitted = set(allowed or ())
    flagged = [
        name
        for tool in tools
        if (name := str(tool.get("name") or "")) and name not in permitted and _tool_is_unsafe(tool)
    ]
    return sorted(set(flagged))


def pick_mcp_check_tool(tools: list[dict]) -> str | None:
    offered = {str(tool.get("name") or "") for tool in tools}
    for candidate in MCP_CHECK_TOOLS:
        if candidate in offered:
            return candidate
    return None


def mcp_prompt(tool_name: str) -> str:
    return (
        f"Call the {tool_name} tool once, then reply with the names of up to five indices or data streams "
        "it returns (or NONE if it returns none), separated by commas."
    )


def adder_agent(model) -> Agent:
    agent = Agent(model)

    @agent.tool_plain
    def add_numbers(a: int, b: int) -> int:
        return a + b

    return agent


async def run_step(name: str, agent: Agent, prompt: str, entry: ModelEntry, judge) -> Step:
    started = time.monotonic()
    output = None
    error = None
    with capture_run_messages() as messages:
        try:
            async with asyncio.timeout(STEP_TIMEOUT_SECONDS):
                result = await agent.run(prompt, model_settings=entry.settings or None, usage_limits=STEP_LIMITS)
            output = str(result.output)
        except TimeoutError:
            error = f"no answer within {STEP_TIMEOUT_SECONDS} seconds"
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
    seconds = round(time.monotonic() - started, 2)
    usage = tally(messages)
    if error:
        ok, detail = False, error
    else:
        ok, detail = judge(output, usage)
    return Step(
        name=name,
        ok=ok,
        detail=detail,
        seconds=seconds,
        usage=usage,
        cost_usd=round(cost(usage, entry.prices), 6),
        output=output,
        messages=ModelMessagesTypeAdapter.dump_json(messages, indent=2),
    )


def judge_reply(output: str, usage: Tally) -> tuple[bool, str]:
    if "READY" in output.upper():
        return True, "answered"
    return False, "the answer did not contain READY"


def judge_tool(output: str, usage: Tally) -> tuple[bool, str]:
    if "add_numbers" not in usage.tools:
        return False, "the model answered without calling the tool"
    if "42" not in output:
        return False, "the tool was called but the answer is not 42"
    return True, "called the tool and used its result"


def make_mcp_judge(expected_tool: str):
    def judge_mcp(output: str, usage: Tally) -> tuple[bool, str]:
        if expected_tool not in usage.tools:
            return False, f"the model did not call {expected_tool}"
        if usage.tool_retries:
            return False, f"{usage.tool_retries} tool call(s) had to be retried"
        return True, "called an MCP tool and used its result"

    return judge_mcp


def describe_tool(tool) -> dict:
    try:
        return tool.model_dump(mode="json", by_alias=True, exclude_none=True)
    except AttributeError:
        return {"name": getattr(tool, "name", str(tool))}


async def list_mcp_tools(toolset) -> tuple[list[dict], str | None]:
    try:
        tools = await toolset.list_tools()
    except Exception as exc:
        return [], f"{type(exc).__name__}: {exc}"
    return [describe_tool(tool) for tool in tools], None


async def check_model(entry: ModelEntry, skip_mcp: bool) -> tuple[list[Step], dict]:
    model = build_model(entry)
    try:
        return await _check_with_model(entry, model, skip_mcp)
    finally:
        await close_http_client(model)


async def _check_with_model(entry: ModelEntry, model, skip_mcp: bool) -> tuple[list[Step], dict]:
    steps = [
        await run_step("reply", Agent(model), REPLY_PROMPT, entry, judge_reply),
        await run_step("tool", adder_agent(model), TOOL_PROMPT, entry, judge_tool),
    ]
    mcp = {"skipped": skip_mcp}
    if not skip_mcp:
        toolset = observability_toolset()
        try:
            async with toolset:
                tools, error = await list_mcp_tools(toolset)
                mcp.update(tools=tools, list_error=error)
                if error:
                    steps.append(Step("mcp", False, f"could not list the MCP tools: {error}", 0.0, Tally(), 0.0, None, b"[]"))
                else:
                    target_tool = pick_mcp_check_tool(tools)
                    if target_tool is None:
                        steps.append(
                            Step(
                                "mcp",
                                False,
                                f"the MCP server offers none of {', '.join(MCP_CHECK_TOOLS)}",
                                0.0,
                                Tally(),
                                0.0,
                                None,
                                b"[]",
                            )
                        )
                    else:
                        unsafe = unsafe_mcp_tools([tool for tool in tools if tool.get("name") == target_tool])
                        if unsafe:
                            raise ConfigError(
                                f"the MCP server's {target_tool} tool triggers an agent or alters data"
                            )
                        mcp["offered_to_model"] = [target_tool]
                        listing_only = toolset.filtered(lambda ctx, tool_def: tool_def.name == target_tool)
                        steps.append(
                            await run_step(
                                "mcp",
                                Agent(model, toolsets=[listing_only]),
                                mcp_prompt(target_tool),
                                entry,
                                make_mcp_judge(target_tool),
                            )
                        )
        except ConfigError:
            raise
        except Exception as exc:
            mcp["connect_error"] = f"{type(exc).__name__}: {exc}"
            steps.append(Step("mcp", False, f"could not connect to the MCP server: {exc}", 0.0, Tally(), 0.0, None, b"[]"))
    return steps, mcp


def save(entry: ModelEntry, steps: list[Step], mcp: dict, folder: Path, started: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for step in steps:
        (folder / f"{entry.name}.{step.name}.messages.json").write_bytes(step.messages)
    report = {
        "started": started,
        "model": entry.describe(),
        "steps": [
            {
                "name": step.name,
                "ok": step.ok,
                "detail": step.detail,
                "seconds": step.seconds,
                "usage": step.usage.as_dict(),
                "cost_usd": step.cost_usd,
                "output": step.output,
            }
            for step in steps
        ],
        "mcp": mcp,
    }
    (folder / f"{entry.name}.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")


def print_steps(entry: ModelEntry, steps: list[Step], mcp: dict) -> None:
    print(f"\n{entry.name} ({entry.provider}: {entry.model})")
    for step in steps:
        mark = "ok  " if step.ok else "FAIL"
        usage = step.usage
        print(
            f"  {mark} {step.name:<6} {step.seconds:>6.1f} s  requests {usage.requests}  "
            f"tokens in {usage.input_tokens} out {usage.output_tokens}  "
            f"US$ {step.cost_usd:.6f}  {step.detail}"
        )
    if mcp.get("tools"):
        print(f"  MCP server offered {len(mcp['tools'])} tools")
    elif mcp.get("list_error"):
        print(f"  could not list the MCP tools: {mcp['list_error']}")


async def run_checks(entries: list[ModelEntry], skip_mcp: bool) -> int:
    for entry in entries:
        env(PROVIDER_KEYS[entry.provider])
    if not skip_mcp:
        env("MCP_URL")
        env("MCP_API_KEY")
    started = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    folder = RESULTS_DIR / f"check-{started}"
    failed = False
    for entry in entries:
        steps, mcp = await check_model(entry, skip_mcp)
        save(entry, steps, mcp, folder, started)
        print_steps(entry, steps, mcp)
        failed = failed or not all(step.ok for step in steps)
    print(f"\nDetails in harness/{folder.relative_to(RESULTS_DIR.parent)}/")
    return 1 if failed else 0
