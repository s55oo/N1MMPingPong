"""Offline bounded interlock protocol checker. Run: python tools/test_interlock.py"""
import argparse
from collections import Counter
from functools import lru_cache
from itertools import combinations, permutations, product
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from helpers import make_lamp, m  # noqa: E402

IP = {"R": "192.0.2.1", "A": "192.0.2.2", "B": "192.0.2.3"}
REPORTS = ("R+", "R-", "A+", "A-")


@lru_cache(maxsize=None)
def packet(sender, tx, band, run):
    freq = {"14": "1402500", "7": "702500"}[band]
    return (f"<RadioInfo><StationName>{sender}</StationName><RadioNr>1</RadioNr>"
            f"<IsTransmitting>{tx}</IsTransmitting><IsRunning>{run}</IsRunning>"
            f"<Freq>{freq}</Freq><Mode>CW</Mode><FunctionKeyCaption>"
            f"{'F1 TEST' if tx else ''}</FunctionKeyCaption></RadioInfo>").encode()


class Clock:
    ms = 0

    def __call__(self):
        return 1000 + self.ms / 1000


class Bench:
    """Two independent S&P clients, controlled time, no sockets or keyboard hook."""

    def __init__(self, clock, *, limit=0, enabled=True, bands=None, roles=None):
        self.clock = clock
        clock.ms = 0
        self.bands = dict.fromkeys(IP, "14")
        self.bands.update(bands or {})
        self.roles = {"R": True, "A": False, "B": False}
        self.roles.update(roles or {})
        self.apps = {}
        self.keys = {}
        for name in ("A", "B"):
            app = make_lamp(local={"127.0.0.1"}, local_nets=set(), relay_on=False, stale=m.DEFAULT_STALE,
                            pp_limit=limit, pp_enabled=enabled)
            self.apps[name] = app
            self.keys[name] = m.keys.KeyWatcher(lambda: None, should_block=app._keys_to_block)
            for sender in IP:
                self.receive(name, sender + "-")
            self.tick(name)

    def receive(self, at, event):
        sender, edge = event
        src = "127.0.0.1" if at == sender else IP[sender]
        self.apps[at].on_packet(src, packet(sender, edge == "+", self.bands[sender], self.roles[sender]))

    def tick(self, name):
        app = self.apps[name]
        # Same interlock state assignment as the 120 ms Tk refresh in _update_body.
        app._pp_locked, app._pp_holder = app._pingpong_state(self.clock())

    def blocked(self, name, vk=0x70):
        return self.keys[name].decide(vk, 0, m.keys.WM_KEYDOWN,
                                      foreground=lambda: m.keys.N1MM_EXE) == "block"

    def first_turn(self):
        for event in ("R+", "R-"):
            self.receive("A", event)
        self.tick("A")
        if self.blocked("A"):
            raise AssertionError("first inband turn denied")
        self.receive("A", "A+")
        self.receive("A", "A-")


def schedules(duplicates):
    """Distinct arrival/drop schedules projected onto the deciding client B."""
    for n in range(len(REPORTS) + 1):
        for subset in combinations(REPORTS, n):
            for duplicate in (None, *subset) if duplicates else (None,):
                events = (*subset, "poll", "key")
                if duplicate:
                    events += (duplicate,)
                # Label the second copy until permutation, then discard symmetric orders.
                for indices in permutations(range(len(events))):
                    if duplicate and indices.index(len(events) - 1) < indices.index(events.index(duplicate)):
                        continue
                    yield tuple(events[i] for i in indices)


def explore(clock, duplicates):
    counts = Counter()
    examples = {}
    for schedule in schedules(duplicates):
        bench = Bench(clock)
        # Each schedule uses the same physical order: RUN sends and finishes,
        # then A sends and finishes before B tries. In-flight UDP is independent.
        bench.first_turn()
        for event in schedule:
            clock.ms += 1
            if event == "key":
                blocked = bench.blocked("B")
                if blocked:
                    outcome = "blocked"
                elif "A+" not in schedule[:schedule.index("key")]:
                    outcome = "allowed: A TX missing or delayed at keypress"
                elif bench.apps["B"]._pingpong_state(clock())[0]:
                    outcome = "allowed: slot known but keyboard still sees old refresh"
                else:
                    outcome = "allowed: received reports left slot free"
                if not blocked:
                    bench.receive("B", "B+")  # admitted key models a local TX start
                counts[outcome] += 1
                examples.setdefault(outcome, schedule)
                break
            if event == "poll":
                bench.tick("B")
            else:
                bench.receive("B", event)
    return counts, examples


def boundary_checks(clock):
    """Independent expectations for reliable delivery, exemptions, expiry and freshness."""
    checks = 0

    def expect(actual, expected, scenario):
        nonlocal checks
        checks += 1
        if actual != expected:
            raise AssertionError(f"{scenario}: expected {expected}, got {actual}")

    for enabled, other_band, b_run, run_present in product((False, True), repeat=4):
        bench = Bench(clock, enabled=enabled, bands={"A": "7" if other_band else "14"},
                      roles={"B": b_run, "R": run_present})
        bench.receive("B", "A+")
        bench.tick("B")
        for vk in m.keys.PINGPONG_KEYS:
            expect(bench.blocked("B", vk), enabled and not other_band and not b_run and run_present,
                   (enabled, other_band, b_run, run_present, vk))
        expect(bench.blocked("B", 0x1b), False, "Esc")
    for limit in range(41):
        for offset in (-1, 0, 1):
            bench = Bench(clock, limit=limit)
            bench.receive("B", "A+")
            clock.ms = max(0, limit * 1000 + offset)
            for sender in IP:
                bench.receive("B", sender + "-")
            bench.tick("B")
            expect(bench.blocked("B"), limit == 0 or offset <= 0, ("release", limit, offset))
            bench.receive("B", "R+")
            bench.tick("B")
            expect(bench.blocked("B"), False, "next RUN grants another turn")
    for offset in (-1, 0, 1):
        bench = Bench(clock)
        bench.receive("B", "A+")
        clock.ms = int(bench.apps["B"].stale * 1000) + offset
        bench.receive("B", "B-")
        bench.tick("B")
        expect(bench.blocked("B"), offset <= 0, ("RUN feed stale", offset))
    return checks


def timing_sweep(clock):
    """Probe F1 without keying, so each probe sees the same A transmission.
    At equal timestamps the report is processed before poll, then key.
    explore() separately permutes those ties and delayed old RUN reports.
    """
    probes = exposed = 0
    for phase in range(120):
        for delay in (0, 1, 15, 119, 120, 121, 240, None):
            bench = Bench(clock)
            bench.first_turn()
            bench.receive("B", "R+")
            bench.receive("B", "R-")
            for ms in range(362):
                clock.ms = ms
                if ms == delay:
                    bench.receive("B", "A+")
                if ms % 120 == phase:
                    bench.tick("B")
                observed = bench.blocked("B")
                last_poll = ms - (ms - phase) % 120
                expected = delay is not None and last_poll >= delay
                if expected and not observed:
                    raise AssertionError((phase, delay, ms, observed, expected))
                probes += 1
                exposed += not observed
    return probes, exposed


def handoff_checks(clock):
    bench = Bench(clock)
    for name in ("A", "B"):
        for event in ("R+", "R-"):
            bench.receive(name, event)
        bench.tick(name)
    # Both local decisions precede either PC receiving the other's TX report.
    admitted = [name for name in ("A", "B") if not bench.blocked(name)]
    for name in admitted:
        bench.receive(name, name + "+")
    for name in admitted:
        other = "B" if name == "A" else "A"
        bench.receive(other, name + "+")
    for name in ("A", "B"):
        bench.tick(name)
    split = len(admitted) == 2 and all(not bench.blocked(name) for name in admitted)
    print(f"Simultaneous attempts admitted: {admitted}; both still allowed after report exchange: {split}.")

    bench = Bench(clock)
    bench.first_turn()
    for event in REPORTS:
        bench.receive("B", event)
    bench.tick("B")
    if not bench.blocked("B"):
        raise AssertionError("reliable, ordered first turn failed to lock B")
    # A second copy of the earlier RUN TX arrives after its RX and A's turn.
    bench.receive("B", "R+")
    bench.tick("B")
    reopened = not bench.blocked("B")
    print(f"Old duplicate RUN TX reopened an already enforced lock: {reopened}.")
    return len(admitted) > 1 or reopened


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duplicates", action="store_true", help="also repeat any one received report")
    parser.add_argument("--strict", action="store_true", help="exit 1 if two different INBs can send in one gap")
    args = parser.parse_args()
    clock = Clock()
    with patch("time.time", new=clock):
        controls = boundary_checks(clock)
        handoff_failure = handoff_checks(clock)
        probes, exposed = timing_sweep(clock)
        counts, examples = explore(clock, args.duplicates)
    print(f"120 refresh phases: {probes} timing probes, {exposed} admitted before effective lock.")
    print(f"{controls} control checks passed; {sum(counts.values())} bounded schedules.")
    for outcome, count in sorted(counts.items()):
        print(f"{count:6}  {outcome}. Example on B: {' '.join(examples[outcome])}")
    failures = sum(counts.values()) - counts["blocked"]
    print(f"Strict one-INB-per-RUN-gap violations: {failures}. Counts are schedules, not probabilities.")
    return int(args.strict and (failures > 0 or exposed > 0 or handoff_failure))


if __name__ == "__main__":
    raise SystemExit(main())
