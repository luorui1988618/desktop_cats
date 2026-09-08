# pet.py
import os
import random
import pygame
from assets_loader import (
    load_frames, get_chinese_font, load_sequences, save_sequences, get_random_quote
)
from config import DEFAULT_CONFIG, BADGE_IMAGE, ASSETS_DIR

class Pet:
    def __init__(self, system_name, display_name, config, pet_settings=None):
        self.system_name = system_name
        self.display_name = display_name
        self.config = config
        if pet_settings is None:
            pet_settings = {}

        # 使用 pet_settings，缺失时回退到全局默认
        default_ps = config.get("default_pet_settings", {})
        self.random_move = pet_settings.get("random_move", default_ps.get("random_move", False))
        self.show_mood = pet_settings.get("show_mood", default_ps.get("show_mood", False))
        self.animation_speed = pet_settings.get("animation_speed", default_ps.get("animation_speed", 0.4))
        self.badge_enabled = pet_settings.get("badge_enabled", default_ps.get("badge_enabled", True))
        self.bubble_color = tuple(pet_settings.get("bubble_color", default_ps.get("bubble_color", [255, 204, 204])))
        self.badge_text_color = tuple(pet_settings.get("badge_text_color", default_ps.get("badge_text_color", [0, 100, 0])))
        self.bubble_enabled = pet_settings.get("bubble_enabled", default_ps.get("bubble_enabled", True))

        # 宠物大小稍后通过 set_scale 设置
        self.scale = 1.0
        self.x = 0
        self.y = 0
        self.window_width = config["window"]["initial_width"]
        self.window_height = config["window"]["initial_height"]
        self.mood = default_ps.get("max_mood", 100)
        self.dx = 0
        self.dy = 0
        self.is_hovered = False

        # 气泡相关
        self.current_quote = get_random_quote()
        self.quote_timer = random.randint(180, 360)
        self.auto_bubble_active = False
        self.auto_bubble_timer = 0
        self.auto_bubble_duration = random.randint(
            config["bubble"]["auto_duration_min"],
            config["bubble"]["auto_duration_max"]
        )
        self.next_auto_bubble = random.randint(
            config["bubble"]["auto_interval_min"],
            config["bubble"]["auto_interval_max"]
        )
        self.auto_bubble_text = ""

        # 序列系统
        self.sequences = load_sequences(self.system_name)
        if self.sequences:
            self.current_sequence_name = self.sequences[0]["name"]
        else:
            self.current_sequence_name = None
        self.sequence = []
        self.sequence_enabled = True
        self.seq_index = 0
        self.static_mode = False
        self.original_frames = []
        self.frames = []
        self.current_frame = 0
        self.frame_timer = 0.0
        self.loop_count = 0
        self.target_loops = 1
        self.image = None
        self.rect = pygame.Rect(0, 0, 0, 0)
        self.menu_min_width = 0
        self.bubble_min_height = 0

        self._apply_current_sequence()
        self.badge_image = None
        self.load_badge()
        self.settings = pet_settings

    def _apply_current_sequence(self):
        seq_obj = None
        if self.sequences:
            if self.current_sequence_name:
                seq_obj = next((s for s in self.sequences if s["name"] == self.current_sequence_name), None)
            if not seq_obj:
                seq_obj = self.sequences[0]
                self.current_sequence_name = seq_obj["name"]

        if seq_obj:
            self.sequence = seq_obj["steps"]
            self.sequence_enabled = True
            self.seq_index = 0
            self.static_mode = False
            if self.sequence:
                self._start_seq_step()
            else:
                self.static_mode = True
                self._load_static()
        else:
            self.static_mode = True
            self._load_static()

    def _load_static(self):
        photo_path = os.path.join(ASSETS_DIR, self.system_name, "photo.png")
        if os.path.exists(photo_path):
            try:
                img = pygame.image.load(photo_path)
                self.original_frames = [img]
            except Exception as e:
                print(f"[WARN] 宠物静态图加载失败，已用占位图: {photo_path} -> {e}")
                self.original_frames = [self._create_placeholder()]
        else:
            self.original_frames = [self._create_placeholder()]

        self.original_width = self.original_frames[0].get_width()
        self.original_height = self.original_frames[0].get_height()
        self.set_scale(self.scale)
        self.current_frame = 0
        self.image = self.frames[0] if self.frames else self.original_frames[0]
        self.rect.width = self.image.get_width()
        self.rect.height = self.image.get_height()
        self.static_mode = True

    def _create_placeholder(self):
        surf = pygame.Surface((120, 120), pygame.SRCALPHA)
        surf.fill((200, 200, 200, 180))
        font = get_chinese_font(14)
        if font:
            text_surf, _ = font.render("无照片", True, (0, 0, 0))   # 抗锯齿
            tx = (120 - text_surf.get_width()) // 2
            ty = (120 - text_surf.get_height()) // 2
            surf.blit(text_surf, (tx, ty))
        return surf

    def play_sequence(self, name):
        self.current_sequence_name = name
        self._apply_current_sequence()

    def restore_sequence(self):
        self._apply_current_sequence()

    def reload_sequences(self):
        self.sequences = load_sequences(self.system_name)
        self._apply_current_sequence()

    def _start_seq_step(self):
        if not self.sequence_enabled or not self.sequence:
            self.static_mode = True
            self._load_static()
            return
        if self.seq_index >= len(self.sequence):
            self.seq_index = 0
        action, count = self.sequence[self.seq_index]
        self.switch_action(action, target_loops=count)

    def setup_action(self, action_name):
        self.original_frames = load_frames(action_name, self.system_name)
        if not self.original_frames:
            self.original_frames = [pygame.Surface((50, 50), pygame.SRCALPHA)]
        self.original_width = self.original_frames[0].get_width()
        self.original_height = self.original_frames[0].get_height()
        new_w = max(10, int(self.original_width * self.scale))
        new_h = max(10, int(self.original_height * self.scale))
        self.frames = [pygame.transform.smoothscale(img, (new_w, new_h)) for img in self.original_frames]
        self.current_frame = 0
        self.image = self.frames[0] if self.frames else pygame.Surface((50, 50), pygame.SRCALPHA)
        self.rect.width = new_w
        self.rect.height = new_h
        self.load_badge()

    def switch_action(self, action_name, target_loops=1, enable_seq=True):
        self.current_action = action_name
        self.sequence_enabled = enable_seq
        self.target_loops = target_loops
        self.loop_count = 0
        old_scale = self.scale
        self.setup_action(action_name)
        self.set_scale(old_scale)
        old_cx = self.x + self.rect.width / 2.0
        old_cy = self.y + self.rect.height / 2.0
        min_x = self.menu_min_width or 100
        bubble_min = self.bubble_min_height or 100
        self.x = max(min_x, old_cx - self.rect.width / 2.0)
        self.x = min(self.window_width - self.rect.width, self.x)
        self.y = max(bubble_min, old_cy - self.rect.height / 2.0)
        self.rect.topleft = (self.x, self.y)

    def apply_config(self, config):
        self.config = config

    def set_scale(self, scale):
        self.scale = scale
        new_w = max(10, int(self.original_width * scale))
        new_h = max(10, int(self.original_height * scale))
        self.frames = [pygame.transform.smoothscale(img, (new_w, new_h)) for img in self.original_frames]
        if self.frames:
            self.image = self.frames[self.current_frame % len(self.frames)]
            self.rect.width = new_w
            self.rect.height = new_h
        self.load_badge()

    def load_badge(self):
        if not os.path.exists(BADGE_IMAGE):
            self.badge_image = None
            return
        try:
            raw = pygame.image.load(BADGE_IMAGE)
            target_w = max(1, int(self.rect.width * 2 / 3))
            orig_w, orig_h = raw.get_size()
            if orig_w == 0 or orig_h == 0:
                self.badge_image = None
                return
            ratio = target_w / orig_w
            target_h = int(orig_h * ratio)
            scaled = pygame.transform.scale(raw, (target_w, target_h))
            self.badge_image = pygame.Surface((target_w, target_h), pygame.SRCALPHA)
            self.badge_image.blit(scaled, (0, 0))
        except Exception as e:
            print(f"加载名牌失败: {e}")
            self.badge_image = None

    def update(self):
        if not self.frames:
            return

        if self.static_mode:
            pass
        else:
            prev_frame = self.current_frame
            self.frame_timer += self.animation_speed
            frames_to_advance = int(self.frame_timer)
            if frames_to_advance > 0:
                self.current_frame = (self.current_frame + frames_to_advance) % len(self.frames)
                self.image = self.frames[self.current_frame]
                self.frame_timer -= frames_to_advance
                if prev_frame > self.current_frame or frames_to_advance >= len(self.frames):
                    self.loop_count += 1
                    if self.sequence_enabled and self.target_loops > 0 and self.loop_count >= self.target_loops:
                        self.seq_index = (self.seq_index + 1) % len(self.sequence)
                        self._start_seq_step()

        # 气泡逻辑
        if not self.bubble_enabled:
            self.auto_bubble_active = False
        else:
            if self.is_hovered:
                self.quote_timer -= 1
                if self.quote_timer <= 0:
                    self.current_quote = get_random_quote()
                    self.quote_timer = random.randint(180, 360)
                self.auto_bubble_active = False
                self.next_auto_bubble = random.randint(
                    self.config["bubble"]["auto_interval_min"],
                    self.config["bubble"]["auto_interval_max"]
                )
            else:
                if self.auto_bubble_active:
                    self.auto_bubble_timer -= 1
                    if self.auto_bubble_timer <= 0:
                        self.auto_bubble_active = False
                        self.next_auto_bubble = random.randint(
                            self.config["bubble"]["auto_interval_min"],
                            self.config["bubble"]["auto_interval_max"]
                        )
                else:
                    self.next_auto_bubble -= 1
                    if self.next_auto_bubble <= 0:
                        self.auto_bubble_active = True
                        self.auto_bubble_timer = self.auto_bubble_duration
                        self.auto_bubble_text = get_random_quote()
                        self.auto_bubble_duration = random.randint(
                            self.config["bubble"]["auto_duration_min"],
                            self.config["bubble"]["auto_duration_max"]
                        )

        if self.random_move:
            if random.random() < 0.05:
                self.dx = random.choice([-2, 0, 2])
                self.dy = random.choice([-2, 0, 2])
            self.x += self.dx
            self.y += self.dy

        min_x = self.menu_min_width or 100
        bubble_extra = self.bubble_min_height or 100
        badge_h = self.badge_image.get_height() if self.badge_image and self.badge_enabled else 0
        bottom_margin = 6 + badge_h + 4
        self.x = max(min_x, min(self.x, self.window_width - self.rect.width))
        self.y = max(bubble_extra, min(self.y, self.window_height - self.rect.height - bottom_margin))
        self.rect.topleft = (self.x, self.y)

    def draw(self, surface, show_bubble=False):
        if self.image:
            surface.blit(self.image, self.rect)

        if self.show_mood:
            bar_width = self.rect.width
            bar_height = 4
            bar_y = self.y + self.rect.height + 2
            pygame.draw.rect(surface, (80, 80, 80, 180), (self.x, bar_y, bar_width, bar_height))
            fill_width = (self.mood / 100) * bar_width
            pygame.draw.rect(surface, (0, 200, 0, 180), (self.x, bar_y, fill_width, bar_height))

        if self.badge_enabled and self.badge_image:
            badge_y = self.y + self.rect.height + 6
            badge_x = self.x + (self.rect.width - self.badge_image.get_width()) // 2
            surface.blit(self.badge_image, (badge_x, badge_y))
            font = get_chinese_font(14)
            if font:
                text_surf, _ = font.render(self.display_name, True, self.badge_text_color)  # 抗锯齿
                tx = badge_x + (self.badge_image.get_width() - text_surf.get_width()) // 2
                ty = badge_y + (self.badge_image.get_height() - text_surf.get_height()) // 2
                surface.blit(text_surf, (tx, ty))

        if show_bubble and self.bubble_enabled:
            self._draw_bubble(surface, self.current_quote)
        elif self.auto_bubble_active and self.bubble_enabled:
            self._draw_bubble(surface, self.auto_bubble_text)

    def _draw_bubble(self, surface, text):
        font = get_chinese_font(16)
        if not font:
            return
        lines = self._wrap_text(text, font, max_width=150)
        if not lines:
            return
        line_height = font.get_sized_height() + 2
        padding_x = 10
        padding_y = 8
        max_line_width = 0
        for line in lines:
            text_surf, _ = font.render(line, True, (0, 0, 0))  # 抗锯齿
            max_line_width = max(max_line_width, text_surf.get_width())
        bubble_width = max_line_width + padding_x * 2
        bubble_height = len(lines) * line_height + padding_y * 2
        bx = self.x + self.rect.width / 2.0 - bubble_width / 2.0
        by = self.y - bubble_height - 6
        if by < 0:
            by = 0
        bubble_surf = pygame.Surface((bubble_width, bubble_height), pygame.SRCALPHA)
        bg_color = self.bubble_color + (220,)
        pygame.draw.rect(bubble_surf, bg_color, bubble_surf.get_rect(), border_radius=12)
        y_offset = padding_y
        for line in lines:
            text_surface, _ = font.render(line, True, (80, 80, 80))  # 抗锯齿
            bubble_surf.blit(text_surface, (padding_x, y_offset))
            y_offset += line_height
        surface.blit(bubble_surf, (bx, by))

    @staticmethod
    def _wrap_text(text, font, max_width):
        lines = []
        current_line = ""
        for char in text:
            test_line = current_line + char
            text_surf, _ = font.render(test_line, True, (0, 0, 0))  # 抗锯齿，但不影响逻辑
            if text_surf.get_width() <= max_width:
                current_line = test_line
            else:
                if current_line:
                    lines.append(current_line)
                current_line = char
        if current_line:
            lines.append(current_line)
        return lines


# ---------- 高清晰度中文字体加载（freetype）----------
_CHINESE_FREETYPE_FONT_CACHE = {}

def get_chinese_freetype_font(size):
    if size in _CHINESE_FREETYPE_FONT_CACHE:
        return _CHINESE_FREETYPE_FONT_CACHE[size]
    # 直接使用 assets_loader 中的字体路径探测逻辑
    from assets_loader import get_chinese_font
    # Python 的标准字体路径
    paths = [
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
    ]
    font = None
    for path in paths:
        if os.path.exists(path):
            try:
                font = pygame.freetype.Font(path, size=size)
                test_rect = font.get_rect('中')
                if test_rect.width > 0:
                    break
            except Exception:
                font = None
    if font is None:
        font = pygame.freetype.SysFont("PingFang SC", size)
    font.antialiased = True
    _CHINESE_FREETYPE_FONT_CACHE[size] = font
    return font