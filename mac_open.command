#!/usr/bin/env bash

cd "$(dirname "$0")"

if [ -x ".venv/bin/python" ]; then
    exec ".venv/bin/python" relief_gui.py "$@"
elif command -v python3 >/dev/null 2>&1; then
    if ! python3 relief_gui.py "$@"; then
        echo ""
        echo "[启动失败] 如果提示缺少依赖，请先运行 ./mac_install.command 安装环境。"
        read -r -p "按回车键退出..." _
        exit 1
    fi
else
    echo "[未检测到 Python 3] 请先运行 ./mac_install.command 完成环境安装。"
    read -r -p "按回车键退出..." _
    exit 1
fi
