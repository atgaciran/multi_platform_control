"""
Remote Input Agent for Windows and Linux targets (zero external pip dependencies!).
Run this on the secondary Windows or Linux PC on the same LAN:
    python remote_agent.py --pin 1234 --port 24800

- Windows: Uses Win32 SendInput (ctypes) for mouse & keyboard injection.
- Linux:   Uses /dev/uinput (works on BOTH X11 and Wayland!) via pure ioctl,
           with automatic release of all pressed keys on disconnect.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import platform
import secrets
import socket
import struct
import sys
import time
from typing import Set, Tuple

from lan_protocol import (
    DEFAULT_PORT,
    LineReader,
    scancode_to_linux_key,
    send_msg,
    verify_auth_sig,
)


def get_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


# ============================================================================
# Windows Input Injector (Win32 SendInput, stdlib ctypes only)
# ============================================================================
class WindowsInjector:
    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1
    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    MOUSEEVENTF_MIDDLEDOWN = 0x0020
    MOUSEEVENTF_MIDDLEUP = 0x0040
    MOUSEEVENTF_XDOWN = 0x0080
    MOUSEEVENTF_XUP = 0x0100
    MOUSEEVENTF_WHEEL = 0x0800
    XBUTTON1 = 0x0001
    XBUTTON2 = 0x0002

    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_SCANCODE = 0x0008

    def __init__(self, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self._pressed_keys: Set[Tuple[int, int]] = set()
        self._pressed_btns: Set[str] = set()
        self._user32 = ctypes.windll.user32
        try:
            self._user32.SetProcessDPIAware()
        except Exception:
            pass

        ULONG_PTR = ctypes.c_size_t

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", ctypes.c_long),
                ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_uint32),
                ("dwFlags", ctypes.c_uint32),
                ("time", ctypes.c_uint32),
                ("dwExtraInfo", ULONG_PTR),
            ]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", ctypes.c_uint16),
                ("wScan", ctypes.c_uint16),
                ("dwFlags", ctypes.c_uint32),
                ("time", ctypes.c_uint32),
                ("dwExtraInfo", ULONG_PTR),
            ]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [
                ("uMsg", ctypes.c_uint32),
                ("wParamL", ctypes.c_uint16),
                ("wParamH", ctypes.c_uint16),
            ]

        class _INPUT_UNION(ctypes.Union):
            _fields_ = [
                ("mi", MOUSEINPUT),
                ("ki", KEYBDINPUT),
                ("hi", HARDWAREINPUT),
            ]

        class INPUT(ctypes.Structure):
            _fields_ = [
                ("type", ctypes.c_uint32),
                ("u", _INPUT_UNION),
            ]

        self._INPUT = INPUT
        self._MOUSEINPUT = MOUSEINPUT
        self._KEYBDINPUT = KEYBDINPUT
        self._user32.SendInput.argtypes = [
            ctypes.c_uint,
            ctypes.POINTER(INPUT),
            ctypes.c_int,
        ]
        self._user32.SendInput.restype = ctypes.c_uint

    def screen_size(self) -> Tuple[int, int]:
        return int(self._user32.GetSystemMetrics(0)), int(self._user32.GetSystemMetrics(1))

    def _send(self, inp) -> None:
        if self.dry_run:
            return
        self._user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(self._INPUT))

    def move(self, dx: int, dy: int) -> None:
        inp = self._INPUT(type=self.INPUT_MOUSE)
        inp.u.mi = self._MOUSEINPUT(dx=dx, dy=dy, mouseData=0, dwFlags=self.MOUSEEVENTF_MOVE, time=0, dwExtraInfo=0)
        self._send(inp)

    def button(self, btn: str, down: bool) -> None:
        if down:
            self._pressed_btns.add(btn)
        else:
            self._pressed_btns.discard(btn)

        flags = 0
        data = 0
        if btn == "left":
            flags = self.MOUSEEVENTF_LEFTDOWN if down else self.MOUSEEVENTF_LEFTUP
        elif btn == "right":
            flags = self.MOUSEEVENTF_RIGHTDOWN if down else self.MOUSEEVENTF_RIGHTUP
        elif btn == "middle":
            flags = self.MOUSEEVENTF_MIDDLEDOWN if down else self.MOUSEEVENTF_MIDDLEUP
        elif btn == "x1":
            flags = self.MOUSEEVENTF_XDOWN if down else self.MOUSEEVENTF_XUP
            data = self.XBUTTON1
        elif btn == "x2":
            flags = self.MOUSEEVENTF_XDOWN if down else self.MOUSEEVENTF_XUP
            data = self.XBUTTON2
        else:
            return

        inp = self._INPUT(type=self.INPUT_MOUSE)
        inp.u.mi = self._MOUSEINPUT(dx=0, dy=0, mouseData=data, dwFlags=flags, time=0, dwExtraInfo=0)
        self._send(inp)

    def wheel(self, dy: int) -> None:
        inp = self._INPUT(type=self.INPUT_MOUSE)
        inp.u.mi = self._MOUSEINPUT(dx=0, dy=0, mouseData=dy & 0xFFFFFFFF, dwFlags=self.MOUSEEVENTF_WHEEL, time=0, dwExtraInfo=0)
        self._send(inp)

    def key(self, vk: int, sc: int, ext: int, down: bool) -> None:
        if down:
            self._pressed_keys.add((sc, ext))
        else:
            self._pressed_keys.discard((sc, ext))

        flags = self.KEYEVENTF_SCANCODE
        if ext:
            flags |= self.KEYEVENTF_EXTENDEDKEY
        if not down:
            flags |= self.KEYEVENTF_KEYUP

        inp = self._INPUT(type=self.INPUT_KEYBOARD)
        inp.u.ki = self._KEYBDINPUT(wVk=0, wScan=sc & 0xFFFF, dwFlags=flags, time=0, dwExtraInfo=0)
        self._send(inp)

    def reset(self) -> None:
        for sc, ext in list(self._pressed_keys):
            self.key(0, sc, ext, False)
        for btn in list(self._pressed_btns):
            self.button(btn, False)

    def close(self) -> None:
        self.reset()


# ============================================================================
# Linux Input Injector (/dev/uinput — works on both X11 and Wayland!)
# ============================================================================
class LinuxUinputInjector:
    EV_SYN = 0x00
    EV_KEY = 0x01
    EV_REL = 0x02
    SYN_REPORT = 0
    REL_X = 0x00
    REL_Y = 0x01
    REL_WHEEL = 0x08
    BTN_LEFT = 0x110
    BTN_RIGHT = 0x111
    BTN_MIDDLE = 0x112
    BTN_SIDE = 0x113
    BTN_EXTRA = 0x114

    UI_SET_EVBIT = 0x40045564
    UI_SET_KEYBIT = 0x40045565
    UI_SET_RELBIT = 0x40045566
    UI_DEV_CREATE = 0x5501
    UI_DEV_DESTROY = 0x5502

    def __init__(self, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self._pressed_keys: Set[int] = set()
        self._pressed_btns: Set[int] = set()
        self._fd = -1
        if not dry_run:
            self._open_uinput()

    def _open_uinput(self) -> None:
        import fcntl

        uinput_path = "/dev/uinput"
        if not os.path.exists(uinput_path):
            uinput_path = "/dev/input/uinput"
        try:
            self._fd = os.open(uinput_path, os.O_WRONLY | os.O_NONBLOCK)
        except PermissionError as exc:
            raise PermissionError(
                "Linux /dev/uinput erisim izni yok. Tek seferlik su komutu calistirin:\n"
                "  sudo usermod -aG input $USER && echo 'KERNEL==\"uinput\", GROUP=\"input\", MODE=\"0660\"' "
                "| sudo tee /etc/udev/rules.d/99-uinput.rules && sudo udevadm control --reload-rules && sudo udevadm trigger\n"
                "veya gecici olarak: sudo python3 remote_agent.py"
            ) from exc

        fcntl.ioctl(self._fd, self.UI_SET_EVBIT, self.EV_SYN)
        fcntl.ioctl(self._fd, self.UI_SET_EVBIT, self.EV_KEY)
        fcntl.ioctl(self._fd, self.UI_SET_EVBIT, self.EV_REL)

        for rel in (self.REL_X, self.REL_Y, self.REL_WHEEL):
            fcntl.ioctl(self._fd, self.UI_SET_RELBIT, rel)

        for btn in (self.BTN_LEFT, self.BTN_RIGHT, self.BTN_MIDDLE, self.BTN_SIDE, self.BTN_EXTRA):
            fcntl.ioctl(self._fd, self.UI_SET_KEYBIT, btn)

        for keycode in range(1, 248):
            fcntl.ioctl(self._fd, self.UI_SET_KEYBIT, keycode)

        # struct uinput_user_dev (80s name + id(4H) + ff_effects_max(I) + 4*64*i)
        uinput_user_dev = struct.pack(
            "80sHHHHI" + "i" * (64 * 4),
            b"MultiPlatformControl Virtual HID",
            0x03,   # BUS_USB
            0x1234, # vendor
            0x5678, # product
            1,      # version
            0,      # ff_effects_max
            *([0] * (64 * 4)),
        )
        os.write(self._fd, uinput_user_dev)
        fcntl.ioctl(self._fd, self.UI_DEV_CREATE)
        time.sleep(0.1)

    def screen_size(self) -> Tuple[int, int]:
        return 1920, 1080

    def _emit(self, ev_type: int, code: int, value: int) -> None:
        if self.dry_run or self._fd < 0:
            return
        # struct input_event on 64-bit Linux: long tv_sec, long tv_usec, H type, H code, i value
        ev = struct.pack("llHHi", 0, 0, ev_type, code, value)
        os.write(self._fd, ev)

    def _syn(self) -> None:
        self._emit(self.EV_SYN, self.SYN_REPORT, 0)

    def move(self, dx: int, dy: int) -> None:
        if dx:
            self._emit(self.EV_REL, self.REL_X, dx)
        if dy:
            self._emit(self.EV_REL, self.REL_Y, dy)
        self._syn()

    def button(self, btn: str, down: bool) -> None:
        mapping = {
            "left": self.BTN_LEFT,
            "right": self.BTN_RIGHT,
            "middle": self.BTN_MIDDLE,
            "x1": self.BTN_SIDE,
            "x2": self.BTN_EXTRA,
        }
        code = mapping.get(btn)
        if code is None:
            return
        if down:
            self._pressed_btns.add(code)
        else:
            self._pressed_btns.discard(code)
        self._emit(self.EV_KEY, code, 1 if down else 0)
        self._syn()

    def wheel(self, dy: int) -> None:
        steps = int(round(dy / 120.0)) or (1 if dy > 0 else -1)
        self._emit(self.EV_REL, self.REL_WHEEL, steps)
        self._syn()

    def key(self, vk: int, sc: int, ext: int, down: bool) -> None:
        code = scancode_to_linux_key(sc, ext)
        if code is None:
            return
        if down:
            self._pressed_keys.add(code)
        else:
            self._pressed_keys.discard(code)
        self._emit(self.EV_KEY, code, 1 if down else 0)
        self._syn()

    def reset(self) -> None:
        for code in list(self._pressed_keys):
            self._emit(self.EV_KEY, code, 0)
        self._pressed_keys.clear()
        for code in list(self._pressed_btns):
            self._emit(self.EV_KEY, code, 0)
        self._pressed_btns.clear()
        self._syn()

    def close(self) -> None:
        self.reset()
        if self._fd >= 0:
            import fcntl
            try:
                fcntl.ioctl(self._fd, self.UI_DEV_DESTROY)
            except Exception:
                pass
            os.close(self._fd)
            self._fd = -1


def create_injector(dry_run: bool = False):
    sys_name = platform.system().lower()
    if sys_name == "windows":
        return WindowsInjector(dry_run=dry_run)
    if sys_name == "linux":
        return LinuxUinputInjector(dry_run=dry_run)
    raise RuntimeError(f"Desteklenmeyen isletim sistemi: {platform.system()}")


def handle_client(conn: socket.socket, addr: Tuple[str, int], pin: str, injector) -> None:
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    reader = LineReader(conn)
    nonce = secrets.token_hex(16)
    w, h = injector.screen_size()

    send_msg(
        conn,
        {
            "t": "hello",
            "nonce": nonce,
            "os": platform.system().lower(),
            "w": w,
            "h": h,
        },
    )

    auth_msg = reader.recv_msg()
    if not auth_msg or auth_msg.get("t") != "auth" or not verify_auth_sig(pin, nonce, str(auth_msg.get("sig", ""))):
        send_msg(conn, {"t": "err", "msg": "bad_pin"})
        print(f"[AJAN] Yetkisiz baglanti reddedildi: {addr[0]}")
        return

    send_msg(conn, {"t": "ok"})
    print(f"[AJAN] Baglanti kabul edildi: {addr[0]}:{addr[1]}")

    try:
        while True:
            msg = reader.recv_msg()
            if msg is None:
                break
            t = msg.get("t")
            if t == "m":
                injector.move(int(msg.get("dx", 0)), int(msg.get("dy", 0)))
            elif t == "b":
                injector.button(str(msg.get("btn", "")), bool(msg.get("d", 0)))
            elif t == "w":
                injector.wheel(int(msg.get("dy", 0)))
            elif t == "k":
                injector.key(
                    int(msg.get("vk", 0)),
                    int(msg.get("sc", 0)),
                    int(msg.get("ext", 0)),
                    bool(msg.get("d", 0)),
                )
            elif t == "reset":
                injector.reset()
            elif t == "ping":
                send_msg(conn, {"t": "pong"})
    finally:
        injector.reset()
        print(f"[AJAN] Baglanti kapandi: {addr[0]}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Multi-Platform Control Remote Agent (Windows & Linux)"
    )
    parser.add_argument("--host", default="0.0.0.0", help="Dinlenecek adres (varsayilan: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"TCP portu (varsayilan: {DEFAULT_PORT})")
    parser.add_argument("--pin", default="1234", help="Baglanti guvenlik PIN'i (varsayilan: 1234)")
    parser.add_argument("--dry-run", action="store_true", help="Girdi enjekte etmeden test modu")
    args = parser.parse_args()

    injector = create_injector(dry_run=args.dry_run)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((args.host, args.port))
    srv.listen(4)

    local_ip = get_local_ip()
    print("========================================================")
    print(f"  Multi-Platform Control — Uzak Ajan ({platform.system()})")
    print("========================================================")
    print(f"  Adres : {local_ip}:{args.port}")
    print(f"  PIN   : {args.pin}")
    print("  Ana bilgisayardaki arayuzden bu IP:Port ve PIN ile ekleyin.")
    print("  Cikis : Ctrl+C\n")

    try:
        while True:
            conn, addr = srv.accept()
            with conn:
                try:
                    handle_client(conn, addr, args.pin, injector)
                except Exception as exc:
                    print(f"[AJAN] Istemci hatasi ({addr[0]}): {exc}")
    except KeyboardInterrupt:
        print("\n[AJAN] Kapatiliyor...")
    finally:
        srv.close()
        injector.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
