package com.mpcontrol.helper;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.Enumeration;

public class MainActivity extends Activity {
    private static final int BEACON_PORT = 24801;

    private volatile boolean broadcasting = false;
    private Thread beaconThread;
    private TextView ipText;
    private TextView statusText;
    private TextView adbStatusText;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        int bgDark = Color.parseColor("#12161f");
        int bgCard = Color.parseColor("#1b2230");
        int fgText = Color.parseColor("#e6edf3");
        int fgMuted = Color.parseColor("#8b949e");
        int accentBlue = Color.parseColor("#1f6feb");
        int accentGreen = Color.parseColor("#238636");
        int accentGray = Color.parseColor("#30363d");

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(bgDark);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(24), dp(32), dp(24), dp(24));
        root.setGravity(Gravity.CENTER_HORIZONTAL);
        scroll.addView(root);

        TextView title = new TextView(this);
        title.setText("Multi-Platform Control");
        title.setTextColor(fgText);
        title.setTextSize(22);
        title.setTypeface(null, Typeface.BOLD);
        root.addView(title);

        TextView sub = new TextView(this);
        sub.setText("Ortak Ağ Hızlı Eşleştirme Yardımcısı");
        sub.setTextColor(fgMuted);
        sub.setTextSize(14);
        sub.setPadding(0, dp(4), 0, dp(20));
        root.addView(sub);

        // Info Card
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(18), dp(18), dp(18), dp(18));
        GradientDrawable cardBg = new GradientDrawable();
        cardBg.setColor(bgCard);
        cardBg.setCornerRadius(dp(12));
        cardBg.setStroke(dp(1), Color.parseColor("#30363d"));
        card.setBackground(cardBg);
        LinearLayout.LayoutParams cardLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        cardLp.bottomMargin = dp(16);
        root.addView(card, cardLp);

        TextView modelTv = new TextView(this);
        modelTv.setText("Cihaz: " + Build.MANUFACTURER + " " + Build.MODEL);
        modelTv.setTextColor(fgText);
        modelTv.setTextSize(15);
        modelTv.setTypeface(null, Typeface.BOLD);
        card.addView(modelTv);

        ipText = new TextView(this);
        ipText.setTextColor(Color.parseColor("#58a6ff"));
        ipText.setTextSize(18);
        ipText.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        ipText.setPadding(0, dp(8), 0, dp(6));
        card.addView(ipText);

        statusText = new TextView(this);
        statusText.setTextColor(Color.parseColor("#7ee787"));
        statusText.setTextSize(13);
        card.addView(statusText);

        adbStatusText = new TextView(this);
        adbStatusText.setTextSize(12);
        adbStatusText.setPadding(0, dp(6), 0, 0);
        card.addView(adbStatusText);

        // Button 1: Open Wireless Debugging / Developer Options
        Button devBtn = makeButton("1. Kablosuz Hata Ayıklamayı Aç", accentBlue);
        devBtn.setOnClickListener(v -> openDeveloperSettings());
        root.addView(devBtn, buttonParams());

        // Button 2: Open Physical Keyboard Settings
        Button kbBtn = makeButton("2. Fiziksel Klavye Düzeni (TR Q)", accentGray);
        kbBtn.setOnClickListener(v -> {
            try {
                startActivity(new Intent("android.settings.HARD_KEYBOARD_SETTINGS"));
            } catch (Exception e) {
                Toast.makeText(this, "Ayarlar açılamadı", Toast.LENGTH_SHORT).show();
            }
        });
        root.addView(kbBtn, buttonParams());

        // Button 3: Refresh IP & Send Beacon Immediately
        Button refBtn = makeButton("Ağda Kendini Tekrar Duyur", accentGreen);
        refBtn.setOnClickListener(v -> {
            updateIpLabel();
            tryAutoEnableWirelessDebugging();
            new Thread(this::sendSingleBeacon).start();
            Toast.makeText(this, "PC'ye yayın gönderildi", Toast.LENGTH_SHORT).show();
        });
        root.addView(refBtn, buttonParams());

        TextView help = new TextView(this);
        help.setText(
                "\nNasıl kullanılır:\n"
                + "1) Yukarıdan 'Kablosuz Hata Ayıklamayı Aç' butonuna dokunun ve aktif edin.\n"
                + "2) PC'deki Multi-Platform Control arayüzünde 'Ağda Ara' butonuna basın.\n"
                + "3) İlk seferde tablette 'Eşleştirme kodu ile cihaz eşleştir' ekranını açıp sadece 6 haneli kodu PC'ye girin."
        );
        help.setTextColor(fgMuted);
        help.setTextSize(13);
        help.setLineSpacing(dp(4), 1.0f);
        root.addView(help);

        setContentView(scroll);
        updateIpLabel();
    }

    @Override
    protected void onResume() {
        super.onResume();
        updateIpLabel();
        tryAutoEnableWirelessDebugging();
        startBeacon();
    }

    private void tryAutoEnableWirelessDebugging() {
        boolean hasPerm = checkSelfPermission(Manifest.permission.WRITE_SECURE_SETTINGS)
                == PackageManager.PERMISSION_GRANTED;
        if (!hasPerm) {
            adbStatusText.setText("○ Otomatik Kablosuz Hata Ayıklama: İzin bekleniyor");
            adbStatusText.setTextColor(Color.parseColor("#8b949e"));
            return;
        }
        try {
            Settings.Global.putInt(getContentResolver(), "adb_wifi_enabled", 1);
            adbStatusText.setText("● Kablosuz Hata Ayıklama otomatik açıldı");
            adbStatusText.setTextColor(Color.parseColor("#7ee787"));
        } catch (Exception e) {
            adbStatusText.setText("○ Kablosuz Hata Ayıklama otomatik açılamadı");
            adbStatusText.setTextColor(Color.parseColor("#f0b429"));
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        stopBeacon();
    }

    private void openDeveloperSettings() {
        try {
            startActivity(new Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS));
        } catch (Exception e) {
            try {
                startActivity(new Intent(Settings.ACTION_DEVICE_INFO_SETTINGS));
                Toast.makeText(this, "Yapım numarasına 7 kez dokunup Geliştirici Seçeneklerini açın", Toast.LENGTH_LONG).show();
            } catch (Exception ignored) {
                Toast.makeText(this, "Ayarlar açılamadı", Toast.LENGTH_SHORT).show();
            }
        }
    }

    private void updateIpLabel() {
        String ip = getLocalIpv4();
        if (ip == null) {
            ipText.setText("Wi-Fi bağlı değil");
            statusText.setText("Ortak Wi-Fi ağına bağlanın");
            statusText.setTextColor(Color.parseColor("#f0b429"));
        } else {
            ipText.setText("IP: " + ip);
            statusText.setText("● Ağda yayın aktif (UDP " + BEACON_PORT + ")");
            statusText.setTextColor(Color.parseColor("#7ee787"));
        }
    }

    private void startBeacon() {
        if (broadcasting) return;
        broadcasting = true;
        beaconThread = new Thread(() -> {
            while (broadcasting) {
                sendSingleBeacon();
                try {
                    Thread.sleep(1500);
                } catch (InterruptedException ignored) {
                    break;
                }
            }
        }, "MpcBeacon");
        beaconThread.start();
    }

    private void stopBeacon() {
        broadcasting = false;
        if (beaconThread != null) {
            beaconThread.interrupt();
            beaconThread = null;
        }
    }

    private void sendSingleBeacon() {
        String ip = getLocalIpv4();
        if (ip == null) return;
        String safeName = (Build.MODEL == null ? "Android" : Build.MODEL).replace("\"", "");
        String json = "{\"app\":\"mpc-helper\",\"name\":\"" + safeName + "\",\"ip\":\"" + ip + "\"}";
        byte[] data = json.getBytes(StandardCharsets.UTF_8);

        try (DatagramSocket sock = new DatagramSocket()) {
            sock.setBroadcast(true);
            DatagramPacket pkt = new DatagramPacket(
                    data, data.length, InetAddress.getByName("255.255.255.255"), BEACON_PORT);
            sock.send(pkt);
        } catch (Exception ignored) {
        }
    }

    private String getLocalIpv4() {
        try {
            Enumeration<NetworkInterface> ifaces = NetworkInterface.getNetworkInterfaces();
            if (ifaces == null) return null;
            for (NetworkInterface nif : Collections.list(ifaces)) {
                if (!nif.isUp() || nif.isLoopback()) continue;
                for (InetAddress addr : Collections.list(nif.getInetAddresses())) {
                    if (addr instanceof Inet4Address && !addr.isLoopbackAddress()) {
                        return addr.getHostAddress();
                    }
                }
            }
        } catch (Exception ignored) {
        }
        return null;
    }

    private Button makeButton(String text, int bgColor) {
        Button btn = new Button(this);
        btn.setText(text);
        btn.setAllCaps(false);
        btn.setTextColor(Color.WHITE);
        btn.setTextSize(15);
        btn.setTypeface(null, Typeface.BOLD);
        btn.setPadding(dp(16), dp(14), dp(16), dp(14));
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(bgColor);
        bg.setCornerRadius(dp(10));
        btn.setBackground(bg);
        return btn;
    }

    private LinearLayout.LayoutParams buttonParams() {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(12);
        return lp;
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
