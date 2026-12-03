













































































































































.
@echo off
title Cloud Monitoring System

set "VMRUN=C:\Program Files (x86)\VMware\VMware Workstation\vmrun.exe"
set "VMX=C:\Users\Asus\OneDrive\Documents\Virtual Machines\server\server.vmx"
set "PROJECT=C:\Users\Asus\CloudMonitoring_Improved\CloudMonitoring"
set "PYTHON=C:\Users\Asus\CloudMonitoring_Improved\.venv\Scripts\python.exe"

echo ======================================
echo       Cloud Monitoring System
echo ======================================

echo.
echo [1/4] Starting Ubuntu Server...

"%VMRUN%" list | findstr /i /c:"%VMX%" >nul
if errorlevel 1 (
    "%VMRUN%" start "%VMX%" gui
) else (
    echo Ubuntu is already running.
)

echo.
echo [2/4] Starting Windows Monitoring Agent...
start "Windows Monitor" /D "%PROJECT%" "%PYTHON%" monitor.py

echo.
echo [3/4] Starting Flask Dashboard...
start "Flask Dashboard" /D "%PROJECT%" "%PYTHON%" app.py

echo.
echo Waiting for services...
timeout /t 10 /nobreak >nul

echo.
echo [4/4] Opening Dashboard...
start "" "http://127.0.0.1:5000"

echo.
echo Startup commands completed.
echo Ubuntu Agent starts automatically with Ubuntu.
pause
