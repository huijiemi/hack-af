from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import verify_counts


class PilotCountsTests(unittest.TestCase):
    def test_v0_reproduction(self):
        counts = verify_counts.ROOT / "submission/counts.json"
        if not counts.is_file() or sha256(counts.read_bytes()).hexdigest() != verify_counts.TABLE:
            self.skipTest("This revision has replaced the V0 table")
        result = verify_counts.verify()
        self.assertEqual(result["centers_by_class"], {"H": 26793, "E": 12864, "C": 28004})
        self.assertEqual(result["centers"], 67661)
        self.assertEqual(result["matching_entries"], 780)
        self.assertEqual(result["cases"], 420)

    def test_reject_unverified_files(self):
        with TemporaryDirectory() as tmp:
            wrong = Path(tmp) / "wrong"
            wrong.write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "V0 counts"):
                verify_counts.verify(table=wrong)
            with patch.object(verify_counts, "TABLE", sha256(b"{}").hexdigest()):
                with self.assertRaisesRegex(ValueError, "public archive"):
                    verify_counts.verify(table=wrong, archive=wrong)

    def test_wrong_selection_order(self):
        counts = verify_counts.ROOT / "submission/counts.json"
        if not counts.is_file() or sha256(counts.read_bytes()).hexdigest() != verify_counts.TABLE:
            self.skipTest("This revision has replaced the V0 table")
        with patch.object(verify_counts, "ORDER", "0" * 64):
            with self.assertRaisesRegex(ValueError, "sample order"):
                verify_counts.verify()
