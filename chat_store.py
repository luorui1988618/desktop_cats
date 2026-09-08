# chat_store.py — 会话文件 IO 层（会话索引 + 单会话 JSON 读写）
"""V11 重构：从原 chat_window.py 抽出的纯 IO 层，零 AppKit 依赖。

背景：原生 PyObjC 聊天窗口（chat_window.py）整体下线后，会话读写不能跟着被删，
因此把「会话文件 IO」与「UI 渲染」解耦，落到本模块，供 Web 链路
（chat_session.ChatSession → WKWebView 聊天页）复用。

载体布局（与迁移前完全一致，保证旧数据可读）：
    assets/<pet_system>/sessions/index.json       会话索引
    assets/<pet_system>/sessions/<session_id>.json 单会话

约束：本模块不得 import AppKit / pygame，保持可在无 GUI 环境单测。
"""

import json
import os

from config import ASSETS_DIR


# ---------- 会话管理 ----------
def _sessions_dir(pet_system):
    return os.path.join(ASSETS_DIR, pet_system, "sessions")


def _ensure_sessions_dir(pet_system):
    d = _sessions_dir(pet_system)
    os.makedirs(d, exist_ok=True)
    return d


def _load_index(pet_system):
    path = os.path.join(_sessions_dir(pet_system), "index.json")
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if "sessions" not in data:
                    data["sessions"] = []
                if "current_session_id" not in data:
                    data["current_session_id"] = None
                return data
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"[WARN] 会话索引 index.json 读取失败，已重置为空会话列表: {e}")
    return {"sessions": [], "current_session_id": None}


def _save_index(pet_system, index_data):
    path = os.path.join(_ensure_sessions_dir(pet_system), "index.json")
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(index_data, f, ensure_ascii=False, indent=2)


def _load_session(pet_system, session_id):
    path = os.path.join(_sessions_dir(pet_system), f"{session_id}.json")
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return None


def _save_session(pet_system, session):
    path = os.path.join(_ensure_sessions_dir(pet_system), f"{session['id']}.json")
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(session, f, ensure_ascii=False, indent=2)


def _delete_session_file(pet_system, session_id):
    path = os.path.join(_sessions_dir(pet_system), f"{session_id}.json")
    if os.path.exists(path):
        os.remove(path)


# ---------- API-Tool「Tool 快捷命令」兜底 ----------
# 配置归配置，不硬编码：旧实现把 {"@ai记账": "accounting_tool"} 写死在代码里；
# 现从 config.json 的 `tool_commands` 读取（见 chat_session._load_tool_commands），
# 让唤醒词 / 目标 Agent 可在全局设置「API 工具」卡片里增删改。
# _TOOL_COMMANDS_FALLBACK 仅在 config.json 缺失 tool_commands 时兜底，保证不崩。
_TOOL_COMMANDS_FALLBACK = [
    {"trigger": "@ai记账", "agent": "accounting_tool", "description": "AI 记账工具", "enabled": True},
]
