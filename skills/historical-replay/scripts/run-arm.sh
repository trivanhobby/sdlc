#!/bin/bash
# Run one blind arm of a replay case in a headless Claude Code session.
# Usage: run-arm.sh <case> <with|without> [more claude flags, for example --model sonnet]
# Needs <case>/task.md. Writes <case>/<arm>.jsonl (stream-json log) and <case>/<arm>.err.
# The log stays outside the arm. Only project settings load (no user CLAUDE.md, no user
# hooks, no auto memory), no MCP servers, no web tools, no subagents, and no git command that
# reads history: a worktree shares the object store with the repository.
set -euo pipefail
case=$(cd "$1" && pwd)
arm=$2
shift 2
[ "$arm" = with ] || [ "$arm" = without ] || { echo "run-arm: arm must be 'with' or 'without'" >&2; exit 2; }
[ -f "$case/task.md" ] || { echo "run-arm: $case/task.md missing" >&2; exit 2; }
[ -d "$case/$arm" ] || { echo "run-arm: $case/$arm missing: run replay.py prepare" >&2; exit 2; }
if [ -e "$case/$arm.jsonl" ]; then echo "run-arm: $case/$arm.jsonl exists: this arm already ran" >&2; exit 2; fi
history=()
for sub in log show reflog rev-list cat-file blame branch tag for-each-ref checkout switch reset \
  restore stash commit worktree fetch pull merge rebase cherry-pick archive ls-tree whatchanged \
  describe name-rev bisect show-ref; do
  history+=("Bash(git $sub*)" "Bash(git -C * $sub*)")
done
extra=""
[ "$arm" = without ] && extra=" Do not look for agent context files outside this folder."
prompt="Implement the task below in the repository in the current folder. Work only inside this \
folder. Do not use the network, do not read any other folder, and do not read the git history.$extra \
When the change is complete and the checks of the repository pass, stop. Do not commit.

The task:

$(cat "$case/task.md")"
cd "$case/$arm"
# A shell command stops after REPLAY_BASH_TIMEOUT_MS (default 10 minutes) and does not move to
# the background. The whole run stops after REPLAY_TIMEOUT_S (default 45 minutes).
bash_ms=${REPLAY_BASH_TIMEOUT_MS:-600000}
status=0
CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1 \
BASH_DEFAULT_TIMEOUT_MS=$bash_ms BASH_MAX_TIMEOUT_MS=$bash_ms \
  claude -p "$prompt" --setting-sources project --strict-mcp-config \
  --allowedTools Read Glob Grep Edit Write Bash Skill \
  --disallowedTools WebFetch WebSearch Agent "${history[@]}" \
  --permission-mode acceptEdits --no-session-persistence \
  --output-format stream-json --verbose "$@" \
  >"$case/$arm.jsonl" 2>"$case/$arm.err" &
pid=$!
( sleep "${REPLAY_TIMEOUT_S:-2700}" && pkill -TERM -P "$pid"; kill -TERM "$pid" ) 2>/dev/null &
watchdog=$!
wait "$pid" || status=$?
kill "$watchdog" 2>/dev/null || true
[ "$status" = 0 ] || echo "run-arm: claude exited with $status, see $case/$arm.err" >&2
echo "run-arm: $case/$arm.jsonl"
