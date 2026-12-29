@echo off
cd /d "%~dp0"
echo Running M2016 Auto Reload patch installer...
python make_m2016_patch.py %*
echo.
pause