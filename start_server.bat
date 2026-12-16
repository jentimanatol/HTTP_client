@echo off
setlocal
cd /d "%~dp0" || exit /b 1
py -3 myserver.py 5678 --root www %*
set "socketExit=%errorlevel%"
pause
exit /b %socketExit%
