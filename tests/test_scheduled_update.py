from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import call, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import scheduled_update


class ScheduledUpdateTests(unittest.TestCase):
    def test_success_runs_update_publish_and_notify_once(self):
        with patch("scheduled_update.run", side_effect=[0, 0, 0]) as run_step:
            self.assertEqual(scheduled_update.main(), 0)
        self.assertEqual(
            run_step.call_args_list,
            [
                call("manual_update.py"),
                call("publish_snapshot.py"),
                call("telegram_notify.py"),
            ],
        )

    def test_update_failure_skips_publication(self):
        with patch("scheduled_update.run", side_effect=[1, 0]) as run_step:
            self.assertEqual(scheduled_update.main(), 1)
        self.assertEqual(
            run_step.call_args_list,
            [call("manual_update.py"), call("telegram_notify.py", "--update-failed")],
        )

    def test_publication_failure_still_sends_warning(self):
        with patch("scheduled_update.run", side_effect=[0, 1, 0]) as run_step:
            self.assertEqual(scheduled_update.main(), 3)
        self.assertEqual(
            run_step.call_args_list[-1],
            call("telegram_notify.py", "--publish-failed"),
        )

    def test_telegram_failure_preserves_existing_exit_code(self):
        with patch("scheduled_update.run", side_effect=[0, 0, 1]):
            self.assertEqual(scheduled_update.main(), 2)

    def test_publication_and_telegram_failures_have_distinct_exit_code(self):
        with patch("scheduled_update.run", side_effect=[0, 1, 1]):
            self.assertEqual(scheduled_update.main(), 4)


if __name__ == "__main__":
    unittest.main()
