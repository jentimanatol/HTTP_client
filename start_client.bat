@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if "%~1"=="" (
    py -3 myclient.py 127.0.0.1 5678 GET index.html
) else (
    py -3 myclient.py 127.0.0.1 5678 %*
)
set "socketExit=%errorlevel%"
pause
exit /b %socketExit%
