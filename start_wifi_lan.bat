@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul
cd /d "%~dp0"

set "CACHE_FILE=.wifi_target.txt"
set "SAVED_IP="
if exist "%CACHE_FILE%" (
    set /p SAVED_IP=<"%CACHE_FILE%"
)

echo ========================================================
echo   Ayni Agda Kablosuz (Wi-Fi ADB) KVM Baslatici
echo ========================================================
echo Tablette: Ayarlar ^> Gelistirici secenekleri ^> Kablosuz hata ayiklama
echo.
if defined SAVED_IP (
    echo Son kullanilan adres: !SAVED_IP!
    echo  - Ayni adresle baglanmak icin sadece ENTER'a basin
    echo  - Yeni IP:PORT yazabilirsiniz ^(orn: 192.168.1.42:37891 veya 192.168.1.42^)
    echo  - Ilk kez eslestirmek icin 'pair' yazin
) else (
    echo  - Tabletteki IP:PORT adresini girin ^(orn: 192.168.1.42:37891 veya 192.168.1.42^)
    echo  - Ilk kez eslestirmek icin 'pair' yazin
)
echo.

:ASK_TARGET
set "INPUT="
set /p "INPUT=Hedef [Enter=!SAVED_IP!]: "

if /i "!INPUT!"=="pair" (
    echo.
    echo Tablette 'Eslestirme kodu ile cihaz eslestir' secenegine dokunun.
    set /p "PAIR_ADDR=Eslestirme IP:PORT (orn: 192.168.1.42:41234): "
    set /p "PAIR_CODE=6 haneli eslestirme kodu: "
    python kvm_control.py --pair "!PAIR_ADDR!" "!PAIR_CODE!"
    echo.
    echo Eslestirme bitti. Simdi Kablosuz hata ayiklama ana ekranindaki IP:PORT'u girin.
    echo.
    goto ASK_TARGET
)

if "!INPUT!"=="" (
    if not defined SAVED_IP (
        echo [HATA] Bir IP:PORT adresi girmelisiniz.
        goto ASK_TARGET
    )
    set "TARGET=!SAVED_IP!"
) else (
    set "TARGET=!INPUT!"
)

rem Port yazilmadiysa varsayilan :5555 ekle
echo !TARGET! | findstr /c:":" >nul
if errorlevel 1 (
    set "TARGET=!TARGET!:5555"
)

echo !TARGET!>"%CACHE_FILE%"
echo.
echo [Wi-Fi KVM] Baglaniliyor: !TARGET!
python kvm_control.py --mode wifi --ip "!TARGET!"
pause
