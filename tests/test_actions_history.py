"""Replay real Git merges with synthetic Full reports and a detached data branch."""
import json
import os
import subprocess
import unittest
from unittest.mock import Mock, patch

import test_full_promotions
from tools import actions_history as flow, leaderboard


class ActionsHistoryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = f = test_full_promotions.FullPromotionTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.project = f.project
        self.enterContext(patch.object(flow, "BASELINE", self.project.initial))

    def archive(self, bundle):
        project = self.project
        env = dict(os.environ, GIT_INDEX_FILE=str(project.root / "separate-index"))

        def git(*args, data=b""):
            return subprocess.check_output(
                ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "-c", "commit.gpgsign=false", *args],
                cwd=project.repo, input=data, env=env).strip().decode()

        git("read-tree", "--empty")
        for name, text in bundle["files"].items():
            oid = git("hash-object", "-w", "--stdin", data=text.encode())
            git("update-index", "--add", "--cacheinfo", f"100644,{oid},{name}")
        commit = git("commit-tree", git("write-tree"), "-m", "Only Full receipts")
        git("update-ref", flow.DATA, commit)
        return commit

    def test_backfill_then_rebuild_without_actions_reports(self):
        first, a = self.fixture.merge()
        latest, b = self.fixture.merge(35, .375, .5, "b")
        fetch = Mock(side_effect=[(json.dumps(a).encode(), 1028, 2), (json.dumps(b).encode(), 1035, 2)])
        t = self.project
        data, bundle = flow.build(t.repo, latest, fetch=fetch)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [28, 35])
        self.assertEqual([p["commit"] for p in data["promotions"]], [first, latest])
        self.assertIsNone(bundle["expected"])
        self.assertEqual(len(bundle["files"]), 4)
        self.assertNotIn("never publish", str(bundle))
        self.assertEqual(leaderboard.build(data)["tip"], latest)
        archived = self.archive(bundle)
        (t.repo / "README").write_text("Maintenance only")
        tip = t.save("Maintenance")
        verify = Mock()
        rebuilt, batch = flow.build(t.repo, tip, fetch=fetch, verify=verify)
        verify.assert_called_once_with(archived)
        self.assertEqual(rebuilt["promotions"], data["promotions"])
        self.assertEqual(batch, dict(expected=archived, tip=tip, files={}))
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(t.git("rev-parse", "HEAD"), tip)
        self.assertFalse((t.repo / "records").exists())

    def test_committed_receipts_need_no_remote_and_no_new_registration(self):
        oid, report = self.fixture.merge()
        self.fixture.record(oid, report)
        tip = self.project.save("Reviewed legacy result")
        deny = Mock(side_effect=AssertionError)
        data, bundle = flow.build(self.project.repo, tip, fetch=deny, verify=deny)
        self.assertEqual([p["commit"] for p in data["promotions"]], [oid])
        self.assertEqual(bundle["files"], {})

    def test_fail_closed_on_missing_report_untrusted_or_unrelated_archive(self):
        oid, report = self.fixture.merge()
        repo = self.project.repo
        with self.assertRaisesRegex(ValueError, "missing"):
            flow.build(repo, oid, fetch=Mock(side_effect=ValueError("missing")))
        _, batch = flow.build(repo, oid, fetch=lambda *_: (json.dumps(report).encode(), 500, 2))
        self.archive(batch)
        with self.assertRaisesRegex(ValueError, "unsigned"):
            flow.build(repo, oid, verify=Mock(side_effect=ValueError("unsigned")))
        batch["files"]["not-a-receipt"] = "data"
        self.archive(batch)
        with self.assertRaisesRegex(ValueError, "data tree"):
            flow.build(repo, oid, verify=Mock())

    def test_no_silent_skip_for_unattributed_predictor_change(self):
        self.project.source.write_text("X = 123\n")
        tip = self.project.save("No PR")
        with self.assertRaisesRegex(ValueError, "predictor merge"):
            flow.build(self.project.repo, tip)
