"""Quick evidence round trip against local Git objects and a synthetic read-only App."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import test_cloud_task
from tools import cloud_queue, cloud_workflow, quick_experiments as quick


USER = dict(type="User", id=73, login="author")
BOT = dict(type="Bot", id=41898282, login="github-actions[bot]")
STAMP = "2026-12-29T11:51:38Z"
URL = "https://api.github.com/" + cloud_queue.THREAD
RUN = 1034
RESULT = dict(base_mean=.25, candidate_mean=.5, delta=.25, base_valid=12, candidate_valid=12,
              win=12, tie=0, loss=0, scores=[[.25, .5]] * 12, job_id="internal", trial_id="private")


def comment(cid, body, user=BOT):
    return dict(id=cid, user=dict(user), issue_url=URL, body=body, created_at=STAMP, updated_at=STAMP)


class QuickEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t = test_cloud_task.CloudTaskTests()
        t.setUp()
        cls.addClassCleanup(t.doCleanups)
        cls.repo = t.repo
        cls.base = t.commit(t.base, {"tools/quick_experiments.py": b"never load candidate tools"})
        cls.head = t.commit(cls.base, {"submission/predict.py": b"raise RuntimeError('never execute this')\n"})

    def setUp(self):
        self.archive = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(quick, "ARCHIVE", self.archive))
        self.run = dict(id=RUN, repository=dict(full_name=quick.PROJECT), head_branch="dev",
                        head_sha=self.base, run_attempt=1, event="workflow_dispatch",
                        path=".github/workflows/cloud-quick.yml", status="completed", conclusion="success",
                        created_at=STAMP, updated_at=STAMP)
        self.client = Mock()
        self.client.api.side_effect = self.read
        self.fixture()

    def fixture(self, options=""):
        request = comment(500, f"/hack-af quick author/hack-af exp {self.base} {self.head}{options}", USER)
        grant = comment(501, f"<!-- hack-af-slot:v1 500 73 {self.head} -->\n<!-- hack-af-dispatch:v1 {RUN} -->")
        _, detail = cloud_workflow.summary(RESULT, self.base, self.head)
        extra = quick.marker(self.repo, RUN, cloud_queue.fingerprint(request), self.base, self.head, RESULT)
        self.prefix = "<!-- hack-af-quick:500 -->\nHack-AF quick · completed\n\n"
        self.rows = [request, grant, comment(502, self.prefix + detail + extra)]

    def read(self, path, *, missing=False):
        if path.startswith(cloud_queue.PATH + "?"):
            return self.rows
        if path == f"repos/{quick.PROJECT}/git/ref/heads/dev":
            return dict(ref="refs/heads/dev", object=dict(type="commit", sha=self.base))
        self.assertEqual(path, f"repos/{quick.PROJECT}/actions/runs/{RUN}")
        return self.run

    def prepare(self, **kwargs):
        return quick.prepare(self.repo, self.client, "Q500", **kwargs)

    def test_import_no_permissions_and_byte_exact_idempotent_pins(self):
        ids = ["Q500", "Q500"]
        pins = quick.stage(self.repo, self.client, ids)
        self.assertEqual(list(self.archive.iterdir()), [])
        self.assertEqual(self.client.api.call_count, 3)
        for _ in range(2):
            self.assertEqual(quick.stage(self.repo, self.client, ids, write=True), pins)
        path = self.archive / "Q500.json"
        self.assertEqual(pins, {"Q500": sha256(path.read_bytes()).hexdigest()})
        with self.assertRaises(ValueError):
            quick.get("Q500")
        with patch.object(quick, "REVIEWED", pins):
            record, = quick.reviewed(check=True)
            self.assertFalse(record["public_credit"])
            self.assertIsNone(record["snapshot"])
            self.assertIsNone(record["hypothesis"])
            self.assertEqual(record["author_id"], 73)
            self.assertEqual((record["result"], record["run"]), (502, RUN))
            self.assertEqual(record["cases"][0]["candidate_score"], .5)
            self.assertEqual(len(record["cases"]), 12)
            self.assertNotIn("never execute", path.read_text())
            path.write_bytes(path.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "Unreviewed"):
                quick.get("Q500")

    def test_independent_permissions_and_latest_account_decision(self):
        self.fixture(" archive-code")
        code = self.prepare()
        self.assertFalse(code["public_credit"])
        self.assertEqual(code["hypothesis_source"], "commit_subject")
        self.assertIn("never execute", code["snapshot"])
        self.assertEqual(sha256(code["snapshot"].encode()).hexdigest(), code["patch_sha256"])
        self.rows.append(comment(503, "/hack-af consent Q500 public-credit", USER))
        self.rows.append(comment(504, "/hack-af consent Q500 archive-code", dict(USER, id=77)))
        credit = self.prepare(hypothesis="Reviewed correction")
        self.assertEqual((credit["consent"], credit["public_credit"], credit["snapshot"]), (503, True, None))
        self.assertEqual(credit["hypothesis_source"], "maintainer")
        self.assertTrue(quick.recheck_consent(self.client, credit))
        self.rows.append(comment(505, "/hack-af consent Q500 none", USER))
        with self.assertRaisesRegex(ValueError, "consent changed"):
            quick.recheck_consent(self.client, credit)
        self.assertFalse(self.prepare()["public_credit"])
        self.rows[-1]["updated_at"] = "2026-12-29T11:55:00Z"
        with self.assertRaisesRegex(ValueError, "unedited"):
            self.prepare()
        self.rows.append(comment(506, "/hack-af consent Q500 public-credit archive-code", USER))
        self.assertEqual(quick._consent("Q500", self.rows[0], self.rows), (506, True, True))

    def test_legacy_backfill_requires_valid_completion_and_keeps_missing_evidence_null(self):
        self.rows.pop(1)
        old = ("Development only · 12 paired cases · seed 42\n\n"
               "| Revision | Mean TM-score | Valid |\n| --- | ---: | ---: |\n"
               f"| dev `{self.base}` | 0.1869167 | 12/12 |\n| Candidate `{self.head}` | 0.2076750 | 12/12 |\n\n"
               "**Δ +0.0207583** · 6 wins · 3 ties · 3 losses\n\n"
               "Only the independent 1,000-case GitHub Actions check can qualify a predictor PR.")
        current = cloud_workflow.summary(RESULT, self.base, self.head)[1]
        self.rows[-1]["body"] = self.prefix + current
        with self.assertRaisesRegex(ValueError, "Missing Quick evidence"):
            self.prepare()
        with patch.object(quick, "_git", return_value=b""):
            for prefix, detail in ((self.prefix, old), (self.prefix, current),
                                   (self.prefix.replace("Hack-AF quick", "Run on Harbor"), old)):
                self.rows[-1]["body"] = prefix + detail
                row = self.prepare(line={self.base})
                self.assertIsNone(row["cases"])
                self.assertIsNone(row["dataset"])
                self.assertIsNone(row["run"])
                self.assertFalse(row["public_credit"])
            for detail in (old.replace("12/12", "11/12"), current.replace(self.head, self.base),
                           old.replace("6 wins", "2 wins"), old.replace("0.2076750", "0.9076750")):
                self.rows[-1]["body"] = self.prefix + detail
                with self.assertRaises(ValueError):
                    self.prepare(line={self.base})

    def test_wrong_identity_incomplete_stale_or_tampered_evidence_rejected(self):
        request, grant, receipt = self.rows
        changes = [(request, dict(issue_url=URL + "1")), (request, dict(body=request["body"] + " public-credit")),
                   (request, dict(user=dict(USER, id=74))), (receipt, dict(user=dict(BOT, id=42))),
                   (receipt, dict(updated_at="2026-12-29T12:30:00Z")),
                   (grant, dict(body=grant["body"].replace(str(RUN), "42")))]
        digest = quick._scores(RESULT["scores"])[0]["archive_sha256"]
        for name, value in (("completed", "running"), ("12/12", "11/12"), ("0.5]", "true]"), (digest, "f" * 64),
                            ("0.5000000", "0.4000000"), (self.head, self.base)):
            changes.append((receipt, dict(body=receipt["body"].replace(name, value))))
        for field, value in (("head_branch", "topic"), ("run_attempt", 2), ("path", "untrusted"),
                             ("conclusion", "failure"), ("head_sha", self.head)):
            changes.append((self.run, {field: value}))
        with patch.object(quick.cloud_task, "validate"):
            for row, change in changes:
                with self.subTest(change=change), patch.dict(row, change), self.assertRaises(ValueError):
                    self.prepare(line={self.base})
        with self.assertRaises(ValueError):
            self.prepare(line=set())

    def test_sanitized_numeric_marker_and_archive_schema(self):
        self.fixture(" public-credit archive-code")
        for secret in ("private", "internal", "never execute"):
            self.assertNotIn(secret, self.rows[-1]["body"])
        row = self.prepare()
        self.assertTrue(quick.recheck_consent(self.client, row))
        for change in (dict(snapshot="tampered"), dict(archive_code=False), dict(extra="unexpected"),
                       dict(fingerprints=["unknown"]), dict(public_credit=1), dict(cases=[])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                quick._validate(dict(row, **change), "Q500")
        for value in ("note", True, float("nan"), -1, 0):
            result = deepcopy(RESULT)
            result["scores"][0][1] = value
            with self.assertRaises(ValueError):
                quick.marker(self.repo, RUN, "a" * 64, self.base, self.head, result)
