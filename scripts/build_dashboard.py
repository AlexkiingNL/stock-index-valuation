#!/usr/bin/env python3
"""Merge history, calculate valuation/greed statistics, and refresh the Widget."""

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
from greed_analysis import add_flow_metrics, classify_flow_state, evaluate_reversals, load_market_prices, score_label
from greed_history import calculate_greed, load_greed_history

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
    config = INDICES[index_id]
    market = config["market"]
    timezone, default_hour, default_minute = MARKET_CLOSE[market]
    hour = config.get("closeHour", default_hour)
    minute = config.get("closeMinute", default_minute)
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
    if INDICES[index_id].get("kind") == "greed":
        return load_greed_history(ROOT, index_id)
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
    history["date"] = pd.to_datetime(
        history["date"].astype(str).str.replace("(日)", "", regex=False), errors="coerce"
    )
    history["value"] = pd.to_numeric(
        history["value"].astype(str).str.replace("倍", "", regex=False), errors="coerce"
    )
    history["close"] = pd.to_numeric(
        history["close"].astype(str).str.replace("点", "", regex=False), errors="coerce"
    )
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
    minimum_start = latest["date"] - pd.DateOffset(years=7) + pd.Timedelta(days=14)
    covers_ten_years = window["date"].min() <= cutoff + pd.Timedelta(days=14)
    covers_seven_years = history["date"].min() <= minimum_start
    if window.empty or len(window) < MIN_TENYEAR_ROWS or not (covers_ten_years or covers_seven_years):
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
    kind = config.get("kind", "valuation")
    return {
        "id": index_id,
        "name": config["name"],
        "code": config.get("displayCode", config["code"]),
        "market": config.get("displayMarket", "A股" if config["market"] == "CN" else "美股"),
        "kind": kind,
        "metric": config["metric"],
        "frequency": config.get("frequency", "D"),
        "unit": config.get("unit", "%" if config["metric"] == "DY" else "倍"),
        "asOf": None,
        "value": None,
        "percentile": None,
        "percentile10y": None,
        "stale": True,
        "series": [],
        "stats": dict(NULL_STATS),
        "chartStats": dict(NULL_CHART_STATS),
    }


def update_identity(item: dict, config: dict) -> None:
    item.update({
        "name": config["name"],
        "code": config.get("displayCode", config["code"]),
        "market": config.get("displayMarket", "A股" if config["market"] == "CN" else "美股"),
        "kind": config.get("kind", "valuation"),
        "metric": config["metric"],
        "frequency": config.get("frequency", "D"),
        "unit": config.get("unit", "%" if config["metric"] == "DY" else "倍"),
    })
    item.pop("pe", None)


def optional_number(value, digits=6):
    if value is None or not np.isfinite(value):
        return None
    return round(float(value), digits)


def build_greed_item(index_id: str, config: dict, existing: dict | None):
    item = existing or new_item(index_id, config)
    update_identity(item, config)
    history = load_greed_history(ROOT, index_id)
    if history.empty:
        item["stale"] = True
        return item, False
    rolling = calculate_greed(history, rolling=True)
    expanding = calculate_greed(history, rolling=False)
    rolling_flow = add_flow_metrics(history, rolling=True)
    expanding_flow = add_flow_metrics(history, rolling=False)
    rolling_flow["score"] = rolling["score"]
    expanding_flow["score"] = expanding["score"]
    prices = load_market_prices(ROOT)
    rolling_state = classify_flow_state(rolling_flow, prices)
    expanding_state = classify_flow_state(expanding_flow, prices)
    latest = history.iloc[-1]
    latest_rolling = rolling.iloc[-1]
    latest_expanding = expanding.iloc[-1]
    latest_flow = rolling_flow.iloc[-1]
    peak = history.loc[history["value"].idxmax()]
    item.update({
        "asOf": latest["date"].strftime("%Y-%m-%d"),
        "value": round(float(latest["value"]), 6),
        "percentile10y": optional_number(latest_rolling["score"], 4),
        "percentile": optional_number(latest_expanding["score"], 4),
        "netInflow": optional_number(latest_flow["netInflow"]),
        "flowRate": optional_number(latest_flow["flowRate"], 8),
        "flowScore10y": optional_number(rolling_flow.iloc[-1]["flowScore"], 4),
        "flowScoreAll": optional_number(expanding_flow.iloc[-1]["flowScore"], 4),
        "state10y": rolling_state.iloc[-1]["state"],
        "stateAll": expanding_state.iloc[-1]["state"],
        "peakDate": peak["date"].strftime("%Y-%m-%d"),
        "peakValue": round(float(peak["value"]), 6),
        "stats": dict(NULL_STATS),
        "chartStats": dict(NULL_CHART_STATS),
        "series": [],
    })
    item["label10y"] = score_label(item["percentile10y"])
    item["label"] = score_label(item["percentile"])
    for index, row in history.iterrows():
        ten = rolling.iloc[index]
        full = expanding.iloc[index]
        flow_ten = rolling_state.iloc[index]
        flow_full = expanding_state.iloc[index]
        item["series"].append({
            "date": row["date"].strftime("%Y-%m-%d"),
            "value": round(float(row["value"]), 6),
            "netInflow": optional_number(flow_ten["netInflow"]),
            "flowRate": optional_number(flow_ten["flowRate"], 8),
            "flowScore10y": optional_number(flow_ten["flowScore"], 4),
            "flowScoreAll": optional_number(flow_full["flowScore"], 4),
            "state10y": flow_ten["state"],
            "stateAll": flow_full["state"],
            "trend10y": optional_number(ten["trend"]),
            "deviation10y": optional_number(ten["deviation"], 8),
            "score10y": optional_number(ten["score"], 4),
            "trendAll": optional_number(full["trend"]),
            "deviationAll": optional_number(full["deviation"], 8),
            "scoreAll": optional_number(full["score"], 4),
        })
    if not prices.empty:
        reversal = evaluate_reversals(rolling, prices)
        scored = rolling.dropna(subset=["score"])
        reversal["scoreStart"] = scored.iloc[0]["date"].strftime("%Y-%m-%d")
        reversal["scoreEnd"] = scored.iloc[-1]["date"].strftime("%Y-%m-%d")
        reversal["priceEnd"] = prices.iloc[-1]["date"].strftime("%Y-%m-%d")
        item["reversalCheck"] = reversal
    else:
        item.pop("reversalCheck", None)
    ready = item["percentile10y"] is not None and item["percentile"] is not None
    item["stale"] = not ready
    return item, ready


def update_previous_observation(item: dict, previous: dict) -> None:
    if not previous:
        return
    previous_as_of = previous.get("asOf")
    if previous_as_of and previous_as_of != item.get("asOf"):
        item["previousObservation"] = {
            "asOf": previous_as_of,
            "percentile10y": previous.get("percentile10y"),
            "metric": previous.get("metric"),
        }
    elif previous.get("previousObservation"):
        item["previousObservation"] = previous["previousObservation"]


def main():
    calibration = {
        "csi300": {"asOf": "2026-12-01", "value": 13.65, "percentile10y": 69.4},
        "sp500": {"asOf": "2026-11-30", "value": 22.67, "percentile10y": 24.3},
        "ndx100": {"asOf": "2026-11-30", "value": 25.61, "percentile10y": 15.9},
    }
    snapshot_path = ROOT / "data" / "valuation_snapshot.json"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    existing = {item["id"]: item for item in snapshot.get("indices", [])}
    report_path = ROOT / "data" / "update_report.json"
    failed_indices = set(json.loads(report_path.read_text(encoding="utf-8")).get("failedIndices", [])) if report_path.exists() else set()
    snapshot["schemaVersion"] = "3.0.0"
    snapshot["indices"] = []
    readiness = []

    for index_id, config in INDICES.items():
        if config.get("kind") == "greed":
            item, ready = build_greed_item(index_id, config, existing.get(index_id))
            ready = ready and index_id not in failed_indices
            item["stale"] = not ready
            readiness.append(ready)
            snapshot["indices"].append(item)
            continue
        item = existing.get(index_id, new_item(index_id, config))
        previous_item = dict(item)
        update_identity(item, config)
        fallback = calibration.get(index_id, {"asOf": None, "value": None, "percentile10y": None})
        history = load_history(index_id)
        latest, _, calculated = calculate_statistics(history, config["metric"])
        item["chartStats"] = calculate_chart_statistics(history, config["metric"])
        item["percentile"] = calculate_full_percentile(history)
        has_actual = latest is not None
        if has_actual:
            item["asOf"] = latest["date"].strftime("%Y-%m-%d")
            item["value"] = round(float(latest["value"]), 4)
            item["series"] = [
                {"date": row.date.strftime("%Y-%m-%d"), "value": float(row.value), "close": float(row.close)}
                for row in history.itertuples(index=False)
            ]
        else:
            item["asOf"] = fallback["asOf"]
            item["value"] = fallback["value"]
            item["series"] = []
        item["stale"] = not has_actual or index_id in failed_indices
        if calculated:
            item["stats"] = calculated["stats"]
            item["percentile10y"] = round(calculated["percentile"], 4)
        else:
            item["stats"] = dict(NULL_STATS)
            item["percentile10y"] = fallback["percentile10y"]
        update_previous_observation(item, previous_item)
        readiness.append(bool(calculated) and has_actual and index_id not in failed_indices)
        snapshot["indices"].append(item)

    complete = all(readiness)
    snapshot["status"] = "ready" if complete else "partial"
    snapshot["generatedAt"] = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")
    method_note = (
        "估值卡危险值=80%分位、机会值=20%分位；大A贪婪指数使用沪深月末融资余额，"
        "逐月仅用当时及更早数据拟合动态长期趋势，分数为相对趋势偏离度的所选窗口历史分位，不代表涨跌概率；"
        "净流入为余额差分，亢奋/退潮仅为固定规则的状态标签，反转统计仅为事后事件检查；辅助信息均不参与分数。"
    )
    snapshot["sourceNote"] = method_note if complete else method_note + " 当前仍有缺失、样本不足或过期项，未填造数值。"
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
        if item.get("kind") == "greed":
            print(
                f"{item['name']}: {len(item['series'])} months, asOf={item['asOf']}, "
                f"balance={item['value']}亿元, score10y={item['percentile10y']}, scoreAll={item['percentile']}"
            )
        else:
            print(
                f"{item['name']}: {len(item['series'])} rows, asOf={item['asOf']}, "
                f"{item['metric']}={item['value']}, percentile={item['percentile10y']}"
            )
    print(f"status={snapshot['status']}")


if __name__ == "__main__":
    main()
