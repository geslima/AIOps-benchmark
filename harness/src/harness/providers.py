import os

from pydantic_ai.mcp import MCPToolset

from .config import PROVIDER_KEYS, ModelEntry, env

DEEPSEEK_BASE_URL = "https://api.deepseek.com"
MOONSHOT_BASE_URL = "https://api.moonshot.ai/v1"
ZAI_BASE_URL = "https://api.z.ai/api/paas/v4/"
ALIBABA_BASE_URL = "https://ap-southeast-1.maas.qwencloudapi.com/compatible-mode/v1"
TENCENT_BASE_URL = "https://tokenhub-intl.tencentcloudmaas.com/v1"
META_BASE_URL = "https://api.meta.ai/v1"

OPENAI_COMPATIBLE_URLS = {
    "moonshot": MOONSHOT_BASE_URL,
    "zai": ZAI_BASE_URL,
    "alibaba": ALIBABA_BASE_URL,
    "tencent": TENCENT_BASE_URL,
    "meta": META_BASE_URL,
}

STRICT_REASONING_FIELD_PROVIDERS = {"moonshot", "zai"}

PROVIDER_READ_TIMEOUT_SECONDS = 660
PROVIDER_CONNECT_TIMEOUT_SECONDS = 5


def provider_http_client():
    import httpx2
    from pydantic_ai.models import create_async_httpx2_client

    return create_async_httpx2_client(
        timeout=httpx2.Timeout(PROVIDER_READ_TIMEOUT_SECONDS, connect=PROVIDER_CONNECT_TIMEOUT_SECONDS)
    )


async def close_http_client(model) -> None:
    client = getattr(model, "harness_http_client", None)
    if client is not None and not client.is_closed:
        await client.aclose()


def build_model(entry: ModelEntry):
    created: list = []

    def http_client():
        client = provider_http_client()
        created.append(client)
        return client

    model = _build_model(entry, http_client)
    if created:
        model.harness_http_client = created[0]
    return model


def _openai_profile(send_back: str):
    try:
        from pydantic_ai.profiles.openai import OpenAIModelProfile
    except ImportError:
        from pydantic_ai.profiles import OpenAIModelProfile

    return OpenAIModelProfile(
        openai_chat_thinking_field="reasoning_content",
        openai_chat_send_back_thinking_parts=send_back,
    )


def bedrock_openai_base_url() -> str:
    override = os.environ.get("BEDROCK_OPENAI_BASE_URL", "").strip()
    if override:
        return override
    region = (
        os.environ.get("AWS_REGION", "").strip()
        or os.environ.get("AWS_DEFAULT_REGION", "").strip()
        or "us-east-1"
    )
    return f"https://bedrock-runtime.{region}.amazonaws.com/openai/v1"


def _build_model(entry: ModelEntry, http_client):
    key = env(PROVIDER_KEYS[entry.provider])
    match entry.provider:
        case "anthropic":
            from pydantic_ai.models.anthropic import AnthropicModel
            from pydantic_ai.providers.anthropic import AnthropicProvider

            return AnthropicModel(entry.model, provider=AnthropicProvider(api_key=key, http_client=http_client()))
        case "openai":
            from pydantic_ai.models.openai import OpenAIResponsesModel
            from pydantic_ai.providers.openai import OpenAIProvider

            return OpenAIResponsesModel(entry.model, provider=OpenAIProvider(api_key=key, http_client=http_client()))
        case "google":
            from pydantic_ai.models.google import GoogleModel
            from pydantic_ai.providers.google import GoogleProvider

            return GoogleModel(entry.model, provider=GoogleProvider(api_key=key))
        case "amazon":
            from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
            from pydantic_ai.providers.openai import OpenAIProvider

            provider = OpenAIProvider(base_url=bedrock_openai_base_url(), api_key=key, http_client=http_client())
            if os.environ.get("BEDROCK_OPENAI_API", "").strip().lower() == "responses":
                return OpenAIResponsesModel(entry.model, provider=provider)
            return OpenAIChatModel(entry.model, provider=provider, profile=_openai_profile("auto"))
        case "deepseek":
            from pydantic_ai.models.openai import OpenAIChatModel

            try:
                from pydantic_ai.providers.deepseek import DeepSeekProvider

                provider = DeepSeekProvider(api_key=key, http_client=http_client())
                return OpenAIChatModel(entry.model, provider=provider)
            except ImportError:
                from pydantic_ai.providers.openai import OpenAIProvider

                provider = OpenAIProvider(base_url=DEEPSEEK_BASE_URL, api_key=key, http_client=http_client())
                return OpenAIChatModel(entry.model, provider=provider, profile=_openai_profile("field"))
        case provider_name if provider_name in OPENAI_COMPATIBLE_URLS:
            from pydantic_ai.models.openai import OpenAIChatModel
            from pydantic_ai.providers.openai import OpenAIProvider

            send_back = "field" if provider_name in STRICT_REASONING_FIELD_PROVIDERS else "auto"
            return OpenAIChatModel(
                entry.model,
                provider=OpenAIProvider(
                    base_url=OPENAI_COMPATIBLE_URLS[provider_name], api_key=key, http_client=http_client()
                ),
                profile=_openai_profile(send_back),
            )
        case _:
            raise ValueError(f"unsupported provider: {entry.provider}")


def observability_toolset() -> MCPToolset:
    return MCPToolset(
        env("MCP_URL"),
        headers={"Authorization": f"ApiKey {env('MCP_API_KEY')}"},
    )
