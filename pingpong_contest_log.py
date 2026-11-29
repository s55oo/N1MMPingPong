"""Read the local N1MM contest selected by AppInfo and derive lamp status."""
import calendar
import hashlib
import json
import os
import re
import socket
import sqlite3
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime
from itertools import groupby
from pathlib import Path

from pingpong_common import n1mm_ini_path
from pingpong_contest import FLASH_SECONDS, MAGIC

BAND_EDGES = ((1.8, 2.0, "160"), (3.5, 4.0, "80"), (7.0, 7.3, "40"),
              (14.0, 14.35, "20"), (21.0, 21.45, "15"), (28.0, 29.7, "10"))
METRES = {low: band for low, _, band in BAND_EDGES}


def band_metres(mhz):
    return next((label for low, high, label in BAND_EDGES if low <= mhz <= high), None)


def local_input(src, interfaces):
    if src == "127.0.0.1":
        return True
    if src not in interfaces:
        return False
    # The interface list can lag a DHCP/VPN change. Binding to the address
    # checks that the OS still owns it before it can select or refresh a log.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind((src, 0))
        return True
    except OSError:
        return False


def selection(data):
    if b"<appinfo" not in data.lower():
        return None
    try:
        root = ET.fromstring(data[data.index(b"<"):])
    except (ET.ParseError, ValueError):
        return None
    if root.tag.lower() != "appinfo":
        return None
    fields = {el.tag.lower(): (el.text or "").strip() for el in root}
    return fields.get("dbname", ""), fields.get("contestnr", ""), fields.get("contestname", "").upper()


def database_paths(name, folder):
    path = Path(name)
    if not name or path.suffix.lower() != ".s3db" or str(path).startswith(("//", "\\\\")):
        raise ValueError("invalid local N1MM database")
    if path.is_absolute():
        return [path] if path.is_file() else []
    if folder:
        path = Path(folder) / path.name
        return [path] if path.is_file() else []
    return sorted({(d / path.name).resolve() for d in database_dirs() if (d / path.name).is_file()})


def database_dirs():
    home = Path.home()
    dirs = {Path(n1mm_ini_path()).parent / "Databases"}
    for base in (home, Path(os.environ.get("OneDrive") or home / "OneDrive")):
        for docs in ("Documents", "Dokumenti"):
            dirs.add(base / docs / "N1MM Logger+" / "Databases")
    return dirs


TRN_NAME = re.compile(r"(?:(.+\.s3db)\s*[-–—]\s*)?(.+?)\s*[-–—]\s*"
                      r"(\d{4}-\d{2}-\d{2})\s*[-–—]\s*(\d+)\.trn", re.IGNORECASE)


class NoTransaction(ValueError):
    """The active local contest cannot be identified from the transaction files."""


class MissingTransaction(NoTransaction):
    """No transaction files exist in the configured database folders."""


def contest_weekend(name, now):
    year = time.gmtime(now).tm_year
    month = 11 if contest_name(name) == "CQWWCW" else 10
    weekday, days = calendar.monthrange(year, month)
    sunday = days - (weekday + days - 1 - calendar.SUNDAY) % 7
    return calendar.timegm((year, month, sunday - 1, 0, 0, 0))


def latest_transaction(roots, now, *, any_contest=False):
    """Select by write time across all contests; legacy Overview supports only CQ WW."""
    newest = -1
    candidates = set()
    for root in roots:
        directory = root / "TransactionLogFiles"
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if not entry.name.lower().endswith(".trn") or not entry.is_file():
                        continue
                    try:
                        stamp = entry.stat().st_mtime_ns
                    except FileNotFoundError:
                        continue
                    if stamp > newest:
                        newest = stamp
                        candidates.clear()
                    if stamp == newest:
                        candidates.add(Path(entry.path).resolve())
        except FileNotFoundError:
            continue
    if not candidates:
        raise MissingTransaction("No .TRN files in " + ", ".join(str(r / "TransactionLogFiles") for r in sorted(roots)))
    if len(candidates) != 1:
        raise NoTransaction("Multiple transaction files share the newest write time.")
    path = candidates.pop()
    match = TRN_NAME.fullmatch(path.name)
    if not match:
        raise NoTransaction(f"Unrecognized transaction filename: {path.name}")
    db, name, date, nr = match.groups()
    start = utc(date)
    if start is None:
        raise NoTransaction(f"Invalid transaction date: {path.name}")
    if not any_contest and (not cqww(name) or not contest_weekend(name, now) <= now < contest_weekend(name, now) + 48 * 3600):
        raise NoTransaction(f"The newest transaction file is outside the active CQ WW contest: {path.name}")
    root = path.parent.parent
    if db:
        database = root / db
    else:
        # Earlier N1MM filenames omit the database. A contest number by
        # itself is only unique within a single database.
        matches = []
        for candidate in root.iterdir():
            if candidate.suffix.lower() != ".s3db" or not candidate.is_file():
                continue
            try:
                probe = open_db(candidate)
                try:
                    if not probe.execute("SELECT 1 FROM sqlite_master WHERE lower(name)='contestinstance'").fetchone():
                        continue
                    row = probe.execute("SELECT ContestName,StartDate FROM ContestInstance WHERE ContestNR=?",
                                        (int(nr),)).fetchone()
                    if row and contest_name(row[0]) == contest_name(name) and matches_date(utc(row[1]), date):
                        matches.append(candidate)
                finally:
                    probe.close()
            except sqlite3.Error as exc:
                if (getattr(exc, "sqlite_errorcode", 0) & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise BlockingIOError(f"Waiting for {candidate.name} to finish writing.") from exc
                raise NoTransaction(f"Cannot verify {candidate.name}: {exc}") from exc
        if len(matches) != 1:
            raise NoTransaction(f"{len(matches)} local databases match {path.name}.")
        database = matches[0]
    return (str(database), nr, name.upper()), date


def unknown(reason=""):
    return {"category": "unknown", "signals": {}, "last": {}, "reason": reason}


def contest_name(name):
    name = str(name or "").strip().upper()
    cq = name.replace("-", "").replace(" ", "").replace("CQWWDX", "CQWW")
    return cq if cq in ("CQWWCW", "CQWWSSB") else name


def cqww(name):
    return contest_name(name) in ("CQWWCW", "CQWWSSB")


def open_db(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
    db.row_factory = sqlite3.Row
    return db


def utc(value):
    try:
        dt = datetime.fromisoformat(str(value))
        return calendar.timegm(dt.utctimetuple())
    except (OverflowError, ValueError):
        return None


def matches_date(timestamp, date):
    return timestamp is not None and time.strftime("%Y-%m-%d", time.gmtime(timestamp)) == date


def contact_groups(contacts):
    # At N1MM's one-second resolution, repeated QSOs on one band have a
    # definite band. Two different bands in one second have no known order.
    for ts, group in groupby(contacts, key=lambda item: item[0]):
        group = list(group)
        bands = {band for _, band, _, _ in group}
        ids = frozenset(qid for _, _, qid, _ in group)
        flags = {flag for _, _, _, flag in group}
        qualifies = True in flags
        if not qualifies and None in flags:
            qualifies = None
        yield ts, bands, ids, qualifies


def multi_two_row(contacts, now, name, violations):
    hour = int(now) // 3600
    count_hour = None
    previous = set()
    used = 0
    ambiguous = False
    for ts, bands, ids, _ in contact_groups(contacts):
        if ts // 3600 != count_hour:
            used, ambiguous = 0, False
            count_hour = ts // 3600
        # Retain previous-hour events through the ten-second rollover window.
        if count_hour >= hour - 1:
            if len(bands) > 1 or (len(previous) > 1 and previous & bands):
                ambiguous = True
            if previous and previous.isdisjoint(bands):
                used += 1
                if used > 8 and not ambiguous and len(previous) == len(bands) == 1:
                    frm, to = next(iter(previous)), next(iter(bands))
                    violations[name, to, ids] = (ts, f"{name} · LIMIT EXCEEDED · {used}/8 · {frm} → {to} m")
        previous = bands
    if not previous:
        return None
    if count_hour != hour:
        used, ambiguous = 0, False
    if ambiguous or len(previous) != 1:
        return {"reason": "qso_order"}
    return {"band": next(iter(previous)), "used": used}


def multi_single_row(contacts, now, name, violations):
    held = None
    until = 0
    previous = set()
    uncertain_since = None
    for ts, bands, ids, qualifies in contact_groups(contacts):
        minute = ts - ts % 60
        if qualifies is None:
            return {"reason": "multiplier_data"}
        if len(bands) > 1 or uncertain_since is not None:
            # A qualifying change after all possible holds expired restores
            # a definite deadline even after conflicting simultaneous QSOs.
            if (len(bands) == 1 and qualifies and bands.isdisjoint(previous)
                    and uncertain_since is not None and minute >= uncertain_since + 600):
                held, until, uncertain_since = next(iter(bands)), minute + 600, None
            else:
                uncertain_since = minute
        else:
            band = next(iter(bands))
            if held != band and minute < until:
                if bands != previous:
                    frm = next(iter(previous))
                    at = time.strftime("%H:%M", time.gmtime(ts))
                    allowed = time.strftime("%H:%M", time.gmtime(until))
                    text = (f"{name} · EARLY BAND CHANGE · {frm} → {band} m at {at}"
                            f" · allowed {allowed} UTC")
                    violations[name, band, ids] = (ts, text)
            elif held != band and qualifies:
                held, until = band, minute + 600
        previous = bands
    if uncertain_since is not None:
        cutoff = uncertain_since + 600
        if len(previous) == 1 and now >= cutoff and name == "RUN":
            return {"band": next(iter(previous)), "until": cutoff}
        row = {"reason": "qso_order"}
        if now < cutoff:
            row["_retry_at"] = cutoff
        return row
    return {"band": held, "until": until} if held else None


def snapshot(db, nr, announced, now, violations, expected_date=None, operating_start=None, evidence=None):
    info = db.execute("SELECT * FROM ContestInstance WHERE ContestNR=?", (nr,)).fetchone()
    if info is None or contest_name(info["ContestName"]) != contest_name(announced):
        return unknown("contest_mismatch")
    stored_start = start = utc(info["StartDate"])
    if evidence is not None:
        evidence["stored_start"] = start
    if expected_date and not matches_date(start, expected_date):
        return unknown("contest_dates")
    generic = not cqww(info["ContestName"])
    if generic:
        start = None  # Other contests can span any number of days.
    if operating_start is not None:
        start = operating_start
    op = str(info["OperatorCategory"] or "").upper()
    tx = str(info["TransmitterCategory"] or "").upper()
    if generic or op in ("SINGLE-OP", "SINGLE-OP-ASSISTED", "CHECKLOG"):
        category = "activity"
    elif op == "MULTI-OP" and (tx == "UNLIMITED" or str(info["StationCategory"] or "").upper() == "DISTRIBUTED"):
        category = "activity"
    elif op in ("MULTI-OP", "MULTI-ONE") and tx == "ONE":
        category = "MS"
    elif op == "MULTI-OP" and tx == "TWO":
        category = "M2"
    else:
        return unknown()
    names = {"MS": ("RUN", "MULT"), "M2": ("TX1", "TX2")}.get(category, ())
    signals = {name: [] for name in names}
    last = {}
    latest = None
    skipped = kept = 0
    hour = int(now) // 3600
    fields = "TS,ID,Band,Freq,Run1Run2,NetBiosName"
    roles = {}  # Multi-Single: (PC, radio) -> (time, RUN/MULT) of its latest QSO
    if category == "MS":
        columns = {col[1].lower() for col in db.execute("PRAGMA table_info(DXLOG)")}
        for flag in ("IsMultiplier1", "IsMultiplier2", "RadioNR"):
            fields += "," + (flag if flag.lower() in columns else "NULL AS " + flag)
    rows = db.execute(f"SELECT {fields} FROM DXLOG WHERE ContestNR=? ORDER BY TS", (nr,))
    for row in rows:
        ts = utc(row["TS"])
        if start and start > 0 and ts is not None and not start <= ts < start + 48 * 3600:
            skipped += 1
            continue
        if ts is None or not str(row["ID"] or "").strip():
            return unknown("incomplete_log")
        latest = max(latest or ts, ts)
        kept += 1
        if ts > now + 2:
            state = unknown("future_qso")
            state["_retry_at"] = ts - 2
            return state
        if category == "M2" and ts // 3600 > hour:
            continue
        station = row["NetBiosName"]
        if isinstance(station, str) and station.strip():
            station = station.strip().upper()
            last[station] = max(ts, last.get(station, 0))
        if names:
            try:
                band = METRES.get(float(row["Band"] or 0))
                if not band:
                    freq = float(row["Freq"] or 0) / 1000
                    band = band_metres(freq)
            except (TypeError, ValueError):
                band = None
            if not band:
                return unknown("invalid_band")
            role = str(row["Run1Run2"])
            if role not in ("1", "2"):
                return unknown()
            qualifies = True
            if category == "MS" and role == "2":
                flags = (row["IsMultiplier1"], row["IsMultiplier2"])
                if all(value in (0, 1) for value in flags) or 1 in flags:
                    qualifies = 1 in flags
                else:
                    qualifies = None
            signals[names[int(role) - 1]].append((ts, band, str(row["ID"]), qualifies))
            if category == "MS" and isinstance(station, str) and station:
                try:
                    radio = int(row["RadioNR"] or 1)
                except (TypeError, ValueError):
                    radio = 1
                key = (station, radio)
                if ts >= roles.get(key, (0, ""))[0]:
                    roles[key] = (ts, names[int(role) - 1])
    if (operating_start is not None or generic) and latest is not None:
        # N1MM indexes TS. Restrict to this UTC day or later, then compare
        # parsed timestamps so equivalent ISO spellings count as a tie.
        day = time.strftime("%Y-%m-%d", time.gmtime(latest))
        others = db.execute("SELECT TS FROM DXLOG WHERE TS >= ? AND ContestNR IS NOT ?",
                            (day, nr))
        if any((utc(row[0]) or 0) >= latest for row in others):
            return unknown("conflicting_log")
    if evidence is not None:
        evidence.update(count=kept, latest=latest)
    if operating_start is not None and not kept and (expected_date or skipped or stored_start != operating_start):
        return unknown("no_weekend_qso")
    if skipped and not kept:
        return unknown("contest_dates")
    state = {"category": category, "last": last, "signals": {}}
    for name, items in signals.items():
        derive = multi_two_row if category == "M2" else multi_single_row
        row = derive(items, now, name, violations)
        if row == {"reason": "multiplier_data"}:
            state["missing_multiplier_flags"] = True
            row = {"reason": "qso_order"}
        if row and "_retry_at" in row:
            state["_retry_at"] = min(state.get("_retry_at", float("inf")), row.pop("_retry_at"))
        state["signals"][name] = row
    if category == "M2":
        state["hour"] = hour
    if category == "MS" and roles:
        # Each PC's RUN/MULT tag (N1MM Ctrl+Alt+M) from its latest QSO, per
        # radio: lamps use it when their radio has no manual assignment.
        newest = sorted(roles.items(), key=lambda item: -item[1][0])[:32]
        state["roles"] = {}
        for (station, radio), (_ts, name) in newest:
            state["roles"].setdefault(station, {})[str(radio)] = name
    return state


class WarningWindow:
    """Start a monotonic ten-second window once per confirmed band transition."""

    def __init__(self):
        self.known = None
        self.violations = {}
        self.active = {}

    def update(self, violations, now, baseline=False):
        mono = time.monotonic()
        known = {}
        active = {}
        for (name, band, ids), (logged, text) in violations.items():
            keys = [(name, band, qid) for qid in ids]
            prior = [self.known[key] for key in keys if self.known and key in self.known]
            if prior:
                end = max(prior)
            elif baseline:
                end = mono
            elif self.known is None:
                end = mono + FLASH_SECONDS - max(0, now - logged)
            else:
                end = mono + FLASH_SECONDS
            for key in keys:
                known[key] = end
            if end > mono:
                # Pick a representative ID for failover without publishing log IDs.
                event = self.event_id(min(keys))
                active[event] = (name, logged, text, end)
        self.known, self.active = known, active
        self.violations = violations

    @staticmethod
    def event_id(key):
        return hashlib.sha256(json.dumps(key).encode()).hexdigest()[:32]

    def inherit(self, flashes):
        """Continue a prior master's live window only for a locally confirmed event."""
        if not flashes or not self.known:
            return
        mono, now = time.monotonic(), time.time()
        for (name, band, ids), (logged, text) in self.violations.items():
            keys = [(name, band, qid) for qid in ids]
            event = self.event_id(min(keys))
            # Replicas may have learned coincident QSOs in a different order.
            matches = [flashes[token] for key in keys if (token := self.event_id(key)) in flashes]
            if matches:
                left = max(0, min(FLASH_SECONDS, max(f["expires"] for f in matches) / 1000 - now))
                end = mono + left
                for key in keys:
                    self.known[key] = end
                self.active[event] = (name, logged, text, end)

    def packet(self):
        mono, wall = time.monotonic(), time.time()
        signals = {}
        for event, (name, ts, text, end) in self.active.items():
            if end > mono:
                signals[name] = max(signals.get(name, (0, 0, "", "")), (end, ts, text, event))
        return [{"text": text, "ms": max(1, int((end - mono) * 1000)),
                 "window": int(end * 1000), "event": event,
                 "expires": round((wall + end - mono) * 1000)}
                for end, _, text, event in signals.values()]


class LogReader:
    def __init__(self):
        self.evidence = {}
        self.db = self.key = self.revision = self.state = None
        self.warnings = WarningWindow()
        self.category = None
        self.last_read = 0
        self.retry_at = float("inf")

    def close(self):
        if self.db is not None:
            self.db.close()
        self.evidence = {}
        self.db = self.key = self.revision = self.state = None
        self.warnings = WarningWindow()
        self.category = None

    def read(self, selected, folder, now, expected_date=None, operating_start=None):
        name, nr, contest = selected
        same_log = False
        try:
            paths = database_paths(name, folder)
            if not paths or not nr.isdecimal():
                self.close()
                return unknown()
            if len(paths) > 1:
                matches = []
                for candidate in paths:
                    probe = open_db(candidate)
                    try:
                        row = probe.execute("SELECT ContestName FROM ContestInstance WHERE ContestNR=?", (int(nr),)).fetchone()
                        if row and contest_name(row[0]) == contest_name(contest):
                            matches.append(candidate)
                    finally:
                        probe.close()
                if len(matches) != 1:
                    self.close()
                    return unknown("duplicate_database" if matches else "contest_mismatch")
                path = matches[0]
            else:
                path = paths[0]
            key = path, path.stat().st_ino, nr, contest_name(contest), expected_date, operating_start
            if key != self.key:
                self.close()
                self.db = open_db(path)
                self.key = key
            same_log = True
            revision = self.db.execute("PRAGMA data_version").fetchone()[0], int(now) // 3600
            if revision != self.revision or now < self.last_read or now >= self.retry_at:
                self.db.execute("BEGIN")
                try:
                    violations = {}
                    evidence = {}
                    state = snapshot(self.db, int(nr), contest, now, violations, expected_date, operating_start, evidence)
                    self.state, self.evidence = state, evidence
                    if self.state and self.state["category"] in ("MS", "M2"):
                        changed = self.category is not None and self.category != self.state["category"]
                        if changed:
                            self.warnings = WarningWindow()
                        self.warnings.update(violations, now, baseline=changed)
                    if self.state and self.state["category"] != "unknown":
                        self.category = self.state["category"]
                    self.retry_at = self.state.pop("_retry_at", float("inf")) if self.state else float("inf")
                finally:
                    self.db.rollback()
                self.revision = revision
            self.last_read = now
            return self.state
        except sqlite3.OperationalError as exc:
            if same_log and (getattr(exc, "sqlite_errorcode", 0) & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                if operating_start is None and cqww(contest) and self.state and self.warnings.packet() and now - self.last_read <= FLASH_SECONDS:
                    return self.state
                return unknown()
            self.close()
            return unknown()
        except (sqlite3.Error, OSError, ValueError, OverflowError, IndexError):
            self.close()
            return unknown()


class MasterLog:
    """Rebuild each status from the live DB; persist only verified log identity."""

    def __init__(self, folder, cache):
        self.folder = folder
        self.cache = cache
        self.reader = LogReader()
        self.detail = ""
        self.saved = None
        self.cache_dirty = False
        if cache:
            try:
                value = json.loads(cache.read_text(encoding="utf-8"))
                if isinstance(value, list):
                    if (len(value) == 2 and value[0] == "switched" and type(value[1]) is int
                            and 0 <= value[1] < 253402300800):
                        self.saved = value
                    elif (len(value) == 6 and all(isinstance(value[i], str) for i in (0, 2, 3))
                          and all(type(value[i]) is int for i in (1, 4, 5))
                          and Path(value[0]).is_absolute() and Path(value[0]).suffix.lower() == ".s3db"
                          and value[2].isdecimal() and value[3].strip()
                          and 0 <= value[4] < 253402300800 and 0 <= value[5] < 253402300800
                          and value[5] == (contest_weekend(value[3], value[5]) if cqww(value[3]) else 0)):
                        self.saved = value
            except (OSError, ValueError, OverflowError, RecursionError):
                pass

    def remember(self, identity):
        if self.saved != identity:
            self.saved = identity
            self.cache_dirty = True

    def read(self, selected, live, now):
        state = self._read(selected, live, now)
        if self.cache_dirty and self.cache:
            tmp = self.cache.with_suffix(".tmp")
            try:
                tmp.write_text(json.dumps(self.saved), encoding="utf-8")
                tmp.replace(self.cache)
                self.cache_dirty = False
            except OSError:
                self.detail += " (session file unavailable)"
        return state

    def _read(self, selected, live, now):
        date = None
        cache_only = False
        self.external_allowed = False
        if selected is None:
            try:
                roots = {Path(self.folder)} if self.folder else database_dirs()
                selected, date = latest_transaction(roots, now, any_contest=True)
            except MissingTransaction as exc:
                # A cached path is only a hint inside configured roots. The DB
                # identity, contest instance and UTC weekend must still match.
                saved = self.saved
                if (not saved or len(saved) != 6 or
                        (saved[5] != 0 and not saved[5] <= now < saved[5] + 48 * 3600) or
                        Path(saved[0]).parent not in {r.resolve() for r in roots}):
                    self.external_allowed = not saved
                    self.detail = str(exc)
                    self.reader.close()
                    return unknown("unverified_log")
                cache_only = True
                selected = saved[0], saved[2], saved[3]
                date = time.strftime("%Y-%m-%d", time.gmtime(saved[4]))
            except (NoTransaction, OSError) as exc:
                self.detail = str(exc)
                self.reader.close()
                return unknown("unverified_log")
        self.detail = f"{Path(selected[0]).name} / {selected[2]} #{selected[1]}"
        if date is None and self.saved and len(self.saved) == 6:
            old_path, _, old_nr, old_mode, _, _ = self.saved
            if ((Path(selected[0]).is_absolute() and Path(selected[0]).resolve() != Path(old_path)) or
                    (Path(selected[0]).name.casefold(), selected[1], contest_name(selected[2])) != (
                    Path(old_path).name.casefold(), old_nr, old_mode)):
                self.remember(["switched", int(now)])
        if not live:
            return unknown("radio_offline")
        weekend = contest_weekend(selected[2], now) if cqww(selected[2]) else 0
        if weekend and not weekend <= now < weekend + 48 * 3600:
            if date:
                return None
            state = self.reader.read(selected, self.folder, now)
            start = self.reader.evidence.get("stored_start")
            if start and not start <= now < start + 48 * 3600:
                return unknown("contest_dates")
            return state
        state = self.reader.read(selected, self.folder, now, expected_date=date, operating_start=weekend or None)
        if not state or state["category"] == "unknown":
            if state and state.get("reason") in ("conflicting_log", "contest_mismatch", "contest_dates"):
                if self.saved and len(self.saved) == 6:
                    self.remember(["switched", int(now)])
            return state
        path, inode, nr, mode, _, _ = self.reader.key
        identity = [str(path.resolve()), inode, nr, mode, self.reader.evidence["stored_start"], weekend]
        if cache_only and identity != self.saved:
            return unknown("unverified_log")
        latest = self.reader.evidence["latest"]
        if date and self.saved and len(self.saved) == 6 and self.saved != identity:
            # A recent QSO in a different DB may predate the last AppInfo
            # switch. Require new logging after observing the disagreement.
            self.remember(["switched", int(now)])
        if date and latest is None:
            return unknown("stale_log")
        if (date and self.saved and len(self.saved) == 2 and self.saved[0] == "switched"
                and isinstance(self.saved[1], int) and self.reader.evidence["latest"] <= self.saved[1]):
            return unknown("unverified_log")
        if date and (self.saved != identity or (cache_only and not weekend)) and now - latest > 1800:
            self.detail += " (waiting for a recent QSO to verify this log)"
            return unknown("stale_log") if weekend else None
        if self.reader.evidence["latest"] is not None and identity[4] is not None:
            self.remember(identity)
        return state


def publish_loop(app):
    master_log = MasterLog(app._contest_folder, getattr(app, "_contest_cache", None))
    reader = master_log.reader
    instance = None
    seq = 0
    inherited = {}
    try:
        while not app.stop.is_set():
            with app.lock:
                selected = app._contest_selection
                master = app._i_am_master
                seen = app._contest_radio_seen
            if master:
                try:
                    state = master_log.read(selected, seen is not None and time.monotonic() - seen <= 30, time.time())
                except (OSError, ValueError, TypeError, OverflowError, sqlite3.Error) as exc:
                    master_log.detail = str(exc)
                    master_log.external_allowed = False
                    reader.close()
                    state = unknown("unverified_log")
                with app.lock:
                    if app._i_am_master and app._contest_selection == selected:
                        app._contest_local_owner = not master_log.external_allowed
                        if master_log.external_allowed:
                            # The external sender's own TTL expires its status.
                            # An interleaved native heartbeat would retire that sender.
                            instance = None
                        else:
                            if instance is None:
                                instance = uuid.uuid4().hex
                                seq = 0
                                previous = getattr(app, "_contest_msg", None) or {}
                                inherited = {f["event"]: f for f in previous.get("flash", []) if "event" in f}
                            seq += 1
                            msg = dict(v=1, instance=instance, seq=seq, sent=int(time.time()),
                                       ttl=10, state=state, log=master_log.detail[:256])
                            if state and state.get("category") in ("MS", "M2"):
                                if inherited:
                                    reader.warnings.inherit(inherited)
                                    inherited = {}
                                msg["flash"] = reader.warnings.packet()
                            app._publish_contest(MAGIC + json.dumps(msg, separators=(",", ":")).encode())
            else:
                with app.lock:
                    app._contest_local_owner = False
                instance = None
                reader.close()
            app.stop.wait(2)
    finally:
        reader.close()


class OverviewRecovery:
    """Supply the existing master's loopback fallback using this PC's own log."""

    def __init__(self, folder):
        self.roots = {Path(folder)} if folder else database_dirs()
        self.reader = LogReader()
        self.instance = uuid.uuid4().hex
        self.seq = 0
        self.published = False
        self.note = ""
        self.verified = None
        self.confirmed_log = None

    def packet(self, now, radio_live):
        self.verified = None
        try:
            active = latest_transaction(self.roots, now)
        except OSError as exc:
            self.note = str(exc)
            return None  # retain the last verified log and its warning history during a retry
        except NoTransaction as exc:
            self.note = str(exc)
            active = None
        if active is None:
            self.reader.close()
            self.confirmed_log = None
            if not self.published:
                return None
            state = None
        elif not radio_live:
            self.note = "Waiting for the master’s N1MM Radio feed."
            state = unknown("radio_offline")
        else:
            selected, date = active
            weekend = contest_weekend(selected[2], now)
            state = self.reader.read(selected, "", now, expected_date=date, operating_start=weekend)
            self.note = f"{selected[2]} · {Path(selected[0]).name} · contest {selected[1]} · stored date {date}"
            if state and state["category"] in ("MS", "M2", "activity"):
                evidence = self.reader.evidence
                latest = evidence["latest"]
                self.note += time.strftime(" · weekend %Y-%m-%d", time.gmtime(weekend))
                self.note += f" · {evidence['count']} QSOs" + time.strftime(" · latest %Y-%m-%d %H:%M:%S UTC", time.gmtime(latest))
                identity = self.reader.key
                if now - latest <= 1800:
                    self.confirmed_log = identity
                    self.verified = selected, date, weekend
                elif not matches_date(weekend, date) and self.confirmed_log != identity:
                    state = unknown("stale_log")
            if state and state.get("category") == "unknown":
                self.confirmed_log = None
                reason = state.get("reason", "")
                self.note += {"no_weekend_qso": " · waiting for the first QSO in the official weekend",
                              "stale_log": " · waiting for a QSO logged in the last 30 minutes",
                              "conflicting_log": " · another contest has an equally recent or newer QSO"}.get(
                                  reason, " · check database " + str(reason))
        self.seq += 1
        self.published = active is not None
        msg = dict(v=1, instance=self.instance, seq=self.seq, sent=int(now), ttl=10, state=state)
        if state and state["category"] in ("MS", "M2"):
            msg["flash"] = self.reader.warnings.packet()
        return MAGIC + json.dumps(msg, separators=(",", ":")).encode()
