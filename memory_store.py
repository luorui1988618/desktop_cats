# memory_store.py — L3-A 私有记忆存储层（记忆系统阶段 2）
# ------------------------------------------------------------------
# 载体（对齐 MVP说明V11.0-记忆系统设计方案《写侧设计（阶段 2）》章）：
#   · 画像   → assets/<宠物>/memory.json   （per-pet，随宠物走）
#   · 人格   → 沿用既有 assets/<宠物>/persona.txt（仅人写，本模块不并入）
#   · 技能经验 → assets/shared/experience.json（全局，批次③落地，本模块不含）
# 约束：纯标准库，零第三方依赖（与 memory_retrieval 同约束，app venv 无网络装包）。
#
# 批次②新增：顶层 `distill` 段（蒸馏水位 rounds/ended，UI 不展示）；
# notes.entries 为会话纪要环形容器（批次②由蒸馏写入，UI 不展示）。
# 质量门 / LLM 蒸馏在 memory_distill.py（生成侧），本模块只做存储侧。
# 记忆任务审计：写入口（add_item / replace_profile_items / update_item / append_note）
# 成功落盘后经 memory_audit.record 留痕（enabled 由 config.memory.audit 控制，
# 失败仅 WARN 不阻断业务；per-pet 与全局任务均记，DB 全局 audit.db）。
# ------------------------------------------------------------------
import io
import json
import os
import time
import uuid

import memory_audit  # noqa: F401（延迟拉入仅埋点用；失败由 record 内部吞掉）

ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
MEMORY_FILE = "memory.json"
MEMORY_VERSION = 1

# ---- 画像条目类型（与 V11 蒸馏候选类型对齐）----
PROFILE_TYPES = ["preference", "aversion", "habit", "commitment", "fact", "other"]
TYPE_LABELS = {
    "preference": "偏好",
    "aversion": "忌讳",
    "habit": "习惯",
    "commitment": "承诺",
    "fact": "事实",
    "other": "其他",
}

# ---- 条目状态机：蒸馏写入 candidate（待审），人审定 confirmed / rejected ----
PROFILE_STATUSES = ["candidate", "confirmed", "rejected"]
STATUS_LABELS = {
    "candidate": "待审",
    "confirmed": "已确认",
    "rejected": "已忽略",
}

_TEXT_MAX = 500
_SOURCE_MAX = 20
_SUMMARY_MAX = 300   # 会话纪要单条上限（V11：≤300 字）


def memory_path(system_name):
    """画像载体路径。system_name 对应 assets 下的宠物目录名。"""
    return os.path.join(ASSETS_DIR, system_name or "", MEMORY_FILE)


def empty_memory():
    """默认结构。notes.entries 为会话纪要环形容器；distill 为蒸馏水位（均批次②写入）。"""
    return {
        "version": MEMORY_VERSION,
        "updated_at": _now_str(),
        "profile": {"items": []},
        "notes": {"entries": []},
        "distill": {"rounds": {}, "ended": {}},
    }


def _now_str():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _audit_record(task, pet, **kw):
    """记忆任务审计薄封装：失败由 memory_audit 内部吞掉，绝不抛给存储层。"""
    try:
        memory_audit.record(task, pet=pet, **kw)
    except Exception:
        pass


def _today_str():
    return time.strftime("%Y-%m-%d")


def new_item_id():
    return "m-" + uuid.uuid4().hex[:8]


def load_memory(system_name):
    """读画像载体；缺失 / 损坏回退默认结构。永不抛异常。"""
    data = empty_memory()
    path = memory_path(system_name)
    if os.path.exists(path):
        try:
            with io.open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                data.update(raw)
        except Exception as e:
            print("[WARN] memory.json 读取失败(%s): %s" % (system_name, e))
    _ensure_schema(data)
    return data


def save_memory(system_name, data):
    """原子写（tmp + os.replace）。返回 bool。"""
    try:
        path = memory_path(system_name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data["version"] = MEMORY_VERSION
        data["updated_at"] = _now_str()
        tmp = path + ".tmp"
        with io.open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except Exception as e:
        print("[WARN] memory.json 保存失败(%s): %s" % (system_name, e))
        return False


def _ensure_schema(data):
    """结构自愈：profile.items 逐条规范化（防手改损坏 / 旧数据）；notes 补默认。"""
    profile = data.get("profile")
    if not isinstance(profile, dict):
        data["profile"] = {"items": []}
        profile = data["profile"]
    items = profile.get("items")
    if not isinstance(items, list):
        profile["items"] = []
        return
    clean = []
    for it in items:
        if not isinstance(it, dict):
            continue
        text = str(it.get("text") or "").strip()
        if not text:
            continue
        t = it.get("type")
        s = it.get("status")
        clean.append({
            "id": str(it.get("id") or new_item_id()),
            "type": t if t in PROFILE_TYPES else "fact",
            "text": text[:_TEXT_MAX],
            "status": s if s in PROFILE_STATUSES else "candidate",
            "source": str(it.get("source") or "人")[:_SOURCE_MAX],
            "created": str(it.get("created") or _today_str()),
            "updated": str(it.get("updated") or _today_str()),
        })
    profile["items"] = clean
    notes = data.get("notes")
    if not isinstance(notes, dict):
        data["notes"] = {"entries": []}
    entries = data["notes"].get("entries")
    if not isinstance(entries, list):
        data["notes"]["entries"] = []
        entries = data["notes"]["entries"]
    # 纪要条目规范化（批次②写入；防手改损坏）
    clean_notes = []
    for it in entries:
        if not isinstance(it, dict):
            continue
        summary = str(it.get("summary") or "").strip()
        if not summary:
            continue
        clean_notes.append({
            "id": str(it.get("id") or new_item_id()),
            "summary": summary[:_SUMMARY_MAX],
            "source": str(it.get("source") or "主Agent")[:_SOURCE_MAX],
            "created": str(it.get("created") or _today_str()),
            "updated": str(it.get("updated") or _today_str()),
        })
    data["notes"]["entries"] = clean_notes
    # 蒸馏水位（批次②：rounds=轮次蒸馏已推进到的 user 轮数；ended=结束蒸馏水位）
    distill = data.get("distill")
    if not isinstance(distill, dict):
        data["distill"] = {"rounds": {}, "ended": {}}
        distill = data["distill"]
    for key in ("rounds", "ended"):
        val = distill.get(key)
        if not isinstance(val, dict):
            distill[key] = {}


def profile_items(system_name):
    """画像条目列表（规范化后）。"""
    return load_memory(system_name)["profile"]["items"]


def counts(system_name):
    """供 UI 摘要：总数 + 按状态分布。"""
    items = profile_items(system_name)
    by_status = {}
    for it in items:
        by_status[it["status"]] = by_status.get(it["status"], 0) + 1
    return {"total": len(items), "by_status": by_status}


def add_item(system_name, type_, text, source="主Agent", status="candidate"):
    """写侧蒸馏 / 测试共用入口：追加一条画像并落盘。
    返回新条目 dict；参数非法或落盘失败返回 None。"""
    text = (text or "").strip()
    if not text:
        return None
    type_ = type_ if type_ in PROFILE_TYPES else "fact"
    status = status if status in PROFILE_STATUSES else "candidate"
    data = load_memory(system_name)
    item = {
        "id": new_item_id(),
        "type": type_,
        "text": text[:_TEXT_MAX],
        "status": status,
        "source": str(source or "主Agent")[:_SOURCE_MAX],
        "created": _today_str(),
        "updated": _today_str(),
    }
    data["profile"]["items"].append(item)
    if save_memory(system_name, data):
        _audit_record(
            memory_audit.TASK_PROFILE_ADD, system_name,
            action="add", target=item["id"],
            detail={"type": item["type"], "text": item["text"],
                    "status": item["status"], "source": item["source"]},
            source=item["source"])
        return item
    return None


def replace_profile_items(system_name, items):
    """UI 全量保存：用规范化后的条目整体替换 profile.items。
    · 已有 id 的条目保留 created / source（来源不因编辑被篡改）；
    · 无 id 的新条目记 source=「人」、created=今日；
    · 空文本 / 非 dict 条目剔除（dropped 计数）。
    返回 {"ok": bool, "count": int, "dropped": int}。"""
    data = load_memory(system_name)
    existing = {it["id"]: it for it in data["profile"]["items"]}
    clean = []
    dropped = 0
    today = _today_str()
    diff_add, diff_upd, diff_del = [], [], []
    for it in items or []:
        if not isinstance(it, dict):
            dropped += 1
            continue
        text = str(it.get("text") or "").strip()
        if not text:
            dropped += 1
            continue
        id_ = str(it.get("id") or "")
        old = existing.get(id_)
        t = it.get("type")
        s = it.get("status")
        new_item = {
            "id": old["id"] if old else new_item_id(),
            "type": t if t in PROFILE_TYPES else "fact",
            "text": text[:_TEXT_MAX],
            "status": s if s in PROFILE_STATUSES else ("confirmed" if old is None else old["status"]),
            "source": (old or {}).get("source", "人"),
            "created": (old or {}).get("created", today),
            "updated": today,
        }
        if old is None:
            diff_add.append({"type": new_item["type"], "text": new_item["text"],
                             "status": new_item["status"]})
        else:
            changes = []
            if old.get("text") != new_item["text"]:
                changes.append("文本: %s → %s" % (str(old.get("text"))[:40], str(new_item["text"])[:40]))
            if old.get("type") != new_item["type"]:
                changes.append("类型: %s → %s" % (old.get("type"), new_item["type"]))
            if old.get("status") != new_item["status"]:
                changes.append("状态: %s → %s" % (old.get("status"), new_item["status"]))
            if changes:
                diff_upd.append({"id": new_item["id"], "changes": changes})
        clean.append(new_item)
    kept_ids = {it["id"] for it in clean}
    for old_id, old_it in existing.items():
        if old_id not in kept_ids:
            diff_del.append({"id": old_id, "text": str(old_it.get("text"))[:40],
                             "status": old_it.get("status")})
    data["profile"]["items"] = clean
    ok = save_memory(system_name, data)
    if ok:
        _audit_record(
            memory_audit.TASK_PROFILE_SAVE, system_name,
            action="save",
            detail={
                "新增": diff_add[:10], "新增数": len(diff_add),
                "更新": diff_upd[:10], "更新数": len(diff_upd),
                "删除": diff_del[:10], "删除数": len(diff_del),
                "空剔除": dropped,
            },
            source="人")
    return {"ok": ok, "count": len(clean), "dropped": dropped}


# ---- 批次②：蒸馏水位（每会话已推进到的 user 轮数；UI 不展示）----
def _distill_int(value):
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def get_distill_round(system_name, session_id):
    """轮次蒸馏水位：该会话已推进到的有效 user 轮数。"""
    data = load_memory(system_name)
    return _distill_int(data["distill"]["rounds"].get(str(session_id)))


def set_distill_round(system_name, session_id, rounds):
    """推进轮次蒸馏水位并落盘。返回 bool。"""
    data = load_memory(system_name)
    data["distill"]["rounds"][str(session_id)] = _distill_int(rounds)
    return save_memory(system_name, data)


def get_distill_ended(system_name, session_id):
    """会话结束蒸馏水位（防同一会话反复触发全量蒸馏）。"""
    data = load_memory(system_name)
    return _distill_int(data["distill"]["ended"].get(str(session_id)))


def set_distill_ended(system_name, session_id, rounds):
    """记录会话结束蒸馏水位并落盘。返回 bool。"""
    data = load_memory(system_name)
    data["distill"]["ended"][str(session_id)] = _distill_int(rounds)
    return save_memory(system_name, data)


# ---- 批次②：质量门 UPDATE / 纪要环形 ----
def update_item(system_name, item_id, text=None, type_=None, status=None):
    """质量门 UPDATE 落盘：精修已有画像条目。

    · 目标须为 candidate（蒸馏产物）——人已审定的 confirmed / rejected
      模型不得改动（「模型从不悄悄改画像」）；
    · 未命中 / 目标非 candidate / 新文本为空 → 返回 None（不修改）。
    返回更新后的条目 dict；失败返回 None。"""
    if not item_id:
        return None
    text = (text or "").strip() if text is not None else None
    if text is not None and not text:
        return None
    data = load_memory(system_name)
    target = None
    for it in data["profile"]["items"]:
        if it["id"] == item_id:
            target = it
            break
    if target is None or target["status"] != "candidate":
        return None
    _before = {"text": target.get("text"), "type": target.get("type"),
               "status": target.get("status")}
    if text is not None:
        target["text"] = text[:_TEXT_MAX]
    if type_ is not None:
        target["type"] = type_ if type_ in PROFILE_TYPES else "fact"
    if status is not None:
        target["status"] = status if status in PROFILE_STATUSES else target["status"]
    target["updated"] = _today_str()
    if save_memory(system_name, data):
        _audit_record(
            memory_audit.TASK_PROFILE_UPDATE, system_name,
            action="update", target=item_id,
            detail={"before": _before,
                    "after": {"text": target.get("text"), "type": target.get("type"),
                              "status": target.get("status")}},
            source="主Agent")
        return target
    return None


def append_note(system_name, summary, source="主Agent", max_entries=20):
    """会话纪要环形写入 notes.entries。

    · summary 空 → None；超长截断 _SUMMARY_MAX；
    · 同 summary 已存在（同会话重蒸）→ 仅更新时间戳，不重复入列；
    · 超出 max_entries 时淘汰最老（环形），来源记 source（默认主Agent）。
    返回新/命中 note dict；失败返回 None。"""
    summary = (summary or "").strip()
    if not summary:
        return None
    summary = summary[:_SUMMARY_MAX]
    data = load_memory(system_name)
    entries = data["notes"]["entries"]
    for it in entries:
        if it.get("summary") == summary:
            it["updated"] = _today_str()
            save_memory(system_name, data)
            _audit_record(
                memory_audit.TASK_NOTE_APPEND, system_name,
                action="touch", target=it.get("id"),
                detail={"summary": summary}, source=str(source or "主Agent"))
            return it
    note = {
        "id": new_item_id(),
        "summary": summary,
        "source": str(source or "主Agent")[:_SOURCE_MAX],
        "created": _today_str(),
        "updated": _today_str(),
    }
    entries.append(note)
    try:
        cap = max(1, int(max_entries or 20))
    except (TypeError, ValueError):
        cap = 20
    evicted = 0
    if len(entries) > cap:
        evicted = len(entries) - cap
        del entries[:len(entries) - cap]
    if save_memory(system_name, data):
        _audit_record(
            memory_audit.TASK_NOTE_APPEND, system_name,
            action="append", target=note.get("id"),
            detail={"summary": summary, "evicted": evicted, "cap": cap},
            source=str(source or "主Agent"))
        return note
    return None


def notes_items(system_name):
    """纪要条目列表（规范化后，新→旧排序）。

    V11 收尾起为聊天窗「上次聊过…」短程回忆区的数据源（chat_session._push_notes 推送）。
    仅含已落盘纪要，不含 candidate（与检索端 exclude_candidate 一致，防记忆自证）。"""
    data = load_memory(system_name)
    return list(reversed(data["notes"]["entries"]))


if __name__ == "__main__":
    # 冒烟自测：不落真实宠物目录（用临时目录）
    import tempfile

    _tmp = tempfile.mkdtemp(prefix="memtest_")
    orig = ASSETS_DIR
    ASSETS_DIR = os.path.join(_tmp, "assets")
    # 审计 DB 也指到临时目录，避免自测污染真实 audit.db
    orig_audit_db = memory_audit.DB_PATH
    memory_audit.DB_PATH = os.path.join(_tmp, "audit.db")
    try:
        m = empty_memory()
        print("default schema keys:", sorted(m.keys()), "| items:", len(m["profile"]["items"]))
        it = add_item("测试猫", "preference", "  喜欢简洁回答  ")
        print("add_item ->", it["type"], it["text"], it["status"], "| source:", it["source"])
        print("file exists:", os.path.exists(memory_path("测试猫")))
        raw = json.load(io.open(memory_path("测试猫"), encoding="utf-8"))
        print("persisted items:", len(raw["profile"]["items"]), "| version:", raw["version"])
        res = replace_profile_items("测试猫", [
            {"id": it["id"], "type": "preference", "text": "喜欢简洁回答（改）", "status": "confirmed"},
            {"id": "", "type": "habit", "text": "晚上十点前在线", "status": "confirmed"},
            {"id": "", "type": "fact", "text": "   ", "status": "confirmed"},   # 应 dropped
            {"type": "bogus", "text": "非法类型应回落 fact", "status": "weird"},  # 回落
            "not-a-dict",  # 应 dropped
        ])
        print("replace ->", res)
        items = profile_items("测试猫")
        for x in items:
            print("  -", x["type"], "|", x["status"], "|", x["source"], "|", x["text"][:20], "| created:", x["created"])
        print("counts:", counts("测试猫"))

        # ---- 批次② API smoke ----
        cand = add_item("测试猫", "preference", "候选人：喜欢暖色系", status="candidate")
        cand_id = cand["id"]
        # update_item：candidate 可精修
        upd = update_item("测试猫", cand_id, text="候选人：喜欢暖色系与木质家具")
        print("update candidate ->", upd["text"][:24], "| status:", upd["status"], "| updated:", upd["updated"])
        # update_item：confirmed 不可被模型改
        conf_id = next(x["id"] for x in profile_items("测试猫") if x["status"] == "confirmed")
        noop = update_item("测试猫", conf_id, text="不许改")
        print("update confirmed ->", noop, "(应为 None，模型不得改动已审定内容)")
        # 水位
        print("round0/ended0:", get_distill_round("测试猫", "s1"), get_distill_ended("测试猫", "s1"))
        set_distill_round("测试猫", "s1", 12)
        set_distill_ended("测试猫", "s1", 15)
        print("round1/ended1:", get_distill_round("测试猫", "s1"), get_distill_ended("测试猫", "s1"))
        # 纪要环形：写入 3 条，cap=2 → 最老淘汰；同 summary 命中去重
        n1 = append_note("测试猫", "纪要A：聊了天气", max_entries=2)
        n2 = append_note("测试猫", "纪要B：聊了猫粮", max_entries=2)
        n3 = append_note("测试猫", "纪要C：聊了散步", max_entries=2)
        n1b = append_note("测试猫", "纪要C：聊了散步", max_entries=2)  # 应命中 n3（同 summary）
        print("notes after ring:", len(notes_items("测试猫")), "| 命中去重 id 相同:", n3["id"] == n1b["id"])
        for x in notes_items("测试猫"):
            print("  note:", x["summary"][:20], "|", x["source"])
        raw2 = json.load(io.open(memory_path("测试猫"), encoding="utf-8"))
        print("persisted keys:", sorted(raw2.keys()), "| distill keys:", sorted(raw2["distill"].keys()))
    finally:
        ASSETS_DIR = orig
        memory_audit.DB_PATH = orig_audit_db
