"""Callbook panel: Callbooker's lookups inside the lamp, cache shared over 46070."""
import json
import os
import tempfile
import time
import unittest

import pingpong_callbook as cb

DAVE = {"name": "Dave Smith", "state": "MA", "cqzone": "5", "grid": "FN42", "country": "United States"}
DAVE4 = dict(DAVE, cqzone="4")
HANS = {"name": "Hans", "state": "HE", "cqzone": "14", "grid": "jn49aa", "country": "Germany"}


class RenderTest(unittest.TestCase):
    def test_three_agree_green_and_collapsed(self):
        self.assertEqual(cb.render([DAVE, DAVE, DAVE], set()), ("Dave - MA/5", cb.TEXT_AGREE, True))

    def test_two_agree_yellow(self):
        self.assertEqual(cb.render([DAVE, DAVE], set()), ("Dave - MA/5", cb.TEXT_PARTIAL, True))

    def test_disagreement_shows_every_source(self):
        text, colour, _ = cb.render([DAVE, DAVE4, DAVE], set())
        self.assertEqual(text, "Dave - MA/5 MA/4 MA/5")
        self.assertEqual(colour, cb.TEXT_PARTIAL)  # two of three match

    def test_pending_and_empty_slots(self):
        self.assertEqual(cb.render([None, None], {0, 1})[0], cb.SLOT_PENDING)
        self.assertEqual(cb.render([DAVE, None, {}], {1})[0], "Dave - MA/5 … ·")

    def test_dx_drops_the_foreign_state(self):
        self.assertEqual(cb.render([HANS, HANS], set())[0], "Hans - 14")

    def test_vhf_shows_the_locator(self):
        self.assertEqual(cb.render([HANS, dict(HANS, grid="JN49AB")], set(), vhf=True)[0],
                         "Hans - JN49AA - JN49AB")

    def test_failed_and_no_data(self):
        self.assertEqual(cb.render([None, None], set())[:2], ("lookup failed", cb.TEXT_DEFAULT))
        self.assertEqual(cb.render([{}, None], set())[0], "no data")

    def test_placeholder_name_is_ignored(self):
        self.assertEqual(cb.best_name([{"name": "Unknown OM"}, {"name": "Bob Jones"}]), "Bob")


class PacketTest(unittest.TestCase):
    def test_roundtrip_and_checks(self):
        packet = cb.make_packet("entry", call="k1ar", sources=[DAVE], ts=100.0)
        msg = cb.parse_packet(packet)
        self.assertEqual((msg["k"], msg["call"], msg["sources"][0]["state"]), ("entry", "K1AR", "MA"))
        self.assertNotIn("password", json.dumps(msg))
        self.assertEqual(cb.parse_packet(cb.make_packet("req", call="s55oo"))["call"], "S55OO")
        self.assertEqual(cb.parse_packet(cb.make_packet("sync", since=5))["since"], 5.0)
        for bad in (b"PPK1not json", b"PPK1[]", cb.CB_MAGIC + b'{"v":2,"k":"req","call":"X"}',
                    cb.CB_MAGIC + b'{"v":1,"k":"entry","call":"X","sources":"no","ts":1}',
                    cb.CB_MAGIC + b'{"v":1,"k":"entry","call":"","sources":[{}],"ts":1}',
                    cb.CB_MAGIC + b'{"v":1,"k":"other"}', b"PPR1xxxx"):
            self.assertIsNone(cb.parse_packet(bad), bad)

    def test_long_values_are_cut(self):
        msg = cb.parse_packet(cb.make_packet("entry", call="K1AR", sources=[{"name": "x" * 200}], ts=1))
        self.assertEqual(len(msg["sources"][0]["name"]), 40)


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.engine = cb.CallbookEngine(os.path.join(tempfile.mkdtemp(), "cache.json"),
                                        self.sent.append, persist=False)
        self.calls = []

        def source(answer):
            def fn(call, timeout=15):
                self.calls.append(call)
                return answer
            return fn

        self.engine.chain = lambda vhf: (source(DAVE), source(DAVE), source(DAVE))
        self.engine._lookup = self._lookup_now  # no threads in the test

    def _lookup_now(self, call, generation):
        for index, fn in enumerate(self.engine._chain):
            self.engine.inbox.put(("result", (call, generation, index, fn(call)), None))

    def kinds(self):
        return [cb.parse_packet(p)["k"] for p in self.sent]

    def test_debounce_then_lan_grace_then_online(self):
        t = 1000.0
        self.engine.on_call("k1ar", 14.025)
        self.engine.tick(t)
        self.assertEqual(self.engine.current, "")  # still within the debounce
        self.engine.tick(t + cb.CB_DEBOUNCE)
        self.assertEqual(self.engine.current, "K1AR")
        self.assertEqual(self.kinds(), ["req"])  # ask the other lamps first
        self.assertEqual(self.calls, [])
        self.engine.tick(t + cb.CB_DEBOUNCE + cb.CB_GRACE)  # nobody answered
        self.engine.tick(t + 1)
        self.assertEqual(self.calls, ["K1AR"] * 3)
        call, text, colour, active, resolved = self.engine.view()
        self.assertEqual((call, text, colour, resolved), ("K1AR", "Dave - MA/5", cb.TEXT_AGREE, "online"))
        self.assertEqual(self.kinds(), ["req", "entry"])  # shared after the lookup

    def test_second_time_from_the_cache(self):
        self.test_debounce_then_lan_grace_then_online()
        self.engine.on_call("S55OO")
        self.engine.tick(2000)
        self.engine.tick(2001)
        self.engine.on_call("K1AR")
        self.engine.tick(3000)
        self.engine.tick(3001)
        self.assertEqual(self.engine.view()[4], "local")
        self.assertEqual(self.calls.count("K1AR"), 3)  # no new internet lookup

    def test_answer_from_another_lamp_skips_the_internet(self):
        self.engine.on_call("K1AR")
        self.engine.tick(1000)
        self.engine.tick(1000.4)
        entry = cb.make_packet("entry", call="K1AR", sources=[DAVE, DAVE, DAVE], ts=time.time() - 60)
        self.engine.on_share(entry)
        self.engine.tick(1000.41)
        self.engine.tick(1001)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.engine.view()[4], "LAN")

    def test_request_is_answered_from_the_cache(self):
        self.engine.cache.put("K1AR", [DAVE, DAVE, DAVE])
        self.engine.on_share(cb.make_packet("req", call="K1AR"))
        self.engine.on_share(cb.make_packet("req", call="NOBODY"))
        self.engine.tick(1000)
        self.assertEqual(self.kinds(), ["entry"])

    def test_old_answers_are_dropped(self):
        self.engine._lookup = lambda call, generation: None  # answers come later
        self.engine.on_call("K1AR")
        self.engine.tick(1000)
        self.engine.tick(1000.4)
        old_generation = self.engine._generation
        self.engine.on_call("S55OO")
        self.engine.tick(1001)
        self.engine.tick(1001.4)
        self.engine.inbox.put(("result", ("K1AR", old_generation, 0, DAVE), None))
        self.engine.tick(1002)
        self.assertEqual(self.engine.current, "S55OO")
        self.assertEqual(self.engine.slots, [None, None, None])

    def test_sync_is_sent_once_after_start_and_answered_slowly(self):
        self.engine.start(delay=5)
        t = time.time()
        self.engine.tick(t)
        self.engine.tick(t + 6)
        self.engine.tick(t + 7)
        self.assertEqual(self.kinds(), ["sync"])
        del self.sent[:]
        for n in range(cb.CB_SYNC_CAP + 20):
            self.engine.cache.merge("C{}".format(n), [DAVE], t - 1000 + n)
        old_rate, cb.CB_SYNC_RATE = cb.CB_SYNC_RATE, 100000
        try:
            self.engine.on_share(cb.make_packet("sync", since=0))
            self.engine.tick(t + 8)
            self.engine._sync_thread.join(5)
            self.assertEqual(len(self.sent), cb.CB_SYNC_CAP)  # capped
            self.assertEqual(cb.parse_packet(self.sent[0])["call"], "C319")  # newest first
            self.engine.on_share(cb.make_packet("sync", since=0))
            self.engine.tick(t + 9)  # a second sync inside 30 s is ignored
            self.assertEqual(len(self.sent), cb.CB_SYNC_CAP)
        finally:
            cb.CB_SYNC_RATE = old_rate

    def test_vhf_view_and_qrz_slot(self):
        engine = cb.CallbookEngine("", lambda p: None, persist=False)
        self.assertEqual(len(engine.chain(False)), 2)  # no QRZ login: QRZCQ + HamQTH
        self.assertEqual(len(engine.chain(True)), 3)  # VHF: QRZ's public page for the locator
        engine.set_logins("me", "secret")
        self.assertEqual(len(engine.chain(False)), 3)
        engine.set_logins()
        engine._lookup = lambda call, generation: None
        engine.on_call("OE1ABC", 144.3)
        engine.tick(1)
        engine.tick(2)
        self.assertTrue(engine.vhf)


class LampHookTest(unittest.TestCase):
    def test_only_lookupinfo_from_this_pc_starts_a_lookup(self):
        from helpers import make_lamp

        app = make_lamp()
        got = []

        class Engine:
            def on_call(self, call, mhz):
                got.append((call, mhz))

            def on_share(self, data):
                got.append(("share", data))

        app.callbook = Engine()
        app._callbook_packet(b"<?xml version=\"1.0\"?><lookupinfo><call>k1ar</call>"
                             b"<rxfreq>1402500</rxfreq></lookupinfo>")
        app._callbook_packet(b"<RadioInfo><Freq>1402500</Freq></RadioInfo>")
        app._callbook_packet(b"<contactinfo><call>dl1abc</call></contactinfo>")
        self.assertEqual(got, [("K1AR", 14.025)])
        app.on_callbook(list(app.local)[0], b"PPK1{}")  # our own message back
        app.on_callbook("10.0.0.9", b"PPK1{}")
        self.assertEqual(got[-1], ("share", b"PPK1{}"))
        self.assertEqual(len(got), 2)

    def test_lamp_without_callbook_ignores_everything(self):
        from helpers import make_lamp

        app = make_lamp()
        app._callbook_packet(b"<lookupinfo><call>k1ar</call></lookupinfo>")
        app.on_callbook("10.0.0.9", b"PPK1{}")
        app._callbook_update(1.0)

    def test_old_lamps_ignore_the_messages(self):
        from helpers import m

        packet = cb.make_packet("req", call="K1AR")
        self.assertIsNone(m.parse_command(packet))
        self.assertIsNone(m.parse_relay(packet))
        self.assertFalse(m.parse_hello(packet))
        self.assertEqual(m.CALLBOOK_MAGIC, cb.CB_MAGIC)


if __name__ == "__main__":
    unittest.main()
