@echo off
set PYTHON=C:\Users\Elysia\AppData\Local\Programs\Python\Python310\python.exe
set SCRIPT=%~dp0tts_reader.py

if not exist "%PYTHON%" (
    echo [Error] Python not found: %PYTHON%
    pause
    exit /b 1
)

"%PYTHON%" "%SCRIPT%"
pause