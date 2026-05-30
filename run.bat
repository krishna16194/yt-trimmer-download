@echo off
REM Launch the YouTube Trimmer web app and open it in the browser.
cd /d "%~dp0"
start "" http://127.0.0.1:5000
python app.py
pause
