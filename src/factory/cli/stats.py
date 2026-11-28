"""`factory stats` compares Runs and variants on their metrics, and with `--append` keeps the history of Runs."""

import argparse
import json
import sys
from pathlib import Path

from factory.journal.journal import Journal
from factory.views.metrics import run_metrics
from factory.views.stats import GROUPS, render, report
from factory.wiring import Machine


def add_parser(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    stats = commands.add_parser("stats", help="compare Runs and variants on their metrics")
    stats.add_argument("run_ids", nargs="*", metavar="run")
    stats.add_argument("--by", choices=sorted(GROUPS), help="group Attempts and Tickets by a fingerprint field")
    stats.add_argument("--stage", help="show only this Stage")
    stats.add_argument("--json", action="store_true", help="print the data as JSON")
    stats.add_argument(
        "--append",
        type=Path,
        metavar="FILE",
        help="append one JSON line per finished Run that FILE does not hold yet, of every Run without run ids",
    )
    stats.set_defaults(command=command)


def command(args: argparse.Namespace, machine: Machine) -> int:
    if args.append is None and not args.run_ids:
        print("factory: stats needs a Run, or --append FILE", file=sys.stderr)
        return 2
    journal = Journal(machine.journal_path, machine.clock)
    try:
        missing = [run_id for run_id in args.run_ids if journal.run(run_id) is None]
        if missing:
            print(f"factory: no Run {', '.join(missing)}", file=sys.stderr)
            return 2
        if args.append is not None:
            return _append(journal, args.run_ids or journal.run_ids(), args.append)
        runs = [run_metrics(run_id, journal.events(run_id)) for run_id in args.run_ids]
    finally:
        journal.close()
    data = report(runs, args.by, args.stage)
    print(json.dumps(data, indent=2) if args.json else "\n".join(render(data)))
    return 0


def _append(journal: Journal, run_ids: list[str], path: Path) -> int:
    """Appends to `path` the record of each finished Run of `run_ids` that it does not hold, as `stats --json` has it.

    A Run that works or was orphaned has no `finished_at` yet, and it lands with the backfill after it finishes.
    """
    lines = path.read_text().splitlines() if path.exists() else []
    try:
        held = {json.loads(line)["run"] for line in lines if line.strip()}
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        print(f"factory: {path} holds a line that is not the record of a Run: {error}", file=sys.stderr)
        return 2
    finished = [
        run_id
        for run_id in run_ids
        if run_id not in held and (run := journal.run(run_id)) is not None and run.finished_at is not None
    ]
    records = report([run_metrics(run_id, journal.events(run_id)) for run_id in finished])["runs"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as file:
        for record in records:
            file.write(json.dumps(record) + "\n")
    print(f"factory: appended {len(records)} Run{'' if len(records) == 1 else 's'} to {path}")
    return 0
