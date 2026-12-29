"""Simulate #43 with local commits. Importing the predictor would raise."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import attribution_review as review, compare
from tools.improve_review import _git

PREFIX = """raise RuntimeError('never import')
def secondary(size, score):
    score = score - 1.8
"""
BASE = PREFIX + """    bounded = min(size, 25)
    overlong = 0.07 * max(0, size - 15) ** 2
    return score - overlong, bounded
"""
QUICK = PREFIX + "    return score, size\n"
REWRITE = PREFIX + "    best = max(score, 0)\n    return best, size\n"


class AdvisoryReview(unittest.TestCase):
    def test_removed_helix_tuple_gives_specific_review_cue(self):
        path = "submission/predict.py"
        before = {path: b"    ('H', h-0.02-0.25*np.maximum(e,0), 6, 25, 1.8, 15),\n"}
        text = review._evidence(before, "a" * 40, "b" * 40, [(path, "removed", 1)], [(path, "secondary")])
        self.assertIn("helix length cap of 25 and penalty beyond 15 residues", text)
        self.assertIn("predict.py#L1", text)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve()
        _git(self.repo, "init", "--quiet", "--template=")
        (self.repo / "submission").mkdir()
        (self.repo / "submission/RULES.md").write_text("Example\n")
        (self.repo / "rules").mkdir()
        (self.repo / "rules/catalog.json").write_text(json.dumps({
            "rules": [{"id": "R001", "code": {"predict.py": ["secondary"]}}]}))
        self.base = self.commit(BASE)
        self.quick = self.commit(QUICK)
        _git(self.repo, "checkout", "--quiet", "--detach", self.base)
        cases = [dict(id=f"case{i:04d}", base_status="ok", base_score=.2,
                      candidate_status="ok", candidate_score=.3) for i in range(12)]
        self.row = dict(id="Q8184537485", result=8184614102, contributor="BNSWT",
                        base_commit=self.base, candidate_commit=self.quick, public_credit=False,
                        cases=cases, snapshot=None, fingerprints=review.fingerprints(self.repo, self.base, self.quick))
        self.archive = self.enterContext(patch.object(review.quick_experiments, "reviewed",
                                                      return_value=[self.row]))

    def commit(self, code):
        (self.repo / "submission/predict.py").write_bytes(code.encode())
        _git(self.repo, "add", "--all")
        _git(self.repo, "commit", "--quiet", "-m", "No citation", timestamp=1735732800)
        return _git(self.repo, "rev-parse", "HEAD").decode().strip()

    def test_uncited_rewrite_survives_a_deleted_fork(self):
        self.assertTrue(self.row["fingerprints"])
        for digest in self.row["fingerprints"]:
            self.assertRegex(digest, r"^[a-f0-9]{64}$")
        head = self.commit(REWRITE)
        upstream = self.repo / "upstream"
        upstream.mkdir()
        _git(upstream, "init", "--bare", "--quiet", "--template=")
        _git(upstream, "fetch", "--quiet", "--no-tags", str(self.repo), head)
        with self.assertRaises(ValueError):
            _git(upstream, "cat-file", "-t", self.quick)
        report = review.summary(upstream, self.base, head, {"cases": self.row["cases"]})
        self.assertIn("[Q8184537485](https://github.com/zhoubay/hack-af/issues/32#issuecomment-8184537485)", report)
        self.assertIn("issuecomment-8184614102", report)
        self.assertIn(f"blob/{self.base}/submission/predict.py#L4", report)
        self.assertIn("secondary()", report)
        self.assertIn("R001", report)
        self.assertIn("12/12", report)
        self.assertNotIn("BNSWT", report)
        self.assertNotIn("never import", report)
        self.assertEqual(_git(upstream, "for-each-ref"), b"")

    def test_equal_scores_and_same_function_only_cannot_trigger_overlap(self):
        head = self.commit(BASE.replace("score - 1.8", "score - 2.0"))
        report = review.summary(self.repo, self.base, head, {"cases": self.row["cases"]})
        self.assertIn("**Possible overlaps** 0", report)
        self.assertNotIn("Q8184537485", report)

    def test_do_not_count_changes_inherited_from_dev(self):
        _git(self.repo, "checkout", "--quiet", "--detach", self.quick)
        head = self.commit(QUICK.replace("score - 1.8", "score - 2.0"))
        self.assertIn("**Possible overlaps** 0", review.summary(self.repo, self.quick, head))

    def test_only_compare_matching_baselines_and_report_unavailable_archive(self):
        head = self.commit(REWRITE)
        scores = {"cases": [dict(c, base_score=.1) for c in self.row["cases"]]}
        report = review.summary(self.repo, self.base, head, scores)
        self.assertIn("**Possible overlaps** 1", report)
        self.assertNotIn("12/12", report)
        self.archive.side_effect = ValueError("untrusted input")
        self.assertIn("search unavailable", review.summary(self.repo, self.base, head))

    def test_promotion_shows_the_hint_in_markdown_only(self):
        head = self.commit(REWRITE)
        args = SimpleNamespace(repo=self.repo, base=self.base, candidate=head, require_head="b" * 40,
                               runner_image="runner", scorer_image="scorer", out=self.repo / "report",
                               limit=1000, promotion=True, check_only=False)
        cases = [dict(self.row["cases"][0], id=f"case{i:04d}", delta=.1) for i in range(1000)]
        side = dict(successful_cases=1000, valid_rate=1, median_runtime_sec=1)
        scores = dict(base=dict(side, reward=.2), candidate=dict(side, reward=.3),
                      delta=dict(reward=.1, valid_rate=0, median_runtime_sec=0), total_cases=1000,
                      cases=cases, wins=1000, ties=0, losses=0, regressions=[], recoveries=[])
        with patch.object(compare, "prepare", return_value=dict(sources={}, rules={})), \
                patch.object(compare, "image_id"), patch.object(compare, "grade", return_value=scores), \
                redirect_stdout(StringIO()):
            self.assertEqual(compare.run(args), 0)
        data = (args.out / "comparison.json").read_text()
        self.assertTrue(json.loads(data)["promotion_passed"])
        self.assertNotIn(self.row["id"], data)
        self.assertIn(self.row["id"], (args.out / "comparison.md").read_text())
