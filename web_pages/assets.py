# web_pages/assets.py
# 批② · 智能录入（assets）配置
import sys

from config import load_config, save_config
from web_pages.base import register_page


def load_data(win, controller):
    asset_id = win._ctx.get("asset_id")
    cfg = load_config()
    asset = next((a for a in cfg.get("assets", []) or [] if a.get("id") == asset_id), None)
    if asset is None:
        return {"missing": True, "asset_id": asset_id}
    return {
        "missing": False,
        "asset_id": asset_id,
        "name": asset.get("name", ""),
        "tool_display_name": asset.get("tool_display_name", ""),
        "usage": asset.get("usage", ""),
        "indicators": list(asset.get("indicators", []) or []),
    }


def handle(win, controller, msg):
    asset_id = win._ctx.get("asset_id")
    action = msg.get("action")
    if action == "save":
        state = msg.get("state") or {}
        cfg = load_config()
        assets = cfg.get("assets", []) or []
        for a in assets:
            if a.get("id") == asset_id:
                a["tool_display_name"] = (state.get("tool_display_name") or "").strip()
                a["usage"] = state.get("usage") or ""
                a["indicators"] = state.get("indicators") or []
                break
        else:
            return  # 不应发生
        cfg["assets"] = assets
        save_config(cfg)
        win._toast("已保存 ✓")
    elif action == "close":
        win._close()


register_page(
    "assets", "智能录入配置", "assets.html", 820, 720, sys.modules[__name__]
)
