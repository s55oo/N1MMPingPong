"""Callsign lookup sources for the lamp's Callbook panel.

Copied unchanged from Callbooker (github.com/s55oo/N1MM_callbook,
n1mm_callbook.py, version 1.29, commit 40ae0c9) - the same author, public domain.
Keep the two in step: when QRZCQ, HamQTH or QRZ change their pages or API,
fix it in Callbooker and copy the function here again.

Contents: N1MM packet helpers (packet_callsign, packet_freq_mhz), the kept-
alive HTTPS pool (http_get), the JSON Cache, and the three sources
(qrzcq_lookup, hamqth_lookup, qrz_lookup). No Tk, no sockets of its own.
"""

import functools  # noqa: F401
import gzip  # noqa: F401
import http.client  # noqa: F401
import json  # noqa: F401
import math  # noqa: F401
import os  # noqa: F401
import random  # noqa: F401
import re  # noqa: F401
import socket  # noqa: F401
import threading  # noqa: F401
import time  # noqa: F401
import urllib.parse  # noqa: F401
import xml.etree.ElementTree as ET  # noqa: F401

USER_AGENT = "Mozilla/5.0 PingPong-Callbook/1.29"


HAMQTH_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)


# Cache freshness window in days: the default, and the hard ceiling that
# `cache_days` in the .cfg is clamped to (see clamp_cache_days). Callbook
# data drifts - QTHs move, grids get corrected - so a stale entry should
# re-fetch within a few days.
DEFAULT_CACHE_DAYS = 3


MAX_CACHE_DAYS = 3


TEXT_DEFAULT = "white"


TEXT_AGREE = "#b9f5b0"  # very light green: three sources returned the same value


TEXT_PARTIAL = "#ffe066"  # yellow: two sources returned the same value


SLOT_EMPTY = "·"   # a source answered but had no value ("·")


SLOT_PENDING = "…"  # a source is still being queried ("…")


SOURCE_LABELS = {
    "qrz_lookup": "QRZ",
    "qrzcq_lookup": "QRZCQ",
    "hamqth_lookup": "HamQTH",
}


def source_label(fn):
    """Short human name for a lookup-chain entry.

    Unwraps the ``functools.partial`` that ``__init__`` builds for the
    QRZ source so the self-test can label every slot.
    """
    fn = getattr(fn, "func", fn)
    name = getattr(fn, "__name__", "")
    return SOURCE_LABELS.get(name, name or "source")


def packet_callsign(data):
    """Extract the worked station's callsign from an N1MM broadcast packet.

    N1MM's useful packets for a callbook (both use the lowercase "call"
    field and have structurally identical XML):

    * LookupInfo  - sent after entering a callsign in the entry window and
      pressing the Space bar, before the QSO is logged. Requires the
      "External Callsign Lookup" broadcast option to be enabled in N1MM.
      This is the "I've committed the callsign" trigger.
    * ContactInfo - sent when the contact is added to the log. Requires
      the "Contacts" broadcast option to be enabled.

    RadioInfo is deliberately ignored: its "OpCall"/"mycall" is the local
    operator's own callsign, not the station being worked. Returns the
    callsign string, or None if the packet carries no worked station.
    """
    raw = data.decode("utf-8", errors="replace")
    start = raw.find("<")
    if start < 0:
        return None
    try:
        root = ET.fromstring(raw[start:])
    except ET.ParseError:
        return None
    kind = root.tag.lower()
    if kind not in ("lookupinfo", "contactinfo", "contactreplace"):
        return None
    callsign = ""
    for el in root.iter():
        name = el.tag
        if name == "Call":
            return (el.text or "").strip().upper() or None
        if name.lower() == "call" and el.text and el.text.strip():
            callsign = el.text.strip()
            return callsign.upper() or None
    return callsign.upper() or None


def packet_freq_mhz(data):
    """Operating frequency in MHz from an N1MM broadcast packet, or None.

    N1MM carries the frequency in ``<rxfreq>`` / ``<txfreq>`` (on
    LookupInfo / ContactInfo) and ``<Freq>`` / ``<TXFreq>`` (on RadioInfo),
    all in *tens of hertz* - e.g. ``14430000`` is 144.300 MHz. Callbooker
    uses this to choose the HF vs VHF view per callsign.
    """
    raw = data.decode("utf-8", errors="replace")
    start = raw.find("<")
    if start < 0:
        return None
    try:
        root = ET.fromstring(raw[start:])
    except ET.ParseError:
        return None
    wanted = ("rxfreq", "txfreq", "freq")
    for el in root.iter():
        if el.tag.lower() in wanted and el.text and el.text.strip():
            try:
                tens_hz = float(el.text.strip())
            except ValueError:
                continue
            if tens_hz > 0:
                return tens_hz / 100000.0  # tens of Hz -> MHz
    return None


def normalize_call(call):
    if not call:
        return ""
    return "".join(ch for ch in call.upper() if ch.isalnum() or ch in "/.:")


def normalize_grid(grid):
    """Upper-case a maidenhead locator so sources agree on case.

    Some sources return the sub-square in lower case (e.g. "JN46la") and
    others in upper case ("JN46LA"); without this they would look like a
    disagreement in the side-by-side display.
    """
    return (grid or "").strip().upper()


class _HttpPool:
    """One kept-alive HTTPS connection per host.

    Every callbook lookup is a single GET, and back-to-back QSOs hit the
    same three or four hosts over and over. Re-using the connection skips
    the ~90 ms TLS handshake each time (measured: QRZCQ 118->33 ms,
    HamQTH 213->120 ms per request). Responses are requested gzip-encoded
    (the pages shrink 3-5x) and transparently decompressed.

    http.client connections are not thread-safe, so each host has its own
    lock; a stale or server-closed connection is reopened and the request
    retried once. If the pooled connection is busy (a retyped callsign can
    fire a second lookup at the same host), the caller doesn't queue
    behind it - it falls back to a one-shot connection so a slow source
    never blocks a fresh lookup.
    """

    def __init__(self):
        self._hosts = {}  # host -> [connection_or_None, threading.Lock]
        self._guard = threading.Lock()

    def _slot(self, host):
        with self._guard:
            slot = self._hosts.get(host)
            if slot is None:
                slot = [None, threading.Lock()]
                self._hosts[host] = slot
            return slot

    @staticmethod
    def _do(conn, path, hdrs):
        conn.request("GET", path, headers=hdrs)
        resp = conn.getresponse()
        body = resp.read()  # must drain fully to reuse the connection
        if resp.status >= 400:
            return None
        if "gzip" in (resp.getheader("Content-Encoding") or ""):
            body = gzip.decompress(body)
        return body.decode("utf-8", errors="replace")

    def get(self, url, headers=None, timeout=15):
        parts = urllib.parse.urlsplit(url)
        host = parts.netloc
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        hdrs = dict(headers or {})
        hdrs.setdefault("Accept-Encoding", "gzip")
        hdrs["Connection"] = "keep-alive"

        slot = self._slot(host)
        if not slot[1].acquire(blocking=False):
            # Host busy - use a throwaway connection instead of waiting.
            conn = None
            try:
                conn = http.client.HTTPSConnection(host, timeout=timeout)
                return self._do(conn, path, hdrs)
            except (OSError, http.client.HTTPException):
                return None
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
        try:
            for attempt in (1, 2):
                conn = slot[0]
                if conn is None:
                    conn = http.client.HTTPSConnection(host, timeout=timeout)
                    slot[0] = conn
                try:
                    return self._do(conn, path, hdrs)
                except (OSError, http.client.HTTPException):
                    try:
                        conn.close()
                    except Exception:
                        pass
                    slot[0] = None
                    if attempt == 2:
                        return None
        finally:
            slot[1].release()
        return None


_POOL = _HttpPool()


def http_get(url, headers=None, timeout=15):
    """GET *url* through the shared keep-alive pool.

    Returns the decoded body, or None on any network / HTTP error (so
    callers keep their existing "None means this source failed" contract).
    """
    return _POOL.get(url, headers, timeout)


# Bump whenever the per-source result shape changes (new field, different
# normalisation, ...) so stale entries from an older build are re-fetched
# once instead of being shown forever.
#   1  original per-source dicts
#   2  + 'cqzone' field, locators upper-cased
CACHE_SCHEMA = 2


# The only per-source fields the display ever reads. The cache stores just
# these, so a contest's worth of entries stays small on disk and in RAM.
_CACHE_FIELDS = ("name", "state", "cqzone", "grid", "country")


def _lan_trim(sources):
    """Reduce a list of per-source result dicts to just ``_CACHE_FIELDS``.

    The same shape the cache stores on disk - so a LAN gossip packet
    carries only the displayed fields, never a QRZ login or session key.
    Non-dict / None slots are dropped.
    """
    return [
        {k: (s.get(k) or "") for k in _CACHE_FIELDS}
        for s in sources
        if isinstance(s, dict)
    ]


class Cache:
    """Small JSON cache for callbook lookups.

    Writes are debounced: ``put()`` only marks the store dirty and the
    file is rewritten at most once every ``FLUSH_INTERVAL`` seconds (plus
    once on close), not on every new callsign - over a big contest that
    turns thousands of full-file rewrites into a few dozen. Set
    ``cache_persist=no`` in the .cfg to keep the cache purely in memory
    (no disk writes at all); it still de-dupes within the session.

    Expired / wrong-schema entries are pruned when the file is loaded, so
    it does not grow without bound across contests.
    """

    FLUSH_INTERVAL = 60  # seconds between disk writes while running

    def __init__(self, path, days, persist=True):
        self.path = path
        self.days = days
        self.persist = bool(persist and path)
        self._data = {}
        self._dirty = False
        self._last_flush = time.time()
        self._load()

    def _load(self):
        if not self.persist:
            return
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        cutoff = time.time() - self.days * 86400
        self._data = {
            call: e
            for call, e in data.items()
            if isinstance(e, dict)
            and e.get("v") == CACHE_SCHEMA
            and e.get("ts", 0) > cutoff
            and isinstance(e.get("sources"), list)
            and e["sources"]
        }

    def get(self, call):
        entry = self._data.get(call)
        if not entry:
            return None
        if (time.time() - entry.get("ts", 0)) > self.days * 86400:
            return None
        # Entries from an older result shape (missing fields, different
        # normalisation) are dropped so the next lookup re-fetches them.
        if entry.get("v") != CACHE_SCHEMA:
            return None
        sources = entry.get("sources")
        if not isinstance(sources, list) or not sources:
            return None
        return sources

    def put(self, call, sources):
        """Store a freshly resolved result. Returns the timestamp stored
        (used as the ``ts`` of the LAN gossip packet for this entry)."""
        now = time.time()
        self._data[call] = {
            "ts": now, "v": CACHE_SCHEMA, "sources": _lan_trim(sources),
        }
        self._dirty = True
        return now

    def merge(self, call, sources, ts):
        """Store an entry received from a LAN peer, but only if it is newer
        than what we already have (or we have nothing). Returns True if it
        was stored. The freshness check means a real re-work always wins
        over a stale gossip entry for the same call."""
        if not call or not isinstance(sources, list) or not sources:
            return False
        existing = self._data.get(call)
        if existing and existing.get("ts", 0) >= ts:
            return False
        self._data[call] = {
            "ts": ts, "v": CACHE_SCHEMA, "sources": _lan_trim(sources),
        }
        self._dirty = True
        return True

    def get_with_ts(self, call):
        """``(sources, ts)`` for a fresh cache entry, or None - for
        answering a LAN peer's call-request with the timestamp intact."""
        sources = self.get(call)
        if sources is None:
            return None
        return sources, self._data[call].get("ts", 0)

    def items_since(self, since):
        """``(call, sources, ts)`` for every fresh entry newer than
        *since*, newest first - the payload of a startup sync replay."""
        cutoff = time.time() - self.days * 86400
        out = [
            (call, e["sources"], e["ts"])
            for call, e in self._data.items()
            if e.get("v") == CACHE_SCHEMA
            and e.get("ts", 0) > max(since, cutoff)
            and isinstance(e.get("sources"), list) and e["sources"]
        ]
        out.sort(key=lambda t: t[2], reverse=True)
        return out

    def flush(self, force=False):
        """Write the store to disk if it is dirty and either ``force`` is
        set or the flush interval has elapsed. Driven from the GUI poll
        loop and called once on close; a no-op when persistence is off."""
        if not self._dirty or not self.persist:
            return
        if not force and (time.time() - self._last_flush) < self.FLUSH_INTERVAL:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, ensure_ascii=False)
            os.replace(tmp, self.path)
            self._dirty = False
            self._last_flush = time.time()
        except OSError:
            pass


def qrzcq_lookup(call, timeout=15):
    """Query QRZCQ.com for a callsign by parsing its public page.

    Returns a dict with 'name'/'qth'/'grid'/'class'/'state'/'cqzone'/
    'country' (any may be empty), or None on network/parse error.
    """
    url = "https://www.qrzcq.com/call/" + urllib.parse.quote(call.upper())
    raw = http_get(url, {"User-Agent": USER_AGENT}, timeout)
    if raw is None:
        return None

    name, addr = "", ""
    m = re.search(r'<p class="haminfoaddress">(.*?)</p>', raw, re.S)
    if m:
        block = m.group(1)
        b = re.search(r"<b[^>]*>([^<]+)</b>(.*)", block, re.S)
        if b:
            name = b.group(1).strip()
            a = b.group(2)
            a = re.sub(r"<br\s*/?>", " | ", a)
            a = re.sub(r"<[^>]+>", " ", a)
            a = re.sub(r"\s+", " ", a).strip(" |")
            for cut in ("APRS Info", "Call data", "&bull;", "&nbsp;"):
                idx = a.find(cut)
                if idx != -1:
                    a = a[:idx]
                    break
            a = re.sub(r"(?:\s*\|\s*)+$", "", a).strip(" |")
            addr = a

    def grab(label):
        mm = re.search(
            r"<b>" + label + r":</b></td><td align=\"left\">([^<]+)</td>", raw
        )
        return mm.group(1).strip() if mm else ""

    return {
        "name": name,
        "qth": addr,
        "grid": normalize_grid(grab("Locator")),
        "class": grab("Class"),
        "state": grab("Federal state"),
        "cqzone": grab("CQ Zone"),
        "country": "",
    }


# HamQTH XML API (https://www.hamqth.com/developers.php): free HamQTH account,
# xml.php?u=&p= -> <session_id> (valid 1 hour), then
# xml.php?id=<session>&callsign=<call>&prg=<program>. Login from the .cfg
# (hamqth_username / hamqth_password) via set_hamqth_login().
HAMQTH_XML = "https://www.hamqth.com/xml.php"


HAMQTH_PRG = "Callbooker"


HAMQTH_SESSION_TTL = 50 * 60     # renew a little before HamQTH's 60 min


_HAMQTH_LOGIN = ("", "")


_HAMQTH_SESSION = {}             # {"id": str, "ts": float}


_HAMQTH_SESSION_LOCK = threading.Lock()


_HAMQTH_TIER = ""                # "xml" / "web" - the path last used


def set_hamqth_login(username, password):
    global _HAMQTH_LOGIN
    _HAMQTH_LOGIN = ((username or "").strip(), password or "")
    _HAMQTH_SESSION.clear()


def _hamqth_xml(raw):
    # Parse a HamQTH XML reply with its default namespace removed.
    raw = re.sub(r'\sxmlns="[^"]*"', "", raw, count=1)
    try:
        return ET.fromstring(raw)
    except ET.ParseError:
        return None


def _hamqth_login(username, password, timeout=15):
    """(session_id, "") or (None, error text)."""
    url = HAMQTH_XML + "?" + urllib.parse.urlencode({"u": username, "p": password})
    raw = http_get(url, {"User-Agent": USER_AGENT}, timeout)
    if raw is None:
        return None, "network error"
    root = _hamqth_xml(raw)
    if root is None:
        return None, "parse error"
    err = (root.findtext("session/error") or "").strip()
    if err:
        return None, err
    sid = (root.findtext("session/session_id") or "").strip()
    return (sid or None), ("" if sid else "no session id")


def _hamqth_xml_lookup(call, username, password, timeout=15):
    """HamQTH via its XML API. Dict like qrzcq_lookup, {} = no record,
    None = login / network failure (the caller then tries the web page)."""
    with _HAMQTH_SESSION_LOCK:
        sid = _HAMQTH_SESSION.get("id")
        if not sid or time.time() - _HAMQTH_SESSION.get("ts", 0) > HAMQTH_SESSION_TTL:
            sid, err = _hamqth_login(username, password, timeout)
            if not sid:
                _HAMQTH_SESSION.clear()
                return None
            _HAMQTH_SESSION.update(id=sid, ts=time.time())
    url = HAMQTH_XML + "?" + urllib.parse.urlencode(
        {"id": sid, "callsign": call.upper(), "prg": HAMQTH_PRG})
    raw = http_get(url, {"User-Agent": USER_AGENT}, timeout)
    if raw is None:
        return None
    root = _hamqth_xml(raw)
    if root is None:
        return None
    err = (root.findtext("session/error") or "").strip()
    if err:
        if "session" in err.lower():
            _HAMQTH_SESSION.clear()      # expired - log in again next time
            return None
        return {}                        # e.g. "Callsign not found"
    s = root.find("search")
    if s is None:
        return {}
    t = lambda tag: (s.findtext(tag) or "").strip()
    return {
        "name": t("nick") or t("adr_name"),
        "qth": t("qth") or t("adr_city"),
        "grid": normalize_grid(t("grid")),
        "class": "",
        "state": t("us_state"),
        "cqzone": t("cq"),
        "country": t("country"),
    }


def hamqth_lookup(call, timeout=15):
    """HamQTH.com - **one** source: the XML API when a HamQTH login is
    configured (free account), else the public web page. Sets
    ``_HAMQTH_TIER``."""
    global _HAMQTH_TIER
    user, pw = _HAMQTH_LOGIN
    if user and pw:
        info = _hamqth_xml_lookup(call, user, pw, timeout)
        if info is not None:
            _HAMQTH_TIER = "xml"
            return info
    info = _hamqth_web_lookup(call, timeout)
    if info is not None:
        _HAMQTH_TIER = "web"
    return info


def _hamqth_web_lookup(call, timeout=15):
    """Query HamQTH.com public page for a callsign.

    HamQTH mirrors the same fields as QRZCQ (name, QTH, grid locator,
    country, ...) and is used as an additional source - its "Grid" row
    carries the QRA/maidenhead locator for the VHF view.

    Returns a dict in the same shape as qrzcq_lookup, or None on
    network error. Fields that are absent or hidden come back empty.
    """
    url = "https://www.hamqth.com/" + urllib.parse.quote(call.upper())
    raw = http_get(url, {"User-Agent": HAMQTH_UA}, timeout)
    if raw is None:
        return None

    def grab(label):
        m = re.search(
            r'<td[^>]*class="infoDesc"[^>]*>\s*' + re.escape(label) + r":\s*</td>"
            r"\s*<td[^>]*>(.*?)</td>",
            raw,
            re.S | re.I,
        )
        if not m:
            return ""
        val = re.sub(r"<[^>]+>", " ", m.group(1))
        return re.sub(r"\s+", " ", val).strip()

    return {
        "name": grab("Name"),
        "qth": grab("QTH"),
        "grid": normalize_grid(grab("Grid")),
        "class": grab("Class"),
        "state": grab("US State") or grab("State"),
        "cqzone": grab("CQ") or grab("CQ zone"),
        "country": grab("Country"),
    }


_QRZ_SESSION = {}  # username -> {"key": str, "ts": float}


_QRZ_SESSION_PATH = None  # set by run(); persists the key across restarts


def qrz_session_load(path):
    """Load a previously saved QRZ XML session key.

    The key is valid for ~1 hour, so carrying it across an app restart
    skips the ~0.6 s re-login on the first lookup. Called once at start-up.
    """
    global _QRZ_SESSION_PATH
    _QRZ_SESSION_PATH = path
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            _QRZ_SESSION.update(
                {k: v for k, v in data.items() if isinstance(v, dict)}
            )
    except (OSError, ValueError):
        pass


def _qrz_session_save():
    if not _QRZ_SESSION_PATH:
        return
    try:
        tmp = _QRZ_SESSION_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(_QRZ_SESSION, fh)
        os.replace(tmp, _QRZ_SESSION_PATH)
    except OSError:
        pass


def _qrz_login(username, password, timeout=15):
    """Log in to the paid QRZ.com XML Callbook Data service.

    Returns (session_key, error_message). On success a session key that
    is valid for ~1 hour / 500 lookups; on failure the QRZ error text.
    """
    query = urllib.parse.urlencode({"username": username, "password": password})
    url = "https://xmldata.qrz.com/xml/current/?" + query
    raw = http_get(url, {"User-Agent": USER_AGENT}, timeout)
    if raw is None:
        return None, "network error"
    # The QRZ XML carries a default namespace; drop it so the plain tag
    # lookups below (Error, Session/Key, ...) work without namespace paths.
    raw = re.sub(r' xmlns="https?://(?:xml|xmldata)\.qrz\.com"', "", raw, count=1)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return None, "parse error"
    err = root.findtext("Session/Error") or root.findtext("Error") or ""
    if err:
        return None, err
    return (root.findtext("Session/Key") or "").strip() or None, ""


# Which path qrz_lookup last took: "xml" (paid XML API) or "web" (public
# /db/ page). Read by the start-up self-test so it can show the QRZ status.
_QRZ_TIER = ""


_QRZ_SUBEXP = ""  # QRZ XML subscription expiry string, when known


def qrz_lookup(call, username="", password="", timeout=15):
    """QRZ.com lookup - **one** source, never two.

    Uses the paid QRZ.com XML API when credentials are configured and the
    subscription/session is usable; otherwise falls back to the public
    ``/db/<CALL>`` page (the maidenhead locator computed from the
    coordinates it embeds - no login, no account). Returns a dict like
    ``qrzcq_lookup`` or ``None``. Sets the module ``_QRZ_TIER`` to the path
    actually used.
    """
    global _QRZ_TIER
    if username and password:
        info = _qrz_xml_lookup(call, username, password, timeout)
        if info is not None:
            _QRZ_TIER = "xml"
            return info
    info = _qrz_web_lookup(call, timeout)
    if info is not None:
        _QRZ_TIER = "web"
    return info


def _qrz_xml_lookup(call, username, password, timeout=15):
    """Look up a callsign on the paid QRZ.com XML service.

    Needs a QRZ XML subscription; credentials come from the config file.
    Reuses the session key, re-logging in when it expired or the server
    rejected it. Returns a dict like qrzcq_lookup, or None on any failure
    (no subscription, bad login, network error, no record).
    """
    global _QRZ_SUBEXP
    if not username or not password:
        return None
    key = None
    sess = _QRZ_SESSION.get(username)
    if sess and (time.time() - sess.get("ts", 0)) < 2700:
        key = sess.get("key")
    if not key:
        key, err = _qrz_login(username, password, timeout)
        if err or not key:
            return None
        _QRZ_SESSION[username] = {"key": key, "ts": time.time()}
        _qrz_session_save()

    params = {"s": key, "callsign": call.upper()}
    url = "https://xmldata.qrz.com/xml/current/?" + urllib.parse.urlencode(params)
    raw = http_get(url, {"User-Agent": USER_AGENT}, timeout)
    if raw is None:
        return None
    raw = re.sub(r' xmlns="https?://(?:xml|xmldata)\.qrz\.com"', "", raw, count=1)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return None
    _QRZ_SUBEXP = (root.findtext("Session/SubExp") or "").strip()
    err = root.findtext("Session/Error") or root.findtext("Error") or ""
    if err:
        if "session" in err.lower():
            _QRZ_SESSION.pop(username, None)  # drop stale key, retry next time
            _qrz_session_save()
        return None
    cs = root.find("Callsign")
    if cs is None:
        return None

    def t(field):
        el = cs.find(field)
        return (el.text or "").strip() if el is not None else ""

    addr1, addr2 = t("addr1"), t("addr2")
    qth = " | ".join(x for x in (addr2, addr1) if x)
    return {
        "name": t("fname") or t("name"),
        "qth": qth,
        "grid": normalize_grid(t("grid")),
        "class": t("class"),
        "state": t("state"),
        "cqzone": t("cqzone"),
        "country": t("country"),
    }


def maidenhead_from_latlon(lat, lon):
    """Convert WGS84 coordinates to a 6-char maidenhead locator.

    Used to derive the grid square from the coordinates that QRZ.com
    embeds on its public callsign pages.
    """
    try:
        lat = float(lat)
        lon = float(lon)
    except (TypeError, ValueError):
        return ""
    a = lon + 180.0
    b = lat + 90.0
    out = chr(ord("A") + int(a / 20)) + chr(ord("A") + int(b / 10))
    a -= int(a / 20) * 20
    b -= int(b / 10) * 10
    out += str(int(a / 2)) + str(int(b / 1))
    a -= int(a / 2) * 2
    b -= int(b / 1) * 1
    out += chr(ord("A") + int(a * 12)) + chr(ord("A") + int(b * 24))
    return out


def _qrz_web_lookup(call, timeout=15):
    """Grab the locator from the public QRZ.com /db/<CALL> page.

    The QRZ fallback for when the paid XML API is not available. QRZ only
    shows its full Detail tab ("Grid square") to logged-in users, but
    every callsign page embeds the station's coordinates as cs_lat /
    cs_lon - so the 6-char maidenhead locator can be computed for free,
    without any account or subscription.

    Returns a dict in the same shape as qrzcq_lookup (grid filled in from
    the coordinates), or None on a network error.
    """
    url = "https://www.qrz.com/db/" + urllib.parse.quote(call.upper())
    raw = http_get(
        url,
        {"User-Agent": HAMQTH_UA, "Accept-Language": "en-US,en;q=0.9"},
        timeout,
    )
    if raw is None:
        return None
    lat = re.search(r'var cs_lat = "([0-9.\-]+)"', raw)
    lon = re.search(r'var cs_lon = "([0-9.\-]+)"', raw)
    grid = ""
    if lat and lon:
        grid = normalize_grid(maidenhead_from_latlon(lat.group(1), lon.group(1)))
    return {
        "name": "",
        "qth": "",
        "grid": grid,
        "class": "",
        "state": "",
        "cqzone": "",
        "country": "",
    }


def clamp_cache_days(days):
    """The cache freshness window: at least 1 day, at most MAX_CACHE_DAYS
    (3). A `cache_days` in the .cfg can shorten it but not extend it -
    callbook data drifts, so a stale entry should re-fetch within days."""
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = DEFAULT_CACHE_DAYS
    return max(1, min(days, MAX_CACHE_DAYS))


def classify_result(res):
    """'ok' (real fields), 'empty' (answered, nothing in it) or 'fail'
    (None = network / HTTP error). Same rule as the self-test."""
    if res is None:
        return "fail"
    return "ok" if any(res.values()) else "empty"
