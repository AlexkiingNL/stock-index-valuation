#!/usr/bin/env python3
"""Publish only the ready public valuation snapshot, without hiding other worktree changes."""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_REL = "data/valuation_snapshot.json"


class PublishError(RuntimeError):
    pass


def run_git(args: list[str], *, allowed: tuple[int, ...] = (), timeout: int = 60):
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    result = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=timeout,
    )
    if result.returncode not in (0, *allowed):
        detail = result.stderr.strip() or result.stdout.strip() or "未知 Git 错误"
        raise PublishError(detail)
    return result


def ready_snapshot() -> dict:
    snapshot = json.loads((ROOT / SNAPSHOT_REL).read_text(encoding="utf-8"))
    indices = snapshot.get("indices", [])
    if (
        snapshot.get("status") != "ready"
        or not indices
        or any(item.get("stale") for item in indices)
    ):
        raise PublishError("快照未就绪或包含过期数据，停止发布")
    return snapshot


def publish() -> str:
    snapshot = ready_snapshot()
    if run_git(["branch", "--show-current"]).stdout.strip() != "main":
        raise PublishError("当前不在 main 分支，停止自动发布")
    if run_git(["diff", "--cached", "--quiet"], allowed=(1,)).returncode != 0:
        raise PublishError("已有其他暂存改动，停止自动发布以免混入快照提交")
    run_git(["ls-files", "--error-unmatch", SNAPSHOT_REL])
    changed = run_git(
        ["diff", "--quiet", "--", SNAPSHOT_REL], allowed=(1,)
    ).returncode != 0
    if not changed:
        return "公开快照无内容变化，无需发布。"

    run_git(["fetch", "--quiet", "origin", "main"], timeout=120)
    local_head = run_git(["rev-parse", "HEAD"]).stdout.strip()
    remote_head = run_git(["rev-parse", "origin/main"]).stdout.strip()
    if local_head != remote_head:
        raise PublishError("本地与远程 main 不一致；未自动合并、变基或覆盖远程")

    run_git(["add", "--", SNAPSHOT_REL])
    staged = run_git(["diff", "--cached", "--name-only"]).stdout.splitlines()
    if staged != [SNAPSHOT_REL]:
        raise PublishError("暂存范围不只有公开快照，停止提交")

    date = str(snapshot.get("generatedAt", ""))[:10] or dt.date.today().isoformat()
    run_git(["commit", "-m", f"Update valuation snapshot {date}", "--", SNAPSHOT_REL])
    try:
        run_git(["push", "origin", "main"], timeout=120)
    except PublishError as error:
        raise PublishError(f"快照提交已创建，但推送失败：{error}") from None
    return "公开快照发布成功。"


def main() -> int:
    try:
        print(publish())
        return 0
    except Exception as error:
        print(f"公开快照发布失败：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
