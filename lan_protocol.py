"""
Lightweight authenticated LAN input protocol shared by lan_host.py and remote_agent.py.
Uses newline-delimited JSON over TCP (TCP_NODELAY) with HMAC-SHA256 challenge-response PIN auth.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import socket
from typing import Any, Dict, Optional

DEFAULT_PORT = 24800


def compute_auth_sig(pin: str, nonce: str) -> str:
    return hmac.new(pin.encode("utf-8"), nonce.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_auth_sig(pin: str, nonce: str, sig: str) -> bool:
    expected = compute_auth_sig(pin, nonce)
    return hmac.compare_digest(expected, sig)


def send_msg(sock: socket.socket, payload: Dict[str, Any]) -> None:
    data = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
    sock.sendall(data)


class LineReader:
    """Buffered newline-delimited JSON reader for a TCP socket."""

    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._buf = bytearray()

    def recv_msg(self) -> Optional[Dict[str, Any]]:
        while True:
            nl = self._buf.find(b"\n")
            if nl != -1:
                raw = bytes(self._buf[:nl])
                del self._buf[: nl + 1]
                if not raw:
                    continue
                return json.loads(raw.decode("utf-8"))
            chunk = self._sock.recv(4096)
            if not chunk:
                return None
            self._buf.extend(chunk)


# Windows hardware PS/2 Set-1 scancode -> Linux evdev KEY_* code mapping
# (Covers standard US/TR-Q keyboards, modifiers, arrows, nav, F1-F12)
SCANCODE_TO_LINUX_KEY: Dict[int, int] = {
    0x01: 1,    # ESC
    0x02: 2,    # 1
    0x03: 3,    # 2
    0x04: 4,    # 3
    0x05: 5,    # 4
    0x06: 6,    # 5
    0x07: 7,    # 6
    0x08: 8,    # 7
    0x09: 9,    # 8
    0x0A: 10,   # 9
    0x0B: 11,   # 0
    0x0C: 12,   # MINUS
    0x0D: 13,   # EQUAL
    0x0E: 14,   # BACKSPACE
    0x0F: 15,   # TAB
    0x10: 16,   # Q
    0x11: 17,   # W
    0x12: 18,   # E
    0x13: 19,   # R
    0x14: 20,   # T
    0x15: 21,   # Y
    0x16: 22,   # U
    0x17: 23,   # I
    0x18: 24,   # O
    0x19: 25,   # P
    0x1A: 26,   # LEFTBRACE
    0x1B: 27,   # RIGHTBRACE
    0x1C: 28,   # ENTER
    0x1D: 29,   # LEFTCTRL
    0x1E: 30,   # A
    0x1F: 31,   # S
    0x20: 32,   # D
    0x21: 33,   # F
    0x22: 34,   # G
    0x23: 35,   # H
    0x24: 36,   # J
    0x25: 37,   # K
    0x26: 38,   # L
    0x27: 39,   # SEMICOLON
    0x28: 40,   # APOSTROPHE
    0x29: 41,   # GRAVE
    0x2A: 42,   # LEFTSHIFT
    0x2B: 43,   # BACKSLASH
    0x2C: 44,   # Z
    0x2D: 45,   # X
    0x2E: 46,   # C
    0x2F: 47,   # V
    0x30: 48,   # B
    0x31: 49,   # N
    0x32: 50,   # M
    0x33: 51,   # COMMA
    0x34: 52,   # DOT
    0x35: 53,   # SLASH
    0x36: 54,   # RIGHTSHIFT
    0x37: 55,   # KPASTERISK
    0x38: 56,   # LEFTALT
    0x39: 57,   # SPACE
    0x3A: 58,   # CAPSLOCK
    0x3B: 59,   # F1
    0x3C: 60,   # F2
    0x3D: 61,   # F3
    0x3E: 62,   # F4
    0x3F: 63,   # F5
    0x40: 64,   # F6
    0x41: 65,   # F7
    0x42: 66,   # F8
    0x43: 67,   # F9
    0x44: 68,   # F10
    0x45: 69,   # NUMLOCK
    0x46: 70,   # SCROLLLOCK
    0x47: 71,   # KP7
    0x48: 72,   # KP8
    0x49: 73,   # KP9
    0x4A: 74,   # KPMINUS
    0x4B: 75,   # KP4
    0x4C: 76,   # KP5
    0x4D: 77,   # KP6
    0x4E: 78,   # KPPLUS
    0x4F: 79,   # KP1
    0x50: 80,   # KP2
    0x51: 81,   # KP3
    0x52: 82,   # KP0
    0x53: 83,   # KPDOT
    0x56: 86,   # 102ND (< > | on TR-Q/ISO keyboards)
    0x57: 87,   # F11
    0x58: 88,   # F12
}

EXTENDED_SCANCODE_TO_LINUX_KEY: Dict[int, int] = {
    0x1C: 96,   # KPENTER
    0x1D: 97,   # RIGHTCTRL
    0x35: 98,   # KPSLASH
    0x37: 99,   # SYSRQ
    0x38: 100,  # RIGHTALT (AltGr)
    0x47: 102,  # HOME
    0x48: 103,  # UP
    0x49: 104,  # PAGEUP
    0x4B: 105,  # LEFT
    0x4D: 106,  # RIGHT
    0x4F: 107,  # END
    0x50: 108,  # DOWN
    0x51: 109,  # PAGEDOWN
    0x52: 110,  # INSERT
    0x53: 111,  # DELETE
    0x5B: 125,  # LEFTMETA (Win)
    0x5C: 126,  # RIGHTMETA
    0x5D: 127,  # COMPOSE (Menu)
}


def scancode_to_linux_key(sc: int, ext: int) -> Optional[int]:
    if ext:
        return EXTENDED_SCANCODE_TO_LINUX_KEY.get(sc)
    return SCANCODE_TO_LINUX_KEY.get(sc)
