#!/usr/bin/env python3
"""Monthly margin-balance history and point-in-time greed-score calculations."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

GREED_CODES = ("M0061606", "M0061610")
RAW_UNIT = "万元"
DISPLAY_UNIT = "亿元"
MIN_TRAIN_MONTHS = 36
MIN_SCORE_MONTHS = 36
ROLLING_MONTHS = 120


def day(value: str) -> dt.date:
    return dt.date.fromisoformat(value)


def completed_month_cutoff(value: dt.date) -> dt.date:
    """Only the previous calendar month is complete; never label a partial month as month-end."""
    return value.replace(day=1) - dt.timedelta(days=1)


def greed_windows(start: dt.date, end: dt.date):
    """Keep each two-market daily request below the provider's row truncation threshold."""
    current = start
    while current <= end:
        try:
            anniversary = current.replace(year=current.year + 4)
        except ValueError:
            anniversary = current.replace(year=current.year + 4, day=28)
        chunk_end = min(end, anniversary - dt.timedelta(days=1))
        yield current, chunk_end
        current = chunk_end + dt.timedelta(days=1)


def _parse_dates(values: pd.Series) -> pd.Series:
    compact = values.astype(str).str.replace("-", "", regex=False)
    return pd.to_datetime(compact, format="%Y%m%d", errors="coerce")


def normalize_greed_csv(path: Path) -> None:
    """Retain only functional fields and remove upstream metadata from repository content."""
    df = pd.read_csv(path)
    required = {"code", "date", "value", "unit"}
    if not required.issubset(df.columns):
        raise ValueError(f"融资余额文件缺少必要字段: {path}")
    normalized = df[["code", "date", "value", "unit"]].copy()
    normalized["date"] = _parse_dates(normalized["date"])
    normalized["value"] = pd.to_numeric(normalized["value"], errors="coerce")
    normalized = normalized.dropna().drop_duplicates(subset=["code", "date"], keep="last")
    normalized = normalized.sort_values(["date", "code"])
    if normalized.empty or set(normalized["code"]) != set(GREED_CODES):
        raise ValueError(f"融资余额文件未覆盖沪深两个市场: {path}")
    if set(normalized["unit"]) != {RAW_UNIT} or (normalized["value"] < 0).any():
        raise ValueError(f"融资余额单位或数值异常: {path}")
    normalized.assign(date=normalized["date"].dt.strftime("%Y-%m-%d")).to_csv(path, index=False)


def validate_greed_csv(path: Path) -> bool:
    df = pd.read_csv(path)
    if df.empty or list(df.columns) != ["code", "date", "value", "unit"]:
        raise ValueError(f"融资余额文件为空或字段未标准化: {path}")
    dates = _parse_dates(df["date"])
    values = pd.to_numeric(df["value"], errors="coerce")
    if dates.isna().any() or values.isna().any() or (values < 0).any():
        raise ValueError(f"融资余额日期或数值无法解析: {path}")
    if set(df["code"]) != set(GREED_CODES) or set(df["unit"]) != {RAW_UNIT}:
        raise ValueError(f"融资余额市场范围或单位异常: {path}")
    return True


def load_greed_history(root: Path, index_id: str, now: dt.date | None = None) -> pd.DataFrame:
    frames = []
    for path in sorted((root / "data" / "raw" / index_id).glob(f"{index_id}_*.csv")):
        validate_greed_csv(path)
        frame = pd.read_csv(path)
        frame["date"] = _parse_dates(frame["date"])
        frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
        frames.append(frame[["code", "date", "value"]])
    columns = ["date", "value"]
    if not frames:
        return pd.DataFrame(columns=columns)
    daily = pd.concat(frames, ignore_index=True)
    daily = daily.dropna().drop_duplicates(subset=["code", "date"], keep="last")
    cutoff = completed_month_cutoff(now or dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date())
    daily = daily[daily["date"].dt.date <= cutoff]
    wide = daily.pivot(index="date", columns="code", values="value").dropna()
    if wide.empty:
        return pd.DataFrame(columns=columns)
    combined = wide[list(GREED_CODES)].sum(axis=1) / 10000.0
    monthly = combined.rename("value").reset_index().sort_values("date")
    monthly = monthly.groupby(monthly["date"].dt.to_period("M"), as_index=False).tail(1)
    monthly = monthly[["date", "value"]].reset_index(drop=True)
    output = root / "data" / "history" / f"{index_id}.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    monthly.assign(date=monthly["date"].dt.strftime("%Y-%m-%d")).to_csv(output, index=False)
    return monthly


def _training_window(history: pd.DataFrame, index: int, rolling: bool) -> pd.DataFrame:
    train = history.iloc[: index + 1]
    if not rolling:
        return train
    current_date = history.iloc[index]["date"]
    return train[train["date"] >= current_date - pd.DateOffset(years=10)]


def _latest_trend(train: pd.DataFrame) -> float | None:
    if len(train) < MIN_TRAIN_MONTHS:
        return None
    month_number = train["date"].dt.year * 12 + train["date"].dt.month
    x = (month_number - month_number.iloc[0]).to_numpy(dtype=float)
    y = train["value"].to_numpy(dtype=float)
    design = np.column_stack([np.ones(len(x)), x])
    intercept, slope = np.linalg.lstsq(design, y, rcond=None)[0]
    fitted = float(intercept + slope * x[-1])
    return fitted if np.isfinite(fitted) and fitted > 0 else None


def _average_rank_percentile(values: np.ndarray, current: float) -> float | None:
    if len(values) < MIN_SCORE_MONTHS:
        return None
    less = int(np.sum(values < current))
    equal = int(np.sum(values == current))
    average_rank = less + (equal + 1) / 2
    return float((average_rank - 1) / (len(values) - 1) * 100)


def calculate_greed(history: pd.DataFrame, rolling: bool) -> pd.DataFrame:
    """Fit each month with data available at that time, then rank its relative deviation."""
    result = history.copy().reset_index(drop=True)
    trends: list[float | None] = []
    for index in range(len(result)):
        trends.append(_latest_trend(_training_window(result, index, rolling)))
    result["trend"] = pd.Series(trends, dtype=float)
    result["deviation"] = result["value"] / result["trend"] - 1
    scores: list[float | None] = []
    for index, row in result.iterrows():
        current = row["deviation"]
        if not np.isfinite(current):
            scores.append(None)
            continue
        distribution = _training_window(result, index, rolling)["deviation"].dropna().to_numpy(dtype=float)
        scores.append(_average_rank_percentile(distribution, float(current)))
    result["score"] = pd.Series(scores, dtype=float)
    return result
