# session-review: quality control

Run these checks on the collected output before the analysis starts. Write the result to
`<run>/qc.md`: one row for each check, with `pass` or `fail`, the numbers, and the evidence.
Run the checks with a script or by hand. A check that you did not run is a fail.

## Checks on the collection

| # | Check | Mode | Pass when |
|---|---|---|---|
| Q1 | Layout | A, B | Each unit folder has the required files of `coverage.md`, and each required field is present |
| Q2 | Requirement and commits | A | Each package has `requirement_source` other than `none`, and at least 1 commit |
| Q3 | Match reason | A | Each session of each package has a non-empty `match` list |
| Q4 | No silent assignment | A | Each session in `units/` has a match reason, and each session in `unassigned` has a reason |
| Q5 | Counts reconcile | A, B | `sessions_found` = `sessions_with_human_turns` + `sessions_headless_only` + `sessions_empty`, and `sessions_with_human_turns` = `sessions_assigned` + `sessions_unassigned`, and the session files in `units/` agree with `sessions_assigned`. In mode B, `units` = `sessions_assigned` |
| Q1b | Totals agree | A, B | In each unit, `metrics` agrees with `files.json` and `turns.json`: the counts of reads, searches, edits and turns, and each `discovery` count is at most its total |
| Q6 | Turns are human | A, B | In the 2 units with the most turns, each turn in `turns.json` is a message that a person typed: no tool result, no system tag, no session command, no subagent message |
| Q7 | Reads verified | A, B | In the session with the most tool calls, the reads, searches and edits of `files.json` agree with the `tool_use` calls of the raw JSONL. Check at least 10 calls, and each shell command in them, call by call. Also read 10 parsed shell commands that hold quotes or pipes |
| Q8 | Tokens counted once | A, B | In 1 session, the output tokens in `metrics.tokens` equal the sum over distinct `message.id` values in the raw JSONL |
| Q9 | Spot check | A | For 2 packages, the commits, the files and the requirement agree with `git log`, `git show` and the PR or the issue in the source |
| Q10 | Scope | A, B | Each unit is in the time range of `index.json`, and each session started in a folder of the scope |

## Warnings (show them, do not fail)

- A package with no session: the task ran outside Claude Code, or in a folder outside the
  scope.
- A session marked `shared`.
- More than 30 % of the sessions with human turns are unassigned: the key format or the scope can
  be wrong.
- A unit with more than 300 distinct files read, or a read path that is not a file name (for
  example `.`, `/dev/null`, a sed script): the shell parsing can be wrong.
- Almost all sessions are headless: check if `orientation.md` must say that the work runs headless.
- No `tokens` in any unit: the transcripts have no `usage` field.

## On a fail

1. Find the cause in the collector, not in the output. Do not edit the output by hand.
2. Fix the collector, run it again into a new run folder, and run all checks again.
3. Write the fix in `collector/README.md` under "Known limits" or "Changes".
4. After 2 failed rounds on the same check, STOP and show the user the check, the evidence and
   the cause.

## Checks on the claims (after the analysis)

Run these after the attribution (level 1) and after the knowledge check (level 2).

| # | Check | Pass when |
|---|---|---|
| K1 | Known turn | Each claim names a unit and a turn id that exist in `turns.json` |
| K2 | Exact quote | Each quote is an exact substring of the turn text |
| K3 | Class | Each class is one of S, A, X, C, N, T, D. X, C, T and D have a quote |
| K4 | One claim for each turn | Each turn of each unit has exactly one claim |
| K5 | Knowledge answer | Each X and C claim has `had`: `read`, `not read` or `missing` (level 2) |
| K6 | Path | `read` and `not read` have a path that exists in the repository (at `base` in mode A, with `git cat-file -e <base>:<path>`). `missing` has no path |
| K7 | Read before the turn | For `read`, `files.json` has an `ok` read of the path with `turn_before < k` for turn `Tk`. For `not read`, it has none |

If a claim fails, send the failure back to its agent one time. If it fails again, drop the claim
and count it in the report.
