"""
Excel 报表生成 Skill 配置窗口
用于全局设置 → 功能管理 → 报表生成 的【配置】按钮
"""

import AppKit
import Foundation
import objc
import os
from config import load_config, save_config


class ExcelReportConfigWindow(AppKit.NSWindow):
    def initWithController_(self, controller):
        import traceback
        print(f"[DEBUG] ExcelReportConfigWindow.initWithController_ 被调用, controller={controller}")
        try:
            self = objc.super(ExcelReportConfigWindow, self).initWithContentRect_styleMask_backing_defer_(
                Foundation.NSMakeRect(0, 0, 550, 520),
                AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable,
                AppKit.NSBackingStoreBuffered,
                False
            )
            if self is None:
                print("[DEBUG] super init 返回 None")
                return None

            self.controller = controller
            self.setTitle_("⚙️ 报表生成配置")
            self.setReleasedWhenClosed_(False)

            print("[DEBUG] 开始构建 UI")
            self._buildUI()
            print("[DEBUG] UI 构建完成")

            self.center()
            self.makeKeyAndOrderFront_(None)
            print("[DEBUG] 窗口显示完成")
            return self
        except Exception as e:
            print(f"[ERROR] ExcelReportConfigWindow 初始化失败: {e}")
            traceback.print_exc()
            return None

    def _buildUI(self):
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 530, 500))
        content.setFlipped_(True)

        config = load_config()
        excel_conf = config.get("excel_report", {})

        y = 15

        def make_label(text, x, y, width=100, height=22):
            label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x, y, width, height))
            label.setStringValue_(text)
            label.setBezeled_(False)
            label.setDrawsBackground_(False)
            label.setEditable_(False)
            label.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            return label

        def make_text_field(x, y, width=380, height=24, value=""):
            field = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x, y, width, height))
            field.setStringValue_(value)
            field.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            return field

        # ===== 触发词 =====
        label = make_label("触发词:", 20, y)
        content.addSubview_(label)
        self.trigger_field = make_text_field(120, y-2, 380, 24, excel_conf.get("trigger", "@报表"))
        content.addSubview_(self.trigger_field)
        y += 40

        # ===== 显示名称 =====
        label = make_label("显示名称:", 20, y)
        content.addSubview_(label)
        self.display_name_field = make_text_field(120, y-2, 380, 24, excel_conf.get("display_name", "报表生成"))
        content.addSubview_(self.display_name_field)
        y += 40

        # ===== 分隔线 =====
        sep = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(20, y, 490, 1))
        sep.setWantsLayer_(True)
        sep.layer().setBackgroundColor_(AppKit.NSColor.separatorColor().CGColor())
        content.addSubview_(sep)
        y += 25

        # ===== 存储路径 =====
        label = make_label("📁 存储路径", 20, y)
        label.setFont_(AppKit.NSFont.boldSystemFontOfSize_(13))
        content.addSubview_(label)
        y += 30

        # 模板目录
        label = make_label("模板目录:", 20, y)
        content.addSubview_(label)
        self.template_dir_field = make_text_field(120, y-2, 300, 24, excel_conf.get("template_dir", "excel_templates"))
        content.addSubview_(self.template_dir_field)
        y += 35

        # 数据目录
        label = make_label("数据目录:", 20, y)
        content.addSubview_(label)
        self.data_dir_field = make_text_field(120, y-2, 300, 24, excel_conf.get("data_dir", "excel_data"))
        content.addSubview_(self.data_dir_field)
        y += 35

        # 输出目录
        label = make_label("输出目录:", 20, y)
        content.addSubview_(label)
        self.output_dir_field = make_text_field(120, y-2, 300, 24, excel_conf.get("output_dir", "~/Desktop/报表输出"))
        content.addSubview_(self.output_dir_field)
        y += 35

        # ===== 默认输出格式 =====
        label = make_label("默认输出格式:", 20, y)
        content.addSubview_(label)

        self.format_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(120, y-3, 120, 24))
        self.format_popup.addItemsWithTitles_(["md", "xlsx", "json", "csv"])
        current_format = excel_conf.get("default_format", "md")
        for i, f in enumerate(["md", "xlsx", "json", "csv"]):
            if f == current_format:
                self.format_popup.selectItemAtIndex_(i)
                break
        content.addSubview_(self.format_popup)
        y += 45

        # ===== 分隔线 =====
        sep2 = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(20, y, 490, 1))
        sep2.setWantsLayer_(True)
        sep2.layer().setBackgroundColor_(AppKit.NSColor.separatorColor().CGColor())
        content.addSubview_(sep2)
        y += 25

        # ===== 使用说明 =====
        label = make_label("📖 使用说明", 20, y)
        label.setFont_(AppKit.NSFont.boldSystemFontOfSize_(13))
        content.addSubview_(label)
        y += 28

        help_text = """@报表 列表                      查看所有模板
@报表 上传模板 /path/to/模板.xlsx   上传新模板
@报表 配置 模板名 格式=md 路径=~/output  修改模板配置
@报表 删除模板 模板名              删除模板
@报表 上传数据 /path/to/数据.xlsx  上传数据
@报表 生成 模板名                  生成报表
@报表 模板名                       快捷选择模板

输出格式：xlsx / md / json / csv"""

        help_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(20, y, 490, 120))
        help_scroll.setHasVerticalScroller_(True)
        help_scroll.setHasHorizontalScroller_(True)
        help_scroll.setBorderType_(AppKit.NSBezelBorder)
        help_scroll.setDrawsBackground_(True)
        help_scroll.setBackgroundColor_(AppKit.NSColor.colorWithWhite_alpha_(0.98, 1.0))
        help_scroll.setWantsLayer_(True)
        help_scroll.layer().setCornerRadius_(4)

        help_view = AppKit.NSTextView.alloc().initWithFrame_(help_scroll.bounds())
        help_view.setString_(help_text)
        help_view.setEditable_(False)
        help_view.setSelectable_(True)
        help_view.setFont_(AppKit.NSFont.userFixedPitchFontOfSize_(11))
        help_view.setBackgroundColor_(AppKit.NSColor.colorWithWhite_alpha_(0.98, 1.0))
        help_scroll.setDocumentView_(help_view)
        content.addSubview_(help_scroll)
        y += 135

        # ===== 底部按钮 =====
        btn_y = 470
        save_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(360, btn_y, 80, 28))
        save_btn.setTitle_("保存")
        save_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save_btn.setTarget_(self)
        save_btn.setAction_("saveAction:")
        content.addSubview_(save_btn)

        cancel_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(450, btn_y, 80, 28))
        cancel_btn.setTitle_("取消")
        cancel_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        cancel_btn.setTarget_(self)
        cancel_btn.setAction_("cancelAction:")
        content.addSubview_(cancel_btn)

        self.setContentView_(content)

    def saveAction_(self, sender):
        """保存配置"""
        config = load_config()
        excel_conf = config.setdefault("excel_report", {})

        excel_conf["trigger"] = self.trigger_field.stringValue().strip()
        excel_conf["display_name"] = self.display_name_field.stringValue().strip()
        excel_conf["template_dir"] = self.template_dir_field.stringValue().strip()
        excel_conf["data_dir"] = self.data_dir_field.stringValue().strip()
        excel_conf["output_dir"] = self.output_dir_field.stringValue().strip()
        excel_conf["default_format"] = self.format_popup.titleOfSelectedItem()

        # 更新 skills 中的 trigger（保持同步）
        skills = config.get("skills", [])
        for skill in skills:
            if skill.get("type") == "excel_report":
                skill["trigger"] = excel_conf.get("trigger", "@报表")
                skill["display_name"] = excel_conf.get("display_name", "报表生成")
                break

        save_config(config)
        self.close()

    def cancelAction_(self, sender):
        self.close()