# memory_distill.py — L3-A 私有记忆「写侧生成逻辑」（记忆系统阶段 2 批次②）
# ------------------------------------------------------------------
# 对齐 MVP说明V11.0-记忆系统设计方案《写侧设计（阶段 2）》：
#   触发事件 → 采样（L1 会话片段）→ 模型异步蒸馏（后台线程，不阻塞聊天；
#   失败仅 WARN）→ 质量门（ADD 新增 / UPDATE 合并精修 / SKIP 去重）→ 落盘。
#
# 本模块职责边界：
#   · 生成侧（何时、从哪、怎么提炼）→ 本模块；
#   · 存储侧（存什么、放哪）       → memory_store.py（profile.items / notes.entries /
#                                     distill 水位）；
#   · 画像候选一律以 status=candidate 落盘，由人审定为 confirmed / rejected
#     （「模型从不悄悄改画像」：confirmed 永不被本模块改动）。
#   · 载体只写 assets/<宠物>/memory.json（per-pet 画像 + 纪要 + 水位），
#     技能经验（assets/shared/experience.json）属批次③，本模块不碰。
#
# 约束：不 import AppKit / PyObjC；纯标准库 + model_api/config/memory_store。
#       模型调用失败不阻断主流程，只在后台线程 WARN 并冷却重试。
# ------------------------------------------------------------------
import io
import json
import os
import re
import threading
import time

import memory_audit
import memory_store

# ---- 默认阈值（仅文案缺省；真实取值走 config.get_memory_config()）----
DEFAULT_ROUND_INTERVAL = 10
DEFAULT_NOTES_MAX = 20
DEFAULT_MAX_CHARS = 12000
_SIM_SAME = 0.85          # 文本同义判定阈值（子串包含 / 编辑距离）
_EDIT_SAME = 0.72         # 无包含时的编辑距离同义阈值（容忍我/的/吗等口语增删）
_UPDATE_MIN_RATIO = 1.15  # 候选比旧 candidate 长 ≥1.15 倍才允许 UPDATE 精修
_FAIL_COOLDOWN = 60.0     # 模型调用失败后的冷却秒数（内存态，防网络故障期刷请求）

_LOCK = threading.Lock()
_fail_ts = {}             # (system_name, session_id, kind) -> 最后失败时间戳


# ==================== 配置 ====================
def _memory_cfg():
    from config import get_memory_config
    return get_memory_config()


def _enabled():
    from config import is_memory_distill_enabled
    try:
        return is_memory_distill_enabled()
    except Exception:
        return False


def _distill_model():
    """蒸馏模型：config.memory.distill_model 指定名称（空=首个启用模型）。"""
    from config import load_config
    from model_api import select_model
    try:
        cfg = load_config()
        models = cfg.get("models") or []
        if not models:
            return None
        name = (_memory_cfg().get("distill_model") or "").strip() or None
        return select_model(models, name)
    except Exception as e:
        print("[WARN] memory_distill 取蒸馏模型失败:", e)
        return None


# ==================== 采样（L1 → 文本） ====================
def _session_path(system_name, session_id):
    return os.path.join(memory_store.ASSETS_DIR, system_name or "",
                        "sessions", "%s.json" % str(session_id))


def _load_session_messages(system_name, session_id):
    """读 assets/<宠物>/sessions/<id>.json 的 messages；缺失/损坏返回 None。"""
    try:
        path = _session_path(system_name, session_id)
        if not os.path.exists(path):
            return None
        with io.open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        msgs = data.get("messages") if isinstance(data, dict) else None
        return msgs if isinstance(msgs, list) else None
    except Exception as e:
        print("[WARN] memory_distill 读会话失败(%s/%s): %s"
              % (system_name, session_id, e))
        return None


def _content_text(msg):
    """消息正文 → 纯文本（兼容 str / 多模态块列表 / images 附加标记）。"""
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
    """把消息列表转蒸馏输入文本。

    · 只取 user/assistant 纯文本，过滤空正文与图片字段；
    · max_rounds 时取最近 N 轮（轮次蒸馏窗口）；max_chars 超限截尾部（保留最近）。
    """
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
        label = "用户" if role == "user" else "助手"
        lines.append("%s：%s" % (label, text))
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
_PROMPT_ROUND = (
    "你是宠物助手的记忆蒸馏器。下面是主人与宠物助手的一段对话记录，"
    "请提取关于【主人】的稳定画像候选条目（可长期复用、明确体现在对话中的信息）。\n"
    "条目类型只能取：preference(偏好) / aversion(忌讳) / habit(习惯) / "
    "commitment(承诺) / fact(事实) / other(其他)。\n"
    "规则：\n"
    "1. 只提取明确、稳定的信息；一次性事件、寒暄、疑问句、不确定内容一律不写。\n"
    "2. 每条用陈述句、≤40 字，客观描述，不编造、不推断动机、不评价。\n"
    "3. 同一条信息只出现一次；若本条无合适内容，profile 返回空数组。\n"
    "4. 图片内容无法确认时不写。\n"
    "只输出一个 JSON 对象（不要 markdown 代码块、不要任何其他文字）：\n"
    '{"profile": [{"type": "preference", "text": "..."}]}'
)

_PROMPT_END = _PROMPT_ROUND.replace(
    '只输出一个 JSON 对象（不要 markdown 代码块、不要任何其他文字）：\n'
    '{"profile": [{"type": "preference", "text": "..."}]}',
    '另请写一份会话纪要 summary（≤300 字，纯文本），概括本次聊了什么话题、'
    '有哪些结论/约定/待办/重要情绪，供日后回答"上次聊过什么"。\n'
    '只输出一个 JSON 对象（不要 markdown 代码块、不要任何其他文字）：\n'
    '{"profile": [{"type": "preference", "text": "..."}], "summary": "..."}',
)


def _extract_json(content):
    """从模型输出中提取首个 {...} JSON 对象（容忍代码块/前后缀文字）。"""
    if not content:
        return None
    m = re.search(r"\{[\s\S]*\}", content)
    if not m:
        return None
    try:
        return json.loads(m.group())
    except Exception:
        return None


def _parse_profile_candidates(raw):
    """规范化模型返回的画像候选：type 合法化、text 去空去重。"""
    out = []
    if not isinstance(raw, list):
        return out
    seen = set()
    for it in raw:
        if not isinstance(it, dict):
            continue
        text = str(it.get("text") or "").strip()
        if not text or len(text) > memory_store._TEXT_MAX:
            continue
        t = it.get("type")
        if t not in memory_store.PROFILE_TYPES:
            t = "fact"
        key = _norm_text(text)
        if key in seen:
            continue
        seen.add(key)
        out.append({"type": t, "text": text})
    return out


def _parse_output(content, with_summary):
    obj = _extract_json(content)
    if not isinstance(obj, dict):
        return None
    profile = _parse_profile_candidates(obj.get("profile"))
    summary = ""
    if with_summary:
        summary = str(obj.get("summary") or "").strip()
        if summary:
            summary = summary[:memory_store._SUMMARY_MAX]
    return {"profile": profile, "summary": summary}


def _call_distill(sample, with_summary):
    """后台线程内调用：一次非流式补全，失败返回 None（调用方 WARN）。"""
    from model_api import call_completion
    model = _distill_model()
    if not model:
        print("[WARN] memory_distill 无可用模型，跳过蒸馏")
        return None
    system_prompt = _PROMPT_END if with_summary else _PROMPT_ROUND
    try:
        resp = call_completion(
            model,
            [{"role": "system", "content": system_prompt},
             {"role": "user", "content": "对话记录：\n" + sample}],
            max_tokens=1200, temperature=0.2, timeout=120,
        )
    except Exception as e:
        print("[WARN] memory_distill 请求异常:", e)
        return None
    if not resp.get("ok"):
        print("[WARN] memory_distill 请求失败:", resp.get("error"))
        return None
    return _parse_output(resp.get("content") or "", with_summary)


# ==================== 质量门（ADD / UPDATE / SKIP） ====================
def _norm_text(s):
    return re.sub(r"\s+", "", str(s or "")).lower()


def _bigrams(s):
    s = _norm_text(s)
    if len(s) < 2:
        return set(s) if s else set()
    return set(s[i:i + 2] for i in range(len(s) - 1))


def _edit_sim(a, b):
    """编辑距离相似度 [0,1]：1 - lev(a,b)/max(len)。短句口语增删（我/的/吗）鲁棒。"""
    na, nb = _norm_text(a), _norm_text(b)
    if not na or not nb:
        return 0.0
    la, lb = len(na), len(nb)
    if la == lb and na == nb:
        return 1.0
    # DP（单行滚动数组），防长文本内存膨胀
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        for j in range(1, lb + 1):
            cost = 0 if na[i - 1] == nb[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev = cur
    return 1.0 - prev[lb] / float(max(la, lb))


def _similar(a, b):
    """综合相似度（自测/诊断用）：子串长度比与编辑相似度取大者。"""
    na, nb = _norm_text(a), _norm_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    best = 0.0
    if na in nb or nb in na:
        best = min(len(na), len(nb)) / float(max(len(na), len(nb)))
    return max(best, _edit_sim(na, nb))


def _quality_gate(candidate_text, items):
    """对单条候选跑质量门。

    返回 (action, hit_item)：
      add    → 与已有条目无同义，可新增（status=candidate 落盘）；
      update → 与已有 candidate 同义且候选明显更长（含旧文本，≥1.15 倍）
                → 精修该 candidate 文本（保留 id/created/source/type）；
      skip   → 与已有人审定条目（confirmed）同义 → 不提不改；
               与已有 candidate 同义且候选未明显更长 → 已有同/更完整表述。
    rejected（人已忽略）不参与比对——允许日后新表述再次提出。
    """
    cand_n = _norm_text(candidate_text)
    cand_len = len(cand_n)
    if not cand_len:
        return ("add", None)
    for it in items:
        if it.get("status") == "rejected":
            continue
        old_n = _norm_text(it.get("text") or "")
        old_len = len(old_n)
        if not old_len:
            continue
        if cand_n == old_n:
            return ("skip", it)
        # 子串包含 → 长度比决定「同义」还是「新增细化」
        if old_n in cand_n or cand_n in old_n:
            if cand_len > old_len and cand_len >= int(old_len * _UPDATE_MIN_RATIO) \
                    and old_n in cand_n:
                # 候选完整包含旧文本且明显更长 → 新增信息
                if it.get("status") == "candidate":
                    return ("update", it)
                return ("skip", it)   # confirmed 人已审定，模型不得改
            return ("skip", it)       # 同义（候选更短或增量不足）
        # 无包含关系 → 编辑距离高重叠视为同义（容忍我/的/吗等口语增删）
        if _edit_sim(cand_n, old_n) >= _EDIT_SAME:
            return ("skip", it)
    return ("add", None)


def _apply_candidates(system_name, candidates):
    """批量质量门 → 落盘。返回统计 {"add","update","skip"}。"""
    stats = {"add": 0, "update": 0, "skip": 0}
    try:
        items = memory_store.profile_items(system_name)
    except Exception as e:
        print("[WARN] memory_distill 读画像失败:", e)
        return stats
    for c in candidates:
        action, hit = _quality_gate(c["text"], items)
        if action == "add":
            item = memory_store.add_item(system_name, c["type"], c["text"],
                                         source="主Agent", status="candidate")
            if item:
                stats["add"] += 1
                items.append(item)
        elif action == "update":
            if memory_store.update_item(system_name, hit["id"], text=c["text"]):
                stats["update"] += 1
        else:
            stats["skip"] += 1
    return stats


# ==================== 触发入口 ====================
def _cooled_down(key):
    """失败冷却：_FAIL_COOLDOWN 内不重试同一 (会话, 类型)。"""
    last = _fail_ts.get(key, 0.0)
    if time.time() - last < _FAIL_COOLDOWN:
        return False
    _fail_ts[key] = time.time()
    return True


def maybe_round_distill(system_name, session_id, history=None):
    """每轮消息落盘后调用：累计 ≥N 轮新消息 → 后台蒸馏最近 N 轮画像增量。

    · 幂等限流：水位 distill.rounds[sid] 记录已推进到的 user 轮数，
      仅当「新增轮数 ≥ N」才触发；调用方（含 close/切换等）高频调用零成本。
    · 蒸馏在 daemon 线程执行，不阻塞主线程；失败仅 WARN。
    """
    if not _enabled():
        return
    try:
        mcfg = _memory_cfg()
        try:
            interval = max(1, int(mcfg.get("distill_every_n_rounds")
                                  or DEFAULT_ROUND_INTERVAL))
        except (TypeError, ValueError):
            interval = DEFAULT_ROUND_INTERVAL
        if history is None:
            history = _load_session_messages(system_name, session_id)
        rounds = _user_round_count(history)
        if rounds < interval:
            return
        with _LOCK:
            done = memory_store.get_distill_round(system_name, session_id)
            if rounds - done < interval:
                return
        key = (system_name, str(session_id), "round")
        if not _cooled_down(key):
            return
        sample = _build_sample(history, max_rounds=interval,
                               max_chars=mcfg.get("distill_max_chars"))
        if not sample:
            return
        threading.Thread(target=_round_worker,
                         args=(system_name, session_id, sample, rounds),
                         daemon=True).start()
    except Exception as e:
        print("[WARN] memory_distill.maybe_round_distill:", e)


def run_session_end_distill(system_name, session_id, messages=None):
    """会话结束（关窗 / 切走 / 删除前）调用：全量画像候选 + 纪要环形入 notes。

    · messages 可由调用方在主线程预先采样传入（防会话文件随后被删除的竞争）；
      缺省则本函数内读会话文件。
    · 水位 distill.ended[sid] 防同一会话反复全量蒸馏（同轮次无新增则跳过）。
    """
    if not _enabled():
        return
    try:
        msgs = messages
        if msgs is None:
            msgs = _load_session_messages(system_name, session_id)
        rounds = _user_round_count(msgs)
        if rounds <= 0:
            return
        with _LOCK:
            done = memory_store.get_distill_ended(system_name, session_id)
            if rounds <= done:
                return
        key = (system_name, str(session_id), "end")
        if not _cooled_down(key):
            return
        msgs = list(msgs or [])   # 拷贝：防调用方随后改动 / 会话文件删除竞争
        threading.Thread(target=_end_worker,
                         args=(system_name, session_id, msgs, rounds),
                         daemon=True).start()
    except Exception as e:
        print("[WARN] memory_distill.run_session_end_distill:", e)


# ==================== 后台 worker ====================
def _audit(task, pet, **kw):
    try:
        memory_audit.record(task, pet=pet, **kw)
    except Exception:
        pass


def _distill_model_name():
    """蒸馏所用模型名（审计 detail 用）；失败返回空串。"""
    try:
        m = _distill_model()
        return getattr(m, "name", None) or (m if isinstance(m, str) else "")
    except Exception:
        return ""


def _round_worker(system_name, session_id, sample, rounds):
    t0 = time.time()
    try:
        out = _call_distill(sample, with_summary=False)
        if not out:
            print("[WARN] memory_distill 轮次蒸馏无结果，会话 %s" % session_id)
            return
        stats = _apply_candidates(system_name, out["profile"])
        print("[memory_distill] 轮次蒸馏完成 %s: %s"
              % (session_id, stats))
        _advance_round(system_name, session_id, rounds)
        _audit(memory_audit.TASK_DISTILL_ROUND, system_name,
               action="distill", target=str(session_id),
               detail={"rounds": rounds, "gate": stats,
                       "model": _distill_model_name()},
               source="蒸馏", duration_ms=(time.time() - t0) * 1000)
    except Exception as e:
        print("[WARN] memory_distill 轮次蒸馏异常:", e)
        _audit(memory_audit.TASK_DISTILL_ROUND, system_name,
               action="distill", target=str(session_id),
               detail={"error": str(e)[:300]}, source="蒸馏",
               duration_ms=(time.time() - t0) * 1000, status="failed")


def _end_worker(system_name, session_id, msgs, rounds):
    t0 = time.time()
    try:
        mcfg = _memory_cfg()
        try:
            max_chars = int(mcfg.get("distill_max_chars") or DEFAULT_MAX_CHARS)
        except (TypeError, ValueError):
            max_chars = DEFAULT_MAX_CHARS
        sample = _build_sample(msgs, max_rounds=None, max_chars=max_chars)
        if not sample:
            _advance_end(system_name, session_id, rounds)
            _audit(memory_audit.TASK_DISTILL_END, system_name,
                   action="distill", target=str(session_id),
                   detail={"rounds": rounds, "note": "无内容可蒸馏",
                           "model": _distill_model_name()},
                   source="蒸馏", duration_ms=(time.time() - t0) * 1000,
                   status="skipped")
            return
        out = _call_distill(sample, with_summary=True)
        if not out:
            print("[WARN] memory_distill 会话结束蒸馏无结果，会话 %s" % session_id)
            return
        if out["profile"]:
            stats = _apply_candidates(system_name, out["profile"])
        else:
            stats = {"add": 0, "update": 0, "skip": 0}
        note = None
        if out.get("summary"):
            try:
                cap = int(mcfg.get("notes_max_entries") or DEFAULT_NOTES_MAX)
            except (TypeError, ValueError):
                cap = DEFAULT_NOTES_MAX
            note = memory_store.append_note(system_name, out["summary"],
                                            source="主Agent", max_entries=cap)
        print("[memory_distill] 会话结束蒸馏完成 %s: %s | 纪要: %s"
              % (session_id, stats, "已入环形" if note else "无"))
        _advance_end(system_name, session_id, rounds)
        _audit(memory_audit.TASK_DISTILL_END, system_name,
               action="distill", target=str(session_id),
               detail={"rounds": rounds, "gate": stats,
                       "note": bool(note), "model": _distill_model_name()},
               source="蒸馏", duration_ms=(time.time() - t0) * 1000)
    except Exception as e:
        print("[WARN] memory_distill 会话结束蒸馏异常:", e)
        _audit(memory_audit.TASK_DISTILL_END, system_name,
               action="distill", target=str(session_id),
               detail={"error": str(e)[:300]}, source="蒸馏",
               duration_ms=(time.time() - t0) * 1000, status="failed")


def _advance_round(system_name, session_id, rounds):
    """轮次蒸馏成功才推进水位（失败不推进 → 后续触发自然重试）。"""
    try:
        memory_store.set_distill_round(system_name, session_id, rounds)
    except Exception as e:
        print("[WARN] memory_distill 推进轮次水位失败:", e)


def _advance_end(system_name, session_id, rounds):
    try:
        memory_store.set_distill_ended(system_name, session_id, rounds)
    except Exception as e:
        print("[WARN] memory_distill 推进会话结束水位失败:", e)


if __name__ == "__main__":
    # 快速冒烟：仅验证纯函数（不调模型、不写宠物目录）
    msgs = [
        {"role": "user", "content": "我喜欢简洁的回答"},
        {"role": "assistant", "content": "好的，记住了"},
        {"role": "user", "content": "晚上十点后别提醒我工作"},
        {"role": "assistant", "content": "好的，晚上不打扰"},
        {"role": "user", "content": "帮我记一下明天上午开会"},
    ]
    print("user_round_count:", _user_round_count(msgs))
    s = _build_sample(msgs, max_rounds=2)
    print("sample(最近2轮):\n" + s)
    s_full = _build_sample(msgs, max_rounds=None, max_chars=2000)
    print("full len:", len(s_full))
    print("similar(同句):", round(_similar("我喜欢简洁的回答", "我喜欢简洁的回答"), 3))
    print("similar(含改):", round(_similar("我喜欢简洁的回答", "喜欢简洁回答"), 3))
    print("similar(无关):", round(_similar("晚上十点别提醒我", "喜欢蓝色"), 3))
    fake_items = [
        {"id": "c1", "type": "preference", "text": "我喜欢简洁的回答",
         "status": "confirmed", "source": "人"},
        {"id": "c2", "type": "habit", "text": "晚上十点后不工作",
         "status": "candidate", "source": "主Agent"},
        {"id": "c3", "type": "fact", "text": "养了一只猫",
         "status": "rejected", "source": "人"},
    ]
    print("gate(同confirmed口语差):", _quality_gate("喜欢简洁回答", fake_items)[0])
    print("gate(细化candidate):", _quality_gate("晚上十点后不工作，也不处理工作消息", fake_items)[0])
    print("gate(新事实):", _quality_gate("家里养了两只猫，一只叫团团", fake_items)[0])
    print("gate(纯重复):", _quality_gate("晚上十点后不工作", fake_items)[0])
    print("gate(被忽略旧事):", _quality_gate("养了一只猫，很粘人", fake_items)[0])
    parsed = _parse_output('```json\n{"profile": [{"type": "preference", "text": "喜欢暖色"}],'
                           ' "summary": "聊了配色偏好"}\n```', with_summary=True)
    print("parse:", parsed)
