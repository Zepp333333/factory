"""`snapshot.py` writes the metrics record of a commit, and `coupling.py --json` agrees with its Markdown."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).parent.parent
MEASURE = REPO / "tools" / "measure"

JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="3" time="9.0">
<testcase classname="tests.test_a" name="test_one" time="1.25"/>
<testcase classname="tests.test_a" name="test_two" time="0.5"/>
<testcase classname="tests.test_b" name="test_three" time="3.004"/>
</testsuite></testsuites>
"""

COVERAGE = {
    "meta": {"version": "7.17.0"},
    "totals": {"num_statements": 200, "covered_lines": 190, "num_branches": 80, "covered_branches": 60},
}

BRANCHES = {"branches": 80, "taken": 62, "taken_by_one_test": 9}

COUPLING = {"graph": {"edges": 557, "mean_ce": 6.19, "modules_ce_10": 20}}

RUFF = [
    {"code": "S101", "name": "assert", "count": 3},
    {"code": "S603", "name": "subprocess-without-shell-equals-true", "count": 2},
    {"code": "PLR0913", "name": "too-many-arguments", "count": 4},
    {"code": "C901", "name": "complex-structure", "count": 1},
    {"code": "RET505", "name": "superfluous-else-return", "count": 5},
]

SCB_CHECK = {"verbosity": 0.020650426, "erosion": 0.335784281, "cog_erosion": 0.508193789, "files_scanned": 2}


def function(path: str, name: str, complexity: int) -> dict[str, Any]:
    return {"complexity": complexity, "path": path, "function_name": name, "line_start": 1, "line_end": 9}


COMPLEXIPY = [
    function("src/factory/a.py", "Run::start", 16),
    function("src/factory/a.py", "helper", 3),
    function("src/factory/b.py", "edge", 15),
    function("src/factory/b.py", "waits", 20),
]

VERSIONS = {"ruff": "ruff 0.17.1", "scb-check": "0.2.0", "complexipy": "complexipy 9.0.0"}

PINS = ["--pin", "ruff=0.17.1", "--pin", "scb-check=0.2.0", "--pin", "complexipy=9.0.0"]


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with one commit and the reports of every measure target in `build/`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    commit(repo, "Start")
    measure = repo / "build" / "measure"
    measure.mkdir(parents=True)
    (measure / "junit.xml").write_text(JUNIT)
    (measure / "coverage.json").write_text(json.dumps(COVERAGE))
    (measure / "branches.json").write_text(json.dumps(BRANCHES))
    (repo / "build" / "coupling.json").write_text(json.dumps(COUPLING))
    decay = repo / "build" / "metrics"
    decay.mkdir()
    (decay / "ruff.json").write_text(json.dumps(RUFF))
    (decay / "scb-check.json").write_text(json.dumps(SCB_CHECK))
    (decay / "complexipy.json").write_text(json.dumps(COMPLEXIPY))
    for tool, version in VERSIONS.items():
        (decay / f"{tool}.version").write_text(version + "\n")
    return repo


def commit(repo: Path, subject: str) -> None:
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", subject)


def fake_gh(tmp_path: Path, script: str) -> dict[str, str]:
    """Returns an environment whose `gh` runs `script` in a shell, with no GitHub Actions variables."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(f"#!/bin/sh\n{script}\n")
    gh.chmod(0o755)
    path = f"{bin_dir}:{os.environ['PATH']}"
    return {"PATH": path, "HOME": str(tmp_path)}


def run_snapshot(repo: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(MEASURE / "snapshot.py"),
            "--measure",
            "build/measure",
            "--coupling",
            "build/coupling.json",
            "--decay",
            "build/metrics",
            *PINS,
        ]
        + ["--out", "build/metrics/metrics.json", *args],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
    )


def snapshot(repo: Path, env: dict[str, str], *args: str) -> tuple[dict[str, Any], str]:
    result = run_snapshot(repo, env, *args)
    assert result.returncode == 0, result.stderr
    return json.loads((repo / "build" / "metrics" / "metrics.json").read_text()), result.stderr


def values(record: dict[str, Any]) -> dict[str, Any]:
    return {m["name"]: m["value"] for m in record["metrics"]}


def test_snapshot_writes_every_metric_from_the_reports_of_its_commit(repo: Path, tmp_path: Path) -> None:
    record, _ = snapshot(repo, fake_gh(tmp_path, "exit 1"), "--branch", "feature")

    assert record["project"] == "factory"
    assert record["commit"] == git(repo, "rev-parse", "HEAD")
    assert record["branch"] == "feature"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", record["at"])
    assert record["tools"] == {"coverage": "7.17.0", "ruff": "0.17.1", "scb-check": "0.2.0", "complexipy": "9.0.0"}
    assert values(record) == {
        "coverage.line_pct": 95.0,
        "coverage.branch_pct": 75.0,
        "branches.no_test": 18,
        "branches.one_test": 9,
        "tests.count": 3,
        "tests.total_seconds": 4.8,
        "tests.slowest_seconds": 3.0,
        "imports.edges": 557,
        "imports.mean_ce": 6.19,
        "imports.modules_ce_10": 20,
        "ruff.C90": 1,
        "ruff.PLR09": 4,
        "ruff.S": 5,
        "ruff.ERA": 0,
        "ruff.PERF": 0,
        "ruff.RET": 5,
        "scb.erosion": 0.3358,
        "scb.cog_erosion": 0.5082,
        "scb.verbosity": 0.0207,
        "complexity.over_15": 2,
        "complexity.max": 20,
    }
    better = {m["name"]: m["better"] for m in record["metrics"]}
    assert better["coverage.line_pct"] == "higher"
    assert better["imports.edges"] == "lower"


def test_the_page_catalog_names_every_metric_of_the_record_in_one_of_its_groups(repo: Path, tmp_path: Path) -> None:
    record, _ = snapshot(repo, fake_gh(tmp_path, "exit 1"), "--branch", "feature")
    catalog = json.loads((MEASURE / "pages" / "catalog.json").read_text())

    groups = {group["id"] for group in catalog["groups"]}
    assert set(catalog["metrics"]) == {m["name"] for m in record["metrics"]}
    for spec in catalog["metrics"].values():
        assert spec["group"] in groups
        assert spec["format"] in {"percent", "share", "seconds", "decimal", "count"}
        assert spec["title"] and spec["about"]


def test_a_missing_report_gives_null_metrics_and_a_warning(repo: Path, tmp_path: Path) -> None:
    (repo / "build" / "measure" / "coverage.json").unlink()
    (repo / "build" / "measure" / "junit.xml").write_text("<testsuites>")

    record, warnings = snapshot(repo, fake_gh(tmp_path, "exit 1"), "--branch", "feature")

    found = values(record)
    assert found["coverage.line_pct"] is None and found["coverage.branch_pct"] is None
    assert found["tests.count"] is None and found["tests.slowest_seconds"] is None
    assert found["branches.no_test"] == 18
    assert record["tools"]["coverage"] is None
    assert "coverage.json" in warnings and "junit.xml" in warnings


def test_a_failing_tool_of_code_decay_leaves_its_metrics_null_and_the_rest_of_the_record_intact(
    repo: Path, tmp_path: Path
) -> None:
    decay = repo / "build" / "metrics"
    (decay / "scb-check.json").write_text("")
    (decay / "scb-check.version").unlink()
    (decay / "complexipy.json").unlink()
    (decay / "ruff.version").write_text("")
    (decay / "ruff.json").write_text("[]")

    record, warnings = snapshot(repo, fake_gh(tmp_path, "exit 1"), "--branch", "feature")

    found = values(record)
    assert [found[name] for name in ("scb.erosion", "scb.cog_erosion", "scb.verbosity")] == [None] * 3
    assert found["complexity.over_15"] is None and found["complexity.max"] is None
    assert found["ruff.PLR09"] is None and found["coverage.line_pct"] == 95.0
    assert record["tools"] == {"coverage": "7.17.0", "ruff": None, "scb-check": None, "complexipy": None}
    assert "scb-check" in warnings and "complexipy.json" in warnings and "ruff.version" in warnings
    assert not (decay / "cognitive_over_15.json").exists()


def test_a_tool_of_code_decay_at_another_version_than_its_pin_fails_the_record(repo: Path, tmp_path: Path) -> None:
    (repo / "build" / "metrics" / "ruff.version").write_text("ruff 0.18.0\n")
    (repo / "build" / "metrics" / "ruff.json").write_text("")

    result = run_snapshot(repo, fake_gh(tmp_path, "exit 1"), "--branch", "feature")

    assert result.returncode != 0
    assert "ruff 0.18.0" in result.stderr and "0.17.1" in result.stderr
    assert not (repo / "build" / "metrics" / "metrics.json").exists()


def test_the_functions_over_15_and_the_maximum_by_module_land_next_to_the_record(repo: Path, tmp_path: Path) -> None:
    snapshot(repo, fake_gh(tmp_path, "exit 1"), "--branch", "feature")

    over = json.loads((repo / "build" / "metrics" / "cognitive_over_15.json").read_text())
    assert over == {
        "threshold": 15,
        "functions": [
            {"path": "src/factory/b.py", "function": "waits", "line": 1, "complexity": 20},
            {"path": "src/factory/a.py", "function": "Run::start", "line": 1, "complexity": 16},
        ],
        "max_by_module": {"src/factory/a.py": 16, "src/factory/b.py": 20},
    }


@pytest.mark.parametrize(
    ("branch", "origin"), [("factory/run--12", "agent"), ("refactor/run-agents-registry", "human")]
)
def test_the_head_of_a_pr_takes_its_origin_from_its_branch(
    repo: Path, tmp_path: Path, branch: str, origin: str
) -> None:
    record, _ = snapshot(repo, fake_gh(tmp_path, "exit 1"), "--branch", branch)

    assert record["origin"] == origin


@pytest.mark.parametrize(
    ("head", "origin"), [("factory/20261128-172711-399d--362", "agent"), ("refactor/run-agents-registry", "human")]
)
def test_a_merge_commit_on_main_takes_its_origin_from_the_head_branch_in_its_subject(
    repo: Path, tmp_path: Path, head: str, origin: str
) -> None:
    commit(repo, f"Merge pull request #358 from Zepp333333/{head}")

    record, _ = snapshot(repo, fake_gh(tmp_path, "echo GitHub must not be asked >&2; exit 1"), "--branch", "main")

    assert record["origin"] == origin


@pytest.mark.parametrize(("heads", "origin"), [("factory/run--12", "agent"), ("refactor/x", "human")])
def test_a_squash_merge_on_main_takes_its_origin_from_the_pr_github_knows_for_it(
    repo: Path, tmp_path: Path, heads: str, origin: str
) -> None:
    commit(repo, "Squash the change (#358)")
    sha = git(repo, "rev-parse", "HEAD")
    env = fake_gh(tmp_path, f'[ "$2" = "repos/{{owner}}/{{repo}}/commits/{sha}/pulls" ] && echo {heads}')

    record, _ = snapshot(repo, env, "--branch", "main")

    assert record["origin"] == origin


def test_a_direct_push_to_main_is_human_and_a_commit_github_cannot_tell_has_no_origin(
    repo: Path, tmp_path: Path
) -> None:
    pushed, _ = snapshot(repo, fake_gh(tmp_path, "exit 0"), "--branch", "main")
    unknown, warnings = snapshot(repo, fake_gh(tmp_path, "exit 1"), "--branch", "main")

    assert pushed["origin"] == "human"
    assert unknown["origin"] is None
    assert "no origin" in warnings


def test_a_commit_on_a_detached_head_has_no_origin(repo: Path, tmp_path: Path) -> None:
    git(repo, "checkout", "-q", "--detach")

    record, warnings = snapshot(repo, fake_gh(tmp_path, "exit 0"))

    assert record["origin"] is None
    assert "no origin" in warnings


def coupling(*args: str) -> str:
    return subprocess.run(
        [sys.executable, str(MEASURE / "coupling.py"), *args], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout


def test_coupling_json_and_its_markdown_agree_on_every_number() -> None:
    report = json.loads(coupling("--json"))
    markdown = coupling()
    graph, history = report["graph"], report["history"]

    assert (
        f"modules: {graph['modules']}, edges: {graph['edges']}, density: {graph['density']:.3f}, "
        f"mean Ce: {graph['mean_ce']:.2f}, modules with Ce ≥ 10: {graph['modules_ce_10']}\n"
    ) in markdown
    for row in graph["rows"]:
        instability = "-" if row["instability"] is None else f"{row['instability']:.2f}"
        cells = [row["module"], row["ca"], row["ce"], row["names_in"], row["names_out"], instability]
        cells += [row["defs"], row["components"], row["singletons"], row["loc"]]
        assert "| " + " | ".join(str(cell) for cell in cells) + " |\n" in markdown
    for wide in graph["widest"]:
        assert f"- `{wide['from']}` takes {len(wide['names'])} names from `{wide['to']}`: " in markdown
    for package in graph["packages"]:
        assert f"| {package['package']} | {package['modules']} | {package['share']:.0%} | {package['ce']} |" in markdown
    assert f"over the last {history['commits']} commits" in markdown
    assert f"max {history['max']}\n" in markdown
    for changed in history["most_changed"]:
        assert f"| {changed['module']} | {changed['commits']} |" in markdown


RECORD: dict[str, Any] = {
    "project": "factory",
    "commit": "a" * 40,
    "branch": "feature",
    "at": "2026-11-28T12:00:00Z",
    "origin": "human",
    "tools": {"coverage": "7.17.0"},
    "metrics": [
        {"name": "coverage.line_pct", "value": 95.0, "unit": "%", "better": "higher"},
        {"name": "tests.slowest_seconds", "value": None, "unit": "s", "better": "lower"},
        {"name": "imports.edges", "value": 550, "unit": "count", "better": "lower"},
        {"name": "imports.mean_ce", "value": 6.19, "unit": "ratio", "better": "lower"},
        {"name": "imports.modules_ce_10", "value": 20, "unit": "count", "better": "lower"},
    ],
}


def benchmark(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    record = tmp_path / "metrics.json"
    record.write_text(json.dumps(RECORD))
    result = subprocess.run(
        [sys.executable, str(MEASURE / "benchmark.py"), *args, "--record", str(record)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return result


def test_benchmark_splits_the_record_by_the_way_each_metric_improves_and_drops_unknown_values(tmp_path: Path) -> None:
    benchmark(tmp_path, "split", "--out", "bench")

    higher = json.loads((tmp_path / "bench" / "higher.json").read_text())
    lower = json.loads((tmp_path / "bench" / "lower.json").read_text())
    assert higher == [{"name": "coverage.line_pct", "unit": "%", "value": 95.0}]
    assert lower == [
        {"name": "imports.edges", "unit": "count", "value": 550},
        {"name": "imports.mean_ce", "unit": "ratio", "value": 6.19},
        {"name": "imports.modules_ce_10", "unit": "count", "value": 20},
    ]


def test_benchmark_split_writes_no_file_for_a_side_without_a_known_value(tmp_path: Path) -> None:
    record = tmp_path / "metrics.json"
    unknown = [dict(m, value=None) if m["better"] == "higher" else m for m in RECORD["metrics"]]
    record.write_text(json.dumps(dict(RECORD, metrics=unknown)))

    subprocess.run(
        [sys.executable, str(MEASURE / "benchmark.py"), "split", "--record", str(record), "--out", "bench"],
        cwd=tmp_path,
        check=True,
    )

    assert not (tmp_path / "bench" / "higher.json").exists()
    assert (tmp_path / "bench" / "lower.json").exists()


def history(*entries: tuple[str, list[dict[str, Any]]]) -> str:
    """Returns a `data.js` of github-action-benchmark with one benchmark per entry, as two commits of `main`."""
    data = {
        "lastUpdate": 1,
        "entries": {
            name: [
                {"commit": {"id": "0" * 40}, "date": 1, "benches": [dict(b, value=0) for b in benches]},
                {"commit": {"id": "b" * 40}, "date": 2, "benches": benches},
            ]
            for name, benches in entries
        },
    }
    return "window.BENCHMARK_DATA = " + json.dumps(data, indent=2)


def test_benchmark_summary_puts_each_metric_next_to_the_last_record_of_main(tmp_path: Path) -> None:
    (tmp_path / "data.js").write_text(
        history(
            ("higher", [{"name": "coverage.line_pct", "unit": "%", "value": 94.77}]),
            (
                "lower",
                [
                    {"name": "imports.edges", "unit": "count", "value": 557},
                    {"name": "imports.mean_ce", "unit": "ratio", "value": 6.0},
                    {"name": "imports.modules_ce_10", "unit": "count", "value": 20},
                    {"name": "tests.slowest_seconds", "unit": "s", "value": 3.1},
                ],
            ),
        )
    )

    table = benchmark(tmp_path, "summary", "--main", "data.js").stdout

    assert "`aaaaaaa` next to the last record of `main` at `bbbbbbb`" in table
    assert "| `coverage.line_pct` | 94.77 % | 95.0 % | +0.23, better |" in table
    assert "| `imports.edges` | 557 | 550 | -7, better |" in table
    assert "| `imports.mean_ce` | 6.0 | 6.19 | +0.19, worse |" in table
    assert "| `imports.modules_ce_10` | 20 | 20 | 0 |" in table
    assert "| `tests.slowest_seconds` | 3.1 s | unknown | - |" in table


def test_benchmark_summary_without_a_history_of_main_shows_it_unknown_and_succeeds(tmp_path: Path) -> None:
    result = benchmark(tmp_path, "summary", "--main", "missing.js")

    assert "| `coverage.line_pct` | unknown | 95.0 % | - |" in result.stdout
    assert "no record of main" in result.stderr
