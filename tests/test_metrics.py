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


def snapshot(repo: Path, env: dict[str, str], *args: str) -> tuple[dict[str, Any], str]:
    result = subprocess.run(
        [
            sys.executable,
            str(MEASURE / "snapshot.py"),
            "--measure",
            "build/measure",
            "--coupling",
            "build/coupling.json",
        ]
        + ["--out", "build/metrics/metrics.json", *args],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
    )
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
    assert record["tools"] == {"coverage": "7.17.0"}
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
    }
    better = {m["name"]: m["better"] for m in record["metrics"]}
    assert better["coverage.line_pct"] == "higher"
    assert better["imports.edges"] == "lower"


def test_a_missing_report_gives_null_metrics_and_a_warning(repo: Path, tmp_path: Path) -> None:
    (repo / "build" / "measure" / "coverage.json").unlink()
    (repo / "build" / "measure" / "junit.xml").write_text("<testsuites>")

    record, warnings = snapshot(repo, fake_gh(tmp_path, "exit 1"), "--branch", "feature")

    found = values(record)
    assert found["coverage.line_pct"] is None and found["coverage.branch_pct"] is None
    assert found["tests.count"] is None and found["tests.slowest_seconds"] is None
    assert found["branches.no_test"] == 18
    assert record["tools"] == {"coverage": None}
    assert "coverage.json" in warnings and "junit.xml" in warnings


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
