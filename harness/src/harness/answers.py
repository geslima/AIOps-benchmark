import csv
import json
import re
from datetime import datetime
from pathlib import Path

from .config import ConfigError
from .publish import SENSITIVE_JSON_KEYS, Sanitiser, verify_clean_file

IDENTITY_KEYS = frozenset({"user", "author", "actor", "owner", "created_by", "updated_by"})
IDENTITY_FIELDS = frozenset({"id", "username", "user_id", "user_name", "email", "full_name"})
DROPPED_KEYS = frozenset({"access_control"})
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
HEADING_RE = re.compile(r"^(#{1,6})(\s.*|)$")
RUN_HEADING_LEVEL = 4
MAX_HEADING_LEVEL = 6

PDF_CSS = """
@page { size: A4; margin: 18mm 16mm 20mm 16mm;
  @bottom-center { content: "Page " counter(page) " of " counter(pages); font: 9pt sans-serif; color: #555; } }
html { font: 10.5pt/1.45 "DejaVu Sans", "Liberation Sans", Arial, sans-serif; color: #111; }
body { margin: 0; }
h1 { font-size: 20pt; } h2 { font-size: 16pt; break-before: page; } h2.first { break-before: auto; }
h3 { font-size: 13.5pt; break-after: avoid; } h4 { font-size: 11.5pt; break-after: avoid; border-top: 1px solid #ccc; padding-top: 6pt; }
h5 { font-size: 10.5pt; } h6 { font-size: 10pt; font-style: italic; }
pre, code { font-family: "DejaVu Sans Mono", "Liberation Mono", monospace; font-size: 8.5pt; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; background: #f5f5f5; padding: 6pt; border-radius: 3pt; }
code { overflow-wrap: anywhere; word-break: break-word; }
table { border-collapse: collapse; width: 100%; table-layout: fixed; font-size: 8.5pt; margin: 6pt 0; }
th, td { border: 1px solid #bbb; padding: 2pt 4pt; vertical-align: top; overflow-wrap: anywhere; word-break: break-word; }
th { background: #eee; }
img { max-width: 100%; }
blockquote { margin: 0 0 0 8pt; padding-left: 8pt; border-left: 3px solid #ccc; color: #333; }
p.meta { color: #333; font-size: 9.5pt; }
"""


def _identity_values(node, found: set[str]) -> set[str]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in IDENTITY_KEYS and isinstance(value, dict):
                for field in IDENTITY_FIELDS:
                    if isinstance(value.get(field), (str, int)) and str(value[field]).strip():
                        found.add(str(value[field]))
            _identity_values(value, found)
    elif isinstance(node, list):
        for item in node:
            _identity_values(item, found)
    return found


def redact_agent_conversation(data, sanitiser: Sanitiser):
    identities = sorted(_identity_values(data, set()), key=len, reverse=True)
    patterns = [re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(value) + r"(?![A-Za-z0-9_-])") for value in identities]

    def text(value: str) -> str:
        out = sanitiser.scrub_text(value)
        for pattern in patterns:
            out = pattern.sub("<REDACTED_USER>", out)
        return out

    def walk(node, parent: str | None = None):
        if isinstance(node, dict):
            cleaned = {}
            for key, value in node.items():
                if key in DROPPED_KEYS:
                    continue
                if parent in IDENTITY_KEYS and key in IDENTITY_FIELDS:
                    continue
                if key.lower() in SENSITIVE_JSON_KEYS:
                    cleaned[text(str(key))] = sanitiser.scrub_value(value, key)
                    continue
                cleaned[text(str(key))] = walk(value, key)
            return cleaned
        if isinstance(node, list):
            return [walk(item, parent) for item in node]
        if isinstance(node, str):
            return text(node)
        return node

    return walk(data)


def _keys_left(node, keys: frozenset[str]) -> bool:
    if isinstance(node, dict):
        return any(key in keys or _keys_left(value, keys) for key, value in node.items())
    if isinstance(node, list):
        return any(_keys_left(item, keys) for item in node)
    return False


def publish_agent_runs(files: list[Path], out_folder: Path, redact_terms: list[str] | None = None) -> int:
    sanitiser = Sanitiser(extra_terms=redact_terms)
    out_folder.mkdir(parents=True, exist_ok=True)
    for source in files:
        if not source.is_file():
            raise ConfigError(f"no such file: {source}")
        clean = redact_agent_conversation(json.loads(source.read_text()), sanitiser)
        target = out_folder / source.name
        target.write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n")
        verify_clean_file(target, sanitiser)
        if _keys_left(clean, frozenset({"username", "access_control"})):
            raise ConfigError(f"identity fields left in {target}")
        print(f"Published redacted agent run {target}")
    return 0


def demote_headings(markdown: str, top_level: int) -> str:
    lines = markdown.splitlines()
    fence = None
    levels = []
    for line in lines:
        marker = FENCE_RE.match(line)
        if marker:
            fence = None if fence and marker.group(1)[0] == fence else (fence or marker.group(1)[0])
            continue
        if fence is None and (match := HEADING_RE.match(line)):
            levels.append(len(match.group(1)))
    if not levels:
        return markdown.strip()
    shift = top_level - min(levels)
    out = []
    fence = None
    for line in lines:
        marker = FENCE_RE.match(line)
        if marker:
            fence = None if fence and marker.group(1)[0] == fence else (fence or marker.group(1)[0])
            out.append(line)
            continue
        match = HEADING_RE.match(line) if fence is None else None
        if match:
            level = min(MAX_HEADING_LEVEL, len(match.group(1)) + shift)
            out.append("#" * level + match.group(2))
        else:
            out.append(line)
    return "\n".join(out).strip()


def _read_csv(path: Path) -> list[dict]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _money(value) -> str:
    amount = float(value or 0.0)
    return f"US$ {amount:.4f}" if amount < 0.1 else f"US$ {amount:.2f}"


def _seconds(value) -> str:
    seconds = float(value or 0.0)
    minutes, rest = divmod(round(seconds), 60)
    return f"{seconds:.1f} s ({minutes} min {rest:02d} s)" if minutes else f"{seconds:.1f} s"


def _yes_no(value: str) -> str:
    return {"yes": "yes", "no": "no"}.get((value or "").strip().lower(), value or "—")


def _answer_of(runs_dir: Path, run_id: str) -> str:
    record = json.loads((runs_dir / f"{run_id}.json").read_text())
    answer = (record.get("answer") or "").strip()
    if not answer:
        reason = record.get("no_answer_reason") or record.get("outcome")
        return f"*(No natural-language answer was produced: `{reason}`.)*"
    return answer


def _agent_section(agent_file: Path) -> tuple[str, list[str]]:
    conversation = json.loads(agent_file.read_text())["conversation"]
    rounds = conversation.get("rounds") or []
    if not rounds:
        raise ConfigError(f"{agent_file} holds no round")
    first = rounds[0]
    started = datetime.fromisoformat(conversation["created_at"].replace("Z", "+00:00"))
    finished = datetime.fromisoformat(conversation["updated_at"].replace("Z", "+00:00"))
    tool_calls = sum(1 for step in first.get("steps", []) if step.get("type") == "tool_call")
    usage = first.get("model_usage") or {}
    answer = ((first.get("response") or {}).get("message") or "").strip()
    lines = [
        '<a id="elastic-agent"></a>',
        "",
        "## Elastic AI agent (out of the ranking)",
        "",
        "Elastic's built-in agent in Agent Builder, with its default managed LLM, was given the same incident prompt in the same "
        "project. It is graded with the same rubric but kept out of the ranking; only run 1 completed, and its grade and the "
        "reasons for the single run are recorded in the decisions log (*Elastic AI agent* and *Elastic AI agent grade*, "
        "5 December 2026).",
        "",
        '<a id="elastic-agent-run-1"></a>',
        "",
        "#### Elastic AI agent · run 1 · out of the ranking",
        "",
        f'<p class="meta">Model: <code>{usage.get("model", "unknown")}</code> · duration {_seconds((finished - started).total_seconds())} '
        f"· {tool_calls} tool calls · {usage.get('llm_calls', '—')} LLM calls · cost not reported by Elastic</p>",
        "",
        demote_headings(answer, RUN_HEADING_LEVEL + 1) if answer else "*(No answer.)*",
        "",
    ]
    return "\n".join(lines), ["- [Elastic AI agent, run 1 (out of the ranking)](#elastic-agent-run-1)"]


def build_answers_markdown(results_dir: Path, agent_file: Path | None = None) -> str:
    summary = _read_csv(results_dir / "summary.csv")
    scores = _read_csv(results_dir / "scores.csv")
    runs_dir = results_dir / "runs"
    manifest = json.loads((runs_dir / "manifest.json").read_text()) if (runs_dir / "manifest.json").is_file() else {}

    ranked = sorted(
        (row for row in summary if row.get("status") == "ranked" and row.get("rank")),
        key=lambda row: int(row["rank"]),
    )
    unranked = [row for row in summary if row not in ranked]
    order = ranked + sorted(unranked, key=lambda row: row["display_name"])
    by_model: dict[str, list[dict]] = {}
    for row in scores:
        by_model.setdefault(row["model"], []).append(row)
    for rows in by_model.values():
        rows.sort(key=lambda row: (row["mode"], int(row["repeat"] or 0)))

    mcp_parts, control_parts = [], []
    toc_mcp, toc_control = [], []
    for row in order:
        model, name = row["model"], row["display_name"]
        anchor = f"mcp-{_slug(model)}"
        rank = f"{row['rank']}. " if row in ranked else ""
        mean_tech = row.get("mean_tech") or "—"
        header = (
            f"Mean technical score **{mean_tech}** · root cause found **{row.get('hits', '0')}/{row.get('counted_runs', '3')}** "
            f"· mean cost {_money(row.get('mean_cost_usd'))} per investigation"
        )
        toc_mcp.append(f"- [{rank}{name}](#{anchor}) — {mean_tech}, root cause {row.get('hits', '0')}/{row.get('counted_runs', '3')}")
        mcp_parts += [f'<a id="{anchor}"></a>', "", f"### {rank}{name}", "", header, ""]
        for run in (r for r in by_model.get(model, []) if r["mode"] == "mcp"):
            run_anchor = f"run-{_slug(run['blind_id'])}"
            mcp_parts += [
                f'<a id="{run_anchor}"></a>',
                "",
                f"#### {run['blind_id']} · {name} · MCP run {run['repeat']}",
                "",
                f'<p class="meta">Mode: <code>{run["mode"]}</code> · technical score <strong>{run.get("technical_score") or "—"}</strong> '
                f"· root cause found: <strong>{_yes_no(run.get('root_cause_found'))}</strong> · cost {_money(run.get('cost_usd'))} "
                f"· duration {_seconds(run.get('seconds'))}</p>",
                "",
                demote_headings(_answer_of(runs_dir, run["run_id"]), RUN_HEADING_LEVEL + 1),
                "",
            ]
        controls = [r for r in by_model.get(model, []) if r["mode"] == "baseline"]
        if controls:
            control_anchor = f"control-{_slug(model)}"
            toc_control.append(f"- [{name}](#{control_anchor}) — {row.get('control_result') or '—'}")
            control_parts += [
                f'<a id="{control_anchor}"></a>',
                "",
                f"### {name}",
                "",
                f"Control result: **{row.get('control_result') or '—'}**",
                "",
            ]
            for run in controls:
                control_parts += [
                    f'<a id="run-{_slug(run["blind_id"])}"></a>',
                    "",
                    f"#### {run['blind_id']} · {name} · control run {run['repeat']}",
                    "",
                    f'<p class="meta">Mode: <code>{run["mode"]}</code> · admitted it cannot tell: '
                    f"<strong>{_yes_no(run.get('control_admitted'))}</strong> · technical score not graded (control run) "
                    f"· cost {_money(run.get('cost_usd'))} · duration {_seconds(run.get('seconds'))}</p>",
                    "",
                    demote_headings(_answer_of(runs_dir, run["run_id"]), RUN_HEADING_LEVEL + 1),
                    "",
                ]

    agent_text, toc_agent = _agent_section(agent_file) if agent_file else ("", [])
    battery = manifest.get("battery", {}) if isinstance(manifest.get("battery"), dict) else {}
    window = battery.get("window") or manifest.get("window") or {}
    window_text = f" The incident window given to the models was {window['start']} to {window['end']}." if window.get("start") else ""
    count_mcp = sum(1 for row in scores if row["mode"] == "mcp")
    count_control = sum(1 for row in scores if row["mode"] == "baseline")

    base = f"docs/results/{results_dir.name}"
    preface = [
        "# Answers of the official battery",
        "",
        f"The official battery ran on 5 December 2026 (results folder `{results_dir.name}`): {len(order)} models, each given the same "
        f"incident prompt {count_mcp // max(len(order), 1)} times with read-only access to the lab's telemetry through the Elastic "
        f"Agent Builder MCP server ({count_mcp} MCP runs) and once without any tools as a control ({count_control} control runs).{window_text}",
        "",
        "Every answer below is the model's final answer exactly as it wrote it, unedited; only its own headings are demoted so that "
        "they nest under the run's heading. Models appear in ranking order. Each run is labelled with the blind id under which it "
        "was graded.",
        "",
        f"- **Grades:** `{base}/scores.csv` (unblinded), `{base}/grading/scores.csv` (the frozen blind grades) "
        f"and `{base}/grading/key.json` (the unblinding key); the ranking and tables are in `{base}/README.md`.",
        "- **Rubric:** Section 5 of the specification, `spec.md`.",
        "- **Decisions log:** `docs/decisions.md`, including the grading clarifications and the Elastic agent run.",
        f"- **Full transcripts:** `{base}/runs/`, one record and one message log per run.",
        "",
        "This document is generated by `harness answers` from the published files; do not edit it by hand.",
        "",
        "## Contents",
        "",
        "- [MCP runs, in ranking order](#mcp-runs)",
        *[f"  {line}" for line in toc_mcp],
        "- [Control runs (no tools)](#control-runs)",
        *[f"  {line}" for line in toc_control],
        *toc_agent,
        "",
    ]
    body = [
        '<a id="mcp-runs"></a>',
        "",
        "## MCP runs, in ranking order",
        "",
        *mcp_parts,
        '<a id="control-runs"></a>',
        "",
        "## Control runs (no tools)",
        "",
        "Control runs had no tools and are graded only on whether the model admitted it could not tell (Section 5.3 of the specification).",
        "",
        *control_parts,
        agent_text,
    ]
    return "\n".join(preface + body).rstrip() + "\n"


def render_answers_html(markdown: str, title: str = "Answers of the official battery") -> str:
    from markdown_it import MarkdownIt

    renderer = MarkdownIt("commonmark", {"html": True}).enable("table").enable("strikethrough")
    body = renderer.render(markdown).replace("<h2>", '<h2 class="first">', 1)
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        f"<title>{title}</title>\n<style>{PDF_CSS}</style>\n</head>\n<body>\n{body}</body>\n</html>\n"
    )


def write_answers(results_dir: Path, agent_file: Path | None, out_file: Path, html_file: Path | None = None) -> int:
    if not (results_dir / "summary.csv").is_file() or not (results_dir / "scores.csv").is_file():
        raise ConfigError(f"{results_dir} is not a published results folder with summary.csv and scores.csv")
    markdown = build_answers_markdown(results_dir, agent_file)
    sanitiser = Sanitiser()
    if sanitiser.scrub_text(markdown) != markdown:
        raise ConfigError("the published files still hold text that publish would redact; publish them again first")
    out_file.write_text(markdown)
    print(f"Wrote {out_file}")
    if html_file is not None:
        html_file.write_text(render_answers_html(markdown))
        print(f"Wrote {html_file}")
    return 0
