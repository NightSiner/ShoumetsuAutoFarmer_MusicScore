@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
set "PYTHONIOENCODING=utf-8"
set "RUNS=%~1"
if not defined RUNS set "RUNS=0"
:loop
python -m shoumetsu.run --runs %RUNS%
echo [%date% %time%] python exited, restart in 10s
timeout /t 10 /nobreak >nul
if "%RUNS%"=="0" goto loop
