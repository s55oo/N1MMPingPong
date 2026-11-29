import itertools
import unittest

from pingpong_interlock import BandAuthority, BandClient, Marker, Turn


class FirstClaimTest(unittest.TestCase):
    def setUp(self):
        self.master = BandAuthority("session")
        self.a = BandClient("A", "session")
        self.b = BandClient("B", "session")
        self.start = Marker(self.master.turn, None, 0)

    def open_band(self):
        self.master.fence_complete()
        self.master.witnessed_run(self.start)

    def own(self):
        self.open_band()
        _, claim = self.a.press("F4", 2)
        self.assertTrue(self.master.claim(claim))
        self.assertEqual(self.a.grant(claim, 1, True), ("send", "F4"))
        self.a.radio_edge(True)
        self.a.radio_edge(False)
        return claim

    def test_open_requires_fence_then_run(self):
        _, claim = self.a.press("F4", 2)
        self.master.witnessed_run(self.start)
        self.assertFalse(self.master.claim(claim))
        self.master.fence_complete()
        self.assertFalse(self.master.claim(claim))
        self.master.witnessed_run(self.start)
        self.assertTrue(self.master.claim(claim))

    def test_first_request_received_wins_both_arrival_orders(self):
        for order in itertools.permutations(("A", "B")):
            with self.subTest(order=order):
                master = BandAuthority("session")
                master.fence_complete()
                master.witnessed_run(self.start)
                clients = {name: BandClient(name, "session") for name in order}
                claims = [clients[name].press("F1", 1)[1] for name in order]
                self.assertTrue(master.claim(claims[0]))
                self.assertFalse(master.claim(claims[1]))
                self.assertTrue(master.claim(claims[0]))
                delivered = [clients[order[0]].grant(claims[0], .1, True) for _ in range(2)]
                self.assertEqual(delivered, [("send", "F1"), ("duplicate", None)])

    def test_repeats_invalidate_an_earlier_run_witness(self):
        self.own()
        first = self.a.marker()
        self.master.witnessed_run(first)
        self.assertEqual(self.a.press("Enter", 3)[0], "pass")
        self.assertFalse(self.a.revoke(first))
        self.a.radio_edge(True)
        self.a.radio_edge(False)
        self.assertFalse(self.a.revoke(first))
        latest = self.a.marker()
        self.master.witnessed_run(latest)
        self.assertTrue(self.a.revoke(latest))
        self.assertTrue(self.a.revoke(latest))
        self.assertFalse(self.master.disarmed("B", latest))
        self.assertTrue(self.master.disarmed("A", latest))
        self.assertFalse(self.master.disarmed("A", latest))
        self.b.advance(self.master.turn)
        _, next_claim = self.b.press("Insert", 4)
        self.assertTrue(self.master.claim(next_claim))
        self.assertEqual(self.b.grant(next_claim, 3, True), ("send", "Insert"))
        self.master.witnessed_run(first)
        self.assertIsNone(self.master.revocation)

    def test_expiry_and_focus_loss_never_replay(self):
        self.open_band()
        for now, eligible in ((1, False), (2, True)):
            self.a.advance(self.master.turn)
            _, claim = self.a.press("Enter", 2)
            self.assertTrue(self.master.claim(claim))
            self.assertEqual(self.a.grant(claim, now, eligible), ("unused", None))
            self.assertEqual(self.a.grant(claim, 0, True), ("unused", None))
            self.assertFalse(self.master.unused("B", claim))
            self.assertTrue(self.master.unused("A", claim))

    def test_old_session_and_initial_run_cannot_clear_new_owner(self):
        claim = self.own()
        self.master.witnessed_run(self.start)
        self.master.witnessed_run(Marker(Turn("other", 0), claim, 1))
        self.assertIsNone(self.master.revocation)
        self.assertFalse(self.master.claim(self.b.press("F1", 5)[1]))


class FenceTest(unittest.TestCase):
    def test_out_of_order_proposals_partition_and_restart(self):
        from pingpong_interlock import Ballot, Fence, Voter

        old, new = Ballot(1, "R"), Ballot(2, "B")
        fence = Fence(new, ["R", "A", "B"])
        disk = {}
        disarmed = []
        def voter(name):
            return Voter(disk.get(name), lambda ballot: disk.update({name: ballot}),
                         lambda: disarmed.append(name))
        for name in ("A", "R"):
            self.assertTrue(voter(name).promise(new))
            fence.acknowledge(name, new)
        fence.acknowledge("B", old)
        fence.acknowledge("extra", new)
        self.assertFalse(fence.complete)
        self.assertFalse(voter("A").promise(old))
        self.assertFalse(voter("A").promise(new))  # cold restart cannot revive a grant
        self.assertTrue(voter("B").promise(new))
        fence.acknowledge("B", new)
        self.assertTrue(fence.complete)
        self.assertEqual(disarmed, ["A", "R", "B"])

    def test_failed_promise_disarms_and_never_acknowledges(self):
        from pingpong_interlock import Ballot, Voter
        from unittest.mock import Mock
        disarm = Mock()
        voter = Voter(None, Mock(side_effect=OSError), disarm)
        with self.assertRaises(OSError):
            voter.promise(Ballot(1, "M"))
        disarm.assert_called_once_with()
        self.assertIsNone(voter.active)


class KeyboardClaimTest(unittest.TestCase):
    def test_first_covered_key_replays_once_when_still_eligible(self):
        import pingpong_keys as keys

        master = BandAuthority("epoch")
        master.fence_complete()
        master.witnessed_run(Marker(master.turn, None, 0))
        client = BandClient("A", "epoch")
        issued = []

        def intercept(vk):
            action, claim = client.press(vk, 1)
            if claim:
                issued.append(claim)
            return action != "pass"

        hook = keys.KeyWatcher(lambda: None, intercept_send=intercept)
        def key(vk, kind=keys.WM_KEYDOWN, fg=keys.N1MM_EXE, flags=0):
            return hook.decide(vk, flags, kind, foreground=lambda: fg)
        self.assertIsNone(key(0x70, fg="other.exe"))
        self.assertIsNone(key(0x70, flags=keys.LLKHF_ALTDOWN))
        self.assertEqual(key(0x70), "block")
        self.assertEqual(key(0x70), "block")
        self.assertEqual(len(issued), 1)
        claim, = issued
        self.assertTrue(master.claim(claim))
        self.assertEqual(client.grant(claim, .03, True), ("send", 0x70))
        self.assertEqual(client.grant(claim, .04, True), ("duplicate", None))
        self.assertIsNone(key(0x70, flags=keys.LLKHF_INJECTED))
        self.assertEqual(key(0x70, keys.WM_KEYUP, fg="other.exe"), "block")
        self.assertIsNone(key(0x70))
        self.assertEqual(len(issued), 1)


class WireTest(unittest.TestCase):
    def test_only_owner_can_claim_or_disarm(self):
        from pingpong_interlock_net import Frame, authority_reply
        from dataclasses import replace
        master = BandAuthority("E")
        master.fence_complete()
        master.witnessed_run(Marker(master.turn, None, 0))
        first = Frame("claim", "A", "M", "21", master.turn, "A", 1)
        self.assertEqual(Frame.decode(first.encode()), first)
        self.assertIsNone(authority_reply(master, replace(first, sender="B")))
        self.assertEqual(authority_reply(master, first), "grant")
        self.assertEqual(authority_reply(master, replace(first, sender="B", owner="B")), "deny")
        proof = replace(first, kind="run", sender="R", activity=2)
        authority_reply(master, proof)
        authority_reply(master, replace(proof, kind="ack", sender="B"))
        self.assertEqual(master.owner, first.claim())
        authority_reply(master, replace(proof, kind="ack", sender="A"))
        self.assertTrue(master.open)
        self.assertIsNone(authority_reply(master, first))

    def test_invalid_frames(self):
        from pingpong_interlock_net import Frame
        for data in (b"PPI1{", b"PPI1[]", b"PPI1" + b" " * 1024,
                     b'PPI1["claim","A","M","14","E",0,"",0,0]',
                     b'PPI1["claim","A","M","14","E",true,"A",1,0]'):
            self.assertIsNone(Frame.decode(data))
