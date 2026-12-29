@echo off
rem Builds the Windows installer: dist\Live-Recording-Editor-<version>-Windows-Setup.exe
rem Needs Inno Setup 6 (free): https://jrsoftware.org/isdl.php
cd /d "%~dp0"
set CI_SAVED=%CI%
set CI=1
call build_exe_folder.bat
set CI=%CI_SAVED%
if not exist "dist\Live Recording Editor\Live Recording Editor.exe" (
  echo The folder version was not built.
  if not defined CI pause
  exit /b 1
)
for /f "tokens=2 delims==" %%v in ('findstr /b "__version__" lre\__init__.py') do set VERSION=%%~v
set VERSION=%VERSION: =%
set VERSION=%VERSION:"=%
set ISCC=
for %%p in ("%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe" "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe") do (
  if exist %%p set ISCC=%%p
)
if not defined ISCC (
  where iscc >nul 2>nul && set ISCC=iscc
)
if not defined ISCC (
  echo.
  echo Inno Setup 6 is not installed. Download it from https://jrsoftware.org/isdl.php and run this file again.
  if not defined CI pause
  exit /b 1
)
%ISCC% /Qp /DAppVersion=%VERSION% installer\windows.iss
if errorlevel 1 (
  echo Installer build failed.
  if not defined CI pause
  exit /b 1
)
echo.
echo Installer ready: dist\Live-Recording-Editor-%VERSION%-Windows-Setup.exe
if not defined CI pause
