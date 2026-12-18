@echo off
chcp 65001 >nul
rem ============================================================
rem  VisionAI Studio 3 - lanzador de la app (F8 / T24, R8: GUI web)
rem  Usa el venv del proyecto y apunta PYTHONPATH a src (const. #7).
rem  100%% local: ninguna llamada de red en ejecucion (const. #5).
rem ============================================================
cd /d "%~dp0"

set "PYTHONPATH=src"
set "PYEXE=%~dp0.venv\Scripts\python.exe"

if not exist "%PYEXE%" (
    echo [VisionAI] No se encuentra el entorno virtual en .venv\
    echo.
    echo Crealo con:
    echo     uv venv .venv
    echo     uv pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)

"%PYEXE%" -m visionai.gui_web
if errorlevel 1 (
    echo.
    echo [VisionAI] La GUI termino con errores.
    pause
)