#!/usr/bin/env python3
"""Mine, prepare, log, score and clean historical replay cases.

  mine       list recent commits on the main line, with the parent, the day, the file count
             and the subject, as candidate tasks
  prepare    add a detached git worktree of the parent commit at <case>/with and <case>/without,
             remove the context files from <case>/without, and write the reference to
             <case>/answer/ (actual.json, reference.diff). With --isolated, each arm is a plain
             copy with a new one-commit git repo in place of a worktree: no object of a later
             commit exists in it
  reference  check out the reference commit at <case>/reference, to run the checks there
  log        read the stream-json log of one run: cost, turns, files opened, context files
             opened, reads outside the arm, and git commands that can read history (a leak)
  score      compare the files that one arm changed with the files of the reference, and
             write <case>/<arm>.diff
  blind      copy the reference diff and the two run diffs to <case>/review/ as A, B and C
             in random order, and write the key to <case>/answer/blind-key.json
  check      make sure that <case>/answer/requirements.md has a task statement, a story (or
             "none") and a parent item (or "not relevant"); prepare writes a first version
  spent      the total cost of all runs under a root folder; exit 5 at the cap
  ci-status  the exit code of a CI run (see below)
  clean      remove the worktrees (or copies) of the case; keep the logs, diffs and answer

  python3 replay.py mine --repo . [--since "6 months ago"] [--grep <regex>] [--max-files 40]
                         [--mixed [--per-type 5]]
  python3 replay.py prepare --repo . --base <sha> --head <sha> --case <dir> [--context <glob>...]
                            [--ids <text>...] [--isolated]
  python3 replay.py reference --case <dir>
  python3 replay.py log --case <dir> --arm with|without
  python3 replay.py score --case <dir> --arm with|without
  python3 replay.py blind --case <dir> [--seed <n>]
  python3 replay.py clean --case <dir>
  python3 replay.py check --case <dir>   # the requirements gate of review.sh
  python3 replay.py spent --root <dir> [--cap <usd>]
  python3 replay.py ci-status --root <dir> [--cap <usd>]

  CI exit codes: 0 completed, 1 incomplete or script error, 4 no task passed the criteria,
  5 budget cap reached, 6 no task has complete requirements.
"""
import argparse
import fnmatch
import io
import json
import pathlib
import random
import re
import shlex
import shutil
import subprocess
import sys
import tarfile

# Files that carry agent context. A glob with no "/" also matches in subfolders.
CONTEXT = ["CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".claude/*", ".mcp.json"]
ARMS = ("with", "without")
FOLDERS = ARMS + ("reference",)
# git subcommands that read commits other than the work tree, or move HEAD. run-arm.sh blocks
# them; the log flags each one that ran.
HISTORY = {"log", "show", "reflog", "rev-list", "cat-file", "blame", "branch", "tag",
           "for-each-ref", "checkout", "switch", "reset", "restore", "stash", "commit",
           "worktree", "fetch", "pull", "merge", "rebase", "cherry-pick", "archive", "ls-tree",
           "whatchanged", "describe", "name-rev", "bisect", "show-ref"}
REF = re.compile(r"^(?!-)(?:.*\.\..*|.*[~^@].*|[0-9a-f]{7,40}|origin/.*|main|master|--all)$")


def git(repo, *args, ok=(0,)):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if r.returncode not in ok:
        raise subprocess.CalledProcessError(r.returncode, r.args, r.stdout, r.stderr)
    return r.stdout


def export(repo, sha, dest):
    """Plain files of repo at sha in dest, and a new git repo there with one commit."""
    dest.mkdir(parents=True, exist_ok=False)
    with tarfile.open(fileobj=io.BytesIO(git(repo, "archive", "--format=tar", sha))) as tar:
        tar.extractall(dest, filter="data")
    git(dest, "init", "-q")
    commit_all(dest, "base")


def commit_all(root, msg):
    git(root, "add", "-A")
    git(root, "-c", "user.name=replay", "-c", "user.email=replay@localhost",
        "-c", "commit.gpgsign=false", "commit", "-qm", msg, "--allow-empty")


def checkout(repo, sha, dest, isolated):
    if isolated:
        export(repo, sha, dest)
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        git(repo, "worktree", "add", "--detach", str(dest), sha)


def is_context(rel, globs):
    name = rel.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(rel, g) or ("/" not in g and fnmatch.fnmatch(name, g))
               or fnmatch.fnmatch(rel, "*/" + g) for g in globs)


def files_of(root):
    return sorted(p for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts)


def strip_context(root, globs):
    removed = []
    for f in files_of(root):
        rel = f.relative_to(root).as_posix()
        if is_context(rel, globs):
            f.unlink()
            removed.append(rel)
    return removed


def mentions(root, texts):
    """Files in root that name one of the texts: a plan or a note can leak the answer."""
    if not texts:
        return []
    rx = re.compile("|".join(map(re.escape, texts)))
    return [f.relative_to(root).as_posix() for f in files_of(root)
            if rx.search(f.read_text(errors="ignore"))]


# A first guess of the task type from the commit text, for the simple start. The first rule
# that matches wins. The agent reads each candidate and picks the final set.
TYPES = [
    ("skip", r"^\[?(release|maven-release|bump version|prepare release)|^merge |^revert "),
    ("deps", r"\b(bump|upgrade|update)\b.*\b(version|dependenc|to v?\d)|^(build|deps)\b|\bdependabot\b"),
    ("docs", r"^docs?\b|\b(readme|documentation|typo)\b"),
    ("tests", r"^test\b|\b(add|fix|missing) tests?\b"),
    ("refactor", r"^(refactor|perf|style)\b|\b(refactor|rename|extract|move|clean ?up|simplify)\b"),
    ("config", r"^(ci|chore)\b|\b(config|ci|pipeline|workflow|env|settings|https?)\b"),
    ("fix", r"^fix\b|\b(fix|bug|crash|error|broken|regression|leak)"),
    ("feature", r"^feat\b|\b(add|support|implement|introduce|allow|new)\b"),
]


def guess_type(text):
    low = re.sub(r"^[A-Z]+-\d+\s*[|:]?\s*", "", text.strip()).lower()  # drop a ticket id
    low = re.sub(r"^(\w+)(\([^)]*\))?!?\s*[|:]\s*", r"\1 ", low)  # "fix(api): x" -> "fix x"
    low = re.sub(r"^(\w+) \| ", r"\1 ", low)
    return next((name for name, rx in TYPES if re.search(rx, low)), "other")


def github_remote(repo):
    """True if gh is installed and a remote of the repository is on GitHub."""
    if not shutil.which("gh"):
        return False
    return "github.com" in git(repo, "remote", "-v", ok=(0, 1, 128)).decode()


def pr_body(repo, subject):
    """The body of the PR that a squash-merged subject names with "(#n)", or None."""
    m = re.search(r"\(#(\d+)\)\s*$", subject)
    if not m:
        return None
    r = subprocess.run(["gh", "pr", "view", m.group(1), "--json", "body", "-q", ".body"],
                       cwd=repo, capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def mine(a):
    out = git(a.repo, "log", "--first-parent", "--no-merges", f"--since={a.since}",
              "--format=%x00%H %P%x09%cs%x09%s%x09%b%x01", "--name-only",
              *(["-E", f"--grep={a.grep}"] if a.grep else [])).decode()
    print("sha\tparent\tday\tfiles\t" + ("type\tbody_words\tbody_from\t" if a.mixed else "")
          + "subject")
    per_type, gh, picked = {}, a.mixed and github_remote(a.repo), []
    for block in out.split("\0")[1:]:
        text, _, names = block.partition("\x01")
        files = [x for x in names.splitlines() if x.strip()]
        shas, day, subject, body = text.strip("\n").split("\t", 3)
        sha, *parents = shas.split()
        if not parents or len(files) > a.max_files:
            continue
        if a.pick is not None and len(picked) >= a.pick:
            break
        row = f"{sha[:12]}\t{parents[0][:12]}\t{day}\t{len(files)}\t"
        kind = guess_type(subject) if a.mixed else ""
        if a.mixed:
            if kind == "skip" or per_type.get(kind, 0) >= a.per_type:
                continue
            pr = pr_body(a.repo, subject) if gh else None
            words = len((body if pr is None else pr).split())
            if words < a.min_words:
                continue
            per_type[kind] = per_type.get(kind, 0) + 1
            row += f"{kind}\t{words}\t" + ("commit" if pr is None else "pr") + "\t"
        elif len(body.split()) < a.min_words:
            continue
        picked.append((sha, kind, subject))
        print(row + subject)
    if a.pick is not None:
        if a.record:
            with open(a.record, "a") as f:
                for sha, kind, subject in picked:
                    f.write(f"- auto-approved in CI: {sha[:12]} {subject}"
                            f"{f' (type {kind})' if kind else ''}: the newest candidate"
                            f"{' of its type' if kind else ''} with at least {a.min_words} words"
                            f" of statement and at most {a.max_files} files\n")
                if not picked:
                    f.write("- CI stop: no candidate passed the criteria\n")
        if not picked:
            print("replay: no candidate passed the criteria", file=sys.stderr)
            sys.exit(EXIT_NO_TASK)


def prepare(a):
    case = pathlib.Path(a.case).resolve()
    repo = pathlib.Path(git(a.repo, "rev-parse", "--show-toplevel").decode().strip()).resolve()
    if case.exists():
        sys.exit(f"replay: {case} exists; use a new case folder")
    if case.is_relative_to(repo):
        sys.exit(f"replay: put the case folder outside the repository {repo}")
    base, head = (git(repo, "rev-parse", "--verify", x + "^{commit}").decode().strip()
                  for x in (a.base, a.head))
    for arm in ARMS:
        checkout(repo, base, case / arm, a.isolated)
    removed = strip_context(case / "without", a.context)
    if a.isolated and removed:
        commit_all(case / "without", "base without context")
    elif removed:  # git status and git diff must not show the removed files and their text
        git(case / "without", "update-index", "--skip-worktree", "--", *removed)
    start = {arm: git(case / arm, "rev-parse", "HEAD").decode().strip() for arm in ARMS}
    answer = case / "answer"
    answer.mkdir()
    files = git(repo, "diff", "--name-only", base, head).decode().split()
    (answer / "reference.diff").write_bytes(git(repo, "diff", base, head))
    leaks = mentions(case / "with", a.ids)
    (answer / "actual.json").write_text(json.dumps(
        {"repo": str(repo), "base": base, "head": head, "files": files,
         "stat": git(repo, "diff", "--shortstat", base, head).decode().strip(),
         "mode": "isolated" if a.isolated else "worktree", "context": a.context,
         "removed": removed, "mentions": leaks, "start": start}, indent=1))
    print(f"replay: {case}: {len(files)} files in {base[:8]}..{head[:8]}, "
          f"{len(removed)} context files removed from 'without'")
    (answer / "requirements.md").write_text(requirements(repo, head, github_remote(repo)))
    for f in leaks:
        print(f"replay: read {f}: it names {' / '.join(a.ids)}", file=sys.stderr)
    for p in check_requirements(answer / "requirements.md"):
        print(f"replay: requirements: {p}", file=sys.stderr)


PARENT_REF = re.compile(r"(?im)^\W*(?:part of|epic|parent(?: issue)?|story)\s*:?\s*#(\d+)")
SECTIONS = ("Task statement", "Story", "Parent item")
TODO = "TODO"


def gh_json(repo, *args):
    r = subprocess.run(["gh", *args], cwd=repo, capture_output=True, text=True)
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return None


def issue(repo, number):
    return gh_json(repo, "issue", "view", str(number), "--json", "number,title,body")


def requirements(repo, head, use_gh):
    """The requirement text of one task, in three sections: the task statement, the story and
    the parent item. Each section names its source. With gh, the statement is the PR body, the
    story is the issue that the PR closes, and the parent item is the issue that the story names
    with "Part of #n", "Epic: #n" or "Parent: #n". A section with no source says TODO, and the
    agent fills it from the tracker."""
    message = git(repo, "log", "-1", "--format=%B", head).decode().strip()
    subject = message.splitlines()[0] if message else ""
    task = ("commit body", message)
    story = parent = None
    m = re.search(r"\(#(\d+)\)\s*$", subject)
    if use_gh and m:
        pr = gh_json(repo, "pr", "view", m.group(1), "--json", "title,body,closingIssuesReferences")
        if pr:
            task = (f"PR #{m.group(1)}", f"{pr.get('title', '')}\n\n{pr.get('body') or ''}".strip())
            closing = [i.get("number") for i in pr.get("closingIssuesReferences") or [] if i.get("number")]
            found = issue(repo, closing[0]) if closing else None
            if found:
                story = (f"issue #{found['number']}", f"{found['title']}\n\n{found.get('body') or ''}".strip())
                ref = PARENT_REF.search(found.get("body") or "")
                up = issue(repo, ref.group(1)) if ref else None
                if up:
                    parent = (f"issue #{up['number']} (named in issue #{found['number']})",
                              f"{up['title']}\n\n{up.get('body') or ''}".strip())
    out = [f"# Requirements for {head[:12]}", "",
           "The arms get only task.md. The reviewer gets this file.", ""]
    for name, value, todo in (
            ("Task statement", task, "add the task statement"),
            ("Story", story, 'add the story from the tracker, or write "none"'),
            ("Parent item", parent, 'add the parent item, or write "not relevant: <reason>"')):
        out += [f"## {name}", ""]
        out += [f"Source: {value[0]}", "", value[1]] if value else [f"{TODO}: {todo}."]
        out.append("")
    return "\n".join(out)


def check_requirements(path):
    """The problems that stop a review: no file, no task statement, or a TODO section."""
    if not path.exists():
        return [f"{path} is missing: run prepare, or write it with the sections {', '.join(SECTIONS)}"]
    text, problems = path.read_text(), []
    parts = dict((m.group(1).strip(), m.group(2).strip()) for m in
                 re.finditer(r"(?m)^## ([^\n]+)\n(.*?)(?=^## |\Z)", text, re.S))
    statement = re.sub(r"(?m)^Source:.*$", "", parts.get("Task statement", "")).strip()
    if not statement or statement.startswith(TODO):
        problems.append("the section 'Task statement' is missing or empty")
    for name in SECTIONS[1:]:
        body = parts.get(name)
        if body is None:
            problems.append(f"the section '{name}' is missing")
        elif not body or body.startswith(TODO):
            problems.append(f"the section '{name}' is not filled: add it, or write "
                            + ('"none"' if name == "Story" else '"not relevant: <reason>"'))
    return problems


def check(a):
    path = pathlib.Path(a.case) / "answer" / "requirements.md"
    problems = check_requirements(path)
    for p in problems:
        print(f"replay: requirements: {p}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print(f"replay: requirements ok: {path}")


# Exit codes of the CI mode.
EXIT_INCOMPLETE, EXIT_NO_TASK, EXIT_BUDGET, EXIT_NO_REQUIREMENTS = 1, 4, 5, 6


def costs(root):
    """The cost of each agent run under root, from the arm logs and the review results."""
    found = {}
    for log_file in sorted(root.glob("*/*.jsonl")):
        for line in log_file.read_text().splitlines():
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("type") == "result" and ev.get("total_cost_usd") is not None:
                found[str(log_file.relative_to(root))] = ev["total_cost_usd"]
    for f in sorted(root.glob("*/review-*.json")):
        try:
            found[str(f.relative_to(root))] = json.loads(f.read_text()).get("total_cost_usd") or 0
        except (json.JSONDecodeError, AttributeError):
            continue
    return found


def spent(a):
    root = pathlib.Path(a.root)
    total = round(sum(costs(root).values()), 4)
    print(json.dumps({"spent_usd": total, "cap_usd": a.cap}))
    if a.cap is not None and total >= a.cap:
        print(f"replay: spent {total} USD, the cap is {a.cap} USD: stop", file=sys.stderr)
        sys.exit(EXIT_BUDGET)


def ci_status(a):
    """The exit code of a CI run, from the files under root: 0 when at least one case is
    reviewed and the spend is under the cap."""
    root = pathlib.Path(a.root)
    cases = sorted(d for d in root.iterdir() if (d / "answer" / "actual.json").exists()) \
        if root.is_dir() else []
    ready = [d for d in cases if not check_requirements(d / "answer" / "requirements.md")]
    reviewed = [d for d in ready if (d / "review.txt").exists()]
    total = round(sum(costs(root).values()), 4) if root.is_dir() else 0
    if not cases:
        code, why = EXIT_NO_TASK, "no task passed the criteria"
    elif not ready:
        code, why = EXIT_NO_REQUIREMENTS, "no task has complete requirements"
    elif a.cap is not None and total > a.cap:
        code, why = EXIT_BUDGET, f"spent {total} USD over the cap of {a.cap} USD"
    elif not reviewed:
        code, why = EXIT_INCOMPLETE, "no case has a review"
    else:
        code, why = 0, "completed"
    print(json.dumps({"status": why, "exit": code, "cases": len(cases), "ready": len(ready),
                      "reviewed": len(reviewed), "dropped": [d.name for d in cases if d not in ready],
                      "spent_usd": total, "cap_usd": a.cap}, indent=1))
    sys.exit(code)


def load_actual(case):
    return json.loads((pathlib.Path(case) / "answer" / "actual.json").read_text())


def reference(a):
    case = pathlib.Path(a.case).resolve()
    actual = load_actual(case)
    checkout(actual["repo"], actual["head"], case / "reference", actual["mode"] == "isolated")
    print(f"replay: {case / 'reference'} at {actual['head'][:8]}")


def clean(a):
    case = pathlib.Path(a.case).resolve()
    actual = load_actual(case)
    for name in FOLDERS:
        d = case / name
        if not d.exists():
            continue
        if actual["mode"] == "worktree":
            git(actual["repo"], "worktree", "remove", "--force", str(d))
        else:
            shutil.rmtree(d)
        print(f"replay: removed {d}")
    if actual["mode"] == "worktree":
        git(actual["repo"], "worktree", "prune")


def tool_paths(name, inp):
    if name in ("Read", "Edit", "Write", "NotebookEdit"):
        return [inp.get("file_path") or inp.get("notebook_path")]
    if name in ("Glob", "Grep"):
        return [inp.get("path")] if inp.get("path") else []
    return []


def bash_files(cmd, root):
    """Files of the arm that a shell command names, for example `cat src/a.py`."""
    found = set()
    for tok in re.findall(r"[\w./@+-]+", cmd):
        p = (root / tok).resolve() if not tok.startswith("/") else pathlib.Path(tok).resolve()
        if p.is_file() and p.is_relative_to(root) and ".git" not in p.relative_to(root).parts:
            found.add(p.relative_to(root).as_posix())
    return found


def outside_paths(cmd, root):
    """Absolute or home paths in a shell command that are not in the arm, for example a
    package cache in ~/.m2 or a file in /tmp: a cache can hold a later version."""
    found = []
    for tok in re.findall(r"(?:(?<=^)|(?<=[\s=:'\"(<>]))(?:~|\$HOME|\$\{HOME\}|/)[^\s'\";|&)<>]*", cmd):
        if tok in ("/", "/dev/null") or tok.startswith(("/dev/", "/usr/bin/", "/bin/")):
            continue
        path = pathlib.Path(re.sub(r"^(~|\$HOME|\$\{HOME\})", str(pathlib.Path.home()), tok))
        if not path.resolve().is_relative_to(root.resolve()):
            found.append(tok)
    return found


def history_commands(cmd):
    """The parts of a shell command that run git on history: a blocked subcommand, or
    `git diff` / `git grep` with a ref other than the work tree and HEAD."""
    hits = []
    for part in re.split(r"[;&|\n()`]+|\$\(", cmd):
        try:
            toks = shlex.split(part)
        except ValueError:
            toks = part.split()
        while toks and toks[0] != "git" and not toks[0].endswith("/git"):
            toks = toks[1:]
        if not toks:
            continue
        rest = toks[1:]
        while rest and rest[0].startswith("-"):  # global options: -C <dir>, -c <k=v>, --no-pager
            rest = rest[2:] if rest[0] in ("-C", "-c") else rest[1:]
        if not rest:
            continue
        sub, args = rest[0], rest[1:]
        if sub in HISTORY or (sub in ("diff", "grep") and any(REF.match(t) for t in args
                                                              if t != "--")):
            hits.append(part.strip())
    return hits


def log(a):
    case = pathlib.Path(a.case).resolve()
    root = case / a.arm
    actual = load_actual(case)
    globs = actual["context"]
    removed = actual["removed"] if a.arm == "without" else []
    opened, context, outside, history, named, commands, result = set(), set(), set(), [], set(), [], {}
    events, denied = [], set()
    for line in (case / f"{a.arm}.jsonl").read_text().splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    for ev in events:  # tool calls that the permission rules refused
        for c in (ev.get("message", {}).get("content", []) if ev.get("type") == "user" else []):
            if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("is_error") \
                    and "denied" in json.dumps(c.get("content", "")):
                denied.add(c.get("tool_use_id"))
    for ev in events:
        if ev.get("type") == "result":
            result = ev
        if ev.get("type") != "assistant":
            continue
        for c in ev.get("message", {}).get("content", []):
            if c.get("type") != "tool_use":
                continue
            name, inp = c.get("name"), c.get("input", {})
            if name == "Skill":
                context.add(f"skill:{inp.get('skill') or inp.get('command')}")
            if name == "Bash":
                cmd = inp.get("command", "")
                commands.append(cmd)
                tag = "denied: " if c.get("id") in denied else ""
                history += [tag + h for h in history_commands(cmd)]
                named.update(f for f in removed if f in cmd)
                if removed and re.search(r"\bgit\b[^;&|]*\bls-files\b", cmd):
                    named.add("git ls-files: it lists the names of the removed files")
                if ".." in cmd or ".git/" in cmd or outside_paths(cmd, root):
                    outside.add(f"bash: {cmd[:120]}")
                for rel in bash_files(cmd, root):
                    opened.add(rel)
                    if is_context(rel, globs):
                        context.add(rel)
            for p in filter(None, tool_paths(name, inp)):
                named.update(f for f in removed if p.endswith(f))
                full = (root / p).resolve() if not p.startswith("/") else pathlib.Path(p).resolve()
                try:
                    rel = full.relative_to(root).as_posix()
                except ValueError:
                    outside.add(str(full))
                    continue
                if rel == ".git" or rel.startswith(".git/"):
                    outside.add(str(full))
                    continue
                if name in ("Read", "Glob", "Grep"):
                    opened.add(rel)
                if is_context(rel, globs):
                    context.add(rel)
    json.dump({"arm": a.arm, "cost_usd": result.get("total_cost_usd"),
               "turns": result.get("num_turns"), "duration_ms": result.get("duration_ms"),
               "is_error": result.get("is_error"), "stop": result.get("subtype"),
               "opened": sorted(opened), "context_opened": sorted(context),
               "outside": sorted(outside), "history": history,
               "removed_named": sorted(named), "bash": len(commands)},
              sys.stdout, indent=1)
    print()


def ratio(hit, total):
    return round(hit / total, 2) if total else None


def compare(planned, actual):
    hit = planned & actual
    return {"precision": ratio(len(hit), len(planned)), "recall": ratio(len(hit), len(actual)),
            "hit": sorted(hit), "missed": sorted(actual - planned), "extra": sorted(planned - actual)}


def parent(path):
    return path.rsplit("/", 1)[0] if "/" in path else "."


def work(root, start, exclude):
    """The changed paths and the diff of all work in the arm against start, new files
    included, without the paths in exclude. It writes nothing to the index or the object
    store, so a worktree leaves no trace in the repository."""
    spec = ["--", ".", *(f":(exclude){p}" for p in exclude)]
    names = set(git(root, "diff", "--name-only", start, *spec).decode().splitlines())
    diff = git(root, "diff", "--binary", start, *spec)
    new = [p for p in git(root, "ls-files", "--others", "--exclude-standard", "-z").decode().split("\0")
           if p and p not in exclude]
    for p in sorted(new):
        diff += git(root, "diff", "--no-index", "--binary", "--", "/dev/null", p, ok=(0, 1))
    return names | set(new), diff


def score(a):
    case = pathlib.Path(a.case).resolve()
    actual = load_actual(case)
    exclude = actual["removed"] if a.arm == "without" else []
    changed, diff = work(case / a.arm, actual["start"][a.arm], exclude)
    (case / f"{a.arm}.diff").write_bytes(diff)
    real = set(actual["files"])
    dirs = compare({parent(f) for f in changed}, {parent(f) for f in real})
    dirs.update({k: len(dirs[k]) for k in ("hit", "missed", "extra")})
    json.dump({"arm": a.arm, "files": compare(changed, real), "dirs": dirs}, sys.stdout, indent=1)
    print()


def blind(a):
    case = pathlib.Path(a.case)
    sources = {"reference": case / "answer" / "reference.diff",
               **{arm: case / f"{arm}.diff" for arm in ARMS}}
    missing = [str(p) for p in sources.values() if not p.exists()]
    if missing:
        sys.exit(f"replay: missing {', '.join(missing)}: run score for both arms first")
    names = list(sources)
    random.Random(a.seed).shuffle(names)
    review = case / "review"
    review.mkdir(exist_ok=False)
    key = {}
    for label, name in zip("ABC", names):
        (review / f"{label}.diff").write_bytes(sources[name].read_bytes())
        key[label] = name
    (case / "answer" / "blind-key.json").write_text(json.dumps(key, indent=1))
    print(f"replay: {review}/A.diff B.diff C.diff; key in {case / 'answer' / 'blind-key.json'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mine")
    m.add_argument("--repo", default=".")
    m.add_argument("--since", default="6 months ago")
    m.add_argument("--grep", help="keep commits whose message matches this regex")
    m.add_argument("--max-files", type=int, default=40, help="skip larger commits")
    m.add_argument("--mixed", action="store_true",
                   help="simple start: add a type guess and the body length (of the PR when gh "
                        "and a GitHub remote exist, else of the commit), skip release commits, "
                        "and keep the newest --per-type rows of each type")
    m.add_argument("--per-type", type=int, default=5)
    m.add_argument("--min-words", type=int, default=0,
                   help="skip candidates whose statement has fewer words")
    m.add_argument("--pick", type=int,
                   help="CI: stop after N candidates; exit 4 when none passes")
    m.add_argument("--record", help="CI: append each automatic decision to this file")
    sp = sub.add_parser("spent")
    sp.add_argument("--root", required=True, help="the folder that holds the case folders")
    sp.add_argument("--cap", type=float, help="exit 5 when the spend reaches this cap in USD")
    cs = sub.add_parser("ci-status")
    cs.add_argument("--root", required=True)
    cs.add_argument("--cap", type=float)
    p = sub.add_parser("prepare")
    for arg in ("--repo", "--base", "--head", "--case"):
        p.add_argument(arg, required=True)
    p.add_argument("--context", nargs="*", default=CONTEXT,
                   help="globs of context files to remove from 'without'")
    p.add_argument("--ids", nargs="*", default=[],
                   help="task ids or keywords: list files at the base that name them")
    p.add_argument("--isolated", action="store_true",
                   help="plain copies with no history in place of worktrees")
    for name in ("reference", "log", "score", "blind", "clean", "check"):
        s = sub.add_parser(name)
        s.add_argument("--case", required=True)
        if name in ("log", "score"):
            s.add_argument("--arm", required=True, choices=ARMS)
        if name == "blind":
            s.add_argument("--seed", type=int)
    a = ap.parse_args()
    {"mine": mine, "prepare": prepare, "reference": reference, "log": log,
     "score": score, "blind": blind, "clean": clean, "check": check, "spent": spent,
     "ci-status": ci_status}[a.cmd](a)


if __name__ == "__main__":
    main()
