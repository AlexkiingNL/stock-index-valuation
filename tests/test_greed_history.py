from __future__ import annotations

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import bootstrap_history as bootstrap
import greed_history as greed


class GreedHistoryTests(unittest.TestCase):
    def test_registry_places_greed_card_sixth_and_bank_card_seventh(self):
        registry = list(bootstrap.INDICES)
        self.assertEqual(registry[5], "a_greed")
        self.assertEqual(registry[6], "csi_bank")
        self.assertEqual(len(registry), 7)
        self.assertEqual(bootstrap.INDICES["a_greed"]["metric"], "GREED")
        self.assertEqual(bootstrap.INDICES["csi_bank"]["metric"], "PB")

    def test_existing_coverage_recognizes_underscored_card_id(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            raw = root / "data" / "raw" / "a_greed"
            raw.mkdir(parents=True)
            path = raw / "a_greed_2026-10-01_2026-11-30.csv"
            pd.DataFrame([
                {"code": "M0061606", "date": "2026-11-30", "value": 10000, "unit": "万元"},
                {"code": "M0061610", "date": "2026-11-30", "value": 20000, "unit": "万元"},
            ]).to_csv(path, index=False)
            from unittest.mock import patch
            with patch("bootstrap_history.ROOT", root):
                coverage = bootstrap.existing_coverage("a_greed")
            self.assertEqual(coverage, [(dt.date(2026, 10, 1), dt.date(2026, 11, 30))])

    def test_normalization_retains_only_functional_columns(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "raw.csv"
            pd.DataFrame([
                {"code": "M0061606", "name": "沪市", "source": "removed", "unit": "万元", "date": 20261130, "value": 10000},
                {"code": "M0061610", "name": "深市", "source": "removed", "unit": "万元", "date": 20261130, "value": 20000},
            ]).to_csv(path, index=False)
            greed.normalize_greed_csv(path)
            result = pd.read_csv(path)
            self.assertEqual(list(result.columns), ["code", "date", "value", "unit"])
            self.assertNotIn("source", result.columns)
            self.assertTrue(greed.validate_greed_csv(path))

    def test_month_end_uses_last_common_session_and_excludes_partial_month(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            raw = root / "data" / "raw" / "a_greed"
            raw.mkdir(parents=True)
            rows = []
            for date, sh, sz in [
                ("2026-10-29", 10000, 20000),
                ("2026-10-30", 11000, 21000),
                ("2026-11-27", 12000, 22000),
                ("2026-11-30", 13000, 23000),
                ("2026-12-01", 14000, 24000),
            ]:
                rows.extend([
                    {"code": "M0061606", "date": date, "value": sh, "unit": "万元"},
                    {"code": "M0061610", "date": date, "value": sz, "unit": "万元"},
                ])
            pd.DataFrame(rows).to_csv(raw / "a_greed_2026-10-01_2026-12-01.csv", index=False)
            history = greed.load_greed_history(root, "a_greed", dt.date(2026, 12, 2))
            self.assertEqual(history["date"].dt.strftime("%Y-%m-%d").tolist(), ["2026-10-30", "2026-11-30"])
            self.assertEqual(history["value"].tolist(), [3.2, 3.6])

    def test_historical_score_does_not_use_future_observations(self):
        dates = pd.date_range("2010-03-31", periods=90, freq="ME")
        values = 1000 + np.arange(90) * 25 + np.sin(np.arange(90)) * 80
        history = pd.DataFrame({"date": dates, "value": values})
        baseline = greed.calculate_greed(history, rolling=False)
        changed = history.copy()
        changed.loc[changed.index > 70, "value"] *= 5
        recalculated = greed.calculate_greed(changed, rolling=False)
        for column in ["trend", "deviation", "score"]:
            pd.testing.assert_series_equal(
                baseline.loc[:70, column], recalculated.loc[:70, column], check_names=False
            )
        self.assertIsNotNone(baseline.loc[70, "score"])

    def test_rolling_trend_uses_latest_120_months(self):
        dates = pd.date_range("2010-03-31", periods=140, freq="ME")
        values = 1000 + np.arange(140) * 10
        history = pd.DataFrame({"date": dates, "value": values})
        result = greed.calculate_greed(history, rolling=True)
        train = history.iloc[-120:]
        x = np.arange(120, dtype=float)
        slope, intercept = np.polyfit(x, train["value"].to_numpy(), 1)
        expected = intercept + slope * 119
        self.assertAlmostEqual(result.iloc[-1]["trend"], expected)
        self.assertAlmostEqual(result.iloc[-1]["deviation"], values[-1] / expected - 1)


if __name__ == "__main__":
    unittest.main()
