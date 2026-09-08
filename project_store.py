# project_store.py — 项目域 L2 记录（记忆系统 V11 项目域 批次②）
# ------------------------------------------------------------------
# 载体（对齐 MVP说明V11.0-记忆系统设计方案《项目域设计（阶段 3 前置定稿）》）：
#   · A 主（人读权威）：项目 notes_file（vault 内该项目独立 md，只追加不改写）；
#   · B 辅（机器态）  ：assets/shared/projects/<key>/{index.json, candidates.json, drafts/}
#       - index.json      项目索引 + 蒸馏水位（rounds/ended，按会话 id）
#       - candidates.json 待审候选（蒸馏产出 / 人写，status=candidate|confirmed|rejected）
#       - drafts/         预留（草稿 / 大文本），本期不写
#   · 与画像（assets/<宠物>/memory.json）、技能经验（assets/shared/experience.json）三分域，
#     本模块只碰项目域，不混库。
#
# 一条项目记录候选 = 一句话变更 + 分类（修改/重构/顽固BUG/非代码排查/决策/产物）
#                    + [日期·来源] 归属标记。
# 状态机：candidate（蒸馏待审）/ confirmed / rejected（人审定）；
#         archived（人「归档到项目文件」后置位，obsidian_path 指向目标 md）。
#
# 写 vault 安全协议（硬约束）：
#   1. 只追加不改写——归档一律 append，绝不重写用户已有内容；
#   2. 幂等键——每块尾部写 `<!-- proj-cand:<id> -->`，归档前先查是否已存在；
#   3. 人审门槛——仅 confirmed（或人显式归档）的条目可写入 vault；
#   4. 降级 WARN——写入失败仅告警，候选数据仍在 B 辅，绝不丢数据。
#
# 约束：纯标准库，零第三方依赖；原子写（tmp + os.replace）；损坏回退。
#       写入口埋 memory_audit（proj_add/update/confirm/reject/remove/archive）。
# ------------------------------------------------------------------
import io
import json
import os
import re
import time
import uuid

import memory_audit

# 与 memory_store / experience_store 同根：desktop_cats/assets（模块级可换，自测隔离）
HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(HERE, "assets")
SHARED_DIR = os.path.join(ASSETS_DIR, "shared")
PROJECTS_DIR = os.path.join(SHARED_DIR, "projects")

INDEX_VERSION = 1
CAND_VERSION = 1

INDEX_FILE = "index.json"
CAND_FILE = "candidates.json"
DRAFTS_DIRNAME = "drafts"

_TEXT_MAX = 300        # 一句话变更（记录正文）
_CATEGORY_MAX = 16     # 分类短词
_SOURCE_MAX = 60       # 来源（主Agent / 人 / 会话标题…）
_KEY_MAX = 64

STATUSES = ("candidate", "confirmed", "rejected")

# 分类枚举（对齐桌面宠物「修改记录-人机共读」四类 + 决策/产物；模型只能取这些值）
CATEGORIES = ("修改", "重构", "顽固BUG", "非代码排查", "决策", "产物")
DEFAULT_CATEGORY = "修改"


def _now_str():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _today_str():
    return time.strftime("%Y-%m-%d")


def _new_id():
    return uuid.uuid4().hex[:12]


# ==================== 路径 / 目录 ====================
def _safe_key(key):
    """项目编号 → 安全目录名（仅保留 [A-Za-z0-9_.-]；其余替换 '_'）。

    防路径穿越（'../'、'/'、空串）：key 来自 config.projects，虽说是系统分配，
    但旧式手填 key（如 zmcwdmkf）同样存在，统一消毒后再拼路径。
    """
    k = re.sub(r"[^A-Za-z0-9_.\-]", "_", str(key or "").strip())
    k = k.strip("._") or "_"
    return k[:_KEY_MAX]


def project_dir(key):
    """项目载体目录：assets/shared/projects/<safe_key>/（不自动创建）。"""
    return os.path.join(PROJECTS_DIR, _safe_key(key))


def index_path(key):
    return os.path.join(project_dir(key), INDEX_FILE)


def candidates_path(key):
    return os.path.join(project_dir(key), CAND_FILE)


def drafts_dir(key):
    return os.path.join(project_dir(key), DRAFTS_DIRNAME)


def _ensure_dir(key):
    d = project_dir(key)
    if not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    dr = drafts_dir(key)
    if not os.path.isdir(dr):
        os.makedirs(dr, exist_ok=True)
    return d


def _atomic_write(path, data):
    """原子写：先 tmp 再 os.replace。返回 (ok, error)。"""
    try:
        d = os.path.dirname(path)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        tmp = path + ".tmp"
        with io.open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True, ""
    except Exception as e:
        return False, str(e)


def _load_json(path):
    if not os.path.exists(path):
        return None
    try:
        with io.open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception as e:
        print("[WARN] project_store 读取失败（%s）: %s" % (path, e))
        return None


# ==================== index.json（水位） ====================
def empty_index(key):
    return {
        "version": INDEX_VERSION,
        "key": str(key or ""),
        "updated_at": _now_str(),
        "rounds": {},   # session_id -> 已蒸馏到的 user 轮数
        "ended": {},    # session_id -> 已结束蒸馏时的 user 轮数
    }


def load_index(key):
    """读项目索引（缺失回退空结构，损坏回退默认，不抛）。"""
    data = _load_json(index_path(key))
    if not isinstance(data, dict):
        return empty_index(key)
    out = empty_index(key)
    for f in ("rounds", "ended"):
        v = data.get(f)
        out[f] = dict(v) if isinstance(v, dict) else {}
    out["version"] = INDEX_VERSION
    return out


def save_index(key, data):
    if not isinstance(data, dict):
        return False
    data["version"] = INDEX_VERSION
    data["key"] = str(key or "")
    data["updated_at"] = _now_str()
    ok, _err = _atomic_write(index_path(key), data)
    return ok


def get_round(key, session_id):
    """轮次水位：该会话已蒸馏到的 user 轮数。"""
    try:
        return int(load_index(key).get("rounds", {}).get(str(session_id), 0) or 0)
    except (TypeError, ValueError):
        return 0


def set_round(key, session_id, rounds):
    idx = load_index(key)
    idx.setdefault("rounds", {})[str(session_id)] = int(rounds)
    return save_index(key, idx)


def get_ended(key, session_id):
    """结束蒸馏水位：该会话最后一次全量蒸馏时的 user 轮数。"""
    try:
        return int(load_index(key).get("ended", {}).get(str(session_id), 0) or 0)
    except (TypeError, ValueError):
        return 0


def set_ended(key, session_id, rounds):
    idx = load_index(key)
    idx.setdefault("ended", {})[str(session_id)] = int(rounds)
    return save_index(key, idx)


# ==================== candidates.json（候选） ====================
def empty_candidates(key):
    return {
        "version": CAND_VERSION,
        "key": str(key or ""),
        "updated_at": _now_str(),
        "items": [],
    }


def load_candidates(key):
    data = _load_json(candidates_path(key))
    if not isinstance(data, dict):
        return empty_candidates(key)
    out = empty_candidates(key)
    items = data.get("items")
    if not isinstance(items, list):
        return out
    clean = []
    for it in items:
        if not isinstance(it, dict):
            continue
        text = str(it.get("text") or "").strip()
        if not text:
            continue
        it["id"] = str(it.get("id") or _new_id())
        it["text"] = text[:_TEXT_MAX]
        cat = str(it.get("category") or "").strip()
        it["category"] = cat[:_CATEGORY_MAX] if cat in CATEGORIES else _guess_category(cat)
        st = it.get("status")
        it["status"] = st if st in STATUSES else "candidate"
        it["source"] = str(it.get("source") or "")[:_SOURCE_MAX]
        it["session_id"] = str(it.get("session_id") or "")
        it["project"] = str(it.get("project") or key or "")
        it.setdefault("archived", False)
        it.setdefault("archived_at", "")
        it.setdefault("obsidian_path", "")
        it.setdefault("created", _today_str())
        it.setdefault("updated", _today_str())
        clean.append(it)
    out["items"] = clean
    return out


def save_candidates(key, data):
    if not isinstance(data, dict):
        return False
    data["version"] = CAND_VERSION
    data["key"] = str(key or "")
    data["updated_at"] = _now_str()
    ok, _err = _atomic_write(candidates_path(key), data)
    return ok


def _guess_category(raw):
    """非法分类兜底：按关键字猜一个，猜不出回落 DEFAULT_CATEGORY。"""
    r = str(raw or "")
    for c in CATEGORIES:
        if c and c in r:
            return c
    return DEFAULT_CATEGORY


def items(key):
    """全部候选（按 updated 倒序）。"""
    rows = list(load_candidates(key).get("items") or [])
    rows.sort(key=lambda x: str(x.get("updated") or ""), reverse=True)
    return rows


def get_item(key, item_id):
    for it in load_candidates(key).get("items") or []:
        if it.get("id") == item_id:
            return it
    return None


def _audit_record(task, **kw):
    try:
        memory_audit.record(task, **kw)
    except Exception:
        pass


# ==================== 写入口 ====================
def add_item(key, text, category="", source="", session_id="", status="candidate"):
    """新增一条项目记录候选并落盘。

    key      项目编号（p0001…）；text 一句话变更（≤300 字）；
    category 分类（CATEGORIES 之一；非法按关键字猜，猜不出回落「修改」）；
    source   来源（蒸馏=主Agent；人写=人）；session_id 归属会话（可空）；
    status   默认 candidate（蒸馏产物）；人写由调用方传 confirmed。
    返回新条目 dict；参数非法或落盘失败返回 None。
    """
    key = str(key or "").strip()
    text = (text or "").strip()
    if not key or not text:
        return None
    cat = str(category or "").strip()
    cat = cat if cat in CATEGORIES else _guess_category(cat)
    data = load_candidates(key)
    item = {
        "id": _new_id(),
        "project": key,
        "category": cat[:_CATEGORY_MAX],
        "text": text[:_TEXT_MAX],
        "status": status if status in STATUSES else "candidate",
        "source": str(source or "")[:_SOURCE_MAX],
        "session_id": str(session_id or ""),
        "archived": False,
        "archived_at": "",
        "obsidian_path": "",
        "created": _today_str(),
        "updated": _today_str(),
    }
    data["items"].append(item)
    if save_candidates(key, data):
        _audit_record(memory_audit.TASK_PROJ_ADD, pet="", action="add",
                      target=item["id"],
                      detail={"project": key, "category": item["category"]},
                      source=item["source"] or "蒸馏")
        return item
    return None


def update_item(key, item_id, text=None, category=None, status=None):
    """更新单条候选。None 字段不变；文本去空。

    · 蒸馏 UPDATE 合并前须自行校验 status == candidate（模型不悄悄改人已审定条目）；
    · UI 编辑 / 人审可直接带 status。
    返回更新后的条目 dict；不存在 / 落盘失败返回 None。
    """
    data = load_candidates(key)
    for it in data["items"]:
        if it.get("id") != item_id:
            continue
        if text is not None:
            t = str(text or "").strip()
            if not t:
                return None
            it["text"] = t[:_TEXT_MAX]
        if category is not None:
            c = str(category or "").strip()
            it["category"] = (c if c in CATEGORIES else _guess_category(c))[:_CATEGORY_MAX]
        if status is not None and status in STATUSES:
            it["status"] = status
        it["updated"] = _today_str()
        if save_candidates(key, data):
            _audit_record(memory_audit.TASK_PROJ_UPDATE, pet="", action="update",
                          target=item_id,
                          detail={"project": str(key), "category": it["category"],
                                  "status": it["status"]},
                          source="人" if status is not None else "蒸馏")
            return it
        return None
    return None


def set_status(key, item_id, status):
    """人审定：candidate → confirmed / rejected（带细分审计埋点）。"""
    if status not in STATUSES:
        return None
    data = load_candidates(key)
    for it in data["items"]:
        if it.get("id") != item_id:
            continue
        it["status"] = status
        it["updated"] = _today_str()
        if not save_candidates(key, data):
            return None
        task = (memory_audit.TASK_PROJ_CONFIRM if status == "confirmed"
                else memory_audit.TASK_PROJ_REJECT if status == "rejected"
                else memory_audit.TASK_PROJ_UPDATE)
        _audit_record(task, pet="", action=status, target=item_id,
                      detail={"project": str(key), "category": it.get("category", ""),
                              "text": it.get("text", "")[:120]},
                      source="人")
        return it
    return None


def remove_item(key, item_id):
    """删除单条候选（人主动删；UI 走删除确认弹层）。返回是否成功。"""
    data = load_candidates(key)
    n0 = len(data["items"])
    data["items"] = [it for it in data["items"] if it.get("id") != item_id]
    if len(data["items"]) == n0:
        return False
    if save_candidates(key, data):
        _audit_record(memory_audit.TASK_PROJ_REMOVE, pet="", action="delete",
                      target=item_id, detail={"project": str(key)}, source="人")
        return True
    return False


# ==================== 项目配置：notes_file ====================
def project_notes_file(key):
    """取项目归档目标 md：config.projects 中该 key 的 notes_file（~ 展开）。"""
    try:
        from config import load_config
        plist = load_config().get("projects") or []
        for p in plist:
            if isinstance(p, dict) and str(p.get("key") or "") == str(key):
                return os.path.expanduser(str(p.get("notes_file") or "").strip())
    except Exception:
        pass
    return ""


def project_name(key):
    """项目人读名（归档块展示用）；取不到回落编号。"""
    try:
        from config import load_config
        plist = load_config().get("projects") or []
        for p in plist:
            if isinstance(p, dict) and str(p.get("key") or "") == str(key):
                return str(p.get("name") or "") or str(key)
    except Exception:
        pass
    return str(key or "")


# ==================== 归档到项目 md（A 主） ====================
_MARK_PREFIX = "<!-- proj-cand:"
_MARK_SUFFIX = " -->"


def _mark_of(item_id):
    return "%s%s%s" % (_MARK_PREFIX, item_id, _MARK_SUFFIX)


def _md_heading(key):
    return (
        "# %s · 项目记录（桌面宠物 App 归档）\n\n"
        "> 由桌面宠物「项目记录候选」归档而来；每条带 `[日期·来源]` 归属标记与分类，"
        "可在 Obsidian 直接阅读、补充、编辑。\n\n"
        % project_name(key)
    )


def _archive_block(key, item):
    """人读归档块（只追加，不改写既有内容）。"""
    created = item.get("created") or _today_str()
    src = item.get("source") or "主Agent"
    sid = str(item.get("session_id") or "")
    lines = [
        "## [%s·%s] %s" % (created, src, item.get("category") or DEFAULT_CATEGORY),
        "",
        "- 项目：%s（%s）" % (project_name(key), key),
        "- 分类：%s" % (item.get("category") or DEFAULT_CATEGORY),
        "- 记录：%s" % (item.get("text") or ""),
    ]
    if sid:
        lines.append("- 会话：%s" % sid[:8])
    lines += ["", _mark_of(item.get("id")), ""]
    return "\n".join(lines)


def archive_item(key, item_id, notes_file=None):
    """人主动「归档到项目文件」：把该条目追加进 notes_file，并标记 archived。

    幂等：已归档（archived=True）或目标 md 已含该条目标记 → 直接返回 already=True，
    不重复写文件。写入失败仅 WARN，候选仍在 B 辅，绝不丢数据。
    返回 {"ok": bool, "already": bool, "error": str, "path": str}。
    """
    key = str(key or "").strip()
    data = load_candidates(key)
    hit = None
    for it in data["items"]:
        if it.get("id") == item_id:
            hit = it
            break
    if hit is None:
        return {"ok": False, "already": False, "error": "条目不存在", "path": ""}
    target = os.path.expanduser(str(notes_file or "").strip()) or project_notes_file(key)
    if not target:
        return {"ok": False, "already": False,
                "error": "该项目未配置归档文件（项目编辑里填「归档文件」）", "path": ""}
    mark = _mark_of(item_id)
    try:
        old = ""
        if os.path.exists(target):
            with io.open(target, "r", encoding="utf-8") as f:
                old = f.read()
        if mark in old:
            # 目标文件已含该条目（人手工整理过）→ 视作已归档，补齐标记不重写内容
            hit["archived"] = True
            hit["archived_at"] = hit.get("archived_at") or _today_str()
            hit["obsidian_path"] = target
            save_candidates(key, data)
            return {"ok": True, "already": True, "error": "", "path": target}
        if hit.get("archived"):
            return {"ok": True, "already": True, "error": "", "path": target}
        d = os.path.dirname(target)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        body = old if old.strip() else _md_heading(key)
        block = _archive_block(key, hit)
        tmp = target + ".tmp"
        with io.open(tmp, "w", encoding="utf-8") as f:
            f.write(body.rstrip("\n") + "\n\n" + block)
        os.replace(tmp, target)
    except Exception as e:
        return {"ok": False, "already": False,
                "error": "写入归档文件失败：%s" % e, "path": target}
    hit["archived"] = True
    hit["archived_at"] = _today_str()
    hit["obsidian_path"] = target
    hit["updated"] = _today_str()
    if not save_candidates(key, data):
        return {"ok": False, "already": False, "error": "候选写回失败", "path": target}
    _audit_record(memory_audit.TASK_PROJ_ARCHIVE, pet="", action="archive",
                  target=item_id,
                  detail={"project": key, "path": target,
                          "category": hit.get("category", ""),
                          "text": (hit.get("text") or "")[:120]},
                  source="人")
    return {"ok": True, "already": False, "error": "", "path": target}


if __name__ == "__main__":
    # 冒烟自测：临时 assets + 临时 audit DB，不碰真实数据
    import tempfile
    _tmp = tempfile.mkdtemp(prefix="projstore_")
    orig_shared = SHARED_DIR
    orig_projects = PROJECTS_DIR
    SHARED_DIR = os.path.join(_tmp, "assets", "shared")
    PROJECTS_DIR = os.path.join(SHARED_DIR, "projects")
    orig_db = memory_audit.DB_PATH
    memory_audit.DB_PATH = os.path.join(_tmp, "audit.db")
    try:
        K = "p0001"
        print("dir:", project_dir(K))
        it = add_item(K, "把项目候选审阅区加进中栏工作台，确认后追加写入项目 md",
                      category="修改", source="主Agent", session_id="abc123456")
        print("add:", it is not None, "| cat:", it["category"], "| st:", it["status"])
        it2 = add_item(K, "候选归档走幂等键防重复写入", category="瞎写的分类",
                       source="主Agent")
        print("add2 分类兜底:", it2["category"])
        print("update:", update_item(K, it["id"], text="改后的记录文本") is not None)
        print("set_status(confirmed):",
              set_status(K, it["id"], "confirmed")["status"] == "confirmed")
        print("set 缺 id:", set_status(K, "nope", "confirmed") is None)
        # 归档（未配置 notes_file → 报错）
        print("无 notes_file 归档:", archive_item(K, it["id"], notes_file="")["error"][:20])
        tgt = os.path.join(_tmp, "项目记录.md")
        r1 = archive_item(K, it["id"], notes_file=tgt)
        r2 = archive_item(K, it["id"], notes_file=tgt)
        print("archive1:", r1["ok"], "| archive2 幂等:", r2["already"])
        md = io.open(tgt, encoding="utf-8").read()
        print("md 头:", md.splitlines()[0])
        print("md 含记录:", it["text"][:12] in md or "改后的记录文本" in md)
        print("remove:", remove_item(K, it2["id"]))
        back = get_item(K, it["id"])
        print("归档标记:", back["archived"], "| path 存在:", os.path.exists(back["obsidian_path"]))
        # 水位
        set_round(K, "s1", 6)
        print("round:", get_round(K, "s1"), "| ended:", get_ended(K, "s1"))
        # 审计
        res = memory_audit.query({}, 0)
        print("audit total:", res["total"])
        for r in res["rows"]:
            print("  -", r["task"], "|", r["action"])
    finally:
        SHARED_DIR = orig_shared
        PROJECTS_DIR = orig_projects
        memory_audit.DB_PATH = orig_db
