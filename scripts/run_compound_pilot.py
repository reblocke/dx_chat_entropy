"""Run from the repository root with uv run --locked --group compound."""

import argparse
import json
import os
import re
from pathlib import Path

from dx_chat_entropy.compound.collect import EFFORTS, collect, load_blocks
from dx_chat_entropy.compound.comparison import load_groups
from dx_chat_entropy.compound.design import PILOT_SHA256, build_manifest, manifest_bytes
from dx_chat_entropy.compound.report import write_report
from dx_chat_entropy.paths import find_repo_root


def component(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", value):
        raise argparse.ArgumentTypeError("Expected a simple model or run identifier.")
    return value


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("manifest", help="Build the 102-prompt JSONL without provider access")
    replay = commands.add_parser("report", help="Regenerate tables and figures offline")
    replay.add_argument("--run-dir", type=Path, required=True)
    for mode in ("smoke", "run"):
        sub = commands.add_parser(mode, help="Synthetic data" if mode == "smoke" else "Paid API")
        sub.add_argument("--run-id", type=component, required=mode == "run", default="smoke")
        sub.add_argument("--repeats", type=int, default=5)
        sub.add_argument("--seed", type=int, default=20261215, help="Schedule and fixture seed")
        if mode == "run":
            sub.add_argument("--model", type=component, required=True)
            sub.add_argument("--reasoning-effort", choices=EFFORTS, help="Fixed for this run")
            sub.add_argument("--max-calls", type=int, required=True, help="Lifetime attempt cap")
    args = parser.parse_args(argv)
    root = find_repo_root()
    rows = build_manifest(root)
    load_groups(root)  # Check analysis settings before any paid collection.
    base = root / "artifacts" / "compound_features"
    if args.command == "manifest":
        base.mkdir(parents=True, exist_ok=True)
        path = base / "prompts.jsonl"
        path.write_bytes(manifest_bytes(rows))
        print(f"{path} • {len(rows)} requests per block • SHA-256 {PILOT_SHA256}")
        return
    if args.command == "report":
        folder = args.run_dir
    else:
        live = args.command == "run"
        if live and (os.getenv("CONFIRM_PAID_RUN") != "1" or not os.getenv("OPENAI_API_KEY")):
            parser.error("Live requests require CONFIRM_PAID_RUN=1 and OPENAI_API_KEY")
        if live and args.model == "synthetic":
            parser.error("The synthetic model name is reserved for smoke tests.")
        model = args.model if live else "synthetic"
        folder = base / model / args.run_id
        planned = len(rows) * args.repeats
        limit = args.max_calls if live else planned
        print(f"{folder} • {planned} planned • {limit} attempts allowed in total", flush=True)
        collect(
            rows,
            folder,
            model=model,
            repeats=args.repeats,
            seed=args.seed,
            live=live,
            max_calls=limit,
            reasoning_effort=args.reasoning_effort if live else None,
        )
    blocks = load_blocks(rows, folder)
    meta = json.loads((folder / "collection.json").read_text(encoding="utf-8"))
    (folder / "prompts.jsonl").write_bytes(manifest_bytes(rows))
    write_report(folder, rows, blocks, meta)
    print(f"Report written to {folder / 'report.md'}")


if __name__ == "__main__":
    main()
