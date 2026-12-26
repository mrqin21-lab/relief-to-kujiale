@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
where pythonw >nul 2>nul && start "" pythonw "%SCRIPT_DIR%relief_gui.py" %* && exit /b 0
python "%SCRIPT_DIR%relief_gui.py" %*
if errorlevel 1 pause
