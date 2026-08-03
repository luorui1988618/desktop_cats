# resize_images.py
import os
import sys
from PIL import Image

# ========== 默认配置 ==========
MODE = "simple"

# simple 模式参数
TARGET_WIDTH = 1500

# canvas 模式参数
CANVAS_WIDTH = 1500
CANVAS_HEIGHT = 1500
IMAGE_WIDTH = 1500      # 内容区宽度，小于等于画布宽
TOP_MARGIN = 0          # 顶部边距（正数：图片顶部距离画布顶部多远；负数：图片顶部在画布外裁剪）
# ============================

def main():
    if len(sys.argv) != 3:
        print("用法: python3 resize_images.py <宠物名> <动作名>")
        sys.exit(1)

    pet = sys.argv[1]
    action = sys.argv[2]

    # 从环境变量读取配置
    mode = os.getenv("RESIZE_MODE", MODE)
    target_width = int(os.getenv("SIMPLE_WIDTH", TARGET_WIDTH))
    canvas_width = int(os.getenv("CANVAS_WIDTH", CANVAS_WIDTH))
    canvas_height = int(os.getenv("CANVAS_HEIGHT", CANVAS_HEIGHT))
    image_width = int(os.getenv("IMAGE_WIDTH", IMAGE_WIDTH))
    top_margin = int(os.getenv("TOP_MARGIN", TOP_MARGIN))   # 新增顶部边距参数

    assets_root = os.getenv("ASSETS_ROOT", "assets")
    base = os.path.join(assets_root, pet, action)
    input_dir = os.path.join(base, "frames_output")
    output_dir = os.path.join(base, "action")
    os.makedirs(output_dir, exist_ok=True)

    for fname in sorted(os.listdir(input_dir)):
        if not fname.lower().endswith(('.png', '.jpg', '.jpeg', '.webp')):
            continue

        img = Image.open(os.path.join(input_dir, fname)).convert("RGBA")

        if mode == "simple":
            h = int(img.height * target_width / img.width)
            out = img.resize((target_width, h), Image.LANCZOS)

        elif mode == "canvas":
            new_h = int(img.height * image_width / img.width)
            resized = img.resize((image_width, new_h), Image.LANCZOS)
            out = Image.new("RGBA", (canvas_width, canvas_height), (0, 0, 0, 0))
            x = (canvas_width - image_width) // 2
            y = top_margin  # 直接使用顶部边距，可为负值（图片部分在画布外）
            out.paste(resized, (x, y), resized)

        out.save(os.path.join(output_dir, fname))

    print(f"✔ 已缩放输出 → {output_dir}")

if __name__ == "__main__":
    main()