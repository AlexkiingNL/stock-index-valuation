#!/usr/bin/env python3
"""Resumable quarterly history bootstrap for the three dashboard indices."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from greed_history import (
    completed_month_cutoff,
    greed_windows,
    normalize_greed_csv,
    validate_greed_csv,
)

ROOT = Path(__file__).resolve().parents[1]
TOOL = Path(
    "/Users/alex/Library/Application Support/kimi-desktop/daimon-share/daimon/"
    "runtime/kimi-code/home/plugins/managed/wind-allskill/scripts/wind-allskill_tool.py"
)
FILENAME_RE = re.compile(r"^(?P<id>[a-z0-9_]+)_(?P<start>\d{4}-\d{2}-\d{2})_(?P<end>\d{4}-\d{2}-\d{2})\.csv$")
INDICES = {
    "csi300": {"code": "000300.SH", "name": "沪深300", "start": "2005-04-08", "metric": "PE", "market": "CN"},
    "sp500": {"code": "SPX.GI", "name": "标普500", "start": "1996-06-20", "metric": "PE", "market": "US"},
    "ndx100": {"code": "NDX.GI", "name": "纳斯达克100", "start": "2011-04-01", "metric": "PE", "market": "US"},
    "baijiu": {"code": "399997.SZ", "name": "中证白酒", "start": "2015-01-21", "metric": "PB", "market": "CN"},
    "divlow": {"code": "H30269.CSI", "name": "红利低波", "start": "2013-12-19", "metric": "DY", "market": "CN"},
    "a_greed": {
        "code": "M0061606,M0061610",
        "displayCode": "沪深合计",
        "name": "大A贪婪指数",
        "start": "2010-03-31",
        "metric": "GREED",
        "market": "CN",
        "kind": "greed",
        "frequency": "M",
        "unit": "亿元",
    },
}
HEADER_METRIC_ALIASES = {
    "PE": ("PE", "市盈率"),
    "PB": ("PB", "市净率"),
    "PS": ("PS", "市销率"),
    "DY": ("DY", "股息率"),
}
CANONICAL_METRIC_HEADERS = {
    "PE": "每日PE(TTM)",
    "PB": "每日PB",
    "PS": "每日PS",
    "DY": "每日DY",
}


def normalize_raw_headers(path: Path, metric: str):
    """Normalize only the CSV header while preserving every data row byte-for-byte."""
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        header_line = handle.readline()
        data_rows = handle.read()
    if not header_line:
        raise ValueError(f"CSV 文件为空: {path}")

    header = next(csv.reader([header_line]))
    aliases = HEADER_METRIC_ALIASES[metric]
    date_col = next((c for c in header if c.strip() == "日期"), None)
    metric_col = next(
        (
            c for c in header
            if "每日" in c and any(alias in c.upper() for alias in aliases)
        ),
        None,
    )
    close_col = next((c for c in header if "每日" in c and "收盘" in c), None)
    if not date_col or not metric_col or not close_col:
        raise ValueError(f"无法识别日期、每日估值或每日收盘列: {path}")

    normalized = header.copy()
    replacements = {
        date_col: "日期",
        metric_col: CANONICAL_METRIC_HEADERS[metric],
        close_col: "每日收盘价",
    }
    optional_columns = (("代码", "代码"), ("简称", "证券简称"), ("币种", "交易币种"))
    for marker, canonical in optional_columns:
        column = next((c for c in header if marker in c), None)
        if column:
            replacements[column] = canonical
    for position, column in enumerate(header):
        if column in replacements:
            normalized[position] = replacements[column]

    output = io.StringIO()
    line_ending = "\r\n" if header_line.endswith("\r\n") else "\n"
    csv.writer(output, lineterminator=line_ending).writerow(normalized)
    temporary = path.with_name(path.name + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="") as handle:
            handle.write(output.getvalue())
            handle.write(data_rows)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def day(value: str) -> dt.date:
    return dt.date.fromisoformat(value)


def quarter_starts(start: dt.date, end: dt.date):
    year, month = start.year, ((start.month - 1) // 3) * 3 + 1
    while dt.date(year, month, 1) <= end:
        yield dt.date(year, month, 1)
        month += 3
        if month > 12:
            year, month = year + 1, 1


def quarter_windows(start: dt.date, end: dt.date):
    for qstart in quarter_starts(start, end):
        if qstart.month == 10:
            next_q = dt.date(qstart.year + 1, 1, 1)
        else:
            next_q = dt.date(qstart.year, qstart.month + 3, 1)
        yield max(start, qstart), min(end, next_q - dt.timedelta(days=1))


def subtract_range(start: dt.date, end: dt.date, covered):
    missing = [(start, end)]
    for cstart, cend in sorted(covered):
        next_missing = []
        for mstart, mend in missing:
            if cend < mstart or cstart > mend:
                next_missing.append((mstart, mend))
                continue
            if mstart < cstart:
                next_missing.append((mstart, cstart - dt.timedelta(days=1)))
            if cend < mend:
                next_missing.append((cend + dt.timedelta(days=1), mend))
        missing = next_missing
    return [(a, b) for a, b in missing if a <= b]


def validate_csv(path: Path):
    df = pd.read_csv(path)
    date_col = next((c for c in df.columns if str(c).strip() == "日期"), None)
    metric_names = ("PE", "PB", "PS", "DY", "市盈率", "市净率", "市销率", "股息率")
    metric_col = next((c for c in df.columns if "每日" in str(c) and any(name in str(c).upper() for name in metric_names)), None)
    close_col = next((c for c in df.columns if "每日" in str(c) and "收盘" in str(c)), None)
    if not date_col or not metric_col or not close_col or df.empty:
        raise ValueError(f"缺少日期、每日估值、每日收盘列或文件为空: {path}")
    dates = pd.to_datetime(df[date_col], errors="coerce")
    metric = pd.to_numeric(df[metric_col], errors="coerce")
    close = pd.to_numeric(df[close_col], errors="coerce")
    if dates.isna().all() or metric.isna().all() or close.isna().all():
        raise ValueError(f"关键列无法解析: {path}")
    if len(df) > 100:
        raise ValueError(f"单文件超过接口100行上限: {path}")
    return True


def session_finalized_at(index_id: str, session_date: dt.date):
    market = INDICES[index_id]["market"]
    if market == "CN":
        return dt.datetime.combine(session_date, dt.time(15, 47), tzinfo=ZoneInfo("Asia/Shanghai"))
    return dt.datetime.combine(session_date, dt.time(17, 0), tzinfo=ZoneInfo("America/New_York"))


def latest_eligible_date(index_id: str, now: dt.datetime | None = None) -> dt.date:
    """最新已定稿的日期：定稿时刻之前不请求当日数据，避免空窗口调用失败。"""
    timezone = session_finalized_at(index_id, dt.date(2000, 1, 1)).tzinfo
    local_now = (now or dt.datetime.now(timezone)).astimezone(timezone)
    eligible = local_now.date()
    if local_now < session_finalized_at(index_id, eligible):
        eligible -= dt.timedelta(days=1)
    return eligible


def existing_coverage(index_id: str):
    coverage = []
    is_greed = INDICES[index_id].get("kind") == "greed"
    for path in sorted((ROOT / "data" / "raw" / index_id).glob("*.csv")):
        match = FILENAME_RE.match(path.name)
        if not match or match.group("id") != index_id:
            continue
        try:
            validate_greed_csv(path) if is_greed else validate_csv(path)
        except Exception as exc:
            print(f"[ignore] {exc}", flush=True)
            continue
        start, end = day(match.group("start")), day(match.group("end"))
        modified_at = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc)
        if modified_at < session_finalized_at(index_id, end):
            end -= dt.timedelta(days=1)
        if start <= end:
            coverage.append((start, end))
    return coverage


def run_call(index_id: str, config, start: dt.date, end: dt.date, log_path: Path):
    output = ROOT / "data" / "raw" / index_id / f"{index_id}_{start}_{end}.csv"
    is_greed = config.get("kind") == "greed"
    if is_greed:
        api_name = "wind_query_economic_indicator_data"
        params = {
            "question": config["code"],
            "begin_date": start.isoformat(),
            "end_date": end.isoformat(),
            "file_path": str(output),
        }
    else:
        api_name = "wind_get_index_fundamentals"
        metric_question = "PE(TTM)" if config["metric"] == "PE" else "股息率" if config["metric"] == "DY" else config["metric"]
        question = (
            f"{config['code']} {config['name']} {start}至{end}每个交易日的{metric_question}和指数收盘点位，"
            "按日期升序返回"
        )
        params = {"question": question, "file_path": str(output)}
    command = [
        sys.executable,
        str(TOOL),
        "call",
        "--data-source",
        "wind",
        "--api-name",
        api_name,
        "--params-json",
        json.dumps(params, ensure_ascii=False),
    ]
    for attempt in range(1, 5):
        started = dt.datetime.now(dt.timezone.utc).isoformat()
        result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
        record = {
            "time": started,
            "index": index_id,
            "start": str(start),
            "end": str(end),
            "attempt": attempt,
            "returncode": result.returncode,
            "stdout": result.stdout[-4000:],
            "stderr": result.stderr[-4000:],
        }
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        message = result.stderr or result.stdout
        if result.returncode == 0:
            try:
                if is_greed:
                    normalize_greed_csv(output)
                    validate_greed_csv(output)
                else:
                    normalize_raw_headers(output, config["metric"])
                    validate_csv(output)
            except Exception:
                output.unlink(missing_ok=True)
                raise
            return output
        output.unlink(missing_ok=True)
        if "Too many requests" in message and attempt < 4:
            delay = 30 * (2 ** (attempt - 1))
            print(f"  限流，等待 {delay} 秒后进行第 {attempt + 1} 次尝试", flush=True)
            time.sleep(delay)
            continue
        raise RuntimeError(f"数据调用失败 {index_id} {start}至{end}: {message}")


def update_reversal_market(end_date: dt.date, log_path: Path):
    """Incrementally update the broad-market monthly price used only by the event check."""
    target = completed_month_cutoff(end_date)
    directory = ROOT / "data" / "raw" / "a_greed"
    frames = []
    for path in sorted(directory.glob("market_index*.csv")):
        frame = pd.read_csv(path)
        date_col = "date" if "date" in frame.columns else "trade_date"
        if date_col in frame.columns and "close" in frame.columns:
            frames.append(frame[[date_col, "close"]].rename(columns={date_col: "date"}))
    if frames:
        saved = pd.concat(frames, ignore_index=True)
        saved["date"] = pd.to_datetime(saved["date"], errors="coerce")
        latest = saved["date"].max().to_period("M")
        if latest >= pd.Period(target, freq="M"):
            return None
        start = (latest + 1).start_time.date()
    else:
        start = dt.date(2010, 3, 1)
    output = directory / f"market_index_{start}_{target}.csv"
    params = {
        "ticker": "000985.CSI",
        "start_date": start.isoformat(),
        "end_date": target.isoformat(),
        "frequency": "M",
        "price_adj": "N",
        "file_path": str(output),
    }
    command = [
        sys.executable, str(TOOL), "call", "--data-source", "wind",
        "--api-name", "wind_get_index_price", "--params-json", json.dumps(params),
    ]
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({
            "time": started, "index": "a_greed_market", "start": str(start),
            "end": str(target), "returncode": result.returncode,
        }) + "\n")
    if result.returncode != 0:
        output.unlink(missing_ok=True)
        raise RuntimeError("反转检验的辅助行情更新失败")
    try:
        frame = pd.read_csv(output)
        date_col = "date" if "date" in frame.columns else "trade_date"
        normalized = frame[[date_col, "close"]].rename(columns={date_col: "date"})
        normalized["date"] = pd.to_datetime(normalized["date"], errors="coerce")
        normalized["close"] = pd.to_numeric(normalized["close"], errors="coerce")
        normalized = normalized.dropna().drop_duplicates("date", keep="last").sort_values("date")
        if normalized.empty:
            raise ValueError("辅助行情为空")
        normalized.assign(date=normalized["date"].dt.strftime("%Y-%m-%d")).to_csv(output, index=False)
    except Exception:
        output.unlink(missing_ok=True)
        raise
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--end-date", default=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat())
    parser.add_argument("--indices", nargs="+", choices=list(INDICES), default=list(INDICES))
    parser.add_argument("--sleep", type=float, default=2.0, help="每次成功调用后的额外间隔秒数")
    parser.add_argument("--recent-years", type=int, default=None, help="仅补齐最近N年，默认不限制")
    parser.add_argument("--reverse", action="store_true", help="按窗口从最近向最早执行")
    parser.add_argument("--refresh-days", type=int, default=0, help="最近N天强制重取以覆盖盘中值，默认0")
    args = parser.parse_args()
    end_date = day(args.end_date)
    log_path = ROOT / "logs" / "bootstrap_calls.jsonl"
    log_path.parent.mkdir(parents=True, exist_ok=True)

    plan = []
    for index_id in args.indices:
        config = INDICES[index_id]
        index_end = min(end_date, latest_eligible_date(index_id))
        is_greed = config.get("kind") == "greed"
        if is_greed:
            index_end = completed_month_cutoff(index_end)
        start_date = day(config["start"])
        if args.recent_years:
            try:
                recent_start = index_end.replace(year=index_end.year - args.recent_years)
            except ValueError:
                recent_start = index_end.replace(year=index_end.year - args.recent_years, month=2, day=28)
            start_date = max(start_date, recent_start)
        coverage = existing_coverage(index_id)
        if args.refresh_days > 0:
            refresh_start = index_end - dt.timedelta(days=args.refresh_days)
            coverage = [
                (start, min(end, refresh_start))
                for start, end in coverage
                if start <= refresh_start and start <= min(end, refresh_start)
            ]
        windows = list(greed_windows(start_date, index_end) if is_greed else quarter_windows(start_date, index_end))
        if args.reverse:
            windows.reverse()
        for qstart, qend in windows:
            for start, end in subtract_range(qstart, qend, coverage):
                plan.append((index_id, config, start, end))

    print(f"待调用窗口: {len(plan)}；已有有效文件不会重复请求。", flush=True)
    for position, (index_id, config, start, end) in enumerate(plan, 1):
        print(f"[{position}/{len(plan)}] {config['name']} {start} 至 {end}", flush=True)
        output = run_call(index_id, config, start, end, log_path)
        print(f"  saved {output.relative_to(ROOT)}", flush=True)
        time.sleep(max(0, args.sleep))
    if "a_greed" in args.indices:
        try:
            market_output = update_reversal_market(min(end_date, latest_eligible_date("a_greed")), log_path)
            if market_output:
                print(f"  saved {market_output.relative_to(ROOT)}", flush=True)
        except Exception as exc:
            print(f"辅助反转检验保留上次结果：{exc}", file=sys.stderr, flush=True)
    print("BOOTSTRAP_COMPLETE", flush=True)


if __name__ == "__main__":
    main()
