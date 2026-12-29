"""Simulate the #43 handoff with local Git objects and a synthetic Issue ledger."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import test_leaderboard
from tools import (attempt_archive, attempts, attribution_review, cloud_queue, cloud_quota,
                   cloud_workflow, credit_page, credits, leaderboard, leaderboard_page,
                   open_credit, quick_experiments as quick)
from tools.improve_review import _git

QID = "Q8184537485"
AUTHOR = dict(login="BNSWT", id=101, type="User")
BOT = dict(login="github-actions[bot]", id=cloud_quota.BOT_ID, type="Bot")


def comment(cid, user, body):
    stamp = "2026-12-29T11:51:38Z"
    return dict(id=cid, user=user, issue_url="https://api.github.com/" + cloud_queue.THREAD,
                body=body, created_at=stamp, updated_at=stamp)


class QuickCreditTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve()
        _git(self.repo, "init", "--quiet", "--template=")
        (self.repo / "submission").mkdir()
        (self.repo / "submission/RULES.md").write_text("Fixture")
        self.base = self.commit("return min(size, 25)")
        self.source = self.commit("return size")
        _git(self.repo, "checkout", "--quiet", "--detach", self.base)
        self.head = self.commit("return max(0, size)")
        tree = _git(self.repo, "rev-parse", "HEAD^{tree}").decode().strip()
        self.merge = _git(self.repo, "commit-tree", tree, "-p", self.base, "-p", self.head,
                          "-m", "Merge pull request #42", timestamp=1700000000).decode().strip()
        self.line = [self.base, self.merge]
        self.pr = dict(number=42, base=dict(ref="dev", repo=dict(full_name=quick.PROJECT)),
                       user=dict(login="qingsong1023", id=102), body="", head=dict(sha=self.head),
                       merged=True, merge_commit_sha=self.merge, merged_at="2026-12-29T14:00:00Z")
        _, detail = cloud_workflow.summary(dict(base_mean=.2, candidate_mean=.3, delta=.1,
            base_valid=12, candidate_valid=12, win=12, tie=0, loss=0), self.base, self.source)
        self.ledger = [
            comment(8184537485, AUTHOR, f"/hack-af quick BNSWT/hack-af topic {self.base} {self.source}"),
            comment(8184614102, BOT, f"<!-- hack-af-quick:8184537485 -->\nHack-AF quick · completed\n\n{detail}"),
            comment(8184614103, AUTHOR, f"/hack-af consent {QID} public-credit"),
        ]
        for module in (open_credit, quick):
            folder = self.repo / module.ARCHIVE.name
            folder.mkdir()
            self.enterContext(patch.object(module, "ARCHIVE", folder))
            self.enterContext(patch.object(module, "REVIEWED", {}))
        self.draft = dict(id=1, target=dict(pr=42, base=self.base, head=self.head, merge=self.merge),
                          roles=["implementation"], reason="Rewrote the decoder and added tests.",
                          sources=[dict(source=dict(quick=QID), kind="rewrites", reason="Removed the cap.")])

    def commit(self, body):
        (self.repo / "submission/predict.py").write_bytes(f"def decode(size):\n    {body}\n".encode())
        _git(self.repo, "add", "submission")
        _git(self.repo, "commit", "--quiet", "-m", "fixture", timestamp=1700000000)
        return _git(self.repo, "rev-parse", "HEAD").decode().strip()

    def api(self, path, *, missing=False):
        if path.startswith(cloud_queue.PATH + "?"):
            return self.ledger
        if path.endswith("/heads/dev"):
            return dict(ref="refs/heads/dev", object=dict(type="commit", sha=self.merge))
        if path.endswith("/pulls/42"):
            return self.pr
        if path.endswith("/pulls/41"):
            return dict(self.pr, number=41, merged=False, user=AUTHOR, head=dict(sha=self.source))
        self.assertEqual(path, "users/BNSWT")
        return AUTHOR

    def archive(self):
        quick.REVIEWED.update(quick.stage(self.repo, self, [QID], write=True))

    def prepare(self):
        return open_credit.prepare(self.repo, self, self.draft, self.line)

    def approve(self):
        row = self.prepare()
        digest = sha256(attempts.encode(row)).hexdigest()
        pin = attempt_archive._stage(row, open_credit.ARCHIVE, 1, digest)["pin"]
        open_credit.REVIEWED.update(pin)

    def history(self):
        fixture = test_leaderboard.LeaderboardTests()
        fixture.setUp()
        fixture.revision()["commit"] = self.base
        version = fixture.revision("qingsong1023")
        version.update(commit=self.merge, parents=[self.base, self.head])
        fixture.measure(version, .25, tier="full")
        fixture.history["promotions"] = [dict(commit=self.merge, prs=[42], base_commit=self.base,
            panel=version["evaluations"][0]["panel"], score=.25, base_score=.2, delta=.05, run=77)]
        return fixture.history

    def test_uncited_rewrite_needs_review_then_decorates_one_full_score(self):
        self.archive()
        self.assertIn(QID, attribution_review.summary(self.repo, self.base, self.merge))
        history = self.history()
        original = deepcopy(history)
        self.assertNotIn("BNSWT", leaderboard_page.render(leaderboard.build(history)))
        self.approve()
        self.assertEqual(credits.build([self.base], rows=[])["works"], [])
        graph = credits.build(self.line, rows=[], check=True)
        author, implementer = graph["contributors"]
        self.assertEqual((author["linked_prs"], author["descendant_prs"], author["open_roles"]),
                         ([], [42], {"idea": 1}))
        self.assertEqual(implementer["open_roles"], {"implementation": 1})
        self.assertIn("issues/32#issuecomment-8184537485", credit_page.render(graph))
        board = leaderboard.build(history)
        self.assertEqual(history, original)
        promotion, = board["promotions"]
        self.assertEqual(promotion["attribution"]["methods"], [
            dict(contributor="BNSWT", quick=QID, reason="Removed the cap.")])
        self.assertEqual(promotion["attribution"]["implementation"]["contributor"], "qingsong1023")
        self.assertEqual((board["measured_count"], promotion["delta"]), (1, .05))
        self.assertIn("@BNSWT", leaderboard_page.render(board))
        history["versions"][-1]["parents"][1] = "e" * 40
        self.assertEqual(open_credit.attributions(history), {})
        history["versions"][-1]["parents"][1] = self.head
        history["promotions"][0]["prs"] = [41]
        self.assertEqual(open_credit.attributions(history), {})

    def test_quick_pr_and_archive_collapse_to_one_adoption(self):
        self.archive()
        entry = quick.get(QID)
        self.draft["sources"][:0] = [dict(self.draft["sources"][0], source=ref) for ref in
            (dict(pr=41, base=self.base, head=self.source), dict(experiment="f" * 64))]
        with patch("tools.experiment_archive.fetch", return_value=dict(entry, author="BNSWT")):
            self.approve()
        work, downstream = credits.build(self.line, rows=[])["works"]
        self.assertEqual(work["external_citations"], 1)
        ref, = downstream["references"]
        self.assertEqual(ref["version"], {"quick": QID})

    def test_comparison_grants_no_method_role_or_score_credit(self):
        self.archive()
        self.draft["sources"][0]["kind"] = "compares"
        self.approve()
        self.assertEqual(open_credit.attributions(self.history()), {})
        self.assertEqual(credits.build(self.line, rows=[])["contributors"][0]["open_roles"], {})

    def test_missing_and_withdrawn_permission_or_a_changed_pin_stop_credit(self):
        consent = self.ledger.pop()
        self.archive()
        with self.assertRaisesRegex(ValueError, "permission"):
            self.prepare()
        self.ledger.append(consent)
        raw = attempts.encode(quick.prepare(self.repo, self, QID))
        path = quick.ARCHIVE / f"{QID}.json"
        path.write_bytes(raw)
        quick.REVIEWED[QID] = sha256(raw).hexdigest()
        self.approve()
        self.ledger.append(comment(8184614104, AUTHOR, f"/hack-af consent {QID} none"))
        with self.assertRaisesRegex(ValueError, "consent"):
            self.prepare()
        raw = attempts.encode(dict(quick.get(QID), hypothesis="New description", hypothesis_source="maintainer"))
        path.write_bytes(raw)
        quick.REVIEWED[QID] = sha256(raw).hexdigest()
        with self.assertRaisesRegex(ValueError, "evidence changed"):
            open_credit.attributions(self.history())

    def test_recheck_final_merge_and_source_chronology(self):
        self.archive()
        for field, value in [("merged", False), ("head", dict(sha="a" * 40)),
                             ("merged_at", "2026-01-01T00:00:00Z")]:
            with self.subTest(field=field), patch.dict(self.pr, {field: value}), self.assertRaises(ValueError):
                self.prepare()
        self.draft["target"].pop("merge")
        with self.assertRaisesRegex(ValueError, "final PR merge"):
            self.prepare()
