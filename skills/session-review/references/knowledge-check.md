# Prompt: check the knowledge (level 2)

Give this prompt to one agent, on a stronger model than the attribution agents. Give it all X
and C claims of the run, grouped by unit. Fill in the paths.

---

For each X (context) and C (correction) turn, find out if the knowledge that the person gave was
already in the repository or the context of the agent, or if it was missing.

## Inputs (read only, do not write files)

- The claims: `<run>/claims.json`. Use the claims with class X or C.
- For each unit: `<run>/units/<unit>/turns.json` (the turn text) and
  `<run>/units/<unit>/files.json` (the reads, the searches and the edits, each with
  `turn_before`: the number of human turns before it).
- The repository at `<repo>`. In mode A, read it at the base commit of the package
  (`git show <base>:<path>`), because the files can be different now. The base is in
  `<run>/units/<unit>/unit.json`.
- The user and project context files that loaded into the session, if the user gives their
  paths (for example `~/.claude/CLAUDE.md`).

## Method

1. Read the turn. Write the knowledge as one sentence: what did the person tell the agent?
2. Search the repository for it: `CLAUDE.md` and `AGENTS.md` files, `.claude/`, `docs/`,
   `README` files, ADRs, and the code. Use `git grep` at the base commit in mode A.
3. If a file holds the knowledge, check the read list of the unit: was the file read with
   `turn_before` smaller than the turn number?
4. Answer with `had`:
   - `read`: the file holds it, and the agent read it before the turn.
   - `not read`: the file holds it, and the agent did not read it before the turn.
   - `missing`: no file holds it. Search before you answer `missing`.
5. For `not read`, find where the agent looked instead (its searches and reads before the turn),
   and name the place where a pointer can reach it.

## Output: the final message is only this JSON

```json
{"claims": [
  {"unit": "<unit id>", "turn": "T004", "class": "X", "quote": "<the quote of the level 1 claim>",
   "had": "not read", "path": "docs/testing.md",
   "knowledge": "<=20 words: what the person told the agent",
   "looked": "<=20 words: where the agent looked instead, for not read"}
 ]}
```

## Rules

- `path` is repository-relative, with no line number. `missing` has no path.
- Keep the class and the quote of the level 1 claim. If you disagree with the class, add
  `"dispute": "<=20 words"` and keep the class.
- The quality control checks each `read` and `not read` answer against `files.json` and the
  repository (`qc.md` § Checks on the claims).
