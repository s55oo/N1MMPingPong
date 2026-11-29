"""Rolling updates and automatic enrollment through real desktop hello and key paths."""
from contextlib import ExitStack
import heapq
import unittest
from unittest.mock import patch

from helpers import make_lamp
import pingpong_keys as keys
import pingpong_net as net
from pingpong_lamp_interlock import LampInterlock
from pingpong_update import Settings
from test_interlock_lamps import LampLAN


class AutoLAN(LampLAN):
    """The election uses only hellos actually delivered within a network group."""

    def __init__(self, stack, *, groups=("mabr",), seeds=(), legacy=None):
        self.groups = groups
        self.online = set("mabr")
        self.legacy = dict(legacy or {})
        self.seeds = dict(seeds)
        self.prepare(stack, "mabr")
        self.boot = dict.fromkeys(self.online, 0)
        self.next_hello = dict.fromkeys(self.online, 0)
        for host in sorted(self.online):
            self.start(host)
        self.tick()

    def start(self, host):
        self.online.add(host)
        self.boot[host] += 1
        node = f"{host}-{self.boot[host]}"
        self.ip[node] = self.ip[host]  # source address for delayed frames after restart
        settings = Settings(self.folder / host)
        app = make_lamp(node_id=node, settings=settings, local={"127.0.0.1", self.ip[host]},
                        local_nets={self.ip[host]}, relay_on=False, n1mm_master=host == "m",
                        started=100 + self.now / 1_000_000)
        self.stations[host] = app
        app.claim_lock = None if host in self.legacy else LampInterlock(
            app, self.seeds.get(host, ()), host=host, send=self.queue, automatic=True, state_dir=self.folder / host / "state")
        # Install the actual desktop keyboard callbacks with only the Windows hook mocked.
        with patch.object(keys.KeyWatcher, "start", return_value=True):
            assert app._start_keys()
        self.next_hello[host] = self.now
        self.radio(host, False)

    def connected(self, sender, target):
        return (sender in self.online and target in self.online and
                any(sender in group and target in group for group in self.groups))

    def queue(self, frame):
        sender = frame.sender.split("-")[0]
        for host, app in self.stations.items():
            if frame.target in ("*", app.node_id) and self.connected(sender, host):
                for extra in self.copies(frame, host):
                    heapq.heappush(self.heap, (self.now + 20_000 + extra, next(self.serial),
                                              host, frame.encode()))

    def hello(self, host):
        app = self.stations[host]
        state = app._hello_state()
        version = net.__version__
        if host in self.legacy:
            version, state["interlock"] = self.legacy[host]
        with patch.object(net, "__version__", version):
            data = net.make_hello(app.node_id, host, [self.ip[host]], **state)
        for other in sorted(self.online):
            if self.connected(host, other):
                self.stations[other].on_hello(self.ip[host], net.parse_hello(data))

    def tick(self):
        for host in sorted(self.online):
            app = self.stations[host]
            if self.now >= self.next_hello[host] or app.hello_now.is_set():
                app.hello_now.clear()
                self.next_hello[host] = self.now + 3_000_000
                self.radio(host, False)  # N1MM keepalive
                self.hello(host)
        for host in sorted(self.online):
            app = self.stations[host]
            with patch("socket.gethostname", return_value=host):
                master = app._pick_master(100 + self.now / 1_000_000)
            app._i_am_master = master == "me"
            app._master_peer = None if master == "me" else master
            if app.claim_lock:
                app.claim_lock.tick()
        heapq.heappush(self.heap, (self.now + 120_000, next(self.serial), None, None))

    def settle(self, seconds=16):
        self.until(self.now + int(seconds * 1_000_000))

    def ready(self, host):
        return self.stations[host].claim_lock.session.ready


class AutoEnrollmentTest(unittest.TestCase):
    def lan(self, **kwargs):
        stack = ExitStack()
        self.addCleanup(stack.close)
        return AutoLAN(stack, **kwargs)

    def test_empty_settings_converge_and_first_collision_has_one_winner(self):
        lan = self.lan()
        lan.settle()
        for app in lan.stations.values():
            self.assertEqual(app.claim_lock.session.roster, set("mabr"))
            self.assertTrue(app.claim_lock.session.ready)
        self.assertEqual(lan.key("a"), "block")
        lan.settle(.2)
        self.assertFalse(lan.keys, "fence alone must not open the band")
        lan.run_tx()
        lan.settle(.1)
        for host in "ab":
            self.assertEqual(lan.key(host), "block")
        lan.settle(.2)
        self.assertEqual([host for host, _, _ in lan.keys], ["a"])
        self.assertIsNone(lan.key("a"))

    def test_masterless_cold_partition_cannot_open_independent_band(self):
        lan = self.lan(groups=("ma", "rb"))
        lan.settle()
        self.assertTrue(lan.ready("a"))
        self.assertFalse(lan.ready("b"))
        for host in "mr":
            lan.run_tx(host)
        lan.settle(.15)
        for host in "ab":
            self.assertEqual(lan.key(host), "block")
        lan.settle(.2)
        self.assertEqual([entry[0] for entry in lan.keys], ["a"])
        lan.groups = ("mabr",)
        lan.settle()
        self.assertTrue(all(lan.ready(h) for h in "mabr"))
        self.assertEqual(lan.key("b"), "block")
        lan.settle(.2)
        self.assertEqual(len(lan.keys), 1, "joining the partitions needs fresh RUN evidence")

    def test_legacy_hello_blocks_then_staged_upgrade_converges(self):
        for version, capability in (("1.125", ""), ("1.126", "1-old-digest")):
            with self.subTest(version=version), ExitStack() as stack:
                lan = AutoLAN(stack, legacy={"b": (version, capability)})
                lan.settle()
                self.assertFalse(lan.ready("a"))
                self.assertIn("b", lan.stations["a"].claim_lock.session.reason)
                lan.run_tx()
                self.assertEqual(lan.key("a"), "block")
                lan.settle(.3)
                self.assertEqual(lan.keys, [])
                del lan.legacy["b"]
                lan.start("b")
                lan.settle(20)
                self.assertTrue(all(lan.ready(host) for host in "mabr"))
                lan.run_tx()
                lan.settle(.15)
                self.assertEqual(lan.key("b"), "block")
                lan.settle(.2)
                self.assertEqual([entry[0] for entry in lan.keys], ["b"])

    def test_missing_holder_survives_anchor_restart_and_rejoins_with_new_boot(self):
        lan = self.lan()
        lan.settle()
        lan.run_tx()
        lan.settle(.15)
        lan.key("a")
        lan.settle(.2)
        self.assertEqual([entry[0] for entry in lan.keys], ["a"])
        lan.online.remove("a")
        lan.start("m")
        lan.settle(20)
        self.assertEqual(lan.stations["m"].claim_lock.missing_hosts(), {"a"})
        self.assertFalse(lan.ready("b"))
        lan.run_tx()
        self.assertEqual(lan.key("b"), "block")
        lan.settle(.3)
        self.assertEqual(len(lan.keys), 1)
        lan.start("a")
        lan.settle()
        self.assertTrue(all(lan.ready(h) for h in "mabr"))
        self.assertEqual(lan.key("b"), "block")
        lan.settle(.2)
        self.assertEqual(len(lan.keys), 1)
        lan.run_tx()
        lan.settle(.15)
        lan.key("b")
        lan.settle(.2)
        self.assertEqual([entry[0] for entry in lan.keys], ["a", "b"])

    def test_missing_station_can_be_retired_from_master_menu(self):
        lan = self.lan()
        lan.settle()
        lan.online.remove("a")  # station is powered down before the operator confirms retirement
        lan.settle()
        master = lan.stations["m"]
        self.assertEqual(master.claim_lock.missing_hosts(), {"a"})
        with patch("pingpong_lamp_menu.messagebox.askyesno", return_value=False):
            master._retire_interlock_pcs()
        self.assertEqual(master.claim_lock.missing_hosts(), {"a"})
        with patch("pingpong_lamp_menu.messagebox.askyesno", return_value=True):
            master._retire_interlock_pcs()
        lan.settle()
        for host in lan.online:
            self.assertTrue(lan.ready(host))
            self.assertEqual(lan.stations[host].claim_lock.session.roster, set("mbr"))
        self.assertEqual(lan.key("b"), "block")
        lan.settle(.2)
        self.assertEqual(lan.keys, [])
        lan.run_tx()
        lan.settle(.15)
        lan.key("b")
        lan.settle(.2)
        self.assertEqual([entry[0] for entry in lan.keys], ["b"])

    def test_original_enrollment_pc_can_retire_after_master_handoff(self):
        lan = self.lan()
        lan.settle()
        original, current = (lan.stations[host] for host in "mr")
        original.n1mm_master, current.n1mm_master = False, True
        original.hello_now.set()
        current.hello_now.set()
        lan.settle()
        self.assertTrue(current._i_am_master)
        self.assertFalse(original._i_am_master)

        lan.online.remove("a")
        lan.settle()
        self.assertFalse(lan.ready("b"))
        self.assertEqual(original.claim_lock.missing_hosts(), {"a"})
        self.assertFalse(current.claim_lock.missing_hosts())
        with self.assertRaisesRegex(ValueError, "original enrollment PC"):
            current.claim_lock.retire({"a"})
        with patch("pingpong_lamp_menu.messagebox.askyesno", return_value=True):
            original._retire_interlock_pcs()
        lan.settle()
        for host in lan.online:
            session = lan.stations[host].claim_lock.session
            self.assertEqual(session.roster, set("mbr"))
            self.assertEqual(session.leader, current.node_id)
            self.assertTrue(session.ready)
        lan.key("b")
        lan.settle(.2)
        self.assertEqual(lan.keys, [])
        lan.run_tx("r")
        lan.settle(.15)
        lan.key("b")
        lan.settle(.2)
        self.assertEqual([entry[0] for entry in lan.keys], ["b"])

    def test_missing_promise_prevents_admission_until_retransmission(self):
        lan = self.lan()
        lan.copies = lambda frame, target: () if frame.kind == "promise" and frame.sender == "b-1" else (0,)
        lan.settle()
        self.assertFalse(any(lan.ready(h) for h in "mabr"))
        lan.run_tx()
        self.assertEqual(lan.key("a"), "block")
        lan.settle(.3)
        self.assertEqual(lan.keys, [])
        lan.copies = lambda frame, target: (100_000, 105_000)
        lan.settle(3)
        self.assertTrue(all(lan.ready(h) for h in "mabr"))
        self.assertEqual(lan.key("a"), "block")
        lan.settle(.5)
        self.assertEqual(lan.keys, [])
        lan.copies = lambda frame, target: (0,)
        lan.run_tx()
        lan.settle(.15)
        lan.key("a")
        lan.settle(.2)
        self.assertEqual([entry[0] for entry in lan.keys], ["a"])

    def test_preexisting_roster_protects_absent_station_during_migration(self):
        lan = self.lan(seeds={"m": {"m", "a", "parked"}})
        lan.settle()
        self.assertFalse(any(lan.ready(h) for h in "mabr"))
        self.assertEqual(lan.stations["m"].claim_lock.missing_hosts(), {"parked"})
        for app in lan.stations.values():
            self.assertIn("parked", app.claim_lock.session.roster)

    def test_only_followers_old_roster_seeds_an_absent_pc_over_hello(self):
        lan = self.lan(seeds={"a": {"m", "a", "parked"}})
        anchor = lan.stations["m"]
        # This first hello is emitted before anyone has an enrollment record.
        self.assertIn("parked", anchor.peers["a-1"].interlock_seed.split(","))
        self.assertEqual(anchor.claim_lock.enrollment.seed, frozenset())
        lan.settle()
        self.assertEqual(anchor.claim_lock.missing_hosts(), {"parked"})
        for host in lan.online:
            self.assertFalse(lan.ready(host))
            self.assertEqual(lan.stations[host].claim_lock.session.roster, set("mabr") | {"parked"})

    def test_virgin_follower_joins_original_publisher_after_n1mm_master_handoff(self):
        lan = self.lan(groups=("mar", "b"))
        lan.settle()
        self.assertTrue(lan.ready("a"))
        self.assertIsNone(lan.stations["b"].claim_lock.enrollment.record)

        for host in "mr":
            app = lan.stations[host]
            app.n1mm_master = host == "r"
            app.hello_now.set()
        lan.settle()
        self.assertEqual(lan.stations["a"].claim_lock.session.leader, "r-1")
        self.assertEqual(lan.stations["r"].claim_lock.enrollment.record.anchor, "m")

        lan.groups = ("mabr",)
        lan.settle()
        for host in lan.online:
            lock = lan.stations[host].claim_lock
            self.assertTrue(lan.ready(host))
            self.assertEqual(lock.enrollment.record.anchor, "m")
            self.assertEqual(lock.session.leader, "r-1")
            self.assertEqual(lock.session.roster, set("mabr"))
        lan.run_tx("r")
        lan.settle(.15)
        self.assertEqual(lan.key("b"), "block")
        lan.settle(.2)
        self.assertEqual([entry[0] for entry in lan.keys], ["b"])
