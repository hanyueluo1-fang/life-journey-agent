from PIL import Image, ImageDraw, ImageFont
import os

# 500 x 400, 5:4 比例（微信分享卡片推荐尺寸）
WIDTH, HEIGHT = 500, 400
BG_COLOR = (255, 245, 247)       # 浅粉背景
PRIMARY = (236, 112, 146)        # 主色粉红
ACCENT = (255, 183, 197)         # 浅装饰色
TEXT_DARK = (51, 51, 51)         # 深灰文字

img = Image.new('RGB', (WIDTH, HEIGHT), BG_COLOR)
draw = ImageDraw.Draw(img)

# 顶部装饰条
draw.rectangle([0, 0, WIDTH, 8], fill=PRIMARY)

# 底部装饰半圆
draw.ellipse([-60, HEIGHT - 120, 140, HEIGHT + 80], fill=ACCENT)
draw.ellipse([WIDTH - 140, HEIGHT - 120, WIDTH + 60, HEIGHT + 80], fill=ACCENT)

# 中间圆角卡片背景
card_margin = 40
card = [
    card_margin,
    card_margin + 20,
    WIDTH - card_margin,
    HEIGHT - card_margin - 20
]
draw.rounded_rectangle(card, radius=24, fill=(255, 255, 255), outline=PRIMARY, width=2)

# 字体
font_dir = "C:/Windows/Fonts"
title_font = ImageFont.truetype(os.path.join(font_dir, "msyhbd.ttc"), 48)
sub_font = ImageFont.truetype(os.path.join(font_dir, "msyh.ttc"), 24)
small_font = ImageFont.truetype(os.path.join(font_dir, "msyh.ttc"), 18)

# 标题：居中
title = "姨妈记录"
bbox = draw.textbbox((0, 0), title, font=title_font)
title_w = bbox[2] - bbox[0]
draw.text(((WIDTH - title_w) / 2, 145), title, fill=PRIMARY, font=title_font)

# 副标题
subtitle = "记录经期 · 运动 · 身体状态"
bbox = draw.textbbox((0, 0), subtitle, font=sub_font)
sub_w = bbox[2] - bbox[0]
draw.text(((WIDTH - sub_w) / 2, 220), subtitle, fill=TEXT_DARK, font=sub_font)

# 底部小字
hint = "微信小程序"
bbox = draw.textbbox((0, 0), hint, font=small_font)
hint_w = bbox[2] - bbox[0]
draw.text(((WIDTH - hint_w) / 2, 300), hint, fill=(150, 150, 150), font=small_font)

out_path = "E:/2026baidu/yima-miniapp/yima-miniapp/images/share.png"
img.save(out_path, "PNG")
print(f"saved: {out_path}")
