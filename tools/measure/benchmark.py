"""Turns the metrics record of `snapshot.py` into what the `metrics` job of CI stores and shows.

- `split` writes the metrics that improve upward to `higher.json` and those that improve downward to `lower.json`,
  in the custom format of `github-action-benchmark`, which keeps a history of each on `gh-pages` and draws its charts.
  A metric whose value is unknown has no point to draw, so it stays out,
  and a side with no known value gets no file, because `github-action-benchmark` fails on an empty one.
- `summary` prints a Markdown table of each metric next to the last record of `main`,
  which it reads from the `data.js` that `github-action-benchmark` keeps.
  A missing or unreadable history leaves the values of `main` unknown, with a warning, never a crash.

Usage: `python tools/measure/benchmark.py split --record FILE --out DIR`
and `python tools/measure/benchmark.py summary --record FILE --main DATA_JS`.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

UNITS = {"%": " %", "s": " s", "count": "", "ratio": ""}


def warn(message: str) -> None:
    print(f"benchmark: {message}", file=sys.stderr)


def split(record: dict[str, Any], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for better in ("higher", "lower"):
        points = [
            {"name": m["name"], "unit": m["unit"], "value": m["value"]}
            for m in record["metrics"]
            if m["better"] == better and m["value"] is not None
        ]
        if points:
            (out / f"{better}.json").write_text(json.dumps(points, indent=1) + "\n")


def last_of_main(data_js: Path) -> tuple[str | None, dict[str, float]]:
    """Returns the commit and the values of the last record of `main` in every benchmark of `data_js`."""
    try:
        data = json.loads(data_js.read_text().split("=", 1)[1].strip().rstrip(";"))
        commit, values = None, {}
        for entries in data["entries"].values():
            last = entries[-1]
            commit = last["commit"]["id"]
            values.update({bench["name"]: bench["value"] for bench in last["benches"]})
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        warn(f"no record of main in {data_js}: {error}")
        return None, {}
    return commit, values


def with_unit(value: float | None, unit: str) -> str:
    return "unknown" if value is None else f"{value}{UNITS[unit]}"


def change(main: float | None, value: float | None, better: str) -> str:
    if main is None or value is None:
        return "-"
    delta = round(value - main, 2)
    if delta == 0:
        return "0"
    improved = delta > 0 if better == "higher" else delta < 0
    return f"{delta:+g}, {'better' if improved else 'worse'}"


def summary(record: dict[str, Any], data_js: Path) -> str:
    commit, of_main = last_of_main(data_js)
    against = "no record of `main`" if commit is None else f"the last record of `main` at `{commit[:7]}`"
    lines = [
        "### Metrics",
        "",
        f"`{record['commit'][:7]}` next to {against}.",
        "",
        "| Metric | main | this commit | Change |",
        "|---|---|---|---|",
    ]
    for m in record["metrics"]:
        before = of_main.get(m["name"])
        lines.append(
            f"| `{m['name']}` | {with_unit(before, m['unit'])} | {with_unit(m['value'], m['unit'])} "
            f"| {change(before, m['value'], m['better'])} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    split_command = commands.add_parser("split", help="write higher.json and lower.json for github-action-benchmark")
    split_command.add_argument("--record", type=Path, required=True)
    split_command.add_argument("--out", type=Path, required=True)
    summary_command = commands.add_parser("summary", help="print the metrics next to the last record of main")
    summary_command.add_argument("--record", type=Path, required=True)
    summary_command.add_argument("--main", type=Path, required=True, help="the data.js of github-action-benchmark")
    args = parser.parse_args()
    record = json.loads(args.record.read_text())
    if args.command == "split":
        split(record, args.out)
    else:
        print(summary(record, args.main), end="")


if __name__ == "__main__":
    main()
