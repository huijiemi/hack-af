"""Run matrix phases on synthetic runners without fetching or submitting anything."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tools import cloud_hub, cloud_worker as worker, cloud_workflow as flow


CID, RUN = 500, 901
BASE, HEAD = "a" * 40, "b" * 40
JOB = "00000000-0000-4000-8000-000000000002"
PIN = dict(base_commit=BASE, candidate_commit=HEAD, tier="quick", limit=12, seed=42, submission_sha256="c" * 64)
SCORE = dict(base_mean=.25, candidate_mean=.375, delta=.125, base_valid=12, candidate_valid=11,
             win=7, tie=3, loss=2, job_id=JOB)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        event = self.root / "event.json"
        event.write_text(json.dumps(dict(repository=dict(full_name=flow.PROJECT, default_branch="dev"))))
        self.env = dict(GITHUB_REPOSITORY=flow.PROJECT, GITHUB_EVENT_NAME="schedule", GITHUB_RUN_ATTEMPT="1",
                        GITHUB_REF="refs/heads/dev", GITHUB_REF_PROTECTED="true", GITHUB_EVENT_PATH=str(event),
                        GITHUB_RUN_ID=str(RUN), REQUEST_ID=str(CID), WORK_MODE="launch", QUICK_ISSUE="32",
                        QUICK_USERS="", HACK_AF_PROJECT_CONCURRENCY="7", HACK_AF_USER_CONCURRENCY="2")
        self.runner("first")
        self.item = SimpleNamespace(run=RUN, running=False, tier="quick")
        self.queue = Mock(tickets={CID: self.item})
        self.queue.status.side_effect = self.record
        self.enterContext(patch.object(worker, "Queue", return_value=self.queue))
        self.github = self.enterContext(patch.object(flow.publish, "GitHub"))
        self.candidate = self.enterContext(patch.object(worker.dispatch, "candidate",
                                            return_value=({}, (flow.PROJECT, "topic", BASE, HEAD, "quick"))))
        self.stage = self.enterContext(patch.object(flow, "stage", side_effect=self.build))
        self.submit = self.enterContext(patch.object(cloud_hub, "run", return_value=SCORE))
        self.lookup = self.enterContext(patch.object(cloud_hub, "reconcile", return_value="unknown"))

    def runner(self, name):
        folder = self.root / name
        folder.mkdir()
        self.work = folder / "cloud-quick"
        self.output = folder / "output"
        self.env.update(RUNNER_TEMP=str(folder), GITHUB_OUTPUT=str(self.output))

    def record(self, cid, status, detail):
        self.assertEqual(cid, CID)
        for private in (JOB, "fixture-github", "fixture-harbor", "sensitive"):
            self.assertNotIn(private, detail)
        if status == "running":
            self.item.running = True
        else:
            del self.queue.tickets[cid]

    def build(self, env, work, *revisions):
        self.assertEqual(revisions, (flow.PROJECT, "topic", BASE, HEAD, "quick"))
        (work / "pin.json").write_text(json.dumps(PIN))
        return PIN

    def phase(self, mode, **overrides):
        key = {"HARBOR_API_KEY": "fixture-harbor"} if mode == "evaluate" else {"GH_TOKEN": "fixture-github"}
        with patch.dict(os.environ, {**self.env, **key, **overrides}, clear=True):
            worker.main(mode)

    def test_one_grant_one_launch_and_only_verified_summary(self):
        self.phase("prepare")
        self.assertEqual(self.output.read_text(), "ready=true\n")
        self.assertEqual(self.candidate.call_count, 2)
        self.assertTrue(self.item.running)
        self.submit.assert_not_called()
        self.phase("evaluate")
        with self.assertRaises(OSError):
            self.phase("evaluate")
        self.submit.assert_called_once_with(self.work / "hack-af-quick", tier="quick", organization=flow.ORG, request_id=str(CID),
                                            base=BASE, candidate=HEAD, submission_sha256=PIN["submission_sha256"])
        self.lookup.assert_not_called()
        self.phase("reply")
        self.phase("reply")
        self.assertEqual(self.queue.status.call_count, 2)
        self.queue.status.assert_called_with(CID, *flow.summary(SCORE, BASE, HEAD))

    def test_grant_cannot_change_tier_before_launch(self):
        self.phase("prepare")
        (self.work / "pin.json").write_text(json.dumps(dict(PIN, tier="full", limit=1000)))
        with self.assertRaisesRegex(flow.Declined, "Prepared inputs"):
            self.phase("evaluate")
        self.submit.assert_not_called()
        self.lookup.assert_not_called()
        self.phase("reply")
        self.assertEqual(self.queue.status.call_args.args[1], "failed")

    def test_valid_quick_reply_adds_only_public_evidence_and_survives_missing_patch(self):
        from tools import quick_experiments
        self.item.digest = "d" * 64
        result = dict(SCORE, candidate_valid=12, win=12, loss=0, tie=0, scores=[[.25, .375]] * 12)
        self.submit.return_value = result
        self.phase("prepare")
        self.phase("evaluate")
        with patch.object(quick_experiments.improve_review, "patch_bytes", return_value=b"sensitive"), \
                patch.object(quick_experiments, "capture", return_value="\n<!-- evidence -->"):
            self.phase("reply")
        self.assertIn("quick_evidence=true", self.output.read_text())
        body = self.queue.status.call_args.args[2]
        self.assertIn(quick_experiments.MARK + f"{RUN} {self.item.digest} ", body)
        self.queue.tickets[CID] = self.item
        self.output.write_text("")
        with patch.object(quick_experiments.improve_review, "patch_bytes", return_value=b"sensitive"), \
                patch.object(quick_experiments, "capture", side_effect=ValueError):
            self.phase("reply")
        self.assertIn(quick_experiments.MARK, self.queue.status.call_args.args[2])
        self.assertEqual(self.output.read_text(), "")
        self.queue.tickets[CID] = self.item
        with patch.object(quick_experiments.improve_review, "patch_bytes", side_effect=ValueError):
            self.phase("reply")
        self.queue.status.assert_called_with(CID, *flow.summary(result, BASE, HEAD))

    def test_stale_after_staging_declines_before_grant(self):
        self.candidate.side_effect = [self.candidate.return_value, flow.Declined("The candidate or dev moved.")]
        self.phase("prepare")
        self.phase("reply")
        self.stage.assert_called_once()
        self.queue.status.assert_called_once_with(CID, "declined", "The candidate or dev moved.")
        self.assertFalse(self.output.exists())
        self.assertFalse((self.work / "reserved").exists())

    def test_changed_pin_blocks_grant(self):
        self.stage.side_effect = None
        self.stage.return_value = dict(PIN, seed=0)
        self.phase("prepare")
        self.assertEqual(self.queue.status.call_args.args[1], "declined")
        self.assertFalse(self.output.exists())

    def test_uncertain_intent_write_cannot_authorize_submission(self):
        self.queue.status.side_effect = OSError("lost response")
        with self.assertRaises(OSError):
            self.phase("prepare")
        self.assertFalse((self.work / "reserved").exists())
        self.assertFalse(self.output.exists())
        # If the reply is lost and the ledger read is stale, never report an
        # early setup failure that could incorrectly free this reservation.
        self.phase("reply")
        self.queue.status.assert_called_once()

    def test_failed_setup_before_intent_releases_capacity(self):
        self.phase("reply")
        self.assertEqual(self.queue.status.call_args.args[1], "failed")
        self.submit.assert_not_called()

    def test_confirmed_non_submission_needs_no_reconciliation(self):
        self.phase("prepare")
        self.submit.side_effect = cloud_hub.QuickHubError("sensitive", submission_possible=False)
        self.phase("evaluate")
        self.phase("reply")
        self.lookup.assert_not_called()
        self.assertEqual(self.queue.status.call_args.args[1], "failed")

    def test_missing_harbor_key_cannot_strand_an_unsubmitted_grant(self):
        self.phase("prepare")
        with self.assertRaises(ValueError):
            self.phase("evaluate", HARBOR_API_KEY="")
        self.phase("reply")
        self.submit.assert_not_called()
        self.lookup.assert_not_called()
        self.assertEqual(self.queue.status.call_args.args[1], "failed")

    def test_crash_after_intent_with_no_receipt_keeps_capacity(self):
        self.phase("prepare")
        self.phase("reply")
        self.queue.status.assert_called_with(CID, "running", worker.UNRESOLVED)
        self.assertTrue(self.item.running)

    def test_timeout_and_recovery_hold_slot_until_harbor_confirms_cancellation(self):
        self.phase("prepare")
        self.submit.side_effect = cloud_hub.QuickHubError("sensitive", job_id=JOB)
        self.phase("evaluate")
        self.lookup.assert_called_once_with(organization=flow.ORG, request_id=str(CID), job_id=JOB, tier="quick")
        self.phase("reply")
        self.queue.status.assert_called_with(CID, "running", worker.UNRESOLVED)
        self.env.update(WORK_MODE="recover", QUICK_PAUSED="true", HACK_AF_PROJECT_CONCURRENCY="")
        for number, state in enumerate(("unknown", "running", "cancelled"), RUN + 1):
            self.assertIn(CID, self.queue.tickets)
            self.runner(str(number))
            self.env["GITHUB_RUN_ID"] = str(number)
            self.lookup.return_value = state
            self.phase("prepare")
            self.assertFalse((self.work / "reserved").exists())
            self.phase("evaluate")
            self.lookup.assert_called_with(organization=flow.ORG, request_id=str(CID), job_id=None, tier="quick")
            self.phase("reply")
        self.assertNotIn(CID, self.queue.tickets)
        self.assertEqual(self.queue.status.call_count, 3)
        self.assertEqual(self.queue.status.call_args.args[1], "cancelled")
        self.assertIn("released=true", self.output.read_text())
        self.submit.assert_called_once()
        self.stage.assert_called_once()

    def test_lost_submit_receipt_cannot_convert_finished_job_to_verified_score(self):
        self.phase("prepare")
        self.submit.side_effect = cloud_hub.QuickHubError("sensitive")
        self.lookup.return_value = "finished"
        self.phase("evaluate")
        self.phase("reply")
        self.lookup.assert_called_once_with(organization=flow.ORG, request_id=str(CID), job_id=None, tier="quick")
        self.queue.status.assert_called_with(CID, "failed", worker.UNVERIFIED)

    def test_wrong_run_or_duplicate_worker_cannot_get_launch_grant(self):
        self.phase("prepare", GITHUB_RUN_ID=str(RUN + 1))
        with self.assertRaises(ValueError):
            self.phase("reply", GITHUB_RUN_ID=str(RUN + 1))
        self.assertFalse(self.output.exists())
        self.runner("duplicate")
        self.item.running = True
        self.phase("prepare")
        self.assertFalse(self.output.exists())
        self.stage.assert_not_called()
        self.queue.status.assert_not_called()

    def test_mismatched_local_marker_can_neither_submit_nor_recover(self):
        self.work.mkdir()
        for mode, marker in (("launch", "reserved"), ("recover", "recover")):
            (self.work / marker).write_text(str(CID + 1))
            with self.assertRaises(ValueError):
                self.phase("evaluate", WORK_MODE=mode)
        self.submit.assert_not_called()
        self.lookup.assert_not_called()

    def test_invalid_matrix_and_mixed_credentials_fail_before_network(self):
        for mode in ("prepare", "reply"):
            for change in (dict(REQUEST_ID="01"), dict(WORK_MODE="invalid"), dict(HARBOR_API_KEY="unexpected")):
                with self.subTest(mode=mode, change=change), self.assertRaises(ValueError):
                    self.phase(mode, **change)
        for change in (dict(GH_TOKEN="unexpected"), dict(GITHUB_TOKEN="unexpected")):
            with self.assertRaises(ValueError):
                self.phase("evaluate", **change)
        self.github.assert_not_called()
        self.submit.assert_not_called()
        self.lookup.assert_not_called()
