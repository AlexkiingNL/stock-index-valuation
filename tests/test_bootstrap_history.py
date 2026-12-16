from __future__ import annotations

import datetime as dt
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import bootstrap_history as bootstrap
import build_dashboard as dashboard


class RawHeaderTests(unittest.TestCase):
    def test_refetch_normalizes_headers_without_changing_data_or_dashboard_parsing(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            raw_directory = root / "data" / "raw" / "csi300"
            raw_directory.mkdir(parents=True)
            log_path = root / "logs" / "calls.jsonl"
            log_path.parent.mkdir(parents=True)
            source_header = "来源代码,来源证券简称,来源每日收盘价,来源交易币种,来源每日市盈率,日期\n"
            source_data = "000300.SH,沪深300,4100.20,CNY,13.6479,2026-12-01\n"

            def fake_run(command, **_kwargs):
                params_index = command.index("--params-json") + 1
                import json

                params = json.loads(command[params_index])
                Path(params["file_path"]).write_text(
                    source_header + source_data, encoding="utf-8"
                )
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

            with (
                patch("bootstrap_history.ROOT", root),
                patch("bootstrap_history.subprocess.run", side_effect=fake_run),
            ):
                output = bootstrap.run_call(
                    "csi300",
                    bootstrap.INDICES["csi300"],
                    dt.date(2026, 12, 1),
                    dt.date(2026, 12, 1),
                    log_path,
                )

            lines = output.read_text(encoding="utf-8").splitlines(keepends=True)
            self.assertEqual(
                lines[0],
                "代码,证券简称,每日收盘价,交易币种,每日PE(TTM),日期\n",
            )
            self.assertEqual("".join(lines[1:]), source_data)
            self.assertTrue(bootstrap.validate_csv(output))

            normalized_once = output.read_bytes()
            bootstrap.normalize_raw_headers(output, "PE")
            self.assertEqual(output.read_bytes(), normalized_once)

            with patch("build_dashboard.ROOT", root):
                history = dashboard.load_history("csi300")
            self.assertEqual(len(history), 1)
            self.assertEqual(history.iloc[0]["value"], 13.6479)
            self.assertEqual(history.iloc[0]["close"], 4100.2)

    def test_compact_response_preserves_rows_and_parses_units(self):
        self.assertNotIn("csi_bank", bootstrap.BACKUP_MODES)
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source_header = "328664,325898,headName\n"
            source_data = "0.75倍,8092.12点,2026-12-04(日)\n"
            output = root / "data" / "raw" / "csi_bank" / "csi_bank_2026-12-04_2026-12-04.csv"
            output.parent.mkdir(parents=True)
            output.write_text(source_header + source_data, encoding="utf-8")
            bootstrap.normalize_compact_headers(output, "PB")

            lines = output.read_text(encoding="utf-8").splitlines(keepends=True)
            self.assertEqual(lines[0], "每日PB,每日收盘价,日期\n")
            self.assertEqual("".join(lines[1:]), source_data)
            self.assertTrue(bootstrap.validate_csv(output))

            with patch("build_dashboard.ROOT", root):
                history = dashboard.load_history("csi_bank")
            self.assertEqual(len(history), 1)
            self.assertEqual(history.iloc[0]["value"], 0.75)
            self.assertEqual(history.iloc[0]["close"], 8092.12)
            self.assertEqual(history.iloc[0]["date"].strftime("%Y-%m-%d"), "2026-12-04")

    def test_primary_failure_uses_validated_valuation_backup(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            log_path = root / "logs" / "calls.jsonl"
            log_path.parent.mkdir(parents=True)
            calls = []

            def fake_run(command, **_kwargs):
                import json

                calls.append(command)
                if "--data-source" in command:
                    return subprocess.CompletedProcess(command, 1, stdout="", stderr="primary unavailable")
                params = json.loads(command[command.index("--params-json") + 1])
                requested = Path(params["file_path"])
                (root / requested.name).write_text(
                    "328773,325898,headName\n13.52倍,4005.79点,2026-12-04(日)\n",
                    encoding="utf-8",
                )
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

            with (
                patch("bootstrap_history.ROOT", root),
                patch("bootstrap_history.subprocess.run", side_effect=fake_run),
            ):
                output = bootstrap.run_call(
                    "csi300", bootstrap.INDICES["csi300"],
                    dt.date(2026, 12, 4), dt.date(2026, 12, 4), log_path,
                )
            self.assertEqual(len(calls), 2)
            self.assertTrue(bootstrap.validate_csv(output))
            self.assertIn("13.52倍,4005.79点,2026-12-04(日)", output.read_text(encoding="utf-8"))

    def test_unapproved_index_does_not_switch_to_backup(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            log_path = root / "logs" / "calls.jsonl"
            log_path.parent.mkdir(parents=True)
            calls = []

            def fake_run(command, **_kwargs):
                calls.append(command)
                return subprocess.CompletedProcess(command, 1, stdout="", stderr="primary unavailable")

            with (
                patch("bootstrap_history.ROOT", root),
                patch("bootstrap_history.subprocess.run", side_effect=fake_run),
            ):
                with self.assertRaises(RuntimeError):
                    bootstrap.run_call(
                        "ndx100", bootstrap.INDICES["ndx100"],
                        dt.date(2026, 12, 4), dt.date(2026, 12, 4), log_path,
                    )
            self.assertEqual(len(calls), 1)

    def test_greed_backup_preserves_full_market_scope_and_units(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            log_path = root / "logs" / "calls.jsonl"
            log_path.parent.mkdir(parents=True)
            calendar = root / "data" / "raw" / "csi300"
            calendar.mkdir(parents=True)
            (calendar / "csi300_2026-11-30_2026-11-30.csv").write_text(
                "每日PE(TTM),每日收盘价,日期\n13.50,4000,2026-11-30\n", encoding="utf-8"
            )

            def fake_run(command, **_kwargs):
                import json

                if "--data-source" in command:
                    return subprocess.CompletedProcess(command, 1, stdout="", stderr="primary unavailable")
                params = json.loads(command[command.index("--params-json") + 1])
                requested = Path(params["file_path"])
                (root / requested.name).write_text(
                    "table_1,headName,0,table_2\n"
                    ",沪市融资余额(亿元),1.1357万,\n"
                    ",深市融资余额(亿元),1.0282万,\n",
                    encoding="utf-8",
                )
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

            with (
                patch("bootstrap_history.ROOT", root),
                patch("bootstrap_history.subprocess.run", side_effect=fake_run),
            ):
                output = bootstrap.run_call(
                    "a_greed", bootstrap.INDICES["a_greed"],
                    dt.date(2026, 11, 1), dt.date(2026, 11, 30), log_path,
                )
            self.assertTrue(bootstrap.validate_greed_csv(output))
            import pandas as pd

            frame = pd.read_csv(output)
            self.assertEqual(set(frame["code"]), {"M0061606", "M0061610"})
            self.assertEqual(set(frame["unit"]), {"万元"})
            self.assertEqual(frame["value"].tolist(), [113570000.0, 102820000.0])
            self.assertEqual(set(frame["date"].astype(str)), {"2026-11-30"})

    def test_force_primary_replaces_compact_history_and_resumes_by_format(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            raw = root / "data" / "raw" / "csi_bank"
            raw.mkdir(parents=True)
            log_path = root / "logs" / "calls.jsonl"
            log_path.parent.mkdir(parents=True)
            output = raw / "csi_bank_2026-12-05_2026-12-07.csv"
            output.write_text(
                "每日PB,每日收盘价,日期\n0.75倍,8084.79点,2026-12-07(日)\n",
                encoding="utf-8",
            )
            with patch("bootstrap_history.ROOT", root):
                self.assertEqual(bootstrap.existing_coverage("csi_bank", primary_only=True), [])

            def fake_run(command, **_kwargs):
                import json

                self.assertIn("--data-source", command)
                params = json.loads(command[command.index("--params-json") + 1])
                Path(params["file_path"]).write_text(
                    "代码,证券简称,每日收盘价,交易币种,每日PB,日期\n"
                    "399986.SZ,中证银行,8084.7873,CNY,0.7512,2026-12-07\n",
                    encoding="utf-8",
                )
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

            with (
                patch("bootstrap_history.ROOT", root),
                patch("bootstrap_history.subprocess.run", side_effect=fake_run),
            ):
                replaced = bootstrap.run_call(
                    "csi_bank", bootstrap.INDICES["csi_bank"],
                    dt.date(2026, 12, 5), dt.date(2026, 12, 7), log_path,
                    force_primary=True,
                )
                self.assertEqual(
                    bootstrap.existing_coverage("csi_bank", primary_only=True),
                    [(dt.date(2026, 12, 5), dt.date(2026, 12, 7))],
                )
            self.assertIn("0.7512,2026-12-07", replaced.read_text(encoding="utf-8"))

    def test_single_day_header_variants_are_normalized(self):
        cases = [
            (
                "ndx100", "PE",
                "来源代码,证券简称,2026年12月8日收盘价,交易币种,2026年12月8日PE\n"
                "NDX.GI,纳斯达克100,26691.38,USD,24.9926\n",
                ["代码", "证券简称", "每日收盘价", "交易币种", "每日PE(TTM)", "日期"],
                ["NDX.GI", "纳斯达克100", "26691.38", "USD", "24.9926", "2026-12-08"],
            ),
            (
                "shs_growth", "PE",
                "来源代码,证券简称,2026年12月8日的收盘价,交易币种,日期,2026年12月8日的市盈率\n"
                "931157.CSI,SHS红利成长,7000.1234,CNY,2026-12-08,7.7955\n",
                ["代码", "证券简称", "每日收盘价", "交易币种", "日期", "每日PE(TTM)"],
                ["931157.CSI", "SHS红利成长", "7000.1234", "CNY", "2026-12-08", "7.7955"],
            ),
            (
                "csi_bank", "PB",
                "来源代码,证券简称,2026年12月8日收盘价,交易币种,2026年12月8日市净率\n"
                "399986.SZ,中证银行,8009.3348,CNY,0.74\n",
                ["代码", "证券简称", "每日收盘价", "交易币种", "每日PB", "日期"],
                ["399986.SZ", "中证银行", "8009.3348", "CNY", "0.74", "2026-12-08"],
            ),
        ]
        for index_id, metric, content, expected_header, expected_row in cases:
            with self.subTest(index_id=index_id), tempfile.TemporaryDirectory() as temporary_directory:
                path = Path(temporary_directory) / f"{index_id}_2026-12-08_2026-12-08.csv"
                path.write_text(content, encoding="utf-8")
                bootstrap.normalize_raw_headers(path, metric)
                self.assertTrue(bootstrap.validate_csv(path))
                import csv

                with path.open("r", encoding="utf-8", newline="") as handle:
                    rows = list(csv.reader(handle))
                self.assertEqual(rows, [expected_header, expected_row])


class DashboardConfigurationTests(unittest.TestCase):
    def test_shs_growth_replaces_previous_card_with_cross_market_identity(self):
        from zoneinfo import ZoneInfo

        self.assertNotIn("divlow", bootstrap.INDICES)
        config = bootstrap.INDICES["shs_growth"]
        self.assertEqual(config["code"], "931157.CSI")
        self.assertEqual(config["metric"], "PE")
        self.assertEqual(config["start"], "2019-04-25")
        self.assertEqual(list(bootstrap.INDICES).index("shs_growth"), 4)
        self.assertEqual(dashboard.new_item("shs_growth", config)["market"], "沪港深")

        before_close = dt.datetime(2026, 12, 15, 16, 46, tzinfo=ZoneInfo("Asia/Shanghai"))
        after_close = before_close + dt.timedelta(minutes=1)
        self.assertEqual(bootstrap.latest_eligible_date("shs_growth", before_close), dt.date(2026, 12, 14))
        self.assertEqual(bootstrap.latest_eligible_date("shs_growth", after_close), dt.date(2026, 12, 15))
        self.assertEqual(dashboard.latest_eligible_date("shs_growth", before_close), dt.date(2026, 12, 14))
        self.assertEqual(dashboard.latest_eligible_date("shs_growth", after_close), dt.date(2026, 12, 15))

    def test_seven_to_ten_year_history_uses_all_available_observations(self):
        import pandas as pd

        dates = pd.date_range("2019-04-25", "2026-12-15", freq="B")
        history = pd.DataFrame({
            "date": dates,
            "value": [7.0 + (index % 100) / 100 for index in range(len(dates))],
            "close": [7000.0] * len(dates),
        })
        latest, window, calculated = dashboard.calculate_statistics(history, "PE")
        self.assertEqual(latest["date"], history.iloc[-1]["date"])
        self.assertEqual(window.iloc[0]["date"], history.iloc[0]["date"])
        self.assertIsNotNone(calculated)
        expected = float((history["value"] <= history.iloc[-1]["value"]).mean() * 100)
        self.assertAlmostEqual(calculated["percentile"], expected)


if __name__ == "__main__":
    unittest.main()
