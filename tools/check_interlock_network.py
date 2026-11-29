"""Offline first-claim contention checks. Times are integer microseconds."""
import argparse
from dataclasses import replace
from functools import lru_cache
from itertools import product, permutations
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pingpong_keys as keys
from pingpong_interlock import BandAuthority, BandClient, Marker
from pingpong_interlock_net import Frame, authority_reply

TTL = 250_000  # test pending-key lifetime in microseconds, not a network lease


@lru_cache(maxsize=64)
def wire(frame):
    # Cache only the stateless serialization round trip; each delivery still
    # goes through the stateful authority/client handlers, duplicates included.
    parsed = Frame.decode(frame.encode())
    if parsed != frame:
        raise AssertionError(frame)
    return parsed


class Press:
    def __init__(self, node, when, turn):
        self.client = BandClient(node, turn.session)
        self.sent = []
        self.frame = None

        def intercept(vk):
            action, claim = self.client.press(vk, when + TTL)
            if action != "claim":
                raise AssertionError(action)
            self.frame = wire(Frame("claim", node, "M", "21", turn, node, claim.request))
            return True

        self.hook = keys.KeyWatcher(lambda: None, intercept_send=intercept)
        if self.key(0) != "block":
            raise AssertionError("original F1 escaped")

    def key(self, flags):
        return self.hook.decide(0x70, flags, keys.WM_KEYDOWN, foreground=lambda: keys.N1MM_EXE)

    def reply(self, frame, when, eligible=True):
        if frame.kind == "deny":
            self.client.deny(frame.claim())
        elif frame.kind == "grant":
            action, vk = self.client.grant(frame.claim(), when, eligible)
            if action == "send":
                if vk != 0x70 or self.key(keys.LLKHF_INJECTED) is not None:
                    raise AssertionError("wrong key replay")
                self.sent.append(when)


def open_band():
    master = BandAuthority("network-check")
    master.fence_complete()
    master.witnessed_run(Marker(master.turn, None, 0))
    return master


def collision(rtts, outbound, b_start, tie):
    master = open_band()
    starts = (0, b_start)
    presses = [Press(node, start, master.turn) for node, start in zip("AB", starts)]
    arrivals = [start + leg for start, leg in zip(starts, outbound)]
    order = sorted(tie, key=arrivals.__getitem__)
    responses = []
    for n in order:
        msg = presses[n].frame
        result = authority_reply(master, msg)
        reply = wire(replace(msg, kind=result, sender="M", target=msg.sender))
        responses.append((starts[n] + rtts[n], n, reply))
    for when, n, reply in sorted(responses):
        presses[n].reply(reply, when)
    winner, loser = order
    expected = starts[winner] + rtts[winner]
    if presses[winner].sent != [expected] or presses[loser].sent:
        raise AssertionError((rtts, outbound, starts, tie, [p.sent for p in presses]))
    return expected - starts[winner]


def grid(max_ping, asymmetric):
    scenarios = collisions = 0
    low = high = None
    for a, b in product(range(1, max_ping + 1), repeat=2):
        rtts = (a * 1000, b * 1000)
        splits = product((1, 5, 9), repeat=2) if asymmetric else [(5, 5)]
        for a_split, b_split in splits:
            legs = (a * 100 * a_split, b * 100 * b_split)
            simultaneous = legs[0] - legs[1]
            # Independent presses; signed offset means B can press first.
            for offset in {0, simultaneous - 1, simultaneous, simultaneous + 1}:
                tied = offset == simultaneous
                orders = ((0, 1), (1, 0)) if tied else ((0, 1),)
                for order in orders:
                    latency = collision(rtts, legs, offset, order)
                    scenarios += 1
                    collisions += tied
                    low = latency if low is None else min(low, latency)
                    high = latency if high is None else max(high, latency)
    return scenarios, collisions, low, high


def faults():
    count = 0
    # 0 copies = lost, 1 = normal, 2 = duplicate. Both requests collide at
    # the master. Return-path collisions can independently lose either reply.
    for copies in product(range(3), repeat=4):
        for order in permutations((0, 1)):
            for delay in (1_000, 100_000, TTL - 1, TTL, TTL + 1):
                master = open_band()
                presses = [Press(node, 0, master.turn) for node in "AB"]
                replies = []
                winner = None
                for n in order:
                    for _ in range(copies[n]):
                        msg = presses[n].frame
                        kind = authority_reply(master, msg)
                        if winner is None:
                            winner = n
                        reply = wire(replace(msg, kind=kind, sender="M", target=msg.sender))
                        replies.extend([(n, reply)] * copies[2 + n])
                for n, reply in reversed(replies):
                    presses[n].reply(reply, delay)
                sends = [len(p.sent) for p in presses]
                expected = [0, 0]
                if winner is not None and copies[2 + winner] and delay < TTL:
                    expected[winner] = 1
                if sends != expected:
                    raise AssertionError((copies, order, delay, sends, expected))
                count += 1
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-ping", type=int, choices=range(1, 101), metavar="1..100", default=100)
    parser.add_argument("--asymmetric", action="store_true", help="independently split each RTT 10/90, 50/50 or 90/10")
    args = parser.parse_args()
    n, ties, low, high = grid(args.max_ping, args.asymmetric)
    print(f"{n:,} schedules ({ties:,} tied-arrival schedules); modelled first-key latency {low/1000:g}–{high/1000:g} ms.")
    print(f"{faults():,} loss/duplicate/expiry schedules; zero double or obsolete key sends.")
