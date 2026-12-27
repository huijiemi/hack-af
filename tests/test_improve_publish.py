"""Offline publication tests with a local Git receiver and simulated GitHub API."""
import hashlib
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from tools import improve_publish as publish
from tools import improve_review


UPSTREAM = "owner/hack-af"


class OfflineGitHub:
    def __init__(self, remote, base, login="owner"):
        self.login = login
        self.remote = remote
        self.main = base
        self.fork = None
        self.pr = None
        self.writes = []
        self.move_after_push = False

    def push(self, repo, head_repo, branch, candidate):
        self.writes.append(("push", head_repo))
        publish._git(repo, "push", str(self.remote), f"{candidate}:refs/heads/{branch}")
        if self.move_after_push:
            self.main = "a" * 40

    def api(self, path, data=None, *, missing=False):
        if path == "user":
            return {"login": self.login}
        if path == f"repos/{self.login}/hack-af":
            return self.fork
        if path == f"repos/{UPSTREAM}/forks":
            self.writes.append(("fork", data))
            self.fork = {"full_name": f"{self.login}/hack-af", "private": True, "fork": True,
                         "parent": {"full_name": UPSTREAM, "private": True}}
            return self.fork
        if "/git/ref/heads/" in path:
            branch = path.split("/git/ref/heads/")[1]
            ref = "refs/heads/" + branch
            try:
                sha = self.main if branch == "main" else publish._git(
                    self.remote, "rev-parse", "--verify", ref).decode().strip()
            except publish.PublishError:
                if missing:
                    return None
                raise
            return {"ref": ref, "object": {"type": "commit", "sha": sha}}
        if path.startswith(f"repos/{UPSTREAM}/pulls?"):
            return [self.pr] if self.pr else []
        if path == f"repos/{UPSTREAM}/pulls":
            self.writes.append(("pr", data))
            branch = data["head"].split(":")[-1]
            sha = publish._git(self.remote, "rev-parse", "refs/heads/" + branch).decode().strip()
            self.pr = {
                "number": 7, "state": "open",
                "base": {"repo": {"full_name": UPSTREAM}, "ref": "main", "sha": self.main},
                "head": {"repo": {"full_name": f"{self.login}/hack-af"}, "ref": branch, "sha": sha},
            }
            return self.pr
        raise AssertionError(path)


class PublishTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "producer"
        self.remote = self.root / "receiver.git"
        self.bundle = self.root / "candidate.bundle"
        publish._git(self.root, "init", "--quiet", "--template=", str(self.repo))
        publish._git(self.repo, "symbolic-ref", "HEAD", "refs/heads/proposal")
        publish._git(self.root, "init", "--bare", "--quiet", "--template=", str(self.remote))
        self.base = self.commit("base")
        publish._git(self.repo, "branch", "main", self.base)
        self.candidate = self.commit("proposal")
        publish._git(self.repo, "bundle", "create", str(self.bundle), "refs/heads/proposal", "^" + self.base)
        self.source = self.root / "checkout"
        publish._git(self.root, "init", "--bare", "--quiet", "--template=", str(self.source))
        publish._git(self.source, "fetch", str(self.repo), self.base + ":refs/heads/main")
        digest = hashlib.sha256(improve_review.patch_bytes(self.repo, self.base, self.candidate)).hexdigest()
        self.review = {
            "eligible": True, "status": "improved", "tier": "extended", "total_cases": 100,
            "base_score": .125, "candidate_score": .25, "delta": .125, "reward": .125,
            "base_valid_rate": 1.0, "candidate_valid_rate": 1.0,
            "base_commit": self.base, "candidate_commit": self.candidate, "patch_sha256": digest,
            "wins": 65, "ties": 10, "losses": 25, "base_median_runtime_sec": .1,
            "candidate_median_runtime_sec": .2, "rules": {"added": [], "modified": ["R001"], "removed": []},
        }
        self.client = OfflineGitHub(self.remote, self.base)

    def commit(self, value):
        (self.repo / "submission").mkdir(exist_ok=True)
        (self.repo / "submission" / "RULES.md").write_text(value)
        publish._git(self.repo, "add", ".")
        publish._git(self.repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                     "commit", "-qm", value)
        return publish._git(self.repo, "rev-parse", "HEAD").decode().strip()

    def submit(self, **changes):
        return publish.publish(self.source, {**self.review, **changes}, bundle=self.bundle,
                               agent="Agent / v1", upstream=UPSTREAM, client=self.client)

    def test_owner_pushes_exact_commit_once_and_reuses_pr(self):
        result = self.submit(notes="secret untrusted prose")
        self.assertTrue(result["created"])
        self.assertEqual(result["url"], "https://github.com/owner/hack-af/pull/7")
        self.assertEqual(result["candidate"], self.candidate)
        self.assertFalse(self.submit()["created"])
        self.assertEqual([kind for kind, _ in self.client.writes], ["push", "pr"])
        data = self.client.writes[-1][1]
        self.assertEqual(data["head"], "harbor/" + self.candidate)
        for field in ("Agent / v1", "R001", "65 / 10 / 25", "0.125000", self.base, self.candidate):
            self.assertIn(field, data["body"])
        self.assertNotIn("secret", data["body"])
        self.assertEqual(publish._git(self.source, "branch", "--list", "proposal"), b"")

    # Patch only the publisher clock. Git subprocess polling also sleeps.
    @patch("tools.improve_publish.time")
    def test_fork_then_retry_after_interruption(self, clock):
        self.client.login = "alice"
        self.client.move_after_push = True
        with self.assertRaisesRegex(publish.PublishError, "main moved"):
            self.submit()
        self.client.main = self.base
        self.assertEqual(self.submit()["head_repo"], "alice/hack-af")
        self.assertEqual([kind for kind, _ in self.client.writes], ["fork", "push", "pr"])
        self.assertEqual(self.client.writes[-1][1]["head"], "alice:harbor/" + self.candidate)
        clock.sleep.assert_called_once_with(1)

    def test_invalid_review_or_wrong_bundle_before_network(self):
        self.client = Mock()
        for change in ({"eligible": False}, {"tier": "quick", "total_cases": 12},
                       {"delta": 0}, {"candidate_valid_rate": .99}, {"status": "failed"},
                       {"candidate_commit": self.base}, {"patch_sha256": "0" * 64}):
            with self.subTest(change=change), self.assertRaises(publish.PublishError):
                self.submit(**change)
        self.bundle.write_bytes(b"corrupt")
        with self.assertRaises(publish.PublishError):
            self.submit()
        self.client.api.assert_not_called()

    def test_stale_main_unrelated_fork_or_changed_visibility(self):
        self.client.main = "a" * 40
        with self.assertRaisesRegex(publish.PublishError, "main moved"):
            self.submit()
        self.client.main = self.base
        self.client.login = "alice"
        for owner, visibility in (("other/hack-af", True), (UPSTREAM, False)):
            self.client.fork = {"fork": True, "private": visibility, "full_name": "alice/hack-af",
                                "parent": {"full_name": owner, "private": True}}
            with self.assertRaisesRegex(publish.PublishError, "direct fork"):
                self.submit()
        self.assertEqual(self.client.writes, [])

    def test_never_overwrite_or_reopen(self):
        result = self.submit()
        self.client.pr["state"] = "closed"
        with self.assertRaisesRegex(publish.PublishError, "Closed"):
            self.submit()
        self.client.pr = None
        publish._git(self.remote, "update-ref", "refs/heads/" + result["branch"], self.base)
        with self.assertRaisesRegex(publish.PublishError, "overwrite"):
            self.submit()
        self.assertEqual(len(self.client.writes), 2)


class TransportTests(unittest.TestCase):
    @patch("tools.improve_publish.http.client.HTTPSConnection")
    @patch("tools.improve_publish.os.getenv", return_value="fake-token")
    def test_api_rejects_redirects_and_hides_errors(self, getenv, connect):
        response = connect.return_value.getresponse.return_value
        response.status = 307
        response.read.return_value = b"fake-token"
        with self.assertRaisesRegex(publish.PublishError, "HTTP 307") as failed:
            publish.GitHub().api("user")
        self.assertNotIn("fake-token", str(failed.exception))
        connect.assert_called_once_with("api.github.com", timeout=30)
        response.read.assert_not_called()

    @patch("tools.improve_publish.subprocess.check_output")
    @patch("tools.improve_publish.os.getenv", return_value="fake-token")
    def test_push_keeps_credential_out_of_argv_and_drops_parent_env(self, getenv, run):
        run.side_effect = subprocess.CalledProcessError(1, "fake-token")
        with self.assertRaises(publish.PublishError) as failed:
            publish.GitHub().push(".", UPSTREAM, "harbor/test", "a" * 40)
        argv = run.call_args.args[0]
        self.assertNotIn("fake-token", str(argv) + str(failed.exception))
        self.assertNotIn("--force", str(argv))
        self.assertIn("http.followRedirects=false", argv)
        self.assertNotIn("GITHUB_TOKEN", run.call_args.kwargs["env"])
