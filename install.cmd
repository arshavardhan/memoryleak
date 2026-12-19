@echo off
rem MEMORY LEAK one-click setup for this laptop (Windows, CPU): Ollama models + install + validation.
rem Chat model qwen2.5:3b (1.9 GB) + embeddings nomic-embed-text:v1.5 (274 MB) = about 2.2 GB download.
rem Faster/better machine? edit -ChatModel below to qwen2.5:7b (4.7 GB).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup_ollama.ps1" -ChatModel qwen2.5:3b
echo.
if errorlevel 1 (echo Setup or validation reported a problem. Scroll up, or send the output to Claude.) else (echo All set. Double-click start.cmd to open the dashboard/API.)
pause
