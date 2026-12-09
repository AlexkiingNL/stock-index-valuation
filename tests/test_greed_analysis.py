from __future__ import annotations

import sys
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from greed_analysis import evaluate_reversals, score_label


class ScoreLabelTests(unittest.TestCase):
    def test_plain_language_bands(self):
        self.assertEqual(score_label(53.3), "中性")
        self.assertEqual(score_label(80), "极度贪婪")
        self.assertEqual(score_label(60), "偏贪婪")
        self.assertEqual(score_label(40), "中性")
        self.assertEqual(score_label(20), "偏恐惧")
        self.assertEqual(score_label(19.9), "极度恐惧")
        self.assertEqual(score_label(None), "暂无判断")


class ReversalTests(unittest.TestCase):
    def test_first_crossings_nonoverlap_and_incomplete_windows(self):
        dates = pd.date_range("2020-01-31", periods=30, freq="ME")
        scores = pd.DataFrame({
            "date": dates,
            "score": [50, 85, 90, 50, 85, 50, 85, 50, 50, 50] + [50] * 20,
        })
        prices = pd.DataFrame({
            "date": dates,
            "close": [100, 100, 110, 100, 100, 100, 100, 100, 100, 90] + [100] * 20,
        })
        result = evaluate_reversals(scores, prices)
        self.assertEqual(result["directions"]["high"]["entries"], ["2020-02", "2020-05", "2020-07"])
        three_month = result["directions"]["high"]["horizons"]["3"]
        self.assertEqual(three_month["events"], 2)
        self.assertEqual(three_month["successes"], 0)
        self.assertEqual(three_month["outcomes"][0]["period"], "2020-02")
        self.assertEqual(three_month["pending"], [])

    def test_first_valid_extreme_is_left_censored(self):
        dates = pd.date_range("2020-01-31", periods=8, freq="ME")
        scores = pd.DataFrame({"date": dates, "score": [90, 50, 10, 10, 50, 10, 50, 50]})
        prices = pd.DataFrame({"date": dates, "close": range(100, 108)})
        result = evaluate_reversals(scores, prices)
        self.assertEqual(result["directions"]["high"]["entries"], [])
        self.assertEqual(result["directions"]["low"]["entries"], ["2020-03", "2020-06"])


if __name__ == "__main__":
    unittest.main()
