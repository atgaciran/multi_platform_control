@echo off
chcp 65001 >nul
cd /d "%~dp0"
set /p "PIN=Guvenlik PIN'i belirleyin [Enter=1234]: "
if "%PIN%"=="" set "PIN=1234"
python remote_agent.py --pin "%PIN%" --port 24800
pause
