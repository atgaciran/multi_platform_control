"""
Clean, minimal Multi-Device KVM Control GUI (tkinter, stdlib only).
Single-key Left Alt cycles smoothly across PC, Android (scrcpy UHID),
and Windows/Linux LAN targets (remote_agent.py).
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import Optional

from android_discovery import DiscoveredAndroid, discover_android_devices
from kvm_control import (
    KvmSession,
    find_scrcpy_and_adb,
    run_adb,
)
from lan_host import LanAgentClient
from layout_engine import DeviceConfig, KvmConfig

BG_DARK = "#12161f"
BG_CARD = "#1b2230"
BG_INPUT = "#0d1118"
FG_TEXT = "#e6edf3"
FG_MUTED = "#8b949e"
ACCENT_BTN = "#238636"
STOP_BTN = "#da3633"


class KvmGuiApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Multi-Platform Control")
        self.root.configure(bg=BG_DARK)
        self.root.minsize(640, 480)
        self.root.geometry("660x500")

        self.cfg = KvmConfig.load()
        self.session: Optional[KvmSession] = None
        self.selected_id: str = self.cfg.primary_device.id
        self._ui_queue: queue.SimpleQueue = queue.SimpleQueue()

        self._build_ui()
        # Prevent Left Alt from entering Windows' modal menu loop (SC_KEYMENU)
        self.root.bind_all("<KeyPress-Alt_L>", lambda _e: "break")
        self.root.bind_all("<KeyRelease-Alt_L>", lambda _e: "break")

        self._refresh_device_list()
        self._load_selected_into_form()
        self._poll_ui_queue()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _selected_device(self) -> DeviceConfig:
        for d in self.cfg.devices:
            if d.id == self.selected_id:
                return d
        self.selected_id = self.cfg.primary_device.id
        return self.cfg.primary_device

    def _build_ui(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Dark.TRadiobutton", background=BG_CARD, foreground=FG_TEXT, font=("Segoe UI", 9))
        style.configure("Dark.TCheckbutton", background=BG_CARD, foreground=FG_TEXT, font=("Segoe UI", 9))
        style.configure("Bg.TCheckbutton", background=BG_DARK, foreground=FG_MUTED, font=("Segoe UI", 9))

        # Header (top)
        header = tk.Frame(self.root, bg=BG_DARK, padx=16, pady=12)
        header.pack(side=tk.TOP, fill=tk.X)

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
            padx=12,
            pady=4,
        )
        self.status_badge.pack(side=tk.RIGHT)

        # Footer Bar (packed FIRST at bottom so KVM Start button never shrinks/clips)
        footer = tk.Frame(self.root, bg=BG_DARK, padx=16, pady=12)
        footer.pack(side=tk.BOTTOM, fill=tk.X)

        self.start_btn = tk.Button(
            footer,
            text="▶  KVM'i Başlat",
            bg=ACCENT_BTN,
            fg="#ffffff",
            activebackground="#2ea043",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=20,
            pady=8,
            font=("Segoe UI Semibold", 10),
            command=self._toggle_kvm,
        )
        self.start_btn.pack(side=tk.LEFT)

        self.stealth_var = tk.BooleanVar(value=not self.cfg.visible)
        ttk.Checkbutton(
            footer, text="Gizli Pencere", variable=self.stealth_var,
            style="Bg.TCheckbutton", command=self._on_global_changed,
        ).pack(side=tk.LEFT, padx=(14, 0))

        tk.Label(
            footer,
            text="Sol Alt: Geçiş  •  Ctrl+Alt+Esc: Acil Çıkış",
            bg=BG_DARK,
            fg=FG_MUTED,
            font=("Segoe UI", 9),
        ).pack(side=tk.RIGHT)

        # Selected Device Settings Card (packed at bottom above footer with stable height)
        edit_card = tk.Frame(self.root, bg=BG_CARD, padx=14, pady=12)
        edit_card.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(0, 6))

        row_name = tk.Frame(edit_card, bg=BG_CARD)
        row_name.pack(fill=tk.X, pady=(0, 8))

        tk.Label(row_name, text="Ad:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=(0, 6))
        self.dev_name_var = tk.StringVar()
        ent_name = tk.Entry(
            row_name, textvariable=self.dev_name_var, bg=BG_INPUT, fg=FG_TEXT,
            insertbackground=FG_TEXT, relief=tk.FLAT, width=22, font=("Segoe UI", 9),
        )
        ent_name.pack(side=tk.LEFT, ipady=4, padx=(0, 12))
        ent_name.bind("<FocusOut>", lambda _e: self._apply_device_fields())
        ent_name.bind("<Return>", lambda _e: self._apply_device_fields())

        self.dev_enabled_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            row_name, text="Aktif", variable=self.dev_enabled_var,
            style="Dark.TCheckbutton", command=self._apply_device_fields,
        ).pack(side=tk.LEFT)

        # Fixed-height container so switching Android <-> LAN never shifts layout
        self.kind_container = tk.Frame(edit_card, bg=BG_CARD, height=68)
        self.kind_container.pack(fill=tk.X)
        self.kind_container.pack_propagate(False)

        # --- Android settings ---
        self.android_frame = tk.Frame(self.kind_container, bg=BG_CARD)
        arow1 = tk.Frame(self.android_frame, bg=BG_CARD)
        arow1.pack(fill=tk.X, pady=(0, 6))
        self.adb_mode_var = tk.StringVar(value="usb")
        for val, lbl in [("usb", "USB (ADB)"), ("wifi", "Wi-Fi (ADB)"), ("otg", "USB OTG")]:
            ttk.Radiobutton(
                arow1, text=lbl, value=val, variable=self.adb_mode_var,
                style="Dark.TRadiobutton", command=self._apply_device_fields,
            ).pack(side=tk.LEFT, padx=(0, 12))

        arow2 = tk.Frame(self.android_frame, bg=BG_CARD)
        arow2.pack(fill=tk.X)
        tk.Label(arow2, text="Wi-Fi IP:Port:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=(0, 6))
        self.wifi_ip_var = tk.StringVar()
        ent_wifi = tk.Entry(
            arow2, textvariable=self.wifi_ip_var, bg=BG_INPUT, fg=FG_TEXT,
            insertbackground=FG_TEXT, relief=tk.FLAT, width=20, font=("Consolas", 9),
        )
        ent_wifi.pack(side=tk.LEFT, ipady=4, padx=(0, 8))
        ent_wifi.bind("<FocusOut>", lambda _e: self._apply_device_fields())

        tk.Button(
            arow2, text="Ağda Ara", bg="#1f6feb", fg="#ffffff",
            activebackground="#388bfd", activeforeground="#ffffff",
            relief=tk.FLAT, padx=10, pady=4, font=("Segoe UI Semibold", 9),
            command=self._open_android_discovery,
        ).pack(side=tk.LEFT, padx=(0, 6))

        tk.Button(
            arow2, text="Eşleştir (Pair)", bg="#30363d", fg=FG_TEXT,
            relief=tk.FLAT, padx=10, pady=4, font=("Segoe UI", 9),
            command=self._pair_wifi_dialog,
        ).pack(side=tk.LEFT, padx=(0, 6))

        tk.Button(
            arow2, text="TR Klavye", bg="#30363d", fg=FG_TEXT,
            relief=tk.FLAT, padx=10, pady=4, font=("Segoe UI", 9),
            command=self._open_tablet_keyboard_settings,
        ).pack(side=tk.LEFT)

        # --- LAN (Windows / Linux) settings ---
        self.lan_frame = tk.Frame(self.kind_container, bg=BG_CARD)
        lrow = tk.Frame(self.lan_frame, bg=BG_CARD)
        lrow.pack(fill=tk.X, pady=(10, 0))

        tk.Label(lrow, text="IP:Port:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=(0, 6))
        self.lan_addr_var = tk.StringVar()
        ent_lan = tk.Entry(
            lrow, textvariable=self.lan_addr_var, bg=BG_INPUT, fg=FG_TEXT,
            insertbackground=FG_TEXT, relief=tk.FLAT, width=22, font=("Consolas", 9),
        )
        ent_lan.pack(side=tk.LEFT, ipady=4, padx=(0, 10))
        ent_lan.bind("<FocusOut>", lambda _e: self._apply_device_fields())

        tk.Label(lrow, text="PIN:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=(0, 6))
        self.lan_pin_var = tk.StringVar()
        ent_pin = tk.Entry(
            lrow, textvariable=self.lan_pin_var, bg=BG_INPUT, fg=FG_TEXT,
            insertbackground=FG_TEXT, relief=tk.FLAT, width=10, font=("Consolas", 9),
        )
        ent_pin.pack(side=tk.LEFT, ipady=4, padx=(0, 10))
        ent_pin.bind("<FocusOut>", lambda _e: self._apply_device_fields())

        tk.Button(
            lrow, text="Bağlantıyı Test Et", bg="#30363d", fg=FG_TEXT,
            relief=tk.FLAT, padx=10, pady=4, font=("Segoe UI", 9),
            command=self._test_lan_connection,
        ).pack(side=tk.LEFT)

        # Device List Card (packed LAST with expand=True so only the list flexes)
        list_card = tk.Frame(self.root, bg=BG_CARD, padx=14, pady=12)
        list_card.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=16, pady=(0, 10))

        top_row = tk.Frame(list_card, bg=BG_CARD)
        top_row.pack(fill=tk.X, pady=(0, 8))

        tk.Label(top_row, text="Cihazlar", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI Semibold", 10)).pack(side=tk.LEFT)

        tk.Button(
            top_row, text="Sil", bg="#30363d", fg="#ff7b72",
            activebackground="#da3633", activeforeground="#ffffff",
            relief=tk.FLAT, padx=10, pady=3, font=("Segoe UI", 9),
            command=self._delete_selected_device,
        ).pack(side=tk.RIGHT)

        tk.Button(
            top_row, text="+ Win/Linux (LAN)", bg="#2d2547", fg="#d2a8ff",
            activebackground="#8957e5", activeforeground="#ffffff",
            relief=tk.FLAT, padx=10, pady=3, font=("Segoe UI Semibold", 9),
            command=lambda: self._add_device("lan"),
        ).pack(side=tk.RIGHT, padx=(0, 6))

        tk.Button(
            top_row, text="+ Android", bg="#213a31", fg="#7ee787",
            activebackground="#2ea043", activeforeground="#ffffff",
            relief=tk.FLAT, padx=10, pady=3, font=("Segoe UI Semibold", 9),
            command=lambda: self._add_device("android"),
        ).pack(side=tk.RIGHT, padx=(0, 6))

        self.dev_listbox = tk.Listbox(
            list_card,
            bg=BG_INPUT,
            fg=FG_TEXT,
            selectbackground="#1f6feb",
            selectforeground="#ffffff",
            highlightthickness=1,
            highlightbackground="#30363d",
            relief=tk.FLAT,
            font=("Segoe UI", 10),
            activestyle="none",
            height=4,
        )
        self.dev_listbox.pack(fill=tk.BOTH, expand=True)
        self.dev_listbox.bind("<<ListboxSelect>>", self._on_list_select)

    # ---------------- Device Management ----------------

    def _refresh_device_list(self) -> None:
        self.dev_listbox.delete(0, tk.END)
        sel_idx = 0
        for i, d in enumerate(self.cfg.devices):
            icon = "●" if d.enabled else "○"
            if d.kind == "android":
                detail = f"Android · {d.adb_mode.upper()}"
                if d.adb_mode == "wifi" and d.wifi_ip:
                    detail += f" ({d.wifi_ip})"
            else:
                detail = f"LAN · {d.lan_address}"
            self.dev_listbox.insert(tk.END, f"  {icon}  {d.name}   —   {detail}")
            if d.id == self.selected_id:
                sel_idx = i
        if self.cfg.devices:
            self.dev_listbox.selection_set(sel_idx)

    def _on_list_select(self, _e=None) -> None:
        sel = self.dev_listbox.curselection()
        if sel:
            idx = int(sel[0])
            if 0 <= idx < len(self.cfg.devices):
                self.selected_id = self.cfg.devices[idx].id
                self._load_selected_into_form()

    def _add_device(self, kind: str) -> None:
        idx = len(self.cfg.devices) + 1
        if kind == "android":
            dev = DeviceConfig(id=f"android-{idx}", name=f"Android {idx}", kind="android")
        else:
            dev = DeviceConfig(
                id=f"lan-{idx}",
                name=f"PC / Linux {idx}",
                kind="lan",
                lan_address="192.168.1.50:24800",
                lan_pin="1234",
            )
        self.cfg.devices.append(dev)
        self.selected_id = dev.id
        self._save_and_push_config()
        self._refresh_device_list()
        self._load_selected_into_form()

    def _delete_selected_device(self) -> None:
        if len(self.cfg.devices) <= 1:
            messagebox.showinfo("Bilgi", "En az bir cihaz kalmalıdır.")
            return
        self.cfg.devices = [d for d in self.cfg.devices if d.id != self.selected_id]
        self.selected_id = self.cfg.devices[0].id
        self._save_and_push_config()
        self._refresh_device_list()
        self._load_selected_into_form()

    def _load_selected_into_form(self) -> None:
        dev = self._selected_device()
        self.dev_name_var.set(dev.name)
        self.dev_enabled_var.set(dev.enabled)

        self.android_frame.pack_forget()
        self.lan_frame.pack_forget()
        if dev.kind == "android":
            self.adb_mode_var.set(dev.adb_mode)
            self.wifi_ip_var.set(dev.wifi_ip)
            self.android_frame.pack(fill=tk.X)
        else:
            self.lan_addr_var.set(dev.lan_address)
            self.lan_pin_var.set(dev.lan_pin)
            self.lan_frame.pack(fill=tk.X)

    def _apply_device_fields(self) -> None:
        dev = self._selected_device()
        dev.name = self.dev_name_var.get().strip() or dev.name
        dev.enabled = self.dev_enabled_var.get()
        if dev.kind == "android":
            dev.adb_mode = self.adb_mode_var.get()
            dev.wifi_ip = self.wifi_ip_var.get().strip()
        else:
            dev.lan_address = self.lan_addr_var.get().strip()
            dev.lan_pin = self.lan_pin_var.get().strip() or "1234"
        self._save_and_push_config()
        self._refresh_device_list()

    def _on_global_changed(self) -> None:
        self.cfg.visible = not self.stealth_var.get()
        self._save_and_push_config()

    def _save_and_push_config(self) -> None:
        self.cfg.save()
        if self.session and self.session.is_running():
            self.session.update_config(self.cfg)

    # ---------------- Actions & Thread-Safe UI Queue ----------------

    def _poll_ui_queue(self) -> None:
        updated = False
        while True:
            try:
                kind, payload = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            updated = True
            if kind == "status":
                text = str(payload)
                self.status_var.set(text)
                if text.startswith("Aktif:"):
                    self.status_badge.configure(bg="#1f6feb", fg="#ffffff")
                elif text == "PC Modu":
                    self.status_badge.configure(bg="#238636", fg="#ffffff")
                else:
                    self.status_badge.configure(bg="#2d333b", fg=FG_TEXT)
            elif kind == "exit":
                self.start_btn.configure(text="▶  KVM'i Başlat", bg=ACCENT_BTN, activebackground="#2ea043")
                self.status_var.set("Durduruldu")
                self.status_badge.configure(bg="#2d333b", fg=FG_TEXT)
        if updated:
            self.root.update_idletasks()
        self.root.after(40, self._poll_ui_queue)

    def _set_status(self, text: str) -> None:
        self._ui_queue.put(("status", text))

    def _on_session_exit(self, code: int) -> None:
        self._ui_queue.put(("exit", code))

    def _toggle_kvm(self) -> None:
        if self.session and self.session.is_running():
            self.session.stop()
            self.start_btn.configure(text="▶  KVM'i Başlat", bg=ACCENT_BTN, activebackground="#2ea043")
            self._set_status("Durduruldu")
            return

        self._apply_device_fields()
        self._on_global_changed()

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

    def _test_lan_connection(self) -> None:
        self._apply_device_fields()
        dev = self._selected_device()
        if dev.kind != "lan":
            return
        try:
            client = LanAgentClient(dev.lan_address, dev.lan_pin, timeout=3.0)
            client.connect()
            os_name = client.remote_os
            client.close()
            messagebox.showinfo("Bağlantı Başarılı", f"{dev.name} erişilebilir!\nSistem: {os_name}")
        except Exception as exc:
            messagebox.showerror("Bağlantı Hatası", str(exc))

    def _open_android_discovery(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Ağdaki Android Cihazları (mDNS + Helper APK)")
        win.configure(bg=BG_DARK)
        win.geometry("520x320")
        win.transient(self.root)

        status_lbl = tk.Label(
            win, text="Ağ taranıyor (ADB mDNS + UDP 24801)...",
            bg=BG_DARK, fg="#58a6ff", font=("Segoe UI Semibold", 9), pady=8,
        )
        status_lbl.pack(fill=tk.X, padx=14)

        lb = tk.Listbox(
            win, bg=BG_INPUT, fg=FG_TEXT, selectbackground="#1f6feb",
            selectforeground="#ffffff", highlightthickness=1,
            highlightbackground="#30363d", relief=tk.FLAT, font=("Consolas", 9),
        )
        lb.pack(fill=tk.BOTH, expand=True, padx=14, pady=(0, 10))

        found_items: list[DiscoveredAndroid] = []

        def run_scan() -> None:
            status_lbl.configure(text="Ağ taranıyor (ADB mDNS + UDP 24801)...", fg="#58a6ff")
            lb.delete(0, tk.END)
            found_items.clear()

            def _worker() -> None:
                try:
                    _, adb_path = find_scrcpy_and_adb()
                    items = discover_android_devices(adb_path, beacon_wait=1.6)
                except Exception as exc:
                    win.after(0, lambda: status_lbl.configure(text=f"Hata: {exc}", fg="#ff7b72"))
                    return

                def _render() -> None:
                    found_items.clear()
                    found_items.extend(items)
                    lb.delete(0, tk.END)
                    if not items:
                        status_lbl.configure(
                            text="Cihaz bulunamadı. Tablette Kablosuz Hata Ayıklama veya Helper APK açık mı?",
                            fg="#f0b429",
                        )
                        return
                    status_lbl.configure(text=f"{len(items)} cihaz bulundu.", fg="#7ee787")
                    for it in items:
                        parts = [it.name or it.ip, it.ip]
                        if it.connect_port:
                            parts.append(f"Bağlan:{it.connect_port}")
                        if it.pair_port:
                            parts.append(f"Eşleştir:{it.pair_port}")
                        if it.via_helper and not it.connect_port and not it.pair_port:
                            parts.append("Helper APK (Kablosuz Hata Ayıklama bekleniyor)")
                        lb.insert(tk.END, "  " + "  |  ".join(parts))
                    lb.selection_set(0)

                win.after(0, _render)

            threading.Thread(target=_worker, daemon=True).start()

        def pick_selected() -> Optional[DiscoveredAndroid]:
            sel = lb.curselection()
            if not sel:
                messagebox.showinfo("Bilgi", "Listeden bir cihaz seçin.", parent=win)
                return None
            return found_items[int(sel[0])]

        def use_for_connect() -> None:
            it = pick_selected()
            if not it:
                return
            if not it.connect_port:
                messagebox.showwarning(
                    "Port Yok",
                    "Bu cihazda Kablosuz Hata Ayıklama bağlantı portu henüz görünmüyor.\n"
                    "Tablette 'Kablosuz hata ayıklama' seçeneğini açıp Yenile'ye basın.",
                    parent=win,
                )
                return
            self.adb_mode_var.set("wifi")
            self.wifi_ip_var.set(it.connect_addr)
            if it.name and self.dev_name_var.get().startswith("Android"):
                self.dev_name_var.set(it.name)
            self._apply_device_fields()
            win.destroy()

        def pair_selected() -> None:
            it = pick_selected()
            if not it:
                return
            if not it.pair_port:
                messagebox.showwarning(
                    "Eşleştirme Modu Kapalı",
                    "Tablette 'Eşleştirme kodu ile cihaz eşleştir' ekranını açıp Yenile'ye basın.",
                    parent=win,
                )
                return
            code = simpledialog.askstring(
                "6 Haneli Kod",
                f"Hedef: {it.pair_addr}\nTabletteki 6 haneli eşleştirme kodunu girin:",
                parent=win,
            )
            if not code:
                return
            try:
                _, adb_path = find_scrcpy_and_adb()
                res = run_adb(adb_path, ["pair", it.pair_addr, code.strip()])
                out = (res.stdout + "\n" + res.stderr).strip()
                if res.returncode == 0:
                    messagebox.showinfo("Eşleştirildi", out or "Eşleştirme başarılı! Şimdi Yenile'ye basıp bağlanabilirsiniz.", parent=win)
                    run_scan()
                else:
                    messagebox.showerror("Eşleştirme Hatası", out or "Başarısız.", parent=win)
            except Exception as exc:
                messagebox.showerror("Hata", str(exc), parent=win)

        btns = tk.Frame(win, bg=BG_DARK, padx=14, pady=10)
        btns.pack(fill=tk.X)

        tk.Button(
            btns, text="Yenile", bg="#30363d", fg=FG_TEXT, relief=tk.FLAT,
            padx=12, pady=6, font=("Segoe UI", 9), command=run_scan,
        ).pack(side=tk.LEFT)

        tk.Button(
            btns, text="Kod ile Eşleştir", bg="#2d2547", fg="#d2a8ff", relief=tk.FLAT,
            padx=12, pady=6, font=("Segoe UI Semibold", 9), command=pair_selected,
        ).pack(side=tk.LEFT, padx=(8, 0))

        tk.Button(
            btns, text="Seç ve Wi-Fi IP'ye Yaz", bg=ACCENT_BTN, fg="#ffffff", relief=tk.FLAT,
            padx=14, pady=6, font=("Segoe UI Semibold", 9), command=use_for_connect,
        ).pack(side=tk.RIGHT)

        run_scan()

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
                messagebox.showwarning("Uyarı", "Tablete ulaşılamadı. Önce USB/Wi-Fi ADB ile bağlanın.")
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
