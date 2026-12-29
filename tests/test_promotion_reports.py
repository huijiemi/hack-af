"""Exercise the Actions evidence boundary without a real token, PR or network."""
import hashlib
import io
import json
import unittest
from unittest.mock import patch
import zipfile

from tools import promotion_reports as reports


BASE, HEAD, TEST, MERGE = (letter * 40 for letter in "abcd")


def stamp(second):
    return f"2026-10-20T12:00:{second:02}Z"


def bundle(report, extra=None):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("comparison.json", json.dumps(report))
        archive.writestr("comparison.md", "summary")
        if extra:
            archive.writestr(*extra)
    return data.getvalue()


class PromotionReportTests(unittest.TestCase):
    def setUp(self):
        self.pr = dict(number=42, merged=True, merged_at=stamp(20), head=dict(sha=HEAD),
                       base=dict(ref="dev", repo=dict(id=reports.REPO_ID)), merge_commit_sha=MERGE)
        self.run = dict(id=500, run_attempt=2, head_sha=HEAD, repository=dict(id=reports.REPO_ID),
                        event="pull_request", path=".github/workflows/compare.yml", conclusion=None)
        self.report = dict(sources=dict(candidate=dict(commit=TEST), base=dict(commit=BASE)),
                           candidate_parents=[BASE, HEAD], tier="full", promotion_passed=True,
                           review_required=False)
        self.archives = {}
        self.items = []
        self.routes = {
            "/pulls/42": self.pr,
            f"/actions/workflows/compare.yml/runs?event=pull_request&head_sha={HEAD}&per_page=100":
                dict(total_count=1, workflow_runs=[self.run]),
            "/actions/runs/500/artifacts?per_page=100": dict(total_count=0, artifacts=self.items),
        }
        self.gate, self.item = self.add(2, 17)

    def add(self, attempt, when):
        gate = dict(name="Public paired evaluation", run_id=500, run_attempt=attempt,
                    head_sha=HEAD, conclusion="success", completed_at=stamp(when))
        self.routes[f"/actions/runs/500/attempts/{attempt}/jobs?per_page=100"] = dict(
            total_count=2, jobs=[gate, dict(name="Score display", conclusion=None)])
        item = dict(name=f"hack-af-public-pr-42-promotion-full-{TEST}-500-{attempt}",
                    workflow_run=dict(id=500, head_sha=HEAD), id=700 + attempt,
                    created_at=stamp(when - 1), expired=False)
        self.replace(item, bundle(self.report))
        self.items.append(item)
        self.routes["/actions/runs/500/artifacts?per_page=100"]["total_count"] += 1
        return gate, item

    def replace(self, item, raw):
        item.update(size_in_bytes=len(raw), digest="sha256:" + hashlib.sha256(raw).hexdigest())
        self.archives[item["id"]] = raw

    def fetch(self):
        return reports.fetch(42, MERGE, [BASE, HEAD], get=self.routes.__getitem__,
                             download=lambda item: self.archives[item["id"]])

    def test_select_latest_required_check_even_while_display_runs(self):
        self.add(1, 9)
        self.assertEqual(self.fetch(), (json.dumps(self.report).encode(), 500, 2))
        self.gate["completed_at"] = stamp(21)
        self.assertEqual(self.fetch()[2], 1)
        self.gate.update(completed_at=stamp(18), conclusion="failure")
        self.assertEqual(self.fetch()[2], 1)

    def test_skip_different_base_on_same_head(self):
        self.add(1, 9)
        self.report["candidate_parents"][0] = self.report["sources"]["base"]["commit"] = "f" * 40
        self.replace(self.item, bundle(self.report))
        self.assertEqual(self.fetch()[2], 1)

    def test_reject_unrelated_workflows_attempts_and_reports(self):
        for obj, field, value in (
            (self.pr, "merged", False), (self.pr, "merge_commit_sha", TEST),
            (self.pr["base"], "ref", "main"), (self.pr["head"], "sha", BASE),
            (self.run, "event", "workflow_dispatch"), (self.run, "head_sha", MERGE),
            (self.run["repository"], "id", 123), (self.run, "path", ".github/workflows/other.yml"),
            (self.gate, "run_attempt", 1), (self.gate, "run_id", 400), (self.gate, "head_sha", TEST),
            (self.gate, "name", "Manual paired evaluation (full)"),
            (self.gate, "conclusion", "skipped"), (self.gate, "completed_at", stamp(25)),
            (self.item, "created_at", stamp(19)), (self.item["workflow_run"], "id", 501),
            (self.item, "name", self.item["name"].replace("-42-", "-21-")),
            (self.item, "name", self.item["name"].replace(TEST, MERGE)),
            (self.item, "digest", "sha256:" + "0" * 64), (self.item, "expired", True),
            (self.item, "size_in_bytes", reports.LIMIT + 1),
            (self.routes["/actions/runs/500/artifacts?per_page=100"], "total_count", 123),
        ):
            with self.subTest(field=field, value=value), patch.dict(obj, {field: value}):
                with self.assertRaises(ValueError):
                    self.fetch()

    def test_invalid_latest_evidence_does_not_fall_back(self):
        self.add(1, 9)
        for raw in (b"broken", bundle(self.report, ("other", "unexpected")),
                    bundle(dict(self.report, tier="quick")), bundle(dict(self.report, promotion_passed=False)),
                    bundle(dict(self.report, review_required=True)),
                    bundle(dict(self.report, candidate_parents=[BASE, TEST])),
                    bundle(dict(self.report, padding="0" * reports.LIMIT))):
            self.replace(self.item, raw)
            with self.assertRaises(ValueError):
                self.fetch()

    def test_storage_path_never_gets_api_credentials_or_another_redirect(self):
        url = "https://example.blob.core.windows.net/compare.zip?signature=test"
        with patch.object(reports, "_api", return_value=url), patch.object(reports.http.client, "HTTPSConnection") as https:
            conn = https.return_value
            conn.getresponse.return_value.status = 302
            with self.assertRaisesRegex(ValueError, "Invalid redirect"):
                reports._download(self.item)
            conn.request.assert_called_once_with("GET", "/compare.zip?signature=test")
            https.assert_called_once_with("example.blob.core.windows.net", timeout=45)
        with patch.object(reports, "_api", return_value="https://example.invalid/other"), \
             patch.object(reports.http.client, "HTTPSConnection") as https:
            with self.assertRaises(ValueError):
                reports._download(self.item)
            https.assert_not_called()
