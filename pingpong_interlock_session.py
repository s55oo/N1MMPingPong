"""Station-wide membership fence for independently operated band endpoints."""
import hashlib
import json
import os

from pingpong_common import BANDS
from pingpong_interlock import Ballot, Fence, Turn, Voter
from pingpong_interlock_net import Frame
from pingpong_interlock_station import StationBand


class PromiseFile:
    def __init__(self, path):
        self.path = path

    def load(self):
        try:
            term, leader = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        if type(term) is not int or term < 1 or not isinstance(leader, str) or not leader:
            raise ValueError("invalid interlock promise file")
        return Ballot(term, leader)

    def save(self, ballot):
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as stream:
            json.dump([ballot.term, ballot.leader], stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, self.path)


class StationSession:
    """Each peer independently checks the master and the complete host roster.

    A unique roster binding includes the boot ID of every participant. Old
    membership acknowledgements cannot fence a replacement process.
    """

    def __init__(self, node, host, roster, promises, send):
        self.node, self.host = node, host
        self.roster = frozenset(roster)
        self.capability = "1-" + self.digest(sorted(self.roster))
        self.send = send
        self.bands = {}
        self.binding = self.leader = self.ballot = self.fence = None
        self.members = frozenset()
        self.ready = False
        self.off = False
        self.enabled = True
        self.reason = "Waiting for all interlock participants"
        self.next_tick = 0
        self.voter = Voter(promises.load(), promises.save, self.disarm)

    @staticmethod
    def digest(value):
        return hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()[:24]

    def disarm(self):
        self.bands.clear()
        self.ready = self.off = False

    def configure(self, peers, leader, reason="", enabled=True):
        """peers: configured host -> (boot ID, advertised roster capability)."""
        nodes = frozenset(node for node, _ in peers.values())
        if not reason and (set(peers) != self.roster or len(nodes) != len(self.roster)
                           or peers.get(self.host) != (self.node, self.capability)
                           or leader not in nodes or any(cap != self.capability for _, cap in peers.values())):
            reason = "Waiting for compatible lamps on the full station roster"
        binding = None if reason else self.digest(sorted((k, v[0]) for k, v in peers.items()))
        if reason:
            self.reason = reason
        enabled = enabled if leader == self.node else True
        if (binding, leader, enabled) == (self.binding, self.leader, self.enabled):
            return
        self.disarm()
        self.binding, self.leader, self.enabled = binding, leader, enabled
        self.members = nodes
        self.ballot = self.fence = None
        self.voter.active = None
        if binding and self.node == leader:
            self.propose(0)
        elif binding:
            self.reason = "Waiting for the master to fence the station"

    def propose(self, floor):
        term = max(floor, self.voter.promised.term if self.voter.promised else 0) + 1
        self.ballot = Ballot(term, self.node)
        self.fence = Fence(self.ballot, self.members)
        self.disarm()
        self.next_tick = 0
        self.reason = "Waiting for station disarm acknowledgements"

    def context(self, ballot):
        return f"{ballot.term}:{ballot.leader}:{self.binding}"

    def control(self, kind, target, ballot, number=0):
        self.send(Frame(kind, self.node, target, "*", Turn(self.context(ballot), number)))

    def tick(self, now):
        if self.binding and self.fence and now >= self.next_tick:
            self.control("fence", "*", self.ballot)
            if self.fence.complete:
                self.control("open" if self.enabled else "off", "*", self.ballot)
            self.next_tick = now + .35
        if self.ready:
            for endpoint in list(self.bands.values()):
                endpoint.tick(now)

    def receive_control(self, msg):
        if (not self.binding or msg.band != "*" or msg.sender not in self.members
                or msg.target not in (self.node, "*")):
            return
        parts = msg.turn.session.split(":")
        if (len(parts) != 3 or parts[1:] != [self.leader, self.binding]
                or not parts[0].isascii() or not parts[0].isdecimal() or len(parts[0]) > 15):
            return
        ballot = Ballot(int(parts[0]), self.leader)
        if self.fence and ballot != self.fence.ballot:
            return
        if msg.kind == "fence" and msg.sender == self.leader:
            if self.voter.promise(ballot):
                self.ballot = ballot
                self.control("promise", self.leader, ballot)
            else:
                self.control("higher", self.leader, ballot, self.voter.promised.term)
        elif self.fence and ballot == self.fence.ballot and msg.target == self.node:
            if msg.kind == "promise":
                self.fence.acknowledge(msg.sender, ballot)
                if self.fence.complete and not self.ready:
                    self.control("open" if self.enabled else "off", "*", ballot)
            elif msg.kind == "higher" and msg.turn.number >= ballot.term:
                self.propose(msg.turn.number)
        elif msg.kind in ("open", "off") and msg.sender == self.leader and self.voter.active == ballot:
            self.ready = msg.kind == "open"
            self.off = not self.ready
            self.reason = ""
            if self.ready and self.node == self.leader and not self.bands:
                for _, _, band in BANDS:
                    self.endpoint(band).broadcast_state()

    def endpoint(self, band):
        if not self.ready or not band:
            return None
        if band not in self.bands:
            self.bands[band] = StationBand(self.node, self.leader, self.members,
                                           self.context(self.ballot), band, self.send)
        return self.bands[band]
