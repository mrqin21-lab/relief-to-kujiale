@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
cd /d "%SCRIPT_DIR%"
echo ======================================================
echo   浮雕转酷家乐 Studio - Windows 一键安装依赖
echo ======================================================
echo.
python --version >nul 2>&1
if errorlevel 1 (
  echo [错误] 未检测到 Python，请先安装 Python 3.10+ 并勾选 Add Python to PATH。
  pause
  exit /b 1
)
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
echo.
if errorlevel 1 (
  echo [失败] 依赖安装失败，请检查网络后重试，或加入清华源。
) else (
  echo [完成] 依赖安装完成！现在可以双击 双击打开浮雕工具.bat 启动。
)
pause
