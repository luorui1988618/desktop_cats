# web_pages/models.py
# 批② · 模型管理
import sys

import AppKit
from config import load_models, save_models
from web_pages.base import register_page


def load_data(win, controller):
    data = {"models": list(load_models() or [])}
    # 推理自动探测窗口快照（内存态）：供前端渲染「探测中 N/20 回合」提示
    try:
        from model_reasoning import snapshot as _reason_snapshot
        data["reason_stats"] = _reason_snapshot()
    except Exception:
        data["reason_stats"] = {}
    return data


def _set_default(models, idx):
    for i, m in enumerate(models):
        m["default"] = (i == idx)


def handle(win, controller, msg):
    action = msg.get("action")
    if action == "toggle_enabled":
        idx = msg.get("idx")
        models = load_models()
        if 0 <= idx < len(models):
            models[idx]["enabled"] = bool(msg.get("value"))
            if not models[idx]["enabled"] and models[idx].get("default"):
                models[idx]["default"] = False
            save_models(models)
            win._reload()
    elif action == "toggle_vision":
        idx = msg.get("idx")
        models = load_models()
        if 0 <= idx < len(models):
            if models[idx].get("type") == "embedding":
                win._toast("嵌入模型不支持视觉", True)
                return
            models[idx]["vision"] = bool(msg.get("value"))
            save_models(models)
            win._reload()
    elif action == "toggle_reasoning":
        # 推理开关：用户手动配置；model_reasoning.py 每 20 回合会按自动探测结果覆盖一次
        idx = msg.get("idx")
        models = load_models()
        if 0 <= idx < len(models):
            if models[idx].get("type") == "embedding":
                win._toast("嵌入模型不支持推理开关", True)
                return
            models[idx]["is_reasoning"] = bool(msg.get("value"))
            save_models(models)
            win._reload()
    elif action == "set_default":
        idx = msg.get("idx")
        models = load_models()
        if 0 <= idx < len(models):
            if models[idx].get("type") == "embedding":
                win._toast("嵌入模型不可设为默认", True)
                return
            if not models[idx].get("enabled", False):
                win._toast("请先启用该模型", True)
                return
            _set_default(models, idx)
            save_models(models)
            win._reload()
            win._toast("已设为默认")
    elif action == "delete":
        # 规则：所有删除操作必须先弹确认层（原生 sheet，禁止直删）
        idx = msg.get("idx")
        models = load_models()
        if not (isinstance(idx, int) and 0 <= idx < len(models)):
            return
        name = models[idx].get("name") or "未命名"

        def _do_delete():
            models2 = load_models()
            if not (isinstance(idx, int) and 0 <= idx < len(models2)):
                return
            was_default = models2[idx].get("default", False)
            del models2[idx]
            if was_default:
                enabled = [m for m in models2 if m.get("enabled")]
                if enabled:
                    _set_default(models2, models2.index(enabled[0]))
            save_models(models2)
            win._reload()
            win._toast("已删除")

        win._confirm_sheet(
            f"确认删除模型「{name}」？",
            "删除后该模型将从列表中移除，其 API Key 一并清除。",
            ok_title="删除", on_yes=_do_delete, danger=True)
    elif action == "copy_key":
        idx = msg.get("idx")
        models = load_models()
        if 0 <= idx < len(models) and models[idx].get("api_key"):
            pb = AppKit.NSPasteboard.generalPasteboard()
            pb.clearContents()
            pb.setString_forType_(models[idx]["api_key"], AppKit.NSPasteboardTypeString)
            win._toast("已复制到剪贴板")
    elif action == "save":
        idx = msg.get("idx")
        v = msg.get("values") or {}
        name = (v.get("name") or "").strip()
        api_url = (v.get("api_url") or "").strip()
        if not name or not api_url:
            win._toast("名称与 API 地址必填", True)
            return
        model_id = (v.get("model_id") or "").strip()
        if not model_id:
            if "deepseek" in api_url.lower():
                model_id = "deepseek-chat"
            elif "openai" in api_url.lower():
                model_id = "gpt-3.5-turbo"
            else:
                model_id = "default"
        try:
            max_tokens = int(v.get("max_reply_tokens") or 30)
        except Exception:
            max_tokens = 30
        try:
            vision_tokens = int(v.get("vision_max_reply_tokens") or 4000)
        except Exception:
            vision_tokens = 4000
        models = load_models()
        mtype = v.get("type")
        if mtype not in ("chat", "embedding", "both"):
            mtype = "chat"
        # 仅嵌入模型不具备对话能力：归一化掉对话专属属性（default/vision/is_reasoning），
        # 避免旧值残留导致被聊天/视觉链路误选。
        is_embed = (mtype == "embedding")
        new_model = {
            "name": name,
            "model_id": model_id,
            "api_url": api_url,
            "api_key": v.get("api_key") or "",
            "enabled": bool(v.get("enabled", True)),
            "type": mtype,
            "vision": bool(v.get("vision", False)) and not is_embed,
            "is_reasoning": bool(v.get("is_reasoning", False)) and not is_embed,
            "max_reply_tokens": max_tokens,
            "vision_max_reply_tokens": vision_tokens,
        }
        if idx is None or idx < 0 or idx >= len(models):
            new_model["default"] = False
            models.append(new_model)
        else:
            # 编辑：Web 端的 is_reasoning 是权威值（A 方案：手动优先配置，
            # 由 model_reasoning._persist 每 20 回合自动回写覆盖）
            new_model["default"] = models[idx].get("default", False) and not is_embed
            models[idx] = new_model
        save_models(models)
        win._reload()
        win._toast("已保存 ✓")
    elif action == "close":
        win._close()


register_page(
    "models", "模型管理", "models.html", 800, 780, sys.modules[__name__]
)
