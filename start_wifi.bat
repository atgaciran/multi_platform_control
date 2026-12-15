@echo off
cd /d "%~dp0"
echo Kablosuz ADB (Wi-Fi) modu baslatiliyor...
echo Not: Ilk geciste tabletin USB ile bagli olmasi yeterlidir; scrcpy otomatik Wi-Fi'a gecirir.
echo Dogrudan IP ile baglanmak icin: python kvm_control.py --mode wifi --ip 192.168.x.x:5555
python kvm_control.py --mode wifi
pause
