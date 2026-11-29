import json
import unittest

import pingpong_contest as contest


class ContestStatusTest(unittest.TestCase):
    now = 36000

    def receive(self, state):
        packet = contest.MAGIC + json.dumps(dict(v=1, sent=self.now, seq=2, instance="abc",
                                                ttl=10, state=state)).encode()
        return contest.decode(packet, self.now)

    def test_timer_clear_expiry_and_local_activity(self):
        msg = self.receive(dict(category="MS", signals={"RUN": {"band": "20", "until": self.now+4},
                                                        "MULT": None}, last={"PC": self.now-50}))
        self.assertEqual(contest.display(msg, self.now, {"pc"}, True),
                         "RUN · 20 m · 0:04 left\nMULT · No new multiplier yet\nLast QSO · 0:50 ago")
        msg["_received"] -= 4
        self.assertIn("Timer clear", contest.display(msg, self.now+4, set(), False))
        self.assertEqual(contest.display(msg, self.now+11, set(), True), "Timer data unavailable")

    def test_fast_lamp_clock_cannot_clear_timer(self):
        msg = self.receive(dict(category="MS", signals={"RUN": {"band": "20", "until": self.now+4},
                                                        "MULT": None}, last={}))
        self.assertIn("0:04 left", contest.display(msg, self.now+5, set(), False))

    def test_hour_reset(self):
        self.now = 35999
        msg = self.receive(dict(category="M2", hour=9, signals={"TX1": {"band": "20", "used": 8},
                                                                "TX2": None}, last={}))
        self.assertIn("8/8", contest.display(msg, self.now, set(), False))
        msg["_received"] -= 1
        self.assertIn("Waiting for current-hour", contest.display(msg, self.now+1, set(), False))

    def test_activity_and_invalid_state(self):
        self.assertEqual(contest.display(self.receive(dict(category="activity", signals={}, last={})),
                                         self.now, set(), False), "")
        activity = self.receive(dict(category="activity", signals={}, last={}))
        self.assertEqual(contest.display(activity, self.now+11, set(), False), "")
        conflicting = {"band": "20", "used": 1, "until": "invalid"}
        self.assertIsNone(self.receive(dict(category="M2", hour=10, signals={"TX1": conflicting, "TX2": None}, last={})))
        self.assertIsNone(self.receive(dict(category="MS", signals={}, last={})))
        self.assertEqual(contest.display(self.receive(None), self.now, set(), True), "")


class LampRelayTest(unittest.TestCase):
    def test_external_gap_resume_and_native_takeover(self):
        from unittest.mock import Mock, patch
        from test_band_alert import band_lamp
        import pingpong_contest_log as log

        master = band_lamp(_i_am_master=True, _contest_selection=None, _contest_folder="",
                           _contest_radio_seen=100)
        master.stop = Mock()
        client = band_lamp()
        state = {"category": "MS", "signals": {"RUN": None, "MULT": None}, "last": {}}
        clock = [100]
        forwarded = []

        def send(share, data):
            self.assertTrue(client._contest_take(data, "master"))
            forwarded.append(client._contest_msg["instance"])

        def external(seq):
            msg = dict(v=1, instance="external", seq=seq, sent=clock[0], ttl=10, state=state)
            master.on_band_local("127.0.0.1", contest.MAGIC + json.dumps(msg).encode())

        with patch.object(log, "MasterLog") as lookup, patch("time.time", side_effect=lambda: clock[0]), \
                patch("time.monotonic", side_effect=lambda: clock[0]), patch("pingpong_lamp_band.send_relay", side_effect=send):
            db = lookup.return_value
            db.detail = "test log"
            db.reader.warnings.packet.return_value = []
            db.read.return_value = state
            db.external_allowed = True
            master.stop.is_set.side_effect = [False] * 5 + [True]

            def tick(delay):
                if clock[0] == 100:
                    external(1)
                    clock[0] += 11
                    return
                if clock[0] == 111:
                    self.assertGreaterEqual(clock[0], client._contest_expires)
                    external(2)
                    db.external_allowed = False
                elif clock[0] == 113:
                    external(3)  # ignored while native owns the feed
                    db.external_allowed = True
                elif clock[0] == 115:
                    db.external_allowed = False
                clock[0] += 2
            master.stop.wait.side_effect = tick
            log.publish_loop(master)
        self.assertEqual(len(forwarded), 4)
        self.assertEqual(forwarded[:2], ["external", "external"])
        self.assertEqual(len(set(forwarded[1:])), 3)

    def test_master_only_ordering_expiry_and_handoff(self):
        import time
        from unittest.mock import Mock, patch
        from helpers import Var, peer
        from test_band_alert import band_lamp

        now = int(time.time())
        msg = dict(v=1, sent=now, seq=2, instance="timer", ttl=10,
                   state=dict(category="MS", signals={"RUN": {"band": "20", "until": now+120},
                                                       "MULT": None}, last={}))
        packet = contest.MAGIC + json.dumps(msg).encode()
        master = band_lamp(_i_am_master=True)
        lamp = band_lamp(var_last_qso=Var(False), _contest_label=Mock())
        with patch("pingpong_lamp_band.send_relay") as relay:
            master.on_band_local("127.0.0.1", packet)
            relay.assert_called_once_with(master._share, packet)
        lamp._master_peer = peer(lamp, "master", ["10.0.0.2"])
        lamp.on_band("10.0.0.3", packet)
        self.assertIsNone(getattr(lamp, "_contest_msg", None))
        lamp.on_band("10.0.0.2", packet)
        lamp.on_band("10.0.0.2", contest.MAGIC + json.dumps(dict(msg, seq=1, state=None)).encode())
        lamp._band_update_body(now)
        self.assertIn("2:00 left", lamp._contest_text)
        lamp._master_peer = None
        lamp._band_update_body(now + 1)
        self.assertEqual(lamp._contest_text, "Timer data unavailable")
        lamp._master_peer = peer(lamp, "master", ["10.0.0.2"])
        newer = dict(msg, instance="new", seq=1, state=None)
        lamp.on_band("10.0.0.2", contest.MAGIC + json.dumps(newer).encode())
        lamp.on_band("10.0.0.2", contest.MAGIC + json.dumps(dict(msg, seq=4)).encode())
        lamp._band_update_body(now)
        self.assertEqual(lamp._contest_text, "")

    def test_local_activity_and_clock_correction(self):
        import time
        from unittest.mock import Mock, patch
        from helpers import Var
        from test_band_alert import band_lamp

        lamp = band_lamp(_i_am_master=True, var_last_qso=Var(True),
                         _activity_label=Mock(), _contest_label=Mock())
        now = int(time.time())
        msg = dict(v=1, sent=now, seq=1, instance="timer", ttl=10, state=dict(
            category="activity", signals={}, last={"LOGGER": now-60, "DISPLAY-ALIAS": now-2}))
        packet = contest.MAGIC + json.dumps(msg).encode()
        with patch.dict("os.environ", COMPUTERNAME="LOGGER"), patch.object(
                lamp, "_own_station_names", return_value={"DISPLAY-ALIAS"}), patch(
                "pingpong_lamp_band.time.monotonic", return_value=100) as mono:
            self.assertTrue(lamp._contest_take(packet, "me"))
            lamp._contest_update("me", now)
            self.assertEqual(lamp._contest_text, "Last QSO · 1:00 ago")
            mono.return_value = 111
            lamp._contest_update("me", now-1)
            self.assertEqual(lamp._contest_text, "Timer data unavailable")

    def test_delayed_heartbeat_and_late_join_share_remaining_window(self):
        from unittest.mock import patch
        from test_band_alert import band_lamp

        early, late = band_lamp(), band_lamp()
        now = 36000
        state = dict(category="M2", signals={"TX1": {"band": "20", "used": 9}, "TX2": None},
                     last={}, hour=10)
        def packet(seq, sent, ms):
            flash = dict(window=90000, text="TX1 · LIMIT EXCEEDED · 9/8", ms=ms)
            return contest.MAGIC + json.dumps(dict(v=1, sent=sent, ttl=10, instance="a",
                                                   seq=seq, state=state, flash=[flash])).encode()

        with patch("time.monotonic", return_value=100) as mono, patch("time.time", return_value=now) as wall:
            self.assertTrue(early._contest_take(packet(1, now, 10000), "master"))
            mono.return_value, wall.return_value = 108, now + 8
            current = packet(5, now + 8, 2000)
            self.assertTrue(late._contest_take(current, "master"))
            self.assertIsNotNone(contest.warning_view(late._contest_msg, now + 8, False, []))
            self.assertIsNone(contest.warning_view(late._contest_msg, now + 8, True, []))
            mono.return_value, wall.return_value = 110, now + 10
            self.assertTrue(early._contest_take(current, "master"))  # arrives two seconds late
            first_delivery = band_lamp()
            self.assertTrue(first_delivery._contest_take(current, "master"))
            for lamp in (early, late, first_delivery):
                self.assertIsNone(contest.warning_view(lamp._contest_msg, now + 10, False, []))

    def test_wire_rejects_invalid_flashes_and_supports_older_masters(self):
        state = dict(category="M2", last={}, hour=23,
                     signals={"TX1": {"band": "20", "used": 8}, "TX2": {"band": "40", "used": 8}})
        now = 86400 - 5
        base = dict(v=1, seq=1, instance="a", sent=now, ttl=10, state=state)
        def receive(**extra):
            return contest.decode(contest.MAGIC + json.dumps(dict(base, **extra)).encode(), now)
        msg = receive()
        color, text = contest.warning_view(msg, now, False, [])
        self.assertEqual(color, "amber")
        self.assertIn("TX1 · LIMIT REACHED · stay on 20 m until 00:00 UTC", text)
        self.assertIn("TX2 · LIMIT REACHED · stay on 40 m until 00:00 UTC", text)
        msg["_received"] -= 5
        self.assertIsNone(contest.warning_view(msg, now+5, False, []))
        valid = dict(ms=10000, window=1000, text="TX1")
        for flash in (False, {}, [valid] * 3, [dict(valid, ms=0)], [dict(valid, ms=10001)],
                      [dict(valid, ms=True)], [dict(valid, text="TX1\ninvalid")], [dict(valid, window=None)]):
            with self.subTest(flash=flash):
                self.assertIsNone(receive(flash=flash))
        self.assertIsNone(receive(state=None, flash=[valid]))
        self.assertIsNone(receive(state=dict(category="activity", last={}, signals={}), flash=[valid]))

    def test_hover_reveals_station_details_and_preserves_operating_notice(self):
        from n1mm_lamps import DisplayApp
        from test_band_alert import Label

        lamp = DisplayApp.__new__(DisplayApp)
        lamp.canvas = object()
        lamp.info = Label()
        for compact in (False, True):
            lamp._compact = compact
            for hover in (False, True, False):
                lamp._set_details_hover(hover)
                lamp._station_details("INB1 · update it")
                lamp._layout_info()
                self.assertEqual(bool(lamp.info.winfo_manager()), hover)
                self.assertEqual(lamp._phone_details, "INB1 · update it")
            lamp._station_details("INB1 · update it", "F12 ignored  ·  ")
            self.assertEqual(lamp.info.cget("text"), "F12 ignored")

    def test_display_refresh_with_warning_and_hovered_details(self):
        from unittest.mock import Mock
        from n1mm_lamps import DisplayApp, UI_WARN

        lamp = DisplayApp.__new__(DisplayApp)
        values = {"text": "", "fg": "normal"}
        lamp.info = Mock()
        lamp.info.configure.side_effect = values.update
        lamp.info.cget.side_effect = values.__getitem__
        lamp._info_fg = "normal"
        lamp._compact = False
        lamp._phone_tail = Mock()
        lamp._sync_compact = Mock()
        lamp._port_warning = Mock(return_value="")
        lamp._password_warnings = Mock(return_value=[])
        for hover in (False, True):
            lamp._details_hovered = hover
            lamp._master_warn = "two masters"
            lamp._station_details("INB2")
            lamp._update_tail()
            self.assertEqual(values["fg"], UI_WARN)
            self.assertEqual(values["text"], "⚠ two masters" + ("  ·  INB2" if hover else ""))
            lamp._master_warn = ""
            lamp._station_details("INB2")
            lamp._update_tail()
            self.assertEqual(values, {"fg": "normal", "text": "INB2" if hover else ""})

    def test_red_banner_stays_visible_in_manually_resized_lamp(self):
        import tkinter as tk
        from pingpong_lamp_band import BandAlertMixin

        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        lamp = BandAlertMixin()
        lamp.frame = tk.Frame(root)
        lamp.frame.pack(fill=tk.BOTH, expand=True)
        canvas = tk.Canvas(lamp.frame, width=370, height=190)
        canvas.pack()
        tk.Label(lamp.frame, text="TX1 · 9/8 changes").pack()
        root.update()
        root.geometry(f"{root.winfo_width() + 40}x{root.winfo_height()}")
        root.update()
        lamp._show_contest_warning(("red", "TX1 · LIMIT EXCEEDED · 9/8"))
        root.update()
        banner = lamp._contest_warning_label
        self.assertTrue(banner.winfo_ismapped())
        self.assertGreaterEqual(banner.winfo_height(), banner.winfo_reqheight())
        self.assertTrue(canvas.winfo_ismapped())
        lamp._show_contest_warning(None)
        root.update()
        self.assertFalse(banner.winfo_ismapped())
