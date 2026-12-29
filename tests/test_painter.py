"""Offline regression tests. No real network sockets or canvas requests."""
import errno
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import paint_newline as painter


class DailyBudgetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "traffic.json"
        self.clock = patch.object(painter.time, "time", return_value=86400 * 100 + 10)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.block = patch.object(painter, "BUDGET_BLOCK", 3)
        self.block.start()
        self.addCleanup(self.block.stop)

    def budget(self, packets=5):
        budget = painter.DailyBudget(1, self.path)
        budget.limit = packets
        return budget

    def test_limit_calculated_in_decimal_mb(self):
        self.assertEqual(painter.DailyBudget(1, self.path).limit, 15625)

    def test_exact_cap(self):
        cap = self.budget()
        for _ in range(5):
            cap.charge()
        with self.assertRaises(painter.BudgetExhausted):
            cap.charge()
        self.assertEqual(json.loads(self.path.read_text())["reserved_packets"], 5)

    def test_restart_does_not_restore_reserved_packets(self):
        first = self.budget()
        first.charge()  # a block of three has already been reserved
        second = self.budget()
        second.charge()
        second.charge()
        with self.assertRaises(painter.BudgetExhausted):
            second.charge()
        # The old process can only consume its previously reserved two.
        first.charge()
        first.charge()
        with self.assertRaises(painter.BudgetExhausted):
            first.charge()

    def test_new_utc_day_resets_limit_and_old_reservations(self):
        cap = self.budget(4)
        cap.charge()
        self.now.return_value += 86400
        for _ in range(4):
            cap.charge()
        with self.assertRaises(painter.BudgetExhausted):
            cap.charge()
        self.assertEqual(json.loads(self.path.read_text()), {"utc_day": 101, "reserved_packets": 4})

    def test_corrupt_state_fails_closed(self):
        self.path.write_text("invalid json")
        with self.assertRaises(painter.BudgetStateError):
            self.budget().charge()
        self.assertEqual(self.path.read_text(), "invalid json")

    def test_clock_rollback_fails_closed(self):
        self.budget().charge()
        self.now.return_value -= 86400
        with self.assertRaises(painter.BudgetStateError):
            self.budget().charge()

    def test_socket_does_not_send_over_budget(self):
        sock = Mock()
        cap = painter.BudgetedSocket(sock, self.budget(1))
        cap.sendto(b"example", ("::1", 0, 0, 0))
        with self.assertRaises(painter.BudgetExhausted):
            cap.sendto(b"example", ("::1", 0, 0, 0))
        sock.sendto.assert_called_once()

    def test_failed_send_is_counted_conservatively(self):
        sock = Mock()
        sock.sendto.side_effect = OSError("no route")
        cap = painter.BudgetedSocket(sock, self.budget(1))
        with self.assertRaises(OSError):
            cap.sendto(b"example", ("::1", 0, 0, 0))
        with self.assertRaises(painter.BudgetExhausted):
            cap.sendto(b"example", ("::1", 0, 0, 0))
        sock.sendto.assert_called_once()


class CanvasTests(unittest.TestCase):
    def test_freshness(self):
        self.assertFalse(painter.fresh_board(0, 10))
        self.assertTrue(painter.fresh_board(100, 110))
        self.assertFalse(painter.fresh_board(100, 145))
        self.assertFalse(painter.fresh_board(110, 100))

    def test_network_failure_aborts_old_send_batch(self):
        sock = Mock()
        sock.sendto.side_effect = OSError(errno.ENETUNREACH, "no route")
        with self.assertRaises(OSError):
            painter.paint(sock, ["::1", "::2"], 300)
        sock.sendto.assert_called_once()

    def test_snapshot_failure_never_paints_blind(self):
        for nonstop in (False, True):
            with self.subTest(nonstop=nonstop), patch.object(painter, "fetch_rows", side_effect=OSError("offline")), \
                    patch.object(painter, "paint") as send, patch.object(painter.time, "sleep"):
                moved = Mock(side_effect=[False, True])
                painter.watch(Mock(), [[painter.INK]], 0, 0, 300, moved=moved, nonstop=nonstop)
                send.assert_not_called()

    def test_intact_snapshot_does_not_paint_even_nonstop(self):
        with patch.object(painter, "fetch_rows", return_value=[bytes(painter.INK)]), \
                patch.object(painter, "paint") as send, patch.object(painter.time, "sleep"):
            painter.watch(Mock(), [[painter.INK]], 0, 0, 300, moved=Mock(side_effect=[False, True]), nonstop=True)
            send.assert_not_called()

    def test_snapshot_sends_only_observed_damage(self):
        with patch.object(painter, "fetch_rows", return_value=[bytes(painter.INK + (0, 0, 0))]), \
                patch.object(painter, "paint") as send, patch.object(painter.time, "sleep"):
            painter.watch(Mock(), [[painter.INK, painter.INK]], 0, 0, 300, moved=Mock(side_effect=[False, True]))
            self.assertEqual(send.call_args.args[1], [painter.address(1, 0, painter.INK)])

    def test_live_waits_for_snapshot(self):
        board = SimpleNamespace(heard=0, epoch=None, news=[], quit=False)
        with patch.object(painter, "Follower") as follower, patch.object(painter, "paint") as send, \
                patch.object(painter.time, "sleep"):
            follower.return_value.start.return_value = board
            painter.live_watch(Mock(), [[painter.INK]], 0, 0, 300, Mock(side_effect=[False, True]), nonstop=True)
            self.assertTrue(board.quit)
            send.assert_not_called()

    def test_live_stale_stream_does_not_send(self):
        board = SimpleNamespace(heard=1, epoch="old", news=[], quit=False)
        with patch.object(painter, "Follower") as follower, patch.object(painter, "paint") as send, \
                patch.object(painter.time, "sleep"), patch.object(painter.time, "monotonic", return_value=100):
            follower.return_value.start.return_value = board
            painter.live_watch(Mock(), [[painter.INK]], 0, 0, 300, Mock(side_effect=[False, True]), nonstop=True)
            send.assert_not_called()

    def test_live_fresh_intact_canvas_sends_nothing(self):
        import collections
        board = SimpleNamespace(heard=100, epoch="new", news=collections.deque([[(0, painter.INK)]]),
                                gap=1, quit=False)
        with patch.object(painter, "Follower") as follower, patch.object(painter, "paint") as send, \
                patch.object(painter.time, "sleep"), patch.object(painter.time, "monotonic", return_value=100):
            follower.return_value.start.return_value = board
            painter.live_watch(Mock(), [[painter.INK]], 0, 0, 300, Mock(side_effect=[False, True]), nonstop=True)
            send.assert_not_called()

    def test_scroll_waits_for_snapshot(self):
        with patch.object(painter.threading, "Thread"), patch.object(painter, "paint") as send, \
                patch.object(painter.time, "sleep"):
            painter.scroll_watch(Mock(), 0, 0, 300, 1, 1, moved=Mock(side_effect=[False, True]))
            send.assert_not_called()

    def test_unavailable_target_pauses_instead_of_using_old_target(self):
        with patch.object(painter, "read_target", side_effect=OSError("offline")), \
                patch.object(painter, "watch") as watch, patch.object(painter, "live_watch") as live, \
                patch.object(painter.time, "sleep", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                painter.team(Mock(), 300)
            watch.assert_not_called()
            live.assert_not_called()


if __name__ == "__main__":
    unittest.main()
