from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import telegram_notify as notify


class ZoneTests(unittest.TestCase):
    def test_standard_metric_thresholds(self):
        self.assertEqual(notify.zone_for("PE", 19.99), "低估值")
        self.assertEqual(notify.zone_for("PB", 20), "合理偏低")
        self.assertEqual(notify.zone_for("PS", 50), "合理偏高")
        self.assertEqual(notify.zone_for("PE", 80), "高估值")

    def test_dividend_yield_uses_inverse_semantics(self):
        self.assertEqual(notify.zone_for("DY", 85), "低估值")
        self.assertEqual(notify.zone_for("DY", 60), "合理偏低")
        self.assertEqual(notify.zone_for("DY", 30), "合理偏高")
        self.assertEqual(notify.zone_for("DY", 10), "高估值")


class MessageTests(unittest.TestCase):
    def snapshot(self, metric="PE", percentile=60.0):
        return {
            "generatedAt": "2026-12-02T09:00:00+08:00",
            "status": "ready",
            "indices": [
                {
                    "id": "csi300",
                    "name": "示例指数",
                    "metric": metric,
                    "value": 12.34,
                    "percentile10y": percentile,
                    "asOf": "2026-12-02",
                    "stale": False,
                    "series": [
                        {"date": "2026-12-01", "value": 11.0},
                        {"date": "2026-12-02", "value": 12.34},
                    ],
                }
            ],
        }

    @patch("telegram_notify.previous_state", return_value=(dt.date(2026, 12, 1), 40.0))
    def test_cross_zone_change_is_highlighted_without_percentiles_or_dates(self, _previous):
        message = notify.build_message(self.snapshot())
        self.assertIn("合理偏低 → 合理偏高", message)
        self.assertNotIn("40.00%", message)
        self.assertNotIn("分位", message)
        self.assertNotIn("2026-12-01 → 2026-12-02", message)

    @patch("telegram_notify.previous_state", return_value=(dt.date(2026, 12, 10), 18.3446))
    def test_previous_snapshot_wins_when_prior_day_is_revised(self, _previous):
        snapshot = self.snapshot(percentile=18.576)
        snapshot["indices"][0]["asOf"] = "2026-12-11"
        snapshot["indices"][0]["series"] = [
            {"date": "2026-12-10", "value": 21.6687},
            {"date": "2026-12-11", "value": 21.6805},
        ]
        snapshot["indices"][0]["previousObservation"] = {
            "asOf": "2026-12-10",
            "percentile10y": 22.4433,
            "metric": "PE",
        }
        message = notify.build_message(snapshot)
        self.assertIn("示例指数：合理偏低 → 低估值", message)
        self.assertNotIn("未检测到可确认的跨区变化", message)

    @patch("telegram_notify.previous_state", return_value=(dt.date(2026, 12, 1), 50.0))
    def test_same_zone_change_is_not_highlighted(self, _previous):
        message = notify.build_message(self.snapshot(percentile=55.0))
        self.assertIn("未检测到可确认的跨区变化", message)
        self.assertNotIn("→ 合理偏高", message)

    @patch("telegram_notify.previous_state", return_value=(dt.date(2026, 12, 1), 55.0))
    def test_dividend_yield_change_uses_inverse_zones(self, _previous):
        message = notify.build_message(self.snapshot(metric="DY", percentile=85.0))
        self.assertIn("合理偏低 → 低估值", message)
        self.assertIn("DY 12.34%", message)

    def test_uniform_date_is_in_heading_and_lines_are_compact(self):
        message = notify.build_message(self.snapshot())
        self.assertIn("2026-12-02关注指数的估值区间", message)
        self.assertIn("🟡 示例指数：合理偏高｜PE 12.34", message)
        self.assertNotIn("分位", message)
        self.assertNotIn("PE 12.34｜2026-12-02", message)

    @patch("telegram_notify.previous_state", return_value=(dt.date(2026, 12, 1), 40.0))
    def test_shs_growth_uses_short_push_name_everywhere(self, _previous):
        snapshot = self.snapshot()
        snapshot["indices"][0].update({"id": "shs_growth", "name": "SHS红利成长"})
        message = notify.build_message(snapshot)
        self.assertIn("🟡 红利成长：合理偏高｜PE 12.34", message)
        self.assertIn("• 红利成长：合理偏低 → 合理偏高", message)
        self.assertNotIn("SHS红利成长", message)

    def test_icons_follow_valuation_zone_including_inverse_dividend_yield(self):
        cases = [
            ("PE", 85, "🔴"),
            ("PE", 60, "🟡"),
            ("PE", 30, "🔵"),
            ("PE", 10, "🟢"),
            ("DY", 85, "🟢"),
            ("DY", 10, "🔴"),
        ]
        for metric, percentile, icon in cases:
            with self.subTest(metric=metric, percentile=percentile):
                line = notify.current_line(
                    {"name": "示例指数", "metric": metric, "percentile10y": percentile}
                )
                self.assertTrue(line.startswith(icon))

    def test_metric_values_always_use_two_decimal_places(self):
        self.assertEqual(notify.format_metric("PE", 1.235), "PE 1.24")
        self.assertEqual(notify.format_metric("PB", 1.2), "PB 1.20")
        self.assertEqual(notify.format_metric("DY", 4.5042), "DY 4.50%")

    def test_insufficient_previous_history_does_not_invent_change(self):
        message = notify.build_message(self.snapshot())
        self.assertIn("未检测到可确认的跨区变化", message)

    def test_stale_snapshot_is_marked(self):
        snapshot = self.snapshot()
        snapshot["status"] = "stale"
        snapshot["indices"][0]["stale"] = True
        message = notify.build_message(snapshot)
        self.assertIn("当前包含过期或不完整数据", message)
        self.assertIn("示例指数：合理偏高｜PE 12.34｜2026-12-02｜已过期", message)

    def test_greed_card_uses_plain_status_and_two_decimal_score(self):
        snapshot = self.snapshot()
        greed = {
            "id": "a_greed",
            "name": "大A贪婪指数",
            "kind": "greed",
            "metric": "GREED",
            "value": 21640.95,
            "percentile10y": 53.3333,
            "asOf": "2026-11-30",
            "stale": False,
            "series": [],
        }
        snapshot["indices"].append(greed)
        self.assertEqual(
            notify.greed_line(greed),
            "🟡 大A贪婪指数：中性｜53.33",
        )
        message = notify.build_message(snapshot)
        self.assertIn("🟡 大A贪婪指数：中性｜53.33", message)
        # 贪婪卡附贪婪—恐惧标签但不附观察日期和余额，避免与估值行格式混淆
        self.assertNotIn("2026-11-30", message)
        self.assertNotIn("沪深合计融资余额", message)
        self.assertNotIn("GREED", message)
        # 贪婪卡不适用估值区间，也不参与跨区变化统计
        self.assertNotIn("大A贪婪指数：合理", message)
        self.assertNotIn("大A贪婪指数：低估值", message)
        self.assertNotIn("大A贪婪指数：高估值", message)
        snapshot["indices"][-1]["stale"] = True
        self.assertIn("当前包含过期或不完整数据", notify.build_message(snapshot))


if __name__ == "__main__":
    unittest.main()
