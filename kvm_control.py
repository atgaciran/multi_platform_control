"""
Multi-Platform Control (Windows PC <-> Android Tablet Two-Way KVM via scrcpy UHID)
Uses scrcpy's native UHID keyboard & mouse mode over ADB (USB or Wi-Fi) or OTG,
paired with 2D shared-edge crossing (PC -> Tablet and Tablet -> PC via Win32 Raw Input).
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wintypes
import glob
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional, Tuple

from layout_engine import (
    KvmConfig,
    is_pc_cursor_on_shared_edge,
    pc_to_tablet_entry,
    tablet_to_pc_return,
)
from raw_mouse import RawMouseListener

WINDOW_TITLE = "TabS6Lite-KVM"

# Win32 constants
SW_MINIMIZE = 6
SW_RESTORE = 9
SM_CXSCREEN = 0
SM_CYSCREEN = 1
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
LWA_ALPHA = 0x00000002
CURSOR_SHOWING = 0x00000001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11
VK_MENU = 0x12   # Alt
VK_LMENU = 0xA4  # Left Alt
VK_K = 0x4B

user32 = ctypes.windll.user32
try:
    user32.SetProcessDPIAware()
except Exception:
    pass


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class CURSORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hCursor", wintypes.HANDLE),
        ("ptScreenPos", POINT),
    ]


def find_scrcpy_and_adb() -> Tuple[Path, Path]:
    """Locate scrcpy.exe and adb.exe via PATH or WinGet Packages directory."""
    scrcpy_in_path = shutil.which("scrcpy")
    if scrcpy_in_path:
        scrcpy_path = Path(scrcpy_in_path).resolve()
        adb_sibling = scrcpy_path.parent / "adb.exe"
        if adb_sibling.exists():
            return scrcpy_path, adb_sibling
        adb_in_path = shutil.which("adb")
        if adb_in_path:
            return scrcpy_path, Path(adb_in_path).resolve()

    local_app_data = os.environ.get("LOCALAPPDATA", "")
    pattern = os.path.join(
        local_app_data,
        "Microsoft",
        "WinGet",
        "Packages",
        "Genymobile.scrcpy*",
        "scrcpy-*",
        "scrcpy.exe",
    )
    matches = sorted(glob.glob(pattern), reverse=True)
    for match in matches:
        scrcpy_path = Path(match)
        adb_path = scrcpy_path.parent / "adb.exe"
        if adb_path.exists():
            return scrcpy_path, adb_path

    raise FileNotFoundError(
        "scrcpy.exe bulunamadi. Kurmak icin: winget install Genymobile.scrcpy"
    )


def run_adb(adb_path: Path, args: list[str], capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(adb_path), *args],
        capture_output=capture,
        text=True,
        check=False,
    )


def list_adb_devices(adb_path: Path) -> list[Tuple[str, str]]:
    res = run_adb(adb_path, ["devices"])
    devices: list[Tuple[str, str]] = []
    for line in res.stdout.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) >= 2:
            devices.append((parts[0], parts[1]))
    return devices


def get_cursor_pos() -> Tuple[int, int]:
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def get_screen_size() -> Tuple[int, int]:
    return user32.GetSystemMetrics(SM_CXSCREEN), user32.GetSystemMetrics(SM_CYSCREEN)


def find_kvm_window() -> int:
    return int(user32.FindWindowW(None, WINDOW_TITLE))


def is_window_foreground(hwnd: int) -> bool:
    return hwnd != 0 and int(user32.GetForegroundWindow()) == hwnd


def is_left_alt_down() -> bool:
    return (user32.GetAsyncKeyState(VK_LMENU) & 0x8000) != 0


def is_any_other_key_down() -> bool:
    """True if any keyboard key other than Left Alt (0xA4) / generic Alt (0x12) is currently held."""
    for vk in range(0x08, 0xFF):
        if vk in (VK_MENU, VK_LMENU):
            continue
        if (user32.GetAsyncKeyState(vk) & 0x8000) != 0:
            return True
    return False


def is_cursor_hidden() -> bool:
    """Return True when the OS cursor is hidden (scrcpy UHID relative mouse capture)."""
    ci = CURSORINFO()
    ci.cbSize = ctypes.sizeof(CURSORINFO)
    if not user32.GetCursorInfo(ctypes.byref(ci)):
        return False
    return (ci.flags & CURSOR_SHOWING) == 0


def make_window_stealth(hwnd: int) -> None:
    """Make the KVM window nearly invisible (alpha=1, still clickable) and hide from Alt+Tab."""
    if not hwnd:
        return
    ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style | WS_EX_LAYERED | WS_EX_TOOLWINDOW)
    user32.SetLayeredWindowAttributes(hwnd, 0, 1, LWA_ALPHA)


def minimize_kvm_window(hwnd: int) -> None:
    if hwnd:
        user32.ShowWindow(hwnd, SW_MINIMIZE)


def send_left_alt_tap() -> None:
    """Tap Left Alt to instruct scrcpy to ungrab the UHID mouse cleanly."""
    user32.keybd_event(VK_LMENU, 0x38, 0, 0)
    time.sleep(0.015)
    user32.keybd_event(VK_LMENU, 0x38, KEYEVENTF_KEYUP, 0)


def focus_and_grab_kvm(hwnd: int) -> bool:
    """Bring the scrcpy KVM window to foreground and click inside to grab UHID mouse."""
    if not hwnd:
        return False
    user32.ShowWindow(hwnd, SW_RESTORE)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.05)

    rect = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False

    cx = (rect.left + rect.right) // 2
    cy = (rect.top + rect.bottom) // 2
    user32.SetCursorPos(cx, cy)
    time.sleep(0.015)
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.015)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    return True


def build_scrcpy_cmd(
    scrcpy_path: Path, cfg: KvmConfig, serial: Optional[str] = None
) -> list[str]:
    cmd = [
        str(scrcpy_path),
        f"--window-title={WINDOW_TITLE}",
        "--window-width=160",
        "--window-height=160",
    ]
    if not cfg.visible:
        cmd.append("--window-borderless")

    if cfg.mode == "otg":
        cmd.append("--otg")
        return cmd

    cmd.extend(
        [
            "--no-video",
            "--no-audio",
            "--keyboard=uhid",
            "--mouse=uhid",
        ]
    )

    if cfg.mode == "usb":
        cmd.append("--select-usb")
    elif cfg.mode == "wifi":
        if cfg.wifi_ip:
            cmd.append(f"--tcpip={cfg.wifi_ip}")
        else:
            cmd.append("--tcpip")

    if serial:
        cmd.append(f"--serial={serial}")

    return cmd


class KvmSession:
    """
    Runs scrcpy + two-way 2D shared-edge switcher (PC <-> Tablet).
    Can be controlled from CLI or live from kvm_gui.py.
    """

    def __init__(
        self,
        cfg: KvmConfig,
        serial: Optional[str] = None,
        on_status: Optional[Callable[[str], None]] = None,
        on_exit: Optional[Callable[[int], None]] = None,
    ) -> None:
        self.cfg = cfg
        self.serial = serial
        self.on_status = on_status
        self.on_exit = on_exit

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._proc: Optional[subprocess.Popen] = None
        self._raw_listener: Optional[RawMouseListener] = None
        self._thread: Optional[threading.Thread] = None

        # Virtual tablet cursor tracker state (protected by _lock)
        self._in_tablet_mode = False
        self._tab_x = 0.0
        self._tab_y = 0.0
        self._overshoot = 0.0
        self._return_requested = False

    def update_config(self, new_cfg: KvmConfig) -> None:
        with self._lock:
            self.cfg = new_cfg

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _emit_status(self, msg: str) -> None:
        if self.on_status:
            try:
                self.on_status(msg)
            except Exception:
                pass

    def _on_raw_mouse_delta(self, dx: int, dy: int) -> None:
        with self._lock:
            if not self._in_tablet_mode or self._return_requested:
                return

            cfg = self.cfg
            if not cfg.auto_edge_switch or cfg.side == "none":
                return

            tw, th = cfg.tablet_dims()
            gain = max(0.2, float(cfg.return_gain))
            nx = self._tab_x + dx * gain
            ny = self._tab_y + dy * gain

            # Clamp within tablet bounds
            self._tab_x = max(0.0, min(float(tw), nx))
            self._tab_y = max(0.0, min(float(th), ny))

            # Detect overshoot across the touching edge back toward PC
            if cfg.side == "right":
                # Tablet is to the right of PC -> Tablet's LEFT edge returns to PC
                if self._tab_x <= 0.0 and dx < 0:
                    self._overshoot += -dx
                elif dx > 0 or self._tab_x > 25.0:
                    self._overshoot = 0.0
            elif cfg.side == "left":
                # Tablet is to the left of PC -> Tablet's RIGHT edge returns to PC
                if self._tab_x >= float(tw) and dx > 0:
                    self._overshoot += dx
                elif dx < 0 or self._tab_x < float(tw) - 25.0:
                    self._overshoot = 0.0
            elif cfg.side == "top":
                # Tablet is above PC -> Tablet's BOTTOM edge returns to PC
                if self._tab_y >= float(th) and dy > 0:
                    self._overshoot += dy
                elif dy < 0 or self._tab_y < float(th) - 25.0:
                    self._overshoot = 0.0
            elif cfg.side == "bottom":
                # Tablet is below PC -> Tablet's TOP edge returns to PC
                if self._tab_y <= 0.0 and dy < 0:
                    self._overshoot += -dy
                elif dy > 0 or self._tab_y > 25.0:
                    self._overshoot = 0.0

            if self._overshoot >= max(5, int(cfg.return_overshoot)):
                self._return_requested = True

    def start(self) -> None:
        if self.is_running():
            return
        scrcpy_path, _ = find_scrcpy_and_adb()
        cmd = build_scrcpy_cmd(scrcpy_path, self.cfg, serial=self.serial)
        print(f"[KVM] Calistiriliyor: {' '.join(cmd)}")

        self._stop_event.clear()
        self._proc = subprocess.Popen(cmd)

        try:
            self._raw_listener = RawMouseListener(self._on_raw_mouse_delta)
            self._raw_listener.start()
        except Exception as exc:
            print(f"[UYARI] Raw Input dinleyici baslatilamadi (sadece Sol Alt ile donus aktif): {exc}")
            self._raw_listener = None

        self._thread = threading.Thread(target=self._loop, name="KvmSessionLoop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        if self._raw_listener:
            self._raw_listener.stop()
            self._raw_listener = None
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=2.0)

    def wait(self) -> int:
        if self._thread:
            try:
                while self._thread.is_alive():
                    self._thread.join(timeout=0.2)
            except KeyboardInterrupt:
                print("\n[KVM] Kapatiliyor...")
                self.stop()
        return (self._proc.returncode or 0) if self._proc else 0

    def _loop(self) -> None:
        assert self._proc is not None
        self._emit_status("PC Modu")

        edge_enter_time: Optional[float] = None
        last_release_time = 0.0
        lalt_down = False
        lalt_down_time = 0.0
        lalt_dirty = False
        initialized_hwnd = 0
        seen_hidden_cursor = False
        enter_tablet_time = 0.0

        def enter_tablet(hwnd: int) -> None:
            nonlocal seen_hidden_cursor, enter_tablet_time
            x, y = get_cursor_pos()
            det_w, det_h = get_screen_size()
            with self._lock:
                cfg = self.cfg
                pc_w, pc_h = cfg.pc_dims(det_w, det_h)
                tx, ty = pc_to_tablet_entry(x, y, pc_w, pc_h, cfg)
                self._tab_x = tx
                self._tab_y = ty
                self._overshoot = 0.0
                self._return_requested = False

            if focus_and_grab_kvm(hwnd):
                with self._lock:
                    self._in_tablet_mode = True
                seen_hidden_cursor = False
                enter_tablet_time = time.monotonic()
                self._emit_status("Tablet Modu")

        def leave_tablet(hwnd: int, inject_alt: bool) -> None:
            nonlocal seen_hidden_cursor, last_release_time, edge_enter_time
            with self._lock:
                self._in_tablet_mode = False
                self._return_requested = False
                self._overshoot = 0.0
                tx, ty = self._tab_x, self._tab_y
                cfg = self.cfg

            seen_hidden_cursor = False
            last_release_time = time.monotonic()
            edge_enter_time = None

            if inject_alt:
                send_left_alt_tap()
                time.sleep(0.025)

            if not cfg.visible:
                minimize_kvm_window(hwnd)

            if cfg.auto_edge_switch:
                det_w, det_h = get_screen_size()
                pc_w, pc_h = cfg.pc_dims(det_w, det_h)
                rx, ry = tablet_to_pc_return(tx, ty, pc_w, pc_h, cfg)
                user32.SetCursorPos(rx, ry)
            self._emit_status("PC Modu")

        while not self._stop_event.is_set() and self._proc.poll() is None:
            hwnd = find_kvm_window()

            with self._lock:
                cfg = self.cfg
                in_tab = self._in_tablet_mode
                ret_req = self._return_requested

            if hwnd and hwnd != initialized_hwnd:
                initialized_hwnd = hwnd
                if not cfg.visible:
                    make_window_stealth(hwnd)
                    minimize_kvm_window(hwnd)

            fg = is_window_foreground(hwnd)

            if in_tab:
                lalt_down = is_left_alt_down()
                lalt_dirty = True
                now = time.monotonic()
                hidden = is_cursor_hidden()
                if hidden:
                    seen_hidden_cursor = True

                if ret_req:
                    # Tablet edge crossed back toward PC!
                    leave_tablet(hwnd, inject_alt=True)
                elif not fg:
                    leave_tablet(hwnd, inject_alt=False)
                elif seen_hidden_cursor and not hidden and (now - enter_tablet_time >= 0.2):
                    # User manually pressed Left Alt
                    leave_tablet(hwnd, inject_alt=False)

                time.sleep(0.015)
                continue

            # Single-key toggle: solo Left Alt tap (ignores Alt+Tab, Alt+F4, AltGr)
            now = time.monotonic()
            alt_now = is_left_alt_down()
            if alt_now and not lalt_down:
                lalt_down = True
                lalt_down_time = now
                lalt_dirty = is_any_other_key_down()
            elif alt_now and lalt_down:
                if not lalt_dirty and is_any_other_key_down():
                    lalt_dirty = True
            elif not alt_now and lalt_down:
                lalt_down = False
                if (
                    not lalt_dirty
                    and (now - lalt_down_time) < 0.5
                    and (now - last_release_time) >= 0.35
                    and hwnd
                    and not fg
                ):
                    enter_tablet(hwnd)
                    time.sleep(0.015)
                    continue

            # Shared-edge trigger: PC -> Tablet (only when auto_edge_switch is enabled)
            if cfg.auto_edge_switch and cfg.side != "none" and hwnd and not fg:
                now = time.monotonic()
                dwell_sec = max(0.03, cfg.dwell_ms / 1000.0)
                if now - last_release_time >= 0.45:
                    x, y = get_cursor_pos()
                    det_w, det_h = get_screen_size()
                    pc_w, pc_h = cfg.pc_dims(det_w, det_h)
                    if is_pc_cursor_on_shared_edge(x, y, pc_w, pc_h, cfg):
                        if edge_enter_time is None:
                            edge_enter_time = now
                        elif now - edge_enter_time >= dwell_sec:
                            enter_tablet(hwnd)
                            edge_enter_time = None
                    else:
                        edge_enter_time = None

            time.sleep(0.015)

        if self._raw_listener:
            self._raw_listener.stop()
            self._raw_listener = None

        code = self._proc.returncode if self._proc.returncode is not None else 0
        self._emit_status("Durduruldu")
        if self.on_exit:
            try:
                self.on_exit(code)
            except Exception:
                pass


def main() -> int:
    cfg = KvmConfig.load()

    parser = argparse.ArgumentParser(
        description="Windows PC <-> Samsung Galaxy Tab S6 Lite (scrcpy UHID Two-Way KVM)"
    )
    parser.add_argument(
        "--mode",
        choices=["usb", "wifi", "otg"],
        default=None,
        help="Baglanti modu: usb (ADB), wifi (Kablosuz ADB), otg (USB Debugging gerekmez)",
    )
    parser.add_argument(
        "--edge",
        choices=["right", "left", "top", "bottom", "none"],
        default=None,
        help="Tabletin PC'ye gore konumu (varsayilan: kvm_config.json ayari)",
    )
    parser.add_argument(
        "--dwell-ms",
        type=int,
        default=None,
        help="PC kenarinda bekleme suresi ms",
    )
    parser.add_argument(
        "--ip",
        default=None,
        help="Wi-Fi ADB icin tablet IP:port (orn: 192.168.1.42:5555)",
    )
    parser.add_argument(
        "--serial",
        default=None,
        help="Birden fazla cihaz varsa ADB seri numarasi",
    )
    parser.add_argument(
        "--pair",
        nargs=2,
        metavar=("IP:PORT", "CODE"),
        help="Android 11+ Kablosuz Hata Ayiklama eslestirmesi yap ve cik",
    )
    parser.add_argument(
        "--devices",
        action="store_true",
        help="Bagli ADB cihazlarini listele ve cik",
    )
    parser.add_argument(
        "--keyboard-layout",
        action="store_true",
        help="Tablette Fiziksel Klavye duzeni ayarlarini (Turkce Q) ac ve cik",
    )
    parser.add_argument(
        "--visible",
        action="store_true",
        default=None,
        help="KVM penceresini gizlemeden/seffaflastirmadan gorunur calistir",
    )

    args = parser.parse_args()

    try:
        _, adb_path = find_scrcpy_and_adb()
    except FileNotFoundError as exc:
        print(f"[HATA] {exc}", file=sys.stderr)
        return 1

    if args.devices:
        devs = list_adb_devices(adb_path)
        if not devs:
            print("Bagli ADB cihazi bulunamadi.")
        else:
            print("Bagli ADB cihazlari:")
            for serial, state in devs:
                print(f"  - {serial} ({state})")
        return 0

    if args.pair:
        ip_port, code = args.pair
        res = run_adb(adb_path, ["pair", ip_port, code], capture=False)
        return res.returncode

    if args.keyboard_layout:
        print("Tablette Fiziksel Klavye ayarlari aciliyor...")
        res = run_adb(
            adb_path,
            ["shell", "am", "start", "-a", "android.settings.HARD_KEYBOARD_SETTINGS"],
            capture=False,
        )
        return res.returncode

    if args.mode is not None:
        cfg.mode = args.mode
    if args.edge is not None:
        cfg.side = args.edge
    if args.dwell_ms is not None:
        cfg.dwell_ms = args.dwell_ms
    if args.ip is not None:
        cfg.wifi_ip = args.ip
    if args.visible is not None:
        cfg.visible = args.visible

    if cfg.mode in ("usb", "wifi") and not cfg.wifi_ip:
        devs = list_adb_devices(adb_path)
        if not devs:
            print(
                "[UYARI] Su an bagli ADB cihazi gorunmuyor.\n"
                "  1. Tablette Gelistirici Secenekleri -> USB Hata Ayiklama acik olmali.\n"
                "  2. Tableti USB kablo ile baglayip ekrandaki izni onaylayin.\n"
                "  3. Kablosuz baglanti icin start_wifi_lan.bat veya start_gui.bat kullanin.\n"
            )

    print(
        f"[KVM] Tablet konumu: {cfg.side} (offset={cfg.offset:+.2f}, yon={cfg.orientation}, gain={cfg.return_gain:.2f})"
    )
    print("[KVM] PC <-> Tablet gecisi: Tek tus Sol Alt (Alt+Tab / AltGr bozulmaz).")

    session = KvmSession(cfg, serial=args.serial)
    session.start()
    return session.wait()


if __name__ == "__main__":
    raise SystemExit(main())
