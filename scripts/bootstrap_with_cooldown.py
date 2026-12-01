#!/usr/bin/env python3
"""Resume the current five-year bootstrap with long cooldowns after rate limits."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cooldown", type=int, default=900, help="限流后的冷却秒数")
    parser.add_argument("--max-rounds", type=int, default=12, help="最多执行轮数，包含首轮")
    parser.add_argument("--end-date", default="2026-12-01")
    parser.add_argument("--recent-years", type=int, default=5)
    args = parser.parse_args()

    for round_number in range(1, args.max_rounds + 1):
        print(f"===== 第 {round_number}/{args.max_rounds} 轮 =====", flush=True)
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "bootstrap_history.py"),
                "--end-date",
                args.end_date,
                "--recent-years",
                str(args.recent_years),
                "--reverse",
            ],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
        print(result.stdout, end="", flush=True)
        print(result.stderr, end="", flush=True)
        if result.returncode == 0:
            print(f"{args.recent_years}Y_BOOTSTRAP_COMPLETE", flush=True)
            return 0
        combined = result.stdout + result.stderr
        if "Too many requests" not in combined or round_number == args.max_rounds:
            print("BOOTSTRAP_STOPPED", flush=True)
            return result.returncode
        print(f"本轮受限，冷却 {args.cooldown} 秒后继续断点续跑。", flush=True)
        time.sleep(args.cooldown)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
