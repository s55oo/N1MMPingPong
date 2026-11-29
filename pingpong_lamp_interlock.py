"""Desktop integration for the opt-in first-claim interlock review build."""
from queue import Empty, Full, Queue
from pathlib import Path
import socket
import threading
import time
from xml.etree import ElementTree

import pingpong_keys as keys
from pingpong_common import BANDS, band_of, locked
from pingpong_interlock_session import PromiseFile, StationSession
from pingpong_net import send_relay


class LampInterlock:
    def __init__(self, app, hosts, *, host=None, send=None):
        self.app = app
        self.host = (host or socket.gethostname()).casefold()
        self.lock = threading.RLock()
        self.queue = Queue(maxsize=256)
        self.selected = None
        self.run_until = 0
        self.session = None
        self.error = ""
        self.context = None
        self.direct = {}
        self.bands = frozenset(band for _, _, band in BANDS)
        self.focus = None
        self.cancel_generation = 0
        self.press_generation = 0
        self.busy_until = 0
        try:
            self.session = StationSession(app.node_id, self.host, hosts,
                                         PromiseFile(Path(app.settings.path).with_name("interlock-ballot.json")),
                                         send or self.enqueue)
        except (OSError, TypeError, ValueError, RecursionError):
            self.error = "Unreadable interlock ballot; station locked"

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
        if self.session and self.app.key_watcher is not None:
            return self.session.capability
        return ""

    def sync(self):
        if not self.session:
            return
        app = self.app
        peers = {self.host: (app.node_id, self.capability)}
        reason = ""
        for peer in app._fresh_peers(time.time()):
            host = peer.host.casefold()
            if host in peers:
                reason = "Duplicate interlock host; waiting for membership"
            peers[host] = peer.id, getattr(peer, "interlock", "")
        leader = app.node_id if app._i_am_master else getattr(app._master_peer, "id", None)
        self.session.configure(peers, leader, reason, app.pp_enabled)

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
        self.direct[nr] = value, now, tx
        # A split keyboard/active-radio selection is ambiguous until N1MM
        # confirms where a send key would transmit.
        self.selected = None if active and focus and active != focus else focus or active or (
            nr if len(self.direct) == 1 else None)
        self.invalidate_context()
        selected = self.direct.get(self.selected)
        self.run_until = selected[1] + self.app.stale if self.context and self.context[2] else 0
        if (not value or not self.session or not previous or now - previous[1] > self.app.stale
                or previous[0] != value or previous[2] == tx):
            return
        ep = self.session.endpoint(band)
        if ep:
            # Shared CAT can report TX at idle PCs without a local message
            # caption. Only a newly captioned local RUN start can transfer a slot.
            role = "RUN" if value[2] else "INB"
            captioned = bool((root.findtext("FunctionKeyCaption") or "").strip())
            ep.local_edge(role, tx == "true", captioned=captioned)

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
            now = time.monotonic()
            if self.session and self.session.off or now < self.run_until:
                return False
            self.busy_until = now + 1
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

    def acceptable_sender(self, ip, node):
        if node == self.app.node_id:
            return ip in self.app.local
        peer = self.app.peers.get(node)
        return peer is not None and ip in peer.ips

    @locked
    def receive(self, ip, msg):
        if (not self.session or msg.target not in ("*", self.app.node_id)
                or not self.acceptable_sender(ip, msg.sender)):
            return
        self.sync()
        if msg.band == "*":
            try:
                self.session.receive_control(msg)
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
            self.error = "Windows did not confirm the key send; waiting for RUN"
        self.focus = None

    @locked
    def tick(self):
        if self.session:
            self.sync()
            self.invalidate_context()
            if self.focus and (self.press_generation != self.cancel_generation or self.focus != keys.foreground_window()):
                self.cancel_keys()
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
