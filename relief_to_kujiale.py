# -*- coding: utf-8 -*-
"""
灰度图一键转酷家乐浮雕模型核心引擎 v2.0（外墙专用专业版）

核心能力：
1. 读取 8/16 位灰度图（兼容 Windows 中文路径及 .bmp/.png/.jpg/.tif/.webp）。
2. 统一预处理：支持黑白反相、自动裁除多余边框（可选左右无缝拼接模式，适配外墙腰线/檐口）、
   智能抠除纯黑背景、孤立噪点剔除、2x2 拓扑粘连修复、前景归一化高斯平滑、Gamma 饱满度调节。
3. 精确宽高双控：支持锁定长宽比或自由指定目标宽/高（硬卡外墙固定凹槽/洞口）。
4. 构造严格 2-流形封闭水密网格（含外轮廓 2D 拉普拉斯抗锯齿平滑与垂直裙边）。
5. QEM 自适应减面（fast-simplification）+ 折痕角分离平滑法线 + 1:1 物理比例平面 UV。
6. 严格符合 Khronos glTF 2.0 规范的单文件 .glb 导出：
   - 支持自定义材质颜色（自动 sRGB→Linear）、粗糙度、金属度；
   - 可选内嵌高精法线贴图（含正交化 TANGENT 与精确对齐 1:1 UV 的正方形法线图）。
7. 提供毫秒级实时日光 3D 预览与抠图边界检验图渲染，供 Qt6 桌面工作台实时交互调用。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
import time
import zipfile
from pathlib import Path

import cv2
import fast_simplification
import numpy as np
import trimesh


SUPPORTED_EXTS = {".bmp", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"}
DEFAULT_COLOR_HEX = "#F0EFEA"
DEFAULT_ROUGHNESS = 0.84
DEFAULT_METALLIC = 0.0


def make_safe_output_name(stem: str, ascii_only: bool = False) -> str:
    """
    生成安全的输出文件名（不含扩展名）：
    - 默认 ascii_only=False（方案 A）：保留原图中文/Unicode 文件名，仅过滤 Windows 非法字符；
    - ascii_only=True：回退为纯 ASCII 名称（用于旧版 OBJ/MTL/ZIP 或 --ascii-name 参数）。
    """
    if ascii_only:
        return make_safe_ascii_name(stem)
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", stem).strip(" .")
    if not cleaned:
        return make_safe_ascii_name(stem)
    return cleaned


def make_safe_ascii_name(stem: str, fallback: str = "relief_model") -> str:
    """将文件名转换为纯 ASCII 安全名称，避免酷家乐因中文或特殊字符报错，同时用短哈希防重名覆盖。"""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_-")
    has_non_ascii = any(ord(ch) > 127 for ch in stem)
    if not cleaned:
        short_hash = hashlib.md5(stem.encode("utf-8")).hexdigest()[:6]
        return f"relief_{short_hash}"
    if cleaned[0].isdigit():
        cleaned = f"relief_{cleaned}"
    if has_non_ascii:
        short_hash = hashlib.md5(stem.encode("utf-8")).hexdigest()[:6]
        cleaned = f"{cleaned}_{short_hash}"
    return cleaned.lower()


def parse_hex_color(color_hex: str) -> tuple[float, float, float]:
    """解析十六进制 sRGB 颜色（如 '#E2DDD2'），返回 [0, 1] 区间 float 三元组。"""
    s = (color_hex or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        raise ValueError(f"无效的颜色格式：{color_hex}（请使用如 #E2DDD2 的 6 位十六进制色值）")
    r = int(s[0:2], 16) / 255.0
    g = int(s[2:4], 16) / 255.0
    b = int(s[4:6], 16) / 255.0
    return (r, g, b)


def srgb_to_linear_channel(c: float) -> float:
    """按 IEC 61966-2-1 标准将 sRGB 单通道转换为 glTF 2.0 PBR 所需的线性空间值。"""
    c = max(0.0, min(1.0, float(c)))
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def hex_to_linear_rgba(color_hex: str) -> list[float]:
    """将十六进制 sRGB 色值转换为 glTF 2.0 baseColorFactor 线性 RGBA 数组。"""
    r, g, b = parse_hex_color(color_hex)
    return [
        round(srgb_to_linear_channel(r), 5),
        round(srgb_to_linear_channel(g), 5),
        round(srgb_to_linear_channel(b), 5),
        1.0,
    ]


def read_grayscale_image(path: Path) -> np.ndarray:
    """读取灰度图并归一化为 [0, 1] 的 float32 数组（兼容 Windows 中文路径及 16 位图）。"""
    raw = np.fromfile(str(path), dtype=np.uint8)
    if raw.size == 0:
        raise ValueError(f"无法读取图片文件或文件为空：{path}")
    img = cv2.imdecode(raw, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError(f"OpenCV 解码图片失败：{path}")

    max_val = 65535.0 if img.dtype == np.uint16 else 255.0
    if img.ndim == 3:
        bgr = img[:, :, :3].astype(np.float32)
        gray = (0.114 * bgr[:, :, 0] + 0.587 * bgr[:, :, 1] + 0.299 * bgr[:, :, 2]) / max_val
        if img.shape[2] == 4:
            alpha = img[:, :, 3].astype(np.float32) / max_val
            gray = gray * alpha
    else:
        gray = img.astype(np.float32) / max_val

    return np.clip(gray, 0.0, 1.0).astype(np.float32)


def write_png_unicode(path: Path, bgr: np.ndarray) -> None:
    """支持 Windows 中文路径写入 PNG。"""
    ok, buf = cv2.imencode(".png", bgr)
    if not ok:
        raise RuntimeError(f"PNG 编码失败：{path}")
    buf.tofile(str(path))


def encode_png_bytes(bgr: np.ndarray) -> bytes:
    """将 BGR uint8 图像编码为内存 PNG 字节（用于内嵌进 GLB）。"""
    ok, buf = cv2.imencode(".png", bgr, [cv2.IMWRITE_PNG_COMPRESSION, 6])
    if not ok:
        raise RuntimeError("内存 PNG 编码失败")
    return buf.tobytes()


def remove_small_components(mask: np.ndarray, min_area: int = 25) -> np.ndarray:
    """剔除前景掩膜中面积过小的孤立噪点。"""
    if min_area <= 1:
        return mask
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(
        mask.astype(np.uint8), connectivity=4
    )
    if num_labels <= 1:
        return mask
    keep = stats[:, cv2.CC_STAT_AREA] >= min_area
    keep[0] = False
    return keep[labels]


def fix_checkerboard_pinches(mask: np.ndarray, max_iters: int = 20) -> np.ndarray:
    """修复 2x2 对角棋盘格（单点粘连 non-manifold pinch），确保掩膜拓扑严格 2-流形。"""
    m = mask.copy()
    for _ in range(max_iters):
        a = m[:-1, :-1]
        b = m[:-1, 1:]
        c = m[1:, :-1]
        d = m[1:, 1:]
        p1 = a & d & (~b) & (~c)
        p2 = (~a) & (~d) & b & c
        if not (p1.any() or p2.any()):
            break
        if p1.any():
            ys, xs = np.where(p1)
            m[ys, xs + 1] = True
            m[ys + 1, xs] = True
        if p2.any():
            ys, xs = np.where(p2)
            m[ys, xs] = True
            m[ys + 1, xs + 1] = True
    return m


def masked_gaussian_smooth(height: np.ndarray, mask: np.ndarray, sigma: float) -> np.ndarray:
    """在前景掩膜内部做归一化高斯卷积，消除 8 位灰阶台阶同时避免边缘被黑背景拉低。"""
    if sigma <= 0.0:
        return height.copy()
    ksize = max(3, int(math.ceil(sigma * 3.0)) * 2 + 1)
    mf = mask.astype(np.float32)
    num = cv2.GaussianBlur(height * mf, (ksize, ksize), sigma, borderType=cv2.BORDER_CONSTANT)
    den = cv2.GaussianBlur(mf, (ksize, ksize), sigma, borderType=cv2.BORDER_CONSTANT)
    out = height.copy()
    valid = mask & (den > 1e-6)
    out[valid] = num[valid] / den[valid]
    return np.clip(out, 0.0, 1.0)


def preprocess_heightmap(
    gray: np.ndarray,
    invert: bool = False,
    auto_crop: bool = True,
    keep_bg: bool = False,
    bg_threshold: int = 2,
    min_component_area: int = 25,
    gamma: float = 1.0,
    smooth_sigma: float = 0.7,
    max_grid: int = 1600,
    seamless_x: bool = False,
    mask_edits: list[dict] | None = None,
) -> dict:
    """
    统一灰度图预处理管线（CLI 导出与 GUI 实时预览共享同一逻辑）：
    - 支持黑白反相、交互式魔棒点选（mask_edits：左键 remove / 右键 keep，FIXED_RANGE 零漏进）
    - 支持自动裁除多余背景边界（seamless_x=True 时保留左右边界以便腰线无缝拼接）
    - 掩膜归一化降采样，彻底消除白角等高亮度背景向圆环边缘渗色产生的尖刺
    - 支持前景归一化高斯平滑 + Gamma 浮雕饱满度曲线
    """
    orig_h, orig_w = gray.shape
    src = (1.0 - gray) if invert else gray.copy()
    thresh = float(np.clip(bg_threshold, 0, 254)) / 255.0

    # 1. 在原图分辨率构造初始前景掩膜，并按顺序应用交互式魔棒点选
    if keep_bg:
        full_mask = np.ones((orig_h, orig_w), dtype=bool)
    else:
        full_mask = src > thresh

    if (not keep_bg) and mask_edits:
        src_u8 = np.clip(np.round(src * 255.0), 0, 255).astype(np.uint8)
        ff_mask = np.zeros((orig_h + 2, orig_w + 2), dtype=np.uint8)
        for edit in mask_edits:
            op = edit.get("op", "remove")
            u = float(np.clip(edit.get("u", 0.0), 0.0, 1.0))
            v = float(np.clip(edit.get("v", 0.0), 0.0, 1.0))
            tol = int(np.clip(edit.get("tol", 8), 0, 80))
            px = min(orig_w - 1, max(0, int(round(u * (orig_w - 1)))))
            py = min(orig_h - 1, max(0, int(round(v * (orig_h - 1)))))
            ff_mask.fill(0)
            flags = 4 | (255 << 8) | cv2.FLOODFILL_MASK_ONLY | cv2.FLOODFILL_FIXED_RANGE
            cv2.floodFill(src_u8, ff_mask, (px, py), 0, loDiff=tol, upDiff=tol, flags=flags)
            region = ff_mask[1:-1, 1:-1] > 0
            if op == "keep":
                full_mask |= region
            else:
                full_mask &= ~region

    # 2. 基于应用点选后的最终掩膜裁除多余边界（如去掉四个白角后的圆形图紧贴圆环外径）
    x0, y0, x1, y1 = 0, 0, orig_w, orig_h
    if auto_crop and not keep_bg:
        if full_mask.any():
            ys, xs = np.where(full_mask)
            pad_y = max(2, int(round(orig_h * 0.005)))
            y0 = max(0, int(ys.min()) - pad_y)
            y1 = min(orig_h, int(ys.max()) + 1 + pad_y)
            if not seamless_x:
                pad_x = max(2, int(round(orig_w * 0.005)))
                x0 = max(0, int(xs.min()) - pad_x)
                x1 = min(orig_w, int(xs.max()) + 1 + pad_x)
            src = src[y0:y1, x0:x1]
            full_mask = full_mask[y0:y1, x0:x1]

    cropped_h, cropped_w = src.shape

    # 3. 降采样（同时受长边 max_grid 与总像素上限 650k 约束，保证方形大图也能 2 秒内高精度出模）
    max_side = max(cropped_w, cropped_h)
    scale = 1.0
    if max_grid > 0 and max_side > max_grid:
        scale = min(scale, max_grid / float(max_side))
    if max_grid >= 1000 and (cropped_w * cropped_h) > 650000:
        scale = min(scale, math.sqrt(650000.0 / float(cropped_w * cropped_h)))
    if scale < 0.999:
        new_w = max(8, int(round(cropped_w * scale)))
        new_h = max(8, int(round(cropped_h * scale)))
        work_gray = cv2.resize(src, (new_w, new_h), interpolation=cv2.INTER_AREA)
        if keep_bg:
            cell_mask = np.ones((new_h, new_w), dtype=bool)
            height_input = work_gray
        else:
            mf_full = full_mask.astype(np.float32)
            mask_ds = cv2.resize(mf_full, (new_w, new_h), interpolation=cv2.INTER_AREA)
            cell_mask = mask_ds >= 0.5
            num_ds = cv2.resize(src * mf_full, (new_w, new_h), interpolation=cv2.INTER_AREA)
            height_input = np.zeros_like(work_gray, dtype=np.float32)
            valid_ds = mask_ds > 1e-4
            height_input[valid_ds] = np.clip(num_ds[valid_ds] / mask_ds[valid_ds], 0.0, 1.0)
    else:
        work_gray = src.copy()
        height_input = src.copy()
        cell_mask = full_mask.copy()
        new_h, new_w = cropped_h, cropped_w

    # 4. 清理孤立噪点并修复 2x2 拓扑粘连
    if not keep_bg:
        area_scale = (new_w * new_h) / max(1.0, float(orig_w * orig_h))
        scaled_min_area = max(4, int(round(min_component_area * max(0.15, area_scale))))
        cell_mask = remove_small_components(cell_mask, min_area=scaled_min_area)
        cell_mask = fix_checkerboard_pinches(cell_mask)

    fg_ratio = float(cell_mask.mean() * 100.0)

    # 5. 前景内部归一化平滑 + 重映射 [0, 1] + Gamma 饱满度曲线
    smoothed_h = np.zeros_like(work_gray, dtype=np.float32)
    if cell_mask.any():
        smoothed_h = masked_gaussian_smooth(height_input, cell_mask, sigma=smooth_sigma)
        fg_vals = smoothed_h[cell_mask]
        v_max = float(fg_vals.max())
        if v_max > 1e-6:
            smoothed_h = np.where(cell_mask, np.clip(smoothed_h / v_max, 0.0, 1.0), 0.0)
        g = max(0.25, min(3.5, float(gamma)))
        if abs(g - 1.0) > 1e-4:
            smoothed_h = np.where(cell_mask, np.power(np.clip(smoothed_h, 0.0, 1.0), g), 0.0)

    return {
        "work_gray": work_gray,
        "cell_mask": cell_mask,
        "smoothed_h": smoothed_h.astype(np.float32),
        "cropped_gray": np.where(full_mask, src, 0.0) if (not keep_bg) else src,
        "orig_size": (orig_w, orig_h),
        "cropped_size": (cropped_w, cropped_h),
        "grid_size": (new_w, new_h),
        "aspect": cropped_w / max(1.0, float(cropped_h)),
        "fg_ratio": fg_ratio,
        "crop_box": (x0, y0, x1, y1),
    }


def generate_normal_map(
    height_norm: np.ndarray,
    width_mm: float,
    depth_mm: float,
    height_mm: float | None = None,
    strength: float = 1.0,
    convention: str = "opengl",
) -> np.ndarray:
    """
    根据归一化高度图按物理毫米比例计算切线空间法线贴图（返回 BGR uint8）。
    - convention='opengl': +Y 向上（适合独立导出/通用 3D 软件）。
    - convention='gltf':   +Y 沿图像向下（配合 glTF TANGENT=(1,0,0,-1) 100% 物理精确）。
    """
    h_px, w_px = height_norm.shape
    h_mm_span = float(height_mm) if height_mm else (float(width_mm) * h_px / max(1.0, float(w_px)))
    px_x_mm = float(width_mm) / max(1.0, float(w_px))
    px_y_mm = h_mm_span / max(1.0, float(h_px))
    h_mm = height_norm.astype(np.float32) * float(depth_mm) * float(strength)

    dx = cv2.Sobel(h_mm, cv2.CV_32F, 1, 0, ksize=3) / (8.0 * px_x_mm)
    dy = cv2.Sobel(h_mm, cv2.CV_32F, 0, 1, ksize=3) / (8.0 * px_y_mm)

    nx = -dx
    ny = -dy if convention == "gltf" else dy
    nz = np.ones_like(nx, dtype=np.float32)
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-8
    nx /= norm
    ny /= norm
    nz /= norm

    r = np.clip((nx * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    g = np.clip((ny * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    b = np.clip((nz * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    return np.stack([b, g, r], axis=-1)


def build_square_gltf_normal_atlas(
    height_norm: np.ndarray,
    width_mm: float,
    height_mm: float,
    depth_mm: float,
    base_mm: float,
    atlas_size: int = 1024,
    cell_mask: np.ndarray | None = None,
    target_faces: int = 25000,
) -> np.ndarray:
    """
    生成与 1:1 物理比例 TEXCOORD_0 精确对齐的正方形 glTF 高频残差法线贴图（左上角贴合浮雕比例）。
    只记录相对低通平滑底模的高频微细节残差（height_norm - low_h），避免与 3D 网格自身大斜坡法线双重叠加。
    其余区域填充中性平法线 (128, 128, 255)。
    """
    relief_depth = max(0.0, float(depth_mm) - float(base_mm))
    h_px, w_px = height_norm.shape
    mask = cell_mask if (cell_mask is not None and cell_mask.shape == height_norm.shape) else (height_norm > 1e-5)

    # 按减面后平均三角形跨度估算低通滤波 sigma，分离宏观坡度与高频微细节
    active_px = max(1.0, float(mask.sum()))
    avg_step = math.sqrt(active_px / max(1.0, float(target_faces) * 0.45))
    low_sigma = float(np.clip(avg_step * 0.75, 2.0, 5.5))
    low_h = masked_gaussian_smooth(height_norm, mask, sigma=low_sigma)
    detail_h = np.where(mask, height_norm - low_h, 0.0).astype(np.float32)

    nm = generate_normal_map(
        detail_h,
        width_mm=width_mm,
        height_mm=height_mm,
        depth_mm=relief_depth,
        strength=0.85,
        convention="gltf",
    )
    # 镂空背景区域强制保持中性平法线 (128, 128, 255)
    nm[~mask] = (255, 128, 128)

    scale = max(float(width_mm), float(height_mm), 1e-6)
    w_paste = max(4, min(atlas_size, int(round(atlas_size * float(width_mm) / scale))))
    h_paste = max(4, min(atlas_size, int(round(atlas_size * float(height_mm) / scale))))

    interp = cv2.INTER_AREA if (nm.shape[1] > w_paste or nm.shape[0] > h_paste) else cv2.INTER_LINEAR
    nm_resized = cv2.resize(nm, (w_paste, h_paste), interpolation=interp)

    # 中性平法线：BGR = (255, 128, 128)
    atlas = np.empty((atlas_size, atlas_size, 3), dtype=np.uint8)
    atlas[:, :, 0] = 255
    atlas[:, :, 1] = 128
    atlas[:, :, 2] = 128
    atlas[:h_paste, :w_paste] = nm_resized
    return atlas


def build_watertight_relief_mesh(
    height_norm: np.ndarray,
    cell_mask: np.ndarray,
    width_mm: float,
    depth_mm: float,
    base_mm: float,
    height_mm: float | None = None,
    contour_smooth_iters: int = 4,
    contour_smooth_lambda: float = 0.45,
) -> tuple[np.ndarray, np.ndarray, float]:
    """
    基于 cell_mask 构建严格封闭、无破洞、2-流形的浮雕网格。
    内部坐标系（右手系，正面法线 +Z）：
      X: [-width_mm/2, +width_mm/2]
      Y: [0, height_mm]（底边归零）
      Z: [0, depth_mm]（背面贴 Z=0，正面向上/向前凸起）
    """
    h_px, w_px = cell_mask.shape
    actual_h_mm = float(height_mm) if (height_mm and height_mm > 0) else (width_mm * (h_px / float(w_px)))
    dx = width_mm / float(w_px)
    dy = actual_h_mm / float(h_px)

    mf = cell_mask.astype(np.float32)
    hf = height_norm.astype(np.float32) * mf

    vh_sum = np.zeros((h_px + 1, w_px + 1), dtype=np.float32)
    vh_cnt = np.zeros((h_px + 1, w_px + 1), dtype=np.float32)
    vh_sum[:-1, :-1] += hf
    vh_sum[:-1, 1:] += hf
    vh_sum[1:, :-1] += hf
    vh_sum[1:, 1:] += hf
    vh_cnt[:-1, :-1] += mf
    vh_cnt[:-1, 1:] += mf
    vh_cnt[1:, :-1] += mf
    vh_cnt[1:, 1:] += mf

    active_verts = vh_cnt > 0
    v_norm_h = np.zeros_like(vh_sum)
    v_norm_h[active_verts] = vh_sum[active_verts] / vh_cnt[active_verts]
    v_z = base_mm + v_norm_h * max(0.0, depth_mm - base_mm)

    cols = np.arange(w_px + 1, dtype=np.float64)
    rows = np.arange(h_px + 1, dtype=np.float64)
    vx = np.broadcast_to(-0.5 * width_mm + cols[None, :] * dx, (h_px + 1, w_px + 1)).copy()
    vy = np.broadcast_to(actual_h_mm - rows[:, None] * dy, (h_px + 1, w_px + 1)).copy()

    pad = np.pad(cell_mask, 1, mode="constant", constant_values=False)
    left_b = cell_mask & (~pad[1:-1, :-2])
    right_b = cell_mask & (~pad[1:-1, 2:])
    bottom_b = cell_mask & (~pad[2:, 1:-1])
    top_b = cell_mask & (~pad[:-2, 1:-1])

    front_idx_grid = np.full((h_px + 1, w_px + 1), -1, dtype=np.int32)
    vr, vc = np.where(active_verts)
    n_front = vr.size
    front_idx_grid[vr, vc] = np.arange(n_front, dtype=np.int32)

    e_a_list: list[np.ndarray] = []
    e_b_list: list[np.ndarray] = []
    if left_b.any():
        r, c = np.where(left_b)
        e_a_list.append(front_idx_grid[r, c])
        e_b_list.append(front_idx_grid[r + 1, c])
    if bottom_b.any():
        r, c = np.where(bottom_b)
        e_a_list.append(front_idx_grid[r + 1, c])
        e_b_list.append(front_idx_grid[r + 1, c + 1])
    if right_b.any():
        r, c = np.where(right_b)
        e_a_list.append(front_idx_grid[r + 1, c + 1])
        e_b_list.append(front_idx_grid[r, c + 1])
    if top_b.any():
        r, c = np.where(top_b)
        e_a_list.append(front_idx_grid[r, c + 1])
        e_b_list.append(front_idx_grid[r, c])

    edge_a = np.concatenate(e_a_list) if e_a_list else np.empty(0, dtype=np.int32)
    edge_b = np.concatenate(e_b_list) if e_b_list else np.empty(0, dtype=np.int32)

    fx = vx[vr, vc].copy()
    fy = vy[vr, vc].copy()
    fz = v_z[vr, vc].astype(np.float64)

    if contour_smooth_iters > 0 and edge_a.size > 0:
        b_verts = np.unique(np.concatenate([edge_a, edge_b]))
        deg = np.zeros(n_front, dtype=np.float64)
        np.add.at(deg, edge_a, 1.0)
        np.add.at(deg, edge_b, 1.0)
        b_mask = np.zeros(n_front, dtype=bool)
        b_mask[b_verts] = True
        inv_deg = np.zeros(n_front, dtype=np.float64)
        valid_b = b_mask & (deg > 0)
        inv_deg[valid_b] = 1.0 / deg[valid_b]

        lam = float(contour_smooth_lambda)
        for _ in range(contour_smooth_iters):
            sx = np.zeros(n_front, dtype=np.float64)
            sy = np.zeros(n_front, dtype=np.float64)
            np.add.at(sx, edge_a, fx[edge_b])
            np.add.at(sx, edge_b, fx[edge_a])
            np.add.at(sy, edge_a, fy[edge_b])
            np.add.at(sy, edge_b, fy[edge_a])
            fx[valid_b] = (1.0 - lam) * fx[valid_b] + lam * (sx[valid_b] * inv_deg[valid_b])
            fy[valid_b] = (1.0 - lam) * fy[valid_b] + lam * (sy[valid_b] * inv_deg[valid_b])

    front_verts = np.stack([fx, fy, fz], axis=1)
    back_verts = np.stack([fx, fy, np.zeros_like(fz)], axis=1)
    vertices = np.vstack([front_verts, back_verts])

    cr, cc = np.where(cell_mask)
    tl = front_idx_grid[cr, cc]
    bl = front_idx_grid[cr + 1, cc]
    br = front_idx_grid[cr + 1, cc + 1]
    tr = front_idx_grid[cr, cc + 1]

    off = np.int32(n_front)
    face_blocks = [
        np.stack([tl, bl, br], axis=1),
        np.stack([tl, br, tr], axis=1),
        np.stack([tl + off, br + off, bl + off], axis=1),
        np.stack([tl + off, tr + off, br + off], axis=1),
    ]
    if edge_a.size > 0:
        ab = edge_a + off
        bb = edge_b + off
        face_blocks.append(np.stack([edge_a, ab, bb], axis=1))
        face_blocks.append(np.stack([edge_a, bb, edge_b], axis=1))

    faces = np.vstack(face_blocks).astype(np.int32)
    return vertices, faces, actual_h_mm


def simplify_and_clean(
    vertices: np.ndarray,
    faces: np.ndarray,
    target_faces: int,
    agg: float = 5.0,
) -> tuple[np.ndarray, np.ndarray, dict]:
    """使用 QEM 自适应减面并清理退化面与法线绕向。"""
    orig_faces = len(faces)
    if target_faces > 0 and orig_faces > target_faces:
        v_s, f_s = fast_simplification.simplify(
            vertices.astype(np.float64),
            faces.astype(np.int32),
            target_count=int(target_faces),
            agg=float(agg),
        )
        # 极端复杂镂空图若一轮未达到目标面数，自动提高激进度再收一轮（保证酷家乐轻量化）
        if len(f_s) > int(target_faces * 1.2) and agg < 7.5:
            v_s, f_s = fast_simplification.simplify(
                np.asarray(v_s, dtype=np.float64),
                np.asarray(f_s, dtype=np.int32),
                target_count=int(target_faces),
                agg=7.5,
            )
        v_out = np.asarray(v_s, dtype=np.float64)
        f_out = np.asarray(f_s, dtype=np.int64)
    else:
        v_out = np.asarray(vertices, dtype=np.float64).copy()
        f_out = np.asarray(faces, dtype=np.int64).copy()

    v_out[:, 2] = np.maximum(v_out[:, 2], 0.0)

    tri = v_out[f_out]
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area2 = np.linalg.norm(cross, axis=1)
    f_out = f_out[np.isfinite(area2) & (area2 > 1e-8)]

    mesh = trimesh.Trimesh(vertices=v_out, faces=f_out, process=False)
    mesh.remove_unreferenced_vertices()
    if mesh.is_watertight:
        if mesh.volume < 0:
            mesh.invert()
    else:
        # 非水密网格有符号体积不可靠；改为校验正面浮雕面片（z > 15% 高度）面积加权平均法线 Z 分量
        tri_m = mesh.vertices[mesh.faces]
        fn_m = np.cross(tri_m[:, 1] - tri_m[:, 0], tri_m[:, 2] - tri_m[:, 0])
        z_max = float(mesh.vertices[:, 2].max())
        z_cent = tri_m[:, :, 2].mean(axis=1)
        front_sel = z_cent > max(1e-4, z_max * 0.15)
        nz_sum = float(fn_m[front_sel, 2].sum()) if front_sel.any() else float(fn_m[:, 2].sum())
        if nz_sum < 0:
            mesh.invert()

    stats = {
        "orig_faces": orig_faces,
        "final_faces": int(len(mesh.faces)),
        "final_verts": int(len(mesh.vertices)),
        "is_watertight": bool(mesh.is_watertight),
        "is_winding_consistent": bool(mesh.is_winding_consistent),
        "volume_cm3": float(mesh.volume / 1000.0),
    }
    return np.asarray(mesh.vertices, dtype=np.float64), np.asarray(mesh.faces, dtype=np.int64), stats


def align_coordinate_system(
    verts_internal: np.ndarray,
    up: str,
) -> tuple[np.ndarray, np.ndarray]:
    """变换至目标导出坐标系，并返回严格 1:1 物理比例平面 UV 坐标 (x, y)。"""
    v = verts_internal.copy()
    v[:, 0] -= 0.5 * (v[:, 0].min() + v[:, 0].max())
    v[:, 1] -= v[:, 1].min()
    v[:, 2] -= v[:, 2].min()

    uv_xy = v[:, [0, 1]].copy()
    if up == "z":
        v_z = np.empty_like(v)
        v_z[:, 0] = v[:, 0]
        v_z[:, 1] = -v[:, 2]
        v_z[:, 2] = v[:, 1]
        return v_z, uv_xy
    return v, uv_xy


def compute_physical_uv(
    uv_xy: np.ndarray,
    width_mm: float | None = None,
    height_mm: float | None = None,
) -> np.ndarray:
    """
    生成严格保持 1:1 物理比例且落在 [0, 1] 区间内的平面投影 UV（v 向上，起点在左下角）。
    若传入原始未收缩的 (width_mm, height_mm)，则直接按 [-width_mm/2, +width_mm/2] × [0, height_mm]
    归一化，确保减面与轮廓平滑后仍与正方形法线图集 100% 像素级精确对齐。
    """
    x = uv_xy[:, 0]
    y = uv_xy[:, 1]
    if width_mm and height_mm:
        w = max(1e-6, float(width_mm))
        h = max(1e-6, float(height_mm))
        scale = max(w, h)
        u = np.clip((x + 0.5 * w) / scale, 0.0, 1.0)
        v = np.clip(y / scale, 0.0, 1.0)
    else:
        span_x = max(1e-6, float(x.max() - x.min()))
        span_y = max(1e-6, float(y.max() - y.min()))
        scale = max(span_x, span_y)
        u = np.clip((x - x.min()) / scale, 0.0, 1.0)
        v = np.clip((y - y.min()) / scale, 0.0, 1.0)
    return np.stack([u, v], axis=1)


def compute_crease_normals(
    vertices: np.ndarray,
    faces: np.ndarray,
    crease_deg: float = 60.0,
) -> tuple[np.ndarray, np.ndarray]:
    """按折痕角（crease angle）计算分组平滑法线，消除多边形棱角且避免 90° 侧壁拉黑正面边缘。"""
    n_verts = len(vertices)
    n_faces = len(faces)
    tri = vertices[faces]
    fn_raw = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    fn_len = np.linalg.norm(fn_raw, axis=1)
    fn_unit = np.zeros_like(fn_raw)
    nz = fn_len > 1e-12
    fn_unit[nz] = fn_raw[nz] / fn_len[nz, None]
    cos_thresh = math.cos(math.radians(crease_deg))

    vert_faces: list[list[int]] = [[] for _ in range(n_verts)]
    for fi in range(n_faces):
        a, b, c = int(faces[fi, 0]), int(faces[fi, 1]), int(faces[fi, 2])
        vert_faces[a].append(fi)
        vert_faces[b].append(fi)
        vert_faces[c].append(fi)

    face_norm_idx = np.empty((n_faces, 3), dtype=np.int32)
    normals_list: list[np.ndarray] = []

    for vi in range(n_verts):
        adj = vert_faces[vi]
        if not adj:
            continue
        if len(adj) == 1:
            fi = adj[0]
            ni = len(normals_list)
            normals_list.append(fn_unit[fi])
            row = faces[fi]
            face_norm_idx[fi, 0 if row[0] == vi else (1 if row[1] == vi else 2)] = ni
            continue

        clusters_sum: list[np.ndarray] = []
        clusters_rep: list[np.ndarray] = []
        clusters_faces: list[list[int]] = []

        for fi in adj:
            u = fn_unit[fi]
            w = fn_raw[fi]
            assigned = -1
            best_dot = cos_thresh
            for ci, rep in enumerate(clusters_rep):
                d = float(u[0] * rep[0] + u[1] * rep[1] + u[2] * rep[2])
                if d >= best_dot:
                    best_dot = d
                    assigned = ci
            if assigned >= 0:
                clusters_sum[assigned] = clusters_sum[assigned] + w
                clusters_faces[assigned].append(fi)
            else:
                clusters_sum.append(w.copy())
                clusters_rep.append(u)
                clusters_faces.append([fi])

        for ci, c_faces in enumerate(clusters_faces):
            s = clusters_sum[ci]
            ln = float(math.sqrt(s[0] * s[0] + s[1] * s[1] + s[2] * s[2]))
            n_vec = (s / ln) if ln > 1e-12 else clusters_rep[ci]
            ni = len(normals_list)
            normals_list.append(n_vec)
            for fi in c_faces:
                row = faces[fi]
                face_norm_idx[fi, 0 if row[0] == vi else (1 if row[1] == vi else 2)] = ni

    return np.asarray(normals_list, dtype=np.float32), face_norm_idx


def build_split_vertex_buffers(
    vertices: np.ndarray,
    uvs: np.ndarray,
    normals: np.ndarray,
    faces: np.ndarray,
    face_norm_idx: np.ndarray,
    with_tangents: bool = False,
    up: str = "y",
    v_top: float | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray | None]:
    """
    将 (pos_idx, norm_idx) 去重展开为 glTF 2.0 所需的统一索引顶点缓冲。
    - glTF TEXCOORD_0 原点位于左上角，因此做 v_gltf = v_max - v，使图案精确贴合正方形法线图左上角。
    - with_tangents=True 时生成与法线正交化的 VEC4 TANGENT（w=-1.0 对齐 glTF +V 向下）。
    """
    v_idx = faces.reshape(-1).astype(np.int64)
    n_idx = face_norm_idx.reshape(-1).astype(np.int64)

    max_n = int(n_idx.max()) + 1 if n_idx.size > 0 else 1
    keys = v_idx * max_n + n_idx
    _, unique_first, inverse = np.unique(keys, return_index=True, return_inverse=True)

    uv_v_idx = v_idx[unique_first]
    uv_n_idx = n_idx[unique_first]

    pos = np.asarray(vertices[uv_v_idx], dtype=np.float32)
    nrm = np.asarray(normals[uv_n_idx], dtype=np.float32).copy()
    nlen = np.linalg.norm(nrm, axis=1)
    bad = (~np.isfinite(nlen)) | (nlen < 1e-8)
    nrm[~bad] /= nlen[~bad, None]
    if bad.any():
        nrm[bad] = np.array([0.0, 0.0, 1.0], dtype=np.float32)

    uv = np.asarray(uvs[uv_v_idx], dtype=np.float32).copy()
    if v_top is None:
        v_top = float(uv[:, 1].max()) if uv.shape[0] > 0 else 0.0
    uv[:, 1] = np.clip(float(v_top) - uv[:, 1], 0.0, 1.0)

    tangents = None
    if with_tangents:
        # 平面 UV 的 +U 方向始终为 +X；Gram-Schmidt 正交化到 N 的切平面
        ref_t = np.broadcast_to(np.array([1.0, 0.0, 0.0], dtype=np.float32), nrm.shape).copy()
        dot_nt = np.sum(nrm * ref_t, axis=1, keepdims=True)
        t_xyz = ref_t - nrm * dot_nt
        t_len = np.linalg.norm(t_xyz, axis=1)
        deg = t_len < 1e-4
        if deg.any():
            fallback = np.array([0.0, 0.0, 1.0] if up == "z" else [0.0, 1.0, 0.0], dtype=np.float32)
            ft = np.cross(nrm[deg], fallback)
            ft_len = np.linalg.norm(ft, axis=1, keepdims=True) + 1e-8
            t_xyz[deg] = ft / ft_len
            t_len = np.linalg.norm(t_xyz, axis=1)
        t_xyz /= (t_len[:, None] + 1e-8)
        w_sign = np.full((len(nrm), 1), -1.0, dtype=np.float32)
        tangents = np.hstack([t_xyz, w_sign]).astype(np.float32)

    indices = np.asarray(inverse, dtype=np.uint32)
    return pos, nrm, uv, indices, tangents


def _pad4(data: bytes, fill: bytes) -> bytes:
    rem = len(data) % 4
    return data if rem == 0 else (data + fill * (4 - rem))


def export_glb(
    glb_path: Path,
    vertices: np.ndarray,
    uvs: np.ndarray,
    normals: np.ndarray,
    faces: np.ndarray,
    face_norm_idx: np.ndarray,
    glb_unit: str = "m",
    color_hex: str = DEFAULT_COLOR_HEX,
    roughness: float = DEFAULT_ROUGHNESS,
    metallic: float = DEFAULT_METALLIC,
    normal_png_bytes: bytes | None = None,
    up: str = "y",
    uv_v_top: float | None = None,
) -> tuple[int, int]:
    """导出严格符合 Khronos glTF 2.0 规范的单文件二进制 GLB（支持自定义 PBR 材质色与内嵌法线贴图）。"""
    has_normal = normal_png_bytes is not None and len(normal_png_bytes) > 0
    pos, nrm, uv, indices, tangents = build_split_vertex_buffers(
        vertices, uvs, normals, faces, face_norm_idx,
        with_tangents=has_normal, up=up, v_top=uv_v_top,
    )
    if glb_unit == "m":
        pos = (pos / 1000.0).astype(np.float32)

    chunks: list[bytes] = []
    buffer_views: list[dict] = []
    offset = 0

    def append_view(blob: bytes, target: int | None = None) -> int:
        nonlocal offset
        padded = _pad4(blob, b"\x00")
        idx = len(buffer_views)
        bv: dict = {
            "buffer": 0,
            "byteOffset": offset,
            "byteLength": len(blob),
        }
        if target is not None:
            bv["target"] = target
        buffer_views.append(bv)
        chunks.append(padded)
        offset += len(padded)
        return idx

    ARRAY_BUFFER = 34962
    ELEMENT_ARRAY_BUFFER = 34963

    bv_pos = append_view(pos.astype("<f4", copy=False).tobytes(), ARRAY_BUFFER)
    bv_nrm = append_view(nrm.astype("<f4", copy=False).tobytes(), ARRAY_BUFFER)
    bv_uv = append_view(uv.astype("<f4", copy=False).tobytes(), ARRAY_BUFFER)
    bv_tan = None
    if has_normal and tangents is not None:
        bv_tan = append_view(tangents.astype("<f4", copy=False).tobytes(), ARRAY_BUFFER)
    bv_idx = append_view(indices.astype("<u4", copy=False).tobytes(), ELEMENT_ARRAY_BUFFER)
    bv_img = None
    if has_normal and normal_png_bytes is not None:
        bv_img = append_view(normal_png_bytes, target=None)

    bin_blob = b"".join(chunks)
    n_verts = int(pos.shape[0])
    n_indices = int(indices.shape[0])

    accessors: list[dict] = [
        {
            "bufferView": bv_pos,
            "componentType": 5126,
            "count": n_verts,
            "type": "VEC3",
            "min": [float(x) for x in pos.min(axis=0)],
            "max": [float(x) for x in pos.max(axis=0)],
        },
        {
            "bufferView": bv_nrm,
            "componentType": 5126,
            "count": n_verts,
            "type": "VEC3",
        },
        {
            "bufferView": bv_uv,
            "componentType": 5126,
            "count": n_verts,
            "type": "VEC2",
        },
    ]
    attributes: dict[str, int] = {
        "POSITION": 0,
        "NORMAL": 1,
        "TEXCOORD_0": 2,
    }
    if bv_tan is not None:
        tan_acc_idx = len(accessors)
        accessors.append(
            {
                "bufferView": bv_tan,
                "componentType": 5126,
                "count": n_verts,
                "type": "VEC4",
            }
        )
        attributes["TANGENT"] = tan_acc_idx

    idx_acc_idx = len(accessors)
    accessors.append(
        {
            "bufferView": bv_idx,
            "componentType": 5125,
            "count": n_indices,
            "type": "SCALAR",
            "min": [int(indices.min())],
            "max": [int(indices.max())],
        }
    )

    material: dict = {
        "name": "Relief_Mat",
        "doubleSided": False,
        "pbrMetallicRoughness": {
            "baseColorFactor": hex_to_linear_rgba(color_hex),
            "metallicFactor": round(float(np.clip(metallic, 0.0, 1.0)), 4),
            "roughnessFactor": round(float(np.clip(roughness, 0.04, 1.0)), 4),
        },
    }

    gltf: dict = {
        "asset": {"version": "2.0", "generator": "relief_to_kujiale_v2"},
        "scene": 0,
        "scenes": [{"name": "Scene", "nodes": [0]}],
        "nodes": [{"name": "Relief", "mesh": 0}],
        "materials": [material],
        "meshes": [
            {
                "name": "Relief_Mesh",
                "primitives": [
                    {
                        "attributes": attributes,
                        "indices": idx_acc_idx,
                        "material": 0,
                        "mode": 4,
                    }
                ],
            }
        ],
        "buffers": [{"byteLength": len(bin_blob)}],
        "bufferViews": buffer_views,
        "accessors": accessors,
    }

    if bv_img is not None:
        material["normalTexture"] = {"index": 0, "scale": 1.0}
        gltf["images"] = [
            {"name": "Relief_Normal", "mimeType": "image/png", "bufferView": bv_img}
        ]
        gltf["samplers"] = [
            {
                "magFilter": 9729,  # LINEAR
                "minFilter": 9987,  # LINEAR_MIPMAP_LINEAR
                "wrapS": 33071,     # CLAMP_TO_EDGE
                "wrapT": 33071,
            }
        ]
        gltf["textures"] = [{"sampler": 0, "source": 0}]

    json_bytes = _pad4(
        json.dumps(gltf, separators=(",", ":"), ensure_ascii=True).encode("utf-8"),
        b" ",
    )
    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_blob)

    with open(glb_path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, total_len))
        f.write(struct.pack("<II", len(json_bytes), 0x4E4F534A))
        f.write(json_bytes)
        f.write(struct.pack("<II", len(bin_blob), 0x004E4942))
        f.write(bin_blob)

    return n_verts, n_indices // 3


def export_obj_mtl_zip(
    out_dir: Path,
    model_name: str,
    vertices: np.ndarray,
    uvs: np.ndarray,
    normals: np.ndarray,
    faces: np.ndarray,
    face_norm_idx: np.ndarray,
    color_hex: str = "#E2DDD2",
) -> tuple[Path, Path, Path]:
    """按兼容规范导出 UTF-8 纯 ASCII OBJ、MTL 与根目录平铺 ZIP。"""
    obj_path = out_dir / f"{model_name}.obj"
    mtl_path = out_dir / f"{model_name}.mtl"
    zip_path = out_dir / f"{model_name}_obj.zip"

    r, g, b = parse_hex_color(color_hex)
    mtl_content = (
        "# Relief material\n"
        "newmtl Relief_Mat\n"
        "Ns 25.000000\n"
        "Ka 1.000000 1.000000 1.000000\n"
        f"Kd {r:.6f} {g:.6f} {b:.6f}\n"
        "Ks 0.120000 0.120000 0.120000\n"
        "d 1.000000\n"
        "illum 2\n"
    )
    mtl_path.write_text(mtl_content, encoding="utf-8", newline="\n")

    lines: list[str] = [
        "# Generated by relief_to_kujiale.py v2.0 (units: mm)",
        f"mtllib {model_name}.mtl",
        "o Relief",
    ]
    lines.extend(f"v {x:.4f} {y:.4f} {z:.4f}" for x, y, z in vertices)
    lines.extend(f"vt {u:.5f} {v:.5f}" for u, v in uvs)
    lines.extend(f"vn {nx:.4f} {ny:.4f} {nz:.4f}" for nx, ny, nz in normals)
    lines.append("usemtl Relief_Mat")
    lines.append("s 1")

    f1 = faces + 1
    n1 = face_norm_idx + 1
    lines.extend(
        f"f {a}/{a}/{na} {b}/{b}/{nb} {c}/{c}/{nc}"
        for (a, b, c), (na, nb, nc) in zip(f1.tolist(), n1.tolist())
    )
    obj_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.write(obj_path, arcname=obj_path.name)
        zf.write(mtl_path, arcname=mtl_path.name)

    return obj_path, mtl_path, zip_path


def render_fast_heightmap_preview(
    prep: dict,
    width_mm: float,
    height_mm: float,
    depth_mm: float,
    base_mm: float,
    color_hex: str = "#E2DDD2",
    roughness: float = 0.82,
    metallic: float = 0.0,
    light_az_deg: float = 40.0,
    light_el_deg: float = 42.0,
    mode: str = "lit",
    bg_dark: bool = True,
) -> np.ndarray:
    """
    毫秒级实时预览渲染（返回 RGB uint8 图像，供 Qt6 工作台直接展示）。
    - mode='lit': 按真实物理宽高/厚度/颜色/粗糙度/金属度/太阳光角度渲染浮雕立体光影 + 简易 AO。
    - mode='mask': 原灰度图 + 半透明红色“将被裁掉的背景”遮罩 + 青色外轮廓描边。
    """
    h_norm = prep["smoothed_h"]
    mask = prep["cell_mask"]
    work_gray = prep["work_gray"]
    h_px, w_px = mask.shape

    if mode == "mask":
        g_u8 = np.clip(work_gray * 255.0, 0, 255).astype(np.uint8)
        rgb = np.stack([g_u8, g_u8, g_u8], axis=-1).astype(np.float32)
        bg = ~mask
        if bg.any():
            overlay = np.array([225.0, 62.0, 62.0], dtype=np.float32)
            rgb[bg] = rgb[bg] * 0.42 + overlay * 0.58
        # 青色外轮廓描边
        m_u8 = mask.astype(np.uint8) * 255
        contours, _ = cv2.findContours(m_u8, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        out = np.clip(rgb, 0, 255).astype(np.uint8)
        if contours:
            cv2.drawContours(out, contours, -1, (48, 224, 236), thickness=max(1, int(round(max(h_px, w_px) / 480))))
        return out

    # mode == 'lit'：真实物理毫米尺度法线 + 外墙强太阳光 PBR 近似 + 简易局部 AO
    relief_depth = max(0.0, float(depth_mm) - float(base_mm))
    px_x = max(1e-4, float(width_mm) / max(1.0, float(w_px)))
    px_y = max(1e-4, float(height_mm) / max(1.0, float(h_px)))
    h_mm = h_norm * relief_depth

    dx = cv2.Sobel(h_mm, cv2.CV_32F, 1, 0, ksize=3) / (8.0 * px_x)
    dy = cv2.Sobel(h_mm, cv2.CV_32F, 0, 1, ksize=3) / (8.0 * px_y)
    nx = -dx
    ny = dy
    nz = np.ones_like(nx, dtype=np.float32)
    nlen = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-8
    nx /= nlen
    ny /= nlen
    nz /= nlen

    # 太阳光方向向量
    az = math.radians(light_az_deg)
    el = math.radians(max(5.0, min(88.0, light_el_deg)))
    lx = math.cos(el) * math.sin(az)
    ly = math.cos(el) * math.cos(az)
    lz = math.sin(el)

    # 补光方向（来自对面天空散射光）
    fx, fy, fz = -lx * 0.7, -ly * 0.5, 0.75
    fl = math.sqrt(fx * fx + fy * fy + fz * fz)
    fx /= fl; fy /= fl; fz /= fl

    # 半角向量（高光）
    hx, hy, hz = lx, ly, lz + 1.0
    hl = math.sqrt(hx * hx + hy * hy + hz * hz) + 1e-8
    hx /= hl; hy /= hl; hz /= hl

    ndotl = np.clip(nx * lx + ny * ly + nz * lz, 0.0, 1.0)
    ndotf = np.clip(nx * fx + ny * fy + nz * fz, 0.0, 1.0)
    ndoth = np.clip(nx * hx + ny * hy + nz * hz, 0.0, 1.0)

    # 局部 AO（模拟外墙浮雕沟槽阴角暗化）
    k_ao = max(5, int(round(max(h_px, w_px) / 36.0)) | 1)
    blur_h = cv2.GaussianBlur(h_norm, (k_ao, k_ao), 0)
    ao = np.clip(1.0 - np.maximum(0.0, blur_h - h_norm) * 1.4, 0.45, 1.0)

    r_base, g_base, b_base = parse_hex_color(color_hex)
    base_rgb = np.array([r_base * 255.0, g_base * 255.0, b_base * 255.0], dtype=np.float32)

    rough = float(np.clip(roughness, 0.08, 1.0))
    metal = float(np.clip(metallic, 0.0, 1.0))
    shininess = 4.0 + (1.0 - rough) ** 2 * 140.0
    spec_strength = (0.04 + 0.75 * metal) * (1.15 - rough * 0.85)
    spec = np.power(ndoth, shininess) * spec_strength

    # 漫反射受金属度影响；高光在金属材质上带基色
    diff_shade = (0.20 + 0.76 * ndotl + 0.22 * ndotf) * ao * (1.0 - metal * 0.52)
    spec_tint = base_rgb * metal + np.array([255.0, 250.0, 240.0], dtype=np.float32) * (1.0 - metal)

    shaded = base_rgb[None, None, :] * diff_shade[:, :, None] + spec_tint[None, None, :] * spec[:, :, None]
    out = np.clip(shaded, 0, 255).astype(np.uint8)

    # 背景底色（带轻微外轮廓阴影增强立体悬浮感）
    bg_rgb = np.array([32, 35, 42] if bg_dark else [228, 232, 238], dtype=np.uint8)
    out[~mask] = bg_rgb

    # 在背景区给抠形浮雕投射轻微阳光偏移投影
    if (~mask).any() and mask.any():
        shift_x = int(round(-lx * max(4.0, depth_mm * 0.16)))
        shift_y = int(round(ly * max(4.0, depth_mm * 0.16)))
        m_f = mask.astype(np.float32)
        m_shift = np.zeros_like(m_f)
        sx0 = max(0, shift_x); sx1 = w_px + min(0, shift_x)
        sy0 = max(0, shift_y); sy1 = h_px + min(0, shift_y)
        dx0 = max(0, -shift_x); dx1 = w_px + min(0, -shift_x)
        dy0 = max(0, -shift_y); dy1 = h_px + min(0, -shift_y)
        if sx1 > sx0 and sy1 > sy0:
            m_shift[sy0:sy1, sx0:sx1] = m_f[dy0:dy1, dx0:dx1]
        shadow = cv2.GaussianBlur(m_shift, (11, 11), 3.0)
        bg_idx = ~mask
        factor = 1.0 - shadow[bg_idx] * (0.58 if bg_dark else 0.34)
        out[bg_idx] = np.clip(bg_rgb.astype(np.float32)[None, :] * factor[:, None], 0, 255).astype(np.uint8)

    return out


def render_view_painter(
    verts_internal: np.ndarray,
    faces: np.ndarray,
    canvas_w: int,
    canvas_h: int,
    yaw_deg: float = 0.0,
    pitch_deg: float = 0.0,
    zoom_box: tuple[float, float, float, float] | None = None,
    bg_color: tuple[int, int, int] = (34, 36, 40),
    color_hex: str = "#E2DDD2",
) -> np.ndarray:
    """用纯 numpy + OpenCV 按画家算法光栅化真实 3D 三角网格并打双光源。"""
    v = verts_internal.copy()
    v -= 0.5 * (v.min(axis=0) + v.max(axis=0))

    yr = math.radians(yaw_deg)
    pr = math.radians(pitch_deg)
    ry = np.array(
        [[math.cos(yr), 0.0, math.sin(yr)], [0.0, 1.0, 0.0], [-math.sin(yr), 0.0, math.cos(yr)]],
        dtype=np.float64,
    )
    rx = np.array(
        [[1.0, 0.0, 0.0], [0.0, math.cos(pr), -math.sin(pr)], [0.0, math.sin(pr), math.cos(pr)]],
        dtype=np.float64,
    )
    vr = v @ (rx @ ry).T

    if zoom_box is not None:
        x0, x1, y0, y1 = zoom_box
        span_x = max(1e-6, x1 - x0)
        span_y = max(1e-6, y1 - y0)
        cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    else:
        mn = vr.min(axis=0)
        mx = vr.max(axis=0)
        span_x = max(1e-6, float(mx[0] - mn[0]))
        span_y = max(1e-6, float(mx[1] - mn[1]))
        cx, cy = 0.5 * float(mn[0] + mx[0]), 0.5 * float(mn[1] + mx[1])

    scale = min(canvas_w * 0.90 / span_x, canvas_h * 0.90 / span_y)
    sx = (vr[:, 0] - cx) * scale + canvas_w * 0.5
    sy = -(vr[:, 1] - cy) * scale + canvas_h * 0.5
    sz = vr[:, 2]

    tri_r = vr[faces]
    fn = np.cross(tri_r[:, 1] - tri_r[:, 0], tri_r[:, 2] - tri_r[:, 0])
    fn_u = fn / (np.linalg.norm(fn, axis=1, keepdims=True) + 1e-12)

    visible = fn_u[:, 2] > -0.05
    if zoom_box is not None:
        fx_c = vr[faces, 0].mean(axis=1)
        fy_c = vr[faces, 1].mean(axis=1)
        visible &= (np.abs(fx_c - cx) <= span_x * 0.65) & (np.abs(fy_c - cy) <= span_y * 0.65)

    vis_idx = np.where(visible)[0]
    draw_idx = vis_idx[np.argsort(sz[faces[vis_idx]].mean(axis=1))]

    l1 = np.array([0.45, 0.55, 0.70], dtype=np.float64); l1 /= np.linalg.norm(l1)
    l2 = np.array([-0.65, -0.25, 0.55], dtype=np.float64); l2 /= np.linalg.norm(l2)
    h1 = l1 + np.array([0.0, 0.0, 1.0]); h1 /= np.linalg.norm(h1)

    n_vis = fn_u[draw_idx]
    diff1 = np.clip(n_vis @ l1, 0.0, 1.0)
    diff2 = np.clip(n_vis @ l2, 0.0, 1.0)
    spec = np.power(np.clip(n_vis @ h1, 0.0, 1.0), 22.0) * 0.22

    r_b, g_b, b_b = parse_hex_color(color_hex)
    base_rgb = np.array([r_b * 255.0, g_b * 255.0, b_b * 255.0], dtype=np.float64)
    shade = 0.20 + 0.68 * diff1 + 0.20 * diff2
    rgb = np.clip(base_rgb[None, :] * shade[:, None] + 255.0 * spec[:, None], 0, 255).astype(np.uint8)
    bgr = rgb[:, ::-1]

    polys = np.stack(
        [
            np.round(sx[faces[draw_idx]] * 4.0).astype(np.int32),
            np.round(sy[faces[draw_idx]] * 4.0).astype(np.int32),
        ],
        axis=-1,
    )
    img = np.full((canvas_h, canvas_w, 3), bg_color, dtype=np.uint8)
    for i in range(len(draw_idx)):
        cv2.fillConvexPoly(
            img,
            polys[i],
            (int(bgr[i, 0]), int(bgr[i, 1]), int(bgr[i, 2])),
            lineType=cv2.LINE_AA,
            shift=2,
        )
    return img


def render_preview_sheet_image(
    verts_internal: np.ndarray,
    faces: np.ndarray,
    info_line: str,
    stats_line: str,
    color_hex: str = DEFAULT_COLOR_HEX,
) -> np.ndarray:
    """在内存中渲染三合一多视角成品预览图（返回 RGB uint8，使用 Pillow 绘制标题支持中文文件名）。"""
    sheet = np.full((960, 1600, 3), (26, 28, 32), dtype=np.uint8)
    sheet[70:450, 30:1570] = render_view_painter(
        verts_internal, faces, 1540, 380, yaw_deg=0.0, pitch_deg=0.0, color_hex=color_hex
    )
    sheet[490:930, 30:790] = render_view_painter(
        verts_internal, faces, 760, 440, yaw_deg=26.0, pitch_deg=-18.0, color_hex=color_hex
    )
    span = verts_internal.max(axis=0) - verts_internal.min(axis=0)
    zoom_w = min(span[0] * 0.34, span[1] * 1.9)
    zoom_h = zoom_w * (440.0 / 760.0)
    sheet[490:930, 810:1570] = render_view_painter(
        verts_internal,
        faces,
        760,
        440,
        yaw_deg=8.0,
        pitch_deg=-6.0,
        zoom_box=(-zoom_w * 0.5, zoom_w * 0.5, -zoom_h * 0.5, zoom_h * 0.5),
        color_hex=color_hex,
    )

    rgb = cv2.cvtColor(sheet, cv2.COLOR_BGR2RGB)
    try:
        from PIL import Image, ImageDraw, ImageFont

        pil_img = Image.fromarray(rgb)
        draw = ImageDraw.Draw(pil_img)

        def _load_f(paths: list[str], sz: int):
            for fp in paths:
                if Path(fp).exists():
                    return ImageFont.truetype(fp, sz)
            return ImageFont.load_default()

        title_fonts = [
            r"C:\Windows\Fonts\msyhbd.ttc",
            r"C:\Windows\Fonts\msyh.ttc",
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/STHeiti Medium.ttc",
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        ]
        body_fonts = [
            r"C:\Windows\Fonts\msyh.ttc",
            r"C:\Windows\Fonts\simhei.ttf",
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "/System/Library/Fonts/STHeiti Light.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        ]
        f_title = _load_f(title_fonts, 24)
        f_sub = _load_f(body_fonts, 16)
        f_tag = _load_f(body_fonts, 17)

        draw.text((32, 12), info_line, font=f_title, fill=(244, 246, 250))
        draw.text((32, 44), stats_line, font=f_sub, fill=(170, 180, 196))
        draw.text((44, 80), "FRONT VIEW (0 deg)", font=f_tag, fill=(210, 215, 224))
        draw.text((44, 500), "3/4 PERSPECTIVE VIEW (yaw 26, pitch -18)", font=f_tag, fill=(210, 215, 224))
        draw.text((824, 500), "CENTER DETAIL CLOSE-UP", font=f_tag, fill=(210, 215, 224))
        return np.asarray(pil_img, dtype=np.uint8)
    except Exception:
        font = cv2.FONT_HERSHEY_SIMPLEX
        safe_info = info_line if info_line.isascii() else "relief_model.glb"
        cv2.putText(sheet, safe_info, (32, 34), font, 0.72, (235, 238, 244), 2, cv2.LINE_AA)
        cv2.putText(sheet, stats_line, (32, 58), font, 0.52, (165, 175, 190), 1, cv2.LINE_AA)
        cv2.putText(sheet, "FRONT VIEW (0 deg)", (44, 96), font, 0.54, (205, 210, 220), 1, cv2.LINE_AA)
        cv2.putText(sheet, "3/4 PERSPECTIVE VIEW (yaw 26, pitch -18)", (44, 516), font, 0.54, (205, 210, 220), 1, cv2.LINE_AA)
        cv2.putText(sheet, "CENTER DETAIL CLOSE-UP", (824, 516), font, 0.54, (205, 210, 220), 1, cv2.LINE_AA)
        return cv2.cvtColor(sheet, cv2.COLOR_BGR2RGB)


def render_preview_sheet(
    out_path: Path,
    verts_internal: np.ndarray,
    faces: np.ndarray,
    info_line: str,
    stats_line: str,
    color_hex: str = "#F0EFEA",
) -> None:
    """生成三合一多视角成品预览图并保存到磁盘。"""
    rgb = render_preview_sheet_image(verts_internal, faces, info_line, stats_line, color_hex=color_hex)
    write_png_unicode(out_path, cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))


def convert_single_image(img_path: Path, args: argparse.Namespace, log_cb=None) -> dict:
    """执行单张灰度图到酷家乐 GLB 浮雕模型的完整转换流程（支持 log_cb 回调，无需篡改全局 stdout）。"""
    def _log(msg: str) -> None:
        if log_cb is not None:
            log_cb(msg + "\n")
        else:
            print(msg)

    t0 = time.perf_counter()
    _log(f"\n[开始] 处理灰度图：{img_path}")

    gray = read_grayscale_image(img_path)
    prep = preprocess_heightmap(
        gray,
        invert=getattr(args, "invert", False),
        auto_crop=not getattr(args, "no_auto_crop", False),
        keep_bg=getattr(args, "keep_bg", False),
        bg_threshold=getattr(args, "bg_threshold", 2),
        min_component_area=getattr(args, "min_component_area", 25),
        gamma=getattr(args, "gamma", 1.0),
        smooth_sigma=getattr(args, "smooth_sigma", 0.7),
        max_grid=getattr(args, "max_grid", 1600),
        seamless_x=getattr(args, "seamless_x", False),
        mask_edits=getattr(args, "mask_edits", None),
    )

    orig_w, orig_h = prep["orig_size"]
    crop_w, crop_h = prep["cropped_size"]
    grid_w, grid_h = prep["grid_size"]
    fg_ratio = prep["fg_ratio"]
    if fg_ratio < 0.1:
        raise ValueError(
            f"抠形后前景像素过少（{fg_ratio:.2f}%），请检查抠图阈值、黑白反相或勾选保留底板"
        )

    _log(f"  原图：{orig_w} x {orig_h} -> 裁切后：{crop_w} x {crop_h} -> 采样：{grid_w} x {grid_h}")
    flags = []
    flags.append("保留底板" if args.keep_bg else f"抠黑底(前景 {fg_ratio:.1f}%)")
    if getattr(args, "invert", False):
        flags.append("黑白反相")
    if getattr(args, "seamless_x", False):
        flags.append("左右无缝")
    if abs(getattr(args, "gamma", 1.0) - 1.0) > 1e-3:
        flags.append(f"Gamma={args.gamma:.2f}")
    _log(f"  预处理：{' | '.join(flags)}")

    ascii_only = bool(getattr(args, "ascii_name", False))
    raw_stem = args.name if args.name else img_path.stem
    model_name = make_safe_output_name(raw_stem, ascii_only=ascii_only)
    ascii_name = make_safe_ascii_name(raw_stem)
    out_dir = Path(args.out) if args.out else (img_path.parent / "output" / model_name)
    out_dir.mkdir(parents=True, exist_ok=True)

    target_h = getattr(args, "height", None)
    actual_h_mm = float(target_h) if (target_h and target_h > 0) else (float(args.width) * crop_h / max(1.0, float(crop_w)))

    # 可选独立导出 OpenGL 法线贴图
    normal_path = None
    if getattr(args, "normal_map", False):
        nm_src = cv2.GaussianBlur(prep["cropped_gray"], (3, 3), 0.5) if args.smooth_sigma > 0 else prep["cropped_gray"]
        nm_bgr = generate_normal_map(
            nm_src,
            width_mm=args.width,
            height_mm=actual_h_mm,
            depth_mm=max(0.0, args.depth - args.base_mm),
            convention="opengl",
        )
        normal_path = out_dir / f"{model_name}_normal.png"
        write_png_unicode(normal_path, nm_bgr)
        _log(f"  已导出独立法线贴图：{normal_path.name}")

    # 构建封闭水密网格
    t_mesh = time.perf_counter()
    raw_verts, raw_faces, actual_h_mm = build_watertight_relief_mesh(
        prep["smoothed_h"],
        prep["cell_mask"],
        width_mm=args.width,
        height_mm=target_h,
        depth_mm=args.depth,
        base_mm=args.base_mm,
        contour_smooth_iters=args.contour_smooth,
    )
    _log(
        f"  原始封闭网格：{len(raw_verts):,} 顶点 / {len(raw_faces):,} 三角面"
        f"（耗时 {time.perf_counter() - t_mesh:.2f}s）"
    )

    # QEM 自适应减面
    t_simp = time.perf_counter()
    verts_int, faces, stats = simplify_and_clean(
        raw_verts, raw_faces, target_faces=args.faces, agg=args.agg
    )
    _log(
        f"  自适应减面完成：{stats['final_verts']:,} 顶点 / {stats['final_faces']:,} 三角面"
        f" | 水密={stats['is_watertight']} | 绕向一致={stats['is_winding_consistent']}"
        f" | 体积={stats['volume_cm3']:.1f} cm³（耗时 {time.perf_counter() - t_simp:.2f}s）"
    )

    # 先按原始未平移/未收缩网格包围盒 [-width/2, +width/2] x [0, actual_h_mm] 计算 UV，确保与法线图集精确对齐
    uvs = compute_physical_uv(verts_int[:, [0, 1]], width_mm=args.width, height_mm=actual_h_mm)
    uv_scale = max(float(args.width), float(actual_h_mm), 1e-6)
    uv_v_top = float(actual_h_mm) / uv_scale

    verts_out, _ = align_coordinate_system(verts_int, up=args.up)

    t_norm = time.perf_counter()
    normals, face_norm_idx = compute_crease_normals(verts_out, faces, crease_deg=args.crease_deg)
    _log(
        f"  折痕平滑法线：{len(normals):,} 条（分界角 {args.crease_deg:.0f}°，耗时 {time.perf_counter() - t_norm:.2f}s）"
    )

    # 可选内嵌高频残差 glTF 法线贴图（仅补微细节，避免重复叠加宏观大斜坡）
    normal_png_bytes = None
    embed_normal = bool(getattr(args, "embed_normal", False))
    if embed_normal:
        atlas_sz = int(getattr(args, "normal_size", 1024))
        atlas_bgr = build_square_gltf_normal_atlas(
            prep["smoothed_h"],
            width_mm=args.width,
            height_mm=actual_h_mm,
            depth_mm=args.depth,
            base_mm=args.base_mm,
            atlas_size=atlas_sz,
            cell_mask=prep["cell_mask"],
            target_faces=args.faces,
        )
        normal_png_bytes = encode_png_bytes(atlas_bgr)
        _log(f"  已准备内嵌残差法线贴图：{atlas_sz}x{atlas_sz}（{len(normal_png_bytes) / 1024:.1f} KB）")

    color_hex = getattr(args, "color", DEFAULT_COLOR_HEX)
    roughness = float(getattr(args, "roughness", DEFAULT_ROUGHNESS))
    metallic = float(getattr(args, "metallic", DEFAULT_METALLIC))

    glb_path = out_dir / f"{model_name}.glb"
    glb_verts, glb_tris = export_glb(
        glb_path,
        verts_out,
        uvs,
        normals,
        faces,
        face_norm_idx,
        glb_unit=args.glb_unit,
        color_hex=color_hex,
        roughness=roughness,
        metallic=metallic,
        normal_png_bytes=normal_png_bytes,
        up=args.up,
        uv_v_top=uv_v_top,
    )
    bbox = verts_out.max(axis=0) - verts_out.min(axis=0)
    glb_mb = glb_path.stat().st_size / (1024 * 1024)
    _log(f"  导出尺寸：{bbox[0]:.1f} x {actual_h_mm:.1f} x {bbox[2]:.1f} mm（{args.up.upper()}-Up）")
    _log(
        f"  材质：{color_hex} | 粗糙度={roughness:.2f} | 金属度={metallic:.2f}"
        f" | 内嵌残差法线={'是' if embed_normal else '否'}"
    )
    _log(
        f"  已生成酷家乐 GLB：{glb_path}（{glb_mb:.2f} MB | 单位：{args.glb_unit}"
        f" | 顶点：{glb_verts:,} | 三角面：{glb_tris:,}）"
    )

    if getattr(args, "export_obj", False):
        _, _, zip_path = export_obj_mtl_zip(
            out_dir, ascii_name, verts_out, uvs, normals, faces, face_norm_idx, color_hex=color_hex
        )
        _log(f"  已额外生成 OBJ 压缩包：{zip_path}（{zip_path.stat().st_size / (1024 * 1024):.2f} MB）")

    preview_path = None
    preview_rgb = None
    no_preview = bool(getattr(args, "no_preview", False))
    preview_in_memory = bool(getattr(args, "preview_in_memory", False))
    if (not no_preview) or preview_in_memory:
        t_prev = time.perf_counter()
        info_line = f"{model_name}.glb  |  {bbox[0]:.1f} x {actual_h_mm:.1f} x {args.depth:.1f} mm  ({args.up.upper()}-Up)"
        stats_line = (
            f"Faces: {stats['final_faces']:,}  |  Watertight: {stats['is_watertight']}  |  "
            f"Color: {color_hex}  |  GLB: {glb_mb:.2f} MB  |  Unit: {args.glb_unit}"
        )
        preview_rgb = render_preview_sheet_image(
            verts_int, faces, info_line, stats_line, color_hex=color_hex
        )
        if not no_preview:
            preview_path = out_dir / f"{model_name}_preview.png"
            write_png_unicode(preview_path, cv2.cvtColor(preview_rgb, cv2.COLOR_RGB2BGR))
            _log(f"  已生成预览图：{preview_path.name}（耗时 {time.perf_counter() - t_prev:.2f}s）")
        else:
            _log(f"  已渲染内存预览图（不写磁盘，耗时 {time.perf_counter() - t_prev:.2f}s）")

    _log(f"[完成] 总耗时 {time.perf_counter() - t0:.2f}s")
    return {
        "glb": glb_path,
        "preview": preview_path,
        "preview_rgb": preview_rgb,
        "normal": normal_path,
        "out_dir": out_dir,
        "name": model_name,
        "faces": int(glb_tris),
        "size_mb": float(glb_mb),
        "dims_mm": (float(bbox[0]), float(actual_h_mm), float(bbox[2])),
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="灰度图一键转酷家乐 3D 浮雕模型工具 v2.0（外墙专用专业版 / GLB 直传）"
    )
    parser.add_argument("input", help="灰度图文件路径，或包含多张灰度图的目录路径")
    parser.add_argument("--out", default=None, help="输出目录（默认输出到输入文件旁的 output/<name>）")
    parser.add_argument("--name", default=None, help="自定义英文/ASCII 文件名前缀（仅单文件模式生效）")
    parser.add_argument("--width", type=float, default=1200.0, help="模型宽度 mm（默认 1200）")
    parser.add_argument("--height", type=float, default=None, help="可选精确高度 mm（不填则按原图比例自动计算）")
    parser.add_argument("--depth", type=float, default=30.0, help="浮雕最大凸起厚度 mm（默认 30）")
    parser.add_argument("--base-mm", type=float, default=5.0, help="底板/包边厚度 mm（外墙防闪面建议 5~15，默认 5）")
    parser.add_argument("--faces", type=int, default=40000, help="自适应减面目标三角面数（默认 40000）")
    parser.add_argument("--max-grid", type=int, default=1600, help="减面前最大网格采样长边像素（默认 1600）")
    parser.add_argument("--keep-bg", action="store_true", help="保留完整矩形底板（默认自动抠除纯黑背景）")
    parser.add_argument("--no-auto-crop", action="store_true", help="关闭自动裁除四周多余边界")
    parser.add_argument("--seamless-x", action="store_true", help="左右无缝拼接模式（不裁左右边缘，适合外墙腰线）")
    parser.add_argument("--invert", action="store_true", help="黑白反相（适配白底黑花灰度图）")
    parser.add_argument("--gamma", type=float, default=1.0, help="浮雕饱满度曲线（<1 圆润饱满，>1 棱角锐利，默认 1.0）")
    parser.add_argument("--bg-threshold", type=int, default=2, help="抠图背景灰度阈值 0~255（默认 2）")
    parser.add_argument("--min-component-area", type=int, default=25, help="最小保留连通域像素数（默认 25）")
    parser.add_argument("--smooth-sigma", type=float, default=0.7, help="前景内部高斯平滑强度（默认 0.7）")
    parser.add_argument("--contour-smooth", type=int, default=4, help="抠形外轮廓 2D 平滑迭代次数（默认 4）")
    parser.add_argument("--crease-deg", type=float, default=60.0, help="平滑/硬边法线分界角（默认 60°）")
    parser.add_argument("--agg", type=float, default=5.0, help="减面激进度 0~10（默认 5.0）")
    parser.add_argument("--up", choices=["y", "z"], default="y", help="向上轴：y=酷家乐（默认），z=SU/Blender")
    parser.add_argument("--glb-unit", choices=["m", "mm"], default="m", help="GLB 单位：m=glTF 2.0 米制（默认），mm=毫米")
    parser.add_argument("--color", default="#F0EFEA", help="默认 PBR 材质颜色 HEX（默认 #F0EFEA 素白石膏）")
    parser.add_argument("--roughness", type=float, default=0.84, help="PBR 粗糙度 0.04~1.0（默认 0.84）")
    parser.add_argument("--metallic", type=float, default=0.0, help="PBR 金属度 0.0~1.0（默认 0.0）")
    parser.add_argument("--embed-normal", action="store_true", help="将高精法线贴图直接内嵌进 GLB（超轻远景高细节）")
    parser.add_argument("--normal-size", type=int, default=1024, help="内嵌法线贴图分辨率（默认 1024）")
    parser.add_argument("--export-obj", action="store_true", help="额外导出 .obj / .mtl / .zip")
    parser.add_argument("--normal-map", action="store_true", help="额外导出独立 OpenGL 法线贴图 PNG")
    parser.add_argument("--ascii-name", action="store_true", help="强制输出纯英文 ASCII 文件名（默认保留原图中文名）")
    parser.add_argument("--no-preview", action="store_true", help="跳过渲染成品多视角预览图")
    return parser


def main() -> int:
    parser = build_arg_parser()
    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"[错误] 输入路径不存在：{input_path}", file=sys.stderr)
        return 1

    if input_path.is_dir():
        files = sorted(
            p for p in input_path.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS
        )
        if not files:
            print(f"[错误] 目录内未找到支持的图片文件：{input_path}", file=sys.stderr)
            return 1
        print(f"批量模式：共发现 {len(files)} 张图片")
        backup_name = args.name
        args.name = None
        for f in files:
            convert_single_image(f, args)
        args.name = backup_name
    else:
        convert_single_image(input_path, args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
