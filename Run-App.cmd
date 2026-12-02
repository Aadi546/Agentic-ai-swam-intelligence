@echo off
cd /d "%~dp0"
python -m src.repair run
if errorlevel 1 (
  echo.
  echo Startup failed. Check data\repair\logs for details.
  pause
)
