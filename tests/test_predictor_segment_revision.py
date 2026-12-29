"""Synthetic boundary cases for the two optional segment corrections."""
import importlib.util
import os
from pathlib import Path
import unittest

if __name__ != "__main__" and os.environ.get("HACK_AF_PREDICTOR_TESTS") != "1":
    raise unittest.SkipTest("Run predictor regressions in the isolated NumPy runner")

import numpy as np


SOURCE = Path(__file__).resolve().parents[1] / "submission" / "predict.py"
SPEC = importlib.util.spec_from_file_location("segment_predict", SOURCE)
predict = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(predict)


class SegmentRevisionTests(unittest.TestCase):
    def test_marks_only_window_interior(self):
        for s in ("A"*18, "A"*11 + "S"*8, "A"*12 + "DD" + "S"*5):
            np.testing.assert_array_equal(predict.hydrophobic_core(s), np.zeros(len(s), bool))
        for s in ("A"*12 + "D" + "S"*6, "A"*23):
            expected = np.zeros(len(s), bool)
            expected[3:-3] = True
            np.testing.assert_array_equal(predict.hydrophobic_core(s), expected)

    def test_tenth_is_strict_and_marked_sites_are_not_double_counted(self):
        # The only qualifying window is the first, with 13 marked sites.
        for n in (129, 130, 131):
            seq = "A"*12 + "S"*(n-12)
            h, e = -np.ones(n), -np.ones(n)
            expected = "CCC" + "H"*13 + "C"*(n-16) if n < 130 else "C"*n
            self.assertEqual(predict.revise_segments(seq, h, e), expected)
            np.testing.assert_array_equal(h, -np.ones(n))
            np.testing.assert_array_equal(e, -np.ones(n))

    def test_only_missed_marks_count(self):
        seq = "A"*12 + "S"*38
        h = -np.ones(50)
        h[3:11] = 1.
        e = -np.ones(50)
        # Exactly five marked positions lie outside H.
        self.assertEqual(predict.revise_segments(seq, h, e), predict.decode(h, e))
        h[10] = -1.
        self.assertEqual(predict.revise_segments(seq, h, e), "CCC" + "H"*13 + "C"*34)

    def test_bridge_requires_no_proline_or_strand_and_preserves_ends(self):
        h = np.full(24, -2.)
        h[2:8] = h[16:22] = 1.
        e = -np.ones(24)
        seq = "S"*24
        self.assertEqual(predict.revise_segments(seq, h, e), "CC" + "H"*20 + "CC")
        self.assertEqual(predict.revise_segments("P"+seq[1:], h, e), predict.decode(h, e))
        e[10:14] = 2.
        self.assertIn("E", predict.decode(h, e))
        self.assertEqual(predict.revise_segments(seq, h, e), predict.decode(h, e))

    def test_redecode_has_priority_over_bridging(self):
        seq = "A"*12 + "S"*38
        h, e = -np.ones(50), -np.ones(50)
        h[26:32] = h[40:46] = 1.
        result = predict.revise_segments(seq, h, e)
        self.assertEqual(result, "CCC" + "H"*13 + "C"*10 + "H"*6 + "C"*8 + "H"*6 + "C"*4)


if __name__ == "__main__":
    unittest.main()
