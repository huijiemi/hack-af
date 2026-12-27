"""Offline checks for manual selection of a trusted, open PR."""
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from tools import workflow_pr
from tools.tiers import SIZES


class WorkflowTierTests(unittest.TestCase):
    def setUp(self):
        self.env = {
            "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/main",
            "GITHUB_REPOSITORY": "example/hack-af", "GITHUB_SHA": "a" * 40,
            "PR_NUMBER": "27", "TIER": "extended",
        }
        self.pr = {
            "number": 27, "state": "open",
            "base": {"repo": {"full_name": "example/hack-af"}, "ref": "main", "sha": "a" * 40},
            "head": {"repo": {"full_name": "fork/hack-af"}, "sha": "b" * 40},
            "merge_commit_sha": "c" * 40,
        }

    def test_manual_tiers_pin_the_same_pr(self):
        for tier in ("extended", "full"):
            with self.subTest(tier=tier), patch.object(
                subprocess, "check_output", return_value=json.dumps(self.pr)
            ) as api:
                target = workflow_pr.resolve(dict(self.env, TIER=tier))
                self.assertEqual(target, {"limit": SIZES[tier], "ref": "refs/pull/27/merge",
                                           "head": "b" * 40, "merge": "c" * 40})
                api.assert_called_once_with(["gh", "api", "repos/example/hack-af/pulls/27"],
                                            timeout=30, stdin=subprocess.DEVNULL)

    def test_untrusted_inputs_stop_before_api_lookup(self):
        for key, value in [
            ("GITHUB_REF", "refs/heads/topic"), ("GITHUB_REF", "refs/tags/main"),
            ("GITHUB_EVENT_NAME", "pull_request"), ("TIER", "quick"), ("TIER", "100"),
            ("PR_NUMBER", "0"), ("PR_NUMBER", "-3"), ("PR_NUMBER", "1/merge"),
            ("PR_NUMBER", "1\nother=2"), ("PR_NUMBER", "2;exit"), ("PR_NUMBER", "01"),
        ]:
            with self.subTest(key=key, value=value), patch.object(subprocess, "check_output") as api:
                with self.assertRaises(ValueError):
                    workflow_pr.resolve({**self.env, key: value})
                api.assert_not_called()

    def test_reject_closed_stale_mismatched_or_incomplete_pull_requests(self):
        for change in [
            {"number": 9}, {"state": "closed"}, {"merge_commit_sha": None},
            {"merge_commit_sha": "a" * 40 + "\noutput=bad"}, {"head": {"sha": "HEAD"}},
            {"base": dict(self.pr["base"], sha="d" * 40)},
            {"base": dict(self.pr["base"], ref="release")},
            {"base": dict(self.pr["base"], repo={"full_name": "other/repo"})},
        ]:
            with self.subTest(change=change), patch.object(
                subprocess, "check_output", return_value=json.dumps({**self.pr, **change})
            ):
                with self.assertRaises(ValueError):
                    workflow_pr.resolve(self.env)

    def test_quick_path_supports_the_pre_tier_base_and_checks_merge_parents(self):
        workflow = Path(__file__).resolve().parents[1] / ".github/workflows/compare.yml"
        source = workflow.read_text()
        self.assertIn("if: github.event_name == 'workflow_dispatch'\n        id: manual", source)
        self.assertIn("github.event_name == 'pull_request' && 'quick' || inputs.tier", source)
        self.assertIn(f"github.event_name == 'pull_request' && {SIZES['quick']} || steps.manual.outputs.limit", source)
        self.assertIn('--limit "$LIMIT"', source)
        self.assertEqual(source.count('--candidate "$MERGE_SHA" --require-head "$HEAD_SHA"'), 2)
        self.assertIn('test "$(git -C ../proposed rev-parse HEAD)" = "$MERGE_SHA"', source)
        self.assertNotIn("working-directory: proposed", source)
        self.assertNotIn("pull_request_target", source)
        self.assertNotIn(": write", source)
        self.assertEqual(source.count("persist-credentials: false"), 2)
        self.assertIn("env.TIER }}-${{ env.MERGE_SHA }}", source)
