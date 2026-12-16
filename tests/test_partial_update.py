from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_dashboard as dashboard
import manual_update


class PartialUpdateTests(unittest.TestCase):
    def test_manual_update_enables_partial_reporting(self):
        calls = []

        def fake_run(command, **_kwargs):
            calls.append(command)
            return subprocess.CompletedProcess(command, 0)

        with (
            patch.object(sys, "argv", ["manual_update.py"]),
            patch("manual_update.subprocess.run", side_effect=fake_run),
        ):
            self.assertEqual(manual_update.main(), 0)
        self.assertIn("--allow-partial", calls[0])

    def test_failed_index_keeps_history_and_recovers_on_next_success(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            raw = root / "data" / "raw" / "csi300"
            raw.mkdir(parents=True)
            dates = pd.bdate_range("2015-01-01", "2026-12-04")
            pd.DataFrame({
                "日期": dates.strftime("%Y-%m-%d"),
                "每日PE(TTM)": [13.5] * len(dates),
                "每日收盘价": [4000.0] * len(dates),
            }).to_csv(raw / "csi300_2015-01-01_2026-12-04.csv", index=False)
            (root / "data" / "valuation_snapshot.json").write_text(
                json.dumps({"indices": []}), encoding="utf-8"
            )
            widget = root / "widget"
            widget.mkdir()
            (widget / "index.html").write_text(
                "<html><script>const initialData = {};\n\n    let dashboardData</script></html>",
                encoding="utf-8",
            )
            report = root / "data" / "update_report.json"
            report.write_text(json.dumps({"failedIndices": ["csi300"]}), encoding="utf-8")
            registry = {"csi300": dashboard.INDICES["csi300"]}

            with (
                patch("build_dashboard.ROOT", root),
                patch("build_dashboard.INDICES", registry),
            ):
                dashboard.main()
                snapshot = json.loads((root / "data" / "valuation_snapshot.json").read_text(encoding="utf-8"))
                item = snapshot["indices"][0]
                self.assertEqual(snapshot["status"], "partial")
                self.assertTrue(item["stale"])
                self.assertEqual(item["asOf"], "2026-12-04")
                self.assertEqual(item["value"], 13.5)
                self.assertEqual(len(item["series"]), len(dates))

                report.unlink()
                dashboard.main()
                snapshot = json.loads((root / "data" / "valuation_snapshot.json").read_text(encoding="utf-8"))
                self.assertEqual(snapshot["status"], "ready")
                self.assertFalse(snapshot["indices"][0]["stale"])

    def test_previous_observation_survives_repeated_builds_and_advances_daily(self):
        previous = {"asOf": "2026-12-10", "percentile10y": 22.4433, "metric": "PE"}
        item = {"asOf": "2026-12-11"}
        dashboard.update_previous_observation(item, previous)
        self.assertEqual(item["previousObservation"]["asOf"], "2026-12-10")

        repeated = dict(item)
        dashboard.update_previous_observation(repeated, dict(item))
        self.assertEqual(repeated["previousObservation"]["asOf"], "2026-12-10")

        next_day = {"asOf": "2026-12-12"}
        dashboard.update_previous_observation(next_day, repeated)
        self.assertEqual(next_day["previousObservation"]["asOf"], "2026-12-11")


if __name__ == "__main__":
    unittest.main()
