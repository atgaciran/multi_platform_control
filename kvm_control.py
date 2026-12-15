"""
Multi-Platform Control (Windows PC <-> Android + Windows/Linux LAN KVM).
- Android targets: scrcpy UHID keyboard & mouse over ADB (USB / Wi-Fi) or USB OTG.
- Windows / Linux targets: authenticated TCP LAN client (lan_host.py -> remote_agent.py).
- Single-key Left Alt tap cycles cleanly across PC and all connected devices.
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
from typing import Callable, Dict, List, Optional, Tuple

from lan_host import LanAgentClient, WinInputGrabber
from layout_engine import DeviceConfig, KvmConfig

# Win32 constants
SW_MINIMIZE = 6
SW_RESTORE = 9
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
LWA_ALPHA = 0x00000002
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_SHOWWINDOW = 0x0040
CURSOR_SHOWING = 0x00000001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
VK_MENU = 0x12
VK_LMENU = 0xA4  # Left Alt

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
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


def window_title_for(dev_id: str) -> str:
    return f"MPC-KVM-{dev_id}"


def find_window(title: str) -> int:
    return int(user32.FindWindowW(None, title))


def is_window_foreground(hwnd: int) -> bool:
    return hwnd != 0 and int(user32.GetForegroundWindow()) == hwnd


def is_left_alt_down() -> bool:
    return (user32.GetAsyncKeyState(VK_LMENU) & 0x8000) != 0


def is_any_other_key_down() -> bool:
    for vk in range(0x08, 0xFF):
        if vk in (VK_MENU, VK_LMENU):
            continue
        if (user32.GetAsyncKeyState(vk) & 0x8000) != 0:
            return True
    return False


def is_cursor_hidden() -> bool:
    ci = CURSORINFO()
    ci.cbSize = ctypes.sizeof(CURSORINFO)
    if not user32.GetCursorInfo(ctypes.byref(ci)):
        return False
    return (ci.flags & CURSOR_SHOWING) == 0


def make_window_stealth(hwnd: int) -> None:
    if not hwnd:
        return
    ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style | WS_EX_LAYERED | WS_EX_TOOLWINDOW)
    user32.SetLayeredWindowAttributes(hwnd, 0, 1, LWA_ALPHA)


def minimize_window(hwnd: int) -> None:
    if hwnd:
        user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE)
        user32.ShowWindow(hwnd, SW_MINIMIZE)


def force_foreground(hwnd: int) -> bool:
    if not hwnd:
        return False

    fg_hwnd = user32.GetForegroundWindow()
    my_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
    target_tid = user32.GetWindowThreadProcessId(hwnd, None)

    attached_fg = False
    attached_target = False
    try:
        if fg_tid and fg_tid != my_tid:
            attached_fg = bool(user32.AttachThreadInput(my_tid, fg_tid, True))
        if target_tid and target_tid != my_tid and target_tid != fg_tid:
            attached_target = bool(user32.AttachThreadInput(my_tid, target_tid, True))

        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetWindowPos(
            hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
        )
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetActiveWindow(hwnd)
    finally:
        if attached_target:
            user32.AttachThreadInput(my_tid, target_tid, False)
        if attached_fg:
            user32.AttachThreadInput(my_tid, fg_tid, False)

    return True


def focus_and_grab_window(hwnd: int) -> bool:
    if not force_foreground(hwnd):
        return False
    time.sleep(0.06)

    rect = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False

    cx = (rect.left + rect.right) // 2
    cy = (rect.top + rect.bottom) // 2
    user32.SetCursorPos(cx, cy)
    time.sleep(0.02)
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.02)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    return True


def build_scrcpy_cmd(
    scrcpy_path: Path, dev: DeviceConfig, visible: bool, serial: Optional[str] = None
) -> list[str]:
    cmd = [
        str(scrcpy_path),
        f"--window-title={window_title_for(dev.id)}",
        "--window-width=160",
        "--window-height=160",
    ]
    if not visible:
        cmd.append("--window-borderless")

    if dev.adb_mode == "otg":
        cmd.append("--otg")
        return cmd

    cmd.extend(["--no-video", "--no-audio", "--keyboard=uhid", "--mouse=uhid"])

    if dev.adb_mode == "usb":
        cmd.append("--select-usb")
    elif dev.adb_mode == "wifi":
        if dev.wifi_ip:
            cmd.append(f"--tcpip={dev.wifi_ip}")
        else:
            cmd.append("--tcpip")

    if serial:
        cmd.append(f"--serial={serial}")
    return cmd


class KvmSession:
    """
    Multi-device KVM orchestrator (Left Alt single-key switching).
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
        self._thread: Optional[threading.Thread] = None

        self._scrcpy_procs: Dict[str, subprocess.Popen] = {}
        self._lan_clients: Dict[str, LanAgentClient] = {}
        self._active_grabber: Optional[WinInputGrabber] = None

        self._active_dev_id: Optional[str] = None
        self._pending_cycle = False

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

    def _get_device(self, dev_id: str) -> Optional[DeviceConfig]:
        for d in self.cfg.devices:
            if d.id == dev_id:
                return d
        return None

    def _connected_device_ids(self) -> List[str]:
        ids: List[str] = []
        for d in self.cfg.devices:
            if not d.enabled:
                continue
            if d.kind == "android":
                proc = self._scrcpy_procs.get(d.id)
                if proc is not None and proc.poll() is None:
                    ids.append(d.id)
            elif d.kind == "lan":
                client = self._lan_clients.get(d.id)
                if client is not None and client.is_connected():
                    ids.append(d.id)
        return ids

    def start(self) -> None:
        if self.is_running():
            return

        self._stop_event.clear()
        enabled_devs = [d for d in self.cfg.devices if d.enabled]
        if not enabled_devs:
            raise RuntimeError("En az bir aktif cihaz olmali.")

        has_android = any(d.kind == "android" for d in enabled_devs)
        scrcpy_path: Optional[Path] = None
        if has_android:
            scrcpy_path, _ = find_scrcpy_and_adb()

        started_any = False
        errors: List[str] = []

        for dev in enabled_devs:
            if dev.kind == "android" and scrcpy_path is not None:
                cmd = build_scrcpy_cmd(scrcpy_path, dev, self.cfg.visible, serial=self.serial)
                print(f"[KVM] Android baslatiliyor ({dev.name}): {' '.join(cmd)}")
                self._scrcpy_procs[dev.id] = subprocess.Popen(cmd)
                started_any = True
            elif dev.kind == "lan":
                print(f"[KVM] LAN ajanina baglaniliyor ({dev.name} -> {dev.lan_address})...")
                client = LanAgentClient(dev.lan_address, dev.lan_pin)
                try:
                    client.connect()
                    self._lan_clients[dev.id] = client
                    started_any = True
                    print(f"[KVM] LAN baglandi ({dev.name}): {client.remote_os}")
                except Exception as exc:
                    err = f"{dev.name} ({dev.lan_address}): {exc}"
                    print(f"[UYARI] {err}")
                    errors.append(err)

        if not started_any:
            raise RuntimeError(
                "Hicbir cihaza baglanilamadi.\n" + ("\n".join(errors) if errors else "")
            )

        self._thread = threading.Thread(target=self._loop, name="KvmSessionLoop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._active_grabber:
            self._active_grabber.stop()
            self._active_grabber = None
        for proc in list(self._scrcpy_procs.values()):
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
        self._scrcpy_procs.clear()
        for client in list(self._lan_clients.values()):
            client.close()
        self._lan_clients.clear()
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
        return 0

    def _loop(self) -> None:
        self._emit_status("PC Modu")

        initialized_hwnds: Dict[str, int] = {}
        last_release_time = 0.0
        lalt_down = False
        lalt_down_time = 0.0
        lalt_dirty = False
        seen_hidden_cursor = False
        enter_time = 0.0

        def enter_device(dev_id: str) -> bool:
            nonlocal seen_hidden_cursor, enter_time
            dev = self._get_device(dev_id)
            if not dev:
                return False

            with self._lock:
                self._pending_cycle = False

            if dev.kind == "android":
                hwnd = find_window(window_title_for(dev.id))
                if not hwnd or not focus_and_grab_window(hwnd):
                    return False
                with self._lock:
                    self._active_dev_id = dev.id
                seen_hidden_cursor = False
                enter_time = time.monotonic()
                self._emit_status(f"Aktif: {dev.name}")
                return True

            if dev.kind == "lan":
                client = self._lan_clients.get(dev.id)
                if not client or not client.is_connected():
                    return False

                def _on_lan_release() -> None:
                    with self._lock:
                        self._pending_cycle = True

                grabber = WinInputGrabber(client, on_release=_on_lan_release)
                self._active_grabber = grabber
                with self._lock:
                    self._active_dev_id = dev.id
                grabber.start()
                enter_time = time.monotonic()
                self._emit_status(f"Aktif: {dev.name}")
                return True

            return False

        def leave_device() -> Optional[str]:
            nonlocal seen_hidden_cursor, last_release_time
            with self._lock:
                prev_id = self._active_dev_id
                self._active_dev_id = None
                self._pending_cycle = False
                cfg = self.cfg

            dev = self._get_device(prev_id) if prev_id else None
            seen_hidden_cursor = False
            last_release_time = time.monotonic()

            if dev and dev.kind == "android":
                hwnd = find_window(window_title_for(dev.id))
                if not cfg.visible and hwnd:
                    minimize_window(hwnd)
            elif dev and dev.kind == "lan":
                if self._active_grabber:
                    self._active_grabber.stop()
                    self._active_grabber = None

            self._emit_status("PC Modu")
            return prev_id

        def cycle_next(from_dev_id: Optional[str]) -> None:
            connected = self._connected_device_ids()
            if not connected:
                return
            if from_dev_id is None:
                enter_device(connected[0])
            else:
                try:
                    idx = connected.index(from_dev_id)
                except ValueError:
                    return
                if idx + 1 < len(connected):
                    enter_device(connected[idx + 1])

        while not self._stop_event.is_set():
            connected = self._connected_device_ids()
            if not connected:
                break

            with self._lock:
                cfg = self.cfg
                active_id = self._active_dev_id
                pend_cycle = self._pending_cycle

            for dev in cfg.devices:
                if dev.kind == "android" and dev.enabled:
                    hwnd = find_window(window_title_for(dev.id))
                    if hwnd and initialized_hwnds.get(dev.id) != hwnd:
                        initialized_hwnds[dev.id] = hwnd
                        if not cfg.visible:
                            make_window_stealth(hwnd)
                            minimize_window(hwnd)

            if active_id is not None:
                dev = self._get_device(active_id)
                lalt_down = is_left_alt_down()
                lalt_dirty = True

                if dev and dev.kind == "android":
                    hwnd = find_window(window_title_for(dev.id))
                    fg = is_window_foreground(hwnd)
                    now = time.monotonic()
                    hidden = is_cursor_hidden()
                    if hidden:
                        seen_hidden_cursor = True

                    if not fg and (now - enter_time >= 0.40):
                        leave_device()
                    elif seen_hidden_cursor and not hidden and (now - enter_time >= 0.25):
                        prev = leave_device()
                        cycle_next(prev)

                elif dev and dev.kind == "lan":
                    client = self._lan_clients.get(dev.id)
                    if not client or not client.is_connected():
                        leave_device()
                    elif pend_cycle:
                        prev = leave_device()
                        cycle_next(prev)

                time.sleep(0.015)
                continue

            # PC Mode: Single-key Left Alt tap -> cycle into first connected device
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
                ):
                    cycle_next(None)
                    time.sleep(0.015)
                    continue

            time.sleep(0.015)

        self.stop()
        self._emit_status("Durduruldu")
        if self.on_exit:
            try:
                self.on_exit(0)
            except Exception:
                pass


def main() -> int:
    cfg = KvmConfig.load()

    parser = argparse.ArgumentParser(
        description="Windows PC <-> Android + Windows/Linux LAN Multi-Device KVM"
    )
    parser.add_argument("--mode", choices=["usb", "wifi", "otg"], default=None)
    parser.add_argument("--ip", default=None)
    parser.add_argument("--serial", default=None)
    parser.add_argument("--pair", nargs=2, metavar=("IP:PORT", "CODE"))
    parser.add_argument("--devices", action="store_true")
    parser.add_argument("--keyboard-layout", action="store_true")
    parser.add_argument("--visible", action="store_true", default=None)

    args = parser.parse_args()

    if args.devices or args.pair or args.keyboard_layout:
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
            res = run_adb(adb_path, ["pair", args.pair[0], args.pair[1]], capture=False)
            return res.returncode

        if args.keyboard_layout:
            res = run_adb(
                adb_path,
                ["shell", "am", "start", "-a", "android.settings.HARD_KEYBOARD_SETTINGS"],
                capture=False,
            )
            return res.returncode

    if args.mode is not None:
        cfg.primary_device.kind = "android"
        cfg.mode = args.mode
    if args.ip is not None:
        cfg.wifi_ip = args.ip
    if args.visible is not None:
        cfg.visible = args.visible

    print("[KVM] PC <-> Cihazlar gecisi: Tek tus Sol Alt (Acil cikis: Ctrl+Alt+Esc).")
    session = KvmSession(cfg, serial=args.serial)
    try:
        session.start()
    except Exception as exc:
        print(f"[HATA] {exc}", file=sys.stderr)
        return 1
    return session.wait()


if __name__ == "__main__":
    raise SystemExit(main())
