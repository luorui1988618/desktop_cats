# accounting_skill.py
import os
import re
import json
import time
from datetime import datetime
from skill_base import BaseSkill
from config import load_config, load_models
from model_api import call_completion, select_model, select_vision_model, resolve_vision_compression, recompress_images_for_vision
from model_reasoning import record as record_reasoning

class AccountingSkill(BaseSkill):
    def __init__(self, skill_config, skill_index=-1):
        super().__init__(skill_config)
        self.skill_index = skill_index
        self._init_from_config(skill_config)
        # 审计透传：累计本次记账调用的 Token 用量与思考过程（供 AI审计 展示）。
        # 即便未走 AI 模式（rule_based），也保持这些字段存在，避免 chat_window getattr 报错。
        self._last_is_reasoning = False
        self._last_effort = None
        self._last_prompt = 0
        self._last_completion = 0
        self._last_total = 0
        self._last_reasoning = None

    def _init_from_config(self, config_dict):
        self.mode = config_dict.get("mode", "rule_based")
        # 原始 target_file 如 "/Users/.../150-Finance/2026-06.md"
        raw_target = os.path.expanduser(config_dict.get("target_file", "~/Documents/记账.md"))
        # 提取目录，用于按月生成文件
        self.target_dir = os.path.dirname(os.path.abspath(raw_target))
        # 保留原始文件路径，仅用于参考
        self._original_target_file = raw_target
        self.categories = config_dict.get("categories", {})
        self.prompt_template = config_dict.get("prompt_template", "")

    def _refresh_config(self):
        if self.skill_index >= 0:
            config = load_config()
            skills = config.get("skills", [])
            if self.skill_index < len(skills):
                new_config = skills[self.skill_index]
                if new_config.get("type") == "accounting":
                    self.config = new_config
                    self.trigger = new_config.get('trigger', '')
                    self.enabled = new_config.get('enabled', True)
                    self._init_from_config(new_config)

    def can_handle(self, user_text):
        self._refresh_config()
        return super().can_handle(user_text)

    def _request_kwargs(self):
        """构造模型请求所需的代理参数（镜像 agent_dispatcher._request_kwargs）。

        默认不继承进程/环境的本地代理（如 WorkBuddy 内置代理需鉴权且不可用于真实外网），
        改为直连；若 config.json 的 global_api.proxy 显式配置了可用代理则优先使用。
        """
        proxy = (load_config().get("global_api", {}) or {}).get("proxy", "").strip()
        if proxy:
            return {"proxies": {"http": proxy, "https": proxy}}
        # 逐协议显式禁用代理（含环境代理），强制直连。
        return {"proxies": {"http": None, "https": None}}

    def execute(self, user_text, chat_window, images=None):
        self._refresh_config()
        # 有图：规则模式无法读图，自动降级到 AI 视觉识别（两步式）
        if images:
            auto_note = ""
            if self.mode == "rule_based":
                auto_note = "（已自动使用 AI 视觉识别）"
            ok, reply, data = self._parse_ai_vision(images, user_text, chat_window)
            if auto_note and ok and reply:
                reply = f"{auto_note}\n{reply}"
            return ok, reply, data
        if self.mode == "rule_based":
            return self._parse_rule_based(user_text)
        elif self.mode == "ai":
            return self._parse_ai(user_text, chat_window)
        else:
            success, reply, data = self._parse_rule_based(user_text)
            if success:
                return True, reply, data
            return self._parse_ai(user_text, chat_window)

    def _parse_rule_based(self, text):
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        if not lines or not lines[0].startswith(self.trigger):
            return False, None, None

        data_list = []
        for i, line in enumerate(lines):
            if i == 0:
                remaining = line[len(self.trigger):].strip()
            else:
                remaining = line
            if not remaining:
                return False, "格式：@记账 <日期> <支出/收入> <分类> <子分类> <金额> [备注]", None
            parts = remaining.split()
            if len(parts) < 5:
                return False, "缺少必要信息，格式：<日期> <支出/收入> <分类> <子分类> <金额> [备注]", None

            date_str = parts[0]
            if not re.match(r'\d{4}-\d{2}-\d{2}', date_str):
                return False, f"第{i+1}行日期格式错误，应为 YYYY-MM-DD", None
            try:
                datetime.strptime(date_str, '%Y-%m-%d')
            except ValueError:
                return False, f"第{i+1}行日期无效：{date_str}", None

            type_str = parts[1]
            if type_str not in ("支出", "收入"):
                return False, f"第{i+1}行类型必须为“支出”或“收入”", None

            category = parts[2]
            subcategory = parts[3]
            amount_str = parts[4]
            note = ' '.join(parts[5:]) if len(parts) > 5 else ''

            try:
                amount = float(amount_str)
            except ValueError:
                return False, f"第{i+1}行无效金额：{amount_str}", None

            cats = self._get_categories(type_str)
            if not cats:
                return False, f"未配置{type_str}分类", None
            if category not in cats:
                return False, f"第{i+1}行无效分类“{category}”，{type_str}可用：{'、'.join(cats.keys())}", None
            if subcategory not in cats[category]:
                return False, f"第{i+1}行无效子分类“{subcategory}”，{category}下可用：{'、'.join(cats[category])}", None

            data_list.append({
                "type": type_str,
                "date": date_str,
                "category": category,
                "subcategory": subcategory,
                "amount": amount,
                "note": note
            })

        # 生成成功提示，包含目标文件信息
        month_files = sorted(set(
            datetime.strptime(d['date'], '%Y-%m-%d').strftime('%Y-%m.md') for d in data_list
        ))
        file_str = '、'.join(month_files)
        summary = [f"{d['date']} {d['type']} {d['category']}·{d['subcategory']} {d['amount']:.2f}元" for d in data_list]
        reply = f"✔ 已记录至{file_str}：" + " | ".join(summary)
        return True, reply, data_list

    def _normalize_date(self, date_str):
        """将 YYYYMMDD 或 YYYY-MM-DD 统一转为 YYYY-MM-DD"""
        if not date_str:
            return datetime.now().strftime('%Y-%m-%d')
        date_str = date_str.strip()
        if re.match(r'^\d{4}-\d{2}-\d{2}$', date_str):
            try:
                datetime.strptime(date_str, '%Y-%m-%d')
                return date_str
            except ValueError:
                pass
        if re.match(r'^\d{8}$', date_str):
            try:
                dt = datetime.strptime(date_str, '%Y%m%d')
                return dt.strftime('%Y-%m-%d')
            except ValueError:
                pass
        return datetime.now().strftime('%Y-%m-%d')

    def _parse_json_records(self, raw):
        """解析模型返回的 JSON 数组，支持响应被截断的兜底提取。

        返回 (records_list, warning_or_None)：
        - 正常：返回解析出的记录列表，warning 为 None
        - 截断：用正则逐条提取完整的 {...} 对象，能救回几条是几条，warning 提示
        - 完全失败：返回 ([], 错误信息)
        """
        cleaned = (raw or "").strip()
        if not cleaned:
            return [], "空响应"

        # 去掉 ```json ... ``` 围栏
        if cleaned.startswith("```"):
            parts = cleaned.split('\n')
            if len(parts) >= 2:
                if parts[-1].strip().startswith("```"):
                    cleaned = '\n'.join(parts[1:-1])
                else:
                    cleaned = '\n'.join(parts[1:])
            else:
                cleaned = cleaned.strip('`')

        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                parsed = [parsed]
            if not isinstance(parsed, list):
                return [], "返回的不是数组"
            return parsed, None
        except json.JSONDecodeError:
            # 截断兜底：逐条提取完整的 {...} 对象（记录为扁平结构，不含嵌套大括号）
            objs = re.findall(r'\{[^{}]*\}', cleaned)
            recs = []
            for o in objs:
                try:
                    rec = json.loads(o)
                    if isinstance(rec, dict):
                        recs.append(rec)
                except Exception:
                    continue
            if recs:
                return recs, "响应被截断，仅解析到部分记录，请核对是否完整"
            return [], "JSON 解析失败且无法提取完整记录"

    def _parse_ai(self, text, chat_window, reset_accum=True):
        user_msg = text[len(self.trigger):].strip() if text.startswith(self.trigger) else text.strip()
        if not user_msg:
            return False, "请输入记账内容", None

        models = load_models()
        enabled_models = [m for m in models if m.get("enabled", False)]
        if not enabled_models:
            return False, "未配置可用的 AI 模型，请先在模型管理中启用至少一个模型", None

        today_str = datetime.now().strftime('%Y-%m-%d')
        cats_desc = self._build_categories_prompt()

        # ---------- max_tokens 计算（尊重 Agent 配置 + 错误提示） ----------
        agent_max_tokens = None
        agent_batch_size = None
        agent_name = "记账助手"
        agent_reasoning = {"enabled": False, "effort": "high"}
        # 直接从配置读取记账 Agent 的上限，不再穿透 chat_window.agent_dispatcher
        for agent in load_config().get("agents", []):
            if agent.get("id") == "accounting" and agent.get("enabled", True):
                agent_max_tokens = agent.get("max_reply_tokens")
                agent_batch_size = agent.get("accounting_batch_size")
                agent_name = agent.get("name", "记账助手")
                agent_reasoning = {
                    "enabled": agent.get("is_reasoning", False),
                    "effort": agent.get("reasoning_effort", "high"),
                }
                break

        # 初始化审计累计（与 __init__ 保持一致；此处用真实的 agent_reasoning 覆盖）
        # reset_accum=False 时跳过重置，供 _parse_ai_vision 两步式共享累计（Step1 已初始化）
        if reset_accum:
            self._last_is_reasoning = agent_reasoning.get("enabled", False)
            self._last_effort = agent_reasoning.get("effort", "high")
            self._last_prompt = 0
            self._last_completion = 0
            self._last_total = 0
            self._last_reasoning = None
            self._acc_usage = {"prompt": 0, "completion": 0, "total": 0, "reasoning": []}

        # 输入按行拆分（每行一条记录）
        lines = [l.strip() for l in user_msg.splitlines() if l.strip()]
        if not lines:
            return False, "未检测到记账内容", None
        line_count = len(lines)

        # 紧凑 JSON 后每条记录约 60 token，系统提示 150，保底 400
        estimated_tokens = max(400, line_count * 60 + 150)

        if agent_max_tokens and agent_max_tokens > 0:
            if estimated_tokens > agent_max_tokens:
                print(f"[记账AI] 输入 {line_count} 行约需 {estimated_tokens} token，超过 Agent 上限 {agent_max_tokens}")
                return False, f"⚠️ 当前输入共 {line_count} 行，约需 {estimated_tokens} token，超过了「{agent_name}」的「最大回复字数」（{agent_max_tokens}）。请在 Agent 配置中调高该值后重试。", None
        # -------------------------------------------------

        # ---------- 构造 Prompt（紧凑单行 JSON，最大限度降低输出 token） ----------
        if self.prompt_template:
            prompt = self.prompt_template.replace("{today}", today_str).replace("{categories}", cats_desc)
            prompt += "\n严格要求：只输出紧凑 JSON 数组（单行、无空格、无换行），不要任何额外文字或代码块围栏。"
        else:
            prompt = (
                f"你是一个记账助手。今天是 {today_str}。分类列表（含子分类）：{cats_desc}。\n"
                "规则：\n"
                "1. 每行是一条独立记录，必须返回 JSON 数组，每行对应一个对象。\n"
                "2. 类型默认为'支出'（除非明确写了'收入'）。\n"
                "3. 根据备注（如'书亦烧仙草'）推断最匹配的分类和子分类，若无法推断则用'日用'/'其他'。\n"
                "4. 日期支持 YYYY-MM-DD 或 YYYYMMDD，若未提供则用今天。\n"
                "5. 只输出紧凑 JSON 数组（单行、无空格、无换行），即使只有一条记录。\n"
                "格式示例：[{\"date\":\"2026-08-13\",\"type\":\"支出\",\"category\":\"餐饮\",\"subcategory\":\"奶茶\",\"amount\":15.2,\"note\":\"书亦烧仙草\"}]"
            )
        system_prompt = prompt
        # -------------------------------------------------

        # ---------- 分批调用：每批行数取自 Agent 配置 accounting_batch_size（默认 8，缺省兜底） ----------
        # 关键：deepseek-v4-flash 等「推理模型」会优先把 token 花在 reasoning_content（思考）上，
        # 若 max_tokens 太小，content 会被思考挤空 → 被判空报错。因此必须为推理预留额度，
        # 并以 Agent 配置的 max_reply_tokens 为上限（不绕过配置）。
        # batch_size 须与 max_reply_tokens 配套（见 Agent 配置 accounting_batch_size_note）：
        # 2000→约8条/批，3000→约16条/批，4000→约24条/批（非推理模型可翻倍）。
        batch_size = int(agent_batch_size or 8)
        batches = [lines[i:i + batch_size] for i in range(0, len(lines), batch_size)]

        # 单批基础额度（仅作「未配置 Agent 上限」时的兜底）：内容本身很小（2 行 JSON ≈ 240 token），
        # 这里给一个保底值 1200，主要为推理模型预留思考空间。
        # 注意：若用户已在 Agent 配置中设置 max_reply_tokens，则一律以用户配置为准（见下方 max_tokens 计算），
        # 绝不在此处用 1200 把用户配置封顶（否则会出现「配 2000 却只生效 1200」）。
        def batch_base_tokens(n):
            content_need = n * 60 + 150
            return max(content_need, 1200)

        all_records = []
        warnings = []

        # 统一底层 API 调用（model_api.call_completion）；不再穿透 chat_window._request_ai_raw
        def _call_once(messages, max_tokens):
            """发起一次模型请求，返回 (content, error, retryable)。
            - 成功：content 为响应正文，error=None，retryable 无意义
            - 网络/超时等可重试错误：retryable=True
            - 正文为空（推理模型把额度花在思考上）：retryable=False，
              并返回「提示用户调高配置」文案（不静默提额，符合原则#3）
            """
            model = select_model(load_models())   # 默认取第一个启用模型，与原 _request_ai_raw 行为一致
            if not model:
                return None, "未配置可用的 AI 模型，请先在模型管理中启用至少一个模型", False
            result = call_completion(
                model, messages,
                max_tokens=max_tokens,
                temperature=0.1,
                request_kwargs=self._request_kwargs(),
                reasoning=agent_reasoning,
            )
            # 保留原 _request_ai_raw 的「推理模型探测」副作用：累计回写 is_reasoning 展示字段
            record_reasoning(model.get("name"), bool(result.get("reasoning")))
            if not result["ok"]:
                return None, f"AI 请求失败：{result['error']}", True
            content = result["content"]
            if not content:
                if result.get("reasoning"):
                    reason_len = len(result["reasoning"])
                    return None, (
                        f"⚠️ 输出额度不足：模型把额度都用在了思考上，正文为空。\n"
                        f"本次思考已消耗约 {reason_len} 字，当前生效额度 {max_tokens}。\n"
                        f"请到【Agent 配置】→「{agent_name}」调高「最大回复字数」(max_reply_tokens) 后重试。"
                    ), False
                return None, "AI 返回空内容，请检查模型配置或稍后重试", False
            # 成功：累计本次请求的 Token 用量与思考过程（供 AI审计 展示）
            usage = result.get("usage") or {}
            self._acc_usage["prompt"] += int(usage.get("prompt_tokens") or 0)
            self._acc_usage["completion"] += int(usage.get("completion_tokens") or 0)
            self._acc_usage["total"] += int(usage.get("total_tokens") or 0)
            if result.get("reasoning"):
                self._acc_usage["reasoning"].append(result["reasoning"])
            return content, None, False

        try:
            for b_idx, batch in enumerate(batches):
                batch_text = "\n".join(batch)
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": batch_text}
                ]
                # 尊重 Agent 配置：用户设 2000 就生效 2000；未配置才用 batch_base_tokens 兜底
                if agent_max_tokens and agent_max_tokens > 0:
                    max_tokens = agent_max_tokens
                else:
                    max_tokens = batch_base_tokens(len(batch))
                print(f"[记账AI] 第{b_idx + 1}/{len(batches)}批（{len(batch)}行），max_tokens={max_tokens}")

                resp_content = None
                for attempt in range(3):
                    content, err, retryable = _call_once(messages, max_tokens)
                    if content is not None:
                        resp_content = content
                        break
                    # 不可重试（额度不足/空正文）：直接把「提示调配置」文案返回，不静默提额
                    if not retryable:
                        return False, f"AI 请求失败：{err}", None
                    if attempt < 2:
                        print(f"[记账AI] 第{b_idx + 1}批第{attempt + 1}次失败，2秒后重试：{err}")
                        time.sleep(2)
                    else:
                        return False, f"AI 请求失败：{err}", None
                if resp_content is None:
                    return False, "AI 多次返回空内容，请检查模型配置或稍后重试", None

                recs, warn = self._parse_json_records(resp_content)
                if not recs and len(batch) > 1:
                    # 整批失败：退化为逐行重试（避免静默丢数据——
                    # 原逻辑只重试 batch[0]，batch 内其余行被丢弃；batch_size 调大后丢数据更严重）
                    single_records = []
                    single_warn_parts = []
                    for line in batch:
                        messages = [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": line}
                        ]
                        content, err, _ = _call_once(messages, max_tokens)
                        if content is None:
                            return False, f"AI 请求失败：{err}", None
                        line_recs, line_warn = self._parse_json_records(content)
                        if line_recs:
                            single_records.extend(line_recs)
                        if line_warn:
                            single_warn_parts.append(line_warn)
                    recs = single_records
                    warn = "; ".join(single_warn_parts) if single_warn_parts else None
                if not recs:
                    return False, f"第{b_idx + 1}批记账内容无法解析为有效记录，请检查格式后重试", None
                if warn:
                    warnings.append(f"第{b_idx + 1}批：{warn}")
                all_records.extend(recs)

            # ---------- 字段校验与归一化（宽松：缺失字段填默认，金额缺失则丢弃该条） ----------
            records = []
            dropped = 0
            for item in all_records:
                if not isinstance(item, dict):
                    dropped += 1
                    continue

                date_str = self._normalize_date(str(item.get("date", "")))
                type_str = item.get("type", "支出")
                if type_str not in ("支出", "收入"):
                    type_str = "支出"

                try:
                    amount = float(item.get("amount", 0))
                except (ValueError, TypeError):
                    dropped += 1
                    continue

                category = item.get("category", "")
                subcategory = item.get("subcategory", "")
                cats = self._get_categories(type_str)
                if not cats:
                    return False, f"未配置{type_str}分类，请先在设置中配置", None
                if category not in cats:
                    category = "日用" if "日用" in cats else (list(cats.keys())[0] if cats else "未分类")
                if subcategory not in cats.get(category, []):
                    subcategory = cats.get(category, [])[0] if cats.get(category) else "其他"

                note = item.get("note", "")
                records.append({
                    "type": type_str,
                    "date": date_str,
                    "category": category,
                    "subcategory": subcategory,
                    "amount": amount,
                    "note": note
                })

            if not records:
                return False, "没有可写入的有效记录，请检查记账内容", None
            if dropped:
                warnings.append(f"已忽略 {dropped} 条缺金额/无效的记录")

            month_files = sorted(set(
                datetime.strptime(r['date'], '%Y-%m-%d').strftime('%Y-%m.md') for r in records
            ))
            file_str = '、'.join(month_files)
            summary = [f"{r['date']} {r['type']} {r['category']}·{r['subcategory']} {r['amount']:.2f}元" for r in
                       records]
            reply = f"✔ 已记录至{file_str}：" + " | ".join(summary)
            if warnings:
                reply += "\n（提示：" + "；".join(warnings) + "）"

            # 汇总本次记账调用的 Token 用量与思考过程，供 AI审计 展示
            self._last_prompt = self._acc_usage["prompt"]
            self._last_completion = self._acc_usage["completion"]
            self._last_total = self._acc_usage["total"]
            self._last_reasoning = "\n\n".join(self._acc_usage["reasoning"]) if self._acc_usage["reasoning"] else None
            return True, reply, records

        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            print(f"[记账AI] 异常: {tb}")
            return False, f"AI 解析异常：{str(e)}，堆栈：{tb[:200]}", None

    def _parse_ai_vision(self, images, text, chat_window):
        """两步式图片记账（识别图片 → 推理为技能要求的 JSON 格式）。

        Step1：视觉模型把图片逐行转成自然语言账目清单（额度用 vision_max_reply_tokens）。
        Step2：复用 _parse_ai 把清单转成紧凑 JSON（reset_accum=False，与 Step1 共享 Token/思考累计）。
        规则模式带图时由 execute 自动降级调用本方法。
        """
        models = load_models()
        enabled_models = [m for m in models if m.get("enabled", False)]
        if not enabled_models:
            return False, "未配置可用的 AI 模型，请先在模型管理中启用至少一个模型", None

        # 记账 Agent 配置（思考开关 / 名称）
        agent_name = "记账助手"
        agent_reasoning = {"enabled": False, "effort": "high"}
        for agent in load_config().get("agents", []):
            if agent.get("id") == "accounting" and agent.get("enabled", True):
                agent_name = agent.get("name", "记账助手")
                agent_reasoning = {
                    "enabled": agent.get("is_reasoning", False),
                    "effort": agent.get("reasoning_effort", "high"),
                }
                break

        # 视觉模型与【独立】额度（vision_max_reply_tokens，与纯文本额度分离）
        vision_model = select_vision_model(models)
        if not vision_model:
            return False, "未配置支持视觉的模型，请先在【模型管理】中启用一个勾选「视觉」的模型", None
        vision_max = int(vision_model.get("vision_max_reply_tokens") or 0)
        if vision_max < 1:
            # 配置缺失时的保底（仅默认值，不覆盖用户配置；与 _parse_ai 的 batch_base_tokens 同性质）
            vision_max = 2000
            print(f"[记账AI-视觉] 未配置 vision_max_reply_tokens，使用保底 {vision_max}")

        # 初始化审计累计（Step1+Step2 共用；_parse_ai(reset_accum=False) 不会再重置）
        self._last_is_reasoning = agent_reasoning.get("enabled", False)
        self._last_effort = agent_reasoning.get("effort", "high")
        self._last_prompt = 0
        self._last_completion = 0
        self._last_total = 0
        self._last_reasoning = None
        self._acc_usage = {"prompt": 0, "completion": 0, "total": 0, "reasoning": []}

        # ---------- Step1：视觉识别 ----------
        today_str = datetime.now().strftime('%Y-%m-%d')
        cats_desc = self._build_categories_prompt()
        recognize_prompt = (
            f"你是记账助手。今天是 {today_str}。\n"
            f"分类参考（含子分类）：\n{cats_desc}\n\n"
            "请识别图片中的每笔收支，要求：\n"
            "1. 逐条列出图中每笔收支，每行一条，不要遗漏，也不要凭空增加。\n"
            "2. 每行格式：日期 收/支 分类 子分类 金额 备注\n"
            "   （日期用 YYYY-MM-DD，未标注则用今天；类型默认支出，明确写「收入」才算收入）。\n"
            "3. 分类与子分类尽量从上面列表里挑最匹配的；实在不匹配用「日用/其他」。\n"
            "4. 金额保留原始数字（含小数）。\n"
            "5. 只输出账目清单本身，每行一条，不要前后说明文字、不要 JSON。"
        )
        if text and text.strip():
            recognize_prompt += f"\n用户补充说明：{text.strip()}"

        messages = [
            {"role": "system", "content": recognize_prompt},
            {"role": "user", "content": "（请识别图片中的收支）"}
        ]
        print(f"[记账AI-视觉] Step1 识别，模型={vision_model.get('name')}，vision_max_tokens={vision_max}")

        # 逐 Agent 视觉图片压缩覆盖：「记账助手」Agent 若配置了 vision_image_compression，
        # 则在发给视觉模型前按该配置二次下采样（仅覆盖项生效，不影响纯文本记账）。
        if images:
            _agent_cfg = next((a for a in load_config().get("agents", [])
                               if a.get("id") == "accounting" and a.get("enabled", True)), None)
            if _agent_cfg and _agent_cfg.get("vision_image_compression"):
                _eff = resolve_vision_compression(_agent_cfg, load_config())
                _cap = _eff.get("max_images_per_message")
                if _cap and len(images) > _cap:
                    images = images[:_cap]
                images = recompress_images_for_vision(images, _eff)

        result = call_completion(
            vision_model, messages,
            max_tokens=vision_max,
            temperature=0.1,
            request_kwargs=self._request_kwargs(),
            reasoning=agent_reasoning,
            images=images,
        )
        record_reasoning(vision_model.get("name"), bool(result.get("reasoning")))
        if not result["ok"]:
            return False, f"图片识别请求失败：{result['error']}", None
        recognized = (result.get("content") or "").strip()
        if not recognized:
            if result.get("reasoning"):
                return False, (
                    f"⚠️ 图片识别输出额度不足：模型把额度用在了思考上，正文为空。\n"
                    f"当前生效额度 {vision_max}，请到【模型管理】→「{vision_model.get('name')}」"
                    f"调高「视觉回复字数」(vision_max_reply_tokens) 后重试。"
                ), None
            return False, "图片识别返回空内容，请检查图片是否清晰或视觉模型配置", None
        # 累计 Step1 的 Token / 思考过程（供 AI审计展示）
        usage = result.get("usage") or {}
        self._acc_usage["prompt"] += int(usage.get("prompt_tokens") or 0)
        self._acc_usage["completion"] += int(usage.get("completion_tokens") or 0)
        self._acc_usage["total"] += int(usage.get("total_tokens") or 0)
        if result.get("reasoning"):
            self._acc_usage["reasoning"].append(result["reasoning"])
        line_count = len([l for l in recognized.splitlines() if l.strip()])
        print(f"[记账AI-视觉] Step1 完成，识别到 {line_count} 行")

        # ---------- Step2：文本 → JSON（复用 _parse_ai，不重置累计） ----------
        ok, reply, records = self._parse_ai(recognized, chat_window, reset_accum=False)
        # 无论 Step2 成功与否，重新同步 _last_*（含 Step1+Step2 累计）
        self._last_prompt = self._acc_usage["prompt"]
        self._last_completion = self._acc_usage["completion"]
        self._last_total = self._acc_usage["total"]
        self._last_reasoning = "\n\n".join(self._acc_usage["reasoning"]) if self._acc_usage["reasoning"] else None
        return ok, reply, records

    def write_records(self, data_list):
        """
        将记录写入对应月份的 Markdown 文件。
        - 根据每条记录的日期，确定目标文件路径：{target_dir}/YYYY-MM.md
        - 若任一月份文件不存在，则报错并拒绝所有写入。
        - 分组写入，每组自动创建表头（若文件已存在则不重复创建）。
        """
        if not data_list:
            return True, ""

        # 按月份分组
        month_files = {}
        for rec in data_list:
            try:
                dt = datetime.strptime(rec['date'], '%Y-%m-%d')
            except ValueError:
                return False, f"记录日期无效：{rec['date']}"
            month = dt.strftime('%Y-%m')
            file_path = os.path.join(self.target_dir, f"{month}.md")
            month_files.setdefault(file_path, []).append(rec)

        # 检查所有月份文件是否存在
        missing = []
        for file_path in month_files:
            if not os.path.isfile(file_path):
                missing.append(file_path)
        if missing:
            return False, f"以下月份文件不存在，无法写入：\n" + "\n".join(f"  - {p}" for p in missing)

        # 写入文件
        try:
            for file_path, records in month_files.items():
                # 确保目录存在（一般已存在，安全起见）
                os.makedirs(os.path.dirname(file_path), exist_ok=True)
                # 如果文件不存在，创建表头（理论上不会发生，因为已检查，但保留安全逻辑）
                if not os.path.exists(file_path):
                    with open(file_path, 'w', encoding='utf-8') as f:
                        f.write("| 日期 | 类型 | 分类 | 子分类 | 金额 | 备注 |\n")
                        f.write("|------|------|------|--------|------|------|\n")
                with open(file_path, 'a', encoding='utf-8') as f:
                    for data in records:
                        line = f"| {data['date']} | {data['type']} | {data['category']} | {data['subcategory']} | {data['amount']:.2f} | {data['note']} |\n"
                        f.write(line)
            return True, ""
        except Exception as e:
            print(f"[记账] 写入失败: {e}")
            return False, f"写入文件失败：{str(e)}"

    def _get_categories(self, type_str):
        if type_str == "支出":
            return self.categories.get("支出", {})
        return self.categories.get("收入", {})

    def _build_categories_prompt(self):
        parts = []
        for main_type, cats in self.categories.items():
            lines = []
            for cat, subs in cats.items():
                lines.append(f"{cat}: {', '.join(subs)}")
            parts.append(f"{main_type}分类：\n" + "\n".join(lines))
        return "\n\n".join(parts)