@echo off
cd /d "%~dp0"
echo USB OTG modu baslatiliyor (USB Hata Ayiklama gerekmez)...
python kvm_control.py --mode otg
pause
