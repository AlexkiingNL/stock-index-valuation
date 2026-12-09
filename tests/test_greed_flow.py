from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import greed_analysis as analysis


class FlowMetricTests(unittest.TestCase):
    def test_net_inflow_and_rate_use_balance_changes(self):
        function = getattr(analysis, "add_flow_metrics", None)
        self.assertIsNotNone(function, "需要新增月末净流入计算")
        history = pd.DataFrame({
            "date": pd.date_range("2026-09-30", periods=3, freq="ME"),
            "value": [23078.12, 21640.952572, 22000.0],
        })
        result = function(history, rolling=True)
        self.assertAlmostEqual(result.iloc[1]["netInflow"], -1437.167428)
        self.assertAlmostEqual(result.iloc[1]["flowRate"], -0.06227397, places=6)
        self.assertAlmostEqual(result.iloc[2]["netInflow"], 359.047428)

    def test_flow_score_uses_only_current_and_past_observations(self):
        function = getattr(analysis, "add_flow_metrics", None)
        self.assertIsNotNone(function, "需要新增无未来函数的净流入强度分位")
        dates = pd.date_range("2010-03-31", periods=50, freq="ME")
        values = 1000 * np.exp(np.arange(50) * 0.01 + np.sin(np.arange(50)) * 0.01)
        history = pd.DataFrame({"date": dates, "value": values})
        baseline = function(history, rolling=True)
        self.assertTrue(np.isnan(baseline.iloc[35]["flowScore"]))
        self.assertTrue(np.isfinite(baseline.iloc[36]["flowScore"]))
        changed = history.copy()
        changed.loc[changed.index > 42, "value"] *= 3
        recalculated = function(changed, rolling=True)
        pd.testing.assert_series_equal(
            baseline.loc[:42, "flowScore"], recalculated.loc[:42, "flowScore"], check_names=False
        )


class FlowStateTests(unittest.TestCase):
    def setUp(self):
        self.classifier = getattr(analysis, "classify_flow_state", None)
        self.assertIsNotNone(self.classifier, "需要新增亢奋与退潮状态分类")

    def frame(self, count=20):
        dates = pd.date_range("2020-01-31", periods=count, freq="ME")
        frame = pd.DataFrame({
            "date": dates,
            "value": np.linspace(1000, 2000, count),
            "netInflow": 0.0,
            "flowRate": 0.0,
            "flowScore": 50.0,
            "score": 50.0,
        })
        prices = pd.DataFrame({"date": dates, "close": np.linspace(100, 200, count)})
        return frame, prices

    def test_euphoria_requires_stock_flow_and_price_confirmation(self):
        frame, prices = self.frame()
        frame.loc[10, ["score", "flowScore"]] = [90, 90]
        prices.loc[10, "close"] = 300
        result = self.classifier(frame, prices)
        self.assertTrue(result.iloc[10]["isEuphoria"])
        frame.loc[10, "flowScore"] = 50
        result = self.classifier(frame, prices)
        self.assertFalse(result.iloc[10]["isEuphoria"])

    def test_cooling_requires_prior_euphoria_and_both_flow_and_price_down(self):
        frame, prices = self.frame()
        frame.loc[8, ["score", "flowScore"]] = [95, 90]
        prices.loc[8, "close"] = 300
        frame.loc[10, "netInflow"] = -100
        prices.loc[10, "close"] = prices.loc[9, "close"] * 0.9
        result = self.classifier(frame, prices)
        self.assertTrue(result.iloc[10]["isCooling"])
        self.assertEqual(result.iloc[10]["state"], "退潮：增量资金转负")
        self.assertTrue(result.iloc[10]["coolingEntry"])
        prices.loc[10, "close"] = prices.loc[9, "close"] * 1.1
        result = self.classifier(frame, prices)
        self.assertFalse(result.iloc[10]["isCooling"])

    def test_continuous_cooling_has_only_one_entry(self):
        frame, prices = self.frame()
        frame.loc[8, ["score", "flowScore"]] = [95, 90]
        prices.loc[8, "close"] = 300
        for index in (10, 11):
            frame.loc[index, "netInflow"] = -100
            prices.loc[index, "close"] = prices.loc[index - 1, "close"] * 0.9
        result = self.classifier(frame, prices)
        self.assertTrue(result.iloc[10]["coolingEntry"])
        self.assertFalse(result.iloc[11]["coolingEntry"])


class DashboardFlowIntegrationTests(unittest.TestCase):
    def test_greed_snapshot_contains_flow_and_state_without_changing_score(self):
        import tempfile
        from unittest.mock import patch
        import bootstrap_history as bootstrap
        import build_dashboard as dashboard

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            raw = root / "data" / "raw" / "a_greed"
            raw.mkdir(parents=True)
            dates = pd.date_range("2010-03-31", periods=80, freq="ME")
            rows = []
            for index, date in enumerate(dates):
                for code in ("M0061606", "M0061610"):
                    rows.append({
                        "code": code,
                        "date": date,
                        "value": (1000 + index * 10 + (1000 if index == 79 else 0)) * 10000 / 2,
                        "unit": "万元",
                    })
            pd.DataFrame(rows).to_csv(raw / "a_greed_2010-03-01_2016-10-31.csv", index=False)
            with patch("build_dashboard.ROOT", root):
                item, ready = dashboard.build_greed_item("a_greed", bootstrap.INDICES["a_greed"], None)
            self.assertTrue(ready)
            self.assertEqual(item["label10y"], "极度贪婪")
            self.assertIn("netInflow", item)
            self.assertIn("flowScore10y", item)
            self.assertIn("state10y", item)
            self.assertAlmostEqual(item["netInflow"], 1010.0)
            self.assertAlmostEqual(item["percentile10y"], 100.0)
            self.assertIn("stateAll", item["series"][-1])


if __name__ == "__main__":
    unittest.main()
