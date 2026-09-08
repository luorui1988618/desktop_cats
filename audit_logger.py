"""
Agent 审计日志模块
使用 SQLite 存储，记录每次 Agent 调用的完整链路
"""

import sqlite3
import uuid
import time
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List

DB_FILENAME = "audit.db"

# 模块级「审计后」钩子：create_log_entry 成功落库后逐个调用（惰性注册、零依赖）。
# 消费者（如记忆系统技能经验蒸馏 experience_distill）在 import 时自注册；
# 钩子必须能容忍任意异常（内部 try 包裹），绝不反向影响审计写库。
_AFTER_LOG_HOOKS = []


def register_after_log_hook(fn):
    """注册审计后钩子 fn(**kwargs)；幂等（重复注册无效）。"""
    if callable(fn) and fn not in _AFTER_LOG_HOOKS:
        _AFTER_LOG_HOOKS.append(fn)


def _notify_after_log(session_id, user_input, tool_calls, output_content, status):
    for _h in list(_AFTER_LOG_HOOKS):
        try:
            _h(session_id=session_id, user_input=user_input,
               tool_calls=tool_calls, output_content=output_content,
               status=status)
        except Exception:
            pass


class AuditLogger:
    def __init__(self, db_path: str = None):
        if db_path is None:
            # 默认放在项目根目录
            self.db_path = str(Path(__file__).parent / DB_FILENAME)
        else:
            self.db_path = db_path
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("PRAGMA journal_mode=WAL")  # 并发友好
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_logs (
                    log_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    user_input TEXT NOT NULL,
                    input_preview TEXT,
                    user_input_length INTEGER,

                    dispatch_method TEXT,
                    dispatch_keyword TEXT,
                    dispatch_ai_model TEXT,
                    dispatch_ai_prompt TEXT,
                    dispatch_ai_response TEXT,
                    dispatch_selected_agent TEXT,
                    dispatch_confidence REAL,

                    agent_id TEXT,
                    agent_name TEXT,
                    agent_model TEXT,

                    output_content TEXT,
                    output_type TEXT,
                    error_detail TEXT,

                    total_duration_ms REAL,
                    status TEXT NOT NULL,

                    created_at TEXT DEFAULT (datetime('now'))
                )
            """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tool_call_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    log_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    tool_name TEXT NOT NULL,
                    call_time TEXT NOT NULL,
                    parameters TEXT,
                    raw_response TEXT,
                    raw_response_preview TEXT,
                    success INTEGER NOT NULL,
                    error TEXT,
                    duration_ms REAL,
                    FOREIGN KEY (log_id) REFERENCES audit_logs(log_id)
                )
            """
            )
            conn.commit()

            # V8 多模态：兼容旧库，追加图片相关字段
            cols = [r[1] for r in conn.execute("PRAGMA table_info(audit_logs)").fetchall()]
            if "has_image" not in cols:
                conn.execute("ALTER TABLE audit_logs ADD COLUMN has_image INTEGER DEFAULT 0")
            if "image_count" not in cols:
                conn.execute("ALTER TABLE audit_logs ADD COLUMN image_count INTEGER DEFAULT 0")
            if "image_paths" not in cols:
                conn.execute("ALTER TABLE audit_logs ADD COLUMN image_paths TEXT")
            if "original_image_bytes" not in cols:
                conn.execute("ALTER TABLE audit_logs ADD COLUMN original_image_bytes INTEGER DEFAULT 0")
            if "compressed_image_bytes" not in cols:
                conn.execute("ALTER TABLE audit_logs ADD COLUMN compressed_image_bytes INTEGER DEFAULT 0")
            if "image_details" not in cols:
                conn.execute("ALTER TABLE audit_logs ADD COLUMN image_details TEXT")

            # V9 思考模式 / Token 用量 / 思维链：兼容旧库，追加相关字段
            if "is_reasoning" not in cols:
                conn.execute("ALTER TABLE audit_logs ADD COLUMN is_reasoning INTEGER DEFAULT 0")
            if "reasoning_effort" not in cols:
                conn.execute("ALTER TABLE audit_logs ADD COLUMN reasoning_effort TEXT")
            if "prompt_tokens" not in cols:
                conn.execute("ALTER TABLE audit_logs ADD COLUMN prompt_tokens INTEGER DEFAULT 0")
            if "completion_tokens" not in cols:
                conn.execute("ALTER TABLE audit_logs ADD COLUMN completion_tokens INTEGER DEFAULT 0")
            if "total_tokens" not in cols:
                conn.execute("ALTER TABLE audit_logs ADD COLUMN total_tokens INTEGER DEFAULT 0")
            if "reasoning_content" not in cols:
                conn.execute("ALTER TABLE audit_logs ADD COLUMN reasoning_content TEXT")
            conn.commit()

    def create_log_entry(
            self,
            session_id: str,
            user_input: str,
            dispatch_info: Optional[Dict[str, Any]] = None,
            agent_info: Optional[Dict[str, Any]] = None,
            tool_calls: Optional[List[Dict[str, Any]]] = None,
            output_content: Optional[str] = None,
            output_type: str = "text",
            total_duration_ms: Optional[float] = None,
            status: str = "success",
            error_detail: Optional[str] = None,  # 新增：详细错误信息
            has_image: bool = False,
            image_count: int = 0,
            image_paths: Optional[list] = None,  # V8 多模态：图片路径列表
            original_image_bytes: int = 0,       # 图片总原始字节数（所有图片之和）
            compressed_image_bytes: int = 0,     # 图片总压缩后字节数
            image_details: Optional[list] = None,  # 每张图片明细：[{path,width,height,original_bytes,compressed_bytes}]
            # V9 思考模式 / Token 用量 / 思维链
            is_reasoning: bool = False,
            reasoning_effort: Optional[str] = None,
            prompt_tokens: Optional[int] = None,
            completion_tokens: Optional[int] = None,
            total_tokens: Optional[int] = None,
            reasoning_content: Optional[str] = None,
    ) -> str:
        """
        记录一次完整的 Agent 交互
        返回 log_id

        新增参数：
        - error_detail: 详细的错误信息（如 API 返回的错误详情、堆栈等）
        """
        log_id = str(uuid.uuid4())
        timestamp = datetime.now().isoformat(timespec="milliseconds")

        dispatch = dispatch_info or {}
        agent = agent_info or {}

        # 计算用户输入预览和长度
        input_preview = user_input[:200] + ("..." if len(user_input) > 200 else "")
        user_input_length = len(user_input)

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO audit_logs (
                    log_id, session_id, timestamp, user_input,
                    input_preview, user_input_length,
                    dispatch_method, dispatch_keyword, dispatch_ai_model,
                    dispatch_ai_prompt, dispatch_ai_response,
                    dispatch_selected_agent, dispatch_confidence,
                    agent_id, agent_name, agent_model,
                    output_content, output_type, error_detail,
                    total_duration_ms, status,
                    has_image, image_count, image_paths,
                    original_image_bytes, compressed_image_bytes, image_details,
                    is_reasoning, reasoning_effort,
                    prompt_tokens, completion_tokens, total_tokens,
                    reasoning_content
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
                (
                    log_id,
                    session_id,
                    timestamp,
                    user_input,
                    input_preview,
                    user_input_length,
                    dispatch.get("method"),
                    dispatch.get("keyword"),
                    dispatch.get("ai_model"),
                    dispatch.get("ai_prompt"),
                    dispatch.get("ai_response"),
                    dispatch.get("selected_agent"),
                    dispatch.get("confidence"),
                    agent.get("id"),
                    agent.get("name"),
                    agent.get("model"),
                    output_content,
                    output_type,
                    error_detail,  # 新增字段
                    total_duration_ms,
                    status,
                    1 if has_image else 0,
                    image_count or 0,
                    self._serialize(image_paths) if image_paths else None,
                    int(original_image_bytes or 0),
                    int(compressed_image_bytes or 0),
                    self._serialize(image_details) if image_details else None,
                    1 if is_reasoning else 0,
                    reasoning_effort,
                    int(prompt_tokens or 0),
                    int(completion_tokens or 0),
                    int(total_tokens or 0),
                    reasoning_content,
                ),
            )

            # 插入工具调用子表
            if tool_calls:
                for seq, tc in enumerate(tool_calls):
                    raw_response = tc.get("raw_response")
                    raw_response_preview = self._safe_truncate(raw_response, 300)

                    conn.execute(
                        """
                        INSERT INTO tool_call_logs (
                            log_id, seq, tool_name, call_time,
                            parameters, raw_response, raw_response_preview,
                            success, error, duration_ms
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                        (
                            log_id,
                            seq,
                            tc.get("tool_name", "unknown"),
                            tc.get("call_time", timestamp),
                            self._serialize(tc.get("parameters")),
                            self._serialize(raw_response),
                            raw_response_preview,
                            1 if tc.get("success") else 0,
                            tc.get("error"),
                            tc.get("duration_ms"),
                        ),
                    )
            conn.commit()
        # 审计写库成功后通知钩子（记忆经验蒸馏等消费方）；钩子异常内部已隔离
        try:
            _notify_after_log(session_id, user_input, tool_calls,
                              output_content, status)
        except Exception:
            pass
        return log_id

    def _serialize(self, obj):
        """安全序列化为 JSON 字符串"""
        import json
        try:
            return json.dumps(obj, ensure_ascii=False, default=str)
        except Exception:
            return str(obj)

    def _safe_truncate(self, text, max_len=300):
        """安全截断文本，保留长度信息"""
        if text is None:
            return None
        text = str(text)
        if len(text) <= max_len:
            return text
        return text[:max_len] + f"... (共{len(text)}字符)"

    def query_logs(self, limit: int = 50, offset: int = 0) -> list:
        """简单的分页查询（后续可扩展）"""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT 
                    log_id, session_id, timestamp, 
                    input_preview, user_input_length,
                    dispatch_method, dispatch_keyword,
                    agent_name, agent_model,
                    output_content, output_type, error_detail,
                    total_duration_ms, status,
                    is_reasoning, reasoning_effort,
                    prompt_tokens, completion_tokens, total_tokens,
                    reasoning_content
                FROM audit_logs 
                ORDER BY timestamp DESC 
                LIMIT ? OFFSET ?
                """,
                (limit, offset),
            ).fetchall()
            return [dict(r) for r in rows]