@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
cd /d "%SCRIPT_DIR%"
echo ======================================================
echo   浮雕转酷家乐 Studio v2.0 - 一键打包 EXE 脚本
echo ======================================================
echo.
pyinstaller --noconfirm --clean --onedir --windowed ^
  --name "浮雕转酷家乐工具" ^
  --icon "assets\relief_icon.ico" ^
  --add-data "assets;assets" ^
  --collect-all fast_simplification ^
  --collect-all trimesh ^
  relief_gui.py
echo.
if errorlevel 1 (
  echo [失败] 打包出错，请检查上方提示。
) else (
  echo [成功] 已生成独立版：dist\浮雕转酷家乐工具\浮雕转酷家乐工具.exe
  start "" explorer "dist\浮雕转酷家乐工具"
)
pause
