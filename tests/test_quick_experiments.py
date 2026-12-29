"""Quick evidence round trip against local Git objects and a synthetic read-only App."""
from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import test_cloud_task
from tools import cloud_queue, cloud_workflow, quick_batch, quick_experiments as quick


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
        cls.legacy = t.base
        cls.old_head = t.commit(t.base, {"submission/predict.py": b"raise RuntimeError('old trial')\n"})
        cls.base = t.commit(t.base, {"tools/quick_experiments.py": b"never load candidate tools"})
        cls.head = t.commit(cls.base, {"submission/predict.py": b"raise RuntimeError('never execute this')\n"})

    def setUp(self):
        self.archive = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(quick, "ARCHIVE", self.archive))
        self.enterContext(patch.object(quick, "REVIEWED", {}))
        self.source = self.archive / "pins.py"
        self.enterContext(patch.object(quick, "__file__", str(self.source)))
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
            for key in ("author_id", "contributor", "repo"):
                self.assertIsNone(record[key])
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

    def capture(self, rows=None):
        item = SimpleNamespace(run=RUN, cid=500, uid=73, digest=cloud_queue.fingerprint(self.rows[0]))
        with TemporaryDirectory() as tmp:
            suffix = quick.capture(self.repo, Path(tmp), item, rows or self.rows, self.base, self.head)
            raw = Path(tmp, "quick-evidence.json").read_bytes()
        self.assertEqual(suffix, f"\n{quick.INDEX}{sha256(raw).hexdigest()} -->")
        self.rows[2]["body"] += suffix
        return json.loads(raw)

    def export(self, *, artifact=None):
        return dict(dev=self.base, runs=[self.run], ledger=self.rows,
                    artifacts={"Q500": artifact} if artifact is not None else {})

    def test_offline_discovery_and_clean_opt_in_after_fork_deletion(self):
        artifact = self.capture()
        self.assertIsNone(artifact["snapshot"])
        self.assertIsNone(artifact["hypothesis"])
        self.assertTrue(artifact["fingerprints"])
        self.assertNotIn("never execute", json.dumps(artifact))
        data = self.export(artifact=artifact)
        self.source.write_text("# Keep me\nREVIEWED = {}\nVALUE = 12\n")
        self.rows.append(comment(510, "<!-- hack-af-quick:509 -->\nHack-AF quick · completed\n\nfake"))
        self.rows.append(comment(511, "<!-- hack-af-quick:508 -->\nHack-AF quick · completed\n\nfake", USER))
        export = self.archive / "raw export.json"
        export.write_text(json.dumps(data), encoding="utf-8-sig")
        with redirect_stdout(StringIO()) as stream:
            quick_batch.main(["--input", str(export), "--repo", str(self.repo), "--discover"])
        listing = json.loads(stream.getvalue())
        entry, = listing["pending"]
        self.assertEqual(entry["id"], "Q500")
        self.assertEqual(entry["run"], RUN)
        self.assertEqual(listing["skipped"], {"Q509": "invalid_evidence"})
        with patch.object(quick, "_material", side_effect=AssertionError):
            first = quick_batch.batch(self.repo, data, write=True, pin=True)
            self.assertEqual(list(first["pins"]), ["Q500"])
            quick.REVIEWED.update(first["pins"])
            self.assertIsNone(quick.get("Q500")["contributor"])
            self.assertEqual(quick_batch.batch(self.repo, data)["pins"], {})
            self.rows.append(comment(512, "/hack-af consent Q500 public-credit", USER))
            upgrade, = quick_batch.batch(self.repo, data, discover=True)["pending"]
            self.assertEqual(upgrade["previous_pin"], first["pins"]["Q500"])
            second = quick_batch.batch(self.repo, self.export(), write=True, pin=True)
            self.assertNotEqual(first["pins"], second["pins"])
            quick.REVIEWED.update(second["pins"])
            self.assertEqual(quick.get("Q500")["contributor"], USER["login"])
            self.rows.append(comment(513, "/hack-af consent Q500 none", USER))
            blocked = quick_batch.batch(self.repo, data, write=True, pin=True)
            self.assertEqual(blocked["skipped"]["Q500"], "review_existing_record")
            self.assertIn(second["pins"]["Q500"], self.source.read_text())
            self.assertIn("VALUE = 12", self.source.read_text())

    def test_snapshot_requires_authorized_unchanged_artifact_and_successful_run(self):
        self.fixture(" archive-code")
        artifact = self.capture()
        self.assertIn("never execute", artifact["snapshot"])
        data = self.export(artifact=artifact)
        no_run = quick_batch.batch(self.repo, dict(data, runs=[]))
        self.assertEqual(no_run["skipped"], {"Q500": "missing_run"})
        for tampered in (dict(artifact, snapshot="different"), dict(artifact, extra="unapproved")):
            denied = quick_batch.batch(self.repo, self.export(artifact=tampered), write=True)
            self.assertEqual(denied["skipped"], {"Q500": "invalid_artifact_or_run"})
        with patch.dict(self.run, conclusion="failure"):
            self.assertEqual(quick_batch.batch(self.repo, data, write=True)["pins"], {})
        self.assertEqual(list(self.archive.iterdir()), [])
        self.rows.append(comment(503, "/hack-af consent Q500 none", USER))
        with patch.object(quick, "_material", side_effect=AssertionError):
            quick_batch.batch(self.repo, data, write=True)
        raw = (self.archive / "Q500.json").read_text()
        self.assertNotIn("never execute", raw)
        self.assertIsNone(json.loads(raw)["snapshot"])

    def test_worker_will_not_preserve_revoked_mismatched_or_sensitive_material(self):
        self.fixture(" archive-code")
        with patch.object(quick.improve_review, "patch_bytes", return_value=b'secret = "unacceptable"'):
            with self.assertRaisesRegex(ValueError, "unsafe"):
                self.capture()
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.capture([dict(self.rows[0], user=dict(USER, id=88))])
        self.rows.append(comment(501, "/hack-af consent Q500 none", USER))
        self.assertIsNone(self.capture()["snapshot"])

    def test_batch_backfill_with_historical_objects_only_keeps_no_author_or_code(self):
        old = comment(490, f"/hack-af quick author/hack-af branch {self.legacy} {self.old_head}", USER)
        detail = cloud_workflow.summary(RESULT, self.legacy, self.old_head)[1]
        receipt = comment(491, self.prefix.replace("500", "490") + detail)
        auth = dict(dev=self.base, ledger=[old, receipt])
        result = quick_batch.batch(self.repo, auth, write=True)
        self.assertEqual(list(result["pins"]), ["Q490"])
        quick.REVIEWED.update(result["pins"])
        record = quick.get("Q490")
        self.assertTrue(record["fingerprints"])
        for key in ("contributor", "repo", "author_id", "cases", "run", "snapshot", "hypothesis"):
            self.assertIsNone(record[key])
        with self.assertRaises(ValueError):
            quick_batch.batch(self.repo, auth, pin=True)

    def test_pin_update_preserves_integers_and_rejects_conflicts(self):
        self.source.write_text("REVIEWED = {}\n")
        quick_batch.write_pins(self.source, {}, {2: "a" * 64})
        self.assertIn("2: ", self.source.read_text())
        with self.assertRaises(ValueError):
            quick_batch.write_pins(self.source, {2: "a" * 64}, {2: "b" * 64})
