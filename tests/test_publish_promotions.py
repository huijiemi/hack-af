"""Exercise the append-only writer without GitHub access or a Git checkout."""
import base64
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import publish_promotions as writer

TIP, ANCHOR, NEW = "1" * 40, "2" * 40, "3" * 40
MERGE = "a" * 40
CANDIDATE = f"records/evidence/{MERGE}.1000.json"
NOTE = f"records/promotions/{MERGE}.json"


class PublishTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "bundle.json"
        self.env = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": "zhoubay/hack-af",
                    "GITHUB_REF": "refs/heads/dev", "GITHUB_REF_PROTECTED": "true",
                    "GITHUB_SHA": TIP, "GH_TOKEN": "test"}
        self.files = {CANDIDATE: '{"format": 1}\n', NOTE: '{"pr": 42}\n'}
        self.write()
        self.api = self.enterContext(patch.object(writer, "_run"))
        self.enterContext(patch.object(writer.os, "getenv", self.env.get))
        self.update = json.dumps({"data": {"createCommitOnBranch": {
            "commit": {"oid": NEW}, "ref": {"prefix": "refs/heads/", "name": "leaderboard-data",
                                            "repository": {"nameWithOwner": "zhoubay/hack-af"}}}}})
        self.commit = {"sha": NEW, "author": {"login": "github-actions[bot]"},
                       "commit": {"verification": {"verified": True}}}

    def write(self, expected=ANCHOR):
        raw = json.dumps({"tip": TIP, "expected": expected, "files": self.files}).encode()
        self.path.write_bytes(raw)
        self.env["EXPECTED_DIGEST"] = hashlib.sha256(raw).hexdigest()

    def test_existing_branch_exact_parent_and_byte_preserving_additions(self):
        self.api.side_effect = [TIP, TIP, TIP, ANCHOR, "records/other\0", self.update, json.dumps(self.commit)]
        writer.publish(self.path)
        calls = self.api.call_args_list
        self.assertEqual(calls[-2].args, ("gh", "api", "graphql", "--input", "-"))
        change = json.loads(calls[-2].kwargs["data"])["variables"]["input"]
        self.assertEqual(change["expectedHeadOid"], ANCHOR)
        self.assertEqual(change["branch"], {"repositoryNameWithOwner": "zhoubay/hack-af",
                                            "branchName": "leaderboard-data"})
        self.assertEqual(set(change["fileChanges"]), {"additions"})
        self.assertEqual({a["path"]: base64.b64decode(a["contents"]).decode()
                          for a in change["fileChanges"]["additions"]}, self.files)
        self.assertEqual(calls[-1].args[-1], f"repos/zhoubay/hack-af/commits/{NEW}")

    def test_bootstrap_pushes_only_empty_root_without_force(self):
        self.write(None)
        self.api.side_effect = [TIP, TIP, TIP, "", "e" * 40, ANCHOR, "", self.update, json.dumps(self.commit)]
        writer.publish(self.path)
        calls = self.api.call_args_list
        self.assertEqual(calls[4].args, ("git", "mktree"))
        self.assertIn("commit-tree", calls[5].args)
        self.assertNotIn("-p", calls[5].args)
        self.assertEqual(calls[6].args[-3:], ("push", "https://github.com/zhoubay/hack-af.git",
                                             f"{ANCHOR}:refs/heads/leaderboard-data"))
        self.assertEqual(json.loads(calls[7].kwargs["data"])["variables"]["input"]["expectedHeadOid"], ANCHOR)

    def test_refuse_untrusted_context_and_skip_superseded_run(self):
        for key in self.env.keys() - {"EXPECTED_DIGEST"}:
            with self.subTest(key=key), patch.dict(self.env, {key: ""}), self.assertRaises(ValueError):
                writer.publish(self.path)
        self.api.assert_not_called()
        self.api.side_effect = [TIP, NEW]
        writer.publish(self.path)
        self.assertEqual(self.api.call_count, 2)

    def test_wrong_digest_or_unsafe_bundle_rejected_before_api(self):
        self.api.return_value = TIP
        self.path.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "digest"):
            writer.publish(self.path)
        for files in [{CANDIDATE: "{}"}, {NOTE: "{}"}, {**self.files, "../x": "{}"},
                      {**self.files, NOTE: " " * (256 * 1024) + "{}"},
                      {**self.files, NOTE: "null"}, {**self.files, NOTE: 1}]:
            self.files = files
            self.write()
            with self.assertRaises(ValueError):
                writer.publish(self.path)
        self.assertTrue(all(call.args[0] == "git" for call in self.api.call_args_list))

    def test_reject_moved_archive_replacement_or_failed_mutation(self):
        for tail in [[NEW], [ANCHOR, CANDIDATE + "\0"], [ANCHOR, NOTE + "\0"],
                     [ANCHOR, "", '{"errors":[{"message":"sensitive"}]}']]:
            self.api.side_effect = [TIP, TIP, TIP, *tail]
            with self.assertRaises(ValueError) as caught:
                writer.publish(self.path)
            self.assertNotIn("sensitive", str(caught.exception))

    def test_reject_missing_unverified_wrong_actor_and_wrong_revision(self):
        for item in [{}, {**self.commit, "author": None}, {**self.commit, "author": {"login": "other"}},
                     {**self.commit, "commit": {"verification": {"verified": False}}},
                     {**self.commit, "sha": ANCHOR}]:
            self.api.return_value = json.dumps(item)
            with self.assertRaises(ValueError):
                writer.verify_head(NEW)
