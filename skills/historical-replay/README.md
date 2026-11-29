# historical-replay

A Claude Code skill that measures what your agent context files do. It replays past, merged
tasks from git history. Each task gets two blind runs from the parent commit: one with
`CLAUDE.md`, `AGENTS.md` and `.claude/`, and one without them. A blind review compares both runs
with the change that the team merged.

## What it does

1. You pick one class of tasks, for example "fix a bug in one module".
2. The skill mines the git history for recent, self-contained tasks with a clear statement.
3. It stops and shows you the task package. Nothing runs before you approve it.
4. For each task, it adds two detached `git worktree`s at the parent commit, outside the
   repository. The "without" worktree has no context files.
5. It runs `claude -p` in each worktree with the same task text, model and budget.
6. It reads the run logs: the cost, the turns, the files that each run opened, and each git
   command that read history.
7. It scores the changed files of each run against the reference, runs the checks of the
   repository, and gives the three diffs to a reviewer under random labels A, B and C.
   Cross-check agents list what each diff missed.
8. It removes the worktrees.

A worktree shares the object store with the repository, so the skill blocks the git commands
that read history. `prepare --isolated` uses plain copies with no history in place of worktrees.

## What you get

A report per task class:

- Tasks that need no harness: the run without context passed.
- Context that turned a fail into a pass, with the file that made the difference.
- What both runs missed, and where that fact must live.
- Context files that no run opened.
- Cost and turns per run.

## Install

The skill is a plain Claude Code skill in `skills/historical-replay/` of
`https://github.com/trivanhobby/sdlc`. Copy that folder into `.claude/skills/` of your project, or
into `~/.claude/skills/` for all projects:

```sh
git clone https://github.com/trivanhobby/sdlc /tmp/sdlc
cp -r /tmp/sdlc/skills/historical-replay .claude/skills/      # one project
cp -r /tmp/sdlc/skills/historical-replay ~/.claude/skills/    # all projects
```

Then run it in Claude Code as `/historical-replay`.

You need `git` 2.17 or later, Python 3.12 or later, and the `claude` CLI. `gh` is optional. With
`gh` and a GitHub remote, `mine --mixed` reads the PR body of each squash-merged commit.

## Quick start

If you do not know which tasks to test, give no class:

```text
/historical-replay
```

The skill reads the README, the agent context and the recent history of the repository. It
picks 3 to 5 past tasks with a clear statement, each of a different type: for example a bug fix,
a small feature, a refactor, a config or dependency change, and a docs or tests change. It shows
you the list and waits for your yes. Then it runs the full pipeline on each task. The report
groups the results by type and suggests the type to use as your first task class.

To see the candidates yourself:

```sh
python3 -I .claude/skills/historical-replay/scripts/replay.py mine --repo . --mixed
```

## Run

In Claude Code, in the repository under test:

```text
/historical-replay --class "fix a bug in one module" --last 3
```

You can also run the scripts by hand:

```sh
S=.claude/skills/historical-replay/scripts
C=/tmp/replay/t1                         # outside the repository
python3 -I $S/replay.py mine --repo . --since "6 months ago"
python3 -I $S/replay.py prepare --repo . --base <sha>^ --head <sha> --case $C
$EDITOR $C/task.md                       # the task text, with no hint of the diff
$S/run-arm.sh $C with    --model sonnet --max-budget-usd 2
$S/run-arm.sh $C without --model sonnet --max-budget-usd 2
python3 -I $S/replay.py log   --case $C --arm with
python3 -I $S/replay.py score --case $C --arm with
python3 -I $S/replay.py reference --case $C
$EDITOR $C/answer/requirements.md        # fill the story and the parent item, or "none"
$S/review.sh $C                          # blind reviewer and cross-checks
python3 -I $S/replay.py clean --case $C
```

## Requirements

The arms get only the task statement in `task.md`. The reviewer gets the full requirements in
`<case>/answer/requirements.md`: the task statement, the story and the parent item, each with
its source. `prepare` writes a first version from the commit, or from the PR and its linked
issues when `gh` is installed. `review.sh` refuses to start until each section is filled. Write
"none" for a task with no story, and "not relevant: <reason>" for a parent item with no scope.
The reviewer judges each diff against the requirements and names the scope that a diff adds
beyond them.

## Run in CI

Add `--ci` to the invocation, or set `REPLAY_CI=1`. In CI mode, each STOP becomes an automatic
decision:

- The skill takes the newest candidates that pass the criteria. For the simple start, it takes
  one per type.
- It drops a task with incomplete requirements. It does not review that task.
- `--max-budget-usd` on each run and `--budget-usd` for the whole run are hard caps.

Each decision goes to `ci-decisions.md` and into the report, so a person can audit it later.

| Exit code | Means |
|---|---|
| 0 | The run completed. |
| 1 | No case has a review, or a script failed. |
| 4 | No task passed the criteria. |
| 5 | The budget cap was reached. |
| 6 | No task has complete requirements. |

GitHub Actions example:

```yaml
name: historical-replay
on:
  workflow_dispatch:
  schedule:
    - cron: "0 6 * * 1"
jobs:
  replay:
    runs-on: ubuntu-latest
    timeout-minutes: 120
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0               # the skill needs the history
      - run: npm install -g @anthropic-ai/claude-code
      - name: Replay
        env:
          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
          GH_TOKEN: ${{ github.token }}
          REPLAY_CI: "1"
        run: |
          claude -p "/historical-replay --ci --budget-usd 20 --root $RUNNER_TEMP/replay" \
            --allowedTools "Skill" "Read" "Glob" "Grep" "Write(/${RUNNER_TEMP}/replay/**)" \
              "Bash(python3 -I .claude/skills/historical-replay/scripts/*)" \
              "Bash(.claude/skills/historical-replay/scripts/*)" "Bash(git log*)" "Bash(gh pr *)" \
            --permission-mode dontAsk
      - name: Exit code of the replay
        if: always()
        run: python3 -I .claude/skills/historical-replay/scripts/replay.py ci-status --root "$RUNNER_TEMP/replay" --cap 20
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: historical-replay
          path: |
            ${{ runner.temp }}/replay/**/REPORT.md
            ${{ runner.temp }}/replay/ci-decisions.md
            ${{ runner.temp }}/replay/*/review.txt
```

`Write(//path/**)` is the rule form for an absolute path, so the rule starts with `/` before
`$RUNNER_TEMP`. The last `ci-status` step sets the exit code of the job. The `claude -p` step can exit with 0
even when the replay stops early.

## Cost

Each task costs two agent runs plus the review agents. The cost depends on the size of the
repository, the task and the model. Set `--max-budget-usd` on each arm. The skill replays at
most five tasks in one run.

## Example run on a small production service

3 small configuration tasks on a small production service. The repository checks did not run,
because the machine had no JDK. The verdicts come from the blind reviewer only.

The service has about 150 tracked files, a `CLAUDE.md`, an `AGENTS.md` and a `.claude/` folder.
Each arm ran with `--model opus` and `--max-budget-usd 4`.

| Task | Changed files in the reference | Without context | With context | Cost without | Cost with | Turns without / with |
|---|---|---|---|---|---|---|
| T1 | 4 | pass | pass | 0.30 USD | 0.34 USD | 11 / 10 |
| T2 | 1 | pass | pass, and it updated one more stale doc line | 0.20 USD | 0.20 USD | 6 / 5 |
| T3 | 1 | pass | pass | 0.39 USD | 0.33 USD | 12 / 9 |

- The six arm runs cost 1.77 USD. The reviewer and the cross-checks cost 1.24 USD. The total
  was 3.01 USD.
- The blind review gave the reference diff a pass in 1 task, a partial in 1 task and a fail in
  1 task. In 2 of 3 tasks, the reference held a fact that the task text did not give.
- The context did not turn a fail into a pass in any task.
- The "with" runs opened 2 of 7, 1 of 3 and 1 of 3 context files. 9 of 13 context files were
  never opened.
- No run used a git history command. All 6 runs read paths outside the worktree, for example
  the Java install folders and the local package cache. A package cache can hold a later version,
  so read the `outside` list.

## Limits

- The diff of the reference is one good answer, not the only one. Read each miss.
- A run with the `Bash` tool can read outside its folder. The log flags each path outside the
  arm, each shell command with `..`, and each git command that read history. Read those lists
  before you trust a run.
- Local package caches, for example `~/.m2` or the npm and pip caches, can hold versions that
  are newer than the parent commit. A run can read them. The log flags each such path in
  `outside`, but it does not block the read.
- In a worktree, `git ls-files` still lists the names of the removed context files. The log
  flags it. Use `prepare --isolated` if the names alone are a leak for your test.
- A shell command stops after 10 minutes, and a run stops after 45 minutes. Change this with
  `REPLAY_BASH_TIMEOUT_MS` and `REPLAY_TIMEOUT_S`.
- If you never accepted the trust dialog for the repository in Claude Code, the runs ignore the
  `permissions.allow` rules of its `.claude/settings.json`. The trust of a worktree follows the
  main repository.
- The root `CLAUDE.md` loads at the start of the "with" run. The log shows only the files that
  the agent opened with a tool.
- The built-in skills and plugins of Claude Code load in both arms. Your user settings, user
  `CLAUDE.md`, MCP servers and auto memory do not load.

## Tests

```sh
python3 -I scripts/test_replay.py
```

## License

MIT. See `LICENSE`.
