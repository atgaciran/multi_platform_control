"""
Win32 Raw Input mouse delta listener (RIDEV_INPUTSINK).
Captures relative mouse (dx, dy) even while scrcpy holds SDL relative mouse grab,
so we can track virtual tablet cursor position and detect Tablet -> PC edge crossing.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import threading
from typing import Callable

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

WM_INPUT = 0x00FF
WM_QUIT = 0x0012
WM_DESTROY = 0x0002
RIM_TYPEMOUSE = 0
RID_INPUT = 0x10000003
RIDEV_INPUTSINK = 0x00000100
HWND_MESSAGE = wintypes.HWND(-3)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)

user32.DefWindowProcW.argtypes = [
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.DefWindowProcW.restype = LRESULT


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
        ("dwFlags", wintypes.DWORD),
        ("hwndTarget", wintypes.HWND),
    ]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSize", wintypes.DWORD),
        ("hDevice", wintypes.HANDLE),
        ("wParam", wintypes.WPARAM),
    ]


class RAWMOUSE(ctypes.Structure):
    _fields_ = [
        ("usFlags", wintypes.USHORT),
        ("_pad", wintypes.USHORT),
        ("usButtonFlags", wintypes.USHORT),
        ("usButtonData", wintypes.USHORT),
        ("ulRawButtons", wintypes.ULONG),
        ("lLastX", wintypes.LONG),
        ("lLastY", wintypes.LONG),
        ("ulExtraInformation", wintypes.ULONG),
    ]


class RAWINPUT_MOUSE(ctypes.Structure):
    _fields_ = [
        ("header", RAWINPUTHEADER),
        ("mouse", RAWMOUSE),
    ]


class RawMouseListener:
    """Background thread listening to Win32 Raw Input mouse deltas."""

    def __init__(self, on_delta: Callable[[int, int], None]) -> None:
        self._on_delta = on_delta
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._hwnd: int = 0
        self._ready = threading.Event()
        self._error: Exception | None = None
        self._wndproc_ref: WNDPROC | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._ready.clear()
        self._error = None
        self._thread = threading.Thread(target=self._run, name="RawMouseListener", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)
        if self._error:
            raise self._error

    def stop(self) -> None:
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._thread_id = 0
        self._hwnd = 0

    def _run(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        hinst = kernel32.GetModuleHandleW(None)
        class_name = f"MultiPlatformRawMouse_{self._thread_id}"

        def wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_INPUT:
                size = wintypes.UINT(0)
                user32.GetRawInputData(
                    wintypes.HANDLE(lparam),
                    RID_INPUT,
                    None,
                    ctypes.byref(size),
                    ctypes.sizeof(RAWINPUTHEADER),
                )
                if size.value >= ctypes.sizeof(RAWINPUT_MOUSE):
                    buf = (ctypes.c_byte * size.value)()
                    copied = user32.GetRawInputData(
                        wintypes.HANDLE(lparam),
                        RID_INPUT,
                        buf,
                        ctypes.byref(size),
                        ctypes.sizeof(RAWINPUTHEADER),
                    )
                    if copied >= ctypes.sizeof(RAWINPUT_MOUSE):
                        raw = ctypes.cast(buf, ctypes.POINTER(RAWINPUT_MOUSE)).contents
                        if raw.header.dwType == RIM_TYPEMOUSE:
                            # Relative movement (bit 0 == 0 means MOUSE_MOVE_RELATIVE)
                            if (raw.mouse.usFlags & 0x01) == 0:
                                dx = int(raw.mouse.lLastX)
                                dy = int(raw.mouse.lLastY)
                                if dx != 0 or dy != 0:
                                    self._on_delta(dx, dy)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(wndproc)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = class_name

        if not user32.RegisterClassExW(ctypes.byref(wc)):
            self._error = OSError("RegisterClassExW failed for RawMouseListener")
            self._ready.set()
            return

        hwnd = user32.CreateWindowExW(
            0, class_name, "", 0, 0, 0, 0, 0, HWND_MESSAGE, None, hinst, None
        )
        if not hwnd:
            self._error = OSError("CreateWindowExW failed for RawMouseListener")
            self._ready.set()
            return

        self._hwnd = int(hwnd)
        rid = RAWINPUTDEVICE()
        rid.usUsagePage = 0x01  # Generic Desktop Controls
        rid.usUsage = 0x02      # Mouse
        rid.dwFlags = RIDEV_INPUTSINK
        rid.hwndTarget = hwnd

        if not user32.RegisterRawInputDevices(
            ctypes.byref(rid), 1, ctypes.sizeof(RAWINPUTDEVICE)
        ):
            user32.DestroyWindow(hwnd)
            self._error = OSError("RegisterRawInputDevices failed")
            self._ready.set()
            return

        self._ready.set()

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        user32.DestroyWindow(hwnd)
        user32.UnregisterClassW(class_name, hinst)
