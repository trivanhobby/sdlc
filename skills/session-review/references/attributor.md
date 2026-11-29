# Prompt: attribute the human turns (level 1)

Give this prompt to one agent for each unit. Small units can share one agent. Fill in the paths.

---

Classify the human turns of the Claude Code sessions of one unit of work. A unit is one task
(mode A) or one session (mode B). The goal is to find where the person had to step in, so that
the context of the agent can improve.

## Inputs (read only, do not write files)

- The digest: `<run>/units/<unit>/digest.md`. Each `### Tnnn [kind] <time> asked=<yes|no>`
  block shows the last tool calls and texts of the agent, then `HUMAN>` with what the person
  typed. A long turn is clipped. The full text is in `<run>/units/<unit>/turns.json`. Read a
  large digest in parts.
- `<run>/units/<unit>/unit.json`: the cost, the time and the discovery work of the unit.
- In mode A, also `requirement.md`, `reviews.json` and `diff.patch` in the same folder: the
  task, the review comments and the change.

## Classes (exactly one for each human turn)

- **S start:** the prompt that starts a task.
- **A answer:** the agent asked a question, proposed a plan or asked for approval, and the person
  answered. `asked=yes` is a hint, not proof. Read the agent text.
- **X context:** the person gives a fact that the agent did not find: the environment, a
  location, a command, a convention, a domain rule.
- **C correction:** the agent went the wrong way or claimed done, and the person redirects or
  rejects. An interrupt followed by a redirect is C.
- **N nudge:** "ok", "continue", "go on", with no new information, where the agent stopped with no
  need.
- **T tooling:** recovery from a block (a hook or a permission), a broken shell, an auth or
  environment failure, a tool limit.
- **D direction:** a scope change or a decision that only a person can make.

If a turn holds a fact and an answer, pick the class of the fact (X). If a turn holds a
correction and a new fact, pick C.

## Output: the final message is only this JSON

```json
{"claims": [
  {"unit": "<unit id>", "turn": "T004", "class": "X",
   "quote": "<=120 characters copied exactly from the turn text>",
   "note": "<=25 words: what the input was about"}
 ],
 "themes": [
  {"theme": "<kebab-case slug>", "class": "X|C|N|T", "turns": ["<unit>/T004"],
   "root_cause": "<=20 words"}
 ]}
```

## Rules

- Give one claim for each human turn. S, A and N claims need no quote. X, C, T and D claims need a
  quote.
- `quote` must be an exact substring of the turn text in `turns.json`. The quality control checks it.
- Do not quote secrets, tokens or personal data. Pick another substring.
- If a turn is in another language, quote it as written and write the note in English.
- Group the X, C, N and T turns into themes by root cause. A theme needs at least one turn.
