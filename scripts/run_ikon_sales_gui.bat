@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" scripts\ikon_shop_sales_gui.py
) else (
  python scripts\ikon_shop_sales_gui.py
)
