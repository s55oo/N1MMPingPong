"""Versioned first-claim messages inside the lamp discovery transport."""
from dataclasses import dataclass
import json

from pingpong_interlock import Claim, Marker, Turn

MAGIC = b"PPI1"
KINDS = frozenset(("claim", "grant", "deny", "unused", "idle", "run", "revoke",
                   "ack", "open", "off", "wait", "fence", "promise", "higher"))


@dataclass(frozen=True)
class Frame:
    kind: str
    sender: str
    target: str
    band: str
    turn: Turn
    owner: str = ""
    request: int = 0
    activity: int = 0

    def encode(self):
        return MAGIC + json.dumps([self.kind, self.sender, self.target, self.band,
                                   self.turn.session, self.turn.number, self.owner,
                                   self.request, self.activity], separators=(",", ":")).encode()

    @classmethod
    def decode(cls, data):
        if not data.startswith(MAGIC) or len(data) > 1024:
            return None
        try:
            fields = json.loads(data[len(MAGIC):])
        except (ValueError, UnicodeError, RecursionError):
            return None
        if not isinstance(fields, list) or len(fields) != 9:
            return None
        kind, sender, target, band, session, turn, owner, request, activity = fields
        for item in (kind, sender, target, band, session, owner):
            if not isinstance(item, str) or len(item) > 128 or (item and not item.isprintable()):
                return None
        if kind not in KINDS or not sender or not target or not session or not band:
            return None
        if not all(type(n) is int and 0 <= n < 2**53 for n in (turn, request, activity)):
            return None
        if bool(request) != bool(owner):
            return None
        if kind in ("claim", "grant", "deny", "unused", "idle", "revoke", "ack") and not owner:
            return None
        return cls(kind, sender, target, band, Turn(session, turn), owner, request, activity)

    def claim(self):
        return Claim(self.turn, self.owner, self.request) if self.owner else None

    def marker(self):
        return Marker(self.turn, self.claim(), self.activity)

    @classmethod
    def for_marker(cls, kind, sender, target, band, marker):
        owner = marker.owner
        return cls(kind, sender, target, band, marker.turn, owner.node if owner else "",
                   owner.request if owner else 0, marker.activity)


def authority_reply(master, frame):
    """Dispatch after roster, source address, session and band are verified."""
    claim = frame.claim()
    if frame.turn != master.turn:
        return None
    if frame.kind == "claim" and frame.sender == frame.owner:
        return "grant" if master.claim(claim) else "deny"
    if frame.kind == "unused" and frame.sender == frame.owner:
        master.unused(frame.sender, claim)
    elif frame.kind == "run":
        master.witnessed_run(frame.marker())
    elif frame.kind == "ack":
        master.disarmed(frame.sender, frame.marker())
    return None
