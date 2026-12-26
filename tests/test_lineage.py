"""Temporary Git histories for the community record."""
from datetime import datetime
from pathlib import Path
import subprocess
import tempfile
import unittest

from tools import lineage


class LineageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "community"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.start = self.save("Initial", "Bootstrap")
        self.git("tag", "v0")

    def git(self, *args):
        return subprocess.check_output([
            "git", "-C", str(self.repo), "-c", "user.name=Maintainer",
            "-c", "user.email=merge@example.invalid", "-c", "commit.gpgsign=false",
            "-c", "core.hooksPath=/dev/null", *args], text=True).strip()

    def save(self, message, author):
        self.git("commit", "-q", "--allow-empty", "--author", author + " <test@example.invalid>",
                 "-m", message)
        return self.git("rev-parse", "HEAD")

    def test_tag_and_singleton(self):
        self.assertEqual(lineage.first_parent(self.repo, "v0", "HEAD"), [self.start])
        row = lineage.metadata(self.repo, "v0")
        stamp = datetime.fromisoformat(row.pop("date"))
        self.assertIsNotNone(stamp.utcoffset())
        self.assertEqual(row, {"commit": self.start, "parents": [], "subject": "Initial",
                               "contributors": ["Bootstrap"], "prs": []})

    def test_merge_credits_only_new_work(self):
        self.git("checkout", "-qb", "topic")
        self.save("Refactor (#18)", "Ada")
        head = self.save("Follow up\n\nCo-authored-by: Ada <one@example.invalid>\n"
                         "Co-Authored-By: 李明 <two@example.invalid>\nPR: #19", "Bea")
        self.git("checkout", "-q", "main")
        base = self.save("Already on main", "Previous")
        self.git("merge", "--no-ff", "-q", "-m", "Merge pull request #21 from topic", head)
        tip = self.git("rev-parse", "HEAD")
        self.assertEqual(lineage.first_parent(self.repo, "v0", "main"), [self.start, base, tip])
        self.assertEqual(lineage.first_parent(self.repo, None, tip), [self.start, base, tip])
        self.assertEqual(lineage.first_parent(self.repo, base, tip), [base, tip])
        with self.assertRaisesRegex(ValueError, "first-parent"):
            lineage.first_parent(self.repo, "topic", "main")
        info = lineage.metadata(self.repo, tip)
        self.assertEqual(info["parents"], [base, head])
        self.assertEqual(info["contributors"][0], "Maintainer")
        self.assertCountEqual(info["contributors"], ["Maintainer", "Ada", "Bea", "李明"])
        self.assertEqual(info["prs"], [21, 19, 18])
        self.assertNotIn("@", str(info))

    def test_squash_and_multiple_trailers(self):
        tip = self.save("Tests (#30)\n\nFixes #111\n\nPR: #30\nPR: #31, #32\n"
                        "Co-authored-by: bob <bob@example.invalid>\n"
                        "Co-authored-by: Alice <A@example.invalid>", "Bob")
        info = lineage.metadata(self.repo, tip)
        self.assertEqual(info["contributors"], ["Bob", "Alice"])
        self.assertEqual(info["prs"], [30, 31, 32])
        self.assertEqual(info["subject"], "Tests (#30)")

    def test_no_control_characters_or_addresses(self):
        tip = self.save("Private owner@example.invalid\t\u202e\x1b[31m " + "x" * 400 +
                        "\n\nCo-authored-by: @helper <helper@example.invalid>", "a@example.invalid")
        info = lineage.metadata(self.repo, tip)
        self.assertNotIn("example.invalid", str(info))
        self.assertTrue(info["subject"].isprintable())
        self.assertLessEqual(len(info["subject"]), 180)
        self.assertIn("@helper", info["contributors"])

    def test_refuse_shallow_history_and_options(self):
        self.save("One more", "Alice")
        clone = self.repo.parent / "shallow"
        self.git("clone", "-q", "--depth=1", self.repo.as_uri(), str(clone))
        with self.assertRaisesRegex(ValueError, "full Git clone"):
            lineage.first_parent(clone, "HEAD", "HEAD")
        with self.assertRaises(ValueError):
            lineage.metadata(self.repo, "--all")
