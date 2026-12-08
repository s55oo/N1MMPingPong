"""Lamp side of the Callbook panel (see pingpong_callbook.py).

Options ▾ → Callbook: switch the panel on (off by default) and set the
optional QRZ.com / HamQTH logins (stored in pingpong.ini next to the exe,
like Callbooker.cfg - keep that file private). The panel sits at the bottom
of the lamp; the call comes from this PC's N1MM on the lamp's own port
(Broadcast Data → External Callsign Lookup → 127.0.0.1:12062, sent when
Space is pressed after a call). Nothing here can delay the lamp: lookups run
in threads, the display only reads the engine's state.
"""

import os
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import simpledialog

import pingpong_callbook as cbook
from pingpong_common import app_dir, log_error
from pingpong_net import send_relay

PANEL_IDLE = "#1b2029"
PANEL_ACTIVE = "#1a56c4"
PANEL_SUB = "#a3adbb"
PANEL_FONTS = (20, 18, 16, 14, 12, 10)
CACHE_FILE = "pingpong_callbook_cache.json"


class CallbookMixin:
    """Mixed into the lamp. Needs settings, frame, local, _share, root."""

    def _callbook_init(self):
        self.callbook = None
        self._cb_panel = None
        self._cb_view = None
        self._cb_fonts = {}
        self.var_callbook = tk.BooleanVar(value=self.settings.get_text("callbook", "enabled", "no") == "yes")
        if self.var_callbook.get():
            self._callbook_start()

    # -- on / off and logins ------------------------------------------------------

    def _callbook_start(self):
        if self.callbook is None:
            self.callbook = cbook.CallbookEngine(
                os.path.join(app_dir(), CACHE_FILE), lambda packet: send_relay(self._share, packet))
            self._callbook_logins()
            self.callbook.start()
        self._callbook_panel().pack(side=tk.BOTTOM, fill=tk.X, pady=(2, 0))
        self._cb_view = None

    def _callbook_stop(self):
        if self.callbook is not None:
            self.callbook.close()
            self.callbook = None
        if self._cb_panel is not None:
            self._cb_panel.pack_forget()

    def _callbook_toggled(self):
        on = bool(self.var_callbook.get())
        self.settings.set_text("callbook", "enabled", "yes" if on else "no")
        (self._callbook_start if on else self._callbook_stop)()

    def _callbook_logins(self):
        get = self.settings.get_text
        if self.callbook is not None:
            self.callbook.set_logins(get("callbook", "qrz_username", ""), get("callbook", "qrz_password", ""),
                                     get("callbook", "hamqth_username", ""), get("callbook", "hamqth_password", ""))

    def _callbook_login_text(self, site):
        user = self.settings.get_text("callbook", site + "_username", "")
        return user or "none"

    def _choose_callbook_login(self, site, title):
        user = simpledialog.askstring(
            "PingPong - {} login".format(title),
            "{} user name (empty = no login).\nStored in pingpong.ini on this PC.".format(title),
            initialvalue=self.settings.get_text("callbook", site + "_username", ""), parent=self.root)
        if user is None:
            return
        user = user.strip()
        password = ""
        if user:
            password = simpledialog.askstring(
                "PingPong - {} login".format(title), "{} password for {}:".format(title, user),
                show="*", parent=self.root)
            if password is None:
                return
        self.settings.set_text("callbook", site + "_username", user)
        self.settings.set_text("callbook", site + "_password", password)
        self._callbook_logins()

    def _add_callbook_menu(self, menu):
        sub = tk.Menu(menu, tearoff=0)
        sub.add_checkbutton(label="Show the callbook panel (looks up the call after Space in N1MM)",
                            variable=self.var_callbook, command=self._callbook_toggled)
        sub.add_separator()
        sub.add_command(label="QRZ.com login…  ({})".format(self._callbook_login_text("qrz")),
                        command=lambda: self._choose_callbook_login("qrz", "QRZ.com"))
        sub.add_command(label="HamQTH login…  ({})".format(self._callbook_login_text("hamqth")),
                        command=lambda: self._choose_callbook_login("hamqth", "HamQTH"))
        menu.add_cascade(label="Callbook{}".format("  (ON)" if self.var_callbook.get() else ""), menu=sub)

    # -- input ----------------------------------------------------------------------

    def _callbook_packet(self, data):
        """This PC's N1MM: a LookupInfo (call + Space) starts a lookup."""
        if getattr(self, "callbook", None) is None or b"<lookupinfo" not in data[:200].lower():
            return
        call = cbook.src.packet_callsign(data)
        if call:
            self.callbook.on_call(call, cbook.src.packet_freq_mhz(data))

    def on_callbook(self, src, data):
        """Discovery thread: a cache message from another lamp (signed)."""
        if getattr(self, "callbook", None) is not None and src not in self.local:
            self.callbook.on_share(data)

    # -- display (UI thread, from the display loop) ---------------------------------

    def _callbook_panel(self):
        if self._cb_panel is None:
            self._cb_panel = tk.Frame(self.frame, bg=PANEL_IDLE, padx=6, pady=3)
            self._cb_main = tk.Label(self._cb_panel, text="—", bg=PANEL_IDLE, fg="white",
                                     font=("Segoe UI", PANEL_FONTS[0], "bold"), anchor="center")
            self._cb_main.pack(fill=tk.X)
            self._cb_sub = tk.Label(self._cb_panel, text="Callbook · waiting for a call (Space in N1MM)",
                                    bg=PANEL_IDLE, fg=PANEL_SUB, font=("Segoe UI", 8), anchor="center")
            self._cb_sub.pack(fill=tk.X)
        return self._cb_panel

    def _callbook_font(self, text, width):
        for size in PANEL_FONTS:
            font = self._cb_fonts.get(size)
            if font is None:
                font = self._cb_fonts[size] = tkfont.Font(family="Segoe UI", size=size, weight="bold")
            if font.measure(text) <= width:
                return ("Segoe UI", size, "bold")
        return ("Segoe UI", PANEL_FONTS[-1], "bold")

    def _callbook_update(self, now=None):
        """Never let the panel stop the lamp's display loop."""
        if getattr(self, "callbook", None) is None:
            return
        try:
            self.callbook.tick(now)
            view = self.callbook.view()
            if view == self._cb_view:
                return
            self._cb_view = view
            call, text, colour, active, resolved = view
            if not call:
                return
            bg = PANEL_ACTIVE if active else PANEL_IDLE
            width = max(100, self._cb_panel.winfo_width() - 12)
            self._cb_panel.configure(bg=bg)
            self._cb_main.configure(text=text, fg=colour, bg=bg, font=self._callbook_font(text, width))
            labels = " / ".join(self.callbook.labels())
            self._cb_sub.configure(bg=bg, text="{}{}  ·  {}".format(
                call, "  ·  " + resolved if resolved else "", labels))
        except Exception:
            if (now or time.time()) - getattr(self, "_cb_error_at", 0.0) > 60:
                self._cb_error_at = now or time.time()
                log_error("callbook panel")

    def _callbook_close(self):
        if getattr(self, "callbook", None) is not None:
            self.callbook.close()
