#!/usr/bin/env python3
"""Manually fetch only missing dates and refresh the persistent Widget. No scheduling."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def mark_stale():
    snapshot_path = ROOT / "data" / "valuation_snapshot.json"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    snapshot["status"] = "stale"
    snapshot["sourceNote"] = "最近一次数据更新失败；当前保留上次成功数据，未填造新值。"
    for item in snapshot["indices"]:
        item["stale"] = True
    snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    html_path = ROOT / "widget" / "index.html"
    html = html_path.read_text(encoding="utf-8")
    compact = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
    updated, count = re.subn(
        r"const initialData = .*?;\n\n    let dashboardData",
        f"const initialData = {compact};\n\n    let dashboardData",
        html,
        count=1,
        flags=re.S,
    )
    if count != 1:
        raise RuntimeError("无法在 Widget HTML 中定位 initialData")
    html_path.write_text(updated, encoding="utf-8")
    root_file = ROOT / "widget" / "widget_root.txt"
    if root_file.exists():
        widget_root = Path(root_file.read_text(encoding="utf-8").strip())
        shutil.copy2(html_path, widget_root / "index.html")


def main():
    parser = argparse.ArgumentParser(description="手动更新全球指数估值分位看板")
    parser.add_argument(
        "--end-date",
        default=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat(),
        help="请求截止日期，默认使用 Asia/Shanghai 当天；实际行情日以数据源返回为准",
    )
    args = parser.parse_args()
    fetch = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "bootstrap_history.py"),
            "--end-date",
            args.end_date,
            "--recent-years",
            "5",
            "--reverse",
            "--refresh-days",
            "7",
        ],
        cwd=ROOT,
    )
    build = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_dashboard.py")], cwd=ROOT)
    if build.returncode != 0:
        return build.returncode
    if fetch.returncode != 0:
        mark_stale()
        print("更新失败：已保留上次成功数据并标记为数据过期。", file=sys.stderr)
        return fetch.returncode
    print("手动更新完成；仅请求了缺失日期。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
