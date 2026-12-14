@echo off
rem Builds a single-file Windows executable: dist\Live Recording Editor.exe
cd /d "%~dp0"
if not exist .venv (
  py -3 -m venv .venv 2>nul || python -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\pip install -r requirements.txt
)
.venv\Scripts\pip install pyinstaller
.venv\Scripts\pyinstaller --noconfirm --onefile --windowed --name "Live Recording Editor" --icon assets\icon.ico --add-data "assets;assets" --add-data "lre\locales;lre\locales" --add-data "LICENSE;." --add-data "LICENSE-GPL-3.0.txt;." --collect-data _sounddevice_data main.py
echo.
echo Executable ready: dist\Live Recording Editor.exe
if not defined CI pause
