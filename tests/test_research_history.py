"""Offline tests of the projected first-parent history and reviewed experiments."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tools import research_history as research


class ResearchHistoryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "--template=")
        self.git("symbolic-ref", "HEAD", "refs/heads/dev")
        self.src = self.repo / "submission/predict.py"
        self.src.parent.mkdir()
        self.src.write_text("X = 1\nraise RuntimeError('private-fixture must never run')\n")
        (self.src.parent / "RULES.md").write_text("private-fixture")
        (self.repo / "rules").mkdir()
        (self.repo / "rules/catalog.json").write_text(json.dumps({"version": 1, "rules": [{
            "id": "R001", "name": "private-fixture", "when": "a@example.invalid",
            "basis": "private-fixture", "limits": "none", "depends_on": [],
            "code": {"predict.py": ["X"]}}]}))
        other = self.repo / "records/experiments/pr-2.json"
        other.parent.mkdir(parents=True)
        other.write_text("private-fixture untrusted study")
        self.first = self.commit("private-fixture")
        self.git("checkout", "-qb", "side")
        self.src.write_text("X = 2\n")
        self.side = self.commit("private-fixture")
        self.git("checkout", "-q", "dev")
        self.git("merge", "--no-ff", "-qm", "Merge pull request #25 from private-fixture", "side")
        self.tip = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/dev", self.tip)

    def git(self, *args):
        return subprocess.check_output([
            "git", "-C", str(self.repo), "-c", "user.name=private-fixture",
            "-c", "user.email=private-fixture@example.invalid",
            "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
            text=True).strip()

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def cli(self, *args):
        return json.loads(subprocess.check_output([
            sys.executable, "-IB", str(research.ROOT / "tools/research_history.py"),
            "--repo", str(self.repo), *args]))

    def test_first_parent_only_no_unreviewed_text_or_stale_inputs(self):
        self.src.write_text("X = 0\n")
        newer = self.commit("private-fixture")
        data = research.build(self.repo, self.tip)
        self.assertEqual([v["commit"] for v in data["versions"]], [self.first, self.tip])
        self.assertEqual(data["versions"][-1]["prs"], [25])
        self.assertEqual(data["experiments"], [])
        encoded = json.dumps(data)
        for banned in ("private-fixture", "@example.invalid", self.side, newer):
            self.assertNotIn(banned, encoded)
        selected = self.cli("--rule", "R001")
        self.assertEqual(selected["base_commit"], self.tip)
        self.assertEqual(len(selected["changes"]), 2)
        self.assertEqual(selected["changes"][1]["rules"]["modified"], ["R001"])

    def test_diff_and_single_commit_agree_on_symbol_changes(self):
        row = self.cli("--commit", self.tip[:8])
        result = self.cli("--diff", self.first, self.tip)
        self.assertEqual(result["rule_patch"], row["rule_patch"])
        change = result["rule_patch"]["R001"]
        self.assertEqual(change["before"]["code_first_seen"], self.first)
        self.assertEqual(change["after"]["code_first_seen"], self.tip)
        self.assertEqual(change["before"]["field_sha256"], change["after"]["field_sha256"])
        self.assertEqual(row["version"]["evaluations"], [])

    def test_only_unambiguous_known_object_ids(self):
        reader = research._viewer()
        rows = [{"commit": "a" * 40}, {"commit": "a" * 39 + "b"}]
        for ref in ("HEAD", "--help", "a"*6, "a"*7, "b"*40, "../private-fixture"):
            with self.subTest(ref), self.assertRaises(ValueError):
                reader.resolve(rows, ref)


class ExperimentTests(unittest.TestCase):
    def test_pinned_cards_and_matching_baselines(self):
        studies = {}
        for name in research.REVIEWED:
            path = research.ROOT / "records/experiments" / name
            commits = {run["base"] for run in json.loads(path.read_text())["runs"]}
            study = research._study(path, commits)
            self.assertFalse(study["ranked"])
            self.assertTrue(study["predictor_patch"])
            self.assertIsNone(research._study(path, set()))
            studies[study["pr"]] = study
        self.assertEqual(studies[2]["rules"], ["R008", "R009"])
        self.assertEqual(studies[8]["rules"], ["R005"])
        self.assertIn("actions-owner-summary", {run["source"] for run in studies[2]["runs"]})
        hundred = {run["source"]: run["delta"] for run in studies[8]["runs"] if run["count"] == 100}
        self.assertEqual(hundred, {"actions": -0.000976, "local-no-avx512-avx2": -0.001227})

    def test_changed_or_linked_study_must_be_reviewed(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "pr-2.json"
            source = research.ROOT / "records/experiments/pr-2.json"
            path.write_bytes(source.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "Unreviewed"):
                research._study(path, set())
            path.unlink()
            path.symlink_to(source)
            with self.assertRaisesRegex(ValueError, "regular"):
                research._study(path, set())
