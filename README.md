# sdlc

Claude Code skills that measure the quality of agent context in an engineering team.

Context quality is two numbers: the cost of a run (does the agent find knowledge, or rediscover it every time?) and the success rate of a run (how often does a human have to step in?). These skills turn history that you already have into signals for both.

| Skill | Signal | What it answers |
|---|---|---|
| [`historical-replay`](skills/historical-replay/) | Git history | Replays past tasks with and without your agent context. Which classes of tasks need no harness, which context files the agent never opens, and where context turns a fail into a pass. |
| [`session-review`](skills/session-review/) | Claude Code sessions | Sorts human turns into answers and interventions, and checks whether the missing knowledge was in a file the agent did not read or was not there at all. Nightly collection, weekly review. |

## Install

Copy a skill folder into your project or user skills folder:

```bash
git clone https://github.com/trivanhobby/sdlc
cp -r sdlc/skills/historical-replay .claude/skills/
cp -r sdlc/skills/session-review .claude/skills/
```

Then run `/historical-replay` or `/session-review` in Claude Code. Each skill README has the details, the cost and the limits.

## Run in CI

Both skills run fully headless with `--ci`. Each STOP becomes an automatic decision, and the report records it for a later audit. Exit codes and a GitHub Actions example are in each skill README.

## Privacy

Both skills read your code, your history and your agent sessions. Keep the run outputs local. Do not commit them to a public repository.

## License

MIT
