# 浮雕转酷家乐 Studio

极简、现代、专为**外墙浮雕**打造的灰度图转酷家乐 `.glb` 桌面工具，支持 **Windows** 与 **macOS**（Apple Silicon M 系列 / Intel）。

输入常见灰度图（`.bmp` / `.png` / `.jpg` / `.tif` / `.webp`），一键生成轻量化、水密闭合、法线锐利的 glTF 2.0 `.glb` 模型，**直接上传酷家乐即可使用**，默认素白石膏材质，进酷家乐直接替换真实外墙石材/砂岩/漆面材质。

---

## 核心特性

- **沉浸式 3D 视口**：支持直接点击或拖入灰度图；鼠标左键拖动实时旋转太阳光观察浮雕立体起伏；顶部悬浮切换 `实时立体` / `抠图检查` / `成品 3D`。
- **交互式魔棒抠图**：遇到白底方角或多余杂边时，切到 `抠图检查` 左键点去背景、右键点恢复保留，支持 `一键去四角` / `撤销` / `重置`。
- **极简二选一样式**：
  - **`不留底 · 镂空`**：自动抠除背景、裁除多余边缘，自动增加防外墙闪面薄底边；
  - **`留底板 · 整块`**：动态显示 `底板厚度`，与 `浮雕凸起`、`总厚度` 三向联动（改总厚保持底板不变，自动调浮雕凸起）。
- **高质量轻量化网格**：
  - 掩膜抗锯齿降采样 + 2-流形修复 + 自适应 QEM 减面；
  - `轻量`（2.5 万面 + 高低模残差法线贴图）/ `高清 · 推荐`（4.5 万面）/ `超清`（7.5 万面）；
  - 导出严格遵循 glTF 2.0（Y-Up、米制、sRGB→Linear 素白石膏材质）。
- **批量队列与自动记忆**：缩略图队列按需缓存不爆内存，支持单张 `×` 或键盘 `Delete`/`Backspace` 移除；默认保留原图中文文件名，同批重名自动追加 `_2/_3` 防覆盖；保存目录与全部参数自动记忆。

---

## Windows 安装与使用

1. **下载项目**：点击页面右上角 `Code → Download ZIP` 解压，或使用 `git clone`：
   ```powershell
   git clone https://github.com/mrqin21-lab/relief-to-kujiale.git
   ```
2. **安装依赖（仅首次）**：双击运行 **`win_install.bat`**（需已安装 Python 3.10+）。
3. **启动软件**：双击 **`双击打开浮雕工具.bat`** 打开桌面界面；也可把灰度图直接拖到 **`拖入灰度图一键转换.bat`** 上快速转换。
4. **打包独立 `.exe`（可选）**：双击 **`build_exe.bat`**，生成免安装版 `dist\浮雕转酷家乐工具\浮雕转酷家乐工具.exe`。

---

## macOS 安装与使用（M 系列 / Intel 通用）

### 方式一：终端 3 行安装（推荐，免拦截）

打开 macOS 自带的「终端（Terminal）」，依次粘贴执行：

```bash
git clone https://github.com/mrqin21-lab/relief-to-kujiale.git
cd relief-to-kujiale
./mac_install.command && ./mac_open.command
```

> 若提示未检测到 Python 3.10+，请先安装 Python（任选其一）：
> - Homebrew（推荐）：`brew install python`
> - 或前往 [python.org](https://www.python.org/downloads/macos/) 下载 macOS 官方安装包。
>
> 若国内网络下载依赖较慢，可先执行：
> ```bash
> .venv/bin/python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
> ```

安装完成后，以后直接双击文件夹里的 **`mac_open.command`** 即可启动。

### 方式二：下载 ZIP 解压使用

1. 点击右上角 `Code → Download ZIP` 并解压到任意文件夹。
2. 首次打开若 macOS 提示“无法打开 / 开发者无法验证 / 没有执行权限”，在「终端」进入解压目录后执行一次放行命令：
   ```bash
   chmod +x mac_*.command && xattr -dr com.apple.quarantine .
   ```
   然后双击 **`mac_install.command`** 安装依赖，完成后双击 **`mac_open.command`** 启动。

### 可选：打包为 Mac 原生 `.app` 应用

安装完成后，在终端运行（或双击）：

```bash
./mac_build_app.command
```

脚本会自动利用 macOS 自带的 `sips` / `iconutil` 生成 `.icns` 图标并打包出 `dist/浮雕转酷家乐Studio.app`，你可以直接把它拖进「应用程序（Applications）」文件夹中，像普通 Mac 软件一样从启动台打开。

---

## 命令行（CLI）用法

不打开界面时，也可以直接调用核心引擎批量转换：

```bash
# 转换单张灰度图（默认自动抠除黑底、导出 Y-Up 米制 GLB）
python relief_to_kujiale.py path/to/relief.bmp --out output --width 2000 --depth 50

# 保留底板整块导出，指定底板厚度 15mm、目标 4.5 万面
python relief_to_kujiale.py path/to/relief.png --out output --keep-bg --base-mm 15 --depth 45 --faces 45000

# 轻量档并内嵌高低模残差法线贴图
python relief_to_kujiale.py path/to/relief.png --out output --faces 25000 --embed-normal
```

更多参数可通过 `python relief_to_kujiale.py --help` 查看。

---

## 酷家乐上传说明

1. 在软件中导出 `.glb` 文件（默认保留原图文件名，如 `大门山花.bmp` → `大门山花.glb`）。
2. 打开酷家乐 → 上传 3D 模型，直接上传该 `.glb` 即可（**无需压缩包、无需贴图**）。
3. 上传后默认为素白石膏材质，直接在酷家乐里替换为真石漆、石材、砂岩或金属等实际材质。

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
