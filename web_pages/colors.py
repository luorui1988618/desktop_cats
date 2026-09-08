# web_pages/colors.py
# 批② · 颜色编辑器（bubble_colors / badge_text_colors）
# 交互约定：
#   - 删除确认在 Python 侧走 win._confirm_sheet（WKWebView 无 UIDelegate 时
#     JS confirm() 恒返回 false，桥接消息从不发出 → 表现为「点击删除没效果」）
#   - 拖拽排序由前端重排后整单提交 {action:"reorder", items:[新顺序数组]}
#   - 任何增删改/排序都会广播 PetColorsDidChange（供其它窗口按需刷新）
import sys
import Foundation
from config import load_config, save_config
from web_pages.base import register_page


def load_data(win, controller):
    key = win._ctx.get("color_key", "bubble_colors")
    cfg = load_config()
    items = cfg.get(key, []) or []
    return {"key": key, "items": items}


def _post_changed():
    try:
        Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
            "PetColorsDidChange", None)
    except Exception:
        pass


def handle(win, controller, msg):
    key = win._ctx.get("color_key", "bubble_colors")
    action = msg.get("action")
    if action == "delete":
        _delete(win, key, msg.get("idx"))
    elif action == "reorder":
        _reorder(win, key, msg.get("items"))
    elif action == "save_edit":
        v = msg.get("values") or {}
        name = (v.get("name") or "").strip()
        if not name:
            win._toast("名称不能为空", True)
            return
        rgb = v.get("rgb") or [128, 128, 128]
        try:
            rgb = [max(0, min(255, int(x))) for x in rgb][:3]
            if len(rgb) != 3:
                raise ValueError
        except Exception:
            win._toast("RGB 必须是 0–255 整数", True)
            return
        cfg = load_config()
        items = cfg.get(key, []) or []
        idx = msg.get("idx")
        new = {"name": name, "rgb": rgb}
        if idx is None or idx < 0 or idx >= len(items):
            items.append(new)
        else:
            items[idx] = new
        cfg[key] = items
        save_config(cfg)
        _post_changed()
        win._reload()
        win._toast("已保存 ✓")
    elif action == "close":
        win._close()


def _delete(win, key, idx):
    cfg = load_config()
    items = cfg.get(key, []) or []
    # 注意：不能写 (idx or -1)——idx=0（删除第一项）会被当成 falsy 变成 -1，
    # 导致「删除第一项永远失败」。必须显式判 None。
    idx = idx if isinstance(idx, int) else -1
    if not (0 <= idx < len(items)):
        win._toast("该项不存在或已被删除", True)
        return
    item = items[idx]
    name = (item or {}).get("name", "未命名")

    def _do_delete():
        cfg = load_config()
        cur = cfg.get(key, []) or []
        if not (0 <= idx < len(cur)) or cur[idx].get("name", "") != name:
            win._toast("数据已变化，请刷新后重试", True)
            win._reload()
            return
        del cur[idx]
        cfg[key] = cur
        save_config(cfg)
        _post_changed()
        win._reload()
        win._toast("已删除")

    win._confirm_sheet(
        f"确认删除「{name}」？", "删除后需在宠物配置中重新选择颜色。",
        ok_title="删除", on_yes=_do_delete, danger=True)


def _reorder(win, key, new_items):
    """前端拖拽排序后提交的新顺序数组（完整列表）。"""
    cfg = load_config()
    items = cfg.get(key, []) or []
    if not isinstance(new_items, list):
        win._toast("排序数据无效", True)
        return
    if len(new_items) != len(items):
        win._toast("排序失败：列表长度不一致，请刷新后重试", True)
        win._reload()
        return
    # 校验：名称集合必须一致（防止错乱/串页提交）
    old_names = {str(c.get("name", "")) for c in items if isinstance(c, dict)}
    new_names = [str(c.get("name", "")) for c in new_items if isinstance(c, dict)]
    if len(new_names) != len(new_items) or set(new_names) != old_names:
        win._toast("排序失败：内容校验未通过", True)
        win._reload()
        return
    # 以提交顺序重建（保留原对象字段，避免前端数据被篡改注入额外字段）
    name_map = {str(c.get("name", "")): c for c in items if isinstance(c, dict)}
    ordered = []
    for n in new_names:
        ordered.append(name_map[n])
    cfg[key] = ordered
    save_config(cfg)
    _post_changed()
    win._reload()
    win._toast("已保存排序 ✓")


register_page(
    "colors", "颜色配置", "colors.html", 720, 560, sys.modules[__name__]
)
