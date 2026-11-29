# session-review: definitions

The run order is in `../SKILL.md`. This page holds the definitions that the collector, the
quality control and the analysis apply. The output layout is in `coverage.md`.

## What the review measures

Context quality is how much more efficient the agent is on the target activities. The review
measures two numbers for each unit:

- **Cost of a run.** The tokens, the agent minutes and the discovery work (tool calls, reads and
  searches before the first edit). Good context lets the agent find knowledge cheaply. Poor
  context makes the agent discover the same knowledge again in each session.
- **Success rate of a run.** The number of human interventions. A unit with no harness
  intervention is a clean unit.

## Unit

- **Mode A (work package):** one task, with its requirement, its code change, its review and the
  sessions of exactly that task.
- **Mode B (raw session):** one session with at least one human turn, in a date range.

## Task key (mode A)

The key of a task comes from the tracker format in `orientation.md`. Look for it in this order:

1. a tracker key in a commit message, a PR title or a PR description (for example `ABC-123`).
2. an issue that a commit or a PR closes (`Fixes #12`).
3. the key in a branch name.
4. a squashed PR number (`(#12)` at the end of a commit subject).
5. the branch name, when the work has no key.

## Session match (mode A)

A session belongs to the repository when its first `cwd` is the repository, a folder in it, or
one of its git worktrees. It joins the task with the strongest match:

| Match | Rule | Score |
|---|---|---|
| `key` | A human turn of the session names the key | 3 |
| `branch` | The session ran on a branch of the task (`gitBranch`) | 2 |
| `files` | The session edited a file of the task, from 2 days before the first commit to 1 day after the last commit | 1 |

A tie joins all tied tasks, and the match record marks the session as `shared`. A shared session
counts in each of its tasks, so read its turns with care. A session with no match is unassigned.
Record it with the reason.

## Human turn

A human turn is a `user` message on the main thread that a person typed. These are not human
turns:

- a tool result, a skill load (`isMeta`), a compaction summary (`isCompactSummary`).
- a message on a subagent thread (`isSidechain`).
- a system reminder, command output, a caveat, a task notification, a shell echo. These start
  with a tag such as `<system-reminder>`, `<local-command-stdout>`, `<task-notification>` or
  `<bash-stdout>`.
- a session command, for example `/clear`, `/compact`, `/model`, `/resume` or `/mcp`.
- the prompt of a headless run (`entrypoint: sdk-cli`), unless `orientation.md` says that the
  work runs headless.

The kinds are `text`, `command` (a slash command that is not a session command) and `interrupt`
(`[Request interrupted by user]`). An answer in an `AskUserQuestion` dialog is a tool result, not
a human turn. Count these answers apart.

`asked` is true when the agent asked just before the turn: its last text has a `?` in its last
400 characters, or its last tool call was `AskUserQuestion` or `ExitPlanMode`. It is a hint for
the attribution, not a verdict.

## Time

The gap before a human turn is waiting time. A gap of more than 30 minutes is away time. Each
other gap is agent time.

## Files read, searched and edited

- **A read** is a `Read` call, or a file argument of `cat`, `head`, `tail`, `less`, `more`, `bat`,
  `nl`, `wc`, `sed`, `awk` or `jq` in a shell command. A read that failed counts as not read.
- **A search** is a `Grep` or `Glob` call, or a `grep`, `rg`, `find`, `fd`, `ag`, `git grep` or
  `ls` command.
- **An edit** is a `Write`, `Edit`, `MultiEdit` or `NotebookEdit` call that did not fail.
- A path in the repository or in a worktree becomes repository-relative. A path under the home
  folder starts with `~`.
- `turn_before` is the number of human turns before the call. A read with `turn_before < k` came
  before turn `Tk`.

## Classes of a human turn

The attribution agent gives each human turn one class.

| Class | Name | Meaning | Harness signal |
|---|---|---|---|
| S | start | The prompt that starts a task | None |
| A | answer | The agent asked a question, proposed a plan or asked for approval, and the person answered | Expected. Many A turns can show a workflow with too many stops |
| X | context | The person gives a fact that the agent did not find: a convention, a location, a command, a domain rule | A gap in the context |
| C | correction | The agent went the wrong way or claimed done, and the person redirects or rejects | A gap in a rule or a skill, or a rule that the agent did not obey |
| N | nudge | "ok", "continue", "go on", with no new information, where the agent stopped with no need | The agent stops too early |
| T | tooling | Recovery from a block, a broken shell, an auth or environment failure | Friction in the harness |
| D | direction | A scope change or a decision that only a person can make | Counted, never advice |

S and A are answers. X, C, N, T and D are interventions. X, C, N and T are harness
interventions: they count toward the success rate.

## Knowledge check (level 2)

For each X and C turn, the knowledge agent answers one question: did a file exist that held the
knowledge that the person gave?

| `had` | Meaning | Fix |
|---|---|---|
| `read` | The file exists, and the agent read it before the turn | Discipline: the agent read it and did not apply it. Make the rule shorter, stronger or nearer to the work |
| `not read` | The file exists, and the agent did not read it before the turn | Discoverability: point to the file from `CLAUDE.md`, a skill or the place where the agent looked |
| `missing` | No file in the repository holds it | Content: add the fact to the context |

`qc.md` § Claims checks each answer against `files.json` of the unit and against the repository
(at the base commit of the task in mode A).

## Advice

An advice item is one short, actionable change to the harness. Write one JSON object for each
line of `advice.jsonl`:

```json
{"theme": "test-command", "class": "X", "had": "not read",
 "advice": "Point to docs/testing.md from CLAUDE.md under 'Before you commit'.",
 "place": "CLAUDE.md", "evidence": ["2026-11-10-1a2b3c4d/T003", "ABC-12/T007"],
 "quote": "<redacted quote, 200 characters at most>"}
```

- `theme` is a short kebab-case slug. Use the same slug for the same root cause in each run, so
  that the weekly review can group the items across nights. Read the themes of the earlier runs
  first.
- One item needs at least one evidence turn that passed the claims check.
- Write at most 7 items in one nightly run. Keep the ones with the most evidence turns.

## Redaction

Before a quote goes into `advice.jsonl` or a report, remove or replace:

- home paths (for example `/home/<name>` on Linux, and the same folder on macOS) with `~`.
- emails, tokens, keys, passwords and credentials in URLs.
- private IP addresses and internal host names.
- the names of people, with an initial.

Cut each quote to 200 characters.

## Weekly review

The weekly review reads the advice of the week. Its output is small:

- **Small fixes:** at most 5 changes of one file each (a pointer, a line in `CLAUDE.md`, a skill
  step). A theme that came up on 2 nights or more, or once with a severe effect, qualifies.
- **Backlog tasks:** at most 2 larger harness tasks (a new skill, a new script, a new hook).

The review does not fix everything. A theme below the bar stays in the advice files. A later
week can promote it.
