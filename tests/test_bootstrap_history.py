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


if __name__ == "__main__":
    unittest.main()
