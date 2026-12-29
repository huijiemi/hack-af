"""Replay the owner's pre-merge comments offline against the real two-parent Git history."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import test_quick_credit as fixture
from tools import (attribution_gate as gate, attribution_import as importer,
                   leaderboard, open_credit, quick_experiments as quick)
from tools.improve_review import _git


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.t = t = fixture.QuickCreditTests()
        self.addCleanup(t.doCleanups)
        t.setUp()
        t.archive()
        owner = dict(id=13, login="zhoubay", type="User")
        t.pr.update(state="closed", body=f"Attribution: {fixture.QID} Reused the rule.", comments=1)
        t.pr["base"]["repo"].update(owner=owner)
        t.pr["base"]["sha"] = t.base
        t.pr["user"]["type"] = "User"
        self.tree = _git(t.repo, "rev-parse", t.merge + "^{tree}").decode().strip()
        report = gate.evaluate(dict(t.pr, attribution_tree=self.tree), [], list(quick.reviewed()), [], owner["id"])
        prefix = f"/hack-af attribution {fixture.QID} {report['bindings'][fixture.QID]}"
        self.comment = fixture.comment(8184614104, owner, prefix + " rewrites Removed the cap.\n"
                                       "Implementation: Linear decoder and tests.")
        self.comment.update(issue_url=f"https://api.github.com/repos/{quick.PROJECT}/issues/42",
                            created_at="2026-12-29T13:00:00Z", updated_at="2026-12-29T13:00:00Z")
        self.data = dict(dev=t.merge, prs=[t.pr], ledger=t.ledger, comments={"42": [self.comment]})

    def stage(self, **kwargs):
        return importer.stage(self.t.repo, self.data, **kwargs)

    def test_preview_register_and_preserve_corrections(self):
        original = deepcopy(self.data)
        preview = self.stage()
        self.assertEqual(preview["imported"], {"42": self.comment["id"]})
        self.assertEqual(list(open_credit.ARCHIVE.iterdir()), [])
        self.assertEqual(self.data, original)
        module = self.t.repo / "open_credit.py"
        module.write_bytes(b"REVIEWED = {}\n")
        with patch.object(open_credit, "__file__", str(module)):
            self.assertEqual(self.stage(write=True, pin=True), preview)
        self.assertIn(next(iter(preview["pins"].values())), module.read_text())
        open_credit.REVIEWED.update(preview["pins"])
        row, = open_credit.reviewed(check=True)
        self.assertEqual(row["review"]["tree"], self.tree)
        self.assertEqual(row["review"]["comments"][fixture.QID]["id"], self.comment["id"])
        promotion, = leaderboard.build(self.t.history())["promotions"]
        self.assertEqual(promotion["attribution"]["methods"][0]["contributor"], "BNSWT")
        self.assertEqual(self.stage(write=True)["skipped"], {"42": "already-reviewed"})
        self.assertEqual(row, next(open_credit.reviewed()))

    def test_different_merged_tree_or_premerge_tip_invalidates_approval(self):
        t = self.t
        # The live dev tip can move after integration without changing its reviewed parents.
        t.pr["base"]["sha"] = self.data["dev"] = _git(
            t.repo, "commit-tree", self.tree, "-p", t.merge, "-m", "Later", timestamp=1700000001
        ).decode().strip()
        self.assertTrue(self.stage()["pins"])
        older = _git(t.repo, "commit-tree", self.tree, "-p", t.base, "-m", "Dev update",
                     timestamp=1700000001).decode().strip()
        alternate = _git(t.repo, "rev-parse", t.source + "^{tree}").decode().strip()
        for tree, base in ((self.tree, older), (alternate, t.base)):
            t.pr["merge_commit_sha"] = self.data["dev"] = _git(
                t.repo, "commit-tree", tree, "-p", base, "-p", t.head, "-m", "Merge", timestamp=1700000002
            ).decode().strip()
            self.assertFalse(self.stage()["pins"])

    def test_independent_self_edited_late_or_missing_decisions_give_no_credit(self):
        independent = self.comment["body"].split(" rewrites ")[0] + " independent Unrelated code."
        for change in (dict(body=independent), dict(updated_at="2026-12-29T13:01:00Z"),
                       dict(user=self.t.pr["user"]), dict(created_at="2026-12-29T15:00:00Z",
                                                         updated_at="2026-12-29T15:00:00Z")):
            with self.subTest(change=change), patch.dict(self.comment, change):
                self.assertFalse(self.stage(write=True)["pins"])
        self.data["comments"]["42"] = []
        self.assertFalse(self.stage(write=True)["pins"])
        self.assertEqual(list(open_credit.ARCHIVE.iterdir()), [])

    def test_manual_review_and_withdrawal_take_priority(self):
        self.t.approve()
        self.assertEqual(self.stage()["skipped"], {"42": "already-reviewed"})
        with patch.object(open_credit, "REVIEWED", {}):
            self.t.ledger.append(fixture.comment(8184614105, fixture.AUTHOR,
                                                f"/hack-af consent {fixture.QID} none"))
            self.assertFalse(self.stage()["pins"])

    def test_later_consent_unlocks_existing_approval_but_future_requests_cannot_block_it(self):
        record = quick.get(fixture.QID)
        private = dict(record, public_credit=False, contributor=None, author_id=None, repo=None,
                       consent=int(fixture.QID[1:]))
        with patch.object(quick, "reviewed", return_value=[private]):
            self.assertEqual(self.stage()["skipped"], {"42": "awaiting-consent"})
        self.t.ledger[-1].update(created_at="2026-12-29T15:00:00Z", updated_at="2026-12-29T15:00:00Z")
        future = dict(record, id="Q8184614155", created_at="2026-12-29T15:30:00Z")
        self.data["prs"].append(dict(self.t.pr, number=41, merged=False))
        self.data["comments"]["41"] = []
        with patch.object(quick, "reviewed", return_value=[record, future]):
            result = self.stage()
        self.assertEqual(result["imported"], {"42": self.comment["id"]})
        self.assertEqual(result["skipped"], {"41": "cannot-verify"})
