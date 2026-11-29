"""Watch the keyboard while N1MM Logger+ is the active window.

Uses a Windows low-level keyboard hook: Windows reports each key press
to PingPong, which notices F12 (the call key) and passes it on unchanged,
so N1MM still receives it. During an F12 call (F1-F11) or the ping-pong
lock (F1-F11, Enter, Insert) those keys are swallowed. Only while
N1MMLogger.net.exe is the foreground program; nothing is recorded.

Note: if N1MM runs "as administrator" and PingPong does not, Windows
hides N1MM's key presses from PingPong - run both at the same level.
"""

import os
import sys
import threading

VK_F12 = 0x7B
VK_F4 = 0x73
VK_F2 = 0x71
URGENT_KEYS = {VK_F2: "F2", VK_F4: "F4"}  # Shift+ these = urgent call
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_ESCAPE = 0x1B
LLKHF_INJECTED = 0x10  # key sent by a program (e.g. PingPong itself), not typed
N1MM_EXE = "n1mmlogger.net.exe"

# Keys blocked during an incoming call: only N1MM's function keys F1-F11
# (F12 stays free - it is the call key). Esc, Enter and all other keys
# are never blocked, so an operator can always stop a transmission.
SEND_KEYS = {vk: "F{}".format(vk - 0x6F) for vk in range(0x70, 0x7B)}
F_KEYS = frozenset(SEND_KEYS)
# Ping-pong lock also stops Enter (Enter Sends Messages) and Insert.
KEY_NAMES = {**SEND_KEYS, 0x0D: "Enter", 0x2D: "Insert"}
PINGPONG_KEYS = frozenset(KEY_NAMES)
LLKHF_ALTDOWN = 0x20

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012
WM_TIMER = 0x0113
REHOOK_MS = 10000
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def supported():
    return sys.platform == "win32"


_api = None


def _winapi():
    """Windows functions used per key press, prepared once (speed matters:
    Windows drops a keyboard hook that answers too slowly)."""
    global _api
    if _api is None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32")
        kernel32 = ctypes.WinDLL("kernel32")
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        user32.GetAsyncKeyState.restype = ctypes.c_short
        _api = (ctypes, wintypes, user32, kernel32)
    return _api


def shift_down():
    """Is a Shift key held right now?"""
    return bool(_winapi()[2].GetAsyncKeyState(VK_SHIFT) & 0x8000)


def alt_down():
    return bool(_winapi()[2].GetAsyncKeyState(0x12) & 0x8000)


def ctrl_down():
    """Is a Ctrl key held right now?"""
    return bool(_winapi()[2].GetAsyncKeyState(VK_CONTROL) & 0x8000)


def press_key(vk, release_ctrl=False):
    """Type one key into the active window (SendInput): down + up.
    release_ctrl: first let go of Ctrl (so N1MM sees F4, not Ctrl+F4)."""
    if not supported():
        return False
    import ctypes
    from ctypes import wintypes

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class MOUSEINPUT(ctypes.Structure):  # only for the union's size
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t)]

    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    KEYUP = 0x0002
    events = []
    if release_ctrl:
        events.append((VK_CONTROL, KEYUP))
    events += [(vk, 0), (vk, KEYUP)]
    arr = (INPUT * len(events))()
    for i, (code, flags) in enumerate(events):
        arr[i].type = 1  # INPUT_KEYBOARD
        arr[i].u.ki = KEYBDINPUT(code, 0, flags, 0, 0)
    sent = ctypes.WinDLL("user32").SendInput(len(events), arr, ctypes.sizeof(INPUT))
    return sent == len(events)


def n1mm_active():
    return foreground_exe() == N1MM_EXE


def foreground_window():
    return _winapi()[2].GetForegroundWindow()


def foreground_exe():
    """Lower-case file name of the program owning the active window."""
    ctypes, wintypes, user32, kernel32 = _winapi()
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        name = ""
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            name = os.path.basename(buf.value).lower()
        return name
    finally:
        kernel32.CloseHandle(handle)


class KeyWatcher:
    """Watches the keyboard while N1MM is the active window.

    on_press() is called when vk (F12) goes down. When should_block()
    returns True, the SEND_KEYS are swallowed (N1MM never gets them) and
    on_blocked(name) is called. Alt combinations are never touched.
    """

    def __init__(
        self, on_press, vk=VK_F12, only_exe=N1MM_EXE,
        should_block=None, on_blocked=None, on_event=None, on_urgent=None,
        on_priority=None, intercept_send=None, on_cancel_send=None, on_hook_lost=None, intercept_urgent=None,
    ):
        self.on_press = on_press
        self.on_event = on_event or (lambda text: None)
        self.should_block = should_block
        self.intercept_send = intercept_send
        self.intercept_urgent = intercept_urgent
        self.on_cancel_send = on_cancel_send
        self.on_hook_lost = on_hook_lost
        self._held_send = set()
        self.on_blocked = on_blocked
        self.on_urgent = on_urgent  # Shift+F2 / Shift+F4: urgent call(key name)
        self.on_priority = on_priority  # Ctrl+F2 / Ctrl+F4: priority call(key name)
        self._u_down = set()
        self._p_down = set()  # Ctrl+F2/F4 held (its key-up is swallowed too)
        self.vk = vk
        self.only_exe = only_exe
        self.error = None
        self._thread = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._installed = threading.Event()
        self._closing = threading.Event()
        self._down = False
        self._proc = None

    @property
    def healthy(self):
        return bool(self._installed.is_set() and self._thread and self._thread.is_alive()
                    and not self._closing.is_set())

    def _thread_main(self):
        try:
            self._run()
        except Exception as error:
            self.error = str(error)
        finally:
            was_installed = self._installed.is_set()
            self._installed.clear()
            self._thread_id = 0
            if was_installed and not self._closing.is_set() and self.on_hook_lost:
                self.on_hook_lost()
            self._ready.set()

    def start(self):
        """Install the hook; returns True on success (else see .error)."""
        if not supported():
            self.error = "only available on Windows"
            return False
        self._ready.clear()
        self._thread = threading.Thread(target=self._thread_main, daemon=True)
        self._thread.start()
        if not self._ready.wait(3.0):
            self.error = "keyboard hook installation timed out"
            self.stop()
        return self.healthy

    def stop(self):
        self._closing.set()
        if self._thread_id:
            import ctypes

            ctypes.WinDLL("user32").PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    def decide(self, vk, flags, wparam, foreground=None, shift=None, ctrl=None):
        """What to do with one key event: "block", "press" or None.

        Called for every key; must be quick. foreground() is only asked
        for the keys we care about (default: real foreground program).
        """
        fg = foreground or foreground_exe
        down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
        if flags & LLKHF_INJECTED:
            return None  # PingPong's own F2/F4 / Esc: never blocked or counted
        if down and vk == VK_ESCAPE and self.on_cancel_send:
            self.on_cancel_send()
        if vk in self._held_send:
            # The original down never reached N1MM. Swallow its repeats and
            # matching up even if focus, eligibility or ownership has changed.
            if wparam in (WM_KEYUP, WM_SYSKEYUP):
                self._held_send.discard(vk)
                self._u_down.discard(vk)
            return "block"
        if vk in self._p_down:
            if wparam in (WM_KEYUP, WM_SYSKEYUP):
                self._p_down.discard(vk)
            return "block"
        if vk in URGENT_KEYS and self.on_priority is not None and not (flags & LLKHF_ALTDOWN):
            # Ctrl+F2 / Ctrl+F4: priority call. N1MM does not get Ctrl+F4;
            # the lamp sends a plain F4 itself once the others have stopped.
            if down and (ctrl or ctrl_down)() and (not self.only_exe or fg() == self.only_exe):
                self._p_down.add(vk)
                self.on_priority(URGENT_KEYS[vk])
                return "block"
        announce_urgent = False
        if vk in URGENT_KEYS and self.on_urgent is not None and not (flags & LLKHF_ALTDOWN):
            # Shift+F2 / Shift+F4 start PingPong's urgent call. The key is
            # only watched: N1MM still gets it and fires F2/F4 at the same
            # time (unless F-keys are blocked right now, see below).
            if down:
                if vk not in self._u_down and (shift or shift_down)():
                    self._u_down.add(vk)  # ignore auto-repeat
                    if not self.only_exe or fg() == self.only_exe:
                        if self.intercept_send is None:
                            self.on_urgent(URGENT_KEYS[vk])
                        else:
                            announce_urgent = True
            elif wparam in (WM_KEYUP, WM_SYSKEYUP):
                self._u_down.discard(vk)
        blocked = None
        if vk in KEY_NAMES and self.should_block is not None:
            # should_block() returns the keys to block now: a set of
            # virtual-key codes, True (= F1-F11) or nothing.
            blocked = self.should_block()
            if blocked is True:
                blocked = F_KEYS
        if (
            blocked
            and vk in blocked
            and not (flags & LLKHF_ALTDOWN)
            and (not self.only_exe or fg() == self.only_exe)
        ):
            # F10 alone arrives as WM_SYSKEYDOWN, Alt is not down then.
            if down and self.on_blocked:
                self.on_blocked(KEY_NAMES[vk])
            return "block"
        if (self.intercept_send is not None and vk in KEY_NAMES and down
                and not (flags & LLKHF_ALTDOWN) and (not self.only_exe or fg() == self.only_exe)):
            if announce_urgent and self.intercept_urgent:
                held = self.intercept_urgent(vk, self.on_urgent)
                announce_urgent = False
            else:
                held = self.intercept_send(vk)
            if held:
                self._held_send.add(vk)
                return "block"
        if announce_urgent:
            self.on_urgent(URGENT_KEYS[vk])
        if vk == self.vk:
            if down:
                if not self._down:  # ignore auto-repeat
                    self._down = True
                    name = fg()
                    if not self.only_exe or name == self.only_exe:
                        self.on_press()
                        return "press"
                    self.on_event("F12 ignored - active program: {}".format(name or "?"))
            elif wparam in (WM_KEYUP, WM_SYSKEYUP):
                self._down = False
        return None

    def _run(self):
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [
                ("vkCode", wintypes.DWORD),
                ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        LRESULT = ctypes.c_ssize_t
        HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.argtypes = [
            ctypes.c_int,
            HOOKPROC,
            wintypes.HINSTANCE,
            wintypes.DWORD,
        ]
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = [
            wintypes.HHOOK,
            ctypes.c_int,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.CallNextHookEx.restype = LRESULT
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
        user32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
        ]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

        errors = [0]

        def proc(code, wparam, lparam):
            if code == 0:
                kb = None
                try:
                    kb = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    if self.decide(kb.vkCode, kb.flags, wparam) == "block":
                        return 1  # swallowed: N1MM never sees this key
                except Exception as exc:
                    errors[0] += 1
                    if errors[0] <= 5:
                        self.on_event("key handler error: {!r}".format(exc))
                    if self.intercept_send is not None and kb is not None and kb.vkCode in KEY_NAMES and not (kb.flags & LLKHF_INJECTED):
                        return 1
            return user32.CallNextHookEx(None, code, wparam, lparam)

        self._proc = HOOKPROC(proc)  # keep a reference while hooked
        _winapi()  # prepare the per-key calls before the first key
        module = kernel32.GetModuleHandleW(None)

        def install():
            return user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, module, 0)

        user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
        user32.SetTimer.restype = ctypes.c_size_t
        user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
        hook = install()
        if not hook:
            self.error = "keyboard hook failed (error {})".format(ctypes.get_last_error())
            return
        timer = 0
        try:
            # Renew the hook periodically because Windows may silently drop a slow hook.
            timer = user32.SetTimer(None, 0, REHOOK_MS, None)
            if not timer:
                self.error = "keyboard hook renewal timer failed (error {})".format(ctypes.get_last_error())
                return
            self._thread_id = kernel32.GetCurrentThreadId()
            self._installed.set()
            self._ready.set()
            self.on_event("keyboard watcher installed")
            msg = wintypes.MSG()
            while not self._closing.is_set() and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_TIMER and msg.wParam == timer:
                    fresh = install()
                    if fresh:
                        user32.UnhookWindowsHookEx(hook)
                        hook = fresh
                    else:
                        self.error = "keyboard hook renewal failed"
                        break
                    continue
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            user32.UnhookWindowsHookEx(hook)
            if timer:
                user32.KillTimer(None, timer)
