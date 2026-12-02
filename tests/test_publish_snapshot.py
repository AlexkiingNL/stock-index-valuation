from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(command, cwd, check=True):
    return subprocess.run(
        command, cwd=cwd, text=True, capture_output=True, check=check
    )


class PublishSnapshotTests(unittest.TestCase):
    def repository(self, temporary_directory: str):
        base = Path(temporary_directory)
        remote = base / "remote.git"
        work = base / "work"
        run(["git", "init", "--bare", str(remote)], base)
        work.mkdir()
        run(["git", "init", "-b", "main"], work)
        run(["git", "config", "user.email", "tests@example.invalid"], work)
        run(["git", "config", "user.name", "Tests"], work)
        (work / "scripts").mkdir()
        (work / "data").mkdir()
        shutil.copy2(ROOT / "scripts" / "publish_snapshot.py", work / "scripts")
        snapshot = {
            "generatedAt": "2026-12-02T08:30:00+08:00",
            "status": "ready",
            "indices": [{"id": "ndx100", "value": 25.61, "stale": False}],
        }
        (work / "data" / "valuation_snapshot.json").write_text(
            json.dumps(snapshot), encoding="utf-8"
        )
        run(["git", "add", "."], work)
        run(["git", "commit", "-m", "Initial"], work)
        run(["git", "remote", "add", "origin", str(remote)], work)
        run(["git", "push", "-u", "origin", "main"], work)
        return remote, work, snapshot

    def test_publishes_only_snapshot_and_leaves_other_files_untouched(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            _remote, work, snapshot = self.repository(temporary_directory)
            snapshot["generatedAt"] = "2026-12-03T08:30:00+08:00"
            snapshot["indices"][0]["value"] = 26.12
            (work / "data" / "valuation_snapshot.json").write_text(
                json.dumps(snapshot), encoding="utf-8"
            )
            (work / "notes.txt").write_text("keep local", encoding="utf-8")

            result = run([sys.executable, "scripts/publish_snapshot.py"], work)
            self.assertIn("发布成功", result.stdout)
            changed = run(
                ["git", "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"],
                work,
            ).stdout.splitlines()
            self.assertEqual(changed, ["data/valuation_snapshot.json"])
            self.assertIn("?? notes.txt", run(["git", "status", "--short"], work).stdout)
            self.assertEqual(
                run(["git", "rev-parse", "HEAD"], work).stdout.strip(),
                run(["git", "rev-parse", "origin/main"], work).stdout.strip(),
            )

    def test_stale_snapshot_is_not_published(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            _remote, work, snapshot = self.repository(temporary_directory)
            original_head = run(["git", "rev-parse", "origin/main"], work).stdout.strip()
            snapshot["status"] = "stale"
            snapshot["indices"][0]["stale"] = True
            (work / "data" / "valuation_snapshot.json").write_text(
                json.dumps(snapshot), encoding="utf-8"
            )

            result = run([sys.executable, "scripts/publish_snapshot.py"], work, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("停止发布", result.stderr)
            self.assertEqual(
                run(["git", "rev-parse", "origin/main"], work).stdout.strip(),
                original_head,
            )


if __name__ == "__main__":
    unittest.main()
