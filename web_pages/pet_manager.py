# web_pages/pet_manager.py
# 管理宠物页（WKWebView 版，替代 pet_manager.PetManagerWindow 原生窗口）
# 功能等价：宠物卡片（照片/展示名/系统名/状态）+ 巡游切换 / 改名称 / 人设弹层 /
#   编辑图片（原生选图面板）/ 删除（_confirm_sheet 确认）/ 打开该宠物的动作序列页。
# 数据：controller.pets + pets.json；照片 photo.png 以 dataURL 内嵌规避 file:// 限制。
# 桥接动作：toggle / rename / add / delete / persona_load / persona_save / image /
#   memory_load / memory_save（画像记忆，per-pet memory.json）/ memory_export（画像 md 概览）/
#   action_list / sequence。
import sys
import os
import json
import base64

from config import load_pets, save_pets, ASSETS_DIR, DEFAULT_CONFIG
from memory_store import (load_memory, replace_profile_items,
                          PROFILE_TYPES, TYPE_LABELS,
                          PROFILE_STATUSES, STATUS_LABELS)
from web_pages.base import register_page


def _photo_data_url(system_name):
    try:
        path = os.path.join(ASSETS_DIR, system_name, "photo.png")
        if not os.path.exists(path):
            return None
        size = os.path.getsize(path)
        if size <= 0 or size > 4 * 1024 * 1024:
            return None
        with open(path, "rb") as fp:
            b64 = base64.b64encode(fp.read()).decode("ascii")
        return "data:image/png;base64," + b64
    except Exception:
        return None


def _persona_path(system_name):
    return os.path.join(ASSETS_DIR, system_name, "persona.txt")


def _pets_payload(controller):
    pets = []
    for p in (controller.pets if controller is not None else []):
        if not isinstance(p, dict):
            continue
        pets.append({
            "display_name": p.get("display_name", ""),
            "system_name": p.get("system_name", ""),
            "status": "active" if p.get("status") == "active" else "inactive",
            "photo": _photo_data_url(p.get("system_name", "")),
        })
    return {"pets": pets}


def load_data(win, controller):
    payload = _pets_payload(controller)
    payload["note"] = "删除宠物会同时将其从巡游中移除（若有），操作不可恢复。"
    return payload


def _push(win, obj):
    try:
        js = "window.applyPets(%s);" % json.dumps(obj, ensure_ascii=True)
        win._webview.evaluateJavaScript_completionHandler_(js, None)
    except Exception:
        import traceback
        traceback.print_exc()


def _refresh(win, controller):
    _push(win, _pets_payload(controller))


# ---------- 单个动作 ----------
def _do_toggle(win, controller, idx):
    pets = controller.pets if controller is not None else []
    if not (0 <= idx < len(pets)):
        win._toast("宠物不存在", True)
        return
    pet = pets[idx]
    system = pet.get("system_name")
    try:
        if pet.get("status") == "active":
            controller.deactivate_pet(system)
        else:
            controller.activate_pet(system, pet.get("display_name", ""))
    except Exception:
        import traceback
        traceback.print_exc()
        win._toast("切换状态失败，请查看控制台", True)
        return
    _refresh(win, controller)


def _do_rename(win, controller, idx, name):
    pets = controller.pets if controller is not None else []
    if not (0 <= idx < len(pets)):
        win._toast("宠物不存在", True)
        return
    name = (name or "").strip()
    if not name:
        win._toast("名称不能为空", True)
        return
    pet = pets[idx]
    pet["display_name"] = name
    try:
        save_pets(pets)
    except Exception:
        import traceback
        traceback.print_exc()
        win._toast("保存失败，请查看控制台", True)
        return
    _refresh(win, controller)


def _do_delete(win, controller, idx):
    """删除直接落盘 → Python 原生确认 sheet（用户级规则：删除必确认）。"""
    pets = controller.pets if controller is not None else []
    if not (0 <= idx < len(pets)):
        win._toast("宠物不存在", True)
        return
    pet = pets[idx]
    name = pet.get("display_name", pet.get("system_name", ""))
    system = pet.get("system_name", "")

    def _yes():
        if pet.get("status") == "active":
            try:
                controller.deactivate_pet(system)
            except Exception:
                import traceback
                traceback.print_exc()
        if 0 <= idx < len(controller.pets):
            del controller.pets[idx]
        try:
            save_pets(controller.pets)
        except Exception:
            import traceback
            traceback.print_exc()
            win._toast("保存失败，请查看控制台", True)
            return
        _refresh(win, controller)

    win._confirm_sheet(
            "确认删除宠物「%s」？" % name,
            "删除后该宠物将从列表中移除（其资产文件夹保留在磁盘）。正在巡游的话会先让其回家。",
            ok_title="删除",
            on_yes=_yes, danger=True)


def _do_add(win, controller, display_name, system_name):
    display_name = (display_name or "").strip()
    system_name = (system_name or "").strip()
    if not display_name or not system_name:
        win._toast("展示名称和系统名称都不能为空", True)
        return
    pets = controller.pets if controller is not None else []
    if any(p.get("system_name") == system_name for p in pets):
        win._toast("系统名称已存在", True)
        return
    pet_dir = os.path.join(ASSETS_DIR, system_name)
    try:
        os.makedirs(pet_dir, exist_ok=True)
        action_dir = os.path.join(pet_dir, "静默", "action")
        os.makedirs(action_dir, exist_ok=True)
        import pygame
        surf = pygame.Surface((1, 1), pygame.SRCALPHA)
        pygame.image.save(surf, os.path.join(action_dir, "frame_0001.png"))
    except Exception:
        import traceback
        traceback.print_exc()
        win._toast("创建宠物资产目录失败，请查看控制台", True)
        return
    new_pet = {
        "display_name": display_name,
        "system_name": system_name,
        "status": "inactive",
        "window_x": None,
        "window_y": None,
        "settings": DEFAULT_CONFIG.get("default_pet_settings", {}).copy()
    }
    pets.append(new_pet)
    try:
        save_pets(pets)
    except Exception:
        import traceback
        traceback.print_exc()
        win._toast("保存失败，请查看控制台", True)
        return
    _refresh(win, controller)


def _do_persona_load(win, controller, idx):
    pets = controller.pets if controller is not None else []
    if not (0 <= idx < len(pets)):
        return
    system = pets[idx].get("system_name", "")
    text = ""
    path = _persona_path(system)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
        except Exception:
            text = ""
    _push(win, {"__dialog__": "persona", "index": idx,
                "system_name": system, "text": text})


def _do_persona_save(win, controller, idx, text):
    pets = controller.pets if controller is not None else []
    if not (0 <= idx < len(pets)):
        win._toast("宠物不存在", True)
        return
    system = pets[idx].get("system_name", "")
    try:
        path = _persona_path(system)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text or "")
    except Exception:
        import traceback
        traceback.print_exc()
        win._toast("人设保存失败", True)
        return
    win._toast("人设已保存 ✓")


def _do_memory_load(win, controller, idx):
    """读取该宠物的画像记忆（memory.json）→ 弹层展示。"""
    pets = controller.pets if controller is not None else []
    if not (0 <= idx < len(pets)):
        return
    system = pets[idx].get("system_name", "")
    data = load_memory(system)
    _push(win, {"__dialog__": "memory", "index": idx, "system_name": system,
                "items": data["profile"]["items"],
                "types": TYPE_LABELS, "statuses": STATUS_LABELS})


def _do_memory_save(win, controller, idx, items):
    """全量保存画像记忆。服务端规范化（replace_profile_items）：已有条目保留来源/创建日，
    新条目记 source=人；空文本剔除。删除由前端 showConfirm 确认后以「不在列表中」表达。"""
    pets = controller.pets if controller is not None else []
    if not (0 <= idx < len(pets)):
        win._toast("宠物不存在", True)
        return
    system = pets[idx].get("system_name", "")
    try:
        res = replace_profile_items(system, items)
    except Exception:
        import traceback
        traceback.print_exc()
        win._toast("记忆保存失败，请查看控制台", True)
        return
    if res.get("ok"):
        msg = "记忆已保存 ✓（%d 条" % res.get("count", 0)
        if res.get("dropped"):
            msg += "，%d 条空内容已忽略" % res.get("dropped")
        win._toast(msg + "）")
    else:
        win._toast("记忆保存失败，请查看控制台", True)


def _memory_export_md(system_name, display_name):
    """画像人读视图（A 方案 2026-09-07）：把 confirmed 画像按 type 分组拼成 Markdown 概览。
    只含已确认（人读真源不掺待审/已忽略）；存储本体 memory.json 不动。"""
    import datetime
    items = load_memory(system_name)["profile"]["items"]
    confirmed = [it for it in items
                 if it.get("status") == "confirmed" and (it.get("text") or "").strip()]
    if not confirmed:
        return None
    groups = {}
    for it in confirmed:
        groups.setdefault(it.get("type") or "other", []).append(it)
    today = datetime.date.today().isoformat()
    lines = [
        "# 画像概览 · %s" % (display_name or system_name),
        "",
        "> %s · %d 条已确认画像（源：%s）。机器蒸馏的新判断以「待审」留在记忆弹层，审定确认后才进入本概览。" % (
            today, len(confirmed), system_name or ""),
        "",
    ]
    for key in PROFILE_TYPES:
        if key not in groups:
            continue
        label = TYPE_LABELS.get(key, key)
        lines.append("## %s（%d）" % (label, len(groups[key])))
        for it in groups[key]:
            src = it.get("source") or ""
            date = str(it.get("created") or "")[:10]
            attr = " · ".join(x for x in (date and ("%s" % date), src and ("来源 %s" % src)) if x)
            lines.append("- %s%s" % ((it.get("text") or "").strip(),
                                     ("（%s）" % attr) if attr else ""))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _copy_to_pasteboard(text):
    """写入系统剪贴板（AppKit lazy import，仅 App 内路径触发）。"""
    try:
        import AppKit
        pb = AppKit.NSPasteboard.generalPasteboard()
        pb.clearContents()
        pb.setString_forType_(text, AppKit.NSPasteboardTypeString)
        return True
    except Exception:
        return False


def _do_memory_export(win, controller, idx):
    """画像人读视图：confirmed 画像 → Markdown 概览 → 系统剪贴板 + toast。"""
    pets = controller.pets if controller is not None else []
    if not (0 <= idx < len(pets)):
        win._toast("宠物不存在", True)
        return
    pet = pets[idx]
    system = pet.get("system_name", "")
    md = _memory_export_md(system, pet.get("display_name") or "")
    if md is None:
        win._toast("暂无已确认画像：请先在记忆弹层把「待审」条目审定后再复制概览", True)
        return
    if _copy_to_pasteboard(md):
        win._toast("画像概览已复制 ✓（粘贴到笔记/知识库即可）")
    else:
        win._toast("剪贴板写入失败", True)


def _do_image(win, controller, idx):
    """编辑图片：原生选图面板 → 缩放 200x200 → photo.png。"""
    pets = controller.pets if controller is not None else []
    if not (0 <= idx < len(pets)):
        win._toast("宠物不存在", True)
        return
    pet = pets[idx]
    dest_path = os.path.join(ASSETS_DIR, pet.get("system_name", ""), "photo.png")

    def _on_pick(src_path):
        try:
            import AppKit
            import Foundation
            img = AppKit.NSImage.alloc().initWithContentsOfFile_(src_path)
            if not img:
                win._toast("无法读取所选图片", True)
                return
            new_img = AppKit.NSImage.alloc().initWithSize_(Foundation.NSMakeSize(200, 200))
            new_img.lockFocus()
            img.drawInRect_(Foundation.NSMakeRect(0, 0, 200, 200))
            new_img.unlockFocus()
            tiff = new_img.TIFFRepresentation()
            bmp = AppKit.NSBitmapImageRep.imageRepWithData_(tiff)
            png = bmp.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None)
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            png.writeToFile_atomically_(dest_path, True)
            win._toast("图片已更新 ✓")
            _refresh(win, controller)
        except Exception:
            import traceback
            traceback.print_exc()
            win._toast("图片处理失败，请查看控制台", True)

    win._pick_file_sheet(allowed_types=["png", "jpg", "jpeg"], on_pick=_on_pick)


def _do_action_list(win, controller, idx):
    """打开该宠物的「原子动作管理」Web 页（Web 化迁移时遗漏入口，本次补回）。"""
    pets = controller.pets if controller is not None else []
    if not (0 <= idx < len(pets)):
        win._toast("宠物不存在", True)
        return
    pet = pets[idx]
    system = pet.get("system_name", "")
    display_name = pet.get("display_name", "")
    try:
        from web_pages.base import WebPageWindow
        from web_pages import action_list  # noqa: F401
        ctx = {
            "controller": controller,
            "pet_system": system,
            "display_name": display_name,
            "parent_frame": None,
        }
        f = win.frame()
        if f is not None:
            ctx["parent_frame"] = (f.origin.x, f.origin.y, f.size.width, f.size.height)
        win2 = WebPageWindow.alloc().initWithPage_context_("action_list", ctx)
        if win2 is not None:
            win2.setTitle_("原子动作管理 - " + display_name)
    except Exception:
        import traceback
        traceback.print_exc()
        win._toast("打开原子动作管理失败，请查看控制台", True)


def _do_sequence(win, controller, idx):
    """打开该宠物的「动作序列管理」Web 页（同右键入口）。"""
    pets = controller.pets if controller is not None else []
    if not (0 <= idx < len(pets)):
        win._toast("宠物不存在", True)
        return
    pet = pets[idx]
    system = pet.get("system_name", "")
    display_name = pet.get("display_name", "")
    try:
        from web_pages.base import WebPageWindow
        from web_pages import sequence  # noqa: F401
        ctx = {
            "controller": controller,
            "pet_system": system,
            "display_name": display_name,
            "parent_frame": None,
        }
        f = win.frame()
        if f is not None:
            ctx["parent_frame"] = (f.origin.x, f.origin.y, f.size.width, f.size.height)
        if controller is not None and pet.get("status") == "active":
            w = controller.windows.get(system)
            if w is not None and getattr(w, "contentView", None) is not None:
                v = w.contentView()
                if getattr(v, "pet", None) is not None:
                    ctx["pet_view"] = v
        win2 = WebPageWindow.alloc().initWithPage_context_("sequence", ctx)
        if win2 is not None:
            win2.setTitle_("动作序列管理 - " + display_name)
    except Exception:
        import traceback
        traceback.print_exc()
        win._toast("打开动作序列管理失败，请查看控制台", True)


def handle(win, controller, msg):
    action = msg.get("action")
    idx = msg.get("index")
    try:
        idx = int(idx) if idx is not None else -1
    except (TypeError, ValueError):
        idx = -1
    if action == "toggle":
        _do_toggle(win, controller, idx)
    elif action == "rename":
        _do_rename(win, controller, idx, msg.get("name"))
    elif action == "delete":
        _do_delete(win, controller, idx)
    elif action == "add":
        _do_add(win, controller, msg.get("display_name"), msg.get("system_name"))
    elif action == "persona_load":
        _do_persona_load(win, controller, idx)
    elif action == "persona_save":
        _do_persona_save(win, controller, idx, msg.get("text"))
    elif action == "memory_load":
        _do_memory_load(win, controller, idx)
    elif action == "memory_save":
        _do_memory_save(win, controller, idx, msg.get("items"))
    elif action == "memory_export":
        _do_memory_export(win, controller, idx)
    elif action == "image":
        _do_image(win, controller, idx)
    elif action == "action_list":
        _do_action_list(win, controller, idx)
    elif action == "sequence":
        _do_sequence(win, controller, idx)
    elif action == "reload":
        _refresh(win, controller)
    elif action == "close":
        win._close()


register_page("pet_manager", "管理宠物", "pet_manager.html", 960, 760, sys.modules[__name__])
