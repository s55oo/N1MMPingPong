"""Durable membership for keyboard interlock stations discovered on the LAN."""
from dataclasses import dataclass
from functools import lru_cache
import json
import os
from pathlib import Path
import tempfile


def save_json(path, value):
    """Publish a complete record before acknowledging it to other stations."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=path.name + ".", delete=False) as stream:
            tmp = Path(stream.name)
            json.dump(value, stream, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        if os.name == "posix":
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def valid_host(host):
    return (isinstance(host, str) and 0 < len(host) <= 255 and host == host.casefold()
            and host == host.strip() and host.isprintable() and "," not in host)


@dataclass(frozen=True)
class Membership:
    anchor: str
    number: int
    hosts: frozenset

    def encode(self):
        return json.dumps([self.anchor, self.number, sorted(self.hosts)], separators=(",", ":"))

    @classmethod
    @lru_cache(maxsize=64)
    def decode(cls, data):
        if not isinstance(data, str) or len(data) > 32000:
            raise ValueError("invalid interlock membership")
        record = json.loads(data)
        if not isinstance(record, list) or len(record) != 3:
            raise ValueError("invalid interlock membership")
        anchor, number, hosts = record
        if (not valid_host(anchor) or type(number) is not int or not 0 < number < 2**53
                or not isinstance(hosts, list) or not 0 < len(hosts) <= 128
                or not all(valid_host(h) for h in hosts) or anchor not in hosts
                or len(set(hosts)) != len(hosts)):
            raise ValueError("invalid interlock membership")
        return cls(anchor, number, frozenset(hosts))


class Enrollment:
    """Only the original N1MM master publishes roster revisions.

    Other PCs persist and acknowledge that master's record. A fresh PC cannot
    start its own group using the oldest-visible-lamp election after a split.
    """
    def __init__(self, path, host, seed):
        self.path = path
        self.host = host
        self.seed = frozenset(seed)
        self.record = None
        try:
            self.record = Membership.decode(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass

    def accept(self, record):
        if self.record == record:
            return
        save_json(self.path, json.loads(record.encode()))
        self.record = record

    def update(self, live, masters, publications, seeds=frozenset()):
        """Return a blocking reason, or empty once the anchor's view is current."""
        old = self.record
        if len(masters) > 1:
            return "Multiple N1MM network masters: " + ", ".join(sorted(masters))
        if not old and len(masters) != 1:
            return "Waiting for the N1MM network master"
        anchor = old.anchor if old else next(iter(masters))
        if not old and publications.get(anchor):
            # After a normal master handoff, the N1MM master's saved record
            # points newcomers back to the original membership publisher.
            anchor = Membership.decode(publications[anchor]).anchor
        if anchor not in live:
            return "Waiting for enrollment master: " + anchor
        if anchor == self.host:
            hosts = (old.hosts if old else self.seed) | live | seeds
            number = old.number if old else 0
            reconcile = False
            # A surviving member can have a later revision than a restored
            # publisher. Reconcile by expanding the roster and fencing it all.
            for publication in publications.values():
                if not publication:
                    continue
                seen = Membership.decode(publication)
                if seen.anchor == anchor and (not old or seen.number > old.number
                                              or seen.number == old.number and seen != old):
                    hosts |= seen.hosts
                    number = max(number, seen.number)
                    reconcile = True
            if len(hosts) > 128 or not all(valid_host(h) for h in hosts):
                return "Invalid station names in interlock discovery"
            if not old or hosts != old.hosts or reconcile:
                self.accept(Membership(anchor, number + 1, hosts))
        else:
            published = publications.get(anchor, "")
            if not published:
                return "Waiting for interlock roster from " + anchor
            record = Membership.decode(published)
            if record.anchor != anchor or self.host not in record.hosts:
                return "Waiting for enrollment by " + anchor
            if not old and self.seed - record.hosts:
                return "Waiting for enrollment of configured stations: " + ", ".join(sorted(self.seed - record.hosts))
            if old and (record.number < old.number or record.number == old.number and record != old):
                return "Waiting for the current interlock roster from " + anchor
            self.accept(record)
        return ""

    def retire(self, missing, live):
        old = self.record
        if not old or self.host != old.anchor:
            raise ValueError("Retirement requires the original enrollment PC")
        if not missing or set(missing) != old.hosts - live:
            raise ValueError("Station membership changed; review the missing stations again")
        self.accept(Membership(old.anchor, old.number + 1, old.hosts - missing))
