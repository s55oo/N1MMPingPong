"""Radio-specific interlock evidence through the desktop packet and key paths."""
from contextlib import ExitStack
import unittest

from test_interlock_lamps import LampLAN


class SO2RInterlockTest(unittest.TestCase):
    def test_focus_change_requires_selected_radios_own_report(self):
        with ExitStack() as stack:
            net = LampLAN(stack)
            net.radio("a", False, nr=1, run=True, active=1, focus=1)
            self.assertIsNone(net.key("a"))
            net.radio("a", False, nr=2, run=False, active=2, focus=2)
            net.radio("a", False, nr=2, run=False, active=1, focus=1)
            self.assertEqual(net.key("a"), "block")
            self.assertIsNone(net.stations["a"].claim_lock.local_context())
            net.radio("a", False, nr=1, run=True, active=1, focus=1)
            self.assertIsNone(net.key("a"))

    def test_late_rx_from_first_radio_cannot_finish_second_radios_tx(self):
        with ExitStack() as stack:
            net = LampLAN(stack)
            net.run_tx()
            net.key("a")
            net.until(net.now + 1000)
            net.radio("a", False, nr=2)
            net.radio("a", True, nr=1, caption="F4 call")
            net.radio("a", True, nr=2, caption="F2 exchange")
            net.radio("a", False, nr=1)
            net.until(net.now + 1000)
            net.run_tx()
            net.key("b")
            net.until(net.now + 1000)
            self.assertEqual([n for n, _, _ in net.keys], ["a"])
            net.radio("a", False, nr=2)
            net.until(net.now + 1000)
            net.run_tx()
            net.key("b")
            net.until(net.now + 1000)
            self.assertEqual([n for n, _, _ in net.keys], ["a", "b"])
