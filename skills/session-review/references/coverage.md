# session-review: coverage and output contract

The collector writes this layout. The quality control (`qc.md`) and the analysis read only this
layout. They do not read the sources again, except for the spot checks of `qc.md`.

## Folders

```text
~/.session-review/<setup>/                 one folder for each setup (a repository or a group of them)
  orientation.md                           where each source lives (SKILL.md, phase 0)
  collector/                               the collector that the agent wrote for this setup
    README.md                              how to run it, its inputs, its known limits
    <the script files>
  <yyyy-mm-dd>/                            one run folder for each run
    index.json                             the run: scope, counts, units, unassigned sessions
    units/<unit id>/
      unit.json                            the unit fields (below)
      turns.json                           the human turns of all sessions of the unit
      files.json                           the reads, searches and edits
      digest.md                            the turns with their context, for the attribution agent
      requirement.md                       mode A: the task text
      diff.patch                           mode A: the code change
      reviews.json                         mode A: the PR description, reviews and comments
    qc.md                                  the quality control result
    claims.json  tally.md  advice.jsonl  report.md   written by the analysis
  weekly-<yyyy-mm-dd>.md                   the weekly review
```

`<unit id>` is the task key in mode A (with `#12` written as `issue-12`), and
`<yyyy-mm-dd>-<first 8 characters of the session id>` in mode B. Use only letters, digits, `.`,
`_` and `-`.

## index.json

```json
{"mode": "A", "setup": "<name>", "created": "<ISO time>", "collector": "collector/<entry file>",
 "scope": {"repos": ["<path>"], "since": "YYYY-MM-DD", "until": "YYYY-MM-DD"},
 "counts": {"sessions_found": 12, "sessions_headless_only": 2, "sessions_empty": 1,
            "sessions_with_human_turns": 9, "sessions_assigned": 7, "sessions_unassigned": 2,
            "units": 4},
 "units": ["ABC-12", "ABC-15"],
 "unassigned": [{"session": "<id>", "start": "<ISO time>", "reason": "no key, branch or file match"}]}
```

`sessions_found` counts each session file in the scope and the range, headless runs included.
`sessions_found` = `sessions_with_human_turns` + `sessions_headless_only` + `sessions_empty`.
In mode B, `scope.repos` lists the folders of the scope, `sessions_assigned` = `units`, and
`unassigned` is empty.

## Dates

Use UTC for each date. A session is in the range when it has at least one human turn in the
range. Its date is the UTC date of its first event.

## Coverage: mode A (work package)

Each package covers one task. R is required. O is optional: write it when the source has it, and
write `null` or an empty list when it does not.

| Field in `unit.json` | R/O | Content |
|---|---|---|
| `id` | R | The task key |
| `title` | R | The issue title, the PR title or the first commit subject |
| `requirement_source` | R | `issue`, `pr`, `commit` or `none`, for the text in `requirement.md` |
| `branches` | R | The branch names of the task (can be empty for a squashed commit with no branch) |
| `commits` | R | At least 1: `{"sha", "date", "subject"}` |
| `base` | R | The parent commit of the first commit: the state before the task |
| `head` | R | The last commit of the task |
| `files_changed` | R | Repository-relative paths |
| `docs_touched` | R | The changed files that are docs: `*.md`, `*.rst`, `*.adoc`, `docs/`, ADRs. Can be empty |
| `prs` | O | `{"number", "url", "state"}`. The text is in `reviews.json` |
| `follow_ups` | O | Later commits that fix the same files for the same task: `{"sha", "date", "subject"}` |
| `issues` | O | `{"key", "url"}`. The text is in `requirement.md` |
| `sessions` | R | `{"session", "file", "start", "end", "match": ["key", "branch", "files"], "shared": false}`. Can be empty, and then `qc.md` flags it |
| `window` | R | `{"start", "end"}`: the time of the first and the last commit |

`requirement.md` holds the issue text and the PR description, in that order. If neither exists,
it holds the commit messages, and `requirement_source` is `commit`.

`diff.patch` holds the change of each commit of the task, oldest first (`git show --stat
--patch <sha>`).

`reviews.json` (O) holds `{"prs": [{"number", "body", "reviews": [{"author", "state", "body"}],
"comments": [{"author", "body"}], "inline": [{"author", "path", "body"}]}]}`.

A session that spans two tasks goes in full into both packages, with `shared: true` in each.
This is a known limit: a later version can split a session by turn.

## Coverage: mode B (raw session)

| Field in `unit.json` | R/O | Content |
|---|---|---|
| `id` | R | `<yyyy-mm-dd>-<8 characters of the session id>` |
| `title` | R | The first 100 characters of the first human turn |
| `sessions` | R | One entry: `{"session", "file", "start", "end", "cwd", "branches"}` |

## Both modes: the session part of each unit

`unit.json` also holds `metrics`:

| Field | R/O | Content |
|---|---|---|
| `human_turns` | R | Counts by kind: `{"text", "command", "interrupt"}` |
| `asked_before_turn` | R | The number of turns with `asked: true` |
| `ask_tool_answers` | R | The number of `AskUserQuestion` calls |
| `tool_calls` | R | The number of tool calls, and `tool_errors` |
| `files_read` | R | The number of distinct paths read, and `rereads` |
| `searches` | R | The number of searches |
| `files_edited` | R | The distinct paths edited |
| `discovery` | R | `{"edited": true, "calls_before_edit", "reads_before_edit", "searches_before_edit"}`: tool calls, `files.json` read entries and search entries before the first edit. With no edit, the totals |
| `time` | R | `{"agent_min", "waiting_min", "away_min", "start", "end"}` |
| `tokens` | O | `{"input", "output", "cache_write", "cache_read", "by_model": {...}}`, when the transcript has `usage` |
| `cost_usd` | O | From `costUSD` fields, or from the prices that the user gave in `orientation.md`. Else `null` |

`turns.json` is a list, in time order over all sessions of the unit:

```json
[{"id": "T001", "kind": "text", "at": "2026-11-10T09:01:00", "session": "<id>", "asked": false,
  "text": "<the full text that the person typed>"}]
```

`files.json`:

```json
{"reads":    [{"turn_before": 1, "tool": "Read", "path": "docs/testing.md", "ok": true}],
 "searches": [{"turn_before": 1, "tool": "Grep", "path": "src", "pattern": "export", "ok": true}],
 "edits":    [{"turn_before": 2, "tool": "Edit", "path": "src/app.py", "ok": true}]}
```

`digest.md` has one block for each human turn:

```text
### T002 [text] 2026-11-10T09:04:00 asked=yes
    tool Read(docs/guide.md) -> <result, cut to 300 characters; an error cut to 1500>
    tool Bash(make test) -> ERROR <result>
  agent> <the last 3 texts of the agent, each cut to 600 characters>
  HUMAN> <the turn text, cut to 3000 characters>
```

Show at most the last 8 tool calls between the previous turn and this turn. Start each session with a line
`## session <id> cwd=<cwd> branch=<branch>`.
