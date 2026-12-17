@echo off
title Warden
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python is not installed. Get it from https://www.python.org/downloads/ and tick "Add Python to PATH".
    pause
    exit /b
)
if not exist .venv (
    echo Setting up for the first time...
    python -m venv .venv
    .venv\Scripts\python -m pip install -q -r requirements.txt
)
if not exist .env (
    echo Missing .env file. Copy .env.example to .env and paste the bot token in it.
    pause
    exit /b
)

:run
if exist data\rollback.py .venv\Scripts\python data\rollback.py
.venv\Scripts\python bot.py
rem 1 = crashed, 3 = keeps crashing, 4 = updated, anything else = stopped on purpose
if "%errorlevel%"=="4" goto run
if "%errorlevel%"=="3" goto slow
if not "%errorlevel%"=="1" goto stop
echo.
echo The bot stopped, restarting in 10 seconds. Close this window to stop it.
timeout /t 10 /nobreak >nul
goto run

:slow
echo.
echo The bot keeps crashing, trying again in 5 minutes. Close this window to stop it.
timeout /t 300 /nobreak >nul
goto run

:stop
pause
