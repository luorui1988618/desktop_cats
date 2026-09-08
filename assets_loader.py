# assets_loader.py
import os
import random
import json
import pygame
import pygame.freetype
from config import ASSETS_DIR, DEFAULT_CONFIG

_FONT_CACHE = None

import pygame.freetype

def get_chinese_freetype_font(size):
    """返回 pygame.freetype.Font，优先使用物理中文字体，带缓存"""
    if not hasattr(get_chinese_freetype_font, '_cache'):
        get_chinese_freetype_font._cache = {}
    if size in get_chinese_freetype_font._cache:
        return get_chinese_freetype_font._cache[size]

    # 已知可靠的字体路径（按优先级）
    font_paths = [
        "/Library/Fonts/Arial Unicode.ttf",          # 字符集最全
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
    ]
    for path in font_paths:
        if os.path.exists(path):
            font = pygame.freetype.Font(path, size=size)
            get_chinese_freetype_font._cache[size] = font
            return font

    # 回退到系统默认字体
    font = pygame.freetype.Font(None, size=size)
    get_chinese_freetype_font._cache[size] = font
    return font

def get_available_actions(pet_system_name):
    pet_dir = os.path.join(ASSETS_DIR, pet_system_name)
    if not os.path.isdir(pet_dir):
        return ['静默']
    actions = []
    EXCLUDE = {"photo.png", "persona.txt", "sequences.json", "sequence.txt", ".DS_Store", "sessions"}
    for d in os.listdir(pet_dir):
        action_dir = os.path.join(pet_dir, d)
        if os.path.isdir(action_dir) and not d.startswith('.') and d not in EXCLUDE:
            if os.path.isdir(os.path.join(action_dir, "action")):
                actions.append(d)
    if not actions:
        actions.append('静默')
    return sorted(actions)

def load_sequences(pet_system_name):
    seq_file = os.path.join(ASSETS_DIR, pet_system_name, "sequences.json")
    if os.path.exists(seq_file):
        try:
            with open(seq_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
                seqs = data.get("sequences", [])
                if seqs:
                    return seqs
        except Exception:
            pass
    old_seq_file = os.path.join(ASSETS_DIR, pet_system_name, "sequence.txt")
    if os.path.exists(old_seq_file):
        try:
            with open(old_seq_file, 'r', encoding='utf-8') as f:
                steps = []
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#"): continue
                    parts = line.split("*")
                    if len(parts) == 2:
                        action = parts[0].strip()
                        try:
                            count = int(parts[1].strip())
                            if count >= 0:
                                steps.append((action, count))
                        except Exception as e:
                            print(f"[WARN] 动作序列行解析跳过: {line!r} ({e})")
                if steps:
                    default_seq = {"name": "默认", "steps": steps}
                    save_sequences(pet_system_name, [default_seq])
                    return [default_seq]
        except Exception as e:
            print(f"[WARN] 动作序列文件读取失败，使用默认序列: {e}")
    default_steps = [("小狗睡觉", 10), ("小狗起床", 1), ("小狗站立", 0)]
    default_seq = {"name": "默认", "steps": default_steps}
    save_sequences(pet_system_name, [default_seq])
    return [default_seq]

def save_sequences(pet_system_name, sequences):
    path = os.path.join(ASSETS_DIR, pet_system_name, "sequences.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({"sequences": sequences}, f, ensure_ascii=False, indent=2)

def load_frames(action_name, pet_system_name):
    folder = os.path.join(ASSETS_DIR, pet_system_name, action_name, "action")
    frames = []
    if not os.path.isdir(folder):
        return frames
    i = 1
    while True:
        filename = os.path.join(folder, f"frame_{i:04d}.png")
        if not os.path.exists(filename): break
        try:
            img = pygame.image.load(filename)
            frames.append(img)
        except Exception as e:
            print(f"[WARN] 帧图片加载失败，跳过: {filename} ({e})")
        i += 1
    if not frames:
        frames.append(pygame.Surface((50, 50), pygame.SRCALPHA))
    return frames


def get_chinese_font(size):
    """可靠获取中文字体，支持缓存，不依赖numpy"""
    # 缓存字典，避免重复加载
    if not hasattr(get_chinese_font, '_cache'):
        get_chinese_font._cache = {}
    if size in get_chinese_font._cache:
        return get_chinese_font._cache[size]

    # 1. 直接使用您系统中已知存在的中文字体名（从您提供的字体列表中精选）
    font_names = [
        "stheitimedium",  # 华文黑体中等（您的列表中有）
        "stheitilight",  # 华文黑体细
        "adobeheitistd",  # Adobe 黑体
        "songti",  # 宋体
        "alimamashuheiti",  # 阿里妈妈数黑体
        "alimamafangyuantivfthin",  # 阿里妈妈方圆体
    ]

    for name in font_names:
        try:
            font = pygame.font.SysFont(name, size)
            # 验证字体是否真正包含可渲染的笔画（不依赖numpy）
            test_surf = font.render("测", True, (255, 255, 255))
            # 获取像素数据并检查是否有非透明像素
            raw = pygame.image.tostring(test_surf, 'RGBA')
            # 检查alpha通道（每4个字节为一个像素，第四个字节是alpha）
            has_pixel = any(raw[i] > 0 for i in range(3, len(raw), 4))
            if has_pixel:
                get_chinese_font._cache[size] = font
                return font
        except Exception as e:
            print(f"[字体] 尝试 {name} 失败: {e}")
            continue

    # 2. 备用：系统默认字体（可能不支持中文，但至少不会返回None）
    print("[字体] 使用系统默认字体（中文可能显示为方框）")
    font = pygame.font.Font(None, size)
    get_chinese_font._cache[size] = font
    return font

def get_random_quote():
    quotes = DEFAULT_CONFIG["quotes"]
    return random.choice(quotes) if quotes else "喵呜~"