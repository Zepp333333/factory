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

## History in CI

The `metrics` job of `.github/workflows/ci.yml` runs next to `check`, so it spends none of the time budget of `check`.
It checks out the whole history, because the origin of a commit and the coupling report read it,
and runs `make -k measure-durations measure-coverage` and `make metrics`, the same targets a human runs.
`tools/measure/benchmark.py` then turns the record into what the job stores and shows.

- On every PR and push, `benchmark.py summary` writes a table of each metric next to the last record of `main` to the job summary.
  A missing history leaves the values of `main` unknown.
  On a PR the job never fails: `check` is the job that fails a PR.
- On a push to `main`, `benchmark.py split` writes the metrics whose `better` is `higher` to `higher.json` and the others to `lower.json`, without the unknown values, and writes no file for a side without a known value.
  The `history` job runs `github-action-benchmark` once on each file there is with `auto-push: true`, which appends a point to each chart in `metrics/data.js` on `gh-pages`, and GitHub Pages draws the charts at `metrics/`.
  `github-action-benchmark` only stores and draws, because it compares a value only as a percent of the last one, which is too coarse for coverage.

Every push to `main` runs in a concurrency group of its own, so a newer push never cancels the run of an older one.
Only the short `history` job writes `gh-pages`, in the concurrency group `gh-pages`, which lets one write run at a time and queues the next instead of cancelling it.
GitHub keeps only one pending job in a group, so of three pushes whose `history` jobs wait at the same time, the middle one loses its record.

`github-action-benchmark` fetches `gh-pages` before it appends, so the branch has to exist before the first push to `main` that runs the `history` job,
and GitHub Pages has to serve it, from the settings of the repository, for the charts to show.
An empty orphan branch pushed once to `origin` is enough.
