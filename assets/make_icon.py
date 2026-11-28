# -*- coding: utf-8 -*-
"""
生成 assets/icon.ico（仓库里不放二进制，图标用脚本现画）。

用法：
    python assets/make_icon.py

画的是深寻的深蓝底 + 白色鲸尾 + 两侧 `<` `>`，和程序里用的是同一套配色。
"""
import os
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "icon.ico")
SIZE = 256


def draw(size: int = SIZE) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 深蓝圆角底盘
    pad = int(size * 0.06)
    d.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=int(size * 0.22),
        fill=(16, 32, 63, 255),
    )
    # 光环
    d.rounded_rectangle(
        [pad + 3, pad + 3, size - pad - 3, size - pad - 3],
        radius=int(size * 0.21),
        outline=(77, 107, 254, 255),
        width=max(2, size // 64),
    )

    # 鲸尾（两笔贝塞尔近似成多段折线）
    tail = [(0.36, 0.60), (0.44, 0.40), (0.58, 0.34), (0.70, 0.42),
            (0.62, 0.52), (0.48, 0.56), (0.40, 0.70), (0.34, 0.66)]
    pts = [(x * size, y * size) for x, y in tail]
    d.line(pts, fill=(232, 238, 252, 255), width=max(3, size // 20), joint="curve")

    # 两侧尖括号
    w = max(3, size // 26)
    d.line([(0.26 * size, 0.44 * size), (0.20 * size, 0.50 * size)], fill=(159, 180, 255, 255), width=w)
    d.line([(0.20 * size, 0.50 * size), (0.26 * size, 0.56 * size)], fill=(159, 180, 255, 255), width=w)
    d.line([(0.74 * size, 0.44 * size), (0.80 * size, 0.50 * size)], fill=(159, 180, 255, 255), width=w)
    d.line([(0.80 * size, 0.50 * size), (0.74 * size, 0.56 * size)], fill=(159, 180, 255, 255), width=w)

    # 数据节点
    for x, y in ((0.26, 0.34), (0.74, 0.34), (0.50, 0.74)):
        r = size * 0.025
        d.ellipse([x * size - r, y * size - r, x * size + r, y * size + r],
                  fill=(159, 180, 255, 255))
    return img


def main() -> None:
    img = draw()
    img.save(OUT, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("已生成：", OUT)


if __name__ == "__main__":
    main()
