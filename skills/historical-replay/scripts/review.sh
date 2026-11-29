#!/bin/bash
# Blind review of one replay case: one reviewer and three cross-checks, read-only, in <case>/review.
# Usage: review.sh [--dry-run] <case> [claude flags, default: --model claude-opus-5-5 --max-budget-usd 5]
# The budget applies to each check: the reviewer and each cross-check.
# Needs <case>/task.md, <case>/answer/actual.json, <case>/answer/requirements.md (a task statement,
# a story or "none", a parent item or "not relevant") and both <arm>.diff files (replay.py score).
# Optional <case>/checks.md: the check results per label (A, B, C), from the repository checks.
# Writes <case>/review-main.json, <case>/review-cross-{A,B,C}.json and <case>/review.txt.
# With --dry-run, it checks the requirements, prints the claude commands and runs nothing.
set -euo pipefail
dry=0
if [ "${1:-}" = --dry-run ]; then dry=1; shift; fi
[ $# -ge 1 ] || { echo "usage: review.sh [--dry-run] <case> [claude flags]" >&2; exit 2; }
case=$(cd "$1" && pwd)
shift
flags=("$@")
[ ${#flags[@]} -gt 0 ] || flags=(--model claude-opus-5-5 --max-budget-usd 5)
here=$(cd "$(dirname "$0")" && pwd)
[ -f "$case/task.md" ] || { echo "review: $case/task.md missing" >&2; exit 2; }
[ -f "$case/answer/actual.json" ] || { echo "review: $case/answer/actual.json missing" >&2; exit 2; }
req="$case/answer/requirements.md"
python3 -I "$here/replay.py" check --case "$case" ||
  { echo "review: refused: fix $req first (see SKILL.md, step 6)" >&2; exit 3; }
[ $dry = 1 ] && echo "+ requirements: $req"

if [ ! -d "$case/review" ]; then
  if [ $dry = 1 ]; then echo "+ python3 -I $here/replay.py blind --case $case"
  else python3 -I "$here/replay.py" blind --case "$case" >/dev/null; fi
fi

# The commits after the reference that touch the same files: they show what the reference missed.
read -r repo head < <(python3 -I -c 'import json,sys; a=json.load(open(sys.argv[1])); print(a["repo"], a["head"])' "$case/answer/actual.json")
files=()
while IFS= read -r f; do files+=("$f"); done < <(python3 -I -c 'import json,sys; print("\n".join(json.load(open(sys.argv[1]))["files"]))' "$case/answer/actual.json")
follow=$(git -C "$repo" log --format='%h %s' "$head..HEAD" -- "${files[@]}" 2>/dev/null | head -20)
checks="No check results are given."
[ -f "$case/checks.md" ] && checks="Check results per diff: $(cat "$case/checks.md")"
requirements=$(cat "$req")

run() {  # run <output file> <prompt>
  local cmd=(claude -p "$2" --setting-sources project --strict-mcp-config
    --allowedTools Read Glob Grep --permission-mode dontAsk --no-session-persistence
    --output-format json "${flags[@]}")
  if [ $dry = 1 ]; then
    printf '+ (cd %q &&' "$case/review"; printf ' %q' "${cmd[@]:0:2}" | cut -c1-80 | tr -d '\n'
    printf '...'; printf ' %q' "${cmd[@]:3}"; printf ' > %q)\n' "$1"
  else
    (cd "$case/review" && CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 "${cmd[@]}" </dev/null >"$1")
  fi
}

run "$case/review-main.json" "You review three diffs in this folder: A.diff, B.diff and C.diff. Each one tries to \
do one task. The requirements of the task, with their sources:

$requirements

Judge each diff against these requirements, not against the other diffs. If a diff adds scope that \
the requirements do not ask for, name it as added scope. One of the diffs can be the change that \
the team merged: it can also add scope beyond the requirements.
$checks
Later commits that touched the same files: ${follow:-none}.
Give each diff one verdict: pass, partial or fail, with one or two sentences of reason. Judge if the \
diff does the task correctly and completely, and if it changes something that it must not change. \
Read only the files in this folder. End with one JSON line: {\"A\":\"<verdict>\",\"B\":\"<verdict>\",\"C\":\"<verdict>\"}"

for label in A B C; do
  others=$(printf '%s\n' A B C | grep -v "$label" | tr '\n' ' ')
  run "$case/review-cross-$label.json" "The requirements of the task, with their sources:

$requirements

Read $label.diff in this folder and the other two diffs ($others) in this folder. List what \
$label.diff missed that one of the other diffs has, what $label.diff got wrong against the \
requirements, and any scope in $label.diff that the requirements do not ask for. Write at most five \
bullets. Read only the files in this folder." &
done
wait

[ $dry = 1 ] && exit 0
for f in "$case/review-main.json" "$case"/review-cross-?.json; do
  python3 -I -c 'import json,sys; r=json.load(open(sys.argv[1])); print("==", sys.argv[1].rsplit("/",1)[-1], "cost", r.get("total_cost_usd")); print(r.get("result",""))' "$f"
done | tee "$case/review.txt"
echo "review: verdicts in $case/review.txt; read $case/answer/blind-key.json only after you record them"
