"""Global low-level Windows keyboard hook (WH_KEYBOARD_LL) for Right Ctrl hotkeys.
Works across all keyboard layouts (RU / EN / KZ) and any focused window:
  - Right Ctrl + '.' / 'Ю' (VK_OEM_PERIOD)         -> Antigravity (Whisper dictation / mascot commands)
  - Right Ctrl + Shift + '.' / 'Ю'                 -> Antigravity (Instant Live Voice Call)
  - Right Ctrl + '/' / '?' (VK_OEM_2)              -> Claude (Whisper dictation / mascot commands)
  - Right Ctrl + Shift + '/' / '?'                 -> Claude (Instant Live Voice Call)
"""
import ctypes
import threading
from ctypes import wintypes

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_QUIT = 0x0012

VK_RCONTROL = 0xA3
VK_SHIFT = 0x10
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_OEM_PERIOD = 0xBE  # '.' / '>' / Russian 'Ю' (left of '?')
VK_OEM_2 = 0xBF       # '/' / '?' / Russian '.'


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short


class GlobalHotkeyListener:
    def __init__(self, on_trigger):
        """on_trigger(target: 'antigravity'|'claude', mode: 'dictate'|'call')"""
        self.on_trigger = on_trigger
        self._thread = None
        self._thread_id = None
        self._hook = None
        self._proc_ref = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    def _run(self):
        self._thread_id = kernel32.GetCurrentThreadId()

        def low_level_cb(nCode, wParam, lParam):
            if nCode == 0 and wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                rctrl_down = bool(user32.GetAsyncKeyState(VK_RCONTROL) & 0x8000)
                if rctrl_down and kb.vkCode in (VK_OEM_PERIOD, VK_OEM_2):
                    shift_down = bool(
                        (user32.GetAsyncKeyState(VK_SHIFT) & 0x8000)
                        or (user32.GetAsyncKeyState(VK_LSHIFT) & 0x8000)
                        or (user32.GetAsyncKeyState(VK_RSHIFT) & 0x8000)
                    )
                    target = "antigravity" if kb.vkCode == VK_OEM_PERIOD else "claude"
                    mode = "call" if shift_down else "dictate"
                    self.on_trigger(target, mode)
                    return 1
            return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

        self._proc_ref = HOOKPROC(low_level_cb)
        self._hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc_ref, None, 0)
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        if self._hook:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None
