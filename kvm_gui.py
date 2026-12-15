"""
Interactive Display Arrangement & KVM Control GUI (tkinter, stdlib only).
Drag the tablet around the PC monitor to choose which edge & alignment shares mouse/keyboard.
"""

from __future__ import annotations

import re
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import Optional

from kvm_control import (
    KvmSession,
    find_scrcpy_and_adb,
    get_screen_size,
    run_adb,
)
from layout_engine import (
    KvmConfig,
    compute_tablet_layout_rect,
    shared_edge_overlap,
    snap_tablet_offset,
)

BG_DARK = "#12161f"
BG_CARD = "#1b2230"
BG_CANVAS = "#0d1118"
FG_TEXT = "#e6edf3"
FG_MUTED = "#8b949e"
PC_FILL = "#1f3a5f"
PC_OUTLINE = "#58a6ff"
TAB_FILL = "#253b34"
TAB_OUTLINE = "#3fb950"
PORTAL_COLOR = "#00e5ff"
PORTAL_MUTED = "#484f58"
SNAP_COLOR = "#f0b429"
ACCENT_BTN = "#238636"
STOP_BTN = "#da3633"

SNAP_LABELS_TR = {
    "top": "Üst Hiza",
    "bottom": "Alt Hiza",
    "left": "Sol Hiza",
    "right": "Sağ Hiza",
    "center": "Orta Hiza",
}

SIDE_LABELS_TR = {
    "right": "Sağ (PC Sağ ⇄ Tablet Sol)",
    "left": "Sol (PC Sol ⇄ Tablet Sağ)",
    "top": "Üst (PC Üst ⇅ Tablet Alt)",
    "bottom": "Alt (PC Alt ⇅ Tablet Üst)",
    "none": "Kapalı (Sadece Sol Alt)",
}


class KvmGuiApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Multi-Platform Control — Ekran Düzeni & KVM")
        self.root.configure(bg=BG_DARK)
        self.root.minsize(820, 630)

        self.cfg = KvmConfig.load()
        self._det_pc_w, self._det_pc_h = get_screen_size()
        self.pc_w, self.pc_h = self.cfg.pc_dims(self._det_pc_w, self._det_pc_h)
        self.session: Optional[KvmSession] = None

        # Canvas mapping state
        self._canvas_scale = 0.1
        self._canvas_ox = 0.0
        self._canvas_oy = 0.0
        self._dragging = False
        self._active_snap: Optional[str] = None
        self._tab_bbox = (0.0, 0.0, 0.0, 0.0)

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Dark.TFrame", background=BG_DARK)
        style.configure("Card.TFrame", background=BG_CARD)
        style.configure("Dark.TLabel", background=BG_DARK, foreground=FG_TEXT, font=("Segoe UI", 10))
        style.configure("Card.TLabel", background=BG_CARD, foreground=FG_TEXT, font=("Segoe UI", 9))
        style.configure("Muted.TLabel", background=BG_DARK, foreground=FG_MUTED, font=("Segoe UI", 9))
        style.configure("Dark.TRadiobutton", background=BG_CARD, foreground=FG_TEXT, font=("Segoe UI", 9))
        style.configure("Dark.TCheckbutton", background=BG_CARD, foreground=FG_TEXT, font=("Segoe UI", 9))

        # Header
        header = tk.Frame(self.root, bg=BG_DARK, padx=16, pady=10)
        header.pack(fill=tk.X)

        tk.Label(
            header,
            text="Multi-Platform Control",
            bg=BG_DARK,
            fg=FG_TEXT,
            font=("Segoe UI Semibold", 14),
        ).pack(side=tk.LEFT)

        self.status_var = tk.StringVar(value="Durduruldu")
        self.status_badge = tk.Label(
            header,
            textvariable=self.status_var,
            bg="#2d333b",
            fg=FG_TEXT,
            font=("Segoe UI Semibold", 9),
            padx=10,
            pady=4,
        )
        self.status_badge.pack(side=tk.RIGHT)

        # Drag hint & side summary
        info_bar = tk.Frame(self.root, bg=BG_DARK, padx=16, pady=0)
        info_bar.pack(fill=tk.X)
        tk.Label(
            info_bar,
            text="Tableti fareyle sürükleyip PC ekranının istediğiniz kenarına hizalayın. Parlak mavi çizgi aktif geçiş kenarıdır.",
            bg=BG_DARK,
            fg=FG_MUTED,
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT)

        self.side_label_var = tk.StringVar(value="")
        tk.Label(
            info_bar,
            textvariable=self.side_label_var,
            bg=BG_DARK,
            fg=PORTAL_COLOR,
            font=("Segoe UI Semibold", 9),
        ).pack(side=tk.RIGHT)

        # Interactive 2D Arrangement Canvas
        canvas_wrap = tk.Frame(self.root, bg=BG_DARK, padx=16, pady=8)
        canvas_wrap.pack(fill=tk.BOTH, expand=True)

        self.canvas = tk.Canvas(
            canvas_wrap,
            bg=BG_CANVAS,
            highlightthickness=1,
            highlightbackground="#30363d",
            height=300,
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.bind("<Configure>", lambda _e: self._redraw_canvas())
        self.canvas.bind("<ButtonPress-1>", self._on_canvas_press)
        self.canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_canvas_release)

        # Settings Card
        card = tk.Frame(self.root, bg=BG_CARD, padx=14, pady=12)
        card.pack(fill=tk.X, padx=16, pady=(0, 12))

        # Row 1: Connection Mode + Wi-Fi IP + Pair
        row1 = tk.Frame(card, bg=BG_CARD)
        row1.pack(fill=tk.X, pady=(0, 8))

        tk.Label(row1, text="Bağlantı:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI Semibold", 9)).pack(side=tk.LEFT, padx=(0, 8))

        self.mode_var = tk.StringVar(value=self.cfg.mode)
        for val, label in [("usb", "USB (ADB)"), ("wifi", "Wi-Fi (Aynı Ağ)"), ("otg", "USB OTG")]:
            ttk.Radiobutton(
                row1,
                text=label,
                value=val,
                variable=self.mode_var,
                style="Dark.TRadiobutton",
                command=self._on_settings_changed,
            ).pack(side=tk.LEFT, padx=(0, 10))

        tk.Label(row1, text="Wi-Fi IP:Port:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=(12, 6))
        self.wifi_ip_var = tk.StringVar(value=self.cfg.wifi_ip)
        self.wifi_entry = tk.Entry(
            row1,
            textvariable=self.wifi_ip_var,
            bg=BG_DARK,
            fg=FG_TEXT,
            insertbackground=FG_TEXT,
            relief=tk.FLAT,
            width=22,
            font=("Consolas", 9),
        )
        self.wifi_entry.pack(side=tk.LEFT, padx=(0, 8), ipady=3)
        self.wifi_entry.bind("<FocusOut>", lambda _e: self._on_settings_changed())

        tk.Button(
            row1,
            text="Eşleştir (Pair)",
            bg="#30363d",
            fg=FG_TEXT,
            activebackground="#484f58",
            activeforeground=FG_TEXT,
            relief=tk.FLAT,
            padx=10,
            pady=3,
            font=("Segoe UI", 9),
            command=self._pair_wifi_dialog,
        ).pack(side=tk.LEFT)

        # Row 2: Resolutions (PC & Tablet)
        row_res = tk.Frame(card, bg=BG_CARD)
        row_res.pack(fill=tk.X, pady=(0, 8))

        tk.Label(row_res, text="PC Çözünürlük:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI Semibold", 9)).pack(side=tk.LEFT, padx=(0, 6))
        self.pc_w_var = tk.StringVar(value=str(self.pc_w))
        self.pc_h_var = tk.StringVar(value=str(self.pc_h))
        for var in (self.pc_w_var, self.pc_h_var):
            ent = tk.Entry(
                row_res,
                textvariable=var,
                bg=BG_DARK,
                fg=FG_TEXT,
                insertbackground=FG_TEXT,
                relief=tk.FLAT,
                width=6,
                justify=tk.CENTER,
                font=("Consolas", 9),
            )
            ent.pack(side=tk.LEFT, ipady=3)
            ent.bind("<Return>", lambda _e: self._apply_resolutions())
            if var is self.pc_w_var:
                tk.Label(row_res, text="×", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=3)

        tk.Label(row_res, text="Tablet Çözünürlük:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI Semibold", 9)).pack(side=tk.LEFT, padx=(14, 6))
        tw_cur, th_cur = self.cfg.tablet_dims()
        self.tab_w_var = tk.StringVar(value=str(tw_cur))
        self.tab_h_var = tk.StringVar(value=str(th_cur))
        for var in (self.tab_w_var, self.tab_h_var):
            ent = tk.Entry(
                row_res,
                textvariable=var,
                bg=BG_DARK,
                fg=FG_TEXT,
                insertbackground=FG_TEXT,
                relief=tk.FLAT,
                width=6,
                justify=tk.CENTER,
                font=("Consolas", 9),
            )
            ent.pack(side=tk.LEFT, ipady=3)
            ent.bind("<Return>", lambda _e: self._apply_resolutions())
            if var is self.tab_w_var:
                tk.Label(row_res, text="×", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=3)

        tk.Button(
            row_res,
            text="Uygula",
            bg="#30363d",
            fg=FG_TEXT,
            activebackground="#484f58",
            activeforeground=FG_TEXT,
            relief=tk.FLAT,
            padx=10,
            pady=3,
            font=("Segoe UI", 9),
            command=self._apply_resolutions,
        ).pack(side=tk.LEFT, padx=(10, 6))

        tk.Button(
            row_res,
            text="Otomatik Algıla",
            bg="#30363d",
            fg=FG_TEXT,
            activebackground="#484f58",
            activeforeground=FG_TEXT,
            relief=tk.FLAT,
            padx=10,
            pady=3,
            font=("Segoe UI", 9),
            command=self._detect_resolutions,
        ).pack(side=tk.LEFT)

        # Row 3: Orientation + Sensitivity + Toggles
        row2 = tk.Frame(card, bg=BG_CARD)
        row2.pack(fill=tk.X, pady=(0, 10))

        tk.Label(row2, text="Tablet Yönü:", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI Semibold", 9)).pack(side=tk.LEFT, padx=(0, 8))
        self.orient_var = tk.StringVar(value=self.cfg.orientation)
        for val, label in [("landscape", "Yatay"), ("portrait", "Dikey")]:
            ttk.Radiobutton(
                row2,
                text=label,
                value=val,
                variable=self.orient_var,
                style="Dark.TRadiobutton",
                command=self._on_orientation_changed,
            ).pack(side=tk.LEFT, padx=(0, 10))

        tk.Label(row2, text="Dönüş Hızı:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=(10, 6))
        self.gain_var = tk.DoubleVar(value=self.cfg.return_gain)
        self.gain_label_var = tk.StringVar(value=f"{self.cfg.return_gain:.2f}x")
        scale = tk.Scale(
            row2,
            from_=0.4,
            to=2.2,
            resolution=0.05,
            orient=tk.HORIZONTAL,
            variable=self.gain_var,
            showvalue=False,
            bg=BG_CARD,
            fg=FG_TEXT,
            troughcolor=BG_DARK,
            highlightthickness=0,
            length=100,
            command=lambda _v: self._on_gain_changed(),
        )
        scale.pack(side=tk.LEFT)
        tk.Label(row2, textvariable=self.gain_label_var, bg=BG_CARD, fg=FG_TEXT, font=("Consolas", 9), width=5).pack(side=tk.LEFT, padx=(4, 10))

        self.stealth_var = tk.BooleanVar(value=not self.cfg.visible)
        ttk.Checkbutton(
            row2,
            text="Gizli Pencere",
            variable=self.stealth_var,
            style="Dark.TCheckbutton",
            command=self._on_settings_changed,
        ).pack(side=tk.RIGHT)

        self.auto_edge_var = tk.BooleanVar(value=self.cfg.auto_edge_switch)
        ttk.Checkbutton(
            row2,
            text="Kenardan Otomatik Geçiş",
            variable=self.auto_edge_var,
            style="Dark.TCheckbutton",
            command=self._on_settings_changed,
        ).pack(side=tk.RIGHT, padx=(0, 12))

        # Row 3: Action buttons
        row3 = tk.Frame(card, bg=BG_CARD)
        row3.pack(fill=tk.X)

        self.start_btn = tk.Button(
            row3,
            text="▶  KVM'i Başlat",
            bg=ACCENT_BTN,
            fg="#ffffff",
            activebackground="#2ea043",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=18,
            pady=7,
            font=("Segoe UI Semibold", 10),
            command=self._toggle_kvm,
        )
        self.start_btn.pack(side=tk.LEFT)

        tk.Button(
            row3,
            text="Ortala",
            bg="#30363d",
            fg=FG_TEXT,
            activebackground="#484f58",
            activeforeground=FG_TEXT,
            relief=tk.FLAT,
            padx=12,
            pady=7,
            font=("Segoe UI", 9),
            command=self._center_tablet,
        ).pack(side=tk.LEFT, padx=(10, 0))

        tk.Button(
            row3,
            text="Türkçe Klavye Ayarı",
            bg="#30363d",
            fg=FG_TEXT,
            activebackground="#484f58",
            activeforeground=FG_TEXT,
            relief=tk.FLAT,
            padx=12,
            pady=7,
            font=("Segoe UI", 9),
            command=self._open_tablet_keyboard_settings,
        ).pack(side=tk.LEFT, padx=(8, 0))

        tk.Label(
            row3,
            text="Kısayol: Sol Alt (Tek tuşla PC ⇄ Tablet geçişi)",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Segoe UI", 9),
        ).pack(side=tk.RIGHT)

        self._update_side_label()

    # ---------------- Canvas Drawing & Dragging ----------------

    def _to_canvas(self, lx: float, ly: float) -> tuple[float, float]:
        return self._canvas_ox + lx * self._canvas_scale, self._canvas_oy + ly * self._canvas_scale

    def _to_layout(self, cx: float, cy: float) -> tuple[float, float]:
        return (cx - self._canvas_ox) / self._canvas_scale, (cy - self._canvas_oy) / self._canvas_scale

    def _redraw_canvas(self) -> None:
        self.canvas.delete("all")
        cw = max(200, self.canvas.winfo_width())
        ch = max(160, self.canvas.winfo_height())

        # Subtle background grid
        step = 28
        for gx in range(0, cw, step):
            self.canvas.create_line(gx, 0, gx, ch, fill="#161b22")
        for gy in range(0, ch, step):
            self.canvas.create_line(0, gy, cw, gy, fill="#161b22")

        # Fit PC + possible tablet around it with generous padding
        total_w = self.pc_w * 3.1
        total_h = self.pc_h * 3.1
        self._canvas_scale = min((cw - 40) / total_w, (ch - 40) / total_h)
        self._canvas_ox = cw / 2.0 - (self.pc_w * self._canvas_scale) / 2.0
        self._canvas_oy = ch / 2.0 - (self.pc_h * self._canvas_scale) / 2.0

        # Draw PC monitor
        px0, py0 = self._to_canvas(0, 0)
        px1, py1 = self._to_canvas(self.pc_w, self.pc_h)
        self.canvas.create_rectangle(
            px0, py0, px1, py1, fill=PC_FILL, outline=PC_OUTLINE, width=2
        )
        self.canvas.create_text(
            (px0 + px1) / 2,
            (py0 + py1) / 2 - 8,
            text="1 · PC Ekranı",
            fill=FG_TEXT,
            font=("Segoe UI Semibold", 11),
        )
        self.canvas.create_text(
            (px0 + px1) / 2,
            (py0 + py1) / 2 + 12,
            text=f"{self.pc_w} × {self.pc_h}",
            fill=FG_MUTED,
            font=("Consolas", 9),
        )

        # Draw Tablet
        tx0, ty0, tx1, ty1 = compute_tablet_layout_rect(self.pc_w, self.pc_h, self.cfg)
        ctx0, cty0 = self._to_canvas(tx0, ty0)
        ctx1, cty1 = self._to_canvas(tx1, ty1)
        self._tab_bbox = (ctx0, cty0, ctx1, cty1)

        tw_real, th_real = self.cfg.tablet_dims()
        self.canvas.create_rectangle(
            ctx0, cty0, ctx1, cty1, fill=TAB_FILL, outline=TAB_OUTLINE, width=2
        )
        self.canvas.create_text(
            (ctx0 + ctx1) / 2,
            (cty0 + cty1) / 2 - 8,
            text="2 · Tab S6 Lite",
            fill=FG_TEXT,
            font=("Segoe UI Semibold", 10),
        )
        self.canvas.create_text(
            (ctx0 + ctx1) / 2,
            (cty0 + cty1) / 2 + 10,
            text=f"{tw_real} × {th_real}",
            fill=FG_MUTED,
            font=("Consolas", 8),
        )

        # Highlight shared crossing portal
        ov = shared_edge_overlap(self.pc_w, self.pc_h, self.cfg)
        if ov is not None:
            s, e = ov
            if self.cfg.side == "right":
                x0, y0 = self._to_canvas(self.pc_w, s)
                x1, y1 = self._to_canvas(self.pc_w, e)
                arrow = "⇄"
            elif self.cfg.side == "left":
                x0, y0 = self._to_canvas(0, s)
                x1, y1 = self._to_canvas(0, e)
                arrow = "⇄"
            elif self.cfg.side == "top":
                x0, y0 = self._to_canvas(s, 0)
                x1, y1 = self._to_canvas(e, 0)
                arrow = "⇅"
            else:
                x0, y0 = self._to_canvas(s, self.pc_h)
                x1, y1 = self._to_canvas(e, self.pc_h)
                arrow = "⇅"

            if self.cfg.auto_edge_switch:
                self.canvas.create_line(x0, y0, x1, y1, fill=PORTAL_COLOR, width=5, capstyle=tk.ROUND)
                self.canvas.create_text(
                    (x0 + x1) / 2,
                    (y0 + y1) / 2,
                    text=arrow,
                    fill="#ffffff",
                    font=("Segoe UI Bold", 12),
                )
            else:
                self.canvas.create_line(x0, y0, x1, y1, fill=PORTAL_MUTED, width=3, dash=(6, 4))

        # Draw magnetic snap alignment guide while dragging
        if self._dragging and self._active_snap:
            if self._active_snap in ("top", "bottom", "center") and self.cfg.side in ("right", "left"):
                gy_l = 0.0 if self._active_snap == "top" else float(self.pc_h) if self._active_snap == "bottom" else self.pc_h / 2.0
                _, gy = self._to_canvas(0, gy_l)
                self.canvas.create_line(10, gy, cw - 10, gy, fill=SNAP_COLOR, width=1, dash=(5, 4))
                self.canvas.create_text(
                    cw - 16,
                    gy - 10,
                    text=SNAP_LABELS_TR.get(self._active_snap, ""),
                    fill=SNAP_COLOR,
                    anchor=tk.E,
                    font=("Segoe UI Semibold", 8),
                )
            elif self._active_snap in ("left", "right", "center") and self.cfg.side in ("top", "bottom"):
                gx_l = 0.0 if self._active_snap == "left" else float(self.pc_w) if self._active_snap == "right" else self.pc_w / 2.0
                gx, _ = self._to_canvas(gx_l, 0)
                self.canvas.create_line(gx, 10, gx, ch - 10, fill=SNAP_COLOR, width=1, dash=(5, 4))
                self.canvas.create_text(
                    gx + 8,
                    18,
                    text=SNAP_LABELS_TR.get(self._active_snap, ""),
                    fill=SNAP_COLOR,
                    anchor=tk.W,
                    font=("Segoe UI Semibold", 8),
                )

    def _on_canvas_press(self, event: tk.Event) -> None:
        x0, y0, x1, y1 = self._tab_bbox
        if x0 - 15 <= event.x <= x1 + 15 and y0 - 15 <= event.y <= y1 + 15:
            self._dragging = True
            self._update_tablet_from_pointer(event.x, event.y)

    def _on_canvas_drag(self, event: tk.Event) -> None:
        if not self._dragging:
            return
        self._update_tablet_from_pointer(event.x, event.y)

    def _on_canvas_release(self, _event: tk.Event) -> None:
        if self._dragging:
            self._dragging = False
            self._active_snap = None
            self._save_and_push_config()
            self._redraw_canvas()

    def _update_tablet_from_pointer(self, cx: float, cy: float) -> None:
        lx, ly = self._to_layout(cx, cy)
        dx = (lx - self.pc_w / 2.0) / max(1.0, self.pc_w / 2.0)
        dy = (ly - self.pc_h / 2.0) / max(1.0, self.pc_h / 2.0)

        if abs(dx) >= abs(dy):
            self.cfg.side = "right" if dx >= 0 else "left"
            th = self.pc_h * self.cfg.tablet_scale
            max_shift = (self.pc_h + th) * 0.4
            raw_off = (ly - self.pc_h / 2.0) / max(1.0, max_shift)
        else:
            self.cfg.side = "bottom" if dy >= 0 else "top"
            tw = self.pc_w * self.cfg.tablet_scale
            max_shift = (self.pc_w + tw) * 0.4
            raw_off = (lx - self.pc_w / 2.0) / max(1.0, max_shift)

        snapped_off, snap_name = snap_tablet_offset(raw_off, self.pc_w, self.pc_h, self.cfg)
        self.cfg.offset = snapped_off
        self._active_snap = snap_name
        self._update_side_label()
        self._redraw_canvas()
        if self.session and self.session.is_running():
            self.session.update_config(self.cfg)

    # ---------------- Settings & Actions ----------------

    def _update_side_label(self) -> None:
        base = SIDE_LABELS_TR.get(self.cfg.side, self.cfg.side)
        if not self.cfg.auto_edge_switch:
            self.side_label_var.set(f"{base}  •  Otomatik Geçiş: Kapalı")
        else:
            self.side_label_var.set(f"{base}  •  Otomatik Geçiş: Açık")

    def _on_gain_changed(self) -> None:
        val = float(self.gain_var.get())
        self.gain_label_var.set(f"{val:.2f}x")
        self.cfg.return_gain = round(val, 2)
        self._save_and_push_config()

    def _on_orientation_changed(self) -> None:
        self.cfg.orientation = self.orient_var.get()
        tw, th = self.cfg.tablet_dims()
        self.tab_w_var.set(str(tw))
        self.tab_h_var.set(str(th))
        self._save_and_push_config()
        self._redraw_canvas()

    def _apply_resolutions(self) -> None:
        try:
            pw = int(self.pc_w_var.get().strip())
            ph = int(self.pc_h_var.get().strip())
            tw = int(self.tab_w_var.get().strip())
            th = int(self.tab_h_var.get().strip())
            if pw < 320 or ph < 240 or tw < 320 or th < 240:
                raise ValueError("Çözünürlük en az 320×240 olmalıdır.")
        except ValueError as exc:
            messagebox.showwarning("Geçersiz Çözünürlük", str(exc))
            return

        self.cfg.pc_width = pw
        self.cfg.pc_height = ph
        self.pc_w, self.pc_h = pw, ph

        self.cfg.tablet_long_px = max(tw, th)
        self.cfg.tablet_short_px = min(tw, th)
        self.cfg.orientation = "portrait" if th > tw else "landscape"
        self.orient_var.set(self.cfg.orientation)

        self._save_and_push_config()
        self._redraw_canvas()

    def _detect_resolutions(self) -> None:
        self._det_pc_w, self._det_pc_h = get_screen_size()
        self.cfg.pc_width = self._det_pc_w
        self.cfg.pc_height = self._det_pc_h
        self.pc_w, self.pc_h = self._det_pc_w, self._det_pc_h
        self.pc_w_var.set(str(self.pc_w))
        self.pc_h_var.set(str(self.pc_h))

        # Try detecting tablet physical size via ADB if connected
        try:
            _, adb_path = find_scrcpy_and_adb()
            res = run_adb(adb_path, ["shell", "wm", "size"])
            m = re.search(r"(\d+)\s*x\s*(\d+)", res.stdout)
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                self.cfg.tablet_long_px = max(a, b)
                self.cfg.tablet_short_px = min(a, b)
                tw, th = self.cfg.tablet_dims()
                self.tab_w_var.set(str(tw))
                self.tab_h_var.set(str(th))
        except Exception:
            pass

        self._save_and_push_config()
        self._redraw_canvas()

    def _on_settings_changed(self) -> None:
        self.cfg.mode = self.mode_var.get()
        self.cfg.wifi_ip = self.wifi_ip_var.get().strip()
        self.cfg.orientation = self.orient_var.get()
        self.cfg.visible = not self.stealth_var.get()
        self.cfg.auto_edge_switch = self.auto_edge_var.get()
        self._update_side_label()
        self._save_and_push_config()
        self._redraw_canvas()

    def _center_tablet(self) -> None:
        self.cfg.offset = 0.0
        self._save_and_push_config()
        self._redraw_canvas()

    def _save_and_push_config(self) -> None:
        self.cfg.save()
        if self.session and self.session.is_running():
            self.session.update_config(self.cfg)

    def _set_status(self, text: str) -> None:
        def _apply() -> None:
            self.status_var.set(text)
            if text == "Tablet Modu":
                self.status_badge.configure(bg="#1f6feb", fg="#ffffff")
            elif text == "PC Modu":
                self.status_badge.configure(bg="#238636", fg="#ffffff")
            else:
                self.status_badge.configure(bg="#2d333b", fg=FG_TEXT)

        self.root.after(0, _apply)

    def _on_session_exit(self, _code: int) -> None:
        def _apply() -> None:
            self.start_btn.configure(text="▶  KVM'i Başlat", bg=ACCENT_BTN, activebackground="#2ea043")
            self._set_status("Durduruldu")

        self.root.after(0, _apply)

    def _toggle_kvm(self) -> None:
        if self.session and self.session.is_running():
            self.session.stop()
            self.start_btn.configure(text="▶  KVM'i Başlat", bg=ACCENT_BTN, activebackground="#2ea043")
            self._set_status("Durduruldu")
            return

        self._on_settings_changed()
        if self.cfg.mode == "wifi" and self.cfg.wifi_ip and ":" not in self.cfg.wifi_ip:
            self.cfg.wifi_ip = f"{self.cfg.wifi_ip}:5555"
            self.wifi_ip_var.set(self.cfg.wifi_ip)
            self.cfg.save()

        try:
            self.session = KvmSession(
                self.cfg,
                on_status=self._set_status,
                on_exit=self._on_session_exit,
            )
            self.session.start()
            self.start_btn.configure(text="■  Durdur", bg=STOP_BTN, activebackground="#f85149")
        except Exception as exc:
            messagebox.showerror("Başlatma Hatası", str(exc))

    def _pair_wifi_dialog(self) -> None:
        pair_addr = simpledialog.askstring(
            "Kablosuz Eşleştirme",
            "Tabletteki Eşleştirme IP:PORT adresini girin\n(örn: 192.168.1.42:41234):",
            parent=self.root,
        )
        if not pair_addr:
            return
        pair_code = simpledialog.askstring(
            "Kablosuz Eşleştirme",
            "6 haneli eşleştirme kodunu girin:",
            parent=self.root,
        )
        if not pair_code:
            return
        try:
            _, adb_path = find_scrcpy_and_adb()
            res = run_adb(adb_path, ["pair", pair_addr.strip(), pair_code.strip()])
            out = (res.stdout + "\n" + res.stderr).strip()
            if res.returncode == 0:
                messagebox.showinfo("Eşleştirme Başarılı", out or "Cihaz eşleştirildi!")
            else:
                messagebox.showerror("Eşleştirme Hatası", out or "Eşleştirme başarısız oldu.")
        except Exception as exc:
            messagebox.showerror("Hata", str(exc))

    def _open_tablet_keyboard_settings(self) -> None:
        try:
            _, adb_path = find_scrcpy_and_adb()
            res = run_adb(
                adb_path,
                ["shell", "am", "start", "-a", "android.settings.HARD_KEYBOARD_SETTINGS"],
            )
            if res.returncode != 0:
                messagebox.showwarning(
                    "Uyarı",
                    "Tablete ulaşılamadı. Önce USB veya Wi-Fi ADB ile bağlanın.\n\n"
                    + (res.stderr or res.stdout),
                )
        except Exception as exc:
            messagebox.showerror("Hata", str(exc))

    def _on_close(self) -> None:
        if self.session and self.session.is_running():
            self.session.stop()
        self.cfg.save()
        self.root.destroy()


def main() -> int:
    root = tk.Tk()
    KvmGuiApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
