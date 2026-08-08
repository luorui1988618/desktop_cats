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
        print(f"[DEBUG] ExcelTemplateConfigWindow.initWithTemplate_row_ 被调用")
        print(f"[DEBUG] template={template.get('name') if template else 'None'}, row={row}")
        try:
            self = objc.super(ExcelTemplateConfigWindow, self).initWithContentRect_styleMask_backing_defer_(
                Foundation.NSMakeRect(0, 0, 600, 520),
                AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable,
                AppKit.NSBackingStoreBuffered,
                False
            )
            if self is None:
                print("[DEBUG] super init 返回 None")
                return None

            self.template = template
            self.row = row
            self.setTitle_(f"⚙️ Excel 模板配置：{template.get('name', '未命名')}")
            self.setReleasedWhenClosed_(False)

            print("[DEBUG] 开始构建 UI")
            self._buildUI()
            print("[DEBUG] UI 构建完成")

            self.center()
            self.makeKeyAndOrderFront_(None)
            print("[DEBUG] 窗口显示完成")
            return self
        except Exception as e:
            print(f"[ERROR] ExcelTemplateConfigWindow 初始化失败: {e}")
            traceback.print_exc()
            return None

    def _buildUI(self):
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 580, 520))
        content.setFlipped_(True)

        # ===== UI 规范常量 =====
        margin = 20
        label_width = 80
        field_width = 440
        corner_radius = 6
        padding = 8
        line_height = 34
        btn_height = 28
        btn_width = 80

        y = margin

        def make_label(text, x, y, width=label_width, height=22):
            label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x, y, width, height))
            label.setStringValue_(text)
            label.setBezeled_(False)
            label.setDrawsBackground_(False)
            label.setEditable_(False)
            label.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            label.setAlignment_(AppKit.NSTextAlignmentRight)  # 文字右对齐
            return label

        def make_text_field(x, y, width=field_width, height=28, value=""):
            if value is None:
                value = ""
            field = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x, y, width, height))
            field.setStringValue_(value)
            field.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            field.setBezeled_(True)
            field.setBezelStyle_(AppKit.NSBezelStyleRounded)  # 圆角
            field.setWantsLayer_(True)
            field.layer().setCornerRadius_(corner_radius)
            # 内容左对齐、上下居中
            field.setAlignment_(AppKit.NSTextAlignmentLeft)
            # 内边距通过设置 cell 的 padding 实现
            cell = field.cell()
            if cell:
                cell.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
            return field

        def make_scroll_view(x, y, width, height):
            scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(x, y, width, height))
            scroll.setHasVerticalScroller_(True)
            scroll.setHasHorizontalScroller_(False)
            scroll.setBorderType_(AppKit.NSBezelBorder)
            scroll.setDrawsBackground_(True)
            scroll.setBackgroundColor_(AppKit.NSColor.whiteColor())
            scroll.setWantsLayer_(True)
            scroll.layer().setCornerRadius_(corner_radius)
            # 设置内边距
            scroll.setAutohidesScrollers_(True)
            return scroll

        def make_text_view(scroll):
            text_view = AppKit.NSTextView.alloc().initWithFrame_(scroll.bounds())
            text_view.setEditable_(False)
            text_view.setSelectable_(True)
            text_view.setFont_(AppKit.NSFont.userFixedPitchFontOfSize_(11))
            text_view.setBackgroundColor_(AppKit.NSColor.whiteColor())
            text_view.setAlignment_(AppKit.NSTextAlignmentLeft)
            # 设置文本内边距
            text_view.setTextContainerInset_(Foundation.NSMakeSize(8, 8))
            return text_view

        # ===== 1. 模板名称 =====
        label = make_label("模板名称:", margin, y + (line_height - 22) // 2)
        content.addSubview_(label)
        name_value = self.template.get("name", "")
        self.name_field = make_text_field(margin + label_width + padding, y, field_width, line_height, name_value)
        content.addSubview_(self.name_field)
        y += line_height + padding

        # ===== 2. 模板文件 =====
        label = make_label("模板文件:", margin, y + (line_height - 22) // 2)
        content.addSubview_(label)

        file_path = self.template.get("file_path", self.template.get("filename", ""))
        # 文件路径显示区域（带圆角）
        file_path_bg = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(
            margin + label_width + padding,
            y,
            field_width - 80 - padding,
            line_height
        ))
        file_path_bg.setWantsLayer_(True)
        file_path_bg.layer().setBackgroundColor_(AppKit.NSColor.colorWithWhite_alpha_(0.95, 1.0).CGColor())
        file_path_bg.layer().setCornerRadius_(corner_radius)
        content.addSubview_(file_path_bg)

        file_label = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(8, (line_height - 20) // 2, file_path_bg.frame().size.width - 16, 20))
        file_label.setStringValue_(file_path)
        file_label.setBezeled_(False)
        file_label.setDrawsBackground_(False)
        file_label.setEditable_(False)
        file_label.setSelectable_(True)
        file_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        file_label.setAlignment_(AppKit.NSTextAlignmentLeft)
        file_path_bg.addSubview_(file_label)

        # 打开按钮
        open_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(
            margin + label_width + padding + field_width - 80,
            y,
            80,
            line_height
        ))
        open_btn.setTitle_("📂 打开")
        open_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        open_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        open_btn.setTarget_(self)
        open_btn.setAction_("openFileAction:")
        open_btn.setWantsLayer_(True)
        open_btn.layer().setCornerRadius_(corner_radius)
        content.addSubview_(open_btn)
        y += line_height + padding

        # ===== 分隔线 =====
        sep = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(margin, y, 580 - margin * 2, 1))
        sep.setWantsLayer_(True)
        sep.layer().setBackgroundColor_(AppKit.NSColor.separatorColor().CGColor())
        content.addSubview_(sep)
        y += 20

        # ===== 3. 输出格式 =====
        label = make_label("输出格式:", margin, y + (line_height - 22) // 2)
        content.addSubview_(label)
        self.format_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(
            margin + label_width + padding,
            y,
            140,
            line_height
        ))
        self.format_popup.addItemsWithTitles_(["md", "xlsx", "json", "csv"])
        current_format = self.template.get("output_format", "md")
        for i, f in enumerate(["md", "xlsx", "json", "csv"]):
            if f == current_format:
                self.format_popup.selectItemAtIndex_(i)
                break
        self.format_popup.setWantsLayer_(True)
        self.format_popup.layer().setCornerRadius_(corner_radius)
        content.addSubview_(self.format_popup)
        y += line_height + padding

        # ===== 4. 输出路径 =====
        label = make_label("输出路径:", margin, y + (line_height - 22) // 2)
        content.addSubview_(label)
        output_path_value = self.template.get("output_path")
        if output_path_value is None:
            output_path_value = ""
        self.path_field = make_text_field(margin + label_width + padding, y, field_width, line_height,
                                          output_path_value)
        content.addSubview_(self.path_field)
        y += line_height + padding

        # ===== 分隔线 =====
        sep2 = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(margin, y, 580 - margin * 2, 1))
        sep2.setWantsLayer_(True)
        sep2.layer().setBackgroundColor_(AppKit.NSColor.separatorColor().CGColor())
        content.addSubview_(sep2)
        y += 20

        # ===== 5. 输入字段（多行，向上对齐） =====
        label = make_label("📋 输入字段:", margin, y)
        label.setFont_(AppKit.NSFont.boldSystemFontOfSize_(12))
        content.addSubview_(label)
        y += 30

        input_fields = self.template.get("input_fields", [])
        if input_fields:
            scroll_height = 120
            scroll = make_scroll_view(
                margin,
                y,
                580 - margin * 2,
                scroll_height
            )
            text_view = make_text_view(scroll)
            lines = []
            for f in input_fields:
                name = f.get("name", "")
                ftype = f.get("type", "text")
                cell = f.get("cell", "")
                lines.append(f"  {name} ({ftype}) [{cell}]")
            text_view.setString_("\n".join(lines))
            scroll.setDocumentView_(text_view)
            content.addSubview_(scroll)
            y += scroll_height + padding
        else:
            empty_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(
                margin,
                y,
                580 - margin * 2,
                60
            ))
            empty_label.setStringValue_("（未识别到输入字段，请检查模板标记）")
            empty_label.setBezeled_(False)
            empty_label.setDrawsBackground_(False)
            empty_label.setEditable_(False)
            empty_label.setSelectable_(True)
            empty_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
            empty_label.setAlignment_(AppKit.NSTextAlignmentCenter)
            empty_label.setTextColor_(AppKit.NSColor.secondaryLabelColor())
            empty_label.setWantsLayer_(True)
            empty_label.layer().setBackgroundColor_(AppKit.NSColor.colorWithWhite_alpha_(0.95, 1.0).CGColor())
            empty_label.layer().setCornerRadius_(corner_radius)
            content.addSubview_(empty_label)
            y += 60 + padding

        # ===== 6. 底部按钮（靠右排列） =====
        btn_y = 520 - margin - btn_height
        btn_padding = 10

        # 删除模板（靠左）
        delete_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(
            margin,
            btn_y,
            btn_width,
            btn_height
        ))
        delete_btn.setTitle_("删除模板")
        delete_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        delete_btn.setTarget_(self)
        delete_btn.setAction_("deleteAction:")
        delete_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        delete_btn.setWantsLayer_(True)
        delete_btn.layer().setCornerRadius_(corner_radius)
        content.addSubview_(delete_btn)

        # 右侧按钮组
        right_btn_start = 580 - margin - (btn_width * 3 + btn_padding * 2)

        # 更新
        update_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(
            right_btn_start,
            btn_y,
            btn_width,
            btn_height
        ))
        update_btn.setTitle_("🔄 更新")
        update_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        update_btn.setTarget_(self)
        update_btn.setAction_("updateAction:")
        update_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        update_btn.setWantsLayer_(True)
        update_btn.layer().setCornerRadius_(corner_radius)
        content.addSubview_(update_btn)

        # 保存
        save_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(
            right_btn_start + btn_width + btn_padding,
            btn_y,
            btn_width,
            btn_height
        ))
        save_btn.setTitle_("保存")
        save_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save_btn.setTarget_(self)
        save_btn.setAction_("saveAction:")
        save_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        save_btn.setWantsLayer_(True)
        save_btn.layer().setCornerRadius_(corner_radius)
        content.addSubview_(save_btn)

        # 取消
        cancel_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(
            right_btn_start + (btn_width + btn_padding) * 2,
            btn_y,
            btn_width,
            btn_height
        ))
        cancel_btn.setTitle_("取消")
        cancel_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        cancel_btn.setTarget_(self)
        cancel_btn.setAction_("cancelAction:")
        cancel_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        cancel_btn.setWantsLayer_(True)
        cancel_btn.layer().setCornerRadius_(corner_radius)
        content.addSubview_(cancel_btn)

        self.setContentView_(content)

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
        """更新模板（重新解析）"""
        import traceback
        print(f"[DEBUG] updateAction_ 被调用, 模板: {self.template.get('name')}")

        try:
            # 获取模板文件路径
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

            from excel_report.template_manager import TemplateManager
            config = load_config()
            excel_conf = config.get("excel_report", {})
            template_dir = excel_conf.get("template_dir", "excel_templates")
            tm = TemplateManager(template_dir)
            info = tm.parse_template(file_path)

            self.template['input_fields'] = info.get('input_fields', [])
            self.template['output_fields'] = info.get('output_fields', [])

            config = load_config()
            excel_conf = config.setdefault("excel_report", {})
            templates = excel_conf.setdefault("templates", [])
            if self.row < len(templates):
                templates[self.row]['input_fields'] = self.template['input_fields']
                templates[self.row]['output_fields'] = self.template['output_fields']
                save_config(config)

            print(f"[DEBUG] 更新成功，识别到 {len(self.template['input_fields'])} 个输入字段")

            # ✅ 发送通知，通知全局设置刷新
            Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
                'ExcelTemplateChanged', None
            )

            # 刷新当前窗口的输入字段显示
            self._refresh_input_fields()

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
        print("[DEBUG] 刷新输入字段显示...")
        content = self.contentView()
        if content:
            for sub in content.subviews():
                sub.removeFromSuperview()
            self._buildUI()
            self.display()