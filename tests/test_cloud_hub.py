"""Synthetic proposal, SDK and archive. No credentials or network access."""
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Row
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from tools import cloud_hub as hub


ORG = "00000000-0000-4000-8000-000000000001"
JOB = "00000000-0000-4000-8000-000000000002"
TRIAL = "00000000-0000-4000-8000-000000000003"
BASE, HEAD = "a" * 40, "b" * 40
DIGEST, SOURCE = "c" * 64, "d" * 64
PACKAGE = "zhoubay/temporary-quick"
PATH = "/tmp/hosted-123/task"
STAMP = "2026-12-29T00:00:00Z"


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, HARBOR_API_KEY="test-only-key"))
        self.job = Row(id=JOB, name="hack-af-quick-123", organization_id=ORG, is_hosted=True,
                       config=dict(tasks=[dict(name=PACKAGE, ref="sha256:" + DIGEST)], agents=[dict(name="oracle")]),
                       state="finished", n_errors=0, finished_at=STAMP, rollouts=Row(n_total=1, n_finished=1))
        client = self.client = MagicMock()
        client.__aenter__.return_value = client
        client.organizations.get_by_name = AsyncMock(return_value=Row(name="zhoubay", id=ORG))
        client.jobs.get = AsyncMock(return_value=Row(job=self.job))
        self.rows = client.jobs.list.return_value.__aiter__
        self.rows.return_value = [self.job]
        self.sdk = self.enterContext(patch.object(hub, "_sdk", return_value=(Row(_api=client), None, None)))

    def lookup(self, **kwargs):
        return hub.reconcile(**{"organization": "zhoubay", "request_id": "123", **kwargs})

    def tearDown(self):
        self.client.jobs.submit.assert_not_called()
        self.client.jobs.cancel.assert_not_called()

    def test_reconcile_by_receipt_reserves_capacity_until_confirmed_terminal(self):
        for state in ("running", "queued", "paused", "cancelling"):
            with patch.object(self.job, "state", state):
                self.assertEqual(self.lookup(job_id=JOB), "running")
        with patch.object(self.job, "state", "cancelled"):
            self.assertEqual(self.lookup(job_id=JOB), "cancelled")
        with patch.object(self.job, "n_errors", 1):
            self.assertEqual(self.lookup(job_id=JOB), "failed")
        self.assertEqual(self.lookup(job_id=JOB), "finished")
        self.client.jobs.list.assert_not_called()

    def test_lost_receipt_needs_unique_exact_match_and_detail(self):
        other = Row(name="hack-af-quick-1234")
        for rows in ([], [other], [self.job, self.job]):
            self.rows.return_value = rows
            self.assertEqual(self.lookup(), "unknown")
        self.client.jobs.get.assert_not_awaited()
        self.rows.return_value = [other, self.job]
        self.assertEqual(self.lookup(), "finished")
        self.client.jobs.list.assert_called_with(organization_id=ORG, name=self.job.name)
        self.client.jobs.get.assert_awaited_once_with(job_id=JOB)
        self.client.jobs.get.side_effect = TimeoutError("sensitive")
        self.assertEqual(self.lookup(), "unknown")

    def test_full_recovery_never_releases_a_quick_grant_or_vice_versa(self):
        self.assertEqual(self.lookup(tier="full", job_id=JOB), "unknown")
        self.assertEqual(self.lookup(tier="full"), "unknown")
        self.client.jobs.list.assert_called_with(organization_id=ORG, name="hack-af-full-123")
        self.job.name = "hack-af-full-123"
        self.assertEqual(self.lookup(job_id=JOB), "unknown")
        self.assertEqual(self.lookup(tier="full", job_id=JOB), "finished")
        self.assertEqual(self.lookup(tier="full"), "finished")

    def test_unverified_job_does_not_free_capacity(self):
        for attr, value in (("id", TRIAL), ("name", "hack-af-quick-12"), ("organization_id", TRIAL),
                            ("is_hosted", False), ("state", "unexpected"), ("finished_at", None)):
            with self.subTest(attr=attr), patch.object(self.job, attr, value):
                self.assertEqual(self.lookup(job_id=JOB), "unknown")
        for row, change in ((self.job.config["tasks"][0], dict(name="other/package")),
                            (self.job.config["agents"][0], dict(name="other")),
                            (self.job.config, dict(job_name="hack-af-quick-124"))):
            with patch.dict(row, change):
                self.assertEqual(self.lookup(job_id=JOB), "unknown")

    def test_bad_input_fails_closed_before_sdk(self):
        for change in (dict(job_id="bad"), dict(request_id="0"), dict(organization="other"), dict(tier="other")):
            self.assertEqual(self.lookup(**change), "unknown")
        with patch.dict(os.environ, HARBOR_API_KEY=" "):
            self.assertEqual(self.lookup(), "unknown")
        self.sdk.assert_not_called()
        self.assertTrue(hub.QuickHubError("unknown").submission_possible)

    def test_deadlines_and_submission_uncertainty_are_tier_aware(self):
        args = dict(organization="zhoubay", request_id="123", base=BASE, candidate=HEAD, submission_sha256=DIGEST)
        with self.assertRaises(hub.QuickHubError) as exc:
            hub.run(Path("."), tier="other", **args)
        self.assertFalse(exc.exception.submission_possible)

        async def timeout_after_submit(*params):
            progress = params[-2]
            progress.update(stage="receipt", submission_possible=True, job_id=JOB)
            raise TimeoutError

        for tier, seconds in (("quick", 1500), ("full", 1800)):
            with self.subTest(tier=tier), patch.object(hub, "_run", side_effect=timeout_after_submit), \
                    patch.object(hub.asyncio, "timeout", wraps=hub.asyncio.timeout) as limit:
                with self.assertRaisesRegex(hub.QuickHubError, tier + " check timed out") as exc:
                    hub.run(Path("."), tier=tier, **args)
                limit.assert_called_once_with(seconds)
                self.assertTrue(exc.exception.submission_possible)
                self.assertEqual(exc.exception.job_id, JOB)
        self.sdk.assert_not_called()


def comparison(limit, digest):
    dataset, cases = hub.evidence.panel(limit)
    report = dict(base_commit=BASE, official=False, split="development", seed=42, dataset=dataset,
                  total_cases=limit, delta=.25, reward=.25)
    for side, score, sha in (("base", .25, SOURCE), ("candidate", .5, digest)):
        rows = [dict(id=name, status="ok", score=score) for name, _ in cases]
        report[side] = dict(submission_sha256=sha, valid_rate=1, mean_tm_fixed=score, cases=rows)
    return report


class FullMetricsTests(unittest.TestCase):
    def test_cumulative_results_include_failures_and_sign_changes(self):
        report = comparison(1000, DIGEST)
        side = report["candidate"]
        for row in side["cases"][12:100]:
            row["score"] = 0
        side["cases"][12]["status"] = "timeout"
        side["cases"][-1]["score"] = .25
        mean = (912 * .5 - .25) / 1000
        side.update(mean_tm_fixed=mean, valid_rate=.999)
        report.update(delta=mean - .25, reward=0)
        scores = hub._metrics(report, BASE, SOURCE, DIGEST, 0, "full")
        self.assertEqual(scores["panels"], [
            dict(limit=12, base_mean=.25, candidate_mean=.5, delta=.25,
                 base_valid=12, candidate_valid=12, win=12, tie=0, loss=0),
            dict(limit=100, base_mean=.25, candidate_mean=.06, delta=.06 - .25,
                 base_valid=100, candidate_valid=99, win=12, tie=0, loss=88),
            dict(limit=1000, base_mean=.25, candidate_mean=mean, delta=mean - .25,
                 base_valid=1000, candidate_valid=999, win=911, tie=1, loss=88),
        ])

    def test_reject_truncation_wrong_identity_and_unverified_tail(self):
        report = comparison(1000, DIGEST)
        side = report["base"]
        rows = side["cases"]
        for where, change in [(report, dict(seed=41)), (report, dict(total_cases=12)),
                              (report, dict(official=True)), (side, dict(cases=rows[:100])),
                              (side, dict(valid_rate=.999)), (rows[-1], dict(id=rows[0]["id"])),
                              (rows[-1], dict(score=1)), (rows[-1], dict(status="timeout"))]:
            with self.subTest(field=list(change)), patch.dict(where, change), self.assertRaises(ValueError):
                hub._metrics(report, BASE, SOURCE, DIGEST, .25, "full")
        with self.assertRaises(ValueError):
            hub._metrics(comparison(12, DIGEST), BASE, SOURCE, DIGEST, .25, "full")


@unittest.skipUnless(os.name == "posix", "Linux proposal capture")
class CloudHubTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, HARBOR_API_KEY="test-only-key"))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.task = self.root / "task"
        self.files = {"base_commit.txt": BASE, "proposal.md": "Proposal", "experiments.json": '{"a":1}',
                      "ablation.json": '{"x":2}', "submission/predict.py": "raise Exception('do not import')",
                      "submission/RULES.md": "Example"}
        for name, data in self.files.items():
            file = self.task / "solution/proposal" / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(data)
        self.digest = hub.submission_digest({k: v.encode() for k, v in self.files.items()})
        self.args = dict(organization="zhoubay", request_id="123", base=BASE, candidate=HEAD,
                         submission_sha256=self.digest)
        (self.task / "environment").mkdir()
        (self.task / "environment/base.json").write_text(json.dumps(
            dict(tier="quick", base_commit=BASE, limit=12, seed=42, submission_sha256=SOURCE)))
        (self.task / "task.toml").write_bytes(hub.cloud_task._config(BASE, HEAD, self.digest))
        (self.task / "solution/solve.sh").write_bytes(hub.cloud_task._ORACLE)
        self.packed = [p for p in self.task.rglob("*") if p.is_file()]
        self.owner = Row(name="zhoubay", id=ORG)
        metadata = dict(base_commit=BASE, candidate_commit=HEAD, candidate_submission_sha256=self.digest)
        self.version = Row(organization_name="zhoubay", package_id="temp", task_name="temporary-quick",
                           visibility="private", archive_path="private/archive",
                           type="task", content_hash=DIGEST, metadata=metadata, yanked_at=None)
        self.config = dict(tasks=[dict(name=PACKAGE, ref="sha256:" + DIGEST)], agents=[dict(name="oracle")])
        self.job = Row(id=JOB, organization_id=ORG, is_hosted=True, state="finished", config=self.config,
                       n_errors=0, n_retries=0, finished_at=STAMP, rollouts=Row(n_total=1, n_finished=1))
        self.lock = dict(task=dict(name="task", path=PATH, digest="sha256:" + DIGEST, type="local",
                                   version="0.1.0-g" + HEAD))
        self.result = dict(id=TRIAL, task_name="zhoubay/hack-af-quick", config=dict(job_id=JOB, task=dict(path=PATH)),
                           task_id=dict(path=PATH), finished_at=STAMP, exception_info=None, reward_valid=True,
                           verifier_environment_mode="separate", verifier_result=dict(rewards=dict(reward=.25)))
        self.trial = Row(id=TRIAL, job_id=JOB, state="finished", finished_at=STAMP, retry_ids=[],
                         task=Row(name=PACKAGE, digest=DIGEST), agent=Row(name="oracle"), model=Row(name=None),
                         storage_error=None, error_type=None, artifacts={"archive": "redacted"},
                         lock=deepcopy(self.lock), result=deepcopy(self.result), rewards={"reward": .25})
        self.report = comparison(12, self.digest)
        client = self.client = MagicMock()
        client.__aenter__.return_value = client
        client.organizations.get_by_name = AsyncMock(return_value=self.owner)
        client.packages.get_version = AsyncMock(return_value=self.version)
        client.jobs.get = AsyncMock(return_value=Row(job=self.job))
        client.jobs.submit = AsyncMock(return_value=Row(job_id=JOB, n_trials=1, owner_organization=self.owner,
                                                      selected_secrets=[]))
        client.trials.list.return_value.__aiter__.return_value = [self.trial]
        client.trials.get = AsyncMock(return_value=Row(trial=self.trial))
        self.publish = AsyncMock(return_value=Row(name=PACKAGE, content_hash=DIGEST, tags=[],
                                                 archive_path="private/archive"))
        sdk = Row(_api=client, publish_task=self.publish), lambda _: (DIGEST, self.packed), dict
        self.sdk = self.enterContext(patch.object(hub, "_sdk", return_value=sdk))
        self.download = self.enterContext(patch.object(hub.trial_archive, "download_archive",
                                                      AsyncMock(side_effect=self.archive)))

    def archive(self, client, trial_id, dest):
        with tarfile.open(dest, "w:gz") as tar:
            items = {"result.json": json.dumps(self.result), "lock.json": json.dumps(self.lock),
                     "verifier/improvement.json": json.dumps(self.report),
                     **{"artifacts/app/proposal/" + k: v for k, v in self.files.items()}}
            for name, value in items.items():
                entry = tarfile.TarInfo(name)
                data = value.encode()
                entry.size = len(data)
                tar.addfile(entry, io.BytesIO(data))

    def check(self, **kwargs):
        return hub.run(self.task, **{**self.args, **kwargs})

    def reject(self, **kwargs):
        with self.assertRaises(ValueError):
            self.check(**kwargs)

    def test_private_pinned_one_shot_and_stable_request(self):
        for _ in range(2):
            self.assertEqual(self.check(), dict(base_mean=.25, candidate_mean=.5, delta=.25, base_valid=12,
                             candidate_valid=12, win=12, tie=0, loss=0, job_id=JOB, trial_id=TRIAL,
                             task_digest=DIGEST, scores=[[.25, .5]] * 12))
        first, second = self.publish.await_args_list
        self.assertEqual(first, second)
        self.assertEqual(first.kwargs["visibility"], "private")
        self.assertEqual(first.kwargs["organization"], "zhoubay")
        self.assertTrue(first.kwargs["temporary_key"])
        a, b = self.client.jobs.submit.await_args_list
        self.assertEqual(a, b)
        self.assertEqual(a.kwargs["organization_id"], ORG)
        self.assertTrue(a.kwargs["idempotency_key"])
        self.assertFalse(a.kwargs["relay_inference"])
        self.assertNotIn("test-only-key", repr(a))
        self.assertNotIn("job_secrets", a.kwargs)
        self.assertEqual(a.kwargs["config"], {**self.config, "agents": [dict(name="oracle", secrets=[])],
                         "job_name": "hack-af-quick-123", "n_attempts": 1, "n_concurrent_trials": 1,
                         "credential_mode": "gateway", "retry": {"max_retries": 0}})
        self.check(request_id="124")
        self.assertNotEqual(self.client.jobs.submit.await_args.kwargs["idempotency_key"], a.kwargs["idempotency_key"])

    def test_invalid_request_or_missing_key_fails_before_sdk(self):
        for change in (dict(tier="full"), dict(tier="extended"), dict(request_id="0"),
                       dict(request_id="12\n"), dict(organization="other"),
                       dict(base=HEAD), dict(candidate="dev"), dict(submission_sha256="e" * 64)):
            self.reject(**change)
        with patch.dict(os.environ, HARBOR_API_KEY=" "):
            self.reject()
        (self.task / "solution/solve.sh").write_bytes(b"modified")
        self.reject()
        self.sdk.assert_not_called()

    def test_full_uses_one_pinned_trial_and_archive(self):
        (self.task / "task.toml").write_bytes(hub.cloud_task._config(BASE, HEAD, self.digest, "full"))
        self.reject(tier="full")  # Quick manifest cannot authorize a full trial.
        (self.task / "environment/base.json").write_text(json.dumps(
            dict(tier="full", base_commit=BASE, limit=1000, seed=42, submission_sha256=SOURCE)))
        self.reject(tier="quick")
        self.sdk.assert_not_called()
        self.result["task_name"] = "zhoubay/hack-af-full"
        self.trial.result = deepcopy(self.result)
        self.report = comparison(1000, self.digest)
        scores = self.check(tier="full")
        self.assertEqual(scores["panels"], [
            dict(limit=n, base_mean=.25, candidate_mean=.5, delta=.25,
                 base_valid=n, candidate_valid=n, win=n, tie=0, loss=0)
            for n in (12, 100, 1000)])
        self.publish.assert_awaited_once()
        self.client.jobs.submit.assert_awaited_once()
        self.download.assert_awaited_once()
        config = self.client.jobs.submit.await_args.kwargs["config"]
        self.assertEqual(config["job_name"], "hack-af-full-123")
        self.assertEqual(config["n_attempts"], 1)
        self.assertEqual(config["retry"], {"max_retries": 0})

    def test_wrong_package_prevents_spend(self):
        for attr, value in (("archive_path", "other"), ("visibility", "public"), ("content_hash", "f" * 64)):
            with patch.object(self.version, attr, value), self.assertRaisesRegex(hub.QuickHubError, "publish") as exc:
                self.check()
            self.assertFalse(exc.exception.submission_possible)
            self.assertIsNone(exc.exception.job_id)
        with patch.dict(self.version.metadata, candidate_commit=BASE):
            self.reject()
        self.packed.pop()
        self.reject()
        self.client.jobs.submit.assert_not_awaited()

    def test_wrong_origin_or_extra_trial_prevents_download(self):
        for item, attr, value in [(self.job, "is_hosted", False), (self.job, "organization_id", TRIAL),
                                  (self.job, "n_retries", 1), (self.trial, "storage_error", {}),
                                  (self.trial.task, "digest", SOURCE), (self.trial.agent, "name", "codex"),
                                  (self.trial, "retry_ids", [TRIAL, JOB]),
                                  (self.trial.model, "name", "some-model")]:
            with patch.object(item, attr, value):
                self.reject()
        with patch.dict(self.config["tasks"][0], ref="latest"):
            self.reject()
        self.client.trials.list.return_value.__aiter__.return_value = [self.trial, self.trial]
        self.reject()
        self.download.assert_not_awaited()

    def test_hosted_self_attempt_without_embedded_result(self):
        self.trial.retry_ids = [TRIAL]
        self.trial.result = None
        self.assertEqual(self.check()["trial_id"], TRIAL)
        self.client.trials.get.assert_awaited_once_with(trial_id=TRIAL)

    def test_package_identity_and_invalid_case_count(self):
        self.trial.result = None
        self.trial.lock = None
        self.lock["task"] = dict(type="package", name=PACKAGE, digest=DIGEST)
        self.result["config"]["task"] = dict(name=PACKAGE, ref="sha256:" + DIGEST)
        self.result["task_id"] = dict(org="zhoubay", name="temporary-quick", ref="sha256:" + DIGEST)
        side = self.report["candidate"]
        side["cases"][0].update(status="timeout", score=0)
        side.update(valid_rate=11 / 12, mean_tm_fixed=5.5 / 12)
        self.report.update(reward=0, delta=5.5 / 12 - .25)
        self.result["verifier_result"]["rewards"]["reward"] = self.trial.rewards["reward"] = 0
        scores = self.check()
        self.assertNotIn("scores", scores)
        self.assertEqual((scores["candidate_valid"], scores["win"], scores["loss"]), (11, 11, 1))

    def test_archive_and_summary_must_match(self):
        side = self.report["candidate"]
        for row, changes in [(self.lock["task"], dict(path="/elsewhere/task")), (self.result, dict(id=JOB)),
                             (self.result, dict(verifier_environment_mode="shared")),
                             (self.files, {"submission/predict.py": "different"}),
                             (side, dict(submission_sha256=SOURCE)), (side, dict(valid_rate=True)),
                             (self.report, dict(delta=float("nan"))), (side, dict(mean_tm_fixed=.6)),
                             (side["cases"][0], dict(id="other")), (side["cases"][0], dict(score=False)),
                             (self.trial.rewards, dict(reward=0.0))]:
            with self.subTest(field=list(changes)), patch.dict(row, changes):
                self.reject()

    def test_polling_deadline_and_errors_are_sanitized(self):
        with patch.object(hub.asyncio, "sleep", side_effect=TimeoutError), patch.object(self.job, "state", "running"):
            with self.assertRaisesRegex(hub.QuickHubError, "receipt.*timed out.*" + JOB) as exc:
                self.check()
        self.assertTrue(exc.exception.submission_possible)
        self.assertEqual(exc.exception.job_id, JOB)
        self.client.jobs.submit.assert_awaited_once()
        self.download.assert_not_awaited()
        self.client.jobs.submit.side_effect = RuntimeError("test-only-key")
        with self.assertRaisesRegex(hub.QuickHubError, r"\[job\]") as exc:
            self.check()
        self.assertTrue(exc.exception.submission_possible)
        self.assertIsNone(exc.exception.job_id)
        self.assertNotIn("test-only-key", str(exc.exception))
        self.client.jobs.submit.side_effect = None
        self.download.side_effect = ValueError("sensitive download URL")
        with self.assertRaisesRegex(hub.QuickHubError, r"\[archive\]") as exc:
            self.check()
        self.assertNotIn("sensitive", str(exc.exception))
        self.download.side_effect = self.archive
        self.report["delta"] = 0
        with self.assertRaisesRegex(hub.QuickHubError, r"\[validation\]"):
            self.check()
