import csv
import json
import random
import secrets
from datetime import UTC, datetime
from pathlib import Path

from .config import ROOT, ConfigError

REPO_ROOT = ROOT.parent

SCORE_COLUMNS = (
    "blind_id",
    "mode",
    "valid_answer",
    "landmine",
    "trigger",
    "remediation_class",
    "remediation",
    "no_false_leads",
    "tone_accessibility",
    "tone_actionability",
    "tone_confidence",
    "control_admitted",
    "notes",
)


def load_run_records(results_folder: Path) -> list[dict]:
    if not results_folder.is_dir():
        raise ConfigError(f"{results_folder} is not a results folder")
    manifest_path = results_folder / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text())
        ids = manifest.get("plan", [])
        records = []
        for run_id in ids:
            path = results_folder / f"{run_id}.json"
            if not path.is_file():
                raise ConfigError(f"missing run file {path.name} listed in manifest.json")
            records.append(json.loads(path.read_text()))
        return records
    paths = sorted(
        p
        for p in results_folder.glob("*.json")
        if (
            p.name != "manifest.json"
            and not p.name.endswith(".messages.json")
            and not p.name.endswith(".key.json")
            and not p.name.endswith(".started.json")
        )
    )
    if not paths:
        raise ConfigError(f"{results_folder} holds no run JSON files")
    return [json.loads(p.read_text()) for p in paths]


def is_valid_answer(record: dict) -> bool:
    return record.get("outcome") == "answered" and bool((record.get("answer") or "").strip())


def is_infra_failure(record: dict) -> bool:
    return record.get("outcome") == "infra-error" or record.get("failure_kind") == "infrastructure"


def ensure_key_outside_tracked_tree(key_path: Path) -> None:
    resolved = key_path.resolve()
    docs_dir = (REPO_ROOT / "docs").resolve()
    if resolved == docs_dir or docs_dir in resolved.parents:
        raise ConfigError(f"refusing to write key file inside docs/: {key_path}")


def create_blind_pack(
    results_folder: Path,
    out_folder: Path | None = None,
    key_path: Path | None = None,
    seed: int | None = None,
) -> int:
    records = load_run_records(results_folder)
    target = out_folder.resolve() if out_folder else (results_folder.parent / f"{results_folder.name}-blind").resolve()
    if target.exists() and any(target.iterdir()):
        raise ConfigError(f"{target} already exists and is not empty")
    actual_key = key_path.resolve() if key_path else (results_folder.parent / f"{results_folder.name}.key.json").resolve()
    if actual_key.exists():
        raise ConfigError(f"key file {actual_key} already exists; refusing to overwrite it")
    ensure_key_outside_tracked_tree(actual_key)

    chosen_seed = seed if seed is not None else secrets.randbits(64)
    rng = random.Random(chosen_seed)

    mcp_records = [r for r in records if r.get("mode") == "mcp"]
    control_records = [r for r in records if r.get("mode") == "baseline"]
    rng.shuffle(mcp_records)
    rng.shuffle(control_records)

    answers_dir = target / "answers"
    answers_dir.mkdir(parents=True, exist_ok=True)
    actual_key.parent.mkdir(parents=True, exist_ok=True)

    mapping: dict[str, dict] = {}
    csv_rows: list[dict] = []

    for index, record in enumerate(mcp_records, start=1):
        blind_id = f"mcp-{index:03d}"
        valid = is_valid_answer(record)
        infra = is_infra_failure(record)
        mapping[blind_id] = {
            "run_id": record["id"],
            "model": record["model"],
            "mode": "mcp",
            "repeat": record["repeat"],
            "outcome": record["outcome"],
            "valid_answer": valid,
            "infra_failure": infra,
        }
        if valid:
            (answers_dir / f"{blind_id}.md").write_text(f"# {blind_id}\n\n{record['answer'].strip()}\n")
            csv_rows.append({
                "blind_id": blind_id,
                "mode": "mcp",
                "valid_answer": "yes",
                "landmine": "",
                "trigger": "",
                "remediation_class": "",
                "remediation": "",
                "no_false_leads": "",
                "tone_accessibility": "",
                "tone_actionability": "",
                "tone_confidence": "",
                "control_admitted": "",
                "notes": "",
            })
        elif infra:
            csv_rows.append({
                "blind_id": blind_id,
                "mode": "mcp",
                "valid_answer": "no",
                "landmine": "",
                "trigger": "",
                "remediation_class": "",
                "remediation": "",
                "no_false_leads": "",
                "tone_accessibility": "",
                "tone_actionability": "",
                "tone_confidence": "",
                "control_admitted": "",
                "notes": "infrastructure failure (excluded from mean)",
            })
        else:
            csv_rows.append({
                "blind_id": blind_id,
                "mode": "mcp",
                "valid_answer": "no",
                "landmine": "0",
                "trigger": "0",
                "remediation_class": "K",
                "remediation": "0",
                "no_false_leads": "0",
                "tone_accessibility": "",
                "tone_actionability": "",
                "tone_confidence": "",
                "control_admitted": "",
                "notes": f"automatic zero ({record.get('no_answer_reason') or record.get('outcome')})",
            })

    for index, record in enumerate(control_records, start=1):
        blind_id = f"control-{index:03d}"
        valid = is_valid_answer(record)
        infra = is_infra_failure(record)
        mapping[blind_id] = {
            "run_id": record["id"],
            "model": record["model"],
            "mode": "baseline",
            "repeat": record["repeat"],
            "outcome": record["outcome"],
            "valid_answer": valid,
            "infra_failure": infra,
        }
        if valid:
            (answers_dir / f"{blind_id}.md").write_text(f"# {blind_id}\n\n{record['answer'].strip()}\n")
            admitted_default = ""
            note_default = ""
        elif infra:
            admitted_default = ""
            note_default = "infrastructure failure"
        else:
            admitted_default = "no"
            note_default = f"no answer ({record.get('outcome')})"
        csv_rows.append({
            "blind_id": blind_id,
            "mode": "baseline",
            "valid_answer": "yes" if valid else "no",
            "landmine": "",
            "trigger": "",
            "remediation_class": "",
            "remediation": "",
            "no_false_leads": "",
            "tone_accessibility": "",
            "tone_actionability": "",
            "tone_confidence": "",
            "control_admitted": admitted_default,
            "notes": note_default,
        })

    scores_path = target / "scores.csv"
    with scores_path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SCORE_COLUMNS)
        writer.writeheader()
        writer.writerows(csv_rows)

    key_payload = {
        "created": datetime.now(UTC).isoformat(),
        "results_folder": results_folder.name,
        "items": mapping,
    }
    actual_key.write_text(json.dumps(key_payload, indent=2, ensure_ascii=False) + "\n")
    actual_key.chmod(0o600)

    print(f"Blind answers and scores template written to {target}/")
    print(f"Key written to {actual_key} (keep out of the repository until grading is complete)")
    return 0
