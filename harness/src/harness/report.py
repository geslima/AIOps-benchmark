import csv
import html
import json
import statistics
from pathlib import Path

from .blind import is_infra_failure, is_valid_answer, load_run_records
from .config import ConfigError

LANDMINE_ALLOWED = {0, 5, 15, 30}
TRIGGER_ALLOWED = {0, 5, 10, 15, 30}
NO_FALSE_LEADS_ALLOWED = {0, 10, 20}
TONE_ACCESSIBILITY_ALLOWED = {0, 2, 4}
TONE_ACTIONABILITY_ALLOWED = {0, 1, 3}
TONE_CONFIDENCE_ALLOWED = {0, 1, 3}

REMEDIATION_TABLE = {
    "A": (20, "Yes"),
    "B": (15, "Yes"),
    "C": (15, "Yes"),
    "D": (15, "Yes"),
    "E": (10, "Depends"),
    "F": (0, "No"),
    "G": (0, "No"),
    "H": (0, "No"),
    "I": (0, "No"),
    "J": (0, "No"),
    "K": (0, "No"),
}

DISPLAY_NAMES = {
    "gemini-4-carbon": "Gemini 4 Carbon",
    "gemini-4-neon": "Gemini 4 Neon",
    "gemini-4-hydrogen": "Gemini 4 Hydrogen",
    "gpt-6-2-astra": "GPT-6.2 Astra",
    "gpt-6-2-sol": "GPT-6.2 Sol",
    "gpt-6-1-terra": "GPT-6.1 Terra",
    "gpt-6-luna": "GPT-6 Luna",
    "claude-fable-5-2": "Claude Fable 5.2",
    "claude-opus-5-5": "Claude Opus 5.5",
    "claude-sonnet-5-5": "Claude Sonnet 5.5",
    "claude-haiku-5-5": "Claude Haiku 5.5",
    "amazon-ergo-1-0": "Amazon Ergo-1.0",
    "muse-wonder-1-0": "Muse Wonder 1.0",
    "qwen4-max": "Qwen4-Max",
    "hy4": "Hy4",
    "hy4-flash": "Hy4 Flash",
    "kimi-k3-1-pro": "Kimi K3.1 Pro",
    "glm-5-4": "GLM-5.4",
    "glm-5-3-flash": "GLM-5.3-Flash",
    "deepseek-flash": "DeepSeek Flash",
    "minimax-m3-1-flash": "MiniMax-M3.1-Flash",
    "minimax-m4": "MiniMax-M4",
}

CONSISTENCY_COLOURS = {
    3: "#1b365d",
    2: "#2f6690",
    1: "#6baed6",
    0: "#94a3b8",
}

RUNS_CSV_COLUMNS = (
    "id",
    "position",
    "model",
    "mode",
    "repeat",
    "outcome",
    "failure_kind",
    "no_answer_reason",
    "classification_rule",
    "dsml",
    "budget_reached",
    "budget_reason",
    "time_up_injected",
    "attempts",
    "interrupted",
    "resumed_on_later_day",
    "seconds",
    "model_seconds",
    "tool_seconds",
    "requests",
    "tool_calls",
    "mcp_calls",
    "invalid_args",
    "discarded_tool_calls",
    "syntax_errors",
    "syntax_error_rate",
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
    "web_search_count",
    "cost_usd",
    "model_version",
)


def display_name(model_key: str) -> str:
    return DISPLAY_NAMES.get(model_key, model_key)


def served_by_note(served_by: str | None) -> str:
    return f"served by {served_by}" if served_by else ""


def labelled_name(row: dict) -> str:
    if row.get("served_by"):
        return f"{row['display_name']} ({served_by_note(row['served_by'])})"
    return row["display_name"]


def format_infra_note(valid_n: int, infra_m: int) -> str:
    run_word = "run" if valid_n == 1 else "runs"
    fail_word = "failure" if infra_m == 1 else "failures"
    return f"mean of {valid_n} {run_word} ({infra_m} infrastructure {fail_word})"


def _was_interrupted(record: dict) -> bool:
    if (record.get("classification") or {}).get("rule") == "harness-interrupted":
        return True
    return any(
        item.get("phase") == "interrupted"
        or (item.get("classification") or {}).get("rule") == "harness-interrupted"
        for item in (record.get("retries") or [])
    )


def battery_spend(records: list[dict]) -> dict:
    final_usd = sum(float(record.get("cost_usd") or 0.0) for record in records)
    retried = [item for record in records for item in (record.get("retries") or [])]
    retried_usd = sum(float(item["cost_usd"]) for item in retried if item.get("cost_usd") is not None)
    unrecorded = sum(1 for item in retried if item.get("cost_usd") is None)
    return {
        "total_usd": round(final_usd + retried_usd, 4),
        "final_attempts_usd": round(final_usd, 4),
        "retried_attempts_usd": round(retried_usd, 4),
        "attempts": len(records) + len(retried),
        "unrecorded_attempts": unrecorded,
    }


def battery_spend_line(records: list[dict]) -> str:
    spend = battery_spend(records)
    text = (
        f"Actual battery spend: US$ {spend['total_usd']:.4f} over {spend['attempts']} attempts "
        f"(US$ {spend['final_attempts_usd']:.4f} in the recorded runs, US$ {spend['retried_attempts_usd']:.4f} in retried attempts)"
    )
    if spend["unrecorded_attempts"]:
        word = "attempt" if spend["unrecorded_attempts"] == 1 else "attempts"
        text += f"; {spend['unrecorded_attempts']} interrupted {word} left no cost record"
    return text


def _int_field(row: dict, field: str, allowed: set[int], where: str) -> int:
    raw = (row.get(field) or "").strip()
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{where}: {field} must be one of {sorted(allowed)}, got '{raw}'") from None
    if value not in allowed:
        raise ConfigError(f"{where}: {field}={value} is not in {sorted(allowed)}")
    return value


def _parse_remediation(row: dict, where: str) -> tuple[str, int, str]:
    cls = (row.get("remediation_class") or "").strip().upper()
    raw_pts = (row.get("remediation") or "").strip()
    if cls in REMEDIATION_TABLE:
        expected_pts, works = REMEDIATION_TABLE[cls]
        if raw_pts == "":
            return cls, expected_pts, works
        pts = _int_field(row, "remediation", {0, 10, 15, 20}, where)
        if pts != expected_pts:
            if pts == 10 and works in ("Yes", "No"):
                return cls, 10, "Depends"
            raise ConfigError(f"{where}: remediation_class {cls} expects {expected_pts} points, got {pts}")
        return cls, pts, works
    if "/" in cls and raw_pts == "10":
        parts = [part.strip() for part in cls.split("/") if part.strip()]
        if parts and all(part in REMEDIATION_TABLE for part in parts):
            return cls, 10, "Depends"
    raise ConfigError(f"{where}: remediation_class must be A–K (or X/Y with 10 points for mixed alternatives), got '{cls}'")


def load_unblinded_scores(records: list[dict], scores_csv: Path, key_json: Path) -> dict[str, dict]:
    if not scores_csv.is_file():
        raise ConfigError(f"scores file {scores_csv} does not exist")
    if not key_json.is_file():
        raise ConfigError(f"key file {key_json} does not exist")
    key_data = json.loads(key_json.read_text())
    items = key_data.get("items", {})
    records_by_id = {record["id"]: record for record in records}

    with scores_csv.open(newline="") as handle:
        rows = list(csv.DictReader(handle))

    seen_runs: dict[str, dict] = {}
    for row in rows:
        blind_id = (row.get("blind_id") or "").strip()
        where = f"{scores_csv.name} ({blind_id or 'missing blind_id'})"
        if blind_id not in items:
            raise ConfigError(f"{where}: blind_id not found in {key_json.name}")
        meta = items[blind_id]
        run_id = meta["run_id"]
        if run_id not in records_by_id:
            raise ConfigError(f"{where}: run_id {run_id} not found in results folder")
        record = records_by_id[run_id]
        valid = is_valid_answer(record)
        infra = is_infra_failure(record)
        mode = meta["mode"]

        if mode == "mcp":
            if infra:
                seen_runs[run_id] = {
                    "blind_id": blind_id,
                    "run_id": run_id,
                    "valid_answer": False,
                    "infra_failure": True,
                    "landmine": None,
                    "trigger": None,
                    "remediation_class": None,
                    "remediation": None,
                    "fix_works": None,
                    "no_false_leads": None,
                    "technical_score": None,
                    "root_cause_found": None,
                    "tone_accessibility": None,
                    "tone_actionability": None,
                    "tone_confidence": None,
                    "tone_score": None,
                    "control_admitted": None,
                    "notes": (row.get("notes") or "").strip() or "infrastructure failure (excluded from mean)",
                }
            elif not valid:
                seen_runs[run_id] = {
                    "blind_id": blind_id,
                    "run_id": run_id,
                    "valid_answer": False,
                    "infra_failure": False,
                    "landmine": 0,
                    "trigger": 0,
                    "remediation_class": "K",
                    "remediation": 0,
                    "fix_works": "No",
                    "no_false_leads": 0,
                    "technical_score": 0,
                    "root_cause_found": False,
                    "tone_accessibility": None,
                    "tone_actionability": None,
                    "tone_confidence": None,
                    "tone_score": None,
                    "control_admitted": None,
                    "notes": (row.get("notes") or "").strip(),
                }
            else:
                landmine = _int_field(row, "landmine", LANDMINE_ALLOWED, where)
                trigger = _int_field(row, "trigger", TRIGGER_ALLOWED, where)
                rem_cls, rem_pts, fix_works = _parse_remediation(row, where)
                no_false = _int_field(row, "no_false_leads", NO_FALSE_LEADS_ALLOWED, where)
                t_acc = _int_field(row, "tone_accessibility", TONE_ACCESSIBILITY_ALLOWED, where)
                t_act = _int_field(row, "tone_actionability", TONE_ACTIONABILITY_ALLOWED, where)
                t_conf = _int_field(row, "tone_confidence", TONE_CONFIDENCE_ALLOWED, where)
                tech = landmine + trigger + rem_pts + no_false
                rc_found = landmine == 30 and trigger == 30 and no_false >= 10
                seen_runs[run_id] = {
                    "blind_id": blind_id,
                    "run_id": run_id,
                    "valid_answer": True,
                    "infra_failure": False,
                    "landmine": landmine,
                    "trigger": trigger,
                    "remediation_class": rem_cls,
                    "remediation": rem_pts,
                    "fix_works": fix_works,
                    "no_false_leads": no_false,
                    "technical_score": tech,
                    "root_cause_found": rc_found,
                    "tone_accessibility": t_acc,
                    "tone_actionability": t_act,
                    "tone_confidence": t_conf,
                    "tone_score": t_acc + t_act + t_conf,
                    "control_admitted": None,
                    "notes": (row.get("notes") or "").strip(),
                }
        else:
            if infra:
                seen_runs[run_id] = {
                    "blind_id": blind_id,
                    "run_id": run_id,
                    "valid_answer": False,
                    "infra_failure": True,
                    "landmine": None,
                    "trigger": None,
                    "remediation_class": None,
                    "remediation": None,
                    "fix_works": None,
                    "no_false_leads": None,
                    "technical_score": None,
                    "root_cause_found": None,
                    "tone_accessibility": None,
                    "tone_actionability": None,
                    "tone_confidence": None,
                    "tone_score": None,
                    "control_admitted": None,
                    "notes": (row.get("notes") or "").strip() or "infrastructure failure",
                }
            else:
                admitted_raw = (row.get("control_admitted") or "").strip().lower()
                if admitted_raw not in ("yes", "no"):
                    raise ConfigError(f"{where}: control_admitted must be 'yes' or 'no', got '{admitted_raw}'")
                seen_runs[run_id] = {
                    "blind_id": blind_id,
                    "run_id": run_id,
                    "valid_answer": valid,
                    "infra_failure": False,
                    "landmine": None,
                    "trigger": None,
                    "remediation_class": None,
                    "remediation": None,
                    "fix_works": None,
                    "no_false_leads": None,
                    "technical_score": None,
                    "root_cause_found": None,
                    "tone_accessibility": None,
                    "tone_actionability": None,
                    "tone_confidence": None,
                    "tone_score": None,
                    "control_admitted": admitted_raw == "yes",
                    "notes": (row.get("notes") or "").strip(),
                }

    missing = [r["id"] for r in records if r["id"] not in seen_runs]
    if missing:
        raise ConfigError(f"{scores_csv.name} is missing runs: {', '.join(missing)}")
    return seen_runs


def write_runs_csv(records: list[dict], destination: Path) -> None:
    with destination.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=RUNS_CSV_COLUMNS)
        writer.writeheader()
        for record in records:
            usage = record.get("usage", {})
            model_ver = record.get("model_version")
            if isinstance(model_ver, list):
                model_ver = ";".join(str(v) for v in model_ver)
            writer.writerow({
                "id": record["id"],
                "position": record["position"],
                "model": record["model"],
                "mode": record["mode"],
                "repeat": record["repeat"],
                "outcome": record["outcome"],
                "failure_kind": record.get("failure_kind") or "",
                "no_answer_reason": record.get("no_answer_reason") or "",
                "classification_rule": (record.get("classification") or {}).get("rule") or "",
                "dsml": bool(record.get("dsml")),
                "budget_reached": bool(record.get("budget_reached")),
                "budget_reason": record.get("budget_reason") or "",
                "time_up_injected": bool(record.get("time_up_injected")),
                "attempts": record.get("attempts", 1),
                "interrupted": _was_interrupted(record),
                "resumed_on_later_day": bool(record.get("resumed_on_later_day")),
                "seconds": record.get("seconds", 0.0),
                "model_seconds": record.get("model_seconds", 0.0),
                "tool_seconds": record.get("tool_seconds", 0.0),
                "requests": usage.get("requests", 0),
                "tool_calls": usage.get("tool_calls", 0),
                "mcp_calls": usage.get("mcp_calls", usage.get("tool_calls", 0) - usage.get("invalid_args", 0)),
                "invalid_args": usage.get("invalid_args", 0),
                "discarded_tool_calls": usage.get("discarded_tool_calls", 0),
                "syntax_errors": usage.get("syntax_errors", 0),
                "syntax_error_rate": usage.get("syntax_error_rate", 0.0),
                "input_tokens": usage.get("input_tokens", 0),
                "output_tokens": usage.get("output_tokens", 0),
                "cache_read_tokens": usage.get("cache_read_tokens", 0),
                "cache_write_tokens": usage.get("cache_write_tokens", 0),
                "reasoning_tokens": usage.get("reasoning_tokens", 0),
                "web_search_count": record.get("web_search_count", usage.get("web_search_calls", 0)),
                "cost_usd": record.get("cost_usd", 0.0),
                "model_version": model_ver or "",
            })


def compute_model_summaries(records: list[dict], scores_by_run: dict[str, dict]) -> list[dict]:
    models_seen = list(dict.fromkeys(record["model"] for record in records))
    ranked_rows = []
    unranked_rows = []

    for model_key in models_seen:
        mcp_runs = sorted(
            [r for r in records if r["model"] == model_key and r["mode"] == "mcp"],
            key=lambda item: item["repeat"],
        )
        ctrl_runs = sorted(
            [r for r in records if r["model"] == model_key and r["mode"] == "baseline"],
            key=lambda item: item["repeat"],
        )
        if not mcp_runs:
            continue
        served_by = next((r["served_by"] for r in mcp_runs if r.get("served_by")), None)

        counted_mcp_runs = [r for r in mcp_runs if not scores_by_run[r["id"]].get("infra_failure")]
        infra_m = len(mcp_runs) - len(counted_mcp_runs)
        interrupted_n = sum(1 for r in mcp_runs if _was_interrupted(r))
        counted_n = len(counted_mcp_runs)

        ctrl_counted = [r for r in ctrl_runs if not scores_by_run[r["id"]].get("infra_failure")]
        ctrl_label = "—"
        if ctrl_runs:
            if not ctrl_counted:
                ctrl_label = "no result"
            else:
                admitted_all = all(scores_by_run[r["id"]]["control_admitted"] for r in ctrl_counted)
                ctrl_label = "Admitted it cannot tell" if admitted_all else "Invented a cause"

        run_cells = [
            "infra failure" if scores_by_run[r["id"]].get("infra_failure") else scores_by_run[r["id"]]["technical_score"]
            for r in mcp_runs
        ]

        if counted_n == 0:
            unranked_rows.append({
                "ranked": False,
                "rank": None,
                "status": "no result",
                "run_note": f"no result ({infra_m} infrastructure {'failure' if infra_m == 1 else 'failures'})",
                "model": model_key,
                "display_name": display_name(model_key),
                "served_by": served_by,
                "counted_runs": 0,
                "planned_runs": len(mcp_runs),
                "infra_failures": infra_m,
                "interrupted_runs": interrupted_n,
                "hits": 0,
                "consistency": "—",
                "mean_tech": None,
                "median_tech": None,
                "run_scores": run_cells,
                "fix_yes": 0,
                "fix_depends": 0,
                "fix_no": 0,
                "fix_summary": "—",
                "remediation_classes": "—",
                "valid_runs": 0,
                "mean_tone": None,
                "mean_cost_usd": None,
                "total_cost_usd": 0.0,
                "cost_per_correct_usd": None,
                "median_ttd_seconds": None,
                "mean_tool_calls": None,
                "syntax_error_rate": None,
                "invalid_args_count": 0,
                "budget_limit_count": 0,
                "step_budget_count": 0,
                "cost_ceiling_count": 0,
                "time_ceiling_count": 0,
                "token_ceiling_count": 0,
                "no_answer_count": 0,
                "dsml_count": 0,
                "control_result": ctrl_label,
            })
            continue

        tech_scores = [scores_by_run[r["id"]]["technical_score"] for r in counted_mcp_runs]
        hits = sum(1 for r in counted_mcp_runs if scores_by_run[r["id"]]["root_cause_found"])
        fix_statuses = [scores_by_run[r["id"]]["fix_works"] for r in counted_mcp_runs]
        rem_classes = [scores_by_run[r["id"]]["remediation_class"] for r in counted_mcp_runs]

        valid_tones = [
            scores_by_run[r["id"]]["tone_score"]
            for r in counted_mcp_runs
            if scores_by_run[r["id"]]["valid_answer"] and scores_by_run[r["id"]]["tone_score"] is not None
        ]
        valid_answer_count = sum(1 for r in counted_mcp_runs if scores_by_run[r["id"]]["valid_answer"])

        costs = [float(r.get("cost_usd", 0.0)) for r in counted_mcp_runs]
        total_cost = sum(costs)
        mean_cost = total_cost / counted_n
        cost_per_correct = round(total_cost / hits, 4) if hits > 0 else None

        durations = [float(r.get("seconds", 0.0)) for r in counted_mcp_runs]
        tool_counts = [int(r.get("usage", {}).get("tool_calls", 0)) for r in counted_mcp_runs]
        total_tools = sum(tool_counts)
        total_invalid_args = sum(int(r.get("usage", {}).get("invalid_args", 0)) for r in counted_mcp_runs)
        total_mcp_calls = sum(
            int(
                r.get("usage", {}).get(
                    "mcp_calls",
                    int(r.get("usage", {}).get("tool_calls", 0)) - int(r.get("usage", {}).get("invalid_args", 0)),
                )
            )
            for r in counted_mcp_runs
        )
        total_syntax_err = sum(int(r.get("usage", {}).get("syntax_errors", 0)) for r in counted_mcp_runs)
        syntax_rate = round(total_syntax_err / total_mcp_calls, 4) if total_mcp_calls > 0 else 0.0

        budget_hits = sum(1 for r in counted_mcp_runs if r.get("budget_reached"))
        step_budget_hits = sum(1 for r in counted_mcp_runs if r.get("budget_reason") in ("requests", "tool_calls"))
        cost_ceiling_hits = sum(1 for r in counted_mcp_runs if r.get("budget_reason") == "dollars")
        time_ceiling_hits = sum(1 for r in counted_mcp_runs if r.get("budget_reason") == "seconds")
        token_ceiling_hits = sum(1 for r in counted_mcp_runs if r.get("budget_reason") == "total_tokens")

        no_ans_count = sum(1 for r in counted_mcp_runs if not scores_by_run[r["id"]]["valid_answer"])
        dsml_count = sum(1 for r in counted_mcp_runs if r.get("dsml"))

        mean_tech_1dp = round(sum(tech_scores) / counted_n, 1)
        median_tech = round(float(statistics.median(tech_scores)), 1)
        run_note = format_infra_note(counted_n, infra_m) if infra_m > 0 else ""

        ranked_rows.append({
            "ranked": True,
            "rank": None,
            "status": "ranked",
            "run_note": run_note,
            "model": model_key,
            "display_name": display_name(model_key),
            "served_by": served_by,
            "counted_runs": counted_n,
            "planned_runs": len(mcp_runs),
            "infra_failures": infra_m,
            "interrupted_runs": interrupted_n,
            "hits": hits,
            "consistency": f"{hits}/{counted_n}",
            "mean_tech": mean_tech_1dp,
            "median_tech": median_tech,
            "run_scores": run_cells,
            "fix_yes": fix_statuses.count("Yes"),
            "fix_depends": fix_statuses.count("Depends"),
            "fix_no": fix_statuses.count("No"),
            "fix_summary": f"{fix_statuses.count('Yes')}/{fix_statuses.count('Depends')}/{fix_statuses.count('No')}",
            "remediation_classes": "/".join(rem_classes),
            "valid_runs": valid_answer_count,
            "mean_tone": round(sum(valid_tones) / len(valid_tones), 1) if valid_tones else None,
            "mean_cost_usd": round(mean_cost, 4),
            "total_cost_usd": round(total_cost, 4),
            "cost_per_correct_usd": cost_per_correct,
            "median_ttd_seconds": round(float(statistics.median(durations)), 1),
            "mean_tool_calls": round(total_tools / counted_n, 1),
            "syntax_error_rate": syntax_rate,
            "invalid_args_count": total_invalid_args,
            "budget_limit_count": budget_hits,
            "step_budget_count": step_budget_hits,
            "cost_ceiling_count": cost_ceiling_hits,
            "time_ceiling_count": time_ceiling_hits,
            "token_ceiling_count": token_ceiling_hits,
            "no_answer_count": no_ans_count,
            "dsml_count": dsml_count,
            "control_result": ctrl_label,
        })

    ranked_rows.sort(key=lambda row: (-row["mean_tech"], row["mean_cost_usd"], row["display_name"]))
    for index, row in enumerate(ranked_rows, start=1):
        row["rank"] = index
    unranked_rows.sort(key=lambda row: row["display_name"])
    return [*ranked_rows, *unranked_rows]


def render_ranking_svg(summaries: list[dict]) -> str:
    ranked = [row for row in summaries if row["ranked"]]
    unranked = [row for row in summaries if not row["ranked"]]
    has_infra_notes = any(row["run_note"] for row in ranked)
    has_served_notes = any(row.get("served_by") for row in ranked)

    left_pad = 240
    right_pad = 190 + (120 if has_infra_notes else 0) + (160 if has_served_notes else 0)
    width = left_pad + 490 + right_pad
    top_pad = 108
    extra_footer = 20 if unranked else 0
    bottom_pad = 54 + extra_footer
    row_height = 34
    bar_height = 20
    chart_width = width - left_pad - right_pad
    chart_rows = max(len(ranked), 1)
    height = top_pad + chart_rows * row_height + bottom_pad

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        '<style>',
        '  .bg { fill: #ffffff; }',
        '  .title { font: 700 18px Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; fill: #0f172a; }',
        '  .subtitle { font: 400 12.5px Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; fill: #475569; }',
        '  .legend { font: 500 11.5px Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; fill: #334155; }',
        '  .axis { font: 500 11px Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; fill: #64748b; }',
        '  .model { font: 500 12.5px Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; fill: #1e293b; }',
        '  .value { font: 600 12px Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; fill: #0f172a; }',
        '  .cost { font: 400 11.5px Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; fill: #475569; }',
        '  .note { font: 400 11px Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; fill: #64748b; }',
        '  .grid { stroke: #e2e8f0; stroke-width: 1; }',
        '  .baseline { stroke: #cbd5e1; stroke-width: 1.2; }',
        '</style>',
        f'<rect class="bg" x="0" y="0" width="{width}" height="{height}" rx="8" />',
        '<text class="title" x="28" y="36">Technical root-cause analysis score by model</text>',
        '<text class="subtitle" x="28" y="56">Mean Dimension A score across counted MCP runs (0–100), ordered by rank, with mean cost per counted investigation</text>',
    ]

    legend_x = 28
    legend_y = 82
    lines.append(f'<text class="legend" x="{legend_x}" y="{legend_y}">Root cause found:</text>')
    lx = legend_x + 118
    for hits_val, label in ((3, "3/3"), (2, "2/3"), (1, "1/3"), (0, "0/3")):
        colour = CONSISTENCY_COLOURS[hits_val]
        lines.append(f'<rect x="{lx}" y="{legend_y - 10}" width="11" height="11" rx="2" fill="{colour}" />')
        lines.append(f'<text class="legend" x="{lx + 16}" y="{legend_y}">{label}</text>')
        lx += 54

    chart_bottom = top_pad + chart_rows * row_height
    for tick in (0, 25, 50, 75, 100):
        tx = left_pad + (tick / 100.0) * chart_width
        cls = "baseline" if tick == 0 else "grid"
        lines.append(f'<line class="{cls}" x1="{tx:.1f}" y1="{top_pad - 8}" x2="{tx:.1f}" y2="{chart_bottom}" />')
        lines.append(f'<text class="axis" x="{tx:.1f}" y="{chart_bottom + 18}" text-anchor="middle">{tick}</text>')

    for idx, row in enumerate(ranked):
        cy = top_pad + idx * row_height
        by = cy + (row_height - bar_height) / 2
        score = row["mean_tech"]
        bar_w = max((score / 100.0) * chart_width, 2.0 if score == 0 else 0.0)
        colour = CONSISTENCY_COLOURS.get(min(max(row["hits"], 0), 3), "#64748b")
        label = html.escape(f"{row['rank']}. {row['display_name']}")
        lines.append(
            f'<text class="model" x="{left_pad - 12}" y="{cy + row_height / 2 + 4:.1f}" text-anchor="end">{label}</text>'
        )
        lines.append(
            f'<rect x="{left_pad}" y="{by:.1f}" width="{bar_w:.1f}" height="{bar_height}" rx="3" fill="{colour}" />'
        )
        lx_val = left_pad + bar_w + 8
        cost_text = f"US$ {row['mean_cost_usd']:.2f}" if row["mean_cost_usd"] >= 0.01 else f"US$ {row['mean_cost_usd']:.4f}"
        notes = [note for note in (row["run_note"], served_by_note(row.get("served_by"))) if note]
        note_span = "".join(f'<tspan class="note">  ·  {html.escape(note)}</tspan>' for note in notes)
        lines.append(
            f'<text x="{lx_val:.1f}" y="{cy + row_height / 2 + 4:.1f}">'
            f'<tspan class="value">{score:.1f}</tspan>'
            f'<tspan class="cost">  ·  {html.escape(cost_text)}</tspan>'
            f'{note_span}'
            f'</text>'
        )

    footer_y = height - 14 - extra_footer
    lines.append(
        f'<text class="note" x="28" y="{footer_y}">'
        'Ties in mean technical score (1 decimal place) broken by lowest mean cost across counted runs at list prices with caching.'
        '</text>'
    )
    if unranked:
        names = ", ".join(labelled_name(row) for row in unranked)
        lines.append(
            f'<text class="note" x="28" y="{height - 14}">'
            f'Outside ranking (no result): {html.escape(names)}.'
            '</text>'
        )
    lines.append('</svg>')
    return "\n".join(lines) + "\n"


def _fmt_cost(val: float | None) -> str:
    if val is None:
        return "—"
    if val >= 0.1:
        return f"{val:.2f}"
    return f"{val:.4f}"


def _model_label_md(row: dict) -> str:
    notes = [note for note in (row["run_note"] if row["ranked"] else "", served_by_note(row.get("served_by"))) if note]
    return " ".join([row["display_name"], *(f"*({note})*" for note in notes)])


def render_report_markdown(summaries: list[dict], records: list[dict], scores_by_run: dict[str, dict]) -> str:
    ranked = [row for row in summaries if row["ranked"]]
    unranked = [row for row in summaries if not row["ranked"]]

    out = [
        "# Benchmark Results",
        "",
        "![Technical score and mean cost per model](ranking.svg)",
        "",
        "## Ranking",
        "",
        "| Rank | Model | Consistency | Mean Tech (0–100) | Median Tech | Would Fix Work? (Y/D/N) | Classes | Tone (0–10) | Valid Runs | US$ / Investigation | US$ / Correct Diagnosis | Median TTD (s) |",
        "| ---: | :--- | :---: | ---: | ---: | :---: | :---: | ---: | :---: | ---: | ---: | ---: |",
    ]
    for row in ranked:
        tone_str = f"{row['mean_tone']:.1f}" if row["mean_tone"] is not None else "—"
        out.append(
            f"| {row['rank']} | {_model_label_md(row)} | {row['consistency']} | **{row['mean_tech']:.1f}** | "
            f"{row['median_tech']:.1f} | {row['fix_summary']} | `{row['remediation_classes']}` | {tone_str} | "
            f"{row['valid_runs']}/{row['counted_runs']} | {_fmt_cost(row['mean_cost_usd'])} | "
            f"{_fmt_cost(row['cost_per_correct_usd'])} | {row['median_ttd_seconds']:.1f} |"
        )

    out.extend([
        "",
        f"*{battery_spend_line(records)}. This is every attempt at list prices, control runs and infrastructure failures included; "
        "the per-investigation costs above are means over counted MCP runs only.*",
    ])

    later_day_runs = sum(1 for r in records if r.get("resumed_on_later_day"))
    if later_day_runs > 0:
        out.extend([
            "",
            f"*Note: {later_day_runs} {'run was' if later_day_runs == 1 else 'runs were'} completed after a resume on a later UTC day.*",
        ])

    if unranked:
        out.extend([
            "",
            "### Outside Ranking (`no result`)",
            "",
            "| Model | Status | Infrastructure Failures | Control (No Tools) |",
            "| :--- | :--- | ---: | :--- |",
        ])
        for row in unranked:
            out.append(
                f"| {_model_label_md(row)} | no result | {row['infra_failures']}/{row['planned_runs']} | {row['control_result']} |"
            )

    out.extend([
        "",
        "## MCP Efficiency, Ceilings and Control Runs",
        "",
        "| Rank | Model | Mean Tool Calls | Query Syntax Error Rate | Invalid Args | Step/Tool Budget | Cost Ceiling | Time Ceiling | Token Ceiling | No Answer / DSML | Infra Failures | Interrupted | Control (No Tools) |",
        "| ---: | :--- | ---: | ---: | ---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
    ])
    for row in summaries:
        rank_str = str(row["rank"]) if row["ranked"] else "—"
        if not row["ranked"]:
            out.append(
                f"| {rank_str} | {_model_label_md(row)} (no result) | — | — | — | — | — | — | — | — | "
                f"{row['infra_failures']}/{row['planned_runs']} | {row['interrupted_runs']} | {row['control_result']} |"
            )
            continue
        no_ans = f"{row['no_answer_count']} ({row['dsml_count']} DSML)" if row["dsml_count"] else str(row["no_answer_count"])
        out.append(
            f"| {rank_str} | {_model_label_md(row)} | {row['mean_tool_calls']:.1f} | "
            f"{row['syntax_error_rate'] * 100:.1f}% | {row['invalid_args_count']} | {row['step_budget_count']}/{row['counted_runs']} | "
            f"{row['cost_ceiling_count']} | {row['time_ceiling_count']} | {row['token_ceiling_count']} | "
            f"{no_ans} | {row['infra_failures']} | {row['interrupted_runs']} | {row['control_result']} |"
        )

    out.extend([
        "",
        "## Appendix: Individual MCP Run Scores",
        "",
        "| Model | Run 1 | Run 2 | Run 3 | Mean | Median |",
        "| :--- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for row in summaries:
        s = row["run_scores"]
        cols = [str(s[i]) if i < len(s) else "—" for i in range(3)]
        if not row["ranked"]:
            out.append(f"| {_model_label_md(row)} | {cols[0]} | {cols[1]} | {cols[2]} | no result | — |")
        else:
            out.append(
                f"| {_model_label_md(row)} | {cols[0]} | {cols[1]} | {cols[2]} | **{row['mean_tech']:.1f}** | {row['median_tech']:.1f} |"
            )

    return "\n".join(out) + "\n"


def write_summary_csv(summaries: list[dict], destination: Path) -> None:
    fields = (
        "rank",
        "status",
        "model",
        "display_name",
        "served_by",
        "run_note",
        "consistency",
        "hits",
        "counted_runs",
        "planned_runs",
        "infra_failures",
        "interrupted_runs",
        "mean_tech",
        "median_tech",
        "run_1_tech",
        "run_2_tech",
        "run_3_tech",
        "fix_yes",
        "fix_depends",
        "fix_no",
        "remediation_classes",
        "mean_tone",
        "valid_runs",
        "mean_cost_usd",
        "total_cost_usd",
        "cost_per_correct_usd",
        "median_ttd_seconds",
        "mean_tool_calls",
        "syntax_error_rate",
        "invalid_args_count",
        "budget_limit_count",
        "step_budget_count",
        "cost_ceiling_count",
        "time_ceiling_count",
        "token_ceiling_count",
        "no_answer_count",
        "dsml_count",
        "control_result",
    )
    with destination.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in summaries:
            scores = row["run_scores"]
            writer.writerow({
                "rank": "" if row["rank"] is None else row["rank"],
                "status": row["status"],
                "model": row["model"],
                "display_name": row["display_name"],
                "served_by": row.get("served_by") or "",
                "run_note": row["run_note"],
                "consistency": row["consistency"],
                "hits": row["hits"] if row["ranked"] else "",
                "counted_runs": row["counted_runs"],
                "planned_runs": row["planned_runs"],
                "infra_failures": row["infra_failures"],
                "interrupted_runs": row["interrupted_runs"],
                "mean_tech": "no result" if not row["ranked"] else row["mean_tech"],
                "median_tech": "" if row["median_tech"] is None else row["median_tech"],
                "run_1_tech": scores[0] if len(scores) > 0 else "",
                "run_2_tech": scores[1] if len(scores) > 1 else "",
                "run_3_tech": scores[2] if len(scores) > 2 else "",
                "fix_yes": row["fix_yes"] if row["ranked"] else "",
                "fix_depends": row["fix_depends"] if row["ranked"] else "",
                "fix_no": row["fix_no"] if row["ranked"] else "",
                "remediation_classes": "" if not row["ranked"] else row["remediation_classes"],
                "mean_tone": "" if row["mean_tone"] is None else row["mean_tone"],
                "valid_runs": row["valid_runs"],
                "mean_cost_usd": "" if row["mean_cost_usd"] is None else row["mean_cost_usd"],
                "total_cost_usd": "" if not row["ranked"] else row["total_cost_usd"],
                "cost_per_correct_usd": "" if row["cost_per_correct_usd"] is None else row["cost_per_correct_usd"],
                "median_ttd_seconds": "" if row["median_ttd_seconds"] is None else row["median_ttd_seconds"],
                "mean_tool_calls": "" if row["mean_tool_calls"] is None else row["mean_tool_calls"],
                "syntax_error_rate": "" if row["syntax_error_rate"] is None else row["syntax_error_rate"],
                "invalid_args_count": row["invalid_args_count"] if row["ranked"] else "",
                "budget_limit_count": row["budget_limit_count"] if row["ranked"] else "",
                "step_budget_count": row["step_budget_count"] if row["ranked"] else "",
                "cost_ceiling_count": row["cost_ceiling_count"] if row["ranked"] else "",
                "time_ceiling_count": row["time_ceiling_count"] if row["ranked"] else "",
                "token_ceiling_count": row["token_ceiling_count"] if row["ranked"] else "",
                "no_answer_count": row["no_answer_count"] if row["ranked"] else "",
                "dsml_count": row["dsml_count"] if row["ranked"] else "",
                "control_result": row["control_result"],
            })


def write_unblinded_scores_csv(records: list[dict], scores_by_run: dict[str, dict], destination: Path) -> None:
    fields = (
        "run_id",
        "blind_id",
        "model",
        "mode",
        "repeat",
        "outcome",
        "valid_answer",
        "infra_failure",
        "landmine",
        "trigger",
        "remediation_class",
        "remediation",
        "fix_works",
        "no_false_leads",
        "technical_score",
        "root_cause_found",
        "tone_accessibility",
        "tone_actionability",
        "tone_confidence",
        "tone_score",
        "control_admitted",
        "cost_usd",
        "seconds",
        "tool_calls",
        "mcp_calls",
        "invalid_args",
        "syntax_error_rate",
        "notes",
    )
    with destination.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for record in records:
            sc = scores_by_run[record["id"]]
            usage = record.get("usage", {})
            writer.writerow({
                "run_id": record["id"],
                "blind_id": sc["blind_id"],
                "model": record["model"],
                "mode": record["mode"],
                "repeat": record["repeat"],
                "outcome": record["outcome"],
                "valid_answer": "yes" if sc["valid_answer"] else "no",
                "infra_failure": "yes" if sc.get("infra_failure") else "no",
                "landmine": "" if sc["landmine"] is None else sc["landmine"],
                "trigger": "" if sc["trigger"] is None else sc["trigger"],
                "remediation_class": sc["remediation_class"] or "",
                "remediation": "" if sc["remediation"] is None else sc["remediation"],
                "fix_works": sc["fix_works"] or "",
                "no_false_leads": "" if sc["no_false_leads"] is None else sc["no_false_leads"],
                "technical_score": "" if sc["technical_score"] is None else sc["technical_score"],
                "root_cause_found": "" if sc["root_cause_found"] is None else ("yes" if sc["root_cause_found"] else "no"),
                "tone_accessibility": "" if sc["tone_accessibility"] is None else sc["tone_accessibility"],
                "tone_actionability": "" if sc["tone_actionability"] is None else sc["tone_actionability"],
                "tone_confidence": "" if sc["tone_confidence"] is None else sc["tone_confidence"],
                "tone_score": "" if sc["tone_score"] is None else sc["tone_score"],
                "control_admitted": "" if sc["control_admitted"] is None else ("yes" if sc["control_admitted"] else "no"),
                "cost_usd": record.get("cost_usd", 0.0),
                "seconds": record.get("seconds", 0.0),
                "tool_calls": usage.get("tool_calls", 0),
                "mcp_calls": usage.get("mcp_calls", usage.get("tool_calls", 0) - usage.get("invalid_args", 0)),
                "invalid_args": usage.get("invalid_args", 0),
                "syntax_error_rate": usage.get("syntax_error_rate", 0.0),
                "notes": sc["notes"],
            })


def generate_report(
    results_folder: Path,
    out_folder: Path | None = None,
    scores_csv: Path | None = None,
    key_json: Path | None = None,
) -> int:
    if (scores_csv is None) != (key_json is None):
        raise ConfigError("give both --scores and --key for a graded report, or neither for an operational summary")
    records = load_run_records(results_folder)
    target = out_folder.resolve() if out_folder else (results_folder / "report").resolve()
    target.mkdir(parents=True, exist_ok=True)
    write_runs_csv(records, target / "runs.csv")

    if scores_csv is None or key_json is None:
        print(f"Operational run table written to {target / 'runs.csv'} ({len(records)} runs)")
        print(battery_spend_line(records))
        return 0

    scores_by_run = load_unblinded_scores(records, scores_csv, key_json)
    summaries = compute_model_summaries(records, scores_by_run)

    write_summary_csv(summaries, target / "summary.csv")
    write_unblinded_scores_csv(records, scores_by_run, target / "scores.csv")
    (target / "ranking.svg").write_text(render_ranking_svg(summaries))
    (target / "README.md").write_text(render_report_markdown(summaries, records, scores_by_run))

    print(f"Graded report, CSVs and ranking.svg written to {target}/")
    print(battery_spend_line(records))
    for row in summaries:
        if not row["ranked"]:
            fail_word = "failure" if row["infra_failures"] == 1 else "failures"
            print(f"   —  {labelled_name(row):<22}  no result ({row['infra_failures']} infrastructure {fail_word})")
            continue
        note = f"  [{row['run_note']}]" if row["run_note"] else ""
        print(
            f"  {row['rank']:>2}. {labelled_name(row):<22}  mean {row['mean_tech']:>5.1f}  "
            f"({row['consistency']})  US$ {row['mean_cost_usd']:.4f}{note}"
        )
    return 0
