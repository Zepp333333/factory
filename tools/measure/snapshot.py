"""Writes the metrics record of one commit from the reports the measure targets of the Makefile already wrote.

It reads:

- `junit.xml` from `measure-durations`;
- `coverage.json` and `branches.json` from `measure-coverage`;
- the report of `tools/measure/coupling.py --json`;
- `ruff.json`, `scb-check.json` and `complexipy.json` from `make metrics`, and what each printed for `--version`
  in `ruff.version`, `scb-check.version` and `complexipy.version`.

A report that is missing or unreadable gives `null` for each metric it holds and a warning, never a crash.
A tool of code decay that ran at another version than its `--pin` fails the record, as its numbers would not compare.
It also writes `cognitive_over_15.json` next to the record: the functions over 15 and the maximum of each module.
`docs/architecture/metrics.md` describes the record and each metric, so another project can write the same file.

Usage: `python tools/measure/snapshot.py --measure DIR --coupling FILE --decay DIR [--pin NAME=VERSION]... --out FILE
[--branch NAME] [--project NAME]`, from the repository of the commit.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# The subject GitHub gives the commit of a merged PR, with the head branch of the PR after its owner.
MERGE_SUBJECT = re.compile(r"^Merge pull request #\d+ from [^/\s]+/(\S+)")

# The head branch of every Ticket and Run of the factory starts with this.
AGENT_BRANCH = "factory/"

# The branch whose commits are merges, squashes and pushes rather than the head of one PR.
MAIN = "main"

# The rules of `ruff check --select` that measure code decay, each counted as one metric.
RUFF_RULES = ("C90", "PLR09", "S", "ERA", "PERF", "RET")

# A function whose cognitive complexity is over this goes to `cognitive_over_15.json`.
COGNITIVE_LIMIT = 15


def warn(message: str) -> None:
    print(f"snapshot: {message}", file=sys.stderr)


def read(path: Path, parse: Callable[[Path], dict[str, Any]]) -> dict[str, Any] | None:
    """Returns what `parse` makes of the report at `path`, or `None` with a warning when it is missing or unreadable."""
    try:
        return parse(path)
    except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError, ET.ParseError) as error:
        warn(f"no metrics from {path}: {error}")
        return None


def junit(path: Path) -> dict[str, Any]:
    root = ET.parse(path).getroot()
    times = [float(case.get("time", "0")) for case in root.iter("testcase")]
    return {"count": len(times), "total": round(sum(times), 1), "slowest": round(max(times, default=0.0), 2)}


def coverage(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text())
    totals = data["totals"]
    return {
        "version": data["meta"]["version"],
        "line": round(100 * totals["covered_lines"] / totals["num_statements"], 2),
        "branch": round(100 * totals["covered_branches"] / totals["num_branches"], 2),
    }


def branches(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text())
    return {"no_test": data["branches"] - data["taken"], "one_test": data["taken_by_one_test"]}


def coupling(path: Path) -> dict[str, Any]:
    graph = json.loads(path.read_text())["graph"]
    return {"edges": graph["edges"], "mean_ce": graph["mean_ce"], "modules_ce_10": graph["modules_ce_10"]}


def ruff(path: Path) -> dict[str, Any]:
    counts = dict.fromkeys(RUFF_RULES, 0)
    for rule in json.loads(path.read_text()):
        code = rule["code"]
        for selector in RUFF_RULES:
            if code.startswith(selector) and code[len(selector)].isdigit():
                counts[selector] += rule["count"]
    return counts


def scb_check(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text())
    return {key: round(data[key], 4) for key in ("erosion", "cog_erosion", "verbosity")}


def complexipy(path: Path) -> dict[str, Any]:
    functions = json.loads(path.read_text())
    over = [
        {"path": f["path"], "function": f["function_name"], "line": f["line_start"], "complexity": f["complexity"]}
        for f in sorted(functions, key=lambda f: -f["complexity"])
        if f["complexity"] > COGNITIVE_LIMIT
    ]
    by_module: dict[str, int] = {}
    for f in functions:
        by_module[f["path"]] = max(by_module.get(f["path"], 0), f["complexity"])
    return {
        "over_15": len(over),
        "max": max(by_module.values(), default=0),
        "list": {"threshold": COGNITIVE_LIMIT, "functions": over, "max_by_module": dict(sorted(by_module.items()))},
    }


def version(path: Path) -> dict[str, Any]:
    """Takes the version from the last word of what `--version` printed, as `ruff 0.17.1` or `0.2.0`."""
    words = path.read_text().split()
    if not words:
        raise ValueError("the tool printed no version")
    return {"version": words[-1]}


def decay_tool(
    decay: Path, tool: str, report: str, parse: Callable[[Path], dict[str, Any]], pins: dict[str, str]
) -> tuple[str | None, dict[str, Any] | None]:
    """Returns the version a tool of code decay ran at and its report, both `None` when either is missing.

    Exits when the tool ran at another version than its pin, whatever its report holds.
    """
    ran = read(decay / f"{tool}.version", version)
    if ran is not None and tool in pins and ran["version"] != pins[tool]:
        sys.exit(f"snapshot: {tool} {ran['version']} ran, but its pin is {pins[tool]}")
    found = read(decay / report, parse)
    if ran is None or found is None:
        return None, None
    return ran["version"], found


def metric(name: str, report: dict[str, Any] | None, key: str, unit: str, better: str) -> dict[str, Any]:
    return {"name": name, "value": None if report is None else report[key], "unit": unit, "better": better}


def metrics(
    measure: Path, coupling_report: Path, decay: Path, pins: dict[str, str]
) -> tuple[dict[str, str | None], dict[str, Any] | None, list[dict[str, Any]]]:
    """Returns the version of each tool, the report of complexipy and every metric of the record in its order."""
    tests = read(measure / "junit.xml", junit)
    cov = read(measure / "coverage.json", coverage)
    branch_map = read(measure / "branches.json", branches)
    imports = read(coupling_report, coupling)
    ruff_version, rules = decay_tool(decay, "ruff", "ruff.json", ruff, pins)
    scb_version, scb = decay_tool(decay, "scb-check", "scb-check.json", scb_check, pins)
    complexipy_version, cognitive = decay_tool(decay, "complexipy", "complexipy.json", complexipy, pins)
    tools = {
        "coverage": None if cov is None else cov["version"],
        "ruff": ruff_version,
        "scb-check": scb_version,
        "complexipy": complexipy_version,
    }
    values = [
        metric("coverage.line_pct", cov, "line", "%", "higher"),
        metric("coverage.branch_pct", cov, "branch", "%", "higher"),
        metric("branches.no_test", branch_map, "no_test", "count", "lower"),
        metric("branches.one_test", branch_map, "one_test", "count", "lower"),
        metric("tests.count", tests, "count", "count", "higher"),
        metric("tests.total_seconds", tests, "total", "s", "lower"),
        metric("tests.slowest_seconds", tests, "slowest", "s", "lower"),
        metric("imports.edges", imports, "edges", "count", "lower"),
        metric("imports.mean_ce", imports, "mean_ce", "ratio", "lower"),
        metric("imports.modules_ce_10", imports, "modules_ce_10", "count", "lower"),
        *(metric(f"ruff.{rule}", rules, rule, "count", "lower") for rule in RUFF_RULES),
        metric("scb.erosion", scb, "erosion", "ratio", "lower"),
        metric("scb.cog_erosion", scb, "cog_erosion", "ratio", "lower"),
        metric("scb.verbosity", scb, "verbosity", "ratio", "lower"),
        metric("complexity.over_15", cognitive, "over_15", "count", "lower"),
        metric("complexity.max", cognitive, "max", "count", "lower"),
    ]
    return tools, cognitive, values


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


def from_branch(branch: str) -> str:
    return "agent" if branch.startswith(AGENT_BRANCH) else "human"


def origin(commit: str, branch: str) -> str | None:
    """Says whether a Run made the commit: `agent`, `human`, or `None` when nothing tells.

    The head of a PR has the branch of the PR.
    A commit on `main` has the head branch of its PR in its subject when a merge commit landed it,
    and otherwise the PR that GitHub knows for it, and none when it was pushed straight to `main`.
    A commit on no branch, as a detached HEAD, tells nothing.
    """
    if not branch:
        warn(f"no origin for {commit}, it is on no branch")
        return None
    if branch != MAIN:
        return from_branch(branch)
    if match := MERGE_SUBJECT.match(git("log", "-1", "--format=%s", commit)):
        return from_branch(match.group(1))
    try:
        heads = subprocess.run(
            ["gh", "api", f"repos/{{owner}}/{{repo}}/commits/{commit}/pulls", "--jq", ".[].head.ref"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
    except (OSError, subprocess.CalledProcessError) as error:
        warn(f"no origin for {commit}, GitHub gave no PR: {error}")
        return None
    return "agent" if any(from_branch(head) == "agent" for head in heads) else "human"


def current_branch() -> str:
    """Returns the head branch of a PR on GitHub Actions, the branch pushed there, or the branch checked out."""
    return os.environ.get("GITHUB_HEAD_REF") or os.environ.get("GITHUB_REF_NAME") or git("branch", "--show-current")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--measure", type=Path, default=Path("build/measure"), help="where the measure targets wrote")
    parser.add_argument("--coupling", type=Path, default=Path("build/metrics/coupling.json"))
    parser.add_argument("--decay", type=Path, default=Path("build/metrics"), help="where the tools of code decay wrote")
    parser.add_argument("--pin", action="append", default=[], help="NAME=VERSION, the version a tool must run at")
    parser.add_argument("--out", type=Path, default=Path("build/metrics/metrics.json"))
    parser.add_argument("--branch", help="the branch of the commit, by default what GitHub Actions or git says")
    parser.add_argument("--project", default="factory")
    args = parser.parse_args()
    commit = git("rev-parse", "HEAD")
    branch = args.branch or current_branch()
    pins = dict(pin.split("=", 1) for pin in args.pin)
    tools, cognitive, values = metrics(args.measure, args.coupling, args.decay, pins)
    at = datetime.fromisoformat(git("log", "-1", "--format=%cI", commit)).astimezone(UTC)
    record = {
        "project": args.project,
        "commit": commit,
        "branch": branch,
        "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "origin": origin(commit, branch),
        "tools": tools,
        "metrics": values,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(record, indent=1) + "\n")
    if cognitive is not None:
        (args.out.parent / "cognitive_over_15.json").write_text(json.dumps(cognitive["list"], indent=1) + "\n")


if __name__ == "__main__":
    main()
