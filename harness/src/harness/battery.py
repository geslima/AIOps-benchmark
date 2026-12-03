import hashlib
import random
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from string import Template

from .config import ROOT, ConfigError, ModelEntry

MODES = ("mcp", "baseline")


@dataclass(frozen=True)
class Limits:
    requests: int
    tool_calls: int
    total_tokens: int
    seconds: int
    dollars: float | None = None


@dataclass(frozen=True)
class Prompts:
    system_mcp: str
    system_baseline: str
    user: str
    files: dict

    def sha256(self) -> dict:
        return {
            name: hashlib.sha256(getattr(self, name).encode()).hexdigest()
            for name in ("system_mcp", "system_baseline", "user")
        }


@dataclass(frozen=True)
class Planned:
    position: int
    model: str
    mode: str
    repeat: int

    @property
    def id(self) -> str:
        return f"{self.position:03d}-{self.model}-{self.mode}-{self.repeat}"


@dataclass(frozen=True)
class Battery:
    name: str
    path: Path
    models: list[str]
    mcp_runs: int
    baseline_runs: int
    seed: int
    window_start: datetime
    window_end: datetime
    prompts: Prompts
    limits: Limits
    source: str
    mcp_tools: tuple[str, ...] | None = None

    def plan(self) -> list[Planned]:
        planned = []
        for repeat in range(1, max(self.mcp_runs, self.baseline_runs) + 1):
            items = [
                (model, mode)
                for model in self.models
                for mode, runs in (("mcp", self.mcp_runs), ("baseline", self.baseline_runs))
                if repeat <= runs
            ]
            random.Random(f"{self.seed}-{repeat}").shuffle(items)
            for model, mode in items:
                planned.append(Planned(len(planned) + 1, model, mode, repeat))
        return planned

    def user_prompt(self) -> str:
        return Template(self.prompts.user).substitute(window=window_phrase(self.window_start, self.window_end))

    def system_prompt(self, mode: str, now: datetime) -> str:
        text = self.prompts.system_mcp if mode == "mcp" else self.prompts.system_baseline
        return Template(text).substitute(now=moment(now), requests=self.limits.requests, tool_calls=self.limits.tool_calls)

    def describe(self) -> dict:
        return {
            "name": self.name,
            "file": str(self.path.relative_to(ROOT)) if self.path.is_relative_to(ROOT) else str(self.path),
            "models": self.models,
            "mcp_runs": self.mcp_runs,
            "baseline_runs": self.baseline_runs,
            "seed": self.seed,
            "window": {"start": self.window_start.isoformat(), "end": self.window_end.isoformat()},
            "limits": self.limits.__dict__,
            "mcp_tools": list(self.mcp_tools) if self.mcp_tools is not None else None,
            "prompt_files": self.prompts.files,
            "prompt_sha256": self.prompts.sha256(),
            "user_prompt": self.user_prompt(),
        }


def day(value: datetime) -> str:
    return f"{value:%A} {value.day} {value:%B %Y}"


def moment(value: datetime) -> str:
    value = value.astimezone(UTC)
    return f"{value:%H:%M} UTC on {day(value)}"


def window_phrase(start: datetime, end: datetime) -> str:
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    if start.date() == end.date():
        return f"between {start:%H:%M} and {end:%H:%M} UTC on {day(start)}"
    return f"between {moment(start)} and {moment(end)}"


def _positive(raw: dict, key: str, where: str) -> int:
    value = raw.get(key)
    if not isinstance(value, int) or value <= 0:
        raise ConfigError(f"{where}: {key} must be a whole number above zero")
    return value


def _prompt(raw: dict, key: str, where: str) -> tuple[str, str]:
    name = raw.get(key)
    if not isinstance(name, str):
        raise ConfigError(f"{where}: prompts.{key} must name a file")
    path = ROOT / name
    if not path.is_file():
        raise ConfigError(f"{where}: prompt file {name} does not exist")
    return name, path.read_text()


def _moment(raw: dict, key: str, where: str) -> datetime:
    value = raw.get(key)
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ConfigError(f"{where}: window.{key} must be a time with its zone, such as 2026-12-02T18:00:00Z")
    return value


def load_battery(path: Path, models: dict[str, ModelEntry]) -> Battery:
    where = path.name
    try:
        source = path.read_text()
        raw = tomllib.loads(source)
    except FileNotFoundError:
        raise ConfigError(f"{path} does not exist") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{where}: {exc}") from None
    names = raw.get("models")
    if not isinstance(names, list) or not names or not all(isinstance(name, str) for name in names):
        raise ConfigError(f"{where}: models must be a list of names from models.toml")
    unknown = [name for name in names if name not in models]
    if unknown:
        raise ConfigError(f"{where}: not in models.toml: {', '.join(unknown)}")
    if len(set(names)) != len(names):
        raise ConfigError(f"{where}: a model is listed twice")
    runs = {}
    for key in ("mcp_runs", "baseline_runs"):
        value = raw.get(key)
        if not isinstance(value, int) or value < 0:
            raise ConfigError(f"{where}: {key} must be a whole number, zero or more")
        runs[key] = value
    if not any(runs.values()):
        raise ConfigError(f"{where}: mcp_runs and baseline_runs are both zero")
    seed = raw.get("seed")
    if not isinstance(seed, int):
        raise ConfigError(f"{where}: seed must be a whole number")
    window = raw.get("window", {})
    start, end = _moment(window, "start", where), _moment(window, "end", where)
    if end <= start:
        raise ConfigError(f"{where}: the window ends before it starts")
    prompt_raw = raw.get("prompts", {})
    files, texts = {}, {}
    for key in ("system_mcp", "system_baseline", "user"):
        files[key], texts[key] = _prompt(prompt_raw, key, where)
    limits_raw = raw.get("limits", {})
    dollars = limits_raw.get("dollars")
    if dollars is not None and (isinstance(dollars, bool) or not isinstance(dollars, (int, float)) or dollars <= 0):
        raise ConfigError(f"{where}: limits.dollars must be an amount of US dollars above zero")
    limits = Limits(
        **{key: _positive(limits_raw, key, f"{where}: limits") for key in ("requests", "tool_calls", "total_tokens", "seconds")},
        dollars=float(dollars) if dollars is not None else None,
    )
    if limits.requests < 2:
        raise ConfigError(f"{where}: limits.requests must be at least 2, to leave a request for the answer")
    mcp_tools = raw.get("mcp_tools")
    if mcp_tools is not None:
        if not isinstance(mcp_tools, list) or not mcp_tools or not all(isinstance(tool, str) and tool for tool in mcp_tools):
            raise ConfigError(f"{where}: mcp_tools must be a list of tool names from the MCP server")
        if len(set(mcp_tools)) != len(mcp_tools):
            raise ConfigError(f"{where}: a tool is listed twice in mcp_tools")
    name = raw.get("name")
    if not isinstance(name, str) or not name.replace("-", "").isalnum():
        raise ConfigError(f"{where}: name must use only letters, digits and hyphens")
    battery = Battery(
        name=name,
        path=path.resolve(),
        models=names,
        mcp_runs=runs["mcp_runs"],
        baseline_runs=runs["baseline_runs"],
        seed=seed,
        window_start=start,
        window_end=end,
        prompts=Prompts(files=files, **texts),
        limits=limits,
        source=source,
        mcp_tools=tuple(mcp_tools) if mcp_tools is not None else None,
    )
    try:
        battery.user_prompt()
        battery.system_prompt("mcp", datetime.now(UTC))
        battery.system_prompt("baseline", datetime.now(UTC))
    except (KeyError, ValueError) as exc:
        raise ConfigError(f"{where}: a prompt uses an unknown placeholder: {exc}") from None
    return battery
