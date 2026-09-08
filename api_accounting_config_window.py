# api_accounting_config_window.py
# 全局配置「AI 记账工具（API-Tool）」卡片的编辑小窗：集中管理账本路径与分类。
# 与旧 Local 记账 @记账 完全独立：此处仅配置「模型通过 tool_calls 调用的记账工具」：
#   - target_file：写到哪本账（默认复用与 @记账 同一本账，避免两本账混乱）
#   - categories ：可选独立分类；留空则回退到 @记账 的 categories，避免重复维护
# 作为独立 NSWindow 弹出（非 sheet），关闭时广播 ApiAccountingConfigDidChange 通知刷新卡片。
import AppKit
import Foundation
import objc
import json
from config import load_config, save_config


class ApiAccountingConfigWindow(AppKit.NSWindow):
    def initWithController_(self, controller):
        self = objc.super(ApiAccountingConfigWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 540, 470),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.controller = controller
        self.setTitle_("AI 记账工具（API-Tool）配置")
        self.setReleasedWhenClosed_(False)
        self.setLevel_(AppKit.NSFloatingWindowLevel)

        # 控件引用
        self._enabled_box = None
        self._path_field = None
        self._cats_view = None

        self._buildUI()
        self.center()
        self.makeKeyAndOrderFront_(None)
        self.orderFrontRegardless()
        return self

    def _buildUI(self):
        w, h = 540, 470
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, w, h))
        content.setFlipped_(True)

        cfg = load_config()
        ac = cfg.get("api_accounting", {})
        enabled = ac.get("enabled", True)
        target_file = ac.get("target_file", "") or cfg.get("accounting", {}).get("target_file", "")
        cats = ac.get("categories", {}) or {}

        # 顶部说明
        hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(20, 18, w - 40, 48))
        hint.setStringValue_(
            "此工具由模型通过 tool_calls 写入账本，与本地 @记账 互不复用逻辑。\n"
            "账本默认复用 @记账 同本账；分类留空则自动回退 @记账 的分类配置。")
        hint.setMaximumNumberOfLines_(2)
        hint.setBezeled_(False)
        hint.setDrawsBackground_(False)
        hint.setEditable_(False)
        hint.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        content.addSubview_(hint)

        # 启用开关
        self._enabled_box = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(20, 76, 120, 24))
        self._enabled_box.setButtonType_(AppKit.NSButtonTypeSwitch)
        self._enabled_box.setTitle_("启用")
        self._enabled_box.setState_(AppKit.NSOnState if enabled else AppKit.NSOffState)
        content.addSubview_(self._enabled_box)

        # 账本路径
        plabel = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(20, 118, 120, 22))
        plabel.setStringValue_("账本路径")
        plabel.setBezeled_(False)
        plabel.setDrawsBackground_(False)
        plabel.setEditable_(False)
        plabel.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        content.addSubview_(plabel)

        self._path_field = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(20, 144, w - 160, 24))
        self._path_field.setStringValue_(target_file)
        self._path_field.setBezeled_(True)
        self._path_field.setDrawsBackground_(True)
        self._path_field.setEditable_(True)
        content.addSubview_(self._path_field)

        pick = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(w - 130, 144, 110, 24))
        pick.setTitle_("选择文件…")
        pick.setBezelStyle_(AppKit.NSBezelStyleRounded)
        pick.setTarget_(self)
        pick.setAction_("pickFile:")
        content.addSubview_(pick)

        # 分类（JSON，多行）
        clabel = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(20, 184, w - 40, 22))
        clabel.setStringValue_("分类配置（JSON，留空回退 @记账；格式见下方示例）")
        clabel.setBezeled_(False)
        clabel.setDrawsBackground_(False)
        clabel.setEditable_(False)
        clabel.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        content.addSubview_(clabel)

        scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(20, 210, w - 40, 170))
        scroll.setHasVerticalScroller_(True)
        scroll.setHasHorizontalScroller_(False)
        scroll.setBorderType_(AppKit.NSBezelBorder)
        self._cats_view = AppKit.NSTextView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, w - 40, 170))
        self._cats_view.setEditable_(True)
        self._cats_view.setFont_(AppKit.NSFont.fontWithName_size_("Menlo", 11))
        default_text = json.dumps(cats, ensure_ascii=False, indent=2) if cats else ""
        self._cats_view.setString_(default_text)
        scroll.setDocumentView_(self._cats_view)
        content.addSubview_(scroll)

        # 示例提示
        example = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(20, 388, w - 40, 30))
        example.setStringValue_(
            '示例：{"支出": {"日常花费": ["餐饮","交通"]}, "收入": {"工作收入": ["工资"]}}')
        example.setBezeled_(False)
        example.setDrawsBackground_(False)
        example.setEditable_(False)
        example.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        example.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        content.addSubview_(example)

        # 按钮
        cancel = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(w - 210, h - 44, 90, 30))
        cancel.setTitle_("取消")
        cancel.setBezelStyle_(AppKit.NSBezelStyleRounded)
        cancel.setTarget_(self)
        cancel.setAction_("cancel:")
        content.addSubview_(cancel)

        save = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(w - 110, h - 44, 90, 30))
        save.setTitle_("保存")
        save.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save.setTarget_(self)
        save.setAction_("save:")
        content.addSubview_(save)

        self.setContentView_(content)

    def pickFile_(self, sender):
        """弹出文件选择框，仅允许 .md 文件。"""
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setCanChooseFiles_(True)
        panel.setCanChooseDirectories_(False)
        panel.setAllowedFileTypes_(["md", "markdown"])
        panel.setAllowsMultipleSelection_(False)
        if panel.runModal() == AppKit.NSModalResponseOK:
            url = panel.URLs()
            if url and len(url) > 0:
                path = url[0].path()
                if path:
                    self._path_field.setStringValue_(path)

    def cancel_(self, sender):
        self.orderOut_(None)

    def save_(self, sender):
        """校验后写入 config.json，并广播变更通知。"""
        enabled = self._enabled_box.state() == AppKit.NSOnState
        target_file = (self._path_field.stringValue() or "").strip()
        raw_cats = (self._cats_view.string() or "").strip()

        errors = []
        if not target_file:
            errors.append("账本路径不能为空（可与 @记账 复用同一文件）")

        cats = {}
        if raw_cats:
            try:
                parsed = json.loads(raw_cats)
                if not isinstance(parsed, dict):
                    errors.append("分类配置必须是 JSON 对象（{} 包裹）")
                else:
                    cats = parsed
            except Exception as e:
                errors.append(f"分类 JSON 解析失败：{e}")

        if errors:
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_("输入有误")
            alert.setInformativeText_("\n".join(errors))
            alert.addButtonWithTitle_("知道了")
            alert.runModal()
            return

        cfg = load_config()
        ac = cfg.setdefault("api_accounting", {})
        ac["enabled"] = enabled
        ac["target_file"] = target_file
        ac["categories"] = cats
        cfg["api_accounting"] = ac
        save_config(cfg)

        # 通知全局配置窗口刷新卡片摘要
        try:
            AppKit.NSNotificationCenter.defaultCenter().postNotificationName_object_(
                "ApiAccountingConfigDidChange", self)
        except Exception:
            pass

        self.orderOut_(None)
