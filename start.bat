@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ======================================
echo       TELEGRAM BUYURTMA BOTI
echo ======================================

if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo .env fayli yaratildi. Uni ochib BOT_TOKEN va ADMIN_IDS qiymatlarini kiriting.
    notepad ".env"
)

if not exist ".venv\Scripts\python.exe" (
    echo Virtual muhit yaratilmoqda...
    py -m venv .venv
)

.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 (
    echo Kutubxonalarni o'rnatishda xatolik. Internet va Python o'rnatilganini tekshiring.
    pause
    exit /b 1
)

echo Bot ishga tushmoqda...
.venv\Scripts\python.exe app.py
pause
