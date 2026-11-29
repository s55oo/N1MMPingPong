# Testing the PingPong keyboard interlock

From the repository root, run the offline tester with Python and Tk installed.

```sh
python3 tools/test_interlock.py --duplicates --strict
```

The tester creates two independent headless lamp instances. It feeds generated RadioInfo XML through the lamp's packet handler and passes key events to the production keyboard decision function. A simulated display tick runs the interlock state calculation used by the desktop refresh. Simulated time replaces wall-clock time. It opens no network sockets, installs no Windows hook and keys no radio.

**Safety property under test:** with one known RUN and two S&P stations on the same band, the lock on and release timeout zero, once A transmits in a RUN gap, B's covered N1MM key should be blocked until a new real RUN transmission. A can continue its own exchange. This property concerns different INBs in one gap, independent of which INB won the previous gap.

## Coverage

- The fixed on-air history is RUN start, RUN end, INB A start, INB A end. After A finishes, B attempts F1. The tester enumerates every subset and arrival order of those four reports at B, the keyboard attempt and a display refresh. With `--duplicates`, any one delivered report can also arrive twice. Events after the key have no effect on that decision. Equivalent prefixes can appear in multiple full schedules.
- The timing sweep varies the display refresh phase over all 120 integer milliseconds and probes every millisecond from 0 through 361 after A's turn. Report delays are 0, 1, 15, 119, 120, 121 or 240 ms, or total loss. Each probe is independent of the other probes and never transmits. The order sweep also covers ties in either processing order.
- Controls check all 13 covered keys, Esc, lock on/off, same/different band, RUN versus S&P, a missing RUN, all integer release limits from 0 to 40 seconds, and the RUN freshness boundary. A separate replay presses both inbands' keys before either receives the other's TX report, then exchanges the reports. Another injects an old duplicate RUN start after B has already locked.
- In printed traces, `R+` and `R-` are RUN TX and RX reports, `A+` and `A-` are the first INB's reports, `poll` is B's display refresh and `key` is B's F1 press. An example such as `A+ key poll` means B heard A transmitting before the key, but its refresh came afterwards.

The default command prints findings and exits successfully when its control checks pass. Add `--strict` to return status 1 if a key can pass in violation of the safety property. Schedule counts are not an estimate of live failure rates.

The enumeration is exhaustive within the described event model. It does not emulate a real Windows hook, physical PTT, N1MM's own transmit interlock, or arbitrary-length packet streams. An admitted key means the software allowed the attempt, not proof that RF was emitted. To correlate an actual incident, compare both INBs' diagnostics for the same time, band, RUN and slot holder.

## First-claim review branch

Run `python tools/check_interlock_network.py --asymmetric` for the proposed ownership protocol. It tests all 10,000 pairs of integer RTTs from 1 through 100 ms, independently splitting each station's round trip 10/90, 50/50 or 90/10 between its request and reply. Keypresses are simultaneous or separated to put their claims one microsecond before, exactly at, or one microsecond after the other claim's arrival. Equal arrivals are processed in both possible orders. A separate fault matrix drops or duplicates requests and replies and delivers grants immediately before, exactly at, and after a 250 ms test deadline. Each case checks the winning identity, original key suppression, replay count and simulated latency.

These are client-to-master RTTs. A ping between two non-master PCs does not determine either PC's RTT to the master. CPU time, Windows scheduling and N1MM processing add latency beyond the network model. A collision here means two application datagrams competing for the same turn, or a datagram lost in transit. The test does not simulate Ethernet signalling.

Run `python tools/check_first_claim.py` to exercise repeat transmissions during a change of owner, including duplicate and reordered RUN witnesses, revocations and acknowledgements. These two commands exercise the proposed code on the review branch. The original `test_interlock.py` exercises the released observational lock.
