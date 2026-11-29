from collections import deque
import tempfile
import unittest
from pathlib import Path

from pingpong_interlock_net import Frame
from pingpong_interlock_session import PromiseFile, StationSession


class Network:
    def __init__(self, folder):
        self.queue = deque()
        self.root = Path(folder)
        self.nodes = {}
        self.hosts = {"M", "A", "B", "R"}
        for host in self.hosts:
            self.start(host, host)
        self.configure("M")
        self.keys = []
        self.now = 0

    def start(self, host, node):
        self.nodes[host] = StationSession(node, host, self.hosts, PromiseFile(self.root / host),
                                          lambda msg: self.queue.append(msg.encode()))

    def configure(self, master):
        peers = {h: (s.node, s.capability) for h, s in self.nodes.items()}
        for s in self.nodes.values():
            s.configure(peers, self.nodes[master].node)

    def pump(self, drop=lambda frame: False):
        for _ in range(1500):
            if not self.queue:
                return
            msg = Frame.decode(self.queue.popleft())
            if drop(msg):
                continue
            for station in self.nodes.values():
                if msg.target not in ("*", station.node):
                    continue
                if msg.band == "*":
                    station.receive_control(msg)
                else:
                    endpoint = station.endpoint(msg.band)
                    if endpoint:
                        endpoint.receive(msg, self.now, True, lambda key: self.keys.append((station.node, key)))
        raise AssertionError("network failed to quiesce")

    def tick(self, at):
        self.now = at
        for session in self.nodes.values():
            session.tick(at)
        self.pump()

    def initialise(self):
        self.tick(0)
        assert all(s.ready for s in self.nodes.values())
        self.nodes["M"].endpoint("21")
        self.tick(.12)
        self.nodes["R"].endpoint("21").local_edge("RUN", True)
        self.pump()


class SessionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.net = Network(tmp.name)

    def test_handoff_through_transport_and_lost_ack(self):
        net = self.net
        net.initialise()
        a, b, r = (net.nodes[h].endpoint("21") for h in ("A", "B", "R"))
        self.assertTrue(a.press("F1", net.now))
        self.assertTrue(b.press("Insert", net.now))
        net.pump()
        self.assertEqual(net.keys, [("A", "F1")])
        self.assertFalse(a.press("F2", net.now))
        a.local_edge("INB", True)
        a.local_edge("INB", False)
        net.pump()
        r.local_edge("RUN", True)
        net.pump(lambda msg: msg.kind == "ack")
        self.assertTrue(b.press("F4", net.now))
        net.pump()
        self.assertEqual(net.keys, [("A", "F1")])
        net.tick(.4)
        net.tick(.6)
        self.assertTrue(b.press("Enter", net.now))
        net.pump()
        self.assertEqual(net.keys, [("A", "F1"), ("B", "Enter")])

    def test_cold_restart_requires_all_votes_and_fresh_run(self):
        net = self.net
        net.initialise()
        a = net.nodes["A"].endpoint("21")
        a.press("F1", net.now)
        net.pump()
        net.start("M", "NEW")
        net.configure("M")
        net.nodes["M"].tick(.4)
        net.pump(lambda msg: msg.kind == "promise" and msg.sender == "A")
        self.assertFalse(any(s.ready for s in net.nodes.values()))
        for at in (1, 2, 3):
            net.tick(at)
        self.assertTrue(all(s.ready for s in net.nodes.values()))
        b = net.nodes["B"].endpoint("21")
        b.press("F4", net.now)
        net.pump()
        self.assertEqual(net.keys, [("A", "F1")])
