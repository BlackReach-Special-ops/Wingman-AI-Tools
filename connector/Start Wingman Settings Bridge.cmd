@echo off
cd /d "%~dp0"
where py >nul 2>&1
if not errorlevel 1 (
  py -3 wingman_bridge.py
  goto done
)
where python >nul 2>&1
if not errorlevel 1 (
  python wingman_bridge.py
  goto done
)
echo Python 3 is required. No third-party Python packages are required.
echo Get Python only from https://www.python.org/downloads/windows/ if necessary.
:done
pause
