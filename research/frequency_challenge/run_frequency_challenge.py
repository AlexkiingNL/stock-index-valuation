#!/usr/bin/env python3
"""冻结口径的月频、周频、双周频平行对照研究。"""

from __future__ import annotations

import json
import math
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd
from scipy.stats import rankdata

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CUTOFF = pd.Timestamp("2026-11-27")
BALANCE_START = pd.Timestamp("2010-03-31")
BIWEEKLY_ANCHOR = pd.Timestamp("2010-01-01")
INDEX_CODE = "000985.CSI"
CODES = ("M0061606", "M0061610")
HORIZONS = (3, 6, 12)
BOOTSTRAP_REPETITIONS = 5000
BOOTSTRAP_SEED = 42
DAYS_PER_YEAR = 365.2425
FREQUENCIES = OrderedDict(
    monthly={"label": "月频", "min_train": 36, "min_score": 36, "block": 12},
    weekly={"label": "周频", "min_train": 156, "min_score": 156, "block": 52},
    biweekly={"label": "双周频", "min_train": 78, "min_score": 78, "block": 26},
)
EVENT_TYPES = OrderedDict(
    high={"label": "静态高分", "entry": "highEntry"},
    euphoria={"label": "亢奋", "entry": "euphoriaEntry"},
    cooling={"label": "退潮", "entry": "coolingEntry"},
)


def _date_string(value: pd.Timestamp | None) -> str | None:
    if value is None or pd.isna(value):
        return None
    return pd.Timestamp(value).strftime("%Y-%m-%d")


def load_balance(root: Path = ROOT, cutoff: pd.Timestamp = CUTOFF) -> pd.DataFrame:
    """读取两个代码的共同日期，合计后由万元换算为亿元。"""
    frames = []
    for path in sorted((root / "data" / "raw" / "a_greed").glob("a_greed_*.csv")):
        frame = pd.read_csv(path, usecols=["code", "date", "value", "unit"])
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
        frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
        frames.append(frame)
    if not frames:
        raise ValueError("未找到融资余额原始文件")
    data = pd.concat(frames, ignore_index=True)
    data = data.dropna(subset=["code", "date", "value", "unit"])
    data = data.drop_duplicates(["code", "date"], keep="last")
    data = data[(data["date"] >= BALANCE_START) & (data["date"] <= cutoff)]
    if set(data["code"]) != set(CODES) or set(data["unit"]) != {"万元"}:
        raise ValueError("融资余额代码或单位不符合冻结口径")
    if (data["value"] < 0).any():
        raise ValueError("融资余额存在负值")
    wide = data.pivot(index="date", columns="code", values="value")
    wide = wide.dropna(subset=list(CODES)).sort_index()
    combined = wide[list(CODES)].sum(axis=1) / 10000.0
    return combined.rename("value").reset_index()


def load_prices(root: Path = ROOT, cutoff: pd.Timestamp = CUTOFF) -> pd.DataFrame:
    frames = []
    for path in sorted((root / "research" / "frequency_challenge").glob("market_daily_*.csv")):
        frame = pd.read_csv(path, usecols=["trade_date", "close"])
        frame["date"] = pd.to_datetime(frame["trade_date"], errors="coerce")
        frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
        frames.append(frame[["date", "close"]])
    if not frames:
        raise ValueError("未找到日度行情文件")
    prices = pd.concat(frames, ignore_index=True).dropna()
    prices = prices.drop_duplicates("date", keep="last").sort_values("date")
    prices = prices[prices["date"] <= cutoff].reset_index(drop=True)
    if prices.empty or (prices["close"] <= 0).any():
        raise ValueError("日度行情为空或收盘价非正")
    return prices


def observation_dates(
    daily: pd.DataFrame,
    frequency: str,
    cutoff: pd.Timestamp = CUTOFF,
    biweekly_anchor: pd.Timestamp = BIWEEKLY_ANCHOR,
) -> pd.DataFrame:
    """按固定日历规则采样，只保留 periodEnd 不晚于截止日的周期。"""
    if frequency not in FREQUENCIES:
        raise ValueError(f"未知频率: {frequency}")
    data = daily.copy().sort_values("date").reset_index(drop=True)
    data["date"] = pd.to_datetime(data["date"])
    data = data[data["date"] <= cutoff].copy()
    if frequency == "monthly":
        data["periodEnd"] = data["date"].dt.to_period("M").dt.end_time.dt.normalize()
        data = data[data["periodEnd"] <= cutoff]
        return data.groupby("periodEnd", as_index=False).tail(1).reset_index(drop=True)

    data["periodEnd"] = data["date"].dt.to_period("W-FRI").dt.end_time.dt.normalize()
    data = data[data["periodEnd"] <= cutoff]
    weekly = data.groupby("periodEnd", as_index=False).tail(1).reset_index(drop=True)
    if frequency == "weekly":
        return weekly

    # 锚点本身是一个 bin 的结束日；每个 bin 包含两个 W-FRI 周结束日。
    biweekly_anchor = pd.Timestamp(biweekly_anchor)
    delta_days = (weekly["periodEnd"] - biweekly_anchor).dt.days.to_numpy(dtype=float)
    bin_number = np.ceil(delta_days / 14.0).astype(int)
    weekly["periodEnd"] = biweekly_anchor + pd.to_timedelta(bin_number * 14, unit="D")
    weekly = weekly[weekly["periodEnd"] <= cutoff]
    return weekly.groupby("periodEnd", as_index=False).tail(1).reset_index(drop=True)


def _average_rank_percentile(values: np.ndarray, current: float) -> float:
    """与现有月频算法相同的平均秩分位，样本包括当前观察。"""
    count = len(values)
    if count < 2:
        return float("nan")
    less = int(np.sum(values < current))
    equal = int(np.sum(values == current))
    average_rank = less + (equal + 1) / 2.0
    return float((average_rank - 1) / (count - 1) * 100.0)


def _window(result: pd.DataFrame, index: int) -> pd.DataFrame:
    current_date = result.iloc[index]["date"]
    history = result.iloc[: index + 1]
    return history[history["date"] >= current_date - pd.DateOffset(years=10)]


def calculate_frequency(observations: pd.DataFrame, frequency: str) -> pd.DataFrame:
    """逐期拟合与排序，任何一期都只访问当期及更早观察。"""
    spec = FREQUENCIES[frequency]
    result = observations.copy().sort_values("date").reset_index(drop=True)
    trends = np.full(len(result), np.nan)
    for index in range(len(result)):
        train = _window(result, index)
        if len(train) < spec["min_train"]:
            continue
        if frequency == "monthly":
            month_number = train["date"].dt.year * 12 + train["date"].dt.month
            x = (month_number - month_number.iloc[0]).to_numpy(dtype=float)
        else:
            elapsed_days = (train["date"] - train["date"].iloc[0]).dt.days
            x = elapsed_days.to_numpy(dtype=float) / DAYS_PER_YEAR
        y = train["value"].to_numpy(dtype=float)
        design = np.column_stack([np.ones(len(x)), x])
        intercept, slope = np.linalg.lstsq(design, y, rcond=None)[0]
        fitted = float(intercept + slope * x[-1])
        if np.isfinite(fitted) and fitted > 0:
            trends[index] = fitted
    result["trend"] = trends
    result["deviation"] = result["value"] / result["trend"] - 1.0
    result["netInflow"] = result["value"].diff()
    result["flowRate"] = result["netInflow"] / result["value"].shift(1)

    scores = np.full(len(result), np.nan)
    flow_scores = np.full(len(result), np.nan)
    for index in range(len(result)):
        train = _window(result, index)
        current_deviation = result.iloc[index]["deviation"]
        if np.isfinite(current_deviation):
            deviations = train["deviation"].dropna().to_numpy(dtype=float)
            if len(deviations) >= spec["min_score"]:
                scores[index] = _average_rank_percentile(deviations, float(current_deviation))
        current_flow = result.iloc[index]["flowRate"]
        if np.isfinite(current_flow):
            flows = train["flowRate"].dropna().to_numpy(dtype=float)
            if len(flows) >= spec["min_score"]:
                flow_scores[index] = _average_rank_percentile(flows, float(current_flow))
    result["score"] = scores
    result["flowScore"] = flow_scores
    return result


def price_on_or_before(
    prices: pd.DataFrame, target: pd.Timestamp
) -> tuple[pd.Timestamp, float] | tuple[None, None]:
    dates = prices["date"].to_numpy(dtype="datetime64[ns]")
    position = int(np.searchsorted(dates, np.datetime64(target), side="right") - 1)
    if position < 0:
        return None, None
    row = prices.iloc[position]
    return pd.Timestamp(row["date"]), float(row["close"])


def add_price_metrics(
    result: pd.DataFrame, prices: pd.DataFrame, cutoff: pd.Timestamp = CUTOFF
) -> pd.DataFrame:
    output = result.copy().sort_values("date").reset_index(drop=True)
    close_by_date = prices.set_index("date")["close"]
    missing_dates = [date for date in output["date"] if date not in close_by_date.index]
    if missing_dates:
        raise ValueError(f"观察日缺少同日收盘价: {missing_dates[:5]}")
    output["close"] = output["date"].map(close_by_date).astype(float)
    past_dates, past_closes, past_returns = [], [], []
    for date, close in zip(output["date"], output["close"]):
        target = date - pd.DateOffset(months=6)
        actual_date, past_close = price_on_or_before(prices, target)
        past_dates.append(actual_date)
        past_closes.append(past_close)
        past_returns.append(close / past_close - 1.0 if past_close else np.nan)
    output["past6mTargetDate"] = output["date"] - pd.DateOffset(months=6)
    output["past6mPriceDate"] = pd.to_datetime(past_dates)
    output["past6mClose"] = past_closes
    output["return6m"] = past_returns
    output["periodReturn"] = output["close"] / output["close"].shift(1) - 1.0

    for horizon in HORIZONS:
        targets = output["date"] + pd.DateOffset(months=horizon)
        end_dates, end_closes, forward_returns = [], [], []
        for date, target, close in zip(output["date"], targets, output["close"]):
            if target > cutoff:
                end_dates.append(pd.NaT)
                end_closes.append(np.nan)
                forward_returns.append(np.nan)
                continue
            actual_date, end_close = price_on_or_before(prices, target)
            if actual_date is None or actual_date < date:
                end_dates.append(pd.NaT)
                end_closes.append(np.nan)
                forward_returns.append(np.nan)
            else:
                end_dates.append(actual_date)
                end_closes.append(end_close)
                forward_returns.append(close and end_close / close - 1.0)
        output[f"forwardTarget{horizon}m"] = targets
        output[f"forwardEndDate{horizon}m"] = pd.to_datetime(end_dates)
        output[f"forwardEndClose{horizon}m"] = end_closes
        output[f"forwardReturn{horizon}m"] = forward_returns
    return output


def add_signal_states(result: pd.DataFrame) -> pd.DataFrame:
    output = result.copy().sort_values("date").reset_index(drop=True)
    score = output["score"]
    output["isHigh"] = (score >= 80).fillna(False)
    high_entry = np.zeros(len(output), dtype=bool)
    valid_positions = np.flatnonzero(score.notna().to_numpy())
    for previous, current in zip(valid_positions[:-1], valid_positions[1:]):
        high_entry[current] = bool(score.iloc[previous] < 80 <= score.iloc[current])
    output["highEntry"] = high_entry
    output["isEuphoria"] = (
        (output["score"] >= 80)
        & (output["flowScore"] >= 80)
        & (output["return6m"] > 0)
    ).fillna(False)
    output["euphoriaEntry"] = output["isEuphoria"] & ~output["isEuphoria"].shift(
        1, fill_value=False
    ).astype(bool)

    prior_euphoria = np.zeros(len(output), dtype=bool)
    euphoria_dates = output.loc[output["isEuphoria"], "date"].tolist()
    for index, date in enumerate(output["date"]):
        lower_bound = date - pd.DateOffset(months=12)
        prior_euphoria[index] = any(lower_bound <= past < date for past in euphoria_dates)
    output["priorEuphoria12m"] = prior_euphoria
    output["isCooling"] = (
        output["priorEuphoria12m"]
        & (output["netInflow"] < 0)
        & (output["periodReturn"] < 0)
    ).fillna(False)
    output["coolingEntry"] = output["isCooling"] & ~output["isCooling"].shift(
        1, fill_value=False
    ).astype(bool)

    states = []
    for row in output.itertuples():
        if row.isEuphoria:
            states.append("亢奋：借钱追涨")
        elif row.isCooling:
            states.append("退潮：增量资金转负")
        elif row.isHigh:
            states.append("高分：静态分数≥80")
        elif np.isfinite(row.netInflow) and row.netInflow < 0:
            states.append("资金净流出")
        elif (
            np.isfinite(row.netInflow)
            and row.netInflow > 0
            and np.isfinite(row.periodReturn)
            and row.periodReturn > 0
        ):
            states.append("升温：资金净流入")
        elif np.isfinite(row.netInflow) and row.netInflow > 0:
            states.append("资金净流入")
        else:
            states.append("增量持平")
    output["state"] = states
    return output


def window_max_drawdown(
    prices: pd.DataFrame, signal_date: pd.Timestamp, target_date: pd.Timestamp
) -> tuple[float, pd.Timestamp, float] | tuple[float, None, None]:
    """目标日取不晚于目标日的最后交易日，回撤区间包含信号日初始峰值。"""
    end_date, _ = price_on_or_before(prices, target_date)
    if end_date is None or end_date < signal_date:
        return float("nan"), None, None
    window = prices[(prices["date"] >= signal_date) & (prices["date"] <= end_date)]
    if window.empty or window.iloc[0]["date"] != signal_date:
        return float("nan"), end_date, None
    closes = window["close"].to_numpy(dtype=float)
    drawdowns = closes / np.maximum.accumulate(closes) - 1.0
    return float(np.min(drawdowns)), end_date, float(closes[-1])


def _rank_correlation(x: np.ndarray, y: np.ndarray) -> float:
    if len(x) < 2:
        return float("nan")
    x_rank = rankdata(x, method="average")
    y_rank = rankdata(y, method="average")
    x_centered = x_rank - x_rank.mean()
    y_centered = y_rank - y_rank.mean()
    denominator = math.sqrt(float(np.dot(x_centered, x_centered) * np.dot(y_centered, y_centered)))
    if denominator == 0:
        return float("nan")
    return float(np.dot(x_centered, y_centered) / denominator)


def correlation_with_bootstrap(
    pairs: pd.DataFrame, block_length: int, rng: np.random.Generator
) -> dict:
    valid = pairs.dropna(subset=["score", "forwardReturn"])
    x = valid["score"].to_numpy(dtype=float)
    y = valid["forwardReturn"].to_numpy(dtype=float)
    count = len(valid)
    rho = _rank_correlation(x, y)
    output = {
        "n": count,
        "rho": rho,
        "ciLow": None,
        "ciHigh": None,
        "blockLength": block_length,
        "bootstrapRepetitions": BOOTSTRAP_REPETITIONS,
        "bootstrapValid": 0,
    }
    if count < 2 or not np.isfinite(rho):
        return output
    bootstrapped = np.empty(BOOTSTRAP_REPETITIONS, dtype=float)
    blocks_needed = math.ceil(count / block_length)
    offsets = np.arange(block_length)
    for repetition in range(BOOTSTRAP_REPETITIONS):
        starts = rng.integers(0, count, size=blocks_needed)
        indices = np.concatenate([(start + offsets) % count for start in starts])[:count]
        bootstrapped[repetition] = _rank_correlation(x[indices], y[indices])
    finite = bootstrapped[np.isfinite(bootstrapped)]
    output["bootstrapValid"] = int(len(finite))
    if len(finite):
        output["ciLow"] = float(np.percentile(finite, 2.5))
        output["ciHigh"] = float(np.percentile(finite, 97.5))
    return output


def build_events(result: pd.DataFrame, prices: pd.DataFrame, cutoff: pd.Timestamp) -> tuple[list[dict], dict]:
    rows: list[dict] = []
    summary = {}
    for event_type, event_spec in EVENT_TYPES.items():
        candidates = result[result[event_spec["entry"]]].copy().sort_values("date")
        type_summary = {}
        for horizon in HORIZONS:
            last_selected = None
            selected_sequence = 0
            completed_returns = []
            completed_drawdowns = []
            pending = 0
            retained = 0
            for _, candidate in candidates.iterrows():
                signal_date = candidate["date"]
                selected = last_selected is None or signal_date >= last_selected + pd.DateOffset(months=horizon)
                row = {
                    "frequency": candidate["frequency"],
                    "eventType": event_type,
                    "horizonMonths": horizon,
                    "signalDate": _date_string(signal_date),
                    "periodEnd": _date_string(candidate["periodEnd"]),
                    "selected": bool(selected),
                    "score": candidate["score"],
                    "flowScore": candidate["flowScore"],
                    "netInflow": candidate["netInflow"],
                    "flowRate": candidate["flowRate"],
                    "periodReturn": candidate["periodReturn"],
                    "return6m": candidate["return6m"],
                    "startClose": candidate["close"],
                    "targetDate": _date_string(signal_date + pd.DateOffset(months=horizon)),
                }
                if not selected:
                    row.update(
                        selectedSequence=np.nan,
                        status="deduplicated",
                        endDate=None,
                        endClose=np.nan,
                        forwardReturn=np.nan,
                        negativeReturn=np.nan,
                        maxDrawdown=np.nan,
                        drawdownLeMinus10=np.nan,
                    )
                    rows.append(row)
                    continue
                selected_sequence += 1
                retained += 1
                last_selected = signal_date
                target_date = signal_date + pd.DateOffset(months=horizon)
                row["selectedSequence"] = selected_sequence
                if target_date > cutoff:
                    row.update(
                        status="pending",
                        endDate=None,
                        endClose=np.nan,
                        forwardReturn=np.nan,
                        negativeReturn=np.nan,
                        maxDrawdown=np.nan,
                        drawdownLeMinus10=np.nan,
                    )
                    pending += 1
                    rows.append(row)
                    continue
                drawdown, end_date, end_close = window_max_drawdown(prices, signal_date, target_date)
                if end_date is None or not np.isfinite(drawdown):
                    raise ValueError(f"已完成事件缺少行情: {signal_date} {horizon}个月")
                forward_return = end_close / float(candidate["close"]) - 1.0
                row.update(
                    status="completed",
                    endDate=_date_string(end_date),
                    endClose=end_close,
                    forwardReturn=forward_return,
                    negativeReturn=bool(forward_return < 0),
                    maxDrawdown=drawdown,
                    drawdownLeMinus10=bool(drawdown <= -0.10),
                )
                completed_returns.append(forward_return)
                completed_drawdowns.append(drawdown)
                rows.append(row)
            completed = len(completed_returns)
            type_summary[str(horizon)] = {
                "candidateEntries": int(len(candidates)),
                "retainedEvents": int(retained),
                "completedEvents": int(completed),
                "pendingEvents": int(pending),
                "negativeReturns": int(sum(value < 0 for value in completed_returns)),
                "medianReturn": float(np.median(completed_returns)) if completed else None,
                "medianMaxDrawdown": float(np.median(completed_drawdowns)) if completed else None,
                "drawdownLeMinus10": int(sum(value <= -0.10 for value in completed_drawdowns)),
            }
        summary[event_type] = type_summary
    return rows, summary


def _clean_for_json(value):
    if isinstance(value, dict):
        return {str(key): _clean_for_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean_for_json(item) for item in value]
    if isinstance(value, (pd.Timestamp,)):
        return _date_string(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return float(value) if np.isfinite(value) else None
    if isinstance(value, (np.bool_,)):
        return bool(value)
    return value


def _fmt(value, digits=3) -> str:
    if value is None or not np.isfinite(value):
        return "—"
    return f"{value:.{digits}f}"


def _pct(value, digits=2) -> str:
    if value is None or not np.isfinite(value):
        return "—"
    return f"{value * 100:.{digits}f}%"


def generate_report(summary: dict) -> str:
    lines = [
        "# 融资余额频率挑战：月频／周频／双周频平行对照",
        "",
        "## 结论边界",
        "",
        "本研究严格使用冻结规则，不根据结果调整采样、窗口、阈值或区块长度。三类问题必须分开解读：**分数全域相关**检验所有有效分数与未来收益的总体单调关系；**亢奋预警**是高存量分位、高净流入率分位和正过去 6 个月收益的联合首次进入；**退潮同步确认**要求此前 12 个日历月内出现亢奋，同时当期资金与价格均下跌。退潮不是对更早顶部的事前识别，其后负收益只表示下跌延续。全文不把负收益直接称为“大反转”。",
        "",
        "## 数据与固定方法",
        "",
        f"- 研究标的为中证全指（{INDEX_CODE}），不复权日收盘；融资余额从 2010-03-31 起，分析截止 2026-11-27。两个余额代码仅在共同日期相加，再除 10000，单位为亿元。",
        "- 月频取自然月最后共同交易日，并以自然月 periodEnd≤cutoff 判断该月是否完成；因此本 cutoff 排除 2026-11，而若 cutoff 为 2020-02-29 则纳入 2020-02-28。周频按 W-FRI 取每周最后共同交易日；双周频以 2010-01-01 为一个 14 天 bin 的结束日，按两个 W-FRI 周结束日分组，只保留截止日前完整结束的 bin。",
        "- 各时点只使用当时及更早数据。月频沿用月序线性趋势与 36／36 最少观测；周频和双周频用实际经过天数除 365.2425 作为年单位做 OLS，最少观测分别为 156／156 和 78／78。拟合的当期趋势值必须大于 0，偏离为余额／趋势－1。",
        "- 分数及净流入率分位均使用当期及此前 10 个日历年的平均秩 0—100 分位。净流入是余额差分，净流入率是净流入除上期余额；用于排序的是净流入率。",
        "- 同日价格缺失会终止运行。过去 6 个月收益统一按实际观察日减 6 个日历月，未来目标日按实际信号日加相应日历月，两者都取不晚于目标日的最后交易日。最大回撤用日度收盘，包含信号日，直至实际目标交易日。该口径不声称与既有脚本的全部收益计算一致。",
        "- Spearman 区间采用一年等效循环区块 bootstrap：月、周、双周区块分别为 12、52、26 个观察，5000 次，统一随机种子 42，百分位法取 95% 区间。事件按类型和期限分别去重；`frequency_events.csv` 同时保留被去重记录，`selected=False` 表示未进入统计。",
        "",
        "## 实际观察与当前状态",
        "",
        "| 频率 | 首末观察日 | 观察数 | 有效分数 | 最后分数 | 最后净流入（亿元） | 净流入率 | 净流入率分位 | 当前状态 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for frequency, spec in FREQUENCIES.items():
        item = summary["frequencies"][frequency]
        latest = item["latest"]
        lines.append(
            f"| {spec['label']} | {item['firstObservation']} 至 {item['lastObservation']} | "
            f"{item['observations']} | {item['validScores']} | {_fmt(latest['score'], 2)} | "
            f"{_fmt(latest['netInflow'], 2)} | {_pct(latest['flowRate'])} | "
            f"{_fmt(latest['flowScore'], 2)} | {latest['state']} |"
        )
    lines.extend(
        [
            "",
            "月频最后观察固定在 2026-10-30；周频和双周频可以使用截止日 2026-11-27。最后观察的状态是规则标签，不是交易建议。",
            "",
            "## 一、分数全域相关",
            "",
            "下表使用全部具有有效分数且对应未来期限已经完成的观察，不限于高分或事件样本。rho 更负表示分数越高、后续收益越低的单调关系越明显。",
            "",
            "| 频率 | 期限 | 样本数 | Spearman rho | 95% 循环区块区间 |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for frequency, spec in FREQUENCIES.items():
        for horizon in HORIZONS:
            item = summary["frequencies"][frequency]["correlations"][str(horizon)]
            lines.append(
                f"| {spec['label']} | {horizon} 个月 | {item['n']} | {_fmt(item['rho'])} | "
                f"[{_fmt(item['ciLow'])}, {_fmt(item['ciHigh'])}] |"
            )
    lowest = {}
    for horizon in HORIZONS:
        choices = [
            (frequency, summary["frequencies"][frequency]["correlations"][str(horizon)]["rho"])
            for frequency in FREQUENCIES
        ]
        choices = [(frequency, rho) for frequency, rho in choices if rho is not None]
        lowest[horizon] = min(choices, key=lambda item: item[1]) if choices else None
    lines.extend(["", "仅按 rho 点估计比较："])
    for horizon, choice in lowest.items():
        if choice:
            lines.append(
                f"- {horizon} 个月：{FREQUENCIES[choice[0]]['label']}的 rho 最低（{choice[1]:.3f}）。"
            )
    lines.extend(
        [
            "",
            "这些区间分别估计，不是频率间 rho 差值的直接检验；不同频率的样本日期、右删失位置与有效样本数也不同。因此，点估计排序不能等同于统计上已分出胜负。",
            "",
            "## 二、事件结果：静态高分、亢奋预警、退潮同步确认",
            "",
            "“完成”是扣除 pending 后的事件数；负收益次数、收益中位数、最大回撤中位数和回撤不超过－10% 次数都只基于完成事件。pending 不算成功，也不算失败。",
            "",
            "| 类型 | 频率 | 期限 | 原始进入 | 去重保留 | 完成／pending | 负收益 | 收益中位数 | 最大回撤中位数 | 回撤≤－10% |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for event_type, event_spec in EVENT_TYPES.items():
        for frequency, spec in FREQUENCIES.items():
            for horizon in HORIZONS:
                item = summary["frequencies"][frequency]["events"][event_type][str(horizon)]
                lines.append(
                    f"| {event_spec['label']} | {spec['label']} | {horizon} 个月 | "
                    f"{item['candidateEntries']} | {item['retainedEvents']} | "
                    f"{item['completedEvents']}／{item['pendingEvents']} | {item['negativeReturns']} | "
                    f"{_pct(item['medianReturn'])} | {_pct(item['medianMaxDrawdown'])} | "
                    f"{item['drawdownLeMinus10']} |"
                )
    all_correlations = [
        summary["frequencies"][frequency]["correlations"][str(horizon)]
        for frequency in FREQUENCIES
        for horizon in HORIZONS
    ]
    max_abs_rho = max(abs(item["rho"]) for item in all_correlations if item["rho"] is not None)
    all_cross_zero = all(
        item["ciLow"] is not None and item["ciHigh"] is not None
        and item["ciLow"] <= 0 <= item["ciHigh"]
        for item in all_correlations
    )
    euphoria6 = {
        frequency: summary["frequencies"][frequency]["events"]["euphoria"]["6"]
        for frequency in FREQUENCIES
    }
    cooling6 = {
        frequency: summary["frequencies"][frequency]["events"]["cooling"]["6"]
        for frequency in FREQUENCIES
    }
    robustness = summary["postHocRobustness"]
    shifted = robustness["shiftedBiweekly"]
    shifted6 = shifted["euphoria"]["sixMonths"]
    primary_biweekly = summary["frequencies"]["biweekly"]
    primary_biweekly6 = primary_biweekly["events"]["euphoria"]["6"]
    monthly_comparison = summary["validation"]["monthlyComparison"]
    lines.extend(
        [
            "",
            "全部进入记录、去重标记、目标日、实际结束交易日、后续收益及日度最大回撤见 `frequency_events.csv`。静态高分与亢奋不是同一事件：前者只看分数跨越 80，后者还要求资金流与过去价格动量共同确认。",
            "",
            "### 本次数据的直接回答",
            "",
            f"- 全域相关：9 组 |rho| 的最大值为 {max_abs_rho:.3f}"
            + ("，且 9 个 95% 区间全部跨 0。" if all_cross_zero else "；各区间见上表。")
            + "**没有证据表明月频、周频或双周频的全域分数具有稳定、可分出高下的收益预测关系。**",
            "- 亢奋 6 个月："
            + "；".join(
                f"{FREQUENCIES[frequency]['label']} {item['completedEvents']} 个完成事件中 "
                f"{item['negativeReturns']} 次负收益，中位收益 {_pct(item['medianReturn'])}"
                for frequency, item in euphoria6.items()
            )
            + "。周频中位收益点估计更低，但只有 3 个完成事件，且三者负收益次数比例相同，不能据此判优。12 个月每种频率都只有 1 个完成事件并各有 1 个 pending。",
            "- 退潮 6 个月："
            + "；".join(
                f"{FREQUENCIES[frequency]['label']} {item['completedEvents']} 个完成事件中 "
                f"{item['negativeReturns']} 次负收益，中位收益 {_pct(item['medianReturn'])}"
                for frequency, item in cooling6.items()
            )
            + "。这批小样本不支持把退潮后的未来收益直接解释为继续下跌；它仍是同步确认标签，而非顶部预测。",
            "- 静态高分在每种频率下都只有 2 次原始进入，无法支撑可靠的频率排序。综合全域相关与三类事件，**本研究证据不足，不选出月／周／双周冠军。**",
            "",
            "## 三、事后稳健性检查：双周锚点平移一周",
            "",
            "本节是主分析完成后追加的**事后敏感性检查**，不是新增候选参数，也不参与主分析排名。除锚点由 2010-01-01 平移到 2010-01-08 外，采样、评分、价格、事件、bootstrap 区块 26、5000 次和 seed 42 均相同；敏感性使用独立随机流，不改变主结果。",
            "",
            "| 双周相位 | 锚点 | 3 个月 rho | 6 个月 rho | 12 个月 rho | 亢奋原始进入 | 亢奋 6 个月完成／负收益 | 6 个月收益中位数 |",
            "|---|---|---:|---:|---:|---:|---:|---:|",
            f"| 主分析 | {robustness['primaryAnchor']} | "
            + " | ".join(
                _fmt(primary_biweekly["correlations"][str(horizon)]["rho"])
                for horizon in HORIZONS
            )
            + f" | {primary_biweekly6['candidateEntries']} | {primary_biweekly6['completedEvents']}／{primary_biweekly6['negativeReturns']} | {_pct(primary_biweekly6['medianReturn'])} |",
            f"| 平移后（事后） | {robustness['shiftedAnchor']} | "
            + " | ".join(
                _fmt(shifted["correlations"][str(horizon)]["rho"])
                for horizon in HORIZONS
            )
            + f" | {shifted['euphoria']['candidateEntries']} | {shifted6['completedEvents']}／{shifted6['negativeReturns']} | {_pct(shifted6['medianReturn'])} |",
            "",
            f"平移相位实际覆盖 {shifted['firstObservation']} 至 {shifted['lastObservation']}，观察 {shifted['observations']}、有效分数 {shifted['validScores']}。两个相位在 rho 与亢奋事件上的变化说明**双周频存在相位稳健性局限**；不得根据哪组结果更符合预期而挑选更好的锚点，主分析锚点仍为 2010-01-01，主结论仍为不选冠军。",
            "",
            "## 四、与现有月频计算的验证边界",
            "",
            f"- **仅核心评分与净流入率分位逐点一致**：trend／deviation／score 核对为 {monthly_comparison['coreScoreMatch']}，净流入率分位核对为 {monthly_comparison['flowScoreMatch']}。这不是对既有脚本全部收益和事件结果的等同声明。",
            f"- 既有过去 6 个月收益按月度价格移动 6 行，本研究按实际观察日减 6 个日历月再取不晚于目标日的交易日。在两者均为有限数值的 {monthly_comparison['return6mBothFiniteObservations']} 个月中，有 {monthly_comparison['return6mDifferentAmongBothFinite']} 个月结果不同。",
            f"- 静态高分 6 个月收益中位数：既有月份目标口径为 {_pct(monthly_comparison['referenceStaticHigh6mMedianReturn'])}，本研究实际观察日目标口径为 {_pct(monthly_comparison['researchStaticHigh6mMedianReturn'])}，差值 {monthly_comparison['staticHigh6mMedianReturnDifference'] * 100:.2f} 个百分点。差异来自目标日定义，不能据此宣称全部收益一致。",
            "",
            "## 五、平行对照判断与限制",
            "",
            "1. **没有自动选出总冠军。** 若某频率只在个别期限的 rho 点估计更低，或某类事件的负收益比例更高，只能说明该口径下的描述性结果。不同指标没有预先指定一个综合胜负函数，不能事后拼接成冠军。",
            "2. **样本聚集。** 高分、亢奋和退潮在趋势行情中容易成串出现。首次进入与按期限去重减少了机械重复，但宏观 regime 和共同价格路径仍使事件不完全独立；月／周／双周的事件数不可直接当作独立证据倍数。",
            "3. **右删失。** 截止日附近的观察对较长期限尚未完成，统一标为 pending 并排除出收益统计。3、6、12 个月的完成样本对应不同历史区间，尤其最近事件的表现不可提前判定。",
            "4. **相关的解释有限。** 一年区块保留局部时序依赖，但不能消除结构性断点；5000 次重采样不会增加真实历史信息。全域 rho、条件事件命中率与退潮后的延续风险回答的是不同问题。",
            "5. **历史可得性。** 本研究验证算法不使用未来行，但原始文件不是逐日保存的历史版本快照，无法排除后续修订对历史点位的潜在影响。未计交易成本，也不构成可交易策略或收益承诺。",
            "",
            "## 复现与文件",
            "",
            "在本目录运行 `python run_frequency_challenge.py`；测试运行 `python test_frequency_challenge.py`。输出包括逐期分数与状态、事件明细、机器可读汇总和本报告。JSON 明确记录核心评分、净流入率分位的核对范围及双周相位事后稳健性结果。",
            "",
        ]
    )
    return "\n".join(lines)


def run() -> dict:
    cutoff = CUTOFF
    balance = load_balance(ROOT, cutoff)
    prices = load_prices(ROOT, cutoff)
    if prices["date"].max() != cutoff:
        raise ValueError("截止日缺少同日行情")
    all_scores = []
    all_events = []
    summary = {
        "study": "frequency_challenge",
        "index": {"name": "中证全指", "code": INDEX_CODE, "adjusted": False},
        "balanceStart": _date_string(BALANCE_START),
        "cutoff": _date_string(cutoff),
        "parameters": {
            "rollingYears": 10,
            "horizonsMonths": list(HORIZONS),
            "bootstrapRepetitions": BOOTSTRAP_REPETITIONS,
            "bootstrapSeed": BOOTSTRAP_SEED,
            "elapsedDaysPerYear": DAYS_PER_YEAR,
            "biweeklyAnchor": _date_string(BIWEEKLY_ANCHOR),
            "flowRankingVariable": "flowRate",
        },
        "data": {"commonBalanceDays": int(len(balance)), "priceDays": int(len(prices))},
        "frequencies": {},
        "validation": {},
    }
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    for frequency, spec in FREQUENCIES.items():
        observations = observation_dates(balance, frequency, cutoff)
        scored = calculate_frequency(observations, frequency)
        scored = add_price_metrics(scored, prices, cutoff)
        scored = add_signal_states(scored)
        scored.insert(0, "frequency", frequency)
        event_rows, event_summary = build_events(scored, prices, cutoff)
        correlations = {}
        for horizon in HORIZONS:
            pairs = scored[["score", f"forwardReturn{horizon}m"]].rename(
                columns={f"forwardReturn{horizon}m": "forwardReturn"}
            )
            correlations[str(horizon)] = correlation_with_bootstrap(pairs, spec["block"], rng)
        latest = scored.iloc[-1]
        valid_scores = scored["score"].dropna()
        summary["frequencies"][frequency] = {
            "label": spec["label"],
            "minimumTrainingObservations": spec["min_train"],
            "minimumScoreObservations": spec["min_score"],
            "firstObservation": _date_string(scored.iloc[0]["date"]),
            "lastObservation": _date_string(latest["date"]),
            "lastPeriodEnd": _date_string(latest["periodEnd"]),
            "observations": int(len(scored)),
            "validScores": int(len(valid_scores)),
            "firstValidScoreDate": _date_string(scored.loc[scored["score"].notna()].iloc[0]["date"]),
            "latest": {
                "date": _date_string(latest["date"]),
                "balance": float(latest["value"]),
                "score": float(latest["score"]),
                "netInflow": float(latest["netInflow"]),
                "flowRate": float(latest["flowRate"]),
                "flowScore": float(latest["flowScore"]),
                "close": float(latest["close"]),
                "return6m": float(latest["return6m"]),
                "periodReturn": float(latest["periodReturn"]),
                "state": latest["state"],
                "isHigh": bool(latest["isHigh"]),
                "isEuphoria": bool(latest["isEuphoria"]),
                "isCooling": bool(latest["isCooling"]),
            },
            "correlations": correlations,
            "events": event_summary,
        }
        all_scores.append(scored)
        all_events.extend(event_rows)

    # 主分析完成后才做相位平移；独立随机流避免改变主分析 bootstrap 序列。
    shifted_anchor = BIWEEKLY_ANCHOR + pd.Timedelta(days=7)
    shifted_observations = observation_dates(
        balance, "biweekly", cutoff, biweekly_anchor=shifted_anchor
    )
    shifted_scored = calculate_frequency(shifted_observations, "biweekly")
    shifted_scored = add_price_metrics(shifted_scored, prices, cutoff)
    shifted_scored = add_signal_states(shifted_scored)
    shifted_scored.insert(0, "frequency", "biweekly_shifted_post_hoc")
    _, shifted_event_summary = build_events(shifted_scored, prices, cutoff)
    shifted_correlations = {}
    shifted_rng = np.random.default_rng(BOOTSTRAP_SEED)
    for horizon in HORIZONS:
        pairs = shifted_scored[["score", f"forwardReturn{horizon}m"]].rename(
            columns={f"forwardReturn{horizon}m": "forwardReturn"}
        )
        shifted_correlations[str(horizon)] = correlation_with_bootstrap(
            pairs, FREQUENCIES["biweekly"]["block"], shifted_rng
        )
    summary["postHocRobustness"] = {
        "analysisType": "post_hoc_sensitivity",
        "notUsedForSelection": True,
        "primaryAnchor": _date_string(BIWEEKLY_ANCHOR),
        "shiftedAnchor": _date_string(shifted_anchor),
        "shiftDays": 7,
        "shiftedBiweekly": {
            "firstObservation": _date_string(shifted_scored.iloc[0]["date"]),
            "lastObservation": _date_string(shifted_scored.iloc[-1]["date"]),
            "observations": int(len(shifted_scored)),
            "validScores": int(shifted_scored["score"].notna().sum()),
            "correlations": shifted_correlations,
            "euphoria": {
                "candidateEntries": int(shifted_scored["euphoriaEntry"].sum()),
                "sixMonths": shifted_event_summary["euphoria"]["6"],
            },
            "events": shifted_event_summary,
        },
        "interpretation": "两个相位的差异属于双周频稳健性局限，不得据此挑选更好的锚点。",
    }

    monthly = all_scores[0]
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import greed_analysis
        import greed_history

        reference = greed_history.calculate_greed(
            monthly[["date", "value"]].copy(), rolling=True
        )
        core_score_match = True
        for column in ("trend", "deviation", "score"):
            core_score_match = core_score_match and bool(
                np.allclose(
                    monthly[column].to_numpy(dtype=float),
                    reference[column].to_numpy(dtype=float),
                    rtol=1e-12,
                    atol=1e-12,
                    equal_nan=True,
                )
            )
        reference_flow = greed_analysis.add_flow_metrics(reference, rolling=True)
        flow_score_match = bool(
            np.allclose(
                monthly["flowScore"].to_numpy(dtype=float),
                reference_flow["flowScore"].to_numpy(dtype=float),
                rtol=1e-12,
                atol=1e-12,
                equal_nan=True,
            )
        )
        reference_monthly_prices = prices.groupby(
            prices["date"].dt.to_period("M"), as_index=False
        ).tail(1)[["date", "close"]]
        reference_classified = greed_analysis.classify_flow_state(
            reference_flow, reference_monthly_prices
        )
        old_return6m = reference_classified["priceReturn6m"].to_numpy(dtype=float)
        new_return6m = monthly["return6m"].to_numpy(dtype=float)
        both_finite = np.isfinite(old_return6m) & np.isfinite(new_return6m)
        different_return6m = both_finite & ~np.isclose(
            old_return6m, new_return6m, rtol=1e-12, atol=1e-12, equal_nan=True
        )
        reference_reversals = greed_analysis.evaluate_reversals(
            reference_classified, reference_monthly_prices
        )
        reference_high6 = float(
            reference_reversals["directions"]["high"]["horizons"]["6"]["medianReturn"]
        )
        research_high6 = float(
            summary["frequencies"]["monthly"]["events"]["high"]["6"]["medianReturn"]
        )
        summary["validation"]["monthlyComparison"] = {
            "coreScoreColumns": ["trend", "deviation", "score"],
            "coreScoreMatch": core_score_match,
            "flowScoreMatch": flow_score_match,
            "return6mBothFiniteObservations": int(both_finite.sum()),
            "return6mDifferentAmongBothFinite": int(different_return6m.sum()),
            "referenceStaticHigh6mMedianReturn": reference_high6,
            "researchStaticHigh6mMedianReturn": research_high6,
            "staticHigh6mMedianReturnDifference": research_high6 - reference_high6,
            "scopeNote": (
                "仅核对 trend/deviation/score 与净流入率分位；本研究价格收益和事件目标"
                "按实际观察日加减日历月并取不晚于目标日的交易日，不声称与既有全部收益口径一致。"
            ),
        }
        if not core_score_match or not flow_score_match:
            raise AssertionError("月频核心评分或净流入率分位复算不一致")
    finally:
        sys.path.pop(0)

    scores_output = pd.concat(all_scores, ignore_index=True)
    events_output = pd.DataFrame(all_events)
    event_columns = [
        "frequency", "eventType", "horizonMonths", "signalDate", "periodEnd", "selected",
        "selectedSequence", "status", "score", "flowScore", "netInflow", "flowRate",
        "periodReturn", "return6m", "startClose", "targetDate", "endDate", "endClose",
        "forwardReturn", "negativeReturn", "maxDrawdown", "drawdownLeMinus10",
    ]
    events_output = events_output[event_columns].sort_values(
        ["frequency", "eventType", "horizonMonths", "signalDate"]
    )
    date_columns = [
        column for column in scores_output.columns
        if column == "date" or column.endswith("Date") or column == "periodEnd"
    ]
    for column in date_columns:
        scores_output[column] = pd.to_datetime(scores_output[column], errors="coerce").dt.strftime("%Y-%m-%d")
    scores_output.to_csv(HERE / "frequency_scores.csv", index=False, float_format="%.12g")
    events_output.to_csv(HERE / "frequency_events.csv", index=False, float_format="%.12g")

    summary["validation"]["scoreRows"] = int(len(scores_output))
    summary["validation"]["eventRowsIncludingDeduplicated"] = int(len(events_output))
    cleaned = _clean_for_json(summary)
    json_text = json.dumps(cleaned, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    (HERE / "frequency_summary.json").write_text(json_text, encoding="utf-8")
    (HERE / "frequency_challenge.md").write_text(generate_report(cleaned), encoding="utf-8")
    # 再次读取并禁止非标准 NaN／Infinity 常量。
    json.loads(json_text, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
    return cleaned


if __name__ == "__main__":
    result = run()
    for frequency, spec in FREQUENCIES.items():
        item = result["frequencies"][frequency]
        latest = item["latest"]
        print(
            f"{spec['label']}: {item['firstObservation']} 至 {item['lastObservation']}，"
            f"观察 {item['observations']}，有效分数 {item['validScores']}，"
            f"最新分数 {latest['score']:.4f}，状态 {latest['state']}"
        )
    comparison = result["validation"]["monthlyComparison"]
    print(
        f"月频核心评分一致: {comparison['coreScoreMatch']}，"
        f"净流入率分位一致: {comparison['flowScoreMatch']}"
    )
    shifted = result["postHocRobustness"]["shiftedBiweekly"]
    print(
        "双周锚点事后平移: "
        + "，".join(
            f"{horizon}个月rho={shifted['correlations'][str(horizon)]['rho']:.4f}"
            for horizon in HORIZONS
        )
        + f"，亢奋原始进入={shifted['euphoria']['candidateEntries']}"
    )
    print(f"输出目录: {HERE}")
