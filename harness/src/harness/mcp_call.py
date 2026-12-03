import json

from .check import describe_tool
from .config import ConfigError, env
from .providers import observability_toolset


def as_json(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", by_alias=True, exclude_none=True)
    if isinstance(value, (dict, list, str, int, float, bool)) or value is None:
        return value
    return repr(value)


def failed(result) -> bool:
    if isinstance(result, dict):
        return bool(result.get("isError") or result.get("is_error"))
    return bool(getattr(result, "isError", False) or getattr(result, "is_error", False))


async def call_tool(name: str | None, arguments: dict | None) -> int:
    env("MCP_URL")
    env("MCP_API_KEY")
    toolset = observability_toolset()
    async with toolset:
        raw_tools = await toolset.list_tools()
        if name is None:
            print(json.dumps([describe_tool(tool) for tool in raw_tools], indent=2, ensure_ascii=False))
            return 0
        tools = {tool.name: tool for tool in raw_tools}
        if name not in tools:
            raise ConfigError(f"the MCP server has no tool {name}; it has {', '.join(sorted(tools))}")
        if arguments is None:
            print(json.dumps(describe_tool(tools[name]), indent=2, ensure_ascii=False))
            return 0
        result = await toolset.call_tool_for_app(name, arguments)
    print(json.dumps(as_json(result), indent=2, ensure_ascii=False))
    return 1 if failed(result) else 0
