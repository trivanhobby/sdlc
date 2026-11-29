---
name: session-review
description: Review the Claude Code sessions of real work to measure the context of the agent - the cost of a run (tokens, time, discovery before the first edit) and the success rate of a run (human interventions). Orient once on where the work and the sessions live in this setup, write a collector for this setup to a fixed output contract, and run quality control on its output. Then build work packages from the code history, the PRs and the sessions (mode A), or take the raw sessions of a date range (mode B), classify each human turn as an answer or an intervention, check if a file already held the missing knowledge, and write short advice items for a nightly run and a weekly review. Read-only on the sources. Use when the user says "session review", "review my sessions", "where did the agent need me", "what slowed the agent down", "/session-review", or for the nightly or weekly harness review.
argument-hint: "(packages [--since 14d] | sessions [--since 1d] | weekly [--since 7d]) [--setup <name>] [--ci] [--orientation <path>] [--run <path>]"
---

# session-review

A session transcript shows where the agent needed a person. Some human turns are expected: the
task, an answer to a question of the agent, an approval. Other turns are interventions: a fact
that the agent did not find, a correction, a nudge, a tooling failure. This skill counts the
interventions, finds out if the repository already held the missing knowledge, and turns the
recurring causes into short advice for the harness.

Each setup is different: the repositories, the tracker, the PR host and the place of the
transcripts. The skill does not ship a collector. It orients once, writes a collector for this
setup to a fixed contract, and checks the output before any analysis.

## References

| File | Read it |
|---|---|
| `references/definitions.md` | Before phase 1: unit, task key, session match, human turn, files read, classes, knowledge check, advice |
| `references/coverage.md` | Before phase 1: what each unit must hold, and the output layout |
| `references/collector.md` | Before you write or change the collector |
| `references/qc.md` | Before phase 2, and after each analysis step |
| `references/attributor.md` | The prompt for the level 1 agents |
| `references/knowledge-check.md` | The prompt for the level 2 agent |

## Rules

- **Transcripts are private.** They hold prompts, code, file contents and sometimes secrets.
  Keep the setup folder outside each repository. Redact each quote before it goes into advice
  (`definitions.md` § Redaction).
- **Read only your own transcripts**, or the transcripts that a person gave you with consent.
- **Read only.** The collector and the analysis do not write to a repository, a tracker or a PR.
- **No analysis before the quality control passes.** A unit that fails a check does not go into
  the analysis.
- **Do not edit the collector output by hand.** Fix the collector and run it again.
- **An intervention needs evidence:** a unit, a turn id and a quote that the claims check
  verifies.
- **Advise, do not apply.** The user accepts each change. Do not edit a context file, a skill or
  a hook before that "yes".
- **Keep the weekly output small:** at most 5 small fixes and 2 backlog tasks.

Below, `$H` is the setup folder `~/.session-review/<setup>/`, and `$R` is the run folder
`$H/<yyyy-mm-dd>/`. `<setup>` is the name of the repository, or a name that the user gives for a
group of repositories.

## CI mode

CI mode runs the skill with no person. It is on when the invocation has `--ci`, or when the
environment variable `SESSION_REVIEW_CI` is `1` (`printenv SESSION_REVIEW_CI`). In CI mode:

- Each STOP becomes an automatic decision. The phases below name the decision.
- Do not ask a question. Do not wait.
- Write each automatic decision to `$R/decisions.md`: the phase, the decision, the reason, and
  the evidence file. Copy the list into `$R/report.md` under "Automatic decisions (CI)".
- Do not apply a change. Do not write to a repository, a tracker or a PR.
- `--run <path>` sets `$R`. Write only in `$R`. The weekly review in CI mode also writes only
  in `$R`.
- At the end, write `$R/status.json`:

  ```json
  {"status": "done", "exit_code": 0, "reason": "", "run": "<path of $R>"}
  ```

  Then print `SESSION_REVIEW_EXIT=<exit code>` as the last line of the output.

| Exit code | Status | When |
|---|---|---|
| 0 | `done` | All phases of the run finished |
| 2 | `orientation_missing` | No `orientation.md` in CI mode |
| 3 | `qc_failed` | A check of `qc.md` failed after the collector fix rounds |
| 4 | `no_sessions` | The collector found 0 units in the range |
| 5 | `budget_exceeded` | The run stopped before the end, for example at `--max-budget-usd`, so no `status.json` exists |

A headless agent cannot set the exit code of its own process. The CI step reads
`$R/status.json` and exits with `exit_code`. If the file is missing, the step exits with 5.
README.md § Run in CI has an example.

If the run stops early (codes 2, 3 and 4), write `status.json` before you stop. For code 2,
write it to the current folder (`./session-review-status.json`), because no run folder exists.

## Phase 0. Orientation (once for each setup)

**CI mode:** read the orientation from `--orientation <path>`, else from `$H/orientation.md`.
If neither exists, stop with exit code 2 and this message: "session-review: no orientation.md
for <setup>. Run /session-review once without --ci to write it." The orientation needs a
person. Do not guess it. If it exists, use it as it is, and do not ask "Is this still right?".

If `$H/orientation.md` exists, read it, show it to the user in five lines, and ask one question:
"Is this still right?" On a yes, go to phase 1. Else update the file.

If it does not exist:

1. Find out what you can by looking. Do not ask the user for a fact that you can find.
   - **Code repositories:** the current folder, `git remote -v`, `git worktree list`, the main
     branch (`git symbolic-ref refs/remotes/origin/HEAD`).
   - **Tracker and key format:** the keys in recent branch names, commit subjects and PR titles
     (for example `ABC-123`, `#12`, no key).
   - **PR host:** the remote URL, then a CLI that works for it (`gh auth status`, `glab auth status`).
     A signed-in CLI with no remote is not a PR host.
   - **Docs:** `CLAUDE.md`, `AGENTS.md`, `.claude/`, `docs/`, `README` files, ADR folders.
   - **Session store:** the folders in `~/.claude/projects/` whose names start with the encoded
     path of each repository (`collector.md` § Claude Code session store), their count and the
     date of the newest session.
   - **Headless work:** the share of sessions with `entrypoint: sdk-cli`.
2. Ask the user only what you did not find, in one message:
   - other repositories of the same work, and sessions on other machines or in exports.
   - the tracker and its access, if the keys point to a tracker that you cannot read.
   - the time range for mode A (default 14 days) and for mode B (default 1 day).
   - prices for the cost in USD (optional. Without them, the report shows tokens).
   - names of people to redact in quotes.
3. Write `$H/orientation.md`:

   ```markdown
   # Orientation: <setup>
   Checked: <yyyy-mm-dd>

   | Source | Where | How to read it | Found by |
   |---|---|---|---|
   | Code | <paths>, main branch <name> | git | looked |
   | Tracker | <name or none>, key format `<regex>` | <CLI, API or none> | looked / user |
   | PR host | <github, gitlab, other, none> | <gh, glab, none> | looked |
   | Docs | <paths> | files | looked |
   | Sessions | <folders, other machines, exports> | JSONL | looked / user |
   | Headless work | <yes or no> | | looked |
   | Prices | <file or none> | | user |
   | Names to redact | <names> | | user |

   Time range: mode A <n> days, mode B <n> days.
   Not available: <each source that the setup does not have, and its effect on coverage>
   ```

4. Name each required field of `coverage.md` that this setup cannot fill, and its effect. For
   example: no PR host, so no review comments. Get a yes from the user on these gaps.

## Phase 1. Collect

1. If `$H/collector/` exists and `orientation.md` did not change, run it for the new scope.
2. Else write the collector with `references/collector.md`, to the layout of
   `references/coverage.md`. Save it in `$H/collector/` with its `README.md` and its tests. Run
   its tests.
3. Run the collector into `$R`. Mode A writes one unit for each task. Mode B writes one unit for
   each session with a human turn in the range.
4. If a mode cannot run in this setup (mode A with no git history), say so and offer the other
   mode.
5. If the collector finds 0 units, say so with the reason (an empty range, a wrong folder, a
   wrong key format) and stop. Do not report "no friction" for 0 units. In CI mode, stop with
   exit code 4.

## Phase 2. Quality control. STOP

1. Run each check of `references/qc.md` § Checks on the collection. Write `$R/qc.md`.
2. On a fail, follow `qc.md` § On a fail.
3. Show the user `$R/qc.md` and the unit table: id, title, sessions, match reasons, commits,
   requirement source, human turns, warnings. In mode A, ask the user to approve, remove or merge
   each package.
4. **STOP.** Do not start phase 3 before the user says yes.

**CI mode:** on a pass, approve all units, record the decision "units approved (auto, CI)", and
go to phase 3. Units with a warning stay in, and the report lists the warnings. On a fail after
the fix rounds of `qc.md`, stop with exit code 3.

## Phase 3. Attribute the human turns (level 1)

1. Start one agent for each unit with the prompt in `references/attributor.md`. Small units can
   share one agent. Use at most 6 agents in a run. A fast model is enough.
2. Merge the `claims` arrays into `$R/claims.json`, and keep the `themes` arrays.
3. Run checks K1 to K4 of `qc.md` § Checks on the claims.

## Phase 4. Check the knowledge (level 2)

1. Start one agent on a stronger model with the prompt in `references/knowledge-check.md`. Give
   it the X and C claims, `$R` and the repositories.
2. Replace the X and C claims in `$R/claims.json` with its answers. Run checks K1 to K7.
3. Write `$R/tally.md`: for each unit, the count of each class, the harness interventions (X, C,
   N, T) and clean or not. Then the totals: clean units, harness interventions, direction turns,
   and the knowledge answers (`read`, `not read`, `missing`).

## Phase 5. Write the advice

1. Group the themes of all units by root cause. Read the themes in `$H/*/advice.jsonl` of the
   earlier runs, and reuse a slug for the same cause.
2. For each theme, find the one place that prevents the intervention. The `had` answer picks
   the fix (`definitions.md` § Knowledge check).
3. Redact each quote. Write at most 7 items to `$R/advice.jsonl` (`definitions.md` § Advice).
4. Write `$R/report.md`:
   - the scope line and the QC result.
   - the cost of a run for each unit (from `unit.json`): agent minutes, tokens or cost, calls
     before the first edit, files read, rereads.
   - the tally.
   - the advice items, each with its evidence turns.
   - the claims dropped.
5. Show the report to the user. A nightly run stops here. In CI mode, write `status.json` with
   exit code 0.

## Phase 6. Weekly review

1. Read `$H/*/advice.jsonl` of the last 7 days. Group the items by theme. For each theme, count
   the nights, the items and the evidence turns. Sort by nights, then by evidence turns.
2. Read the items of the top themes. Pick at most 5 small fixes (one file each) and at most 2
   backlog tasks (`definitions.md` § Weekly review).
3. Show them to the user. **STOP.** Wait for yes, no or revise on each one.
4. On a yes for a small fix, make the change on a branch. On a yes for a backlog task, write the
   task where the team keeps its backlog, after the user agrees to the text.
5. Write `$H/weekly-<yyyy-mm-dd>.md`: the themes, the decisions and, for each accepted fix, the
   theme that the next weeks must show less often.

**CI mode:** do not apply a fix and do not write a backlog task. Write each fix and each task
to `$R/weekly.md` with the decision "proposed (auto, CI)". A person reads the file and
decides. Write `status.json` with exit code 0.

## Schedule

After the first run, the orientation and the collector exist. A nightly run is phase 1 with the
saved collector, phase 2, and phases 3 to 5, in CI mode. Run the weekly review once a week.
README.md § Run in CI has the commands and the permission rules.
