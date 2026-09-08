# experience_distill.py — 技能经验蒸馏（记忆系统阶段 2 批次③）
# ------------------------------------------------------------------
# 对齐 MVP说明V11.0-记忆系统设计方案《生成逻辑》触发表：
#   「技能 / API 工具调用成功 → audit 上下文 + 会话片段 → 一条经验：
#     做了什么 + 关键参数 + 结果 + 坑」→ 全局经验库（跨宠物）。
#
# 触发节奏（方案甲，已与用户拍板）：调用成功即蒸馏——
#   · 统一单点：AuditLogger.create_log_entry 成功落库后（audit_logger 模块级
#     钩子 _AFTER_LOG_HOOKS），本模块 import 时自注册；
#   · 过滤：仅 tool_calls 中存在 success=True 的调用才排队；
#   · 去抖：同技能冷却（config.memory.experience.cooldown_sec，默认 300s），
#     防连发轰炸；失败冷却 60s 自然重试；
#   · 蒸馏在后台 daemon 线程执行，失败仅 WARN，绝不阻塞主链路。
#
# 质量门：与画像同思路但按经验语义——同 skill 组内优先比对（confirmed 不改、
#   rejected 不比对）；精确相等/子串明显更长→UPDATE(candidate)/子串同义/编辑距离
#   ≥0.72 → SKIP；无命中 → ADD（status=candidate，人审定后 confirmed）。
#
# 载体：experience_store.py（assets/shared/experience.json，全局一份）；
#   审计：memory_audit（exp_distill 任务统计 + exp_add/exp_update 单条）。
# 约束：不 import AppKit / PyObjC；纯标准库 + model_api/config/store。
# ------------------------------------------------------------------
import json
import os
import re
import threading
import time

import audit_logger
import experience_store
import memory_audit

# 默认阈值（仅文案缺省；真实取值走 config.memory.experience）：
DEFAULT_COOLDOWN_SEC = 300.0
DEFAULT_MAX_CHARS = 2000
_MIN_TEXT = 20        # 经验正文低于此长度视为碎片，不落库
_SIM_CONTAIN = 0.85   # 子串包含同义阈值（长度比）
_EDIT_SAME = 0.72     # 编辑距离同义阈值（同 skill 口语差 / 跨 skill 防重复）
_EDIT_UPDATE = 0.55   # 同 skill 编辑距离"细化合并"阈值（插字/补细节 → UPDATE）
_UPDATE_MIN_RATIO = 1.15
_FAIL_COOLDOWN = 60.0

_LOCK = threading.Lock()
_cool_ts = {}         # skill 名 -> 最近蒸馏时间戳（冷却去抖，内存态）
_fail_ts = {}         # skill 名 -> 最近失败时间戳

_REGISTERED = False


def _exp_cfg():
    try:
        from config import get_memory_experience_config
        return get_memory_experience_config()
    except Exception:
        return {}


def _enabled():
    try:
        from config import is_memory_experience_enabled
        return is_memory_experience_enabled()
    except Exception:
        return False


def _distill_model():
    """蒸馏模型：config.memory.distill_model（与画像蒸馏同一配置）；空=首个启用。"""
    try:
        from config import load_config
        from model_api import select_model
        cfg = load_config()
        models = cfg.get("models") or []
        if not models:
            return None
        mcfg = None
        try:
            from config import get_memory_config
            mcfg = get_memory_config()
        except Exception:
            mcfg = {}
        name = (mcfg.get("distill_model") or "").strip() or None
        return select_model(models, name)
    except Exception as e:
        print("[WARN] experience_distill 取蒸馏模型失败:", e)
        return None


# ==================== 注册审计后钩子 ====================
def _register_hook():
    """幂等自注册到 audit_logger 模块级钩子列表。"""
    global _REGISTERED
    if _REGISTERED:
        return
    try:
        audit_logger.register_after_log_hook(_on_audit_log)
        _REGISTERED = True
    except Exception as e:
        print("[WARN] experience_distill 注册审计钩子失败:", e)


# ==================== 钩子：成功调用 → 排队 ====================
def _on_audit_log(session_id=None, user_input="", tool_calls=None,
                  output_content="", status="success"):
    """审计落库后触发：取最后一个成功调用的工具，构造采样并排队后台蒸馏。"""
    try:
        if not _enabled():
            return
        tcs = tool_calls or []
        hit = None
        for tc in tcs:
            if tc and tc.get("success"):
                hit = tc
        if hit is None:
            return
        name = str(hit.get("tool_name") or "").strip() or "通用"
        if not _cooldown_ok(name):
            return
        sample = _build_sample(str(user_input or ""), hit, str(output_content or ""))
        if not sample:
            return
        threading.Thread(target=_worker,
                         args=(name, sample),
                         daemon=True).start()
    except Exception as e:
        print("[WARN] experience_distill 钩子处理异常:", e)


def _cooldown_ok(skill):
    """冷却去抖：蒸馏成功/失败都冷却；冷却窗口内直接跳过（幂等防连发）。"""
    with _LOCK:
        now = time.time()
        try:
            cd = float(_exp_cfg().get("cooldown_sec") or DEFAULT_COOLDOWN_SEC)
        except (TypeError, ValueError):
            cd = DEFAULT_COOLDOWN_SEC
        last_ok = _cool_ts.get(skill, 0.0)
        last_fail = _fail_ts.get(skill, 0.0)
        if now - last_ok < cd:
            return False
        if now - last_fail < _FAIL_COOLDOWN:
            return False
        # 占位：进入队列即视作“尝试过”，防并发重复排队
        _cool_ts[skill] = now
        return True


# ==================== 采样 ====================
def _trunc(s, cap):
    s = str(s or "")
    if len(s) <= cap:
        return s
    return s[:cap] + "…(截断)"


def _build_sample(user_input, tool_call, output_content):
    """把一次成功调用组装成蒸馏输入（user 请求 + 工具名 + 关键参数 + 结果摘要）。"""
    lines = []
    if user_input.strip():
        lines.append("用户请求：%s" % _trunc(user_input, 200))
    name = str(tool_call.get("tool_name") or "").strip() or "通用"
    lines.append("工具/技能：%s" % name)
    params = tool_call.get("parameters")
    if params:
        try:
            pj = json.dumps(params, ensure_ascii=False, default=str)
        except Exception:
            pj = str(params)
        lines.append("关键参数：%s" % _trunc(pj, 400))
    raw = tool_call.get("raw_response")
    if raw is None:
        raw = output_content
    if raw:
        rj = str(raw)
        if not rj.strip():
            rj = str(output_content or "")
        lines.append("结果：%s" % _trunc(rj, 600))
    else:
        lines.append("结果：执行成功（无返回内容）")
    sample = "\n".join(lines)
    try:
        cap = int(_exp_cfg().get("max_chars") or DEFAULT_MAX_CHARS)
    except (TypeError, ValueError):
        cap = DEFAULT_MAX_CHARS
    return sample[:cap]


# ==================== 模型蒸馏 ====================
_PROMPT = (
    "你是宠物助手的技能经验蒸馏器。下面是一次技能/工具调用的完整记录"
    "（用户请求 + 工具名 + 关键参数 + 执行结果）。\n"
    "请总结成**一条**可复用的技能经验——以后做同类任务可直接参考的"
    "「怎么做 + 关键参数 + 结果 + 踩坑」，供主人和助手日后复用。\n"
    "要求：\n"
    "1. text 用陈述句，具体、含关键参数/结果/坑，≤200 字；title 为该经验的短标题 ≤18 字；\n"
    "2. skill 填工具/技能名（与输入一致，不翻译、不缩写）；\n"
    "3. 只提炼明确、可复用的信息；调用平淡无信息量（如只是查询成功、无任何技巧）时，"
    "三个字段都返回空字符串；\n"
    "4. 不编造、不推断、不评价，不写「建议主人…」这类无效内容。\n"
    "只输出一个 JSON 对象（不要 markdown 代码块、不要任何其他文字）：\n"
    '{"skill": "记账技能", "title": "…", "text": "…"}'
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
    """模型输出 → {skill,title,text}；无有效经验时返回 None。"""
    obj = _extract_json(content)
    if not isinstance(obj, dict):
        return None
    skill = str(obj.get("skill") or "").strip()[:40]
    title = str(obj.get("title") or "").strip()[:40]
    text = str(obj.get("text") or "").strip()
    if len(text) < _MIN_TEXT:
        return None
    return {
        "skill": skill or "通用",
        "title": title,
        "text": text[:experience_store._TEXT_MAX],
    }


def _call_distill(sample):
    """后台线程内调用：一次非流式补全，失败返回 None。"""
    try:
        from model_api import call_completion
    except Exception:
        return None
    model = _distill_model()
    if not model:
        print("[WARN] experience_distill 无可用模型，跳过蒸馏")
        return None
    try:
        resp = call_completion(
            model,
            [{"role": "system", "content": _PROMPT},
             {"role": "user", "content": "调用记录：\n" + sample}],
            max_tokens=600, temperature=0.2, timeout=90,
        )
    except Exception as e:
        print("[WARN] experience_distill 请求异常:", e)
        return None
    if not resp.get("ok"):
        print("[WARN] experience_distill 请求失败:", resp.get("error"))
        return None
    return _parse_output(resp.get("content") or "")


# ==================== 质量门（经验版：同 skill 优先） ====================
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


def _quality_gate(skill, candidate_text, all_items):
    """经验质量门：同 skill 条目优先比对；返回 (action, hit_item)。

    add    → 无可合并经验，新增 candidate；
    update → 与已有 candidate 同 skill 且候选完整包含旧文本且明显更长 → 精修；
    skip   → 与 confirmed 同义（人已审定不改）、或同义但候选未更完整。
    rejected 不参与比对；跨 skill 的完全相同文本也判同义（防止全局刷重复）。
    """
    cand_n = _norm_text(candidate_text)
    cand_len = len(cand_n)
    if not cand_len:
        return ("skip", None)
    cand_skill = _norm_text(skill or "")
    same = []
    cross = []
    for it in all_items:
        if it.get("status") == "rejected":
            continue
        (same if _norm_text(it.get("skill") or "") == cand_skill else cross).append(it)
    # 同 skill：口语差 / 细化合并都可识别（宽松编辑阈值）；
    # 跨 skill：仅强同义（0.72）判 SKIP，防不同技能经验互相合并。
    for pool, upd_min in ((same, _EDIT_UPDATE), (cross, _EDIT_SAME)):
        for it in pool:
            old_n = _norm_text(it.get("text") or "")
            old_len = len(old_n)
            if not old_len:
                continue
            if cand_n == old_n:
                return ("skip", it)
            if old_n in cand_n or cand_n in old_n:
                if cand_len > old_len and cand_len >= int(old_len * _UPDATE_MIN_RATIO) \
                        and old_n in cand_n:
                    if it.get("status") == "candidate":
                        return ("update", it)
                    return ("skip", it)
                return ("skip", it)
            es = _edit_sim(cand_n, old_n)
            if es >= _EDIT_SAME:
                return ("skip", it)
            if pool is same and es >= upd_min:
                # 同 skill 细化：候选与旧文本主题相同且明显更长 → 合并进 candidate
                if cand_len >= int(old_len * _UPDATE_MIN_RATIO):
                    if it.get("status") == "candidate":
                        return ("update", it)
                    return ("skip", it)
                return ("skip", it)
    return ("add", None)


# ==================== 后台 worker ====================
def _apply_one(parsed):
    """质量门 → 落盘单条；返回 action 字符串。"""
    try:
        all_items = experience_store.items()
    except Exception as e:
        print("[WARN] experience_distill 读经验库失败:", e)
        return "skip"
    action, hit = _quality_gate(parsed["skill"], parsed["text"], all_items)
    if action == "add":
        if experience_store.add_item(parsed["skill"], parsed["title"],
                                     parsed["text"], source=parsed["skill"]):
            return "add"
        return "skip"
    if action == "update":
        if experience_store.update_item(hit["id"], skill=parsed["skill"],
                                        title=parsed["title"], text=parsed["text"]):
            return "update"
        return "skip"
    return "skip"


def _worker(skill_name, sample):
    t0 = time.time()
    try:
        out = _call_distill(sample)
        if not out:
            print("[WARN] experience_distill 无有效经验（%s）" % skill_name)
            _mark_fail(skill_name)
            _audit_task(skill_name, {"gate": "none", "note": "无有效经验"},
                        t0, "skipped")
            return
        action = _apply_one(out)
        _mark_ok(skill_name)
        _audit_task(out["skill"] or skill_name,
                    {"gate": action, "skill": out["skill"] or skill_name,
                     "model": _model_name()}, t0, "success")
        print("[experience_distill] 技能经验蒸馏 %s: %s"
              % (out["skill"] or skill_name, action))
    except Exception as e:
        print("[WARN] experience_distill 蒸馏异常:", e)
        _mark_fail(skill_name)
        _audit_task(skill_name, {"error": str(e)[:300]}, t0, "failed")


def _mark_ok(skill):
    with _LOCK:
        _cool_ts[skill] = time.time()
        _fail_ts.pop(skill, None)


def _mark_fail(skill):
    with _LOCK:
        _fail_ts[skill] = time.time()


def _model_name():
    try:
        m = _distill_model()
        return getattr(m, "name", None) or (m if isinstance(m, str) else "")
    except Exception:
        return ""


def _audit_task(skill, detail, t0, status):
    try:
        memory_audit.record(memory_audit.TASK_EXP_DISTILL, pet="",
                            action="distill", target=str(skill or "")[:60],
                            detail=dict(detail or {}), source="蒸馏",
                            duration_ms=(time.time() - t0) * 1000,
                            status=status)
    except Exception:
        pass


_register_hook()


if __name__ == "__main__":
    # 冒烟：纯函数 + 质量门 + 采样（不调模型、不写真实载体）
    tc = {"tool_name": "记账技能", "parameters": {"user_text": "记一笔午餐 25 元"},
          "raw_response": "已成功写入 1 笔：午餐 25 元", "success": True,
          "duration_ms": 1200}
    s = _build_sample("帮我记一笔账，午餐 25 元", tc, "")
    print("sample:\n" + s)
    print("parse(空):", _parse_output("nothing"))
    print("parse(有效):", _parse_output(
        '```json\n{"skill": "记账技能", "title": "带图记账传 images", '
        '"text": "记带小票的账时参数要传图片路径数组，否则模型假成功不落库。"}\n```'))
    print("parse(碎片):", _parse_output('{"skill": "x", "title": "", "text": "ok"}'))
    fake_items = [
        {"id": "c1", "skill": "记账技能", "text": "带图记账需传图片路径数组",
         "status": "confirmed", "source": "人"},
        {"id": "c2", "skill": "记账技能", "text": "金额为空默认记支出",
         "status": "candidate", "source": "蒸馏"},
        {"id": "c3", "skill": "PPT技能", "text": "模板色板用工行红",
         "status": "rejected", "source": "人"},
    ]
    print("gate(同confirmed口语差):", _quality_gate("记账技能", "带图记账传图片路径", fake_items)[0])
    print("gate(细化candidate):", _quality_gate("记账技能", "金额为空时默认记支出，分类走餐饮", fake_items)[0])
    print("gate(跨skill新经验):", _quality_gate("金价技能", "金价查询返回历史序列需自行截断", fake_items)[0])
    print("gate(纯重复):", _quality_gate("记账技能", "带图记账需传图片路径数组", fake_items)[0])
    print("gate(被忽略旧事):", _quality_gate("PPT技能", "模板色板用工行红，标题金", fake_items)[0])
