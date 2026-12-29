"""Cross-run simulation with real queue, quota, scheduler, worker and CLI code."""
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from tools import cloud_client, cloud_dispatch, cloud_hub, cloud_worker, cloud_workflow as flow
from tools.cloud_queue import PATH, THREAD, Queue

BASE = "a" * 40
BOT = dict(type="Bot", login="github-actions[bot]", id=41898282)
REPO = dict(full_name=flow.PROJECT, default_branch="dev", private=True, owner={"id": 8})
ISSUE = dict(number=32, state="open", locked=False, url="https://api.github.com/" + THREAD)
CLOCK = datetime(2026, 1, 1, 1, tzinfo=timezone.utc)


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.env = dict(GITHUB_REPOSITORY=flow.PROJECT, GITHUB_REF="refs/heads/dev",
                        GITHUB_RUN_ATTEMPT="1", GITHUB_REF_PROTECTED="true", GITHUB_SHA=BASE,
                        QUICK_ISSUE="32", QUICK_USERS="11,22,33", HACK_AF_PROJECT_CONCURRENCY="2",
                        HACK_AF_USER_CONCURRENCY="1")
        self.rows = []
        self.ended = set()
        self.tips = {"dev": BASE}
        self.enterContext(patch.object(flow.publish, "GitHub", return_value=self))
        self.enterContext(patch.object(flow, "datetime", wraps=datetime)).now.return_value = CLOCK
        self.stage = self.enterContext(patch.object(flow, "stage", side_effect=self.build))
        self.launch = self.enterContext(patch.object(cloud_hub, "run", return_value=dict(
            base_mean=.25, candidate_mean=.375, delta=.125, base_valid=12,
            candidate_valid=11, win=7, tie=3, loss=2)))
        self.lookup = self.enterContext(patch.object(cloud_hub, "reconcile", return_value="unknown"))

    def build(self, env, work, repo, branch, base, head, tier):
        pin = dict(base_commit=base, candidate_commit=head, submission_sha256="c" * 64,
                   tier=tier, limit={"quick": 12, "full": 1000}[tier], seed=42)
        (work / "pin.json").write_text(json.dumps(pin))
        return pin

    def api(self, path, data=None, *, missing=False):
        if data:
            self.assertEqual(path, PATH)
            stamp = "2026-01-01T00:00:00Z"
            row = dict(id=100 + len(self.rows), user=BOT, body=data["body"], issue_url=ISSUE["url"],
                       created_at=stamp, updated_at=stamp)
            self.rows.append(row)
            return row
        if path.startswith(PATH + "?"):
            page = int(parse_qs(path.split("?")[1])["page"][0])
            return self.rows[100 * (page - 1):100 * page]
        if path.startswith(flow.ISSUES + "/comments/"):
            return self.rows[int(path.split("/")[-1]) - 100]
        if path.startswith(f"repos/{flow.PROJECT}/actions/runs/"):
            run = int(path.split("/")[-1])
            return dict(id=run, repository=REPO, status="completed" if run in self.ended else "in_progress")
        if path.startswith(f"repos/{flow.PROJECT}/git/ref/heads/"):
            name = path.rsplit("/", 1)[1]
            if missing and name not in self.tips:
                return None
            return dict(ref="refs/heads/" + name, object=dict(type="commit", sha=self.tips[name]))
        self.assertEqual(path, THREAD)
        return ISSUE

    def phase(self, mode, run, event=None, matrix=None, **settings):
        root = self.root / f"{run}-{matrix['cid'] if matrix else 'dispatch'}"
        root.mkdir(exist_ok=True)
        output = root / "outputs"
        output.write_text("")
        name = "issue_comment" if event else "workflow_dispatch"
        event = event or dict(repository=REPO)
        actor = event.get("sender", BOT)
        payload = root / "event.json"
        payload.write_text(json.dumps(event))
        env = dict(self.env, GITHUB_RUN_ID=str(run), GITHUB_OUTPUT=str(output), GITHUB_EVENT_PATH=str(payload),
                   GITHUB_ACTOR=actor["login"], GITHUB_ACTOR_ID=str(actor["id"]), RUNNER_TEMP=str(root),
                   GITHUB_EVENT_NAME=name)
        if matrix:
            env.update(REQUEST_ID=matrix["cid"], WORK_MODE=matrix["mode"])
        env["HARBOR_API_KEY" if mode == "evaluate" else "GH_TOKEN"] = "fixture"
        with patch.dict(os.environ, {**env, **settings}, clear=True):
            (cloud_worker if matrix else cloud_dispatch).main(mode)
        return dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())

    def submit(self, uid, run, *, head=None, hold=False, tier="quick"):
        user = dict(type="User", id=uid, login=f"user{uid}")
        head = head or f"{run:040x}"
        self.tips[f"work{run}"] = head
        row = self.api(PATH, dict(body=f"/hack-af {tier} {flow.PROJECT} work{run} {BASE} {head}"))
        row["user"] = user
        event = deepcopy(dict(action="created", issue=ISSUE, repository=REPO, sender=user, comment=row))
        self.assertEqual(self.phase("enqueue", run, event), {"screen": "true"})
        if hold:
            return event
        return self.validate(run, event)

    def validate(self, run, event):
        screen = self.phase("screen", run, event)
        return json.loads(self.phase("schedule", run, event,
                                     SCREEN_READY=screen.get("ready", ""), SCREEN_REASON=screen.get("reason", ""))["jobs"])

    def wake(self, run):
        return json.loads(self.phase("schedule", run)["jobs"])

    def result(self, cid, tier="quick"):
        with redirect_stdout(StringIO()):
            return cloud_client._result(self, 32, cid, "2025-12-31T23:59:59Z", tier)

    def test_quick_and_full_share_the_queue_and_daily_limit_but_not_candidate_deduplication(self):
        self.env.update(QUICK_USERS="11,22;user=2;project=2", HACK_AF_PROJECT_CONCURRENCY="1")
        quick, = self.submit(11, 601)
        self.assertIn("hack-af harbor status --request 100 --wait`", self.rows[-1]["body"])
        head = self.tips["work601"]
        request = self.submit(11, 602, tier="full", head=head, hold=True)
        full_id = request["comment"]["id"]
        self.assertEqual(self.validate(602, request), [])
        self.assertEqual(self.result(full_id, "full"), "queued")
        for phase in ("prepare", "evaluate", "reply"):
            self.phase(phase, 601, matrix=quick)
        full, = self.wake(603)
        self.assertEqual(full["cid"], str(full_id))
        self.assertIn("<!-- hack-af-tier:full -->\n<!-- hack-af-dispatch:v1 603 -->", self.rows[-1]["body"])
        self.assertIn(f"hack-af harbor status --request {full_id} --wait --timeout 3000", self.rows[-1]["body"])
        self.launch.return_value = dict(panels=[
            dict(limit=n, base_mean=.25, candidate_mean=.25, delta=0, base_valid=n,
                 candidate_valid=n, win=0, tie=n, loss=0) for n in (12, 100, 1000)])
        for phase in ("prepare", "evaluate", "reply"):
            self.phase(phase, 603, matrix=full)
        self.assertEqual(self.launch.call_args.args[0].name, "hack-af-full")
        self.assertEqual(self.launch.call_args.kwargs["tier"], "full")
        self.assertEqual(self.result(full_id, "full"), "completed")
        self.assertIn("1000/1000", self.rows[-1]["body"])
        self.assertEqual(Queue(self).active.total(), 0)
        self.assertEqual(self.submit(11, 604, tier="full", head=head), [])
        self.assertIn("already has a reservation", self.rows[-1]["body"])
        self.assertEqual(self.submit(22, 605), [])
        self.assertIn("project daily limit", self.rows[-1]["body"])
        self.assertEqual(self.launch.call_count, 2)

    def test_interrupted_full_uses_its_own_recovery_and_releases_on_incomplete(self):
        job, = self.submit(11, 611, tier="full")
        self.phase("prepare", 611, matrix=job)
        self.ended.add(611)
        recovery, = self.wake(612)
        self.lookup.return_value = "finished"
        for phase in ("prepare", "evaluate", "reply"):
            self.phase(phase, 612, matrix=recovery)
        self.lookup.assert_called_once_with(organization=flow.ORG, request_id="100", tier="full", job_id=None)
        self.launch.assert_not_called()
        self.assertEqual(self.result(100, "full"), "incomplete")
        self.assertFalse(Queue(self).tickets)

    def test_duplicate_webhook_does_not_end_running_worker_or_charge_again(self):
        event = self.submit(11, 701, hold=True)
        job, = self.validate(701, event)
        self.assertEqual(self.result(100), "queued")
        self.assertEqual(self.phase("prepare", 701, event, job), {"ready": "true"})
        self.assertEqual(self.result(100), "running")
        self.assertFalse(self.phase("enqueue", 702, event))
        self.assertEqual(self.wake(703), [])
        self.assertEqual(Queue(self).active.total(), 1)
        self.phase("evaluate", 701, event, job)
        self.phase("reply", 701, event, job)
        self.assertEqual(self.result(100), "completed")
        self.assertEqual(Queue(self).active.total(), 0)
        self.assertFalse(self.phase("enqueue", 704, event))
        self.assertEqual(self.submit(11, 705, head=self.tips["work701"]), [])
        self.assertIn("already has a reservation", self.rows[-1]["body"])
        self.assertEqual(sum("hack-af-slot:" in r["body"] for r in self.rows), 1)
        self.launch.assert_called_once()

    def test_pause_reply_and_queued_request_cannot_replace_each_other(self):
        event = self.submit(11, 721, hold=True)
        env = dict(self.env, QUICK_PAUSED="true", GITHUB_EVENT_NAME="issue_comment",
                   GITHUB_ACTOR_ID="11", GITHUB_ACTOR="user11")
        flow.paused(event, env)
        self.assertEqual(self.result(100), "queued")
        other = deepcopy(event)
        other["comment"] = self.api(PATH, {"body": event["comment"]["body"]})
        other["comment"]["user"] = event["sender"]
        flow.paused(other, env)
        self.assertEqual(self.result(other["comment"]["id"]), "declined")
        self.assertFalse(self.phase("enqueue", 722, other))
        self.assertEqual(self.validate(721, event), [dict(cid="100", mode="launch")])
        self.launch.assert_not_called()

    def test_slow_head_of_line_and_atomic_batch_budget(self):
        self.env.update(QUICK_USERS="11,22,33;user=5;project=2", HACK_AF_USER_CONCURRENCY="3")
        first = self.submit(11, 801, hold=True)
        self.assertEqual(self.submit(11, 802), [])
        other, = self.submit(22, 803)
        self.assertNotEqual(other["cid"], "100")
        self.env["HACK_AF_PROJECT_CONCURRENCY"] = "5"
        self.assertEqual(self.validate(801, first), [dict(cid="100", mode="launch")])
        self.assertIn("project daily limit", self.rows[-1]["body"])
        self.assertEqual(Queue(self).active.total(), 2)
        self.assertEqual(sum("hack-af-slot:" in r["body"] for r in self.rows), 2)
        self.launch.assert_not_called()

    def test_recovery_never_releases_an_uncertain_launch_then_wakes_next_user(self):
        self.env["HACK_AF_PROJECT_CONCURRENCY"] = "1"
        event = self.submit(11, 901, hold=True)
        job, = self.validate(901, event)
        self.phase("prepare", 901, event, job)
        self.assertEqual(self.submit(11, 902), [])
        self.assertEqual(self.submit(22, 903), [])
        self.assertEqual(self.wake(904), [])
        self.ended.add(901)
        for run, state in ((905, "unknown"), (906, "running"), (907, "cancelled")):
            self.lookup.return_value = state
            recovery, = self.wake(run)
            self.assertEqual(recovery, dict(cid="100", mode="recover"))
            for phase in ("prepare", "evaluate", "reply"):
                self.phase(phase, run, matrix=recovery)
        self.assertEqual(self.result(100), "cancelled")
        next_job, = self.wake(908)
        self.assertEqual(Queue(self).tickets[int(next_job["cid"])].uid, 22)
        self.launch.assert_not_called()
        self.assertEqual(self.lookup.call_count, 3)

    def test_cancelled_screen_and_cancelled_grant_before_launch_leave_no_orphans(self):
        self.submit(11, 311, hold=True)
        self.assertEqual(self.submit(11, 312), [])
        self.ended.add(311)
        job, = self.wake(313)
        self.assertEqual(self.result(100), "cancelled")
        self.ended.add(313)
        self.assertEqual(self.wake(314), [])
        self.assertEqual(self.result(int(job["cid"])), "cancelled")
        self.assertFalse(Queue(self).tickets)
        self.lookup.assert_not_called()

    def test_refill_rechecks_pinned_branch_and_current_settings(self):
        self.env["HACK_AF_PROJECT_CONCURRENCY"] = "1"
        self.submit(11, 401)
        self.assertEqual(self.submit(22, 402), [])
        del self.tips["work402"]
        self.env["HACK_AF_PROJECT_CONCURRENCY"] = "2"
        self.assertEqual(self.wake(403), [])
        self.assertIn("candidate or dev moved", self.rows[-1]["body"])
        self.assertEqual(Queue(self).active.total(), 1)

    def test_no_configuration_fallback_no_launch_on_untrusted_wake(self):
        for changes in (dict(GITHUB_RUN_ATTEMPT="2"), dict(GITHUB_REF_PROTECTED="false"),
                        dict(GITHUB_REF="refs/heads/main"), dict(GITHUB_EVENT_NAME="push")):
            with self.assertRaises(ValueError):
                self.phase("schedule", 101, **changes)
        self.assertEqual(self.submit(11, 102), [dict(cid="100", mode="launch")])
        self.assertEqual(self.submit(11, 103), [])
        self.ended.add(102)
        del self.env["HACK_AF_USER_CONCURRENCY"]
        self.assertEqual(self.wake(104), [])
        self.assertEqual(Queue(self).active.total(), 0)
        self.env["HACK_AF_USER_CONCURRENCY"] = "7"
        self.assertEqual(len(self.wake(105)), 1)
