# web_pages/building.py
# 巡游大楼设置（WKWebView 版）——替代 floating_button.py 里原生 NSAlert 的 buildingSettings_。
# 配置项：config["building"] = {orientation: "vertical"|"horizontal", max_visible: 1..5, spacing}
# 保存后：写盘 → 同步 controller 内存 config → 重建 BuildingLayout → _apply_building_layout(animated)
#   （旧 NSAlert 实现只改了 config 没重建 BuildingLayout，方向修改要重启才生效——这是修复点）
import sys

from config import load_config, save_config
from web_pages.base import register_page


def load_data(win, controller):
    cfg = load_config()
    b = cfg.get("building") or {}
    return {
        "orientation": b.get("orientation", "vertical"),
        "max_visible": int(b.get("max_visible", 5) or 5),
        "active_count": _active_count(controller),
    }


def _active_count(controller):
    try:
        pets = controller.pets if controller is not None else []
        return sum(1 for p in pets if p.get("status") == "active")
    except Exception:
        return 0


def handle(win, controller, msg):
    action = msg.get("action")
    if action == "save":
        _save(win, controller, msg)
    elif action == "close":
        win._close()


def _save(win, controller, msg):
    orientation = msg.get("orientation")
    if orientation not in ("vertical", "horizontal"):
        win._toast("方向参数无效", True)
        return
    try:
        max_visible = int(msg.get("max_visible"))
    except (TypeError, ValueError):
        max_visible = 0
    if not (1 <= max_visible <= 5):
        win._toast("最大楼层数需在 1–5 之间", True)
        return

    cfg = load_config()
    b = cfg.setdefault("building", {})
    b["orientation"] = orientation
    b["max_visible"] = max_visible
    save_config(cfg)

    # 同步运行中的 controller 并让布局立即生效
    err = None
    if controller is not None:
        try:
            ccfg = getattr(controller, "config", None)
            if ccfg is not None:
                cb = ccfg.setdefault("building", {})
                cb["orientation"] = orientation
                cb["max_visible"] = max_visible
            if hasattr(controller, "_apply_building_layout"):
                from building import BuildingLayout
                controller.building = BuildingLayout(getattr(controller, "config", cfg))
                controller._apply_building_layout(animated=True)
        except Exception as e:
            err = e

    if err is not None:
        win._toast("配置已保存，但布局刷新失败：%s" % err, True)
        return
    win._toast("已保存 ✓")
    win._close(delay_ms=350)


register_page("building", "巡游大楼设置", "building.html", 500, 430, sys.modules[__name__])
