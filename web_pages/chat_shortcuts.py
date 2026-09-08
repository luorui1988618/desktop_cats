# web_pages/chat_shortcuts.py
# 批② · 聊天快捷入口统一配置
import sys

import Foundation

from chat_shortcuts import (
    get_chat_shortcuts,
    save_chat_shortcuts,
    SKILL_TYPE_TO_ID,
    skill_label,
    agent_label,
)
from config import load_config
from web_pages.base import register_page


def load_data(win, controller):
    cfg = load_config()
    entries = list(get_chat_shortcuts())
    skill_opts = []
    for s in cfg.get("skills", []) or []:
        t = s.get("type", "")
        if not t:
            continue
        skill_opts.append({"label": skill_label(s), "id": SKILL_TYPE_TO_ID.get(t, t + "_skill")})
    agent_opts = [
        {"label": agent_label(cfg, a.get("id", "")), "id": a.get("id", "")}
        for a in cfg.get("agents", []) or []
    ]
    return {
        "entries": entries,
        "target_options": {"skill": skill_opts, "agent_tool": agent_opts},
    }


def handle(win, controller, msg):
    action = msg.get("action")
    if action == "save":
        new_entries = msg.get("entries") or []
        errors = []
        seen = set()
        for idx, e in enumerate(new_entries):
            trig = (e.get("trigger") or "").strip()
            if not trig:
                errors.append(f"第 {idx + 1} 行触发词为空")
                continue
            if not trig.startswith("@"):
                errors.append(f"触发词「{trig}」必须以 @ 开头")
                continue
            if trig in seen:
                errors.append(f"触发词重复：{trig}")
                continue
            seen.add(trig)
            if not e.get("target_id"):
                errors.append(f"「{trig}」未选择目标")
        if errors:
            win._toast("无法保存：\n" + "\n".join(errors), True)
            return
        save_chat_shortcuts(new_entries)
        try:
            Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
                "ChatShortcutsDidChange", None)
        except Exception:
            pass
        win._toast("已保存 ✓")
        win._close(600)
    elif action == "close":
        win._close()


register_page(
    "chat_shortcuts", "聊天快捷入口", "chat_shortcuts.html", 760, 680, sys.modules[__name__]
)
