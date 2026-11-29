"""Virtual LAN using the desktop radio, hook and discovery callbacks."""
from contextlib import ExitStack
import heapq
import itertools
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import PropertyMock, patch

from helpers import make_lamp, peer
from test_so2r import radio
import pingpong_keys as keys
from pingpong_interlock_net import Frame
from pingpong_lamp_interlock import LampInterlock


class LampLAN:
    """Delays are directional and measured in integer microseconds."""
    def __init__(self, stack, participants="mabr"):
        self.prepare(stack, participants)
        for node in self.ip:
            path = self.folder / node / "pingpong.ini"
            app = make_lamp(node_id=node, settings=SimpleNamespace(path=path), relay_on=False,
                            local={"127.0.0.1", self.ip[node]}, local_nets={self.ip[node]})
            self.stations[node] = app
            app.claim_lock = LampInterlock(app, self.ip, host=node, send=self.queue)
            app.key_watcher = keys.KeyWatcher(lambda: None, should_block=app._keys_to_block,
                                               intercept_send=app.claim_lock.intercept,
                                               on_cancel_send=app.claim_lock.cancel_press)
        for node, app in self.stations.items():
            for other, remote in self.stations.items():
                if node != other:
                    peer(app, other, [self.ip[other]], interlock=remote.claim_lock.capability)
            app._i_am_master = node == "m"
            app._master_peer = app.peers.get("m")
            self.radio(node, False)
        self.tick()
        self.until(500_000)

    def prepare(self, stack, participants):
        self.now = 0
        self.heap = []
        self.serial = itertools.count()
        self.stations = {}
        self.sender = None
        self.keys = []
        self.focus = 42
        self.legs = {}
        self.copies = lambda frame, target: (0,)
        self.ip = {h: f"10.0.0.{i}" for i, h in enumerate(participants, 1)}
        self.folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for h in self.ip:
            (self.folder / h).mkdir()
        for clock in ("time.time", "time.monotonic"):
            stack.enter_context(patch(clock, lambda: 100 + self.now / 1_000_000))
        for fn in ("ctrl_down", "shift_down", "alt_down"):
            stack.enter_context(patch.object(keys, fn, return_value=False))
        stack.enter_context(patch.object(keys.KeyWatcher, "healthy", new_callable=PropertyMock, return_value=True))
        stack.enter_context(patch.object(keys, "foreground_window", lambda: self.focus))
        stack.enter_context(patch.object(keys, "n1mm_active", return_value=True))
        stack.enter_context(patch.object(keys, "press_key", self.replay))

    def radio(self, node, tx, *, run=None, src="127.0.0.1", relayed=False, **kwargs):
        data = radio(tx=tx, run=node in "rm" if run is None else run, **kwargs)
        self.stations[node].on_packet(src, data, relayed=relayed)

    def queue(self, frame):
        for target in self.ip:
            if frame.target in ("*", target):
                for extra in self.copies(frame, target):
                    when = self.now + self.legs.get((frame.sender, target), 0) + extra
                    heapq.heappush(self.heap, (when, next(self.serial), target, frame.encode()))

    def tick(self):
        for app in self.stations.values():
            app.claim_lock.tick()
        heapq.heappush(self.heap, (self.now + 120_000, next(self.serial), None, None))

    def until(self, stop):
        while self.heap and self.heap[0][0] <= stop:
            self.now, _, target, data = heapq.heappop(self.heap)
            if target is None:
                self.tick()
                continue
            frame = Frame.decode(data)
            self.sender = target
            self.stations[target].on_interlock(self.ip[frame.sender], frame)
        self.now = stop

    def replay(self, vk):
        hook = self.stations[self.sender].key_watcher
        if hook.decide(vk, keys.LLKHF_INJECTED, keys.WM_KEYDOWN) is not None:
            raise AssertionError("injected replay was intercepted")
        self.keys.append((self.sender, vk, self.now))
        return True

    def key(self, node, vk=0x70):
        hook = self.stations[node].key_watcher
        result = hook.decide(vk, 0, keys.WM_KEYDOWN, foreground=lambda: keys.N1MM_EXE)
        hook.decide(vk, 0, keys.WM_KEYUP, foreground=lambda: keys.N1MM_EXE)
        return result

    def run_tx(self, node="r", **kwargs):
        self.radio(node, True, caption="F1 CQ", **kwargs)
        self.radio(node, False, **kwargs)
        self.until(self.now + 1_000)


class LampTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.lan = LampLAN(stack)

    def test_simultaneous_claims_each_integer_rtt(self):
        net = self.lan
        net.run_tx()
        for rtt in range(1, 101):
            us = rtt * 1000
            # Alternating tick-order winners even though A always presses first.
            first, second = ("a", "b") if rtt % 2 else ("b", "a")
            for n, outward in ((first, us // 10), (second, us * 9 // 10)):
                net.legs[n, "m"] = outward
                net.legs["m", n] = us - outward
            start = net.now
            for node in "ab":
                self.assertEqual(net.key(node), "block")
            net.until(start + us)
            self.assertEqual(net.keys, [(first, 0x70, start + us)])
            net.keys.clear()
            self.assertIsNone(net.key(first, 0x2d))
            self.assertIsNone(net.key("r"))
            net.radio(first, True, caption="F2 exchange")
            net.radio(first, False)
            net.until(net.now + us)
            net.run_tx()
            net.until(net.now + 3 * us + 1_000)
            # Fresh local N1MM and hello heartbeats for the long virtual run.
            for node, app in net.stations.items():
                net.radio(node, False)
                for p in app.peers.values():
                    p.last_seen = 100 + net.now / 1_000_000

    def test_duplicate_loss_expiry_and_obsolete_focus(self):
        net = self.lan
        net.run_tx()
        # Both copies of every grant are lost until after the 250ms key TTL.
        net.copies = lambda f, t: (320_000, 340_000) if f.kind == "grant" else (0,)
        self.assertEqual(net.key("a"), "block")
        net.until(net.now + 1_200_000)
        self.assertEqual(net.keys, [])
        net.copies = lambda f, t: (50_000, 80_000) if f.kind == "grant" else (0,)
        self.assertEqual(net.key("b"), "block")
        net.focus += 1
        net.until(net.now + 400_000)
        self.assertEqual(net.keys, [])
        self.assertEqual(net.key("a", 0x0d), "block")
        net.until(net.now + 300_000)
        self.assertEqual([(n, k) for n, k, _ in net.keys], [("a", 0x0d)])

    def test_run_evidence_source_band_role_and_shared_radio_echo(self):
        net = self.lan
        net.run_tx(src=net.ip["b"], relayed=True)
        net.radio("r", True)  # shared radio can echo an uncaptioned TX
        net.radio("r", False)
        net.radio("r", False, freq="2102500")
        net.run_tx(freq="2102500")
        net.run_tx("b")  # S&P
        self.assertEqual(net.key("a"), "block")
        net.until(net.now + 200_000)
        self.assertEqual(net.keys, [])
        net.radio("r", False)
        net.run_tx()
        net.key("a")
        net.until(net.now + 200_000)
        self.assertEqual([n for n, _, _ in net.keys], ["a"])

    def test_missing_legacy_and_explicit_off(self):
        net = self.lan
        net.run_tx()
        net.stations["m"].pp_enabled = False
        net.until(net.now + 1_000_000)
        self.assertTrue(all(a.claim_lock.session.off for a in net.stations.values()))
        self.assertIsNone(net.key("a"))
        net.stations["m"].pp_enabled = True
        net.until(net.now + 1_000_000)
        self.assertEqual(net.key("a"), "block")
        net.until(net.now + 120_000)
        self.assertEqual(net.keys, [])
        for n, app in net.stations.items():
            if n != "b":
                app.peers["b"].interlock = ""
        net.until(net.now + 500_000)
        self.assertIn("compatible", net.stations["a"].claim_lock.notice())
        self.assertEqual(net.key("a"), "block")
        self.assertIsNone(net.key("r"))
        self.assertEqual(net.keys, [])

    def test_equal_arrivals_all_send_keys_and_both_processing_orders(self):
        net = self.lan
        net.run_tx()
        for station in "ab":
            net.legs[station, "m"] = 90_000
            net.legs["m", station] = 10_000
        for index, vk in enumerate(sorted(keys.PINGPONG_KEYS)):
            order = "ba" if index % 2 else "ab"
            start = net.now
            for node in order:
                self.assertEqual(net.key(node, vk), "block")
            net.until(start + 100_000)
            self.assertEqual(net.keys, [(order[0], vk, start + 100_000)])
            net.keys.clear()
            net.radio(order[0], True, caption="F2 exchange")
            net.radio(order[0], False)
            net.until(net.now + 100_000)
            net.run_tx()
            net.until(net.now + 220_000)
            for node in net.ip:
                net.radio(node, False)

    def test_one_lost_claim_recovers_and_escape_cancels_delayed_grant(self):
        net = self.lan
        net.run_tx()
        lost = []
        def lose_first_claim(frame, target):
            if frame.kind == "claim" and not lost:
                lost.append(frame)
                return ()
            return (35_000, 50_000) if frame.kind == "grant" else (0,)
        net.copies = lose_first_claim
        net.key("a")
        net.until(net.now + 200_000)
        self.assertEqual(len(lost), 1)
        self.assertEqual([n for n, _, _ in net.keys], ["a"])
        net.radio("a", True, caption="F2 exchange")
        net.radio("a", False)
        net.until(net.now + 5_000)
        net.run_tx()
        net.key("b")
        self.assertIsNone(net.key("b", keys.VK_ESCAPE))
        net.until(net.now + 300_000)
        self.assertEqual([n for n, _, _ in net.keys], ["a"])

    def test_switching_band_during_grant_and_new_run_from_former_holder(self):
        net = self.lan
        net.run_tx()
        net.legs["m", "a"] = 100_000
        net.key("a")
        net.radio("a", False, txfreq="2102500")
        # Declining the stale grant advances the turn; wait for the new
        # turn to reach this station on the same delayed downlink.
        net.until(net.now + 250_000)
        self.assertEqual(net.keys, [])
        net.radio("a", False)
        net.key("a")
        net.until(net.now + 150_000)
        self.assertEqual([n for n, _, _ in net.keys], ["a"])
        net.radio("a", True, caption="F4 call")
        net.radio("a", False)
        net.until(net.now + 1_000)
        net.radio("a", False, run=True)
        net.run_tx("a", run=True)
        net.until(net.now + 250_000)
        net.key("b")
        net.until(net.now + 10_000)
        self.assertEqual([n for n, _, _ in net.keys], ["a", "b"])

    def test_master_change_delayed_old_grants_and_run_evidence(self):
        net = self.lan
        net.run_tx()
        net.copies = lambda f, t: (800_000,) if f.kind == "grant" else (0,)
        net.key("a")
        net.until(net.now + 10_000)
        for n, app in net.stations.items():
            app._i_am_master = n == "r"
            app._master_peer = app.peers.get("r")
        net.until(net.now + 1_500_000)
        self.assertEqual(net.keys, [])
        net.copies = lambda f, t: (0,)
        for n in "ab":
            net.key(n)
        net.until(net.now + 10_000)
        self.assertEqual(net.keys, [])
        net.run_tx("m")
        net.key("b")
        net.until(net.now + 10_000)
        self.assertEqual([n for n, _, _ in net.keys], ["b"])

    def test_every_peer_link_delayed_during_handoff(self):
        net = self.lan
        for rtt in range(1, 101):
            # Each pair has its own complementary one-way delays. The test
            # includes holder-to-RUN broadcasts between two non-master PCs.
            for i, (a, b) in enumerate(itertools.combinations(net.ip, 2)):
                us = (1 + (rtt - 1 + 17 * i) % 100) * 1000
                net.legs[a, b] = us // 10
                net.legs[b, a] = us - us // 10
            for n, app in net.stations.items():
                net.radio(n, False)
                for p in app.peers.values():
                    p.last_seen = 100 + net.now / 1_000_000
            net.run_tx()
            net.until(net.now + 350_000)
            net.key("a")
            net.key("b")
            net.until(net.now + 150_000)
            self.assertEqual(len(net.keys), 1)
            owner = net.keys[0][0]
            other = "a" if owner == "b" else "b"
            net.radio(owner, True, caption="F4 call")
            net.radio(owner, False)
            net.until(net.now + 150_000)
            # Duplicate RUN witnesses and hold revocations in the network.
            net.copies = lambda f, t: (100_000, 120_000) if f.kind == "revoke" else (0,)
            net.run_tx()
            self.assertIsNone(net.key(owner, 0x71))
            net.radio(owner, True, caption="F2 exchange")
            net.radio(owner, False)
            net.until(net.now + 400_000)
            net.key(other)
            net.until(net.now + 150_000)
            self.assertEqual(len(net.keys), 1)
            net.copies = lambda f, t: (0,)
            net.run_tx("m")
            net.until(net.now + 500_000)
            net.key(other, 0x2d)
            net.until(net.now + 150_000)
            self.assertEqual([n for n, _, _ in net.keys], [owner, other])
            net.keys.clear()
            net.radio(other, True, caption="F2 exchange")
            net.radio(other, False)
            net.until(net.now + 150_000)


class MultiStationTest(unittest.TestCase):
    def test_four_simultaneous_inbands_all_arrival_orders(self):
        with ExitStack() as stack:
            net = LampLAN(stack, "mrabcd")
            for order in itertools.permutations("abcd"):
                for n, app in net.stations.items():
                    net.radio(n, False)
                    for p in app.peers.values():
                        p.last_seen = 100 + net.now / 1_000_000
                net.run_tx()
                for n in order:
                    net.legs[n, "m"] = 50_000
                    net.legs["m", n] = 50_000
                    self.assertEqual(net.key(n), "block")
                net.until(net.now + 120_000)
                self.assertEqual([n for n, _, _ in net.keys], [order[0]])
                net.keys.clear()
                net.radio(order[0], True, caption="F2 exchange")
                net.radio(order[0], False)
                net.until(net.now + 100_000)
                net.run_tx()
                net.until(net.now + 200_000)

    def test_independent_owners_on_two_bands(self):
        with ExitStack() as stack:
            net = LampLAN(stack, "mrabcd")
            for n in "mbd":
                net.radio(n, False, freq="701500")
            net.run_tx()
            net.run_tx("m", freq="701500")
            for n in "abcd":
                net.key(n)
            net.until(net.now + 1_000)
            self.assertEqual([n for n, _, _ in net.keys], ["a", "b"])
            for n, freq in (("a", "1409478"), ("b", "701500")):
                net.radio(n, True, freq=freq, caption="F2 exchange")
                net.radio(n, False, freq=freq)
            net.until(net.now + 1_000)
            net.run_tx("m", freq="701500")
            net.key("c")
            net.key("d")
            net.until(net.now + 1_000)
            self.assertEqual([n for n, _, _ in net.keys], ["a", "b", "d"])
