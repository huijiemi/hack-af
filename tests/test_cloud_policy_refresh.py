"""Verify the scheduled workflow and exercise automatic refresh against an in-memory ledger."""
from datetime import datetime, timedelta
from pathlib import Path
import unittest
from unittest.mock import patch

from tools import cloud_policy as policy, cloud_policy_refresh as job, cloud_workflow

SHA = "a" * 40
BASE = datetime.fromisoformat("2026-01-01T00:17:00Z")
BOT = dict(type="Bot", login="github-actions[bot]", id=41898282)
URL = "https://api.github.com/" + job.THREAD
REPO = "repos/" + job.PROJECT


def stamp(now):
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


class AutomaticRefreshTests(unittest.TestCase):
    def setUp(self):
        self.env = dict(GITHUB_EVENT_NAME="schedule", GITHUB_RUN_ID="500", GITHUB_RUN_ATTEMPT="1",
                        GITHUB_REPOSITORY=job.PROJECT, GITHUB_REF="refs/heads/dev",
                        GITHUB_WORKFLOW_REF=job.PROJECT + "/" + job.WORKFLOW + "@refs/heads/dev",
                        GITHUB_REF_PROTECTED="true", GITHUB_SHA=SHA, QUICK_PAUSED="",
                        QUICK_USERS="default;user=5;project=30;intro=2")
        self.repo = dict(full_name=job.PROJECT, default_branch="dev", owner=dict(id=8))
        self.issue = dict(url=URL, number=32, state="open", locked=False)
        self.run = dict(id=500, path=job.WORKFLOW, head_sha=SHA, head_branch="dev", event="schedule",
                        run_attempt=1, created_at=stamp(BASE))
        self.now = BASE + timedelta(minutes=1)
        self.tip = SHA
        self.ledger = []

    def api(self, path, data=None, *, missing=False):
        if data is not None:
            self.assertEqual(path, job.THREAD + "/comments")
            self.assertEqual(set(data), {"body"})
            comment_id = self.ledger[-1]["id"] + 1 if self.ledger else 100
            row = dict(id=comment_id, user=BOT, body=data["body"], issue_url=URL,
                       created_at=stamp(self.now), updated_at=stamp(self.now))
            self.ledger.append(row)
            return row
        if path.startswith(job.THREAD + "/comments?"):
            self.assertIn("since=", path)
            return list(self.ledger)
        return {REPO: self.repo, job.THREAD: self.issue,
                REPO + "/actions/runs/" + self.env["GITHUB_RUN_ID"]: self.run,
                REPO + "/git/ref/heads/dev": dict(ref="refs/heads/dev", object=dict(type="commit", sha=self.tip))
                }[path]

    def refresh(self):
        return job.refresh(self, self.env, self.now)

    def advance(self, hours, event="schedule"):
        self.run.update(id=self.run["id"] + 1, created_at=stamp(BASE + timedelta(hours=hours)), event=event)
        self.env.update(GITHUB_RUN_ID=str(self.run["id"]), GITHUB_EVENT_NAME=event)
        self.now = BASE + timedelta(hours=hours, minutes=1)

    def read(self):
        return policy.read(self, job.THREAD, 8, self.now)

    def test_bootstrap_skip_renew_and_recover_after_scheduler_outage(self):
        with patch.object(cloud_workflow, "prepare", side_effect=AssertionError), \
                patch.object(cloud_workflow, "reserve", side_effect=AssertionError), \
                patch.object(cloud_workflow, "launch", side_effect=AssertionError):
            self.advance(0, "push")
            self.assertTrue(self.refresh())
            self.assertFalse(self.refresh())
            self.assertEqual(self.read()["age_seconds"], 60)
            self.advance(6)
            self.assertFalse(self.refresh())
            self.advance(12)
            self.assertTrue(self.refresh())
            self.assertEqual(len(self.ledger), 2)
            self.advance(30)  # Two missed checks, snapshot still valid.
            self.assertEqual(self.read()["project_limit"], 30)
            self.advance(36)
            with self.assertRaises(ValueError):
                self.read()
            self.assertTrue(self.refresh())
            self.assertEqual(self.read()["intro_limit"], 2)
        self.assertNotIn("hack-af-slot", str(self.ledger))

    def test_fast_configuration_changes_and_pause_never_disclose_ids(self):
        self.refresh()
        self.advance(1, "workflow_dispatch")
        self.env["QUICK_USERS"] = "12345678,98765432;user=3;project=99;intro=0"
        self.assertTrue(self.refresh())
        current = self.read()
        self.assertEqual((current["access"], current["user_limit"], current["project_limit"],
                          current["intro_limit"]), ("restricted", 3, 99, 0))
        self.advance(2)
        self.env["QUICK_USERS"] = self.env["QUICK_USERS"].replace("12345678", "87654321")
        self.assertFalse(self.refresh())
        self.advance(3)
        self.env["QUICK_PAUSED"] = "TRUE"
        self.assertTrue(self.refresh())
        self.assertEqual(self.read()["status"], "paused")
        self.assertNotIn("Access", self.ledger[-1]["body"])
        self.advance(4)
        self.assertFalse(self.refresh())
        self.advance(5)
        self.env.update(QUICK_PAUSED="false", QUICK_USERS="")
        self.assertTrue(self.refresh())
        self.assertIsNone(self.read()["project_limit"])
        for private in ("12345678", "87654321", "98765432", "QUICK_USERS"):
            self.assertNotIn(private, str(self.ledger))

    def test_invalid_settings_invalidate_open_policy_without_exposing_input(self):
        self.refresh()
        for i, invalid in enumerate((dict(QUICK_PAUSED="bad-value"), dict(QUICK_USERS="bad-value")), 1):
            self.advance(i)
            with patch.dict(self.env, invalid), self.assertRaises(ValueError):
                self.refresh()
            self.assertEqual(self.read()["status"], "paused")
        self.assertEqual(len(self.ledger), 2)
        self.assertNotIn("bad-value", str(self.ledger))

    def test_owner_pause_prevents_reopening_and_late_runs_do_not_regress(self):
        self.refresh()
        self.advance(2)
        self.env["QUICK_PAUSED"] = "true"
        self.refresh()
        # An older run starts its job after the newer pause was already published.
        self.advance(1.75)
        self.now = BASE + timedelta(hours=2, minutes=5)
        self.env["QUICK_PAUSED"] = ""
        self.assertFalse(self.refresh())
        self.advance(3)
        self.ledger.append(dict(self.ledger[-1], id=200, user=dict(type="User", id=8),
                                body=policy.PAUSE, created_at=stamp(self.now), updated_at=stamp(self.now)))
        self.assertFalse(self.refresh())
        self.advance(6)
        self.assertFalse(self.refresh())
        self.assertEqual(self.read()["status"], "paused")
        self.advance(30)
        self.assertTrue(self.refresh())
        self.assertEqual(self.read()["status"], "open")

    def test_pause_decline_forces_a_fresh_observation_before_reopening(self):
        self.refresh()
        self.advance(1)
        self.ledger.append(dict(self.ledger[0], id=102, body=policy.paused_reply(101),
                                created_at=stamp(self.now), updated_at=stamp(self.now)))
        self.assertFalse(self.refresh())
        self.assertEqual(self.read()["status"], "paused")
        self.advance(2)
        self.assertTrue(self.refresh())
        self.assertEqual(self.read()["status"], "open")

    def test_non_dev_or_unverified_context_never_writes(self):
        for target, changes in (
            (self.env, dict(GITHUB_REPOSITORY="fork/hack-af", GITHUB_REF="refs/heads/topic",
                            GITHUB_EVENT_NAME="pull_request", GITHUB_REF_PROTECTED="false", GITHUB_RUN_ATTEMPT="2",
                            GITHUB_WORKFLOW_REF="other", GITHUB_RUN_ID="5/6")),
            (self.run, dict(id=0, run_attempt=2, event="push", path="other.yml", head_branch="topic",
                            head_sha="b" * 40, created_at=stamp(BASE - timedelta(hours=2)))),
            (self.repo, dict(full_name="other/hack-af", default_branch="main")),
            (self.issue, dict(state="closed", locked=True, number=33, url=URL + "0", pull_request={})),
        ):
            for name, value in changes.items():
                with self.subTest(name=name), patch.dict(target, {name: value}), self.assertRaises(ValueError):
                    self.refresh()
        for key in ("QUICK_USERS", "QUICK_PAUSED"):
            with patch.dict(self.env), self.assertRaises(ValueError):
                del self.env[key]
                self.refresh()
        self.tip = "b" * 40
        with self.assertRaises(ValueError):
            self.refresh()
        self.assertEqual(self.ledger, [])


class PolicyWorkflowTests(unittest.TestCase):
    def test_refresh_workflow_limits_triggers_permissions_and_steps(self):
        source = (Path(__file__).resolve().parents[1] / job.WORKFLOW).read_text(encoding="utf-8")
        header, refresh_job = source.split("\njobs:\n  refresh:\n")
        self.assertIn("  push:\n    branches: [dev]\n", header)
        self.assertIn("  schedule:\n    - cron: '17 */6 * * *'\n", header)
        self.assertIn("  workflow_dispatch:\n", header)
        self.assertEqual(header.split("\npermissions:\n")[1].splitlines(),
                         ["  actions: read", "  contents: read", "  issues: write"])
        self.assertEqual(source.count("permissions:"), 1)
        self.assertNotRegex(source, r"pull_request|issue_comment|environment:|secrets\b|HARBOR")
        for check in ("github.repository == 'zhoubay/hack-af'", "github.ref == 'refs/heads/dev'",
                      "github.event.repository.default_branch == 'dev'", "github.ref_protected",
                      "github.run_attempt == '1'", "group: hack-af-sponsor-policy", "cancel-in-progress: false"):
            self.assertIn(check, refresh_job)

        before, checkout, refresh = refresh_job.split("\n      - name: ")
        self.assertEqual(source.count("uses:"), 1)
        self.assertRegex(checkout, r"uses: actions/checkout@[0-9a-f]{40}\s")
        for check in ("ref: ${{ github.sha }}", "sparse-checkout: tools", "persist-credentials: false"):
            self.assertIn(check, checkout)
        self.assertNotIn("env:", header + before + checkout)
        for binding in ("QUICK_USERS: ${{ vars.HACK_AF_QUICK_USERS }}",
                        "QUICK_PAUSED: ${{ vars.HACK_AF_QUICK_PAUSED }}", "GH_TOKEN: ${{ github.token }}"):
            self.assertIn(binding, refresh)
        self.assertEqual(source.count("github.token"), 1)
        self.assertEqual([line.strip() for line in source.splitlines() if line.strip().startswith("run:")],
                         ["run: python3 -IB tools/cloud_policy_refresh.py"])
