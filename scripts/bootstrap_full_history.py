#!/usr/bin/env python3
"""Complete all index histories in backward five-year batches, skipping every saved range."""

from __future__ import annotations

import datetime as dt
import subprocess
import sys
from pathlib import Path

from bootstrap_history import INDICES, day, existing_coverage, quarter_windows, subtract_range

ROOT = Path(__file__).resolve().parents[1]
END_DATE = dt.date(2026, 12, 1)


def remaining_ranges():
    remaining = []
    for index_id, config in INDICES.items():
        coverage = existing_coverage(index_id)
        for qstart, qend in quarter_windows(day(config["start"]), END_DATE):
            for start, end in subtract_range(qstart, qend, coverage):
                remaining.append((index_id, start, end))
    return remaining


def main():
    for years in range(15, 36, 5):
        before = remaining_ranges()
        if not before:
            break
        print(f"===== 向前扩展至 {years} 年；当前缺 {len(before)} 个分段 =====", flush=True)
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "bootstrap_with_cooldown.py"),
                "--recent-years",
                str(years),
                "--cooldown",
                "900",
                "--max-rounds",
                "12",
                "--end-date",
                END_DATE.isoformat(),
            ],
            cwd=ROOT,
        )
        if result.returncode != 0:
            print("FULL_HISTORY_STOPPED", flush=True)
            return result.returncode

    remaining = remaining_ranges()
    if remaining:
        for index_id, start, end in remaining:
            print(f"仍缺: {index_id} {start} 至 {end}", flush=True)
        print("FULL_HISTORY_INCOMPLETE", flush=True)
        return 1
    print("FULL_HISTORY_COMPLETE", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
