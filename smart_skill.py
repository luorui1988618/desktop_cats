# smart_skill.py
import json
import re
import os
import requests
from datetime import datetime
from config import load_config, load_models

class SmartSkill:
    def __init__(self):
        self.config = load_config()
        self.models = load_models()

    def process(self, user_text, chat_window):
        # 快速处理 @录入 指令
        if user_text.startswith("@录入"):
            return self._handle_record_command(user_text)

        # 只有明确包含资产操作关键词的自然语言才进入 AI 解析
        asset_keywords = ["录入", "打开看板", "看板", "记录数据"]
        if not any(kw in user_text for kw in asset_keywords):
            return False, None, None   # 直接返回，让调度器接管

        # 构建工具列表描述
        tools_prompt = self._build_tools_prompt()
        if not tools_prompt:
            return False, "没有可用的资产配置。", None

        from datetime import datetime
        today_str = datetime.now().strftime('%Y-%m-%d')
        system_prompt = (
            "你是一个桌面助手，能够理解用户意图并调用工具。\n"
            f"今天是 {today_str}。如果用户提到“今天”、“今日”等，请使用这个日期。\n"
            "当前可用的工具如下：\n"
            f"{tools_prompt}\n\n"
            "用户想执行操作时，你必须严格回复一个 JSON 对象，格式为：\n"
            '{"tool": "工具名", "params": { ... }}\n'
            "如果用户要求录入数据，请使用 record_indicator 工具。\n"
            "对于多值指标，values 数组中的每个值必须严格按照该指标表头列的顺序（跳过日期列）排列。\n"
            "如果无法理解，返回 {\"tool\": \"unknown\"}\n"
            "不要添加任何额外文字。"
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text}
        ]

        # 获取当前激活的模型
        active_model = next((m for m in self.models if m.get("status") == "active"), None)
        if not active_model:
            return False, "未配置使用中的 AI 模型，无法进行智能解析。", None

        api_url = active_model["api_url"]
        api_key = active_model["api_key"]
        model_id = active_model.get("model_id", "")
        if not model_id:
            if "deepseek" in api_url.lower():
                model_id = "deepseek-chat"
            elif "openai" in api_url.lower():
                model_id = "gpt-3.5-turbo"

        # token 上限读取模型配置（max_reply_tokens），缺省 400 仅作建议值，避免硬编码绕过配置
        gen_max_tokens = int(active_model.get("max_reply_tokens") or 400)
        if gen_max_tokens <= 0:
            gen_max_tokens = 400
        try:
            resp = requests.post(
                api_url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model_id,
                    "messages": messages,
                    "max_tokens": gen_max_tokens,
                    "temperature": 0.1,
                    "stream": False
                },
                timeout=10
            )
            if resp.status_code != 200:
                return False, "AI 解析请求失败，请稍后重试。", None

            data = resp.json()
            content = data['choices'][0]['message']['content'].strip()
            print("[SmartSkill] AI 原始返回:", content)

            # 如果 AI 返回空字符串，提示用户
            if not content:
                return False, "AI 未返回有效指令，建议使用 @录入 快捷指令或重新描述。", None

            json_match = re.search(r'\{.*\}', content, re.DOTALL)
            if not json_match:
                print("[SmartSkill] 未能提取 JSON")
                return False, "AI 返回格式异常，请重新输入。", None

            tool_call = json.loads(json_match.group())
            print("[SmartSkill] 解析到的工具调用:", tool_call)

            # 如果 AI 无法识别意图，返回 None 让调用方走 Agent 调度
            if tool_call.get("tool") == "unknown":
                return False, None, None

            # 执行工具调用，并返回结果（AI 解析）
            success, reply = self.execute_tool(tool_call, chat_window)
            if success:
                return True, f"✔已由黄金智能助手完成录入，{reply}", None
            else:
                return False, reply, None

        except json.JSONDecodeError as e:
            print("[SmartSkill] JSON 解析失败:", e)
            return False, "AI 返回的指令格式错误，请重新输入。", None
        except requests.exceptions.Timeout:
            return False, "⏰AI 请求超时，请稍后再试。", None
        except Exception as e:
            print("[SmartSkill] 未知异常:", e)
            return False, f"智能解析异常：{str(e)}", None

    def _handle_record_command(self, text):
        """解析 @录入 指令，格式：@录入 指标名称 日期 值1 值2 ..."""
        remaining = text[len("@录入"):].strip()
        if not remaining:
            return False, "请指定指标名称和数据，例如：@录入 黄金价格 2026-06-25 2350.5", None

        parts = remaining.split()
        if len(parts) < 2:
            return False, "格式：@录入 指标名称 日期 值1 [值2 ...]", None

        indicator_name = parts[0]
        date_str = parts[1]
        values = parts[2:]

        if not values:
            return False, "请至少提供一个数值", None

        # 从资产配置中查找匹配的指标（按名称模糊匹配或 ID 匹配）
        assets = self.config.get("assets", [])
        target_indicator = None
        target_asset = None
        for asset in assets:
            for ind in asset.get("indicators", []):
                if ind.get("name", "").lower() == indicator_name.lower() or ind.get("id", "").lower() == indicator_name.lower():
                    target_indicator = ind
                    target_asset = asset
                    break
            if target_indicator:
                break

        if not target_indicator:
            return False, f"未找到指标“{indicator_name}”，请检查指标名称是否正确。", None

        # 构造工具调用
        tool_call = {
            "tool": "record_indicator",
            "params": {
                "asset": target_asset["id"],
                "indicator": target_indicator["id"],
                "date": date_str,
                "values": values
            }
        }
        success, reply = self.execute_tool(tool_call, None)
        if success:
            # 规则解析成功的提示
            return True, f"✔已解析录入，{reply}", None
        return False, reply, None

    def _build_tools_prompt(self):
        assets = self.config.get("assets", [])
        if not assets:
            return ""

        lines = []
        lines.append("1. 打开看板：工具名 open_dashboard，参数 { \"asset\": \"资产ID\" }")
        lines.append(
            "2. 录入指标数据：工具名 record_indicator，参数 { \"asset\": \"资产ID\", \"indicator\": \"指标ID\", \"date\": \"YYYY-MM-DD\", \"values\": [值1, 值2, ...] }")
        lines.append("   ！！！重要：请将所有数值按顺序放入 values 数组中，顺序不重要，系统会自动排列。")
        lines.append("3. 查询金价：工具名 query_gold_price（无参数）")

        for asset in assets:
            lines.append(f"\n资产 ID: {asset['id']} ({asset['name']})")
            for ind in asset.get("indicators", []):
                lines.append(f"  - 指标 ID: {ind['id']} ({ind['name']})")

        return "\n".join(lines)

    def execute_tool(self, tool_call, chat_window):
        """执行工具调用，返回 (success, reply)"""
        import os
        tool = tool_call.get("tool", "")
        params = tool_call.get("params", {})

        if tool == "open_dashboard":
            asset_id = params.get("asset", "")
            assets = self.config.get("assets", [])
            asset = next((a for a in assets if a["id"] == asset_id), None)
            if not asset:
                return False, f"未找到资产 {asset_id}"
            dashboard = asset.get("dashboard", "")
            if not dashboard:
                return False, "该资产未配置看板文件。"

            vault_name = self.config.get("obsidian_vault_name", "")
            if not vault_name:
                return False, "未配置 Obsidian 库名称"
            file_path = dashboard.replace(".md", "")
            from urllib.parse import quote
            encoded_path = quote(file_path, safe="/")
            obsidian_uri = f"obsidian://open?vault={vault_name}&file={encoded_path}"
            os.system(f'open "{obsidian_uri}"')
            return True, f"✔已打开 {asset['name']} 看板。"

        elif tool == "record_indicator":
            asset_id = params.get("asset", "")
            indicator_id = params.get("indicator", "")
            date_str = params.get("date", "")
            values = params.get("values", [])
            if not all([asset_id, indicator_id, date_str, values]):
                return False, "缺少必要参数：资产、指标、日期、值"

            assets = self.config.get("assets", [])
            asset = next((a for a in assets if a["id"] == asset_id), None)
            if not asset:
                return False, f"未找到资产 {asset_id}"
            indicator = next((i for i in asset.get("indicators", []) if i["id"] == indicator_id), None)
            if not indicator:
                return False, f"未找到指标 {indicator_id}"

            vault_path = self.config.get("obsidian_vault_path", "")
            if not vault_path:
                return False, "未配置 Obsidian 库路径"

            data_dir = asset.get("data_dir", "")
            file_name = indicator.get("file", "")
            if not file_name:
                return False, "指标未配置文件路径"

            if data_dir:
                file_path = os.path.join(vault_path, data_dir, file_name)
            else:
                file_path = os.path.join(vault_path, file_name)

            # 校验列数
            columns = indicator.get("columns", [])
            # 排除日期/季度列，剩下的列数应与 values 数量一致
            value_cols = [col for col in columns if col not in ("日期", "季度")]
            if len(values) != len(value_cols):
                return False, f"数值数量({len(values)})与指标所需列数({len(value_cols)})不匹配，请检查输入。"

            try:
                os.makedirs(os.path.dirname(file_path), exist_ok=True)
                if not os.path.exists(file_path):
                    with open(file_path, 'w', encoding='utf-8') as f:
                        f.write("| " + " | ".join(columns) + " |\n")
                        f.write("| " + " | ".join(["---"] * len(columns)) + " |\n")

                with open(file_path, 'r', encoding='utf-8') as f:
                    lines = f.readlines()

                # 找到 YAML 结束位置和一级标题之后插入
                content_start = 0
                if lines and lines[0].strip() == "---":
                    for i in range(1, len(lines)):
                        if lines[i].strip() == "---":
                            content_start = i + 1
                            break
                # 查找一级标题
                title_line = None
                for i in range(content_start, len(lines)):
                    if lines[i].strip().startswith("# "):
                        title_line = i
                        break
                if title_line is not None:
                    insert_after = title_line + 1
                else:
                    insert_after = content_start

                # 检查表格是否存在
                last_table_line = None
                for i in range(insert_after, len(lines)):
                    if lines[i].strip().startswith("|"):
                        last_table_line = i

                new_row = "| " + date_str + " | " + " | ".join(str(v) for v in values) + " |\n"

                if last_table_line is not None:
                    lines.insert(last_table_line + 1, new_row)
                else:
                    header = "| " + " | ".join(columns) + " |\n"
                    sep = "| " + " | ".join(["---"] * len(columns)) + " |\n"
                    lines.insert(insert_after, header)
                    lines.insert(insert_after + 1, sep)
                    lines.insert(insert_after + 2, new_row)

                with open(file_path, 'w', encoding='utf-8') as f:
                    f.writelines(lines)

                data_desc = f"数据：{date_str} {' '.join(str(v) for v in values)}"
                return True, f"{data_desc}，保存至：{os.path.basename(file_path)}"
            except Exception as e:
                return False, f"写入文件失败：{str(e)}"

        elif tool == "query_gold_price":
            return False, "金价查询功能暂时未通过 SmartSkill 实现，请使用 @金价 快捷指令。"

        else:
            return False, "无法识别的操作，请重新输入。"