"""Offline regression tests for the updater."""
import signal
import subprocess
import unittest
from unittest.mock import Mock

import team


class UpdaterTests(unittest.TestCase):
    def test_stop_signals_running_child(self):
        child = Mock()
        child.poll.return_value = None
        team.stop(child)
        child.send_signal.assert_called_once_with(signal.SIGINT)
        child.wait.assert_called_once_with(10)

    def test_stop_kills_and_reaps_unresponsive_child(self):
        child = Mock()
        child.poll.return_value = None
        child.wait.side_effect = [subprocess.TimeoutExpired("painter", 10), 0]
        team.stop(child)
        child.kill.assert_called_once()
        self.assertEqual(child.wait.call_count, 2)

    def test_termination_uses_normal_shutdown_path(self):
        with self.assertRaises(KeyboardInterrupt):
            team.terminate(signal.SIGTERM, None)


if __name__ == "__main__":
    unittest.main()
