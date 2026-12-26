#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

echo "======================================================"
echo "  浮雕转酷家乐 Studio - 打包 macOS 原生 .app"
echo "======================================================"
echo ""

if [ -x ".venv/bin/python" ]; then
    PY_BIN=".venv/bin/python"
else
    echo "[提示] 未检测到 .venv，请先运行 ./mac_install.command 安装运行环境。"
    read -r -p "按回车键退出..." _
    exit 1
fi

if ! "$PY_BIN" -m PyInstaller --version >/dev/null 2>&1; then
    echo "[1/3] 正在安装 PyInstaller ..."
    "$PY_BIN" -m pip install pyinstaller
else
    echo "[1/3] 已检测到 PyInstaller。"
fi

echo "[2/3] 正在生成 macOS 图标 (.icns) ..."
mkdir -p build
ICONSET_DIR="build/relief_icon.iconset"
rm -rf "$ICONSET_DIR"
mkdir -p "$ICONSET_DIR"

if [ -f "assets/relief_icon.png" ]; then
    for sz in 16 32 128 256 512; do
        sips -z "$sz" "$sz" "assets/relief_icon.png" --out "$ICONSET_DIR/icon_${sz}x${sz}.png" >/dev/null
        sz2=$((sz * 2))
        sips -z "$sz2" "$sz2" "assets/relief_icon.png" --out "$ICONSET_DIR/icon_${sz}x${sz}@2x.png" >/dev/null
    done
    iconutil -c icns "$ICONSET_DIR" -o "build/relief_icon.icns"
    ICON_ARG=(--icon "build/relief_icon.icns")
else
    ICON_ARG=()
fi

echo "[3/3] 正在打包 .app（可能需要 1~3 分钟）..."
"$PY_BIN" -m PyInstaller --noconfirm --clean --onedir --windowed \
    --name "浮雕转酷家乐Studio" \
    "${ICON_ARG[@]}" \
    --add-data "assets:assets" \
    --collect-all fast_simplification \
    --collect-all trimesh \
    relief_gui.py

echo ""
echo "[完成] 已生成：dist/浮雕转酷家乐Studio.app"
echo "你可以直接将它拖入「应用程序（Applications）」文件夹使用。"
if command -v open >/dev/null 2>&1; then
    open dist
fi
