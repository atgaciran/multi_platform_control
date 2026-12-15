@echo off
cd /d "%~dp0"
python kvm_control.py --mode usb
pause
