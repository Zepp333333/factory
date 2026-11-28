# Metrics record

One record per commit holds the metrics of the code at that commit.
`make metrics` writes it to `build/metrics/metrics.json` from the reports the measure targets already wrote:

```sh
make measure-durations measure-coverage metrics
```

`tools/measure/snapshot.py` writes the record, and `tools/measure/coupling.py --json` gives it the numbers of the import graph.
A project that is not this one, such as one on GitLab, writes the same file with its own tools, and this document is what it follows.

## Format

```json
{
  "project": "factory",
  "commit": "759bb7c8b971175a18d8949b2b379ff08937a3f5",
  "branch": "main",
  "at": "2026-11-28T12:00:00Z",
  "origin": "agent",
  "tools": {"coverage": "7.17.0"},
  "metrics": [
    {"name": "coverage.line_pct", "value": 94.77, "unit": "%", "better": "higher"},
    {"name": "imports.edges", "value": 557, "unit": "count", "better": "lower"},
    {"name": "tests.slowest_seconds", "value": null, "unit": "s", "better": "lower"}
  ]
}
```

| Field | Meaning |
|---|---|
| `project` | The name of the project the record measures |
| `commit` | The full sha of the commit the reports were made from |
| `branch` | The head branch of the PR for a PR, and `main` for a commit on `main` |
| `at` | The commit time of `commit`, in UTC |
| `origin` | `agent`, `human` or `null`, by the rules below |
| `tools` | The version of each tool that made a report, `null` when its report is missing |
| `metrics` | A flat list of metrics, each with its `name`, `value`, `unit` and `better` |

`better` says which way a metric improves, `higher` or `lower`.
`unit` is `%`, `count`, `s` or `ratio`.

## Unknown values

Every value comes from a report of the same commit, never from a document.
A metric whose report is missing or unreadable has the value `null`, and the writer warns about the report instead of failing.
A reader treats `null` as unknown, never as zero.
The list always holds every metric below, so a missing report never removes a name.

## Metrics

| Name | Unit | Better | Meaning | Report |
|---|---|---|---|---|
| `coverage.line_pct` | % | higher | Covered lines of `src/factory` over its statements | `coverage.json` |
| `coverage.branch_pct` | % | higher | Covered branches of `src/factory` over its branches | `coverage.json` |
| `branches.no_test` | count | lower | Branches that no test takes | `branches.json` |
| `branches.one_test` | count | lower | Branches that exactly one test takes | `branches.json` |
| `tests.count` | count | higher | Tests in the run, passed, failed and skipped | `junit.xml` |
| `tests.total_seconds` | s | lower | The time of every test in `junit.xml` summed, contract tests included | `junit.xml` |
| `tests.slowest_seconds` | s | lower | The time of the slowest test | `junit.xml` |
| `imports.edges` | count | lower | Import edges between the modules of `src/factory`, as `MAX_EDGES` counts them | `coupling.py --json` |
| `imports.mean_ce` | ratio | lower | Import edges per module, as `MAX_MEAN_CE` counts them | `coupling.py --json` |
| `imports.modules_ce_10` | count | lower | Modules that import 10 or more modules | `coupling.py --json` |

The import graph counts the `cli` package as one module, as `tests/test_layers.py` does.
Test time is a trend, never a ratchet, because the same commit runs a third slower or faster from one runner to another.

## Origin

`origin` says whether a Run of the factory made the commit.

- The head of a PR is `agent` when its branch starts with `factory/` and `human` otherwise.
- A commit on `main` that a merge commit landed has the head branch of its PR in its subject, as `Merge pull request #358 from Zepp333333/refactor/run-agents-registry`, and is `agent` when that branch starts with `factory/` and `human` otherwise.
- A commit on `main` that a squash or rebase merge landed has no such subject, so the writer asks the GitHub API for the PRs of the commit, and the commit is `agent` when the head branch of one starts with `factory/`.
- A commit pushed straight to `main` has no PR, and is `human`.
- When the API gives no answer, or the commit is on no branch, as a detached HEAD, nothing tells, and `origin` is `null`.
