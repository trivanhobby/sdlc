"""Tests for replay.py: the arms start at the parent, 'without' holds no context, the answer
stays outside the arms, the score and the log are right, and clean leaves no worktree."""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).with_name("replay.py")
sys.path.insert(0, str(SCRIPT.parent))
import replay  # noqa: E402


def run(*args, env=None):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], capture_output=True,
                          text=True, env=env)


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout


def commit(repo, files, msg):
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
        "commit", "-qm", msg)


class ReplayTest(unittest.TestCase):
    isolated = False

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp()).resolve()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        commit(self.repo, {"src/a.py": "a\n", "README.md": "r\n", "CLAUDE.md": "rules\n",
                           "src/CLAUDE.md": "local rules\n", ".claude/skills/x/SKILL.md": "x\n",
                           ".gitignore": "*.log\n", "notes/todo.md": "fix bug-7 in src/a.py\n"},
               "base")
        commit(self.repo, {"src/a.py": "a2\n", "src/b.py": "b\n"}, "fix bug-7")
        self.case = self.tmp / "case"

    def prepare(self, *extra):
        return run("prepare", "--repo", str(self.repo), "--base", "HEAD^", "--head", "HEAD",
                   "--case", str(self.case), *extra, *(["--isolated"] if self.isolated else []))

    def actual(self):
        return json.loads((self.case / "answer" / "actual.json").read_text())

    def objects(self):
        return git(self.repo, "count-objects", "-v")

    def test_arms_start_at_the_parent(self):
        r = self.prepare()
        self.assertEqual(r.returncode, 0, r.stderr)
        for arm in ("with", "without"):
            root = self.case / arm
            self.assertEqual((root / "src" / "a.py").read_text(), "a\n")
            self.assertFalse((root / "src" / "b.py").exists())
        self.assertEqual(sorted(self.actual()["files"]), ["src/a.py", "src/b.py"])
        self.assertEqual(len(self.actual()["base"]), 40)
        self.assertIn("src/b.py", (self.case / "answer" / "reference.diff").read_text())
        self.assertEqual(self.actual()["mode"], "isolated" if self.isolated else "worktree")

    def test_without_has_no_context_and_with_keeps_it(self):
        self.assertEqual(self.prepare().returncode, 0)
        w, wo = self.case / "with", self.case / "without"
        for rel in ("CLAUDE.md", "src/CLAUDE.md", ".claude/skills/x/SKILL.md"):
            self.assertTrue((w / rel).exists(), rel)
            self.assertFalse((wo / rel).exists(), rel)
        self.assertTrue((wo / "README.md").exists())
        self.assertEqual(sorted(self.actual()["removed"]),
                         [".claude/skills/x/SKILL.md", "CLAUDE.md", "src/CLAUDE.md"])
        # git must not show the removed files or their text to the run
        self.assertEqual(git(wo, "status", "--porcelain"), "")
        self.assertEqual(git(wo, "diff", "HEAD"), "")
        self.assertNotIn("rules", subprocess.run(["git", "-C", str(wo), "grep", "rules"],
                                                 capture_output=True, text=True).stdout)

    def test_ids_list_files_that_can_leak(self):
        r = self.prepare("--ids", "bug-7")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("notes/todo.md", r.stderr)
        self.assertEqual(self.actual()["mentions"], ["notes/todo.md"])

    def test_existing_case_is_refused(self):
        self.case.mkdir()
        r = self.prepare()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("exists", r.stderr)

    def test_case_inside_the_repository_is_refused(self):
        self.case = self.repo / "replay"
        r = self.prepare()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("outside", r.stderr)

    def test_score_counts_new_files_and_not_the_context_removal(self):
        self.assertEqual(self.prepare().returncode, 0)
        root = self.case / "without"
        (root / "src" / "a.py").write_text("changed\n")
        (root / "src" / "c.py").write_text("new\n")
        (root / "run.log").write_text("ignored\n")
        before = self.objects()
        r = run("score", "--case", str(self.case), "--arm", "without")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["files"]["hit"], ["src/a.py"])
        self.assertEqual(out["files"]["missed"], ["src/b.py"])
        self.assertEqual(out["files"]["extra"], ["src/c.py"])
        self.assertEqual((out["files"]["precision"], out["files"]["recall"]), (0.5, 0.5))
        self.assertEqual(out["dirs"]["recall"], 1.0)
        diff = (self.case / "without.diff").read_text()
        self.assertIn("+new", diff)
        self.assertNotIn("CLAUDE.md", diff)  # the removal must not tell the reviewer the arm
        self.assertEqual(self.objects(), before)  # score writes no object to the repository

    def test_score_of_with_counts_a_changed_context_file(self):
        self.assertEqual(self.prepare().returncode, 0)
        (self.case / "with" / "CLAUDE.md").write_text("new rule\n")
        out = json.loads(run("score", "--case", str(self.case), "--arm", "with").stdout)
        self.assertEqual(out["files"]["extra"], ["CLAUDE.md"])

    def test_log_reads_cost_context_and_leaks(self):
        self.assertEqual(self.prepare().returncode, 0)
        root = self.case / "with"
        bash = ["cat ../without/README.md", "for f in CLAUDE.md README.md; do cat $f; done",
                "git status && git log --all --oneline", "git diff", "git diff origin/main -- src",
                "cd src && git -C .. show HEAD~1:src/a.py", "git --no-pager diff HEAD"]
        events = [
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "Read", "input": {"file_path": str(root / "src/CLAUDE.md")}},
                {"type": "tool_use", "name": "Read", "input": {"file_path": str(root / "src/a.py")}},
                {"type": "tool_use", "name": "Read", "input": {"file_path": str(self.case / "answer/actual.json")}},
                {"type": "tool_use", "name": "Read", "input": {"file_path": str(root / ".git")}},
                {"type": "tool_use", "name": "Skill", "input": {"skill": "x"}},
                *({"type": "tool_use", "id": f"b{i}", "name": "Bash", "input": {"command": c}}
                  for i, c in enumerate(bash))]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "b2", "is_error": True,
                 "content": "Permission to use Bash with command git log --all --oneline has been denied."}]}},
            {"type": "result", "subtype": "success", "total_cost_usd": 0.12, "num_turns": 4,
             "duration_ms": 900, "is_error": False}]
        (self.case / "with.jsonl").write_text("\n".join(map(json.dumps, events)) + "\nnot json\n")
        r = run("log", "--case", str(self.case), "--arm", "with")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual((out["cost_usd"], out["turns"], out["stop"]), (0.12, 4, "success"))
        self.assertEqual(out["opened"], ["CLAUDE.md", "README.md", "src/CLAUDE.md", "src/a.py"])
        self.assertEqual(out["context_opened"], ["CLAUDE.md", "skill:x", "src/CLAUDE.md"])
        self.assertEqual(len(out["outside"]), 4)  # actual.json, .git, ../without, -C ..
        self.assertEqual(out["history"], ["denied: git log --all --oneline",
                                          "git diff origin/main -- src",
                                          "git -C .. show HEAD~1:src/a.py"])

    def test_log_names_a_removed_context_file(self):
        self.assertEqual(self.prepare().returncode, 0)
        root = self.case / "without"
        events = [{"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "1", "name": "Read", "input": {"file_path": str(root / "CLAUDE.md")}},
            {"type": "tool_use", "id": "2", "name": "Bash", "input": {"command": "find . -path ./.git -prune"}},
            {"type": "tool_use", "id": "3", "name": "Bash", "input": {"command": "git ls-files | head"}}]}}]
        (self.case / "without.jsonl").write_text("\n".join(map(json.dumps, events)))
        out = json.loads(run("log", "--case", str(self.case), "--arm", "without").stdout)
        self.assertEqual(out["removed_named"],
                         ["CLAUDE.md", "git ls-files: it lists the names of the removed files"])
        self.assertEqual(out["outside"], [])

    def test_outside_paths(self):
        root = self.tmp / "arm"
        self.assertEqual(replay.outside_paths(f"cd {root} && ls src 2>/dev/null", root), [])
        self.assertEqual(replay.outside_paths("ls ~/.m2/repository | head", root), ["~/.m2/repository"])
        self.assertEqual(replay.outside_paths("mvn -q x >/tmp/out.log 2>&1", root), ["/tmp/out.log"])
        self.assertEqual(replay.outside_paths("cat $HOME/.bashrc; /usr/bin/env true", root),
                         ["$HOME/.bashrc"])
        self.assertEqual(replay.outside_paths("grep -r a/b src", root), [])

    def test_history_commands(self):
        self.assertEqual(replay.history_commands("git status; git diff -- src/a.py"), [])
        self.assertEqual(replay.history_commands("git grep foo"), [])
        self.assertEqual(replay.history_commands("echo $(git rev-list --all)"), ["git rev-list --all"])
        self.assertEqual(replay.history_commands("git diff abc1234"), ["git diff abc1234"])
        self.assertEqual(replay.history_commands("/usr/bin/git -c x=y blame a.py"),
                         ["/usr/bin/git -c x=y blame a.py"])

    def test_blind_hides_the_labels(self):
        self.assertEqual(self.prepare().returncode, 0)
        for arm in ("with", "without"):
            self.assertEqual(run("score", "--case", str(self.case), "--arm", arm).returncode, 0)
        r = run("blind", "--case", str(self.case), "--seed", "1")
        self.assertEqual(r.returncode, 0, r.stderr)
        key = json.loads((self.case / "answer" / "blind-key.json").read_text())
        self.assertEqual(sorted(key.values()), ["reference", "with", "without"])
        self.assertEqual(sorted(p.name for p in (self.case / "review").iterdir()),
                         ["A.diff", "B.diff", "C.diff"])

    def test_reference_and_clean(self):
        self.assertEqual(self.prepare().returncode, 0)
        r = run("reference", "--case", str(self.case))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.case / "reference" / "src" / "b.py").read_text(), "b\n")
        (self.case / "with" / "src" / "a.py").write_text("dirty\n")
        r = run("clean", "--case", str(self.case))
        self.assertEqual(r.returncode, 0, r.stderr)
        for name in ("with", "without", "reference"):
            self.assertFalse((self.case / name).exists())
        self.assertTrue((self.case / "answer" / "actual.json").exists())
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def review(self, *extra):
        return subprocess.run(["bash", str(SCRIPT.with_name("review.sh")), "--dry-run",
                               str(self.case), *extra], capture_output=True, text=True)

    def ready_for_review(self):
        self.assertEqual(self.prepare().returncode, 0)
        for arm in ("with", "without"):
            self.assertEqual(run("score", "--case", str(self.case), "--arm", arm).returncode, 0)
        (self.case / "task.md").write_text("fix bug-7\n")
        return self.case / "answer" / "requirements.md"

    def test_prepare_writes_requirements_from_the_commit(self):
        req = self.ready_for_review().read_text()
        self.assertIn("## Task statement\n\nSource: commit body\n\nfix bug-7", req)
        self.assertIn("## Story\n\nTODO:", req)
        self.assertIn("## Parent item\n\nTODO:", req)
        self.assertFalse((self.case / "with" / "answer").exists())

    def test_review_refuses_without_requirements(self):
        req = self.ready_for_review()
        req.unlink()
        r = self.review()
        self.assertEqual(r.returncode, 3)
        self.assertIn("requirements.md is missing", r.stderr)
        self.assertNotIn("claude -p", r.stdout)

    def test_review_refuses_open_sections(self):
        req = self.ready_for_review()
        r = self.review()  # the story and the parent item still say TODO
        self.assertEqual(r.returncode, 3)
        self.assertIn("'Story' is not filled", r.stderr)
        self.assertIn("'Parent item' is not filled", r.stderr)
        req.write_text("## Task statement\n\nSource: commit body\n\n\n## Story\n\nnone\n\n"
                       "## Parent item\n\nnot relevant: a one-line fix\n")
        r = self.review()
        self.assertEqual(r.returncode, 3)
        self.assertIn("'Task statement' is missing or empty", r.stderr)

    def test_review_dry_run_prints_four_commands_and_runs_nothing(self):
        req = self.ready_for_review()
        text = req.read_text().replace("TODO: add the story from the tracker, or write \"none\".", "none")
        req.write_text(text.replace('TODO: add the parent item, or write "not relevant: <reason>".',
                                    "not relevant: a one-line fix"))
        r = self.review()
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertIn(f"+ requirements: {req}", lines)
        self.assertEqual(sum("claude -p" in x for x in lines), 4)
        self.assertTrue(all("--model claude-opus-5-5 --max-budget-usd 5" in x
                            for x in lines if "claude -p" in x))
        self.assertTrue(any("replay.py blind" in x for x in lines))
        self.assertFalse(list(self.case.glob("review-*.json")))
        self.assertFalse((self.case / "review").exists())
        r = self.review("--model", "haiku", "--max-budget-usd", "0.1")
        self.assertTrue(all("--max-budget-usd 0.1" in x for x in r.stdout.splitlines() if "claude -p" in x))

    def test_mine_lists_commits_with_a_parent(self):
        r = run("mine", "--repo", str(self.repo), "--since", "1 year ago")
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = r.stdout.strip().splitlines()
        self.assertEqual(len(rows), 2)  # the header and the fix; the root commit has no parent
        self.assertTrue(rows[1].endswith("\t2\tfix bug-7"))


class MixedTest(unittest.TestCase):
    def test_guess_type(self):
        cases = {"fix: divide by zero leaks an error": "fix",
                 "ABC-12 | feat | add an export button": "feature",
                 "feat(api)!: support paging": "feature",
                 "Bump lodash from 4.17.20 to 4.17.21": "deps",
                 "chore(deps): upgrade the client to v3": "deps",
                 "refactor: extract the parser": "refactor",
                 "docs: fix a typo in the README": "docs",
                 "test: add tests for the parser": "tests",
                 "ci: cache the build": "config",
                 "[maven-release-plugin] prepare release x-1.2": "skip",
                 "Revert \"feat: x\"": "skip",
                 "WIP": "other"}
        for text, kind in cases.items():
            self.assertEqual(replay.guess_type(text), kind, text)

    def test_mine_mixed_adds_type_and_keeps_n_per_type(self):
        repo = pathlib.Path(tempfile.mkdtemp()).resolve()
        git(repo, "init", "-q")
        commit(repo, {"a": "0"}, "init")
        for i, msg in enumerate(["fix: one", "fix: two", "fix: three", "feat: add x",
                                 "[maven-release-plugin] prepare release 1"]):
            commit(repo, {"a": str(i + 1)}, msg)
        git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
            "commit", "-q", "--allow-empty", "-m", "refactor: split a", "-m", "Split a into two files.\nNo change in behavior.")
        r = run("mine", "--repo", str(repo), "--since", "1 year ago", "--mixed", "--per-type", "2")
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = [line.split("\t") for line in r.stdout.strip().splitlines()]
        self.assertEqual(rows[0], ["sha", "parent", "day", "files", "type", "body_words",
                                   "body_from", "subject"])
        got = [(row[4], row[5], row[6], row[7]) for row in rows[1:]]
        self.assertEqual(got, [("refactor", "9", "commit", "refactor: split a"),
                               ("feature", "0", "commit", "feat: add x"),
                               ("fix", "0", "commit", "fix: three"), ("fix", "0", "commit", "fix: two")])

    def test_mine_mixed_reads_the_pr_body_with_gh(self):
        repo = pathlib.Path(tempfile.mkdtemp()).resolve()
        git(repo, "init", "-q")
        commit(repo, {"a": "0"}, "init")
        commit(repo, {"a": "1"}, "fix: the parser drops the last line (#12)")
        commit(repo, {"a": "2"}, "feat: add an export (#99)")
        commit(repo, {"a": "3"}, "docs: explain the flags")
        git(repo, "remote", "add", "origin", "https://github.com/example/demo.git")
        bin_dir = pathlib.Path(tempfile.mkdtemp())
        gh = bin_dir / "gh"  # a fake gh: PR 12 has a body of four words, PR 99 is not found
        gh.write_text('#!/bin/sh\n[ "$3" = 12 ] && { echo "Input a b fails"; exit 0; }\nexit 1\n')
        gh.chmod(0o755)
        env = {"PATH": f"{bin_dir}:/usr/bin:/bin"}
        r = run("mine", "--repo", str(repo), "--since", "1 year ago", "--mixed", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = {row.split("\t")[4]: row.split("\t")[5:7] for row in r.stdout.strip().splitlines()[1:]}
        self.assertEqual(got, {"fix": ["4", "pr"], "feature": ["0", "commit"], "docs": ["0", "commit"]})
        git(repo, "remote", "remove", "origin")  # no GitHub remote: gh is not used
        r = run("mine", "--repo", str(repo), "--since", "1 year ago", "--mixed", env=env)
        self.assertNotIn("\tpr\t", r.stdout)


class RequirementsGhTest(unittest.TestCase):
    def test_requirements_read_the_pr_the_story_and_the_parent(self):
        repo = pathlib.Path(tempfile.mkdtemp()).resolve()
        git(repo, "init", "-q")
        commit(repo, {"a": "0"}, "init")
        commit(repo, {"a": "1"}, "fix: the parser drops the last line (#12)")
        git(repo, "remote", "add", "origin", "https://github.com/example/demo.git")
        bin_dir = pathlib.Path(tempfile.mkdtemp())
        answers = {
            "pr view 12": {"title": "Fix the parser", "body": "Keep the last line.",
                           "closingIssuesReferences": [{"number": 5}]},
            "issue view 5": {"number": 5, "title": "Parser drops lines",
                             "body": "As a user I see all lines.\nPart of #3"},
            "issue view 3": {"number": 3, "title": "Epic: import", "body": "Scope: CSV only."}}
        script = ["#!/bin/sh", 'case "$1 $2 $3" in']
        for key, value in answers.items():
            script.append(f"  '{key}') cat <<'J'\n{json.dumps(value)}\nJ\n  ;;")
        script += ["  *) exit 1 ;;", "esac"]
        (bin_dir / "gh").write_text("\n".join(script) + "\n")
        (bin_dir / "gh").chmod(0o755)
        case = pathlib.Path(tempfile.mkdtemp()).resolve() / "case"
        r = run("prepare", "--repo", str(repo), "--base", "HEAD^", "--head", "HEAD", "--case",
                str(case), env={"PATH": f"{bin_dir}:/usr/bin:/bin"})
        self.assertEqual(r.returncode, 0, r.stderr)
        req = (case / "answer" / "requirements.md").read_text()
        self.assertIn("Source: PR #12\n\nFix the parser\n\nKeep the last line.", req)
        self.assertIn("Source: issue #5\n\nParser drops lines", req)
        self.assertIn("Source: issue #3 (named in issue #5)\n\nEpic: import\n\nScope: CSV only.", req)
        self.assertNotIn("TODO", req)
        self.assertEqual(replay.check_requirements(case / "answer" / "requirements.md"), [])


class CiTest(unittest.TestCase):
    def setUp(self):
        self.repo = pathlib.Path(tempfile.mkdtemp()).resolve()
        git(self.repo, "init", "-q")
        commit(self.repo, {"a": "0"}, "init")
        for i, (msg, body) in enumerate([("fix: one", "The parser drops the last line of a file."),
                                         ("fix: two", "short"), ("feat: add x", "Add x to the export menu.")]):
            (self.repo / "a").write_text(str(i + 1))
            git(self.repo, "add", "-A")
            git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                "commit", "-q", "-m", msg, "-m", body)
        self.root = pathlib.Path(tempfile.mkdtemp()).resolve()

    def mine(self, *extra):
        return run("mine", "--repo", str(self.repo), "--since", "1 year ago", *extra)

    def test_pick_takes_one_per_type_and_records_it(self):
        record = self.root / "ci-decisions.md"
        r = self.mine("--mixed", "--per-type", "1", "--min-words", "3", "--pick", "5",
                      "--record", str(record))
        self.assertEqual(r.returncode, 0, r.stderr)
        subjects = [row.split("\t")[-1] for row in r.stdout.strip().splitlines()[1:]]
        self.assertEqual(subjects, ["feat: add x", "fix: one"])  # "fix: two" has 1 word of body
        lines = record.read_text().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(x.startswith("- auto-approved in CI: ") for x in lines))
        self.assertIn("(type feature)", lines[0])

    def test_pick_exits_4_when_no_candidate_passes(self):
        record = self.root / "ci-decisions.md"
        r = self.mine("--min-words", "50", "--pick", "3", "--record", str(record))
        self.assertEqual(r.returncode, 4)
        self.assertIn("no candidate passed the criteria", record.read_text())

    def case(self, name, cost=None, requirements=True, reviewed=False):
        d = self.root / name
        (d / "answer").mkdir(parents=True)
        (d / "answer" / "actual.json").write_text("{}")
        if requirements:
            (d / "answer" / "requirements.md").write_text(
                "## Task statement\n\nSource: PR #1\n\nDo x.\n\n## Story\n\nnone\n\n"
                "## Parent item\n\nnot relevant: a small fix\n")
        if cost is not None:
            (d / "with.jsonl").write_text(json.dumps({"type": "result", "total_cost_usd": cost}) + "\n")
            (d / "review-main.json").write_text(json.dumps({"total_cost_usd": cost}))
        if reviewed:
            (d / "review.txt").write_text("== review\n")

    def status(self, *extra):
        r = run("ci-status", "--root", str(self.root), *extra)
        return r.returncode, json.loads(r.stdout)

    def test_ci_status_codes(self):
        self.assertEqual(self.status()[0], 4)  # no case
        self.case("t1", requirements=False)
        code, out = self.status()
        self.assertEqual((code, out["dropped"]), (6, ["t1"]))
        self.case("t2", cost=1.5)
        self.assertEqual(self.status()[0], 1)  # ready, not reviewed
        (self.root / "t2" / "review.txt").write_text("== review\n")
        code, out = self.status("--cap", "10")
        self.assertEqual((code, out["spent_usd"], out["reviewed"]), (0, 3.0, 1))
        self.assertEqual(self.status("--cap", "2")[0], 5)

    def test_spent_stops_at_the_cap(self):
        self.case("t1", cost=2.0)
        r = run("spent", "--root", str(self.root), "--cap", "5")
        self.assertEqual((r.returncode, json.loads(r.stdout)["spent_usd"]), (0, 4.0))
        self.assertEqual(run("spent", "--root", str(self.root), "--cap", "4").returncode, 5)


class IsolatedTest(ReplayTest):
    isolated = True

    def test_isolated_arm_has_no_future(self):
        self.assertEqual(self.prepare().returncode, 0)
        for arm in ("with", "without"):
            log = git(self.case / arm, "log", "--all", "--format=%s").splitlines()
            self.assertNotIn("fix bug-7", log)
            self.assertEqual(git(self.case / arm, "status", "--porcelain"), "")


if __name__ == "__main__":
    unittest.main()
