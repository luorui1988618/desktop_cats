# accounting_skill.py
import os
import re
import json
from datetime import datetime
from skill_base import BaseSkill
from config import load_config, load_models

class AccountingSkill(BaseSkill):
    def __init__(self, skill_config, skill_index=-1):
        super().__init__(skill_config)
        self.skill_index = skill_index
        self._init_from_config(skill_config)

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

    def execute(self, user_text, chat_window):
        self._refresh_config()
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

    def _parse_ai(self, text, chat_window):
        user_msg = text[len(self.trigger):].strip() if text.startswith(self.trigger) else text.strip()
        if not user_msg:
            return False, "请输入记账内容", None

        models = load_models()
        enabled_models = [m for m in models if m.get("enabled", False)]
        if not enabled_models:
            return False, "未配置可用的 AI 模型，请先在模型管理中启用至少一个模型", None

        today_str = datetime.now().strftime('%Y-%m-%d')
        cats_desc = self._build_categories_prompt()

        # ---------- max_tokens 计算（含硬上限 + 错误提示） ----------
        agent_max_tokens = None
        agent_name = "记账助手"
        if hasattr(chat_window, 'agent_dispatcher'):
            for agent in chat_window.agent_dispatcher.agents:
                if agent.get("id") == "accounting" and agent.get("enabled", True):
                    agent_max_tokens = agent.get("max_reply_tokens")
                    agent_name = agent.get("name", "记账助手")
                    break

        line_count = len(user_msg.splitlines())
        # 每条记录估算 120 token，系统提示 200，保底 800
        estimated_tokens = max(800, line_count * 120 + 200)

        if agent_max_tokens and agent_max_tokens > 0:
            if estimated_tokens > agent_max_tokens:
                print(f"[记账AI] 输入 {line_count} 行需要 {estimated_tokens} token，超过 Agent 上限 {agent_max_tokens}")
                return False, f"⚠️ 当前输入共 {line_count} 行，需要约 {estimated_tokens} token，超过了「{agent_name}」的「最大回复字数」（{agent_max_tokens}）。请在 Agent 配置中调高该值后重试。", None
            max_tokens = estimated_tokens
        else:
            # 无 Agent 配置时，使用模型默认值
            if enabled_models:
                default_model = enabled_models[0]
                model_max = default_model.get("max_reply_tokens", 50)
                max_tokens = max(estimated_tokens, model_max)
            else:
                max_tokens = estimated_tokens

        print(f"[记账AI] 输入 {line_count} 行，使用 max_tokens={max_tokens}")
        # -------------------------------------------------

        # ---------- 构造 Prompt ----------
        if self.prompt_template:
            prompt = self.prompt_template.replace("{today}", today_str).replace("{categories}", cats_desc)
        else:
            prompt = (
                f"你是一个记账助手。今天是 {today_str}。分类列表（含子分类）：{cats_desc}。\n"
                "规则：\n"
                "1. 如果输入包含多行，每行是一条独立记录。必须返回 JSON 数组。\n"
                "2. 类型默认为'支出'（除非明确写了'收入'）。\n"
                "3. 根据备注（如'书亦烧仙草'）推断最匹配的分类和子分类，若无法推断则用'日用'/'其他'。\n"
                "4. 日期支持 YYYY-MM-DD 或 YYYYMMDD，若未提供则用今天。\n"
                "5. 返回 JSON 数组，即使只有一条记录。\n"
                "格式示例：[{'date':'YYYY-MM-DD','type':'支出','category':'餐饮','subcategory':'奶茶','amount':15.2,'note':'书亦烧仙草'}]"
            )
        system_prompt = prompt + "\n只输出 JSON 数组，不要有其他文字。"
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_msg}
        ]

        try:
            import time
            max_retries = 2
            resp_content = None
            last_error = None

            for attempt in range(max_retries + 1):
                resp_content = chat_window._request_ai_raw(messages, max_tokens=max_tokens)

                if isinstance(resp_content, str) and resp_content.startswith("ERROR:"):
                    last_error = resp_content
                    print(f"[记账AI] 第{attempt + 1}次请求失败：{resp_content}")
                    if attempt < max_retries:
                        time.sleep(2)
                        continue
                    else:
                        error_detail = resp_content.replace("ERROR: ", "")
                        return False, f"AI 请求失败：{error_detail}", None

                if resp_content and resp_content.strip():
                    break
                if attempt < max_retries:
                    print(f"[记账AI] 第{attempt + 1}次返回空，2秒后重试...")
                    time.sleep(2)

            if not resp_content or not resp_content.strip():
                return False, "AI 多次返回空内容，请检查模型配置或稍后重试", None

            cleaned = resp_content.strip()
            if cleaned.startswith("```"):
                lines = cleaned.split('\n')
                if len(lines) >= 2:
                    cleaned = '\n'.join(lines[1:-1] if lines[-1].strip().startswith("```") else lines[1:])
                else:
                    cleaned = lines[0].strip('`')

            parsed_list = json.loads(cleaned)
            if not isinstance(parsed_list, list):
                parsed_list = [parsed_list]

            records = []
            for idx, item in enumerate(parsed_list):
                required = ["date", "type", "category", "subcategory", "amount"]
                for field in required:
                    if field not in item:
                        return False, f"第{idx + 1}条记录缺少字段：{field}", None

                date_str = self._normalize_date(item["date"])
                try:
                    parsed_date = datetime.strptime(date_str, '%Y-%m-%d')
                    if parsed_date > datetime.now():
                        date_str = datetime.now().strftime('%Y-%m-%d')
                except ValueError:
                    date_str = datetime.now().strftime('%Y-%m-%d')

                type_str = item["type"]
                if type_str not in ("支出", "收入"):
                    type_str = "支出"

                try:
                    amount = float(item["amount"])
                except:
                    return False, f"第{idx + 1}条记录的金额无效：{item['amount']}", None

                category = item["category"]
                subcategory = item["subcategory"]
                cats = self._get_categories(type_str)
                if not cats:
                    return False, f"未配置{type_str}分类，请先在设置中配置", None
                if category not in cats:
                    category = "日用"
                    if category not in cats:
                        category = list(cats.keys())[0] if cats else "未分类"
                if subcategory not in cats.get(category, []):
                    if cats.get(category):
                        subcategory = cats[category][0]
                    else:
                        subcategory = "其他"

                note = item.get("note", "")
                records.append({
                    "type": type_str,
                    "date": date_str,
                    "category": category,
                    "subcategory": subcategory,
                    "amount": amount,
                    "note": note
                })

            month_files = sorted(set(
                datetime.strptime(r['date'], '%Y-%m-%d').strftime('%Y-%m.md') for r in records
            ))
            file_str = '、'.join(month_files)
            summary = [f"{r['date']} {r['type']} {r['category']}·{r['subcategory']} {r['amount']:.2f}元" for r in
                       records]
            reply = f"✔ 已记录至{file_str}：" + " | ".join(summary)
            return True, reply, records

        except json.JSONDecodeError as e:
            raw_preview = resp_content[:500] if resp_content else "(空)"
            error_msg = f"JSON解析失败: {str(e)}"
            print(f"[记账AI] {error_msg}，原始响应前500字符: {raw_preview}")
            return False, f"AI 返回内容不是合法 JSON，错误：{str(e)}，原始响应预览：{raw_preview}", None
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            print(f"[记账AI] 异常: {tb}")
            return False, f"AI 解析异常：{str(e)}，堆栈：{tb[:200]}", None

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