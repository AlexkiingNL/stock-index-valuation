#!/usr/bin/env python3
"""Simple signal wording and fixed-rule event checks for the greed card."""

from __future__ import annotations

import numpy as np
import pandas as pd

from greed_history import _average_rank_percentile

HORIZONS = (3, 6, 12)


def score_label(score: float | None) -> str:
    if score is None or not np.isfinite(score):
        return "暂无判断"
    if score >= 80:
        return "极度贪婪"
    if score >= 60:
        return "偏贪婪"
    if score >= 40:
        return "中性"
    if score >= 20:
        return "偏恐惧"
    return "极度恐惧"


def _periods(values: pd.Series) -> pd.PeriodIndex:
    return pd.to_datetime(values, errors="coerce").dt.to_period("M")


def _entry_events(scores: pd.DataFrame, direction: str) -> list[pd.Period]:
    valid = scores.dropna(subset=["score"]).copy()
    valid["period"] = _periods(valid["date"])
    valid = valid.drop_duplicates("period", keep="last").sort_values("period")
    threshold = (lambda value: value >= 80) if direction == "high" else (lambda value: value < 20)
    events = []
    previous = None
    for row in valid.itertuples():
        current = bool(threshold(row.score))
        if previous is not None and current and not previous:
            events.append(row.period)
        previous = current
    return events


def load_market_prices(root) -> pd.DataFrame:
    frames = []
    for path in sorted((root / "data" / "raw" / "a_greed").glob("market_index*.csv")):
        frame = pd.read_csv(path)
        date_col = "date" if "date" in frame.columns else "trade_date"
        if date_col not in frame.columns or "close" not in frame.columns:
            continue
        frames.append(frame[[date_col, "close"]].rename(columns={date_col: "date"}))
    if not frames:
        return pd.DataFrame(columns=["date", "close"])
    prices = pd.concat(frames, ignore_index=True)
    prices["date"] = pd.to_datetime(prices["date"], errors="coerce")
    prices["close"] = pd.to_numeric(prices["close"], errors="coerce")
    return prices.dropna().drop_duplicates("date", keep="last").sort_values("date")


def add_flow_metrics(history: pd.DataFrame, rolling: bool) -> pd.DataFrame:
    """Monthly net financing entry, its rate, and a point-in-time historical percentile."""
    result = history.copy().sort_values("date").reset_index(drop=True)
    result["netInflow"] = result["value"].diff()
    result["flowRate"] = result["value"] / result["value"].shift(1) - 1
    scores: list[float | None] = []
    for index, row in result.iterrows():
        current = row["flowRate"]
        if not np.isfinite(current):
            scores.append(None)
            continue
        distribution = result.iloc[: index + 1]
        if rolling:
            distribution = distribution[distribution["date"] >= row["date"] - pd.DateOffset(years=10)]
        values = distribution["flowRate"].dropna().to_numpy(dtype=float)
        scores.append(_average_rank_percentile(values, float(current)))
    result["flowScore"] = pd.Series(scores, dtype=float)
    return result


def classify_flow_state(frame: pd.DataFrame, monthly_prices: pd.DataFrame) -> pd.DataFrame:
    """Separate late-stage financing euphoria from a subsequently confirmed flow contraction."""
    result = frame.copy().sort_values("date").reset_index(drop=True)
    prices = monthly_prices.copy()
    result["period"] = _periods(result["date"])
    prices["period"] = _periods(prices["date"])
    prices["close"] = pd.to_numeric(prices["close"], errors="coerce")
    prices = prices.dropna().drop_duplicates("period", keep="last").sort_values("period")
    result = result.merge(prices[["period", "close"]], on="period", how="left", validate="one_to_one")
    result["priceReturn1m"] = result["close"] / result["close"].shift(1) - 1
    result["priceReturn6m"] = result["close"] / result["close"].shift(6) - 1
    result["isEuphoria"] = (
        (result["score"] >= 80) & (result["flowScore"] >= 80) & (result["priceReturn6m"] > 0)
    ).fillna(False)
    recent_euphoria = (
        result["isEuphoria"].shift(1).fillna(False).rolling(12, min_periods=1).max().fillna(False).astype(bool)
    )
    result["isCooling"] = (
        recent_euphoria & (result["netInflow"] < 0) & (result["priceReturn1m"] < 0)
    ).fillna(False)
    previous_cooling = result["isCooling"].shift(1, fill_value=False).astype(bool)
    result["coolingEntry"] = result["isCooling"] & ~previous_cooling
    states = []
    for row in result.itertuples():
        if row.isEuphoria:
            states.append("亢奋：借钱追涨")
        elif row.isCooling:
            states.append("退潮：增量资金转负")
        elif np.isfinite(row.netInflow) and row.netInflow < 0:
            states.append("资金净流出")
        elif np.isfinite(row.netInflow) and row.netInflow > 0 and np.isfinite(row.priceReturn1m) and row.priceReturn1m > 0:
            states.append("升温：资金净流入")
        elif np.isfinite(row.netInflow) and row.netInflow > 0:
            states.append("资金净流入")
        else:
            states.append("增量持平")
    result["state"] = states
    return result


def evaluate_reversals(scores: pd.DataFrame, monthly_prices: pd.DataFrame) -> dict:
    """Ex-ante entries with non-overlapping forward-return windows per direction/horizon."""
    prices = monthly_prices.copy()
    prices["period"] = _periods(prices["date"])
    prices["close"] = pd.to_numeric(prices["close"], errors="coerce")
    prices = prices.dropna().drop_duplicates("period", keep="last").sort_values("period")
    close_by_period = dict(zip(prices["period"], prices["close"]))
    output = {"directions": {}, "priceName": "中证全指", "priceCode": "000985.CSI"}
    for direction in ("high", "low"):
        candidates = _entry_events(scores, direction)
        direction_result = {"entries": [str(period) for period in candidates], "horizons": {}}
        for horizon in HORIZONS:
            accepted = []
            last_accepted = None
            for period in candidates:
                if last_accepted is not None and period.ordinal - last_accepted.ordinal < horizon:
                    continue
                accepted.append(period)
                last_accepted = period
            outcomes = []
            pending = []
            for period in accepted:
                start = close_by_period.get(period)
                end = close_by_period.get(period + horizon)
                if start is None:
                    continue
                if end is None:
                    pending.append(str(period))
                    continue
                forward_return = float(end / start - 1)
                success = forward_return < 0 if direction == "high" else forward_return > 0
                outcomes.append({"period": str(period), "return": forward_return, "success": success})
            successes = sum(item["success"] for item in outcomes)
            direction_result["horizons"][str(horizon)] = {
                "events": len(outcomes),
                "successes": successes,
                "pending": pending,
                "medianReturn": float(np.median([item["return"] for item in outcomes])) if outcomes else None,
                "outcomes": outcomes,
            }
        output["directions"][direction] = direction_result
    return output
