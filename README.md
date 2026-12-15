# Multi-Platform Control

[Türkçe](#türkçe) | [English](#english)

---

## Türkçe

Windows bilgisayarınızdan **Android tabletinizi** (Samsung Galaxy Tab S6 Lite SM-P610 vb.) tek klavye ve fareyle yönetmenizi sağlayan, `scrcpy` **UHID** tabanlı hafif yazılım KVM aracı.

### Özellikler
- **Ekran yansıtmadan düşük gecikmeli kontrol:** `scrcpy --no-video --no-audio --keyboard=uhid --mouse=uhid` ile tablette doğrudan sanal donanım klavye ve faresi oluşturur.
- **Tek tuşla geçiş (`Sol Alt`):** **Sol `Alt`** tuşuna tek başına basıp bırakarak PC ⇄ Tablet arasında anında geçiş yapar. `Alt+Tab`, `Alt+F4` ve Türkçe karakterler için `AltGr` (`Sağ Alt`) normal çalışmaya devam eder.
- **Görsel Ekran Düzeni Arayüzü (`start_gui.bat`):**
  - Tableti fareyle sürükleyip PC ekranının **sağ, sol, üst veya alt** kenarına konumlandırabilirsiniz.
  - Köşelere (Üst/Alt veya Sol/Sağ) ve ortaya yaklaştığında **manyetik hizalama (snap)** yapar.
  - PC ve Tablet çözünürlüklerini arayüzden manuel girebilir veya **Otomatik Algıla** ile okuyabilirsiniz.
  - İsteğe bağlı **Kenardan Otomatik Geçiş** (varsayılan kapalı): Açıldığında yalnızca eşleşen kenar çizgisinden çift yönlü yan monitör gibi geçiş yapabilirsiniz (Win32 Raw Input destekli).
- **Gizli Pencere (Stealth Mod):** `scrcpy` penceresini çerçevesiz ve şeffaf olarak çalıştırıp PC'ye dönüldüğünde otomatik küçültür.
- **Çoklu Bağlantı Desteği:** USB ADB, aynı ağda Kablosuz ADB (Wi-Fi) ve USB Debugging gerektirmeyen USB OTG modu.

### Gereksinimler
- **Windows 10 / 11**
- **Python 3.10+** (ek paket gerekmez, yalnızca standart kütüphane + `tkinter`)
- **scrcpy** (`winget install Genymobile.scrcpy` — dahili `adb` ile gelir)

### Tablet Hazırlığı (Android)
1. **Ayarlar → Tablet hakkında → Yazılım bilgileri → Yapım numarası** üzerine 7 kez dokunarak Geliştirici Seçeneklerini açın.
2. **USB için:** **Geliştirici seçenekleri → USB hata ayıklama** seçeneğini açın, tableti USB ile bağlayıp izni onaylayın. *(USB Hata Ayıklama açmadan `start_otg.bat` da kullanabilirsiniz.)*
3. **Aynı ağda Wi-Fi için:** **Geliştirici seçenekleri → Kablosuz hata ayıklama** seçeneğini açın.

### Kullanım
- **Arayüz ile başlatma (Önerilen):** `start_gui.bat` dosyasına çift tıklayın.
- **USB ADB:** `start_usb.bat`
- **Aynı ağda Wi-Fi ADB (kablosuz):** `start_wifi_lan.bat` *(ilk seferde `pair` yazarak eşleştirebilirsiniz; son IP otomatik hatırlanır)*
- **USB'den Wi-Fi'a otomatik geçiş:** `start_wifi.bat`
- **USB OTG (ADB gerekmez):** `start_otg.bat`
- **Türkçe Q fiziksel klavye ayarı (1 kez):** Arayüzdeki **Türkçe Klavye Ayarı** butonunu kullanın veya terminalde:
  ```powershell
  python kvm_control.py --keyboard-layout
  ```

---

## English

A lightweight Windows-to-Android software KVM tool powered by `scrcpy` **UHID**, allowing you to control an Android tablet (e.g. Samsung Galaxy Tab S6 Lite SM-P610) and your Windows PC with a single keyboard and mouse.

### Features
- **Zero-mirroring, low-latency input:** Uses `scrcpy --no-video --no-audio --keyboard=uhid --mouse=uhid` to register a virtual physical HID keyboard and mouse directly in Android's kernel.
- **Single-key toggle (`Left Alt`):** Tap **Left `Alt`** by itself to switch instantly between PC ⇄ Tablet. `Alt+Tab`, `Alt+F4`, and `Right Alt` (`AltGr`) continue working normally.
- **Visual Display Arrangement GUI (`start_gui.bat`):**
  - Drag the tablet around the PC screen to place it on the **right, left, top, or bottom** edge.
  - **Magnetic snap alignment** to flush corners (Top/Bottom or Left/Right) and center.
  - Edit **PC and Tablet resolutions** directly in the UI or click **Auto-Detect** (reads Windows display size and `adb shell wm size`).
  - Optional **Auto Edge Switch** (disabled by default): When enabled, moving the mouse across the overlapping edge switches seamlessly both ways (using Win32 Raw Input for Tablet → PC return).
- **Stealth Window Mode:** Runs the `scrcpy` capture window borderless and near-invisible, auto-minimizing when you return to Windows.
- **Flexible Connectivity:** USB ADB, same-network Wireless ADB (Wi-Fi), and USB OTG (no USB Debugging required).

### Requirements
- **Windows 10 / 11**
- **Python 3.10+** (stdlib + `tkinter` only, no `pip` dependencies)
- **scrcpy** (`winget install Genymobile.scrcpy`, includes `adb`)

### Tablet Setup (Android)
1. Enable Developer Options: **Settings → About tablet → Software information → tap Build number 7 times**.
2. **For USB:** Enable **USB debugging**, connect via USB, and approve the authorization prompt. *(Or use `start_otg.bat` without USB debugging.)*
3. **For same-network Wi-Fi:** Enable **Wireless debugging** under Developer Options.

### Usage
- **Launch GUI (Recommended):** Double-click `start_gui.bat`.
- **USB ADB:** `start_usb.bat`
- **Same-network Wi-Fi ADB (cable-free):** `start_wifi_lan.bat` *(type `pair` on first run to pair; last target is remembered locally)*
- **USB → Wi-Fi auto switch:** `start_wifi.bat`
- **USB OTG (no ADB):** `start_otg.bat`
- **Configure physical keyboard layout on Android (one-time):** Click **Türkçe Klavye Ayarı** in the GUI or run:
  ```powershell
  python kvm_control.py --keyboard-layout
  ```
