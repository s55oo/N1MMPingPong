"""Callbook panel of the lamp: Callbooker's lookups inside PingPong.

When it is switched on (Options ▾ → Callbook), the lamp looks up the call
N1MM sends on its own port 12062 (External Callsign Lookup on Space, and
Contacts when logged) in QRZCQ, HamQTH and QRZ in parallel and shows every
source's answer side by side, exactly like Callbooker: "Dave - MA/5" when
they agree (green for three, yellow for two), "Dave - MA/5 MA/4" when they
differ. On HF the slots are US state / CQ zone, above 30 MHz the locator.

The cache (3 days) is shared between the lamps over PingPong's own signed
network (UDP 46070), not Callbooker's port 6768:
  entry    - a resolved call, after a lookup or as an answer
  request  - "does anyone have this call?" on a cache miss; the lookup waits
             CB_GRACE seconds for an answer before going to the internet
  sync     - once at start: the others replay their newest entries, slowly

No Tk here: the engine is driven by tick() from the lamp's display loop;
the lookups and the network only feed queues.
"""

import functools
import json
import queue
import threading
import time

import pingpong_callbook_sources as src

CB_MAGIC = b"PPK1"  # callbook cache sharing between lamps
CB_VERSION = 1
CB_GRACE = 0.05  # s to wait for another lamp's cache before the internet
CB_DEBOUNCE = 0.3  # s: a call must stay the same this long before it is looked up
CB_TIMEOUT = 8  # s per source
CB_SYNC_RATE = 50  # entries per second when answering a start-up sync
CB_SYNC_CAP = 300  # newest entries replayed for one sync
CB_SYNC_MIN_INTERVAL = 30.0  # s between two sync answers
CB_MAX_PACKET = 1200
VHF_ABOVE_MHZ = 30.0
HF_FIELDS = ("state", "cqzone")
VHF_FIELDS = ("grid",)
TEXT_DEFAULT = src.TEXT_DEFAULT
TEXT_AGREE = src.TEXT_AGREE
TEXT_PARTIAL = src.TEXT_PARTIAL
SLOT_EMPTY = src.SLOT_EMPTY
SLOT_PENDING = src.SLOT_PENDING
_US_NAMES = ("united states", "usa", "united states of america", "us")


# -- display (Callbooker's _render_slots, as a function) ----------------------

def _field(info, key):
    if not info:
        return ""
    value = (info.get(key) or "").strip()
    return value.upper() if key == "grid" else value


def _slot_value(info, fields):
    """One source's token, e.g. "MA/5" or "5" (no US state for a DX call)."""
    if not info:
        return ""
    parts = []
    for key in fields:
        value = _field(info, key)
        if value and key == "state":
            country = _field(info, "country").lower()
            if country and country not in _US_NAMES:
                value = ""
        if value:
            parts.append(value)
    return "/".join(parts)


def best_name(sources):
    """The shortest real name of the answers, first word only."""
    names = []
    for info in sources:
        name = _field(info, "name")
        low = name.lower()
        if low and not low.startswith(("unknown", "not found", "n/a", "na")):
            names.append(name)
    return min(names, key=len).split()[0] if names else ""


def render(slots, pending, vhf=False):
    """(text, colour, active) for the panel.

    slots: one result per source (dict, {} = answered without data, None =
    failed); pending: indexes still being looked up."""
    fields = VHF_FIELDS if vhf else HF_FIELDS
    sep = " - " if vhf else " "
    finished = [slots[i] for i in range(len(slots)) if i not in pending]
    if not finished:
        return SLOT_PENDING, TEXT_DEFAULT, True
    values = []
    for i, info in enumerate(slots):
        if i in pending:
            values.append(SLOT_PENDING)
        else:
            value = _slot_value(info, fields) if info else ""
            values.append(value or SLOT_EMPTY)
    real = [v for v in values if v not in (SLOT_EMPTY, SLOT_PENDING)]
    name = best_name(finished)
    all_done = not pending
    if real or name:
        agree = all_done and len(real) >= 2 and len(set(real)) == 1
        line = real[0] if agree else sep.join(values)
        text = "{} - {}".format(name, line) if name and real else (name or line)
        top = max((real.count(v) for v in set(real)), default=0)
        colour = TEXT_AGREE if all_done and top >= 3 else TEXT_PARTIAL if all_done and top == 2 \
            else TEXT_DEFAULT
        return text, colour, True
    if not all_done:
        return SLOT_PENDING, TEXT_DEFAULT, True
    return ("lookup failed" if all(s is None for s in slots) else "no data"), TEXT_DEFAULT, False


# -- sharing between lamps ----------------------------------------------------

def make_packet(kind, **fields):
    data = dict(fields, v=CB_VERSION, k=kind)
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return CB_MAGIC + raw if len(raw) <= CB_MAX_PACKET else None


def parse_packet(data):
    """A checked share message (dict) or None."""
    if not data.startswith(CB_MAGIC) or len(data) > CB_MAX_PACKET + len(CB_MAGIC):
        return None
    try:
        msg = json.loads(data[len(CB_MAGIC):].decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(msg, dict) or msg.get("v") != CB_VERSION:
        return None
    kind = msg.get("k")
    if kind in ("entry", "req"):
        call = src.normalize_call(msg.get("call") if isinstance(msg.get("call"), str) else "")
        if not call or len(call) > 16:
            return None
        msg["call"] = call
    if kind == "entry":
        sources, ts = msg.get("sources"), msg.get("ts")
        if not isinstance(sources, list) or not 0 < len(sources) <= 4 or \
                not isinstance(ts, (int, float)) or isinstance(ts, bool):
            return None
        clean = []
        for info in sources:
            if not isinstance(info, dict):
                return None
            clean.append({k: str(info.get(k) or "")[:40] for k in src._CACHE_FIELDS})
        msg["sources"] = clean
        return msg
    if kind == "req":
        return msg
    if kind == "sync":
        since = msg.get("since", 0)
        msg["since"] = float(since) if isinstance(since, (int, float)) and not isinstance(since, bool) else 0.0
        return msg
    return None


# -- the engine ---------------------------------------------------------------

class CallbookEngine:
    """Lookups, cache and sharing for one lamp. tick() runs on the UI thread;
    on_call() / on_share() may be called from any thread."""

    def __init__(self, cache_path, send, persist=True):
        self.cache = src.Cache(cache_path, src.DEFAULT_CACHE_DAYS, persist=persist)
        self.send = send  # send(bytes) to all lamps (signed by the caller)
        self.inbox = queue.Queue()
        self.qrz_fn = None
        self.current = ""  # call on the panel
        self.resolved = ""  # "local" / "LAN" / "online"
        self.vhf = False
        self.slots, self.pending = [], set()
        self._chain = ()
        self._want = None  # (call, mhz, at) waiting for the debounce
        self._generation = 0
        self._await_lan = None  # (call, generation, deadline)
        self._last_sync_served = 0.0
        self._sync_thread = None
        self._sync_at = 0.0  # when to ask the others for their cache (0 = done)
        self.changed = True

    # setup
    def set_logins(self, qrz_user="", qrz_password="", hamqth_user="", hamqth_password=""):
        self.qrz_fn = (functools.partial(src.qrz_lookup, username=qrz_user, password=qrz_password)
                       if qrz_user and qrz_password else None)
        src.set_hamqth_login(hamqth_user or "", hamqth_password or "")

    def chain(self, vhf):
        """QRZ (with a login, or on VHF its public page for the locator), QRZCQ, HamQTH."""
        qrz = self.qrz_fn or (functools.partial(src.qrz_lookup) if vhf else None)
        return tuple(([qrz] if qrz else []) + [src.qrzcq_lookup, src.hamqth_lookup])

    def labels(self):
        return [src.source_label(fn) for fn in self._chain]

    def start(self, delay=8.0):
        """Ask the other lamps for their newest entries once, a few seconds
        after start (when the lamp has found its networks)."""
        self._sync_at = time.time() + delay

    # input (any thread)
    def on_call(self, call, mhz=None):
        call = src.normalize_call(call or "")
        if call:
            self.inbox.put(("call", call, mhz))

    def on_share(self, data):
        msg = parse_packet(data)
        if msg:
            self.inbox.put(("share", msg, None))

    # UI thread
    def tick(self, now=None):
        now = time.time() if now is None else now
        if self._sync_at and now >= self._sync_at:
            self._sync_at = 0.0
            packet = make_packet("sync", since=0)
            if packet:
                self.send(packet)
        while True:
            try:
                kind, a, b = self.inbox.get_nowait()
            except queue.Empty:
                break
            if kind == "call":
                if a != self.current or self._want:
                    self._want = (a, b, now)
            elif kind == "share":
                self._share(a, now)
            elif kind == "result":
                self._result(*a)
        if self._want and now - self._want[2] >= CB_DEBOUNCE - 1e-6:
            call, mhz, _at = self._want
            self._want = None
            self._start(call, mhz, now)
        if self._await_lan and now >= self._await_lan[2]:
            call, generation, _deadline = self._await_lan
            self._await_lan = None
            if generation == self._generation:
                self._lookup(call, generation)
        self.cache.flush()

    def view(self):
        """(call, text, colour, active, resolved) for the panel; call "" = idle."""
        if not self.current:
            return "", "", TEXT_DEFAULT, False, ""
        text, colour, active = render(self.slots, self.pending, self.vhf)
        return self.current, text, colour, active, self.resolved

    def close(self):
        self.cache.flush(force=True)

    # internals
    def _start(self, call, mhz, now):
        self._generation += 1
        self.current, self.resolved = call, ""
        if mhz:
            self.vhf = mhz >= VHF_ABOVE_MHZ
        self._chain = self.chain(self.vhf)
        cached = self._cached(call)
        if cached is not None:
            self.slots, self.pending, self.resolved = cached, set(), "local"
            self.changed = True
            return
        self.slots = [None] * len(self._chain)
        self.pending = set(range(len(self._chain)))
        self.changed = True
        packet = make_packet("req", call=call)
        if packet:
            self.send(packet)
            self._await_lan = (call, self._generation, now + CB_GRACE)
        else:
            self._lookup(call, self._generation)

    def _cached(self, call):
        sources = self.cache.get(call)
        if sources is None or len(sources) != len(self._chain):
            return None  # a result from the other view (QRZ slot or not): look up again
        return list(sources)

    def _lookup(self, call, generation):
        for index, fn in enumerate(self._chain):
            threading.Thread(target=self._one, args=(call, generation, index, fn), daemon=True).start()

    def _one(self, call, generation, index, fn):
        try:
            result = fn(call, timeout=CB_TIMEOUT)
        except Exception:
            result = None
        self.inbox.put(("result", (call, generation, index, result), None))

    def _result(self, call, generation, index, result):
        if call != self.current or generation != self._generation or index not in self.pending:
            return  # a slow answer for an older call
        self.slots[index] = result
        self.pending.discard(index)
        self.changed = True
        if not self.pending:
            self.resolved = self.resolved or "online"
            if all(isinstance(s, dict) for s in self.slots):  # full success only
                ts = self.cache.put(call, self.slots)
                packet = make_packet("entry", call=call, sources=src._lan_trim(self.slots), ts=ts)
                if packet:
                    self.send(packet)

    def _share(self, msg, now):
        kind = msg["k"]
        if kind == "entry":
            stored = self.cache.merge(msg["call"], msg["sources"], msg["ts"])
            waiting = self._await_lan and self._await_lan[0] == msg["call"]
            if stored and (waiting or (msg["call"] == self.current and self.pending)):
                cached = self._cached(msg["call"])
                if cached is not None:
                    self._await_lan = None
                    self.slots, self.pending, self.resolved = cached, set(), "LAN"
                    self.changed = True
        elif kind == "req":
            hit = self.cache.get_with_ts(msg["call"])
            if hit:
                packet = make_packet("entry", call=msg["call"], sources=hit[0], ts=hit[1])
                if packet:
                    self.send(packet)
        elif kind == "sync":
            if now - self._last_sync_served < CB_SYNC_MIN_INTERVAL:
                return
            if self._sync_thread and self._sync_thread.is_alive():
                return
            self._last_sync_served = now
            items = self.cache.items_since(msg["since"])[:CB_SYNC_CAP]
            if items:
                self._sync_thread = threading.Thread(target=self._replay, args=(items,), daemon=True)
                self._sync_thread.start()

    def _replay(self, items):
        for call, sources, ts in items:
            packet = make_packet("entry", call=call, sources=sources, ts=ts)
            if packet:
                self.send(packet)
            time.sleep(1.0 / CB_SYNC_RATE)
