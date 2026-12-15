"""
Configuration model for multi_platform_control.
Supports multiple targets: Android (scrcpy UHID) and Windows/Linux (LAN remote_agent.py).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List

CONFIG_PATH = Path(__file__).resolve().parent / "kvm_config.json"


@dataclass
class DeviceConfig:
    id: str = "tablet-1"
    name: str = "Tab S6 Lite"
    kind: str = "android"  # "android" | "lan"
    enabled: bool = True
    # Android (scrcpy) settings
    adb_mode: str = "usb"  # "usb" | "wifi" | "otg"
    wifi_ip: str = ""
    # LAN (Windows/Linux remote_agent.py) settings
    lan_address: str = "192.168.1.50:24800"
    lan_pin: str = "1234"


@dataclass
class KvmConfig:
    visible: bool = False
    devices: List[DeviceConfig] = field(default_factory=lambda: [DeviceConfig()])

    @property
    def primary_device(self) -> DeviceConfig:
        if not self.devices:
            self.devices.append(DeviceConfig())
        return self.devices[0]

    @property
    def mode(self) -> str:
        return self.primary_device.adb_mode

    @mode.setter
    def mode(self, val: str) -> None:
        self.primary_device.adb_mode = val

    @property
    def wifi_ip(self) -> str:
        return self.primary_device.wifi_ip

    @wifi_ip.setter
    def wifi_ip(self, val: str) -> None:
        self.primary_device.wifi_ip = val

    def save(self, path: Path = CONFIG_PATH) -> None:
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "KvmConfig":
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if "devices" in data and isinstance(data["devices"], list):
                dev_fields = set(DeviceConfig.__dataclass_fields__)
                devices = [
                    DeviceConfig(**{k: v for k, v in d.items() if k in dev_fields})
                    for d in data["devices"]
                    if isinstance(d, dict)
                ]
                if not devices:
                    devices = [DeviceConfig()]
                return cls(
                    visible=bool(data.get("visible", False)),
                    devices=devices,
                )

            dev = DeviceConfig(
                id="tablet-1",
                name="Tab S6 Lite",
                kind="android",
                enabled=True,
                adb_mode=str(data.get("mode", "usb")),
                wifi_ip=str(data.get("wifi_ip", "")),
            )
            return cls(visible=bool(data.get("visible", False)), devices=[dev])
        except Exception:
            return cls()
