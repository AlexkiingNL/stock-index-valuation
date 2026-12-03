#!/usr/bin/env python3
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import run_frequency_challenge as challenge


class ObservationCalendarTests(unittest.TestCase):
    def test_monthly_excludes_incomplete_cutoff_month(self):
        daily = pd.DataFrame({
            "date": pd.to_datetime(["2026-09-30", "2026-10-30", "2026-11-27"]),
            "value": [1.0, 2.0, 3.0],
        })
        result = challenge.observation_dates(daily, "monthly", pd.Timestamp("2026-11-27"))
        self.assertEqual(result["date"].dt.strftime("%Y-%m-%d").tolist(), ["2026-09-30", "2026-10-30"])

    def test_monthly_includes_month_when_cutoff_is_calendar_month_end(self):
        daily = pd.DataFrame({
            "date": pd.to_datetime(["2020-01-31", "2020-02-28"]),
            "value": [1.0, 2.0],
        })
        result = challenge.observation_dates(daily, "monthly", pd.Timestamp("2020-02-29"))
        self.assertEqual(
            result["date"].dt.strftime("%Y-%m-%d").tolist(),
            ["2020-01-31", "2020-02-28"],
        )
        self.assertEqual(result.iloc[-1]["periodEnd"], pd.Timestamp("2020-02-29"))

    def test_weekly_only_includes_completed_week_and_last_common_day(self):
        daily = pd.DataFrame({
            "date": pd.to_datetime([
                "2020-01-06", "2020-01-09",  # 周五休市，周四是最后共同交易日
                "2020-01-13", "2020-01-15",  # 截止周三，本周尚未完成
            ]),
            "value": [1.0, 2.0, 3.0, 4.0],
        })
        result = challenge.observation_dates(daily, "weekly", pd.Timestamp("2020-01-15"))
        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0]["date"], pd.Timestamp("2020-01-09"))
        self.assertEqual(result.iloc[0]["periodEnd"], pd.Timestamp("2020-01-10"))

    def test_biweekly_uses_fixed_anchor_and_complete_fourteen_day_bins(self):
        dates = pd.to_datetime([
            "2009-12-25", "2010-01-01", "2010-01-08", "2010-01-15",
            "2010-01-22", "2010-01-27",
        ])
        daily = pd.DataFrame({"date": dates, "value": np.arange(len(dates), dtype=float)})
        result = challenge.observation_dates(daily, "biweekly", pd.Timestamp("2010-01-27"))
        self.assertEqual(
            result["periodEnd"].dt.strftime("%Y-%m-%d").tolist(),
            ["2010-01-01", "2010-01-15"],
        )
        self.assertEqual(
            result["date"].dt.strftime("%Y-%m-%d").tolist(),
            ["2010-01-01", "2010-01-15"],
        )

    def test_biweekly_post_hoc_anchor_shifts_bins_by_one_week(self):
        dates = pd.to_datetime([
            "2010-01-01", "2010-01-08", "2010-01-15", "2010-01-22", "2010-01-27",
        ])
        daily = pd.DataFrame({"date": dates, "value": np.arange(len(dates), dtype=float)})
        result = challenge.observation_dates(
            daily,
            "biweekly",
            pd.Timestamp("2010-01-27"),
            biweekly_anchor=pd.Timestamp("2010-01-08"),
        )
        self.assertEqual(
            result["periodEnd"].dt.strftime("%Y-%m-%d").tolist(),
            ["2010-01-08", "2010-01-22"],
        )
        self.assertEqual(
            result["date"].dt.strftime("%Y-%m-%d").tolist(),
            ["2010-01-08", "2010-01-22"],
        )


class PointInTimeTests(unittest.TestCase):
    def test_weekly_score_and_flow_do_not_use_future_rows(self):
        dates = pd.date_range("2010-01-01", periods=220, freq="W-FRI")
        values = 1000 * np.exp(np.arange(220) * 0.002 + np.sin(np.arange(220)) * 0.02)
        observations = pd.DataFrame({"date": dates, "value": values})
        observations["periodEnd"] = dates
        baseline = challenge.calculate_frequency(observations, "weekly")
        changed = observations.copy()
        changed.loc[changed.index > 180, "value"] *= 4
        recalculated = challenge.calculate_frequency(changed, "weekly")
        for column in ("trend", "deviation", "score", "flowScore"):
            pd.testing.assert_series_equal(
                baseline.loc[:180, column], recalculated.loc[:180, column], check_names=False
            )

    def test_monthly_core_score_and_flow_percentile_match_existing_algorithms(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import greed_analysis
            import greed_history

            dates = pd.date_range("2010-03-31", periods=55, freq="ME")
            values = 1000 * np.exp(np.arange(55) * 0.004 + np.sin(np.arange(55)) * 0.01)
            history = pd.DataFrame({"date": dates, "value": values})
            history["periodEnd"] = dates
            actual = challenge.calculate_frequency(history, "monthly")
            expected = greed_history.calculate_greed(history[["date", "value"]], rolling=True)
            for column in ("trend", "deviation", "score"):
                np.testing.assert_allclose(
                    actual[column], expected[column], rtol=1e-12, atol=1e-12, equal_nan=True
                )
            expected_flow = greed_analysis.add_flow_metrics(expected, rolling=True)
            np.testing.assert_allclose(
                actual["flowScore"], expected_flow["flowScore"],
                rtol=1e-12, atol=1e-12, equal_nan=True,
            )
        finally:
            sys.path.pop(0)

    def test_average_rank_handles_ties(self):
        values = np.array([1.0, 2.0, 2.0, 4.0])
        self.assertAlmostEqual(challenge._average_rank_percentile(values, 2.0), 50.0)


class PriceAndDrawdownTests(unittest.TestCase):
    def test_max_drawdown_uses_running_peak_after_signal(self):
        prices = pd.DataFrame({
            "date": pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-04"]),
            "close": [100.0, 120.0, 60.0, 90.0],
        })
        drawdown, end_date, end_close = challenge.window_max_drawdown(
            prices, pd.Timestamp("2020-01-01"), pd.Timestamp("2020-01-04")
        )
        self.assertAlmostEqual(drawdown, -0.5)
        self.assertEqual(end_date, pd.Timestamp("2020-01-04"))
        self.assertEqual(end_close, 90.0)

    def test_max_drawdown_includes_signal_day_initial_peak_and_target_asof(self):
        prices = pd.DataFrame({
            "date": pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06"]),
            "close": [100.0, 80.0, 70.0],
        })
        drawdown, end_date, end_close = challenge.window_max_drawdown(
            prices, pd.Timestamp("2020-01-02"), pd.Timestamp("2020-01-05")
        )
        self.assertAlmostEqual(drawdown, -0.2)
        self.assertEqual(end_date, pd.Timestamp("2020-01-03"))
        self.assertEqual(end_close, 80.0)

    def test_forward_return_excludes_immature_horizon(self):
        observations = pd.DataFrame({
            "date": pd.to_datetime(["2020-01-31", "2020-02-28"]),
            "periodEnd": pd.to_datetime(["2020-01-31", "2020-02-28"]),
            "value": [1000.0, 1010.0],
        })
        prices = pd.DataFrame({
            "date": pd.to_datetime(["2019-07-31", "2020-01-31", "2020-02-28", "2020-04-29"]),
            "close": [90.0, 100.0, 110.0, 105.0],
        })
        result = challenge.add_price_metrics(observations, prices, pd.Timestamp("2020-04-30"))
        self.assertAlmostEqual(result.iloc[0]["forwardReturn3m"], 0.05)
        self.assertEqual(result.iloc[0]["forwardEndDate3m"], pd.Timestamp("2020-04-29"))
        self.assertTrue(np.isnan(result.iloc[0]["forwardReturn6m"]))


class SignalTests(unittest.TestCase):
    def test_cooling_uses_calendar_months_and_only_first_entry(self):
        dates = pd.to_datetime(["2020-01-31", "2020-06-30", "2021-01-29", "2021-02-26", "2021-07-30"])
        frame = pd.DataFrame({
            "date": dates,
            "score": [50.0, 90.0, 50.0, 50.0, 50.0],
            "flowScore": [50.0, 90.0, 50.0, 50.0, 50.0],
            "return6m": [0.1] * 5,
            "netInflow": [1.0, 1.0, -1.0, -1.0, -1.0],
            "periodReturn": [0.1, 0.1, -0.1, -0.1, -0.1],
        })
        result = challenge.add_signal_states(frame)
        self.assertTrue(result.iloc[1]["euphoriaEntry"])
        self.assertTrue(result.iloc[2]["coolingEntry"])
        self.assertFalse(result.iloc[3]["coolingEntry"])
        self.assertFalse(result.iloc[4]["isCooling"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
