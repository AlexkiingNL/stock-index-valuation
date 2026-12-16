#!/usr/bin/env python3
"""Send deterministic index-valuation summaries through Telegram."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_PATH = ROOT / "data" / "valuation_snapshot.json"
ENV_PATH = ROOT / ".env.telegram"
MIN_TENYEAR_ROWS = 1000

ZONE_ICONS = {
    "高估值": "🔴",
    "合理偏高": "🟡",
    "合理偏低": "🔵",
    "低估值": "🟢",
}

GREED_ICONS = ((80, "🔴"), (50, "🟡"), (20, "🔵"))


def greed_label(score: float) -> str:
    """与 scripts/greed_analysis.py 的 score_label 保持同步：分数越高越贪婪。"""
    if score >= 80:
        return "极度贪婪"
    if score >= 60:
        return "偏贪婪"
    if score >= 40:
        return "中性"
    if score >= 20:
        return "偏恐惧"
    return "极度恐惧"


def zone_for(metric: str, percentile: float | None) -> str | None:
    if percentile is None:
        return None
    if metric == "DY":
        if percentile >= 80:
            return "低估值"
        if percentile >= 50:
            return "合理偏低"
        if percentile >= 20:
            return "合理偏高"
        return "高估值"
    if percentile >= 80:
        return "高估值"
    if percentile >= 50:
        return "合理偏高"
    if percentile >= 20:
        return "合理偏低"
    return "低估值"


def subtract_ten_years(value: dt.date) -> dt.date:
    try:
        return value.replace(year=value.year - 10)
    except ValueError:
        return value.replace(year=value.year - 10, day=28)


def valid_series(item: dict) -> list[tuple[dt.date, float]]:
    rows: dict[dt.date, float] = {}
    for point in item.get("series", []):
        try:
            date = dt.date.fromisoformat(str(point["date"]))
            value = float(point["value"])
        except (KeyError, TypeError, ValueError):
            continue
        if value > 0:
            rows[date] = value
    return sorted(rows.items())


def trailing_ten_year_percentile(
    rows: list[tuple[dt.date, float]], index: int
) -> float | None:
    current_date, current_value = rows[index]
    cutoff = subtract_ten_years(current_date)
    window = [(date, value) for date, value in rows[: index + 1] if date >= cutoff]
    if (
        not window
        or window[0][0] > cutoff + dt.timedelta(days=14)
        or len(window) < MIN_TENYEAR_ROWS
    ):
        return None
    return sum(value <= current_value for _, value in window) * 100 / len(window)


def previous_state(item: dict) -> tuple[dt.date | None, float | None]:
    rows = valid_series(item)
    if len(rows) < 2:
        return None, None
    previous_date = rows[-2][0]
    return previous_date, trailing_ten_year_percentile(rows, len(rows) - 2)


def previous_observation(item: dict) -> tuple[dt.date | None, float | None]:
    observation = item.get("previousObservation")
    if isinstance(observation, dict) and observation.get("asOf"):
        try:
            date = dt.date.fromisoformat(str(observation["asOf"]))
            percentile = float(observation["percentile10y"])
        except (KeyError, TypeError, ValueError):
            pass
        else:
            return date, percentile
    return previous_state(item)


def format_metric(metric: str, value) -> str:
    if value is None:
        return f"{metric} 暂无"
    rendered = f"{float(value):.2f}"
    return f"{metric} {rendered}{'%' if metric == 'DY' else ''}"


def notification_name(item: dict) -> str:
    if item.get("id") == "shs_growth":
        return "红利成长"
    return item.get("name", item.get("id", "未知指数"))


def current_line(item: dict, include_date: bool = False) -> str:
    metric = item.get("metric", "PE")
    zone = zone_for(metric, item.get("percentile10y"))
    icon = ZONE_ICONS.get(zone, "⚪")
    parts = [
        f"{icon} {notification_name(item)}：{zone or '暂无区间'}",
        format_metric(metric, item.get("value")),
    ]
    if include_date:
        parts.append(str(item.get("asOf") or "日期未知"))
    if item.get("stale"):
        parts.append("已过期")
    return "｜".join(parts)


def greed_line(item: dict) -> str:
    name = item.get("name", item.get("id", "大A贪婪指数"))
    score = item.get("percentile10y")
    if score is None:
        return f"⚪ {name}：暂无评分" + ("｜已过期" if item.get("stale") else "")
    icon = next((icon for threshold, icon in GREED_ICONS if score >= threshold), "🟢")
    return f"{icon} {name}：{greed_label(float(score))}｜{float(score):.2f}" + ("｜已过期" if item.get("stale") else "")


def build_message(snapshot: dict) -> str:
    generated_date = str(snapshot.get("generatedAt", ""))[:10]
    if not generated_date:
        generated_date = dt.datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    all_indices = snapshot.get("indices", [])
    indices = [item for item in all_indices if item.get("kind", "valuation") == "valuation"]
    greed_items = [item for item in all_indices if item.get("kind") == "greed"]
    stale = snapshot.get("status") != "ready" or any(item.get("stale") for item in all_indices)
    valuation_dates = sorted({str(item["asOf"]) for item in indices if item.get("asOf")})
    uniform_date = valuation_dates[0] if len(valuation_dates) == 1 else None

    changes = []
    for item in indices:
        metric = item.get("metric", "PE")
        current_percentile = item.get("percentile10y")
        current_zone = zone_for(metric, current_percentile)
        previous_date, previous_percentile = previous_observation(item)
        previous_zone = zone_for(metric, previous_percentile)
        rows = valid_series(item)
        latest_matches = (
            rows
            and item.get("asOf")
            and rows[-1][0].isoformat() == str(item.get("asOf"))
        )
        if (
            latest_matches
            and current_zone
            and previous_zone
            and current_zone != previous_zone
        ):
            change = f"• {notification_name(item)}：{previous_zone} → {current_zone}"
            if uniform_date is None:
                change += f"\n  {previous_date.isoformat()} → {item['asOf']}"
            changes.append(change)

    if uniform_date:
        valuation_heading = f"{uniform_date}关注指数的估值区间"
    elif len(valuation_dates) > 1:
        valuation_heading = "关注指数的估值区间（数据日期不一致）"
    else:
        valuation_heading = "关注指数的估值区间"

    lines = [f"📈 指数估值更新｜{generated_date}", "", "📌 较上一有效交易日"]
    lines.extend(changes or ["未检测到可确认的跨区变化。"])
    lines.extend(["", valuation_heading])
    lines.extend(
        current_line(item, include_date=uniform_date is None or bool(item.get("stale")))
        for item in indices
    )
    for item in greed_items:
        lines.append(greed_line(item))
    if stale:
        lines.extend(["", "⚠️ 当前包含过期或不完整数据；缺失值未填造。"])
    message = "\n".join(lines)
    if len(message) > 4000:
        raise ValueError("消息超过 Telegram 长度安全上限，请缩短摘要")
    return message


def build_failure_message(snapshot: dict) -> str:
    generated_at = snapshot.get("generatedAt") or "未知"
    return (
        "⚠️ 指数估值更新失败\n\n"
        "本次更新未成功，请勿将当前快照视为已更新。\n"
        f"最近快照时间：{generated_at}\n"
        "请打开定时任务查看失败原因；数据过期状态以看板标记为准。"
    )


def load_snapshot() -> dict:
    return json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))


def load_credentials() -> tuple[str, str]:
    values = {}
    for raw_line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, separator, value = line.partition("=")
        if separator:
            values[key.strip()] = value.strip().strip('"').strip("'")
    token = values.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = values.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        raise RuntimeError("缺少本机 Telegram 配置")
    return token, chat_id


def send_telegram(text: str) -> int:
    token, chat_id = load_credentials()
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps(
            {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
        ).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                result = json.loads(response.read().decode("utf-8"))
            if not result.get("ok"):
                raise RuntimeError("Telegram 未确认接收消息")
            return int(result["result"]["message_id"])
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")
            try:
                detail = json.loads(body)
            except json.JSONDecodeError:
                detail = {}
            description = detail.get("description", "未知错误")
            retryable = error.code == 429 or error.code >= 500
            if not retryable or attempt == 2:
                raise RuntimeError(f"Telegram 返回 HTTP {error.code}：{description}") from None
            delay = max(1, int(detail.get("parameters", {}).get("retry_after", 2 * (attempt + 1))))
            time.sleep(delay)
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt == 2:
                reason = getattr(error, "reason", error)
                raise RuntimeError(f"无法连接 Telegram：{reason}") from None
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("Telegram 推送失败")


def main() -> int:
    parser = argparse.ArgumentParser(description="发送指数估值 Telegram 摘要")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="只打印摘要，不读取密钥或联网")
    mode.add_argument("--test", action="store_true", help="发送一条通道测试消息")
    mode.add_argument("--update-failed", action="store_true", help="发送更新失败提醒")
    parser.add_argument("--publish-failed", action="store_true", help="在摘要中附加公开快照发布失败提醒")
    args = parser.parse_args()

    try:
        if args.test:
            message = "测试成功：指数估值 Telegram 推送通道已连接。"
        else:
            snapshot = load_snapshot()
            message = build_failure_message(snapshot) if args.update_failed else build_message(snapshot)
        if args.publish_failed and not args.test and not args.update_failed:
            message += "\n\n⚠️ 公开快照发布失败；GitHub 暂保留上次发布版本。"
        if args.dry_run:
            print(message)
        else:
            message_id = send_telegram(message)
            print(f"Telegram 已接受消息，message_id={message_id}")
        return 0
    except Exception as error:
        print(f"Telegram 推送失败：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
