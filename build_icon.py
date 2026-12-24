# -*- coding: utf-8 -*-
"""生成应用图标 icon.ico（纯 Python，无第三方依赖）"""
import math
import os
import struct
import zlib

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.ico")

C1 = (99, 102, 241)    # 靛蓝
C2 = (139, 92, 246)    # 紫


def lerp(a, b, t):
    return a + (b - a) * t


def in_round_rect(x, y, r):
    """归一化坐标 (0..1)，圆角矩形内判定"""
    cx = min(max(x, r), 1 - r)
    cy = min(max(y, r), 1 - r)
    if r <= x <= 1 - r or r <= y <= 1 - r:
        return 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0
    dx, dy = x - cx, y - cy
    return (dx * dx + dy * dy) <= r * r


def power_coverage(x, y):
    """电源符号覆盖判定"""
    # 圆环
    cx, cy = 0.5, 0.535
    R, T = 0.246, 0.064
    dx, dy = x - cx, y - cy
    d = math.hypot(dx, dy)
    ang = math.degrees(math.atan2(-dy, dx)) % 360
    if abs(d - R) <= T / 2 and not (52 <= ang <= 128):
        return True
    # 竖线（圆角胶囊）
    x0, x1 = 0.5, 0.5
    y0, y1 = 0.215, 0.505
    hw = T / 2
    if y0 <= y <= y1:
        if abs(x - 0.5) <= hw:
            return True
    else:
        # 端头
        ey = y0 if y < y0 else y1
        if math.hypot(x - 0.5, y - ey) <= hw:
            return True
    return False


def render(size, ss=4):
    rows = []
    r = 0.235
    for py in range(size):
        row = bytearray()
        for px in range(size):
            acc_r = acc_g = acc_b = acc_a = 0.0
            for sy in range(ss):
                for sx in range(ss):
                    x = (px + (sx + 0.5) / ss) / size
                    y = (py + (sy + 0.5) / ss) / size
                    if not in_round_rect(x, y, r):
                        continue
                    t = min(1.0, max(0.0, (y * 0.78 + x * 0.22)))
                    cr = lerp(C1[0], C2[0], t)
                    cg = lerp(C1[1], C2[1], t)
                    cb = lerp(C1[2], C2[2], t)
                    # 顶部柔光
                    glow = max(0.0, 1.0 - y / 0.75) ** 2 * 0.20
                    cr = lerp(cr, 255, glow)
                    cg = lerp(cg, 255, glow)
                    cb = lerp(cb, 255, glow)
                    if power_coverage(x, y):
                        cr = cg = cb = 255.0
                    acc_r += cr
                    acc_g += cg
                    acc_b += cb
                    acc_a += 1.0
            n = ss * ss
            a = acc_a / n
            if a <= 0:
                row += b"\x00\x00\x00\x00"
            else:
                row += bytes((int(acc_r / acc_a + 0.5) & 255,
                              int(acc_g / acc_a + 0.5) & 255,
                              int(acc_b / acc_a + 0.5) & 255,
                              int(a * 255 + 0.5)))
        rows.append(bytes(row))
    return rows


def png(size):
    rows = render(size)
    raw = b"".join(b"\x00" + r for r in rows)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def main():
    sizes = [256, 128, 64, 48, 32, 16]
    blobs = [png(s) for s in sizes]
    n = len(blobs)
    header = struct.pack("<HHH", 0, 1, n)
    offset = 6 + 16 * n
    entries = b""
    for s, b in zip(sizes, blobs):
        entries += struct.pack("<BBBBHHII",
                               0 if s >= 256 else s,
                               0 if s >= 256 else s,
                               0, 0, 1, 32, len(b), offset)
        offset += len(b)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "wb") as f:
        f.write(header + entries + b"".join(blobs))
    print("已生成", OUT, os.path.getsize(OUT), "bytes")


if __name__ == "__main__":
    main()
