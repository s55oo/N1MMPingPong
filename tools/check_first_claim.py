"""Explore causal delivery orders for the proposed per-band interlock core."""
from itertools import permutations
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pingpong_interlock import BandAuthority, BandClient, Marker


def explore():
    checked = 0
    # A completed its exchange; RUN observed that exact idle generation and
    # transmitted. Delay/duplicate its witness and ACK, or let A repeat before
    # it receives the revocation. B tries throughout. Every prefix is also
    # checked, including prefixes where all remaining messages are lost.
    for events in permutations(("run", "repeat", "revoke", "ack", "revoke2", "ack2", "run2")):
        master = BandAuthority("test")
        master.fence_complete()
        master.witnessed_run(Marker(master.turn, None, 0))
        a, b = (BandClient(name, "test") for name in ("A", "B"))
        _, first = a.press("F4", 1)
        assert master.claim(first)
        assert a.grant(first, 0, True) == ("send", "F4")
        a.radio_edge(True)
        a.radio_edge(False)
        witness = a.marker()
        repeated_after_run = acknowledged = b_sent = False
        for i, event in enumerate(events, 1):
            if event.startswith("run"):
                master.witnessed_run(witness)
            elif event == "repeat":
                disposition, _ = a.press("F1", 5)
                if disposition == "pass":
                    assert not b_sent, events
                    repeated_after_run = True
                    a.radio_edge(True)
                    a.radio_edge(False)
            elif event.startswith("revoke"):
                if master.revocation is not None:
                    acknowledged |= a.revoke(master.revocation)
            elif acknowledged:
                master.disarmed(a.node, witness)
            b.advance(master.turn)
            if not b_sent:
                b.cancel_pending()
                _, claim = b.press("F1", i + 1)
                if master.claim(claim):
                    b_sent = b.grant(claim, i, True) == ("send", "F1")
                    assert b_sent and acknowledged and not repeated_after_run, events
            assert not (a.owner and b.owner), events
            checked += 1
    return checked


if __name__ == "__main__":
    print(f"{explore():,} handoff schedule prefixes checked; zero dual owners or invalid switches.")
