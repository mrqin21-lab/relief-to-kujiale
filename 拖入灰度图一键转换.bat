@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
set "OUT_DIR=%SCRIPT_DIR%output"
if "%~1"=="" goto :open_gui
set "HAS_ERROR=0"
echo 输出目录：%OUT_DIR%
echo.
for %%F in (%*) do call :process "%%~fF"
echo.
if "%HAS_ERROR%"=="1" goto :failed
echo [成功] 全部转换完成！正在为您打开输出文件夹...
start "" explorer "%OUT_DIR%"
goto :end

:open_gui
where pythonw >nul 2>nul && start "" pythonw "%SCRIPT_DIR%relief_gui.py" && exit /b 0
python "%SCRIPT_DIR%relief_gui.py"
if errorlevel 1 pause
exit /b 0

:process
echo 正在转换："%~1"
python "%SCRIPT_DIR%relief_to_kujiale.py" "%~1" --out "%OUT_DIR%" --width 1200 --depth 30 --faces 50000
if errorlevel 1 set "HAS_ERROR=1"
goto :eof

:failed
echo [失败] 部分文件转换出错，请查看上方提示信息。

:end
pause
