import argparse
import asyncio
import json
import sys
from pathlib import Path

from .config import ROOT, ConfigError, load_models


def parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="harness", description="Runs the models of the benchmark against the incident.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("models", help="list the models in models.toml")

    check = commands.add_parser("check", help="check that each model answers, calls a tool and reaches the MCP server")
    check.add_argument("models", nargs="+", metavar="MODEL", help="names from models.toml")
    check.add_argument("--skip-mcp", action="store_true", help="leave out the MCP step")

    run = commands.add_parser("run", help="run a battery: every model and mode it lists, in an interleaved order")
    run.add_argument("battery", help="a file in batteries/, by path or by name")
    run.add_argument("--plan", action="store_true", help="only print the order of the runs and the user prompt")
    run.add_argument("--resume", metavar="FOLDER", help="carry on with a battery that stopped, from its results folder")
    run.add_argument("--retry-errors", action="store_true", help="when resuming on the same day and commit, retry remaining infrastructure failures")
    run.add_argument(
        "--allow-modified",
        action="store_true",
        help="start or resume a battery from uncommitted or unknown harness code, for dry runs and tests; recorded in manifest.json",
    )

    mcp = commands.add_parser("mcp", help="list the MCP server's tools, inspect one schema, or call one tool directly")
    mcp.add_argument("tool", nargs="?", help="the tool's name, such as platform_core_list_indices; leave out to list every tool")
    mcp.add_argument("arguments", nargs="?", help="the arguments as a JSON object; leave out to see the tool's input schema")

    blind = commands.add_parser("blind", help="export anonymised answers and a blank scores.csv for blind grading")
    blind.add_argument("results", help="a battery results folder in results/")
    blind.add_argument("--out", metavar="FOLDER", help="where to write the blind answers and scores.csv")
    blind.add_argument("--key", metavar="FILE", help="where to write key.json (kept outside docs/)")
    blind.add_argument("--seed", type=int, help="optional shuffle seed")

    report = commands.add_parser("report", help="validate blind scores, unblind runs and generate tables and ranking.svg")
    report.add_argument("results", help="a battery results folder in results/")
    report.add_argument("--out", metavar="FOLDER", help="where to write the report files")
    report.add_argument("--scores", metavar="FILE", help="completed scores.csv from blind grading")
    report.add_argument("--key", metavar="FILE", help="key.json created by harness blind")

    publish = commands.add_parser("publish", help="export sanitised answers, tables and optional transcripts for publication")
    publish.add_argument("results", help="a battery results folder in results/")
    publish.add_argument("--out", required=True, metavar="FOLDER", help="destination folder for public answers and tables")
    publish.add_argument("--transcripts-out", metavar="FOLDER", help="optional folder for sanitised JSON transcripts")
    publish.add_argument("--scores", metavar="FILE", help="completed scores.csv from blind grading")
    publish.add_argument("--key", metavar="FILE", help="key.json created by harness blind")
    publish.add_argument("--redact", action="append", default=[], metavar="TEXT", help="additional internal string to redact")

    answers = commands.add_parser("answers", help="build ANSWERS.md, every final answer by model in ranking order, from a published results folder")
    answers.add_argument("published", help="a folder written by harness publish, with runs/, summary.csv and scores.csv")
    answers.add_argument("--agent", metavar="FILE", help="a redacted Elastic agent run, written by harness publish-agent, to add out of the ranking")
    answers.add_argument("--out", metavar="FILE", help="where to write the Markdown (default: ANSWERS.md in the published folder)")
    answers.add_argument("--html", metavar="FILE", help="also write a print-ready HTML version, for rendering to PDF")

    agent = commands.add_parser("publish-agent", help="redact exported Elastic agent conversations for publication")
    agent.add_argument("files", nargs="+", metavar="FILE", help="conversation JSON files exported from Agent Builder")
    agent.add_argument("--out", required=True, metavar="FOLDER", help="destination folder for the redacted files")
    agent.add_argument("--redact", action="append", default=[], metavar="TEXT", help="additional internal string to redact")

    return parser.parse_args(argv)


def json_object(text: str | None) -> dict | None:
    if text is None:
        return None
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"the arguments are not valid JSON: {exc}") from None
    if not isinstance(value, dict):
        raise ConfigError("the arguments must be a JSON object, such as '{\"query\": \"memory\"}'")
    return value


def inside(text: str) -> Path:
    path = Path(text)
    if path.parts and path.parts[0] == "harness":
        path = Path(*path.parts[1:])
    return path if path.is_absolute() else ROOT / path


def host_or_inside(text: str) -> Path:
    raw = Path(text)
    if raw.is_absolute():
        return raw
    if raw.parts and raw.parts[0] == "docs":
        return ROOT.parent / raw
    cwd_candidate = Path.cwd() / raw
    if cwd_candidate.exists():
        return cwd_candidate
    return inside(text)


def battery_file(text: str) -> Path:
    path = inside(text)
    if path.is_file():
        return path
    named = ROOT / "batteries" / f"{text}.toml"
    if named.is_file():
        return named
    raise ConfigError(f"no battery {text}; give a file such as harness/batteries/{text}.toml or its name")


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    try:
        if args.command == "mcp":
            from .mcp_call import call_tool

            return asyncio.run(call_tool(args.tool, json_object(args.arguments)))
        if args.command == "blind":
            from .blind import create_blind_pack

            out = host_or_inside(args.out) if args.out else None
            key = host_or_inside(args.key) if args.key else None
            return create_blind_pack(inside(args.results), out_folder=out, key_path=key, seed=args.seed)
        if args.command == "report":
            from .report import generate_report

            out = host_or_inside(args.out) if args.out else None
            scores = host_or_inside(args.scores) if args.scores else None
            key = host_or_inside(args.key) if args.key else None
            return generate_report(inside(args.results), out_folder=out, scores_csv=scores, key_json=key)
        if args.command == "publish":
            from .publish import publish_results

            tx_out = host_or_inside(args.transcripts_out) if args.transcripts_out else None
            scores = host_or_inside(args.scores) if args.scores else None
            key = host_or_inside(args.key) if args.key else None
            return publish_results(
                inside(args.results),
                out_folder=host_or_inside(args.out),
                transcripts_folder=tx_out,
                scores_csv=scores,
                key_json=key,
                redact_terms=args.redact,
            )
        if args.command == "answers":
            from .answers import write_answers

            published = host_or_inside(args.published)
            out = host_or_inside(args.out) if args.out else published / "ANSWERS.md"
            agent_file = host_or_inside(args.agent) if args.agent else None
            html = host_or_inside(args.html) if args.html else None
            return write_answers(published, agent_file, out, html)
        if args.command == "publish-agent":
            from .answers import publish_agent_runs

            return publish_agent_runs([host_or_inside(f) for f in args.files], host_or_inside(args.out), args.redact)
        models = load_models()
        if args.command == "models":
            for entry in models.values():
                prices = entry.prices
                print(
                    f"{entry.name:<24} {entry.provider:<10} {entry.model}  "
                    f"US$ {prices.input}/{prices.output} per million in/out (checked {prices.checked})"
                )
            return 0
        if args.command == "run":
            from .battery import load_battery

            battery = load_battery(battery_file(args.battery), models)
            if args.plan:
                from .run import show_plan

                show_plan(battery)
                return 0
            if args.retry_errors and not args.resume:
                raise ConfigError("--retry-errors only applies with --resume")
            from .run import run_battery

            resume = inside(args.resume) if args.resume else None
            return asyncio.run(run_battery(battery, models, resume, args.retry_errors, allow_modified=args.allow_modified))
        unknown = [name for name in args.models if name not in models]
        if unknown:
            raise ConfigError(f"not in models.toml: {', '.join(unknown)}; known: {', '.join(models)}")
        from .check import run_checks

        return asyncio.run(run_checks([models[name] for name in args.models], args.skip_mcp))
    except ConfigError as exc:
        print(f"harness: {exc}", file=sys.stderr)
        return 2
