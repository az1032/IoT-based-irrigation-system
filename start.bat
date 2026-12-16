@echo off
title Akilli Kuyu Sulama Sistemi
cd /d "%~dp0"
echo ============================================================
echo   AKILLI KUYU SULAMA SISTEMI BASLATILIYOR...
echo   RAM Tuketimi: ~15 MB
echo   Kuyu Yonetim Paneli: http://localhost:8080/dashboard.html
echo   Tanitim Sayfasi    : http://localhost:8080
echo ============================================================
python server.py
pause
