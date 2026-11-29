# session-review

A Claude Code skill that measures the context of your agent from your real sessions. It reads
the Claude Code transcripts, counts where a person had to step in, finds out if a file already
held the missing knowledge, and writes short advice for the harness.

## What it measures

Context quality is how much more efficient the agent is on the work that you give it. The skill
measures two numbers:

- **Cost of a run:** tokens, agent minutes, and the discovery work before the first edit (tool
  calls, reads, searches). Good context lets the agent find knowledge cheaply. Poor context makes
  it discover the same knowledge again in each session.
- **Success rate of a run:** the human interventions. A unit with no intervention is clean.

## Why it ships no collector

Each setup is different: one repository or many, GitHub or GitLab or no PR host, a tracker key
or none, sessions on one machine or exports from a team. The skill fixes what the collection
must cover and how to check it. The agent writes the collector for your setup and keeps it for
the next run.

## How it works

0. **Orientation (once).** The agent looks for each source: the repositories, the tracker key
   format, the PR host, the docs and the session store (`~/.claude/projects/`). It asks you only
   what it cannot find, and writes the answers to `orientation.md`. The next run reuses them.
1. **Collect.** The agent writes a collector for your setup to a fixed output contract, saves
   it next to `orientation.md`, and runs it. Two modes:
   - **Mode A, work packages.** One package for each finished task: the task id, the
     requirement, the commits and the diff, the PR description, the review comments and the
     follow-up fixes, the docs touched, and the sessions of exactly that task, each with its
     match reason.
   - **Mode B, raw sessions.** One unit for each session with human turns in a date range.
2. **Quality control.** The agent checks its own output: each package has a requirement and a
   commit, each session match has a reason, the counts reconcile, the turns are human, and the
   read list and the token count agree with the raw transcript. It spot-checks packages against
   the source. Then it stops and shows you the result.
3. **Attribute (level 1).** One agent for each unit marks each human turn as an answer (to a
   question of the agent) or an intervention, and classifies the interventions: missing
   context, correction, nudge, tooling, direction.
4. **Check the knowledge (level 2).** A stronger agent checks each missing-context and
   correction turn: did a file exist that held the knowledge? The answer is `read`, `not read`
   or `missing`. The quality control checks it against the read list and the repository.
5. **Advise.** The recurring causes become short advice items, for example "point to
   `docs/testing.md` from `CLAUDE.md`".
6. **Weekly review.** The advice of the week becomes a small output: at most 5 small fixes and
   2 tasks for the harness backlog. It does not try to fix everything.

Run mode B each night with the saved collector, and the weekly review once a week.

## Install

Copy the folder into the skills folder of your project or of your user:

```sh
git clone https://github.com/trivanhobby/sdlc /tmp/sdlc
cp -r /tmp/sdlc/skills/session-review .claude/skills/session-review      # one project
cp -r /tmp/sdlc/skills/session-review ~/.claude/skills/session-review    # all projects
```

Then run `/session-review` in Claude Code. You need Claude Code and `git`. The skill ships no
script, so it has no Python requirement. The collector that the agent writes uses a language
that your machine has. A PR host CLI (`gh`, `glab`) is optional: it adds the PR text and the
review comments.

## Run

In Claude Code, in the repository to review:

```text
/session-review packages --since 14d     # mode A: finished tasks
/session-review sessions --since 1d      # mode B: the sessions of the last day
/session-review weekly                   # the weekly review of the advice
```

## Run in CI

CI mode (`--ci`, or `SESSION_REVIEW_CI=1`) runs with no person. Each stop becomes an automatic
decision, and `decisions.md` and the report list each one for audit. The weekly review only
proposes fixes. It applies nothing.

Before the first CI run, run `/session-review` once by hand. It writes `orientation.md` and the
collector. CI mode does not guess the orientation. With no `orientation.md` it stops with exit
code 2.

| Exit code | Meaning |
|---|---|
| 0 | Done |
| 2 | No `orientation.md` |
| 3 | Quality control failed |
| 4 | No sessions in the range |
| 5 | The run stopped early, for example at the budget limit (no `status.json`) |

The agent writes the exit code to `status.json` in the run folder. The CI step reads it.

The runner must see the session transcripts. A hosted runner does not have them. Use a
self-hosted runner on the machine that holds `~/.claude/projects/`, or a cron job there.

```yaml
# .github/workflows/session-review.yml
on:
  schedule: [{cron: "0 5 * * *"}]
jobs:
  review:
    runs-on: self-hosted          # the machine with ~/.claude/projects
    steps:
      - uses: actions/checkout@v4
      - name: Review the sessions of the last day
        env:
          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
          SESSION_REVIEW_CI: "1"
        run: |
          R="$HOME/.session-review/myrepo/$(date -u +%F)"
          mkdir -p "$R"
          claude -p "/session-review sessions --since 1d --setup myrepo --ci --run $R" \
            --max-budget-usd 5 \
            --allowedTools "Read,Grep,Glob,Agent,Bash(python3 -I $HOME/.session-review/myrepo/collector/*),Edit(/$R/**),Write(/$R/**)"
          code=$(sed -n 's/.*"exit_code": *\([0-9]*\).*/\1/p' "$R/status.json" 2>/dev/null)
          echo "R=$R" >> "$GITHUB_ENV"
          exit "${code:-5}"
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: session-review
          path: ${{ env.R }}/report.md
          retention-days: 7
```

- `Edit(/$R/**)` and `Write(/$R/**)` limit the file tools to the run folder. A rule that starts
  with `//` is an absolute path, and `$R` already starts with `/`.
- The `Bash` rule allows only the saved collector. Make sure that the collector writes only to
  the run folder that it gets as an argument. Mode A also needs read-only `git` and `gh`
  commands, for example `Bash(git log *)`, `Bash(git show *)`, `Bash(gh pr view *)`.
- For cron, use the same `claude -p` line and the same exit code step.

Keep the artifacts private. The report holds redacted quotes, but the run folder holds prompts
and code from the sessions. Upload only `report.md`, to a private repository.

## Share the collector

The collector holds no transcript data. A team can commit it to `.claude/session-review/` in the
repository, so that each person and the CI runner use the same collector. Keep
`orientation.md` there too if it holds no private paths. Keep the run folders outside the
repository.

## Files

| File | Content |
|---|---|
| `SKILL.md` | The phases and the STOP points |
| `references/definitions.md` | Unit, task key, session match, human turn, classes, knowledge check, advice |
| `references/coverage.md` | What each unit must hold, and the output layout |
| `references/collector.md` | How to write the collector, and the pitfalls of the session JSONL |
| `references/qc.md` | The checks on the collection and on the claims |
| `references/attributor.md` | The prompt for the level 1 agents |
| `references/knowledge-check.md` | The prompt for the level 2 agent |

## Privacy

Session transcripts hold your prompts, your code, file contents, command output and sometimes
secrets. Keep the setup folder (`~/.session-review/<repo>/`: `orientation.md`, the collector, and one
run folder for each date) and the reports on your machine. Do not
commit the collected units or the claims. Advice quotes pass a redaction step (home paths,
emails, tokens, private addresses, names), but read each quote before you share an advice item.
Review the sessions of another person only with the consent of that person.

## Limits

- The collector is new code for each setup. The quality control catches the common errors, but
  read its result before you trust the numbers.
- A session that covers two tasks goes in full into both packages, marked `shared`. A later
  version can split it by turn.
- Cost in USD needs `costUSD` fields in the transcripts or prices that you give. Else the report
  shows tokens.
- The classes come from an agent. The quality control checks the quotes and the paths, not the
  judgment.

## License

MIT. See `LICENSE`.
