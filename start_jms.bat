@echo off
title NMTG JMS SERVER - PORT 8000

cd /d C:\Users\Admin\Desktop\Het\demo2

:START
cls
echo ==========================================
echo NMTG JMS SERVER STARTING ON PORT 8000
echo Date: %date% Time: %time%
echo ==========================================

venv\Scripts\python.exe app.py

echo ==========================================
echo JMS SERVER STOPPED
echo Restarting in 5 seconds...
echo ==========================================

timeout /t 5 /nobreak

goto START