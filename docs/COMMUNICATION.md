# PingPong – how it communicates

This page describes what travels between N1MM Logger+, the PingPong lamps,
the PingPong Overview and GitHub, and how a lamp decides what to show. For
using the programs see the [README](../README.md); in short:
[SUMMARY](SUMMARY.md).

- [1. Overview](#1-overview)
- [2. Ports and messages](#2-ports-and-messages)
- [2a. Contest, alert, callbook and log messages](#2a-contest-alert-callbook-and-log-messages)
- [3. A transmission on the lamp](#3-a-transmission-on-the-lamp)
- [4. F12 call and F-key block](#4-f12-call-and-f-key-block)
- [5. Ping-pong lock](#5-ping-pong-lock)
- [6. Does this lamp blink and block?](#6-does-this-lamp-blink-and-block)
- [7. Names and colors](#7-names-and-colors)
- [8. Updates](#8-updates)
- [9. Timings](#9-timings)
- [10. Where things can break](#10-where-things-can-break)

---

## 1. Overview

Every operating PC runs **N1MM Logger+** and one **PingPong lamp**; the
master PC can also run the **PingPong Overview**. There are these kinds of
traffic (state: v1.135):

1. **N1MM → lamp** (UDP 12062): N1MM's own External Broadcast; on N1MM's
   **Broadcast Data** tab these lines must include `127.0.0.1:12062`:
   - **Radio** (required) – `RadioInfo`: band, mode, frequency, TX and the
     function-key caption, e.g. `127.0.0.1:12060 127.0.0.1:12062`;
   - **Application Info** (for the CQ WW band status) – `AppInfo`: which
     contest and log database N1MM has open; used only by the master lamp;
   - **External Callsign Lookup** (for the Callbook panel) – `LookupInfo`,
     sent when the operator types a call and presses Space.

   Other programs keep their own ports; see the [screenshot](n1mm-broadcast-data.png).
   PingPong only listens to it and never sends anything on this port.
2. **Lamp ↔ lamp** (UDP 46070): small `PingPongHello` messages with each
   PC's name, color, role, F12 call and state – the **master** adds the
   automatic colors, both F12 block times and ping-pong lock on/off – and
   a **copy of each PC's own
   N1MM `RadioInfo`** (relay), so every lamp sees every station on any
   network the lamps share (LAN, ZeroTier, VPN), even if N1MM only sends to
   `127.0.0.1`. Since v1.109 the same port also carries the master's
   **CQ WW status** (`PPS1`), a **BAND VIOLATION** alert (`PPB1`), the
   **Callbook cache** (`PPK1`) and **diagnostics logs** for the Overview
   (`PPL1`) – see [2a](#2a-contest-alert-callbook-and-log-messages). The
   master's hello also carries the **contest start** for the countdown.
3. **Lamp → internet** (HTTPS): GitHub, to check for and download updates
   (every download must match its SHA-256); and – only on lamps with the
   **Callbook panel** on – QRZCQ, HamQTH and QRZ.com for the call lookups.
   The **master lamp** also reads N1MM's **log database** on its own PC
   (SQLite `.s3db`, read-only, every few seconds) for the CQ WW status.
4. **Overview** (optional, on the master PC): `pingpong_overview.exe`
   listens on UDP 46070 – hellos and relays – and shows all stations in a
   window and as a web page on **TCP 8046** (`http://<master PC>:8046`)
   for any browser. It never opens N1MM's ports. From the relayed `RadioInfo` it
   also counts, per station, which function key started each transmission
   (`FunctionKeyCaption` at the moment `IsTransmitting` turns True).
   Its only messages to the lamps (`PPC1` + JSON on UDP 46070, obeyed only if
   they come from the master PC's address, once per `id`):
   `{"cmd": "update"}` – **Update all lamps** (lamps v1.60+);
   `{"cmd": "pingpong", "value": "1"/"0"}` – ping-pong lock on/off, applied
   by the master lamp, which passes it on in its hello (`<PingPong>`);
   `{"cmd": "ping", "seq": n}` – every 5 min: each lamp (v1.73+) answers at
   once with `PPP1` + JSON `{"seq", "id", "host"}` straight back to the
   Overview's sending port – the round-trip time in ms;
   `{"cmd": "test"}` – **Test all lamps**: each lamp (v1.72+) flashes its
   name and role for 3 s;
   `{"cmd": "restart"}` / `{"cmd": "stop"}` – **Emergency**: every lamp
   (v1.71+) starts itself again / closes (the Overview asks twice first);
   `{"cmd": "setup", "pcs": {"<pc name>": {"alias", "color"}}, "master":
   {"block_time", "block_time_run", "pingpong", "pp_limit"}}` – **Restore
   setup**: each lamp (v1.81+) takes the entry of its own Windows computer
   name; the master's lamp also takes `master` and passes it on in its hello;
   `{"cmd": "diagnostics", "value": "1"/"0"}` – Diagnostics on/off on all
   lamps (v1.110+);
   `{"cmd": "sendlog"}` – **Collect diagnostics logs**: each lamp (v1.114+)
   sends the newest ~600 KB of its log as `PPL1` pieces; `{"cmd": "relog",
   "to", "sid", "pieces"}` asks one lamp again for missing pieces (v1.116+).
   The Overview also receives `PPS1` / `PPB1` and shows the CQ WW status,
   BAND VIOLATION and the contest countdown.
5. **N1MM_timer → master lamp** (optional, legacy; UDP **127.0.0.1:46071**,
   loopback only): N1MM_timer's BAND VIOLATION JSON. The master lamp passes
   it on as `PPB1`. Not needed for CQ WW any more (the master reads the log
   itself); see the README.
6. **Phone lamp** (optional, every lamp): a web page on **TCP 8047**
   (`http://<this PC>:8047`, `/state` = JSON) with the lamp as it is now
   and one tile per band. Read only; the lamp builds the state only while
   a phone asks for it.

On its own PC the lamp also **watches the keyboard** while N1MM is the
active window: F12 starts or ends a call, during a call it can swallow
F1–F11 before N1MM gets them, and the ping-pong lock also swallows Enter
and Insert. It also reads one value from N1MM's settings file:
`IsNetworkMaster` (read only).

![PingPong communication overview](communication.svg)

The broadcasts go to the subnet broadcast address of every network
adapter of the PC (e.g. `192.168.178.255`) and to `255.255.255.255`, so
all PCs on the LAN, Wi-Fi or VPN receive them.

---

## 2. Ports and messages

| Port | Direction | Sent by | Content |
|---|---|---|---|
| **UDP 12062** | N1MM → lamp (and LAN, if a subnet broadcast is added) | N1MM (External Broadcast) | XML: `RadioInfo` (used), `AppInfo` (master: contest + database), `LookupInfo` (Callbook panel); others such as `contactinfo`, `spot`, `dynamicresults` are ignored |
| **UDP 46070** | lamp ↔ lamp, lamps ↔ Overview | PingPong | XML: `PingPongHello`; `PPR1` + lamp id + N1MM `RadioInfo` (relay); `PPS1` + JSON CQ WW status (master → all); `PPB1` + JSON BAND VIOLATION (master → all); `PPK1` + JSON Callbook cache entry / request / sync (lamp ↔ lamp); `PPC1` + JSON command from the Overview (update, ping-pong lock, lamp test, ping, emergency restart/stop, restore setup, diagnostics, sendlog, relog); `PPP1` + JSON ping answer (lamp → Overview, unicast); `PPL1` + JSON head + compressed log piece (lamp → Overview) |
| UDP 46071 | N1MM_timer → master lamp, `127.0.0.1` only | N1MM_timer (optional) | JSON `n1mm_timer.alert` (and, from an Overview helping an older master, `PPS1`) |
| HTTPS 443 | lamp / Overview → `api.github.com`, `github.com` | PingPong | release list, exe download (SHA-256 required) |
| HTTPS 443 | lamp → `www.qrzcq.com`, `www.hamqth.com`, `xmldata.qrz.com` / `www.qrz.com` | PingPong lamp, only with the Callbook panel on | call lookups (logins from `pingpong.ini`) |
| file, read-only | master lamp → N1MM log database (`.s3db`) | PingPong lamp | QSOs, contest, RUN/MULT tags for the CQ WW status |
| TCP 8046 | browser → master PC | PingPong Overview | web page with the live table (`/`, `/data.json`) |
| TCP 8047 | phone / browser → any lamp PC | PingPong lamp | phone lamp (`/`, `/state`), read only |

**Network password (optional, v1.91+).** When a password is set on the
PCs, every message on UDP 46070 (hello, `PPR1`, `PPS1`, `PPB1`, `PPK1`,
`PPC1`, `PPP1`, `PPL1`) ends in
`\n#PPS1 <unix time> <HMAC-SHA256>` – the first 32 hex digits of
HMAC-SHA256(key, `<unix time> <message>`), key = PBKDF2-SHA256(password).
Receivers with the password accept only messages with a valid signature
not older than 5 minutes; without a password nothing is added (and old
lamps work as before).

Port 46070 is deliberately far away from N1MM's ports: N1MM parses
anything that arrives on its multi-computer port (12070), and older
PingPong versions that used 12070 made N1MM show an
`IndexOutOfRangeException`.

### What PingPong reads from N1MM's `RadioInfo`

| Field | Used for |
|---|---|
| `StationName` | station name (unless the PC set **My name**) |
| `Freq` | band (group) and the kHz text in the lamp corner; units of 10 Hz (`1402500` = 14025.00 kHz) |
| `Mode` | mode group: CW, RTTY, SSB (`USB`/`LSB` count as SSB) |
| `IsTransmitting` | lamp on/off – True only while **N1MM itself** transmits |
| `FunctionKeyCaption` | the big text, `Fx` prefix removed – only for keys that start a transmission |
| `IsRunning` | Run or S&P – the ping-pong role (Run = RUN, S&P = INB) and who an F12 call reaches |

N1MM sends `RadioInfo` immediately on every change and repeats it every
10 seconds. The packet's source address tells PingPong which PC it came
from.

### `PingPongHello` (lamp → lamps)

```xml
<PingPongHello>
  <Id>3F2A9C01B7E4</Id>            <!-- random per lamp start -->
  <Host>OO840G4</Host>             <!-- Windows computer name -->
  <Version>1.76</Version>
  <Ips>192.168.178.55,192.168.56.1</Ips>
  <LocalN1MM>true</LocalN1MM>      <!-- this PC's N1MM heard in the last 10 s -->
  <Color>gold</Color>              <!-- My color, empty = automatic -->
  <ColorTime>1793109953.699</ColorTime>
  <Alert>1</Alert>                 <!-- F12 call on -->
  <AlertBand>14</AlertBand>
  <AlertTime>1793127941.120</AlertTime>
  <Status>N1MM 14 CW from 192.168.178.55, Run; …</Status>
  <Alias>RUN1</Alias>              <!-- My name -->
  <Role>RUN</Role>                 <!-- ping-pong role: RUN, INB or empty -->
  <N1MMMaster>1</N1MMMaster>       <!-- this PC's N1MM is network master: 1/0/empty -->
  <Started>1793824377.488</Started><!-- when this lamp started -->
  <Colors>pc:oo840g3=red;pc:oo840g4=light blue;…</Colors>  <!-- only from the master -->
  <BlockTime>30</BlockTime>        <!-- S&P-call block time in s (1-30), only from the master -->
  <AlertRun>0</AlertRun>           <!-- 1 = the call was started in Run: reaches all stations -->
  <BlockTimeRun>5</BlockTimeRun>   <!-- Run-call block time in s (1-30), only from the master -->
  <PingPong>1</PingPong>           <!-- ping-pong lock 1 = on / 0 = off, only from the master -->
  <PPLimit>40</PPLimit>            <!-- ping-pong release time in s (0-40, 0 = only RUN frees), only from the master -->
  <Problems>no N1MM data on UDP 12062</Problems>  <!-- what is wrong on this PC, "|"-separated -->
  <Urgent>0</Urgent>               <!-- 1 = urgent call (Shift+F2 or Shift+F4) on -->
  <UrgentBand>14</UrgentBand>      <!-- band and mode of the urgent call -->
  <UrgentMode>CW</UrgentMode>
  <UrgentTime>1793127941.120</UrgentTime>
  <UrgentPriority>0</UrgentPriority>  <!-- 1 = Ctrl+F2/F4: stations on that band/mode get Esc and wait -->
  <Diag>0</Diag>                   <!-- 1 = Diagnostics (log to file) is on (v1.114+) -->
  <ContestStart>1797033600</ContestStart>  <!-- contest start for the countdown, unix time UTC, "0" = off; only from the master (v1.132+) -->
</PingPongHello>
```

A lamp sends this every **3 s**, and **at once** when something changes
(F12 or urgent call, name, role, the master's settings). A lamp not heard
for **12 s** is considered gone.

### Relay: a lamp passes on its own N1MM's data

```mermaid
sequenceDiagram
    autonumber
    participant N as N1MM on S51CAB
    participant LS as Lamp on S51CAB
    participant LG as Lamp on OO840G4 (only reachable over ZeroTier)

    N->>LS: RadioInfo to 127.0.0.1:12062
    LS->>LG: UDP 46070 broadcast on every network:<br/>"PPR1" + lamp id + the same RadioInfo
    Note over LG: treated exactly like N1MM's own packet<br/>(station keyed to S51CAB's lamp addresses)
```

- Only packets from the lamp's **own** N1MM are relayed (never relays of
  relays), and only `RadioInfo`.
- If N1MM's broadcast from that PC also arrives directly (same LAN) within
  the last 15 s, the relayed copy is ignored.
- Every address of a PingPong PC maps to one station, so a PC seen over
  both LAN and ZeroTier is listed once.

---

## 2a. Contest, alert, callbook and log messages

All of these travel on UDP 46070 like the hello and are signed with the
network password when one is set. Older lamps ignore message types they don't
know.

### CQ WW status (`PPS1`, master → all, v1.118+)

The master lamp reads the N1MM log database on its PC (the one N1MM's
`AppInfo` names; read-only, every few seconds) and sends `PPS1` + JSON about
every 2 s: `{"v":1, "instance", "seq", "sent", "ttl":10, "state":{…}}`. `state`
has the category (`MS` / `M2`), per signal (RUN / MULT or TX1 / TX2) the band
and the end of its 10-minute period or the band changes this clock hour, the
latest QSO per station, and (Multi-Single) `roles`: each PC's RUN/MULT tag per
radio from its latest QSO (v1.130+). Lamps draw it on the lamp's lower corners,
show the amber warnings and the **red frame** when their own radio is on
another band than its signal during the 10 minutes (v1.129+). A message older
than `ttl` is ignored ("Timer data unavailable").

### BAND VIOLATION (`PPB1`, master → all, v1.117+)

From the optional N1MM_timer: it sends JSON to `127.0.0.1:46071` on the master
PC; the master lamp checks it and passes it on unchanged as `PPB1` + JSON.
Lamps and the Overview accept it only from the master and show the red footer.

### Callbook cache (`PPK1`, lamp ↔ lamp, v1.135+)

Only lamps with the Callbook panel on send these:
`{"v":1, "k":"entry", "call", "sources":[{name, state, cqzone, grid, country}, …], "ts"}`
after a lookup or as an answer; `{"k":"req", "call"}` on a cache miss (the
lamp waits 50 ms for an entry before asking the internet); `{"k":"sync"}` once,
8 s after start – the others replay their newest 300 entries at 50 per second.
Never a login. Newer `ts` wins; a lamp ignores its own messages.

### Diagnostics logs (`PPL1`, lamp → Overview, v1.114+)

After `{"cmd":"sendlog"}` each lamp sends its log as `PPL1` + JSON head
`{"n", "name", "sid", "i", "c", "raw"}` + `\n` + up to 1000 bytes of the gzip
stream. The Overview asks for missing pieces with `{"cmd":"relog"}` and saves
the log in its `logs\` folder.

### Contest countdown (hello, v1.132+)

The master puts the contest start (unix time, UTC) in `<ContestStart>`; every
lamp copies it. From 5:00 before the start an idle lamp counts every second,
then READY / STEADY / GO; a transmission always shows instead. Each PC counts
with its own clock.

---

## 3. A transmission on the lamp

```mermaid
sequenceDiagram
    autonumber
    participant Op as Operator RUN2
    participant N as N1MM on RUN2
    participant L1 as Lamp on RUN1
    participant L2 as Lamp on RUN2

    Op->>N: presses F1 (CQ)
    N->>L1: RadioInfo · IsTransmitting=True · F1 CQ · 14025.00 · CW
    N->>L2: (same broadcast)
    Note over L1,L2: same band + mode as this PC?<br/>yes → lamp lights in RUN2's color:<br/>"CQ", corner "RUN2" / "14025.00 kHz"
    N->>L1: RadioInfo · IsTransmitting=False
    N->>L2: (same broadcast)
    Note over L1,L2: lamp off
```

If nothing arrives from the transmitting station for **5 s** (`--stale`),
the lamp turns off by itself, in case the "off" packet was lost.

---

## 4. F12 call and F-key block

A call's reach depends on the caller's mode **when F12 is pressed**
(sent as `<AlertRun>`):

| Caller in | Reaches on its band | Lasts |
|---|---|---|
| S&P | S&P stations only | S&P-call block time (`<BlockTime>`, default 30 s) |
| Run | all other stations, Run and S&P | Run-call block time (`<BlockTimeRun>`, default 5 s) |

Example: RUN1 runs, RUN2 searches & pounces on the same band. RUN1 wants
RUN2 to hold off.

```mermaid
sequenceDiagram
    autonumber
    participant K1 as RUN1 keyboard
    participant L1 as Lamp RUN1 (Run)
    participant L2 as Lamp RUN2 (S&P, same band)
    participant K2 as RUN2 keyboard
    participant N2 as N1MM RUN2

    K1->>L1: F12 (N1MM active)
    Note over L1: call ON – border blinks in RUN1's color
    L1->>L2: PingPongHello · Alert=1 · AlertBand=14 · AlertRun=1 (sent at once)
    Note over L2: same band → blink "F12 · RUN1 · 5 s" (counts down)<br/>double beep (once) · F-keys blocked, max Run-call block time
    K2->>L2: F1
    L2--xN2: swallowed – lamp shows "BLOCKED · F1"
    K2->>L2: Esc / Enter / letters
    L2->>N2: passed on as usual
    K1->>L1: F12 again
    L1->>L2: PingPongHello · Alert=0
    Note over L2: blinking and block end
```

An S&P station cannot start a call while another PC's call runs on its
band (silenced or not): F12 there is ignored and the lamp shows
`BLOCKED · F12`. A Run station can always call.

The call also ends on the receiving lamp when its operator **clicks the
lamp**, changes band or (S&P call) switches to Run, when the calling lamp
has not been heard for 12 s, and in any case after the call's **block
time** (1–30 s each, set on the master): then blinking and block stop
everywhere and the caller's call switches itself off.

### Urgent call (Shift+F2 / Shift+F4)

Shift+F2 or Shift+F4 in N1MM is passed on to N1MM (F2/F4 fires as usual) **and** turns
on `<Urgent>` with this PC's band and mode. Every lamp on the **same band
and mode** – Run or S&P – flashes fast (0.15 s, caller color ↔ white),
shows `<caller name> · <F2/F4 caption>` (e.g. `RUN1 · QRL?`, `MSG` until the
caption arrives; no sound) and puts this above everything else on
the lamp. No keys are blocked.

The urgent call lasts **while the caller's F2/F4 message is transmitted**:
the caller's lamp watches its own N1MM's `IsTransmitting` and sends
`<Urgent>0` at once when that transmission ends. If no transmission
starts within 3 s, it ends too. No other time limit (a lamp not heard for 12 s is dropped anyway); a click silences it on
one PC.

---

## 5. Ping-pong lock

One RUN and inband stations (INB1, INB2) on the same band take turns, like
a doubles match: RUN transmits, and in RUN's listening gap **one** inband
station transmits. Each PC's role always comes from its N1MM's
`IsRunning` – Run = RUN, S&P = INB – and is sent in the hello (`<Role>`,
at once when it changes).

Every lamp sees every transmission start (N1MM's `IsTransmitting`
changing to True, directly or relayed), so each INB lamp keeps the same "slot"
for its band without any extra messages:

- **RUN starts transmitting** → the slot is free (new period). With
  several RUN stations on the band, each of them does this – all RUNs are
  equal and never locked.
- **An INB starts transmitting** while the slot is free → it holds the
  slot. Any other INB on that band is locked until RUN transmits again.
- The slot holder may transmit again in the same period.
- **RUN stops transmitting** (`IsTransmitting` back to False) and the
  slot is free → each INB lamp on that band shows a white **GO** (on the grey idle lamp) for 3 s,
  until an INB takes the slot.
- No RUN on the band, RUN silent for the release time (`<PPLimit>`, set on
  the master, 0–40 s, default 40; 0 = never by time), or the lock switched **OFF**
  on the master (`<PingPong>0`, also from the Overview's button) → no lock.

```mermaid
sequenceDiagram
    autonumber
    participant R as RUN
    participant I1 as INB1
    participant I2 as INB2 (lamp locks keys)

    R->>R: TX (CQ / exchange)
    Note over I1,I2: slot free – after RUN's TX: green "GO" on both
    I1->>I1: TX – takes the slot
    Note over I2: locked: F1–F11, Enter, Insert<br/>lamp "WAIT · INB1 · 40 s" (counts down)
    I2--xI2: F1 pressed → BLOCKED
    I1->>I1: TX again (still its slot)
    R->>R: TX
    Note over I1,I2: slot free again
    I2->>I2: TX – takes the slot
    Note over I1: locked until RUN transmits
```

This is the rule; N1MM's own interlock still prevents two transmissions
overlapping in time.

---

## 6. Does this lamp blink and block?

Every 0.12 s each lamp checks every call it has heard:

```mermaid
flowchart TD
    A["Hello with Alert=1 received<br/>(within the last 12 s)"] --> B{"From another PC?<br/>(not from this PC's own address or name)"}
    B -- no --> X["ignore"]
    B -- yes --> C{"This PC's N1MM known<br/>and on a band?"}
    C -- no --> X
    C -- yes --> D{"AlertBand == this PC's band?"}
    D -- no --> X
    D -- yes --> R{"Call started in Run?<br/>(AlertRun=1)"}
    R -- yes --> F
    R -- no --> E{"This PC in Run?<br/>(IsRunning)"}
    E -- yes --> X
    E -- "no (S&P)" --> F{"Silenced here by a click?"}
    F -- yes --> X
    F -- no --> T{"Less than the call's block time<br/>(S&P or Run call)<br/>since it was first seen?"}
    T -- no --> X
    T -- yes --> G["BLINK in the caller's color<br/>'F12 · caller'"]
    G --> H{"'Block my F-keys' ticked?"}
    H -- no --> I["blink only<br/>(border steady)"]
    H -- yes --> J["swallow F1–F11 while N1MM is active<br/>lamp and border swap colors"]
```

"Same PC" is decided by the address the hello came from (or the PC name),
not by comparing all addresses – virtual adapters such as VirtualBox's
`192.168.56.1` exist on every PC.

---

## 7. Names and colors

Each PC owns its **name** (`Alias`) and **color**; the other lamps only
display them.

```mermaid
flowchart LR
    S["Options ▾ → My name… / My color…<br/>on RUN2"] --> INI["pingpong.ini on RUN2"]
    INI --> H["PingPongHello<br/>Alias=RUN2 · Color=cyan · ColorTime"]
    H --> O1["Lamp RUN1 shows RUN2 in cyan"]
    H --> O2["Lamp RUN3 shows RUN2 in cyan"]
```

- A name already used by another PC is refused when you type it.
- A color already chosen by another PC is greyed out; a custom color too
  similar to one is refused.
- If two PCs still claim the same color, every lamp applies the same rule:
  **the earliest `ColorTime` wins** (ties: PC name). The other PC falls back
  to an automatic color and shows `color … is taken`.
- **Automatic colors come from the master.** The master is the PC whose
  N1MM is network master (each lamp reads `IsNetworkMaster` from its own
  `N1MM Logger.ini` and sends it as `<N1MMMaster>`); if none is, the lamp
  with the earliest `<Started>`. The master sends its list in `<Colors>`
  (keys `pc:<windows name>` for lamp PCs, `n1mm:<station name>` for the
  rest); every lamp uses it. Colors stay with a station while it is
  there, also across a master change, because the new master starts from
  the list it last received.

---

## 8. Updates

```mermaid
sequenceDiagram
    autonumber
    participant L as Lamp (exe)
    participant API as api.github.com
    participant GH as github.com (release asset)

    Note over L: at start (+3 s) or Options → Check for updates
    L->>API: GET /repos/s55oo/N1MMPingPong/releases
    API-->>L: versions, exe URL, size, SHA-256
    alt newer version and accepted
        L->>GH: download n1mm_lamps.exe
        GH-->>L: n1mm_lamps.exe.download
        Note over L: check size + SHA-256 (required, v1.131+) + "MZ" header<br/>line in pingpong_updates.log
        Note over L: rename running exe → n1mm_lamps.v<old>.exe (backup)<br/>move download → n1mm_lamps.exe
        L->>L: start new exe, close this one
    else no update
        Note over L: nothing changes
    end
```

Two more ways to update:

- **Update all lamps** (Overview on the master PC): a `PPC1` command
  `{"cmd": "update"}` makes every lamp (v1.60+) run the same steps at once,
  without asking on the PCs. A lamp that is already current does nothing.
- **The Overview updates itself** the same way with
  `pingpong_overview.exe` from the release (asks first; backup
  `pingpong_overview.v<old>.exe`).

Releases themselves are made by GitHub Actions: every push to `main` with
a new `__version__` (in `pingpong_version.py`) first runs the automated
tests, then builds both exes on a clean Windows runner, scans them with
Defender and publishes release `v<version>` with notes from
`releases/v<version>.md`.

---

## 9. Timings

| What | Value |
|---|---|
| Lamp-to-lamp hello | every 3 s, immediately on any change (calls, name, role, master settings) |
| N1MM relay | each own `RadioInfo` at once; direct N1MM data preferred if seen in the last 15 s |
| Lamp considered gone | 12 s without a hello |
| Network adapters re-read | every 30 s |
| Check for other programs on the lamp's port (12062) | every 30 s (Windows' UDP table) |
| Lamp off if transmitting station goes silent | 5 s (`--stale`) |
| Blink rhythm | 0.4 s on / 0.4 s off; urgent call 0.15 s |
| Urgent call time | while the caller's F2/F4 transmits; ends if no TX starts within 3 s |
| Call sound | double beep once when a call starts blinking (option) |
| Window place saved | 1.5 s after the lamp was moved, and on close |
| F12 call time | S&P call: 1–30 s, default 30 (`<BlockTime>`); Run call: 1–30 s, default 5 (`<BlockTimeRun>`); both set on the master. Then blinking and block end on the receivers and the caller's call switches off |
| Ping-pong release time | 0–40 s without a RUN transmission, default 40, set on the master (`<PPLimit>`); 0 = only RUN frees the slot |
| Station drops off the status line | 60 s without packets |
| Keyboard watcher re-installed | every 10 s (Windows drops slow hooks silently) |
| Update check | lamp: once, 3 s after start; Overview: 3 s after start, then every 30 min |
| Ping (Overview → lamps) | every 5 min (first 10 s after start) and on **Ping now**; answers later than 2 s count as lost; over 500 ms = slow |
| CQ WW status (`PPS1`) | from the master about every 2 s; valid 10 s (`ttl`) |
| BAND VIOLATION (`PPB1`) | N1MM_timer every 2 s; valid `ttl_s` (10 s), then "Band watcher offline" |
| Contest countdown | from 5:00 before the start, every second; READY t-3 s, STEADY t-2 s, GO t-1 s; normal again at t+1 s |
| Callbook lookup | 0.3 s after the call stops changing; 50 ms wait for another lamp's cache; 8 s per source; cache 3 days |
| Callbook sync | once, 8 s after the panel starts; answers at most 300 entries, 50 per second, at most once per 30 s |
| Collect logs | missing pieces asked again after 1.5 s quiet, up to 4 times; a lamp without answer is reported after 20 s |

---

## 10. Where things can break

| Symptom | Likely link | Check |
|---|---|---|
| Lamp never lights | N1MM → lamp (12062) | N1MM *Broadcast Data* → *Radio* ticked, its line must include `127.0.0.1:12062`; band/mode supported |
| Red `⚠ UDP 12062 also used by …` | N1MM → lamp (12062) | another program on the PC listens on the lamp's port and gets N1MM's `127.0.0.1` packets instead – give one of them another port (`--port`) and add it to N1MM's Broadcast Data → Radio line |
| `RUN2: N1MM not reaching here` | N1MM RUN2 → this lamp | the Broadcast Data → Radio line in RUN2's N1MM |
| Other lamps never react to F12 | lamp ↔ lamp (46070) | firewall on the receiving PC (**Options ▾ → Network → Allow PingPong in Windows Firewall…**), same version on all PCs; **Diagnostics** shows what each lamp reports |
| `PC5: no PingPong heard – firewall?` | lamp ↔ lamp (46070) | N1MM data arrives but no other lamp does: this PC's firewall blocks 46070 |
| `RUN2: v1.67 – update it` | – | every lamp compares `<Version>` from the hellos with its own; Overview: **Update all lamps…** |
| F12 does nothing locally | keyboard → lamp | N1MM must be the active window; if N1MM runs as administrator, run PingPong as administrator too |
| A station seen only over a VPN is missing | relay (46070) | **Share my N1MM with other lamps** on on that PC; firewall allows UDP 46070 on that network |
| Colors / F12 block time differ between PCs | master (46070) | only one lamp's title says `MASTER`; all PCs on the same version |
| Red `⚠ TWO MASTERS: …` | master (46070) | only the master sends `<BlockTime>`: if two lamps do, they don't hear each other – check the firewall on both |
| Red `⚠ N1MM master on … and …` | N1MM settings | two N1MMs report `IsNetworkMaster=True` – check N1MM's Network Status |
| Ping-pong lock never locks | 12062 + roles | lock **ON** on the master; a station in **Run** (role RUN) on the same band; check the Role column in the Overview |
| INB stays locked although RUN transmits | 12062 / relay | RUN's messages must be N1MM-started (not paddle/PTT); RUN's data must reach the INB (Diagnostics shows `RUN transmits – slot free`) |
| No update offered | lamp → GitHub | internet access to github.com |
| `REFUSED` in `pingpong_updates.log` | lamp → GitHub | the download didn't match its SHA-256, or no checksum was published – nothing was installed |
| CQ WW corners say "Timer data unavailable" | master → all (`PPS1`) | the master's N1MM sends **Application Info** to `127.0.0.1:12062`; the master reads the right log; firewall 46070 |
| Callbook panel stays on "waiting for a call" | N1MM → lamp (12062) | **External Callsign Lookup** ticked with `127.0.0.1:12062`; type the call and press **Space** |
| Callbook shows `lookup failed` | lamp → internet | the PC reaches qrzcq.com / hamqth.com / qrz.com; logins under **Options ▾ → Callbook** |
