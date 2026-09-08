# asset_config_window.py
import AppKit
import Foundation
import objc
from config import load_config, save_config

class AssetConfigWindow(AppKit.NSWindow):
    def initWithAssetId_(self, asset_id):
        self.asset_id = asset_id
        self = objc.super(AssetConfigWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 820, 680),   # 增加高度以容纳用法区域
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.setTitle_("智能录入配置")
        self.setReleasedWhenClosed_(False)

        self.config = load_config()
        self.assets = self.config.get("assets", [])
        self.asset = next((a for a in self.assets if a.get("id") == asset_id), None)
        if not self.asset:
            return None
        self.indicators = self.asset.get("indicators", [])

        self.indicator_cards = []   # 存储每个卡片的控件引用
        self._buildUI()
        self.center()
        return self

    def _buildUI(self):
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 800, 660))
        content.setFlipped_(True)

        # ----- 顶部栏 -----
        top_bar = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 800, 65))  # 高度增加一点
        top_bar.setWantsLayer_(True)
        _top_bar_bg = AppKit.NSColor.colorWithWhite_alpha_(0.95, 1.0)
        if not hasattr(self, '_retained_nscolors'):
            self._retained_nscolors = []
        self._retained_nscolors.append(_top_bar_bg)
        top_bar.layer().setBackgroundColor_(_top_bar_bg.CGColor())

        name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 38, 250, 20))
        name_label.setStringValue_(f"资产名称：{self.asset.get('name', '')}")
        name_label.setBezeled_(False);
        name_label.setDrawsBackground_(False);
        name_label.setEditable_(False)
        name_label.setFont_(AppKit.NSFont.boldSystemFontOfSize_(13))
        top_bar.addSubview_(name_label)

        # 功能名称
        func_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 10, 80, 20))
        func_label.setStringValue_("功能名称：")
        func_label.setBezeled_(False);
        func_label.setDrawsBackground_(False);
        func_label.setEditable_(False)
        func_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        top_bar.addSubview_(func_label)
        self.func_name_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(90, 8, 160, 24))
        self.func_name_input.setStringValue_(self.asset.get("tool_display_name", ""))
        self.func_name_input.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
        self.func_name_input.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        top_bar.addSubview_(self.func_name_input)

        self.ind_count_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(270, 38, 150, 20))
        self.ind_count_label.setStringValue_(f"指标数：{len(self.indicators)}")
        self.ind_count_label.setBezeled_(False);
        self.ind_count_label.setDrawsBackground_(False);
        self.ind_count_label.setEditable_(False)
        self.ind_count_label.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        top_bar.addSubview_(self.ind_count_label)

        new_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(620, 32, 80, 28))
        new_btn.setTitle_("新建指标")
        new_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        new_btn.setTarget_(self)
        new_btn.setAction_("newIndicator:")
        top_bar.addSubview_(new_btn)

        content.addSubview_(top_bar)

        # ----- 用法说明编辑区（位置下移）-----
        usage_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 70, 100, 20))
        usage_label.setStringValue_("使用说明:")
        usage_label.setBezeled_(False);
        usage_label.setDrawsBackground_(False);
        usage_label.setEditable_(False)
        usage_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        content.addSubview_(usage_label)

        usage_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, 95, 780, 60))
        usage_scroll.setHasVerticalScroller_(True)
        usage_scroll.setBorderType_(AppKit.NSBezelBorder)
        self.usage_view = AppKit.NSTextView.alloc().initWithFrame_(usage_scroll.bounds())
        self.usage_view.setRichText_(False)
        self.usage_view.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        usage_text = self.asset.get("usage",
                                    "使用 @录入 指令快速录入数据。\n格式：@录入 指标名称 日期 值1 [值2 ...]\n例如：@录入 黄金价格 2026-06-25 2350.5")
        self.usage_view.setString_(usage_text)
        usage_scroll.setDocumentView_(self.usage_view)
        content.addSubview_(usage_scroll)

        # ----- 滚动列表（位置下移）-----
        scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, 160, 780, 480))
        scroll.setHasVerticalScroller_(True)
        scroll.setBorderType_(AppKit.NSBezelBorder)

        self.list_view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 760, 100))
        self.list_view.setFlipped_(True)
        scroll.setDocumentView_(self.list_view)
        content.addSubview_(scroll)

        self.setContentView_(content)
        self._refreshList()

    def _refreshList(self):
        # 清空列表
        for sub in self.list_view.subviews():
            sub.removeFromSuperview()
        y = 5
        card_height = 100
        card_width = 750
        self.indicator_cards = []

        for idx, ind in enumerate(self.indicators):
            card = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(5, y, card_width, card_height))
            card.setWantsLayer_(True)
            card.layer().setBorderWidth_(0.5)
            card.layer().setBorderColor_(AppKit.NSColor.lightGrayColor().CGColor())
            card.layer().setCornerRadius_(6)

            # 指标名称
            name_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, card_height - 30, 180, 24))
            name_input.setStringValue_(ind.get("name", ""))
            name_input.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
            name_input.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            card.addSubview_(name_input)

            # 保存按钮
            save_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(600, card_height - 32, 60, 24))
            save_btn.setTitle_("保存")
            save_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
            save_btn.setTarget_(self)
            save_btn.setAction_("saveIndicatorAction:")
            save_btn.setTag_(idx)
            card.addSubview_(save_btn)

            # 删除按钮
            del_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(670, card_height - 32, 60, 24))
            del_btn.setTitle_("删除")
            del_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
            del_btn.setTarget_(self)
            del_btn.setAction_("deleteIndicatorAction:")
            del_btn.setTag_(idx)
            card.addSubview_(del_btn)

            # 公布时间
            pub_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 25, 60, 18))
            pub_label.setStringValue_("公布时间:")
            pub_label.setBezeled_(False); pub_label.setDrawsBackground_(False); pub_label.setEditable_(False)
            pub_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
            card.addSubview_(pub_label)
            pub_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(70, 22, 100, 22))
            pub_input.setStringValue_(ind.get("publish_schedule", ""))
            pub_input.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
            pub_input.setFont_(AppKit.NSFont.systemFontOfSize_(11))
            card.addSubview_(pub_input)

            # 表头
            col_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(180, 25, 40, 18))
            col_label.setStringValue_("表头:")
            col_label.setBezeled_(False); col_label.setDrawsBackground_(False); col_label.setEditable_(False)
            col_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
            card.addSubview_(col_label)
            columns = ind.get("columns", [])
            col_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(220, 22, 200, 22))
            col_input.setStringValue_(", ".join(columns))
            col_input.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
            col_input.setFont_(AppKit.NSFont.systemFontOfSize_(11))
            card.addSubview_(col_input)

            # 文件名
            file_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(430, 25, 60, 18))
            file_label.setStringValue_("文件名:")
            file_label.setBezeled_(False); file_label.setDrawsBackground_(False); file_label.setEditable_(False)
            file_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
            card.addSubview_(file_label)
            file_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(490, 22, 150, 22))
            file_input.setStringValue_(ind.get("file", ""))
            file_input.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
            file_input.setFont_(AppKit.NSFont.systemFontOfSize_(11))
            card.addSubview_(file_input)

            self.list_view.addSubview_(card)
            self.indicator_cards.append({
                "indicator": ind,
                "name_input": name_input,
                "pub_input": pub_input,
                "col_input": col_input,
                "file_input": file_input
            })
            y += card_height + 8
        self.list_view.setFrame_(Foundation.NSMakeRect(0, 0, 760, max(y, 100)))

    # 按钮动作使用不带下划线的方法名，避免 PyObjC 解析问题
    def saveIndicatorAction_(self, sender):
        idx = sender.tag()
        if idx < len(self.indicator_cards):
            card_data = self.indicator_cards[idx]
            ind = card_data["indicator"]
            ind["name"] = card_data["name_input"].stringValue().strip()
            ind["publish_schedule"] = card_data["pub_input"].stringValue().strip()
            col_str = card_data["col_input"].stringValue().strip()
            ind["columns"] = [c.strip() for c in col_str.split(",") if c.strip()] if col_str else []
            ind["file"] = card_data["file_input"].stringValue().strip()
            self._saveConfig()
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_("指标已保存")
            alert.addButtonWithTitle_("确定")
            alert.runModal()

    def deleteIndicatorAction_(self, sender):
        idx = sender.tag()
        if idx < len(self.indicators):
            ind_name = self.indicators[idx].get("name", "未命名")
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_(f"确定要删除指标“{ind_name}”吗？")
            alert.setInformativeText_("此操作不可恢复。")
            alert.addButtonWithTitle_("删除")
            alert.addButtonWithTitle_("取消")
            alert.setAlertStyle_(AppKit.NSWarningAlertStyle)
            if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
                del self.indicators[idx]
                self._saveConfig()
                self._refreshList()
                self.ind_count_label.setStringValue_(f"指标数：{len(self.indicators)}")

    def newIndicator_(self, sender):
        # 先保存所有编辑中的指标
        for idx in range(len(self.indicator_cards)):
            card_data = self.indicator_cards[idx]
            ind = card_data["indicator"]
            ind["name"] = card_data["name_input"].stringValue().strip()
            ind["publish_schedule"] = card_data["pub_input"].stringValue().strip()
            col_str = card_data["col_input"].stringValue().strip()
            ind["columns"] = [c.strip() for c in col_str.split(",") if c.strip()] if col_str else []
            ind["file"] = card_data["file_input"].stringValue().strip()
        self._saveConfig()

        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("新建指标")
        alert.addButtonWithTitle_("创建")
        alert.addButtonWithTitle_("取消")
        input_field = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 200, 24))
        input_field.setStringValue_("新指标")
        alert.setAccessoryView_(input_field)
        if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
            name = input_field.stringValue().strip()
            if name:
                new_ind = {
                    "id": name.lower().replace(" ", "_"),
                    "name": name,
                    "columns": ["日期", "值"],
                    "publish_schedule": "",
                    "file": f"{name}.md"
                }
                self.indicators.append(new_ind)
                self._saveConfig()
                self._refreshList()
                self.ind_count_label.setStringValue_(f"指标数：{len(self.indicators)}")

    def _saveConfig(self):
        # 保存功能名称到资产
        if hasattr(self, 'func_name_input'):
            self.asset["tool_display_name"] = self.func_name_input.stringValue().strip()
        # 保存用法
        if hasattr(self, 'usage_view'):
            self.asset["usage"] = self.usage_view.string().strip()
        self.asset["indicators"] = self.indicators
        self.config["assets"] = self.assets
        save_config(self.config)

    def close(self):
        # 关闭前保存所有编辑
        for idx in range(len(self.indicator_cards)):
            card_data = self.indicator_cards[idx]
            ind = card_data["indicator"]
            ind["name"] = card_data["name_input"].stringValue().strip()
            ind["publish_schedule"] = card_data["pub_input"].stringValue().strip()
            col_str = card_data["col_input"].stringValue().strip()
            ind["columns"] = [c.strip() for c in col_str.split(",") if c.strip()] if col_str else []
            ind["file"] = card_data["file_input"].stringValue().strip()
        self._saveConfig()
        objc.super(AssetConfigWindow, self).close()
