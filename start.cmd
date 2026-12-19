@echo off
rem Start the MEMORY LEAK API + dashboard on http://127.0.0.1:8000 (Ctrl+C to stop).
cd /d "%~dp0"
if not exist ".venv\Scripts\memoryleak.exe" (echo Run install.cmd first. & pause & exit /b 1)
".venv\Scripts\memoryleak.exe" serve
pause
