# Testing the PingPong keyboard interlock

## Running the v1.127 checks

From the repository root with Python and Tk installed:

```sh
python -m unittest discover -s tests -t tests
python tools/check_interlock_network.py --asymmetric
python tools/check_first_claim.py
```

The unit suite exercises automatic enrollment and desktop key handling. The network sweep tests every pair of integer station-to-master round-trip times from 1 to 100 ms. It splits each trip into independent request and reply delays of 10/90, 50/50 or 90/10 percent. Claims arrive one microsecond apart or at exactly the same time in both processing orders. A separate fault matrix drops or duplicates datagrams and delivers grants around the first-key deadline. The handoff tester varies the order of repeat transmissions, RUN reports, revocations and acknowledgments.

### Station setup

Use Overview on the master PC to **Update all lamps…** while transmitters are idle. Upgrade Overview separately using its own update prompt. Run v1.127 or newer on every participating PC. For first enrollment, exactly one station must be configured as the N1MM network master. Each N1MM instance must send RadioInfo to its own lamp, normally at `127.0.0.1:12062`. On the master, enable **Options → Ping-pong and F12 times → Ping-pong lock**. Overview reports **PENDING** while agreement is in progress and **ON** or **OFF** when the stations confirm the setting.

The enrollment master discovers and remembers the participating Windows computer names. To exercise reconnect behavior, temporarily disconnect an enrolled lamp, verify the missing name is reported, then reconnect it and wait for the new session. Use the original enrollment master's **Retire missing station PCs…** action only when every listed PC is powered down or its lamp has stopped and its transmitter is out of service. The enrollment record and election state are saved per host under `%LOCALAPPDATA%\N1MMPingPong`. When replacing the enrollment master, stop all participating lamps and transmitters and restore the current membership and ballot together under the original Windows computer name. Confirm all stations rejoin before operating. [Operator guide](../README.md#ping-pong-lock)

### First-claim behavior

At startup and after a master or membership change, every participant discards its old permission and saves the master's new election term. The band then waits for a fresh same-band RUN transmission. A RUN station must receive the current band state before its local RX-to-TX transition. Its N1MM start report must contain a message caption, because a shared radio can also produce an uncaptioned TX report on an idle PC. The lamp uses the reported TX frequency for split operation. An ambiguous radio selection, missing role, or stale local radio report holds the covered INB keys.

On an open band the first eligible request **received by the master** wins. The original key is held locally. A valid reply delivers it once, and the holder's subsequent send keys can pass locally. A late grant, change of band or role, Escape, or a different foreground window at delivery discards the pending send. The held first key expires after 250 ms. Operators can press again. Silence never frees an occupied band. After the holder's confirmed exchange, a same-band RUN station must see its idle report and transmit. The former holder has to acknowledge that it has stayed idle since that RUN witness before another INB can win. Losing the relevant RadioInfo can therefore require another exchange and RUN. Switching the master's lock off also goes through the full-roster acknowledgment, so a delayed old OFF message cannot disable a new session.

### Scope and limits

The desktop harness creates independent headless lamps, feeds RadioInfo XML through the desktop callback, sends serialized discovery frames through the interlock receiver and presses keys through the keyboard decision function. It substitutes a virtual LAN, foreground window and Windows key injection. Coverage includes all 13 send keys, both tie orders, four simultaneous INBs in all 24 arrival orders, independent bands, clocked retries, Escape, focus changes, master change and mixed capabilities. A full-mesh sweep assigns separate outbound and return delays to **every pair**, including the holder-to-RUN path. Every pair experiences every integer RTT from 1 to 100 ms. The holder repeats while a revocation is delayed and duplicated. The tester requires a later RUN before a different INB can send.

Measured in the simulated clock, a first key on an open band takes one station-to-master round trip (1–100 ms in the loss-free sweep). Packet loss, processing queues and Windows scheduling can add delay or expire the send. The test does not measure latency on the contest LAN. Application-level collisions mean concurrent claims for a band, including equal arrival times. Lost copies represent the effect of a dropped datagram.

This interlock covers physical F1–F11, Enter and Insert in foreground N1MM while the Windows keyboard hook is running. RUN and INB share a band across modes. It assumes correctly ordered local N1MM radio transitions and trustworthy participants. It cannot retract a message already queued by N1MM, identify RF from another transmitter, or control a paddle, microphone PTT, mouse, another key binding, external automation or an elevated N1MM process invisible to the hook. For a bench check, use two S&P stations and one RUN on the same band. Have both INBs press a send key together. Verify that one key reaches N1MM, the winner can repeat, and the other station can send only after RUN transmits. Repeat after restarting the master.

## Legacy observational lock tester

This historical tester reproduces the observational lock used by v1.125 and by v1.126 without a configured roster. Run it from the repository root with Python and Tk installed.

```sh
python3 tools/test_interlock.py --duplicates --strict
```

The tester creates two independent headless lamp instances. It feeds generated RadioInfo XML through the lamp's packet handler and passes key events to the production keyboard decision function. A simulated display tick runs the interlock state calculation used by the desktop refresh. Simulated time replaces wall-clock time. It opens no network sockets, installs no Windows hook and keys no radio.

**Safety property under test:** with one known RUN and two S&P stations on the same band, the lock on and release timeout zero, once A transmits in a RUN gap, B's covered N1MM key should be blocked until a new real RUN transmission. A can continue its own exchange. This property concerns different INBs in one gap, independent of which INB won the previous gap.

### Legacy scenario coverage

- The fixed on-air history is RUN start, RUN end, INB A start, INB A end. After A finishes, B attempts F1. The tester enumerates every subset and arrival order of those four reports at B, the keyboard attempt and a display refresh. With `--duplicates`, any one delivered report can also arrive twice. Events after the key have no effect on that decision. Equivalent prefixes can appear in multiple full schedules.
- The timing sweep varies the display refresh phase over all 120 integer milliseconds and probes every millisecond from 0 through 361 after A's turn. Report delays are 0, 1, 15, 119, 120, 121 or 240 ms, or total loss. Each probe is independent of the other probes and never transmits. The order sweep also covers ties in either processing order.
- Controls check all 13 covered keys, Esc, lock on/off, same/different band, RUN versus S&P, a missing RUN, all integer release limits from 0 to 40 seconds, and the RUN freshness boundary. A separate replay presses both inbands' keys before either receives the other's TX report, then exchanges the reports. Another injects an old duplicate RUN start after B has already locked.
- In printed traces, `R+` and `R-` are RUN TX and RX reports, `A+` and `A-` are the first INB's reports, `poll` is B's display refresh and `key` is B's F1 press. An example such as `A+ key poll` means B heard A transmitting before the key, but its refresh came afterwards.

The default command prints findings and exits successfully when its control checks pass. Add `--strict` to return status 1 if a key can pass in violation of the safety property. Schedule counts are not an estimate of live failure rates.

The enumeration is exhaustive within the described event model. It does not emulate a real Windows hook, physical PTT, N1MM's own transmit interlock, or arbitrary-length packet streams. An admitted key means the software allowed the attempt, not proof that RF was emitted. To correlate an actual incident, compare both INBs' diagnostics for the same time, band, RUN and slot holder.
