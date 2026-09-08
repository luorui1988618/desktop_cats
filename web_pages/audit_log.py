# web_pages/audit_log.py
# AI 审计日志查看页（WKWebView 版，替代 audit_log_viewer.AuditLogViewer 原生窗口）
# 功能等价：筛选（日期范围/Agent/调度方式/状态/输入·输出关键字）+ 分页 + 详情弹层
#   （详情含 tool_call_logs 工具调用明细与图片预览，图片以 dataURL 内嵌规避 file:// 限制）。
# 数据源：audit_logger.AuditLogger().db_path（audit.db 只读查询）。
# 交互模型：页面加载时注入首屏 rows；筛选/翻页/详情由前端 bridge → handle 查库 →
#   evaluateJavaScript 推送（window.applyResult / window.openDetail）。
import sys
import json
import base64
import os
import sqlite3

from web_pages.base import register_page

PAGE_SIZE = 30

STATUS_OK = "success"
_STATUS_TEXT = {"keyword": "关键词", "ai_intent": "AI意图", "fallback": "兜底"}


def _fmt_bytes(n):
    try:
        n = int(n or 0)
    except (TypeError, ValueError):
        n = 0
    if n <= 0:
        return "0 B"
    if n < 1024:
        return "%d B" % n
    if n < 1024 * 1024:
        return "%.1f KB" % (n / 1024.0)
    return "%.2f MB" % (n / (1024.0 * 1024.0))


def _compression_percent(orig, comp):
    try:
        orig = int(orig or 0)
        comp = int(comp or 0)
    except (TypeError, ValueError):
        return "-"
    if orig <= 0:
        return "-"
    return "%d%%" % int(round((1.0 - comp / orig) * 100))


def _db_path():
    from audit_logger import AuditLogger
    return AuditLogger().db_path


def _list_agents(db_path):
    try:
        conn = sqlite3.connect(db_path)
        rows = conn.execute(
            "SELECT DISTINCT agent_name FROM audit_logs WHERE agent_name IS NOT NULL ORDER BY agent_name"
        ).fetchall()
        conn.close()
        return [r[0] for r in rows]
    except Exception:
        return []


def _build_where(f):
    """f: {start,end,agent,dispatch,status,in_kw,out_kw} → (where_sql, params)"""
    conds, params = [], []
    f = f or {}
    start = (f.get("start") or "").strip()
    end = (f.get("end") or "").strip()
    if start:
        conds.append("timestamp >= ?")
        params.append(start + "T00:00:00")
    if end:
        conds.append("timestamp <= ?")
        params.append(end + "T23:59:59.999")
    agent = (f.get("agent") or "").strip()
    if agent and agent != "全部":
        conds.append("agent_name = ?")
        params.append(agent)
    dm = (f.get("dispatch") or "").strip()
    dm_map = {"关键词": "keyword", "AI意图": "ai_intent", "兜底": "fallback"}
    if dm in dm_map:
        conds.append("dispatch_method = ?")
        params.append(dm_map[dm])
    st = (f.get("status") or "").strip()
    if st == "成功":
        conds.append("status = ?")
        params.append(STATUS_OK)
    elif st == "失败":
        conds.append("status = ?")
        params.append("failed")
    ink = (f.get("in_kw") or "").strip()
    if ink:
        conds.append("user_input LIKE ?")
        params.append("%" + ink + "%")
    outk = (f.get("out_kw") or "").strip()
    if outk:
        conds.append("output_content LIKE ?")
        params.append("%" + outk + "%")
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    return where, params


def _fmt_dispatch(record):
    method = record.get("dispatch_method") or ""
    if method == "keyword":
        kw = record.get("dispatch_keyword") or ""
        return "关键词(%s)" % kw if kw else "关键词"
    if method == "ai_intent":
        return "AI意图"
    if method == "fallback":
        return "兜底"
    return method or ""


def _fmt_reasoning(record):
    if record.get("reasoning_effort") is None:
        return "未记录"
    eff_map = {"low": "低", "medium": "中", "high": "高", "max": "最高"}
    if record.get("is_reasoning"):
        eff = record.get("reasoning_effort") or "high"
        return "开启·" + eff_map.get(eff, "高")
    return "关闭"


def _fmt_image_cell(record):
    """表格「图片」列短描述（与原窗口一致）。"""
    if not record.get("has_image"):
        return ""
    cnt = record.get("image_count") or 0
    comp = record.get("compressed_image_bytes") or 0
    orig = record.get("original_image_bytes") or 0
    try:
        dl = json.loads(record.get("image_details") or "[]")
    except Exception:
        dl = []
    if dl and dl[0].get("width") and dl[0].get("height"):
        return "%sx%s · 压缩后%s" % (dl[0]["width"], dl[0]["height"], _fmt_bytes(comp))
    return "%d张 压缩后%s 原%s" % (cnt, _fmt_bytes(comp), _fmt_bytes(orig))


def _row_payload(row):
    return {
        "log_id": row.get("log_id"),
        "ts": (row.get("timestamp") or "")[:19],
        "user_input": row.get("user_input") or "",
        "agent_name": row.get("agent_name") or "",
        "dispatch": _fmt_dispatch(row),
        "tools": row.get("tools_summary") or "",
        "status": row.get("status") or "",
        "reasoning": _fmt_reasoning(row),
        "token": row.get("total_tokens") or 0,
        "output": row.get("output_content") or "",
        "image": _fmt_image_cell(row),
    }


def _query(f, page):
    db = _db_path()
    where, params = _build_where(f)
    total = 0
    try:
        conn = sqlite3.connect(db)
        cur = conn.execute("SELECT COUNT(*) FROM audit_logs " + where, params)
        total = (cur.fetchone() or [0])[0]
    except Exception:
        total = 0
    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    try:
        page = max(0, min(int(page or 0), total_pages - 1))
    except (TypeError, ValueError):
        page = 0
    offset = page * PAGE_SIZE
    sql = (
        "SELECT a.*, "
        "GROUP_CONCAT(t.tool_name || ' (' || CASE WHEN t.success THEN '✓' ELSE '✗' END || ')', ', ') AS tools_summary "
        "FROM audit_logs a LEFT JOIN tool_call_logs t ON a.log_id = t.log_id "
        + where + " GROUP BY a.log_id ORDER BY a.timestamp DESC LIMIT ? OFFSET ?"
    )
    rows = []
    try:
        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        cur = conn.execute(sql, params + [PAGE_SIZE, offset])
        rows = [_row_payload(dict(r)) for r in cur.fetchall()]
        conn.close()
    except Exception:
        rows = []
    return {
        "page_size": PAGE_SIZE,
        "total": total,
        "page": page,
        "total_pages": total_pages,
        "rows": rows,
    }


def load_data(win, controller):
    """首屏：Agent 列表 + 第 0 页数据（筛选默认空）+ 记忆任务筛选枚举。"""
    db = _db_path()
    payload = _query({}, 0)
    payload["agents"] = _list_agents(db)
    try:
        import memory_audit
        payload["mem_pets"] = memory_audit.list_pets()
        payload["mem_tasks"] = memory_audit.list_tasks()
    except Exception:
        payload["mem_pets"] = []
        payload["mem_tasks"] = []
    return payload


# ---------- 桥接 ----------
def _push(win, fn_name, obj):
    """向页面推送 JSON，调用 window[fn_name](obj)。"""
    try:
        js = "%s(%s);" % (fn_name, json.dumps(obj, ensure_ascii=True))
        win._webview.evaluateJavaScript_completionHandler_(js, None)
    except Exception:
        import traceback
        traceback.print_exc()


def _tool_details(log_id):
    """log_id 的工具调用明细（原窗口 text 格式）。"""
    db = _db_path()
    out = []
    try:
        conn = sqlite3.connect(db)
        rows = conn.execute(
            "SELECT tool_name, call_time, parameters, raw_response, success, error, duration_ms "
            "FROM tool_call_logs WHERE log_id = ? ORDER BY seq", (log_id,)).fetchall()
        conn.close()
        for r in rows:
            tname, ctime, params, resp, ok, err, dur = r
            out.append({
                "tool_name": tname or "",
                "call_time": ctime or "",
                "parameters": params or "",
                "raw_response": resp or "",
                "success": bool(ok),
                "error": err or "",
                "duration_ms": dur or 0,
            })
    except Exception:
        out = []
    return out


def _img_data_url(path):
    """读图片 → dataURL（>6MB 返回 None 防推送过载）。"""
    try:
        if not path or not os.path.exists(path):
            return None
        size = os.path.getsize(path)
        if size <= 0 or size > 6 * 1024 * 1024:
            return None
        ext = (os.path.splitext(path)[1] or ".png").lower()
        mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                "gif": "image/gif", "webp": "image/webp"}.get(ext.lstrip("."), "image/png")
        with open(path, "rb") as fp:
            b64 = base64.b64encode(fp.read()).decode("ascii")
        return "data:%s;base64,%s" % (mime, b64)
    except Exception:
        return None


def _parse_images(record):
    """从 image_details（优先）或 image_paths 解析图片明细；path 换 dataURL。"""
    items = []
    try:
        dl = json.loads(record.get("image_details") or "[]")
        if isinstance(dl, list) and dl:
            for d in dl:
                items.append({
                    "name": d.get("name") or (d.get("path") or "").rsplit("/", 1)[-1],
                    "dim": ("%s×%s px" % (d.get("width"), d.get("height")))
                    if d.get("width") and d.get("height") else "尺寸未知",
                    "size": "压缩后 %s（原始 %s）" % (_fmt_bytes(d.get("compressed_bytes") or 0),
                                                    _fmt_bytes(d.get("original_bytes") or 0)),
                    "data": _img_data_url(d.get("path") or ""),
                })
            return items
    except Exception:
        pass
    paths = record.get("image_paths")
    if isinstance(paths, str):
        try:
            paths = json.loads(paths)
        except Exception:
            paths = []
    if isinstance(paths, list):
        orig = record.get("original_image_bytes") or 0
        comp = record.get("compressed_image_bytes") or 0
        for p in paths:
            items.append({
                "name": str(p).rsplit("/", 1)[-1],
                "dim": "尺寸未知",
                "size": "压缩后 %s（原始 %s）" % (_fmt_bytes(comp), _fmt_bytes(orig)),
                "data": _img_data_url(p),
            })
    return items


def _detail_fields(record):
    """详情概要 kv（结构化，替代整段纯文本主展示；text 保留作兼容）。"""
    eff = record.get("reasoning_effort")
    eff_map = {"low": "低", "medium": "中", "high": "高", "max": "最高"}
    rows = [
        ("日志ID", record.get("log_id") or ""),
        ("会话ID", record.get("session_id") or ""),
        ("时间", record.get("timestamp") or ""),
        ("用户输入", record.get("user_input") or ""),
        ("调度方式", _fmt_dispatch(record)),
        ("Agent", record.get("agent_name") or ""),
        ("Agent模型", record.get("agent_model") or ""),
        ("状态", "成功" if record.get("status") == STATUS_OK else (record.get("status") or "失败")),
    ]
    if eff is None:
        rows.append(("思考模式", "未记录（功能上线前）"))
    else:
        rows.append(("思考模式", "开启" if record.get("is_reasoning") else "关闭"))
        rows.append(("思考强度", eff_map.get(eff or "high", "高")))
        rows.append(("Token 用量", "输入 %s / 输出 %s / 总计 %s" % (
            record.get("prompt_tokens") or 0, record.get("completion_tokens") or 0,
            record.get("total_tokens") or 0)))
    if record.get("has_image"):
        orig = record.get("original_image_bytes") or 0
        comp = record.get("compressed_image_bytes") or 0
        cnt = record.get("image_count") or 0
        rows.append(("图片", "%s 张 · 原始 %s → 压缩后 %s（节省 %s）" % (
            cnt, _fmt_bytes(orig), _fmt_bytes(comp), _compression_percent(orig, comp))))
    rows.append(("总耗时", "%s ms" % (record.get("total_duration_ms") or "")))
    return [{"k": k, "v": v} for k, v in rows]


def _detail_payload(record):
    log_id = record.get("log_id")
    eff = record.get("reasoning_effort")
    eff_map = {"low": "低", "medium": "中", "high": "高", "max": "最高"}
    lines = []
    lines.append("日志ID: %s" % log_id)
    lines.append("会话ID: %s" % (record.get("session_id") or ""))
    lines.append("时间: %s" % (record.get("timestamp") or ""))
    lines.append("用户输入: %s" % (record.get("user_input") or ""))
    lines.append("调度方式: %s" % _fmt_dispatch(record))
    lines.append("Agent: %s" % (record.get("agent_name") or ""))
    lines.append("Agent模型: %s" % (record.get("agent_model") or ""))
    lines.append("状态: %s" % ("成功" if record.get("status") == STATUS_OK else (record.get("status") or "")))
    if eff is None:
        lines.append("思考模式: 未记录（该记录创建于思考/Token 追踪功能上线前）")
        lines.append("思考强度: 未记录")
        lines.append("Token 用量: 未记录")
    else:
        lines.append("思考模式: %s" % ("开启" if record.get("is_reasoning") else "关闭"))
        lines.append("思考强度: %s" % eff_map.get(eff or "high", "高"))
        lines.append("Token 用量: 输入 %s / 输出 %s / 总计 %s" % (
            record.get("prompt_tokens") or 0, record.get("completion_tokens") or 0,
            record.get("total_tokens") or 0))
    if record.get("has_image"):
        orig = record.get("original_image_bytes") or 0
        comp = record.get("compressed_image_bytes") or 0
        cnt = record.get("image_count") or 0
        lines.append("图片: %s 张，原始 %s → 压缩后 %s（节省 %s）" % (
            cnt, _fmt_bytes(orig), _fmt_bytes(comp), _compression_percent(orig, comp)))
    lines.append("输出内容:")
    lines.append(record.get("output_content") or "")
    cot = record.get("reasoning_content")
    if cot:
        lines.append("")
        lines.append("思维链（思考过程）:")
        lines.append(cot)
    elif eff is None:
        lines.append("")
        lines.append("（该记录创建于思维链追踪功能上线前，无思考过程数据）")
    lines.append("")
    lines.append("总耗时: %s ms" % (record.get("total_duration_ms") or ""))
    return {
        "meta": {
            "log_id": log_id,
            "has_image": bool(record.get("has_image")),
            "image_count": record.get("image_count") or 0,
        },
        "status": record.get("status") or "",
        "text": "\n".join(lines),
        "fields": _detail_fields(record),
        "output": record.get("output_content") or "",
        "chain": record.get("reasoning_content") or "",
        "tools": _tool_details(log_id),
        "images": _parse_images(record),
    }


def handle(win, controller, msg):
    action = msg.get("action")
    if action == "query":
        _push(win, "window.applyResult", _query(msg.get("filters") or {}, msg.get("page") or 0))
    elif action == "detail":
        log_id = msg.get("log_id")
        db = _db_path()
        try:
            conn = sqlite3.connect(db)
            conn.row_factory = sqlite3.Row
            cur = conn.execute(
                "SELECT * FROM audit_logs WHERE log_id = ?", (log_id,))
            row = cur.fetchone()
            conn.close()
        except Exception:
            row = None
        if row is None:
            win._toast("日志不存在或已被清理", True)
            return
        _push(win, "window.openDetail", _detail_payload(dict(row)))
    elif action == "mquery":
        try:
            import memory_audit
            f = msg.get("filters") or {}
            if msg.get("single") or f.get("mid"):
                # 详情：按 id 取单行
                row = memory_audit.get_by_id(f.get("mid"))
                if row:
                    _push(win, "window.openMemDetail", row)
                else:
                    win._toast("记录不存在或已被环形清理", True)
                return
            payload = memory_audit.query(
                f, msg.get("page") or 0, page_size=30)
            _push(win, "window.applyMemResult", payload)
        except Exception:
            win._toast("记忆任务审计查询失败", True)


register_page("audit_log", "AI 审计日志", "audit_log.html", 1280, 860, sys.modules[__name__])
