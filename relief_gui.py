# -*- coding: utf-8 -*-
"""
浮雕转酷家乐 Studio v3.0（商业质感版 / PySide6 Qt6）

设计亮点：
- 无框圆角层级卡片 + 沉浸式工程点阵 3D 视口 + 分段滑块控件（Segmented Control）
- 彻底去除 QGroupBox 线框套娃、数字框上下箭头与按钮虚线焦点框
- 默认保留原图文件名（如 大门山花.bmp → 大门山花.glb）
- 「留底板」采用方式 A 相加式：底板厚度 + 浮雕凸起 = 总厚度（选「不留底」自动隐藏底板厚度）
- 带真实缩略图的素材队列（支持单张悬停/点击 × 或 Delete 移除）
- 顶部非阻塞绿色完成 Toast 提示条（带「定位文件」按钮），告别打断式弹窗
- 实时自动记忆保存位置、上次选图目录与全部常用设置
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QPoint, QRect, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QFont,
    QIcon,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import relief_to_kujiale as rtk


RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", str(SCRIPT_DIR)))
if getattr(sys, "frozen", False):
    if sys.platform == "darwin":
        USER_DATA_DIR = Path.home() / "Library" / "Application Support" / "ReliefToKujiale"
        DEFAULT_OUT_DIR = Path.home() / "Desktop" / "浮雕输出"
    else:
        USER_DATA_DIR = Path(sys.executable).resolve().parent
        DEFAULT_OUT_DIR = USER_DATA_DIR / "output"
else:
    USER_DATA_DIR = SCRIPT_DIR
    DEFAULT_OUT_DIR = SCRIPT_DIR / "output"

SETTINGS_PATH = USER_DATA_DIR / "settings.json"
ICON_ICO = RESOURCE_DIR / "assets" / "relief_icon.ico"
ICON_PNG = RESOURCE_DIR / "assets" / "relief_icon.png"
UI_FONT_FAMILY = "PingFang SC" if sys.platform == "darwin" else "Microsoft YaHei UI"


def _load_app_icon() -> QIcon | None:
    """按平台优先加载应用图标（macOS/Linux 用 PNG，Windows 用 ICO）。"""
    candidates = (ICON_ICO, ICON_PNG) if os.name == "nt" else (ICON_PNG, ICON_ICO)
    for path in candidates:
        if path.exists():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return None

DEFAULT_WHITE_HEX = "#F0EFEA"
DEFAULT_ROUGHNESS = 0.84
DEFAULT_METALLIC = 0.0

QUALITY_LEVELS: dict[str, tuple[str, int, bool]] = {
    "light": ("轻量", 25000, True),
    "hd": ("高清 · 推荐", 45000, False),
    "ultra": ("超清", 75000, False),
}

STATUS_DOT_COLORS = {
    "idle": "#64748B",
    "wait": "#94A3B8",
    "run": "#3B82F6",
    "done": "#10B981",
    "err": "#EF4444",
}

DARK_QSS = """
* { font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei UI", "Noto Sans CJK SC", sans-serif; outline: none; }
QMainWindow, QWidget#appRoot { background: #13161B; color: #E8ECF2; }
QFrame#sidebar { background: #1A1E25; border-left: 1px solid #262B36; }
QFrame#card { background: #21262F; border: 1px solid #2C3340; border-radius: 12px; }
QFrame#advCard { background: #1D2129; border: 1px solid #2A313D; border-radius: 10px; }
QFrame#segTrack { background: #14171D; border: 1px solid #282E3A; border-radius: 9px; padding: 3px; }
QFrame#floatBar { background: rgba(24, 28, 36, 222); border: 1px solid #323A4A; border-radius: 10px; }
QFrame#hudPill { background: rgba(20, 24, 31, 210); border: none; border-radius: 13px; }
QFrame#toastBar { background: #0E2F26; border: 1px solid #10B981; border-radius: 10px; }
QFrame#queueItem { background: #181C23; border: 1px solid #262C37; border-radius: 8px; }
QFrame#queueItem:hover { border-color: #3D4759; background: #1C2129; }

QLabel { background: transparent; color: #DDE3EC; font-size: 9pt; }
QLabel#brandTitle { font-size: 11pt; font-weight: bold; color: #FFFFFF; }
QLabel#verBadge { background: #1E3A5F; color: #60A5FA; border-radius: 5px; padding: 1px 6px; font-size: 7.5pt; font-weight: bold; }
QLabel#sectionLbl { color: #94A3B8; font-size: 8.3pt; font-weight: bold; letter-spacing: 0.5px; }
QLabel#fieldLbl { color: #A6B0C0; font-size: 8.5pt; }
QLabel#mutedLbl { color: #7C8798; font-size: 8.2pt; }
QLabel#savedLbl { color: #34D399; font-size: 8pt; }
QLabel#hudLbl { color: #E2E8F0; font-size: 8.3pt; }
QLabel#toastLbl { color: #D1FAE5; font-size: 8.8pt; font-weight: bold; }
QLabel#itemName { color: #EEF2F7; font-size: 8.8pt; font-weight: bold; }
QLabel#itemMeta { color: #8A96A8; font-size: 7.8pt; }

QPushButton { background: #2A303C; border: 1px solid #394150; border-radius: 7px; padding: 5px 12px; color: #E5EAF1; font-size: 8.8pt; }
QPushButton:hover { background: #343C4B; border-color: #4D586C; }
QPushButton:pressed { background: #232833; }
QPushButton:disabled { background: #1D2129; color: #5C6675; border-color: #272D38; }

QPushButton#segBtn { background: transparent; border: none; border-radius: 6px; padding: 6px 12px; color: #94A3B8; font-size: 8.8pt; font-weight: bold; }
QPushButton#segBtn:hover { color: #E2E8F0; }
QPushButton#segBtn:checked { background: #3B82F6; color: #FFFFFF; }

QPushButton#segBtnSub { background: transparent; border: none; border-radius: 6px; padding: 5px 10px; color: #94A3B8; font-size: 8.4pt; }
QPushButton#segBtnSub:hover { color: #FFFFFF; }
QPushButton#segBtnSub:checked { background: #2E3646; color: #FFFFFF; font-weight: bold; }

QPushButton#lightPill { background: transparent; border: none; border-radius: 6px; padding: 4px 9px; color: #94A3B8; font-size: 8.1pt; }
QPushButton#lightPill:hover { background: #2A313E; color: #FFFFFF; }
QPushButton#lightPill:checked { background: #2A3446; color: #93C5FD; font-weight: bold; }

QPushButton#primaryBtn { background: #3B82F6; border: none; border-radius: 9px; padding: 10px 18px; color: #FFFFFF; font-size: 10pt; font-weight: bold; }
QPushButton#primaryBtn:hover { background: #2563EB; }
QPushButton#primaryBtn:pressed { background: #1D4ED8; }
QPushButton#primaryBtn:disabled { background: #1E3A5F; color: #93C5FD; }

QPushButton#toastActionBtn { background: #10B981; border: none; border-radius: 6px; padding: 4px 10px; color: #052E1E; font-size: 8.3pt; font-weight: bold; }
QPushButton#toastActionBtn:hover { background: #34D399; }

QPushButton#iconCloseBtn { background: transparent; border: none; color: #7C8798; font-size: 11pt; padding: 0; border-radius: 5px; }
QPushButton#iconCloseBtn:hover { background: #3A2528; color: #FCA5A5; }

QPushButton#linkBtn { background: transparent; border: none; color: #8A96A8; text-align: left; padding: 2px 4px; font-size: 8.5pt; }
QPushButton#linkBtn:hover { color: #E2E8F0; }

QPushButton#dangerBtn { background: #382327; border: 1px solid #633036; color: #FCA5A5; border-radius: 9px; padding: 10px 14px; }
QPushButton#dangerBtn:hover { background: #4A2B31; }

QLineEdit, QDoubleSpinBox, QComboBox { background: #151920; border: 1px solid #2F3644; border-radius: 7px; padding: 6px 9px; color: #F1F5F9; font-size: 9pt; }
QLineEdit:focus, QDoubleSpinBox:focus, QComboBox:focus { border-color: #3B82F6; }
QComboBox::drop-down { border: none; width: 20px; }
QComboBox QAbstractItemView { background: #21262F; color: #E5EAF1; selection-background-color: #3B82F6; border: 1px solid #353D4C; }

QListWidget { background: transparent; border: none; }
QListWidget::item { background: transparent; padding: 2px 0; border: none; }
QListWidget::item:selected { background: transparent; }

QPlainTextEdit { background: #14171D; border: 1px solid #2A313D; border-radius: 8px; color: #C6D0DE; font-family: "SF Mono", "Menlo", "Consolas", monospace; font-size: 8.2pt; }
QCheckBox { spacing: 6px; color: #B8C2D1; font-size: 8.5pt; }
QCheckBox::indicator { width: 15px; height: 15px; border-radius: 4px; border: 1px solid #424C5E; background: #151920; }
QCheckBox::indicator:checked { background: #3B82F6; border-color: #3B82F6; }

QSlider::groove:horizontal { height: 4px; background: #2E3543; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #3B82F6; border-radius: 2px; }
QSlider::handle:horizontal { width: 13px; height: 13px; margin: -5px 0; border-radius: 6px; background: #F8FAFC; border: 2px solid #3B82F6; }

QProgressBar { background: #252B36; border: none; border-radius: 3px; height: 5px; text-align: center; color: transparent; }
QProgressBar::chunk { background: #3B82F6; border-radius: 3px; }
QProgressBar#doneBar::chunk { background: #10B981; border-radius: 3px; }
"""

LIGHT_QSS = """
* { font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei UI", "Noto Sans CJK SC", sans-serif; outline: none; }
QMainWindow, QWidget#appRoot { background: #EDF1F6; color: #1E293B; }
QFrame#sidebar { background: #F8FAFC; border-left: 1px solid #DCE3EC; }
QFrame#card { background: #FFFFFF; border: 1px solid #E1E7EF; border-radius: 12px; }
QFrame#advCard { background: #FFFFFF; border: 1px solid #DCE3EC; border-radius: 10px; }
QFrame#segTrack { background: #E9EEF5; border: 1px solid #D8E0EB; border-radius: 9px; padding: 3px; }
QFrame#floatBar { background: rgba(255, 255, 255, 232); border: 1px solid #D4DCE8; border-radius: 10px; }
QFrame#hudPill { background: rgba(226, 232, 240, 210); border: none; border-radius: 13px; }
QFrame#toastBar { background: #ECFDF5; border: 1.5px solid #10B981; border-radius: 10px; }
QFrame#queueItem { background: #F4F7FB; border: 1px solid #E0E7F0; border-radius: 8px; }
QFrame#queueItem:hover { border-color: #93C5FD; background: #EFF6FF; }

QLabel { background: transparent; color: #1E293B; font-size: 9pt; }
QLabel#brandTitle { font-size: 11pt; font-weight: bold; color: #0F172A; }
QLabel#verBadge { background: #DBEAFE; color: #1D4ED8; border-radius: 5px; padding: 1px 6px; font-size: 7.5pt; font-weight: bold; }
QLabel#sectionLbl { color: #64748B; font-size: 8.3pt; font-weight: bold; }
QLabel#fieldLbl { color: #475569; font-size: 8.5pt; }
QLabel#mutedLbl { color: #64748B; font-size: 8.2pt; }
QLabel#savedLbl { color: #059669; font-size: 8pt; }
QLabel#hudLbl { color: #1E293B; font-size: 8.3pt; }
QLabel#toastLbl { color: #065F46; font-size: 8.8pt; font-weight: bold; }
QLabel#itemName { color: #0F172A; font-size: 8.8pt; font-weight: bold; }
QLabel#itemMeta { color: #64748B; font-size: 7.8pt; }

QPushButton { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 7px; padding: 5px 12px; color: #1E293B; font-size: 8.8pt; }
QPushButton:hover { background: #F1F5F9; border-color: #94A3B8; }
QPushButton:disabled { background: #E2E8F0; color: #94A3B8; }

QPushButton#segBtn { background: transparent; border: none; border-radius: 6px; padding: 6px 12px; color: #475569; font-size: 8.8pt; font-weight: bold; }
QPushButton#segBtn:hover { color: #0F172A; }
QPushButton#segBtn:checked { background: #2563EB; color: #FFFFFF; }

QPushButton#segBtnSub { background: transparent; border: none; border-radius: 6px; padding: 5px 10px; color: #475569; font-size: 8.4pt; }
QPushButton#segBtnSub:checked { background: #FFFFFF; color: #0F172A; font-weight: bold; }

QPushButton#lightPill { background: transparent; border: none; border-radius: 6px; padding: 4px 9px; color: #475569; font-size: 8.1pt; }
QPushButton#lightPill:hover { background: #E2E8F0; color: #0F172A; }
QPushButton#lightPill:checked { background: #DBEAFE; color: #1D4ED8; font-weight: bold; }

QPushButton#primaryBtn { background: #2563EB; border: none; border-radius: 9px; padding: 10px 18px; color: #FFFFFF; font-size: 10pt; font-weight: bold; }
QPushButton#primaryBtn:hover { background: #1D4ED8; }
QPushButton#primaryBtn:disabled { background: #93C5FD; color: #FFFFFF; }

QPushButton#toastActionBtn { background: #059669; border: none; border-radius: 6px; padding: 4px 10px; color: #FFFFFF; font-size: 8.3pt; font-weight: bold; }
QPushButton#iconCloseBtn { background: transparent; border: none; color: #94A3B8; font-size: 11pt; padding: 0; border-radius: 5px; }
QPushButton#iconCloseBtn:hover { background: #FEE2E2; color: #DC2626; }
QPushButton#linkBtn { background: transparent; border: none; color: #64748B; text-align: left; padding: 2px 4px; font-size: 8.5pt; }
QPushButton#dangerBtn { background: #FEE2E2; border: 1px solid #FCA5A5; color: #B91C1C; border-radius: 9px; padding: 10px 14px; }

QLineEdit, QDoubleSpinBox, QComboBox { background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 7px; padding: 6px 9px; color: #0F172A; font-size: 9pt; }
QLineEdit:focus, QDoubleSpinBox:focus, QComboBox:focus { border-color: #2563EB; }
QComboBox::drop-down { border: none; width: 20px; }
QListWidget { background: transparent; border: none; }
QListWidget::item { background: transparent; padding: 2px 0; border: none; }
QPlainTextEdit { background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 8px; color: #334155; font-family: "SF Mono", "Menlo", "Consolas", monospace; font-size: 8.2pt; }
QCheckBox { spacing: 6px; color: #334155; font-size: 8.5pt; }
QCheckBox::indicator { width: 15px; height: 15px; border-radius: 4px; border: 1px solid #94A3B8; background: #FFFFFF; }
QCheckBox::indicator:checked { background: #2563EB; border-color: #2563EB; }

QSlider::groove:horizontal { height: 4px; background: #CBD5E1; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #2563EB; border-radius: 2px; }
QSlider::handle:horizontal { width: 13px; height: 13px; margin: -5px 0; border-radius: 6px; background: #FFFFFF; border: 2px solid #2563EB; }
QProgressBar { background: #E2E8F0; border: none; border-radius: 3px; height: 5px; text-align: center; color: transparent; }
QProgressBar::chunk { background: #2563EB; border-radius: 3px; }
QProgressBar#doneBar::chunk { background: #10B981; border-radius: 3px; }
"""


def numpy_rgb_to_qpixmap(rgb: np.ndarray) -> QPixmap:
    arr = np.ascontiguousarray(rgb)
    h, w, ch = arr.shape
    return QPixmap.fromImage(QImage(arr.data, w, h, w * ch, QImage.Format.Format_RGB888).copy())


def make_thumbnail_pixmap(gray: np.ndarray, size: tuple[int, int] = (46, 30)) -> QPixmap:
    """将灰度图生成带圆角裁剪的缩略图 QPixmap。"""
    tw, th = size
    g8 = np.clip(gray * 255.0, 0, 255).astype(np.uint8)
    h, w = g8.shape
    scale = min(tw / max(1, w), th / max(1, h))
    nw = max(2, int(round(w * scale)))
    nh = max(2, int(round(h * scale)))
    resized = cv2.resize(g8, (nw, nh), interpolation=cv2.INTER_AREA)
    canvas = np.full((th, tw, 3), 24, dtype=np.uint8)
    ox = (tw - nw) // 2
    oy = (th - nh) // 2
    canvas[oy:oy + nh, ox:ox + nw] = np.stack([resized, resized, resized], axis=-1)

    pm = numpy_rgb_to_qpixmap(canvas)
    out = QPixmap(tw, th)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0, 0, tw, th, 5, 5)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pm)
    p.end()
    return out


class _QueueLogStream:
    def __init__(self, emit_fn) -> None:
        self._emit = emit_fn

    def write(self, text: str) -> int:
        if text:
            self._emit(text)
        return len(text)

    def flush(self) -> None:
        pass


class ConvertWorker(QThread):
    log_signal = Signal(str)
    progress_signal = Signal(int, int)
    item_status_signal = Signal(int, str, str)  # idx, status_code, label
    finished_signal = Signal(list, list, bool)

    def __init__(self, files: list[Path], base_args_dict: dict, per_file_edits: list[list[dict]] | None = None) -> None:
        super().__init__()
        self.files = list(files)
        self.base_args_dict = dict(base_args_dict)
        self.per_file_edits = per_file_edits or [[] for _ in self.files]
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        succeeded: list[dict] = []
        failed: list[tuple[Path, str]] = []
        total = len(self.files)
        used_names: set[str] = set()
        ascii_only = bool(self.base_args_dict.get("ascii_name", False))
        for idx, img_path in enumerate(self.files):
            if self._cancelled:
                self.log_signal.emit("\n[已取消] 用户中止了后续任务。\n")
                break
            self.item_status_signal.emit(idx, "run", "转换中...")
            self.progress_signal.emit(idx, total)
            self.log_signal.emit(f"\n========== [{idx + 1}/{total}] {img_path.name} ==========\n")
            try:
                d = dict(self.base_args_dict)
                d["mask_edits"] = self.per_file_edits[idx] if idx < len(self.per_file_edits) else []
                # 同批次内自动防重名覆盖（例如不同文件夹下的同名图，或 a.bmp 与 a.png）
                base_name = rtk.make_safe_output_name(img_path.stem, ascii_only=ascii_only)
                unique_name = base_name
                suffix_n = 2
                while unique_name.lower() in used_names:
                    unique_name = f"{base_name}_{suffix_n}"
                    suffix_n += 1
                used_names.add(unique_name.lower())
                if unique_name != base_name:
                    d["name"] = unique_name
                    self.log_signal.emit(f"  [提示] 批次内检测到重名，已自动重命名为：{unique_name}.glb\n")
                ns = argparse.Namespace(**d)
                res = rtk.convert_single_image(img_path, ns, log_cb=self.log_signal.emit)
                succeeded.append(res)
                self.item_status_signal.emit(idx, "done", f"已完成 · {res['size_mb']:.2f} MB")
            except Exception as exc:
                failed.append((img_path, str(exc)))
                self.item_status_signal.emit(idx, "err", "转换失败")
                self.log_signal.emit(f"[错误] {exc}\n")
            self.progress_signal.emit(idx + 1, total)
        self.finished_signal.emit(succeeded, failed, self._cancelled)


class ViewportCanvas(QWidget):
    """沉浸式 3D 视口：工程点阵背景 + 空状态引导 + 鼠标拖动旋转太阳光 + 抠图魔棒点选。"""

    light_dragged = Signal(float, float)
    empty_clicked = Signal()
    mask_clicked = Signal(float, float, str)  # (u, v, "remove"|"keep")

    def __init__(self, allow_light_drag: bool = True) -> None:
        super().__init__()
        self._allow_drag = allow_light_drag
        self._mask_pick_mode = False
        self._dragging = False
        self._drag_hover = False
        self._dark = True
        self._last_pos = QPoint()
        self._az = 40.0
        self._el = 42.0
        self._pixmap: QPixmap | None = None
        self._img_rect = QRect()
        self._empty_title = "将灰度图拖放到此处"
        self._empty_sub = "或点击画布选择文件（支持 BMP / PNG / JPG / TIF）"
        self.setMinimumSize(460, 360)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _sync_cursor(self) -> None:
        if self._pixmap is None or self._pixmap.isNull():
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif self._mask_pick_mode:
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif self._allow_drag:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def set_theme(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    def set_drag_hover(self, active: bool) -> None:
        self._drag_hover = active
        self.update()

    def set_light_angles(self, az: float, el: float) -> None:
        self._az = az
        self._el = el

    def set_allow_drag(self, allow: bool) -> None:
        self._allow_drag = allow
        self._sync_cursor()

    def set_mask_pick_mode(self, enabled: bool) -> None:
        self._mask_pick_mode = enabled
        self._sync_cursor()

    def set_image_pixmap(self, pm: QPixmap | None) -> None:
        self._pixmap = pm
        if pm is None or pm.isNull():
            self._img_rect = QRect()
        self._sync_cursor()
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        w, h = self.width(), self.height()
        bg = QColor("#13161B") if self._dark else QColor("#E7ECF2")
        dot = QColor("#222834") if self._dark else QColor("#C1CDDC")
        p.fillRect(0, 0, w, h, bg)

        # 绘制精致工程点阵背景
        step = 24
        p.setPen(QPen(dot, 1.5))
        for y in range(12, h, step):
            for x in range(12, w, step):
                p.drawPoint(x, y)

        if self._pixmap is not None and not self._pixmap.isNull():
            pad_top = 64
            pad_bottom = 52
            pad_x = 28
            avail = QSize(max(120, w - pad_x * 2), max(120, h - pad_top - pad_bottom))
            scaled = self._pixmap.scaled(
                avail,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            ox = (w - scaled.width()) // 2
            oy = pad_top + (avail.height() - scaled.height()) // 2
            self._img_rect = QRect(ox, oy, scaled.width(), scaled.height())
            p.drawPixmap(ox, oy, scaled)
        else:
            # 空状态虚线拖放引导卡片
            cw = min(480, w - 72)
            ch = min(230, h - 140)
            rx = (w - cw) // 2
            ry = (h - ch) // 2
            rect = QRect(rx, ry, cw, ch)
            border_c = QColor("#3B82F6") if self._drag_hover else (QColor("#333C4D") if self._dark else QColor("#B8C4D4"))
            fill_c = QColor(30, 58, 95, 55) if self._drag_hover else (QColor(26, 30, 38, 170) if self._dark else QColor(255, 255, 255, 190))
            pen = QPen(border_c, 2.0, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(fill_c)
            p.drawRoundedRect(rect, 18, 18)

            # 绘制简易图标图形
            ic_y = ry + ch // 2 - 44
            ic_pen = QPen(QColor("#3B82F6") if self._drag_hover else QColor("#64748B"), 2.2)
            p.setPen(ic_pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(w // 2 - 22, ic_y, 44, 34, 6, 6)
            p.drawLine(w // 2 - 12, ic_y + 22, w // 2 - 2, ic_y + 12)
            p.drawLine(w // 2 - 2, ic_y + 12, w // 2 + 6, ic_y + 19)
            p.drawLine(w // 2 + 6, ic_y + 19, w // 2 + 13, ic_y + 14)

            p.setPen(QColor("#E8ECF2") if self._dark else QColor("#0F172A"))
            f1 = QFont(UI_FONT_FAMILY, 12, QFont.Weight.Bold)
            p.setFont(f1)
            p.drawText(QRect(rx, ry + ch // 2 + 2, cw, 28), Qt.AlignmentFlag.AlignCenter, self._empty_title)

            p.setPen(QColor("#7C8798") if self._dark else QColor("#64748B"))
            f2 = QFont(UI_FONT_FAMILY, 9)
            p.setFont(f2)
            p.drawText(
                QRect(rx + 28, ry + ch // 2 + 32, cw - 56, 44),
                int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
                self._empty_sub,
            )

        if self._drag_hover and self._pixmap is not None:
            p.setPen(QPen(QColor("#3B82F6"), 3))
            p.setBrush(QColor(59, 130, 246, 26))
            p.drawRoundedRect(8, 8, w - 16, h - 16, 12, 12)
        p.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        pos = event.position().toPoint()
        if event.button() == Qt.MouseButton.LeftButton and (self._pixmap is None or self._pixmap.isNull()):
            self.empty_clicked.emit()
            return
        if self._mask_pick_mode and not self._img_rect.isEmpty() and self._img_rect.contains(pos):
            if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
                u = (pos.x() - self._img_rect.left()) / max(1.0, float(self._img_rect.width() - 1))
                v = (pos.y() - self._img_rect.top()) / max(1.0, float(self._img_rect.height() - 1))
                op = "remove" if event.button() == Qt.MouseButton.LeftButton else "keep"
                self.mask_clicked.emit(float(np.clip(u, 0.0, 1.0)), float(np.clip(v, 0.0, 1.0)), op)
                return
        if event.button() == Qt.MouseButton.LeftButton and self._allow_drag:
            self._dragging = True
            self._last_pos = pos
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging and self._allow_drag:
            cur = event.position().toPoint()
            dx = cur.x() - self._last_pos.x()
            dy = cur.y() - self._last_pos.y()
            self._last_pos = cur
            self._az = (self._az + dx * 0.65) % 360.0
            self._el = float(np.clip(self._el - dy * 0.45, 8.0, 86.0))
            self.light_dragged.emit(self._az, self._el)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseReleaseEvent(event)


class QueueRowWidget(QFrame):
    """带真实缩略图、状态圆点和单项移除按钮的素材队列行卡片。"""

    remove_requested = Signal(str)

    def __init__(self, path: Path, thumb: QPixmap | None, meta: str, status_code: str, selected: bool = False) -> None:
        super().__init__()
        self.setObjectName("queueItem")
        self.path_key = str(path.resolve())
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 5, 6, 5)
        lay.setSpacing(8)

        thumb_lbl = QLabel()
        thumb_lbl.setFixedSize(46, 30)
        if thumb is not None and not thumb.isNull():
            thumb_lbl.setPixmap(thumb)
        else:
            thumb_lbl.setStyleSheet("background: #252B36; border-radius: 5px;")
        lay.addWidget(thumb_lbl)

        text_col = QVBoxLayout()
        text_col.setSpacing(1)
        name_lbl = QLabel(path.name)
        name_lbl.setObjectName("itemName")
        name_lbl.setToolTip(str(path))
        text_col.addWidget(name_lbl)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(5)
        dot = QLabel()
        dot.setFixedSize(7, 7)
        c = STATUS_DOT_COLORS.get(status_code, "#64748B")
        dot.setStyleSheet(f"background: {c}; border-radius: 3px;")
        meta_lbl = QLabel(meta)
        meta_lbl.setObjectName("itemMeta")
        meta_row.addWidget(dot)
        meta_row.addWidget(meta_lbl)
        meta_row.addStretch()
        text_col.addLayout(meta_row)
        lay.addLayout(text_col, 1)

        del_btn = QPushButton("×")
        del_btn.setObjectName("iconCloseBtn")
        del_btn.setFixedSize(22, 22)
        del_btn.setToolTip("从列表中移除")
        del_btn.clicked.connect(lambda: self.remove_requested.emit(self.path_key))
        lay.addWidget(del_btn)

        if selected:
            self.setStyleSheet("QFrame#queueItem { border: 1.5px solid #3B82F6; }")


class ReliefStudioWindow(QMainWindow):
    """浮雕转酷家乐 Studio v3.0 主窗口。"""

    def __init__(self, initial_paths: list[str] | None = None) -> None:
        super().__init__()
        self.setWindowTitle("浮雕转酷家乐 Studio v3.0")
        self.resize(1240, 780)
        self.setMinimumSize(980, 650)
        self.setAcceptDrops(True)
        app_icon = _load_app_icon()
        if app_icon is not None:
            self.setWindowIcon(app_icon)

        self.settings = self._load_settings()
        self.dark_mode: bool = bool(self.settings.get("dark_mode", True))
        self.last_input_dir: str = str(self.settings.get("last_input_dir", ""))
        self.keep_bg: bool = bool(self.settings.get("keep_bg", False))
        self.quality_key: str = str(self.settings.get("quality", "hd"))
        if self.quality_key not in QUALITY_LEVELS:
            self.quality_key = "hd"

        # 队列数据结构：仅存缩略图与元信息；完整灰度图按需单张缓存（避免批量拖图爆内存）
        self.entries: list[dict] = []
        self._cache_path: Path | None = None
        self._cache_gray: np.ndarray | None = None
        self.active_view: str = "lit"  # "lit" | "mask" | "result"
        self.cached_aspect: float = 1.0
        self._restoring = True
        self._updating_dims = False
        self._updating_depths = False

        self.light_az = 40.0
        self.light_el = 42.0
        self.last_glb: Path | None = None
        self.last_preview: Path | None = None
        self.result_pixmap: QPixmap | None = None
        self.worker: ConvertWorker | None = None

        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(55)
        self.preview_timer.timeout.connect(self._refresh_live_preview)

        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(250)
        self.save_timer.timeout.connect(self._save_settings)

        self.toast_timer = QTimer(self)
        self.toast_timer.setSingleShot(True)
        self.toast_timer.setInterval(9000)
        self.toast_timer.timeout.connect(lambda: self.toast_bar.setVisible(False))

        self._build_ui()
        self._apply_theme()
        self._restore_values()
        self._update_style_ui()
        self._restoring = False

        # 若输出目录已有最新成品图，提前载入「成品 3D」页签
        out_dir = Path(self.out_dir_edit.text().strip() or str(DEFAULT_OUT_DIR))
        if out_dir.exists():
            glbs = sorted(out_dir.glob("*.glb"), key=lambda p: p.stat().st_mtime)
            if glbs:
                self.last_glb = glbs[-1]
            previews = sorted(out_dir.glob("*_preview.png"), key=lambda p: p.stat().st_mtime)
            if previews:
                self.last_preview = previews[-1]
                self.result_pixmap = QPixmap(str(self.last_preview))

        if initial_paths:
            self._add_paths([Path(p) for p in initial_paths])

    # ---------- 记忆持久化 ----------
    def _load_settings(self) -> dict:
        if SETTINGS_PATH.exists():
            try:
                return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _schedule_save(self) -> None:
        if not self._restoring:
            self.save_timer.start()

    def _save_settings(self) -> None:
        data = {
            "dark_mode": self.dark_mode,
            "out_dir": self.out_dir_edit.text().strip(),
            "last_input_dir": self.last_input_dir,
            "keep_bg": self.keep_bg,
            "width": self.width_spin.value(),
            "height": self.height_spin.value(),
            "lock_aspect": self.lock_aspect_chk.isChecked(),
            "relief_mm": self.relief_spin.value(),
            "slab_mm": self.slab_spin.value(),
            "quality": self.quality_key,
            "invert": self.invert_chk.isChecked(),
            "bg_threshold": self.thresh_slider.value(),
            "gamma": self.gamma_slider.value() / 100.0,
            "smooth_sigma": self.smooth_slider.value() / 100.0,
            "glb_unit": "m" if self.unit_combo.currentIndex() == 0 else "mm",
            "up": "y" if self.up_combo.currentIndex() == 0 else "z",
            "export_obj": self.export_obj_chk.isChecked(),
            "ascii_name": self.ascii_name_chk.isChecked(),
        }
        try:
            SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
            SETTINGS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _restore_values(self) -> None:
        self._updating_dims = True
        try:
            s = self.settings
            default_out = str(DEFAULT_OUT_DIR)
            self.out_dir_edit.setText(str(s.get("out_dir") or default_out))
            self.width_spin.setValue(float(s.get("width", 2000.0)))
            self.height_spin.setValue(float(s.get("height", 344.0)))
            self.lock_aspect_chk.setChecked(bool(s.get("lock_aspect", True)))
            self.relief_spin.setValue(float(s.get("relief_mm", 45.0)))
            self.slab_spin.setValue(float(s.get("slab_mm", 20.0)))
            self.total_spin.setValue(self.slab_spin.value() + self.relief_spin.value())

            self.keep_bg = bool(s.get("keep_bg", False))
            self.btn_no_base.setChecked(not self.keep_bg)
            self.btn_with_base.setChecked(self.keep_bg)

            self.quality_key = str(s.get("quality", "hd"))
            if self.quality_key not in QUALITY_LEVELS:
                self.quality_key = "hd"
            self.quality_btns[self.quality_key].setChecked(True)

            self.invert_chk.setChecked(bool(s.get("invert", False)))
            self.thresh_slider.setValue(int(s.get("bg_threshold", 2)))
            self.gamma_slider.setValue(int(round(float(s.get("gamma", 0.95)) * 100)))
            self.smooth_slider.setValue(int(round(float(s.get("smooth_sigma", 0.65)) * 100)))
            self.unit_combo.setCurrentIndex(0 if s.get("glb_unit", "m") == "m" else 1)
            self.up_combo.setCurrentIndex(0 if s.get("up", "y") == "y" else 1)
            self.export_obj_chk.setChecked(bool(s.get("export_obj", False)))
            self.ascii_name_chk.setChecked(bool(s.get("ascii_name", False)))
        finally:
            self._updating_dims = False

    def closeEvent(self, event) -> None:
        self._save_settings()
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(2000)
        super().closeEvent(event)

    # ---------- 拖放 ----------
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            self.canvas.set_drag_hover(True)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self.canvas.set_drag_hover(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self.canvas.set_drag_hover(False)
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self._add_paths(paths)
            event.acceptProposedAction()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.queue_list.hasFocus():
            row = self.queue_list.currentRow()
            if 0 <= row < len(self.entries):
                self._remove_entry(str(self.entries[row]["path"].resolve()))
                return
        super().keyPressEvent(event)

    # ---------- UI 构建 ----------
    def _make_spinbox(self, val: float, mn: float, mx: float, suffix: str = " mm") -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        sp.setRange(mn, mx)
        sp.setDecimals(1)
        sp.setSuffix(suffix)
        sp.setValue(val)
        return sp

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("appRoot")
        self.setCentralWidget(root)
        main_row = QHBoxLayout(root)
        main_row.setContentsMargins(0, 0, 0, 0)
        main_row.setSpacing(0)

        # ==================== 左侧：沉浸式 3D 视口 ====================
        viewport_wrap = QWidget()
        vp_grid = QGridLayout(viewport_wrap)
        vp_grid.setContentsMargins(0, 0, 0, 0)

        self.canvas = ViewportCanvas(allow_light_drag=True)
        self.canvas.light_dragged.connect(self._on_light_dragged)
        self.canvas.empty_clicked.connect(self._choose_files)
        self.canvas.mask_clicked.connect(self._on_mask_clicked)
        vp_grid.addWidget(self.canvas, 0, 0)

        # 悬浮覆盖层：顶部视图切换 + 光照胶囊 + 成功 Toast；底部 HUD 信息胶囊
        overlay_lay = QVBoxLayout()
        overlay_lay.setContentsMargins(16, 14, 16, 14)
        overlay_lay.setSpacing(10)

        top_float = QHBoxLayout()
        # 视图切换分段条
        view_track = QFrame()
        view_track.setObjectName("floatBar")
        vt_lay = QHBoxLayout(view_track)
        vt_lay.setContentsMargins(4, 4, 4, 4)
        vt_lay.setSpacing(3)
        self.view_group = QButtonGroup(self)
        self.view_group.setExclusive(True)
        self.view_lit_btn = self._make_seg_btn("实时立体", "segBtnSub", True)
        self.view_mask_btn = self._make_seg_btn("抠图检查", "segBtnSub", False)
        self.view_res_btn = self._make_seg_btn("成品 3D", "segBtnSub", False)
        for key, btn in [("lit", self.view_lit_btn), ("mask", self.view_mask_btn), ("result", self.view_res_btn)]:
            self.view_group.addButton(btn)
            btn.clicked.connect(lambda _=False, k=key: self._set_view_mode(k))
            vt_lay.addWidget(btn)
        top_float.addWidget(view_track)
        top_float.addStretch()

        # 光照预设悬浮条
        self.light_track = QFrame()
        self.light_track.setObjectName("floatBar")
        lt_lay = QHBoxLayout(self.light_track)
        lt_lay.setContentsMargins(4, 4, 4, 4)
        lt_lay.setSpacing(2)
        self.light_group = QButtonGroup(self)
        self.light_group.setExclusive(True)
        for label, az, el, chk in [("45°日光", 40.0, 42.0, True), ("侧光", 72.0, 22.0, False), ("柔光", 0.0, 80.0, False)]:
            lb = self._make_seg_btn(label, "lightPill", chk)
            self.light_group.addButton(lb)
            lb.clicked.connect(lambda _=False, a=az, e=el: self._set_light(a, e))
            lt_lay.addWidget(lb)
        top_float.addWidget(self.light_track)

        # 抠图魔棒悬浮工具条（仅在「抠图检查」页签显示）
        self.mask_track = QFrame()
        self.mask_track.setObjectName("floatBar")
        mt_lay = QHBoxLayout(self.mask_track)
        mt_lay.setContentsMargins(4, 4, 4, 4)
        mt_lay.setSpacing(3)
        self.corners_btn = QPushButton("一键去四角")
        self.corners_btn.setObjectName("lightPill")
        self.corners_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.corners_btn.setToolTip("自动沿外边界去掉四个角的白底/灰底杂区")
        self.corners_btn.clicked.connect(self._mask_remove_corners)
        self.mask_undo_btn = QPushButton("撤销")
        self.mask_undo_btn.setObjectName("lightPill")
        self.mask_undo_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mask_undo_btn.clicked.connect(self._mask_undo)
        self.mask_reset_btn = QPushButton("重置")
        self.mask_reset_btn.setObjectName("lightPill")
        self.mask_reset_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mask_reset_btn.clicked.connect(self._mask_reset)
        mt_lay.addWidget(self.corners_btn)
        mt_lay.addWidget(self.mask_undo_btn)
        mt_lay.addWidget(self.mask_reset_btn)
        self.mask_track.setVisible(False)
        top_float.addWidget(self.mask_track)

        overlay_lay.addLayout(top_float)

        # 非阻塞顶部绿色完成 Toast 条
        self.toast_bar = QFrame()
        self.toast_bar.setObjectName("toastBar")
        toast_lay = QHBoxLayout(self.toast_bar)
        toast_lay.setContentsMargins(14, 7, 10, 7)
        toast_lay.setSpacing(10)
        self.toast_lbl = QLabel("")
        self.toast_lbl.setObjectName("toastLbl")
        toast_loc = QPushButton("定位文件")
        toast_loc.setObjectName("toastActionBtn")
        toast_loc.clicked.connect(self._open_output_dir)
        toast_x = QPushButton("×")
        toast_x.setObjectName("iconCloseBtn")
        toast_x.setFixedSize(22, 22)
        toast_x.clicked.connect(lambda: self.toast_bar.setVisible(False))
        toast_lay.addWidget(self.toast_lbl, 1)
        toast_lay.addWidget(toast_loc)
        toast_lay.addWidget(toast_x)
        self.toast_bar.setVisible(False)
        overlay_lay.addWidget(self.toast_bar, alignment=Qt.AlignmentFlag.AlignHCenter)

        overlay_lay.addStretch()

        # 底部悬浮 HUD 胶囊
        hud_row = QHBoxLayout()
        hud_pill = QFrame()
        hud_pill.setObjectName("hudPill")
        hp_lay = QHBoxLayout(hud_pill)
        hp_lay.setContentsMargins(14, 6, 14, 6)
        self.hud_lbl = QLabel("未加载灰度图 · 拖入图片即可开始预览")
        self.hud_lbl.setObjectName("hudLbl")
        hp_lay.addWidget(self.hud_lbl)
        hud_row.addWidget(hud_pill)
        hud_row.addStretch()

        self.light_hud = QLabel("拖动画面可旋转太阳光")
        self.light_hud.setObjectName("mutedLbl")
        hud_row.addWidget(self.light_hud)
        overlay_lay.addLayout(hud_row)

        vp_grid.addLayout(overlay_lay, 0, 0)
        main_row.addWidget(viewport_wrap, 1)

        # ==================== 右侧：商业级极简属性侧边栏 ====================
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(404)
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(16, 14, 16, 14)
        sb_lay.setSpacing(11)

        # 品牌顶栏
        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)
        icon_lbl = QLabel()
        icon_lbl.setFixedSize(26, 26)
        if ICON_PNG.exists():
            icon_lbl.setPixmap(QPixmap(str(ICON_PNG)).scaled(26, 26, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        brand_title = QLabel("浮雕转酷家乐")
        brand_title.setObjectName("brandTitle")
        ver = QLabel("v3.0")
        ver.setObjectName("verBadge")
        brand_row.addWidget(icon_lbl)
        brand_row.addWidget(brand_title)
        brand_row.addWidget(ver)
        brand_row.addStretch()
        self.theme_btn = QPushButton("浅色")
        self.theme_btn.setFixedWidth(58)
        self.theme_btn.clicked.connect(self._toggle_theme)
        brand_row.addWidget(self.theme_btn)
        sb_lay.addLayout(brand_row)

        # 卡片 1：缩略图素材队列 + 保存位置
        c1 = QFrame()
        c1.setObjectName("card")
        c1_lay = QVBoxLayout(c1)
        c1_lay.setContentsMargins(12, 10, 12, 10)
        c1_lay.setSpacing(8)

        c1_hdr = QHBoxLayout()
        lbl1 = QLabel("素材队列")
        lbl1.setObjectName("sectionLbl")
        c1_hdr.addWidget(lbl1)
        self.q_count_lbl = QLabel("0 张")
        self.q_count_lbl.setObjectName("mutedLbl")
        c1_hdr.addWidget(self.q_count_lbl)
        c1_hdr.addStretch()
        add_btn = QPushButton("+ 添加图片")
        add_btn.clicked.connect(self._choose_files)
        dir_btn = QPushButton("文件夹")
        dir_btn.clicked.connect(self._choose_folder)
        clr_btn = QPushButton("清空")
        clr_btn.clicked.connect(self._clear_queue)
        c1_hdr.addWidget(add_btn)
        c1_hdr.addWidget(dir_btn)
        c1_hdr.addWidget(clr_btn)
        c1_lay.addLayout(c1_hdr)

        self.queue_list = QListWidget()
        self.queue_list.setMinimumHeight(110)
        self.queue_list.setMaximumHeight(168)
        self.queue_list.currentRowChanged.connect(self._on_queue_row_changed)
        c1_lay.addWidget(self.queue_list)

        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        out_lbl = QLabel("保存至")
        out_lbl.setObjectName("fieldLbl")
        self.out_dir_edit = QLineEdit(str(DEFAULT_OUT_DIR))
        self.out_dir_edit.editingFinished.connect(self._save_settings)
        out_btn = QPushButton("更改")
        out_btn.clicked.connect(self._choose_output_dir)
        out_row.addWidget(out_lbl)
        out_row.addWidget(self.out_dir_edit, 1)
        out_row.addWidget(out_btn)
        c1_lay.addLayout(out_row)

        saved_row = QHBoxLayout()
        saved_lbl = QLabel("● 已开启自动记忆：保存位置与全部参数")
        saved_lbl.setObjectName("savedLbl")
        saved_row.addWidget(saved_lbl)
        saved_row.addStretch()
        c1_lay.addLayout(saved_row)
        sb_lay.addWidget(c1)

        # 卡片 2：浮雕样式（分段滑块二选一）
        c2 = QFrame()
        c2.setObjectName("card")
        c2_lay = QVBoxLayout(c2)
        c2_lay.setContentsMargins(12, 10, 12, 10)
        c2_lay.setSpacing(7)
        lbl2 = QLabel("浮雕样式")
        lbl2.setObjectName("sectionLbl")
        c2_lay.addWidget(lbl2)

        style_track = QFrame()
        style_track.setObjectName("segTrack")
        st_lay = QHBoxLayout(style_track)
        st_lay.setContentsMargins(2, 2, 2, 2)
        st_lay.setSpacing(2)
        self.style_group = QButtonGroup(self)
        self.style_group.setExclusive(True)
        self.btn_no_base = self._make_seg_btn("不留底 · 镂空", "segBtn", True)
        self.btn_with_base = self._make_seg_btn("留底板 · 整块", "segBtn", False)
        self.style_group.addButton(self.btn_no_base)
        self.style_group.addButton(self.btn_with_base)
        self.btn_no_base.clicked.connect(lambda: self._set_keep_bg(False))
        self.btn_with_base.clicked.connect(lambda: self._set_keep_bg(True))
        st_lay.addWidget(self.btn_no_base, 1)
        st_lay.addWidget(self.btn_with_base, 1)
        c2_lay.addWidget(style_track)
        sb_lay.addWidget(c2)

        # 卡片 3：尺寸与精细度（方式 A 相加式：底板 + 凸起 = 总厚）
        c3 = QFrame()
        c3.setObjectName("card")
        c3_lay = QVBoxLayout(c3)
        c3_lay.setContentsMargins(12, 10, 12, 10)
        c3_lay.setSpacing(8)

        c3_hdr = QHBoxLayout()
        lbl3 = QLabel("尺寸与精细度")
        lbl3.setObjectName("sectionLbl")
        self.lock_aspect_chk = QCheckBox("锁定比例")
        self.lock_aspect_chk.setChecked(True)
        self.lock_aspect_chk.toggled.connect(self._on_lock_aspect_toggled)
        c3_hdr.addWidget(lbl3)
        c3_hdr.addStretch()
        c3_hdr.addWidget(self.lock_aspect_chk)
        c3_lay.addLayout(c3_hdr)

        d_grid = QGridLayout()
        d_grid.setHorizontalSpacing(10)
        d_grid.setVerticalSpacing(5)
        w_lbl = QLabel("宽度")
        w_lbl.setObjectName("fieldLbl")
        h_lbl = QLabel("高度")
        h_lbl.setObjectName("fieldLbl")
        self.width_spin = self._make_spinbox(2000.0, 10.0, 20000.0)
        self.height_spin = self._make_spinbox(344.0, 10.0, 20000.0)
        self.width_spin.valueChanged.connect(self._on_width_changed)
        self.height_spin.valueChanged.connect(self._on_height_changed)
        d_grid.addWidget(w_lbl, 0, 0)
        d_grid.addWidget(h_lbl, 0, 1)
        d_grid.addWidget(self.width_spin, 1, 0)
        d_grid.addWidget(self.height_spin, 1, 1)
        c3_lay.addLayout(d_grid)

        # 厚度区：紧凑 1 行 3 列（浮雕凸起 | 底板厚度 | 总厚），三者双向联动
        depth_row = QHBoxLayout()
        depth_row.setSpacing(8)

        relief_col = QVBoxLayout()
        relief_col.setSpacing(4)
        self.relief_lbl = QLabel("浮雕凸起")
        self.relief_lbl.setObjectName("fieldLbl")
        self.relief_spin = self._make_spinbox(45.0, 3.0, 400.0)
        self.relief_spin.valueChanged.connect(self._on_relief_changed)
        relief_col.addWidget(self.relief_lbl)
        relief_col.addWidget(self.relief_spin)
        depth_row.addLayout(relief_col, 1)

        self.slab_col = QWidget()
        slab_col_lay = QVBoxLayout(self.slab_col)
        slab_col_lay.setContentsMargins(0, 0, 0, 0)
        slab_col_lay.setSpacing(4)
        slab_lbl = QLabel("底板厚度")
        slab_lbl.setObjectName("fieldLbl")
        self.slab_spin = self._make_spinbox(20.0, 2.0, 200.0)
        self.slab_spin.valueChanged.connect(self._on_slab_changed)
        slab_col_lay.addWidget(slab_lbl)
        slab_col_lay.addWidget(self.slab_spin)
        depth_row.addWidget(self.slab_col, 1)

        self.total_col = QWidget()
        total_col_lay = QVBoxLayout(self.total_col)
        total_col_lay.setContentsMargins(0, 0, 0, 0)
        total_col_lay.setSpacing(4)
        total_lbl = QLabel("总厚")
        total_lbl.setObjectName("fieldLbl")
        self.total_spin = self._make_spinbox(65.0, 5.0, 600.0)
        self.total_spin.valueChanged.connect(self._on_total_changed)
        total_col_lay.addWidget(total_lbl)
        total_col_lay.addWidget(self.total_spin)
        depth_row.addWidget(self.total_col, 1)

        c3_lay.addLayout(depth_row)

        q_lbl = QLabel("精细度（默认素白材质，进酷家乐换材质）")
        q_lbl.setObjectName("fieldLbl")
        c3_lay.addWidget(q_lbl)
        q_track = QFrame()
        q_track.setObjectName("segTrack")
        qt_lay = QHBoxLayout(q_track)
        qt_lay.setContentsMargins(2, 2, 2, 2)
        qt_lay.setSpacing(2)
        self.quality_group = QButtonGroup(self)
        self.quality_group.setExclusive(True)
        self.quality_btns: dict[str, QPushButton] = {}
        for key, (label, faces, embed) in QUALITY_LEVELS.items():
            btn = self._make_seg_btn(label, "segBtnSub", key == "hd")
            btn.setToolTip(f"{faces:,} 三角面" + (" + 内嵌高清法线贴图" if embed else ""))
            btn.clicked.connect(lambda _=False, k=key: self._set_quality(k))
            self.quality_group.addButton(btn)
            self.quality_btns[key] = btn
            qt_lay.addWidget(btn, 1)
        c3_lay.addWidget(q_track)
        sb_lay.addWidget(c3)

        # 默认收起的高级微调
        self.adv_toggle_btn = QPushButton("+ 高级微调（一般不用动）")
        self.adv_toggle_btn.setObjectName("linkBtn")
        self.adv_toggle_btn.setCheckable(True)
        self.adv_toggle_btn.toggled.connect(self._toggle_adv)
        sb_lay.addWidget(self.adv_toggle_btn)

        self.adv_box = QFrame()
        self.adv_box.setObjectName("advCard")
        adv_lay = QVBoxLayout(self.adv_box)
        adv_lay.setContentsMargins(10, 8, 10, 8)
        adv_lay.setSpacing(6)

        adv_hdr = QHBoxLayout()
        adv_tip = QLabel("微调参数")
        adv_tip.setObjectName("mutedLbl")
        self.adv_reset_btn = QPushButton("恢复默认")
        self.adv_reset_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.adv_reset_btn.setStyleSheet("padding: 2px 8px; font-size: 8pt;")
        self.adv_reset_btn.clicked.connect(self._reset_advanced_defaults)
        adv_hdr.addWidget(adv_tip)
        adv_hdr.addStretch()
        adv_hdr.addWidget(self.adv_reset_btn)
        adv_lay.addLayout(adv_hdr)

        adv_chks = QHBoxLayout()
        self.invert_chk = QCheckBox("黑白反相（白底黑花）")
        self.invert_chk.toggled.connect(self._on_param_changed)
        adv_chks.addWidget(self.invert_chk)
        adv_chks.addStretch()
        adv_lay.addLayout(adv_chks)

        adv_grid = QGridLayout()
        self.thresh_slider, self.thresh_val = self._make_slider(0, 60, 2, lambda v: f"{v}")
        self.gamma_slider, self.gamma_val = self._make_slider(40, 220, 95, lambda v: f"{v / 100:.2f}")
        self.smooth_slider, self.smooth_val = self._make_slider(0, 250, 65, lambda v: f"{v / 100:.2f}")
        for r, (name, sl, vl) in enumerate([
            ("抠图阈值", self.thresh_slider, self.thresh_val),
            ("饱满度", self.gamma_slider, self.gamma_val),
            ("平滑度", self.smooth_slider, self.smooth_val),
        ]):
            l = QLabel(name)
            l.setObjectName("fieldLbl")
            adv_grid.addWidget(l, r, 0)
            adv_grid.addWidget(sl, r, 1)
            adv_grid.addWidget(vl, r, 2)

        self.unit_combo = QComboBox()
        self.unit_combo.addItems(["m（酷家乐标准）", "mm（毫米数值）"])
        self.up_combo = QComboBox()
        self.up_combo.addItems(["Y 轴（酷家乐标准）", "Z 轴（SU/Blender）"])
        self.unit_combo.currentIndexChanged.connect(self._schedule_save)
        self.up_combo.currentIndexChanged.connect(self._schedule_save)
        u_lbl = QLabel("单位 / 轴")
        u_lbl.setObjectName("fieldLbl")
        ua_row = QHBoxLayout()
        ua_row.addWidget(self.unit_combo, 1)
        ua_row.addWidget(self.up_combo, 1)
        adv_grid.addWidget(u_lbl, 3, 0)
        adv_grid.addLayout(ua_row, 3, 1, 1, 2)
        adv_lay.addLayout(adv_grid)

        extra_chks = QHBoxLayout()
        self.ascii_name_chk = QCheckBox("改用英文文件名")
        self.export_obj_chk = QCheckBox("同时导 OBJ")
        self.log_toggle_btn = QCheckBox("查看日志")
        self.ascii_name_chk.toggled.connect(self._schedule_save)
        self.export_obj_chk.toggled.connect(self._schedule_save)
        self.log_toggle_btn.toggled.connect(lambda c: self.log_box.setVisible(c))
        extra_chks.addWidget(self.ascii_name_chk)
        extra_chks.addWidget(self.export_obj_chk)
        extra_chks.addWidget(self.log_toggle_btn)
        adv_lay.addLayout(extra_chks)

        self.adv_box.setVisible(False)
        sb_lay.addWidget(self.adv_box)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(96)
        self.log_box.setVisible(False)
        sb_lay.addWidget(self.log_box)

        sb_lay.addStretch()

        # 底部操作区
        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)
        sb_lay.addWidget(self.progress_bar)

        act_row = QHBoxLayout()
        act_row.setSpacing(8)
        self.run_btn = QPushButton("一键生成酷家乐 GLB")
        self.run_btn.setObjectName("primaryBtn")
        self.run_btn.clicked.connect(self._start_convert)
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setObjectName("dangerBtn")
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self._cancel_convert)
        self.open_out_btn = QPushButton("打开目录")
        self.open_out_btn.clicked.connect(self._open_output_dir)
        act_row.addWidget(self.run_btn, 1)
        act_row.addWidget(self.cancel_btn)
        act_row.addWidget(self.open_out_btn)
        sb_lay.addLayout(act_row)

        main_row.addWidget(sidebar)

    def _make_seg_btn(self, text: str, obj_name: str, checked: bool = False) -> QPushButton:
        b = QPushButton(text)
        b.setObjectName(obj_name)
        b.setCheckable(True)
        b.setChecked(checked)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return b

    def _make_slider(self, mn: int, mx: int, val: int, fmt_fn):
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(mn, mx)
        sl.setValue(val)
        vl = QLabel(fmt_fn(val))
        vl.setMinimumWidth(34)
        vl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        sl.valueChanged.connect(lambda v: (vl.setText(fmt_fn(v)), self._on_param_changed()))
        return sl, vl

    # ---------- 方式 A 厚度计算 ----------
    def _depth_params(self) -> tuple[float, float, float]:
        """返回 (base_mm, relief_mm, total_depth_mm)。方式 A：留底板时 底板 + 凸起 = 总厚。"""
        relief_mm = self.relief_spin.value()
        if self.keep_bg:
            base_mm = self.slab_spin.value()
            total_mm = base_mm + relief_mm
        else:
            # 不留底：后台自动配防外墙闪面薄底边
            base_mm = min(6.0, max(2.0, round(relief_mm * 0.14, 1)))
            total_mm = relief_mm
        return base_mm, relief_mm, total_mm

    def _update_style_ui(self) -> None:
        self.slab_col.setVisible(self.keep_bg)
        self.total_col.setVisible(self.keep_bg)
        self.relief_lbl.setText("浮雕凸起" if self.keep_bg else "浮雕厚度")
        self.view_mask_btn.setVisible(not self.keep_bg)
        if self.keep_bg:
            self._sync_total_from_parts()
            if self.active_view == "mask":
                self._set_view_mode("lit")

    def _sync_total_from_parts(self) -> None:
        self._updating_depths = True
        try:
            self.total_spin.setValue(self.slab_spin.value() + self.relief_spin.value())
        finally:
            self._updating_depths = False

    def _on_relief_changed(self) -> None:
        if not self._updating_depths and not self._restoring:
            self._sync_total_from_parts()
        self._schedule_preview()
        self._schedule_save()

    def _on_slab_changed(self) -> None:
        if not self._updating_depths and not self._restoring:
            self._sync_total_from_parts()
        self._schedule_preview()
        self._schedule_save()

    def _on_total_changed(self) -> None:
        if self._updating_depths or self._restoring:
            return
        self._updating_depths = True
        try:
            total = self.total_spin.value()
            slab = self.slab_spin.value()
            # 规则：改「总厚」时优先保持底板厚度不变，自动调整浮雕凸起；
            # 若总厚小于「底板 + 3.0mm」，则凸起兜底 3.0mm、底板自动让位。
            new_relief = total - slab
            if new_relief < 3.0:
                new_relief = 3.0
                new_slab = max(2.0, total - new_relief)
                self.slab_spin.setValue(new_slab)
                total = new_slab + new_relief
                self.total_spin.setValue(total)
            self.relief_spin.setValue(new_relief)
        finally:
            self._updating_depths = False
        self._schedule_preview()
        self._schedule_save()

    # ---------- 主题与视图 ----------
    def _apply_theme(self) -> None:
        self.setStyleSheet(DARK_QSS if self.dark_mode else LIGHT_QSS)
        self.canvas.set_theme(self.dark_mode)
        self.theme_btn.setText("浅色" if self.dark_mode else "深色")
        self._schedule_preview()

    def _toggle_theme(self) -> None:
        self.dark_mode = not self.dark_mode
        self._apply_theme()
        self._save_settings()

    def _toggle_adv(self, checked: bool) -> None:
        self.adv_box.setVisible(checked)
        self.adv_toggle_btn.setText("− 高级微调（一般不用动）" if checked else "+ 高级微调（一般不用动）")

    def _set_view_mode(self, mode: str) -> None:
        self.active_view = mode
        self.view_lit_btn.setChecked(mode == "lit")
        self.view_mask_btn.setChecked(mode == "mask")
        self.view_res_btn.setChecked(mode == "result")
        self.light_track.setVisible(mode == "lit")
        self.mask_track.setVisible(mode == "mask")
        self.canvas.set_allow_drag(mode == "lit")
        self.canvas.set_mask_pick_mode(mode == "mask")
        if mode == "mask":
            self.light_hud.setText("左键点击去底（变红） · 右键点击保留")
            self.light_hud.setVisible(bool(self.entries))
        elif mode == "lit":
            self.light_hud.setText("拖动画面可旋转太阳光")
            self.light_hud.setVisible(bool(self.entries))
        else:
            self.light_hud.setVisible(False)
        if mode == "result":
            self.canvas.set_image_pixmap(self.result_pixmap)
            if self.result_pixmap is None:
                self.hud_lbl.setText("暂无成品图 · 点击「一键生成酷家乐 GLB」后自动显示")
        else:
            self._refresh_live_preview()

    def _reset_advanced_defaults(self) -> None:
        self.invert_chk.setChecked(False)
        self.thresh_slider.setValue(2)
        self.gamma_slider.setValue(95)
        self.smooth_slider.setValue(65)
        self.unit_combo.setCurrentIndex(0)
        self.up_combo.setCurrentIndex(0)
        self.ascii_name_chk.setChecked(False)
        self.export_obj_chk.setChecked(False)
        self._schedule_preview()
        self._save_settings()

    def _flatten_mask_edits(self, entry: dict | None) -> list[dict]:
        if not entry:
            return []
        flat: list[dict] = []
        for batch in entry.get("mask_history", []):
            flat.extend(batch)
        return flat

    def _on_mask_clicked(self, u: float, v: float, op: str) -> None:
        entry = self._current_entry()
        if entry is None or self.keep_bg:
            return
        entry.setdefault("mask_history", []).append([{"op": op, "u": u, "v": v, "tol": 8}])
        self._refresh_live_preview()

    def _mask_remove_corners(self) -> None:
        entry = self._current_entry()
        if entry is None or self.keep_bg:
            return
        corners = [
            {"op": "remove", "u": 0.004, "v": 0.004, "tol": 8},
            {"op": "remove", "u": 0.996, "v": 0.004, "tol": 8},
            {"op": "remove", "u": 0.004, "v": 0.996, "tol": 8},
            {"op": "remove", "u": 0.996, "v": 0.996, "tol": 8},
        ]
        entry.setdefault("mask_history", []).append(corners)
        self._refresh_live_preview()

    def _mask_undo(self) -> None:
        entry = self._current_entry()
        if entry and entry.get("mask_history"):
            entry["mask_history"].pop()
            self._refresh_live_preview()

    def _mask_reset(self) -> None:
        entry = self._current_entry()
        if entry and entry.get("mask_history"):
            entry["mask_history"].clear()
            self._refresh_live_preview()

    def _set_keep_bg(self, keep: bool) -> None:
        self.keep_bg = keep
        self.btn_no_base.setChecked(not keep)
        self.btn_with_base.setChecked(keep)
        self._update_style_ui()
        self._schedule_preview()
        self._save_settings()

    def _set_quality(self, key: str) -> None:
        self.quality_key = key
        self.quality_btns[key].setChecked(True)
        self._schedule_preview()
        self._save_settings()

    def _on_param_changed(self) -> None:
        self._schedule_preview()
        self._schedule_save()

    def _sync_height_from_width(self) -> None:
        if self.cached_aspect <= 0:
            return
        self._updating_dims = True
        self.height_spin.setValue(max(10.0, self.width_spin.value() / self.cached_aspect))
        self._updating_dims = False

    def _on_width_changed(self) -> None:
        if not self._updating_dims and self.lock_aspect_chk.isChecked():
            self._sync_height_from_width()
        self._schedule_preview()
        self._schedule_save()

    def _on_height_changed(self) -> None:
        if not self._updating_dims and self.lock_aspect_chk.isChecked() and self.cached_aspect > 0:
            self._updating_dims = True
            self.width_spin.setValue(max(10.0, self.height_spin.value() * self.cached_aspect))
            self._updating_dims = False
        self._schedule_preview()
        self._schedule_save()

    def _on_lock_aspect_toggled(self, checked: bool) -> None:
        if checked:
            self._sync_height_from_width()
        self._schedule_preview()
        self._schedule_save()

    def _set_light(self, az: float, el: float) -> None:
        self.light_az = az
        self.light_el = el
        self.canvas.set_light_angles(az, el)
        self._schedule_preview()

    def _on_light_dragged(self, az: float, el: float) -> None:
        self.light_az = az
        self.light_el = el
        self.light_hud.setText(f"太阳光 · 方位 {az:.0f}° / 仰角 {el:.0f}°")
        self._schedule_preview()

    # ---------- 保存与选图 ----------
    def _choose_output_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择模型保存位置（自动记忆）", self.out_dir_edit.text())
        if folder:
            self.out_dir_edit.setText(folder)
            self._save_settings()

    def _choose_files(self) -> None:
        start_dir = self.last_input_dir if (self.last_input_dir and Path(self.last_input_dir).exists()) else ""
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择灰度图（可多选）", start_dir,
            "灰度图片 (*.bmp *.png *.jpg *.jpeg *.tif *.tiff *.webp);;所有文件 (*.*)",
        )
        if files:
            self.last_input_dir = str(Path(files[0]).parent)
            self._save_settings()
            self._add_paths([Path(f) for f in files])

    def _choose_folder(self) -> None:
        start_dir = self.last_input_dir if (self.last_input_dir and Path(self.last_input_dir).exists()) else ""
        folder = QFileDialog.getExistingDirectory(self, "选择灰度图文件夹", start_dir)
        if folder:
            self.last_input_dir = folder
            self._save_settings()
            self._add_paths([Path(folder)])

    # ---------- 缩略图队列 ----------
    def _refresh_queue_ui(self) -> None:
        cur_row = self.queue_list.currentRow()
        self.queue_list.blockSignals(True)
        self.queue_list.clear()
        for i, e in enumerate(self.entries):
            item = QListWidgetItem(self.queue_list)
            item.setSizeHint(QSize(0, 46))
            ow, oh = e["orig_size"]
            meta = f"{ow}×{oh}px · {e['label']}"
            row_w = QueueRowWidget(e["path"], e["thumb"], meta, e["status"], selected=(i == cur_row))
            row_w.remove_requested.connect(self._remove_entry)
            self.queue_list.addItem(item)
            self.queue_list.setItemWidget(item, row_w)
        self.queue_list.blockSignals(False)
        self.q_count_lbl.setText(f"{len(self.entries)} 张")
        if 0 <= cur_row < len(self.entries):
            self.queue_list.setCurrentRow(cur_row)

    def _add_paths(self, paths: list[Path]) -> None:
        existing = {str(e["path"].resolve()) for e in self.entries}
        added = 0
        for p in paths:
            if not p.exists():
                continue
            if p.is_dir():
                self.last_input_dir = str(p)
                items = sorted(x for x in p.iterdir() if x.is_file() and x.suffix.lower() in rtk.SUPPORTED_EXTS)
            else:
                self.last_input_dir = str(p.parent)
                items = [p] if p.suffix.lower() in rtk.SUPPORTED_EXTS else []
            for img_p in items:
                key = str(img_p.resolve())
                if key in existing:
                    continue
                try:
                    gray = rtk.read_grayscale_image(img_p)
                    h, w = gray.shape
                    thumb = make_thumbnail_pixmap(gray)
                except Exception:
                    continue
                self.entries.append({
                    "path": img_p,
                    "thumb": thumb,
                    "orig_size": (w, h),
                    "status": "idle",
                    "label": "待生成",
                    "mask_history": [],
                })
                del gray
                existing.add(key)
                added += 1
        if added:
            self._schedule_save()
            was_empty = self.queue_list.currentRow() < 0
            self._refresh_queue_ui()
            if was_empty or len(self.entries) == added:
                self.queue_list.setCurrentRow(0)
                if self.active_view == "result":
                    self._set_view_mode("lit")
                else:
                    self._refresh_live_preview()

    def _remove_entry(self, path_key: str) -> None:
        if self.worker and self.worker.isRunning():
            return
        cur = self.queue_list.currentRow()
        for i, e in enumerate(self.entries):
            if str(e["path"].resolve()) == path_key:
                self.entries.pop(i)
                if not self.entries:
                    self._clear_queue()
                    return
                new_row = min(cur, len(self.entries) - 1) if cur >= 0 else 0
                self._refresh_queue_ui()
                self.queue_list.setCurrentRow(new_row)
                self._refresh_live_preview()
                return

    def _clear_queue(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        self.entries.clear()
        self._cache_path = None
        self._cache_gray = None
        self._refresh_queue_ui()
        if self.active_view != "result":
            self.canvas.set_image_pixmap(None)
        self.hud_lbl.setText("未加载灰度图 · 拖入图片即可开始预览")
        self.light_hud.setVisible(False)

    def _on_queue_row_changed(self, row: int) -> None:
        if 0 <= row < len(self.entries):
            # 刷新高亮边框
            for i in range(self.queue_list.count()):
                w = self.queue_list.itemWidget(self.queue_list.item(i))
                if isinstance(w, QueueRowWidget):
                    w.setStyleSheet("QFrame#queueItem { border: 1.5px solid #3B82F6; }" if i == row else "")
            if self.active_view == "result":
                self._set_view_mode("lit")
            else:
                self._refresh_live_preview()

    # ---------- 实时预览 ----------
    def _current_entry(self) -> dict | None:
        row = self.queue_list.currentRow()
        if 0 <= row < len(self.entries):
            return self.entries[row]
        return self.entries[0] if self.entries else None

    def _schedule_preview(self) -> None:
        if self.entries and self.active_view in ("lit", "mask"):
            self.preview_timer.start()

    def _get_entry_gray(self, entry: dict) -> np.ndarray:
        """按需读取并仅缓存当前选中图片的完整灰度矩阵，避免批量拖图占用数 GB 内存。"""
        p = entry["path"]
        if self._cache_path != p or self._cache_gray is None:
            self._cache_gray = rtk.read_grayscale_image(p)
            self._cache_path = p
        return self._cache_gray

    def _refresh_live_preview(self) -> None:
        if self.active_view == "result":
            self.canvas.set_image_pixmap(self.result_pixmap)
            return
        entry = self._current_entry()
        if entry is None:
            self.canvas.set_image_pixmap(None)
            return
        try:
            edits = self._flatten_mask_edits(entry)
            # 抠图检查时显示完整原画幅（不自动裁切），方便点击去角后仍看到红色区域且可右键点回保留
            use_crop = (not self.keep_bg) and (self.active_view != "mask")
            gray = self._get_entry_gray(entry)
            prep = rtk.preprocess_heightmap(
                gray,
                invert=self.invert_chk.isChecked(),
                auto_crop=use_crop,
                keep_bg=self.keep_bg,
                bg_threshold=self.thresh_slider.value(),
                gamma=self.gamma_slider.value() / 100.0,
                smooth_sigma=self.smooth_slider.value() / 100.0,
                max_grid=640,
                seamless_x=False,
                mask_edits=edits,
            )
            # 仅在正常裁切模式（或留底板模式）下更新宽高比并联动高度，避免点进「抠图检查」篡改尺寸
            if self.active_view != "mask" or self.keep_bg:
                self.cached_aspect = prep["aspect"]
                if self.lock_aspect_chk.isChecked():
                    self._sync_height_from_width()

            w_mm = self.width_spin.value()
            h_mm = self.height_spin.value()
            base_mm, relief_mm, total_mm = self._depth_params()

            if self.active_view == "mask":
                rgb = rtk.render_fast_heightmap_preview(
                    prep, w_mm, h_mm, total_mm, base_mm, mode="mask", bg_dark=self.dark_mode
                )
            else:
                rgb = rtk.render_fast_heightmap_preview(
                    prep, w_mm, h_mm, total_mm, base_mm,
                    color_hex=DEFAULT_WHITE_HEX,
                    roughness=DEFAULT_ROUGHNESS,
                    metallic=DEFAULT_METALLIC,
                    light_az_deg=self.light_az,
                    light_el_deg=self.light_el,
                    mode="lit",
                    bg_dark=self.dark_mode,
                )
            self.canvas.set_image_pixmap(numpy_rgb_to_qpixmap(rgb))
            self.light_hud.setVisible(self.active_view in ("lit", "mask"))

            _, faces, embed = QUALITY_LEVELS[self.quality_key]
            depth_txt = (
                f"底板 {base_mm:.0f} + 凸起 {relief_mm:.0f} = {total_mm:.0f} mm"
                if self.keep_bg else f"厚 {total_mm:.0f} mm"
            )
            self.hud_lbl.setText(
                f"{w_mm:.0f} × {h_mm:.0f} mm  ·  {depth_txt}  ·  {faces:,} 面"
                + (" + 法线" if embed else "")
            )
        except Exception as exc:
            self.hud_lbl.setText(f"预览出错：{exc}")

    # ---------- 生成与 Toast 通知 ----------
    def _build_args_dict(self) -> dict | None:
        if not self.entries:
            QMessageBox.warning(self, "未添加图片", "请先把灰度图拖进左侧画布，或点击「+ 添加图片」。")
            return None
        out_dir = self.out_dir_edit.text().strip()
        if not out_dir:
            QMessageBox.warning(self, "未设置保存位置", "请先指定模型保存位置。")
            return None

        base_mm, _, total_mm = self._depth_params()
        _, faces, embed_normal = QUALITY_LEVELS[self.quality_key]
        return {
            "out": out_dir,
            "name": None,
            "width": self.width_spin.value(),
            "height": None if self.lock_aspect_chk.isChecked() else self.height_spin.value(),
            "depth": total_mm,
            "base_mm": base_mm,
            "faces": faces,
            "max_grid": 1600,
            "keep_bg": self.keep_bg,
            "no_auto_crop": self.keep_bg,
            "seamless_x": False,
            "invert": self.invert_chk.isChecked(),
            "gamma": self.gamma_slider.value() / 100.0,
            "bg_threshold": self.thresh_slider.value(),
            "min_component_area": 25,
            "smooth_sigma": self.smooth_slider.value() / 100.0,
            "contour_smooth": 2 if self.keep_bg else 4,
            "crease_deg": 60.0,
            "agg": 5.0,
            "up": "y" if self.up_combo.currentIndex() == 0 else "z",
            "glb_unit": "m" if self.unit_combo.currentIndex() == 0 else "mm",
            "color": DEFAULT_WHITE_HEX,
            "roughness": DEFAULT_ROUGHNESS,
            "metallic": DEFAULT_METALLIC,
            "embed_normal": embed_normal,
            "normal_size": 1024,
            "export_obj": self.export_obj_chk.isChecked(),
            "ascii_name": self.ascii_name_chk.isChecked(),
            "normal_map": False,
            "no_preview": True,
            "preview_in_memory": True,
        }

    def _start_convert(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        args_dict = self._build_args_dict()
        if args_dict is None:
            return
        self._save_settings()
        self.toast_bar.setVisible(False)
        for e in self.entries:
            e["status"] = "wait"
            e["label"] = "排队中"
        self._refresh_queue_ui()

        self.log_box.clear()
        self.progress_bar.setObjectName("")
        self.progress_bar.style().unpolish(self.progress_bar)
        self.progress_bar.style().polish(self.progress_bar)
        self.progress_bar.setMaximum(len(self.entries))
        self.progress_bar.setValue(0)
        self.run_btn.setEnabled(False)
        self.run_btn.setText("正在生成...")
        self.cancel_btn.setVisible(True)
        self.cancel_btn.setEnabled(True)

        files = [e["path"] for e in self.entries]
        per_file_edits = [self._flatten_mask_edits(e) for e in self.entries]
        self.worker = ConvertWorker(files, args_dict, per_file_edits=per_file_edits)
        self.worker.log_signal.connect(self._append_log)
        self.worker.progress_signal.connect(self._on_progress)
        self.worker.item_status_signal.connect(self._on_item_status)
        self.worker.finished_signal.connect(self._on_convert_finished)
        self.worker.start()

    def _cancel_convert(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.cancel_btn.setEnabled(False)

    def _append_log(self, text: str) -> None:
        cur = self.log_box.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        cur.insertText(text)
        self.log_box.setTextCursor(cur)
        self.log_box.ensureCursorVisible()

    def _on_progress(self, cur: int, total: int) -> None:
        self.progress_bar.setMaximum(max(1, total))
        self.progress_bar.setValue(cur)

    def _on_item_status(self, idx: int, code: str, label: str) -> None:
        if 0 <= idx < len(self.entries):
            self.entries[idx]["status"] = code
            self.entries[idx]["label"] = label
            self._refresh_queue_ui()

    def _show_toast(self, message: str) -> None:
        self.toast_lbl.setText(message)
        self.toast_bar.setVisible(True)
        self.toast_timer.start()

    def _on_convert_finished(self, succeeded: list, failed: list, cancelled: bool) -> None:
        self.run_btn.setEnabled(True)
        self.run_btn.setText("一键生成酷家乐 GLB")
        self.cancel_btn.setVisible(False)
        if succeeded:
            last = succeeded[-1]
            self.last_glb = Path(last["glb"])
            if last.get("preview_rgb") is not None:
                self.result_pixmap = numpy_rgb_to_qpixmap(last["preview_rgb"])
                self._set_view_mode("result")
            elif last.get("preview") and Path(last["preview"]).exists():
                self.last_preview = Path(last["preview"])
                self.result_pixmap = QPixmap(str(self.last_preview))
                self._set_view_mode("result")
            self.progress_bar.setObjectName("doneBar")
            self.progress_bar.style().unpolish(self.progress_bar)
            self.progress_bar.style().polish(self.progress_bar)

        if cancelled:
            return
        if succeeded and not failed:
            if len(succeeded) == 1:
                r = succeeded[0]
                self._show_toast(f"已生成  {r['glb'].name}（{r['size_mb']:.2f} MB）")
            else:
                self._show_toast(f"全部完成，已生成 {len(succeeded)} 个 GLB 模型")
        elif failed:
            self.log_toggle_btn.setChecked(True)
            QMessageBox.warning(
                self, "部分转换失败",
                f"成功 {len(succeeded)} 张，失败 {len(failed)} 张。\n已自动展开日志供排查。",
            )

    def _open_output_dir(self) -> None:
        out_dir = Path(self.out_dir_edit.text().strip() or str(DEFAULT_OUT_DIR))
        out_dir.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            if self.last_glb and self.last_glb.exists():
                subprocess.Popen(["explorer", f"/select,{str(self.last_glb)}"])
            else:
                os.startfile(str(out_dir))
        elif sys.platform == "darwin":
            if self.last_glb and self.last_glb.exists():
                subprocess.Popen(["open", "-R", str(self.last_glb)])
            else:
                subprocess.Popen(["open", str(out_dir)])
        else:
            subprocess.Popen(["xdg-open", str(out_dir)])


def main() -> int:
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ReliefToKujiale.Studio.3")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app_icon = _load_app_icon()
    if app_icon is not None:
        app.setWindowIcon(app_icon)
    win = ReliefStudioWindow(initial_paths=sys.argv[1:])
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
