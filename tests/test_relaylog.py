import os
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from relaylog.workspace import _normalized_origin


PACKAGE = Path(__file__).resolve().parents[1]


def git(workspace, *args):
    result = subprocess.run(
        ["git", "-C", str(workspace), *args], env=dict(os.environ), capture_output=True, text=True, check=False
    )
    if result.returncode:
        raise AssertionError(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


class RelayLogFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.data = self.root / "private data"
        self.db = self.data / "relaylog.sqlite3"
        self.env = {
            **os.environ, "RELAYLOG_HOME": str(self.data), "PYTHONIOENCODING": "utf-8",
            "CODEX_HOME": str(self.root / "codex-fixtures"),
            "CLAUDE_CONFIG_DIR": str(self.root / "claude-fixtures"),
        }

    def cli(self, workspace, *args, code=0, before=True):
        options = ["--workspace", str(workspace)]
        command = [*options, *args] if before else [*args, *options]
        result = subprocess.run(
            [sys.executable, "-m", "relaylog", *command], cwd=PACKAGE,
            env=self.env, capture_output=True, encoding="utf-8", check=False,
        )
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        return result.stdout + result.stderr

    def directory(self, name):
        path = self.root / name
        path.mkdir()
        return path

    def save(self, workspace, task, done, *args):
        return self.cli(workspace, "save", "--task", task, "--done", done, "--next", "Continue the review", *args)


class RelayLogTestCase(RelayLogFixture):
    def test_directory_fallback_and_missing_data_are_read_only(self):
        folder = self.directory("folder")
        self.assertIn("no Git checkout detected", self.cli(folder, "resume", before=False))
        self.assertFalse(self.data.exists())
        self.assertIn("Workspace is not a directory", self.cli(self.root / "missing", "resume", code=1))
        self.save(folder, "Proofread", "Updated draft")
        self.assertIn("Updated draft", self.cli(folder, "resume", "proofread"))
        self.assertIn("No matching task", self.cli(self.directory("unrelated"), "resume", "Proofread", code=1))
        self.assertEqual(list(folder.iterdir()), [])

    def test_explicit_id_bridges_directories_and_preserves_setup(self):
        first = self.directory("first")
        second = self.directory("second")
        self.cli(first, "--project", "handbook", "setup", "--note", "Use the bound theme", "--ref", "theme/guide.md")
        self.save(first, "Polish headings", "Changed the first heading", "--project", "handbook")
        output = self.cli(second, "--project", "handbook", "resume")
        for expected in ("Changed the first heading", "Use the bound theme", "theme/guide.md", str(first)):
            self.assertIn(expected, output)
        self.assertNotIn("bound theme", self.cli(second, "resume"))

    def test_ambiguous_matches_exact_precedence_and_bounded_history(self):
        folder = self.directory("workspace")
        for version in range(5):
            self.save(folder, "Report", f"Report revision {version}")
        self.save(folder, "Rewrite report", "Other report progress")
        self.save(folder, "Report citations", "Citations progress")
        self.assertIn("Several tasks match", self.cli(folder, "resume", "rep", code=2))
        result = self.cli(folder, "resume", "REPORT")
        self.assertIn("Report revision 4", result)
        self.assertNotIn("Citations progress", result)
        self.assertNotIn("Report revision 3", result)
        history = self.cli(folder, "resume", "REPORT", "--history")
        self.assertIn("Report revision 2", history)
        self.assertNotIn("Report revision 1", history)
        page = self.cli(folder, "resume", "REPORT", "--before", "3")
        self.assertIn("Report revision 1", page)
        self.assertNotIn("Report revision 2", page)
        recent = self.cli(folder, "resume")
        self.assertIn("Citations progress", recent)
        self.assertNotIn("Other report progress", recent)

    def test_save_requires_bounded_nonempty_inputs(self):
        folder = self.directory("workspace")
        message = self.cli(folder, "save", "--task", " ", "--done", "Started", "--next", "Continue", code=1)
        self.assertIn("Task name must contain", message)
        message = self.cli(folder, "setup", "--note", "x" * 601, code=1)
        self.assertIn("Setup note must contain", message)
        self.assertFalse(self.db.exists())

    def test_resume_finds_task_by_words_in_latest_evidence(self):
        folder = self.directory("workspace")
        self.save(folder, "Theme", "Checked obsolete palette", "--ref", "old.md")
        self.save(folder, "Theme", "Checked revised palette for São Paulo", "--ref", "design/brand-guide.md")
        self.save(folder, "Typography", "Checked revised palette for the checkout", "--ref", "design/typography.md")
        result = self.cli(folder, "resume", "SÃO brand-guide review")
        self.assertIn("Checked revised palette for São Paulo", result)
        self.assertIn("design/brand-guide.md", result)
        self.assertNotIn("Task: Typography", result)
        self.assertIn("Several tasks match", self.cli(folder, "resume", "revised palette", code=2))
        self.assertIn("No matching task", self.cli(folder, "resume", "obsolete", code=1))

    def test_setup_history_can_show_earlier_notes(self):
        folder = self.directory("workspace")
        self.assertIn("No project setup notes saved", self.cli(folder, "setup", "--list"))
        self.assertFalse(self.db.exists())
        for version in range(5):
            self.cli(folder, "setup", "--note", f"Project convention {version}")
        output = self.cli(folder, "setup", "--list")
        self.assertIn("Project convention 4", output)
        self.assertNotIn("Project convention 1", output)
        self.assertIn("setup --list --before 3", output)
        earlier = self.cli(folder, "setup", "--list", "--before", "3")
        self.assertIn("Project convention 1", earlier)
        self.assertNotIn("Project convention 4", earlier)


@unittest.skipUnless(shutil.which("git"), "Git is required for checkout identity tests")
class GitCheckoutTests(RelayLogFixture):
    def make_repo(self, name):
        path = self.directory(name)
        git(path, "init", "-b", "main")
        git(path, "config", "user.name", "RelayLog Test")
        git(path, "config", "user.email", "relaylog@example.invalid")
        git(path, "config", "commit.gpgsign", "false")
        git(path, "commit", "--allow-empty", "-m", "Seed")
        return path

    def test_two_clones_share_history_across_remote_protocols(self):
        seed = self.make_repo("seed")
        first = self.root / "first clone"
        second = self.root / "second clone"
        git(seed, "clone", "--local", str(seed), str(first))
        git(seed, "clone", "--local", str(seed), str(second))
        remote = "https://build-user:fake-token@code.example.invalid/team/site.git?token=fake-query"
        git(first, "remote", "set-url", "origin", remote)
        git(second, "remote", "set-url", "origin", "git@CODE.EXAMPLE.INVALID:team/site.git")
        git(first, "checkout", "-b", "release")
        git(first, "config", "user.name", "RelayLog Test")
        git(first, "config", "user.email", "relaylog@example.invalid")
        git(first, "commit", "--no-gpg-sign", "--allow-empty", "-m", "Release preparation")
        (first / "untracked.txt").write_text("local-only change", encoding="utf-8")
        (second / "untracked.txt").write_text("another local-only change", encoding="utf-8")
        self.save(first, "Deploy review", "Checked staging manifest", "--source", "Editor A", "--ref", "docs/release.md")
        output = self.cli(second, "resume", "deploy")
        for expected in ("Git origin", "Checked staging manifest", str(first), "HEAD differs", "branch differs",
                         "local changes", "before deployment"):
            self.assertIn(expected, output)
        for secret in (remote, "fake-token", "fake-query", "build-user"):
            self.assertNotIn(secret, output)
        with closing(sqlite3.connect(self.db)) as connection:
            dump = "\n".join(connection.iterdump())
        for secret in (remote, "fake-token", "fake-query", "build-user"):
            self.assertNotIn(secret, dump)

        other = self.make_repo("other")
        git(other, "remote", "add", "origin", "https://code.example.invalid/another-team/site.git")
        self.assertNotIn("Checked staging manifest", self.cli(other, "resume"))

    def test_git_worktrees_share_a_project_without_origin(self):
        primary = self.make_repo("primary")
        worktree = self.root / "task checkout"
        git(primary, "worktree", "add", "-b", "feature", str(worktree))
        self.save(worktree, "Update styles", "Changed the typography")
        result = self.cli(primary, "resume", "update styles")
        self.assertIn("Changed the typography", result)
        self.assertIn(str(worktree), result)
        self.assertIn("different checkout or worktree", result)

    def test_resume_falls_back_to_answered_history_in_an_enrolled_checkout(self):
        first = self.make_repo("source")
        second = self.make_repo("destination")
        git(first, "remote", "add", "origin", "https://example.invalid/org/site.git")
        git(second, "remote", "add", "origin", "git@example.invalid:org/site.git")
        self.cli(first, "init")
        base = Path(self.env["CODEX_HOME"])
        base.mkdir()
        with closing(sqlite3.connect(base / "state_5.sqlite")) as db, db:
            db.execute("CREATE TABLE threads(id,cwd,rollout_path,title,updated_at,source)")
            for session, checkout, answer in (
                ("finished", first, "The pending canary is harvest-719. ghp_test-only-synthetic-secret"),
                ("current", second, None),
            ):
                transcript = base / f"{session}.jsonl"
                messages = [{"role": "user", "content": "Continue the checkout canary"}]
                if answer:
                    messages.append({"role": "assistant", "phase": "final", "content": answer})
                transcript.write_text("\n".join(
                    json.dumps({"type": "response_item", "payload": {"type": "message", **message}})
                    for message in messages
                ), encoding="utf-8")
                db.execute("INSERT INTO threads VALUES(?,?,?,?,1,'cli')",
                           (session, str(checkout), str(transcript), "Checkout canary"))
        response = self.cli(second, "resume", "checkout canary")
        self.assertIn("harvest-719", response)
        self.assertIn(f"Different checkout: {first}", response)
        self.assertNotIn("synthetic-secret", response)
        self.assertNotIn("| current", response)
        self.assertNotIn("harvest-719", self.cli(second, "resume", "checkout canary", "--saved-only", code=1))
        git(first, "remote", "set-url", "origin", "https://example.invalid/org/unrelated.git")
        self.assertNotIn("harvest-719", self.cli(second, "resume", "checkout canary", code=1))

    def test_inherited_hook_environment_cannot_redirect_workspace(self):
        primary = self.make_repo("primary")
        other = self.directory("unrelated")
        self.save(primary, "Release", "Verified primary build")
        self.env.update(GIT_DIR=str(primary / ".git"), GIT_WORK_TREE=str(primary))
        result = self.cli(other, "resume")
        self.assertIn("no Git checkout detected", result)
        self.assertNotIn("Verified primary build", result)

    def test_concurrent_same_task_saves_preserve_each_checkout_and_source(self):
        primary = self.make_repo("primary")
        worktree = self.root / "other checkout"
        git(primary, "worktree", "add", "-b", "feature", str(worktree))
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(self.save, primary, "Layout", "Primary progress", "--source", "Editor A")
            second = executor.submit(self.save, worktree, "layout", "Feature progress", "--source", "Editor B")
            first.result()
            second.result()

        latest = self.cli(worktree, "resume", "layout")
        self.assertIn("The previous checkpoint used a different checkout or worktree", latest)
        history = self.cli(worktree, "resume", "layout", "--history")
        for expected in ("Primary progress", "Feature progress", "Editor A", "Editor B", str(primary), str(worktree)):
            self.assertIn(expected, history)


class OriginTests(unittest.TestCase):
    def test_remote_normalization(self):
        expected = "example.invalid/team/Repo"
        self.assertEqual(_normalized_origin("https://EXAMPLE.invalid:443/team/Repo.git/?token=secret"), expected)
        self.assertEqual(_normalized_origin("ssh://git@EXAMPLE.invalid:22/team/Repo.git"), expected)
        self.assertEqual(_normalized_origin("git@example.invalid:team/Repo.git"), expected)
        self.assertEqual(_normalized_origin("ssh://git@example.invalid:2222/team/Repo.git"), "example.invalid:2222/team/Repo")
        self.assertIsNone(_normalized_origin("C:/repos/Repo.git"))
        self.assertIsNone(_normalized_origin("/mnt/repos/Repo.git"))
        self.assertIsNone(_normalized_origin("file:///mnt/repos/Repo.git"))


if __name__ == "__main__":
    unittest.main()
