@echo off
chcp 65001 >nul
title XAU/USD AI + Obsidian Brain v5.0
echo ====================================================================
echo   XAU/USD AI + Obsidian Brain v5.0 ishga tushirilmoqda...
echo ====================================================================
echo.
if not exist "venv" (
    echo [1/3] Virtual muhit yaratilmoqda...
    python -m venv venv
)
call venv\Scripts\activate.bat
echo [2/3] Kerakli kutubxonalar tekshirilmoqda (flask, requests)...
pip install -q -r requirements.txt
echo [3/3] Ilova ishga tushmoqda va brauzer ochilmoqda...
start "" http://127.0.0.1:5000
python xauusd_obsidian_ai.py
pause
