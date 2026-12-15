"""
Shared configuration and 2D multi-monitor edge geometry for multi_platform_control.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional, Tuple

CONFIG_PATH = Path(__file__).resolve().parent / "kvm_config.json"


@dataclass
class KvmConfig:
    # Auto edge crossing (OFF by default; toggleable in GUI)
    auto_edge_switch: bool = False
    # Tablet side relative to PC screen: "right", "left", "top", "bottom", or "none"
    side: str = "right"
    # Alignment offset along the shared edge, in [-1.0, 1.0] (0.0 = centered)
    offset: float = 0.0
    # Relative size ratio of tablet edge vs PC edge in layout (e.g. 0.78)
    tablet_scale: float = 0.78
    # PC resolution override (0 = auto-detect from Windows)
    pc_width: int = 0
    pc_height: int = 0
    # Tablet orientation: "landscape" (2000x1200) or "portrait" (1200x2000)
    orientation: str = "landscape"
    # Tablet logical resolution (Galaxy Tab S6 Lite P610 default: 2000x1200)
    tablet_long_px: int = 2000
    tablet_short_px: int = 1200
    # Relative mouse tracking gain for Tablet -> PC edge return
    return_gain: float = 1.0
    # Overshoot raw counts past tablet touching edge to trigger return to PC
    return_overshoot: int = 35
    # Dwell time (ms) on PC edge before crossing to tablet
    dwell_ms: int = 80
    # Connection defaults
    mode: str = "usb"  # "usb", "wifi", "otg"
    wifi_ip: str = ""
    visible: bool = False

    def pc_dims(self, detected_w: int, detected_h: int) -> Tuple[int, int]:
        w = self.pc_width if self.pc_width >= 320 else detected_w
        h = self.pc_height if self.pc_height >= 240 else detected_h
        return w, h

    def tablet_dims(self) -> Tuple[int, int]:
        if self.orientation == "portrait":
            return self.tablet_short_px, self.tablet_long_px
        return self.tablet_long_px, self.tablet_short_px

    def save(self, path: Path = CONFIG_PATH) -> None:
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "KvmConfig":
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            valid = {f for f in cls.__dataclass_fields__}
            filtered = {k: v for k, v in data.items() if k in valid}
            return cls(**filtered)
        except Exception:
            return cls()


def compute_tablet_layout_rect(
    pc_w: int, pc_h: int, cfg: KvmConfig
) -> Tuple[float, float, float, float]:
    """
    Return tablet rectangle (tx0, ty0, tx1, ty1) in PC pixel coordinates,
    flush against the configured side of PC rect (0, 0, pc_w, pc_h).
    """
    tw_real, th_real = cfg.tablet_dims()
    aspect = tw_real / max(1, th_real)

    if cfg.side in ("right", "left"):
        th = pc_h * cfg.tablet_scale
        tw = th * aspect
        # Center Y = pc_h / 2; offset in [-1, 1] shifts tablet up/down while keeping >= 20% overlap
        max_shift = (pc_h + th) * 0.4
        cy = (pc_h / 2.0) + cfg.offset * max_shift
        ty0 = cy - th / 2.0
        ty1 = cy + th / 2.0
        if cfg.side == "right":
            return float(pc_w), ty0, float(pc_w) + tw, ty1
        return -tw, ty0, 0.0, ty1

    if cfg.side in ("top", "bottom"):
        tw = pc_w * cfg.tablet_scale
        th = tw / max(0.1, aspect)
        max_shift = (pc_w + tw) * 0.4
        cx = (pc_w / 2.0) + cfg.offset * max_shift
        tx0 = cx - tw / 2.0
        tx1 = cx + tw / 2.0
        if cfg.side == "top":
            return tx0, -th, tx1, 0.0
        return tx0, float(pc_h), tx1, float(pc_h) + th

    return float(pc_w), 0.0, float(pc_w) + pc_w * 0.6, float(pc_h)


def snap_tablet_offset(
    raw_offset: float, pc_w: int, pc_h: int, cfg: KvmConfig, tol: float = 0.08
) -> Tuple[float, Optional[str]]:
    """
    Magnetically snap tablet alignment offset to flush corners (top/bottom or left/right)
    and center (0.0). Returns (snapped_offset, snap_name_or_None).
    """
    tw_real, th_real = cfg.tablet_dims()
    aspect = tw_real / max(1, th_real)

    if cfg.side in ("right", "left"):
        th = pc_h * cfg.tablet_scale
        max_shift = max(1.0, (pc_h + th) * 0.4)
        targets = [
            ("center", 0.0),
            ("top", (th / 2.0 - pc_h / 2.0) / max_shift),
            ("bottom", (pc_h / 2.0 - th / 2.0) / max_shift),
        ]
    elif cfg.side in ("top", "bottom"):
        tw = pc_w * cfg.tablet_scale
        max_shift = max(1.0, (pc_w + tw) * 0.4)
        targets = [
            ("center", 0.0),
            ("left", (tw / 2.0 - pc_w / 2.0) / max_shift),
            ("right", (pc_w / 2.0 - tw / 2.0) / max_shift),
        ]
    else:
        return raw_offset, None

    best_name: Optional[str] = None
    best_val = raw_offset
    best_dist = tol
    for name, val in targets:
        d = abs(raw_offset - val)
        if d <= best_dist:
            best_dist = d
            best_val = val
            best_name = name

    return max(-1.0, min(1.0, round(best_val, 4))), best_name


def shared_edge_overlap(
    pc_w: int, pc_h: int, cfg: KvmConfig
) -> Optional[Tuple[float, float]]:
    """
    Return the overlapping interval (start, end) along the shared axis in PC coordinates:
    - For right/left: Y interval [y0, y1] clipped to [0, pc_h]
    - For top/bottom: X interval [x0, x1] clipped to [0, pc_w]
    """
    if cfg.side == "none":
        return None
    tx0, ty0, tx1, ty1 = compute_tablet_layout_rect(pc_w, pc_h, cfg)
    if cfg.side in ("right", "left"):
        s = max(0.0, ty0)
        e = min(float(pc_h), ty1)
        return (s, e) if e > s else None
    if cfg.side in ("top", "bottom"):
        s = max(0.0, tx0)
        e = min(float(pc_w), tx1)
        return (s, e) if e > s else None
    return None


def is_pc_cursor_on_shared_edge(
    x: int, y: int, pc_w: int, pc_h: int, cfg: KvmConfig, margin: int = 2
) -> bool:
    """True if Windows cursor (x, y) is touching the active shared segment with the tablet."""
    ov = shared_edge_overlap(pc_w, pc_h, cfg)
    if ov is None:
        return False
    s, e = ov
    if cfg.side == "right":
        return x >= pc_w - 1 - margin and s <= y <= e
    if cfg.side == "left":
        return x <= margin and s <= y <= e
    if cfg.side == "top":
        return y <= margin and s <= x <= e
    if cfg.side == "bottom":
        return y >= pc_h - 1 - margin and s <= x <= e
    return False


def pc_to_tablet_entry(
    x: int, y: int, pc_w: int, pc_h: int, cfg: KvmConfig
) -> Tuple[float, float]:
    """Map a PC edge crossing point (x, y) to initial virtual (tab_x, tab_y) on tablet."""
    tx0, ty0, tx1, ty1 = compute_tablet_layout_rect(pc_w, pc_h, cfg)
    tw, th = cfg.tablet_dims()

    if cfg.side == "right":
        frac = (y - ty0) / max(1.0, (ty1 - ty0))
        frac = max(0.0, min(1.0, frac))
        return 2.0, frac * th
    if cfg.side == "left":
        frac = (y - ty0) / max(1.0, (ty1 - ty0))
        frac = max(0.0, min(1.0, frac))
        return float(tw - 2), frac * th
    if cfg.side == "top":
        frac = (x - tx0) / max(1.0, (tx1 - tx0))
        frac = max(0.0, min(1.0, frac))
        return frac * tw, float(th - 2)
    if cfg.side == "bottom":
        frac = (x - tx0) / max(1.0, (tx1 - tx0))
        frac = max(0.0, min(1.0, frac))
        return frac * tw, 2.0

    return tw / 2.0, th / 2.0


def tablet_to_pc_return(
    tab_x: float, tab_y: float, pc_w: int, pc_h: int, cfg: KvmConfig, inset: int = 24
) -> Tuple[int, int]:
    """Map a Tablet edge crossing back to a safe Windows cursor position (pc_x, pc_y)."""
    tx0, ty0, tx1, ty1 = compute_tablet_layout_rect(pc_w, pc_h, cfg)
    tw, th = cfg.tablet_dims()

    if cfg.side == "right":
        frac = max(0.0, min(1.0, tab_y / max(1.0, float(th))))
        py = int(max(0.0, min(pc_h - 1.0, ty0 + frac * (ty1 - ty0))))
        return pc_w - 1 - inset, py
    if cfg.side == "left":
        frac = max(0.0, min(1.0, tab_y / max(1.0, float(th))))
        py = int(max(0.0, min(pc_h - 1.0, ty0 + frac * (ty1 - ty0))))
        return inset, py
    if cfg.side == "top":
        frac = max(0.0, min(1.0, tab_x / max(1.0, float(tw))))
        px = int(max(0.0, min(pc_w - 1.0, tx0 + frac * (tx1 - tx0))))
        return px, inset
    if cfg.side == "bottom":
        frac = max(0.0, min(1.0, tab_x / max(1.0, float(tw))))
        px = int(max(0.0, min(pc_w - 1.0, tx0 + frac * (tx1 - tx0))))
        return px, pc_h - 1 - inset

    return pc_w // 2, pc_h // 2
