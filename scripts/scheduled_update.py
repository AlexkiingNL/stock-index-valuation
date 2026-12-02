#!/usr/bin/env python3
"""Run the scheduled dashboard update and its Telegram notification exactly once."""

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
    notify_status = run(
        "telegram_notify.py", *(["--update-failed"] if update_status != 0 else [])
    )

    if update_status != 0:
        print(
            f"数据更新失败（退出码 {update_status}）；失败提醒发送状态：{notify_status}。",
            file=sys.stderr,
        )
        return update_status
    if notify_status != 0:
        print(
            "数据已更新，但 Telegram 推送失败；不会因此将有效数据标记为过期。",
            file=sys.stderr,
        )
        return 2
    print("数据更新和 Telegram 推送均成功。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
