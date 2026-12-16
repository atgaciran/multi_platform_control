# Multi-Platform Control

[Türkçe](#türkçe) | [English](#english)

---

## Türkçe

Tek bir klavye ve fareyle **Windows PC**, **Android cihazlar** (`scrcpy` UHID) ve aynı yerel ağdaki **diğer Windows / Linux bilgisayarları** tek tuşla (**Sol `Alt`**) yönetmenizi sağlayan hafif yazılım KVM aracı.

### Özellikler
- **Tek Tuşla Geçiş (`Sol Alt`):** **Sol `Alt`** tuşuna tek başına basıp bırakarak `PC → Cihaz 1 → Cihaz 2 → PC` arasında anında geçiş yapar (`Alt+Tab`, `Alt+F4` ve `AltGr` normal çalışır). Acil çıkış: **`Ctrl + Alt + Esc`**.
- **Android Desteği:** `scrcpy` UHID modu ile USB ADB, Wi-Fi ADB veya USB OTG üzerinden sanal fiziksel klavye ve fare. Ortak ağda **ADB mDNS** ve **Yardımcı APK** (`UDP 24801`) ile otomatik keşif ve 6 haneli kodla hızlı eşleştirme.
- **Windows & Linux LAN Desteği:** Karşı bilgisayarda çalışan sıfır bağımlılıklı **`remote_agent.py`** ile **HMAC-SHA256 PIN doğrulamalı** TCP bağlantısı (Windows: `SendInput`, Linux: X11 ve Wayland uyumlu `/dev/uinput`).
- **Gizli Pencere Modu:** Android `scrcpy` penceresi çerçevesiz ve şeffaf çalışır, PC'ye dönünce otomatik küçülür.

### Gereksinimler
- **Ana PC:** Windows 10 / 11 ve Python 3.10+ (ek `pip` paketi gerekmez)
- **Android için:** `scrcpy` (`winget install Genymobile.scrcpy`, dahili `adb` içerir)
- **Diğer Windows / Linux PC için:** Yalnızca Python 3

### Kurulum ve Kullanım

#### 1. Ana Bilgisayarda Başlatma
1. `start_gui.bat` dosyasına çift tıklayın.
2. **+ Android** veya **+ Win/Linux (LAN)** ile cihaz ekleyin.
3. **▶ KVM'i Başlat** butonuna basın ve **Sol `Alt`** ile cihazlar arasında geçiş yapın.

#### 2. Android Cihaz Ekleme (Ortak Ağ)
1. GitHub **Releases** sayfasından `mpc-helper.apk` dosyasını indirip Android cihaza kurun *(veya `.\android_helper\build_apk.ps1` ile kendiniz derleyin)*.
2. Uygulamada **"1. Kablosuz Hata Ayıklamayı Aç"** butonuna dokunup Kablosuz Hata Ayıklamayı aktif edin.
   - *(İsteğe bağlı — Tam Otomatik Açma):* Cihaz 1 kez USB ile bağlıyken PC'den şu komutu verirseniz, uygulama her açıldığında Kablosuz Hata Ayıklamayı kendiliğinden açar:
     ```powershell
     adb shell pm grant com.mpcontrol.helper android.permission.WRITE_SECURE_SETTINGS
     ```
3. Ana PC'deki arayüzde **Ağda Ara** butonuna basın:
   - İlk eşleştirmede cihazda *"Eşleştirme kodu ile cihaz eşleştir"* ekranını açın, PC'de **Kod ile Eşleştir** deyip sadece **6 haneli kodu** girin.
   - Ardından **Seç ve Wi-Fi IP'ye Yaz** deyip **▶ KVM'i Başlat** ile bağlanın.
4. *(İsteğe bağlı — USB)*: USB Hata Ayıklama açıkken `start_usb.bat` veya USB Hata Ayıklama olmadan `start_otg.bat` kullanabilirsiniz.
5. *(İlk seferde 1 kez)*: Fiziksel klavye düzeni için arayüzdeki **TR Klavye** butonunu kullanın.

#### 3. Aynı Ağdaki Başka Bir Windows / Linux PC Ekleme
1. Karşı bilgisayara `remote_agent.py` ve `lan_protocol.py` dosyalarını kopyalayın.
2. Ajanı başlatın:
   - **Windows:** `start_agent.bat` (veya `python remote_agent.py --pin 1234 --port 24800`)
   - **Linux:** `./start_agent.sh` (veya `python3 remote_agent.py --pin 1234 --port 24800`)
   - *Linux `/dev/uinput` izni (tek seferlik):*
     ```bash
     sudo usermod -aG input $USER
     echo 'KERNEL=="uinput", GROUP="input", MODE="0660"' | sudo tee /etc/udev/rules.d/99-uinput.rules
     sudo udevadm control --reload-rules && sudo udevadm trigger
     ```
     *(Oturumu yeniden açın veya geçici olarak `sudo python3 remote_agent.py` kullanın.)*
3. Ekranda çıkan `IP:24800` ve PIN bilgisini ana PC arayüzüne girip **Bağlantıyı Test Et** deyin.

---

## English

A lightweight software KVM to control your **Windows PC**, **Android devices** (`scrcpy` UHID), and **other Windows / Linux PCs** on the same LAN with a single keyboard and mouse using a single-key **`Left Alt`** toggle.

### Features
- **Single-Key Switching (`Left Alt`):** Tap **Left `Alt`** solo to cycle across `PC → Device 1 → Device 2 → PC` (`Alt+Tab`, `Alt+F4`, and `AltGr` remain unaffected). Emergency release: **`Ctrl + Alt + Esc`**.
- **Android Support:** Virtual physical keyboard & mouse via `scrcpy` UHID over USB ADB, Wi-Fi ADB, or USB OTG. Fast same-network discovery via **ADB mDNS** + **Helper APK** (`UDP 24801`) with 6-digit code pairing.
- **Windows & Linux LAN Support:** Zero-dependency **`remote_agent.py`** with **HMAC-SHA256 PIN authentication** over TCP (Windows: `SendInput`, Linux: `/dev/uinput` for both X11 and Wayland).
- **Stealth Window Mode:** Borderless, near-invisible `scrcpy` window that auto-minimizes on PC return.

### Requirements
- **Host PC:** Windows 10 / 11 and Python 3.10+ (stdlib + `tkinter` only)
- **For Android:** `scrcpy` (`winget install Genymobile.scrcpy`, bundles `adb`)
- **For Windows / Linux targets:** Python 3 only

### Setup & Usage

#### 1. Start on Host PC
1. Double-click `start_gui.bat`.
2. Add your targets with **+ Android** or **+ Win/Linux (LAN)**.
3. Click **▶ KVM'i Başlat** and tap **Left `Alt`** to switch between devices.

#### 2. Add an Android Device (Same Network)
1. Download and install `mpc-helper.apk` from GitHub **Releases** *(or build locally with `.\android_helper\build_apk.ps1`)*.
2. Open the app and enable **Wireless debugging** using the shortcut button.
   - *(Optional — Auto-Enable):* Grant the one-time permission over USB so the app automatically turns on Wireless debugging whenever opened:
     ```powershell
     adb shell pm grant com.mpcontrol.helper android.permission.WRITE_SECURE_SETTINGS
     ```
3. In the Host GUI, click **Ağda Ara**:
   - On first pairing, open *"Pair device with pairing code"* on Android, click **Kod ile Eşleştir** on PC, and enter only the **6-digit code**.
   - Click **Seç ve Wi-Fi IP'ye Yaz**, then **▶ KVM'i Başlat**.
4. *(Optional — USB)*: Use `start_usb.bat` (USB debugging) or `start_otg.bat` (no USB debugging).

#### 3. Add Another Windows / Linux PC (Same Network)
1. Copy `remote_agent.py` and `lan_protocol.py` to the target PC.
2. Start the agent:
   - **Windows:** `start_agent.bat` (or `python remote_agent.py --pin 1234 --port 24800`)
   - **Linux:** `./start_agent.sh` (or `python3 remote_agent.py --pin 1234 --port 24800`)
   - *One-time Linux `/dev/uinput` permission:*
     ```bash
     sudo usermod -aG input $USER
     echo 'KERNEL=="uinput", GROUP="input", MODE="0660"' | sudo tee /etc/udev/rules.d/99-uinput.rules
     sudo udevadm control --reload-rules && sudo udevadm trigger
     ```
     *(Re-login, or run temporarily with `sudo python3 remote_agent.py`.)*
3. Enter the displayed `IP:24800` and PIN in the Host GUI and click **Bağlantıyı Test Et**.
