"""纯标准库生成应用图标 app.ico（PNG 压缩 ICO，兼容 Windows 10/11）。"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + tag + data +
            struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def _make_png(size: int) -> bytes:
    rows = bytearray()
    cx = cy = size / 2.0
    radius = size * 0.44
    for y in range(size):
        rows.append(0)  # filter type 0
        for x in range(size):
            dx, dy = x - cx, y - cy
            dist = math.hypot(dx, dy)
            # 圆角方形背景（深蓝黑渐变）
            ax, ay = abs(dx), abs(dy)
            half = size * 0.46
            corner = size * 0.14
            qx, qy = max(0.0, ax - (half - corner)), max(0.0, ay - (half - corner))
            inside = ax <= half and ay <= half and math.hypot(qx, qy) <= corner
            if not inside:
                rows.extend((0, 0, 0, 0))
                continue
            t = (x + y) / (2.0 * size)
            r = int(7 + 8 * t)
            g = int(15 + 22 * t)
            b = int(32 + 38 * t)
            a = 255
            # 外圈科技蓝描边
            if abs(dist - radius * 0.92) < size * 0.018:
                r, g, b = 56, 189, 248
            # 内部六边形节点轮廓
            hex_r = size * 0.30
            angle = math.atan2(dy, dx)
            sector = math.pi / 3
            local = abs(((angle + sector / 2) % sector) - sector / 2)
            hex_dist = hex_r * math.cos(sector / 2) / math.cos(local)
            if abs(dist - hex_dist) < size * 0.022:
                r, g, b = 34, 211, 238
            # 中心节点与三条辐射线
            if dist < size * 0.085:
                r, g, b = 56, 189, 248
            elif dist < hex_dist and dist > size * 0.10:
                for k in range(3):
                    a_line = -math.pi / 2 + k * 2 * math.pi / 3
                    perp = abs(dx * math.sin(a_line) - dy * math.cos(a_line))
                    along = dx * math.cos(a_line) + dy * math.sin(a_line)
                    if perp < size * 0.014 and 0 < along < hex_dist * 0.92:
                        r, g, b = 125, 211, 252
                        break
            rows.extend((r, g, b, a))
    raw = bytes(rows)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) +
            _png_chunk(b"IDAT", zlib.compress(raw, 9)) + _png_chunk(b"IEND", b""))


def build_ico(dest: Path) -> Path:
    sizes = [16, 32, 48, 64, 128, 256]
    images = [(s, _make_png(s)) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = bytearray()
    for size, data in images:
        dim = 0 if size == 256 else size
        entries.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(header + bytes(entries) + b"".join(d for _, d in images))
    return dest


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "resources" / "icons" / "app.ico"
    print("ICON:", build_ico(out), out.stat().st_size, "bytes")
