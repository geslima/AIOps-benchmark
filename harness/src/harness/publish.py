import json
import os
import re
from urllib.parse import urlparse
from pathlib import Path

from .blind import load_run_records
from .config import PROVIDER_KEYS, ConfigError
from .report import (
    compute_model_summaries,
    display_name,
    load_unblinded_scores,
    render_ranking_svg,
    render_report_markdown,
    write_runs_csv,
    write_summary_csv,
    write_unblinded_scores_csv,
)

ELASTIC_URL_RE = re.compile(
    r"https?://[^\s\"'<>)\]]*(?:\.(?:kb|es|apm|ingest)\.|/api/agent_builder/mcp)[^\s\"'<>)\]]*",
    re.IGNORECASE,
)
ELASTIC_HOST_RE = re.compile(
    r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:kb|es|apm|ingest)\.[a-z0-9.-]+\.(?:elastic\.cloud|found\.io|elastic-cloud\.com)\b",
    re.IGNORECASE,
)
AUTH_HEADER_RE = re.compile(
    r"(Authorization[\"']?\s*[:=]\s*[\"']?(?:ApiKey|Bearer)\s+)[A-Za-z0-9._~+/=-]+",
    re.IGNORECASE,
)
BARE_TOKEN_RE = re.compile(
    r"\b(?:ApiKey|Bearer)\s+[A-Za-z0-9._~+/=-]{16,}(?![A-Za-z0-9._~+/=-])",
    re.IGNORECASE,
)
PROVIDER_SECRET_RE = re.compile(
    r"\b(?:sk-ant-[A-Za-z0-9_-]{12,}|sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{20,}|ABSK[A-Za-z0-9+/=_-]{16,}|(?:AKIA|ASIA)[0-9A-Z]{16})\b"
)

SENSITIVE_JSON_KEYS = frozenset({
    "project_id",
    "projectid",
    "organization_id",
    "organizationid",
    "org_id",
    "orgid",
    "deployment_id",
    "deploymentid",
    "api_key",
    "apikey",
    "authorization",
    "x-elastic-project-id",
})


class Sanitiser:
    def __init__(self, extra_terms: list[str] | None = None):
        self._literals: list[tuple[str, str]] = []
        mcp_url = os.environ.get("MCP_URL", "").strip()
        if mcp_url:
            self._literals.append((mcp_url, "<ELASTIC_MCP_URL>"))
            parsed = urlparse(mcp_url)
            if parsed.hostname:
                self._literals.append((parsed.hostname, "<ELASTIC_HOST>"))
                first_label = parsed.hostname.split(".")[0]
                if len(first_label) >= 6:
                    self._literals.append((first_label, "<ELASTIC_PROJECT>"))
                hex_match = re.search(r"([0-9a-f]{16,32})$", first_label, re.IGNORECASE)
                if hex_match:
                    self._literals.append((hex_match.group(1), "<REDACTED_PROJECT_ID>"))
        secret_vars = [*PROVIDER_KEYS.values(), "MCP_API_KEY", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"]
        for var_name in secret_vars:
            secret_val = os.environ.get(var_name, "").strip()
            if len(secret_val) >= 8:
                self._literals.append((secret_val, "<REDACTED_KEY>"))
        for term in extra_terms or []:
            cleaned = term.strip()
            if cleaned:
                self._literals.append((cleaned, "<REDACTED>"))
        self._literals.sort(key=lambda pair: len(pair[0]), reverse=True)

    def scrub_text(self, text: str) -> str:
        out = AUTH_HEADER_RE.sub(r"\1<REDACTED>", text)
        out = BARE_TOKEN_RE.sub("<REDACTED_TOKEN>", out)
        out = PROVIDER_SECRET_RE.sub("<REDACTED_API_KEY>", out)
        out = ELASTIC_URL_RE.sub("<ELASTIC_URL>", out)
        out = ELASTIC_HOST_RE.sub("<ELASTIC_HOST>", out)
        for needle, replacement in self._literals:
            out = out.replace(needle, replacement)
        return out

    def scrub_value(self, value, key_name: str | None = None):
        if key_name and key_name.lower() in SENSITIVE_JSON_KEYS:
            if isinstance(value, (list, dict)) and value:
                return "<REDACTED>"
            if value is not None and not isinstance(value, (list, dict)) and str(value).strip():
                return "<REDACTED>"
        if isinstance(value, str):
            return self.scrub_text(value)
        if isinstance(value, list):
            return [self.scrub_value(item) for item in value]
        if isinstance(value, dict):
            return {self.scrub_text(str(k)): self.scrub_value(v, str(k)) for k, v in value.items()}
        return value


def verify_clean_file(path: Path, sanitiser: Sanitiser) -> None:
    if path.name == "key.json" or path.name.endswith(".key.json"):
        raise ConfigError(f"refusing to leave key file in published output: {path}")
    text = path.read_text()
    if ELASTIC_HOST_RE.search(text) or "/api/agent_builder/mcp" in text.lower():
        raise ConfigError(f"unredacted Kibana/Elastic address detected in {path}")
    if BARE_TOKEN_RE.search(text) or PROVIDER_SECRET_RE.search(text):
        raise ConfigError(f"unredacted API key or token detected in {path}")
    for needle, _ in sanitiser._literals:
        if len(needle) >= 8 and needle in text:
            raise ConfigError(f"unredacted sensitive value detected in {path}")


def _format_answer_markdown(record: dict, sanitiser: Sanitiser) -> str:
    title = f"# {record['id']} — {display_name(record['model'])} ({record['mode']} #{record['repeat']})"
    usage = record.get("usage", {})
    meta = (
        f"- **Outcome:** `{record['outcome']}`\n"
        f"- **Duration:** {record.get('seconds', 0.0):.1f} s\n"
        f"- **Requests / Tool calls:** {usage.get('requests', 0)} / {usage.get('tool_calls', 0)}\n"
        f"- **Cost (list price):** US$ {record.get('cost_usd', 0.0):.4f}\n"
    )
    body = (record.get("answer") or "").strip()
    if not body:
        reason = record.get("no_answer_reason") or record.get("outcome")
        body = f"*(No natural-language answer produced: `{reason}`.)*"
    return sanitiser.scrub_text(f"{title}\n\n{meta}\n---\n\n{body}\n")


def _publish_json(source: Path, target: Path, sanitiser: Sanitiser) -> None:
    raw = source.read_text()
    data = json.loads(raw)
    clean = sanitiser.scrub_value(data)
    if clean == data and sanitiser.scrub_text(raw) == raw:
        target.write_bytes(source.read_bytes())
    else:
        target.write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n")


def publish_results(
    results_folder: Path,
    out_folder: Path,
    transcripts_folder: Path | None = None,
    scores_csv: Path | None = None,
    key_json: Path | None = None,
    redact_terms: list[str] | None = None,
) -> int:
    if (scores_csv is None) != (key_json is None):
        raise ConfigError("give both --scores and --key to publish graded tables, or neither")
    records = load_run_records(results_folder)
    sanitiser = Sanitiser(extra_terms=redact_terms)

    target = out_folder.resolve()
    answers_dir = target / "answers"
    answers_dir.mkdir(parents=True, exist_ok=True)

    clean_records = [sanitiser.scrub_value(record) for record in records]
    write_runs_csv(clean_records, target / "runs.csv")

    for record in clean_records:
        ans_path = answers_dir / f"{record['id']}.md"
        ans_path.write_text(_format_answer_markdown(record, sanitiser))

    if scores_csv is not None and key_json is not None:
        scores_by_run = load_unblinded_scores(clean_records, scores_csv, key_json)
        for item in scores_by_run.values():
            item["notes"] = sanitiser.scrub_text(item["notes"])
        summaries = compute_model_summaries(clean_records, scores_by_run)
        write_summary_csv(summaries, target / "summary.csv")
        write_unblinded_scores_csv(clean_records, scores_by_run, target / "scores.csv")
        (target / "ranking.svg").write_text(sanitiser.scrub_text(render_ranking_svg(summaries)))
        (target / "README.md").write_text(sanitiser.scrub_text(render_report_markdown(summaries, clean_records, scores_by_run)))

    written_files = [p for p in target.rglob("*") if p.is_file()]

    if transcripts_folder is not None:
        tx_dir = transcripts_folder.resolve()
        tx_dir.mkdir(parents=True, exist_ok=True)
        for name in ("manifest.json", "battery.toml"):
            src = results_folder / name
            if src.is_file():
                if src.suffix == ".json":
                    _publish_json(src, tx_dir / name, sanitiser)
                else:
                    (tx_dir / name).write_text(sanitiser.scrub_text(src.read_text()))
        for json_file in sorted(results_folder.glob("*.json")):
            if (
                json_file.name == "manifest.json"
                or json_file.name.endswith(".key.json")
                or json_file.name.endswith(".started.json")
            ):
                continue
            _publish_json(json_file, tx_dir / json_file.name, sanitiser)
        written_files.extend(p for p in tx_dir.rglob("*") if p.is_file())

    for file_path in written_files:
        verify_clean_file(file_path, sanitiser)

    print(f"Published {len(clean_records)} sanitised answers and tables to {target}/")
    if transcripts_folder is not None:
        print(f"Published sanitised transcripts to {transcripts_folder.resolve()}/")
    return 0
