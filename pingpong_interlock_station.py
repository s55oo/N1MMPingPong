"""Band-scoped endpoint shared by the lamp and the offline transport tester.

Callers hold the station lock while dispatching events. Construct an endpoint
only for a fully fenced session, using boot-specific node IDs for its roster.
The send callback queues messages (including messages addressed to this PC).
"""
from dataclasses import replace

from pingpong_interlock import BandAuthority, BandClient, Marker
from pingpong_interlock_net import Frame, authority_reply


class StationBand:
    def __init__(self, node, master, members, session, band, send):
        self.node = node
        self.master = master
        self.members = frozenset(members)
        if node not in self.members or master not in self.members:
            raise ValueError("station and master must belong to the fenced roster")
        self.band = band
        self.send = send
        self.client = BandClient(node, session)
        self.authority = BandAuthority(session) if node == master else None
        if self.authority:
            self.authority.fence_complete()
        self.armed = self.witness = None
        self.status = "Waiting for a RUN transmission"
        self.last_retry = self.last_state = float("-inf")
        self.seen_open = self.seen_holder = False

    def emit(self, kind, target, marker):
        self.send(Frame.for_marker(kind, self.node, target, self.band, marker))

    def pending_marker(self):
        return Marker(self.client.turn, self.client.pending[0], 0)

    def press(self, key, now):
        if self.client.pending and now >= self.client.pending[2]:
            self.client.cancel_pending()
        action, _ = self.client.press(key, now + .25)
        if action == "claim":
            self.status = "Waiting for master grant"
            self.emit("claim", self.master, self.pending_marker())
        return action != "pass"

    def invalidate_key(self):
        self.client.cancel_pending()

    def local_edge(self, role, transmitting, *, captioned=True):
        """Only fresh locally verified radio transitions may enter here."""
        if role == "INB":
            self.client.radio_edge(transmitting)
            if transmitting and not captioned:
                # An echo from a shared radio cannot prove this holder keyed.
                self.client.tx_seen = False
        idle = self.client.marker()
        if idle:
            self.emit("idle", "*", idle)
        if role == "RUN" and transmitting and captioned and self.armed is not None:
            self.witness = self.armed
            self.emit("run", self.master, self.witness)

    def receive(self, frame, now, eligible, replay):
        if (frame.band != self.band or frame.target not in ("*", self.node)
                or frame.sender not in self.members or frame.turn.session != self.client.turn.session):
            return
        marker = frame.marker()
        if self.authority and frame.target == self.node and frame.kind in ("claim", "unused", "run", "ack"):
            old_turn, old_owner = self.authority.turn, self.authority.owner
            response = authority_reply(self.authority, frame)
            if response:
                self.send(replace(frame, kind=response, sender=self.node, target=frame.sender))
                if old_owner != self.authority.owner:
                    self.broadcast_state()
            elif frame.kind == "run" and self.authority.revocation == marker:
                self.emit("revoke", marker.owner.node, marker)
            elif self.authority.turn != old_turn or frame.kind == "run" and self.authority.open:
                self.broadcast_state()
            return
        if frame.sender == self.master and frame.kind in ("wait", "open"):
            if frame.target != "*" or frame.turn.number < self.client.turn.number:
                return
            if frame.turn != self.client.turn:
                self.client.advance(frame.turn)
                self.armed = self.witness = None
                self.seen_open = self.seen_holder = False
            if marker.owner:
                self.seen_holder = True
            elif self.seen_holder or self.seen_open and frame.kind == "wait":
                return  # Delayed state from an earlier phase of this turn.
            elif frame.kind == "open":
                self.seen_open = True
            if self.seen_open or self.seen_holder:
                if self.armed and self.armed.owner is None:
                    self.armed = None
                if self.witness and self.witness.owner is None:
                    self.witness = None
            if frame.kind == "wait" and marker.owner is None and self.armed is None:
                self.armed = marker
            if self.client.owner:
                self.status = "Your inband slot"
            elif self.client.pending is None:
                self.status = ("Slot open" if frame.kind == "open" else
                               f"Slot held by {frame.owner}" if frame.owner else "Waiting for RUN")
            return
        if frame.turn != self.client.turn:
            return
        if frame.kind == "idle" and frame.owner == frame.sender:
            if self.armed is None or self.armed.owner is None or (
                    self.armed.owner == marker.owner and marker.activity > self.armed.activity):
                self.armed = marker
                self.witness = None
            return
        if frame.sender != self.master or frame.target != self.node:
            return
        if frame.kind == "grant" and frame.owner == self.node:
            action, key = self.client.grant(frame.claim(), now, eligible)
            if action == "send":
                self.status = "Your inband slot"
                replay(key)
            elif action == "unused":
                self.emit("unused", self.master, marker)
        elif frame.kind == "deny":
            self.client.deny(frame.claim())
            self.status = "Waiting for RUN or another inband holder"
        elif frame.kind == "revoke" and self.client.revoke(marker):
            self.status = "Ownership released after RUN"
            self.emit("ack", self.master, marker)

    def broadcast_state(self):
        a = self.authority
        self.emit("open" if a.open else "wait", "*", Marker(a.turn, a.owner, 0))

    def tick(self, now):
        if self.client.pending and now >= self.client.pending[2]:
            self.client.cancel_pending()
            self.status = "Grant timed out; press again"
        if now - self.last_retry < .1:
            return
        self.last_retry = now
        if self.client.pending:
            self.emit("claim", self.master, self.pending_marker())
        if self.client.marker():
            self.emit("idle", "*", self.client.marker())
        if self.witness:
            self.emit("run", self.master, self.witness)
        if self.authority:
            if now - self.last_state >= .5:
                self.broadcast_state()
                self.last_state = now
            owner = self.authority.owner
            if owner:
                if self.authority.revocation:
                    self.emit("revoke", owner.node, self.authority.revocation)
                self.emit("grant", owner.node, Marker(owner.turn, owner, 0))
