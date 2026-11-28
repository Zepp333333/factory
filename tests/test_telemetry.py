"""Run telemetry: the variant fingerprint, the metrics of Attempts, Tickets and Runs, and `factory stats`."""

import json
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from factory.core.events import Event
from factory.journal.journal import EventRow, Journal
from factory.pipeline.fingerprint import LENGTH, short_hash
from factory.views.metrics import run_metrics
from harness import RESETS_AT, AgentScript, Harness, run_id_of, ticket_text, writes
from test_fix_loop import HELLO, NOTHING, fix_loop

TICKET = ticket_text("Greet")
DONE = AgentScript(
    files={"hello.txt": "hello\n"},
    output={"summary": "Add hello.txt", "handoff": "done"},
    turns=7,
    cost=0.5,
    tokens=(10, 20, 30, 40),
)
HEX = re.compile(rf"[0-9a-f]{{{LENGTH}}}")


def stats(factory: Harness, *argv: str) -> Any:
    result = factory.cli("stats", *argv, "--json")
    assert result.code == 0, result.err
    return json.loads(result.out)


def test_attempts_write_their_fingerprint_stats_change_size_failures_and_workspace_violations(
    factory: Harness,
) -> None:
    factory.pipeline["stages"]["implement"]["attempts"] = 2
    factory.pipeline["stages"]["review"] = {
        "role": "implementer",
        "workspace": "ro",
        "inputs": ["ticket"],
        "next": {"done": "catch_up"},
    }
    factory.pipeline["stages"]["implement"]["next"]["done"] = "review"
    factory.executor.scripts["implement"] = [
        AgentScript(fail="rate_limited"),
        AgentScript(fail="crash"),
        replace(DONE, utilization=[0.25, 0.5]),
    ]
    factory.executor.scripts["review"] = AgentScript(
        files={"sneaky.txt": "x\n"}, output={"handoff": "looked"}, utilization=[0.5, 0.75]
    )
    spec = factory.write_spec("Greeting", "Say hello.", {"t1": TICKET})

    result = factory.run(spec)

    assert result.code == 0, result.out
    run_id = run_id_of(result.out)
    # Each Attempt's start writes the variant fingerprint, and the Run's start writes the Run's part of it.
    [run] = factory.events(run_id, "RunStarted")
    attempt = factory.events(run_id, "AttemptStarted")[0]
    for name in ("pipeline_sha", "kit_sha"):
        assert HEX.fullmatch(run[name]), name
        assert attempt[name] == run[name]
    assert re.fullmatch(r"\d+\.\d+\.\d+(\+[0-9a-f]{7})?", run["factory_version"])
    assert attempt["factory_version"] == run["factory_version"]
    prompt = factory.config / "prompts" / "implementer.md"
    request = factory.executor.requests[0]
    assert attempt["prompt_sha"] == short_hash(prompt.read_bytes())
    assert attempt["schema_sha"] == short_hash(request.output_schema.read_bytes())
    assert json.loads(request.output_schema.read_text()) == json.loads(
        (factory.config / "schemas" / "implementer.json").read_text()
    )
    assert attempt["model"] == "sonnet"
    # Each Attempt's end writes the stats the stream gave and leaves unknown what it lacks.
    limited, crashed, done, _ = factory.events(run_id, "AttemptFinished")
    assert crashed["stats"]["api_requests"] is None
    assert done["stats"]["turns"] == 7
    assert done["stats"]["api_requests"] == 1
    assert done["stats"]["tokens"]["claude-main"] == {
        "input_tokens": 10,
        "output_tokens": 20,
        "thinking_tokens": None,
        "cache_read_tokens": 30,
        "cache_write_tokens": 40,
    }
    assert done["stats"]["permission_denials"] is None
    assert crashed["stats"]["utilization_start"] is None
    assert (done["stats"]["utilization_start"], done["stats"]["utilization_end"]) == (
        {"five_hour": 0.25},
        {"five_hour": 0.5},
    )
    # The change size is written at the Stage boundary and at the merge.
    [boundary] = factory.events(run_id, "StageBoundaryCommitted")
    assert (boundary["files_changed"], boundary["lines_added"], boundary["lines_removed"]) == (1, 1, 0)
    [merged] = [e for e in factory.events(run_id, "OperationFinished") if e["outcome"] == "merged"]
    assert (merged["files_changed"], merged["lines_added"], merged["lines_removed"]) == (1, 1, 0)
    # A rate limit pause counts as waiting for the pause and not for a slot.
    [stats_run] = stats(factory, run_id)["runs"]
    [ticket] = stats_run["tickets"]
    [limited_at] = factory.times(run_id, "AttemptFinished")[:1]
    assert ticket["wait_pause_s"] == (RESETS_AT - limited_at).total_seconds()
    assert ticket["wait_slot_s"] == 0
    assert ticket["failures"] == {"rate_limited": 1, "executor_crash": 1}
    assert stats_run["wait_pause_s"] == ticket["wait_pause_s"]
    # A read-only Stage that wrote files counts as a workspace violation, and the Ticket was not finished by hand.
    assert ticket["workspace_violations"] == 1
    assert ticket["by_hand"] is False
    # The Run used of a subscription window what its last Attempt's end shows over its first Attempt's start.
    assert stats_run["utilization_spent"] == {"five_hour": 0.5}
    assert "subscription five_hour 50%" in factory.cli("stats", run_id).out
    # `stats` of a Run that does not exist is an error.
    unknown = factory.cli("stats", "nope")
    assert unknown.code == 2
    assert "no Run nope" in unknown.err


def test_owner_edits_in_the_journal_count_the_ticket_as_finished_by_hand() -> None:
    # As when the Run crashes right after it commits them, with no Decision after them.
    at = datetime(2026, 1, 1, tzinfo=UTC)
    claimed = EventRow(at, "TicketClaimed", {"ticket": "t1"})
    edits = EventRow(at, "OwnerEditsCommitted", {"ticket": "t1", "head_before": "a", "head_after": "b"})

    assert run_metrics("r", [claimed]).tickets[0].by_hand is False
    assert run_metrics("r", [claimed, edits]).tickets[0].by_hand is True


def test_model_in_the_fingerprint_follows_escalate_and_gate_failures_and_convergence_are_counted(
    factory: Harness,
) -> None:
    fix_loop(factory, escalate={"from_round": 2, "model": "opus"}, rounds={"max": 3, "then": "abandoned"})
    factory.executor.scripts["implement"] = NOTHING
    factory.executor.scripts["fix"] = [NOTHING, HELLO]
    spec = factory.write_spec("Greeting", "Say hello.", {"t1": TICKET})

    result = factory.run(spec)

    assert result.code == 0, result.out
    run_id = run_id_of(result.out)
    models = [(e["node"], e["round"], e["model"]) for e in factory.events(run_id, "AttemptStarted")]
    assert models == [("implement", 1, "sonnet"), ("fix", 1, "sonnet"), ("fix", 2, "opus")]
    [run] = stats(factory, run_id)["runs"]
    [ticket] = run["tickets"]
    assert ticket["first_pass"] is False
    assert ticket["fix_rounds"] == 2
    assert [(g["node"], g["outcome"]) for g in ticket["gates"]] == [
        ("build", "fail"),
        ("build", "fail"),
        ("build", "pass"),
    ]
    assert ticket["attempts"] == {"implement": 1, "fix": 2}
    assert ticket["rounds"] == {"implement": 1, "fix": 2}
    assert run["first_pass_pct"] == 0
    assert all(isinstance(g["probe_duration_s"], float) for g in ticket["gates"])
    assert all(isinstance(g["failed_lines"], int) for g in ticket["gates"])


def test_fingerprint_follows_the_prompt_and_stats_compare_its_variants_by_median_and_p90(factory: Harness) -> None:
    spec = factory.write_spec("Greeting", "Say hello.", {"t1": TICKET})
    runs = []
    for prompt, cost in (
        ("Implement the Ticket.\n", 0.1),
        ("Implement the Ticket.\n", 0.2),
        ("Implement the Ticket.\n", 0.3),
        ("Implement the Ticket, briefly.\n", 0.4),
        ("Implement the Ticket, briefly.\n", 0.5),
    ):
        (factory.config / "prompts" / "implementer.md").write_text(prompt)
        factory.executor.scripts["implement"] = replace(DONE, cost=cost)
        factory.clock.sleep(1)
        result = factory.run(spec)
        assert result.code == 0, result.out
        runs.append(run_id_of(result.out))
    first, last = runs[0], runs[-1]

    # The fingerprint follows the prompt and the pipeline files and not the Run.
    one, two, four = (
        [*factory.events(r, "RunStarted"), *factory.events(r, "AttemptStarted")] for r in runs[:2] + runs[3:4]
    )
    assert one[0]["pipeline_sha"] == two[0]["pipeline_sha"] != four[0]["pipeline_sha"]
    assert one[1]["prompt_sha"] == two[1]["prompt_sha"] != four[1]["prompt_sha"]
    assert one[1]["schema_sha"] == four[1]["schema_sha"]
    assert one[0]["kit_sha"] == four[0]["kit_sha"]

    # `--by prompt` groups the Attempts of each prompt with n, median and p90.
    data = stats(factory, *runs, "--by", "prompt")
    assert data["by"] == "prompt"
    rows = {row["prompt"]: row for row in data["stages"]}
    assert len(rows) == 2
    cheap, dear = (rows[sha] for sha in sorted(rows, key=lambda sha: rows[sha]["cost_usd_p50"]))
    assert (cheap["stage"], cheap["n_attempts"]) == ("implement", 3)
    assert (cheap["cost_usd_p50"], cheap["cost_usd_p90"]) == (0.2, pytest.approx(0.28))
    assert (dear["n_attempts"], dear["cost_usd_p50"]) == (2, pytest.approx(0.45))
    assert dear["api_requests_p50"] == 1
    assert dear["rounds_p50"] == 1
    assert dear["first_pass_pct"] == 100
    assert cheap["cache_hit_pct"] == 100 * 33 / (11 + 33 + 44)

    # Attempts of the same model pool into one row.
    [row] = stats(factory, *runs, "--by", "model")["stages"]
    assert row["model"] == "sonnet"
    assert row["n_attempts"] == 5
    assert row["cost_usd_p50"] == 0.3
    assert abs(row["cost_usd_p90"] - 0.46) < 1e-9

    # The text prints the Runs and their Stages, and `--by` adds the column.
    plain = factory.cli("stats", first, last)
    by = factory.cli("stats", first, last, "--by", "prompt", "--stage", "implement")
    assert plain.code == 0, plain.err
    assert f"Run {first}  done  " in plain.out
    assert "$0.10 reported" in plain.out
    assert f"Run {last}  done" in plain.out
    assert "stage" in plain.out and "cost $ p50/p90" in plain.out and "first-pass %" in plain.out
    header, *lines = by.out.splitlines()
    assert header.split()[:2] == ["stage", "prompt"]
    assert len(lines) == 2 and all(line.startswith("implement") for line in lines)
    assert factory.cli("stats", first, "--by", "prompt", "--stage", "nothing").out.splitlines()[0].startswith("stage")

    # The JSON without `--by` has the Run, its Stages, Tickets and Attempts.
    [run] = stats(factory, first)["runs"]
    assert run["run"] == first and run["state"] == "done"
    assert run["cost_usd"] == 0.1
    assert run["cost_sources"] == ["reported"]
    assert run["tickets_merged"] == 1 and run["first_pass_pct"] == 100
    assert [s["stage"] for s in run["stages"]] == ["implement"]
    [ticket] = run["tickets"]
    assert ticket["ticket"] == "t1" and ticket["outcome"] == "merged" and ticket["by_hand"] is False
    assert ticket["merge_change"]["files"] == 1
    [attempt] = run["attempts"]
    assert attempt["model"] == "sonnet" and HEX.fullmatch(attempt["prompt_sha"])
    assert attempt["cost_source"] == "reported"
    [finished] = factory.events(first, "AttemptFinished")
    assert (finished["usage"]["cost_source"], finished["usage"]["thinking_tokens"]) == ("reported", None)


def test_waiting_for_blockers_and_a_slot_is_counted_apart_from_work(factory: Harness) -> None:
    gate = factory.root / "go"
    factory.executor.scripts["implement"] = AgentScript(output={"handoff": "done"}, cost=0.1)
    factory.executor.ticket_scripts[("t1", "implement")] = AgentScript(output={"handoff": "done"}, wait_for=gate)

    def ninety_seconds_pass(seconds: float) -> None:
        if not gate.exists():
            factory.clock._now += timedelta(seconds=90)
            gate.touch()

    factory.clock.on_sleep = ninety_seconds_pass
    spec = factory.write_spec(
        "Greeting",
        "Say hello.",
        {"t1": TICKET, "t2": ticket_text("Second", ["t1"]), "t3": ticket_text("Third")},
    )

    result = factory.run(spec)

    assert result.code == 0, result.out
    run_id = run_id_of(result.out)
    [run] = stats(factory, run_id)["runs"]
    by_ticket = {t["ticket"]: t for t in run["tickets"]}
    assert by_ticket["t1"]["wait_blockers_s"] == 0
    assert by_ticket["t2"]["wait_blockers_s"] >= 90
    assert by_ticket["t3"]["wait_slot_s"] >= 90
    assert by_ticket["t3"]["wait_blockers_s"] == 0
    assert all(t["wait_pause_s"] == 0 for t in by_ticket.values())
    assert run["slots_full_pct"] > 0


def test_waiting_for_the_merge_window_is_counted_per_ticket(factory: Harness) -> None:
    factory.project["max_parallel"] = 2
    queued = factory.root / "both-queued"
    factory.pipeline["operations"]["catch_up"]["next"]["clean"] = "check"
    factory.pipeline["gates"] = {
        "check": {
            "kind": "command",
            "with": {"run": f"until [ -e {queued} ]; do sleep 0.01; done"},
            "next": {"pass": "merge", "fail": "abandoned"},
        }
    }
    spec = factory.write_spec("Files", "Two files.", {name: ticket_text(name) for name in "ab"})
    for name in "ab":
        factory.executor.ticket_scripts[(name, "implement")] = writes(name)

    def open_once_both_queued(seconds: float) -> None:
        if sum(type == "MergeWindowQueued" for _, type, _ in factory.all_runs_events()) == 2:
            queued.touch()

    factory.clock.on_sleep = open_once_both_queued

    result = factory.run(spec)

    assert result.code == 0, result.out
    [run] = stats(factory, run_id_of(result.out))["runs"]
    waits = sorted(t["wait_merge_window_s"] for t in run["tickets"])
    assert waits[0] == 0 and waits[1] > 0
    assert run["wait_merge_window_s"] == waits[1]


def test_stats_by_effort_tells_attempts_that_differ_only_in_effort_apart(factory: Harness) -> None:
    spec = factory.write_spec("Greeting", "Say hello.", {"t1": TICKET})
    factory.executor.scripts["implement"] = DONE
    runs = []
    for effort in ("low", "high"):
        factory.pipeline["stages"]["implement"]["effort"] = effort
        factory.clock.sleep(1)
        result = factory.run(spec)
        assert result.code == 0, result.out
        runs.append(run_id_of(result.out))

    rows = stats(factory, *runs, "--by", "effort")["stages"]

    assert [(row["effort"], row["n_attempts"]) for row in rows] == [("high", 1), ("low", 1)]


def test_stats_append_writes_each_finished_run_once_with_its_fingerprint_and_process_metrics(
    factory: Harness, tmp_path: Path
) -> None:
    spec = factory.write_spec("Greeting", "Say hello.", {"t1": TICKET})
    factory.executor.scripts["implement"] = DONE
    first = run_id_of(factory.run(spec).out)
    # A Run that has not finished, as one that still works, stays out of the history.
    journal = Journal(factory.home / "factory.db", factory.clock)
    journal.append("working", Event.RunStarted, {"spec_ref": "spec", "integration_branch": "factory/working"})
    journal.close()
    history = tmp_path / "gh-pages" / "runs.jsonl"

    backfill = factory.cli("stats", "--append", str(history))

    assert backfill.code == 0, backfill.err
    assert backfill.out == f"factory: appended 1 Run to {history}\n"
    [record] = [json.loads(line) for line in history.read_text().splitlines()]
    assert record == stats(factory, first)["runs"][0]
    assert record["run"] == first
    prompt = factory.config / "prompts" / "implementer.md"
    assert record["prompt_sha"] == {"implement": short_hash(prompt.read_bytes())}
    assert HEX.fullmatch(record["pipeline_sha"])
    assert record["factory_version"]
    # The process metrics of the Run: one merged Ticket of $0.50 that passed its Gates in the first Round.
    assert (record["first_pass_pct"], record["fix_rounds_per_ticket"], record["abandoned_pct"]) == (100, 0, 0)
    assert record["cost_usd_per_merged"] == 0.5

    # A second backfill appends nothing, and a backfill after a new Run appends only that one.
    again = factory.cli("stats", "--append", str(history))
    assert again.out == f"factory: appended 0 Runs to {history}\n"
    factory.clock.sleep(1)
    second = run_id_of(factory.run(spec).out)
    factory.cli("stats", "--append", str(history))
    assert [json.loads(line)["run"] for line in history.read_text().splitlines()] == [first, second]
    # With run ids it appends only those, and a Run it holds stays once.
    assert factory.cli("stats", first, "--append", str(history)).out.startswith("factory: appended 0 Runs")
    # Without `--append`, `stats` still needs the Runs it compares.
    assert factory.cli("stats").code == 2
    # A line that is not the record of a Run stops the append with a message, and the file stays as it was.
    history.write_text(history.read_text() + "not json\n")
    held = history.read_text()
    broken = factory.cli("stats", "--append", str(history))
    assert broken.code == 2
    assert broken.err.startswith(f"factory: {history} holds a line that is not the record of a Run: ")
    assert history.read_text() == held
