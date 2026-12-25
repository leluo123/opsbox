# -*- coding: utf-8 -*-
"""生成 opsbox.ico（深色圆角方块 + 绿色 >_ 提示符）"""
from PIL import Image, ImageDraw

BASE = 256
img = Image.new("RGBA", (BASE, BASE), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# 圆角背景
d.rounded_rectangle([8, 8, BASE - 8, BASE - 8], radius=44, fill=(22, 27, 34, 255))
d.rounded_rectangle([8, 8, BASE - 8, BASE - 8], radius=44, outline=(48, 161, 78, 255), width=6)

green = (80, 220, 120, 255)
# ">" 箭头
d.line([(52, 78), (120, 128), (52, 178)], fill=green, width=22, joint="curve")
# "_" 下划线
d.rounded_rectangle([132, 166, 210, 184], radius=8, fill=(220, 230, 240, 255))
# 扫描点（右上）
d.ellipse([176, 56, 208, 88], fill=(255, 196, 0, 255))
d.arc([160, 40, 224, 104], start=-60, end=60, fill=(255, 196, 0, 200), width=6)

img.save("opsbox.ico", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
print("opsbox.ico 生成完成")
