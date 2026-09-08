# project_distill.py — 项目域 L2 记录蒸馏（记忆系统 V11 项目域 批次②）
# ------------------------------------------------------------------
# 对齐 MVP说明V11.0-记忆系统设计方案《项目域设计》L2 生成：
#   会话结束 / 每 N 轮蒸馏时，若当前会话带 project 归属标记 → 并行产出
#   「项目记录候选」（一句话变更 + 分类：修改/重构/顽固BUG/非代码排查/决策/产物）
#   → 落 assets/shared/projects/<key>/candidates.json（status=candidate）待人审；
#   人确认后可「归档到项目文件」→ 追加写项目 notes_file（只追加 + 幂等键）。
#
# 触发节奏（复用画像蒸馏范式）：
#   · 轮次蒸馏 maybe_round_distill：每 N 个 user 轮次（config.memory.project
#     .distill_every_n_rounds）产出最近 N 轮的增量；
#   · 结束蒸馏 run_session_end_distill：离开/关闭会话前全量产出（水位去重）；
#   · 后台 daemon 线程执行，失败仅 WARN，绝不阻塞聊天主链路。
#
# 质量门（项目版，同项目内比对）：
#   rejected 不参与比对；精确相等 / 子串包含 / 编辑距离 ≥0.72 → SKIP；
#   候选明显更长（≥1.15 倍）且旧条目是 candidate → UPDATE 精修；否则 ADD。
#
# 边界：只碰项目域（project_store），不碰画像（memory_store）与技能经验
#       （experience_store）；与画像蒸馏并行独立、互不影响。
# 约束：不 import AppKit / PyObjC；纯标准库 + model_api/config/project_store。
# ------------------------------------------------------------------
import json
import re
import threading
import time

import memory_audit
import project_store

# 默认阈值（仅文案缺省；真实取值走 config.memory.project）
DEFAULT_ROUND_INTERVAL = 6
DEFAULT_COOLDOWN_SEC = 120.0
DEFAULT_MAX_CHARS = 6000

_MIN_TEXT = 8         # 记录正文低于此长度视为碎片，不落库
_MAX_ITEMS = 6        # 单次蒸馏最多落几条（防模型刷屏）
_EDIT_SAME = 0.72     # 编辑距离同义阈值
_EDIT_UPDATE = 0.55   # 同项目内"细化合并"阈值
_UPDATE_MIN_RATIO = 1.15
_FAIL_COOLDOWN = 60.0  # 模型调用失败后的冷却（内存态）

_LOCK = threading.Lock()
_fail_ts = {}         # (project, session, kind) -> 最后失败时间戳
_busy_ts = {}         # (project, session, kind) -> 最近入队时间戳（冷却去抖）

# 蒸馏完成钩子（供 UI 层刷新）：fn(project_key)，在后台 worker 线程内调用，
# 回调实现须自行切主线程（聊天页 _js 只能在主线程）。
_DONE_HOOKS = []


def register_done_hook(fn):
    """注册蒸馏完成回调（幂等去重）；异常不阻断蒸馏。"""
    if callable(fn) and fn not in _DONE_HOOKS:
        _DONE_HOOKS.append(fn)


def unregister_done_hook(fn):
    """注销回调（聊天窗 close 时调用；未注册过则无操作）。

    注意：PyObjC 对象（ChatSession 是 NSObject 子类）**不支持 weakref**，
    因此钩子表只能持有强引用，必须由持有方在 close() 显式注销，避免窗口泄漏。
    """
    try:
        _DONE_HOOKS.remove(fn)
    except (ValueError, TypeError):
        pass


def _notify_done(project_key):
    for fn in list(_DONE_HOOKS):
        try:
            fn(project_key)
        except Exception as e:
            print("[WARN] project_distill 完成回调异常:", e)


def _proj_cfg():
    try:
        from config import get_memory_project_config
        return get_memory_project_config()
    except Exception:
        return {}


def _enabled():
    try:
        from config import is_memory_project_enabled
        return is_memory_project_enabled()
    except Exception:
        return True


def _distill_model():
    """蒸馏模型：config.memory.distill_model（与画像/经验蒸馏同一配置）；空=首个启用。"""
    try:
        from config import load_config
        from model_api import select_model
        cfg = load_config()
        models = cfg.get("models") or []
        if not models:
            return None
        try:
            from config import get_memory_config
            mcfg = get_memory_config()
        except Exception:
            mcfg = {}
        name = (mcfg.get("distill_model") or "").strip() or None
        return select_model(models, name)
    except Exception as e:
        print("[WARN] project_distill 取蒸馏模型失败:", e)
        return None


def _model_name():
    try:
        m = _distill_model()
        return getattr(m, "name", None) or (m if isinstance(m, str) else "")
    except Exception:
        return ""


# ==================== 采样 ====================
def _content_text(msg):
    """消息正文 → 纯文本（兼容 str / 多模态块列表 / images 附加标记）。"""
    if not isinstance(msg, dict):
        return ""
    content = msg.get("content")
    if isinstance(content, list):
        parts = []
        for b in content:
            if isinstance(b, dict):
                parts.append(str(b.get("text") or ""))
            else:
                parts.append(str(b))
        content = "".join(parts)
    text = str(content or "").strip()
    if msg.get("images"):
        text = (text + " [图片]").strip()
    return text


def _user_round_count(messages):
    """有效 user 轮数 = role=user 且正文非空的消息条数（蒸馏节奏基准）。"""
    n = 0
    for m in messages or []:
        if isinstance(m, dict) and m.get("role") == "user" and _content_text(m):
            n += 1
    return n


def _build_sample(messages, max_rounds=None, max_chars=None):
    """消息列表 → 蒸馏输入文本（只取 user/assistant 纯文本；超限截尾部留最近）。"""
    lines = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role not in ("user", "assistant"):
            continue
        text = _content_text(m)
        if not text:
            continue
        lines.append("%s：%s" % ("用户" if role == "user" else "助手", text))
    if max_rounds:
        try:
            keep = max(1, int(max_rounds)) * 2
        except (TypeError, ValueError):
            keep = 2
        lines = lines[-keep:]
    if not lines:
        return ""
    sample = "\n".join(lines)
    try:
        cap = int(max_chars or DEFAULT_MAX_CHARS)
    except (TypeError, ValueError):
        cap = DEFAULT_MAX_CHARS
    if len(sample) > cap:
        sample = sample[-cap:]
    return sample


# ==================== 模型蒸馏 ====================
_PROMPT = (
    "你是宠物助手的项目记录蒸馏器。下面是一段归属某个项目的对话记录"
    "（项目名见输入）。请提炼本次对话中**关于这个项目**的实质进展，"
    "输出若干条「项目记录候选」。\n"
    "每条 = 一句话变更（这个项目发生了什么）+ 分类。\n"
    "分类只能取：修改 / 重构 / 顽固BUG / 非代码排查 / 决策 / 产物\n"
    "规则：\n"
    "1. 只写本项目的实质进展：改了什么、重构了什么、修了什么顽固 BUG、"
    "排查了什么非代码问题、做了什么决策、产出了什么文件/文档。\n"
    "2. 每条一句话陈述，≤60 字，具体到模块/文件/结论；不写「讨论了…」这类空话。\n"
    "3. 闲聊寒暄、与项目无关内容、重复内容一律不写；无实质进展时 items 返回空数组。\n"
    "4. 不编造、不推断未发生的事，不写建议与评价。\n"
    "只输出一个 JSON 对象（不要 markdown 代码块、不要任何其他文字）：\n"
    '{"items": [{"category": "修改", "text": "..."}]}'
)


def _extract_json(content):
    if not content:
        return None
    m = re.search(r"\{[\s\S]*\}", content)
    if not m:
        return None
    try:
        return json.loads(m.group())
    except Exception:
        return None


def _parse_output(content):
    """模型输出 → [{category, text}]；无有效记录时返回空列表。"""
    obj = _extract_json(content)
    if not isinstance(obj, dict):
        return []
    raw = obj.get("items")
    if not isinstance(raw, list):
        return []
    out = []
    seen = set()
    for it in raw:
        if not isinstance(it, dict):
            continue
        text = str(it.get("text") or "").strip()
        if len(text) < _MIN_TEXT:
            continue
        key = re.sub(r"\s+", "", text).lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({"category": str(it.get("category") or "").strip(),
                    "text": text[:project_store._TEXT_MAX]})
        if len(out) >= _MAX_ITEMS:
            break
    return out


def _call_distill(sample, project_name):
    """后台线程内调用：一次非流式补全，失败返回 None。"""
    try:
        from model_api import call_completion
    except Exception:
        return None
    model = _distill_model()
    if not model:
        print("[WARN] project_distill 无可用模型，跳过蒸馏")
        return None
    user = "项目名：%s\n\n对话记录：\n%s" % (project_name or "（未命名项目）", sample)
    try:
        resp = call_completion(
            model,
            [{"role": "system", "content": _PROMPT},
             {"role": "user", "content": user}],
            max_tokens=800, temperature=0.2, timeout=90,
        )
    except Exception as e:
        print("[WARN] project_distill 请求异常:", e)
        return None
    if not resp.get("ok"):
        print("[WARN] project_distill 请求失败:", resp.get("error"))
        return None
    return _parse_output(resp.get("content") or "")


# ==================== 质量门（项目版） ====================
def _norm_text(s):
    return re.sub(r"\s+", "", str(s or "")).lower()


def _edit_sim(a, b):
    na, nb = _norm_text(a), _norm_text(b)
    if not na or not nb:
        return 0.0
    la, lb = len(na), len(nb)
    if la == lb and na == nb:
        return 1.0
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        for j in range(1, lb + 1):
            cost = 0 if na[i - 1] == nb[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev = cur
    return 1.0 - prev[lb] / float(max(la, lb))


def _quality_gate(candidate_text, all_items):
    """项目记录质量门：同项目内比对；返回 (action, hit_item)。

    add    → 无可合并记录，新增 candidate；
    update → 与已有 candidate 同义且候选明显更长 → 精修；
    skip   → 与 confirmed 同义（人已审定不改）、或同义但候选未更完整。
    rejected 不参与比对（人已忽略，不再拿同类来打扰）。
    """
    cand_n = _norm_text(candidate_text)
    cand_len = len(cand_n)
    if not cand_len:
        return ("skip", None)
    for it in all_items or []:
        if it.get("status") == "rejected":
            continue
        old_n = _norm_text(it.get("text") or "")
        old_len = len(old_n)
        if not old_len:
            continue
        if cand_n == old_n:
            return ("skip", it)
        if old_n in cand_n or cand_n in old_n:
            if old_n in cand_n and cand_len >= int(old_len * _UPDATE_MIN_RATIO) \
                    and it.get("status") == "candidate":
                return ("update", it)
            return ("skip", it)
        es = _edit_sim(cand_n, old_n)
        if es >= _EDIT_SAME:
            return ("skip", it)
        if es >= _EDIT_UPDATE and cand_len >= int(old_len * _UPDATE_MIN_RATIO) \
                and it.get("status") == "candidate":
            return ("update", it)
    return ("add", None)


# ==================== 落盘 ====================
def _apply_items(project_key, parsed, session_id=""):
    """质量门 → 落盘；返回 {"add":n, "update":n, "skip":n}。"""
    stats = {"add": 0, "update": 0, "skip": 0}
    try:
        all_items = project_store.items(project_key)
    except Exception as e:
        print("[WARN] project_distill 读候选失败:", e)
        return stats
    for cand in parsed:
        action, hit = _quality_gate(cand["text"], all_items)
        if action == "add":
            it = project_store.add_item(project_key, cand["text"],
                                        category=cand["category"],
                                        source="主Agent", session_id=session_id)
            if it:
                all_items.append(it)
                stats["add"] += 1
            else:
                stats["skip"] += 1
        elif action == "update":
            if project_store.update_item(project_key, hit["id"],
                                         text=cand["text"],
                                         category=cand["category"]):
                stats["update"] += 1
            else:
                stats["skip"] += 1
        else:
            stats["skip"] += 1
    return stats


# ==================== 触发入口 ====================
def _cooled_down(key, cooldown=None):
    """双重冷却：失败冷却（60s） + 同项目同会话入队冷却（config，默认 120s）。"""
    now = time.time()
    with _LOCK:
        last_fail = _fail_ts.get(key, 0.0)
        if now - last_fail < _FAIL_COOLDOWN:
            return False
        try:
            cd = float(cooldown if cooldown is not None
                       else _proj_cfg().get("cooldown_sec") or DEFAULT_COOLDOWN_SEC)
        except (TypeError, ValueError):
            cd = DEFAULT_COOLDOWN_SEC
        if now - _busy_ts.get(key, 0.0) < cd:
            return False
        _busy_ts[key] = now
        return True


def _mark_fail(key):
    with _LOCK:
        _fail_ts[key] = time.time()


def maybe_round_distill(project_key, session_id, history=None):
    """每轮消息落盘后调用（仅当该会话归属某项目）：累计 ≥N 轮 → 后台蒸馏增量。

    · 幂等限流：水位 index.json.rounds[sid] 记录已推进到的 user 轮数，
      仅当「新增轮数 ≥ N」才触发；高频调用零成本。
    """
    if not _enabled() or not project_key:
        return
    try:
        cfg = _proj_cfg()
        try:
            interval = max(1, int(cfg.get("distill_every_n_rounds")
                                  or DEFAULT_ROUND_INTERVAL))
        except (TypeError, ValueError):
            interval = DEFAULT_ROUND_INTERVAL
        rounds = _user_round_count(history)
        if rounds < interval:
            return
        with _LOCK:
            done = project_store.get_round(project_key, session_id)
        if rounds - done < interval:
            return
        key = (str(project_key), str(session_id), "round")
        if not _cooled_down(key, cfg.get("cooldown_sec")):
            return
        sample = _build_sample(history, max_rounds=interval,
                               max_chars=cfg.get("max_chars"))
        if not sample:
            return
        threading.Thread(target=_round_worker,
                         args=(str(project_key), str(session_id), sample, rounds),
                         daemon=True).start()
    except Exception as e:
        print("[WARN] project_distill.maybe_round_distill:", e)


def run_session_end_distill(project_key, session_id, messages=None):
    """会话结束（关窗/切走/删除前）调用：全量产出项目记录候选（水位去重）。

    messages 由调用方在主线程预先采样传入（防会话文件随后被删除的竞争）。
    """
    if not _enabled() or not project_key:
        return
    try:
        msgs = list(messages or [])
        rounds = _user_round_count(msgs)
        if rounds <= 0:
            return
        with _LOCK:
            done = project_store.get_ended(project_key, session_id)
        if rounds <= done:
            return
        key = (str(project_key), str(session_id), "end")
        if not _cooled_down(key):
            return
        threading.Thread(target=_end_worker,
                         args=(str(project_key), str(session_id), msgs, rounds),
                         daemon=True).start()
    except Exception as e:
        print("[WARN] project_distill.run_session_end_distill:", e)


# ==================== 后台 worker ====================
def _audit(pet, detail, t0, status, project_key):
    try:
        memory_audit.record(memory_audit.TASK_PROJ_DISTILL, pet=pet or "",
                            action="distill", target=str(project_key or "")[:60],
                            detail=dict(detail or {}), source="蒸馏",
                            duration_ms=(time.time() - t0) * 1000,
                            status=status)
    except Exception:
        pass


def _worker_body(project_key, session_id, sample, tag, pet=""):
    """worker 公共体：调模型 → 质量门落盘 → 审计。返回 stats 或 None（失败）。"""
    t0 = time.time()
    name = ""
    try:
        name = project_store.project_name(project_key)
    except Exception:
        pass
    out = _call_distill(sample, name)
    if not out:
        _audit(pet, {"gate": "none", "note": "无有效记录", "kind": tag,
                     "model": _model_name()}, t0, "skipped", project_key)
        return None
    stats = _apply_items(project_key, out, session_id=session_id)
    _audit(pet, {"gate": stats, "kind": tag, "n": len(out),
                 "model": _model_name()}, t0, "success", project_key)
    print("[project_distill] 项目记录蒸馏 %s(%s): %s" % (name, project_key, stats))
    if stats.get("add") or stats.get("update"):
        _notify_done(project_key)
    return stats


def _round_worker(project_key, session_id, sample, rounds, pet=""):
    key = (project_key, session_id, "round")
    try:
        stats = _worker_body(project_key, session_id, sample, "round", pet=pet)
        # 成功才推进水位（失败/无产出 → 下一轮可重试）
        if stats is not None:
            project_store.set_round(project_key, session_id, rounds)
    except Exception as e:
        print("[WARN] project_distill 轮次蒸馏异常:", e)
        _mark_fail(key)


def _end_worker(project_key, session_id, msgs, rounds, pet=""):
    key = (project_key, session_id, "end")
    try:
        cfg = _proj_cfg()
        sample = _build_sample(msgs, max_chars=cfg.get("max_chars"))
        if not sample:
            return
        stats = _worker_body(project_key, session_id, sample, "end", pet=pet)
        if stats is not None:
            project_store.set_ended(project_key, session_id, rounds)
    except Exception as e:
        print("[WARN] project_distill 结束蒸馏异常:", e)
        _mark_fail(key)


if __name__ == "__main__":
    # 冒烟：纯函数 + 质量门 + 采样 + 解析（不调模型、不写真实载体）
    msgs = [
        {"role": "user", "content": "把中栏工作台的项目候选审阅区加上"},
        {"role": "assistant", "content": "已在 #pwork 增加候选分区，确认后写项目 md"},
    ]
    print("round:", _user_round_count(msgs))
    print("sample:\n" + _build_sample(msgs, max_rounds=2))
    print("parse(空):", _parse_output("nothing"))
    print("parse(有效):", _parse_output(
        '```json\n{"items":[{"category":"修改","text":"中栏工作台新增项目记录候选审阅区"}]}\n```'))
    print("parse(碎片):", _parse_output('{"items":[{"category":"修改","text":"ok"}]}'))
    fake = [
        {"id": "a", "text": "中栏工作台新增项目记录候选审阅区", "status": "confirmed"},
        {"id": "b", "text": "候选归档走幂等键", "status": "candidate"},
        {"id": "c", "text": "旧方案已废弃", "status": "rejected"},
    ]
    print("gate(同 confirmed):", _quality_gate("中栏工作台新增项目记录候选审阅区", fake)[0])
    print("gate(细化 candidate):",
          _quality_gate("候选归档走幂等键防重复写入 md 文件", fake)[0])
    print("gate(新记录):", _quality_gate("文件树默认黑字选中蓝字", fake)[0])
    print("gate(被忽略的):", _quality_gate("旧方案已废弃不用了", fake)[0])
