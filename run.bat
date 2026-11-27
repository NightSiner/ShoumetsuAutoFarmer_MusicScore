@echo off
chcp 65001 >nul
setlocal
set PYTHONPATH=%~dp0src
set PYTHONIOENCODING=utf-8
python -m shoumetsu %*
