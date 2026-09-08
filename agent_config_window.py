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

        # 顶部「概念速查」说明区（与 Web 版速查卡同步文案；忘了区别时回看）
        is_spec = (self.agent.get("type") == "specialist")
        def _cheat(text, yy, hh, bold=False):
            f = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(12, yy, 558, hh))
            f.setStringValue_(text)
            f.setBezeled_(False); f.setDrawsBackground_(False); f.setEditable_(False)
            f.setFont_(AppKit.NSFont.systemFontOfSize_(11 if bold else 10))
            f.setTextColor_(AppKit.NSColor.controlAccentColor() if bold else AppKit.NSColor.secondaryLabelColor())
            if hasattr(f, "cell") and f.cell() is not None:
                f.cell().setWraps_(True)
            content.addSubview_(f)
            return f

        _cheat("概念速查 · 忘了区别时看一眼", y, 16, bold=True); y += 18
        _cheat("本地技能 vs API 工具：两套独立通道、可同时勾选。「可用技能」由对话层调度本地能力（如记账/查金价）；"
               "「API 工具」由模型在对话中自主调用（气泡会显示工具卡片）。", y, 30); y += 32
        if is_spec:
            _cheat("触发关键词 vs 聊天快捷入口：本页关键词是文本路由（消息自然提到即自动转交本 Agent）；"
                   "聊天框上方的按钮入口在「快捷入口」页配置，两套并存、各管各的。", y, 30); y += 32
        _cheat("生效时机：点「保存」即写入配置；正在进行的对话仍按旧配置走，下一次新对话（或重启应用）按新配置运行。",
               y, 30); y += 32
        sep = AppKit.NSBox.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 558, 1))
        sep.setBoxType_(AppKit.NSBoxSeparator)
        content.addSubview_(sep)
        y += 16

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
            y += 22
            # 提示：自然语言路由 + 与「聊天快捷入口」是两套机制（避免与按钮触发混淆）
            kw_hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 440, 32))
            kw_hint.setStringValue_("用户消息自然包含任一关键词时直接路由到本 Agent（无需点按钮）；"
                                    "这是文本路由，与「聊天快捷入口」页的按钮触发是两套独立机制。")
            kw_hint.setBezeled_(False); kw_hint.setDrawsBackground_(False); kw_hint.setEditable_(False)
            kw_hint.setFont_(AppKit.NSFont.systemFontOfSize_(10))
            kw_hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
            kw_hint.cell().setWraps_(True) if hasattr(kw_hint, "cell") and kw_hint.cell() is not None else None
            content.addSubview_(kw_hint)
            y += 24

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

        # API 工具（agent.api_tools）：模型通过 tool_calls 调用的工具。与上方「可用工具」(技能) 是两套体系。
        api_tool_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
        api_tool_label.setStringValue_("API 工具:")
        api_tool_label.setBezeled_(False); api_tool_label.setDrawsBackground_(False); api_tool_label.setEditable_(False)
        content.addSubview_(api_tool_label)
        try:
            from api_tool_registry import REGISTRY
            cfg_tools = list((self.config.get("api_tools") or {}).get("tools") or {})
            all_tools = sorted(set(list(REGISTRY.keys()) + cfg_tools))
        except Exception:
            all_tools = []
        self.api_tool_checkboxes = []
        at_y = y
        for tname in all_tools:
            cb = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(130, at_y, 320, 20))
            cb.setButtonType_(AppKit.NSSwitchButton)
            cb.setTitle_(tname)
            cb.setState_(AppKit.NSControlStateValueOn if tname in (self.agent.get("api_tools") or []) else AppKit.NSControlStateValueOff)
            cb.setRepresentedObject_(tname)
            self.api_tool_checkboxes.append(cb)
            content.addSubview_(cb)
            at_y += 25
        y = at_y + 10
        api_hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 420, 16))
        api_hint.setStringValue_("模型在对话中可自主调用（气泡会显示工具卡片）；工具的创建/编辑在「AI Tool 工具编辑器」完成")
        api_hint.setBezeled_(False); api_hint.setDrawsBackground_(False); api_hint.setEditable_(False)
        api_hint.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        api_hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        content.addSubview_(api_hint)
        y += 20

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
        hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y , 420, 16))
        hint.setStringValue_("回复正文的最大长度上限（开启思考时先给思考留额度）；留空 = 模型默认")
        hint.setBezeled_(False);
        hint.setDrawsBackground_(False);
        hint.setEditable_(False)
        hint.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        content.addSubview_(hint)
        y += 35

        # 记账分批行数（仅记账 Agent 有效：Step2 文本→JSON 每批处理的账目行数）
        if self.agent.get("id") == "accounting":
            batch_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
            batch_label.setStringValue_("分批行数:")
            batch_label.setBezeled_(False); batch_label.setDrawsBackground_(False); batch_label.setEditable_(False)
            content.addSubview_(batch_label)
            self.batch_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 80, row_height))
            bval = self.agent.get("accounting_batch_size")
            self.batch_input.setStringValue_(str(bval) if bval is not None else "")
            self.batch_input.setPlaceholderString_("8")
            content.addSubview_(self.batch_input)
            y += 35
            batch_hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 430, 16))
            batch_hint.setStringValue_("记账每批处理的账目行数，须与「最大回复字数」配套（2000→8 / 3000→16 / 4000→24）")
            batch_hint.setBezeled_(False); batch_hint.setDrawsBackground_(False); batch_hint.setEditable_(False)
            batch_hint.setFont_(AppKit.NSFont.systemFontOfSize_(10))
            batch_hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
            content.addSubview_(batch_hint)
            y += 35

        # 思考模式（推理模型开关）
        reasoning_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
        reasoning_label.setStringValue_("思考模式:")
        reasoning_label.setBezeled_(False); reasoning_label.setDrawsBackground_(False); reasoning_label.setEditable_(False)
        content.addSubview_(reasoning_label)
        self.reasoning_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 220, row_height))
        self.reasoning_btn.setButtonType_(AppKit.NSSwitchButton)
        self.reasoning_btn.setTitle_("启用思考（推理模型）")
        self.reasoning_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        self.reasoning_btn.setState_(
            AppKit.NSControlStateValueOn if self.agent.get("is_reasoning", False) else AppKit.NSControlStateValueOff)
        self.reasoning_btn.setTarget_(self)
        self.reasoning_btn.setAction_("toggleReasoning:")
        content.addSubview_(self.reasoning_btn)
        y += 35

        # 思考强度
        effort_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
        effort_label.setStringValue_("思考强度:")
        effort_label.setBezeled_(False); effort_label.setDrawsBackground_(False); effort_label.setEditable_(False)
        content.addSubview_(effort_label)
        self.effort_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(130, y-2, 160, 22))
        efforts = [("低", "low"), ("中", "medium"), ("高", "high"), ("最高", "max")]
        for title, val in efforts:
            self.effort_popup.addItemWithTitle_(title)
        cur_effort = self.agent.get("reasoning_effort", "high")
        effort_idx = 2
        for i, (_, v) in enumerate(efforts):
            if v == cur_effort:
                effort_idx = i
                break
        self.effort_popup.selectItemAtIndex_(effort_idx)
        self.effort_popup.setEnabled_(self.agent.get("is_reasoning", False))
        content.addSubview_(self.effort_popup)
        effort_hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(300, y-1, 280, 16))
        effort_hint.setStringValue_("让模型作答前先想一遍：更准但更慢更贵")
        effort_hint.setBezeled_(False); effort_hint.setDrawsBackground_(False); effort_hint.setEditable_(False)
        effort_hint.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        effort_hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        content.addSubview_(effort_hint)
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
            th_hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(220, y-1, 360, 16))
            th_hint.setStringValue_("消息意图与某子 Agent 的匹配度达到此值才转交（0~1，越大越难转交）")
            th_hint.setBezeled_(False); th_hint.setDrawsBackground_(False); th_hint.setEditable_(False)
            th_hint.setFont_(AppKit.NSFont.systemFontOfSize_(10))
            th_hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
            content.addSubview_(th_hint)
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
        y += 32

        # 支持视觉（allow_vision）
        # 开启：用户上传图片时自动切换到视觉模型处理；
        # 关闭：忽略图片、仅按文字理解，并在回复中提示用户。
        self.vision_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 330, 22))
        self.vision_btn.setButtonType_(AppKit.NSSwitchButton)
        self.vision_btn.setTitle_("支持视觉（带图时自动调用视觉模型）")
        self.vision_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        self.vision_btn.setState_(
            AppKit.NSControlStateValueOn if self.agent.get("allow_vision", True) else AppKit.NSControlStateValueOff)
        self.vision_btn.setToolTip_(
            "开启后，用户上传图片时会自动切换到视觉模型处理；\n"
            "关闭则忽略图片、仅按文字理解，并在回复中提示。")
        content.addSubview_(self.vision_btn)
        self.vision_btn.setTarget_(self)
        self.vision_btn.setAction_("toggleVision:")
        y += 40

        # ---------- 逐 Agent 视觉图片压缩覆盖（与全局「视觉模型图片」卡片一致的 4 项） ----------
        # 仅当「支持视觉」开启时可编辑；留空 = 使用全局默认，填入即作为该 Agent 的覆盖值，
        # 存于 agent.vision_image_compression（只存被覆盖的键，缺省即回退全局）。
        g_comp = self.config.get("image_compression", {}) or {}
        g_max_dim = g_comp.get("max_dimension", 2048)
        g_max_bytes = g_comp.get("max_bytes", 5 * 1024 * 1024)
        g_mb = round(g_max_bytes / (1024.0 * 1024.0), 2)
        g_quality = g_comp.get("jpeg_quality", 80)
        g_max_images = self.config.get("max_images_per_message", 5)
        agent_vc = self.agent.get("vision_image_compression", {}) or {}

        self.vision_comp_controls = []
        vc_label_w = 130
        vc_field_x = 160
        vc_field_w = 130
        vc_row_h = 54

        vc_title = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 480, 22))
        vc_title.setStringValue_("视觉图片压缩（覆盖默认值，留空=全局默认）")
        vc_title.setBezeled_(False); vc_title.setDrawsBackground_(False); vc_title.setEditable_(False)
        vc_title.setFont_(AppKit.NSFont.boldSystemFontOfSize_(12))
        content.addSubview_(vc_title)
        self.vision_comp_controls.append(vc_title)
        y += 26

        vc_items = [
            ("max_dimension", "最大边长（像素）", g_max_dim,
             "64–8192，越小越省 token（默认 %s）" % g_max_dim),
            ("max_bytes", "超限提示体积（MB）", "%.2f" % g_mb,
             "仅提示不影响发送（默认 %s MB）" % g_mb),
            ("jpeg_quality", "压缩质量（1-100）", g_quality,
             "越高越清晰体积越大（默认 %s）" % g_quality),
            ("max_images_per_message", "单次最多图片数", g_max_images,
             "一次发送最多图片数（默认 %s）" % g_max_images),
        ]
        self.vision_comp_fields = {}
        for key, label, gval, hint_text in vc_items:
            cur = agent_vc.get(key)
            if key == "max_bytes" and cur is not None:
                cur_str = "%.2f" % round(cur / (1024.0 * 1024.0), 2)
            else:
                cur_str = "" if cur is None else str(cur)
            lbl = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, vc_label_w, 20))
            lbl.setStringValue_(label)
            lbl.setBezeled_(False); lbl.setDrawsBackground_(False); lbl.setEditable_(False)
            lbl.setFont_(AppKit.NSFont.systemFontOfSize_(11))
            content.addSubview_(lbl)
            self.vision_comp_controls.append(lbl)

            field = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(vc_field_x, y, vc_field_w, 22))
            if cur_str:
                field.setStringValue_(cur_str)
            else:
                field.setPlaceholderString_(str(gval))
            field.setBezeled_(True); field.setDrawsBackground_(True); field.setEditable_(True)
            content.addSubview_(field)
            self.vision_comp_controls.append(field)
            self.vision_comp_fields[key] = field

            hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y + 24, 480, 16))
            hint.setStringValue_(hint_text)
            hint.setBezeled_(False); hint.setDrawsBackground_(False); hint.setEditable_(False)
            hint.setFont_(AppKit.NSFont.systemFontOfSize_(10))
            hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
            content.addSubview_(hint)
            self.vision_comp_controls.append(hint)
            y += vc_row_h

        # 初始启停：仅当「支持视觉」开启时该区可编辑
        self._set_vision_comp_enabled(self.agent.get("allow_vision", True))

        # ---------- 历史上下文窗口（API-Tool 调用时截断历史） ----------
        # 两选一改用 NSRadioButton（buttonType=NSRadioButton），两组互斥由 toggleHW_ 实现，
        # 比 NSPopUpButton 更直观：两个选项同时可见，所选即所得。
        hw_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
        hw_label.setStringValue_("历史截断方式:")
        hw_label.setBezeled_(False); hw_label.setDrawsBackground_(False); hw_label.setEditable_(False)
        content.addSubview_(hw_label)
        cur_hw = self.agent.get("history_window", {}) or {}
        cur_mode = cur_hw.get("mode", "messages")
        # 标题（messages / tokens 并列）
        self.hw_msg_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(130, y-2, 90, 22))
        self.hw_msg_btn.setButtonType_(AppKit.NSRadioButton)
        self.hw_msg_btn.setTitle_("按条数（最近 N 条）")
        self.hw_msg_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        self.hw_msg_btn.setState_(AppKit.NSControlStateValueOn if cur_mode == "messages" else AppKit.NSControlStateValueOff)
        self.hw_msg_btn.setTarget_(self); self.hw_msg_btn.setAction_("toggleHW:")
        self.hw_msg_btn.setTag_(0)
        content.addSubview_(self.hw_msg_btn)
        self.hw_tok_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(240, y-2, 130, 22))
        self.hw_tok_btn.setButtonType_(AppKit.NSRadioButton)
        self.hw_tok_btn.setTitle_("按 token 预算（估算）")
        self.hw_tok_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        self.hw_tok_btn.setState_(AppKit.NSControlStateValueOn if cur_mode == "tokens" else AppKit.NSControlStateValueOff)
        self.hw_tok_btn.setTarget_(self); self.hw_tok_btn.setAction_("toggleHW:")
        self.hw_tok_btn.setTag_(1)
        content.addSubview_(self.hw_tok_btn)
        y += 30

        hw_msgs_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
        hw_msgs_label.setStringValue_("最近条数:")
        hw_msgs_label.setBezeled_(False); hw_msgs_label.setDrawsBackground_(False); hw_msgs_label.setEditable_(False)
        content.addSubview_(hw_msgs_label)
        self.hw_msgs_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 80, row_height))
        mval = cur_hw.get("max_messages")
        self.hw_msgs_input.setStringValue_(str(mval) if mval is not None else "")
        self.hw_msgs_input.setPlaceholderString_("20")
        content.addSubview_(self.hw_msgs_input)
        hw_msgs_hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(220, y, 330, 16))
        hw_msgs_hint.setStringValue_("仅「按条数」模式生效；带得越多记得越全但越贵，记账这类自包含任务可设很小；留空=全局默认 20")
        hw_msgs_hint.setBezeled_(False); hw_msgs_hint.setDrawsBackground_(False); hw_msgs_hint.setEditable_(False)
        hw_msgs_hint.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        hw_msgs_hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        content.addSubview_(hw_msgs_hint)
        y += 30

        hw_tok_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, label_width, row_height))
        hw_tok_label.setStringValue_("token 预算:")
        hw_tok_label.setBezeled_(False); hw_tok_label.setDrawsBackground_(False); hw_tok_label.setEditable_(False)
        content.addSubview_(hw_tok_label)
        self.hw_tok_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, 80, row_height))
        tval = cur_hw.get("max_tokens")
        self.hw_tok_input.setStringValue_(str(tval) if tval is not None else "")
        self.hw_tok_input.setPlaceholderString_("4000")
        content.addSubview_(self.hw_tok_input)
        hw_tok_hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(220, y, 350, 16))
        hw_tok_hint.setStringValue_("仅「按 token 预算」生效；留空=全局默认 4000（估算，非精确）")
        hw_tok_hint.setBezeled_(False); hw_tok_hint.setDrawsBackground_(False); hw_tok_hint.setEditable_(False)
        hw_tok_hint.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        hw_tok_hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        content.addSubview_(hw_tok_hint)
        y += 30

        # 初始启停：仅「按条数」时启用「最近条数」，否则启用「token 预算」
        self._set_hw_enabled(cur_mode == "messages")

        # 保存按钮
        save_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(470, y, 90, 30))
        save_btn.setTitle_("保存")
        save_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save_btn.setTarget_(self)
        save_btn.setAction_("saveConfig:")
        content.addSubview_(save_btn)

        # 按实际内容高度动态调整，避免新增字段后底部按钮被挤出可视区域
        content_h = max(530, y + 45)
        content.setFrame_(Foundation.NSMakeRect(0, 0, 580, content_h))

        # 窗口高度随内容增长，但**封顶在屏幕可视高度**：
        # 旧实现让窗口随内容无限长高（无滚动），一旦字段增多到超出屏幕，
        # 底部「保存」按钮就永远滚不到。改为封顶 + 整体放入滚动视图，
        # 保证内容再多也能滚动到底。
        max_win_h = 700
        screen = AppKit.NSScreen.mainScreen()
        if screen is not None:
            max_win_h = max(400, int(screen.visibleFrame().size.height) - 40)
        win_h = min(content_h + 20, max_win_h)
        self.setContentSize_(Foundation.NSMakeSize(600, win_h))

        scroll_view = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 600, win_h))
        scroll_view.setHasVerticalScroller_(True)
        scroll_view.setHasHorizontalScroller_(False)
        scroll_view.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        scroll_view.setBorderType_(AppKit.NSNoBorder)
        scroll_view.setDrawsBackground_(False)
        scroll_view.setDocumentView_(content)
        self.setContentView_(scroll_view)

    def toggleReasoning_(self, sender):
        """思考模式开关切换时，启用/禁用「思考强度」下拉。"""
        enabled = (sender.state() == AppKit.NSControlStateValueOn)
        if getattr(self, "effort_popup", None) is not None:
            self.effort_popup.setEnabled_(enabled)

    def toggleVision_(self, sender):
        """支持视觉开关切换时，启用/禁用「视觉图片压缩覆盖」分区。"""
        enabled = (sender.state() == AppKit.NSControlStateValueOn)
        self._set_vision_comp_enabled(enabled)

    def toggleHW_(self, sender):
        """历史截断方式切换时，互斥切换两个 radio + 启用对应输入框。"""
        # 若 sender 当前未被选中，可能只是"被点击的另一个 radio 被取消"，无需再切换——但 macOS 上
        # 点击未选中的 radio 会自动变为选中；据此把另一按钮置为 Off 即可。
        if sender is self.hw_msg_btn:
            self.hw_tok_btn.setState_(AppKit.NSControlStateValueOff)
            mode = "messages"
        else:
            self.hw_msg_btn.setState_(AppKit.NSControlStateValueOff)
            mode = "tokens"
        self._set_hw_enabled(mode == "messages")

    def _set_hw_enabled(self, messages_mode):
        if getattr(self, "hw_msgs_input", None) is not None:
            self.hw_msgs_input.setEnabled_(messages_mode)
        if getattr(self, "hw_tok_input", None) is not None:
            self.hw_tok_input.setEnabled_(not messages_mode)

    def _set_vision_comp_enabled(self, enabled):
        for c in getattr(self, "vision_comp_controls", []):
            try:
                c.setEnabled_(enabled)
            except Exception:
                pass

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

        # 保存记账分批行数（仅当界面存在该控件，即记账 Agent）
        if hasattr(self, "batch_input"):
            bs_str = self.batch_input.stringValue().strip()
            if bs_str.isdigit() and int(bs_str) >= 1:
                self.agent["accounting_batch_size"] = int(bs_str)
            else:
                # 非数字/为空/小于1：删除字段，回落代码默认 8
                self.agent.pop("accounting_batch_size", None)

        # 保存思考模式与强度（所有 Agent 通用）
        self.agent["is_reasoning"] = (self.reasoning_btn.state() == AppKit.NSControlStateValueOn)
        effort_title = self.effort_popup.titleOfSelectedItem()
        effort_map = {"低": "low", "中": "medium", "高": "high", "最高": "max"}
        self.agent["reasoning_effort"] = effort_map.get(effort_title, "high")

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

        # API 工具：回读勾选结果写入 agent.api_tools
        selected_api_tools = []
        for cb in getattr(self, "api_tool_checkboxes", []):
            if cb.state() == AppKit.NSControlStateValueOn:
                selected_api_tools.append(cb.representedObject())
        self.agent["api_tools"] = selected_api_tools

        selected_model_index = self.model_popup.indexOfSelectedItem()
        if selected_model_index == 0:
            self.agent["model"] = "default"
        else:
            models = self.config.get("models", [])
            if selected_model_index - 1 < len(models):
                self.agent["model"] = models[selected_model_index - 1].get("name", "default")

        # 保存「支持视觉」开关
        self.agent["allow_vision"] = (self.vision_btn.state() == AppKit.NSControlStateValueOn)

        # 保存逐 Agent 视觉图片压缩覆盖（与全局「视觉模型图片」卡片一致的 4 项）
        vc = {}
        f = getattr(self, "vision_comp_fields", {})

        def _get_int(field):
            s = field.stringValue().strip()
            if not s:
                return None
            try:
                return int(s)
            except ValueError:
                return "ERR"

        dim = _get_int(f.get("max_dimension"))
        qual = _get_int(f.get("jpeg_quality"))
        mx = _get_int(f.get("max_images_per_message"))
        errs = []
        if dim == "ERR":
            errs.append("最大边长需为整数")
        if qual == "ERR":
            errs.append("压缩质量需为整数")
        if mx == "ERR":
            errs.append("单次最多图片数需为整数")
        if dim not in (None, "ERR") and not (64 <= dim <= 8192):
            errs.append("最大边长需在 64–8192 之间")
        if qual not in (None, "ERR") and not (1 <= qual <= 100):
            errs.append("压缩质量需在 1–100 之间")
        if mx not in (None, "ERR") and not (1 <= mx <= 30):
            errs.append("单次最多图片数需在 1–30 之间")
        mb = f.get("max_bytes").stringValue().strip()
        mb_val = None
        if mb:
            try:
                mb_val = float(mb)
            except ValueError:
                errs.append("超限提示体积需为数字")
            else:
                if not (0.1 <= mb_val <= 100):
                    errs.append("超限提示体积需在 0.1–100 MB 之间")
        if errs:
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_("输入有误")
            alert.setInformativeText_("\n".join(errs))
            alert.addButtonWithTitle_("知道了")
            alert.runModal()
            return
        if dim is not None:
            vc["max_dimension"] = dim
        if qual is not None:
            vc["jpeg_quality"] = qual
        if mx is not None:
            vc["max_images_per_message"] = mx
        if mb_val is not None:
            vc["max_bytes"] = int(round(mb_val * 1024 * 1024))
        if vc:
            self.agent["vision_image_compression"] = vc
        else:
            self.agent.pop("vision_image_compression", None)

        # 保存历史上下文窗口（API-Tool 截断控制）
        hw_mode = "messages" if (self.hw_msg_btn.state() == AppKit.NSControlStateValueOn) else "tokens"
        msgs_s = self.hw_msgs_input.stringValue().strip()
        tok_s = self.hw_tok_input.stringValue().strip()
        if msgs_s or tok_s:
            hw_out = {"mode": hw_mode}
            if msgs_s.isdigit():
                hw_out["max_messages"] = int(msgs_s)
            if tok_s.isdigit():
                hw_out["max_tokens"] = int(tok_s)
            self.agent["history_window"] = hw_out
        else:
            # 两项均留空 → 删除覆盖，回落全局默认
            self.agent.pop("history_window", None)

        for i, a in enumerate(self.agents):
            if a.get("id") == self.agent_id:
                self.agents[i] = self.agent
                break
        self.config["agents"] = self.agents
        save_config(self.config)
        self.close()

    def close(self):
        self.orderOut_(None)