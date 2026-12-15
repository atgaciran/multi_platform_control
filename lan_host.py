"""
Windows Host LAN Client & Low-Level Input Grabber (WH_KEYBOARD_LL + WH_MOUSE_LL).
Forwards keyboard & mouse events over TCP to remote_agent.py on another Windows/Linux PC.
Zero external pip dependencies (ctypes + stdlib only).
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import queue
import socket
import threading
import time
from typing import Callable, Optional, Tuple

from lan_protocol import DEFAULT_PORT, LineReader, compute_auth_sig, send_msg

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_QUIT = 0x0012

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C

VK_ESCAPE = 0x1B
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
LLKHF_EXTENDED = 0x01
LLKHF_INJECTED = 0x10
LLMHF_INJECTED = 0x01

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


def parse_host_port(address: str, default_port: int = DEFAULT_PORT) -> Tuple[str, int]:
    addr = address.strip()
    if ":" in addr:
        host, port_str = addr.rsplit(":", 1)
        return host.strip(), int(port_str.strip())
    return addr, default_port


class LanAgentClient:
    """Authenticated TCP client for remote_agent.py with non-blocking async send queue."""

    def __init__(self, address: str, pin: str, timeout: float = 4.0) -> None:
        self.host, self.port = parse_host_port(address)
        self.pin = pin
        self.timeout = timeout
        self._sock: Optional[socket.socket] = None
        self._lock = threading.Lock()
        self._send_q: queue.SimpleQueue = queue.SimpleQueue()
        self._sender_thread: Optional[threading.Thread] = None
        self._connected = False
        self.remote_os = "unknown"
        self.remote_w = 1920
        self.remote_h = 1080

    def connect(self) -> None:
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(self.timeout)
        reader = LineReader(sock)

        hello = reader.recv_msg()
        if not hello or hello.get("t") != "hello":
            sock.close()
            raise ConnectionError("Gecersiz ajan yaniti (hello alinamadi).")

        nonce = str(hello.get("nonce", ""))
        self.remote_os = str(hello.get("os", "unknown"))
        self.remote_w = int(hello.get("w", 1920))
        self.remote_h = int(hello.get("h", 1080))

        send_msg(sock, {"t": "auth", "sig": compute_auth_sig(self.pin, nonce)})
        resp = reader.recv_msg()
        if not resp or resp.get("t") != "ok":
            sock.close()
            raise PermissionError("PIN dogrulamasi basarisiz (yanlis PIN).")

        sock.settimeout(None)
        with self._lock:
            self._sock = sock
            self._connected = True

        self._sender_thread = threading.Thread(
            target=self._sender_loop, name="LanAgentSender", daemon=True
        )
        self._sender_thread.start()

    def _sender_loop(self) -> None:
        while True:
            item = self._send_q.get()
            if item is None:
                break
            # Coalesce consecutive mouse move events to prevent lag bursts
            if item.get("t") == "m":
                dx = item["dx"]
                dy = item["dy"]
                next_item = None
                while not self._send_q.empty():
                    try:
                        peek = self._send_q.get_nowait()
                    except queue.Empty:
                        break
                    if peek is None:
                        next_item = None
                        self._send_q.put(None)
                        break
                    if peek.get("t") == "m":
                        dx += peek["dx"]
                        dy += peek["dy"]
                    else:
                        next_item = peek
                        break
                if dx or dy:
                    if not self._write_now({"t": "m", "dx": dx, "dy": dy}):
                        break
                if next_item is not None:
                    if not self._write_now(next_item):
                        break
            else:
                if not self._write_now(item):
                    break

    def _write_now(self, payload: dict) -> bool:
        with self._lock:
            sock = self._sock
            if sock is None:
                return False
        try:
            send_msg(sock, payload)
            return True
        except OSError:
            with self._lock:
                self._connected = False
                if self._sock is not None:
                    try:
                        self._sock.close()
                    except Exception:
                        pass
                    self._sock = None
            return False

    def is_connected(self) -> bool:
        with self._lock:
            return self._connected and self._sock is not None

    def _send(self, payload: dict) -> bool:
        if not self.is_connected():
            return False
        self._send_q.put(payload)
        return True

    def send_move(self, dx: int, dy: int) -> bool:
        return self._send({"t": "m", "dx": dx, "dy": dy})

    def send_button(self, btn: str, down: bool) -> bool:
        return self._send({"t": "b", "btn": btn, "d": 1 if down else 0})

    def send_wheel(self, dy: int) -> bool:
        return self._send({"t": "w", "dy": dy})

    def send_key(self, vk: int, sc: int, ext: int, down: bool) -> bool:
        return self._send({"t": "k", "vk": vk, "sc": sc, "ext": ext, "d": 1 if down else 0})

    def send_reset(self) -> None:
        self._send({"t": "reset"})

    def close(self) -> None:
        if self.is_connected():
            self._write_now({"t": "reset"})
        with self._lock:
            self._connected = False
            sock = self._sock
            self._sock = None
        self._send_q.put(None)
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass


class WinInputGrabber:
    """
    Captures local Windows keyboard & mouse via WH_KEYBOARD_LL / WH_MOUSE_LL
    and forwards them to a LanAgentClient.
    - Solo Left Alt tap OR Ctrl+Alt+Esc immediately calls on_release().
    """

    def __init__(
        self,
        client: LanAgentClient,
        on_release: Callable[[], None],
        on_delta: Optional[Callable[[int, int], None]] = None,
    ) -> None:
        self._client = client
        self._on_release = on_release
        self._on_delta = on_delta

        self._thread: Optional[threading.Thread] = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._active = False
        self._anchor_x = 0
        self._anchor_y = 0

        self._kb_hook = None
        self._ms_hook = None
        self._kb_proc_ref = None
        self._ms_proc_ref = None

        # Solo Left Alt state
        self._start_time = 0.0
        self._lalt_down = False
        self._lalt_dirty = False
        self._lalt_time = 0.0
        self._ctrl_down = False

    def start(self) -> None:
        if self._active:
            return
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        self._anchor_x, self._anchor_y = pt.x, pt.y
        self._start_time = time.monotonic()
        self._lalt_down = False
        self._lalt_dirty = False
        self._active = True
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="WinInputGrabber", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)

    def stop(self) -> None:
        self._active = False
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=2.0)
        self._thread = None
        self._thread_id = 0
        self._client.send_reset()

    def _trigger_release(self) -> None:
        self._active = False
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        threading.Thread(target=self._on_release, daemon=True).start()

    def _run(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()

        def kb_proc(nCode: int, wParam: int, lParam: int) -> int:
            if nCode >= 0 and self._active:
                info = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if info.flags & LLKHF_INJECTED:
                    return user32.CallNextHookEx(self._kb_hook, nCode, wParam, lParam)

                vk = int(info.vkCode)
                sc = int(info.scanCode)
                ext = 1 if (info.flags & LLKHF_EXTENDED) else 0
                is_down = wParam in (WM_KEYDOWN, WM_SYSKEYDOWN)

                if vk in (VK_LCONTROL, VK_RCONTROL):
                    self._ctrl_down = is_down

                # Emergency failsafe: Ctrl + Alt + Esc
                if is_down and vk == VK_ESCAPE and self._ctrl_down and self._lalt_down:
                    self._trigger_release()
                    return 1

                # Solo Left Alt tap detection (ignore tail events in first 200ms after grab)
                if vk == VK_LMENU:
                    now_t = time.monotonic()
                    if now_t - self._start_time < 0.20:
                        return 1
                    if is_down:
                        if not self._lalt_down:
                            self._lalt_down = True
                            self._lalt_dirty = False
                            self._lalt_time = now_t
                    else:
                        was_clean = self._lalt_down and not self._lalt_dirty and (now_t - self._lalt_time) < 0.5
                        self._lalt_down = False
                        if was_clean:
                            self._trigger_release()
                            return 1
                        # Forward release if it was used in a combo (e.g. Alt+Tab)
                        self._client.send_key(vk, sc, ext, False)
                    return 1

                # If Left Alt was held and user pressed another key (e.g. Alt+Tab),
                # send the buffered Left Alt down first so remote PC receives the combo.
                if self._lalt_down and not self._lalt_dirty and is_down:
                    self._lalt_dirty = True
                    self._client.send_key(VK_LMENU, 0x38, 0, True)

                if not self._client.send_key(vk, sc, ext, is_down):
                    self._trigger_release()
                    return 1
                return 1
            return user32.CallNextHookEx(self._kb_hook, nCode, wParam, lParam)

        def ms_proc(nCode: int, wParam: int, lParam: int) -> int:
            if nCode >= 0 and self._active:
                info = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                if info.flags & LLMHF_INJECTED:
                    return user32.CallNextHookEx(self._ms_hook, nCode, wParam, lParam)

                ok = True
                if wParam == WM_MOUSEMOVE:
                    dx = int(info.pt.x - self._anchor_x)
                    dy = int(info.pt.y - self._anchor_y)
                    if dx != 0 or dy != 0:
                        ok = self._client.send_move(dx, dy)
                        if self._on_delta:
                            self._on_delta(dx, dy)
                elif wParam == WM_LBUTTONDOWN:
                    ok = self._client.send_button("left", True)
                elif wParam == WM_LBUTTONUP:
                    ok = self._client.send_button("left", False)
                elif wParam == WM_RBUTTONDOWN:
                    ok = self._client.send_button("right", True)
                elif wParam == WM_RBUTTONUP:
                    ok = self._client.send_button("right", False)
                elif wParam == WM_MBUTTONDOWN:
                    ok = self._client.send_button("middle", True)
                elif wParam == WM_MBUTTONUP:
                    ok = self._client.send_button("middle", False)
                elif wParam == WM_MOUSEWHEEL:
                    delta = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value
                    ok = self._client.send_wheel(int(delta))
                elif wParam in (WM_XBUTTONDOWN, WM_XBUTTONUP):
                    xbtn = (info.mouseData >> 16) & 0xFFFF
                    btn_name = "x1" if xbtn == 1 else "x2"
                    ok = self._client.send_button(btn_name, wParam == WM_XBUTTONDOWN)

                if not ok:
                    self._trigger_release()
                return 1
            return user32.CallNextHookEx(self._ms_hook, nCode, wParam, lParam)

        self._kb_proc_ref = HOOKPROC(kb_proc)
        self._ms_proc_ref = HOOKPROC(ms_proc)
        self._kb_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kb_proc_ref, None, 0)
        self._ms_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._ms_proc_ref, None, 0)
        self._ready.set()

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._kb_hook:
            user32.UnhookWindowsHookEx(self._kb_hook)
            self._kb_hook = None
        if self._ms_hook:
            user32.UnhookWindowsHookEx(self._ms_hook)
            self._ms_hook = None
