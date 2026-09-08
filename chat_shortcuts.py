# chat_shortcuts.py
"""聊天快捷入口统一数据源（方案 C）。

把原先分散在 `config.skills[].trigger` 与 `config.tool_commands` 两套「聊天触发词」
合并为单一的 `config.chat_shortcuts` 列表，作为聊天框快捷条与全局设置卡片的唯一定义。

字段（每项）：
  trigger      : 用户在聊天框输入的第一个 token（含 @ 前缀），必填
  label        : 按钮显示文字（区别于 trigger，可读为主）
  target_type  : "skill" 或 "agent_tool"
  target_id    : skill -> <type>_skill；agent_tool -> agent id
  description  : 仅用于 GUI 展示与审计
  enabled      : 快捷命令开关

不变量：
  - config.skills / config.tool_commands 保留不删（dispatcher 仍直接读它们）；
    chat_shortcuts 是编辑入口，保存时双向同步回写这两份旧字段。
  - 删除某条入口 = 该 trigger 不再是聊天入口；skill 类会将其背后 skills[].enabled
    置 False（真正禁用），agent_tool 类会从 tool_commands 移除（不删 agent 本身）。
"""
from config import load_config, save_config

# skill type -> 稳定 id（dispatcher 按 type 分发，id 仅作引用键）
SKILL_TYPE_TO_ID = {
    "accounting": "accounting_skill",
    "gold_price": "gold_price_skill",
    "ppt": "ppt_skill",
    "excel_report": "excel_report_skill",
}
ID_TO_SKILL_TYPE = {v: k for k, v in SKILL_TYPE_TO_ID.items()}

_SKILL_DEFAULT_NAME = {"accounting": "记账助手", "gold_price": "金价查询"}


def skill_label(skill_dict):
    """与 skill_base.BaseSkill.display_name 保持一致的默认显示名。"""
    name = skill_dict.get("display_name", "") or skill_dict.get("name", "")
    if name:
        return name
    return _SKILL_DEFAULT_NAME.get(skill_dict.get("type", ""), skill_dict.get("type", ""))


def agent_label(cfg, agent_id):
    for a in cfg.get("agents", []) or []:
        if a.get("id") == agent_id:
            return a.get("name", "") or agent_id
    return agent_id


def build_from_legacy(cfg):
    """从旧的 tool_commands + skills 派生 chat_shortcuts（仅 chat_shortcuts 缺失时调用一次）。"""
    entries = []
    # tool_commands -> agent_tool
    for c in cfg.get("tool_commands", []) or []:
        trig = (c.get("trigger") or "").strip()
        aid = (c.get("agent") or "").strip()
        if not trig or not aid:
            continue
        entries.append({
            "trigger": trig,
            "label": agent_label(cfg, aid),
            "target_type": "agent_tool",
            "target_id": aid,
            "description": c.get("description", "") or "",
            "usage": _first_line(agent_usage_of(cfg, aid)),
            "enabled": bool(c.get("enabled", True)),
        })
    # skills -> skill
    for s in cfg.get("skills", []) or []:
        trig = (s.get("trigger") or "").strip()
        if not trig:
            continue
        t = s.get("type", "")
        entries.append({
            "trigger": trig,
            "label": skill_label(s),
            "target_type": "skill",
            "target_id": SKILL_TYPE_TO_ID.get(t, t + "_skill"),
            "description": "",
            "usage": _first_line(s.get("usage", "") or ""),
            "enabled": bool(s.get("enabled", True)),
        })
    return entries


def _first_line(text):
    return (text or "").split("\n", 1)[0].strip() if text else ""


def agent_usage_of(cfg, agent_id):
    for a in cfg.get("agents", []) or []:
        if a.get("id") == agent_id:
            return a.get("usage", "") or ""
    return ""


def get_chat_shortcuts():
    """读取 chat_shortcuts；若缺失则从旧字段派生并落盘一次。"""
    cfg = load_config()
    entries = cfg.get("chat_shortcuts")
    if not isinstance(entries, list):
        entries = build_from_legacy(cfg)
        cfg["chat_shortcuts"] = entries
        save_config(cfg)
    return entries


def _find_skill_by_type(skills, type_):
    for i, s in enumerate(skills):
        if s.get("type") == type_:
            return i
    return -1


def save_chat_shortcuts(entries):
    """保存 chat_shortcuts，并双向同步回写 tool_commands / skills。

    删除某条入口的语义：
      - agent_tool 类：从 tool_commands 移除该条（agent 本身保留）
      - skill 类：将其背后 skills[].enabled 置 False（真正禁用；trigger 保留以便恢复）
    """
    cfg = load_config()
    new_entries = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        trig = (e.get("trigger") or "").strip()
        if not trig:
            continue  # 跳过空触发词行
        new_entries.append({
            "trigger": trig,
            "label": (e.get("label") or "").strip(),
            "target_type": e.get("target_type", "agent_tool"),
            "target_id": (e.get("target_id") or "").strip(),
            "description": e.get("description", "") or "",
            "usage": (e.get("usage") or "").strip(),
            "enabled": bool(e.get("enabled", True)),
        })

    skills = cfg.get("skills", []) or []
    new_tool_cmds = []
    updated_skill_types = set()
    for e in new_entries:
        if e["target_type"] == "agent_tool":
            if not e["target_id"]:
                continue
            new_tool_cmds.append({
                "trigger": e["trigger"],
                "agent": e["target_id"],
                "description": e["description"],
                "enabled": e["enabled"],
            })
        elif e["target_type"] == "skill":
            st = ID_TO_SKILL_TYPE.get(e["target_id"])
            if not st:
                continue
            idx = _find_skill_by_type(skills, st)
            if idx >= 0:
                skills[idx]["trigger"] = e["trigger"]
                if e["label"]:
                    skills[idx]["display_name"] = e["label"]
                skills[idx]["enabled"] = e["enabled"]
                updated_skill_types.add(st)

    # 被摘除的 skill：禁用（保留配置，恢复时仅需在入口重新加回）
    # ⚠️ 只处理「有 trigger 的 skill」——本就不是聊天入口的后台技能（trigger 为空）
    #    不属于快捷入口表的管辖范围，不得被连带禁用。
    for i, s in enumerate(skills):
        if not (s.get("trigger") or "").strip():
            continue
        if s.get("type") in updated_skill_types:
            continue
        if s.get("enabled", True):
            skills[i]["enabled"] = False

    cfg["skills"] = skills
    cfg["tool_commands"] = new_tool_cmds
    cfg["chat_shortcuts"] = new_entries
    save_config(cfg)
    return new_entries
