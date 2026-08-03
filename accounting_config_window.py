# accounting_config_window.py
import os
import AppKit
import Foundation
import objc
from config import load_config, save_config

class AccountingConfigWindow(AppKit.NSWindow):
    def initWithSkillIndex_(self, skill_index):
        self.skill_index = skill_index
        self = objc.super(AccountingConfigWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 550, 720),   # 增加高度以适应使用说明
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.setTitle_("记账配置")
        self.setReleasedWhenClosed_(False)

        self.config = load_config()
        self.skills = self.config.get("skills", [])
        if 0 <= skill_index < len(self.skills):
            self.skill_config = self.skills[skill_index]
        else:
            # 新的默认值，使用您指定的分类
            self.skill_config = {
                "type": "accounting",
                "enabled": True,
                "trigger": "@记账",
                "mode": "hybrid",
                "prompt_template": "你是一个记账助手。今天是 {today}。分类列表：{categories}。从用户输入提取信息，输出 JSON：{\"date\":\"...\", \"type\":\"支出/收入\", \"category\":\"...\", \"subcategory\":\"...\", \"amount\":..., \"note\":\"...\"}",
                "target_file": "~/Documents/记账.md",
                "categories": {
                    "支出": {
                        "日常花费": ["胡强", "饮料", "文具", "餐饮", "超市", "交通", "大餐", "日用", "生活服务", "AI", "零食", "服饰", "玩具", "医疗", "娱乐"],
                        "特殊花费": ["车", "学校", "礼品", "医疗", "宠物", "水费", "电费", "宽带"]
                    },
                    "收入": {
                        "工作收入": ["工资", "奖金", "补贴"],
                        "投资收入": ["股票", "基金", "利息"],
                        "其他收入": ["红包", "退款", "兼职"]
                    }
                },
                "usage": "@记账 <日期> <支出/收入> <分类> <子分类> <金额> [备注]\n示例：@记账 2026-06-24 支出 日常花费 餐饮 50 午餐\nAI模式：@记账 今天午饭花了50元"
            }
        self._buildUI()
        self.center()
        return self

    def _buildUI(self):
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 530, 700))  # 增加高度
        content.setFlipped_(True)

        y = 10

        # 1. 触发词
        trig_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 80, 25))
        trig_label.setStringValue_("触发词:")
        trig_label.setBezeled_(False); trig_label.setDrawsBackground_(False); trig_label.setEditable_(False)
        content.addSubview_(trig_label)
        self.trigger_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(95, y, 200, 25))
        self.trigger_input.setStringValue_(self.skill_config.get("trigger", "@记账"))
        content.addSubview_(self.trigger_input)
        y += 35

        # 2. 启用状态
        enabled_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 80, 25))
        enabled_label.setStringValue_("启用:")
        enabled_label.setBezeled_(False); enabled_label.setDrawsBackground_(False); enabled_label.setEditable_(False)
        content.addSubview_(enabled_label)
        self.enabled_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(95, y, 80, 25))
        self.enabled_btn.setButtonType_(AppKit.NSSwitchButton)
        self.enabled_btn.setTitle_("启用")
        self.enabled_btn.setState_(AppKit.NSControlStateValueOn if self.skill_config.get("enabled", True) else AppKit.NSControlStateValueOff)
        content.addSubview_(self.enabled_btn)
        y += 35

        # 3. 执行模式
        mode_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 80, 25))
        mode_label.setStringValue_("执行模式:")
        mode_label.setBezeled_(False); mode_label.setDrawsBackground_(False); mode_label.setEditable_(False)
        content.addSubview_(mode_label)
        self.mode_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(95, y, 150, 25))
        self.mode_popup.addItemsWithTitles_(["规则解析", "AI 解析", "混合解析"])
        mode_map = {"rule_based": 0, "ai": 1, "hybrid": 2}
        current_mode = self.skill_config.get("mode", "hybrid")
        if current_mode in mode_map:
            self.mode_popup.selectItemAtIndex_(mode_map[current_mode])
        content.addSubview_(self.mode_popup)
        y += 40

        # 4. 目标文件路径（多行）
        path_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 100, 25))
        path_label.setStringValue_("目标文件路径:")
        path_label.setBezeled_(False); path_label.setDrawsBackground_(False); path_label.setEditable_(False)
        content.addSubview_(path_label)
        y += 30
        path_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 500, 60))
        path_scroll.setHasVerticalScroller_(False)
        path_scroll.setBorderType_(AppKit.NSBezelBorder)
        self.path_view = AppKit.NSTextView.alloc().initWithFrame_(path_scroll.bounds())
        self.path_view.setRichText_(False)
        self.path_view.setFont_(AppKit.NSFont.systemFontOfSize_(13))
        self.path_view.setString_(self.skill_config.get("target_file", ""))
        path_scroll.setDocumentView_(self.path_view)
        content.addSubview_(path_scroll)
        y += 70

        # 5. Prompt 编辑区
        prompt_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 400, 20))
        prompt_label.setStringValue_("AI Prompt 模板（可用占位符：{today}、{categories}）")
        prompt_label.setBezeled_(False); prompt_label.setDrawsBackground_(False); prompt_label.setEditable_(False)
        prompt_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        content.addSubview_(prompt_label)
        y += 25
        prompt_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 500, 75))
        prompt_scroll.setHasVerticalScroller_(True)
        prompt_scroll.setBorderType_(AppKit.NSBezelBorder)
        self.prompt_view = AppKit.NSTextView.alloc().initWithFrame_(prompt_scroll.bounds())
        self.prompt_view.setRichText_(False)
        self.prompt_view.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        self.prompt_view.setString_(self.skill_config.get("prompt_template", ""))
        prompt_scroll.setDocumentView_(self.prompt_view)
        content.addSubview_(prompt_scroll)
        y += 85

        # 6. 支出分类编辑
        exp_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 200, 20))
        exp_label.setStringValue_("支出分类（每行：分类: 子分类1, 子分类2）")
        exp_label.setBezeled_(False); exp_label.setDrawsBackground_(False); exp_label.setEditable_(False)
        exp_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        content.addSubview_(exp_label)
        y += 25
        exp_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 500, 55))
        exp_scroll.setHasVerticalScroller_(True)
        exp_scroll.setBorderType_(AppKit.NSBezelBorder)
        self.exp_text = AppKit.NSTextView.alloc().initWithFrame_(exp_scroll.bounds())
        self.exp_text.setRichText_(False)
        self.exp_text.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        lines = []
        for cat, subs in self.skill_config.get("categories", {}).get("支出", {}).items():
            lines.append(f"{cat}: {', '.join(subs)}")
        self.exp_text.setString_("\n".join(lines))
        exp_scroll.setDocumentView_(self.exp_text)
        content.addSubview_(exp_scroll)
        y += 65

        # 7. 收入分类编辑
        inc_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 200, 20))
        inc_label.setStringValue_("收入分类（每行：分类: 子分类1, 子分类2）")
        inc_label.setBezeled_(False); inc_label.setDrawsBackground_(False); inc_label.setEditable_(False)
        inc_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        content.addSubview_(inc_label)
        y += 25
        inc_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 500, 55))
        inc_scroll.setHasVerticalScroller_(True)
        inc_scroll.setBorderType_(AppKit.NSBezelBorder)
        self.inc_text = AppKit.NSTextView.alloc().initWithFrame_(inc_scroll.bounds())
        self.inc_text.setRichText_(False)
        self.inc_text.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        lines = []
        for cat, subs in self.skill_config.get("categories", {}).get("收入", {}).items():
            lines.append(f"{cat}: {', '.join(subs)}")
        self.inc_text.setString_("\n".join(lines))
        inc_scroll.setDocumentView_(self.inc_text)
        content.addSubview_(inc_scroll)
        y += 65

        # 8. 使用说明编辑区
        usage_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 100, 20))
        usage_label.setStringValue_("使用说明:")
        usage_label.setBezeled_(False); usage_label.setDrawsBackground_(False); usage_label.setEditable_(False)
        usage_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        content.addSubview_(usage_label)
        y += 25
        usage_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 500, 60))
        usage_scroll.setHasVerticalScroller_(True)
        usage_scroll.setBorderType_(AppKit.NSBezelBorder)
        self.usage_view = AppKit.NSTextView.alloc().initWithFrame_(usage_scroll.bounds())
        self.usage_view.setRichText_(False)
        self.usage_view.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        usage_text = self.skill_config.get("usage", "@记账 <日期> <支出/收入> <分类> <子分类> <金额> [备注]\n示例：@记账 2026-06-24 支出 日常花费 餐饮 50 午餐\nAI模式：@记账 今天午饭花了50元")
        self.usage_view.setString_(usage_text)
        usage_scroll.setDocumentView_(self.usage_view)
        content.addSubview_(usage_scroll)
        y += 70

        # 9. 保存按钮
        save_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(420, y, 100, 30))
        save_btn.setTitle_("保存")
        save_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save_btn.setTarget_(self)
        save_btn.setAction_("saveConfig:")
        content.addSubview_(save_btn)

        self.setContentView_(content)

    def _parse_category_text(self, text_content):
        """增强版分类解析：支持中文逗号，去除不可见字符，过滤空值"""
        result = {}
        for line in text_content.splitlines():
            line = line.strip()
            if not line or ":" not in line:
                continue
            # 以英文冒号分割
            cat, subs_str = line.split(":", 1)
            cat = cat.strip()
            if not cat:
                continue
            # 先按英文逗号分割，若结果很少再尝试中文逗号
            subs = [s.strip() for s in subs_str.split(",") if s.strip()]
            # 如果拆分出来的子分类只有一个且包含中文逗号，则按中文逗号再拆分
            if len(subs) == 1 and "，" in subs[0]:
                subs = [s.strip() for s in subs[0].split("，") if s.strip()]
            # 过滤掉空字符串和纯空格
            subs = [s for s in subs if s]
            if subs:
                result[cat] = subs
        return result

    def saveConfig_(self, sender):
        trigger = self.trigger_input.stringValue().strip()
        enabled = (self.enabled_btn.state() == AppKit.NSControlStateValueOn)
        selected_title = self.mode_popup.titleOfSelectedItem()
        mode_map = {"规则解析": "rule_based", "AI 解析": "ai", "混合解析": "hybrid"}
        mode = mode_map.get(selected_title, "hybrid")

        target_file = self.path_view.string().strip()
        prompt_template = self.prompt_view.string().strip()

        # 解析支出分类
        expense_cats = {}
        for line in self.exp_text.string().splitlines():
            line = line.strip()
            if not line or ":" not in line:
                continue
            cat, subs = line.split(":", 1)
            cat = cat.strip()
            sub_list = [s.strip() for s in subs.split(",") if s.strip()]
            if cat and sub_list:
                expense_cats[cat] = sub_list
        if not expense_cats:
            expense_cats = {
                "日常花费": ["胡强", "饮料", "文具", "餐饮", "超市", "交通", "大餐", "日用", "生活服务", "AI", "零食", "服饰", "玩具", "医疗", "娱乐"],
                "特殊花费": ["车", "学校", "礼品", "医疗", "宠物", "水费", "电费", "宽带"]
            }

        # 解析收入分类
        income_cats = {}
        for line in self.inc_text.string().splitlines():
            line = line.strip()
            if not line or ":" not in line:
                continue
            cat, subs = line.split(":", 1)
            cat = cat.strip()
            sub_list = [s.strip() for s in subs.split(",") if s.strip()]
            if cat and sub_list:
                income_cats[cat] = sub_list
        if not income_cats:
            income_cats = {
                "工作收入": ["工资", "奖金", "补贴"],
                "投资收入": ["股票", "基金", "利息"],
                "其他收入": ["红包", "退款", "兼职"]
            }

        if not trigger:
            self.showAlert_("触发词不能为空")
            return
        if not target_file:
            self.showAlert_("目标文件路径不能为空")
            return

        self.skill_config["trigger"] = trigger
        self.skill_config["enabled"] = enabled
        self.skill_config["mode"] = mode
        self.skill_config["prompt_template"] = prompt_template
        self.skill_config["target_file"] = target_file
        self.skill_config["categories"] = {
            "支出": expense_cats,
            "收入": income_cats
        }
        self.skill_config["usage"] = self.usage_view.string().strip()

        config = load_config()
        skills = config.get("skills", [])
        if 0 <= self.skill_index < len(skills):
            skills[self.skill_index] = self.skill_config
        else:
            skills.append(self.skill_config)
        config["skills"] = skills
        save_config(config)
        self.close()

    def showAlert_(self, message):
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(message)
        alert.addButtonWithTitle_("确定")
        alert.runModal()