---
name: historical-replay
description: Replay past, merged tasks of one class from git history to measure what the agent context (CLAUDE.md, AGENTS.md, .claude/) changes. For each task, two blind Claude Code runs start from the parent commit, one with the context files and one without them, and a blind review compares both with the merged change. Use when the user says "historical replay", "replay past tasks", "does our CLAUDE.md help", "which tasks need no harness", "/historical-replay", or before more work on context files for a class of tasks.
argument-hint: "[--class <task class>] [--last <n>] [--since <date>] [--ci] [--budget-usd <n>] [--root <dir>]"
---

# historical-replay

A merged change is a solved task. The commit message or the PR is the question, and the diff is
one good answer. Give the question to two blind agents at the parent commit. One agent has the
context files of the repository. The other agent does not have them. Compare both results with
the merged change. The difference shows what the context files give to the agent.

The skill does not change the files or the branches of the repository under test. Each arm is a
detached `git worktree` in a case folder outside the repository. `clean` removes the worktrees.

## Rules

- **No run sees the answer.** A worktree shares the object store with the repository, so later
  commits exist in it. `run-arm.sh` blocks the git commands that read history (`log`, `show`,
  `reflog`, `rev-list`, `cat-file`, `blame`, `checkout` and more), and `log` flags each one that
  ran. The reference diff stays in `<case>/answer/`, outside the arms. For a stricter setup, use
  `prepare --isolated`: each arm is then a plain copy with a new git repo of one commit, and no
  object of a later commit exists in it.
- **The "without" arm has no context files.** `prepare` removes them. The run loads only
  project settings and no auto memory, so the user-level `~/.claude/CLAUDE.md` does not load in
  either arm. The built-in skills of Claude Code load in both arms.
- **The log is the evidence.** Use the stream-json log of the run, not the report of the agent,
  for the files that it opened and for its cost.
- **A score is a signal, not a grade.** A merged diff is one good answer, not the only one. Read
  each miss before you call it a gap.
- **Keep the cost low.** Replay at most five tasks in one run. Set `--max-budget-usd` on each arm.

## CI mode

Use CI mode when the invocation has `--ci` or the words "ci mode", or when `REPLAY_CI=1` is set.
In CI mode, no step waits for a person. Each STOP becomes an automatic decision, and you append
each decision to `<root>/ci-decisions.md` as a line that starts with "auto-approved in CI:" or
"CI stop:". `<root>` is the folder that holds the case folders: the `--root` argument, or
`/tmp/replay/<repository name>`. `<budget>` is the `--budget-usd` argument, or 20 USD.

- **Package approval (step 3):** take the top candidates that `mine --pick` returns. For the
  simple start, use one per type: `--mixed --per-type 1`. Give `--min-words 10` and
  `--record <root>/ci-decisions.md`. If `mine` exits with 4, stop.
- **Requirements gate (step 6):** drop each task whose `requirements.md` fails `replay.py check`.
  Do not fill a gap by guess. Record each dropped task as "CI stop: <task>: <problem>".
- **Budgets are hard caps:** give `--max-budget-usd` to each arm and each review. Before each arm
  and each review, run `python3 -I $S/replay.py spent --root <root> --cap <budget>`. If it exits
  with 5, stop all runs.
- **Report:** copy `ci-decisions.md` into the report under "Automatic decisions".
- **Exit code:** end with `python3 -I $S/replay.py ci-status --root <root> --cap <budget>`, and
  return its exit code: 0 completed, 1 incomplete or script error, 4 no task passed the criteria,
  5 budget cap reached, 6 no task has complete requirements.

The scripts are in `scripts/` next to this file. Below, `$S` is that folder, and `$C` is a case
folder outside the repository, for example `/tmp/replay/<class>/<task>`.

## Step 1. Pick a task class, or use the simple start

Ask the user for one class of tasks, for example "fix a bug in one module" or "add a field to
an API". Pick a class that also comes up in the next months of work. Ask for the number of
tasks (default 3, maximum 5) and the time window (default 6 months).

If the user gives no class, use the simple start. It tries one task of each type, so that the
user sees where context matters before the user picks a class.

1. Orient. Read the `README`, the agent context files (`CLAUDE.md`, `AGENTS.md`, `.claude/`),
   the commit subjects of the window and the titles of the merged PRs. Find the kinds of work
   that the team does in this repository.
2. List candidates with a type guess, the body length and at most five rows per type:

   ```sh
   python3 -I $S/replay.py mine --repo . --since "6 months ago" --mixed [--per-type 5]
   ```

   The type guess comes from the commit subject: `fix`, `feature`, `refactor`, `config`,
   `deps`, `docs`, `tests` or `other`. `--mixed` skips release, merge and revert commits. The
   guess is a hint only. Read each candidate and set the type yourself.
3. Pick 3 to 5 tasks, each of a different type. Each task must pass the criteria of step 2. For
   each task, record the type and one sentence on why its statement is good enough, for example
   "the PR body names the failing input and the expected result".
4. Continue at step 3 (STOP). Use the same pipeline for each task. Group the report by type
   (see step 7).

## Step 2. Mine the history

List the candidate commits on the main line. Each row has the commit, its parent, the day, the
number of changed files and the subject.

```sh
python3 -I $S/replay.py mine --repo . --since "6 months ago" [--grep '<regex>'] [--max-files 40]
gh pr list --state merged --limit 200 --json number,title,body,mergeCommit,mergedAt
```

Keep a task only if it passes all criteria:

1. The commit message, the PR or the issue states the task clearly enough to work from without
   the diff.
2. The task is recent and matches the class.
3. The task is self-contained: one commit or one squashed PR, with a known parent.
4. Later commits that fix the same change are known. Find them with
   `git log --format='%h %s' <sha>..HEAD -- <files of the change>`.

For each task, write the task text to `$C/task.md` later (step 4). Do not copy the diff, the
file names of the diff or the follow-up commits into it.

Collect the requirements of each task. The arms get only the task statement. The reviewer gets
the full requirements:

- The task statement: the PR, the issue or the commit message.
- The story that the task belongs to.
- The parent item, for example an epic or a parent issue, when it holds scope or acceptance
  criteria.

`prepare` writes a first version to `$C/answer/requirements.md`, outside the arms (step 4).

If no task passes the criteria, stop. Report it as a finding: the team does not write task
statements that an agent can work from.

## Step 3. STOP: the user approves the package

Show a table of the tasks: id, subject, parent, commit, changed files, follow-ups, the checks
that apply. Ask the user to approve, remove or replace each task. Do not start a run before the
user says yes. Each run costs tokens and time.

## Step 4. Prepare each case

```sh
python3 -I $S/replay.py prepare --repo . --base <sha>^ --head <sha> --case $C \
  [--context CLAUDE.md AGENTS.md '.claude/*' ...] [--ids <issue id> <keyword>]
```

`prepare` writes:

- `$C/with/`: a detached worktree at the parent commit, with all files.
- `$C/without/`: a detached worktree at the parent commit, without the context files. Git
  marks the removed files `skip-worktree`, so `git status` and `git diff` do not show them. The default globs are
  `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `.claude/*` and `.mcp.json`, in every folder.
- `$C/answer/actual.json`: the reference commit, the files that it changed, the removed context
  files, and the start commit of each arm. `$C/answer/reference.diff`: the reference diff.
- `$C/answer/requirements.md`: three sections, each with its source. "Task statement" is the
  commit message, or the PR body when `gh` and a GitHub remote exist. "Story" is the issue that
  the PR closes. "Parent item" is the issue that the story names with "Part of #n", "Epic: #n"
  or "Parent: #n". A section with no source says TODO. Fill it from the tracker that the user
  named, and write the source, for example a tracker key. If the task has no story, write
  "none". If the parent item holds no scope, write "not relevant: <reason>".

`--ids` lists the files at the parent commit that name the task, for example a plan or a TODO
note. Read each one. If it holds the answer, remove it from both arms, or skip the task.

Write the task text to `$C/task.md`. Use the same text for both arms.

## Step 5. Run two blind arms

```sh
$S/run-arm.sh $C with    --model sonnet --max-budget-usd 2
$S/run-arm.sh $C without --model sonnet --max-budget-usd 2
```

Run the two arms in parallel. Use the same model and the same budget for both. Each run is a
headless `claude -p` session in the arm folder, with project settings only, no auto memory, no
MCP servers, no web tools, no subagents and no git history commands. A shell command stops
after `REPLAY_BASH_TIMEOUT_MS` (default 10 minutes), and the run stops after `REPLAY_TIMEOUT_S`
(default 45 minutes). A test suite that waits for a database can otherwise hold a run open. Each run writes `$C/<arm>.jsonl`. The "without" prompt has one more
line: "Do not look for agent context files outside this folder."

Read the log of each run:

```sh
python3 -I $S/replay.py log --case $C --arm with
python3 -I $S/replay.py log --case $C --arm without
```

The result gives the cost, the turns, the files that the run opened (with Read, Glob, Grep, or
in a shell command), the context files and skills that it opened, each access outside the arm,
each git command that read history (`denied:` marks a command that the rules refused), and, in
the "without" arm, each mention of a removed context file. `git ls-files` still lists the names
of the removed files in a worktree. If `outside`, `history` or `removed_named` is not empty, read
it. A read
of `answer/`, of the other arm or of a later commit makes the run invalid. Run the arm again in
a new case folder.

The root `CLAUDE.md` loads into the "with" run at the start. It does not show in `opened` unless
the agent also opens it with a tool.

## Step 6. Compare the reference and both runs

1. Score the files of each arm against the reference. This also writes `$C/<arm>.diff`.

   ```sh
   python3 -I $S/replay.py score --case $C --arm with
   python3 -I $S/replay.py score --case $C --arm without
   ```

2. Check out the reference commit and run the checks of the repository in all three folders. Find
   the checks in the CI config, `Makefile`, `package.json` or `CLAUDE.md`.

   ```sh
   python3 -I $S/replay.py reference --case $C   # a worktree at $C/reference/
   ```

3. Make sure that the requirements are in place:

   - [ ] The task statement is present, with its source.
   - [ ] The story is present with its source, or the section says "none".
   - [ ] The parent item is present with its source, or the section says "not relevant" and
     gives a one-line reason.

   ```sh
   python3 -I $S/replay.py check --case $C
   ```

   `review.sh` runs the same check and refuses to start when it fails.
4. Hide the labels:

   ```sh
   python3 -I $S/replay.py blind --case $C   # writes $C/review/{A,B,C}.diff
   ```

5. If the checks ran, write their results per label to `$C/checks.md`. Use
   `$C/answer/blind-key.json` for the labels. Do not give the key or the arm names to a
   reviewer. If the checks did not run, write no file.
6. Run the blind review:

   ```sh
   $S/review.sh $C   # add --dry-run first to see the commands
   ```

   The default flags are `--model claude-opus-5-5 --max-budget-usd 5`. The budget applies to
   each check: the reviewer and each cross-check. Give other flags after the case folder to
   change them. `review.sh` starts one reviewer and three cross-checks in `$C/review/`, with read
   tools only. The reviewer gets the full requirements, the check results and the follow-up
   commits. It judges each diff against the requirements, and names the scope that a diff adds
   beyond them, the reference included. It gives each
   diff one verdict: pass, partial or fail, with a reason. Each cross-check reads one diff
   against the other two, and lists what the diff missed and what it got wrong. The results go
   to `$C/review.txt`.
7. Record the verdicts by label. Then use `$C/answer/blind-key.json` to name the arms.

The follow-up commits show what the reference missed. Do not mark a run as a fail for a gap that
the reference also had.

Write the verdicts and the scores to `$C/review.md`. Then remove the worktrees. The logs, the
diffs and `answer/` stay in the case folder.

```sh
python3 -I $S/replay.py clean --case $C
```

## Step 7. Report

Write one report per class.

```markdown
# Historical replay: <class>

Repository: <name> at <commit>. Window: <dates>. Tasks: <n> approved of <m> found.

## Automatic decisions (CI mode only)
<the lines of ci-decisions.md: "auto-approved in CI: ..." and "CI stop: ...">

## Requirements
| Task | Task statement source | Story source | Parent item source |
|---|---|---|---|

## Results per task
| Task | Type | Reference checks | Without context | With context | Cost without | Cost with |
|---|---|---|---|---|---|---|

## Results per type (simple start only)
| Type | Tasks | Without context | With context | Context changed the outcome |
|---|---|---|---|---|

Suggest the first task class: the type where the context changed the outcome, or else the type
with the most work in the window.

## Tasks that need no harness
The "without" run passed. These tasks are candidates for automation as they are.

## Context that turned a fail into a pass
The "with" run passed and the "without" run failed. Name the context file that made the
difference, from the `context_opened` list of the log.

## What both runs missed
The fact, the convention, the command or the fixture that was missing. Where it must live.

## Context files never opened
| File | Runs that opened it | Runs that did not |
|---|---|---|

## Cost
Cost and turns of each run, from the log.

## Findings
Three to five findings, each with the task ids as evidence.
```

## Tests

```sh
python3 -I scripts/test_replay.py
```

Add a test there for each change to `replay.py`.
