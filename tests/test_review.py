import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAC = sys.platform == "darwin"
FEE = "def fee(n):\n    # Charge two units once, for any number of attempts.\n    return n * 2\n"


def bug(summary="Retries double the fee", severity="high", file="fee.py"):
    return dict(file=file, line=3, severity=severity, confidence=0.9, summary=summary, failure="n=2 returns 4, not 2", evidence="read it")


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.top = Path(os.path.realpath(temp.name))
        self.repo = self.top / "repo"
        self.repo.mkdir()
        self.replies = {"claude:review": {"findings": []}, "gpt:review": {"findings": [bug()]},
                        "claude:check": {"verdicts": []}, "gpt:check": {"verdicts": []},
                        "claude:again": {"findings": []}, "gpt:again": {"findings": []}}
        self.env = dict(os.environ, CONVERGENCE_HOME=str(self.top / "runs"), FAKE_REPLIES=str(self.top / "replies.json"))
        for family in ("claude", "gpt"):
            fake = self.top / ("fake-" + family)
            fake.write_text("#!%s\n" % sys.executable + (ROOT / "tests/fake_cli.py").read_text())
            fake.chmod(0o755)
            self.env["CONVERGENCE_%s_BIN" % family.upper()] = str(fake)
        self.git("init", "-q")
        self.write("fee.py", "def fee(n):\n    return 2\n")
        self.write("other/util.py", "x = 1\n")
        self.git("add", ".")
        self.git("commit", "-qm", "start")
        self.write("fee.py", FEE)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def cli(self, *args, code=0):
        Path(self.env["FAKE_REPLIES"]).write_text(json.dumps(self.replies))
        done = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/review.py"), *map(str, args)],
                              capture_output=True, text=True, env=self.env)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout if args[0] == "report" else json.loads(done.stdout)

    def file(self, name, value):
        path = self.top / name
        path.write_text(json.dumps(value))
        return path

    def prepared(self, *extra):
        self.run_name = self.cli("prepare", "--repo", self.repo, *extra)["run"]
        self.box = self.top / "runs" / self.run_name / "box"
        return self.run_name

    def reviewed(self, *extra):
        self.prepared(*extra)
        return self.cli("review", self.run_name, "--approved", "anthropic,openai", "--model", "gpt=fake")

    def merged(self, *extra):
        raw = self.reviewed(*extra)["findings"]
        return self.cli("merge", self.run_name, self.file("m.json", [dict(members=[f["id"]]) for f in raw]))

    def prompts(self):
        return [json.loads(line) for line in Path(self.env["FAKE_REPLIES"] + ".log").read_text().splitlines()]


class Snapshot(Base):
    def test_secrets_never_reach_the_copy(self):
        token = "ghp_" + "a1B2" * 10
        self.write(".env", "KEY=1")
        self.write("pkg/.env.local", "KEY=1")
        self.write("config.py", 'T = "%s"\n' % token)
        self.write("deploy-keypair.json", "[]")
        self.prepared()
        copied = {str(p.relative_to(self.box)) for p in self.box.rglob("*") if p.is_file()}
        self.assertEqual(copied, {"fee.py", "other/util.py", "CHANGE.diff"})
        self.assertNotIn(token, (self.box / "CHANGE.diff").read_text())

    def test_removed_line_with_a_secret_is_held_back(self):
        self.write("old.py", 'T = "%s"\n' % ("ghp_" + "a1B2" * 10))
        self.git("add", "old.py")
        self.git("commit", "-qm", "oops")
        self.write("old.py", "T = None\n")
        shown = self.cli("prepare", "--repo", self.repo)
        self.assertEqual([f["file"] for f in shown["changed_files_not_reviewed"]], ["old.py"])

    def test_include_cannot_hide_a_changed_file(self):
        self.prepared("--include", "other")
        self.assertTrue((self.box / "fee.py").exists())

    def test_links_out_of_the_repo_are_skipped(self):
        (self.top / "private.txt").write_text("private")
        (self.repo / "link.txt").symlink_to(self.top / "private.txt")
        self.prepared()
        self.assertFalse((self.box / "link.txt").exists())

    def test_commit_and_base_modes(self):
        self.git("commit", "-qam", "change")
        self.write("later.py", "y = 1\n")
        self.prepared("--commit", "HEAD")
        self.assertFalse((self.box / "later.py").exists())
        self.assertIn("return n * 2", (self.box / "CHANGE.diff").read_text())
        self.prepared("--base", "HEAD~1")
        self.assertIn("later.py", (self.box / "CHANGE.diff").read_text())

    def test_repo_is_untouched(self):
        def look():
            return {str(p): p.read_bytes() for p in self.repo.rglob("*") if p.is_file()}
        before = look()
        self.merged()
        self.assertEqual(before, look())


class Rounds(Base):
    def test_needs_approval_for_every_company(self):
        self.prepared()
        shown = self.cli("review", self.run_name, "--approved", "anthropic", "--model", "gpt=fake", code=2)
        self.assertIn("openai", shown["stopped"])

    def test_one_model_is_not_enough(self):
        self.prepared()
        self.cli("review", self.run_name, "--families", "claude", "--approved", "anthropic", code=2)

    def test_a_leaking_sandbox_stops_the_review(self):
        self.env["FAKE_LEAK"] = "1"
        self.prepared()
        shown = self.cli("review", self.run_name, "--approved", "anthropic,openai", "--model", "gpt=fake", code=2)
        self.assertIn("outside the copy", shown["stopped"])
        self.assertFalse(Path(self.env["FAKE_REPLIES"] + ".log").exists())

    def test_reviewers_do_not_see_each_other(self):
        self.merged()
        self.assertTrue(all("Retries double" not in p for f, k, p in self.prompts() if k == "review"))

    def test_merge_must_account_for_every_finding(self):
        self.reviewed()
        self.assertIn("gpt-1-1", self.cli("merge", self.run_name, self.file("m.json", []), code=2)["stopped"])
        twice = [dict(members=["gpt-1-1"]), dict(members=["gpt-1-1"])]
        self.cli("merge", self.run_name, self.file("m.json", twice), code=2)

    def test_a_single_model_finding_survives(self):
        self.merged()
        self.assertIn("1 likely", self.cli("report", self.run_name))

    def test_rounds_repeat_until_nothing_new(self):
        self.replies["claude:check"] = {"verdicts": [dict(id="F1", verdict="upheld", reason="r", file="fee.py", quote="return n * 2")]}
        self.assertFalse(self.merged()["converged"])
        self.assertIn("review again", self.cli("check", self.run_name)["next"])
        again = self.cli("review", self.run_name)
        self.assertEqual(again["findings"], [])
        self.assertTrue(any("Retries double" in p for f, k, p in self.prompts() if k == "again"))
        self.assertTrue(self.cli("merge", self.run_name, self.file("m.json", []))["converged"])

    def test_unsupported_new_finding_does_not_force_another_round(self):
        self.replies["claude:check"] = {"verdicts": [dict(id="F1", verdict="unclear", reason="r", file="fee.py", quote="return n * 2")]}
        self.merged()
        self.assertTrue(self.cli("check", self.run_name)["converged"])
        self.assertIn("1 likely", self.cli("report", self.run_name))

    def test_checkers_are_not_told_who_found_it(self):
        self.merged()
        self.cli("check", self.run_name)
        sent = [p for f, k, p in self.prompts() if k == "check"]
        self.assertEqual(len(sent), 1)
        self.assertNotIn("gpt", sent[0].lower())

    def test_a_missing_model_is_reported(self):
        self.env["CONVERGENCE_GROK_BIN"] = str(self.top / "missing")
        self.prepared()
        self.cli("review", self.run_name, "--families", "claude,gpt,grok", "--approved", "anthropic,openai,cursor,xai", "--model", "gpt=fake")
        self.cli("merge", self.run_name, self.file("m.json", [dict(members=["gpt-1-1"])]))
        self.assertIn("grok did not finish", self.cli("report", self.run_name))


class Busy(Base):
    def test_one_command_at_a_time(self):
        self.reviewed()
        with open(self.top / "runs" / self.run_name / "lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("another command", self.cli("status", self.run_name, code=2)["stopped"])


class Dismissing(Base):
    def refute(self, quote):
        self.replies["claude:check"] = {"verdicts": [dict(id="F1", verdict="refuted", reason="r", file="fee.py", quote=quote)]}
        self.merged()
        return self.cli("check", self.run_name)["checks"]["F1"]["claude"]["verdict"]

    def drop(self, code=0, quote="return n * 2"):
        return self.cli("dismiss", self.run_name, "F1", "--file", "fee.py", "--quote", quote, "--reason", "handled", code=code)

    def test_invented_quote_does_not_count(self):
        self.assertEqual(self.refute("if n > 1: return 2"), "unclear")
        self.drop(code=2)

    def test_refuted_with_evidence_can_be_dismissed_and_stays_visible(self):
        self.assertEqual(self.refute("return n * 2"), "refuted")
        self.drop(code=2, quote="not in the file")
        self.drop()
        self.assertIn("## Dismissed", self.cli("report", self.run_name))

    def test_two_models_agreeing_needs_a_test_to_dismiss(self):
        self.replies["claude:review"] = {"findings": [bug()]}
        self.reviewed()
        self.cli("merge", self.run_name, self.file("m.json", [dict(members=["claude-1-1", "gpt-1-1"])]))
        self.drop(code=2)


@unittest.skipUnless(MAC, "the test sandbox is macOS only")
class Proof(Base):
    RULE = "Charge two units once, for any number of attempts."
    TEST = 'got=$(awk "/return/{print}" fee.py)\ncase $1 in control) [ -n "$got" ];; probe) case "$got" in *"n * 2"*) echo "WRONG FEE"; exit 1;; esac;; esac\n'

    def spec(self, **change):
        return self.file("s.json", dict(dict(path="t.sh", test=self.TEST, control=["/bin/sh", "t.sh", "control"], probe=["/bin/sh", "t.sh", "probe"],
                                             expect="WRONG FEE", requirement=dict(source="fee.py", quote=self.RULE)), **change))

    def prove(self, code=0, **change):
        self.merged()
        return self.cli("prove", self.run_name, "F1", self.spec(**change), code=code)

    def test_proven_needs_a_test_and_another_model(self):
        self.replies["claude:confirm"] = dict(required="yes", reason="the comment says so")
        self.assertEqual(self.prove()["result"], "reproduced")
        self.assertIn("1 likely", self.cli("report", self.run_name))
        done = self.cli("confirm", self.run_name, "F1", "--author", "gpt")
        self.assertEqual((done["by"], done["status"]), ("claude", "proven"))
        self.assertIn("1 proven", self.cli("report", self.run_name))

    def test_wrong_expectation_on_correct_code_is_not_proven(self):
        self.replies["claude:confirm"] = dict(required="no", reason="the code is right")
        self.prove()
        self.assertEqual(self.cli("confirm", self.run_name, "F1", "--author", "gpt")["status"], "likely")
        self.cli("dismiss", self.run_name, "F1", "--file", "fee.py", "--quote", "return n * 2", "--reason", "allowed")
        self.assertIn("0 proven, 0 likely, 1 dismissed", self.cli("report", self.run_name))

    def test_a_rejected_test_must_convince_the_same_model(self):
        self.replies["claude:confirm"] = dict(required="no", reason="unrealistic setup")
        self.prove()
        self.cli("confirm", self.run_name, "F1", "--author", "gpt")
        self.replies["claude:confirm"] = dict(required="yes", reason="fine now")
        self.assertIn("already judged", self.cli("confirm", self.run_name, "F1", "--author", "gpt", code=2)["stopped"])
        self.cli("prove", self.run_name, "F1", self.spec())
        self.assertIn("1 likely", self.cli("report", self.run_name))
        self.assertEqual(self.cli("confirm", self.run_name, "F1", "--author", "gpt")["status"], "proven")
        self.assertIn("unrealistic setup", self.cli("report", self.run_name))

    def test_requirement_must_be_real(self):
        self.prove(code=2, requirement=dict(source="fee.py", quote="Fees must always be three units."))
        self.cli("prove", self.run_name, "F1", self.spec(requirement=dict(source="user", quote="charge the customer once")), code=2)

    def test_user_requirement(self):
        self.merged("--requirement", "Retrying must charge the customer once")
        spec = self.spec(requirement=dict(source="user", quote="must charge the customer once"))
        self.assertEqual(self.cli("prove", self.run_name, "F1", spec)["result"], "reproduced")

    def test_failures_that_prove_nothing(self):
        self.assertEqual(self.prove(control=["/bin/sh", "-c", "exit 1"])["result"], "blocked")
        self.assertEqual(self.cli("prove", self.run_name, "F1", self.spec(probe=["/bin/sh", "-c", "echo boom; exit 1"]))["result"], "blocked")
        self.assertEqual(self.cli("prove", self.run_name, "F1", self.spec(probe=["/bin/sh", "-c", "exit 0"]))["result"], "not_reproduced")

    def test_tests_are_contained(self):
        self.write(".env", "KEY=private-value")
        probe = "; ".join([
            "cat %s/.env && echo LEAK-ENV" % self.repo, "cat %s && echo LEAK-HOME" % (Path.home() / ".zsh_history"),
            "ls %s && echo LEAK-DIR" % (Path.home() / "Documents"), "echo x > %s/made && echo LEAK-WRITE" % self.repo,
            "/usr/bin/curl -sm3 https://example.com && echo LEAK-NET", "env | grep FAKE_REPLIES && echo LEAK-VARS", "echo FINISHED; exit 1"])
        shown = self.prove(probe=["/bin/sh", "-c", probe], expect="FINISHED")
        self.assertEqual(shown["result"], "reproduced")
        self.assertNotIn("LEAK", shown["output"])
        self.assertNotIn("private-value", shown["output"])
        self.assertFalse((self.repo / "made").exists())


@unittest.skipUnless(MAC, "the reviewer sandbox is macOS only")
class RealSandboxes(Base):
    """Uses the installed tools' sandboxes on dummy files. No model is called."""

    def reason(self, family):
        self.prepared()
        code = "import sys; sys.path.insert(0, %r); import review; print(review.isolated(%r, review.CACHE / %r))" % (
            str(ROOT / "scripts"), family, self.run_name)
        env = {k: v for k, v in self.env.items() if not k.endswith("_BIN")}
        return subprocess.run([sys.executable, "-Bc", code], capture_output=True, text=True, env=env).stdout.strip()

    def test_installed_tools(self):
        for family in ("claude", "gpt", "grok"):
            with self.subTest(family=family):
                why = self.reason(family)
                if "not installed" in why:
                    self.skipTest(family + " is not installed")
                self.assertEqual(why, "None")


if __name__ == "__main__":
    unittest.main()
