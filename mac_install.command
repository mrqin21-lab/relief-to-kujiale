#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

echo "======================================================"
echo "  浮雕转酷家乐 Studio - macOS 一键安装环境"
echo "======================================================"
echo ""

# 自动探测可用的 Python 3（优先 Apple Silicon / Intel Homebrew）
PY_BIN=""
for candidate in \
    /opt/homebrew/bin/python3 \
    /usr/local/bin/python3 \
    "$(command -v python3 2>/dev/null || true)"; do
    if [ -n "$candidate" ] && [ -x "$candidate" ]; then
        if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
            PY_BIN="$candidate"
            break
        fi
    fi
done

if [ -z "$PY_BIN" ]; then
    echo "[未检测到 Python 3.10+]"
    echo "请先任选一种方式安装 Python 3 后，再重新运行本脚本："
    echo ""
    echo "  方式 1（推荐 Homebrew）："
    echo "    brew install python"
    echo ""
    echo "  方式 2（官网安装包）："
    echo "    https://www.python.org/downloads/macos/"
    echo ""
    read -r -p "按回车键退出..." _
    exit 1
fi

echo "使用 Python: $PY_BIN ($("$PY_BIN" --version))"
echo ""

if [ ! -d ".venv" ]; then
    echo "[1/3] 正在创建独立虚拟环境 .venv ..."
    "$PY_BIN" -m venv .venv
else
    echo "[1/3] 检测到已有 .venv，直接复用。"
fi

VENV_PY=".venv/bin/python"
echo "[2/3] 正在升级 pip ..."
"$VENV_PY" -m pip install --upgrade pip

echo "[3/3] 正在安装依赖（PySide6 / OpenCV / trimesh 等，首次可能需要 1~3 分钟）..."
# 若官方源下载较慢，可取消下方注释或手动追加：-i https://pypi.tuna.tsinghua.edu.cn/simple
"$VENV_PY" -m pip install -r requirements.txt

echo ""
echo "======================================================"
echo "  安装完成！以后直接双击 mac_open.command 即可启动。"
echo "  如需打包为原生 .app，可运行 mac_build_app.command。"
echo "======================================================"
