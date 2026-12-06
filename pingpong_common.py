"""PingPong - shared constants, N1MM packet parsing and station records.

Used by the lamp (n1mm_lamps.py), its network and rules parts and by
PingPong Overview. No windows and no sockets here.
"""

import copy
import os
import re
import sys
import time
import xml.etree.ElementTree as ET

from pingpong_version import __version__

# The lamp listens for its own N1MM on 12062 (since v1.76), so it never
# shares a port with other programs that use N1MM's usual 12060 (e.g.
# Callbooker). N1MM's Broadcast Data → Radio line must include 127.0.0.1:12062.
DEFAULT_PORT = 12062

DEFAULT_STALE = 15.0  # N1MM refreshes each radio every 10 s; allow delivery jitter.

# Keep well away from N1MM's own ports (12060 external broadcast and
# multi-computer networking, 12070 multi-computer UDP): N1MM tries to
# parse anything arriving there and throws IndexOutOfRangeException.
DEFAULT_DISCOVERY_PORT = 46070

HELLO_INTERVAL = 3.0  # s: lamp-to-lamp hello (sent at once on F12 / name change)

PEER_TIMEOUT = 12.0  # s: a lamp not heard this long is gone

NETWORK_REFRESH = 30.0  # s: re-read this PC's network adapters

LOCAL_N1MM_RECENT = 10.0  # s: own N1MM counts as running if heard this recently

TEST_LOG = "pingpong_test.log"
TEST_LOG_LIMIT = 5 * 1024 * 1024  # bytes: a bigger log is rotated (.1 .2 .3 kept)

ERROR_LOG = "pingpong_error.log"

ERROR_COUNT = [0]  # errors written since start (reported to the Overview)


def log_error(where):
    """Write the current exception to pingpong_error.log (next to the exe)
    instead of letting a network thread die silently."""
    import traceback

    ERROR_COUNT[0] += 1

    try:
        path = os.path.join(app_dir(), ERROR_LOG)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("{}  v{}  {}\n{}\n".format(
                time.strftime("%Y-%m-%d %H:%M:%S"), __version__, where,
                traceback.format_exc(),
            ))
    except Exception:
        pass

def guarded(where, func):
    """Call func(*args); on any error log it and keep the thread alive."""
    def call(*args):
        try:
            return func(*args)
        except Exception:
            log_error(where)
    return call


def locked(method):
    """Run a lamp method while holding self.lock.

    The N1MM listener, the discovery thread and the window all read and
    change the station and lamp lists; one lock (re-entrant) keeps them
    from seeing half-updated state. The keyboard hook never takes it:
    it reads plain flags only, so key presses are never delayed.
    """
    import functools

    @functools.wraps(method)
    def call(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return call


BLINK_HALF = 0.4  # s: on / off time when a call (F12) blinks the lamp

MAX_ALIAS = 12  # characters for "My name"

SIMILAR_COLOR = 60  # RGB distance below which two chosen colors count as "the same"

CALL_BORDER = 13  # px: width of the F12 call border around the lamp
WHO_FONT = 16  # pt: who sends (RUN1, INB1) in the lamp's top-left corner (was 8)
LAMP_HEIGHT = 100  # px: lamp height at normal size (was 88; room for the big name)

URGENT_WAIT = 3.0  # s: urgent call ends if N1MM starts no transmission by then
PRIORITY_DELAY = 0.6  # s: Ctrl+F2/F4 - the others get Esc first, then my F2/F4 is sent
PRIORITY_HOLD = 30.0  # s: longest the others' keys stay held for one priority call

URGENT_HALF = 0.15  # s: fast flash of an urgent call

STATION_FORGET = 60.0  # s: stations not heard this long leave the footer

# N1MM may also send its broadcasts to 127.0.0.1; such packets are
# always from this PC's own N1MM.
LOOPBACK = {"127.0.0.1"}

BLOCK_LIMIT = 30.0  # s: default time of an S&P station's F12 call (master can change)

BLOCK_LIMIT_RUN = 5.0  # s: default time of a Run station's F12 call (master can change)

BLOCK_RANGE = (1, 30)  # s: allowed F12 call / block times

def clamp_block(value, default=BLOCK_LIMIT):
    """F12 call/block time within BLOCK_RANGE (0 or missing = default)."""
    if not value:
        return default
    return float(min(max(value, BLOCK_RANGE[0]), BLOCK_RANGE[1]))

GO_TIME = 3.0  # s: green GO on an inband lamp after RUN's transmission ends
PP_LIMIT = 40.0  # s: default - ping-pong slot lock ends by itself if RUN stays silent
PP_RANGE = (0, 40)  # s: release time set on the master; 0 = only RUN frees the slot


def clamp_pp(value):
    """Ping-pong release time within PP_RANGE (unparseable = default)."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return PP_LIMIT
    return float(min(max(value, PP_RANGE[0]), PP_RANGE[1]))


def pp_expired(slot_time, now, limit):
    """Has a ping-pong slot released itself? (limit 0 = never by time)"""
    return limit > 0 and now - slot_time > limit

NO_LAMP_AFTER = 30.0  # s after start before "no PingPong heard" notes

FIREWALL_RULE = "PingPong lamps UDP"
FIREWALL_PHONE_RULE = "PingPong phone lamp TCP"

# Ping-pong role: always from N1MM (Run = RUN, S&P = INB); announced to
# the other lamps in the hello.
SENT_ROLES = ("RUN", "INB")

COLOR_IDLE = "#3a3a3a"
# Look of the lamp window (dark theme)
UI_BG = "#16181c"  # window background
UI_TEXT = "#d5d9e0"  # status line
UI_DIM = "#8b93a1"  # secondary text (phone address)
UI_WARN = "#ff6b6b"  # warnings (readable red on the dark window)
UI_PILL = "#2a2e36"  # the Options button
UI_PILL_HOVER = "#3a404b"
LAMP_RADIUS = 12  # px: rounded lamp corners at normal size
GO_COLOR = "#3a3a3a"  # GO for inband stations: the idle lamp's grey, white "GO"
GO_TEXT = "white"
TEST_COLOR = "#8957e5"  # lamp test from the Overview
TEST_TIME = 3.0  # s
LAMP_SIZES = {"normal": 1.0, "large": 1.4, "xlarge": 1.8}  # lamp size option
NIGHT_LEVEL = 0.45  # night mode: lamp colors at 45 % brightness

COLOR_PALETTE = [
    "red",
    "orange",
    "light blue",
    "light green",
    "purple",
    "cyan",
    "gold",
    "pink",
    "brown",
    "lime green",
]

BANDS = [
    (1.8, 2.0, "1.8"),
    (3.5, 4.0, "3.5"),
    (7.0, 7.3, "7"),
    (14.0, 14.35, "14"),
    (21.0, 21.45, "21"),
    (28.0, 29.7, "28"),
]

MODES_ALLOWED = {"CW", "RTTY", "SSB"}

# N1MM reports phone as "SSB" (seen in RadioInfo) or USB/LSB depending on
# radio/setup; all of them are one group so stations always match.
# Reverse RTTY is the same operating group as normal RTTY.
MODE_ALIASES = {"USB": "SSB", "LSB": "SSB", "RTTY-R": "RTTY"}

def norm_mode(mode):
    """N1MM mode text as one of CW/RTTY/SSB, or "" if unknown: case and
    spaces ignored; USB/LSB/SSB, RTTY/RTTY-R all map to their group."""
    mode = (mode or "").strip().upper()
    return MODE_ALIASES.get(mode, mode)

def band_of(freq_str):
    try:
        mhz = float(freq_str) / 100000.0
    except (TypeError, ValueError):
        return None
    for lo, hi, name in BANDS:
        if lo <= mhz < hi:
            return name
    return None

def freq_khz(freq):
    """N1MM Freq (10 Hz units) as kHz text: '1402500' -> '14025.00 kHz'."""
    try:
        return "{:.2f} kHz".format(float(freq) / 100.0)
    except (TypeError, ValueError):
        return ""

def group_of(freq, mode):
    band = band_of(freq)
    mode = norm_mode(mode)
    if not band or mode not in MODES_ALLOWED:
        return None
    return band, mode

def csv_safe(value):
    """A text cell that Excel must not run as a formula: a value from the
    network (station name, details) starting with = + - @ gets a leading
    apostrophe. A lone "-" stays as it is."""
    if isinstance(value, str) and value not in ("-", "") and value[0] in "=+-@\t\r":
        return "'" + value
    return value

def band_sort_key(band):
    """'1.8' < '7' < '14' (numeric; unknown last)."""
    try:
        return float(band)
    except (TypeError, ValueError):
        return 999.0

def group_label(key):
    if not key:
        return ""
    return "{} {}".format(key[0], key[1])

def clean_caption(caption):
    caption = caption.strip()
    cleaned = re.sub(r"^\s*F\d+\s*", "", caption).strip()
    return cleaned or caption

def radio_running(data):
    """IsRunning from a RadioInfo packet: True = Run, False = S&P, None = n/a."""
    m = re.search(rb"<IsRunning>\s*(\w+)\s*</IsRunning>", data)
    if not m:
        return None
    return m.group(1).lower() == b"true"

def packet_info(data):
    raw = data.decode("utf-8", errors="replace")
    start = raw.find("<")
    if start < 0:
        return False, "", "", False, "", ""
    try:
        root = ET.fromstring(raw[start:])
    except ET.ParseError:
        return False, "", "", False, "", ""
    if root.tag != "RadioInfo":
        return False, "", "", False, "", ""
    caption = ""
    station = ""
    freq = ""
    mode = ""
    is_tx = False
    for el in root.iter():
        if el.tag == "FunctionKeyCaption":
            caption = clean_caption(el.text or "")
        elif el.tag == "StationName" and el.text and el.text.strip():
            station = el.text.strip()
        elif el.tag == "Freq" and el.text and el.text.strip():
            freq = el.text.strip()
        elif el.tag == "Mode" and el.text and el.text.strip():
            mode = el.text.strip().upper()
        elif el.tag == "IsTransmitting":
            is_tx = (el.text or "").strip().lower() == "true"
    return True, caption, station, is_tx, freq, mode


ECHO_WINDOW = 1.5
ECHO_TAIL = 0.3  # s after the other PC's TX ended in which its echo may still arrive
# s without any packet from the other PC after which it no longer counts as
# transmitting for the echo decision. Its own limit, on purpose not --stale
# (15 s, right for the display): if the other PC's "TX off" packet is lost, this
# PC's TX packets without caption would be ignored until N1MM's next status
# packet (up to 10 s). In the station logs every echo came at most 1.6 s after
# the other PC's last packet (55 echoes, 14-15 Nov 2026).
ECHO_BUSY = 3.0


class EchoFilter:
    """Filters the TX flag of the N1MMs of several PCs (used by the lamp and the
    Overview, one filter for all PCs). Real N1MM captures (two PCs sharing one
    radio through a CAT translator) show:

    - the PC that really keys reports TX with the caption of the key
      ("F4 S51CAB"); the other PC's N1MM may report IsTransmitting=True
      right after it **without any caption** (an echo of the shared radio);
    - the keying PC's own later TX packets may also come without caption.

    Rules, per TX packet without a caption (within ECHO_WINDOW s):
    1. the same radio sent a captioned TX, and no other PC did later: the same
       message goes on - its caption is used again;
    2. another PC on the same band and mode is transmitting (heard within
       ECHO_BUSY s), or sent a captioned TX later than this radio: an echo -
       the TX flag is ignored.
    Everything else (TX with a caption, TX without any other PC transmitting)
    is left as N1MM reports it."""

    def __init__(self, window=ECHO_WINDOW):
        self.window = window
        self.seen = {}  # who -> {"group", "cap_at", "cap", "tx", "at"}

    def _other_busy(self, who, group, now, stale):
        """Time of the latest captioned TX of another PC on this band and mode
        (now, while it still transmits); 0.0 if there is none."""
        latest = 0.0
        for other, st in self.seen.items():
            if other[0] == who[0] or st["group"] != group:  # same PC: not "other"
                continue
            if st["tx"] and st["cap"] and now - st["at"] <= min(stale, ECHO_BUSY):
                latest = max(latest, now)  # still transmitting a captioned message
            elif st["cap_at"] and not st["tx"] and now - st["at"] <= ECHO_TAIL:
                latest = max(latest, st["cap_at"])  # just ended: a late echo may still come
            elif st["cap_at"] and st["tx"] and now - st["cap_at"] <= self.window:
                latest = max(latest, st["cap_at"])
        return latest

    def filter(self, who, tx, group, caption, now, stale=DEFAULT_STALE):
        """-> (effective tx flag, caption to use) for one packet of `who`
        = (pc, radio number); group = (band, mode) or None."""
        st = self.seen.setdefault(who, {"group": group, "cap_at": 0.0, "cap": "", "tx": False, "at": now})
        self.note = ""
        if tx and caption:
            st.update(cap_at=now, cap=caption)
        elif tx:
            own = st["cap_at"] if st["cap_at"] and now - st["cap_at"] <= self.window else 0.0
            other = self._other_busy(who, group, now, stale) if group else 0.0
            if other and other > own:
                tx = False  # rule 2: the other PC transmitted last - an echo
                self.note = "ECHO ignored (another PC transmits on this band, no caption here)"
            elif own:
                caption = st["cap"]  # rule 1: the same message goes on
                self.note = "caption carried over ('{}' sent {:.2f} s ago)".format(caption, now - st["cap_at"])
        st.update(group=group, tx=tx, at=now)
        return tx, caption


class RadioState:
    """One radio's state. PC identity/color stay on the containing Station."""

    def __init__(self, radio_nr):
        self.radio_nr = radio_nr
        self.tx = False
        self.running = None
        self.rx_freq = self.tx_freq = self.freq = self.mode = self.msg = ""
        self.key = None
        self.last_seen = self.msg_time = self.tx_start = 0.0
        self.payload = b""


class RadioSet:
    """RadioInfo state shared by the lamp and Overview.

    RX updates touch only their RadioNr. A new TX supersedes any previous
    TX on this SO2R PC. Selection is TX first, then keyboard
    focus, then TX focus, then the lowest radio number (never arrival order).
    Expired records cannot keep a transmission alive via the other radio.
    """

    def __init__(self):
        self.radios = {}
        self.active_nr = self.focus_nr = None
        self.verdict = None  # filled by update(): see the diagnostics log

    def update(self, data, now, stale=DEFAULT_STALE, guard=None, pc=None):
        """guard: an EchoFilter shared by all PCs; pc: this PC's identity."""
        try:
            root = ET.fromstring(data[data.find(b"<"):])
        except (ET.ParseError, ValueError):
            return None
        if root.tag != "RadioInfo":
            return None

        def number(tag, default=None):
            value = root.findtext(tag)
            if value is None:
                return default
            return int(value.strip()) if value.strip() in ("1", "2") else None

        nr = number("RadioNr", 1)  # older/single-radio senders omit RadioNr
        if nr is None:
            return None  # do not let an invalid radio number overwrite radio 1
        # A malformed/missing TX flag must neither stop nor refresh a TX.
        flag = (root.findtext("IsTransmitting") or "").strip().lower()
        if flag not in ("true", "false"):
            return None
        active, focus = number("ActiveRadioNr"), number("FocusRadioNr")
        if active is not None:
            self.active_nr = active
        if focus is not None:
            self.focus_nr = focus
        radio = self.radios.setdefault(nr, RadioState(nr))
        was_tx = radio.tx and now - radio.last_seen <= stale
        _, caption, _, tx, freq, mode = packet_info(data)
        raw_tx, raw_caption = tx, caption
        if guard is not None and pc is not None:
            tf = (root.findtext("TXFreq") or "").strip()
            tf = tf if re.fullmatch(r"0*[1-9][0-9]*", tf) else (freq or radio.rx_freq)
            tx, caption = guard.filter((pc, nr), tx, group_of(tf, mode or radio.mode), caption, now, stale)
        started = tx and not was_tx
        ended = copy.copy(radio) if was_tx and not tx else None
        # For the diagnostics log: N1MM's raw values next to PingPong's verdict.
        self.verdict = {
            "nr": nr, "n1mm_tx": raw_tx, "n1mm_key": raw_caption, "tx": tx, "key": caption,
            "note": guard.note if guard is not None and pc is not None else "",
            "started": started, "ended": ended is not None,
        }
        if started:
            # SO2R has one transmitter at a time. A lost RX packet from the
            # previous radio must not resurrect its TX after this one ends.
            for other in self.radios.values():
                if other is not radio:
                    other.tx = False
                    other.freq = other.rx_freq
                    other.key = group_of(other.freq, other.mode)
            radio.tx_start = now
            radio.msg = ""  # never reuse a previous transmission's caption
        if caption:
            if caption != radio.msg:
                radio.msg_time = now
            radio.msg = caption
        running = (root.findtext("IsRunning") or "").strip().lower()
        if running in ("true", "false"):
            radio.running = running == "true"
        if freq:
            radio.rx_freq = freq
        # TXFreq is per packet: absent/invalid values fall back to RX, not an
        # old split frequency. N1MM frequencies are positive 10 Hz integers.
        tx_freq = (root.findtext("TXFreq") or "").strip()
        radio.reported_tx_freq = tx_freq if re.fullmatch(r"0*[1-9][0-9]*", tx_freq) else freq
        radio.tx_freq = radio.reported_tx_freq or radio.rx_freq
        if mode:
            radio.mode = mode
        radio.tx = tx
        radio.payload = data
        radio.last_seen = now
        radio.freq = radio.tx_freq if tx else radio.rx_freq
        radio.key = group_of(radio.freq, radio.mode)
        return radio, started, ended

    def select(self, now, stale=DEFAULT_STALE):
        fresh = {nr: r for nr, r in self.radios.items() if now - r.last_seen <= stale}
        transmitting = {nr: r for nr, r in fresh.items() if r.tx}
        if transmitting:
            return max(transmitting.values(), key=lambda r: (r.tx_start, -r.radio_nr))
        return (fresh.get(self.focus_nr) or fresh.get(self.active_nr)
                or (fresh[min(fresh)] if fresh else None))

    def project(self, target, now, stale=DEFAULT_STALE):
        """Update the single PC view without changing its identity or color."""
        radio = self.select(now, stale)
        target.tx = bool(radio and radio.tx)
        target.running = radio.running if radio else None
        target.key = radio.key if radio else None
        if radio:
            for name in ("radio_nr", "freq", "mode", "msg", "msg_time", "last_seen", "tx_start"):
                setattr(target, name, getattr(radio, name))
        return radio


def parse_spec(spec):
    spec = spec.strip()
    if "," in spec:
        parts = [p.strip() for p in spec.split(",")]
    elif ":" in spec:
        parts = [p.strip() for p in spec.split(":")]
    else:
        parts = [spec]
    ip = parts[0]
    label = parts[1] if len(parts) > 1 else ""
    color = parts[2] if len(parts) > 2 else ""
    return ip, label, color

def read_config(config_path):
    hints = {}
    if config_path and os.path.exists(config_path):
        with open(config_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                ip, label, color = parse_spec(line)
                hints[ip] = (label, color)
    return hints

def write_config(config_path, ip, label, color):
    if not config_path:
        return
    line = ",".join([ip, label or "", color])
    try:
        with open(config_path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass

def n1mm_ini_path():
    """N1MM Logger+ settings file: Documents\\N1MM Logger+\\N1MM Logger.ini."""
    docs = ""
    if sys.platform == "win32":
        try:
            import ctypes

            buf = ctypes.create_unicode_buffer(1024)
            # CSIDL_PERSONAL = 5: the real Documents folder (also if moved).
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
                docs = buf.value
        except Exception:
            docs = ""
    if not docs:
        docs = os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.join(docs, "N1MM Logger+", "N1MM Logger.ini")

def read_n1mm_master(path):
    """True/False from [NetworkStatus] IsNetworkMaster; None if no file."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            section = ""
            for line in fh:
                line = line.strip()
                if line.startswith("[") and line.endswith("]"):
                    section = line[1:-1].strip().lower()
                elif section == "networkstatus" and "=" in line:
                    key, _, value = line.partition("=")
                    if key.strip().lower() == "isnetworkmaster":
                        return value.strip().lower() == "true"
    except OSError:
        return None
    return False

# -- contest-start countdown ----------------------------------------------------
# Set on the master (UTC), sent to every lamp: an idle lamp counts every second
# from 5 minutes before the start - 5:00, 4:59 ... 1:01 - then the last minute
# in seconds - 60, 59 ... 4 (white, yellow for the last 10) - then READY /
# STEADY / GO, and is back to normal one second after the start.
# A transmission (or any other lamp state) always shows instead of the count.
COUNTDOWN_MINUTES = 300.0  # the count starts this many seconds before the start
COUNTDOWN_FROM = 60.0  # the last minute is counted in seconds
COUNTDOWN_LATE = 10.0
COUNTDOWN_END = 1.0
COUNTDOWN_WORDS = ((-3.0, "READY", "#ff6b6b"), (-2.0, "STEADY", "#ffe066"), (-1.0, "GO", "#7CFC00"))
COUNTDOWN_WHITE = "#ffffff"
COUNTDOWN_YELLOW = "#ffe066"
_START_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S")


def countdown_word(start, now):
    """(text, colour) to show at `now` for a contest start (epoch, UTC), or
    None outside t-5 min .. t+1 s or when no start is set."""
    if not start:
        return None
    t = now - start
    if t < -COUNTDOWN_MINUTES or t >= COUNTDOWN_END:
        return None
    if t < -COUNTDOWN_FROM:
        left = int(-(t // 1))  # whole seconds left, rounded up
        return "{}:{:02d}".format(left // 60, left % 60), COUNTDOWN_WHITE  # 5:00 ... 1:01
    if t < COUNTDOWN_WORDS[0][0]:
        left = int(-(t // 1))  # whole seconds left, rounded up: 60 at t-60.0, 4 at t-3.5
        return str(left), (COUNTDOWN_YELLOW if left <= COUNTDOWN_LATE else COUNTDOWN_WHITE)
    shown = None
    for from_t, word, colour in COUNTDOWN_WORDS:
        if t >= from_t:
            shown = (word, colour)
    return shown


def parse_utc_start(text):
    """'2026-12-12 00:00' (UTC) -> epoch seconds, None if not a full date and time."""
    import calendar

    text = " ".join((text or "").replace("T", " ").split())
    for fmt in _START_FORMATS:
        try:
            return float(calendar.timegm(time.strptime(text, fmt)))
        except ValueError:
            continue
    return None


def format_utc_start(epoch):
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(epoch)) if epoch else ""


def next_saturday_utc(now):
    """Next Saturday 00:00 UTC after `now` (most contest weekends start then)."""
    day = time.gmtime(now)
    days = (5 - day.tm_wday) % 7 or 7
    midnight = now - (day.tm_hour * 3600 + day.tm_min * 60 + day.tm_sec)
    return midnight + days * 86400


def _float(text):
    try:
        return float(text)
    except ValueError:
        return 0.0

class Peer:
    def __init__(self, node_id):
        self.id = node_id
        self.host = ""
        self.version = ""
        self.ips = set()
        self.local_n1mm = False
        self.alias = ""
        self.role = ""
        self.n1mm_master = None
        self.started = 0.0
        self.colors = {}
        self.block_time = 0.0
        self.block_time_run = 0.0
        self.pingpong = ""  # master only: "1" ping-pong lock on, "0" off
        self.pp_limit = ""  # master only: ping-pong release time in s ("0".."40")
        self.contest_start = ""  # master only: countdown start, epoch UTC ("0" = off, "" = not sent)
        self.alert_run = False
        self.urgent = False
        self.urgent_band = ""
        self.urgent_mode = ""
        self.urgent_time = 0.0
        self.color = ""
        self.color_time = 0.0
        self.alert = False
        self.alert_band = ""
        self.alert_time = 0.0
        self.last_seen = 0.0

class Station:
    def __init__(self, ip, label, color):
        self.ip = ip
        self.label = label or ip
        self.color = color
        self.count = 0
        self.msg = ""
        self.msg_time = 0.0
        self.tx = False
        self.last_seen = 0.0
        self.freq = ""
        self.mode = ""
        self.key = None
        self.running = None  # True = Run, False = S&P, None = unknown
        self.direct_seen = 0.0  # last packet straight from N1MM (not relayed)

def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


# ----- one program per PC (Windows mutex) -----

_instance_mutex = None  # Windows mutex: one lamp (one Overview) per PC
LAMP_MUTEX = "Local\\PingPongLamp"
OVERVIEW_MUTEX = "Local\\PingPongOverview"
OVERVIEW_EXE = "pingpong_overview.exe"


def instance_running(name):
    """True when a program holding mutex `name` runs on this PC."""
    if sys.platform != "win32":
        return False
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenMutexW.restype = ctypes.c_void_p
    handle = kernel32.OpenMutexW(0x00100000, False, name)  # SYNCHRONIZE
    if handle:
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        return True
    return False


def claim_single_instance(wait, name=LAMP_MUTEX):
    """Only one lamp per PC. Waits up to `wait` s for an old one to exit
    (after an update the old lamp closes a moment after starting us)."""
    global _instance_mutex
    if sys.platform != "win32":
        return True
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    deadline = time.time() + wait
    while True:
        handle = kernel32.CreateMutexW(None, False, name)
        if handle and ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
            _instance_mutex = handle  # held until this process exits
            return True
        if handle:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
        if time.time() >= deadline:
            return False
        time.sleep(0.25)
