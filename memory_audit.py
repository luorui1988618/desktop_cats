# memory_audit.py — 记忆任务审计（记忆系统横切能力，V11 批次② 之后新增）
# ------------------------------------------------------------------
# 目的：把「记忆相关任务」落成可查的审计留痕——任务执行时间 / 任务类型 / 变更内容等，
#       支持所有记忆任务（写侧画像、蒸馏、纪要、水位，读侧检索命中）。
# 载体：并入既有 audit.db（与 AI 审计同库），独立表 memory_task_logs；
#       数据全局共享（横跨 per-pet 画像与全局检索），非 per-pet。
# 配置：config.memory.audit（enabled / include_retrieve / max_entries），
#       访问器 get_memory_audit_config() —— 唯一真源，本模块不读 DEFAULT_CONFIG。
# 约束：纯标准库 + sqlite3，零第三方 / 零 AppKit；DB 路径模块级可换（自测隔离）。
# 语义：record() 失败仅 WARN 不阻断业务（记忆蒸馏/保存照常），绝不影响主链路。
# ------------------------------------------------------------------

import json
import os
import sqlite3
import threading
import time
from datetime import datetime

# 与 audit_logger 同库：项目根 audit.db。模块级可替换（自测隔离用临时库）。
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audit.db")

# 环形清理阈值兜底（实际以 config.memory.audit.max_entries 为准，缺省回落此值）
_DEFAULT_MAX_ENTRIES = 2000

# 任务类型枚举（写侧 + 读侧；前端按此映射中文标签）
TASK_PROFILE_ADD = "profile_add"        # 画像新增（add_item：蒸馏 ADD / 其他程序写入）
TASK_PROFILE_SAVE = "profile_save"      # 画像 UI 全量保存（replace_profile_items，含增/改/删/状态变化）
TASK_PROFILE_UPDATE = "profile_update"  # 画像精修（update_item：蒸馏 UPDATE 合并）
TASK_NOTE_APPEND = "note_append"        # 会话纪要约环形写入（append_note）
TASK_DISTILL_ROUND = "distill_round"    # 轮次蒸馏执行（_round_worker）
TASK_DISTILL_END = "distill_end"        # 会话结束蒸馏执行（_end_worker）
TASK_RETRIEVE = "retrieve"              # 读侧检索命中（RAG 注入点，受双重开关控制）
# 批次③ 技能经验库（全局共享 assets/shared/experience.json）
TASK_EXP_ADD = "exp_add"                # 经验条目新增（蒸馏 ADD / 程序写入）
TASK_EXP_UPDATE = "exp_update"          # 经验条目精修（update_item：蒸馏 UPDATE 或 UI 编辑）
TASK_EXP_REMOVE = "exp_remove"          # 经验条目删除（UI）
TASK_EXP_ARCHIVE = "exp_archive"        # 归档到 Obsidian（人主动发布，带 [日期·来源]）
TASK_EXP_DISTILL = "exp_distill"        # 技能经验蒸馏执行（经验 worker）
# 项目域（assets/shared/projects/<key>/，per-project L2 记录候选）
TASK_PROJ_ADD = "proj_add"              # 项目记录候选新增（蒸馏 ADD / 人写）
TASK_PROJ_UPDATE = "proj_update"        # 项目记录候选精修（蒸馏 UPDATE / UI 编辑）
TASK_PROJ_CONFIRM = "proj_confirm"      # 人审：确认候选
TASK_PROJ_REJECT = "proj_reject"        # 人审：忽略（rejected）候选
TASK_PROJ_REMOVE = "proj_remove"        # 人删候选
TASK_PROJ_ARCHIVE = "proj_archive"      # 归档到项目 notes_file（人主动发布）
TASK_PROJ_DISTILL = "proj_distill"      # 项目记录蒸馏执行（项目 worker）

ALL_TASKS = [
    TASK_PROFILE_ADD, TASK_PROFILE_SAVE, TASK_PROFILE_UPDATE,
    TASK_NOTE_APPEND, TASK_DISTILL_ROUND, TASK_DISTILL_END, TASK_RETRIEVE,
    TASK_EXP_ADD, TASK_EXP_UPDATE, TASK_EXP_REMOVE, TASK_EXP_ARCHIVE,
    TASK_EXP_DISTILL,
    TASK_PROJ_ADD, TASK_PROJ_UPDATE, TASK_PROJ_CONFIRM, TASK_PROJ_REJECT,
    TASK_PROJ_REMOVE, TASK_PROJ_ARCHIVE, TASK_PROJ_DISTILL,
]

_INSERT_LOCK = threading.Lock()


def _now_ms():
    return datetime.now().isoformat(timespec="milliseconds")


def _audit_cfg():
    """读 config.memory.audit；任何异常回落内置默认（enabled 保守为 False，避免误开）。"""
    try:
        from config import get_memory_audit_config
        cfg = get_memory_audit_config() or {}
    except Exception:
        cfg = {}
    enabled = bool(cfg.get("enabled", False))
    try:
        max_entries = max(1, int(cfg.get("max_entries") or _DEFAULT_MAX_ENTRIES))
    except (TypeError, ValueError):
        max_entries = _DEFAULT_MAX_ENTRIES
    return {
        "enabled": enabled,
        "include_retrieve": bool(cfg.get("include_retrieve", True)),
        "max_entries": max_entries,
    }


def is_enabled():
    """审计总开关（读全局配置）。"""
    return _audit_cfg()["enabled"]


def is_retrieve_included():
    """是否记录读侧检索命中（还需 RAG enabled 双重控制）。"""
    cfg = _audit_cfg()
    return cfg["enabled"] and cfg["include_retrieve"]


def _table_sql():
    return """
        CREATE TABLE IF NOT EXISTS memory_task_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            pet TEXT,
            task TEXT NOT NULL,
            action TEXT,
            target TEXT,
            detail TEXT,
            source TEXT,
            duration_ms REAL,
            status TEXT
        )
    """


def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


def _init_table(conn):
    conn.execute(_table_sql())
    conn.commit()


def record(task, pet="", action="", target="", detail=None, source="",
           duration_ms=None, status="success"):
    """记录一条记忆任务审计。所有参数可空；失败仅 WARN，绝不抛给业务。

    task    任务类型（TASK_* 枚举）；pet 宠物目录名（全局任务可留空）；
    action  变更动作短词（add/update/delete/confirm/reject/append/retrieve/…）；
    target  变更对象 id（条目 id / 会话 id / 检索语料名等）；
    detail  变更内容（dict → JSON 落库；展示层解析），如 {"before":..,"after":..}；
    source  来源（人 / 主Agent / 蒸馏 / 检索）；
    status  success / failed / skipped。
    """
    try:
        cfg = _audit_cfg()
        if not cfg["enabled"]:
            return
        if isinstance(detail, dict):
            detail_json = json.dumps(detail, ensure_ascii=False, default=str)
        else:
            detail_json = str(detail or "")
        if len(detail_json) > 4000:
            detail_json = detail_json[:4000] + "...(截断)"
        with _INSERT_LOCK:
            conn = _connect()
            try:
                _init_table(conn)
                conn.execute(
                    "INSERT INTO memory_task_logs "
                    "(ts, pet, task, action, target, detail, source, duration_ms, status) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (_now_ms(), str(pet or ""), str(task), str(action or ""),
                     str(target or ""), detail_json, str(source or ""),
                     duration_ms, str(status or "success")))
                # 环形清理：超出 max_entries 淘汰最老
                try:
                    max_entries = cfg["max_entries"]
                except KeyError:
                    max_entries = _DEFAULT_MAX_ENTRIES
                if max_entries and max_entries > 0:
                    row = conn.execute(
                        "SELECT COUNT(*) FROM memory_task_logs").fetchone()
                    if row and row[0] > max_entries:
                        keep = conn.execute(
                            "SELECT id FROM memory_task_logs ORDER BY id DESC "
                            "LIMIT ?", (max_entries,)).fetchall()
                        if keep:
                            min_keep = keep[-1][0]
                            conn.execute(
                                "DELETE FROM memory_task_logs WHERE id < ?",
                                (min_keep,))
                conn.commit()
            finally:
                conn.close()
    except Exception as e:
        print("[WARN] memory_audit.record 失败:", e)


# ---------------- 查询（审计页 / 调试共用） ----------------
def query(filters=None, page=0, page_size=30):
    """分页查询记忆任务日志。

    filters: {pet, task, status, source, start, end, kw}
      kw 匹配 target / detail / action 文本。
    返回 {page, total, total_pages, rows:[{id,ts,pet,task,action,target,detail,source,duration_ms,status}]}
    detail 原样为 JSON 字符串（前端自行解析展示）。
    """
    f = filters or {}
    conds, params = [], []
    pet = (f.get("pet") or "").strip()
    if pet and pet != "全部":
        conds.append("pet = ?"); params.append(pet)
    task = (f.get("task") or "").strip()
    if task and task != "全部":
        conds.append("task = ?"); params.append(task)
    st = (f.get("status") or "").strip()
    if st and st != "全部":
        conds.append("status = ?"); params.append(st)
    src = (f.get("source") or "").strip()
    if src and src != "全部":
        conds.append("source = ?"); params.append(src)
    start = (f.get("start") or "").strip()
    if start:
        conds.append("ts >= ?"); params.append(start + "T00:00:00")
    end = (f.get("end") or "").strip()
    if end:
        conds.append("ts <= ?"); params.append(end + "T23:59:59.999")
    kw = (f.get("kw") or "").strip()
    if kw:
        conds.append("(action LIKE ? OR target LIKE ? OR detail LIKE ?)")
        like = "%" + kw + "%"
        params += [like, like, like]
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    try:
        conn = _connect()
        try:
            _init_table(conn)
            total = conn.execute(
                "SELECT COUNT(*) FROM memory_task_logs " + where, params
            ).fetchone()[0]
            total_pages = max(1, (total + page_size - 1) // page_size)
            try:
                page = max(0, min(int(page or 0), total_pages - 1))
            except (TypeError, ValueError):
                page = 0
            rows = conn.execute(
                "SELECT id, ts, pet, task, action, target, detail, source, "
                "duration_ms, status FROM memory_task_logs " + where +
                " ORDER BY id DESC LIMIT ? OFFSET ?",
                params + [page_size, page * page_size]).fetchall()
            out = []
            for r in rows:
                out.append({
                    "id": r[0], "ts": r[1], "pet": r[2] or "",
                    "task": r[3], "action": r[4] or "", "target": r[5] or "",
                    "detail": r[6] or "", "source": r[7] or "",
                    "duration_ms": r[8], "status": r[9] or "",
                })
        finally:
            conn.close()
    except Exception as e:
        print("[WARN] memory_audit.query 失败:", e)
        return {"page": page, "total": 0, "total_pages": 1,
                "page_size": page_size, "rows": []}
    return {"page": page, "total": total, "total_pages": total_pages,
            "page_size": page_size, "rows": out}


def get_by_id(row_id):
    """按 id 取单条（审计页详情用）；不存在返回 None。"""
    try:
        conn = _connect()
        try:
            _init_table(conn)
            row = conn.execute(
                "SELECT id, ts, pet, task, action, target, detail, source, "
                "duration_ms, status FROM memory_task_logs WHERE id = ?",
                (int(row_id or 0),)).fetchone()
            if not row:
                return None
            return {
                "id": row[0], "ts": row[1], "pet": row[2] or "",
                "task": row[3], "action": row[4] or "", "target": row[5] or "",
                "detail": row[6] or "", "source": row[7] or "",
                "duration_ms": row[8], "status": row[9] or "",
            }
        finally:
            conn.close()
    except Exception as e:
        print("[WARN] memory_audit.get_by_id 失败:", e)
        return None


def list_pets():
    """出现过的宠物目录名（去重，供筛选下拉）。"""
    try:
        conn = _connect()
        try:
            _init_table(conn)
            rows = conn.execute(
                "SELECT DISTINCT pet FROM memory_task_logs "
                "WHERE pet IS NOT NULL AND pet != '' ORDER BY pet").fetchall()
            return [r[0] for r in rows]
        finally:
            conn.close()
    except Exception:
        return []


def list_tasks():
    """出现过的任务类型（去重，按 ALL_TASKS 顺序）。"""
    seen = set()
    try:
        conn = _connect()
        try:
            _init_table(conn)
            rows = conn.execute(
                "SELECT DISTINCT task FROM memory_task_logs").fetchall()
            seen = {r[0] for r in rows}
        finally:
            conn.close()
    except Exception:
        pass
    return [t for t in ALL_TASKS if t in seen] + sorted(seen - set(ALL_TASKS))


if __name__ == "__main__":
    # 冒烟自测：临时 DB，不污染真实 audit.db
    import tempfile
    _tmp_db = os.path.join(tempfile.mkdtemp(prefix="memaudit_"), "audit.db")
    orig_db = DB_PATH
    DB_PATH = _tmp_db
    try:
        from config import get_memory_audit_config
        print("config.memory.audit =", get_memory_audit_config())
        record(TASK_PROFILE_ADD, pet="测试猫", action="add",
               detail={"type": "preference", "text": "喜欢简洁回答"},
               source="主Agent")
        record(TASK_DISTILL_END, pet="测试猫", action="distill",
               detail={"add": 1, "update": 0, "skip": 2}, source="蒸馏",
               duration_ms=1520.5)
        record(TASK_RETRIEVE, pet="", action="retrieve",
               detail={"hits": 3, "sources": ["a.md", "b.md"]}, source="检索")
        print("pets:", list_pets())
        print("tasks:", list_tasks())
        res = query({}, 0)
        print("total:", res["total"])
        for r in res["rows"]:
            print("  -", r["ts"][:19], "|", r["task"], "|", r["pet"],
                  "|", r["action"], "|", (r["detail"] or "")[:40])
        res2 = query({"pet": "测试猫", "task": TASK_PROFILE_ADD}, 0)
        print("filter total:", res2["total"])
        # 环形清理自测：临时 cap 写超量
        from config import load_config, save_config
        cfg = load_config()
        old_audit = dict((cfg.setdefault("memory", {})).get("audit") or {})
        cfg["memory"]["audit"] = {"enabled": True, "max_entries": 3,
                                  "include_retrieve": True}
        save_config(cfg)
        try:
            for i in range(6):
                record(TASK_NOTE_APPEND, pet="测试猫", action="append",
                       detail={"seq": i}, source="主Agent")
            res3 = query({}, 0)
            print("cap=3 后 total:", res3["total"], "(应≤3)")
        finally:
            cfg["memory"]["audit"] = old_audit or {"enabled": True}
            save_config(cfg)
    finally:
        DB_PATH = orig_db
