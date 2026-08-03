import os
import sys
import math
from PIL import Image

# ========== 默认配置 ==========
DEFAULT_COLORS = [
    (122, 171, 120),   # 你的主背景色
    (90, 132, 90)       # 阴影
]
HARD_DISTANCE = 30        # 完全透明的距离
FEATHER_DISTANCE = 50     # 半透明过渡距离
GREEN_DOMINANT_RATIO = 1.1  # 绿色通道至少是红/蓝的1.1倍（启用绿色检查时的默认值）
# =============================

def parse_colors(env_str):
    """解析环境变量中的颜色字符串，格式：R,G,B; R,G,B"""
    colors = []
    for part in env_str.split(";"):
        part = part.strip()
        if not part:
            continue
        vals = [c.strip() for c in part.split(",")]
        if len(vals) == 3:
            try:
                r, g, b = [int(v) for v in vals]
                colors.append((r, g, b))
            except ValueError:
                pass
    return colors

def min_dist(r, g, b, target_colors):
    return min(math.sqrt((r - tr)**2 + (g - tg)**2 + (b - tb)**2)
               for tr, tg, tb in target_colors)

def main():
    if len(sys.argv) != 3:
        print("用法: python3 remove_bg_multicolor.py <宠物名> <动作名>")
        sys.exit(1)

    pet = sys.argv[1]
    action = sys.argv[2]

    # 从环境变量读取目标颜色
    env_colors = os.getenv("REMOVE_BG_COLORS", "")
    if env_colors:
        target_colors = parse_colors(env_colors)
        if not target_colors:
            target_colors = DEFAULT_COLORS
    else:
        target_colors = DEFAULT_COLORS

    # 羽化参数
    hard_dist = int(os.getenv("HARD_DISTANCE", HARD_DISTANCE))
    feather_dist = int(os.getenv("FEATHER_DISTANCE", FEATHER_DISTANCE))
    # 绿色主导比例（如果禁用绿色检查则不使用）
    green_ratio = float(os.getenv("GREEN_DOMINANT_RATIO", GREEN_DOMINANT_RATIO))
    # 是否禁用绿色主导检查（设置 DISABLE_GREEN_CHECK=1 即可去掉绿色限制）
    disable_green_check = os.getenv("DISABLE_GREEN_CHECK", "0") == "1"

    assets_root = os.getenv("ASSETS_ROOT", "assets")
    base = os.path.join(assets_root, pet, action)
    input_dir = os.path.join(base, "frames_input")
    output_dir = os.path.join(base, "frames_output")
    os.makedirs(output_dir, exist_ok=True)

    for fname in sorted(os.listdir(input_dir)):
        if not fname.lower().endswith(".png"):
            continue

        img = Image.open(os.path.join(input_dir, fname)).convert("RGBA")
        pixels = img.load()
        w, h = img.size

        for y in range(h):
            for x in range(w):
                r, g, b, a = pixels[x, y]
                if a == 0:
                    continue

                # 计算到目标颜色的最小距离
                d = min_dist(r, g, b, target_colors)

                # 绿色主导判断（仅在未禁用时使用）
                if disable_green_check:
                    green_dom = True
                else:
                    green_dom = (g > r * green_ratio) and (g > b * green_ratio)

                if d <= hard_dist and green_dom:
                    pixels[x, y] = (r, g, b, 0)
                elif d <= feather_dist and green_dom:
                    alpha = int(255 * (d - hard_dist) / (feather_dist - hard_dist))
                    pixels[x, y] = (r, g, b, alpha)

        img.save(os.path.join(output_dir, fname))

    print(f"✔ 羽化去背景完成（硬:{hard_dist}, 羽:{feather_dist}, 绿比:{green_ratio}, 禁用绿色检查:{disable_green_check}）→ {output_dir}")

if __name__ == "__main__":
    main()
