# web_pages/sequence.py
# 宠物动作序列管理页（WKWebView 版，替代 sequence_manager.SequenceManagerWindow 原生窗口）
# 功能等价：序列卡片列表（名称/步骤预览）+ 新增序列 / 编辑步骤(弹层行编辑器) / 改名 / 删除。
# 数据：assets_loader.load_sequences/save_sequences（assets/<系统名>/sequences.json），
#       动作列表 get_available_actions（目录）。
# 桥接动作：add_seq / rename / delete（_confirm_sheet 确认）/ save_steps / reload。
import sys
import json

from assets_loader import load_sequences, save_sequences, get_available_actions
from web_pages.base import register_page


def _pet_refresh(ctx):
    """序列变更后刷新激活中宠物的内存序列（与原生 reload_sequences 一致）。"""
    pet = ctx.get("pet") if ctx else None
    if pet is None and ctx:
        pv = ctx.get("pet_view")
        if pv is not None and getattr(pv, "pet", None) is not None:
            pet = pv.pet
    if pet is not None:
        try:
            pet.reload_sequences()
        except Exception:
            import traceback
            traceback.print_exc()


def _build_payload(ctx):
    ctx = ctx or {}
    pet_system = ctx.get("pet_system") or ""
    seqs = []
    try:
        raw = load_sequences(pet_system) or []
        for s in raw:
            steps = [{"action": a or "", "count": int(c or 0)}
                     for (a, c) in (s.get("steps") or [])]
            seqs.append({"name": s.get("name", ""), "steps": steps})
    except Exception:
        import traceback
        traceback.print_exc()
        seqs = []
    return {
        "pet_system": pet_system,
        "display_name": ctx.get("display_name") or pet_system,
        "actions": get_available_actions(pet_system) if pet_system else [],
        "seqs": seqs,
    }


def load_data(win, controller):
    return _build_payload(win._ctx)


def _push(win, obj):
    try:
        js = "window.applyData(%s);" % json.dumps(obj, ensure_ascii=True)
        win._webview.evaluateJavaScript_completionHandler_(js, None)
    except Exception:
        import traceback
        traceback.print_exc()


def _refresh(win):
    _push(win, _build_payload(win._ctx))


def _persist(ctx, seqs, win):
    pet_system = ctx.get("pet_system") or ""
    try:
        save_sequences(pet_system, seqs)
    except Exception:
        import traceback
        traceback.print_exc()
        win._toast("保存失败，请查看控制台", True)
        return False
    _pet_refresh(ctx)
    return True


def handle(win, controller, msg):
    action = msg.get("action")
    ctx = win._ctx
    seqs = []
    try:
        seqs = load_sequences(ctx.get("pet_system") or "") or []
    except Exception:
        seqs = []
    if action == "add_seq":
        name = "新序列" + str(len(seqs) + 1)
        seqs.append({"name": name, "steps": []})
        if _persist(ctx, seqs, win):
            win._toast("已新增「%s」 ✓" % name)
            _refresh(win)
    elif action == "rename":
        try:
            idx = int(msg.get("idx"))
        except (TypeError, ValueError):
            idx = -1
        name = (msg.get("name") or "").strip()
        if not (0 <= idx < len(seqs)):
            win._toast("序列不存在", True)
            return
        if not name:
            win._toast("名称不能为空", True)
            return
        seqs[idx]["name"] = name
        if _persist(ctx, seqs, win):
            win._toast("已重命名 ✓")
            _refresh(win)
    elif action == "delete":
        try:
            idx = int(msg.get("idx"))
        except (TypeError, ValueError):
            idx = -1
        if not (0 <= idx < len(seqs)):
            win._toast("序列不存在", True)
            return
        seq_name = seqs[idx].get("name", "")
        seqs_bak = seqs

        def _yes():
            try:
                cur = load_sequences(ctx.get("pet_system") or "") or []
            except Exception:
                cur = []
            if 0 <= idx < len(cur):
                del cur[idx]
                if _persist(ctx, cur, win):
                    win._toast("已删除 ✓")
                    _refresh(win)

        win._confirm_sheet(
            "确认删除动作序列「%s」？" % seq_name,
            "删除后该序列将从宠物动作列表中移除。",
            ok_title="删除",
            on_yes=_yes, danger=True)
    elif action == "save_steps":
        try:
            idx = int(msg.get("idx"))
        except (TypeError, ValueError):
            idx = -1
        if not (0 <= idx < len(seqs)):
            win._toast("序列不存在", True)
            return
        steps_in = msg.get("steps") or []
        steps = []
        for s in steps_in:
            if isinstance(s, dict):
                a = (s.get("action") or "").strip()
                try:
                    c = int(s.get("count") or 0)
                except (TypeError, ValueError):
                    c = 0
            else:
                continue
            if a:
                steps.append((a, max(0, c)))
        seqs[idx]["steps"] = steps
        if _persist(ctx, seqs, win):
            win._toast("步骤已保存 ✓")
            _refresh(win)
    elif action == "reload":
        _refresh(win)
    elif action == "close":
        win._close()


register_page("sequence", "动作序列管理", "sequence.html", 1020, 780, sys.modules[__name__])
