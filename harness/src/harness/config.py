import os
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS_FILE = ROOT / "models.toml"
RESULTS_DIR = ROOT / "results"

PROVIDER_KEYS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "google": "GOOGLE_API_KEY",
    "amazon": "AWS_BEARER_TOKEN_BEDROCK",
    "meta": "META_API_KEY",
    "alibaba": "ALIBABA_API_KEY",
    "tencent": "TENCENT_API_KEY",
    "moonshot": "MOONSHOT_API_KEY",
    "zai": "ZAI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
}


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Rates:
    input: float
    output: float
    cache_read: float
    cache_write: float


@dataclass(frozen=True)
class LongRates(Rates):
    above: int


@dataclass(frozen=True)
class Prices(Rates):
    checked: date
    source: str
    long: LongRates | None = None

    def for_request(self, input_tokens: int) -> Rates:
        if self.long and input_tokens > self.long.above:
            return self.long
        return self


@dataclass(frozen=True)
class ModelEntry:
    name: str
    provider: str
    model: str
    prices: Prices
    settings: dict = field(default_factory=dict)
    served_by: str | None = None

    def describe(self) -> dict:
        return {
            "name": self.name,
            "provider": self.provider,
            "model": self.model,
            "settings": self.settings,
            "served_by": self.served_by,
            "prices_per_million_usd": {
                "input": self.prices.input,
                "output": self.prices.output,
                "cache_read": self.prices.cache_read,
                "cache_write": self.prices.cache_write,
                "checked": self.prices.checked.isoformat(),
                "source": self.prices.source,
                "long": self.prices.long.__dict__ if self.prices.long else None,
            },
        }


def _prices(name: str, raw: dict) -> Prices:
    checked = raw["checked"]
    if not isinstance(checked, date):
        raise ConfigError(f"models.toml: prices.checked of {name} must be a date such as 2026-12-02")
    try:
        long = None
        if "long" in raw:
            above = raw["long"]["above"]
            if not isinstance(above, int) or above <= 0:
                raise ConfigError(f"models.toml: prices.long.above of {name} must be a number of input tokens")
            long = LongRates(above=above, **_rates(raw["long"]))
        return Prices(checked=checked, source=str(raw["source"]), long=long, **_rates(raw))
    except ValueError:
        raise ConfigError(f"models.toml: every price of {name} must be a number of US dollars per million tokens") from None


def _rates(raw: dict) -> dict:
    return {key: float(raw[key]) for key in ("input", "output", "cache_read", "cache_write")}


def load_models(path: Path = MODELS_FILE) -> dict[str, ModelEntry]:
    try:
        with path.open("rb") as file:
            data = tomllib.load(file)
    except FileNotFoundError:
        raise ConfigError(f"{path} is missing") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path.name}: {exc}") from None
    entries = {}
    for name, raw in data.get("models", {}).items():
        try:
            provider = raw["provider"]
            if provider not in PROVIDER_KEYS:
                raise ConfigError(f"models.toml: {name} has provider '{provider}'; use one of {', '.join(PROVIDER_KEYS)}")
            served_by = raw.get("served_by")
            if served_by is not None and (not isinstance(served_by, str) or not served_by.strip()):
                raise ConfigError(f"models.toml: served_by of {name} must be the name of the service that serves it")
            entries[name] = ModelEntry(
                name=name,
                provider=provider,
                model=str(raw["model"]),
                prices=_prices(name, raw["prices"]),
                settings=dict(raw.get("settings", {})),
                served_by=served_by.strip() if served_by else None,
            )
        except KeyError as exc:
            raise ConfigError(f"models.toml: {name} has no '{exc.args[0]}'") from None
    if not entries:
        raise ConfigError(f"{path.name} lists no models")
    return entries


def env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set; add it to harness/.env")
    return value
