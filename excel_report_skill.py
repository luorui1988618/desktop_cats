"""
Excel 报表生成 Skill
支持多模板、多格式输出、快捷一键生成
"""

import os
import re
import json
import shutil
from datetime import datetime
from pathlib import Path

from skill_base import BaseSkill
from config import load_config

# 导入 Excel Report 核心模块
from excel_report.template_manager import TemplateManager
from excel_report.data_loader import DataLoader
from excel_report.engine import ReportEngine
from excel_report.output_renderer import OutputRenderer
from excel_report.utils import normalize_path, get_timestamp


class ExcelReportSkill(BaseSkill):
    """Excel 报表生成 Skill"""

    # 状态机
    STATE_INIT = 0
    STATE_WAIT_TEMPLATE_UPLOAD = 1
    STATE_WAIT_DATA_UPLOAD = 2
    STATE_WAIT_CONFIRM = 3

    # 会话存储（所有实例共享）
    _sessions = {}

    def __init__(self, skill_config, skill_index=-1):
        super().__init__(skill_config)
        self.skill_index = skill_index
        self._init_from_config(skill_config)

        # 初始化子模块
        self.template_manager = TemplateManager(self.template_dir)
        self.data_loader = DataLoader()
        self.engine = ReportEngine()
        self.renderer = OutputRenderer()

    @property
    def display_name(self):
        return "报表生成"

    def _init_from_config(self, config_dict):
        """从配置初始化"""
        self.trigger = config_dict.get("trigger", "@报表")
        self.enabled = config_dict.get("enabled", True)

        # 从全局配置读取
        config = load_config()
        excel_conf = config.get("excel_report", {})

        self.template_dir = excel_conf.get("template_dir", "excel_templates")
        self.data_dir = excel_conf.get("data_dir", "excel_data")
        self.default_output_dir = os.path.expanduser(
            excel_conf.get("output_dir", "~/Desktop/报表输出")
        )

        # 确保目录存在
        os.makedirs(self.template_dir, exist_ok=True)
        os.makedirs(self.data_dir, exist_ok=True)
        os.makedirs(self.default_output_dir, exist_ok=True)

    def _refresh_config(self):
        """刷新配置（当配置变更时）"""
        if self.skill_index >= 0:
            config = load_config()
            skills = config.get("skills", [])
            if self.skill_index < len(skills):
                new_config = skills[self.skill_index]
                if new_config.get("type") == "excel_report":
                    self.config = new_config
                    self._init_from_config(new_config)

    def can_handle(self, user_text):
        """检查是否匹配触发词"""
        self._refresh_config()
        return user_text.strip().startswith(self.trigger)

    def execute(self, user_text, chat_window):
        """执行 Skill 入口"""
        self._refresh_config()
        session_id = getattr(chat_window, 'current_session_id', 'default')

        # ✅ 检查是否为活跃技能的直接输入（不以 @报表 开头）
        if not user_text.strip().startswith(self.trigger):
            state = self._get_state(session_id)
            if state.get('pending_action') == 'quick_generate_confirm':
                print(f"[DEBUG] 活跃技能直接输入: {user_text}")
                return self._handle_confirm(user_text.strip(), session_id, chat_window)
            return self._show_help(session_id)

        # 解析命令
        content = user_text[len(self.trigger):].strip()
        if not content:
            return self._show_help(session_id)

        # 解析：@报表 模板名 操作
        parts = content.split()
        command = parts[0].lower()

        # 命令路由
        if command == "列表" or command == "list":
            return self._handle_list_templates(session_id)

        elif command == "上传模板" or command == "upload":
            if len(parts) < 2:
                return False, "请指定模板文件路径：@报表 上传模板 /path/to/模板.xlsx", None
            file_path = parts[1]
            output_format = "md"
            output_path = None
            for i, p in enumerate(parts):
                if p.startswith("格式="):
                    output_format = p.split("=")[1]
                elif p.startswith("路径="):
                    output_path = p.split("=")[1]
            return self._handle_upload_template(session_id, file_path, output_format, output_path)

        elif command == "删除模板" or command == "delete":
            if len(parts) < 2:
                return False, "请指定模板名称：@报表 删除模板 模板名称", None
            return self._handle_delete_template(session_id, parts[1])

        elif command == "上传数据" or command == "data":
            if len(parts) < 2:
                return False, "请指定数据文件路径：@报表 上传数据 /path/to/数据.xlsx", None
            return self._handle_upload_data(session_id, parts[1])

        elif command == "配置":
            if len(parts) < 2:
                return False, "请指定模板名称：@报表 配置 模板名称 [格式=md] [路径=/path/to/output]", None
            template_name = parts[1]
            output_format = None
            output_path = None
            for p in parts[2:]:
                if p.startswith("格式="):
                    output_format = p.split("=")[1]
                elif p.startswith("路径="):
                    output_path = p.split("=")[1]
            return self._handle_configure_template(session_id, template_name, output_format, output_path)

        elif command == "生成" or command == "gen":
            if len(parts) < 2:
                return False, "请指定模板名称：@报表 生成 模板名称", None
            return self._handle_generate(session_id, parts[1], chat_window)

        elif command == "录入" or command == "input":
            if len(parts) < 2:
                return False, "请提供数据：@报表 录入 字段1=值1,字段2=值2", None
            return self._handle_manual_input(session_id, " ".join(parts[1:]))

        elif command == "确认" or command == "confirm":
            # 处理快捷生成的确认
            state = self._get_state(session_id)
            if state.get('pending_action') == 'quick_generate_confirm':
                choice = parts[1] if len(parts) > 1 else ''
                return self._handle_confirm(choice, session_id, chat_window)
            else:
                return False, "⚠️ 没有待处理的生成请求", None

        else:
            # ✅ 检查是否为 "模板名 数据" 格式（快捷生成）
            templates = self.template_manager.list_templates()
            matched_template = None
            for t in templates:
                if t["name"] == command:
                    matched_template = t
                    break

            if matched_template and len(parts) >= 2:
                # 格式：@报表 模板名 数据
                data_str = " ".join(parts[1:])
                return self._handle_quick_generate(session_id, command, data_str, chat_window)
            elif matched_template:
                # 格式：@报表 模板名（无数据，进入选择状态）
                return self._handle_template_selected(session_id, command, chat_window)
            else:
                return self._show_help(session_id)

    # =========================================================
    # 帮助信息
    # =========================================================

    def _show_help(self, session_id):
        """显示帮助信息"""
        lines = [
            "📊 **报表生成助手**",
            "",
            "**命令列表：**",
            "  `@报表 列表`                    查看所有模板",
            "  `@报表 上传模板 /path/to/模板.xlsx`  上传新模板",
            "  `@报表 上传模板 模板.xlsx 格式=md`  上传并指定输出格式",
            "  `@报表 配置 模板名 格式=md 路径=~/output`  修改模板配置",
            "  `@报表 删除模板 模板名`          删除模板",
            "  `@报表 上传数据 /path/to/数据.xlsx`  上传数据（需先选择模板）",
            "  `@报表 录入 字段1=值1,字段2=值2`  手工录入数据",
            "  `@报表 生成 模板名`              生成报表",
            "  `@报表 模板名 数据`              快捷一键生成",
            "  `@报表 确认 1/2/3`              快捷生成确认",
            "",
            "**快捷方式：**",
            "  `@报表 模板名`                  选择并进入该模板",
            "",
            "**输出格式：** xlsx / md / json / csv",
        ]
        return True, "\n".join(lines), None

    # =========================================================
    # 模板管理
    # =========================================================

    def _handle_upload_template(self, session_id, file_path, output_format="md", output_path=None):
        """上传模板"""
        file_path = normalize_path(file_path)

        if not os.path.exists(file_path):
            return False, f"⚠️ 文件不存在：{file_path}", None

        if not file_path.endswith(('.xlsx', '.xls')):
            return False, "⚠️ 请上传 .xlsx 或 .xls 格式的 Excel 文件", None

        try:
            template_info = self.template_manager.parse_template(file_path)
        except Exception as e:
            return False, f"⚠️ 模板解析失败：{str(e)}", None

        base_name = os.path.splitext(os.path.basename(file_path))[0]
        template_id = self.template_manager.add_template(
            file_path,
            base_name,
            output_format=output_format,
            output_path=output_path
        )

        state = self._get_state(session_id)
        state['current_template_id'] = template_id
        state['current_template_name'] = base_name
        state['state'] = self.STATE_WAIT_DATA_UPLOAD

        lines = [
            f"✅ 模板已上传：**{base_name}**",
            "",
            "📋 **识别的输入字段：**",
        ]
        for field in template_info.get('input_fields', []):
            lines.append(f"  - {field['name']} ({field.get('type', 'text')})")

        if template_info.get('output_fields'):
            lines.append("")
            lines.append("📤 **输出字段：**")
            for field in template_info['output_fields']:
                lines.append(f"  - {field}")

        lines.append("")
        lines.append("📝 **下一步操作：**")
        lines.append(f"  1. 上传数据：`@报表 上传数据 /path/to/数据.xlsx`")
        lines.append(f"  2. 或录入数据：`@报表 录入 字段1=值1,字段2=值2`")
        lines.append(f"  3. 或修改配置：`@报表 配置 {base_name} 格式=md`")
        lines.append(f"  4. 生成报表：`@报表 生成 {base_name}`")
        lines.append(f"  5. 快捷生成：`@报表 {base_name} 数据`")

        return True, "\n".join(lines), None

    def _handle_delete_template(self, session_id, template_name):
        """删除模板"""
        if self.template_manager.delete_template(template_name):
            return True, f"✅ 已删除模板：{template_name}", None
        else:
            return False, f"⚠️ 未找到模板：{template_name}", None

    def _handle_list_templates(self, session_id):
        """列出所有模板"""
        templates = self.template_manager.list_templates()
        print(f"[DEBUG] list_templates 返回: {len(templates)} 个模板")
        for t in templates:
            print(f"[DEBUG]   - {t.get('name')}")

        if not templates:
            return True, "📋 暂无模板，请先上传：`@报表 上传模板 /path/to/模板.xlsx`", None

        lines = ["📋 **已保存的模板：**", ""]
        for i, t in enumerate(templates, 1):
            lines.append(f"**{i}. {t['name']}**")
            input_names = [f['name'] for f in t.get('input_fields', [])]
            lines.append(f"  - 输入字段：{', '.join(input_names) if input_names else '（未识别）'}")
            lines.append(f"  - 输出格式：{t.get('output_format', 'md')}")
            lines.append(f"  - 输出路径：{t.get('output_path', '默认')}")
            lines.append("")
        lines.append("💡 使用：`@报表 生成 模板名` 或 `@报表 模板名 数据`")
        return True, "\n".join(lines), None

    def _handle_configure_template(self, session_id, template_name, output_format=None, output_path=None):
        """配置模板"""
        if not self.template_manager.template_exists(template_name):
            return False, f"⚠️ 未找到模板：{template_name}", None

        updates = {}
        if output_format:
            updates['output_format'] = output_format
        if output_path:
            updates['output_path'] = normalize_path(output_path)

        if not updates:
            info = self.template_manager.get_template_info(template_name)
            lines = [
                f"📋 **模板配置：{template_name}**",
                f"  - 输出格式：{info.get('output_format', 'md')}",
                f"  - 输出路径：{info.get('output_path', '默认')}",
                "",
                "💡 修改配置：`@报表 配置 模板名 格式=md 路径=/path/to/output`",
            ]
            return True, "\n".join(lines), None

        self.template_manager.update_template(template_name, updates)
        return True, f"✅ 已更新模板配置：{template_name}", None

    # =========================================================
    # 模板选择 + 数据上传
    # =========================================================

    def _handle_template_selected(self, session_id, template_name, chat_window):
        """用户选择了模板（快捷方式）"""
        if not self.template_manager.template_exists(template_name):
            return False, f"⚠️ 未找到模板：{template_name}，请先上传", None

        state = self._get_state(session_id)
        state['current_template_name'] = template_name
        state['state'] = self.STATE_WAIT_DATA_UPLOAD

        info = self.template_manager.get_template_info(template_name)

        lines = [
            f"✅ 已选择模板：**{template_name}**",
            "",
            "📋 **需要录入的字段：**",
        ]
        for field in info.get('input_fields', []):
            lines.append(f"  - {field['name']} ({field.get('type', 'text')})")

        lines.append("")
        lines.append("📝 **下一步操作：**")
        lines.append(f"  1. 上传数据文件：`@报表 上传数据 /path/to/数据.xlsx`")
        lines.append(f"  2. 或录入数据：`@报表 录入 字段1=值1,字段2=值2`")
        lines.append(f"  3. 或配置模板：`@报表 配置 {template_name}`")
        lines.append(f"  4. 生成报表：`@报表 生成 {template_name}`")
        lines.append(f"  5. 快捷生成：`@报表 {template_name} 数据`")

        return True, "\n".join(lines), None

    def _handle_upload_data(self, session_id, file_path):
        """上传数据文件"""
        file_path = normalize_path(file_path)

        if not os.path.exists(file_path):
            return False, f"⚠️ 文件不存在：{file_path}", None

        state = self._get_state(session_id)
        template_name = state.get('current_template_name')
        if not template_name:
            return False, "⚠️ 请先选择模板：`@报表 模板名` 或 `@报表 生成 模板名`", None

        info = self.template_manager.get_template_info(template_name)
        if not info:
            return False, f"⚠️ 模板不存在：{template_name}", None

        try:
            df = self.data_loader.load_data_file(file_path)
        except Exception as e:
            return False, f"⚠️ 数据加载失败：{str(e)}", None

        expected_fields = [f['name'] for f in info.get('input_fields', [])]
        valid, errors = self.data_loader.validate_fields(df, expected_fields)

        if not valid:
            lines = ["⚠️ **字段不匹配：**"]
            for err in errors:
                lines.append(f"  - {err}")
            lines.append("")
            lines.append(f"期望字段：{', '.join(expected_fields)}")
            return False, "\n".join(lines), None

        self.data_loader.save_data(
            df,
            self.data_dir,
            template_name,
            get_timestamp()
        )

        state['data_file'] = file_path
        state['state'] = self.STATE_WAIT_CONFIRM

        preview = self.data_loader.preview_data(df)

        lines = [
            f"✅ 已加载数据：{len(df)} 条记录",
            "",
            "📊 **数据预览：**",
            preview,
            "",
            "确认无误后生成：`@报表 生成 " + template_name + "`",
        ]
        return True, "\n".join(lines), None

    # =========================================================
    # 快捷一键生成
    # =========================================================

    def _handle_quick_generate(self, session_id, template_name, data_str, chat_window):
        """快捷生成：一步完成数据录入和生成"""
        import pandas as pd

        info = self.template_manager.get_template_info(template_name)
        if not info:
            return False, f"⚠️ 模板不存在：{template_name}", None

        records = self._parse_manual_data(data_str, info.get('input_fields', []))
        if records is None:
            return False, "⚠️ 数据格式错误，请使用：字段1=值1,字段2=值2", None

        if not records:
            return False, "⚠️ 未解析到有效数据", None

        df = pd.DataFrame(records)

        state = self._get_state(session_id)
        timestamp = get_timestamp()
        data_path = self.data_loader.save_data(df, self.data_dir, template_name, timestamp)
        state['data_file'] = data_path
        state['current_template_name'] = template_name
        state['state'] = self.STATE_WAIT_CONFIRM

        preview = self.data_loader.preview_data(df)

        lines = [
            f"📊 识别到模板「**{template_name}**」",
            "",
            "📋 **数据预览：**",
            preview,
            "",
            "💡 **请选择：**",
            "  1. ✅ 确认生成报表",
            "  2. 📝 继续录入数据",
            "  3. ❌ 取消",
            "",
            "请输入数字 1、2 或 3"
        ]

        state['pending_action'] = 'quick_generate_confirm'
        state['pending_data'] = {
            'df': df,
            'preview': preview,
            'data_path': data_path
        }

        # ✅ 注册为活跃技能
        if hasattr(chat_window, 'agent_dispatcher'):
            chat_window.agent_dispatcher.register_active_skill(session_id, self)
            print(f"[DEBUG] ExcelReportSkill 已注册为活跃技能, session_id={session_id}")
        else:
            print(f"[DEBUG] chat_window 没有 agent_dispatcher 属性")

        return True, "\n".join(lines), None

    # =========================================================
    # 手工录入数据
    # =========================================================

    def _handle_manual_input(self, session_id, data_str):
        """处理手工录入数据"""
        state = self._get_state(session_id)
        template_name = state.get('current_template_name')
        if not template_name:
            return False, "⚠️ 请先选择模板：`@报表 模板名`", None

        info = self.template_manager.get_template_info(template_name)
        if not info:
            return False, f"⚠️ 模板不存在：{template_name}", None

        records = self._parse_manual_data(data_str, info.get('input_fields', []))
        if records is None:
            return False, "⚠️ 数据格式错误，请使用：字段1=值1,字段2=值2", None

        if not records:
            return False, "⚠️ 未解析到有效数据", None

        import pandas as pd
        df = pd.DataFrame(records)

        timestamp = get_timestamp()
        data_path = self.data_loader.save_data(df, self.data_dir, template_name, timestamp)

        state['data_file'] = data_path
        state['state'] = self.STATE_WAIT_CONFIRM

        preview = self.data_loader.preview_data(df)

        lines = [
            f"✅ 已录入 {len(df)} 条记录",
            "",
            "📊 **数据预览：**",
            preview,
            "",
            "确认无误后生成：`@报表 生成 " + template_name + "`",
        ]
        return True, "\n".join(lines), None

    def _parse_manual_data(self, data_str, input_fields):
        """解析手工录入的数据"""
        field_names = [f['name'] for f in input_fields]
        data_str = data_str.strip()

        if not data_str:
            return None

        records = []

        # 方式1: key=value,key2=value2 格式
        if '=' in data_str and ',' in data_str:
            lines = data_str.split(';') if ';' in data_str else [data_str]
            for line in lines:
                record = {}
                items = line.split(',')
                for item in items:
                    if '=' in item:
                        key, value = item.split('=', 1)
                        record[key.strip()] = value.strip()
                if record:
                    records.append(record)
            if records:
                return records

        # 方式2: 单行 key=value 格式
        if '=' in data_str and ',' not in data_str:
            record = {}
            items = data_str.split(',')
            for item in items:
                if '=' in item:
                    key, value = item.split('=', 1)
                    record[key.strip()] = value.strip()
            if record:
                return [record]

        # 方式3: 值1,值2,值3 格式（按字段顺序）
        if ',' in data_str or ';' in data_str:
            separator = ';' if ';' in data_str else ','
            lines = data_str.split(separator)
            for line in lines:
                values = [v.strip() for v in line.split(',')]
                if values:
                    record = {}
                    for i, field in enumerate(field_names):
                        record[field] = values[i] if i < len(values) else ''
                    records.append(record)
            if records:
                return records

        return records if records else None

    # =========================================================
    # 生成报表
    # =========================================================

    def _handle_generate(self, session_id, template_name, chat_window):
        """生成报表（入口）"""
        # ✅ 直接从 TemplateManager 获取最新数据
        info = self.template_manager.get_template_info(template_name)
        if not info:
            return False, f"⚠️ 模板不存在：{template_name}，请先上传", None

        # ✅ 检查 Sheet 名称是否匹配
        file_path = info.get('file_path')
        if file_path and os.path.exists(file_path):
            try:
                from openpyxl import load_workbook
                wb = load_workbook(file_path, data_only=False)
                actual_sheet_names = set(wb.sheetnames)

                stored_sheets = set()
                for field in info.get('input_fields', []):
                    sheet = field.get('sheet', '')
                    if sheet:
                        stored_sheets.add(sheet)

                if stored_sheets and not stored_sheets.issubset(actual_sheet_names):
                    missing = stored_sheets - actual_sheet_names
                    return False, f"⚠️ 模板中的 Sheet 名称已变更（{', '.join(missing)} 不存在），请在模板配置窗口中点击「更新模板」后重试。", None
            except Exception as e:
                print(f"[INFO] 模板检查失败: {e}")

        state = self._get_state(session_id)
        data_file = state.get('data_file')
        if not data_file or not os.path.exists(data_file):
            return False, f"⚠️ 未找到数据文件，请先录入数据", None

        # ✅ 调用 _execute_generate 生成
        return self._execute_generate(session_id, template_name, chat_window)

    def _handle_confirm(self, text, session_id, chat_window):
        """处理快捷生成的确认"""
        state = self._get_state(session_id)

        # ✅ 检查是否有待处理的快捷生成请求
        if state.get('pending_action') == 'quick_generate_confirm':
            choice = text.strip()
            if choice == '1':
                # 确认生成
                template_name = state.get('current_template_name')
                if not template_name:
                    return False, "⚠️ 模板名称丢失，请重新选择模板", None
                # ✅ 清除活跃技能
                if hasattr(chat_window, 'agent_dispatcher'):
                    chat_window.agent_dispatcher.clear_active_skill(session_id)
                return self._execute_generate(session_id, template_name, chat_window)
            elif choice == '2':
                # 继续录入
                state['pending_action'] = None
                state['state'] = self.STATE_WAIT_DATA_UPLOAD
                # ✅ 清除活跃技能
                if hasattr(chat_window, 'agent_dispatcher'):
                    chat_window.agent_dispatcher.clear_active_skill(session_id)
                return True, "📝 请继续录入数据：`@报表 录入 字段1=值1,字段2=值2`\n录入完成后输入 `@报表 生成`", None
            elif choice == '3':
                # 取消
                self._clear_session(session_id)
                # ✅ 清除活跃技能
                if hasattr(chat_window, 'agent_dispatcher'):
                    chat_window.agent_dispatcher.clear_active_skill(session_id)
                return True, "✅ 已取消生成", None
            else:
                return False, "⚠️ 请输入 1、2 或 3", None

        # 没有待处理的请求
        return False, "⚠️ 没有待处理的生成请求", None

    def _execute_generate(self, session_id, template_name, chat_window):
        """执行生成（核心逻辑）"""
        # ✅ 重新获取最新信息（确保数据最新）
        info = self.template_manager.get_template_info(template_name)
        if not info:
            return False, f"⚠️ 模板不存在：{template_name}，请先上传", None

        print(f"[DEBUG] _execute_generate 使用的 input_fields: {info.get('input_fields', [])}")

        state = self._get_state(session_id)
        data_file = state.get('data_file')
        if not data_file or not os.path.exists(data_file):
            return False, f"⚠️ 未找到数据文件，请先录入数据", None

        try:
            df = self.data_loader.load_data_file(data_file)
        except Exception as e:
            return False, f"⚠️ 数据加载失败：{str(e)}", None

        output_format = info.get('output_format', 'md')
        output_path = info.get('output_path')
        if not output_path:
            output_path = self.default_output_dir

        output_path = normalize_path(output_path)
        os.makedirs(output_path, exist_ok=True)

        timestamp = get_timestamp()
        filename = f"{template_name}_{timestamp}.{self.renderer.get_extension(output_format)}"
        full_output_path = os.path.join(output_path, filename)

        try:
            wb = self.engine.load_template(info['file_path'])
            self.engine.write_data(wb, df, info.get('input_fields', []))
            self.engine.calculate(wb)

            if output_format == 'xlsx':
                output_file = self.renderer.render(wb, output_format, full_output_path, template_name=template_name)
            else:
                results = self.engine.read_output(wb, info.get('output_fields', []))
                output_file = self.renderer.render(results, output_format, full_output_path,
                                                   template_name=template_name)

        except Exception as e:
            import traceback
            traceback.print_exc()
            return False, f"⚠️ 生成失败：{str(e)}", None

        # ✅ 清除活跃技能
        if hasattr(chat_window, 'agent_dispatcher'):
            chat_window.agent_dispatcher.clear_active_skill(session_id)

        self._clear_session(session_id)

        if hasattr(chat_window, 'openFile_'):
            chat_window.openFile_(output_file)

        return True, f"✅ **报表已生成：**{output_file}\n（文件已自动打开）", None

    # =========================================================
    # 会话管理
    # =========================================================

    def _get_state(self, session_id):
        """获取会话状态"""
        if session_id not in self._sessions:
            self._sessions[session_id] = {
                'state': self.STATE_INIT,
                'current_template_id': None,
                'current_template_name': None,
                'data_file': None,
                'data': None,
                'pending_action': None,
                'pending_data': None
            }
        return self._sessions[session_id]

    def _clear_session(self, session_id):
        """清除会话"""
        if session_id in self._sessions:
            del self._sessions[session_id]