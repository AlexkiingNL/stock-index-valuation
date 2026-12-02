#!/usr/bin/env python3
"""Run the scheduled update, public snapshot publication, and Telegram notice once each."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(script: str, *args: str) -> int:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *args], cwd=ROOT
    ).returncode


def main() -> int:
    update_status = run("manual_update.py")
    if update_status != 0:
        notify_status = run("telegram_notify.py", "--update-failed")
        print(
            f"数据更新失败（退出码 {update_status}）；未发布公开快照；失败提醒发送状态：{notify_status}。",
            file=sys.stderr,
        )
        return update_status

    publish_status = run("publish_snapshot.py")
    notify_status = run(
        "telegram_notify.py", *(["--publish-failed"] if publish_status != 0 else [])
    )

    if publish_status != 0 and notify_status != 0:
        print("数据已更新，但公开快照发布和 Telegram 推送均失败。", file=sys.stderr)
        return 4
    if publish_status != 0:
        print("数据已更新且 Telegram 已发送，但公开快照发布失败。", file=sys.stderr)
        return 3
    if notify_status != 0:
        print(
            "数据已更新且公开快照已发布，但 Telegram 推送失败；不会因此将有效数据标记为过期。",
            file=sys.stderr,
        )
        return 2
    print("数据更新、公开快照发布和 Telegram 推送均成功。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
