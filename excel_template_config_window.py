"""
Excel 模板配置窗口
"""

import AppKit
import Foundation
import objc
import os
from config import load_config, save_config


class ExcelTemplateConfigWindow(AppKit.NSWindow):
    def initWithTemplate_row_(self, template, row):
        import traceback
        try:
            self = objc.super(ExcelTemplateConfigWindow, self).initWithContentRect_styleMask_backing_defer_(
                Foundation.NSMakeRect(0, 0, 600, 520),
                AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable,
                AppKit.NSBackingStoreBuffered,
                False
            )
            if self is None:
                return None

            self.template = template
            self.row = row
            self.setTitle_(f"⚙️ Excel 模板配置：{template.get('name', '未命名')}")
            self.setReleasedWhenClosed_(False)

            self._buildUI()

            self.center()
            self.makeKeyAndOrderFront_(None)
            return self
        except Exception as e:
            print(f"[ERROR] ExcelTemplateConfigWindow 初始化失败: {e}")
            traceback.print_exc()
            return None

    def _buildUI(self):
        # 窗口尺寸增加，容纳更多内容
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 720, 800))
        content.setFlipped_(True)

        # 创建滚动视图包裹内容
        scroll_view = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 720, 680))
        scroll_view.setHasVerticalScroller_(True)
        scroll_view.setHasHorizontalScroller_(False)
        scroll_view.setBorderType_(AppKit.NSNoBorder)
        scroll_view.setDrawsBackground_(False)
        scroll_view.setDocumentView_(content)

        y = 10
        margin = 20
        label_width = 80
        field_width = 480

        # =========================================================
        # 1. 基本信息区域
        # =========================================================

        def make_label(text, x, y, width=label_width, height=22):
            label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x, y, width, height))
            label.setStringValue_(text)
            label.setBezeled_(False)
            label.setDrawsBackground_(False)
            label.setEditable_(False)
            label.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            label.setAlignment_(AppKit.NSTextAlignmentRight)
            return label

        def make_text_field(x, y, width=field_width, height=28, value=""):
            if value is None:
                value = ""
            field = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x, y, width, height))
            field.setStringValue_(value)
            field.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            field.setBezeled_(True)
            field.setBezelStyle_(AppKit.NSBezelStyleRounded)
            field.setWantsLayer_(True)
            field.layer().setCornerRadius_(6)
            field.setAlignment_(AppKit.NSTextAlignmentLeft)
            return field

        # 模板名称
        label = make_label("模板名称:", margin, y + 3)
        content.addSubview_(label)
        name_value = self.template.get("name", "")
        self.name_field = make_text_field(margin + label_width + 8, y, field_width, 28, name_value)
        content.addSubview_(self.name_field)
        y += 40

        # 模板文件 + 打开按钮
        label = make_label("模板文件:", margin, y + 3)
        content.addSubview_(label)
        file_path = self.template.get("file_path", self.template.get("filename", ""))
        file_label = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(margin + label_width + 8, y + 3, field_width - 80, 22))
        file_label.setStringValue_(file_path)
        file_label.setBezeled_(False)
        file_label.setDrawsBackground_(False)
        file_label.setEditable_(False)
        file_label.setSelectable_(True)
        file_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        file_label.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        file_label.setAlignment_(AppKit.NSTextAlignmentLeft)
        content.addSubview_(file_label)

        open_btn = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(margin + label_width + 8 + field_width - 70, y, 70, 28))
        open_btn.setTitle_("📂 打开")
        open_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        open_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        open_btn.setTarget_(self)
        open_btn.setAction_("openFileAction:")
        open_btn.setWantsLayer_(True)
        open_btn.layer().setCornerRadius_(6)
        content.addSubview_(open_btn)
        y += 40

        # =========================================================
        # 2. 输出配置区域（模板级别）
        # =========================================================

        sep = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(margin, y, 680, 1))
        sep.setWantsLayer_(True)
        sep.layer().setBackgroundColor_(AppKit.NSColor.separatorColor().CGColor())
        content.addSubview_(sep)
        y += 15

        output_title = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(margin, y, 200, 22))
        output_title.setStringValue_("📤 输出配置（模板级别）")
        output_title.setBezeled_(False)
        output_title.setDrawsBackground_(False)
        output_title.setEditable_(False)
        output_title.setFont_(AppKit.NSFont.boldSystemFontOfSize_(12))
        content.addSubview_(output_title)
        y += 30

        # 输出格式
        label = make_label("输出格式:", margin, y + 3)
        content.addSubview_(label)
        self.format_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(margin + label_width + 8, y, 140, 28))
        self.format_popup.addItemsWithTitles_(["md", "xlsx", "json", "csv"])
        current_format = self.template.get("output_format", "md")
        for i, f in enumerate(["md", "xlsx", "json", "csv"]):
            if f == current_format:
                self.format_popup.selectItemAtIndex_(i)
                break
        self.format_popup.setWantsLayer_(True)
        self.format_popup.layer().setCornerRadius_(6)
        content.addSubview_(self.format_popup)

        # 输出路径
        label = make_label("输出路径:", margin + 200, y + 3)
        content.addSubview_(label)
        output_path_value = self.template.get("output_path")
        if output_path_value is None:
            output_path_value = ""
        self.path_field = make_text_field(margin + 200 + label_width + 8, y, 300, 28, output_path_value)
        content.addSubview_(self.path_field)
        y += 45

        # =========================================================
        # 3. 区域识别规则提示区（可折叠）
        # =========================================================

        sep2 = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(margin, y, 680, 1))
        sep2.setWantsLayer_(True)
        sep2.layer().setBackgroundColor_(AppKit.NSColor.separatorColor().CGColor())
        content.addSubview_(sep2)
        y += 15

        # 规则标题（可点击折叠）
        rule_title_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(margin, y, 200, 28))
        rule_title_btn.setTitle_("📖 区域识别规则")
        rule_title_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        rule_title_btn.setFont_(AppKit.NSFont.boldSystemFontOfSize_(11))
        rule_title_btn.setTarget_(self)
        rule_title_btn.setAction_("toggleRulePanel:")
        rule_title_btn.setWantsLayer_(True)
        rule_title_btn.layer().setCornerRadius_(6)
        content.addSubview_(rule_title_btn)

        # 规则面板（默认展开）
        self.rule_panel = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(margin, y - 10, 680, 140))
        self.rule_panel.setWantsLayer_(True)
        _rule_bg = AppKit.NSColor.colorWithWhite_alpha_(0.96, 1.0)
        if not hasattr(self, '_retained_nscolors'):
            self._retained_nscolors = []
        self._retained_nscolors.append(_rule_bg)
        self.rule_panel.layer().setBackgroundColor_(_rule_bg.CGColor())
        self.rule_panel.layer().setCornerRadius_(6)
        self.rule_panel.layer().setBorderWidth_(0.5)
        self.rule_panel.layer().setBorderColor_(AppKit.NSColor.lightGrayColor().CGColor())
        self.rule_panel_visible = True
        content.addSubview_(self.rule_panel)

        rule_y = 12
        rule_text = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(12, rule_y + 80, 656, 20))
        rule_text.setStringValue_("在 Excel 中通过「名称管理器」定义以下区域：")
        rule_text.setBezeled_(False)
        rule_text.setDrawsBackground_(False)
        rule_text.setEditable_(False)
        rule_text.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        self.rule_panel.addSubview_(rule_text)
        rule_y += 58

        # 规则表格
        rules_data = [
            ("📋 配置区", "CONFIG_*", "固定参数（税率、折扣等）"),
            ("📊 数据区", "INPUT_*", "用户录入的数据"),
            ("📈 公式区", "FORMULA_*", "自动计算的公式"),
            ("📤 输出区", "OUTPUT_*", "最终报表输出"),
            ("📝 说明区", "INFO_*", "纯文本说明，不参与计算"),
        ]

        for i, (type_name, rule, desc) in enumerate(rules_data):
            x_offset = 12 + (i // 3) * 220
            y_offset = rule_y - (i % 3) * 26

            type_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x_offset, y_offset, 70, 20))
            type_label.setStringValue_(type_name)
            type_label.setBezeled_(False)
            type_label.setDrawsBackground_(False)
            type_label.setEditable_(False)
            type_label.setFont_(AppKit.NSFont.boldSystemFontOfSize_(10))
            self.rule_panel.addSubview_(type_label)

            rule_label = AppKit.NSTextField.alloc().initWithFrame_(
                Foundation.NSMakeRect(x_offset + 75, y_offset, 75, 20))
            rule_label.setStringValue_(rule)
            rule_label.setBezeled_(False)
            rule_label.setDrawsBackground_(False)
            rule_label.setEditable_(False)
            rule_label.setFont_(AppKit.NSFont.userFixedPitchFontOfSize_(10))
            rule_label.setTextColor_(AppKit.NSColor.systemBlueColor())
            self.rule_panel.addSubview_(rule_label)

            desc_label = AppKit.NSTextField.alloc().initWithFrame_(
                Foundation.NSMakeRect(x_offset + 155, y_offset, 80, 20))
            desc_label.setStringValue_(desc)
            desc_label.setBezeled_(False)
            desc_label.setDrawsBackground_(False)
            desc_label.setEditable_(False)
            desc_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
            desc_label.setTextColor_(AppKit.NSColor.secondaryLabelColor())
            self.rule_panel.addSubview_(desc_label)

        y += 160

        # =========================================================
        # 4. 工作表预览区域（Tab + 内容）
        # =========================================================

        sep3 = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(margin, y, 680, 1))
        sep3.setWantsLayer_(True)
        sep3.layer().setBackgroundColor_(AppKit.NSColor.separatorColor().CGColor())
        content.addSubview_(sep3)
        y += 20

        preview_title = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(margin, y, 200, 22))
        preview_title.setStringValue_("📊 工作表预览")
        preview_title.setBezeled_(False)
        preview_title.setDrawsBackground_(False)
        preview_title.setEditable_(False)
        preview_title.setFont_(AppKit.NSFont.boldSystemFontOfSize_(13))
        content.addSubview_(preview_title)

        # 渲染 Tab 和内容
        y = self._render_sheet_tabs(content, margin, y + 30)

        # =========================================================
        # 5. 底部按钮
        # =========================================================

        btn_y = max(y + 20, 680)
        btn_width = 80
        btn_height = 28
        btn_padding = 10

        # 删除模板（靠左）
        delete_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(margin, btn_y, btn_width, btn_height))
        delete_btn.setTitle_("删除模板")
        delete_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        delete_btn.setTarget_(self)
        delete_btn.setAction_("deleteAction:")
        delete_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        delete_btn.setWantsLayer_(True)
        delete_btn.layer().setCornerRadius_(6)
        content.addSubview_(delete_btn)

        # 右侧按钮组
        right_btn_start = 720 - margin - (btn_width * 3 + btn_padding * 2)

        update_btn = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(right_btn_start, btn_y, btn_width, btn_height))
        update_btn.setTitle_("🔄 更新")
        update_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        update_btn.setTarget_(self)
        update_btn.setAction_("updateAction:")
        update_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        update_btn.setWantsLayer_(True)
        update_btn.layer().setCornerRadius_(6)
        content.addSubview_(update_btn)

        save_btn = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(right_btn_start + btn_width + btn_padding, btn_y, btn_width, btn_height))
        save_btn.setTitle_("保存")
        save_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save_btn.setTarget_(self)
        save_btn.setAction_("saveAction:")
        save_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        save_btn.setWantsLayer_(True)
        save_btn.layer().setCornerRadius_(6)
        content.addSubview_(save_btn)

        cancel_btn = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(right_btn_start + (btn_width + btn_padding) * 2, btn_y, btn_width, btn_height))
        cancel_btn.setTitle_("取消")
        cancel_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        cancel_btn.setTarget_(self)
        cancel_btn.setAction_("cancelAction:")
        cancel_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        cancel_btn.setWantsLayer_(True)
        cancel_btn.layer().setCornerRadius_(6)
        content.addSubview_(cancel_btn)

        # 更新内容视图高度
        final_height = max(780, btn_y + btn_height + 30)
        content.setFrame_(Foundation.NSMakeRect(0, 0, 720, final_height))

        # 设置滚动视图
        old_content = self.contentView()
        if old_content:
            for sub in old_content.subviews():
                sub.removeFromSuperview()
            old_content.addSubview_(scroll_view)
        else:
            self.setContentView_(scroll_view)

        self.setFrame_display_animate_(
            Foundation.NSMakeRect(self.frame().origin.x, self.frame().origin.y, 740, 700),
            True, False
        )

    def _render_sheet_tabs(self, content, x, y):
        """渲染工作表 Tab，返回更新后的 y 值"""
        # 获取扫描结果
        file_path = self.template.get('file_path')
        if not file_path:
            return y + 30  # 返回默认高度

        from excel_report.template_manager import TemplateManager
        from config import load_config
        config = load_config()
        template_dir = config.get("excel_report", {}).get("template_dir", "excel_templates")
        tm = TemplateManager(template_dir)

        try:
            scan_result = tm.scan_template(file_path)
        except Exception as e:
            print(f"[DEBUG] 扫描模板失败: {e}")
            return y + 30

        sheets = scan_result.get("sheets", {})
        if not sheets:
            return y + 30

        # 当前选中的 Sheet（缺省第一个）
        current_sheet_name = getattr(self, 'current_sheet_name', None)
        if not current_sheet_name or current_sheet_name not in sheets:
            current_sheet_name = list(sheets.keys())[0]

        # 创建 Tab 按钮
        tab_width = 80
        tab_padding = 5
        tab_x = x
        self.tab_buttons = []

        for idx, sheet_name in enumerate(sheets.keys()):
            tab_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(tab_x, y, tab_width, 30))
            tab_btn.setTitle_(sheet_name[:15])
            tab_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
            tab_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
            tab_btn.setTarget_(self)
            tab_btn.setAction_("switchSheetTab:")
            tab_btn.setRepresentedObject_(sheet_name)
            if sheet_name == current_sheet_name:
                tab_btn.setWantsLayer_(True)
                tab_btn.layer().setBackgroundColor_(AppKit.NSColor.controlAccentColor().CGColor())
            content.addSubview_(tab_btn)
            self.tab_buttons.append(tab_btn)
            tab_x += tab_width + tab_padding

        # 渲染当前选中 Sheet 的内容
        y = self._render_sheet_content(content, x, y + 40, sheets[current_sheet_name], current_sheet_name)

        return y

    def _render_sheet_content(self, content, x, y, sheet_data, sheet_name):
        """渲染 Sheet 内容（区域顺序向下排列）"""
        # 显示当前 Sheet 名称
        title_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x, y, 300, 22))
        title_label.setStringValue_(f"📄 {sheet_name}")
        title_label.setBezeled_(False)
        title_label.setDrawsBackground_(False)
        title_label.setEditable_(False)
        title_label.setFont_(AppKit.NSFont.boldSystemFontOfSize_(12))
        content.addSubview_(title_label)
        y += 30

        regions = sheet_data.get("regions", [])
        issues = sheet_data.get("issues", [])

        # ✅ 过滤掉输入区域空值的误报
        filtered_issues = []
        for issue in issues:
            # 如果是输入区域且消息包含"引用空数据"，跳过（输入区域为空是正常的）
            if "引用空数据" in issue.get("message", ""):
                # 检查这个 issue 是否属于输入区域
                cell_ref = issue.get("cell", "")
                is_input_region = False
                for region in regions:
                    if region.get("type") == "input":
                        region_range = region.get("range", "")
                        if cell_ref in region_range or region_range in cell_ref:
                            is_input_region = True
                            break
                if is_input_region:
                    continue
            filtered_issues.append(issue)

        if not regions:
            empty_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x + 10, y, 500, 22))
            empty_label.setStringValue_("⚠️ 未识别到任何命名区域，请在 Excel 中配置区域标记")
            empty_label.setBezeled_(False)
            empty_label.setDrawsBackground_(False)
            empty_label.setEditable_(False)
            empty_label.setTextColor_(AppKit.NSColor.systemOrangeColor())
            empty_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
            content.addSubview_(empty_label)
            y += 30
            return y

        # 合并同类型区域
        merged_regions = self._merge_regions_by_type(regions)

        # 按类型分组显示
        region_order = {"config": 0, "input": 1, "formula": 2, "output": 3, "info": 4}
        sorted_keys = sorted(merged_regions.keys(), key=lambda k: region_order.get(k, 99))

        for region_type in sorted_keys:
            region_data = merged_regions[region_type]
            region_names = region_data.get("names", [])
            region_ranges = region_data.get("ranges", [])

            type_icon = {"config": "📋", "input": "📊", "formula": "📈", "output": "📤", "info": "📝"}.get(region_type, "📍")
            type_name = {"config": "配置区", "input": "数据区", "formula": "公式区", "output": "输出区",
                         "info": "说明区"}.get(region_type, "未识别")

            # ✅ 动态计算卡片高度
            # 基础高度：标题 + 命名 + 范围 = 3 行，每行 22px，加上内边距
            card_height = 10 + 22 + 20 + 20 + 10  # padding + 标题 + 命名 + 范围 + padding
            # 如果有额外信息，增加高度
            if region_type == "input":
                # 数据区额外显示字段列表
                card_height += 22
            if region_type == "formula":
                # 公式区额外显示公式数量
                card_height += 22

            # 区域卡片背景
            card = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(x + 10, y - 5, 660, card_height))
            card.setWantsLayer_(True)
            _card_bg = AppKit.NSColor.colorWithWhite_alpha_(0.98, 1.0)
            if not hasattr(self, '_retained_nscolors'):
                self._retained_nscolors = []
            self._retained_nscolors.append(_card_bg)
            card.layer().setBackgroundColor_(_card_bg.CGColor())
            card.layer().setCornerRadius_(6)
            card.layer().setBorderWidth_(0.3)
            card.layer().setBorderColor_(AppKit.NSColor.lightGrayColor().CGColor())
            content.addSubview_(card)

            # 标题行
            display_title = f"{type_icon} {type_name}"
            title_label = AppKit.NSTextField.alloc().initWithFrame_(
                Foundation.NSMakeRect(15, card_height - 22 - 10, 200, 22))
            title_label.setStringValue_(display_title)
            title_label.setBezeled_(False)
            title_label.setDrawsBackground_(False)
            title_label.setEditable_(False)
            title_label.setFont_(AppKit.NSFont.boldSystemFontOfSize_(11))
            card.addSubview_(title_label)

            # 命名区域名称
            names_text = ", ".join(region_names)
            names_label = AppKit.NSTextField.alloc().initWithFrame_(
                Foundation.NSMakeRect(15, card_height - 44 - 10, 400, 20))
            names_label.setStringValue_(f"命名: {names_text}")
            names_label.setBezeled_(False)
            names_label.setDrawsBackground_(False)
            names_label.setEditable_(False)
            names_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
            names_label.setTextColor_(AppKit.NSColor.secondaryLabelColor())
            card.addSubview_(names_label)

            # 范围信息
            if region_ranges:
                row_info = self._extract_row_range(region_ranges)
                range_label = AppKit.NSTextField.alloc().initWithFrame_(
                    Foundation.NSMakeRect(15, card_height - 66 - 10, 300, 20))
                range_label.setStringValue_(f"范围: {row_info}")
                range_label.setBezeled_(False)
                range_label.setDrawsBackground_(False)
                range_label.setEditable_(False)
                range_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
                range_label.setTextColor_(AppKit.NSColor.secondaryLabelColor())
                card.addSubview_(range_label)

            # ✅ 数据区额外显示字段列表
            if region_type == "input" and region_names:
                # 从命名区域名称提取字段名（去掉 INPUT_ 前缀）
                field_names = [name.replace("INPUT_", "") for name in region_names]
                fields_label = AppKit.NSTextField.alloc().initWithFrame_(
                    Foundation.NSMakeRect(15, card_height - 88 - 10, 500, 20))
                fields_label.setStringValue_(f"输入字段: {', '.join(field_names)}")
                fields_label.setBezeled_(False)
                fields_label.setDrawsBackground_(False)
                fields_label.setEditable_(False)
                fields_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
                fields_label.setTextColor_(AppKit.NSColor.secondaryLabelColor())
                card.addSubview_(fields_label)

            y += card_height + 10

        # 问题列表（始终显示，无问题时显示"✅ 无问题"）
        y += 10
        issue_title = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x + 10, y, 300, 22))
        if filtered_issues:
            issue_title.setStringValue_(f"⚠️ 问题列表 ({len(filtered_issues)} 个)")
            issue_title.setTextColor_(AppKit.NSColor.systemRedColor())
        else:
            issue_title.setStringValue_("✅ 无问题")
            issue_title.setTextColor_(AppKit.NSColor.systemGreenColor())
        issue_title.setBezeled_(False)
        issue_title.setDrawsBackground_(False)
        issue_title.setEditable_(False)
        issue_title.setFont_(AppKit.NSFont.boldSystemFontOfSize_(11))
        content.addSubview_(issue_title)
        y += 25

        if filtered_issues:
            # 有问题：显示滚动列表
            scroll_height = min(80, len(filtered_issues) * 22 + 10)
            if scroll_height < 20:
                scroll_height = 20
            issue_scroll = AppKit.NSScrollView.alloc().initWithFrame_(
                Foundation.NSMakeRect(x + 10, y, 660, scroll_height))
            issue_scroll.setHasVerticalScroller_(True)
            issue_scroll.setHasHorizontalScroller_(False)
            issue_scroll.setBorderType_(AppKit.NSBezelBorder)
            issue_scroll.setDrawsBackground_(True)
            issue_scroll.setBackgroundColor_(AppKit.NSColor.whiteColor())
            issue_scroll.setWantsLayer_(True)
            issue_scroll.layer().setCornerRadius_(4)
            content.addSubview_(issue_scroll)

            issue_height = max(20, len(filtered_issues) * 22 + 10)
            issue_container = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 640, issue_height))
            issue_container.setFlipped_(True)

            issue_y = 5
            for issue in filtered_issues:
                issue_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, issue_y, 620, 20))
                severity_icon = "🔴" if issue.get("severity") == "error" else "🟡"
                issue_label.setStringValue_(f"{severity_icon} {issue.get('cell')}: {issue.get('message')}")
                issue_label.setBezeled_(False)
                issue_label.setDrawsBackground_(False)
                issue_label.setEditable_(False)
                issue_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
                issue_label.setTextColor_(AppKit.NSColor.secondaryLabelColor())
                issue_container.addSubview_(issue_label)
                issue_y += 22

            issue_container.setFrame_(Foundation.NSMakeRect(0, 0, 640, issue_y + 5))
            issue_scroll.setDocumentView_(issue_container)
            y += 30 + scroll_height
        else:
            # ✅ 无问题：显示绿色提示
            ok_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x + 10, y, 200, 20))
            ok_label.setStringValue_("✅ 模板结构检查通过，无异常")
            ok_label.setBezeled_(False)
            ok_label.setDrawsBackground_(False)
            ok_label.setEditable_(False)
            ok_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
            ok_label.setTextColor_(AppKit.NSColor.systemGreenColor())
            content.addSubview_(ok_label)
            y += 30

        return y

    def _merge_regions_by_type(self, regions):
        """按类型合并区域"""
        merged = {}
        for region in regions:
            region_type = region.get("type")
            region_name = region.get("name")
            region_range = region.get("range")

            if region_type not in merged:
                merged[region_type] = {
                    "names": [],
                    "ranges": []
                }
            if region_name:
                merged[region_type]["names"].append(region_name)
            if region_range:
                merged[region_type]["ranges"].append(region_range)

        return merged

    def _extract_row_range(self, ranges):
        """从范围列表中提取行范围"""
        rows = []
        for r in ranges:
            if ':' in r:
                start_ref, end_ref = r.split(':')
                start_row = ''.join([c for c in start_ref if c.isdigit()])
                end_row = ''.join([c for c in end_ref if c.isdigit()])
                if start_row and end_row:
                    rows.append(f"{start_row}～{end_row}")
            else:
                row = ''.join([c for c in r if c.isdigit()])
                if row:
                    rows.append(f"第{row}行")

        if rows:
            unique_rows = list(set(rows))
            return ", ".join(unique_rows)
        return "未识别"

    def _merge_regions_by_type(self, regions):
        """按类型合并区域"""
        merged = {}
        for region in regions:
            region_type = region.get("type")
            region_name = region.get("name")
            region_range = region.get("range")

            if region_type not in merged:
                merged[region_type] = {
                    "names": [],
                    "ranges": []
                }
            if region_name:
                merged[region_type]["names"].append(region_name)
            if region_range:
                merged[region_type]["ranges"].append(region_range)

        return merged

    def _extract_row_range(self, ranges):
        """从范围列表中提取行范围"""
        rows = []
        for r in ranges:
            if ':' in r:
                # 范围: A2:A100
                start_ref, end_ref = r.split(':')
                start_row = ''.join([c for c in start_ref if c.isdigit()])
                end_row = ''.join([c for c in end_ref if c.isdigit()])
                if start_row and end_row:
                    rows.append(f"{start_row}～{end_row}")
            else:
                # 单个单元格: A2
                row = ''.join([c for c in r if c.isdigit()])
                if row:
                    rows.append(f"第{row}行")

        if rows:
            # 去重并排序
            unique_rows = list(set(rows))
            return ", ".join(unique_rows)
        return "未识别"

    # 折叠/展开规则面板
    def toggleRulePanel_(self, sender):
        if hasattr(self, 'rule_panel'):
            if getattr(self, 'rule_panel_visible', True):
                self.rule_panel.setHidden_(True)
                self.rule_panel_visible = False
                sender.setTitle_("📖 区域识别规则 (展开)")
            else:
                self.rule_panel.setHidden_(False)
                self.rule_panel_visible = True
                sender.setTitle_("📖 区域识别规则")

    # Tab 切换
    def switchSheetTab_(self, sender):
        sheet_name = sender.representedObject()
        # 记录当前选中的 Sheet，供 _render_sheet_tabs 重建时保持
        self.current_sheet_name = sheet_name
        # 重置所有 Tab 按钮颜色
        for btn in getattr(self, 'tab_buttons', []):
            btn.setWantsLayer_(True)
            btn.layer().setBackgroundColor_(AppKit.NSColor.controlBackgroundColor().CGColor())
        # 高亮当前 Tab
        sender.setWantsLayer_(True)
        sender.layer().setBackgroundColor_(AppKit.NSColor.controlAccentColor().CGColor())

        # 重新渲染对应 Sheet 的内容
        # 需要重新构建内容区域，简化实现：重新构建整个窗口
        self._rebuildUI()

    def saveAction_(self, sender):
        """保存模板配置到 templates_meta.json"""
        from excel_report.template_manager import TemplateManager
        from config import load_config

        config = load_config()
        template_dir = config.get("excel_report", {}).get("template_dir", "excel_templates")
        tm = TemplateManager(template_dir)

        # 获取所有模板
        templates = tm.list_templates()

        # 更新指定模板
        if self.row < len(templates):
            templates[self.row]["name"] = self.name_field.stringValue().strip()
            templates[self.row]["output_format"] = self.format_popup.titleOfSelectedItem()
            templates[self.row]["output_path"] = self.path_field.stringValue().strip()

            # 重新保存整个模板列表
            meta = tm._load_meta()
            meta['templates'] = templates
            tm._save_meta(meta)

            print(f"[DEBUG] 模板已保存: {templates[self.row]['name']}")

        # 发送通知刷新全局设置
        Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
            'ExcelTemplateChanged', None
        )

        self.close()

    def cancelAction_(self, sender):
        self.close()

    def openFileAction_(self, sender):
        """使用系统默认程序打开模板文件"""
        file_path = self.template.get("file_path")
        if not file_path:
            # 兼容旧数据
            from config import load_config
            config = load_config()
            template_dir = config.get("excel_report", {}).get("template_dir", "excel_templates")
            file_path = os.path.join(template_dir, self.template.get("filename", ""))

        if not os.path.exists(file_path):
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_("文件不存在")
            alert.setInformativeText_(f"模板文件不存在：{file_path}")
            alert.addButtonWithTitle_("确定")
            alert.runModal()
            return

        # 使用系统默认程序打开
        try:
            AppKit.NSWorkspace.sharedWorkspace().openFile_(file_path)
            print(f"[DEBUG] 已打开模板文件: {file_path}")
        except Exception as e:
            print(f"[ERROR] 打开文件失败: {e}")
            alert = AppKit.NSKit.NSAlert.alloc().init()
            alert.setMessageText_("打开文件失败")
            alert.setInformativeText_(str(e))
            alert.addButtonWithTitle_("确定")
            alert.runModal()

    def deleteAction_(self, sender):
        """删除模板（从 templates_meta.json 和文件系统）"""
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("确认删除模板？")
        alert.setInformativeText_(f"将删除模板「{self.template.get('name', '未命名')}」，不可恢复。")
        alert.addButtonWithTitle_("删除")
        alert.addButtonWithTitle_("取消")
        if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
            return

        from excel_report.template_manager import TemplateManager
        from config import load_config

        config = load_config()
        template_dir = config.get("excel_report", {}).get("template_dir", "excel_templates")
        tm = TemplateManager(template_dir)

        # 获取模板名称
        template_name = self.template.get('name')

        # 删除模板
        if template_name:
            success = tm.delete_template(template_name)
            if success:
                print(f"[DEBUG] 模板已删除: {template_name}")
            else:
                print(f"[DEBUG] 模板删除失败: {template_name}")

        # 发送通知刷新全局设置
        Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
            'ExcelTemplateChanged', None
        )

        self.close()

    def updateAction_(self, sender):
        """更新模板（重新解析并保存）"""
        import traceback
        from datetime import datetime
        from config import load_config
        from excel_report.template_manager import TemplateManager
        print("[DEBUG] ========== updateAction_ 开始执行 ==========")
        print(f"[DEBUG] updateAction_ 被调用, 模板: {self.template.get('name')}")
        print(f"[DEBUG] self.row = {self.row}")

        try:
            file_path = self.template.get('file_path')
            if not file_path:
                config = load_config()
                excel_conf = config.get("excel_report", {})
                template_dir = excel_conf.get("template_dir", "excel_templates")
                file_path = os.path.join(template_dir, self.template.get('filename', ''))
                self.template['file_path'] = file_path

            if not os.path.exists(file_path):
                alert = AppKit.NSAlert.alloc().init()
                alert.setMessageText_("模板文件不存在")
                alert.setInformativeText_(f"文件路径：{file_path}")
                alert.addButtonWithTitle_("确定")
                alert.runModal()
                return

            print(f"[DEBUG] 重新解析模板: {file_path}")

            # ✅ 使用 TemplateManager 操作 templates_meta.json
            config = load_config()
            excel_conf = config.get("excel_report", {})
            template_dir = excel_conf.get("template_dir", "excel_templates")
            tm = TemplateManager(template_dir)

            # 重新解析模板
            info = tm.parse_template(file_path)
            print(f"[DEBUG] 解析结果 input_fields: {info.get('input_fields', [])}")

            # ✅ 更新模板（通过 TemplateManager）
            template_name = self.template.get('name')
            existing = tm.get_template_info(template_name)

            if existing:
                # 更新现有模板
                tm.update_template(template_name, {
                    'input_fields': info.get('input_fields', []),
                    'output_fields': info.get('output_fields', []),
                    'updated_at': datetime.now().strftime('%Y%m%d_%H%M%S')
                })
                print(f"[DEBUG] ✅ 模板 '{template_name}' 已更新")
            else:
                print(f"[WARNING] 未找到模板 '{template_name}'")

            # ✅ 同时更新 self.template
            self.template['input_fields'] = info.get('input_fields', [])
            self.template['output_fields'] = info.get('output_fields', [])

            # ✅ 发送通知，刷新全局设置
            Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
                'ExcelTemplateChanged', None
            )

            self._refresh_input_fields()
            self._rebuildUI()

            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_("✅ 模板已更新")
            alert.setInformativeText_(f"重新识别到 {len(self.template['input_fields'])} 个输入字段")
            alert.addButtonWithTitle_("确定")
            alert.runModal()

        except Exception as e:
            print(f"[ERROR] 更新模板失败: {e}")
            traceback.print_exc()
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_("更新模板失败")
            alert.setInformativeText_(str(e))
            alert.addButtonWithTitle_("确定")
            alert.runModal()

    def _refresh_input_fields(self):
        """刷新输入字段显示区域"""
        content = self.contentView()
        if content:
            for sub in content.subviews():
                sub.removeFromSuperview()
            self._buildUI()
            self.display()

    def _rebuildUI(self):
        """重新构建整个窗口内容"""
        content = self.contentView()
        if not content:
            return
        for sub in content.subviews():
            sub.removeFromSuperview()
        self._buildUI()
        self.display()
