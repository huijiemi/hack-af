"""Compare the running helix optimum with explicit length enumeration."""
import importlib.util
import os
from pathlib import Path
import unittest

if __name__ != "__main__" and os.environ.get("HACK_AF_PREDICTOR_TESTS") != "1":
    raise unittest.SkipTest("Run predictor regressions in the isolated NumPy runner")

import numpy as np


SOURCE = Path(__file__).resolve().parents[1] / "submission" / "predict.py"
SPEC = importlib.util.spec_from_file_location("helix_predict", SOURCE)
predict = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(predict)


def enumerate_runs(h, e):
    """Reference DP storing complete labels and trying every legal start."""
    prefixes = [(0., "")]
    for end in range(1, len(h) + 1):
        score, labels = prefixes[-1]
        labels += "C"
        for kind, local, low, high in (("H", h, 6, end), ("E", e, 3, min(8, end))):
            for length in range(low, high + 1):
                start = end - length
                previous, prefix = prefixes[max(0, start - 2)]
                value = previous + sum(local[start:end]) - 1.8
                if kind == "E":
                    value -= 0.07 * max(0, length - 5)**2
                if value > score:
                    score = value
                    labels = prefix.ljust(start, "C") + kind * length
        prefixes.append((score, labels))
    return prefixes[-1][1]


class HelixDecoderTests(unittest.TestCase):
    def test_supported_run_crosses_old_cap(self):
        for n in (5, 6, 25, 26, 73):
            expected = ("C" if n < 6 else "H") * n
            self.assertEqual(predict.decode(np.ones(n), -np.ones(n)), expected)

    def test_retains_temporarily_losing_helix(self):
        # At site seven, a trailing coil wins. Extending H then wins at eight.
        h = np.array([1.] * 6 + [-0.5, 1.])
        self.assertEqual(predict.decode(h, -np.ones(8)), "H" * 8)

    def test_strong_break_preserves_two_coils(self):
        h = np.array([1.] * 7 + [-4., -4.] + [1.] * 6)
        self.assertEqual(predict.decode(h, -np.ones(15)), "H" * 7 + "CC" + "H" * 6)

    def test_tied_starts_prefer_shorter_helix(self):
        h = np.array([0.] + [1.] * 6)
        self.assertEqual(predict.decode(h, -np.ones(7)), "C" + "H" * 6)

    def test_mixed_scores_match_full_enumeration(self):
        rng = np.random.default_rng(815)
        for n in (3, 6, 9, 16, 27, 51):
            for _ in range(8):
                h, e = rng.normal(0.15, 0.9, (2, n))
                self.assertEqual(predict.decode(h, e), enumerate_runs(h, e))


if __name__ == "__main__":
    unittest.main()
