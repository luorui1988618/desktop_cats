# web_pages/memory.py
# 统一记忆库页（V11 向量化：L1/L2/L3 三层记忆集中可查）。
# 功能：
#   - 状态行：检索后端（onnx 稠密向量 / 降级）、全库向量总数、各层计数（可点 → 浏览该层）。
#   - 语义检索：ChromaDB 向量库 query（可按 层/宠物/项目 过滤），命中带来源/日期/分数。
#   - 分层浏览：不依赖向量库的只读清单（会话/候选/画像/经验/归档 md/知识库文件）。
#   - 2026-09-07 L1/L2/L3 树：左栏三层节点 → 子层 → 子 scope → 条目；右栏详情预览。
# 数据源：memory_retrieval/vector.py（索引）+ 各层真源 JSON（浏览用）。
# 删除等写操作不在本页（画像在 pet_manager、经验在技能经验库页、项目候选在聊天工作台中栏），
# 本页专注「可查」；读操作零副作用。
import os
import re as _re_md_ver
import sys
import json

from web_pages.base import register_page


_VER_RE = _re_md_ver.compile(r"V(\d+)\.(\d+)")


def _md_version_key(fn):
    """MVP说明V1.0-目录结构优化 → (1, 0, 0, fn)；不匹配 Vx.y 的放尾部。"""
    m = _VER_RE.search(fn or "")
    if m:
        # 第三键 0 表示「无 -后缀」在前，1 表示「带 -后缀」在后（同主次版本按字符串续接）。
        suffix = 1 if "-" in (fn or "") else 0
        return (int(m.group(1)), int(m.group(2)), suffix, fn)
    return (10**9, 10**9, 0, fn or "")


_cached_vector = None
_cached_pets = None
_cached_projects = None


def _push(win, fn_name, obj, frame_id=None):
    """页面推送：默认推到 win._webview；frame_id 非空时推到 iframe.contentWindow。
    iframe 模式用于聊天页内嵌记忆库（chat.py 转发 + frame_id='memFrame'）。
    """
    try:
        call = "apply && apply(%s)" % json.dumps(obj, ensure_ascii=True)
        if frame_id:
            js = ("(function(){var w=document.getElementById('%s')"
                  "&&document.getElementById('%s').contentWindow;"
                  "if(w&&w.%s){w.%s(%s)}else{window.%s && window.%s(%s)}})()"
                  % (frame_id, frame_id, fn_name, fn_name,
                     json.dumps(obj, ensure_ascii=True),
                     fn_name, fn_name, json.dumps(obj, ensure_ascii=True)))
        else:
            js = "window.%s && window.%s(%s);" % (
                fn_name, fn_name, json.dumps(obj, ensure_ascii=True))
        win._webview.evaluateJavaScript_completionHandler_(js, None)
    except Exception:
        pass


def _get_vector():
    global _cached_vector
    if _cached_vector is None:
        from config import get_rag_config
        from memory_retrieval.vector import MemoryVector
        _cached_vector = MemoryVector(get_rag_config())
    return _cached_vector


def _pets():
    global _cached_pets
    if _cached_pets is None:
        from memory_retrieval.vector import ASSETS_DIR
        out = []
        try:
            for n in sorted(os.listdir(ASSETS_DIR)):
                if n in ("shared", ".DS_Store"):
                    continue
                if os.path.isfile(os.path.join(ASSETS_DIR, n, "sessions", "index.json")):
                    out.append(n)
        except OSError:
            pass
        _cached_pets = out
    return _cached_pets


def _projects():
    global _cached_projects
    if _cached_projects is None:
        try:
            from config import load_config
            _cached_projects = [p for p in (load_config().get("projects") or [])
                                if p.get("key")]
        except Exception:
            _cached_projects = []
    return _cached_projects


def _json_file(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _payload(win=None, controller=None):
    from config import get_rag_config
    from memory_retrieval.vector import LAYER_LABEL
    rag = get_rag_config()
    embedder = str(rag.get("embedder") or "onnx")
    v = None
    backend = embedder
    total = 0
    layers = {}
    available = False
    try:
        v = _get_vector()
        available = v.available
        if available:
            total = v.total()
            layers = (v.stats() or {}).get("layers", {})
    except Exception as e:
        print("[memory] 向量状态获取失败:", e)
    # L1/L2/L3 分组（用于左侧根节点计数）
    groups = {
        "L1": {"name": "L1 基础", "layers": ["note_md", "chat"]},
        "L2": {"name": "L2 项目", "layers": ["project_cand", "project_md"]},
        "L3": {"name": "L3 画像/经验", "layers": ["profile", "experience"]},
    }
    l123 = []
    for key, g in groups.items():
        c = sum(int(layers.get(L, 0) or 0) for L in g["layers"])
        l123.append({"key": key, "name": g["name"], "count": c,
                     "layer_keys": g["layers"]})
    return {
        "backend": backend if available else ("unavailable"),
        "available": available,
        "built": total > 0,
        "total": total,
        "layers": layers,
        "layer_labels": LAYER_LABEL,
        "l123": l123,
        "pets": _pets(),
        "projects": [{"key": p.get("key"), "name": p.get("name") or p.get("key")}
                     for p in _projects()],
        "rag_enabled": bool(rag.get("enabled", False)),
        "model_dir": os.path.basename(v.model_dir) if v else "",
        "corpus_dirs": rag.get("corpus_dirs") or [],
    }


def load_data(win, controller):
    return _payload(win, controller)


def _to_row(layer, pet="", project="", title="", text="", meta="", status="",
            category="", sid="", iid="", score=0, rrf=None, hit=""):
    """统一 row 结构。sid/iid 是 fetch_item 用的真实持久化 id；
    score 仅检索行携带（0~1 余弦相似度，数值供前端按区间上色），浏览行缺省 0。
    rrf/hit 仅混合检索（hybrid_query）行携带：rrf=双路融合分、hit=both|vec|kw（来源路）。"""
    row = {"layer": layer, "pet": pet or "", "project": project or "",
           "title": title or "", "text": text or "", "meta": meta or "",
           "status": status or "", "category": category or "",
           "sid": sid or "", "iid": iid or "",
           "score": round(float(score), 4)
           if isinstance(score, (int, float)) else 0}
    if rrf is not None:
        row["rrf"] = round(float(rrf), 4)
    if hit:
        row["hit"] = hit
    return row


def _split_chroma_id(layer, chroma_id):
    """从 ChromaDB doc id 反解 sid / iid。
    doc id 形如：
      chat:           chat:<pet>:<sid>:<n>            → sid 在第 3 段（[2]）
      profile:        profile:<pet>:<id>               → iid 在末段
      project_cand:   projcand:<key>:<id>              → iid 在末段
      experience:     exp:<id>                         → iid 在末段
      note_md:        note:<abs_path>:<n>              → sid = 绝对路径（parts[1]），iid 末段（块号）
      project_md:     projmd:<key>:<rel>:<n>           → iid 末段，sid 留空
    返回 (iid, sid)。"""
    if not chroma_id:
        return "", ""
    parts = chroma_id.split(":")
    if layer == "chat" and len(parts) >= 4:
        return "", parts[2]
    if layer == "note_md" and len(parts) >= 3:
        # parts = ['note', '<abs_path>', '<n>']；v4 起中段是绝对路径（与浏览路径同协议）
        return parts[-1], parts[1]
    if layer in ("profile", "project_cand", "experience", "project_md"):
        return parts[-1] if parts else "", ""
    return "", ""


# ---------------- 分层浏览（读真源，零副作用） ----------------
def _browse_chat(pet):
    from memory_retrieval.vector import ASSETS_DIR
    rows = []
    index_path = os.path.join(ASSETS_DIR, pet, "sessions", "index.json")
    d = _json_file(index_path)
    for s in (d.get("sessions") or [])[:80]:
        rows.append(_to_row(
            "chat", pet=pet,
            title=s.get("title") or "会话 %s" % str(s.get("id") or "")[:8],
            meta=(s.get("updated_at") or "")[:16],
            text="项目归属: %s" % (s.get("project") or "无（普通会话）"),
            status="",
            sid=str(s.get("id") or ""),
        ))
    return rows


def _browse_profile(pet):
    from memory_retrieval.vector import ASSETS_DIR
    rows = []
    d = _json_file(os.path.join(ASSETS_DIR, pet, "memory.json"))
    for it in (d or {}).get("profile", {}).get("items", []) or []:
        rows.append(_to_row(
            "profile", pet=pet, title="画像 · %s" % (it.get("type") or ""),
            text=it.get("text") or "",
            meta="[%s·%s]" % (str(it.get("created") or "")[:10], it.get("source") or ""),
            status=it.get("status") or "candidate",
            category=it.get("type") or "",
            iid=str(it.get("id") or ""),
        ))
    return rows


def _browse_experience():
    from memory_retrieval.vector import ASSETS_DIR
    rows = []
    d = _json_file(os.path.join(ASSETS_DIR, "shared", "experience.json"))
    for it in (d or {}).get("items", []) or []:
        rows.append(_to_row(
            "experience", title=(it.get("title") or it.get("skill") or "技能经验"),
            text=it.get("text") or "",
            meta="[%s·%s]" % (str(it.get("created") or "")[:10], it.get("source") or ""),
            status="archived" if it.get("archived") else (it.get("status") or "candidate"),
            category=it.get("skill") or "",
            iid=str(it.get("id") or ""),
        ))
    return rows


def _browse_project_cand(key):
    from memory_retrieval.vector import ASSETS_DIR
    rows = []
    d = _json_file(os.path.join(ASSETS_DIR, "shared", "projects", key, "candidates.json"))
    for it in (d or {}).get("items", []) or []:
        rows.append(_to_row(
            "project_cand", project=key,
            title="候选 · %s" % (it.get("category") or "未分类"),
            text=it.get("text") or "",
            meta="[%s·%s]" % (str(it.get("created") or "")[:10], it.get("source") or ""),
            status=it.get("status") or "candidate",
            category=it.get("category") or "",
            iid=str(it.get("id") or ""),
        ))
    return rows


def _browse_project_md(key):
    rows = []
    notes_file = ""
    for p in _projects():
        if p.get("key") == key:
            notes_file = p.get("notes_file") or ""
            break
    if not notes_file:
        return [_to_row("project_md", project=key, title="未配置归档文件",
                        text="该项目的 notes_file 为空：请在「编辑项目」里填写归档 md 路径，"
                             "确认的候选才能归档写入。")]
    p = os.path.expanduser(notes_file)
    if not os.path.exists(p):
        return [_to_row("project_md", project=key, title="归档文件不存在",
                        text=notes_file)]
    try:
        with open(p, "r", encoding="utf-8") as f:
            raw = f.read()
    except Exception:
        return [_to_row("project_md", project=key, title="读取失败", text=notes_file)]
    head = raw[:220].replace("\n", " ") if raw.strip() else "（空文件，尚无归档记录）"
    return [_to_row("project_md", project=key, title=os.path.basename(p),
                    text=head + ("…" if len(raw) > 220 else ""),
                    meta="%d 字" % len(raw),
                    status="archived")]


def _browse_note_md():
    from config import get_rag_config
    rows = []
    for d in get_rag_config().get("corpus_dirs") or []:
        d = os.path.expanduser(d)
        if not os.path.isdir(d):
            continue
        for root, _, files in os.walk(d):
            for fn in sorted(files, key=_md_version_key)[:600]:
                if not fn.lower().endswith(".md"):
                    continue
                p = os.path.join(root, fn)
                try:
                    size = os.path.getsize(p)
                except OSError:
                    continue
                rows.append(_to_row(
                    "note_md", title=fn[:-3],
                    text=os.path.relpath(p, os.path.expanduser("~")),
                    meta="%d KB" % (size // 1024),
                ))
    return rows[:300]


_BROWSE = {
    "chat": _browse_chat,
    "profile": _browse_profile,
    "experience": _browse_experience,
    "project_cand": _browse_project_cand,
    "project_md": _browse_project_md,
    "note_md": _browse_note_md,
}

_BROWSE_LIMIT = {"chat": 80, "profile": 200, "experience": 200,
                 "project_cand": 300, "project_md": 10, "note_md": 300}


# ---------------- L1/L2/L3 树（3 层深度：层 → scope → 条目） ----------------
# 每个 layer 返回结构：
#   {"name", "count", "children": [{"name", "count", "items": [{id, title, meta}]}]}
# children 即中间 scope（corpus_dir / pet / project / skill ...）。
# project_md / experience 没有自然的中间 scope → 用「全部项目」/「全部经验」虚拟 scope。
# 注意：仅返回 id/title/meta 三元组用于树渲染，**完整内容**走 fetch_item。

def _tree_note_md():
    from memory_retrieval.vector import LAYER_LABEL
    from config import get_rag_config
    out = {"name": LAYER_LABEL.get("note_md", "note_md"), "count": 0,
           "layer": "note_md", "children": []}
    for d in get_rag_config().get("corpus_dirs") or []:
        d = os.path.expanduser(d)
        if not os.path.isdir(d):
            continue
        items = []
        for root, _, files in os.walk(d):
            # 版本号感知排序：MVP说明V1.0 < V1.0-目录结构优化 < V2.0 < ... < V14.0
            for fn in sorted(files, key=_md_version_key):
                if not fn.lower().endswith(".md"):
                    continue
                p = os.path.join(root, fn)
                try:
                    sz = os.path.getsize(p)
                except OSError:
                    continue
                items.append({
                    "id": "note_md::%s" % p,
                    "title": fn[:-3],
                    "meta": "%d KB" % max(1, sz // 1024),
                })
        rel = os.path.basename(d.rstrip("/")) or d
        out["children"].append({
            "name": rel, "count": len(items), "items": items[:_BROWSE_LIMIT["note_md"]],
        })
        out["count"] += len(items)
    return out


def _tree_chat():
    from memory_retrieval.vector import LAYER_LABEL, ASSETS_DIR
    out = {"name": LAYER_LABEL.get("chat", "chat"), "count": 0,
           "layer": "chat", "children": []}
    for pet in _pets():
        idx = _json_file(os.path.join(ASSETS_DIR, pet, "sessions", "index.json"))
        items = []
        for s in (idx.get("sessions") or [])[:_BROWSE_LIMIT["chat"]]:
            sid = s.get("id") or ""
            items.append({
                "id": "chat::%s::%s" % (pet, sid),
                "title": s.get("title") or ("会话 " + sid[:8]),
                "meta": (s.get("updated_at") or "")[:16],
                "pet": pet,
            })
        out["children"].append({"name": pet, "count": len(items),
                                "items": items, "pet": pet})
        out["count"] += len(items)
    return out


def _tree_project_cand():
    from memory_retrieval.vector import LAYER_LABEL, ASSETS_DIR
    out = {"name": LAYER_LABEL.get("project_cand", "project_cand"),
           "count": 0, "layer": "project_cand", "children": []}
    for proj in _projects():
        key = proj.get("key") or ""
        d = _json_file(os.path.join(ASSETS_DIR, "shared", "projects", key,
                                    "candidates.json")) or {}
        items = []
        for it in (d.get("items") or [])[:_BROWSE_LIMIT["project_cand"]]:
            items.append({
                "id": "project_cand::%s::%s" % (key, it.get("id") or it.get("created") or ""),
                "title": "候选 · %s" % (it.get("category") or "未分类"),
                "meta": "[%s·%s]" % (str(it.get("created") or "")[:10], it.get("source") or ""),
                "project": key,
            })
        out["children"].append({"name": proj.get("name") or key,
                                "count": len(items), "items": items, "project": key})
        out["count"] += len(items)
    return out


def _tree_project_md():
    from memory_retrieval.vector import LAYER_LABEL, ASSETS_DIR
    out = {"name": LAYER_LABEL.get("project_md", "project_md"),
           "count": 0, "layer": "project_md", "children": []}
    for proj in _projects():
        key = proj.get("key") or ""
        name = proj.get("name") or key
        nf = (proj.get("notes_file") or "").strip()
        items = []
        if not nf:
            items.append({
                "id": "project_md::%s::__none__" % key,
                "title": "未配置归档文件",
                "meta": "请在「编辑项目」里填写 notes_file 路径",
                "project": key,
            })
        else:
            p = os.path.expanduser(nf)
            if not os.path.exists(p):
                items.append({
                    "id": "project_md::%s::__missing__" % key,
                    "title": "归档文件不存在",
                    "meta": nf, "project": key,
                })
            else:
                try:
                    sz = os.path.getsize(p)
                except OSError:
                    sz = 0
                items.append({
                    "id": "project_md::%s::file" % key,
                    "title": os.path.basename(p),
                    "meta": "%d KB" % max(1, sz // 1024),
                    "project": key,
                    "path": p,
                })
        out["children"].append({"name": name, "count": len(items),
                                "items": items, "project": key})
        out["count"] += len(items)
    return out


def _tree_profile():
    from memory_retrieval.vector import LAYER_LABEL, ASSETS_DIR
    out = {"name": LAYER_LABEL.get("profile", "profile"),
           "count": 0, "layer": "profile", "children": []}
    for pet in _pets():
        d = _json_file(os.path.join(ASSETS_DIR, pet, "memory.json")) or {}
        items = []
        for it in (d.get("profile", {}).get("items") or [])[:_BROWSE_LIMIT["profile"]]:
            items.append({
                "id": "profile::%s::%s" % (pet, it.get("id") or ""),
                "title": "画像 · %s" % (it.get("type") or ""),
                "meta": "[%s·%s·%s]" % (
                    str(it.get("created") or "")[:10],
                    it.get("source") or "",
                    it.get("status") or "candidate",
                ),
                "pet": pet,
            })
        out["children"].append({"name": pet, "count": len(items),
                                "items": items, "pet": pet})
        out["count"] += len(items)
    return out


def _tree_experience():
    from memory_retrieval.vector import LAYER_LABEL, ASSETS_DIR
    d = _json_file(os.path.join(ASSETS_DIR, "shared", "experience.json")) or {}
    items = []
    for it in (d.get("items") or [])[:_BROWSE_LIMIT["experience"]]:
        items.append({
            "id": "experience::%s" % (it.get("id") or ""),
            "title": (it.get("title") or it.get("skill") or "技能经验"),
            "meta": "[%s·%s]" % (str(it.get("created") or "")[:10], it.get("source") or ""),
        })
    # 经验无自然中间 scope → 用一个虚拟 scope 保持 3 层深度
    return {
        "name": LAYER_LABEL.get("experience", "experience"),
        "count": len(items), "layer": "experience",
        "children": [{"name": "全部经验", "count": len(items), "items": items}],
    }


_TREE_BY_LAYER = {
    "note_md": _tree_note_md,
    "chat": _tree_chat,
    "project_cand": _tree_project_cand,
    "project_md": _tree_project_md,
    "profile": _tree_profile,
    "experience": _tree_experience,
}


# ---------------- fetch_item：取条目完整内容（用于右侧详情预览） ----------------
# 返回统一结构 {"kind", "title", "meta", "body"}，body 视层而定：
#   chat         → body = {messages: [{role, content, ...}], created_at, updated_at, project}
#   note_md      → body = {path, content, lines}
#   project_md   → body = {project, path, content, lines}
#   profile      → body = {pet, text, type, source, status, created, updated}
#   experience   → body = {title, text, skill, source, status, created, updated}
#   project_cand → body = {project, category, text, source, status, created, updated}
# 异常情况返回 {"kind": layer, "title": "...", "meta": "...", "body": null, "error": "..."}。

def _fetch_chat(pet, sid):
    from chat_store import _load_session
    s = _load_session(pet, sid)
    if not s:
        return {"kind": "chat", "title": "会话不存在", "meta": sid[:8] if sid else "",
                "error": "session 文件不存在或 pet/sid 错误"}
    msgs = s.get("messages") or []
    body = {
        "messages": [{
            "role": m.get("role") or "",
            "content": m.get("content") or "",
            "created_at": m.get("created_at") or "",
            "name": m.get("name") or "",
        } for m in msgs],
        "created_at": s.get("created_at") or "",
        "updated_at": s.get("updated_at") or "",
        "project": s.get("project") or "",
        "session_id": s.get("id") or sid,
    }
    return {
        "kind": "chat", "title": s.get("title") or ("会话 " + sid[:8]),
        "meta": "%d 条消息 · · %s" % (len(msgs), (s.get("updated_at") or "")[:16]),
        "body": body,
    }


def _fetch_note_md(path):
    if not path or not os.path.exists(path):
        return {"kind": "note_md", "title": "文件不存在", "meta": path or "",
                "error": "note_md 文件路径无效"}
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
    except Exception as e:
        return {"kind": "note_md", "title": os.path.basename(path),
                "meta": "读取失败", "error": str(e)}
    return {
        "kind": "note_md",
        "title": os.path.basename(path)[:-3] if path.lower().endswith(".md") else os.path.basename(path),
        "meta": "%d 行 · · %d 字" % (raw.count("\n") + 1, len(raw)),
        "body": {"path": path, "content": raw, "lines": raw.count("\n") + 1},
    }


def _fetch_project_md(key, sentinel):
    notes_file = ""
    for p in _projects():
        if p.get("key") == key:
            notes_file = (p.get("notes_file") or "").strip()
            break
    if not notes_file:
        return {"kind": "project_md", "title": "未配置归档文件",
                "meta": key, "error": "notes_file 为空"}
    path = os.path.expanduser(notes_file)
    if not os.path.exists(path):
        return {"kind": "project_md", "title": "归档文件不存在",
                "meta": notes_file, "error": "文件不存在"}
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
    except Exception as e:
        return {"kind": "project_md", "title": os.path.basename(path),
                "meta": "读取失败", "error": str(e)}
    return {
        "kind": "project_md",
        "title": os.path.basename(path),
        "meta": "%d 行 · · %d 字" % (raw.count("\n") + 1, len(raw)),
        "body": {"project": key, "path": path, "content": raw,
                 "lines": raw.count("\n") + 1},
    }


def _fetch_profile(pet, item_id):
    from memory_retrieval.vector import ASSETS_DIR
    d = _json_file(os.path.join(ASSETS_DIR, pet, "memory.json"))
    for it in (d.get("profile", {}).get("items") or []) if d else []:
        if it.get("id") == item_id:
            return {
                "kind": "profile",
                "title": "画像 · %s" % (it.get("type") or ""),
                "meta": "[%s·%s·%s]" % (
                    str(it.get("created") or "")[:10],
                    it.get("source") or "",
                    it.get("status") or "candidate",
                ),
                "body": {k: it.get(k) for k in
                         ("text", "type", "source", "status", "created", "updated")},
            }
    return {"kind": "profile", "title": "画像条目不存在", "meta": item_id or "",
            "error": "未找到对应 profile 条目"}


def _fetch_experience(item_id):
    from memory_retrieval.vector import ASSETS_DIR
    d = _json_file(os.path.join(ASSETS_DIR, "shared", "experience.json"))
    for it in (d.get("items") or []) if d else []:
        if it.get("id") == item_id:
            return {
                "kind": "experience",
                "title": it.get("title") or it.get("skill") or "技能经验",
                "meta": "[%s·%s]" % (str(it.get("created") or "")[:10], it.get("source") or ""),
                "body": {k: it.get(k) for k in
                         ("title", "text", "skill", "source", "status",
                          "archived", "created", "updated")},
            }
    return {"kind": "experience", "title": "经验条目不存在", "meta": item_id or "",
            "error": "未找到对应 experience 条目"}


def _fetch_project_cand(key, item_id):
    from memory_retrieval.vector import ASSETS_DIR
    d = _json_file(os.path.join(ASSETS_DIR, "shared", "projects", key, "candidates.json"))
    for it in (d.get("items") or []) if d else []:
        if it.get("id") == item_id:
            return {
                "kind": "project_cand",
                "title": "候选 · %s" % (it.get("category") or "未分类"),
                "meta": "[%s·%s·%s]" % (
                    str(it.get("created") or "")[:10],
                    it.get("source") or "",
                    it.get("status") or "candidate",
                ),
                "body": {k: it.get(k) for k in
                         ("text", "category", "source", "status", "created", "updated")},
            }
    return {"kind": "project_cand", "title": "候选不存在", "meta": item_id or "",
            "error": "未找到对应 project candidate"}


def _parse_id(item_id):
    """item id 形如 'chat::<pet>::<sid>'，拆出 layer + 关键参数。"""
    parts = (item_id or "").split("::")
    if len(parts) < 2:
        return None
    return parts[0], parts[1:]


def fetch_item(item_id):
    parsed = _parse_id(item_id)
    if not parsed:
        return {"kind": "", "title": "id 格式错误", "meta": item_id or "",
                "error": "item id 不合法"}
    layer, args = parsed
    try:
        if layer == "chat":
            pet, sid = (args + ["", ""])[:2]
            return _fetch_chat(pet, sid)
        if layer == "note_md":
            # path 可能有 ::，所以把剩余部分拼回去
            path = "::".join(args) if args else ""
            return _fetch_note_md(path)
        if layer == "project_md":
            key = args[0] if args else ""
            sentinel = args[1] if len(args) > 1 else ""
            return _fetch_project_md(key, sentinel)
        if layer == "profile":
            pet, iid = (args + ["", ""])[:2]
            return _fetch_profile(pet, iid)
        if layer == "experience":
            iid = args[0] if args else ""
            return _fetch_experience(iid)
        if layer == "project_cand":
            key, iid = (args + ["", ""])[:2]
            return _fetch_project_cand(key, iid)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {"kind": layer, "title": "读取失败", "meta": item_id or "",
                "error": str(e)}
    return {"kind": layer, "title": "未知层级", "meta": item_id or "",
            "error": "未实现的 layer"}


def handle(win, controller, msg, frame_id=None):
    action = msg.get("action")
    if action == "search":
        text = str(msg.get("text") or "").strip()
        if not text:
            win._toast("请输入要检索的内容", True)
            return
        where = {}
        if msg.get("layer"):
            where["layer"] = msg.get("layer")
        if msg.get("pet"):
            where["pet"] = msg.get("pet")
        if msg.get("project"):
            where["project"] = msg.get("project")
        try:
            v = _get_vector()
            if not v.available:
                _push(win, "applyResults",
                      {"rows": [], "note": "向量后端不可用（缺 chromadb/onnxruntime 或本地模型）"},
                      frame_id=frame_id)
                return
            if v.total() == 0:
                _push(win, "applyResults",
                      {"rows": [], "note": "索引尚未构建：正在后台首次全量预热，构建完成后再搜索",
                       "warming": True}, frame_id=frame_id)
                import threading
                threading.Thread(target=v.ensure_indexed, kwargs={"force": True},
                                 daemon=True).start()
                return
            v.ensure_indexed()
            topk = int(msg.get("topk") or 12)
            # 双路混合检索（向量 + bigram 关键词 RRF + 断档）：strong 平铺、weak 折叠。
            # 关键词路只算词面真命中（sim>0），零分文档不参与 RRF——否则给全库注入伪分，
            # 噪声会排进前几（「检索结果与搜索词毫无关系」的根因之一）。
            hb = getattr(v, "hybrid_query", None)
            if hb is None:
                res = v.query(text, top_k=topk, where=where or None) or []
                strong, weak, gap, mode, no_strong = res, [], None, "vector", False
            else:
                try:
                    out = hb(text, top_k=topk, where=where or None)
                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    win._toast("混合检索失败: %s" % e, True)
                    return
                strong = out.get("strong") or []
                weak = out.get("weak") or []
                gap = out.get("gap")
                mode = out.get("mode") or "hybrid"
                no_strong = bool(out.get("no_strong"))

            def _mk(r):
                _iid, _sid = _split_chroma_id(r.get("layer", ""), r.get("id", ""))
                # chat: 优先用 metadata 透出的 sid（doc id 含 chunk 序号，更准确）
                if r.get("layer") == "chat" and r.get("sid"):
                    _sid = r.get("sid")
                return _to_row(
                    r["layer"], pet=r.get("pet") or "", project=r.get("project") or "",
                    title=r.get("title") or "",
                    text=r.get("text") or "",
                    meta="score %.2f · %s" % (r.get("score") or 0, r.get("date") or ""),
                    status=r.get("status") or "",
                    sid=_sid, iid=_iid,
                    score=r.get("score") or 0,
                    rrf=r.get("rrf"), hit=r.get("hit") or "",
                )

            srows = [_mk(r) for r in strong]
            wrows = [_mk(r) for r in weak]
            rows = srows + wrows
            if mode == "hybrid":
                if no_strong:
                    note = "「%s」未找到强命中：以下 %d 条仅按相似度排序（弱相关）" % (text[:40], len(wrows))
                else:
                    note = "混合检索「%s」：双路融合（向量+关键词）强命中 %d 条" % (text[:40], len(srows))
                    if wrows:
                        note += "，弱相关 %d 条已折叠" % len(wrows)
            else:
                note = "语义检索「%s」命中 %d 条" % (text[:40], len(rows)) if rows \
                    else "语义检索「%s」无命中，换个说法试试" % text[:40]
            _push(win, "applyResults",
                  {"rows": rows,
                   "strong": srows, "weak": wrows,
                   "strong_count": len(srows), "weak_count": len(wrows),
                   "gap": gap, "mode": mode, "no_strong": no_strong,
                   "top_k": topk,
                   "note": note},
                  frame_id=frame_id)
        except Exception as e:
            import traceback
            traceback.print_exc()
            win._toast("检索失败: %s" % e, True)
    elif action == "browse":
        layer = msg.get("layer")
        fn = _BROWSE.get(layer)
        if not fn:
            win._toast("未知层级: %s" % layer, True)
            return
        try:
            pet = msg.get("pet") or ""
            project = msg.get("project") or ""
            if layer in ("chat", "profile") and not pet:
                win._toast("请选择宠物", True)
                return
            if layer in ("project_cand", "project_md") and not project:
                win._toast("请选择项目", True)
                return
            # note_md 不需要任何参数（corpus_dirs 直接读真源），其它 layer 走 pet/project 维度
            rows = fn() if layer == "note_md" else fn(pet or project or "")
            label = {"chat": "会话", "profile": "画像", "experience": "经验",
                     "project_cand": "候选", "project_md": "归档", "note_md": "知识库"}.get(layer, layer)
            scope = pet or project or "全部"
            _push(win, "applyResults",
                  {"rows": rows,
                   "note": "%s · %s：列出 %d 条" % (label, scope, len(rows))},
                  frame_id=frame_id)
        except Exception as e:
            import traceback
            traceback.print_exc()
            win._toast("浏览失败: %s" % e, True)
    elif action == "reload":
        _push(win, "applyData", _payload(win, controller), frame_id=frame_id)
    elif action == "tree":
        layer = msg.get("layer") or ""
        fn = _TREE_BY_LAYER.get(layer)
        if not fn:
            _push(win, "applyTree",
                  {"layer": layer, "error": "未知层级: %s" % layer}, frame_id=frame_id)
            return
        try:
            _push(win, "applyTree", {"layer": layer, "tree": fn()}, frame_id=frame_id)
        except Exception as e:
            import traceback
            traceback.print_exc()
            _push(win, "applyTree",
                  {"layer": layer, "error": "tree 失败: %s" % e}, frame_id=frame_id)
    elif action == "fetch_item":
        item_id = msg.get("id") or ""
        try:
            _push(win, "applyItem",
                  {"id": item_id, "detail": fetch_item(item_id)}, frame_id=frame_id)
        except Exception as e:
            import traceback
            traceback.print_exc()
            _push(win, "applyItem",
                  {"id": item_id, "error": "fetch_item 失败: %s" % e}, frame_id=frame_id)
    elif action == "rebuild":
        # 强制全组重建（_FP_VERSION 升级 / 用户手动触发）。后台线程 + 进度回调。
        _do_rebuild(win, frame_id)
    elif action == "close":
        if frame_id:
            # iframe 模式：通知父页面关闭右侧嵌入式记忆库（不要 _close 父窗口！）
            try:
                js = "window.parent && window.parent.closeMemory && window.parent.closeMemory();"
                win._webview.evaluateJavaScript_completionHandler_(js, None)
            except Exception:
                pass
            return
        win._close()


def _do_rebuild(win, frame_id):
    """强制全组重建索引（_FP_VERSION 升级 / 用户手动触发）。
    后台线程跑 ensure_indexed(force=True)，progress 回调推到前端；
    禁用同步等待，调用方已在外层线程启动。
    """
    import threading
    v = _get_vector()
    if not v.available:
        _push(win, "applyRebuildDone",
              {"ok": False, "error": "向量后端不可用（缺 chromadb/onnxruntime 或本地模型）"},
              frame_id=frame_id)
        return

    def _on_progress(done, total, group):
        try:
            _push(win, "applyRebuildProgress",
                  {"done": done, "total": total, "group": group},
                  frame_id=frame_id)
        except Exception:
            pass

    def _run():
        try:
            v.ensure_indexed(force=True, progress=_on_progress)
            total = 0
            try:
                total = v.total()
            except Exception:
                pass
            _push(win, "applyRebuildDone",
                  {"ok": True, "total": total}, frame_id=frame_id)
            # 重建完成后刷新统计/左树（不刷搜索结果，让用户按需重搜）
            _push(win, "applyData", _payload(win, None), frame_id=frame_id)
        except Exception as e:
            import traceback
            traceback.print_exc()
            _push(win, "applyRebuildDone",
                  {"ok": False, "error": "重建失败: %s" % e}, frame_id=frame_id)

    threading.Thread(target=_run, daemon=True).start()


# 窗口尺寸与聊天窗口一致（2026-09-07 用户要求"记忆库与聊天窗口一样大"）：
# 唯一真源 config.get_chat_window_size()，与 web_pages/chat.py 同源；
# 用户调整聊天窗大小时记忆库下次打开同步跟随。
from config import get_chat_window_size as _mem_cw_size
_mem_cw = _mem_cw_size()
register_page(
    "memory", "记忆库", "memory.html",
    int(_mem_cw.get("width", 1710)), int(_mem_cw.get("height", 1050)),
    sys.modules[__name__],
    min_width=int(_mem_cw.get("min_width", 800)),
    min_height=int(_mem_cw.get("min_height", 600)),
)
