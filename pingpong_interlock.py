"""First-claim keyboard interlock. One serialized state machine per band.

The transport must bind each message to its sender, band and authority session.
A session starts fenced; activation requires all participants to discard old
permissions. A RUN witness must come from a RUN station that observed the
current marker *before* a new local RUN TX. Timers never transfer ownership.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Turn:
    session: str
    number: int


@dataclass(frozen=True)
class Claim:
    turn: Turn
    node: str
    request: int


@dataclass(frozen=True)
class Marker:
    """A holder's last completed transmission (or the initial fenced band)."""
    turn: Turn
    owner: Claim | None
    activity: int


class BandAuthority:
    def __init__(self, session):
        self.turn = Turn(session, 0)
        self.open = False
        self.owner = None
        self.fenced = False
        self.revocation = None

    def fence_complete(self):
        """Called only after the full participating roster confirms disarm."""
        self.fenced = True

    def claim(self, claim):
        if not self.fenced or claim.turn != self.turn:
            return False
        if self.open:
            self.open = False
            self.owner = claim
        return self.owner == claim

    def witnessed_run(self, marker):
        if not self.fenced or marker.turn != self.turn or marker.owner != self.owner:
            return
        if self.owner is None:
            self.open = True
        elif self.revocation is None or marker.activity >= self.revocation.activity:
            self.revocation = marker

    def disarmed(self, sender, marker):
        if self.revocation is None or marker != self.revocation or self.owner is None or sender != self.owner.node:
            return False
        self._advance()
        return True

    def unused(self, sender, claim):
        """A grant the recipient irrevocably declined cannot have keyed N1MM."""
        if self.owner != claim or claim.node != sender:
            return False
        self._advance()
        return True

    def _advance(self):
        self.turn = Turn(self.turn.session, self.turn.number + 1)
        self.owner = self.revocation = None
        self.open = True


class BandClient:
    def __init__(self, node, session):
        self.node = node
        self.turn = Turn(session, 0)
        self.request = 0
        self.pending = self.owner = self.last_ack = None
        self.activity = 0
        self.tx_radio = None
        self.idle = False

    def advance(self, turn):
        if turn.session != self.turn.session or turn.number <= self.turn.number:
            return
        self.turn = turn
        self.pending = self.owner = self.last_ack = None
        self.tx_radio = None
        self.idle = False

    def press(self, key, deadline):
        """Return ('pass', None), ('claim', Claim), or ('block', None)."""
        if self.owner:
            self._new_activity()
            return "pass", None
        if self.pending:
            return "block", None
        self.request += 1
        claim = Claim(self.turn, self.node, self.request)
        self.pending = (claim, key, deadline)
        return "claim", claim

    def cancel_pending(self):
        self.pending = None

    def deny(self, claim):
        if self.pending and self.pending[0] == claim:
            self.cancel_pending()

    def grant(self, claim, now, eligible):
        """Return ('send', key) once, 'duplicate', or a terminal 'unused'."""
        if self.owner == claim or self.last_ack and self.last_ack.owner == claim:
            return "duplicate", None
        if claim.turn != self.turn or claim.node != self.node:
            return "obsolete", None
        if not self.pending or claim != self.pending[0]:
            return "unused", None
        _, key, deadline = self.pending
        self.pending = None
        if not eligible or now >= deadline:
            return "unused", None
        self.owner = claim
        self._new_activity()
        return "send", key

    def _new_activity(self):
        self.activity += 1
        self.tx_radio = None
        self.idle = False

    def radio_edge(self, tx, radio_nr="1", captioned=True):
        if self.owner:
            if tx:
                self.activity += 1
                # Uncaptioned TX from a shared radio may be a CAT echo.
                self.tx_radio = radio_nr if captioned else None
                self.idle = False
            elif radio_nr == self.tx_radio:
                self.tx_radio = None
                self.idle = True

    def marker(self):
        if self.owner and self.idle:
            return Marker(self.turn, self.owner, self.activity)
        return None

    def revoke(self, marker):
        if self.last_ack == marker:
            return True
        if self.marker() != marker or self.owner is None:
            return False
        self.owner = None
        self.last_ack = marker
        self.pending = None
        self.idle = False
        return True


@dataclass(frozen=True, order=True)
class Ballot:
    """Total order even when two new master processes choose the same term."""
    term: int
    leader: str


class Voter:
    """A persistent promise shared by all bands of this station.

    store must durably save the ballot or raise. The caller serializes this
    with key admission. A restarted voter requires a strictly newer ballot.
    A failed store must leave keyboard admission disabled.
    """

    def __init__(self, promised, store, disarm):
        self.promised = promised
        self.store = store
        self.disarm = disarm
        self.active = None

    def promise(self, ballot):
        if ballot == self.active:
            return True
        if self.promised is not None and ballot <= self.promised:
            return False
        self.active = None
        self.disarm()
        self.store(ballot)
        self.promised = ballot
        self.active = ballot
        return True


class Fence:
    """Require explicit promises from all configured keyboard participants."""

    def __init__(self, ballot, members):
        self.ballot = ballot
        self.members = frozenset(members)
        if not self.members:
            raise ValueError("an interlock requires a non-empty station roster")
        self.promises = set()

    def acknowledge(self, member, ballot):
        if member in self.members and ballot == self.ballot:
            self.promises.add(member)

    @property
    def complete(self):
        return self.promises == self.members
