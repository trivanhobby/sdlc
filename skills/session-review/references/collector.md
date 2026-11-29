# session-review: write the collector

The collector reads the sources of `orientation.md` and writes the layout of `coverage.md`.
Write it for this setup, save it in `~/.session-review/<setup>/collector/`, and reuse it on the
next run. Keep it deterministic: no model calls, no network except the PR host.

## Rules

- Use the tools that the setup has. A Python 3 script with the standard library only works on
  most machines. Run Python with `-I`.
- Read only. The collector never writes to a repository, a tracker or a PR.
- Take the scope (repositories, time range, mode) as arguments, so that a nightly run can call
  it with a new range.
- Write `collector/README.md`: the command line, the inputs, and the known limits.
- Write a small test for each parser that you can test with synthetic data (the human turn
  filter, the shell read parser, the token count). Never put a fragment of a real transcript in
  a test.

## Claude Code session store

- Sessions are in `~/.claude/projects/<encoded cwd>/<session id>.jsonl`. The encoded cwd is the
  absolute path of the folder where the session started, with each character that is not a
  letter or a digit changed to `-`.
- A session that started in a folder below the repository has its own folder. Take each folder
  whose name starts with the encoded repository path, then keep the sessions whose first `cwd`
  is the repository or a folder in it. A name prefix alone also matches a sibling repository
  (`repo` and `repo-old`).
- Git worktrees have their own encoded path. Take them from `git worktree list --porcelain`.
  Worktrees in `.claude/worktrees/<name>/` are below the repository.
- Subagent transcripts are in `<session id>/subagents/`. Do not read them as sessions.
- Each line is one JSON object. Skip a line that does not parse. Keep the objects with
  `type` `user` or `assistant` and a `timestamp`. Other types (summaries, snapshots, attachments,
  internal records) are not part of the conversation.
- Sort the events of a session by `timestamp`. A resumed session (`--resume`, `--continue`)
  appends to the same file, or copies the earlier events into a new file with the same `uuid`
  values. Count each `uuid` once.

## Event fields

| Field | Use |
|---|---|
| `type` | `user` or `assistant` |
| `timestamp` | ISO time. Time, order and the date range |
| `sessionId` | The session |
| `cwd`, `gitBranch` | The folder and the branch at that event. The scope and the branch match |
| `isSidechain` | True on a subagent thread. Skip it |
| `isMeta`, `isCompactSummary` | Skill loads and compaction summaries. Not human turns |
| `entrypoint` | `sdk-cli` for a headless run (`claude -p`). Its prompts are not human turns by default |
| `toolUseResult` | Present on a tool result. Not a human turn |
| `message.content` | A string, or a list of blocks: `text`, `tool_use` (`id`, `name`, `input`), `tool_result` (`tool_use_id`, `content`, `is_error`) |
| `message.id`, `message.model`, `message.usage` | On `assistant` events. `usage` has `input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens` |
| `costUSD` | Present in some versions. Use it when it is there |

## Pitfalls found in earlier runs

1. **Count tokens once for each API message.** One API reply spans several `assistant` events
   (one for each content block), and each event repeats the same `usage`. Count `usage` once
   for each distinct `message.id`. A sum over the events counts the tokens 2 to 5 times.
2. **Parse each shell command on its own.** A regex over the whole `Bash` command takes each
   path-like word as a read. In one real session it gave about 321 distinct "files read", most of
   them junk (`.`, `/dev/null`, folders of `ls`, sed scripts). Remove heredoc bodies first. Split the command at
   `;`, `&&`, `||`, `|`, newlines and `$(`, but not inside quotes: a split that ignores quotes cuts
   `grep "a\|b" file` in two. Tokenize each part with a shell lexer (Python `shlex`). Take a
   file argument only when the first word is a read command. Skip the script argument of `sed`,
   `awk` and `jq`, the value of `-n` and `-c` for `head` and `tail`, redirect targets, `/dev/*`,
   globs and variables. The same session then gave about 57 files read.
3. **Join a tool call to its result** by `tool_use.id` = `tool_result.tool_use_id`. The result
   comes in a later `user` event. A result with `is_error: true` is a failed call: a failed read
   counts as not read.
4. **Session commands arrive as plain text** when the person types them while the agent works,
   for example `/model sonnet`. Filter both forms: the `<command-name>` tag and a text that
   starts with `/` and a session command name.
5. **Headless prompts.** In a `claude -p` run each prompt has `entrypoint: sdk-cli`. A headless
   session that a person resumes with a new prompt has more `sdk-cli` prompts. If
   `orientation.md` says that the work runs headless, count these prompts as human turns.
   Else count the headless sessions apart (`sessions_found` minus `sessions_with_human_turns`).
6. **Relative paths.** Resolve a relative path against the `cwd` of its event. A path after a
   `cd` in the same shell command resolves against the new folder. If the collector does not
   follow `cd`, write it in the known limits.
7. **Large files.** One session can be 25 MB or more. Read the JSONL line by line.

## Mode A: the git and PR part

- Take the commits of all refs in the range (`git log --all --since --until`), with the parent,
  the date, the subject, the body and the changed files.
- Take the branch of a merged task from the merge commit subject (`Merge pull request #12 from
  owner/branch`, `Merge branch 'x'`) and its commits from `git rev-list <parent 1>..<parent 2>`.
  Take open branches from `git for-each-ref refs/heads refs/remotes` and `git rev-list
  <main>..<branch>`.
- Group the commits by the task key (`definitions.md` § Task key). A commit with no key and no
  branch has no package. Count it in `index.json`.
- Follow-up fixes: later commits on the main line that change the same files and name the same
  key, or that a review comment asked for.
- PR host: use the command line of the host in `orientation.md`, for example
  `gh pr list --state all --json number,title,body,headRefName,url,state,mergedAt`,
  `gh pr view <n> --json reviews,comments,closingIssuesReferences`,
  `gh api repos/{owner}/{repo}/pulls/<n>/comments --paginate` for inline comments, and
  `gh issue view <n> --json title,body,url`. With no PR host, the requirement comes from the
  tracker or the commit messages.
- Match the sessions to the tasks with the rules of `definitions.md` § Session match.
