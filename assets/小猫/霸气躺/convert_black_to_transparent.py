import os
from PIL import Image

input_dir = "frames_input"
output_dir = "frames_output"
os.makedirs(output_dir, exist_ok=True)

# 背景判定阈值：R, G, B 三个通道都要小于此值才视为背景
bg_threshold = 15  # 建议从 10~25 之间调整

for fname in sorted(os.listdir(input_dir)):
    if not fname.lower().endswith(".png"):
        continue

    img = Image.open(os.path.join(input_dir, fname)).convert("RGBA")
    pixels = img.load()
    w, h = img.size

    for y in range(h):
        for x in range(w):
            r, g, b, a = pixels[x, y]
            # 三个通道都小于阈值 → 认为是纯黑背景，设为完全透明
            if r < bg_threshold and g < bg_threshold and b < bg_threshold:
                pixels[x, y] = (r, g, b, 0)
            # 否则保留原样
            # （可选的羽化过渡：如果想更平滑，可以参考之前的羽化代码，
            #   但为了绝对安全，建议先只处理纯黑，再根据结果微调）

    img.save(os.path.join(output_dir, fname))

print("✔ 完成！")
