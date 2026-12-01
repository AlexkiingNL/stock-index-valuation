#!/usr/bin/env python3
"""Merge raw CSV files, compute statistics when coverage allows, and refresh Widget HTML."""

from __future__ import annotations

import datetime as dt
import json
import re
import shutil
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DANGER_QUANTILE = 0.80
OPPORTUNITY_QUANTILE = 0.20
MIN_TENYEAR_ROWS = 1000
MARKET_CLOSE = {
    "csi300": ("Asia/Shanghai", 15, 47),
    "sp500": ("America/New_York", 17, 0),
    "ndx100": ("America/New_York", 17, 0),
}
NULL_STATS = {
    "median": None,
    "danger": None,
    "opportunity": None,
    "mean": None,
    "std": None,
    "plus1Std": None,
    "minus1Std": None,
    "zScore": None,
}


def latest_eligible_date(index_id: str, now: dt.datetime | None = None) -> dt.date:
    timezone, hour, minute = MARKET_CLOSE[index_id]
    if now is None:
        now = dt.datetime.now(ZoneInfo(timezone))
    elif now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    local_now = now.astimezone(ZoneInfo(timezone))
    eligible = local_now.date()
    if local_now.time() < dt.time(hour, minute):
        eligible -= dt.timedelta(days=1)
    return eligible


def load_history(index_id: str) -> pd.DataFrame:
    frames = []
    for path in sorted((ROOT / "data" / "raw" / index_id).glob("*.csv")):
        df = pd.read_csv(path)
        date_col = next(c for c in df.columns if str(c).strip() == "日期")
        pe_col = next(c for c in df.columns if "每日" in str(c) and ("PE" in str(c).upper() or "市盈率" in str(c)))
        close_col = next(c for c in df.columns if "每日" in str(c) and "收盘" in str(c))
        frame = df[[date_col, pe_col, close_col]].copy()
        frame.columns = ["date", "pe", "close"]
        frames.append(frame)
    if not frames:
        return pd.DataFrame(columns=["date", "pe", "close"])
    history = pd.concat(frames, ignore_index=True)
    history["date"] = pd.to_datetime(history["date"], errors="coerce")
    history["pe"] = pd.to_numeric(history["pe"], errors="coerce")
    history["close"] = pd.to_numeric(history["close"], errors="coerce")
    history = history.dropna().drop_duplicates(subset=["date"], keep="last").sort_values("date")
    history = history[(history["pe"] > 0) & (history["close"] > 0)]
    history = history[history["date"].dt.date <= latest_eligible_date(index_id)]
    output = ROOT / "data" / "history" / f"{index_id}.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    history.assign(date=history["date"].dt.strftime("%Y-%m-%d")).to_csv(output, index=False)
    return history.reset_index(drop=True)


def calculate_statistics(history: pd.DataFrame):
    if history.empty:
        return None, None, None
    latest = history.iloc[-1]
    cutoff = latest["date"] - pd.DateOffset(years=10)
    window = history[history["date"] >= cutoff].copy()
    if window.empty or window["date"].min() > cutoff + pd.Timedelta(days=14) or len(window) < MIN_TENYEAR_ROWS:
        return latest, window, None
    values = window["pe"].to_numpy(dtype=float)
    current = float(latest["pe"])
    mean = float(np.mean(values))
    std = float(np.std(values, ddof=0))
    stats = {
        "median": float(np.median(values)),
        "danger": float(np.quantile(values, DANGER_QUANTILE)),
        "opportunity": float(np.quantile(values, OPPORTUNITY_QUANTILE)),
        "mean": mean,
        "std": std,
        "plus1Std": mean + std,
        "minus1Std": mean - std,
        "zScore": (current - mean) / std if std > 0 else None,
    }
    percentile = float(np.mean(values <= current) * 100)
    return latest, window, {"stats": stats, "percentile": percentile}


def calculate_chart_statistics(history: pd.DataFrame):
    empty = {"median": None, "danger": None, "opportunity": None}
    if history.empty:
        return empty
    values = history["pe"].to_numpy(dtype=float)
    return {
        "median": float(np.quantile(values, 0.50)),
        "danger": float(np.quantile(values, DANGER_QUANTILE)),
        "opportunity": float(np.quantile(values, OPPORTUNITY_QUANTILE)),
    }


def main():
    calibration = {
        "csi300": {"asOf": "2026-12-01", "pe": 13.65, "percentile10y": 69.4},
        "sp500": {"asOf": "2026-11-30", "pe": 22.67, "percentile10y": 24.3},
        "ndx100": {"asOf": None, "pe": 25.61, "percentile10y": 15.9},
    }
    snapshot_path = ROOT / "data" / "valuation_snapshot.json"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    readiness = []
    for item in snapshot["indices"]:
        fallback = calibration[item["id"]]
        history = load_history(item["id"])
        latest, _, calculated = calculate_statistics(history)
        item["chartStats"] = calculate_chart_statistics(history)
        actual_is_current = latest is not None
        if actual_is_current:
            item["asOf"] = latest["date"].strftime("%Y-%m-%d")
            item["pe"] = round(float(latest["pe"]), 4)
            item["stale"] = False
        else:
            item["asOf"] = fallback["asOf"]
            item["pe"] = fallback["pe"]
            item["stale"] = True
        if latest is not None:
            item["series"] = [
                {"date": row.date.strftime("%Y-%m-%d"), "pe": float(row.pe), "close": float(row.close)}
                for row in history.itertuples(index=False)
            ]
        else:
            item["series"] = []
        if calculated:
            item["stats"] = calculated["stats"]
            item["percentile10y"] = round(calculated["percentile"], 4)
        else:
            item["stats"] = dict(NULL_STATS)
            item["percentile10y"] = fallback["percentile10y"]
        readiness.append(bool(calculated) and actual_is_current)

    complete = all(readiness)
    snapshot["status"] = "ready" if complete else "partial"
    snapshot["generatedAt"] = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")
    snapshot["sourceNote"] = (
        "走势图与分位线使用全部已获取历史并随数据增长重算，统计栏及当前分位采用近10年窗口；"
        "危险值=80%分位，机会值=20%分位，标准差为总体标准差。"
        if complete
        else "已接入的历史数据按实际日期展示；近10年窗口不足时保留用户提供的校准分位，其余统计项不填造。"
    )
    snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    html_path = ROOT / "widget" / "index.html"
    html = html_path.read_text(encoding="utf-8")
    compact = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
    pattern = r"const initialData = .*?;\n\n    let dashboardData"
    replacement = f"const initialData = {compact};\n\n    let dashboardData"
    updated, count = re.subn(pattern, replacement, html, count=1, flags=re.S)
    if count != 1:
        raise RuntimeError("无法在 Widget HTML 中定位 initialData")
    html_path.write_text(updated, encoding="utf-8")

    root_file = ROOT / "widget" / "widget_root.txt"
    if root_file.exists():
        widget_root = Path(root_file.read_text(encoding="utf-8").strip())
        widget_root.mkdir(parents=True, exist_ok=True)
        shutil.copy2(html_path, widget_root / "index.html")

    for item in snapshot["indices"]:
        print(f"{item['name']}: {len(item['series'])} rows, asOf={item['asOf']}, PE={item['pe']}, percentile={item['percentile10y']}")
    print(f"status={snapshot['status']}")


if __name__ == "__main__":
    main()
