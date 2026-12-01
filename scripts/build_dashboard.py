#!/usr/bin/env python3
"""Merge history, calculate valuation statistics, and refresh the multi-metric Widget."""

from __future__ import annotations

import datetime as dt
import json
import re
import shutil
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from bootstrap_history import INDICES

ROOT = Path(__file__).resolve().parents[1]
DANGER_QUANTILE = 0.80
OPPORTUNITY_QUANTILE = 0.20
MIN_TENYEAR_ROWS = 1000
MARKET_CLOSE = {
    "CN": ("Asia/Shanghai", 15, 47),
    "US": ("America/New_York", 17, 0),
}
METRIC_ALIASES = {
    "PE": ("PE", "市盈率"),
    "PB": ("PB", "市净率"),
    "PS": ("PS", "市销率"),
    "DY": ("DY", "股息率"),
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
NULL_CHART_STATS = {"median": None, "danger": None, "opportunity": None}


def latest_eligible_date(index_id: str, now: dt.datetime | None = None) -> dt.date:
    market = INDICES[index_id]["market"]
    timezone, hour, minute = MARKET_CLOSE[market]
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
    metric = INDICES[index_id]["metric"]
    aliases = METRIC_ALIASES[metric]
    frames = []
    for path in sorted((ROOT / "data" / "raw" / index_id).glob("*.csv")):
        df = pd.read_csv(path)
        date_col = next(c for c in df.columns if str(c).strip() == "日期")
        metric_col = next(
            c for c in df.columns
            if "每日" in str(c) and any(alias in str(c).upper() for alias in aliases)
        )
        close_col = next(c for c in df.columns if "每日" in str(c) and "收盘" in str(c))
        frame = df[[date_col, metric_col, close_col]].copy()
        frame.columns = ["date", "value", "close"]
        frames.append(frame)
    if not frames:
        return pd.DataFrame(columns=["date", "value", "close"])
    history = pd.concat(frames, ignore_index=True)
    history["date"] = pd.to_datetime(history["date"], errors="coerce")
    history["value"] = pd.to_numeric(history["value"], errors="coerce")
    history["close"] = pd.to_numeric(history["close"], errors="coerce")
    history = history.dropna().drop_duplicates(subset=["date"], keep="last").sort_values("date")
    history = history[(history["value"] > 0) & (history["close"] > 0)]
    history = history[history["date"].dt.date <= latest_eligible_date(index_id)]
    output = ROOT / "data" / "history" / f"{index_id}.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    history.assign(date=history["date"].dt.strftime("%Y-%m-%d")).to_csv(output, index=False)
    return history.reset_index(drop=True)


def metric_quantiles(values: np.ndarray, metric: str):
    q20 = float(np.quantile(values, OPPORTUNITY_QUANTILE))
    q50 = float(np.quantile(values, 0.50))
    q80 = float(np.quantile(values, DANGER_QUANTILE))
    if metric == "DY":
        return {"median": q50, "danger": q20, "opportunity": q80}
    return {"median": q50, "danger": q80, "opportunity": q20}


def calculate_statistics(history: pd.DataFrame, metric: str = "PE"):
    if history.empty:
        return None, None, None
    latest = history.iloc[-1]
    cutoff = latest["date"] - pd.DateOffset(years=10)
    window = history[history["date"] >= cutoff].copy()
    if window.empty or window["date"].min() > cutoff + pd.Timedelta(days=14) or len(window) < MIN_TENYEAR_ROWS:
        return latest, window, None
    values = window["value"].to_numpy(dtype=float)
    current = float(latest["value"])
    mean = float(np.mean(values))
    std = float(np.std(values, ddof=0))
    stats = {
        **metric_quantiles(values, metric),
        "mean": mean,
        "std": std,
        "plus1Std": mean + std,
        "minus1Std": mean - std,
        "zScore": (current - mean) / std if std > 0 else None,
    }
    percentile = float(np.mean(values <= current) * 100)
    return latest, window, {"stats": stats, "percentile": percentile}


def calculate_chart_statistics(history: pd.DataFrame, metric: str = "PE"):
    if history.empty:
        return dict(NULL_CHART_STATS)
    return metric_quantiles(history["value"].to_numpy(dtype=float), metric)


def calculate_full_percentile(history: pd.DataFrame):
    if history.empty:
        return None
    current = float(history.iloc[-1]["value"])
    values = history["value"].to_numpy(dtype=float)
    return round(float(np.mean(values <= current) * 100), 4)


def new_item(index_id: str, config):
    return {
        "id": index_id,
        "name": config["name"],
        "code": config["code"],
        "market": "A股" if config["market"] == "CN" else "美股",
        "metric": config["metric"],
        "asOf": None,
        "value": None,
        "percentile": None,
        "percentile10y": None,
        "stale": True,
        "series": [],
        "stats": dict(NULL_STATS),
        "chartStats": dict(NULL_CHART_STATS),
    }


def main():
    calibration = {
        "csi300": {"asOf": "2026-12-01", "value": 13.65, "percentile10y": 69.4},
        "sp500": {"asOf": "2026-11-30", "value": 22.67, "percentile10y": 24.3},
        "ndx100": {"asOf": "2026-11-30", "value": 25.61, "percentile10y": 15.9},
    }
    snapshot_path = ROOT / "data" / "valuation_snapshot.json"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    existing = {item["id"]: item for item in snapshot.get("indices", [])}
    snapshot["schemaVersion"] = "2.0.0"
    snapshot["indices"] = []
    readiness = []

    for index_id, config in INDICES.items():
        item = existing.get(index_id, new_item(index_id, config))
        item.update({
            "name": config["name"],
            "code": config["code"],
            "market": "A股" if config["market"] == "CN" else "美股",
            "metric": config["metric"],
        })
        item.pop("pe", None)
        fallback = calibration.get(index_id, {"asOf": None, "value": None, "percentile10y": None})
        history = load_history(index_id)
        latest, _, calculated = calculate_statistics(history, config["metric"])
        item["chartStats"] = calculate_chart_statistics(history, config["metric"])
        item["percentile"] = calculate_full_percentile(history)
        actual_is_current = latest is not None
        if actual_is_current:
            item["asOf"] = latest["date"].strftime("%Y-%m-%d")
            item["value"] = round(float(latest["value"]), 4)
            item["stale"] = False
            item["series"] = [
                {"date": row.date.strftime("%Y-%m-%d"), "value": float(row.value), "close": float(row.close)}
                for row in history.itertuples(index=False)
            ]
        else:
            item["asOf"] = fallback["asOf"]
            item["value"] = fallback["value"]
            item["stale"] = True
            item["series"] = []
        if calculated:
            item["stats"] = calculated["stats"]
            item["percentile10y"] = round(calculated["percentile"], 4)
        else:
            item["stats"] = dict(NULL_STATS)
            item["percentile10y"] = fallback["percentile10y"]
        readiness.append(bool(calculated) and actual_is_current)
        snapshot["indices"].append(item)

    complete = all(readiness)
    snapshot["status"] = "ready" if complete else "partial"
    snapshot["generatedAt"] = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")
    snapshot["sourceNote"] = (
        "走势图与分位线使用全部已获取历史并随数据增长重算，"
        "统计栏及当前分位采用近10年窗口；危险值=80%分位，机会值=20%分位。"
        if complete
        else "已接入的历史数据按实际日期展示；近10年窗口不足时不填造分位或统计值。"
    )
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
        widget_root.mkdir(parents=True, exist_ok=True)
        shutil.copy2(html_path, widget_root / "index.html")

    for item in snapshot["indices"]:
        print(
            f"{item['name']}: {len(item['series'])} rows, asOf={item['asOf']}, "
            f"{item['metric']}={item['value']}, percentile={item['percentile10y']}"
        )
    print(f"status={snapshot['status']}")


if __name__ == "__main__":
    main()
