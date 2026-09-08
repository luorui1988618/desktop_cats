# ppt_config_window.py
import AppKit
import Foundation
import objc
import os
import shutil
import logging
import re
import json
from config import load_config, save_config
from pptx import Presentation

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.DEBUG)

TYPE_COLORS = {
    'TITLE': AppKit.NSColor.systemBlueColor(),
    'BODY': AppKit.NSColor.systemGreenColor(),
    'SUBTITLE': AppKit.NSColor.systemOrangeColor(),
    'PICTURE': AppKit.NSColor.systemPurpleColor(),
    'TABLE': AppKit.NSColor.systemBrownColor(),
    'CHART': AppKit.NSColor.systemYellowColor(),
    'FOOTER': AppKit.NSColor.systemGrayColor(),
    'SLIDE': AppKit.NSColor.systemTealColor(),
}

def _color_for_placeholder(ph_type):
    if not ph_type:
        return AppKit.NSColor.lightGrayColor()
    simple = ph_type.split()[0].upper()
    return TYPE_COLORS.get(simple, AppKit.NSColor.lightGrayColor())


class ThumbnailViewerWindow(AppKit.NSWindow):
    def initWithImagePath_(self, image_path):
        rect = Foundation.NSMakeRect(0, 0, 640, 480)
        self = objc.super(ThumbnailViewerWindow, self).initWithContentRect_styleMask_backing_defer_(
            rect, AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered, False
        )
        if self is None:
            return None
        self.setTitle_("缩略图预览")
        self.setReleasedWhenClosed_(False)
        image = AppKit.NSImage.alloc().initWithContentsOfFile_(image_path)
        if image:
            img_view = AppKit.NSImageView.alloc().initWithFrame_(self.contentView().bounds())
            img_view.setImage_(image)
            img_view.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
            img_view.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
            self.contentView().addSubview_(img_view)
        else:
            label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(20, 20, 200, 30))
            label.setStringValue_("无法加载图片")
            label.setBezeled_(False); label.setDrawsBackground_(False)
            self.contentView().addSubview_(label)
        self.center()
        return self


class PPTConfigWindow(AppKit.NSWindow):
    def initWithTemplate_row_(self, template_basic, row):
        self.template_basic = template_basic   # 主配置中的条目
        self.row = row
        self._load_template_config()            # 加载完整数据

        rect = Foundation.NSMakeRect(0, 0, 1000, 640)
        self = objc.super(PPTConfigWindow, self).initWithContentRect_styleMask_backing_defer_(
            rect,
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.setTitle_(f"编辑模板 - {self.template.get('name', '')}")
        self.setReleasedWhenClosed_(False)

        self.selected_layout_index = 0
        self._build_ui()
        self.center()
        return self

    # ---------- 独立配置文件读写 ----------
    def _load_template_config(self):
        """从独立配置文件加载版式信息，若不存在则创建空文件"""
        config = load_config()
        ppt_conf = config.get("ppt", {})
        template_dir = ppt_conf.get("template_dir", "ppt_templates")
        config_file = self.template_basic.get("config_file")
        if config_file:
            abs_config = os.path.join(template_dir, config_file)
            if os.path.exists(abs_config):
                try:
                    with open(abs_config, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                    self.template = data
                    # 补充基本信息（确保一致）
                    self.template["name"] = self.template_basic.get("name", data.get("name", ""))
                    self.template["file"] = self.template_basic.get("file", data.get("file", ""))
                    if "layouts" not in self.template:
                        self.template["layouts"] = []
                    return
                except Exception as e:
                    print(f"[WARN] PPT 模板独立配置加载失败，已回退基础配置: {e}")
        # 如果独立配置不存在，从 basic 创建
        self.template = dict(self.template_basic)
        if "layouts" not in self.template:
            self.template["layouts"] = []
        # 立即创建独立配置文件
        self._create_config_file_if_needed()
        self._save_template_config()

    def _create_config_file_if_needed(self):
        """确保 self.template_basic 中有 config_file 字段并创建空文件"""
        if not self.template_basic.get("config_file"):
            tmpl_name = self.template.get("name", "未命名")
            config_file = f"{tmpl_name}/config.json"
            self.template_basic["config_file"] = config_file
            # 更新主配置
            config = load_config()
            templates = config.get("ppt", {}).get("templates", [])
            if self.row < len(templates):
                templates[self.row]["config_file"] = config_file
                save_config(config)

    def _save_template_config(self):
        """保存 self.template 到独立配置文件，并同步名称到主配置"""
        self._create_config_file_if_needed()
        config = load_config()
        ppt_conf = config.get("ppt", {})
        template_dir = ppt_conf.get("template_dir", "ppt_templates")
        config_file = self.template_basic.get("config_file")
        abs_config = os.path.join(template_dir, config_file)
        os.makedirs(os.path.dirname(abs_config), exist_ok=True)
        with open(abs_config, 'w', encoding='utf-8') as f:
            json.dump(self.template, f, ensure_ascii=False, indent=2)
        # 同步主配置中的名称和文件
        templates = ppt_conf.setdefault("templates", [])
        if self.row < len(templates):
            templates[self.row]["name"] = self.template.get("name")
            templates[self.row]["file"] = self.template.get("file")
            templates[self.row]["config_file"] = config_file
            save_config(config)

    # ---------- UI 构建 ----------
    def _build_ui(self):
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 980, 620))
        content.setFlipped_(True)

        # 右侧按钮组（从右向左布局）
        right_margin = 10
        btn_spacing = 8
        btn_w1, btn_w2, btn_w3, btn_w4 = 95, 85, 80, 85
        total_btn_width = btn_w1 + btn_w2 + btn_w3 + btn_w4 + btn_spacing * 3
        btn_x_start = content.frame().size.width - right_margin - total_btn_width

        # ── 第一行：模板路径 + 按钮组 ──
        path_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 10, 80, 25))
        path_label.setStringValue_("模板路径:")
        path_label.setBezeled_(False); path_label.setDrawsBackground_(False)
        content.addSubview_(path_label)

        self.path_field = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(100, 10, btn_x_start - 100 - 10, 25))
        config = load_config()
        ppt_conf = config.get("ppt", {})
        template_dir = ppt_conf.get("template_dir", "ppt_templates")
        raw_file = self.template.get("file", "")
        clean_file = raw_file.lstrip('/') if raw_file else ""
        full_path = os.path.abspath(os.path.join(template_dir, clean_file)) if clean_file else ""
        self.path_field.setStringValue_(full_path)
        self.path_field.setEditable_(False)
        self.path_field.setBezeled_(True)
        content.addSubview_(self.path_field)

        upload_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(btn_x_start, 8, btn_w1, 28))
        upload_btn.setTitle_("上传新文件")
        upload_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        upload_btn.setTarget_(self)
        upload_btn.setAction_("uploadFile:")
        content.addSubview_(upload_btn)

        refresh_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(btn_x_start + btn_w1 + btn_spacing, 8, btn_w2, 28))
        refresh_btn.setTitle_("刷新缩略图")
        refresh_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        refresh_btn.setTarget_(self)
        refresh_btn.setAction_("refreshThumbnails:")
        content.addSubview_(refresh_btn)

        view_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(btn_x_start + btn_w1 + btn_w2 + btn_spacing*2, 8, btn_w3, 28))
        view_btn.setTitle_("查看模板")
        view_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        view_btn.setTarget_(self)
        view_btn.setAction_("viewTemplateFolder:")
        content.addSubview_(view_btn)

        update_ph_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(btn_x_start + btn_w1 + btn_w2 + btn_w3 + btn_spacing*3, 8, btn_w4, 28))
        update_ph_btn.setTitle_("更新占位符")
        update_ph_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        update_ph_btn.setTarget_(self)
        update_ph_btn.setAction_("updatePlaceholders:")
        content.addSubview_(update_ph_btn)

        # ── 第二行：模板名称 + 保存按钮 ──
        name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 45, 80, 25))
        name_label.setStringValue_("模板名称:")
        name_label.setBezeled_(False); name_label.setDrawsBackground_(False)
        content.addSubview_(name_label)

        self.name_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(100, 45, 200, 25))
        self.name_input.setStringValue_(self.template.get("name", ""))
        content.addSubview_(self.name_input)

        save_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(content.frame().size.width - 90, 43, 80, 28))
        save_btn.setTitle_("保存")
        save_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save_btn.setTarget_(self)
        save_btn.setAction_("save:")
        content.addSubview_(save_btn)

        # ── 版式列表（View-based）──
        layout_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, 85, content.frame().size.width - 20, 200))
        layout_scroll.setHasVerticalScroller_(True)
        layout_scroll.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewMaxYMargin)  # 宽度可变，高度固定，顶部固定
        self.layout_table = AppKit.NSTableView.alloc().initWithFrame_(layout_scroll.bounds())
        self.layout_table.setRowHeight_(36)

        col_icon = AppKit.NSTableColumn.alloc().initWithIdentifier_("icon")
        col_icon.setWidth_(40); col_icon.headerCell().setStringValue_("")
        self.layout_table.addTableColumn_(col_icon)

        col_name = AppKit.NSTableColumn.alloc().initWithIdentifier_("layout_name")
        col_name.setWidth_(220); col_name.headerCell().setStringValue_("版式名称")
        self.layout_table.addTableColumn_(col_name)

        col_keywords = AppKit.NSTableColumn.alloc().initWithIdentifier_("layout_keywords")
        col_keywords.setWidth_(480); col_keywords.headerCell().setStringValue_("版式关键词（逗号分隔）")
        self.layout_table.addTableColumn_(col_keywords)

        col_ph_count = AppKit.NSTableColumn.alloc().initWithIdentifier_("ph_count")
        col_ph_count.setWidth_(120); col_ph_count.headerCell().setStringValue_("占位符")
        self.layout_table.addTableColumn_(col_ph_count)

        self.layout_table.setDelegate_(self)
        self.layout_table.setDataSource_(self)
        self.layout_table.setTarget_(self)
        self.layout_table.setAction_("layoutSelectionDidChange:")
        self.layout_table.setDoubleAction_("layoutDoubleClicked:")
        layout_scroll.setDocumentView_(self.layout_table)
        content.addSubview_(layout_scroll)

        # ── 占位符列表的标题 ──
        placeholder_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 295, 200, 20))
        placeholder_label.setStringValue_("选中版式的占位符：")
        placeholder_label.setBezeled_(False); placeholder_label.setDrawsBackground_(False)
        placeholder_label.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewMaxYMargin)  # 跟随版式表格
        content.addSubview_(placeholder_label)

        # ── 占位符列表（View-based）──
        ph_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, 320, content.frame().size.width - 20, 250))
        ph_scroll.setHasVerticalScroller_(True)
        ph_scroll.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)  # 宽度高度可变
        self.placeholder_table = AppKit.NSTableView.alloc().initWithFrame_(ph_scroll.bounds())
        self.placeholder_table.setRowHeight_(24)
        self.placeholder_table.setUsesAlternatingRowBackgroundColors_(True)

        # 列定义（保持不变）
        col_idx = AppKit.NSTableColumn.alloc().initWithIdentifier_("idx")
        col_idx.setWidth_(40); col_idx.headerCell().setStringValue_("索引")
        self.placeholder_table.addTableColumn_(col_idx)
        col_ph_type = AppKit.NSTableColumn.alloc().initWithIdentifier_("type")
        col_ph_type.setWidth_(80); col_ph_type.headerCell().setStringValue_("类型")
        self.placeholder_table.addTableColumn_(col_ph_type)
        col_ph_name = AppKit.NSTableColumn.alloc().initWithIdentifier_("name")
        col_ph_name.setWidth_(120); col_ph_name.headerCell().setStringValue_("名称")
        self.placeholder_table.addTableColumn_(col_ph_name)
        col_left = AppKit.NSTableColumn.alloc().initWithIdentifier_("left")
        col_left.setWidth_(60); col_left.headerCell().setStringValue_("左(in)")
        self.placeholder_table.addTableColumn_(col_left)
        col_top = AppKit.NSTableColumn.alloc().initWithIdentifier_("top")
        col_top.setWidth_(60); col_top.headerCell().setStringValue_("上(in)")
        self.placeholder_table.addTableColumn_(col_top)
        col_width = AppKit.NSTableColumn.alloc().initWithIdentifier_("width")
        col_width.setWidth_(70); col_width.headerCell().setStringValue_("宽(in)")
        self.placeholder_table.addTableColumn_(col_width)
        col_height = AppKit.NSTableColumn.alloc().initWithIdentifier_("height")
        col_height.setWidth_(70); col_height.headerCell().setStringValue_("高(in)")
        self.placeholder_table.addTableColumn_(col_height)
        col_default_text = AppKit.NSTableColumn.alloc().initWithIdentifier_("default_text")
        col_default_text.setWidth_(150); col_default_text.headerCell().setStringValue_("默认文本")
        self.placeholder_table.addTableColumn_(col_default_text)
        col_ph_keywords = AppKit.NSTableColumn.alloc().initWithIdentifier_("ph_keywords")
        col_ph_keywords.setWidth_(180); col_ph_keywords.setEditable_(True)
        col_ph_keywords.headerCell().setStringValue_("匹配关键词")
        self.placeholder_table.addTableColumn_(col_ph_keywords)

        self.placeholder_table.setDataSource_(self)
        self.placeholder_table.setDelegate_(self)
        ph_scroll.setDocumentView_(self.placeholder_table)
        content.addSubview_(ph_scroll)

        # 底部提示
        hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 585, content.frame().size.width - 20, 25))
        hint.setStringValue_("提示：双击版式可查看缩略图；选中版式后编辑关键词；下方表格显示占位符详情。")
        hint.setBezeled_(False); hint.setDrawsBackground_(False)
        hint.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        hint.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewMinYMargin)  # 固定在底部
        content.addSubview_(hint)

        # 内容视图自身可缩放
        content.setAutoresizesSubviews_(True)
        content.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        self.setContentView_(content)

        self.performSelector_withObject_afterDelay_("_delayed_load_placeholder_data", None, 0.1)

    # ---------- 上传新文件 ----------
    def uploadFile_(self, sender):
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setCanChooseFiles_(True)
        panel.setAllowedFileTypes_(["pptx"])
        panel.setAllowsMultipleSelection_(False)
        if panel.runModal() != AppKit.NSModalResponseOK:
            return
        new_file = panel.URLs()[0].path()

        def do_upload():
            try:
                config = load_config()
                ppt_conf = config.get("ppt", {})
                template_dir = ppt_conf.get("template_dir", "ppt_templates")
                os.makedirs(template_dir, exist_ok=True)

                tmpl_name = self.name_input.stringValue().strip()
                if not tmpl_name:
                    tmpl_name = self.template.get("name") or os.path.splitext(os.path.basename(new_file))[0]
                tmpl_name = re.sub(r'[\\/*?:"<>|]', '_', tmpl_name)

                tmpl_subdir = os.path.join(template_dir, tmpl_name)
                os.makedirs(tmpl_subdir, exist_ok=True)
                dest = os.path.join(tmpl_subdir, "template.pptx")

                if os.path.abspath(new_file) != os.path.abspath(dest):
                    shutil.copy(new_file, dest)

                self.template["name"] = tmpl_name
                self.template["file"] = f"{tmpl_name}/template.pptx"
                self._re_extract_layouts()

                self.template_basic["config_file"] = f"{tmpl_name}/config.json"
                self.template_basic["name"] = tmpl_name
                self.template_basic["file"] = f"{tmpl_name}/template.pptx"
                templates = ppt_conf.setdefault("templates", [])
                if self.row < len(templates):
                    templates[self.row] = self.template_basic
                save_config(config)

                self.performSelectorOnMainThread_withObject_waitUntilDone_(
                    'uploadCompleteCallback:', {"success": True, "name": tmpl_name}, False
                )
            except Exception as e:
                logger.exception("上传文件失败")
                self.performSelectorOnMainThread_withObject_waitUntilDone_(
                    'uploadCompleteCallback:', {"success": False, "error": str(e)}, False
                )

        import threading
        threading.Thread(target=do_upload, daemon=True).start()

    def uploadCompleteCallback_(self, info):
        if info["success"]:
            self.name_input.setStringValue_(info["name"])
            self.path_field.setStringValue_(os.path.abspath(
                os.path.join(load_config().get("ppt", {}).get("template_dir", "ppt_templates"),
                             info["name"], "template.pptx")
            ))
            self.layout_table.reloadData()
            self._delayed_load_placeholder_data()
            self._show_alert("上传成功", f"模板“{info['name']}”已更新，建议点击“刷新缩略图”生成版式预览。")
        else:
            self._show_alert("错误", f"上传失败：{info['error']}")

    # ---------- 其他功能 ----------
    def refreshThumbnails_(self, sender):
        try:
            from ppt_utils import generate_thumbnails
            config = load_config()
            ppt_conf = config.get("ppt", {})
            template_dir = ppt_conf.get("template_dir", "ppt_templates")
            rel_path = self.template.get("file", "").lstrip('/')
            if not rel_path:
                self._show_alert("错误", "模板文件路径未配置")
                return
            tmpl_subdir = os.path.dirname(rel_path)
            full_template_dir = os.path.join(template_dir, tmpl_subdir)
            if not os.path.isdir(full_template_dir):
                self._show_alert("错误", f"模板目录不存在: {full_template_dir}")
                return
            generate_thumbnails(full_template_dir)
            self.layout_table.reloadData()
            self._show_alert("成功", "缩略图已更新")
        except Exception as e:
            self._show_alert("错误", f"生成缩略图失败：{str(e)}")

    def viewTemplateFolder_(self, sender):
        config = load_config()
        ppt_conf = config.get("ppt", {})
        template_dir = ppt_conf.get("template_dir", "ppt_templates")
        rel_path = self.template.get("file", "").lstrip('/')
        if rel_path:
            tmpl_subdir = os.path.dirname(rel_path)
            folder_path = os.path.abspath(os.path.join(template_dir, tmpl_subdir))
        else:
            folder_path = os.path.abspath(template_dir)
        if os.path.isdir(folder_path):
            AppKit.NSWorkspace.sharedWorkspace().selectFile_inFileViewerRootedAtPath_(None, folder_path)
        else:
            self._show_alert("错误", "模板文件夹不存在")

    def layoutDoubleClicked_(self, sender):
        row = self.layout_table.selectedRow()
        if row < 0:
            return
        config = load_config()
        ppt_conf = config.get("ppt", {})
        template_dir = ppt_conf.get("template_dir", "ppt_templates")
        rel_path = self.template.get("file", "").lstrip('/')
        thumb_path = None
        if rel_path:
            tmpl_subdir = os.path.dirname(rel_path)
            thumb_path = os.path.join(template_dir, tmpl_subdir, "thumbnails", f"layout_{row}.png")
        if thumb_path and os.path.exists(thumb_path):
            viewer = ThumbnailViewerWindow.alloc().initWithImagePath_(thumb_path)
            if viewer:
                viewer.makeKeyAndOrderFront_(None)
        else:
            self._show_alert("提示", "该版式还没有缩略图，请先点击“刷新缩略图”生成。")

    def _show_alert(self, title, message):
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(title)
        alert.setInformativeText_(message)
        alert.addButtonWithTitle_("确定")
        alert.runModal()

    def updatePlaceholders_(self, sender):
        try:
            self._re_extract_layouts()
        except Exception as e:
            self._show_alert("错误", f"更新占位符失败：{str(e)}")
            return
        self.layout_table.reloadData()
        self.placeholder_table.reloadData()
        self._delayed_load_placeholder_data()
        self._show_alert("成功", "占位符信息已更新")

    def save_(self, sender):
        self.template["name"] = self.name_input.stringValue().strip()
        self._save_template_config()
        self.close()

    # ---------- 数据源 ----------
    def numberOfRowsInTableView_(self, table_view):
        if table_view == self.layout_table:
            return len(self.template.get("layouts", []))
        elif hasattr(self, 'placeholder_table') and table_view == self.placeholder_table:
            if self.selected_layout_index >= 0 and self.selected_layout_index < len(self.template.get("layouts", [])):
                layout = self.template["layouts"][self.selected_layout_index]
                return len(layout.get("placeholders", []))
            return 0
        return 0

    def tableView_viewForTableColumn_row_(self, table_view, col, row):
        if table_view == self.layout_table:
            layouts = self.template.get("layouts", [])
            if row >= len(layouts):
                return None
            layout = layouts[row]
            identifier = col.identifier()

            if identifier == "icon":
                config = load_config()
                ppt_conf = config.get("ppt", {})
                template_dir = ppt_conf.get("template_dir", "ppt_templates")
                rel_path = self.template.get("file", "").lstrip('/')
                thumb_path = None
                if rel_path:
                    tmpl_subdir = os.path.dirname(rel_path)
                    thumb_path = os.path.join(template_dir, tmpl_subdir, "thumbnails", f"layout_{row}.png")
                if thumb_path and os.path.exists(thumb_path):
                    image = AppKit.NSImage.alloc().initWithContentsOfFile_(thumb_path)
                    if image:
                        img_view = AppKit.NSImageView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 36, 36))
                        img_view.setImage_(image)
                        img_view.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
                        return img_view
                view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 36, 36))
                placeholders = layout.get("placeholders", [])
                ph_type = placeholders[0].get("type", "") if placeholders else ""
                view.setWantsLayer_(True)
                _ph_color = _color_for_placeholder(ph_type)
                if not hasattr(self, '_retained_nscolors'):
                    self._retained_nscolors = []
                self._retained_nscolors.append(_ph_color)
                view.layer().setBackgroundColor_(_ph_color.CGColor())
                return view
            else:
                cell_view = AppKit.NSTableCellView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, col.width(), 30))
                text_field = AppKit.NSTextField.alloc().initWithFrame_(cell_view.bounds())
                text_field.setBezeled_(False)
                text_field.setDrawsBackground_(False)
                text_field.setEditable_(identifier == "layout_keywords")
                if identifier == "layout_keywords":
                    text_field.setDelegate_(self)
                text_field.setBordered_(False)
                text_field.setFont_(AppKit.NSFont.systemFontOfSize_(12))
                cell_view.addSubview_(text_field)
                cell_view.setTextField_(text_field)
                if identifier == "layout_name":
                    text_field.setStringValue_(layout.get("layout_name", ""))
                elif identifier == "layout_keywords":
                    text_field.setStringValue_(", ".join(layout.get("keywords", [])))
                elif identifier == "ph_count":
                    text_field.setStringValue_(str(len(layout.get("placeholders", []))))
                return cell_view

        elif hasattr(self, 'placeholder_table') and table_view == self.placeholder_table:
            layouts = self.template.get("layouts", [])
            if self.selected_layout_index < 0 or self.selected_layout_index >= len(layouts):
                return None
            placeholders = layouts[self.selected_layout_index].get("placeholders", [])
            if row >= len(placeholders):
                return None
            ph = placeholders[row]
            identifier = col.identifier()

            cell_view = AppKit.NSTableCellView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, col.width(), 24))
            text_field = AppKit.NSTextField.alloc().initWithFrame_(cell_view.bounds())
            text_field.setBezeled_(False)
            text_field.setDrawsBackground_(False)
            text_field.setEditable_(identifier == "ph_keywords")
            if identifier == "ph_keywords":
                text_field.setDelegate_(self)
            text_field.setBordered_(False)
            text_field.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            cell_view.addSubview_(text_field)
            cell_view.setTextField_(text_field)

            if identifier == "idx":
                text_field.setStringValue_(str(ph.get("idx", "")))
            elif identifier == "type":
                text_field.setStringValue_(ph.get("type", ""))
            elif identifier == "name":
                text_field.setStringValue_(ph.get("name", ""))
            elif identifier == "left":
                emu = ph.get("left", 0)
                inches = emu / 914400 if emu else 0
                text_field.setStringValue_(f"{inches:.2f}")
            elif identifier == "top":
                emu = ph.get("top", 0)
                inches = emu / 914400 if emu else 0
                text_field.setStringValue_(f"{inches:.2f}")
            elif identifier == "width":
                emu = ph.get("width", 0)
                inches = emu / 914400 if emu else 0
                text_field.setStringValue_(f"{inches:.2f}")
            elif identifier == "height":
                emu = ph.get("height", 0)
                inches = emu / 914400 if emu else 0
                text_field.setStringValue_(f"{inches:.2f}")
            elif identifier == "default_text":
                text_field.setStringValue_(ph.get("default_text", ""))
            elif identifier == "ph_keywords":
                text_field.setStringValue_(", ".join(ph.get("keywords", [])))

            return cell_view

        return None

    # ---------- 编辑完成回调（自动保存）----------
    def controlTextDidEndEditing_(self, notification):
        text_field = notification.object()
        # 1. 处理版式表格的关键词列
        layout_col_index = self.layout_table.columnWithIdentifier_("layout_keywords")
        if layout_col_index >= 0:
            for row in range(self.layout_table.numberOfRows()):
                view = self.layout_table.viewAtColumn_row_makeIfNecessary_(layout_col_index, row, False)
                if view and hasattr(view, 'textField') and view.textField() == text_field:
                    new_text = text_field.stringValue().strip()
                    keywords = [k.strip() for k in new_text.split(",") if k.strip()]
                    self.template["layouts"][row]["keywords"] = keywords
                    self._save_template_config()
                    return

        # 2. 处理占位符表格的关键词列
        ph_col_index = self.placeholder_table.columnWithIdentifier_("ph_keywords")
        if ph_col_index >= 0:
            for row in range(self.placeholder_table.numberOfRows()):
                view = self.placeholder_table.viewAtColumn_row_makeIfNecessary_(ph_col_index, row, False)
                if view and hasattr(view, 'textField') and view.textField() == text_field:
                    new_text = text_field.stringValue().strip()
                    keywords = [k.strip() for k in new_text.split(",") if k.strip()]
                    if self.selected_layout_index >= 0:
                        layouts = self.template.get("layouts", [])
                        if self.selected_layout_index < len(layouts):
                            placeholders = layouts[self.selected_layout_index].get("placeholders", [])
                            if row < len(placeholders):
                                placeholders[row]["keywords"] = keywords
                                self._save_template_config()
                    return

        # 占位符表格关键词（根据列标识符找到正确的视图）
        for row in range(self.placeholder_table.numberOfRows()):
            view = self.placeholder_table.viewAtColumn_row_makeIfNecessary_(
                self.placeholder_table.columnWithIdentifier_("ph_keywords"), row, False
            )
            if view and hasattr(view, 'textField') and view.textField() == text_field:
                new_text = text_field.stringValue().strip()
                keywords = [k.strip() for k in new_text.split(",") if k.strip()]
                if self.selected_layout_index >= 0:
                    layouts = self.template.get("layouts", [])
                    if self.selected_layout_index < len(layouts):
                        placeholders = layouts[self.selected_layout_index].get("placeholders", [])
                        if row < len(placeholders):
                            placeholders[row]["keywords"] = keywords
                            self._save_template_config()
                return

    def layoutSelectionDidChange_(self, sender):
        sel = self.layout_table.selectedRow()
        if sel < 0 and self.layout_table.numberOfRows() > 0:
            self.layout_table.selectRowIndexes_byExtendingSelection_(
                Foundation.NSIndexSet.indexSetWithIndex_(0), False
            )
            sel = 0
        self.selected_layout_index = sel
        self.placeholder_table.reloadData()

    def _delayed_load_placeholder_data(self):
        layouts = self.template.get("layouts", [])
        if len(layouts) > 0:
            self.layout_table.selectRowIndexes_byExtendingSelection_(
                Foundation.NSIndexSet.indexSetWithIndex_(0), False
            )
            self.selected_layout_index = 0
            self.placeholder_table.reloadData()
        else:
            self.selected_layout_index = -1
            self.placeholder_table.reloadData()

    def _re_extract_layouts(self):
        config = load_config()
        ppt_conf = config.get("ppt", {})
        template_dir = ppt_conf.get("template_dir", "ppt_templates")
        raw_file = self.template.get("file", "")
        clean_file = raw_file.lstrip('/') if raw_file else ""
        if not clean_file:
            logger.warning("模板文件名缺失")
            return
        file_path = os.path.join(template_dir, clean_file)
        logger.debug(f"尝试加载模板文件: {file_path}")
        if not os.path.exists(file_path):
            logger.error(f"模板文件不存在: {file_path}")
            return
        try:
            prs = Presentation(file_path)
        except Exception as e:
            logger.error(f"无法打开 pptx: {e}")
            return

        # 1. 从现有 self.template 获取旧数据，建立 (layout_name, idx) -> keywords 映射
        old_layouts = self.template.get("layouts", [])
        old_ph_kw_map = {}        # key: (layout_name, idx), value: list of keywords
        old_layout_kw_map = {}    # key: layout_name, value: list of keywords
        for ol in old_layouts:
            lname = ol.get("layout_name")
            old_layout_kw_map[lname] = ol.get("keywords", [])
            for ph in ol.get("placeholders", []):
                idx = ph.get("idx")
                if idx is not None:
                    # 只保留非空的关键词（如果旧关键词为空列表，视为无）
                    kws = ph.get("keywords", [])
                    if kws:
                        old_ph_kw_map[(lname, idx)] = kws

        # 2. 遍历实际 PPTX 中的占位符
        layouts = []
        for layout in prs.slide_layouts:
            placeholders = []
            for ph in layout.placeholders:
                real_name = ph.name
                idx = ph.placeholder_format.idx
                default_text = ph.text if ph.has_text_frame else ""

                # 尝试从旧数据获取关键词（按 idx）
                if (layout.name, idx) in old_ph_kw_map:
                    keywords = old_ph_kw_map[(layout.name, idx)]
                else:
                    # 新占位符：使用默认文本作为关键词（取第一行有效内容）
                    if default_text.strip():
                        # 去除首尾空白，取第一行，限制长度
                        first_line = default_text.strip().split('\n')[0].strip()
                        keywords = [first_line] if first_line else []
                    else:
                        keywords = []

                placeholders.append({
                    "idx": idx,
                    "type": str(ph.placeholder_format.type),
                    "name": real_name,
                    "left": ph.left,
                    "top": ph.top,
                    "width": ph.width,
                    "height": ph.height,
                    "default_text": default_text,
                    "keywords": keywords
                })

            layout_kw = old_layout_kw_map.get(layout.name, [])
            layouts.append({
                "layout_name": layout.name,
                "keywords": layout_kw,
                "placeholders": placeholders
            })

        self.template["layouts"] = layouts
        self._save_template_config()
        logger.info("版式提取完成（保留旧关键词，新占位符使用默认文本）")
