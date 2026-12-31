# -*- coding: utf-8 -*-
"""把手写签名照片抠成透明 PNG（黑笔迹、无灰底），供导出文件左上角盖章。

用法：
    python tools/make_signatures.py [源图1 源图2 ...]

不传参数时读取项目内 assets/signature_raw_*.jpg，输出到 assets/signature_1.png / signature_2.png。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"


def extract(path: Path, out: Path) -> None:
    im = Image.open(path).convert("RGB")
    g = np.asarray(im.convert("L").filter(ImageFilter.GaussianBlur(0.6)), dtype=np.float32)

    # 背景亮度取高分位（照片灰底占多数），笔迹暗部取低分位
    bg = float(np.percentile(g, 85))
    fg = float(np.percentile(g, 2))
    span = max(bg - fg, 40.0)

    # 软 alpha：保留笔迹抗锯齿边缘，抑制浅灰底噪
    alpha = np.clip((bg - g) / span * 255.0, 0, 255)
    alpha[alpha < 55] = 0
    alpha = np.clip((alpha - 55) / (255 - 55) * 255.0, 0, 255).astype(np.uint8)

    # 去掉纸面斑点/噪点：只保留面积够大的连通笔迹（三个字可各自独立）
    lab, _ = ndimage.label(alpha > 55)
    sizes = np.bincount(lab.ravel())
    sizes[0] = 0
    if sizes.size > 1:
        keep = sizes >= 300      # 纸面斑点 < 300 px；笔画最小连通域 > 350 px
        alpha[~keep[lab]] = 0

    rgba = np.zeros((*g.shape, 4), dtype=np.uint8)
    rgba[..., :3] = 0          # 纯黑墨迹
    rgba[..., 3] = alpha
    sig = Image.fromarray(rgba, "RGBA")

    bbox = sig.getbbox()
    if bbox is None:
        raise RuntimeError(f"未检测到笔迹：{path}")
    pad = int(max(bbox[2] - bbox[0], bbox[3] - bbox[1]) * 0.04)
    bbox = (max(0, bbox[0] - pad), max(0, bbox[1] - pad),
            min(sig.width, bbox[2] + pad), min(sig.height, bbox[3] + pad))
    sig = sig.crop(bbox)
    out.parent.mkdir(parents=True, exist_ok=True)
    sig.save(out)
    print(f"{path.name} -> {out.name}  {sig.size} (alpha bbox {bbox})")


def main() -> None:
    srcs = [Path(p) for p in sys.argv[1:]] or sorted(ASSETS.glob("signature_raw_*.jpg"))
    if not srcs:
        raise SystemExit("未找到源图：请把两张签名照片放到 assets/signature_raw_*.jpg 或传路径参数")
    for i, src in enumerate(srcs, 1):
        extract(src, ASSETS / f"signature_{i}.png")


if __name__ == "__main__":
    main()
