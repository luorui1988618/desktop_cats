# web_pages/api_tool.py
# 批② · AI Tool 工具编辑器（config.json → api_tools.tools 工具定义本身）
# 与 api_tools_config_window（聊天唤醒词 tool_commands）区分：本页管「工具是什么、做什么」。
# 行为/校验契约与 api_tool_editor_window.py 保持一致：
#   - schema 必填且须过 api_tool_registry._normalize_schema（否则重启后工具被跳过）
#   - action_config 必须是合法 JSON 对象
#   - 保存后广播 ApiToolDefDidChange（全局设置卡片即时刷新）；模型真正调用需重启应用
# 代码注册工具（api_tool_registry.REGISTRY）只读展示，不可编辑。
import json
import sys

import AppKit

from config import load_config, save_config
from web_pages.base import register_page

ACTION_CHOICES = ["append_markdown_table", "append_text", "echo"]


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=False, indent=1)


def load_data(win, controller):
    tools = []
    code_tools = []
    try:
        cfg_tools = (load_config().get("api_tools") or {}).get("tools") or {}
        for name, t in cfg_tools.items():
            if not isinstance(t, dict):
                continue
            tools.append({
                "name": name,
                "description": t.get("description", "") or "",
                "action": t.get("action", "echo"),
                "action_config": _dumps(t.get("action_config", {}) or {}),
                "system_hint": t.get("system_hint", "") or "",
                "schema": _dumps(t.get("schema", {}) or {}),
                "enabled": bool(t.get("enabled", True)),
            })
    except Exception as e:
        print(f"[WARN] api_tool 加载工具失败：{e}")
    try:
        from api_tool_registry import REGISTRY
        cfg_names = {t["name"] for t in tools}
        code_tools = [n for n in REGISTRY if n not in cfg_names]
    except Exception:
        pass
    return {"tools": tools, "code_tools": code_tools, "actions": ACTION_CHOICES}


def handle(win, controller, msg):
    action = msg.get("action")
    if action == "save":
        _save(win, msg.get("tools") or [])
    elif action == "close":
        win._close()


def _save(win, tools):
    """整体校验 + 写盘。失败只 toast 错误并保持窗口打开，不写盘。"""
    errors = []
    seen = set()
    out = {}
    for t in tools:
        name = (t.get("name") or "").strip()
        if not name:
            errors.append("存在空名称的工具")
            continue
        if name in seen:
            errors.append(f"工具名称重复：{name}")
            continue
        seen.add(name)
        schema_text = t.get("schema") or "{}"
        try:
            schema = json.loads(schema_text) if schema_text.strip() else {}
            if not isinstance(schema, dict):
                raise ValueError
        except Exception:
            errors.append(f"工具「{name}」schema 不是合法 JSON")
            continue
        try:
            from api_tool_registry import _normalize_schema
            if not _normalize_schema(schema):
                errors.append(f"工具「{name}」schema 缺 name/description 或 function 结构")
                continue
        except Exception:
            pass
        ac_text = t.get("action_config") or "{}"
        try:
            ac = json.loads(ac_text) if ac_text.strip() else {}
            if not isinstance(ac, dict):
                raise ValueError
        except Exception:
            errors.append(f"工具「{name}」action_config 不是合法 JSON 对象")
            continue
        action = t.get("action") if t.get("action") in ACTION_CHOICES else "echo"
        out[name] = {
            "description": (t.get("description") or "").strip(),
            "action": action,
            "action_config": ac,
            "system_hint": (t.get("system_hint") or "").strip(),
            "schema": schema,
            "enabled": bool(t.get("enabled", True)),
        }
    if errors:
        shown = "；".join(errors[:3])
        if len(errors) > 3:
            shown += f"…（共 {len(errors)} 处）"
        win._toast("保存失败：" + shown, True)
        return
    cfg = load_config()
    api_tools = cfg.setdefault("api_tools", {})
    api_tools["tools"] = out
    save_config(cfg)
    try:
        AppKit.NSNotificationCenter.defaultCenter().postNotificationName_object_(
            "ApiToolDefDidChange", win)
    except Exception:
        pass
    win._toast("已保存 ✓")
    win._close(600)


register_page("api_tool", "AI Tool 工具编辑器", "api_tool.html", 1000, 840,
              sys.modules[__name__])
