# web_pages/agent.py
# 批② · Agent 配置（config.json → agents[] 单个 agent）
# 字段/校验契约与 agent_config_window.py 保持一致：
#   - max_reply_tokens / accounting_batch_size 留空或非数字 → 删除字段（回落代码默认）
#   - routing_threshold 非数字 → 0.7
#   - vision_image_compression 只存被覆盖的键，缺省回退全局；范围校验与全局卡片一致
#   - specialist：trigger_keywords 逗号拆分、tools = 勾选的技能 type
#   - 全部 agent 都有 api_tools（模型经 tool_calls 调用的工具，与技能 tools 两套体系）
import sys

import AppKit

from config import load_config, save_config
from web_pages.base import register_page

EFFORTS = ["low", "medium", "high", "max"]
VC_RULES = {
    "max_dimension": ("最大边长", 64, 8192, int),
    "jpeg_quality": ("压缩质量", 1, 100, int),
    "max_images_per_message": ("单次最多图片数", 1, 30, int),
}


def _find_agent(config, agent_id):
    for a in (config.get("agents") or []):
        if a.get("id") == agent_id:
            return a
    return None


def load_data(win, controller):
    agent_id = win._ctx.get("agent_id")
    config = load_config()
    agent = _find_agent(config, agent_id) or {}
    skill_types = []
    for s in (config.get("skills") or []):
        t = s.get("type")
        if t and t not in skill_types:
            skill_types.append(t)
    api_tool_names = []
    try:
        from api_tool_registry import REGISTRY
        cfg_tools = list((config.get("api_tools") or {}).get("tools") or {})
        api_tool_names = sorted(set(list(REGISTRY.keys()) + cfg_tools))
    except Exception:
        pass
    # agent 是对话模型候选：排除仅嵌入模型（type 缺省视为 chat）
    model_names = [m.get("name", "") for m in (config.get("models") or [])
                   if m.get("name") and (m.get("type", "chat") != "embedding")]
    g_comp = config.get("image_compression", {}) or {}
    g_mb = round((g_comp.get("max_bytes") or 5 * 1024 * 1024) / (1024.0 * 1024.0), 2)
    g_hw = config.get("api_tool_history_default") or {}
    return {
        "agent_id": agent_id,
        "agent": agent,
        "skill_types": skill_types,
        "api_tool_names": api_tool_names,
        "model_names": model_names,
        "global_comp": {
            "max_dimension": g_comp.get("max_dimension", 2048),
            "mb": g_mb,
            "quality": g_comp.get("jpeg_quality", 80),
            "max_images": config.get("max_images_per_message", 5),
        },
        "global_hw": {
            "mode": g_hw.get("mode", "messages"),
            "max_messages": g_hw.get("max_messages", 20),
            "max_tokens": g_hw.get("max_tokens", 4000),
        },
    }


def handle(win, controller, msg):
    action = msg.get("action")
    if action == "save":
        _save(win, msg)
    elif action == "close":
        win._close()


def _clean_int(s):
    # 兼容 Web 端回传的 int（parseInt 结果）与原生端回传的 str
    if isinstance(s, bool):
        return "ERR"
    if isinstance(s, (int, float)):
        return int(s)
    s = (s or "").strip()
    if not s:
        return None
    try:
        return int(s)
    except Exception:
        return "ERR"


def _save(win, msg):
    agent_id = win._ctx.get("agent_id")
    config = load_config()
    agents = config.get("agents") or []
    idx = next((i for i, a in enumerate(agents) if a.get("id") == agent_id), -1)
    if idx < 0:
        win._toast("未找到该 Agent", True)
        return
    a = dict(agents[idx])
    v = msg.get("values") or {}

    # --- 基础字段 ---
    a["name"] = (v.get("name") or "").strip()
    if not a["name"]:
        win._toast("名称不能为空", True)
        return
    a["enabled"] = bool(v.get("enabled", True))
    a["description"] = (v.get("description") or "").strip()
    a["usage"] = (v.get("usage") or "").strip()

    # --- 最大回复字数：非数字/空 → 删字段 ---
    t_str = (v.get("max_reply_tokens") or "").strip()
    if t_str.isdigit():
        a["max_reply_tokens"] = int(t_str)
    else:
        a.pop("max_reply_tokens", None)

    # --- 记账分批行数（仅 accounting） ---
    if a.get("id") == "accounting":
        bs = _clean_int(v.get("accounting_batch_size"))
        if bs == "ERR":
            win._toast("分批行数需为整数", True)
            return
        if bs is not None and bs >= 1:
            a["accounting_batch_size"] = bs
        else:
            a.pop("accounting_batch_size", None)

    # --- 思考模式 / 强度 ---
    a["is_reasoning"] = bool(v.get("is_reasoning", False))
    effort = v.get("reasoning_effort") or "high"
    a["reasoning_effort"] = effort if effort in EFFORTS else "high"

    # --- 子 Agent：触发词 + 技能 ---
    if a.get("type") == "specialist":
        kw = (v.get("trigger_keywords") or "").strip()
        a["trigger_keywords"] = [k.strip() for k in kw.split(",") if k.strip()]
        a["tools"] = [t for t in (v.get("tools") or []) if t]
    # --- API 工具（tool_calls 体系，全部类型通用） ---
    a["api_tools"] = [t for t in (v.get("api_tools") or []) if t]

    # --- 主 Agent：路由阈值 ---
    if a.get("type") == "orchestrator":
        th = (v.get("routing_threshold") or "").strip()
        try:
            a["routing_threshold"] = float(th) if th else 0.7
        except Exception:
            a["routing_threshold"] = 0.7

    # --- 指定模型 ---
    model = v.get("model") or "default"
    # 校验范围仅限对话模型（embedding-only 不可绑给 agent）
    chat_names = {m.get("name") for m in (config.get("models") or [])
                  if m.get("name") and (m.get("type", "chat") != "embedding")}
    a["model"] = model if model in chat_names else "default"

    # --- 支持视觉 ---
    a["allow_vision"] = bool(v.get("allow_vision", True))

    # --- 逐 Agent 视觉图片压缩覆盖（范围校验同全局） ---
    errs = []
    vc_in = v.get("vc") or {}
    vc = {}
    dim = _clean_int(vc_in.get("max_dimension"))
    qual = _clean_int(vc_in.get("jpeg_quality"))
    mx = _clean_int(vc_in.get("max_images_per_message"))
    for key, val in (("max_dimension", dim), ("jpeg_quality", qual), ("max_images_per_message", mx)):
        if val == "ERR":
            errs.append(f"{VC_RULES[key][0]}需为整数")
        elif val is not None and not (VC_RULES[key][1] <= val <= VC_RULES[key][2]):
            errs.append(f"{VC_RULES[key][0]}需在 {VC_RULES[key][1]}–{VC_RULES[key][2]} 之间")
        elif val is not None:
            vc[key] = val
    mb_s = (vc_in.get("max_bytes_mb") or "").strip()
    mb_val = None
    if mb_s:
        try:
            mb_val = float(mb_s)
        except Exception:
            errs.append("超限提示体积需为数字")
        else:
            if not (0.1 <= mb_val <= 100):
                errs.append("超限提示体积需在 0.1–100 MB 之间")
    if errs:
        win._toast("保存失败：" + "；".join(errs), True)
        return
    if mb_val is not None:
        vc["max_bytes"] = int(round(mb_val * 1024 * 1024))
    if vc:
        a["vision_image_compression"] = vc
    else:
        a.pop("vision_image_compression", None)

    # --- 历史上下文窗口（API-Tool 调用时截断历史） ---
    hw = v.get("history_window") or {}
    if hw:
        hw_mode = hw.get("mode") or "messages"
        if hw_mode not in ("messages", "tokens"):
            hw_mode = "messages"
        hw_out = {"mode": hw_mode}
        m = _clean_int(hw.get("max_messages"))
        t = _clean_int(hw.get("max_tokens"))
        if m == "ERR" or t == "ERR":
            win._toast("历史窗口的条数/预算需为整数", True)
            return
        if isinstance(m, int):
            hw_out["max_messages"] = m
        if isinstance(t, int):
            hw_out["max_tokens"] = t
        a["history_window"] = hw_out
    else:
        a.pop("history_window", None)

    agents[idx] = a
    config["agents"] = agents
    save_config(config)
    win._toast("已保存 ✓")
    win._close(600)


register_page("agent", "Agent 配置", "agent.html", 780, 760,
              sys.modules[__name__])
