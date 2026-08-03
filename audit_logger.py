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
                    total_duration_ms, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    total_duration_ms, status
                FROM audit_logs 
                ORDER BY timestamp DESC 
                LIMIT ? OFFSET ?
                """,
                (limit, offset),
            ).fetchall()
            return [dict(r) for r in rows]