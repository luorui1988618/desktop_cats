import json
import re
import time
import os
import requests
from config import load_config, load_models, get_rag_config
from datetime import datetime
from audit_logger import AuditLogger
from model_api import call_completion, stream_completion, build_image_blocks, resolve_vision_compression, recompress_images_for_vision, is_chat_model
from model_reasoning import record as record_reasoning
from api_tool_registry import get_api_tools_schema, execute_api_tool, get_api_tools_system_hint

# 视觉模式输出额度由【配置项】models[].vision_max_reply_tokens 控制，
# 与纯文本输出额度 max_reply_tokens 完全分离（避免为看图而抬高闲聊额度造成浪费）。
# 代码不硬编码任何下限，也不自动提额；额度不足时提示用户去修改配置项。
VISION_TOKENS_FALLBACK = 4000  # 仅当配置项缺失时用于构造「建议值」提示文案

# API-Tool 历史窗口：默认最近 20 条消息（与旧硬编码行为一致）；
# 支持在 config.json 顶层 api_tool_history_default 与每 Agent history_window 中覆盖，
# mode 可选 "messages"（按条数）或 "tokens"（按估算 token 预算）。
DEFAULT_HISTORY_WINDOW = {"mode": "messages", "max_messages": 20, "max_tokens": 4000}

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

    def _request_kwargs(self):
        """构造 requests 调用所需的代理参数。

        默认不继承进程环境变量里的代理（例如 WorkBuddy 内置代理
        http://127.0.0.1:63688，它需要鉴权且不应被本应用使用），改为直连；
        若 config.json 的 global_api.proxy 显式配置了可用代理，则优先使用它。
        """
        proxy = ((self.config.get("global_api", {}) or {}).get("proxy", "") or "").strip()
        if proxy:
            return {"proxies": {"http": proxy, "https": proxy}}
        # 逐协议显式禁用代理（含环境代理），强制直连。
        # 注意：不能传 trust_env=False（requests.post 不接收该参数，会报错），
        # 用非空 dict + None 值可同时绕过环境代理且为合法参数。
        return {"proxies": {"http": None, "https": None}}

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
        enabled_models = [m for m in self.models if m.get("enabled", False) and is_chat_model(m)]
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

    def _get_vision_model(self):
        """返回第一个启用且标记为 vision 的对话模型（供带图请求使用）"""
        for m in self.models:
            if m.get("enabled", False) and m.get("vision") and is_chat_model(m):
                return m
        return None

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
                timeout=60,
                **self._request_kwargs()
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
        except Exception as e:
            print(f"[WARN] AI 意图识别失败，回退关键词匹配: {e}")
            return None

    def get_agent_by_id(self, agent_id):
        for agent in self.agents:
            if agent.get("id") == agent_id and agent.get("enabled", True):
                return agent
        return None

    def get_default_vision_agent(self):
        """图-only 消息的默认路由：优先闲聊(chat)，其次首个启用且支持视觉的 Agent。
        不做额外视觉分类，由系统指令引导模型主动描述并追问。"""
        for cand_id in ("chat",):
            a = self.get_agent_by_id(cand_id)
            if a and a.get("enabled", True) and a.get("allow_vision", False):
                return a
        for a in self.agents:
            if a.get("enabled", True) and a.get("allow_vision", False):
                return a
        return self.get_agent_by_id("chat")

    def call_agent(self, agent, user_text, chat_window, placeholder_index=None, session_id=None, dispatch_info=None,
                   images=None, has_image=False, image_count=0, image_paths=None,
                   original_image_bytes=0, compressed_image_bytes=0, image_details=None,
                   on_token=None, on_reasoning=None, on_tool_calls=None):
        print(f"[DEBUG call_agent] 被调用！agent={agent.get('name')}, session_id={session_id}")
        start_time = time.time()
        agent_id = agent.get("id", "unknown")
        agent_name = agent.get("name", "未知")
        agent_model = agent.get("model", "default")

        # 思考过程与 token 用量在成功分支才会被赋值，这里先初始化，
        # 保证失败分支（无可用模型等）调用 create_log_entry 时字段已定义。
        reasoning = ""
        usage = {}
        recorded_tool_calls = []   # API-Tool 实际执行的工具调用（供审计展示，避免日志里永远显示「无」）
        reply_model = None         # 最终回复/工具循环使用的模型（API-Tool 路径会改成非视觉模型）

        if session_id is None:
            import uuid
            session_id = str(uuid.uuid4())

        model = self._get_model_for_agent(agent)
        # 始终保留 agent 配置的原始（支持 tools 的）模型。
        # 下方「带图分支」会把 model 切换成视觉模型（见 line ~243），
        # 而 API-Tool 的工具循环必须用支持 tools 的模型，不能把 tools 发给视觉模型
        # （视觉模型不返回 tool_calls，会导致工具永不触发、只产出伪造的「已记录」文本）。
        agent_base_model = model

        # Agent 级视觉开关：allow_vision=False 时该 Agent 不处理图片，
        # 直接丢弃图片、仅按文字理解，并在回复中提示用户去开启配置。
        # （images 置空后，下方的视觉路由自然不会触发，也不会切到视觉模型）
        vision_notice = ""
        if images and not agent.get("allow_vision", True):
            vision_notice = (
                f"⚠️「{agent_name}」未开启视觉能力，已忽略本次上传的图片，仅按文字理解。\n"
                f"如需识别图片内容，请到【Agent 配置】→「{agent_name}」勾选「支持视觉」。"
            )
            print(f"[call_agent] agent '{agent_name}' 的 allow_vision=False，忽略本次图片")
            images = None

        # 本次请求带图片，但所选模型不具备视觉能力 → 自动切换到可用的视觉模型；
        # 若没有任何视觉模型，则降级为纯文本（丢弃图片，避免把图片发给文本模型报错）。
        if model and images and not model.get("vision"):
            vision_model = self._get_vision_model()
            if vision_model:
                print(f"[call_agent] 带图请求，切换到视觉模型: {vision_model.get('name')}")
                model = vision_model
            else:
                print("[call_agent] 无可用视觉模型，降级为纯文本")
                images = None

        # 本次是否真正走视觉（多模态）模式
        vision_mode = bool(images and model and model.get("vision"))

        # 审计日志记录【实际使用】的模型名，而不是 agent 配置里写的模型名；
        # 视觉模式追加 "(视觉)" 标记，便于在日志中直接确认多模态是否被启用。
        if model:
            actual_name = model.get("name") or model.get("model_id") or agent_model
            agent_model = f"{actual_name}(视觉)" if vision_mode else actual_name

        if not model:
            reply = "⚠️ 未配置可用AI模型，请在模型管理中启用至少一个模型"
            status = "failed"
        elif vision_notice and not (user_text or "").strip():
            # 只上传了图片、没有任何文字，且该 Agent 不支持视觉
            # → 直接返回提醒，不再向模型发送无内容的请求
            reply = vision_notice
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
            # 视觉模式使用【独立】配置项 vision_max_reply_tokens，与纯文本额度分离；
            # 纯文本仍走原来的 agent/model 优先级。两者互不影响。
            if vision_mode:
                max_tokens = int(model.get("vision_max_reply_tokens") or 0)
                if max_tokens > 0:
                    print(f"[call_agent] 视觉模式：使用独立额度 vision_max_reply_tokens={max_tokens}")
                else:
                    # 未单独配置 → 回退模型通用额度（可能不足，届时提示用户配置独立项）
                    max_tokens = int(model.get("max_reply_tokens", 0) or 0)
                    print(f"[call_agent] 视觉模式：未配置 vision_max_reply_tokens，回退通用额度 {max_tokens}")
            else:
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

            # ---- RAG 混合检索：读时注入相关记忆上下文（默认关闭，由 config.rag.enabled 控制）----
            # 设计对齐 V11：仅读取 Markdown 真源（Obsidian/共享知识库），注入带来源/日期/标签归因的片段；
            # 不污染 L3-A「永不发布」私有记忆；嵌入层默认本地 TF-IDF，联网后可切神经模型。
            # 惰性构建并缓存 Retriever 于实例，避免每条消息重建索引。
            if get_rag_config().get("enabled"):
                # pet 上下文：ChatSession/ChatWindow 均有 pet_system；拿不到则留空（全局语料）。
                # 批次③ 项目隔离：ChatSession._current_project_key() 给当前会话归属项目（原生窗无 → None）
                try:
                    self._audit_pet = getattr(chat_window, "pet_system", "") or ""
                except Exception:
                    self._audit_pet = ""
                _proj_key = None
                try:
                    _pk = getattr(chat_window, "_current_project_key", None)
                    if callable(_pk):
                        _proj_key = _pk() or None
                except Exception:
                    _proj_key = None
                _mem_ctx = self._retrieve_memory_context(
                    user_text or "", pet=self._audit_pet or "", project=_proj_key)
                if _mem_ctx:
                    system_prompt = system_prompt + "\n\n" + _mem_ctx
            # 图-only（未附文字）：系统级指令引导模型主动描述并追问，不污染 user 输入
            if vision_mode and not (user_text or "").strip():
                system_prompt += (
                    "\n[图片输入] 用户只发送了图片、未附加任何文字。"
                    "请先主动描述你从图片中看到的内容，再简要询问用户想了解或处理什么，"
                    "不要要求用户重复描述图片。"
                )

            # 多模态：若模型具备视觉能力且用户附带图片，则构建 image_url 内容
            # 图片块统一由 model_api.build_image_blocks 构造（与记账视觉通道共用同一套转码）
            if images and model.get("vision"):
                # 逐 Agent 视觉图片压缩覆盖（仅当该 Agent 开启视觉且有覆盖值时生效）：
                # 按 Agent 配置二次下采样/限图，再交给 build_image_blocks。
                if agent.get("allow_vision") and agent.get("vision_image_compression"):
                    _eff = resolve_vision_compression(agent, self.config)
                    _cap = _eff.get("max_images_per_message")
                    if _cap and len(images) > _cap:
                        print(f"[call_agent] 按 Agent 视觉覆盖，图片数限制为 {_cap}（原 {len(images)}）")
                        images = images[:_cap]
                    images = recompress_images_for_vision(images, _eff)
                user_content = []
                if user_text:
                    user_content.append({"type": "text", "text": user_text})
                user_content.extend(build_image_blocks(images))
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content}
                ]
            else:
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_text}
                ]

            reply = ""
            reasoning = ""
            usage = {}
            status = "success"
            reply_model = model  # 默认用当前 model；API-Tool 分支会改成 agent_base_model（非视觉模型）

            # ---------- API-Tool 分支：模型通过 tool_calls 调用工具（思考模式 + reasoning_content 回传） ----------
            # 仅当 agent 配置了 api_tools 且注册表能解析出 schema 时进入；否则退化为普通对话。
            api_tool_names = agent.get("api_tools")
            if api_tool_names:
                schemas = get_api_tools_schema(api_tool_names)
                if schemas:
                    # 关键修复：工具循环与最终回复必须用【支持 tools 的模型】(agent_base_model)，
                    # 不能用被「带图分支」切换成的视觉模型——视觉模型不会返回 tool_calls。
                    reply_model = agent_base_model
                    # 工具的运行时取值约束（如记账分类树）注入 system，避免模型自造分类/颠倒层级。
                    _tool_hint = get_api_tools_system_hint(api_tool_names)
                    if _tool_hint:
                        system_prompt += "\n" + _tool_hint
                    reasoning_cfg = {
                        "enabled": agent.get("is_reasoning", False),
                        "effort": agent.get("reasoning_effort", "high"),
                    }
                    # 强制调用模式：配置 force_api_tool_call 的 Agent（如 @ai记账），
                    # 首次请求强制模型调用工具，避免其因「历史对话里似乎已记录」而只回文本、漏记账。
                    if agent.get("force_api_tool_call") and len(schemas) == 1:
                        _forced_name = schemas[0]["function"]["name"]
                        system_prompt += (
                            "\n[记账工具] 用户通过 @ai记账 提交了收支数据，你【必须】调用 "
                            f"{_forced_name} 把其中全部条目写入账本；即使历史对话里出现过类似内容，"
                            "也不得跳过任何一条。同时【只能】写入本次输入中真实出现的条目，"
                            "严禁凭空补充、推测或沿用历史对话里的记录；本次条目一次性提交完毕后，"
                            "不要再发起第二次工具调用。"
                        )
                    else:
                        _forced_name = None
                    ut = user_text or ""
                    # 图片两步式：先视觉识别成文本，再交给工具循环解析为结构化参数
                    if images and vision_mode:
                        recognized = self._vision_recognize(model, images, user_text)
                        ut = (recognized + "\n" + (user_text or "")).strip()
                    _history_cfg = self._resolve_history_window(agent)
                    tool_msgs = self._build_api_tool_messages(chat_window, system_prompt, ut, _history_cfg)
                    _guard = 0
                    # 同参数去重：模型（尤其 fake/病态）可能连续多轮发起完全相同的工具调用，
                    # 若不加保护会真实重复写库（例：审计 919ca886 曾把同一批 5 条记账执行 8 次，
                    # add_accounting_entries 纯追加写账本无幂等）。首次执行记 key；
                    # 后续相同 (工具名, 规范化参数) 只回传上次结果，绝不二次执行。
                    _done_keys = set()
                    _done_results = {}
                    while _guard < 8:
                        _guard += 1
                        # 仅首次请求强制 tool_choice（保证至少调用一次）；其后轮次交给模型自行决定（回传工具结果 → 终答复）。
                        # 用 "required"（强制「必须调工具、由模型自选哪个」），而非指定具体函数名——后者与 thinking/reasoning 模式
                        # 在 DeepSeek 上会直接 400。本场景只有 1 个工具，"required" 等价于强制调用记账工具。
                        _tool_choice = "required" if (_forced_name and _guard == 1) else None
                        _r = call_completion(agent_base_model, tool_msgs, max_tokens=max_tokens, temperature=0.7,
                                             request_kwargs=self._request_kwargs(), reasoning=reasoning_cfg,
                                             tools=schemas, tool_choice=_tool_choice)
                        # 防御：若强制 tool_choice 被服务端拒绝（如 reasoning 组合限制 → 400），自动去掉 tool_choice 重试一次，
                        # 此时仍依赖上方 system 指令「必须调用 X」兜底，避免整轮失败。
                        if not _r["ok"] and _tool_choice and _r.get("status_code") == 400:
                            _r = call_completion(agent_base_model, tool_msgs, max_tokens=max_tokens, temperature=0.7,
                                                 request_kwargs=self._request_kwargs(), reasoning=reasoning_cfg,
                                                 tools=schemas, tool_choice=None)
                        if not _r["ok"]:
                            reply = (f"AI 请求失败（{_r['status_code']}）"
                                     if _r["status_code"] else f"AI 请求失败：{_r['error']}")
                            status = "failed"
                            break
                        # 采集 token 用量与思考内容：工具循环每轮都会产生，需累加。
                        # 之前漏采集 + 下方记账快捷分支清零 → DB 里 token=0、思维链为空。
                        _ru = _r.get("usage") or {}
                        if _ru:
                            usage = {
                                "prompt_tokens": (usage.get("prompt_tokens") or 0) + (_ru.get("prompt_tokens") or 0),
                                "completion_tokens": (usage.get("completion_tokens") or 0) + (_ru.get("completion_tokens") or 0),
                                "total_tokens": (usage.get("total_tokens") or 0) + (_ru.get("total_tokens") or 0),
                            }
                        if _r.get("reasoning"):
                            reasoning += _r["reasoning"]
                        # 每轮子请求都要把 assistant 消息（含 reasoning_content + tool_calls）回传，否则 API 400
                        asst = {"role": "assistant", "content": _r["content"],
                                "reasoning_content": _r["reasoning"]}
                        if _r.get("tool_calls"):
                            asst["tool_calls"] = _r["tool_calls"]
                        tool_msgs.append(asst)
                        if _r.get("tool_calls"):
                            _all_dup = True
                            for tc in _r["tool_calls"]:
                                fn = tc.get("function", {})
                                nm = fn.get("name", "")
                                try:
                                    args = json.loads(fn.get("arguments", "{}") or "{}")
                                except Exception:
                                    args = {}
                                _key = (nm, json.dumps(args, ensure_ascii=False, sort_keys=True))
                                if _key in _done_keys:
                                    # 该调用已在更早轮次真实执行过：跳过执行与审计，
                                    # 用上次结果应答本轮 tool 消息，保持消息配对完整（避免 400）。
                                    _dup_res = _done_results.get(_key, "（该调用已在上一轮执行）")
                                    tool_msgs.append({"role": "tool", "tool_call_id": tc.get("id"),
                                                      "content": str(_dup_res)})
                                    continue
                                _all_dup = False
                                _done_keys.add(_key)
                                # 执行工具并记录到审计（键名必须与 audit_logger 的 tool_call_logs 对齐：
                                # tool_name / call_time / parameters / raw_response / success / error / duration_ms）
                                _tc_t0 = time.time()
                                try:
                                    res = execute_api_tool(nm, args)
                                    _tc_ok = True
                                    _tc_err = None
                                except Exception as e:
                                    res = f"工具执行异常：{e}"
                                    _tc_ok = False
                                    _tc_err = str(e)
                                _done_results[_key] = res
                                recorded_tool_calls.append({
                                    "tool_name": nm,
                                    "call_time": datetime.now().isoformat(timespec="milliseconds"),
                                    "parameters": args,
                                    "raw_response": res,
                                    "success": _tc_ok,
                                    "error": _tc_err,
                                    "duration_ms": (time.time() - _tc_t0) * 1000,
                                })
                                # 工具执行完即推送前端可视化卡片（方案甲：边执行边显，
                                # 不碰最终回复流式结构）。传副本，避免后台列表被前端引用。
                                if on_tool_calls:
                                    try:
                                        on_tool_calls(list(recorded_tool_calls))
                                    except Exception as _tc_e:
                                        print(f"[call_agent] on_tool_calls 回调异常: {_tc_e}")
                                tool_msgs.append({"role": "tool", "tool_call_id": tc.get("id"),
                                                  "content": str(res)})
                            if _all_dup:
                                # 本轮全部为重复调用 → 模型陷入工具循环（典型：fake 模型恒定返回同一调用），
                                # 提前终止，不再空转至 _guard 上限；成功执行过的工具结果由下方
                                # _tool_reply 逻辑直接作为最终输出（不重复写库、不浪费额度）。
                                messages = tool_msgs
                                break
                            continue
                        else:
                            # 工具已解析完毕，最终回答交给下方普通流式/非流式分支渲染（末轮流式）
                            messages = tool_msgs
                            break

            # ---------- 普通回复生成（流式/非流式，含空正文/截断/审计共用逻辑） ----------
            if status == "success":
                # 记账工具已成功执行时，直接用其返回的确定性确认文案作为最终输出，
                # 不再让模型自由生成——避免模型无视工具成功结果、自作主张输出
                # 「没有新内容」之类与事实相反的结论（日志 5aae065b 即此症：工具已写入 5 笔，
                # 但模型最终回复却称「没有新记账内容」）。
                _tool_reply = None
                for _tc in recorded_tool_calls:
                    if _tc.get("success") and _tc.get("tool_name") == "add_accounting_entries":
                        _tool_reply = _tc.get("raw_response")
                        break
                if _tool_reply:
                    reply, status = _tool_reply, "success"
                    # 保留工具循环已采集的 usage / reasoning，不再清零（否则审计里 token=0、思维链为空）
                else:
                    _nr_reply, _nr_reasoning, _nr_usage, _nr_status = self._generate_normal_reply(
                        agent, reply_model, messages, max_tokens, vision_mode, on_token, on_reasoning,
                        agent_name, model_id)
                    # 合并而非覆盖：工具循环前几轮（模型决定调用工具的轮次）已在本作用域累加
                    # 了 usage / reasoning；_generate_normal_reply 仅代表「末轮生成最终回复」这一次。
                    # 直接整体覆盖（旧写法）会丢失工具轮次的 token 用量与思维链（只剩末轮）。
                    # 普通对话路径初始 usage={} / reasoning="" ，合并后等价于原 _nr_usage / _nr_reasoning，无副作用。
                    reply, status = _nr_reply, _nr_status
                    if _nr_reasoning:
                        reasoning += _nr_reasoning
                    if _nr_usage:
                        usage = {
                            "prompt_tokens": (usage.get("prompt_tokens") or 0) + (_nr_usage.get("prompt_tokens") or 0),
                            "completion_tokens": (usage.get("completion_tokens") or 0) + (_nr_usage.get("completion_tokens") or 0),
                            "total_tokens": (usage.get("total_tokens") or 0) + (_nr_usage.get("total_tokens") or 0),
                        }

        # 若本次因 allow_vision=False 忽略了图片，把提醒附加在回复前部
        if vision_notice:
            reply = f"{vision_notice}\n\n{reply}" if reply else vision_notice

        total_duration_ms = (time.time() - start_time) * 1000

        # 图-only 时 user_text 为空，审计中以 [图片] 占位，保证审计可读性
        audit_user_input = user_text if (user_text or "").strip() else ("[图片]" if has_image else "")
        self.audit.create_log_entry(
            session_id=session_id,
            user_input=audit_user_input,
            dispatch_info=dispatch_info,
            agent_info={
                "id": agent_id,
                "name": agent_name,
                "model": agent_model
            },
            tool_calls=recorded_tool_calls,
            output_content=reply,
            output_type="text",
            total_duration_ms=total_duration_ms,
            status=status,
            error_detail=reply if status == "failed" else None,
            has_image=has_image,
            image_count=image_count,
            image_paths=image_paths,
            original_image_bytes=original_image_bytes,
            compressed_image_bytes=compressed_image_bytes,
            image_details=image_details,
            # V9 思考模式 / Token 用量 / 思维链
            is_reasoning=agent.get("is_reasoning", False),
            reasoning_effort=agent.get("reasoning_effort", "high"),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            total_tokens=usage.get("total_tokens"),
            reasoning_content=reasoning if reasoning else None,
        )

        print(f"[DEBUG call_agent] 审计日志已记录，status={status}")

        if placeholder_index is not None:
            chat_window.performSelectorOnMainThread_withObject_waitUntilDone_(
                'onAgentReplyReplace:',
                {"reply": reply, "index": placeholder_index, "reasoning": reasoning},
                False
            )
        else:
            chat_window.performSelectorOnMainThread_withObject_waitUntilDone_(
                'on_agent_reply:', reply, False
            )

        # 统一返回 4 元组（reply, reasoning, usage, status），与 _generate_normal_reply 契约一致；
        # api_tools 流式路径虽已通过 on_token 回调刷 UI，此处仍补 return 以免调用方取到 None。
        return reply, reasoning, usage, status

    # ================== API-Tool 辅助方法 ==================
    def _generate_normal_reply(self, agent, model, messages, max_tokens, vision_mode,
                               on_token, on_reasoning, agent_name, model_id):
        """普通回复生成：流式/非流式二选一，含空正文（思考耗尽额度）与截断提示共用逻辑。

        被 call_agent 统一调用——无论直接对话还是 API-Tool 循环解出最终上下文后，都走这里渲染最终答案。
        返回 (reply, reasoning, usage, status)。
        """
        reply = ""
        reasoning = ""
        usage = {}
        status = "success"
        try:
            if on_token is not None:
                # ---------- 流式模式：逐 token 回调，边生成边显示 ----------
                for ev in stream_completion(
                    model, messages,
                    max_tokens=max_tokens,
                    temperature=0.7,
                    request_kwargs=self._request_kwargs(),
                    reasoning={
                        "enabled": agent.get("is_reasoning", False),
                        "effort": agent.get("reasoning_effort", "high"),
                    },
                ):
                    if ev["type"] == "content":
                        reply += ev["text"]
                        on_token(ev["text"])
                    elif ev["type"] == "reasoning":
                        reasoning += ev["text"]
                        if on_reasoning:
                            on_reasoning(ev["text"])
                    elif ev["type"] == "done":
                        usage = ev.get("usage") or {}
                    elif ev["type"] == "error":
                        if reply:
                            err_msg = f"\n\n（流式中断：{ev['error']}）"
                            reply += err_msg
                            on_token(err_msg)
                        else:
                            reply = f"AI 请求失败：{ev['error']}"
                        status = "failed"
                        break
                record_reasoning(model.get("name"), bool(reasoning))
            else:
                # ---------- 非流式模式（兼容旧调用方 / 无回调场景） ----------
                result = call_completion(
                    model, messages,
                    max_tokens=max_tokens,
                    temperature=0.7,
                    request_kwargs=self._request_kwargs(),
                    reasoning={
                        "enabled": agent.get("is_reasoning", False),
                        "effort": agent.get("reasoning_effort", "high"),
                    },
                )
                if not result["ok"]:
                    reply = (f"AI 请求失败（{result['status_code']}）"
                             if result["status_code"] else f"AI 请求失败：{result['error']}")
                    status = "failed"
                else:
                    reply = result["content"]
                    reasoning = result["reasoning"]
                    usage = result.get("usage") or {}
                    record_reasoning(model.get("name"), bool(reasoning))

            # ---------- 正文为空（思考耗尽额度）处理 ----------
            if status == "success" and not reply:
                if reasoning:
                    if vision_mode:
                        cfg_key = "「视觉回复字数」(vision_max_reply_tokens)"
                        where = f"【模型管理】→「{model.get('name', model_id)}」"
                        suggest = max(VISION_TOKENS_FALLBACK, len(reasoning) * 2)
                    else:
                        cfg_key = "「最大回复字数」(max_reply_tokens)"
                        where = f"【Agent 配置】→「{agent_name}」"
                        suggest = max(VISION_TOKENS_FALLBACK, len(reasoning) * 2)
                    reply = (
                        f"⚠️ 输出额度不足，模型把额度都用在了思考上，正文为空。\n\n"
                        f"· 本次思考已消耗约 {len(reasoning)} 字\n"
                        f"· 当前生效额度：{max_tokens}\n"
                        f"· 请到 {where} 调高 {cfg_key}，建议 ≥ {suggest}\n\n"
                        f"提示：视觉（带图）请求与纯文本闲聊使用【相互独立】的额度配置，"
                        f"调高视觉额度不会影响闲聊时的 token 消耗。"
                    )
                    print(f"[call_agent] 正文为空（思考 {len(reasoning)} 字），提示用户调整配置 {cfg_key}")
                else:
                    reply = "（助手暂时没有回应）"
                status = "failed"

            # ---------- 截断提示 ----------
            if status == "success" and reply:
                if len(reply) > max_tokens * 0.7 and not reply.endswith(('.', '！', '？', '…', '"', "'", '`')):
                    if vision_mode:
                        tip_cfg = f"【模型管理】→「{model.get('name', model_id)}」的「视觉回复字数」"
                    else:
                        tip_cfg = f"【Agent 配置】→「{agent_name}」的「最大回复字数」"
                    reply += f"\n\n---\n💡 提示：回复可能因字数限制被截断。如需更完整回复，请调高 {tip_cfg}。"
        except Exception as e:
            reply = f"网络错误：{str(e)}"
            status = "failed"
        return reply, reasoning, usage, status

    # ---------- API-Tool 历史窗口（配置化：条数 / token 预算两种模式） ----------
    def _resolve_history_window(self, agent):
        """解析 Agent 历史窗口配置：每 Agent history_window > 全局 config.api_tool_history_default > 内置默认。

        返回 {"mode": "messages"|"tokens", "max_messages": int, "max_tokens": int}。
        mode=messages 按最近条数截断；mode=tokens 按估算 token 预算从最近往最早累加截断。
        """
        base = dict(DEFAULT_HISTORY_WINDOW)
        g = (self.config or {}).get("api_tool_history_default") or {}
        if isinstance(g, dict):
            for k in ("mode", "max_messages", "max_tokens"):
                if k in g and g[k] is not None:
                    base[k] = g[k]
        hw = (agent or {}).get("history_window") or {}
        if isinstance(hw, dict):
            for k in ("mode", "max_messages", "max_tokens"):
                if k in hw and hw[k] is not None:
                    base[k] = hw[k]
        if base.get("mode") not in ("messages", "tokens"):
            base["mode"] = "messages"
        try:
            base["max_messages"] = max(0, int(base["max_messages"]))
        except (TypeError, ValueError):
            base["max_messages"] = 20
        try:
            base["max_tokens"] = max(0, int(base["max_tokens"]))
        except (TypeError, ValueError):
            base["max_tokens"] = 4000
        return base

    @staticmethod
    def _estimate_tokens(text):
        """粗略估算文本 token：CJK 约 1 字≈1 token，其余约 4 字符≈1 token（混合时偏保守）。"""
        if not text:
            return 0
        s = str(text)
        cjk = sum(1 for ch in s if '一' <= ch <= '鿿')
        return cjk + (len(s) - cjk + 3) // 4

    def _trim_history_by_tokens(self, hist, max_tokens):
        """从最近往最早累加估算 token，超出 max_tokens 即丢弃更早部分；至少保留最近的 1 条。"""
        if max_tokens <= 0:
            return []
        kept = []
        used = 0
        for h in reversed(hist):
            t = self._estimate_tokens(h.get("content", "") or "") + self._estimate_tokens(h.get("reasoning", "") or "")
            if kept and used + t > max_tokens:
                break
            kept.append(h)
            used += t
        kept.reverse()
        return kept

    def _retrieve_memory_context(self, query, pet="", project=None):
        """读时记忆注入：优先 ChromaDB 稠密向量（embedder=onnx，本地 bge，含 L1/L2/L3 全语料）；
        ChromaDB/模型不可用时自动降级 v1 TF-IDF 稀疏通道（仅 md 语料）。
        批次③：config.rag.isolate_project=True 时按语境隔离——
          pet=当前宠物（chat/profile 限本宠物）、project=当前会话归属项目（空=普通会话不召回项目语料）。
        失败时返回空字符串并打 WARN，绝不阻断主对话。
        检索命中经 memory_audit 留痕（双重开关：config.rag.enabled + memory.audit.include_retrieve）。
        """
        if not query or not query.strip():
            return ""
        t0 = time.time()
        try:
            from memory_audit import TASK_RETRIEVE, is_retrieve_included
            rag_cfg = get_rag_config()
            corpus = rag_cfg.get("corpus_dirs") or []
            if not corpus:
                return ""
            top_k = int(rag_cfg.get("top_k", 5) or 5)
            max_chars = int(rag_cfg.get("max_context_chars", 1500) or 1500)
            embedder = str(rag_cfg.get("embedder") or "onnx").lower()
            isolate = bool(rag_cfg.get("isolate_project", True))

            def _on_hits(results):
                try:
                    if not is_retrieve_included():
                        return
                    from memory_audit import record
                    hits = list(results or [])
                    record(
                        TASK_RETRIEVE,
                        pet=pet or "",
                        action="retrieve",
                        detail={
                            "query": str(query)[:200],
                            "hits": len(hits),
                            "project": str(project or ""),
                            "top": [{"source": h.get("source", ""),
                                     "title": (h.get("title") or "")[:40]}
                                    for h in hits[:5]],
                        },
                        source="检索",
                        duration_ms=(time.time() - t0) * 1000,
                        status="hit" if hits else "miss")
                except Exception:
                    pass

            # ---- 稠密向量通道（onnx：ChromaDB + 本地 bge，L1/L2/L3 全语料）----
            if embedder == "onnx":
                try:
                    from memory_retrieval.vector import MemoryVector, build_scope_where
                    if getattr(self, "_mem_vector", None) is None:
                        self._mem_vector = MemoryVector(rag_cfg)
                    if self._mem_vector.available:
                        if self._mem_vector.total() == 0:
                            # 首次：后台全量预热（避免首条消息卡界面），预热完成前本次不注入
                            self._warm_vector_index()
                            return ""
                        self._mem_vector.ensure_indexed()
                        # 批次③：按 宠物/归属项目 构造隔离 where（关闭隔离时 = None 全库）
                        where = build_scope_where(pet or "", project) if isolate else None
                        return self._mem_vector.retrieve_context(
                            query, top_k=top_k, max_chars=max_chars, hit_cb=_on_hits,
                            where=where, exclude_candidate=True) or ""
                except Exception as e:
                    print(f"[WARN] 向量检索失败，降级 TF-IDF: {e}")

            # ---- 稀疏通道（v1 TF-IDF 降级，仅 md 语料）----
            from memory_retrieval import Retriever
            if not hasattr(self, "_rag_retriever") or self._rag_retriever is None:
                self._rag_retriever = Retriever(
                    corpus,
                    top_k=top_k,
                )
                cache_dir = rag_cfg.get("cache_dir") or "memory_retrieval/.cache"
                self._rag_retriever.cache_dir = os.path.expanduser(cache_dir)
            return self._rag_retriever.retrieve_context(
                query,
                top_k=top_k,
                max_chars=max_chars,
                hit_cb=_on_hits,
            )
        except Exception as e:
            print(f"[WARN] RAG 检索失败，跳过记忆注入: {e}")
            return ""

    def _warm_vector_index(self):
        """首次全量建索引丢后台线程，避免首条消息卡界面；已有预热线程则忽略。"""
        if getattr(self, "_vector_warming", False):
            return
        self._vector_warming = True
        try:
            import threading
            threading.Thread(target=self._warm_vector_worker, daemon=True).start()
        except Exception as e:
            print(f"[WARN] 向量索引预热启动失败: {e}")
            self._vector_warming = False

    def _warm_vector_worker(self):
        try:
            if getattr(self, "_mem_vector", None) is not None:
                self._mem_vector.ensure_indexed(force=True)
                print("[vector] 首次全量索引预热完成")
        except Exception as e:
            print(f"[WARN] 向量索引预热失败: {e}")
        finally:
            self._vector_warming = False

    def _build_api_tool_messages(self, chat_window, system_prompt, user_text_final, history_cfg=None):
        """构造 API-Tool 循环用的 messages：system + 历史（assistant 必须带 reasoning_content 防 400）+ 当前用户文本。

        跳过 chat_window 中末尾那条「当前用户消息」（已在 chat_window 中追加），避免与 user_text_final 重复；
        历史按 history_cfg 截断（mode=messages 按最近条数 / mode=tokens 按估算 token 预算），默认最近 20 条，
        避免上下文膨胀。配置项：全局 config.api_tool_history_default、每 Agent history_window。
        """
        if not isinstance(history_cfg, dict):
            history_cfg = dict(DEFAULT_HISTORY_WINDOW)
        msgs = [{"role": "system", "content": system_prompt}]
        history = getattr(chat_window, "chat_history", []) if chat_window else []
        hist = list(history)
        # 去掉末尾那条当前用户消息（稍后单独以 user_text_final 追加）
        if hist and hist[-1].get("role") == "user":
            hist = hist[:-1]
        if history_cfg.get("mode") == "tokens":
            hist = self._trim_history_by_tokens(hist, history_cfg.get("max_tokens", 4000))
        else:
            n = history_cfg.get("max_messages", 20)
            hist = hist[-n:] if n > 0 else []
        for h in hist:
            role = h.get("role")
            if role == "user":
                c = h.get("content", "")
                if c:
                    msgs.append({"role": "user", "content": c})
            elif role == "assistant":
                # reasoning_content 回传：带 tools 的请求，漏传会触发 API 400
                msgs.append({
                    "role": "assistant",
                    "content": h.get("content", "") or "",
                    "reasoning_content": h.get("reasoning", "") or "",
                })
        msgs.append({"role": "user", "content": user_text_final})
        return msgs

    def _vision_recognize(self, model, images, user_text):
        """图片两步式 Step1：用视觉模型把图片识别为文本账目清单，返回文本（供工具循环解析为结构化参数）。"""
        # 分类树必须走 _ac_categories()：真实分类在 config["skills"][type=="accounting"].categories，
        # 而非 config["accounting"]["categories"]（该键不存在，曾导致这里 cats={}、分类参考为空，
        # 模型只能自造「交通/打车」「工资/职业收入」这类不存在的层级）。
        from api_tool_registry import _ac_categories, _categories_prompt
        from datetime import datetime as _dt
        _today = _dt.now()
        cats = _ac_categories()
        cats_desc = _categories_prompt(cats)
        prompt = (
            f"你是记账助手。只能使用下列分类，一级/二级不得颠倒、不得自造：\n{cats_desc}\n\n"
            f"【当前系统日期约为 {_today.strftime('%Y-%m-%d')}，当前年份为 {_today.year} 年。】\n"
            "请识别图片中的每笔收支，逐行列出：日期 收/支 一级分类 二级分类 金额 备注。\n"
            "硬性要求：\n"
            f"1. 日期取账单上该笔交易的实际日期（YYYY-MM-DD）。若账单只显示「月-日」未标注年份，"
            f"则默认使用当前年份 {_today.year} 年（例如 08-19 记作 {_today.year}-08-19）；"
            "严禁填成其他年份、严禁凭空留空。\n"
            "2. 只输出图片里真实存在的条目，严禁凭空添加、补齐或推测任何一笔；\n"
            "3. 只输出清单本身，不要前后说明文字、不要 JSON。"
        )
        vmodel = model if (model.get("vision") if model else False) else self._get_vision_model()
        if not vmodel:
            return user_text or ""
        vmax = int(vmodel.get("vision_max_reply_tokens") or vmodel.get("max_reply_tokens", 2000))
        msgs = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": "（请识别图片中的收支）"}
        ]
        res = call_completion(
            vmodel, msgs,
            max_tokens=vmax,
            temperature=0.1,
            request_kwargs=self._request_kwargs(),
            reasoning={"enabled": False},
            images=images,
        )
        if res.get("ok"):
            return (res.get("content") or "").strip()
        return user_text or ""