"""Desktop integration for the first-claim keyboard interlock."""
from typing import NamedTuple
from queue import Empty, Full, Queue
from pathlib import Path
import os
import socket
import threading
import time
from xml.etree import ElementTree

import pingpong_keys as keys
from pingpong_common import BANDS, HELLO_INTERVAL, band_of, group_of, locked
from pingpong_enrollment import Enrollment
from pingpong_interlock_session import PromiseFile, StationSession
from pingpong_net import send_relay


class ShortcutRadio(NamedTuple):
    radio_nr: int
    key: tuple
    tx: bool


class PriorityTicket(NamedTuple):
    context: tuple
    permission: object
    generation: int
    window: int
    group: tuple


class LampInterlock:
    def __init__(self, app, hosts=(), *, host=None, send=None, automatic=False, state_dir=None):
        self.app = app
        self.host = (host or socket.gethostname()).casefold()
        self.lock = threading.RLock()
        self.queue = Queue(maxsize=256)
        self.selected = None
        self.session = None
        self.error = ""
        self.context = None
        self.direct = {}
        self.bands = frozenset(band for _, _, band in BANDS)
        self.enrollment = None
        self.discovery_after = time.monotonic() + 2 * HELLO_INTERVAL
        self.focus = None
        self.cancel_generation = 0
        self.press_generation = 0
        self.priority_ticket = None
        self.busy_until = 0
        try:
            legacy = PromiseFile(Path(app.settings.path).with_name("interlock-ballot.json"))
            promises = legacy
            if automatic:
                if state_dir is None:
                    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "state")
                    state_dir = base / "N1MMPingPong" / StationSession.digest(self.host)
                self.enrollment = Enrollment(state_dir / "membership.json", self.host, hosts)
                promises = PromiseFile(state_dir / "ballot.json", self.enrollment)
                if self.enrollment.record is None and promises.path.exists():
                    raise ValueError("missing previously used membership")
            self.session = StationSession(app.node_id, self.host, hosts, promises, send or self.enqueue)
            if automatic and self.session.voter.promised is None:
                # Carry the previous ballot floor into the first successful vote.
                # A failed read must leave the hook disarmed across retries/restarts.
                self.session.voter.promised = legacy.load()
            if self.enrollment and self.enrollment.record:
                self.session.adopt(self.enrollment.record)
        except (OSError, TypeError, ValueError, RecursionError):
            self.session = None
            self.error = "Cannot read saved interlock membership or ballot; station locked"

    def enqueue(self, frame):
        try:
            self.queue.put_nowait(frame)
        except Full:
            pass  # Normal periodic protocol retries also cover a full outbox.

    def start(self, stop):
        def broadcast():
            while not stop.is_set():
                try:
                    frame = self.queue.get(timeout=.2)
                except Empty:
                    continue
                send_relay(self.app._share, frame.encode())
        threading.Thread(target=broadcast, name="interlock broadcast", daemon=True).start()

    @property
    def capability(self):
        if self.session and self.app.key_watcher is not None and self.app.key_watcher.healthy:
            return self.session.capability
        return ""

    def sync(self):
        if not self.session:
            return
        app = self.app
        peers = {self.host: (app.node_id, self.capability)}
        masters = {self.host} if app.n1mm_master is True else set()
        publications = {}
        seeds = set()
        reason = ""
        for peer in app._fresh_peers(time.time()):
            if not getattr(peer, "interlock_domain", True):
                continue
            host = peer.host.casefold()
            if host in peers:
                reason = "Duplicate interlock host; waiting for membership"
            peers[host] = peer.id, getattr(peer, "interlock", "")
            publications[host] = getattr(peer, "interlock_roster", "")
            if getattr(peer, "interlock_seed", "") and not publications[host]:
                seeds.update(peer.interlock_seed.split(","))
            if peer.n1mm_master is True:
                masters.add(host)
        leader = app.node_id if app._i_am_master else getattr(app._master_peer, "id", None)
        if self.enrollment and not reason:
            reason = self.sync_enrollment(peers, masters, publications, seeds)
        if not self.capability:
            reason = "Local Windows keyboard hook unavailable; retrying"
        if self.enrollment:
            peers[self.host] = app.node_id, self.capability
        if not reason:
            missing = self.session.roster - peers.keys()
            outdated = sorted(h for h, (_, cap) in peers.items() if not cap.startswith("2-"))
            if missing:
                reason = "Waiting for missing lamps: " + ", ".join(sorted(missing))
            elif outdated:
                reason = "Waiting for compatible lamps with a running keyboard hook: " + ", ".join(outdated)
        self.session.configure(peers, leader, reason, app.pp_enabled)

    def sync_enrollment(self, peers, masters, publications, seeds):
        enrollment = self.enrollment
        if not enrollment.record and time.monotonic() < self.discovery_after:
            return "Discovering interlock lamps"
        try:
            reason = enrollment.update(frozenset(peers), masters, publications, seeds)
            if not reason:
                previous = self.session.capability
                self.session.adopt(enrollment.record)
                if self.session.capability != previous:
                    self.app.hello_now.set()
            return reason
        except (OSError, ValueError, TypeError, RecursionError):
            return "Cannot read or save interlock membership; station locked"

    def published_roster(self):
        record = self.enrollment and self.enrollment.record
        return record.encode() if record else ""

    def published_seed(self):
        if self.enrollment and not self.enrollment.record:
            return ",".join(sorted(self.enrollment.seed))
        return ""

    def live_hosts(self):
        return {self.host} | {p.host.casefold() for p in self.app._fresh_peers(time.time())
                              if getattr(p, "interlock_domain", True)}

    @locked
    def missing_hosts(self):
        record = self.enrollment and self.enrollment.record
        if record and record.anchor == self.host:
            return record.hosts - self.live_hosts()
        return frozenset()

    @locked
    def retire(self, missing):
        if not self.session or not self.enrollment:
            raise ValueError("Retirement requires the enrollment master")
        self.enrollment.retire(missing, self.live_hosts())
        self.session.adopt(self.enrollment.record)
        self.app.hello_now.set()

    def local_context(self):
        direct = self.direct.get(self.selected)
        if direct and time.monotonic() - direct[1] <= self.app.stale:
            return direct[0]
        return None

    def invalidate_context(self):
        current = self.local_context()
        if self.context != current:
            self.cancel_keys()
            self.context = current
        return current

    def cancel_press(self):
        # Esc must reach N1MM immediately, including while the discovery or UI
        # thread holds the protocol lock. Its generation invalidates delayed grants.
        self.cancel_generation += 1

    def cancel_keys(self):
        self.priority_ticket = None
        if self.session:
            for ep in self.session.bands.values():
                ep.invalidate_key()
        self.focus = None

    @locked
    def local_radio(self, data):
        # Delivered directly over loopback by this PC's N1MM. Remote echoes
        # can update the display, but cannot select a keyboard band or release it.
        root = ElementTree.fromstring(data[data.index(b"<"):])
        nr = (root.findtext("RadioNr", "1") or "").strip()
        active = (root.findtext("ActiveRadioNr") or "").strip()
        focus = (root.findtext("FocusRadioNr") or "").strip()
        running = (root.findtext("IsRunning") or "").strip().lower()
        tx = (root.findtext("IsTransmitting") or "").strip().lower()
        freq = (root.findtext("TXFreq") or "").strip()
        if not freq or not freq.strip("0"):
            freq = (root.findtext("Freq") or "").strip()
        band = band_of(freq) if freq.isascii() and freq.isdecimal() else None
        now = time.monotonic()
        value = (nr, band, running == "true") if (
            nr in ("1", "2") and band and running in ("true", "false") and tx in ("true", "false")) else None
        previous = self.direct.get(nr)
        group = group_of(freq, root.findtext("Mode")) if value else None
        radio = ShortcutRadio(int(nr), group, tx == "true") if group else None
        self.direct[nr] = value, now, tx, radio
        # A split keyboard/active-radio selection is ambiguous until N1MM
        # confirms where a send key would transmit.
        selected = None if active and focus and active != focus else focus or active or (
            nr if len(self.direct) == 1 else None)
        # A focus announcement on the other radio cannot refresh an old
        # RUN/S&P value. Wait for the newly selected radio's own report.
        if selected != self.selected:
            self.selected = selected if selected == nr else None
        self.invalidate_context()
        if (not value or not self.session or not previous or now - previous[1] > self.app.stale
                or previous[0] != value or previous[2] == tx):
            return
        ep = self.session.endpoint(band)
        if ep:
            # Shared CAT can report TX at idle PCs without a local message
            # caption. Only a newly captioned local RUN start can transfer a slot.
            role = "RUN" if value[2] else "INB"
            captioned = bool((root.findtext("FunctionKeyCaption") or "").strip())
            ep.local_edge(role, tx == "true", radio_nr=nr, captioned=captioned)

    @locked
    def waiting(self):
        if self.session and self.session.off or self.context and self.context[2]:
            return False
        if not self.context or not self.session or not self.session.ready:
            return True
        ep = self.session.endpoint(self.context[1])
        return ep.client.owner is None and ep.status != "Slot open"

    def intercept(self, vk):
        # Never stall the Windows low-level hook behind DB, UI or network work.
        if not self.lock.acquire(blocking=False):
            self.busy_until = time.monotonic() + 1
            return True
        try:
            if self.session and self.session.off:
                return False
            context = self.invalidate_context()
            if context and context[2]:
                return False
            if not context or not self.session or not self.session.ready:
                return True
            ep = self.session.endpoint(context[1])
            if not ep.client.owner and (keys.ctrl_down() or keys.shift_down()):
                self.error = "First slot claim requires an unmodified send key"
                return True
            self.error = ""
            now = time.monotonic()
            if ep.client.pending and (self.cancel_generation != self.press_generation or now >= ep.client.pending[2]):
                ep.invalidate_key()
            if not ep.client.owner and ep.client.pending is None:
                self.press_generation = self.cancel_generation
                self.focus = keys.foreground_window()
            return ep.press(vk, now)
        finally:
            self.lock.release()

    @locked
    def hook_lost(self):
        self.cancel_keys()
        if self.session:
            self.session.configure({}, None, "Waiting for Windows keyboard hook")
        self.app.hello_now.set()

    def shortcut_radio(self, nr=None):
        # Each tuple is replaced atomically when a direct RadioInfo arrives.
        direct = self.direct.get(self.selected if nr is None else str(nr))
        if direct and time.monotonic() - direct[1] <= self.app.stale:
            return direct[3]
        return None

    def intercept_urgent(self, vk, announce):
        if not self.lock.acquire(blocking=False):
            self.busy_until = time.monotonic() + 1
            return True
        try:
            if self.intercept(vk):
                return True
            radio = self.shortcut_radio()
            if radio:
                announce(keys.URGENT_KEYS[vk], radio)
            return False
        finally:
            self.lock.release()

    def priority_state(self):
        """State that must still agree when the delayed priority key is sent."""
        context = self.invalidate_context()
        radio = self.shortcut_radio()
        if not context or not radio:
            return None
        if self.session and self.session.off:
            permission = ("off", self.session.ballot)
        elif context[2]:
            permission = ("run",)
        elif self.session and self.session.ready:
            owner = self.session.endpoint(context[1]).client.owner
            if not owner:
                return None
            permission = owner
        else:
            return None
        return PriorityTicket(context, permission, self.cancel_generation, keys.foreground_window(), radio.key)

    def begin_priority(self, vk):
        # A priority announcement can stop other stations. Require permission
        # before that side effect and reserve the holder's activity generation.
        if not self.lock.acquire(blocking=False):
            self.busy_until = time.monotonic() + 1
            return None
        try:
            state = self.priority_state()
            if not state or not state.window or self.app._priority_block or self.app._block_active:
                return None
            if self.intercept(vk):
                return None
            self.priority_ticket = state
            return state
        finally:
            self.lock.release()

    @locked
    def send_priority(self, vk, ticket):
        if ticket is not self.priority_ticket:
            return False
        self.priority_ticket = None
        if (self.priority_state() != ticket or self.app._priority_block or self.app._block_active
                or not keys.n1mm_active() or keys.shift_down() or keys.alt_down()):
            return False
        # Keep the state lock through SendInput so disarm cannot acknowledge
        # while the owner is still about to deliver the key.
        if self.intercept(vk):
            return False
        return keys.press_key(vk, release_ctrl=keys.ctrl_down())

    def acceptable_sender(self, ip, node):
        if node == self.app.node_id:
            return ip in self.app.local
        peer = self.app.peers.get(node)
        return peer is not None and getattr(peer, "interlock_domain", True) and ip in peer.ips

    @locked
    def receive(self, ip, msg):
        if (not self.session or msg.target not in ("*", self.app.node_id)
                or not self.acceptable_sender(ip, msg.sender)):
            return
        self.sync()
        if msg.band == "*":
            try:
                self.session.receive_control(msg)
                if self.error == "Cannot save interlock ballot; station locked" and self.session.voter.active:
                    self.error = ""
            except OSError:
                self.error = "Cannot save interlock ballot; station locked"
        elif msg.band in self.bands:
            ep = self.session.endpoint(msg.band)
            if ep:
                context = self.invalidate_context()
                eligible = (msg.kind == "grant" and context is not None and context[1:] == (msg.band, False)
                            and ep.client.pending and not self.app._priority_block
                            and not (self.app._block_active and ep.client.pending[1] in keys.F_KEYS)
                            and self.press_generation == self.cancel_generation
                            and self.focus and self.focus == keys.foreground_window() and keys.n1mm_active()
                            and not keys.ctrl_down() and not keys.shift_down() and not keys.alt_down())
                ep.receive(msg, time.monotonic(), eligible, self.replay)

    def replay(self, vk):
        if not keys.press_key(vk):
            self.error = "Windows did not confirm the key send; retry on the holder"
        self.focus = None

    @locked
    def tick(self):
        if self.session:
            self.sync()
            self.invalidate_context()
            if self.focus and (self.press_generation != self.cancel_generation or self.focus != keys.foreground_window()):
                self.cancel_keys()
            if self.priority_ticket and self.priority_ticket != self.priority_state():
                self.priority_ticket = None
            self.session.tick(time.monotonic())

    @locked
    def notice(self):
        if self.session and self.session.off:
            return ""
        if self.error:
            return self.error
        if time.monotonic() < self.busy_until:
            return "Station state changing; press again"
        if self.context and self.context[2]:
            return ""
        if not self.session or not self.session.ready:
            return self.session.reason if self.session else "Interlock unavailable"
        if not self.context:
            return "Waiting for local N1MM RadioInfo"
        status = self.session.endpoint(self.context[1]).status
        if status.startswith("Slot held by "):
            peer = self.app.peers.get(status.removeprefix("Slot held by "))
            if peer:
                return "Slot held by " + (peer.alias or peer.host)
        return status
