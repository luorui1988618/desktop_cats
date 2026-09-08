# web_pages/experience.py
# 技能经验库页（记忆系统阶段 2 批次③；全局共享 assets/shared/experience.json）
# 功能：经验列表（蒸馏候选 / 人审定）+ 筛选（技能/状态/关键字）+ 操作：
#   新增 / 编辑 / 确认（candidate→confirmed）/ 忽略（candidate→rejected）/
#   删除（danger 确认）/ 归档到 Obsidian（人主动发布，带 [日期·来源]）。
# 数据源：experience_store.py（读 + 写，写入口自带 memory_audit 留痕）。
# 交互：load_data 注入全量条目（经验量小，不分页）；操作由前端 bridge →
#   handle → 查改 → evaluateJavaScript 推送 window.applyData 刷新。
import sys
import json

from web_pages.base import register_page

STATUS_TEXT = {
    "candidate": "待审",
    "confirmed": "已确认",
    "rejected": "已忽略",
    "archived": "已归档",
}


def _push(win, fn_name, obj):
    try:
        js = "window.%s && window.%s(%s);" % (
            fn_name, fn_name, json.dumps(obj, ensure_ascii=True))
        win._webview.evaluateJavaScript_completionHandler_(js, None)
    except Exception:
        pass


def _payload(win=None, controller=None):
    """页面数据：条目 + 技能集合 + 统计 + 归档目标路径。"""
    import experience_store
    rows = experience_store.items()
    skills = []
    seen = set()
    for r in rows:
        s = (r.get("skill") or "").strip() or "通用"
        if s not in seen:
            seen.add(s)
            skills.append(s)
    stats = {"total": len(rows)}
    for r in rows:
        st = r.get("status") or ""
        stats[st] = stats.get(st, 0) + 1
        if r.get("archived"):
            stats["archived"] = stats.get("archived", 0) + 1
    archive_path = experience_store.archive_path()
    return {
        "items": rows,
        "skills": sorted(skills),
        "stats": stats,
        "archive_path": archive_path,
    }


def load_data(win, controller):
    return _payload(win, controller)


def _ok(win, text=None):
    if text:
        win._toast(text)
    _push(win, "applyData", _payload(win, None))


def handle(win, controller, msg):
    action = msg.get("action")
    import experience_store as es

    if action == "save":
        # 新增（无 id）或编辑（有 id）单条
        it = msg.get("item") or {}
        item_id = str(it.get("id") or "")
        skill = (it.get("skill") or "").strip() or "通用"
        title = (it.get("title") or "").strip()
        text = (it.get("text") or "").strip()
        status = it.get("status")
        if not text:
            win._toast("经验内容不能为空", True)
            return
        if len(text) > es._TEXT_MAX:
            win._toast("经验内容超长（≤%d 字）" % es._TEXT_MAX, True)
            return
        if len(title) > es._TITLE_MAX:
            win._toast("标题超长（≤%d 字）" % es._TITLE_MAX, True)
            return
        if len(skill) > es._SKILL_MAX:
            win._toast("技能名超长（≤%d 字）" % es._SKILL_MAX, True)
            return
        if item_id:
            if status in ("confirmed", "rejected", "candidate"):
                updated = es.update_item(item_id, skill=skill, title=title,
                                         text=text, status=status)
            else:
                updated = es.update_item(item_id, skill=skill, title=title, text=text)
            if updated:
                _ok(win, "已保存 ✓")
            else:
                win._toast("保存失败（条目不存在或内容为空）", True)
        else:
            # 新增由人写 → 直接 confirmed
            item = es.add_item(skill, title, text, source="人")
            if item:
                es.set_status(item["id"], status if status in ("confirmed", "candidate") else "confirmed")
                _ok(win, "已新增 ✓")
            else:
                win._toast("新增失败", True)
    elif action == "status":
        item_id = str(msg.get("id") or "")
        status = msg.get("status")
        if status not in ("confirmed", "rejected", "candidate"):
            win._toast("无效状态", True)
            return
        if es.set_status(item_id, status):
            _ok(win, "已确认 ✓" if status == "confirmed" else (
                "已忽略" if status == "rejected" else "已复位待审"))
        else:
            win._toast("操作失败（条目不存在）", True)
    elif action == "remove":
        if es.remove_item(str(msg.get("id") or "")):
            _ok(win, "已删除")
        else:
            win._toast("删除失败（条目不存在）", True)
    elif action == "archive":
        item_id = str(msg.get("id") or "")
        res = es.archive_item(item_id)
        if res.get("ok"):
            if res.get("already"):
                win._toast("该条已归档过", True)
            else:
                win._toast("已归档到 " + es.archive_path())
            _ok(win)
        else:
            win._toast("归档失败：" + (res.get("error") or "未知错误"), True)
    elif action == "close":
        win._close()


register_page(
    "memory_experience", "技能经验库", "experience.html", 980, 720, sys.modules[__name__]
)
