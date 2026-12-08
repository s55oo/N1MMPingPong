"""Contest-start countdown: set on the master (UTC), shown on idle lamps and in the Overview."""
import calendar
import time
import unittest

from helpers import m, make_lamp


T0 = calendar.timegm((2026, 12, 12, 0, 0, 0))  # Saturday 00:00 UTC


class CountdownWordTest(unittest.TestCase):
    def w(self, dt):
        return (m.countdown_word(T0, T0 + dt) or (None,))[0]

    def test_sequence(self):
        for dt, word in ((-301, None), (-300.0, "5:00"), (-299.5, "5:00"), (-299.0, "4:59"),
                         (-125.0, "2:05"), (-61.0, "1:01"), (-60.5, "1:01"), (-60.0, "60"), (-59.5, "60"), (-30, "30"), (-3.5, "4"),
                         (-3.0, "READY"), (-2.0, "STEADY"), (-1.0, "GO"), (0.0, "GO"), (0.9, "GO"),
                         (1.0, None)):
            self.assertEqual(self.w(dt), word, dt)

    def test_colours(self):
        self.assertEqual(m.countdown_word(T0, T0 - 11)[1], m.COUNTDOWN_WHITE)
        self.assertEqual(m.countdown_word(T0, T0 - 10)[1], m.COUNTDOWN_YELLOW)
        self.assertEqual(m.countdown_word(T0, T0 - 200)[1], m.COUNTDOWN_WHITE)

    def test_off(self):
        self.assertIsNone(m.countdown_word(0.0, T0))
        self.assertIsNone(m.countdown_word(None, T0))


class UtcTextTest(unittest.TestCase):
    def test_parse_and_format(self):
        self.assertEqual(m.parse_utc_start("2026-12-12 00:00"), T0)
        self.assertEqual(m.parse_utc_start(" 2026-12-12T00:00:30 "), T0 + 30)
        self.assertIsNone(m.parse_utc_start("00:00"))
        self.assertIsNone(m.parse_utc_start(""))
        self.assertEqual(m.format_utc_start(T0), "2026-12-12 00:00")
        self.assertEqual(m.format_utc_start(0), "")

    def test_next_saturday(self):
        self.assertEqual(m.next_saturday_utc(T0 - 3600), T0)  # Friday 23:00 -> Saturday
        self.assertEqual(m.next_saturday_utc(T0), T0 + 7 * 86400)  # already started -> next week
        self.assertEqual(time.gmtime(m.next_saturday_utc(time.time())).tm_wday, 5)


class HelloTest(unittest.TestCase):
    def test_only_the_master_sends_it(self):
        master = make_lamp(_i_am_master=True, contest_start=T0)
        master._status_text = lambda: ""
        self.assertEqual(master._hello_state()["contest_start"], "{:.0f}".format(T0))
        other = make_lamp(contest_start=T0)
        other._status_text = lambda: ""
        self.assertEqual(other._hello_state()["contest_start"], "")
        info = m.parse_hello(m.make_hello("M", "PC9", ["10.0.0.9"], True, contest_start="0"))
        self.assertEqual(info["contest_start"], "0")
        old = m.parse_hello(m.make_hello("M", "PC9", ["10.0.0.9"], True))
        self.assertEqual(old["contest_start"], "")  # an older master: lamps keep their own


class OverviewTest(unittest.TestCase):
    def test_overview_takes_the_masters_start_and_shows_it(self):
        from test_overview import make_overview

        class Label:
            def __init__(self):
                self.cfg, self.mapped = {"text": "", "fg": ""}, False

            def cget(self, key):
                return self.cfg[key]

            def configure(self, **kw):
                self.cfg.update(kw)

            def pack(self, **kw):
                self.mapped = True

            def pack_forget(self):
                self.mapped = False

            def winfo_ismapped(self):
                return self.mapped

        class Var:
            def __init__(self, v):
                self.v = v

            def get(self):
                return self.v

        o = make_overview()
        o.count_label, o._count_top, o.var_countdown = Label(), None, Var(True)
        now = time.time()
        master = o._lamp("M1")
        master.hello = {"block_time": 30, "contest_start": "{:.0f}".format(now + 42.5)}
        master.hello_seen = now
        self.assertAlmostEqual(o._contest_start(now), round(now + 42.5), delta=1)
        o._show_countdown(now)
        self.assertTrue(o.count_label.mapped)
        self.assertRegex(o.count_label.cget("text"), r"^Contest starts in 4[23] s$")
        master.hello_seen = round(now + 42.5) - 2  # the master is still heard
        o._show_countdown(round(now + 42.5) - 2)
        self.assertEqual(o.count_label.cget("text"), "STEADY")
        whole = float(round(now))
        master.hello = {"block_time": 30, "contest_start": "{:.0f}".format(whole + 200)}
        master.hello_seen = whole
        o._show_countdown(whole)  # exactly 200 s before: no rounding in the test
        self.assertEqual(o.count_label.cget("text"), "Contest starts in 3:20")
        o.var_countdown = Var(False)  # switched off in Settings
        o._show_countdown(now)
        self.assertFalse(o.count_label.mapped)
        master.hello = {"block_time": 30, "contest_start": "0"}
        self.assertEqual(o._contest_start(now), 0.0)


if __name__ == "__main__":
    unittest.main()
