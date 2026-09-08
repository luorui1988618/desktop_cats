# experience_store.py — 技能经验库（记忆系统阶段 2 批次③）
# ------------------------------------------------------------------
# 载体（对齐 MVP说明V11.0-记忆系统设计方案《存储逻辑》表）：
#   · 技能经验 → assets/shared/experience.json（**全宠物共用一份**，跨会话、跨宠物）
#   · 与画像（assets/<宠物>/memory.json，per-pet）分域，本模块只碰全局经验。
# 内容：一条经验 = 做了什么 + 关键参数 + 结果 + 坑（来源 = 触发技能名）。
# 状态机：candidate（蒸馏待审）/ confirmed / rejected（人审定）；
#         archived（人主动「归档到 Obsidian」后置位，obsidian_path 指向目标 md）。
# 归属标记：`[日期·来源]`，例 `[2026-09-06·记账技能]`（created 拼接 source 展示）。
# 约束：纯标准库，零第三方依赖；原子写（tmp + os.replace）；损坏回退。
#       写入口埋 memory_audit（exp_add/update/remove/archive），失败仅 WARN 不阻断。
# ------------------------------------------------------------------
import io
import json
import os
import time
import uuid

import memory_audit

# 与 memory_store 同根：desktop_cats/assets（模块级可换，自测隔离用临时目录）。
HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(HERE, "assets")
SHARED_DIR = os.path.join(ASSETS_DIR, "shared")
EXPERIENCE_FILE = "experience.json"

EXPERIENCE_VERSION = 1

_TEXT_MAX = 300      # 经验正文（做什么 + 关键参数 + 结果 + 坑）
_TITLE_MAX = 40      # 短标题
_SKILL_MAX = 40      # 技能 / 工具名
_SOURCE_MAX = 60     # source 存触发技能名 / 工具名

STATUSES = ("candidate", "confirmed", "rejected")


def _now_str():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _today_str():
    return time.strftime("%Y-%m-%d")


def _new_id():
    return uuid.uuid4().hex[:12]


def experience_path():
    """全局经验载体路径（assets/shared/experience.json）。"""
    return os.path.join(SHARED_DIR, EXPERIENCE_FILE)


def empty_experience():
    return {"version": EXPERIENCE_VERSION, "updated_at": _now_str(), "items": []}


def load_experience():
    """读全局经验库；缺失/损坏回退默认空结构（不抛）。"""
    path = experience_path()
    if not os.path.exists(path):
        return empty_experience()
    try:
        with io.open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("顶层非对象")
        _ensure_schema(data)
        return data
    except Exception as e:
        print("[WARN] experience_store 读经验库失败（回退空结构）: %s" % e)
        return empty_experience()


def _ensure_schema(data):
    data.setdefault("version", EXPERIENCE_VERSION)
    data.setdefault("updated_at", _now_str())
    if not isinstance(data.get("items"), list):
        data["items"] = []
    clean = []
    for it in data["items"]:
        if not isinstance(it, dict):
            continue
        text = str(it.get("text") or "").strip()
        if not text:
            continue
        it["id"] = str(it.get("id") or _new_id())
        it["skill"] = str(it.get("skill") or "通用")[:_SKILL_MAX]
        it["title"] = str(it.get("title") or "")[:_TITLE_MAX]
        it["text"] = text[:_TEXT_MAX]
        st = it.get("status")
        it["status"] = st if st in STATUSES else "candidate"
        it["source"] = str(it.get("source") or "")[:_SOURCE_MAX]
        it.setdefault("archived", False)
        it.setdefault("archived_at", "")
        it.setdefault("obsidian_path", "")
        it.setdefault("created", _today_str())
        it.setdefault("updated", _today_str())
        clean.append(it)
    data["items"] = clean
    return data


def save_experience(data):
    """原子写：先写 tmp 再 os.replace，避免半截文件。"""
    path = experience_path()
    try:
        d = os.path.dirname(path)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        data["updated_at"] = _now_str()
        tmp = path + ".tmp"
        with io.open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except Exception as e:
        print("[WARN] experience_store 写经验库失败:", e)
        return False


def items():
    """全部经验条目（列表，已按 updated 倒序）。"""
    data = load_experience()
    rows = list(data.get("items") or [])
    rows.sort(key=lambda x: str(x.get("updated") or ""), reverse=True)
    return rows


def _audit_record(task, **kw):
    try:
        import memory_audit
        memory_audit.record(task, **kw)
    except Exception:
        pass


# ==================== 写入口 ====================
def add_item(skill, title, text, source=""):
    """蒸馏 / 测试共用入口：追加一条经验候选并落盘（status=candidate）。

    skill  触发技能/工具名（记账/金价/PPT…）；title 短标题（可为空）；
    text   经验正文（做什么 + 关键参数 + 结果 + 坑，≤300 字）；
    source 来源技能名（归属标记拼 [created·source]；缺省取 skill）。
    返回新条目 dict；参数非法或落盘失败返回 None。
    """
    text = (text or "").strip()
    if not text:
        return None
    skill = str(skill or "").strip() or "通用"
    src = str(source or "").strip() or skill
    data = load_experience()
    item = {
        "id": _new_id(),
        "skill": skill[:_SKILL_MAX],
        "title": str(title or "")[:_TITLE_MAX],
        "text": text[:_TEXT_MAX],
        "status": "candidate",
        "source": src[:_SOURCE_MAX],
        "archived": False,
        "archived_at": "",
        "obsidian_path": "",
        "created": _today_str(),
        "updated": _today_str(),
    }
    data["items"].append(item)
    if save_experience(data):
        _audit_record(memory_audit.TASK_EXP_ADD, pet="", action="add",
                      target=item["id"],
                      detail={"skill": item["skill"], "title": item["title"]},
                      source="蒸馏" if src == skill else src)
        return item
    return None


def update_item(item_id, skill=None, title=None, text=None, status=None):
    """更新单条经验。None 字段不变；文本去空去重。

    · 蒸馏 UPDATE 合并前必须自行校验 status == candidate（模型不悄悄改人已审定条目）；
    · UI 编辑 / 确认可直接带 status（人审权）。
    返回更新后的条目 dict；不存在 / 落盘失败返回 None。
    """
    data = load_experience()
    for it in data["items"]:
        if it.get("id") != item_id:
            continue
        if text is not None:
            t = str(text or "").strip()
            if not t:
                return None
            it["text"] = t[:_TEXT_MAX]
        if skill is not None:
            s = str(skill or "").strip() or it.get("skill") or "通用"
            it["skill"] = s[:_SKILL_MAX]
        if title is not None:
            it["title"] = str(title or "")[:_TITLE_MAX]
        if status is not None:
            st = status if status in STATUSES else it["status"]
            if st != it["status"]:
                it["status"] = st
        it["updated"] = _today_str()
        if save_experience(data):
            _audit_record(memory_audit.TASK_EXP_UPDATE, pet="", action="update",
                          target=item_id,
                          detail={"skill": it["skill"], "status": it["status"]},
                          source="UI" if status is not None else "蒸馏")
            return it
        return None
    return None


def set_status(item_id, status):
    """人审定：candidate → confirmed / rejected。"""
    if status not in STATUSES:
        return None
    return update_item(item_id, status=status)


def remove_item(item_id):
    """删除单条经验（人主动删；UI 走删除确认弹层）。返回是否成功。"""
    data = load_experience()
    n0 = len(data["items"])
    data["items"] = [it for it in data["items"] if it.get("id") != item_id]
    if len(data["items"]) == n0:
        return False
    if save_experience(data):
        _audit_record(memory_audit.TASK_EXP_REMOVE, pet="", action="delete",
                      target=item_id, source="UI")
        return True
    return False


# ==================== 归档到 Obsidian ====================
def archive_path():
    """归档目标 md 路径：config.memory.experience.archive_path（~ 展开）。"""
    try:
        from config import get_memory_experience_config
        p = (get_memory_experience_config().get("archive_path") or "").strip()
    except Exception:
        p = ""
    if not p:
        p = "~/Documents/AI-怂咪/20-Areas/桌面宠物/技能经验库.md"
    return os.path.expanduser(p)


def _md_heading():
    return (
        "# 技能经验库（桌面宠物 App 归档）\n\n"
        "> 由桌面宠物「技能经验」页一键归档而来；每条带 `[日期·来源]` 归属标记，"
        "可在 Obsidian 直接阅读、补充、编辑。\n\n"
    )


def _append_md(path, item):
    """把一条经验追加进人读 md（归档目标）。返回 (ok, 错误说明)。"""
    try:
        d = os.path.dirname(path)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        old = ""
        if os.path.exists(path):
            with io.open(path, "r", encoding="utf-8") as f:
                old = f.read()
        if not old.strip():
            old = _md_heading()
        else:
            if not old.endswith("\n"):
                old += "\n"
        created = item.get("created") or _today_str()
        src = item.get("source") or item.get("skill") or ""
        tag = "[%s·%s]" % (created, src)
        block = (
            "## %s %s\n\n"
            "- 技能：%s\n"
            "- 经验：%s\n"
            "- 状态：%s\n\n"
            % (tag, item.get("title") or item.get("skill") or "经验",
               item.get("skill") or "通用", item.get("text") or "",
               "已确认" if item.get("status") == "confirmed" else "待审"))
        tmp = path + ".tmp"
        with io.open(tmp, "w", encoding="utf-8") as f:
            f.write(old + block)
        os.replace(tmp, path)
        return True, ""
    except Exception as e:
        return False, str(e)


def archive_item(item_id, archive_path_override=None):
    """人主动「归档到 Obsidian」：把该条经验追加进人读 md，并标记 archived。

    幂等：已归档的条目直接返回 {"ok": True, "already": True}（不重复写文件）。
    返回 {"ok": bool, "already": bool, "error": ""}。
    """
    data = load_experience()
    for it in data["items"]:
        if it.get("id") != item_id:
            continue
        if it.get("archived"):
            return {"ok": True, "already": True, "error": ""}
        target = archive_path_override or archive_path()
        ok, err = _append_md(target, it)
        if not ok:
            return {"ok": False, "already": False, "error": err or "写入失败"}
        it["archived"] = True
        it["archived_at"] = _today_str()
        it["obsidian_path"] = target
        it["updated"] = _today_str()
        if save_experience(data):
            _audit_record(memory_audit.TASK_EXP_ARCHIVE, pet="", action="archive",
                          target=item_id,
                          detail={"path": target, "skill": it["skill"],
                                  "title": it["title"]},
                          source="UI")
            return {"ok": True, "already": False, "error": ""}
        return {"ok": False, "already": False, "error": "经验库写回失败"}
    return {"ok": False, "already": False, "error": "条目不存在"}


if __name__ == "__main__":
    # 冒烟自测：临时 assets + 临时 audit DB，不碰真实数据
    import tempfile
    _tmp = tempfile.mkdtemp(prefix="expstore_")
    orig_assets = ASSETS_DIR
    orig_shared = SHARED_DIR
    ASSETS_DIR = os.path.join(_tmp, "assets")
    SHARED_DIR = os.path.join(ASSETS_DIR, "shared")
    import memory_audit
    orig_db = memory_audit.DB_PATH
    memory_audit.DB_PATH = os.path.join(_tmp, "audit.db")
    try:
        print("path:", experience_path())
        # 1) add_item
        it = add_item("记账技能", "带图记账要传 images", "记一笔带小票的账时，参数需传图片路径数组；否则模型会假装成功但实际不写库。",
                      source="记账技能")
        print("add:", it is not None, "| status:", it["status"],
              "| source:", it["source"])
        # 2) update / set_status
        item2 = add_item("金价技能", None, "金价查询返回历史序列，展示需自行截断", source="金价技能")
        print("add2:", item2 is not None)
        up = update_item(it["id"], title="带图记账传 images", status="confirmed")
        print("update(confirmed):", up is not None and up["status"] == "confirmed")
        print("update 缺id:", update_item("nope", text="新文本") is None)
        # 3) archive_item 幂等 + 目标 md 内容
        res1 = archive_item(it["id"], archive_path_override=os.path.join(_tmp, "技能经验库.md"))
        res2 = archive_item(it["id"], archive_path_override=os.path.join(_tmp, "技能经验库.md"))
        print("archive1:", res1, "| archive2(幂等):", res2)
        md = io.open(os.path.join(_tmp, "技能经验库.md"), encoding="utf-8").read()
        print("md 头:", md.splitlines()[0])
        print("md 含经验:", it["text"][:12] in md)
        # 4) remove_item
        print("remove:", remove_item(item2["id"]))
        # 5) 条目归档标记
        back = next((x for x in items() if x["id"] == it["id"]), None)
        print("归档标记:", back is not None and back["archived"] and bool(back["obsidian_path"]))
        # 6) audit 落库
        res = memory_audit.query({}, 0)
        print("audit total:", res["total"])
        for r in res["rows"]:
            print("  -", r["task"], "|", r["action"])
        # 7) load 损坏回退（放最后：损坏即丢，回退空结构）
        p = experience_path()
        with io.open(p, "w", encoding="utf-8") as f:
            f.write("{bad json")
        print("损坏回退 items:", len(items()))
    finally:
        ASSETS_DIR = orig_assets
        SHARED_DIR = orig_shared
        memory_audit.DB_PATH = orig_db
