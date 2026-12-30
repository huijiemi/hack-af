"""PR summaries use the same validated pairs and revisions as the score check."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_paired import case, write_report
from tools import compare, paired, tiers


def report(prefix, tail, *, invalid=False):
    with TemporaryDirectory() as temp:
        base, candidate = Path(temp) / "base", Path(temp) / "candidate"
        rows = [case(f"dev{i:04d}", prefix if i < 12 else tail) for i in range(1000)]
        if invalid:
            rows[-1] = case(rows[-1]["id"], 0, "timeout")
        write_report(base, [case(row["id"], 0.5) for row in rows])
        write_report(candidate, rows, "c" * 64)
        scores = paired.compare(base, candidate)
    return {
        "sources": {side: {"commit": c * 40, "submission_sha256": c * 64}
                    for side, c in zip(compare.SIDES, "ac")},
        "candidate_parents": ["a" * 40, "b" * 40], "rules": {}, "tier": "full",
        "scores": scores, "breakdown": tiers.breakdown(scores["cases"]),
        "promotion_passed": compare.promotion_passes(scores),
    }


class PromotionSummaryTests(unittest.TestCase):
    @patch.dict(os.environ, GITHUB_REPOSITORY="owner/hack-af", GITHUB_RUN_ID="42",
                GITHUB_RUN_ATTEMPT="2")
    def test_regression_after_early_gain_and_links_to_exact_run(self):
        data = report(0.75, 0.4)
        text = compare.promotion_summary(data)
        self.assertIn("Regression", text)
        self.assertNotIn("confirmation", text)
        self.assertIn("| First 12 | 0.5000000 | 0.7500000 | +0.2500000 | 12/12 | 12/12 |", text)
        self.assertIn("| First 100 | 0.5000000 | 0.4420000 | -0.0580000 | 100/100 | 100/100 |", text)
        self.assertIn("| **Full 1,000** | 0.5000000 | 0.4042000 | -0.0958000 | 1000/1000 | 1000/1000 |", text)
        for c in "abc":
            self.assertIn("https://github.com/owner/hack-af/commit/" + c * 40, text)
        self.assertIn("https://github.com/owner/hack-af/actions/runs/42/attempts/2", text)
        self.assertTrue(compare.summary(data).startswith("# hack-af\n\n" + text))

    def test_confirmation_prompt_only_for_exact_valid_tie(self):
        text = compare.promotion_summary(report(0.5, 0.5))
        self.assertIn("Tie", text)
        self.assertIn("Public paired evaluation", text)
        self.assertIn("maintainer confirmation", text)
        self.assertIn("+0.0000000", text)
        for delta, verdict, change in ((1e-9, "Improved", "+1e-09"), (-1e-9, "Regression", "-1e-09")):
            with self.subTest(delta=delta):
                text = compare.promotion_summary(report(0.5 + delta, 0.5 + delta))
                self.assertIn(verdict, text)
                self.assertIn(f"| 0.5000000 | 0.5000000 | {change} |", text)
                self.assertNotIn("confirmation", text)

    def test_invalid_cases_block_even_when_score_increases(self):
        text = compare.promotion_summary(report(0.6, 0.6, invalid=True))
        self.assertIn("Invalid predictions", text)
        self.assertIn("Merge blocked", text)
        self.assertIn("| 1000/1000 | 999/1000 |", text)
        self.assertNotIn("confirmation", text)
