@echo off
rem Starts PeakCut so other devices on your network (a phone, another computer) can open it, not just this one.
rem It listens on 0.0.0.0, which means every network address of this computer. Everything else is the same as
rem run-windows.bat, which this file calls.
rem
rem  - Sign-in is off by default, so ANYONE who can reach this computer on the network can use PeakCut and your AI
rem    key. On a network you do not trust, put PEAKCUT_ACCOUNTS=1 in the .env file first.
rem  - Windows Firewall may ask whether to allow Python on private networks. Choose yes, or other devices cannot connect.
rem  - To change the port, set PEAKCUT_PORT in .env (the default is 8765).
setlocal
cd /d "%~dp0"
set PEAKCUT_HOST=0.0.0.0

set LANIP=
for /f "usebackq delims=" %%i in (`powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -match '^(192\.168|10\.|172\.(1[6-9]|2[0-9]|3[01]))' -and $_.PrefixOrigin -ne 'WellKnown' } | Select-Object -First 1).IPAddress" 2^>nul`) do set LANIP=%%i

set PORT=%PEAKCUT_PORT%
if "%PORT%"=="" set PORT=8765
echo.
echo   Other devices on your network can open:  http://%LANIP%:%PORT%
echo   This computer:                           http://127.0.0.1:%PORT%
echo   (If the port is set in .env, use that one.)
echo.
call "%~dp0run-windows.bat"
