"""
LAN Android Auto-Discovery combining:
1. `adb mdns services` (_adb-tls-connect._tcp & _adb-tls-pairing._tcp)
2. UDP beacon listener on port 24801 from the Multi-Platform Control Android Helper APK.
"""

from __future__ import annotations

import json
import re
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

BEACON_PORT = 24801


@dataclass
class DiscoveredAndroid:
    ip: str
    name: str = ""
    connect_port: Optional[int] = None
    pair_port: Optional[int] = None
    via_helper: bool = False

    @property
    def connect_addr(self) -> str:
        return f"{self.ip}:{self.connect_port}" if self.connect_port else ""

    @property
    def pair_addr(self) -> str:
        return f"{self.ip}:{self.pair_port}" if self.pair_port else ""


def parse_mdns_output(output: str) -> List[tuple[str, str, str, int]]:
    """Parse `adb mdns services` lines -> list of (service_name, service_type, ip, port)."""
    results: List[tuple[str, str, str, int]] = []
    for line in output.splitlines():
        line = line.strip()
        if not line or line.lower().startswith("list of"):
            continue
        m = re.search(
            r"(\S+)\s+(_adb-tls-(?:connect|pairing)\._tcp\.?)\s+(\d+\.\d+\.\d+\.\d+):(\d+)",
            line,
        )
        if m:
            results.append((m.group(1), m.group(2).rstrip("."), m.group(3), int(m.group(4))))
    return results


def discover_mdns(adb_path: Path, timeout: float = 3.0) -> List[tuple[str, str, str, int]]:
    try:
        res = subprocess.run(
            [str(adb_path), "mdns", "services"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return parse_mdns_output(res.stdout)
    except Exception:
        return []


def listen_helper_beacons(duration: float = 1.6) -> Dict[str, str]:
    """Listen briefly on UDP 24801 for Android Helper APK broadcasts -> {ip: device_name}."""
    found: Dict[str, str] = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", BEACON_PORT))
        sock.settimeout(0.25)
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            try:
                data, addr = sock.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                msg = json.loads(data.decode("utf-8", errors="ignore"))
                if msg.get("app") == "mpc-helper":
                    ip = str(msg.get("ip") or addr[0])
                    name = str(msg.get("name") or "Android")
                    found[ip] = name
            except Exception:
                pass
    except OSError:
        pass
    finally:
        sock.close()
    return found


def discover_android_devices(adb_path: Path, beacon_wait: float = 1.5) -> List[DiscoveredAndroid]:
    """Combine ADB mDNS services and Helper APK UDP beacons into a unified list."""
    by_ip: Dict[str, DiscoveredAndroid] = {}

    for svc_name, svc_type, ip, port in discover_mdns(adb_path):
        entry = by_ip.setdefault(ip, DiscoveredAndroid(ip=ip, name=svc_name))
        if svc_type == "_adb-tls-connect._tcp":
            entry.connect_port = port
        elif svc_type == "_adb-tls-pairing._tcp":
            entry.pair_port = port

    for ip, friendly_name in listen_helper_beacons(duration=beacon_wait).items():
        entry = by_ip.setdefault(ip, DiscoveredAndroid(ip=ip))
        entry.name = friendly_name
        entry.via_helper = True

    return list(by_ip.values())
