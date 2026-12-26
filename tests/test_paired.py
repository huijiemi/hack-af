"""Synthetic official-format score files. No submission, database or Docker needed."""
from collections import Counter
import json
from pathlib import Path
from statistics import fmean, median
from tempfile import TemporaryDirectory
import unittest

from tools import paired


def case(name, score, status="ok", runtime=2.0):
    return {"id": name, "length": 70, "score": score, "tm_free": score if status == "ok" else None,
            "status": status, "runtime_sec": runtime}


def write_report(folder, rows, sha="a" * 64):
    folder.mkdir(exist_ok=True)
    counts = Counter(r["status"] for r in rows)
    reward = fmean(r["score"] for r in rows)
    report = {
        "split": "development", "dataset_version": "fixture", "index_sha256": "b" * 64,
        "submission_sha256": sha, "evaluator_version": "0.1.0", "seed": 42, "timeout_sec": 120,
        "runner_image": "sha256:" + "1" * 64, "scorer_image": "sha256:" + "2" * 64,
        "whitebox_review": "pending", "total_cases": len(rows), "status_counts": counts,
        "successful_cases": counts["ok"], "reward": reward, "mean_tm_fixed": reward,
        "mean_tm_free": fmean(r["tm_free"] or 0 for r in rows),
        "median_runtime_sec": median(r["runtime_sec"] for r in rows),
    }
    (folder / "report.json").write_text(json.dumps(report))
    (folder / "cases.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (folder / "submission.sha256").write_text(sha + "\n")
    (folder / "reward.txt").write_text(str(reward) + "\n")
    (folder / "violations.json").write_text("[]\n")
    return report


class PairedTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base, self.candidate = Path(tmp.name) / "a", Path(tmp.name) / "b"
        self.rows = [case("x", 0.5), case("y", 0, "timeout"), case("z", 0.2)]
        write_report(self.base, self.rows)
        self.report = write_report(self.candidate, list(reversed(self.rows)), "f" * 64)

    def compare(self):
        return paired.compare(self.base, self.candidate)

    def test_pair_by_id_and_compare_mixed_outcomes(self):
        write_report(self.candidate, [case("z", 0.2, runtime=3), case("x", 0, "geometry_error"),
                                      case("y", 0.8, runtime=5)], "c" * 64)
        result = self.compare()
        self.assertEqual([r["id"] for r in result["cases"]], ["x", "y", "z"])
        self.assertAlmostEqual(result["delta"]["reward"], 0.1)
        self.assertEqual(result["delta"]["valid_rate"], 0)
        self.assertEqual(result["delta"]["median_runtime_sec"], 1)
        self.assertEqual([result[key] for key in ("wins", "ties", "losses")], [1, 1, 1])
        self.assertEqual(result["regressions"], ["x"])
        self.assertEqual(result["recoveries"], ["y"])
        self.assertEqual(result["candidate"]["submission_sha256"], "c" * 64)
        self.assertIn("+0.100000", paired.markdown(result))
        json.dumps(result, allow_nan=False)

    def test_all_failures_and_zero_score_validity(self):
        for status in ("timeout", "geometry_error", "format_error", "oom", "runtime_error", "output_error"):
            with self.subTest(status=status):
                write_report(self.base, [case("x", 0)])
                write_report(self.candidate, [case("x", 0, status)])
                result = self.compare()
                self.assertEqual(result["regressions"], ["x"])
                self.assertEqual(result["ties"], 1)
                self.assertEqual(result["candidate"]["valid_rate"], 0)
                self.assertIn("-100.00 pp", paired.markdown(result))

    def test_summary_omits_raw_metadata_and_diagnostics(self):
        payload = "<script>\n## fake result"
        rows = [{**self.rows[1], "error": payload, "sequence": "not-for-summary"}]
        for folder in (self.base, self.candidate):
            report = write_report(folder, rows)
            (folder / "report.json").write_text(json.dumps({**report, "dataset_version": payload}))
        result = self.compare()
        self.assertNotIn("not-for-summary", json.dumps(result))
        self.assertNotIn("script", paired.markdown(result))
        self.assertNotIn("fake result", paired.markdown(result))

    def test_settings_and_aggregates(self):
        for key, value in (
            ("index_sha256", "f" * 64), ("dataset_version", "other"), ("seed", 43), ("timeout_sec", 10),
            ("runner_image", "sha256:" + "3" * 64), ("scorer_image", "sha256:" + "4" * 64),
            ("evaluator_version", "0.2.0"), ("split", "hidden"), ("whitebox_review", "rejected"),
            ("submission_sha256", "a" * 64), ("total_cases", 1), ("successful_cases", 1),
            ("reward", 0.2), ("mean_tm_free", 0.3), ("mean_tm_fixed", 0.3),
            ("status_counts", {"ok": 2, "timeout": True}), ("median_runtime_sec", 2.5),
        ):
            with self.subTest(key=key):
                (self.candidate / "report.json").write_text(json.dumps({**self.report, key: value}))
                self.assertRaises(ValueError, self.compare)

    def test_hidden_split_and_mutable_image_tags_rejected_on_both_sides(self):
        for field, value in (("split", "hidden"), ("runner_image", "local:latest")):
            for folder in (self.base, self.candidate):
                report = write_report(folder, self.rows)
                (folder / "report.json").write_text(json.dumps({**report, field: value}))
            self.assertRaises(ValueError, self.compare)

    def test_case_integrity(self):
        for update in ({"id": "y"}, {"id": "unknown"}, {"length": 71}, {"length": False},
                       {"score": True}, {"score": -1}, {"score": 2}, {"runtime_sec": -1},
                       {"runtime_sec": float("nan")}, {"tm_free": float("inf")}, {"tm_free": None},
                       {"status": "timeout", "tm_free": None},
                       {"status": "infrastructure", "score": 0, "tm_free": None}):
            with self.subTest(update=update):
                write_report(self.candidate, [{**self.rows[0], **update}, *self.rows[1:]])
                self.assertRaises(ValueError, self.compare)
        write_report(self.candidate, self.rows[:1])
        self.assertRaises(ValueError, self.compare)

    def test_missing_unsafe_and_malformed_evidence(self):
        for name, bad in (("cases.jsonl", ""), ("report.json", '{"a":1,"a":2}'),
                          ("reward.txt", "0.1"), ("violations.json", '["disallowed"]'),
                          ("submission.sha256", "not-a-hash")):
            with self.subTest(name=name):
                path = self.candidate / name
                original = path.read_text()
                path.write_text(bad)
                self.assertRaises(ValueError, self.compare)
                path.unlink()
                self.assertRaises(ValueError, self.compare)
                path.symlink_to(self.base / name)
                self.assertRaises(ValueError, self.compare)
                path.unlink()
                path.write_text(original)


if __name__ == "__main__":
    unittest.main()
