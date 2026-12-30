"""Offline handoff between a trusted Full measurement and the PR score check."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_pr_summary import report
from tools import compare, pr_gate


class ScoreGateTests(unittest.TestCase):
    def setUp(self):
        self.env = dict(GITHUB_REPOSITORY="zhoubay/hack-af", GITHUB_REPOSITORY_OWNER_ID="67",
                        GITHUB_EVENT_NAME="pull_request", PR_NUMBER="54", GITHUB_RUN_ID="93",
                        GITHUB_RUN_ATTEMPT="2", BASE="a" * 40, HEAD_SHA="b" * 40, GITHUB_SHA="c" * 40)

    def measure(self, prefix=.5, tail=.5, *, invalid=False):
        data = report(prefix, tail, invalid=invalid)
        plan = {k: data[k] for k in ("candidate_parents", "sources", "rules")}
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()), \
                patch.dict(os.environ, self.env), patch.object(compare, "prepare", return_value=plan), \
                patch.object(compare, "image_id"), patch.object(compare, "grade", return_value=data["scores"]), \
                patch("tools.attribution_review.summary", return_value=""):
            output = Path(tmp) / "output"
            args = SimpleNamespace(pr_measurement=True, check_only=False, repo=Path(tmp),
                                   base=self.env["BASE"], candidate=self.env["GITHUB_SHA"],
                                   require_head=self.env["HEAD_SHA"], limit=1000, score_output=output,
                                   out=Path(tmp) / "pr", runner_image="r", scorer_image="s")
            self.assertEqual(compare.run(args), 0)
            fields = dict(row.split("=", 1) for row in output.read_text(encoding="utf-8").splitlines())
            self.assertTrue(fields["score"].startswith("Full 1000"))
            saved = json.loads((args.out / "comparison.json").read_text())
            result = json.loads(fields["measurement"])
            self.assertIs(saved["promotion_passed"], result["outcome"] == "improved")
            self.assertIs(saved["review_required"], not saved["promotion_passed"])
            self.assertIn("/actions/runs/93/attempts/2", result["summary"])
        self.env["MEASUREMENT"] = fields["measurement"]
        return result

    @staticmethod
    def confirmation(result):
        return dict(user=dict(id=67, login="zhoubay", type="User"), id=72, body=pr_gate.command(result),
                    issue_url="https://api.github.com/repos/zhoubay/hack-af/issues/54",
                    created_at="2099-01-01T00:00:00Z", updated_at="2099-01-01T00:00:00Z")

    def test_tie_blocks_until_owner_confirms_the_same_measurement(self):
        result = self.measure()
        self.assertEqual(result["outcome"], "tie")
        comment = self.confirmation(result)
        with patch.object(pr_gate.workflow_pr, "_api") as api:
            passed, text = pr_gate.decide(self.env)
            self.assertFalse(passed)
            self.assertIn(comment["body"], text)
            self.assertIn("Re-run failed jobs", text)
            api.assert_not_called()
            api.side_effect = [[{"user": None}] * 100, [comment]]
            passed, text = pr_gate.decide(dict(self.env, GITHUB_RUN_ATTEMPT="3"))
            self.assertTrue(passed)
            self.assertIn("@zhoubay", text)
            self.assertIn("/pull/54#issuecomment-72", text)
            self.assertIn("93.2", text)
            self.assertIn(result["summary"], text)
            self.assertEqual(api.call_args.args[0], "repos/zhoubay/hack-af/issues/54/comments?"
                             f"since={result['measured']}&per_page=100&page=2")

    def test_first_12_gain_regression_invalid_and_tiny_deltas_cannot_be_overridden(self):
        with patch.object(pr_gate.workflow_pr, "_api") as api:
            for prefix, tail, invalid, outcome in ((.8, .4, False, "regressed"),
                                                   (.8, .8, True, "invalid"),
                                                   (.5, .5 - 1e-10, False, "regressed"),
                                                   (.5, .5 + 1e-10, False, "improved")):
                with self.subTest(outcome=outcome):
                    result = self.measure(prefix, tail, invalid=invalid)
                    self.assertEqual(result["outcome"], outcome)
                    passed, text = pr_gate.decide(dict(self.env, GITHUB_RUN_ATTEMPT="3"))
                    self.assertIs(passed, outcome == "improved")
                    self.assertIn(result["summary"], text)
                    self.assertNotIn("/confirm-tie", text)
            api.assert_not_called()

    def test_reject_contributors_edits_wrong_pr_and_reused_confirmations(self):
        result = self.measure()
        comment = self.confirmation(result)
        user = comment["user"]
        wrong = [
            dict(user=dict(user, id=5)), dict(user=dict(user, type="Bot")), dict(user=dict(user, login="other")),
            dict(issue_url=comment["issue_url"] + "1"), dict(updated_at="2099-02-01T00:00:00Z"),
            dict(created_at=result["measured"], updated_at=result["measured"]),
            dict(body="quoted " + comment["body"]), dict(body=comment["body"] + "\nOK"),
        ]
        for key in ("pr", "run", "attempt", "head", "base", "merge", "report_sha256"):
            wrong.append(dict(body=pr_gate.command({**result, key: "1"})))
        for changes in wrong:
            with self.subTest(changes=changes), patch.object(
                    pr_gate.workflow_pr, "_api", return_value=[{**comment, **changes}]):
                passed, _ = pr_gate.decide(dict(self.env, GITHUB_RUN_ATTEMPT="4"))
                self.assertFalse(passed)

    def test_stale_or_missing_outputs_fail_before_reading_comments(self):
        self.measure()
        for key, value in (("PR_NUMBER", "55"), ("BASE", "d"*40), ("HEAD_SHA", "f"*40),
                           ("GITHUB_SHA", "e"*40), ("GITHUB_RUN_ATTEMPT", "1"),
                           ("GITHUB_REPOSITORY", "fork/hack-af"), ("GITHUB_RUN_ID", "94"),
                           ("GITHUB_EVENT_NAME", "workflow_dispatch"), ("MEASUREMENT", "")):
            with self.subTest(key=key), patch.object(pr_gate.workflow_pr, "_api") as api:
                with self.assertRaises(ValueError):
                    pr_gate.decide({**self.env, key: value})
                api.assert_not_called()

    def test_gate_cli_reports_missing_result_and_blocks(self):
        cmd = [sys.executable, "-IB", str(compare.ROOT / "tools/pr_gate.py")]
        proc = subprocess.run(cmd, env=dict(os.environ, MEASUREMENT=""), text=True, capture_output=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Merge blocked", proc.stdout)
        self.assertIn("missing", proc.stdout)
