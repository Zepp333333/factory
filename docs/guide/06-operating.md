# 6. Running and steering

This page is the day-to-day reference.
It covers the one-time setup, writing a Spec the factory can work with, and every command you use while a Run goes.

## One-time setup

Let your own agent do it, in any repository:

```sh
uv tool install git+https://github.com/Zepp333333/factory@main
factory skill install --user        # the skills `factory-setup` and `factory-config`, for every repository
```

Then ask your agent to set the factory up.
The skill `factory-setup` runs these commands in order and walks you through what fails, and you can run them yourself:

```sh
factory doctor          # checks the machine, access to the Tracker and the code host, the labels and the project file
factory init            # writes factory.yaml for this repository, and `--yes` takes the detected values without asking
factory check           # names what `factory init` could not detect
factory doctor --gates  # runs the Gates once in a Sandbox on the base branch
```

- `factory doctor` prints each check as `ok` or `FAIL` with its fix.
  Each check stands on its own, so one failure hides no other, and the exit code is 1 when any failed.
- `factory doctor --gates` finds a Gate that fails on the base branch before a Run does, in every Ticket at once.
  The logs stay under `doctor/` of the factory's home.
- `factory init` takes `base` from the default branch of the git remote, and the Tracker and the code host follow from that remote.
  It detects the stack from the files of the repository (`pyproject.toml` with `uv.lock`, `package.json`, `go.mod`, `Cargo.toml`, Gradle, Maven or CMake), and fills the `vars` of the Pipeline `tdd-review`, the Sandbox's `egress` and the `caches`.
  Each value carries a comment that says where it came from, and a value it could not detect is a commented placeholder.
  `factory check` names a placeholder of a value the project must have, and `factory init` also prints the optional `egress` and `caches`.
- `factory init` never overwrites a `factory.yaml`, and `--force` writes `factory.yaml.new` next to it.
- The skill also reads the repository to fill what detection missed, creates missing labels after you agree, offers a trial Spec with one small Ticket, and hands over to the skill `factory-config` for the finer settings.
- The commands of a stack are defaults for its usual test tools, so `factory doctor --gates` is what proves them on your project.

The table below is the manual reference for the same setup.

| Need | Command |
| --- | --- |
| macOS with Python 3.12+ and `uv` | `brew install uv` |
| The factory | `uv tool install git+https://github.com/Zepp333333/factory@main` |
| Claude Code with a subscription | See [claude.com/claude-code](https://claude.com/claude-code) |
| Docker Sandboxes, signed in | `brew trust docker/tap && brew install docker/tap/sbx`, then `sbx login` |
| Sandboxes that reach nothing by default | `sbx policy init deny-all` |
| Your subscription inside Sandboxes | `sbx run --name factory-login claude`, then `/login` and `/exit` in it, then `sbx rm -f factory-login` |
| GitHub access on the host | `gh auth status` |
| Or GitLab access on the host | `glab auth login --hostname <your host>`, see [gitlab.md](../gitlab.md) |
| A project file | `factory init`, or copy [`examples/tdd-review/factory.example.yaml`](../../examples/tdd-review/factory.example.yaml) to your repository as `factory.yaml`, see [page 5](05-customizing.md) |

Your login stays on the host, and agents in a Sandbox get only a placeholder.
[`docs/self-run.md`](../self-run.md) walks through each step in detail.

## Writing a Spec the factory can work with

On GitHub:

- The Spec is one issue that describes the feature as a whole.
- Each Ticket is a native sub-issue of the Spec.
- An order between Tickets is a native "blocked by" link.

On GitLab, Tickets are child Tasks of the Spec's issue, and the order goes in front matter, as [gitlab.md](../gitlab.md) explains.

The agents read only the Spec and the Ticket, so the text decides the result.
Good Tickets share a few traits:

- **A vertical slice.**
  Each Ticket delivers a small piece that works end to end, such as "export the orders table as CSV", not a horizontal layer such as "write all the models".
- **Acceptance criteria.**
  List what must be true when the Ticket is done.
  The reviewer and the `acceptance` Decision check the change against them.
- **Small enough for one agent.**
  A Ticket an engineer would finish in an hour or two fits well.
- **Explicit order.**
  If Ticket B builds on code from Ticket A, add the blocked-by link.
  Otherwise both start at once, and B builds on code that does not exist yet.
- **Disjoint where possible.**
  Tickets that edit the same lines at the same time end in conflicts, which cost a `resolve` Stage.

## Starting a Run

From the root of your repository, on an up-to-date base branch:

```sh
factory check                                   # validate factory.yaml and its Pipeline
factory run https://github.com/acme/shop/issues/120
factory run https://github.com/acme/shop/issues/120 --tickets 121,122
```

- `factory run` prints the Run id and the Integration branch, then keeps the terminal until the Run ends.
- `--tickets` takes only some Tickets, so a large Spec can go in parts: sub-issues of a GitHub Spec, child Tasks of a GitLab Spec, or the ids of the `tickets/<id>.md` files of a Spec folder, such as `--tickets a,b`.
  The kind of the Spec's Tracker checks the ids, so GitHub and GitLab take only issue numbers.
- A Ticket id that is not a Ticket of the Spec stops the Run before it starts.
- So does an open blocker that is not part of the Run, because its Ticket would build on missing code, unless the [Run graph selects by label](05-customizing.md#your-own-run-graph), and then only that Ticket does not start.
- The Run blocks idle sleep while it is alive, but closing a laptop lid on battery still puts the computer to sleep.
  Keep the lid open or plug in a charger and an external display.

## Watching a Run

| Command | Shows |
| --- | --- |
| `factory status <run>` | Every Ticket with its node, Round and state, waiting Decisions, cost and duration |
| `factory status <run> --timeline` | The nodes each Ticket entered, in order |
| `factory attach <run> <ticket>` | The live terminal of the Ticket's latest agent |
| `factory stats <run> [<run> ...]` | Metrics of Runs, Stages and Tickets, and with `--by` a comparison of prompt, model or effort variants |

With `workbench: orca` you also see each Workspace and agent terminal in the Orca IDE.
When you start the Run in an Orca terminal, its card shows the Run, its Tickets and "Needs You"; with `workbench: terminal`, or in a terminal outside Orca, a waiting Decision rings the bell instead.

Costs shown are the API price equivalent of the tokens used.
`factory stats` lists the Run Stage `describe` with the Stages, and below them each node of the Run graph with its outcome, duration and cost.
`factory stats` says after a Run's cost where it comes from: `reported` by the agent, or `priced` by the Executor from the tokens.
On a subscription that is not money charged, but it tells you which Stages are expensive.

`factory stats --append runs.jsonl` keeps the history of Runs: it appends one JSON line per finished Run that the file does not hold yet, the record that `factory stats <run> --json` prints.
The record names the Run, the `prompt_sha` of each Stage, its `pipeline_sha` and `factory_version`, and carries the process metrics: `first_pass_pct`, `fix_rounds_per_ticket`, `abandoned_pct` and `cost_usd_per_merged`.
A Run that still works or was orphaned waits for a later append, so running it again never writes a Run twice.
In this repository `make metrics-runs` appends the finished Runs of the owner's Journal to `runs.jsonl` on the branch `gh-pages`, next to the history of the metrics of `main`, and pushes it.
It needs the branch `gh-pages` on `origin`, and when its push is rejected because the branch moved, running it again is safe, since it appends only the Runs the file does not hold.

## Answering questions

A Ticket that reaches a human Decision waits for you while the others go on.
You find out in three places:

- the Run's terminal shows a question card and takes your choice as input
- the Tracker gets the card as a comment on the Ticket's issue and the label `factory:needs-human`
- `factory status` lists the waiting Decision

The card shows the Ticket, what led here, the latest verdicts, links to the inputs and the possible outcomes.
Answer from any terminal:

```sh
factory decide <run> <ticket> accept
factory decide <run> <ticket> rework --reason "The export must stream, not build the whole file in memory"
```

- An outcome that sends the Ticket back to work needs at least one `--reason`.
  The next agent reads it as its `cause`.
- While the Ticket waits, its Sandbox is stopped but its Workspace stays.
  You can edit and commit in the Workspace yourself, and the factory records your commits before it goes on.
  Do not rewrite the Ticket's history, or your answer is rejected.
- The wait has no timeout and holds no Slot.

### The Run's own questions

Two Decisions belong to the Run, not to a Ticket.
You answer them with `@run` in place of a Ticket.

| Decision | Opens when | Outcomes |
| --- | --- | --- |
| `infra_failure` | Agents of two different Tickets fail in a row with the same infrastructure cause, such as `auth` or `sandbox_start`, or one Ticket's agent runs out of memory twice | `retry` costs no Round, `abort` ends the Run `aborted` |
| `ci_failed` | CI on the final pull request is red and the CI fixer has no Round left, or CI is still running after `ci.timeout` | `recheck` waits for CI on the current head again, `accept` ends the Run with the red CI recorded |

```sh
factory decide <run> @run retry
factory decide <run> @run recheck
```

Fix the cause first.
For `infra_failure` that may mean signing in again, restarting Docker or raising `sandbox.memory`.
For `ci_failed` it means pushing a fix to the Integration branch or rerunning a job, and then answering `recheck`.

## Steering a running Run

| Command | Effect |
| --- | --- |
| `factory cancel <run> <ticket>` | Abandons the Ticket. Tickets that depend on it never start. |
| `factory override <run> <ticket> <outcome> [--reason ...]` | Replaces the outcome of the Ticket's current or last Decision and stops the work that followed it |
| `factory limits <run> --max-parallel 3` | Changes how many Tickets work at once |
| `factory limits <run> --rounds fix=8` | Changes a Stage's Round limit |
| `factory limits <run> --cap five_hour=0.5 --pace seven_day=0.4` | Sets the throttle on a usage window |
| `factory limits <run> --no-throttle five_hour` | Lifts the throttle on a window |
| `factory limits <run> --budget-usd 30` | Changes the dollar budget of the Run, or of an Executor with `--budget-usd claude-code=10` |

Every one of these is a Command.
It goes into an inbox in the Journal, and the Run's Orchestrator accepts or rejects it on its next tick.
Edits in the Tracker, such as closing an issue, do not steer a Run.

```mermaid
sequenceDiagram
    participant Y as You
    participant I as Command inbox (Journal)
    participant O as Orchestrator of the Run
    Y->>I: factory decide / cancel / override / limits
    loop every tick
        O->>I: Any new Command?
    end
    O->>O: Check it is still valid
    alt valid
        O->>I: Mark accepted, apply it
    else no longer valid, such as already decided
        O->>I: Mark rejected with the reason
    end
    I-->>Y: The command prints the result
```

A Command sent while the Run's process is dead waits in the inbox, and `factory resume` applies it.

## When something goes wrong

```mermaid
flowchart TB
    q{"What happened?"}
    q -- "The terminal closed,<br/>Ctrl-C, crash, or a<br/>host tool such as git failed" --> orphan["The Run is orphaned"]
    orphan --> fixHost["Fix the host problem"]
    fixHost --> choose{"Continue<br/>or stop?"}
    choose -- continue --> resume["factory resume &lt;run&gt;"]
    choose -- "stop and keep<br/>what merged" --> finish["factory finish &lt;run&gt;<br/>abandons unmerged Tickets,<br/>opens the pull request"]
    q -- "A Ticket was abandoned" --> pick["Its work is in<br/>refs/factory/&lt;run&gt;/abandoned/&lt;ticket&gt;<br/>Pick it up by hand or in the next Run"]
    q -- "The push or pull<br/>request failed" --> byhand["Run the commands<br/>the Run printed"]
    q -- "Leftover Workspaces,<br/>Sandboxes or branches" --> clean["factory clean,<br/>then factory clean --yes"]
```

- `factory resume` rebuilds the Run from the Journal.
  An agent that was still running is stopped, and its Stage starts over with a new Attempt.
- `factory finish` keeps the unsaved work of each unmerged Ticket under its abandoned ref, ends the Run `partial` and lands the merged Tickets.
- `factory clean` lists what Runs that are no longer running left behind, and `--yes` removes it.
  A Workspace with uncommitted changes stays, and a branch with unmerged commits is saved under its abandoned ref first.

### Failure causes of an Attempt

`factory status` names why an Attempt failed.

| Cause | Meaning | What to do |
| --- | --- | --- |
| `timeout` | The agent ran past the Stage's `timeout`. | Raise `timeout`, or split the Ticket. |
| `stalled` | The agent produced nothing for longer than the Stage's `stall`. | Check for a hung test or command, or raise `stall`. |
| `oom` | The Sandbox ran out of memory. Spends no Attempt. | Raise `sandbox.memory`. |
| `sandbox_start`, `sandbox_lost` | The Sandbox did not start or died. Spends no Attempt. | Check Docker Sandboxes. |
| `auth` | The agent could not sign in. | Sign the agent in again in a Sandbox, as `factory doctor` says. |
| `agent_config` | The agent loaded more than the factory's Agent kit. | Run `make test-contract` in the factory repository, see [self-run.md](../self-run.md). |
| `rate_limited` | The subscription hit its limit. Spends nothing. | Nothing. New Attempts wait for the reset. |

## Command reference

| Command | What it does |
| --- | --- |
| `factory doctor [--gates]` | Checks what a Run needs on this machine and in this repository, each check with its fix, and with `--gates` runs the Gates on the base branch |
| `factory init [--yes] [--force]` | Writes `factory.yaml` with working defaults for this repository, and never overwrites one |
| `factory check [--project file] [--show role]` | Validates the project file and its Pipeline, or prints a Role's final prompt and schema |
| `factory run <spec> [--tickets 1,2]` | Starts a Run |
| `factory status <run> [--timeline]` | Shows a Run |
| `factory stats <run>... [--by field] [--stage name]` | Compares Runs and variants |
| `factory stats [<run>...] --append <file>` | Appends the record of each finished Run, of every Run without `<run>`, that the file does not hold yet |
| `factory attach <run> <ticket>` | Follows the terminal of a Ticket's latest Attempt |
| `factory decide <run> <ticket or @run> <outcome> [--reason ...]` | Answers a waiting Decision |
| `factory cancel <run> <ticket>` | Abandons a Ticket |
| `factory override <run> <ticket> <outcome> [--reason ...]` | Replaces a Decision's outcome |
| `factory limits <run> [...]` | Changes parallelism, Round limits, the throttle and the budgets |
| `factory resume <run>` | Continues an orphaned Run |
| `factory finish <run>` | Ends an orphaned Run and lands what merged |
| `factory clean [--yes]` | Lists, and removes, what ended Runs left behind |
| `factory library show {run,pipeline} <name>` | Prints a Run graph or a Pipeline of the Library and the Layer it came from |
| `factory diagram <name or file> [--kind pipeline or run] [--write]` | Prints a Pipeline or a Run graph as a Mermaid flowchart, and with `--write` puts it on top of the file |
| `factory skill install [--user] [--agent KIND]` | Copies the skills `factory-setup` and `factory-config` into the Target project, or with `--user` into your home, where the agent of the Executor kind `--agent`, by default `claude-code`, reads them, or updates them |

Run `factory <command> --help` for every option.
