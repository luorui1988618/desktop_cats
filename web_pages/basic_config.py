# web_pages/basic_config.py
# 宠物右键 → 基本配置（WKWebView 版，替代 settings_panel.show_settings_panel 原生 NSAlert）
# 关键设计：
#   - 每次打开都在 load_data 里重新 load_config() → 气泡/名牌颜色列表一定是最新
#     状态与最新顺序（解决「颜色改完下拉框不更新」——原生面板持有启动时内存 config）。
#   - 颜色下拉按服务端列表顺序渲染；当前宠物 RGB 不在列表中时追加一个
#     「自定义 (r,g,b)」尾项并选中，避免保存时误把用户自定义色覆盖成列表第一项。
#   - 保存动作同时写三处：
#       ① 内存 Pet 对象（badge/bubble/scale/speed/颜色即时生效）
#       ② controller.pets 对应条目的 settings（save_pets 持久化到 pets.json）
#       ③ pet.settings（供 chat_window 等后续读取）
#     保存成功后调 pet_view._resize_window_to_pet() 让窗口贴合新尺寸。
import sys
import AppKit
import Foundation
from config import load_config, save_pets
from web_pages.base import register_page

WINDOW_MIN_SCALE = 0.05
SPEED_MIN = 0.2
SPEED_MAX = 1.5


def _find_pet_entry(controller, pet_system):
    """在 controller.pets 中按 system_name 找宠物条目 dict。"""
    if controller is None:
        return None
    pets = getattr(controller, "pets", None) or []
    for p in pets:
        if isinstance(p, dict) and p.get("system_name") == pet_system:
            return p
    return None


def _compute_max_scale(pet):
    """与原生 settings_panel 一致：屏幕高度一半 / 宠物原始高度。"""
    try:
        oh = getattr(pet, "original_height", None)
        if not oh:
            return 1.0
        sh = AppKit.NSScreen.mainScreen().frame().size.height
        return max(0.2, (sh * 0.5) / oh)
    except Exception:
        return 1.0


def load_data(win, controller):
    pet = win._ctx.get("pet")
    pet_view = win._ctx.get("pet_view")
    pet_system = win._ctx.get("pet_system") or (pet.system_name if pet else "")

    entry = _find_pet_entry(controller, pet_system)
    pet_settings = (entry or {}).get("settings", {}) or {}

    # 值来源优先级：内存 Pet 对象（实时） > pets.json settings > 全局默认
    if pet is not None:
        display_name = getattr(pet, "display_name", "") or ""
        badge_enabled = bool(getattr(pet, "badge_enabled", True))
        bubble_enabled = bool(getattr(pet, "bubble_enabled", True))
        bubble_color = list(getattr(pet, "bubble_color", (255, 204, 204)))
        badge_text_color = list(getattr(pet, "badge_text_color", (0, 100, 0)))
        scale = float(getattr(pet, "scale", 1.0) or 1.0)
        animation_speed = float(getattr(pet, "animation_speed", 0.4) or 0.4)
        max_scale = _compute_max_scale(pet)
    else:
        # 无 pet 对象（异常路径）——至少把现有配置读出来供展示
        dflt = load_config().get("default_pet_settings", {})
        display_name = (entry or {}).get("display_name", pet_system)
        badge_enabled = bool(pet_settings.get("badge_enabled", dflt.get("badge_enabled", True)))
        bubble_enabled = bool(pet_settings.get("bubble_enabled", dflt.get("bubble_enabled", True)))
        bubble_color = list(pet_settings.get("bubble_color", dflt.get("bubble_color", [255, 204, 204])))
        badge_text_color = list(pet_settings.get("badge_text_color", dflt.get("badge_text_color", [0, 100, 0])))
        scale = float(pet_settings.get("scale", dflt.get("scale", 1.0)))
        animation_speed = float(pet_settings.get("animation_speed", dflt.get("animation_speed", 0.4)))
        max_scale = 1.0
    scale = min(scale, max_scale) if max_scale >= 0.2 else scale

    # 每次打开读服务端最新 config —— 颜色列表与顺序永远最新
    cfg = load_config()
    return {
        "pet_system": pet_system,
        "display_name": display_name,
        "badge_enabled": badge_enabled,
        "bubble_enabled": bubble_enabled,
        "bubble_color": bubble_color,
        "badge_text_color": badge_text_color,
        "scale": round(scale, 4),
        "min_scale": WINDOW_MIN_SCALE,
        "max_scale": round(max_scale, 4),
        "animation_speed": round(animation_speed, 4),
        "speed_min": SPEED_MIN,
        "speed_max": SPEED_MAX,
        "bubble_colors": cfg.get("bubble_colors", []) or [],
        "badge_colors": cfg.get("badge_text_colors", []) or [],
        "preview_only": pet is None,
    }


def handle(win, controller, msg):
    action = msg.get("action")
    if action == "save":
        _save(win, controller, msg.get("values") or {})
    elif action == "close":
        win._close()


def _norm_rgb(v):
    try:
        rgb = [max(0, min(255, int(x))) for x in (v or [])][:3]
        return rgb if len(rgb) == 3 else None
    except Exception:
        return None


def _save(win, controller, v):
    pet = win._ctx.get("pet")
    pet_view = win._ctx.get("pet_view")
    if pet is None:
        win._toast("宠物对象不可用，无法保存", True)
        return

    name = (v.get("name") or "").strip()
    if not name:
        win._toast("宠物名称不能为空", True)
        return
    max_scale = _compute_max_scale(pet)

    def _clamp(x, lo, hi, fallback):
        try:
            return max(lo, min(hi, float(x)))
        except Exception:
            return fallback

    scale = round(_clamp(v.get("scale"), WINDOW_MIN_SCALE, max_scale, pet.scale), 4)
    speed = round(_clamp(v.get("animation_speed"), SPEED_MIN, SPEED_MAX, pet.animation_speed), 4)
    bc = _norm_rgb(v.get("bubble_color"))
    tc = _norm_rgb(v.get("badge_text_color"))

    # ① 内存 Pet 对象 → 即时生效（badge 文字 / 气泡底色 / 尺寸速度）
    pet.display_name = name
    pet.badge_enabled = bool(v.get("badge_enabled"))
    pet.bubble_enabled = bool(v.get("bubble_enabled"))
    pet.animation_speed = speed
    if bc:
        pet.bubble_color = tuple(bc)
    if tc:
        pet.badge_text_color = tuple(tc)
    try:
        pet.set_scale(scale)
    except Exception:
        import traceback
        traceback.print_exc()

    # ② controller.pets 条目 settings → save_pets 持久化
    entry = _find_pet_entry(controller, pet.system_name)
    if entry is not None:
        if entry.get("display_name") is not None or "display_name" in entry:
            entry["display_name"] = name
        st = entry.setdefault("settings", {})
        st["badge_enabled"] = pet.badge_enabled
        st["bubble_enabled"] = pet.bubble_enabled
        st["bubble_color"] = list(pet.bubble_color)
        st["badge_text_color"] = list(pet.badge_text_color)
        st["scale"] = pet.scale
        st["animation_speed"] = pet.animation_speed
        try:
            save_pets(controller.pets)
        except Exception:
            import traceback
            traceback.print_exc()
    elif controller is None:
        # 无 controller（理论上不出现）：仅内存生效
        pass

    # ③ pet.settings 同步（badge / 气泡 / 尺寸速度；聊天窗口尺寸已迁移到 config.chat_window）
    try:
        if not isinstance(pet.settings, dict):
            pet.settings = {}
        pet.settings["badge_enabled"] = pet.badge_enabled
        pet.settings["bubble_enabled"] = pet.bubble_enabled
        pet.settings["bubble_color"] = list(pet.bubble_color)
        pet.settings["badge_text_color"] = list(pet.badge_text_color)
        pet.settings["scale"] = pet.scale
        pet.settings["animation_speed"] = pet.animation_speed
    except Exception:
        import traceback
        traceback.print_exc()

    # ④ 窗口贴合新尺寸
    try:
        if pet_view is not None and hasattr(pet_view, "_resize_window_to_pet"):
            pet_view._resize_window_to_pet()
    except Exception:
        import traceback
        traceback.print_exc()

    win._toast("已保存 ✓")
    win._close(400)


register_page(
    "basic_config", "基本配置", "basic_config.html", 560, 660, sys.modules[__name__]
)
