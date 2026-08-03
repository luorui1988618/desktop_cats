import json
import re
import time
import requests
from config import load_config, load_models
from datetime import datetime
from audit_logger import AuditLogger

class AgentDispatcher:
    def __init__(self):
        self.config = load_config()
        self.agents = self.config.get("agents", [])
        self.models = load_models()
        self.audit = AuditLogger()
        self.active_skills = {}

    def register_active_skill(self, session_id, skill):
        self.active_skills[session_id] = skill

    def get_active_skill(self, session_id):
        return self.active_skills.get(session_id)

    def clear_active_skill(self, session_id):
        if session_id in self.active_skills:
            del self.active_skills[session_id]

    def find_agent_by_keyword(self, text):
        for agent in self.agents:
            if not agent.get("enabled", True) or agent.get("type") != "specialist":
                continue
            keywords = agent.get("trigger_keywords", [])
            if keywords and any(kw in text for kw in keywords):
                return agent
        return None

    def get_skill_by_type(self, skill_type):
        """根据 type 返回技能实例，若未实例化则创建"""
        # 假设你已有技能实例列表（例如 self.skills 字典）
        if not hasattr(self, '_skill_instances'):
            self._skill_instances = {}
        if skill_type in self._skill_instances:
            return self._skill_instances[skill_type]
        # 从配置中查找并实例化
        for skill_conf in self.config.get("skills", []):
            if skill_conf.get("type") == skill_type and skill_conf.get("enabled", True):
                if skill_type == "ppt":
                    from ppt_skill import PPTskill
                    skill = PPTskill(skill_conf)
                    self._skill_instances[skill_type] = skill
                    return skill
                # 其他技能可按需扩展
        return None

    def _get_model_for_agent(self, agent=None):
        """
        根据 agent 配置获取实际使用的模型。
        - 首先确定默认模型：models 中有 'default': true 的启用模型；否则取第一个启用模型。
        - agent 的 model 字段可以是：
            - "default" → 使用默认模型
            - 模型 name（如 "DeepSeek-V4"）→ 按 name 匹配
            - 模型 model_id（如 "deepseek-v4-flash"）→ 兼容旧配置，按 model_id 匹配
        - 若 agent 指定的模型未启用或不存在，回退到默认模型并打印警告。
        """
        enabled_models = [m for m in self.models if m.get("enabled", False)]
        if not enabled_models:
            return None

        # 查找带 default 标记的模型作为默认模型
        default_model = next((m for m in enabled_models if m.get("default") is True), None)
        if not default_model:
            # 若没有显式默认，则用第一个启用的模型
            default_model = enabled_models[0]

        if agent is None:
            return default_model

        target = agent.get("model", "default")
        if not target or target == "default":
            return default_model

        # 尝试按 name 匹配
        for m in enabled_models:
            if m.get("name") == target:
                return m

        # 兼容旧配置：按 model_id 匹配
        for m in enabled_models:
            if m.get("model_id") == target:
                return m

        # 未找到，回退默认并警告
        print(
            f"[WARNING] Agent '{agent.get('name', '?')}' 指定的模型 '{target}' 未启用或不存在，使用默认模型 '{default_model.get('name', '?')}'")
        return default_model

    def identify_agent_by_ai(self, text):
        specialists = [a for a in self.agents if a.get("enabled", True) and a.get("type") == "specialist"]
        if not specialists:
            return None

        agent_list = "\n".join([f"- {a['name']} (ID: {a['id']})，能力：{a.get('description', '')}" for a in specialists])
        system_prompt = (
            "你是一个调度助手，根据用户输入选择最合适的 Agent。\n"
            "可用的 Agent 列表如下：\n"
            f"{agent_list}\n"
            "请只回复一个 JSON 对象，格式为：{\"agent\": \"agent_id\"}\n"
            "如果无法确定，回复 {\"agent\": \"chat\"}\n"
            "不要添加任何其他文字。"
        )

        # 使用 orchestrator 指定的模型，若无则取第一个启用的模型
        orchestrator = next((a for a in self.agents if a.get("type") == "orchestrator" and a.get("enabled", True)),
                            None)
        model = self._get_model_for_agent(orchestrator)
        if not model:
            return None

        api_url = model["api_url"]
        api_key = model["api_key"]
        model_id = model.get("model_id", "")
        if not model_id:
            if "deepseek" in api_url.lower():
                model_id = "deepseek-chat"
            elif "openai" in api_url.lower():
                model_id = "gpt-3.5-turbo"

        print(f"[DEBUG identify_agent_by_ai] 即将请求 URL: {api_url}")
        print(f"[DEBUG identify_agent_by_ai] 模型 ID: {model_id}")

        try:
            resp = requests.post(
                api_url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model_id,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": text}
                    ],
                    "max_tokens": 100,
                    "temperature": 0.1,
                    "stream": False
                },
                timeout=60
            )
            if resp.status_code != 200:
                return None
            data = resp.json()
            content = data['choices'][0]['message']['content'].strip()
            json_match = re.search(r'\{.*\}', content, re.DOTALL)
            if not json_match:
                return None
            result = json.loads(json_match.group())
            return result.get("agent", "chat")
        except:
            return None

    def get_agent_by_id(self, agent_id):
        for agent in self.agents:
            if agent.get("id") == agent_id and agent.get("enabled", True):
                return agent
        return None

    def call_agent(self, agent, user_text, chat_window, placeholder_index=None, session_id=None, dispatch_info=None):
        print(f"[DEBUG call_agent] 被调用！agent={agent.get('name')}, session_id={session_id}")
        start_time = time.time()
        agent_id = agent.get("id", "unknown")
        agent_name = agent.get("name", "未知")
        agent_model = agent.get("model", "default")

        if session_id is None:
            import uuid
            session_id = str(uuid.uuid4())

        model = self._get_model_for_agent(agent)
        if not model:
            reply = "⚠️ 未配置可用AI模型，请在模型管理中启用至少一个模型"
            status = "failed"
        else:
            api_url = model["api_url"]
            api_key = model["api_key"]
            model_id = model.get("model_id", "")
            if not model_id:
                if "deepseek" in api_url.lower():
                    model_id = "deepseek-chat"
                elif "openai" in api_url.lower():
                    model_id = "gpt-3.5-turbo"

            # ---------- max_tokens 计算逻辑 ----------
            agent_max_tokens = agent.get("max_reply_tokens")
            if agent_max_tokens is not None and agent_max_tokens > 0:
                max_tokens = agent_max_tokens
                print(f"[call_agent] 使用 Agent 配置上限: {max_tokens}")
            else:
                max_tokens = model.get("max_reply_tokens", 50)
                print(f"[call_agent] 使用模型默认值: {max_tokens}")

            if max_tokens < 1:
                max_tokens = 1
            # ---------------------------------------

            system_prompt = f"你是{agent_name}。{agent.get('description', '')}\n回答简洁自然。"
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_text}
            ]

            reply = ""
            status = "success"
            try:
                print(f"[DEBUG call_agent] 请求 URL: {api_url}, 模型: {model_id}, max_tokens: {max_tokens}")
                resp = requests.post(
                    api_url,
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={
                        "model": model_id,
                        "messages": messages,
                        "max_tokens": max_tokens,
                        "temperature": 0.7,
                        "stream": False
                    },
                    timeout=60
                )
                if resp.status_code != 200:
                    reply = f"AI 请求失败（{resp.status_code}）"
                    status = "failed"
                else:
                    data = resp.json()
                    reply = data['choices'][0]['message']['content'].strip()
                    if not reply:
                        reply = "（助手暂时没有回应）"
                        status = "failed"
                    else:
                        # 检查是否可能被截断
                        if len(reply) > max_tokens * 0.7 and not reply.endswith(('.', '！', '？', '…', '"', "'", '`')):
                            reply += f"\n\n---\n💡 提示：回复可能因字数限制被截断。如需更完整回复，请在 Agent 配置中调高「{agent_name}」的「最大回复字数」。"
            except Exception as e:
                reply = f"网络错误：{str(e)}"
                status = "failed"

        total_duration_ms = (time.time() - start_time) * 1000

        self.audit.create_log_entry(
            session_id=session_id,
            user_input=user_text,
            dispatch_info=dispatch_info,
            agent_info={
                "id": agent_id,
                "name": agent_name,
                "model": agent_model
            },
            tool_calls=[],
            output_content=reply,
            output_type="text",
            total_duration_ms=total_duration_ms,
            status=status,
            error_detail=reply if status == "failed" else None
        )

        print(f"[DEBUG call_agent] 审计日志已记录，status={status}")

        if placeholder_index is not None:
            chat_window.performSelectorOnMainThread_withObject_waitUntilDone_(
                'onAgentReplyReplace:', {"reply": reply, "index": placeholder_index}, False
            )
        else:
            chat_window.performSelectorOnMainThread_withObject_waitUntilDone_(
                'on_agent_reply:', reply, False
            )