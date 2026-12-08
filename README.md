# PingPong – N1MM Logger+ Lamps

> **Version:** 1.121 · Made by **S55OO** with AI assistance.
> **Download:** [latest release](https://github.com/s55oo/N1MMPingPong/releases/latest) – `n1mm_lamps.exe` (every PC), `pingpong_overview.exe` (master PC) and `PingPong-cheat-sheet.pdf` (print one per position), no Python needed; SHA-256 of each in `SHA256SUMS.txt`.
> **In short:** what PingPong does, on one page – [docs/SUMMARY.md](docs/SUMMARY.md).
> **For operators:** one-page cheat sheet – [docs/CHEATSHEET.md](docs/CHEATSHEET.md) · [printable PDF](docs/PingPong-cheat-sheet.pdf).
> **For the captain (master PC):** one-page quick chart – setup, before / during / after the contest, Overview colors and buttons, quick fixes – [printable PDF](docs/PingPong-captain-chart.pdf).

PingPong shows which computer/station on the network is currently
**transmitting**. It listens to the N1MM Logger+ external UDP broadcast
(XML) on port **12062** and lights a small always-on-top lamp in that
station's color, with the caption of the function key that started the
transmission.

On top of that the lamps talk to each other, so operators can:

- give every PC its **own name and color**, the same on all lamps – one
  lamp is the **master** (it follows N1MM's network master) and hands out
  the automatic colors;
- send an **F12 call** that makes the S&P stations on the same band blink,
  and optionally **block their F-keys** – a call from a **Run** station
  reaches **all** stations on the band, with its own, shorter block time
  (both set on the master);
- send an **urgent call** with **Shift+F2** or **Shift+F4**: every station on the same
  band and mode flashes fast, Run or S&P, while your F2/F4 message is sent;
- use the **ping-pong lock**: RUN and inband stations (INB) on one band
  take turns, like with an interlock box – the role comes from N1MM
  (Run = RUN, S&P = INB), the lock is switched on/off on the master;
- see every station also when N1MM only sends to `127.0.0.1` or the PCs
  are only connected over a VPN such as ZeroTier – each lamp **passes its
  own N1MM's data on** to the other lamps;
- **update** all PCs from GitHub – one click in the Overview – and switch
  back to an older version.

The **Overview** on the master PC shows all stations in one live table
(also as a web page for phones), checks before the contest that every
station is ready, and counts the function keys per station.

All PCs should run the **same PingPong version**.

How the PCs, lamps and N1MM talk to each other – ports, messages, the
F12 call step by step, updates – is described with diagrams in
**[docs/COMMUNICATION.md](docs/COMMUNICATION.md)**.

![PingPong communication overview](docs/communication.svg)

Three tools are provided:

| File | What it is |
|---|---|
| `n1mm_lamps.exe` / `n1mm_lamps.py` | **Lamp** – small window that lights up in the color of the station on transmit |
| `pingpong_overview.exe` / `pingpong_overview.py` | **Overview** – live table of all stations, in a window and as a web page for any browser (for the master PC) |
| `PingPong.bat` / `n1mm_watch.py` | **Watcher** – detailed list of all N1MM packets (debug/analysis, needs Python) |

---

## Screenshot

![PingPong lamp](PingPong.png)

*The master lamp (v1.135, December 2026): **INB1** is transmitting `Cq` on
3547.00 kHz. The top line shows the phone-lamp addresses (LAN and ZeroTier).
At the bottom the [Callbook panel](#callbook-panel-options--callbook): the call
**S53WW** typed in N1MM and looked up `online` in QRZ.com, QRZCQ and HamQTH –
`Robi - 15` (first name, CQ zone) in yellow because two of the three sources
agree.*

---

## 1. N1MM Logger+ setup

1. On each N1MM Logger+ PC: **Config → Configure Ports, Mode Control,
   Winkey, etc… → Broadcast Data** tab. Tick **Radio** (required) and any
   other data you want (Application Info, Contacts, Spots, Score …).
2. In the **Radio** line add **`127.0.0.1:12062`** – the lamp listens on
   **UDP 12062** (since v1.76; before it was 12060). A line takes several
   destinations separated by spaces, so other programs that use N1MM's
   usual 12060 (e.g. **Callbooker**) keep working:

   ```
   127.0.0.1:12060 127.0.0.1:12062
   ```

   For contest status also enable **Application Info** and add
   `127.0.0.1:12062` to that line. Keep existing destinations.

   ![N1MM Configurer – Broadcast Data with the Radio line sending to 12060 and 12062](docs/n1mm-broadcast-data.png)

   That is enough: the lamp on the same PC passes this PC's N1MM data on
   to all other lamps, on **every** network both PCs are on (LAN, Wi-Fi,
   ZeroTier, other VPNs). You can also add your subnet broadcast on 12062
   (e.g. `192.168.178.255:12062`); then lamps on that LAN get it directly,
   which they prefer.
3. **"Broadcast Data" must be enabled on every N1MM PC** (e.g. Run2 too),
   otherwise that PC sends nothing.

If the lamp hears nothing from its own N1MM for 30 s, the line under it
says `no data from this PC's N1MM on UDP 12062 – N1MM Broadcast Data →
Radio must include 127.0.0.1:12062` (and the Overview's ready check shows
`no N1MM data on UDP 12062`).

### Another program on the same port

If two programs on one PC listen on the **same** UDP port, Windows gives
each packet N1MM sends to `127.0.0.1` to **only one** of them – the lamp
then misses this PC's N1MM, and so do all other lamps (the lamp passes
its own N1MM on). That's why the lamp uses its own port 12062. If another
program uses 12062 too, the line under the lamp says, in red,
`⚠ UDP 12062 also used by … – N1MM data may be missing here`.

Fix: give one of them another port and add it to N1MM's Broadcast
Address, e.g. start the lamp with `n1mm_lamps.exe --port 12063` and add
`127.0.0.1:12063`.

What N1MM reports – and therefore what PingPong can show:

- `IsTransmitting` is **True only for transmissions N1MM starts itself**
  (function keys, Enter/Insert messages …). Keying with the microphone
  PTT, a paddle or a footswitch is **not** reported.
- `FunctionKeyCaption` is the label of the key that **started that
  transmission**. A key that sends nothing – an empty message, a single
  space, or only a command such as `{WIPE}` – is never reported.
- Phone mode is reported as `SSB` (or `USB`/`LSB`). `Freq` is in 10 Hz
  units: `Freq=701500` means 7015.00 kHz.

---

## 2. Lamp (n1mm_lamps.exe)

### Behavior

- The lamp lights up **exactly while a station transmits**: on at
  `IsTransmitting=True`, off immediately at `False`. It shows the key
  caption with the `Fx` prefix removed (`F1 CQ` → `CQ`).
- Text color adapts to the lamp color: black on light colors, white on
  dark ones.
- The lamp's top-right corner shows the **frequency of the transmitting
  station in kHz** (e.g. `14025.00 kHz`; also the caller's frequency
  during an F12 call).
- The lamp's top-left corner shows **who is sending on this band right
  now** in **big letters** (e.g. `RUN1`, `INB1`; 16 pt, larger with the
  lamp size), or `F12: <PC>` during an F12 call; empty when idle. The lamp
  is a little taller for it, the message sits a little lower.
- The line under the lamp lists every station with band, mode and role,
  this PC first, e.g. `RUN1 14 CW RUN (me) · INB1 14 CW INB · PC5 7 SSB RUN`.
  Stations not heard for a minute drop off the list.
- While someone transmits it shows **name (hostname) · RUN/INB ·
  transmitting · band mode**, e.g.
  `INB1 (OO840G3) · INB · transmitting · 14 CW`.
- **RUN / INB** is the station's ping-pong role, which always follows
  N1MM's mode: **Run = RUN, S&P = INB**. The hostname is the PC's Windows
  name (shown when it differs from the name).
- The window is always on top. **Only one lamp per PC** can run; starting
  a second one just says PingPong is already running.
- **Options ▾** (top-right) holds all settings, grouped (see **The Options
  menu** below); the **help icon** next to
  it opens this page.
- **Right-click the lamp** also opens the Options menu.

### The Options menu

**Options ▾** (top right, or right-click the lamp) – the things you use
most at the top, the rest in five groups:

```
INB1 · role INB · UDP 12062 · v1.99        (who and what this lamp is)
My name…  /  My color…
Display ▸              Compact mode (Shift+F) · lamp size · night mode
Calls and keys ▸       F12 call on (also Shift/Ctrl+F2/F4) · block my F-keys · sound
Ping-pong and F12 times ▸
                       on the master: ping-pong lock, release time,
                       F12 call time S&P / Run (for all PCs);
                       elsewhere: the master's values, greyed · my role
Phone lamp QR code…
Open PingPong Overview…                    (master only)
Network ▸              share my N1MM · Windows Firewall · network password
Updates ▸              check now · switch version · revert ·
                       check at startup · install automatically
Diagnostics (log to file)
```

The group names show a warning when needed, e.g. `Network ⚠ firewall`
when the firewall rule is missing, or `Network (password ON)`.

### Compact mode (Shift+F)

Click the lamp and press **Shift+F** – or tick **Options ▾ → Display → Compact
mode** – and the title bar, the top row and the
gray margins disappear – only the lamp is left, same size and place. The
status line moves onto the lamp's bottom edge (the sender's name and the
frequency are on the lamp anyway), so no information is lost.

- **Drag the lamp** with the mouse to move it.
- **Right-click** for the Options menu; a plain click still silences an
  F12 call.
- **Shift+F** again (or untick **Compact mode** in the right-click menu)
  brings back the normal window.
- The lamp **remembers its place and mode**: after a restart or update it
  comes back where it was, compact or not. If that place is no longer on
  a screen (e.g. a monitor was unplugged), it opens at the default place.

### Lamp size and night mode (Options ▾ → Display)

- **Lamp size: normal / large / extra large** – the lamp, its texts and
  the line under it grow (×1.4 / ×1.8), e.g. for an operator sitting
  further from the screen. Saved per PC.
- **Night mode (dim lamp colors)** – every lamp color at about half
  brightness, so a blinking or flashing lamp doesn't dazzle at night.
  Saved per PC.

### Phone lamp (TCP 8047)

Every lamp also serves **itself as a web page** for a phone or tablet:
`http://<this PC>:8047`. The phone shows the same big lamp as the PC –
color, message, who sends, frequency, the F12 call border – plus one tile
per band with who is transmitting there (in their color) and the stations
on it; this PC's band is outlined. Read only: nothing can be changed from
the phone. It refreshes about 3 times a second and says
`connection to the lamp lost` if the PC is gone.

![Phone lamp](docs/phone-lamp.png)

*RUN1's lamp on an iPhone over ZeroTier (`10.147.17.61:8047`): RUN1 is sending
`S55OO` on 7032.95 kHz; the 7 MHz CW tile lists INB1, INB2 and RUN1.*

The **addresses** are shown in the lamp's top line, left of **Options ▾**:
`192.168.1.20:8047 · 10.147.17.3:8047` – the LAN address and, if this PC
is on **ZeroTier**, its ZeroTier address too (otherwise only the LAN one).
**Options ▾ → Phone lamp QR code…** shows a **QR code** for each address –
scan it with the phone's camera and the page opens, no typing. The menu
item shows the addresses as well; it is greyed out when the phone lamp is
off or its port is busy.

![Phone lamp QR code (example addresses)](docs/phone-qr.png) Click it to open
the page in this PC's browser. Other devices need the firewall rule:
**Options ▾ → Network → Allow PingPong in Windows Firewall…** (adds TCP 8047). If
another program already uses 8047, the line says `phone lamp: TCP 8047
busy`; start the lamp with `--phone-port <n>` (or `0` = off).

### Band + mode group

A lamp shows **only transmissions on the same band and mode as its own
PC's N1MM**, so separate radios never clash:

- Bands: **1.8, 3.5, 7, 14, 21, 28** MHz
- Modes: **CW, RTTY, SSB** (`SSB`, `USB` and `LSB` all count as SSB; `RTTY-R` counts as RTTY)

Example: PC1, PC2, PC3 on 14 MHz CW share one lamp picture; PC4 on 7 MHz
CW is never shown on their lamps, and vice versa. The group follows this
PC automatically when it changes band or mode. Stations outside these
bands/modes are never shown.

### My name (Options ▾ → My name…)

Give this PC a short name, e.g. `RUN1` or `RUN2` (max 12 characters).

- The name is sent to all lamps, like the color: **every lamp shows
  `RUN1` instead of the N1MM computer name** – in the lamp corner, the
  line under the lamp and for F12 calls.
- A name already used by another PC is refused.
- Empty = use the N1MM computer name again. Saved per PC in
  `pingpong.ini`.

### My color (Options ▾ → My color…)

Each PC chooses the color of **its own station on every lamp**.

- Click one of the 10 palette colors, or **More colors…** for the Windows
  color picker.
- Colors already chosen by other PCs are greyed out and show that PC's
  name; a custom color **too similar** to another PC's color is refused.
- The choice is sent to all lamps and overrides everything else.
- If two PCs still end up with the same color (one was offline when the
  other chose), the PC that chose it **first** keeps it; the other uses
  an automatic color and shows `color <color> is taken (<PC>)`.
- **Automatic** removes the choice. Stations without a chosen color get
  their color from the **master** (see below), so it is the same on every
  lamp: red, orange, light blue, light green, purple, cyan, gold, pink,
  brown, lime green – never a color another PC has chosen.

### Master (follows N1MM)

One lamp is the **master**: it hands out the automatic colors for all
stations, and every other lamp uses its list.

- The master is the PC whose **N1MM is the network master**. Each lamp
  reads `IsNetworkMaster` from its own PC's N1MM settings
  (`Documents\N1MM Logger+\N1MM Logger.ini`) every few seconds. Switch the
  master in N1MM's Network Status window and PingPong follows.
- If no N1MM reports a master (N1MM not networked), the **lamp started
  first** is master.
- Colors are **sticky**: a station keeps its color while it is there,
  also when the master changes.
- The **title bar** shows the lamp's N1MM port before the version: the
  master's lamp says `PingPong - MASTER UDP 12062 v1.99`
  (the others just `PingPong UDP 12062 v1.99`), and the line under the lamp marks
  it: `RUN1 7 CW RUN (me, master)` or `OO840G3 7 CW RUN (master)`.
- The master also decides for every lamp: both **F12 block times** and
  **ping-pong lock on/off** (see below).
- **Two-master warning** – the line under the lamp turns **red**:

  | Warning | Meaning |
  |---|---|
  | `⚠ TWO MASTERS: RUN1, RUN2 – …` | two lamps both act as master: they don't hear each other (one-way firewall – **Allow PingPong in Windows Firewall…** on both), or one runs an old version. Colors and block times can differ until it's fixed. |
  | `⚠ N1MM master on RUN1 and RUN2 – …` | two N1MMs say they are network master. PingPong still picks one, but check N1MM's **Network Status** window. |

### F12 call (Options ▾ → Calls and keys → F12 call on)

Warn the other operators on your band without transmitting.

- Turn the option on on **every PC that may call** (saved per PC).
- Press **F12 while N1MM is the active window** → your call is **on**:
  your lamp gets a wide **blinking border** in your color and counts
  down: `F12 · 18 s` on the lamp, `F12 call ON (14 MHz, S&P stations) ·
  18 s left – F12 = off` on the line under it.
- **Who is called depends on your mode when you press F12:**

  | You are in | Called on your band | Call lasts |
  |---|---|---|
  | **S&P** | only the **S&P** stations | **S&P call** block time (default 30 s) |
  | **Run** | **all** other stations, Run and S&P | **Run call** block time (default 5 s) |

- Each called PC **blinks** in your color with `F12 · <your station> · 18 s`
  (counting down to the end of the call), framed by a wide border in your
  color. PCs on another band are not affected.
- Press **F12 again** → the call is off everywhere. It also ends when
  your lamp closes; on a receiving PC it ends when that PC changes band,
  or (for an S&P call) goes to Run.
- The receiving PC also gives a short **double beep** when the call starts
  (once per call; **Options ▾ → Calls and keys → Sound (F12 calls)**, on by default).
- On a blinking lamp, **click the lamp** to silence that call there
  (`click = silence`). A new F12 call blinks again.
- **S&P stations can't answer a call with their own.** While another PC's
  call runs on your band and you are in **S&P**, F12 on your PC is
  **ignored** (also if you silenced that call): the lamp shows
  `BLOCKED · F12` or `F12 busy · RUN1`, the line under it
  `F12 ignored – RUN1 is calling on 14 MHz`. Once that call ends, F12
  works again. A station in **Run** can always press F12, and ending
  your own call with F12 always works.
- N1MM still gets F12 (PingPong only watches it). Tip: give F12 a message
  that sends nothing, e.g. `F12 NULL, ` (a single space), so N1MM ignores
  it. F12 in other programs is ignored by PingPong.
- Real transmissions on the band still take priority on the lamp.

### Urgent call (Shift+F2 / Shift+F4)

For when everybody on the band must look **now**.

- Works on PCs with **F12 call** turned on in Options.
- Press **Shift+F2 or Shift+F4 while N1MM is the active window** → urgent call **on**.
  N1MM still gets the key and fires **F2 or F4 at the same time**, as usual.
- **Every** other PingPong PC on the **same band and mode**, Run or S&P,
  **flashes fast**: the lamp and its border swap between your color and
  white, and it shows **your name and the F2/F4 message**, e.g. `RUN1 · QRL?`
  (`RUN1 · MSG` until the caption arrives; no sound). It takes over the
  lamp, even over a transmission or an F12 call. The line under it says
  `URGENT call from RUN1 · 14 CW · while it transmits · click = silence`.
- It lasts **exactly while your F2/F4 message is being sent**: it ends as
  soon as N1MM stops transmitting (message done, or Esc). If N1MM starts
  no transmission within **3 s** (e.g. the key has no message), it ends by
  itself. There is no other time limit.
- Your own lamp's border flashes fast meanwhile.
- Pressing **Shift+F2** or **Shift+F4** again starts a new urgent call with that message.
- A **click on a flashing lamp** silences it on that PC.
- It does **not** block any keys. While your own F-keys are blocked (F12
  call or ping-pong lock), the urgent call still goes out, but N1MM
  doesn't get F2/F4.

### Priority call (Ctrl+F2 / Ctrl+F4)

The strongest call: **your F2/F4 goes out alone** on your band and mode.

- Press **Ctrl+F2** or **Ctrl+F4** in N1MM. N1MM does not get the Ctrl key
  combination – PingPong takes it.
- Every station on the **same band and mode** that is **transmitting**
  gets an **Esc** in N1MM from its own lamp: its CW, voice or RTTY
  message stops at once. Their **F1–F11, Enter and Insert are held**
  until your message has been sent (Esc and F12 always work).
- About half a second later (once you let go of Ctrl) your lamp presses
  **F2 / F4** in N1MM for you, and it is sent.
- All those lamps **flash exactly like an urgent call** – your color /
  white, your name and the message (`RUN1 · QRL?`), with
  `PRIORITY: RUN1` in the corner and `PRIORITY call from RUN1 – your
  transmission was stopped – keys held until it is sent` under it. Your
  own lamp shows `PRIORITY`.
- It ends when your F2/F4 message has been sent; the keys are free again
  (at the latest after 30 s).
- Like Shift+F2/F4 it needs **F12 call** switched on (Options ▾ → Calls and keys), and it
  works only while N1MM is the active window. Other bands and modes are
  never touched. Logged in the Overview as `priority call`.
- The Esc reaches only PCs with lamps v1.93 or newer; older lamps just
  flash.

### Block my F-keys (Options ▾ → Calls and keys → Block my F-keys…)

Turn this on on the PCs that should be **stopped** during a call (saved
per PC, off by default).

- While this PC's lamp blinks for an F12 call, N1MM's function keys
  **F1–F11** are swallowed. The lamp shows `BLOCKED · F1` when a key is
  stopped, the line under it `RUN1 calls (F12) · 14 MHz · 15 s left ·
  F-keys blocked`, and lamp and border **swap colors** back and forth.
- **Esc**, Enter, letters, F12 and Alt combinations always work;
  Shift+F2 / Shift+F4 still start an urgent call.
- A **Run call** also blocks Run stations – tick this option on the Run
  PCs too if they should be stopped.
- The block ends when the caller presses F12 again, when you click the
  lamp, change band or (S&P call) go to Run – and **by itself after the
  F12 block time**: then the whole call ends (blinking stops on all PCs,
  and the calling PC's call switches itself off).
- **Two F12 block times**, set **on the master only** (**1–30 s** each):
  **Options ▾ → Ping-pong and F12 times → F12 call time, S&P…** (default
  **30 s**) and **… → F12 call time, Run…** (default **5 s**). The values
  go to all lamps at once; on other PCs the menu shows them greyed out,
  e.g. `F12 block time: S&P call 30 s, Run call 5 s (set on master RUN1)`.
  A new master keeps the current values.
- Only while N1MM is the active window. It does **not** stop mouse clicks
  on N1MM's buttons, microphone PTT, paddle or footswitch – it guards
  against accidental key presses, it is not a hardware interlock.

### Ping-pong lock

For the "ping-pong mode" of a multi-op station: one **RUN** station and
inband stations (**INB1**, **INB2** …) on the same band take turns – RUN
transmits, and in RUN's listening gap one inband station transmits. The
lock does in software what an interlock box does for this rule. N1MM
still prevents two real transmissions at the same time; PingPong adds the
alternation.

**The role always comes from N1MM** on each PC – **Run = RUN,
S&P = INB** – and changes the moment the operator switches mode in N1MM.
Nothing to set; **Options ▾ → Ping-pong and F12 times** only shows the current role.

**On or off for everybody – on the master:** **Options ▾ → Ping-pong and F12 times → Ping-pong lock
(RUN first, inband stations take turns) – for all PCs** (on by default).
Untick it on the master and **nobody is locked** – every station may
transmit without priority; the value reaches all lamps at once. Other
PCs show it greyed out (`Ping-pong lock: OFF – everybody may transmit
(set on master RUN1)`). The same switch is in the **Overview** on the
master PC: the button **Ping-pong lock: ON** (green) / **OFF** – one click
switches it, the master's lamp passes it on to every lamp. A new master
keeps the current setting.

| Role | Behavior |
|---|---|
| **off** | N1MM's Run/S&P not known yet (e.g. just started): no lock. |
| **RUN** | Never locked. Every RUN transmission opens a new period for the inband stations. |
| **INB** | After RUN has transmitted, **the first INB that transmits takes the slot**; every other INB on that band is **locked until RUN transmits again**. The INB holding the slot may keep transmitting in it. |

- While locked, the INB's **F1–F11, Enter and Insert** are swallowed (Esc,
  letters, F12 and Alt combinations always work). The lamp shows who holds
  the slot and the seconds until the lock releases itself, e.g.
  `WAIT · INB1 · 32 s` (`BLOCKED · F1` when a key is stopped); the line
  under it says `slot taken by INB1 – wait for RUN (free in 32 s at the
  latest)`. RUN transmitting frees it earlier.
- **Several RUN stations** (e.g. a second RUN in Run mode): they are
  treated exactly the same. None of them is ever
  locked, and a transmission from **any** RUN on the band frees the slot.
- The lock applies only on the **same band**, only when a station in
  **Run** (role RUN) is on that band, and only while the lock is **ON** on
  the master. It releases itself if RUN stays silent for the **release
  time** – set on the master: **Options ▾ → Ping-pong and F12 times → Ping-pong release time…**,
  **0–40 s** (default **40 s**; **0** = never by time, only a RUN
  transmission frees the slot). The value reaches all lamps at once;
  other PCs show it greyed out, the Overview in its top line
  (`ping-pong lock: ON (release 40 s)`). With 0 the locked lamp shows
  `WAIT · INB1` without a countdown.
- **GO:** when RUN's transmission ends and the slot is free, every inband
  lamp shows a white **GO** on the grey idle lamp for 3 s – the moment to transmit. It
  disappears as soon as an inband station takes the slot (the others then
  show `WAIT`). GO is visual only, without sound.
- **No RUN on the band:** an inband lamp says
  `no RUN on 7 MHz – lock off` (and the Overview's ready check
  shows it in red) – e.g. when the run station is in S&P by mistake.
- RUN's transmissions must be started by N1MM (F-keys, Enter/Insert) –
  a CQ keyed by paddle or PTT is not reported, so it does not free the
  slot (the release time still does, unless it is set to 0).
- Like the F-key block, it only stops key presses in N1MM (not mouse
  clicks, PTT or paddle).
- How it works step by step: [docs/COMMUNICATION.md](docs/COMMUNICATION.md#5-ping-pong-lock).

### Callbook panel (Options ▾ → Callbook)

Callbooker's lookups inside the lamp – **off by default**, switched on per PC
with **Options ▾ → Callbook → Show the callbook panel**.

![Callbook panel under the lamp: INB1 sends CQ; S53WW looked up online, QRZ and two more sources asked, two agree](docs/callbook-panel.png)

*On the station, 8 Dec 2026 (v1.135): INB1 transmits `Cq` on the lamp; under it the
Callbook panel for S53WW – `Robi - 15` (first name, CQ zone; no state for a
non-US call), **yellow** because two of the three sources agree;
`S53WW · online · QRZ / QRZCQ / HamQTH` = looked up on the internet in those
three sources.* A panel at the bottom
of the lamp looks up the call you type in N1MM and press **Space** on, in
**QRZCQ, HamQTH and QRZ.com in parallel**, and shows every source's answer
side by side, like [Callbooker](https://github.com/s55oo/N1MM_callbook):

- `Dave - MA/5` – all sources agree (light green for three, yellow for two);
  `Dave - MA/5 MA/4 MA/5` – they differ, so you see it and pick the right one.
- HF: first name + US state / CQ zone (no state for DX). Above 30 MHz: the locator.
- `…` a source is still being asked, `·` it had no data. The small line under it
  shows the call, where the answer came from (`local` cache, `LAN` = another
  lamp, `online`) and the sources asked.
- **Sources asked:** QRZCQ and HamQTH always; QRZ.com too with a QRZ login, or
  above 30 MHz (its public page has the locator). They can't be switched off one
  by one yet.
- **When only one source answers** (a site is down, slow or doesn't know the
  call), the panel still shows it, e.g. `Dave - MA/5 ·` – in **white**, because
  there is nothing to compare it with. Each source has 8 s; answers appear as
  they arrive, so one slow site never holds back the others.

**What N1MM must send:** *Broadcast Data → External Callsign Lookup* to
`127.0.0.1:12062` – the lamp's own port, so no extra port and no clash with other
programs.

**Logins (optional):** *Callbook → QRZ.com login…* (paid XML subscription; without
it QRZ is only used above 30 MHz for the locator) and *HamQTH login…* (free
account; without it the public page is used). They are stored in plain text in
`pingpong.ini` on that PC – keep that file private (it already holds the network
key).

**Shared cache:** results are kept 3 days in `pingpong_callbook_cache.json` and
shared between the lamps over PingPong's own signed network (UDP 46070): a call
one position already looked up comes from the other lamp (`LAN`) instead of the
internet. At start a lamp asks the others for their newest 300 calls, sent
slowly so the live radio data always comes first. Older lamps ignore these
messages. Lookups run in the background and never delay the lamp.

### Contest start countdown (master: Options ▾ → Ping-pong and F12 times → Contest start countdown…)

Set the contest start once on the **master** lamp, in **UTC** (`YYYY-MM-DD HH:MM`;
the dialog suggests the next Saturday 00:00 UTC; empty = off). The master sends
it to every lamp. From 5 minutes before the start every **idle** lamp counts
down every second in big text – **5:00, 4:59 … 1:01**, then the last minute
as **60, 59 … 4** (white, yellow for the last 10 seconds) – then
**READY / STEADY / GO**, and is back to normal one second after the start.

- A **transmission always shows instead** – the lamp shows the station and its
  message as usual; so does any other lamp state (ping-pong WAIT, F12 call …).
- The **Overview** shows the same count in a big line under its buttons
  ("Contest starts in 4:59" … "Contest starts in 42 s", then READY / STEADY /
  GO). It is **on by default**;
  **Settings ▾ → Contest start countdown** switches it off (and shows the start
  time set on the master).
- Each PC counts with its own clock, so keep the PC clocks synchronised.

### Updates and switching back (Options ▾ → Updates)

| Item | What it does |
|---|---|
| **Check for updates** | Looks for a newer release on GitHub and offers to install it. |
| **Switch version…** | Install any released version, newer or older. |
| **Revert to previous version (vX)** | Back to the version you had before the last switch, no download. Use it if a new version has a bug. |
| **Check for updates at startup** | On by default; checks ~3 s after the lamp starts. |
| **Install updates automatically** | Off by default (you are asked). When on, a newer release found at startup installs without asking. |

The new exe is downloaded next to the current one and checked against the
release's **SHA-256** checksum – GitHub's own record of the file and the
release's `SHA256SUMS.txt`; if either doesn't match (or the two disagree)
nothing is installed. **A checksum is required:** if neither can be read, the
update is refused too (an unchecked file is never run). Every download is noted
in `pingpong_updates.log` next to the exe – the version, `SHA-256 OK` with the
hash and where it was checked, or `REFUSED` and why. The running exe is renamed to
`n1mm_lamps.v<old version>.exe` (the backup for **Revert**; only one is
kept), the new one takes its place and the lamp restarts. `lamps.cfg` and
`pingpong.ini` are kept.

- Updates work in the **exe** only, not when running `n1mm_lamps.py`.
- Updates are checked only at startup – the lamp never restarts on its
  own while you operate. **Update all lamps…** in the Overview on the
  master PC updates every lamp at once (no question on the PCs; lamps
  from v1.60).
- Only the **last three versions** are kept on GitHub, so **Switch
  version…** lists just those. The backup of the version you had before is
  kept next to the exe (e.g. `n1mm_lamps.v1.67.exe`); double-click it to
  run it without installing.
- Without internet access the check is silently skipped.

### Windows Firewall (Options ▾ → Network → Allow PingPong in Windows Firewall…)

Adds an inbound rule `PingPong lamps UDP` for UDP **12062** (N1MM data) and **46070**,
and `PingPong phone lamp TCP` for TCP **8047** (phone lamp), on private and
domain networks. Windows asks for administrator rights
(UAC); an older rule with the same name is replaced. Do it once per PC,
if the lamp says `no PingPong heard – firewall?`. The lamp checks at start
whether its rules are there: then the menu item reads **Windows Firewall:
PingPong allowed ✔** (click it to add the rules again, e.g. after a port
change), and a PC that is not heard is reported as
`no PingPong heard – check that PC's lamp and firewall` instead.

### Network password (Options ▾ → Network → Network password…)

By default every PingPong PC trusts any message on UDP 46070, so any
device on the same LAN or ZeroTier network could pretend to be a lamp or
the master (fake F12 calls, ping-pong lock off, **stop all lamps**). With a
**network password** that can't happen:

- Set it **once on the master's lamp** (Options ▾ → Network → **Network
  password…**, typed twice). The Overview on the master PC takes it from
  the lamp by itself (or set it there: **Settings ▾ → Network password…**).
- **The other lamps ask for it themselves:** a lamp that hears protected
  messages it can't read shows a red line
  `🔒 this PingPong network has a password – click here to enter it (RUN1)`.
  Click it, type the password once – the lamp checks it at once against a
  message just received from the master (`Wrong password – try again`) and
  saves it. Right after a lamp starts the question pops up by itself;
  later it never does (no window jumps in front of N1MM during a QSO) –
  then only the red line. The same happens when the password is changed
  on the master. The password itself never goes over the network – each
  PC has it typed in once.
- **Switching it off again:** remove it on the master's lamp (Options ▾ →
  Network → Network password…, leave it empty). The other lamps notice that the
  others now send without a password and none with one, and show
  `🔓 the PingPong network no longer uses a password (RUN1) – click here
  to remove it here too`. Click → **Yes** removes it on that PC (after a
  restart this is asked by itself). As long as any other lamp still
  signs, nothing is offered – a single PC without the password just shows
  `… no network password – ignored`.
- Every hello, relay, command and ping answer then carries a time stamp
  and an **HMAC-SHA256** signature. Messages without it, with a different
  password, changed on the way, or **older than 5 minutes** (a recorded
  command played back later) are ignored. The PC clocks must agree within
  5 minutes (NTP).
- Only a key made from the password is stored (`pingpong.ini`, section
  `[network]`), never the password itself.
- The lamp and the Overview say what they ignore, in red, with the
  station's name: `INB2 (10.0.0.5): no network password – ignored`,
  `… wrong time (check the PC clock) – ignored`. A lamp **without** a
  password still hears a protected group and says
  `other lamps use a network password – set it…`.
- Empty password = off (the default) – exactly as before; lamps older
  than v1.91 only work together with lamps that have no password.
- Not covered (read-only, nothing can be changed there): the Overview's
  web page (TCP 8046) and the phone lamp (TCP 8047). N1MM's own data on
  12062 stays local to each PC.

Also keep a **ZeroTier network Private** (members approved by hand) and
use **two-factor login on the GitHub account** that publishes the
releases.

### Diagnostics (Options ▾ → Diagnostics (log to file))

Writes what the lamp sees to `pingpong_test.log` next to the exe – use it
when something doesn't work as expected. It changes nothing on the lamp.

- every `RadioInfo` packet – from this PC's N1MM and from other PCs,
  marked `(direct)` or `(relayed)` (time, station, key caption, transmit
  state, frequency, mode, Run);
- the state every other PingPong PC reports (band, Run/S&P, F12 call and
  block options, calls it sees, whether its F-keys are blocked, **which
  stations it sees**, whether it shares its N1MM);
- F12 presses, urgent calls, blocked keys and keyboard-watcher events;
- ping-pong events (`slot taken by INB1`, `RUN transmits – slot free`,
  `lock ON/off`, role changes) and commands from the Overview;
- the **full text** of this PC's N1MM packets (`XML: …` lines; RadioInfo
  only when something besides transmit state/key changed; spots skipped)
  – for finding out which fields N1MM sends.

Unexpected errors are always written to `pingpong_error.log` next to the
exe – send that file if something stops working. The lamp keeps running:
an error never stops its display or its messages to the other lamps.

Always off after a restart, so the log only grows while you diagnose.
Delete the file any time.

- **Header with date and time:** `=== diagnostics ON · 2026-11-15 13:36:55 · PingPong v… ===` (also OFF).
- **DIAG mark:** a red `DIAG` label in the lamp's top bar while Diagnostics is on.
- **Size limit:** a log bigger than 5 MB is rotated when Diagnostics is switched on (and while it runs):
  `pingpong_test.log` → `.1` → `.2` → `.3` (the oldest is deleted).
- **From the Overview** (master PC only), **Settings ▾**: *Diagnostics ON on all lamps* (the menu shows
  how many lamps have it on), *Diagnostics OFF…* and *Collect diagnostics logs from all lamps*: every lamp
  sends the newest ~600 KB of its log (compressed, signed with the network password) and the Overview saves
  each one as `logs\<name>_<date>_<time>.log` next to its exe (the event log notes it).
  Pieces lost on the network are asked for again (up to 4 times). The event log has one line per lamp:
  *diagnostics log received*, *no diagnostics log on that PC*, *diagnostics log incomplete* (n of m pieces
  arrived) or *no diagnostics log received* (no answer within 20 s) – a log never goes missing silently.

### Command line (optional)

```bat
n1mm_lamps.exe [--port 12062] [--stale 15.0] [--config lamps.cfg]
               [--discovery-port 46070] [--no-discovery] [--phone-port 8047]
```

- `--port` – UDP port for this PC's N1MM data (default 12062; N1MM's
  Broadcast Data → Radio line must include `127.0.0.1:<port>`).
- `--stale` – safety fallback in seconds: if the transmitting radio
  sends no valid RadioInfo for this long, the lamp turns off (default 15.0).
  N1MM refreshes each radio every 10 seconds; the default allows 5 seconds
  of delivery jitter. Updates from the other SO2R radio do not extend TX.
  Explicit RX status still clears the lamp immediately. A shorter override
  can make a long transmission disappear between periodic updates.
- `--config` – path to `lamps.cfg` (default: next to the exe).
- `--discovery-port` – port the lamps use to talk to each other
  (default 46070, `0` = off). Must be the same on all PCs.
- `--no-discovery` – no lamp-to-lamp messages (no colors, F12 call or
  network notes).
- `--phone-port` – TCP port of the phone lamp page (default 8047, `0` = off).

### How the lamps find each other and share N1MM data

- Every lamp sends a small `PingPongHello` message every 3 s (at once
  after an F12 press) as a broadcast on every network adapter of the PC –
  LAN, Wi-Fi, VPN – on UDP port **46070**. This port is separate from
  N1MM's ports on purpose: N1MM must never receive these messages.
- The lamp reads all of the PC's IPv4 addresses directly from Windows and
  re-checks them every 30 s, so it always recognises its **own** N1MM
  station (also when N1MM sends to `127.0.0.1`).
- **Sharing N1MM data:** each lamp forwards its **own** N1MM's
  `RadioInfo` to the other lamps on port 46070, on every network. So a
  station is seen even if its N1MM only sends to `127.0.0.1`, or to a LAN
  the other PC isn't on (e.g. over ZeroTier). If N1MM's own broadcast also
  arrives, the lamp uses that and ignores the forwarded copy; every PC
  appears once. **Options ▾ → Network → Share my N1MM with other lamps** (on by
  default).
- A PC running PingPong whose N1MM traffic doesn't arrive is listed under
  the lamp:

  | Note | Meaning |
  |---|---|
  | `RUN2: N1MM not reaching here` | N1MM runs on RUN2 but its data doesn't reach this PC – check that **Share my N1MM with other lamps** is on on RUN2 and RUN2's lamp is up to date, or check the **Broadcast Data → Radio** line in RUN2's N1MM |
  | `RUN2: no N1MM` | PingPong runs on RUN2, but its N1MM isn't broadcasting |
  | `RUN2: v1.67 – update it` | RUN2 runs an older PingPong – update it (Overview: **Update all lamps…**) |
  | `RUN2: v1.77 – update this PC` | RUN2 is newer than this lamp – update this PC |
  | `PC5: no PingPong lamp there` | N1MM on PC5 is heard, but no lamp runs there (other lamps are heard fine) |
  | `PC5: no PingPong heard – firewall?` | N1MM data arrives, but **no** other lamp is heard at all – this PC's firewall probably blocks UDP 46070. Use **Options ▾ → Network → Allow PingPong in Windows Firewall…** |

  The last two notes appear only 30 s after the lamp started.

> **Note – which VPN for remote PCs.** PingPong finds the other lamps by
> **UDP broadcast**, so a VPN must pass broadcasts:
>
> - **ZeroTier** – works (virtual Ethernet).
> - **OpenVPN in TAP mode** – works. Server: `dev tap` and
>   `client-to-client`; best **bridged to the station LAN**
>   (`server-bridge`), otherwise (separate subnet, `server … ` with
>   `dev tap`) **every** PingPong PC must join the VPN. Clients: `dev tap`,
>   the OpenVPN **community client** (OpenVPN GUI 2.6) with the
>   **TAP-Windows6** driver – OpenVPN Connect and the DCO driver are TUN
>   only.
> - **OpenVPN in TUN mode, WireGuard, Tailscale** – **don't work**: they
>   carry no broadcasts, so lamps across the VPN don't see each other.
>
> Whichever VPN: set its network adapter to **Private** in Windows, or the
> PingPong firewall rules (Private and Domain only) don't apply. Check it
> in the Overview: the remote PCs appear and their **Ping** column shows
> times.

### lamps.cfg (optional)

Not needed – stations are detected automatically. To give stations fixed
labels/colors, put a `lamps.cfg` next to the exe with one line per station
(see `lamps.example.cfg`):

```
IP,label,color
192.168.178.55,PC1,red
192.168.178.56,Run2,orange
```

Lines starting with `#` are skipped. The lamp never writes this file
(automatic colors come from the master). A color in the file is used only
for a station whose PC runs no lamp and isn't in the master's list yet;
**My color…** always wins.

### Settings file: pingpong.ini

Written next to the exe when you change something in **Options**; one per
PC, kept by updates.

| Section | Keys |
|---|---|
| `[update]` | `check_at_startup`, `install_automatically`, `f12_call`, `block_keys`, `call_sound`, `share_n1mm` |
| `[station]` | `alias` (My name), `color`, `color_time` (when the color was chosen – the earliest choice wins a conflict), (an old `role` entry is ignored – the role comes from N1MM) |
| `[network]` | `block_time`, `block_time_run` – F12 block times (S&P call, Run call); `pingpong` – ping-pong lock yes/no; `pp_limit` – ping-pong release time (0–40 s); all last received from the master |
| `[window]` | `x`, `y`, `compact` – where the lamp was and whether it was in compact mode; `size` (normal / large / xlarge), `night` (yes/no) |
| `[n1mm]` | optional `ini` – path of N1MM's settings file, if it isn't in the usual `Documents\N1MM Logger+` folder |
| `[callbook]` | `enabled` (yes/no), `qrz_username`, `qrz_password`, `hamqth_username`, `hamqth_password` – the Callbook panel; the passwords are in plain text, keep the file private |
| `[contest]` | `countdown_start_utc` – contest start for the countdown (`YYYY-MM-DD HH:MM`, UTC; last received from the master); optional `database_folder` |

---

### BAND VIOLATION (from N1MM_timer)

PingPong calculates [CQ WW band status and warnings](#contest-activity-and-cq-ww-band-status-on-the-lamp)
inside the master lamp. For stations using the optional legacy N1MM_timer feed,
PingPong also displays that feed on the lamps, in the Overview and on its web page.

> **Status (3 Dec 2026): N1MM_timer is no longer used at our station.** Since v1.119 the master lamp
> reads the N1MM log itself and covers everything we used N1MM_timer for in CQ WW CW / SSB
> (countdowns, band-change counts, warnings, the red frame). So N1MM_timer is not started any more,
> and `127.0.0.1:12063` is not needed in N1MM's Broadcast Data. **Kept, not removed:** this receiver
> on 46071 stays in the lamp (idle while nothing sends to it), and the
> [N1MM_timer](https://github.com/s55oo/N1MM_timer) repository stays – it is the only tool with the
> CQ WW RTTY and CQ WPX band-change rules and can check a finished log or Cabrillo file. PingPong's
> own checks cover **CQ WW CW and SSB only**; other contests have their own rules, which neither
> tool covers.

- **Red footer `BAND VIOLATION: <text>`**, plus `(+N more)` when there are more, and `· YOUR STATION`
  on the lamp whose N1MM StationName logged one of them. This footer is silent.
- **Grey `Band watcher offline`**: N1MM_timer was heard before but sent nothing for longer than its
  `ttl_s` (10 s). Nothing is shown if N1MM_timer never ran.
- The footer clears when N1MM_timer reports `ok` (a violation acknowledged in N1MM_timer leaves its list).
- **Advisory only**: it never changes the ping-pong lock, F-key blocking, radios or N1MM.

How it travels: N1MM_timer → **UDP 127.0.0.1:46071** (loopback only, no password) → the master's lamp →
every lamp and the Overview over the signed lamp network (UDP 46070, network password as for all
messages). Lamps and the Overview accept it **only from the master PC**; a message from a lamp that is
not the master is ignored. Port 46071 needs no firewall rule (it never leaves the PC). Other port:
`[band_alert] port = …` in `pingpong.ini` next to the lamp (`0` switches the receiver off).
Older lamps ignore the message. Test without N1MM_timer: `python tools/send_band_alert.py` on the
master PC (a test violation for 12 s, then `ok`; `--stop` to see the offline state).

### Two PCs on one shared radio (echo filter)

If the N1MMs of two PCs share **one** radio (e.g. through a CAT translator
such as vRadio), the N1MM of one PC may report `IsTransmitting=True` right
after the other PC's transmission **without a caption** – an echo of the
shared radio. Real captures (S51CAB, 15 Nov 2026) show it: the PC that really
keys always reports its transmission with the caption of the key
(`F4 S51CAB`). PingPong uses only N1MM's `RadioInfo` for this, nothing from
vRadio:

- a TX packet **without caption** right after the other PC's captioned TX (or
  while it still transmits) on the same band and mode is **ignored** – the lamp
  does not show it and the ping-pong lock does not count it;
- a TX packet without caption right after the **same** PC's own captioned TX
  (within 1.5 s; after its end only 0.3 s) is the same message going on – its caption is used again;
- the other PC counts as "still transmitting" only while its packets keep coming: after **3 s** without any
  packet from it, a TX packet without caption is shown again. So a lost "TX off" packet (UDP) cannot hide
  this PC for long. (The display timeout `--stale`, 15 s, is separate and unchanged.)
- everything else is left as N1MM reports it. Nothing to set.
- the filter acts for all PCs on the same band and mode (it cannot know which PCs share a radio). Known limit:
  with two radios, a TX packet without caption from one PC is not shown while the other transmits – see the
  status file for the details and a possible setting.

On the logged session this took RUN2 from 99 transmissions shown without a
message to 6. Status and history: [docs/STATUS-shared-radio.md](docs/STATUS-shared-radio.md).

With **Diagnostics** on, `pingpong_test.log` shows each raw N1MM `RadioInfo` line followed by a `PP` line
(what PingPong decided: TX flag and message used, echo ignored / caption carried over) and a `PP  LAMP shows`
line whenever the lamp display changes - so N1MM's packets and PingPong's output can be compared directly.
The Overview switches Diagnostics on or off on every lamp: **Settings ▾ → Diagnostics ON / OFF on all lamps** (master PC only).

### SO2R radio selection

PingPong keeps separate status for `RadioNr` 1 and 2 under one PC identity
and color. An idle radio's packet cannot clear the other radio's TX caption,
change its band, or replace its Run/S&P role. A new transmission on the
other radio supersedes the previous TX (SO2R permits one TX at a time), so
a lost RX packet cannot make the previous transmission reappear.

The lamp follows a fresh transmitting radio first. While neither radio is
transmitting it follows `FocusRadioNr` (keyboard/receive focus), then
`ActiveRadioNr` (transmit focus), then the lowest known fresh radio number.
Transmit focus alone does not light the lamp. This selected radio supplies
the local band/mode, Run/S&P role, and F12/urgent/priority call context.
Each radio's own Run/S&P status drives its transmission's ping-pong lock
transition; an older PC hello does not override it. The phone band tiles
include both radios, while Overview keeps one PC row and follows the same
selection rules for its TX caption and statistics.

During TX, band grouping and displayed frequency use `TXFreq`, falling back
to `Freq` when TXFreq is absent or invalid. Idle grouping uses `Freq`.
Missing `RadioNr` means radio 1 for older single-radio senders; explicitly
invalid radio numbers or missing/invalid TX flags are ignored. Missing or
invalid focus fields keep the last valid focus. Diagnostics include
`radio`, `active`, and `focus` in both direct and relayed RadioInfo summaries.

Protocol reference: [N1MM External UDP Messages — Radio Info](https://n1mmwp.hamdocs.com/appendices/external-udp-broadcasts/#radio-info).
As with single-radio operation, `IsTransmitting` only describes transmissions
started by N1MM; paddle or microphone PTT transmissions can remain invisible.

## 3. Overview (pingpong_overview.exe)

A separate program for the **master PC**: one live table of every
PingPong station.

**Start it from the master's lamp:** **Options ▾ → Open PingPong
Overview…**. The item is active only on the master's lamp; on other PCs
it is greyed out and names the master. The lamp starts
`pingpong_overview.exe` from its own folder. If the exe is not there, the
lamp offers to download it from the
[latest release](https://github.com/s55oo/N1MMPingPong/releases/latest)
(checked by size and SHA-256), saves it next to `n1mm_lamps.exe` and
starts it. Only one Overview runs per PC; a second start says it is
already running. (Lamps accept the Overview's commands only from the
master PC anyway.)

![PingPong Overview](docs/overview.png)

*Ready check before the start: RUN1 (master ★, in Run) and the inband
stations INB1 and INB2 (in S&P) on 7 MHz CW – all green, `✔ READY`,
ping-pong lock ON, every lamp on the newest version. (Screenshot from
v1.68 – the buttons in the second row are now **Update all lamps…**,
**Settings ▾** and **Statistics ▾**.)*

| Column | Shows |
|---|---|
| Station | name (My name, else PC name); **★** = master |
| Check | `✔ OK`, or what is not ready (see *Ready check*) |
| PC, Version | Windows name and PingPong version |
| Band, Mode, Frequency, Run/S&P | from that PC's N1MM |
| Role | ping-pong role (RUN / INB / –) |
| Now | `TX <message> (time)` while it transmits – the row is in the station's color |
| Last TX | last message and how long ago |
| Calls | `F12 S&P call` / `F12 Run call` (row yellow), `URGENT` or `PRIORITY` (row flashes red) |
| Keys | `F-keys blocked`, `ping-pong WAIT`, `holds slot` |
| Ping | round-trip time to that lamp over PingPong's own protocol, e.g. `3.2 ms`; `lost` = no answer (see *Ping*) |
| Seen | time since that lamp was last heard (grey after 12 s) |

Above the table: number of lamps, the master, both F12 block times and
`ping-pong lock: ON/OFF` – or a red `⚠ TWO MASTERS`. Below it: different
versions, who holds the ping-pong slot per band, and lamps whose N1MM data
doesn't arrive.

The top of the window has **two rows**, so it can stay narrow (the status
text wraps, the table scrolls sideways when needed):

- **row 1:** the status text, and to its right the contest buttons
  **Ping-pong lock: ON/OFF**, **Ready check**, **Test all lamps**, **Emergency ▾**;
- **row 2, maintenance:** **Update all lamps…** (shows `Update 2 lamps…` /
  `All lamps v1.99 ✔`), **Settings ▾** (save / restore setup, network
  password, web page in Windows Firewall, always on top), **Statistics ▾**,
  and the yellow **Update Overview to vX…** (only when a newer Overview
  exists).

**Ready check.** When the Overview starts, every station's row is
**green** (ready) or **dark red** (a problem, shown in **Check**), until
that station **transmits for the first time** – from then on its row is
colored as usual (station color while transmitting, yellow for an F12
call …). The line above the table says `✔ READY` or
`✖ NOT READY (2 of 3)`. Press **Ready check** to start it again (e.g. before
day two). Checked for each lamp:

- heard on the network (`not heard for …`);
- same version as the newest lamp / the newest release on GitHub
  (`v1.59 – update to v1.60`);
- N1MM data arrives and its band/mode is supported (`no N1MM data`);
- exactly one master (`no master`, `two masters`);
- keyboard watcher running where F12 call, F-key block or INB needs it;
- **problems the lamp reports itself:** no data from its N1MM on UDP 12062, another program on that port
  (e.g. Callbooker), keyboard watcher not running, errors in
  `pingpong_error.log`, `no RUN on 7 MHz` (lamps v1.69+).

**Ping-pong lock: ON / OFF** (button, green when on) switches the
ping-pong lock for all PCs with one click: the master's lamp takes it and
passes it on to every lamp – the same as the switch in the master lamp's
Options (the master's lamp must be v1.67 or newer).

**Update all lamps…** asks every lamp to download the newest release from
GitHub and restart – no need to go to each PC. The button shows the
version state: **Update 2 lamps…** when some lamps are behind (the dialog
lists them), **All lamps v1.99 ✔** when every lamp is current – then a
click only tells you so and nothing is sent. Lamps accept commands
**only from the master PC** (where the Overview runs) and only from
**v1.60** on; older lamps must be updated by hand once.

**Function keys tab.** For every station: how many transmissions each
function key **F1–F12** started, **Other** (a caption without an F-key
number), **Total** and the total **TX time** – plus an **All** row.

![PingPong Overview – function keys](docs/overview-function-keys.png)

- Counted when N1MM reports a transmission start with that key's caption,
  so keys that send nothing are not counted. Messages sent with Enter
  (ESM) count under their F-key.
- Kept per PC in `pingpong_stats.json` next to the exe (saved every 30 s
  and on close), so a restart during the contest loses nothing.
- **Save CSV…** exports the table (for Excel: `;`-separated);
  **Reset…** sets everything to zero, e.g. before the contest starts.

**Statistics ▾ – reset now or at the contest start.** So nobody has to
remember to reset the counters at 01:00 on Saturday night:

- **Reset statistics now…** – the same as **Reset…** (asks first).
- **Reset at contest start…** – asks for a date and time, proposing the
  **next Saturday 01:00 local** (CQ WW starts Saturday 00:00 UTC = 01:00
  CET); you can type another, e.g. `2026-11-28 01:00` or
  `28.11.2026 01:00`. Until then the button is **yellow** and reads
  `Statistics ▾ (reset Sat 28.11. 01:00)`, and the line at the bottom
  counts down. At that moment the function key and activity statistics
  are set to zero by themselves (logged as `statistics reset · planned
  for …`). The plan is kept in `pingpong_overview.ini`, so it survives a
  restart; if the Overview is not running at that time, it resets as soon
  as it starts – but only statistics older than the planned time.
- **Cancel planned reset**, **Contest report…** and **Save CSV…** are there
  too.

**Emergency ▾ – for emergencies only.** Two commands for every lamp:

- **Restart all lamps…** – each lamp closes and starts again (a few
  seconds without lamps), e.g. if lamps hang or behave wrongly.
- **Stop all lamps…** – each lamp is **closed**: no lamps, no F12 calls,
  no ping-pong lock until each lamp is started again by hand on its PC.

Both ask twice: first **Yes / No**, then you must **type `YES`** and press
**Enter** – anything else cancels and nothing is sent. Like the other
commands they are accepted only from the master PC (lamps v1.71+).

**Test all lamps** – every lamp flashes its **own name and role** for 3 s
(purple/white, `TEST` in the corner), e.g. `INB2 · INB`. Before the start
you see at a glance that every PC is reachable and which lamp is which –
nothing is transmitted, nothing is blocked (lamps v1.72+).

**Alarm: station not heard.** During the contest, when a station that
has already transmitted (it left the ready check) is **not heard for
30 s** – PC crashed, lamp closed, network cable out – the Overview
sounds an **alarm**: the status line starts with
`🔔 NOT HEARD: INB2 45 s` and flashes, the station's row turns **red**, it
beeps every 5 s and the web page flashes too. **🔔 Silence alarm** (shown
only then, row 1) stops the beeping for those stations; the line keeps
`(silenced)`. As soon as the station is heard again – also after a
restart of its lamp – the alarm ends by itself, and a new silence alarms
again. Such a station stays in the table (up to 1 hour) instead of
being dropped after 2 minutes. **Ready check** clears it all. The alarm
goes into the event log (`ALARM lamp not heard`, `alarm silenced`).

**Remove a dead station (right click).** A station whose lamp is no
longer heard – PC switched off, crashed or disconnected (grey or red row)
– can be taken off the list: right-click its row → **Remove … from the
list**. Its row, its alarm and its place in the ready check go away; its
statistics stay. If its lamp is heard again, the station simply comes
back (first in the ready check, until it transmits). A station that is
heard can't be removed. Logged as `removed from the list`.

**Settings ▾ – save and restore the station setup** (e.g. from one CQ WW to
the next):

- **Save setup…** writes `pingpong_setup.json`: every PC heard now, by its
  **Windows computer name**, with its **name** (My name) and **color**
  (My color, or automatic), plus the master's **F12 call times**,
  **ping-pong lock** and **release time**. The dialog shows what was saved.
- **Restore setup…** (master PC only) reads such a file, shows it and,
  after **Yes**, sends it to all lamps: each lamp takes its own name and
  color, the master's lamp also takes the master settings and passes them
  on. PCs not heard right now are listed and keep their settings – restore
  again once they are on. Lamps v1.81+.

**Ping.** Every **5 minutes** – and at once with **Ping now** on the
Activity tab – the Overview sends a ping to all lamps over PingPong's own
protocol (UDP 46070); each lamp answers at once and the Overview measures
the **round-trip time** in ms. It shows in the **Ping** column (one
decimal below 10 ms), as **Ping avg / max / lost** per station on the
Activity tab, and in the ready check: `no ping reply` or `slow network`
(over 500 ms) turns the row red. Lost and slow pings go into the event
log. Lamps answer only the master PC, from v1.73 on (older lamps show
nothing, not "lost").

**Activity tab.** Per station: how often it had to **wait** (ping-pong
`WAIT`) and for how long in total, how many **F12** and **urgent calls** it
made, its total **TX time**, its **ping** (average, maximum, lost) – and a chart of **TX minutes per hour**
(darker = more transmitting; the last 12 hours with activity). Reset and
**Save CSV…** on the Function keys tab cover these too.

**Event log.** (Station names and details that start with `= + - @` are
written with a leading `'`, so Excel shows them as text and never runs
them as a formula – the same in **Save CSV…**.) The Overview writes the contest timeline to
`pingpong_events.csv` next to the exe (`;`-separated – opens in Excel):
`date;time;station;event;details`, e.g.

```
2026-11-28;03:12:40;INB2;ping-pong WAIT;
2026-11-28;03:12:52;INB2;ping-pong free;waited 12 s
2026-11-28;03:14:05;RUN1;F12 call;Run call, 7 MHz
2026-11-28;03:20:11;INB1;lamp not heard;for 13 s
2026-11-28;03:20:30;INB1;lamp restarted;v1.72
```

Logged: lamps on / restarted / not heard / heard again, alarms, setup
saved / restored, F12 and urgent
calls, ping-pong WAIT and free, master changes, ping-pong lock and
release time changes, and the commands sent from the Overview (update,
test, ping-pong, emergency). **Open event log** on the Activity tab
opens it. Delete the file any time; it starts again with a header.

**Contest report…** (Activity tab) – after the contest: one page that is
saved next to the exe as `pingpong_report_<date>_<time>.html` and opens
in the browser (print it or save it as PDF from there). It covers the
time since the last **Reset** of the statistics:

- totals: TX time, transmissions, ping-pong waits, F12 and urgent calls,
  "not heard" alarms;
- per station: TX time and share, transmissions, busiest hour, waits and
  time waited, F12 / urgent calls, ping average / max / lost, times not
  heard, alarms and lamp restarts;
- function keys F1–F12 per station;
- TX minutes per hour for every station (all hours of the contest);
- notable events from the event log (alarms, lost lamps, master and
  setting changes, commands) – routine lines like WAIT or F12 are counted,
  not listed.

![Contest report (example data)](docs/contest-report.png)

*Example with made-up data for a 48-hour contest.*

**Web page.** The same tables are served at `http://<master PC>:8046` –
open it in any browser on the network, also on a **phone or tablet**
(nothing to install; it updates every second). The addresses are shown at
the bottom of the window. Other devices can open it once Windows allows
it: **Settings ▾ → Allow web page in Windows Firewall…** (asks for
administrator rights; rule `PingPong Overview web page`, TCP 8046). When
the Overview finds that rule, the button disappears and the status text
(row 1, after the ping-pong lock) shows `web 0.0.0.0:8046` – the web page
is open to the network.

- It **listens** to the lamps (UDP 46070) and sends them only its own
  commands (update, ping-pong lock, test, ping, restore setup, emergency
  restart / stop) – from the master PC only. It never opens N1MM's
  ports (12060, 12062), so it can run next to the master's lamp without taking
  N1MM's packets away.
- It shows stations whose PC runs a PingPong lamp with **Share my N1MM
  with other lamps** on (the default).
- `pingpong_overview.exe [--discovery-port 46070] [--web-port 8046]`
  (`--web-port 0` = no web page). Window place and **Always on top** are
  kept in `pingpong_overview.ini` next to the exe.
- **Updates itself:** at start (and every 30 min) it looks for a newer
  release. If there is one, it asks once, and the yellow **Update
  Overview to vX…** button stays visible – it downloads the new
  `pingpong_overview.exe`, checks it (size, SHA-256) and restarts; the
  statistics and window settings are kept.

---

## 4. Contest checklist

Before the contest (about 10 minutes, Overview open on the master PC):

1. **Same version everywhere** – Overview shows no `v… – update`; if it does: **Update all lamps…**.
2. **One master** – only the master's title bar says `MASTER` (no `⚠ TWO MASTERS`).
3. **Every PC heard** – each station is listed in the Overview with the right name, color and role (RUN / INB).
4. **N1MM** – on every PC *Broadcast Data → Radio* includes `127.0.0.1:12062`; *Test all lamps* flashes every lamp.
5. **Network password** – set on all PCs (Settings ▾ → Network password…), or none anywhere.
6. **Firewall** – the rule for UDP 12062 and 46070 is allowed on every PC (and TCP 8046 / 8047 if you use the web pages).
7. **Ping-pong lock** – ON or OFF as agreed; release time set on the master.
8. **Shared radio** – two PCs on one radio: run a short test, key from each PC and watch that each shows its own message.
9. **Diagnostics OFF** – no red `DIAG` mark on any lamp (it only logs, but the file grows).
10. **Reset statistics** at the contest start (Statistics ▾).

## 5. Troubleshooting

| Problem | What to check |
|---|---|
| `no data from this PC's N1MM on UDP 12062` | N1MM's **Broadcast Data → Radio** line must include `127.0.0.1:12062` (e.g. `127.0.0.1:12060 127.0.0.1:12062`) – see [N1MM Logger+ setup](#1-n1mm-logger-setup). |
| Red `⚠ UDP 12062 also used by …` | Another program takes N1MM's packets – see [Another program on the same port](#another-program-on-the-same-port). |
| Lamp never lights | **Broadcast Data** and **RadioInfo** enabled in N1MM, **Radio** line including `127.0.0.1:12062`; band/mode in the list above; the lamp only lights for N1MM-started transmissions (not mic PTT/paddle). |
| My own transmissions don't show | The lamp shows only *your band and mode* – check the line under the lamp shows your station. |
| A key doesn't show | That key sends nothing (empty message, `{WIPE}` …) – N1MM doesn't report it. |
| Other PCs don't blink on F12 | All PCs on the same version; same **band**; an F12 from S&P reaches only **S&P** stations (from Run: all); **F12 call** option on, F12 pressed while N1MM is active; **Diagnostics** on the calling PC shows what the other PCs report. |
| Ping-pong lock never locks | **Ping-pong lock: ON** (Overview / master's Options); a station in **Run** on the same band; the inband stations in **S&P** – check the **Role** column in the Overview. |
| An INB stays locked although RUN transmits | RUN's messages must be N1MM-started (F-keys, Enter) – paddle/PTT are not reported; the lock releases itself after the release time (master's Options, 0–40 s; 0 = never by time). **Diagnostics** on the locked PC shows the slot events. |
| One PC never receives the other lamps | Windows Firewall on that PC must allow UDP 12062 and 46070: **Options ▾ → Network → Allow PingPong in Windows Firewall…**, or as administrator: `netsh advfirewall firewall add rule name="PingPong lamps UDP" dir=in action=allow protocol=UDP localport=12062,46070 profile=private,domain` |
| Line under the lamp says `v… – update` | PCs run different PingPong versions – update them all: **Update all lamps…** in the Overview (or **Options ▾ → Updates → Check for updates now** on each PC). |
| F12 does nothing at all | If N1MM runs **as administrator**, run PingPong as administrator too. |
| N1MM shows `IndexOutOfRangeException` in `MultiOpManager` | A very old lamp (it used port 12070, N1MM's multi-computer port) is still running somewhere – update it. |
| Colors or F12 block time differ between PCs | All PCs on the same version; the master's title bar says `MASTER` – only one PC should. A red `⚠ TWO MASTERS` line under the lamp says which. |

---

## 6. Watcher (PingPong.bat / n1mm_watch.py)

Detailed view of all UDP traffic: station table on the left, traffic on the
right, details of the selected packet at the bottom. Needs Python.

```bat
        double-click:  PingPong.bat
   or:  python n1mm_watch.py [--port 12060] [--bind 0.0.0.0] [--log FILE] [--selftest]
```

- **Stop/Listen** – toggles listening.
- **Freeze** – stops adding rows (traffic is still recorded).
- **Autoscroll** – follows the latest packet.
- **Hex/raw** – shows packet details as hex + raw XML.
- **Log to file** – JSON lines into `n1mm_pingpong.log` (next to the
  script; change with `--log`).
- **Clear** – empties the display.
- `--selftest` – checks parsing with sample packets.

---

## 7. Building the EXEs

Normally you don't need to: every release is built automatically (see
below). To build locally, with Python installed, double-click
**`build_exe.bat`** – it runs the tests first, then builds both exes.
By hand:

```bat
python -m pip install pyinstaller
python -m unittest discover -s tests -t tests
python tools\make_version_info.py
python -m PyInstaller --onefile --windowed --noupx --name n1mm_lamps --manifest manifest.xml --icon pingpong.ico --version-file build\version_n1mm_lamps.txt n1mm_lamps.py
python -m PyInstaller --onefile --windowed --noupx --name pingpong_overview --manifest manifest.xml --icon pingpong.ico --version-file build\version_pingpong_overview.txt --add-data "pingpong.ico;." pingpong_overview.py
```

**Antivirus false positives:** a locally built EXE can be flagged by
Windows Defender or other AV engines – PyInstaller's prebuilt bootloader
is a common heuristic trigger. The released EXE is built by the
[**Build n1mm_lamps.exe**](.github/workflows/build-exe.yml) GitHub Actions
workflow, which compiles the PyInstaller bootloader **from source** on a
clean Windows runner, uses no UPX, gives both exes proper Windows version
information (product, company, description – unsigned exes without it
look suspicious to AV heuristics) and scans them with **Windows
Defender**: a build Defender flags is **never released**. Prefer the
release download if AV flags a local build.

**Tests first.** Every push runs the automated tests in `tests/` (F12
calls, Run/S&P, urgent calls, the ping-pong lock and its on/off switch,
master, commands, keyboard decisions, Overview statistics, ready check and
update button – Python's
`unittest`, nothing to install). If one fails, nothing is built or
released.

**Releases are automatic.** On every push to `main` the workflow reads
`__version__` from `pingpong_version.py`. If release `v<version>` doesn't exist
yet, it creates the tag and the release, with notes from
`releases/v<version>.md`, and attaches both freshly built EXEs
(`n1mm_lamps.exe`, `pingpong_overview.exe`; the lamp's updater only
uses `n1mm_lamps.exe`, the Overview's `pingpong_overview.exe`), the
operator cheat sheet `PingPong-cheat-sheet.pdf`, the captain's quick chart
`PingPong-captain-chart.pdf` and **`SHA256SUMS.txt`**
with the SHA-256 of each file. The hashes are also written at the end of
the release notes.

**Checking a download by hand** (PowerShell, in the download folder):

```powershell
Get-FileHash .\n1mm_lamps.exe        # compare with SHA256SUMS.txt / the release notes
certutil -hashfile n1mm_lamps.exe SHA256   # the same, in cmd
``` To publish a
new version: bump `__version__` in `pingpong_version.py`, add
`releases/vX.Y.md`, push to `main`.
Existing releases are never overwritten.

---

## 8. Files

```
n1mm_lamps.py       – lamp: window and display loop (start here)
pingpong_lamp_menu.py   – lamp: Options menu and its dialogs
pingpong_lamp_update.py – lamp: updates, remote restart / stop
pingpong_lamp_phone.py  – lamp: phone lamp state, QR code window
pingpong_rules.py   – lamp rules: calls, urgent calls, ping-pong lock, master
pingpong_net.py     – messages and UDP loops (N1MM 12062, lamps 46070)
pingpong_common.py  – constants, N1MM packet parsing, station records
pingpong_phone.py   – phone lamp: web page on TCP 8047
pingpong_qr.py      – small QR code maker (phone lamp address)
pingpong_keys.py    – keyboard watcher: F12, F-key block, Shift+F2/F4
pingpong_update.py  – self-update / switch-version logic (lamp and Overview)
pingpong_version.py – the version number (one place)
pingpong_overview.py – Overview: window, table, alarm (start here)
pingpong_overview_common.py – Overview: constants, helpers, the Lamp record
pingpong_overview_admin.py  – Overview: commands to the lamps, setup, password, ping, self-update
pingpong_overview_stats.py  – Overview: statistics, Activity, event log, report, planned reset
pingpong_overview_web.py    – Overview: web page (TCP 8046) and its firewall rule
pingpong_report.py  – Overview: after-contest report (HTML)
tests/              – automated tests (run on every push; test_windows.py
                      checks the Windows-only parts on the Windows build runner)
tools/make_version_info.py – Windows version info for the exes
tools/make_cheatsheet_pdf.py – the one-page sheets in docs/ → PDF (cheat sheet, captain's chart)
n1mm_watch.py       – traffic watcher (source)
PingPong.bat        – watcher launcher
build_exe.bat       – local one-click EXE build
manifest.xml        – PyInstaller manifest (modern common controls)
pingpong.ico        – app icon (exe, title bar, taskbar)
help.png            – help icon (embedded in the lamp)
PingPong.png        – screenshot of the lamp
docs/overview.png   – screenshot of the Overview (stations)
docs/overview-function-keys.png – screenshot of the Overview (function keys)
docs/phone-lamp.png – screenshot of the phone lamp
docs/phone-qr.png   – the phone lamp QR code window (example addresses)
docs/n1mm-broadcast-data.png – N1MM Broadcast Data setup
lamps.example.cfg   – example for lamps.cfg
releases/vX.Y.md    – release notes, one file per version
docs/SUMMARY.md     – what PingPong does, on one page
docs/CHEATSHEET.md  – operator cheat sheet (and PingPong-cheat-sheet.pdf, from cheatsheet.html)
docs/captain-chart.html – captain's quick chart (→ PingPong-captain-chart.pdf)
docs/contest-report.png – example contest report
docs/COMMUNICATION.md – how it communicates (diagrams)
docs/communication.svg – overview diagram
.github/workflows/build-exe.yml – automatic build and release
```

Created next to the exe on each PC (not in the repository):

```
n1mm_lamps.exe      – the lamp (download from Releases)
lamps.cfg           – optional station labels/colors (written by you only)
pingpong.ini        – per-PC settings from the Options menu
pingpong_test.log   – Diagnostics log (only while Diagnostics is on)
pingpong_error.log  – unexpected errors (only if one happens)
n1mm_lamps.vX.exe   – backup kept by the updater for "Revert"
pingpong_overview.exe / .ini – Overview program and its window settings (master PC)
pingpong_overview.vX.exe – backup kept when the Overview updated itself
pingpong_stats.json – Overview's statistics (function keys, activity)
pingpong_events.csv – Overview's contest event log
```

### Contest activity and CQ WW band status on the lamp

PingPong calculates the status inside the master lamp and shares it with the
other lamps. On each PC that can become master, enable **Application Info** in
N1MM Logger+ → Config → Broadcast Data and add `127.0.0.1:12062`. Application Info identifies the database and contest number. The master reads the synchronized N1MM database read-only. When Application Info is
missing it uses the newest transaction file, verifies the contest instance and checks its
latest QSO. This works for any N1MM contest, including multi-day logs. A newly
discovered instance needs a QSO within the past 30 minutes. When the newest file
points to a different previously unconfirmed log, a new contact or explicit
Application Info confirms the switch. Overview can be closed.

**Options → Display → Show time since my last QSO** shows local station activity.
During the official CQ WW CW/SSB weekend, the master also derives the applicable
RUN/MULT or TX1/TX2 restrictions from weekend contacts, including logs prepared earlier.
**Overview → Settings → Contest timer status and history…** shows timer feed transitions in UTC.
For databases outside the usual Documents folder, set `database_folder` in
the `[contest]` section of the master lamp's INI file. Use that setting
to select the correct folder if both Documents and OneDrive contain a matching
log. PingPong checks the contest name and number. If valid local Radio packets
stop for 30 seconds, lamps show “N1MM feed unavailable” until reception resumes.
A QSO dated more than two seconds ahead of the master produces a clock warning.

When the master still runs v1.122, Overview on the master PC can supply its
legacy CQ WW recovery feed. After upgrading the master, it handles recovery itself.

Hover over the desktop lamp to see station, lock and version details. Moving the pointer away collapses that row.

Every lamp shows both logged signals on the lamp's **lower corners**, like the
name and frequency at the top: RUN (Multi-Single) or TX1 (Multi-Two) bottom
left, MULT or TX2 bottom right – e.g. `RUN 20 m · 6:12` and `MULT 15 m · clear`,
or `TX1 20 m · 7/8 · 1 left` and `TX2 40 m · 0/8`. In compact mode they sit
just above the status line drawn on the lamp. Warnings (unclear log, missing
feed, waiting for counts) and the optional Last QSO line stay under the lamp.
Multi-Single displays the RUN and MULT
bands and their independent countdowns. RUN starts with the UTC minute of its
first QSO on a new band. MULT starts with the first new zone or country on
that band, using N1MM’s logged multiplier flags. An early move keeps the
original band and deadline. A log with missing multiplier data shows a check
message for MULT. “Timer clear” refers only to the ten-minute rule.
Multi-Two displays TX1 and TX2 changes used in the current UTC clock hour.
At hour rollover the display waits for the master’s new counts. If all logged
QSOs fall outside the configured contest dates, the lamp flags the date mismatch.
At 7/8 the corner says **1 left**. At 8/8 every lamp shows a steady amber
banner with the transmitter, its band and the UTC hour when it can change again.
You can continue working the same band.

Each additional logged Multi-Two band change, or an early Multi-Single RUN or
MULT band change, flashes a red banner on every connected lamp for **10 seconds**.
The text names the signal and the band change. A further violation starts a fresh
10 seconds. Same-band QSOs leave the deadline alone. If a logging error caused
a warning, correcting the entry updates the display on the next master read.
Keep every actual on-air QSO in the log, including an early band change.
See the [CQ WW logging guidance](https://cqww.com/rules/faq.htm).

Use PingPong **1.121 or later on the master and every lamp** for network-wide
warnings. The phone page mirrors its desktop lamp’s warning. Keep station and
phone clocks synchronized so screens share the same expiry. Band warnings are
silent and appear separately from TX and F12 indications.

For a local warning before logging in Multi-Single, each lamp needs to know
whether its radio is RUN or MULT. By default (**Automatic (from the N1MM log)**)
the master takes it from the N1MM log: the RUN/MULT tag (Ctrl+Alt+M) of that
PC's latest QSO, per radio. So a PC is known after its first QSO, and a switch
is seen after the next QSO. To fix it by hand, choose RUN or MULT under
**Options → Display → Radio 1/2 · RUN/MULT assignment**. If that radio tunes to
another band during its signal’s hold, its lamp shows amber and gets a steady
**red frame** until it tunes back or the hold expires. Example: two mult
stations, one holds the MULT signal on 15 m for its 10 minutes – the other mult
station, tuned to 40 m, has a red frame: it must not transmit until the hold
ends. An F12 call border takes priority over the red frame while it lasts. Assignments last for the current PingPong session. The
network-wide warnings use the logged signal and work with both radios unassigned.

Options → Display → **Show time since my last QSO** adds the age of
the latest logged contact on this PC. This is the only row for single-operator
entries, overlays, Multi-Multi, Multi-Distributed and checklogs. A missing
role/category or an expired snapshot shows “Timer data unavailable”. The display is advisory.
