# agent_config_window.py
import AppKit
import Foundation
import objc
from config import load_config, save_config

class AgentConfigWindow(AppKit.NSWindow):
    def initWithAgentId_(self, agent_id):
        self.agent_id = agent_id
        self = objc.super(AgentConfigWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 600, 550),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.setTitle_("Agent 配置")
        self.setReleasedWhenClosed_(False)

        self.config = load_config()
        self.agents = self.config.get("agents", [])
        self.agent = next((a for a in self.agents if a.get("id") == agent_id), None)
        if not self.agent:
            return None

        self._buildUI()
        self.center()
        return self

    def _buildUI(self):
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 580, 530))
        content.setFlipped_(True)

        y = 10
        label_width = 120
        row_height = 25

        # Agent ID（只读）
        id_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
        id_label.setStringValue_("Agent ID:")
        id_label.setBezeled_(False); id_label.setDrawsBackground_(False); id_label.setEditable_(False)
        content.addSubview_(id_label)
        self.id_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 150, row_height))
        self.id_input.setStringValue_(self.agent.get("id", ""))
        self.id_input.setEditable_(False)
        content.addSubview_(self.id_input)
        y += 35

        # 名称
        name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
        name_label.setStringValue_("名称:")
        name_label.setBezeled_(False); name_label.setDrawsBackground_(False); name_label.setEditable_(False)
        content.addSubview_(name_label)
        self.name_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 200, row_height))
        self.name_input.setStringValue_(self.agent.get("name", ""))
        content.addSubview_(self.name_input)
        y += 35

        # 启用/禁用
        enabled_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
        enabled_label.setStringValue_("启用:")
        enabled_label.setBezeled_(False); enabled_label.setDrawsBackground_(False); enabled_label.setEditable_(False)
        content.addSubview_(enabled_label)
        self.enabled_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 80, row_height))
        self.enabled_btn.setButtonType_(AppKit.NSSwitchButton)
        self.enabled_btn.setTitle_("启用")
        self.enabled_btn.setState_(AppKit.NSControlStateValueOn if self.agent.get("enabled", True) else AppKit.NSControlStateValueOff)
        content.addSubview_(self.enabled_btn)
        y += 35

        # 描述
        desc_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
        desc_label.setStringValue_("描述:")
        desc_label.setBezeled_(False); desc_label.setDrawsBackground_(False); desc_label.setEditable_(False)
        content.addSubview_(desc_label)
        desc_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 400, 60))
        desc_scroll.setHasVerticalScroller_(True); desc_scroll.setBorderType_(AppKit.NSBezelBorder)
        self.desc_view = AppKit.NSTextView.alloc().initWithFrame_(desc_scroll.bounds())
        self.desc_view.setRichText_(False)
        self.desc_view.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        self.desc_view.setString_(self.agent.get("description", ""))
        desc_scroll.setDocumentView_(self.desc_view)
        content.addSubview_(desc_scroll)
        y += 70

        # 使用说明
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
        usage_text = self.agent.get("usage", "直接输入任意文本，与宠物闲聊。")
        self.usage_view.setString_(usage_text)
        usage_scroll.setDocumentView_(self.usage_view)
        content.addSubview_(usage_scroll)
        y += 70

        # 触发关键词（仅子Agent）
        if self.agent.get("type") == "specialist":
            kw_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
            kw_label.setStringValue_("触发关键词:")
            kw_label.setBezeled_(False); kw_label.setDrawsBackground_(False); kw_label.setEditable_(False)
            content.addSubview_(kw_label)
            self.kw_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 400, row_height))
            keywords = self.agent.get("trigger_keywords", [])
            self.kw_input.setStringValue_(", ".join(keywords))
            content.addSubview_(self.kw_input)
            y += 35

            # 可用工具
            tools_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
            tools_label.setStringValue_("可用工具:")
            tools_label.setBezeled_(False); tools_label.setDrawsBackground_(False); tools_label.setEditable_(False)
            content.addSubview_(tools_label)
            skills = self.config.get("skills", [])
            self.tool_checkboxes = []
            tool_y = y
            for skill in skills:
                skill_id = skill.get("type", "")
                if skill_id:
                    cb = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(130, tool_y, 200, 20))
                    cb.setButtonType_(AppKit.NSSwitchButton)
                    cb.setTitle_(skill_id)
                    selected_tools = self.agent.get("tools", [])
                    cb.setState_(AppKit.NSControlStateValueOn if skill_id in selected_tools else AppKit.NSControlStateValueOff)
                    cb.setRepresentedObject_(skill_id)
                    self.tool_checkboxes.append(cb)
                    content.addSubview_(cb)
                    tool_y += 25
            y = tool_y + 10

        # 最大回复字数（所有 Agent）
        tokens_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
        tokens_label.setStringValue_("最大回复字数:")
        tokens_label.setBezeled_(False); tokens_label.setDrawsBackground_(False); tokens_label.setEditable_(False)
        content.addSubview_(tokens_label)
        self.tokens_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 80, row_height))
        # 从 agent 配置读取，若无则留空（表示使用模型默认）
        val = self.agent.get("max_reply_tokens")
        self.tokens_input.setStringValue_(str(val) if val is not None else "")
        content.addSubview_(self.tokens_input)
        y += 35

        # 在 tokens_input 下方添加
        hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y , 300, 16))
        hint.setStringValue_("留空则使用模型默认值")
        hint.setBezeled_(False);
        hint.setDrawsBackground_(False);
        hint.setEditable_(False)
        hint.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        content.addSubview_(hint)
        y += 35

        # 阈值（仅主Agent）
        if self.agent.get("type") == "orchestrator":
            threshold_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
            threshold_label.setStringValue_("路由阈值:")
            threshold_label.setBezeled_(False); threshold_label.setDrawsBackground_(False); threshold_label.setEditable_(False)
            content.addSubview_(threshold_label)
            self.threshold_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 80, row_height))
            self.threshold_input.setStringValue_(str(self.agent.get("routing_threshold", 0.7)))
            content.addSubview_(self.threshold_input)
            y += 35

        # 指定模型
        model_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
        model_label.setStringValue_("指定模型:")
        model_label.setBezeled_(False); model_label.setDrawsBackground_(False); model_label.setEditable_(False)
        content.addSubview_(model_label)
        self.model_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(130, y-2, 200, 22))
        models = self.config.get("models", [])
        self.model_popup.addItemWithTitle_("使用默认")
        for m in models:
            self.model_popup.addItemWithTitle_(m.get("name", ""))
        current_model = self.agent.get("model", "default")
        if current_model == "default":
            self.model_popup.selectItemAtIndex_(0)
        else:
            for i, m in enumerate(models):
                if m.get("name") == current_model:
                    self.model_popup.selectItemAtIndex_(i+1)
                    break
        content.addSubview_(self.model_popup)
        y += 40

        # 保存按钮
        save_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(470, y, 90, 30))
        save_btn.setTitle_("保存")
        save_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save_btn.setTarget_(self)
        save_btn.setAction_("saveConfig:")
        content.addSubview_(save_btn)

        self.setContentView_(content)

    def saveConfig_(self, sender):
        self.agent["name"] = self.name_input.stringValue().strip()
        self.agent["enabled"] = (self.enabled_btn.state() == AppKit.NSControlStateValueOn)
        self.agent["description"] = self.desc_view.string().strip()
        self.agent["usage"] = self.usage_view.string().strip()

        # 保存最大回复字数
        tokens_str = self.tokens_input.stringValue().strip()
        if tokens_str.isdigit():
            self.agent["max_reply_tokens"] = int(tokens_str)
        else:
            # 如果输入非数字或为空，删除该字段以使用模型默认值
            self.agent.pop("max_reply_tokens", None)

        if self.agent.get("type") == "orchestrator":
            threshold_str = self.threshold_input.stringValue().strip()
            try:
                self.agent["routing_threshold"] = float(threshold_str)
            except ValueError:
                self.agent["routing_threshold"] = 0.7

        if self.agent.get("type") == "specialist":
            kw_str = self.kw_input.stringValue().strip()
            self.agent["trigger_keywords"] = [k.strip() for k in kw_str.split(",") if k.strip()]
            selected_tools = []
            for cb in self.tool_checkboxes:
                if cb.state() == AppKit.NSControlStateValueOn:
                    selected_tools.append(cb.representedObject())
            self.agent["tools"] = selected_tools

        selected_model_index = self.model_popup.indexOfSelectedItem()
        if selected_model_index == 0:
            self.agent["model"] = "default"
        else:
            models = self.config.get("models", [])
            if selected_model_index - 1 < len(models):
                self.agent["model"] = models[selected_model_index - 1].get("name", "default")

        for i, a in enumerate(self.agents):
            if a.get("id") == self.agent_id:
                self.agents[i] = self.agent
                break
        self.config["agents"] = self.agents
        save_config(self.config)
        self.close()

    def close(self):
        self.orderOut_(None)