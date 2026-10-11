"""电子衣柜 · 照片统一规格（2026-10-11）。

**统一规格**：所有上传到衣柜的照片自动处理成「正方形白底、边长可配
（默认 800px）」的 JPEG —— 等比缩到边长 ≤ size，居中贴到 size×size 白底画布。
衣橱列表 / 搭配陈列框从此比例一致，缩略图不再忽高忽低。

**轻量抠图**（Pillow 方案，用户 2026-10-11 拍板）：
边缘泛洪（flood fill from borders）—— 从图片四边出发，把与「边界平均色」
相近的连通像素抠成透明，再合成回白底。适合**纯色 / 白底**拍摄的衣服照；
复杂实景背景抠不干净时会自动放弃（保主体优先）。

🚨 性能护栏：纯 Python 的 BFS 跑不动 4000×3000 的原图 —— 掩膜在**最长边
256px 的缩小图**上计算（几万像素，毫秒级），再双线性上采样回原尺寸。
边缘因此略柔，但缩略图场景完全够用；这是「轻量方案」的刻意取舍。

🚨 本文件是**纯函数层**：不 import repos、不碰附件表 —— 读写附件与落存储
是 ``services/photos.py`` 的事，这里只做「字节进、字节出」。
"""
from __future__ import annotations

import io
import logging
from collections import deque

from PIL import Image, ImageChops, ImageOps

log = logging.getLogger("ledger.wardrobe.images")

#: 抠图掩膜计算用的缩小图最长边（纯 Python BFS 的速度护栏）
_MASK_MAX_SIDE = 256
#: 背景色容差（每通道 0-255）。宽松一点：手机拍的「白底」很少是真白。
_COLOR_TOL = 30
#: 抠到的背景占全图比例超过该值 ⇒ 整图几乎一色，硬抠会把主体全擦掉，放弃抠图
_MAX_BG_RATIO = 0.92
#: 抠到的背景占比低于该值 ⇒ 基本没抠到东西（背景色差太大），放弃抠图
_MIN_BG_RATIO = 0.01
#: 输出 JPEG 质量
_JPEG_QUALITY = 88


def normalize_image(content: bytes, *, size: int = 800, matting: bool = True) -> bytes:
    """把任意照片规格化为「size×size 正方形白底 JPEG」，返回处理后的字节流。

    - ``size``：画布边长（px），来自衣柜设置（``wardrobe_photo_size``）。
    - ``matting``：是否先做边缘泛洪抠图（``wardrobe_photo_matting``）。
      抠图失败**绝不抛错** —— 退回不抠图的路径，照片照样能用。

    处理顺序：EXIF 转正 → （抠图）→ 等比 contain 缩放 → 居中贴白底 → JPEG。
    """
    img = Image.open(io.BytesIO(content))
    img = ImageOps.exif_transpose(img) or img
    img = img.convert("RGBA")

    if matting:
        try:
            img = _cutout(img)
        except Exception as exc:                      # noqa: BLE001
            # 抠图是增强不是门槛：任何意外都退回原图继续走统一尺寸
            log.warning("衣柜照片抠图失败，退回原图处理：%s", type(exc).__name__)

    size = max(64, int(size))
    fitted = ImageOps.contain(img, (size, size))
    canvas = Image.new("RGB", (size, size), (255, 255, 255))
    canvas.paste(
        fitted,
        ((size - fitted.width) // 2, (size - fitted.height) // 2),
        fitted,   # RGBA 的 alpha 当粘贴掩膜 —— 抠掉的像素露出白底
    )
    buf = io.BytesIO()
    canvas.save(buf, "JPEG", quality=_JPEG_QUALITY, optimize=True)
    return buf.getvalue()


def _cutout(img: Image.Image) -> Image.Image:
    """边缘泛洪抠图：连通背景 → 透明（返回 RGBA，抠不掉就原样返回）。"""
    w, h = img.size
    scale = max(w, h) / _MASK_MAX_SIDE
    if scale > 1:
        small = img.resize(
            (max(1, round(w / scale)), max(1, round(h / scale))), Image.BILINEAR
        )
    else:
        small = img
    sw, sh = small.size
    px = small.load()

    # 背景参考色 = 四条边的平均色（手机白底拍摄通常四边都是背景）
    border: list[tuple[int, int, int]] = []
    for x in range(sw):
        border.append(px[x, 0][:3])
        border.append(px[x, sh - 1][:3])
    for y in range(sh):
        border.append(px[0, y][:3])
        border.append(px[sw - 1, y][:3])
    ref = tuple(sum(c[i] for c in border) // len(border) for i in range(3))

    def is_bg(p) -> bool:
        return (
            abs(p[0] - ref[0]) <= _COLOR_TOL
            and abs(p[1] - ref[1]) <= _COLOR_TOL
            and abs(p[2] - ref[2]) <= _COLOR_TOL
        )

    # BFS：从四边的背景像素出发，只吃「与边界色相近的连通区域」——
    # 衣物内部的同色像素（白衬衫在白底上）不会被误抠。
    visited = bytearray(sw * sh)
    q: deque[tuple[int, int]] = deque()
    for x in range(sw):
        for y in (0, sh - 1):
            i = y * sw + x
            if not visited[i] and is_bg(px[x, y]):
                visited[i] = 1
                q.append((x, y))
    for y in range(sh):
        for x in (0, sw - 1):
            i = y * sw + x
            if not visited[i] and is_bg(px[x, y]):
                visited[i] = 1
                q.append((x, y))
    while q:
        x, y = q.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < sw and 0 <= ny < sh:
                i = ny * sw + nx
                if not visited[i] and is_bg(px[nx, ny]):
                    visited[i] = 1
                    q.append((nx, ny))

    bg_ratio = sum(visited) / (sw * sh)
    if bg_ratio > _MAX_BG_RATIO or bg_ratio < _MIN_BG_RATIO:
        # 整图一色 / 完全没抠到：宁可保留背景也不把主体擦掉
        return img

    # visited=1 的位置是背景 ⇒ 掩膜上 0（透明），主体 255（保留）。
    # 双线性上采样让边缘柔化，贴回白底后不会出现锯齿黑边。
    mask_bytes = bytes(0 if v else 255 for v in visited)
    mask = Image.frombytes("L", (sw, sh), mask_bytes).resize((w, h), Image.BILINEAR)
    # 与原图自带 alpha（透明 PNG）取更严者，避免把原本透明的区域又填回来
    alpha = ImageChops.darker(img.getchannel("A"), mask)
    out = img.copy()
    out.putalpha(alpha)
    return out
