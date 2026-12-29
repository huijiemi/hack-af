"""First-pass coil proposals immediately before a proline."""
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

if __name__ != "__main__" and os.environ.get("HACK_AF_PREDICTOR_TESTS") != "1":
    raise unittest.SkipTest("Run predictor regressions in the isolated NumPy runner")

import numpy as np


SOURCE = Path(__file__).resolve().parents[1] / "submission" / "predict.py"
SPEC = importlib.util.spec_from_file_location("prepro_predict", SOURCE)
predict = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(predict)


class Cycle:
    """Expose every slot in the sampler without relying on chance."""

    def integers(self, high, size):
        return np.resize(np.arange(high), size)


COIL = [0, 0, 0, 3, 4, 6, 6, 7, 7, 8, 9]
BEFORE_PRO = [0, 4, 6, 3, 4, 6, 6, 7, 6, 8, 9]


class PreProTests(unittest.TestCase):
    def test_only_the_immediate_predecessor_changes(self):
        ids = predict.candidates("AAPA", "CCCC", Cycle(), False)
        for i, slots in enumerate((COIL, BEFORE_PRO, [0, 6, 6, 7], COIL)):
            np.testing.assert_array_equal(ids[:, i], np.resize(slots, 48))

    def test_special_residues_and_regular_labels_keep_their_slots(self):
        for aa, label, slots in (
            ("G", "C", [0, 6, 7, 8, 9, 9, 10, 10, 3]),
            ("P", "C", [0, 6, 6, 7]),
            ("A", "H", [0, 0, 0, 1, 2]),
            ("A", "E", [3, 3, 4, 5, 6]),
        ):
            with self.subTest(aa=aa, label=label):
                ids = predict.candidates(aa + "P", label + "C", Cycle(), False)
                np.testing.assert_array_equal(ids[:, 0], np.resize(slots, 48))

    def test_turn_rows_take_precedence_and_retry_uses_original_draws(self):
        first = predict.candidates("AAAAP", "CCCCC", Cycle(), False)
        np.testing.assert_array_equal(first[:6, :4], 0)
        np.testing.assert_array_equal(first[6:, 3], np.resize(BEFORE_PRO, 48)[6:])
        # Index 3 is just beyond the unrestricted three-site retry prefix.
        retry = predict.candidates("AAAAP", "CCCCC", Cycle(), True)
        expected = (np.arange(48 * 3) % len(predict.STATES)).reshape(48, 3)
        np.testing.assert_array_equal(retry[:, :3], expected)
        np.testing.assert_array_equal(retry[:, 3], np.resize(COIL, 48))

    def test_build_looks_past_the_seven_site_split(self):
        # Gly blocks the four-site turn overrides around the boundary.
        draw = predict.candidates
        observed = []

        def record(*args, **kwargs):
            ids = draw(*args, **kwargs)
            observed.append(ids)
            return ids

        with (patch.object(predict, "candidates", record),
              patch.object(predict, "clear", return_value=True)):
            predict.build("GGGGGGAP", "CCCCCCCC", Cycle())
        self.assertEqual(len(observed), 2)
        np.testing.assert_array_equal(observed[0][:, -1], np.resize(BEFORE_PRO, 48))

    def test_random_stream_is_preserved(self):
        rng = np.random.default_rng(42)
        control = np.random.default_rng(42)
        actual = predict.candidates("APV", "CCC", rng, False)
        for i, slots in enumerate((BEFORE_PRO, [0, 6, 6, 7], COIL)):
            expected = np.array(slots)[control.integers(len(slots), size=48)]
            np.testing.assert_array_equal(actual[:, i], expected)
        np.testing.assert_array_equal(rng.integers(100, size=48), control.integers(100, size=48))


if __name__ == "__main__":
    unittest.main()
