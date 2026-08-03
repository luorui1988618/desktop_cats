# model_manager.py
import AppKit
import Foundation
import objc
from config import load_models, save_models

class ModelManagerWindow(AppKit.NSWindow):
    def initWithController_(self, controller):
        self = objc.super(ModelManagerWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 760, 550),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.controller = controller
        self.setTitle_("模型管理")
        self.setReleasedWhenClosed_(False)

        self._curModel = None
        self._curIdx = 0
        self._curY = 0
        self._curCardWidth = 720
        self._editIdx = None
        self._editModel = None

        self._buildUI()
        self.center()
        self.makeKeyAndOrderFront_(None)
        return self

    def _buildUI(self):
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 740, 530))
        content.setFlipped_(True)

        add_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(10, 10, 100, 30))
        add_btn.setTitle_("新建模型")
        add_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        add_btn.setTarget_(self)
        add_btn.setAction_("addModel:")
        content.addSubview_(add_btn)

        scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 50, 740, 480))
        scroll.setHasVerticalScroller_(True)
        scroll.setBorderType_(AppKit.NSBezelBorder)

        self.cardContainer = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 720, 100))
        self.cardContainer.setFlipped_(True)
        scroll.setDocumentView_(self.cardContainer)
        content.addSubview_(scroll)

        self.setContentView_(content)
        self._refreshCards()

    def _refreshCards(self):
        for sub in self.cardContainer.subviews():
            sub.removeFromSuperview()
        models = load_models()
        y = 10
        card_width = 720
        for idx, model in enumerate(models):
            self._curModel = model
            self._curIdx = idx
            self._curY = y
            self._curCardWidth = card_width
            card = self._createCard()
            self.cardContainer.addSubview_(card)
            y += card.frame().size.height + 10
        self.cardContainer.setFrame_(Foundation.NSMakeRect(0, 0, card_width, max(y, 100)))

    def _createCard(self):
        model = self._curModel
        idx = self._curIdx
        y = self._curY
        card_width = self._curCardWidth

        card = AppKit.NSBox.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, card_width, 110))
        card.setTitlePosition_(AppKit.NSNoTitle)
        card.setBoxType_(AppKit.NSBoxCustom)
        card.setBorderColor_(AppKit.NSColor.gridColor())
        card.setBorderWidth_(1)
        card.setCornerRadius_(6)
        cv = AppKit.NSView.alloc().initWithFrame_(card.contentView().bounds())
        card.setContentView_(cv)

        # 第一行：模型名称 + 默认标记
        is_default = model.get("default", False)
        name_str = f"名称：{model['name']}"
        if is_default:
            name_str += "  ★默认"
        name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 85, 400, 16))
        name_label.setStringValue_(name_str)
        name_label.setBezeled_(False)
        name_label.setDrawsBackground_(False)
        name_label.setEditable_(False)
        if is_default:
            name_label.setTextColor_(AppKit.NSColor.systemBlueColor())
        cv.addSubview_(name_label)

        # 第二行：模型ID
        model_id_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 65, 300, 16))
        model_id_label.setStringValue_(f"模型ID：{model.get('model_id', '未设置')}")
        model_id_label.setBezeled_(False)
        model_id_label.setDrawsBackground_(False)
        model_id_label.setEditable_(False)
        cv.addSubview_(model_id_label)

        # 第三行：API地址
        api_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 45, 400, 16))
        api_label.setStringValue_(f"API：{model['api_url']}")
        api_label.setBezeled_(False)
        api_label.setDrawsBackground_(False)
        api_label.setEditable_(False)
        cv.addSubview_(api_label)

        # 第四行：秘钥、启用、回复字数
        key_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 25, 150, 16))
        key_label.setStringValue_(f"秘钥：{'*' * 8 if model['api_key'] else '(未设置)'}")
        key_label.setBezeled_(False)
        key_label.setDrawsBackground_(False)
        key_label.setEditable_(False)
        cv.addSubview_(key_label)

        # 启用复选框
        enabled_checkbox = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(160, 22, 80, 22))
        enabled_checkbox.setButtonType_(AppKit.NSSwitchButton)
        enabled_checkbox.setTitle_("启用")
        enabled_checkbox.setState_(
            AppKit.NSControlStateValueOn if model.get("enabled", False) else AppKit.NSControlStateValueOff)
        enabled_checkbox.setTarget_(self)
        enabled_checkbox.setAction_("toggleModelEnabled:")
        enabled_checkbox.setTag_(idx)
        cv.addSubview_(enabled_checkbox)

        reply_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(250, 25, 120, 16))
        reply_label.setStringValue_(f"回复字数：{model.get('max_reply_tokens', 30)}")
        reply_label.setBezeled_(False)
        reply_label.setDrawsBackground_(False)
        reply_label.setEditable_(False)
        cv.addSubview_(reply_label)

        # 右侧按钮
        btn_y = 35
        btn_x = card_width - 330  # 调整起始位置，为“设为默认”按钮腾空间

        edit_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(btn_x, btn_y, 50, 28))
        edit_btn.setTitle_("编辑")
        edit_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        edit_btn.setTarget_(self)
        edit_btn.setAction_("editModel:")
        edit_btn.setTag_(idx)
        cv.addSubview_(edit_btn)

        del_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(btn_x + 60, btn_y, 50, 28))
        del_btn.setTitle_("删除")
        del_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        del_btn.setTarget_(self)
        del_btn.setAction_("deleteModel:")
        del_btn.setTag_(idx)
        cv.addSubview_(del_btn)

        copy_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(btn_x + 120, btn_y, 80, 28))
        copy_btn.setTitle_("复制秘钥")
        copy_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        copy_btn.setTarget_(self)
        copy_btn.setAction_("copyKey:")
        copy_btn.setTag_(idx)
        cv.addSubview_(copy_btn)

        # “设为默认”按钮
        default_btn_title = "✓ 已默认" if is_default else "设为默认"
        default_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(btn_x + 210, btn_y, 90, 28))
        default_btn.setTitle_(default_btn_title)
        default_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        default_btn.setTarget_(self)
        default_btn.setAction_("setDefaultModel:")
        default_btn.setTag_(idx)
        # 未启用的模型不能设为默认（或设为默认时自动启用，此处先限制）
        if not model.get("enabled", False):
            default_btn.setEnabled_(False)
        cv.addSubview_(default_btn)

        return card

    def toggleModelEnabled_(self, sender):
        idx = sender.tag()
        models = load_models()
        if idx < len(models):
            models[idx]["enabled"] = (sender.state() == AppKit.NSControlStateValueOn)
            # 如果禁用了，且该模型是默认，则清除默认标记，让系统自动回退
            if not models[idx]["enabled"] and models[idx].get("default"):
                models[idx]["default"] = False
                # 确保至少有一个启用模型后，可将第一个启用模型设为默认（由 _get_model_for_agent 逻辑自动处理）
            save_models(models)
            self._refreshCards()

    def addModel_(self, sender):
        self._editIdx = None
        self._editModel = None
        self._openEditWindow()

    def editModel_(self, sender):
        idx = sender.tag()
        models = load_models()
        if idx < len(models):
            self._editIdx = idx
            self._editModel = models[idx]
            self._openEditWindow()

    def setDefaultModel_(self, sender):
        idx = sender.tag()
        models = load_models()
        if idx < len(models):
            target = models[idx]
            if not target.get("enabled", False):
                return  # 理论上按钮已禁用，但安全起见
            # 取消其他模型的默认状态
            for m in models:
                m["default"] = False
            # 设定当前为默认
            target["default"] = True
            save_models(models)
            self._refreshCards()

    def _openEditWindow(self):
        edit_idx = self._editIdx
        model_data = self._editModel

        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("编辑模型" if model_data else "新建模型")
        alert.addButtonWithTitle_("保存")
        alert.addButtonWithTitle_("取消")

        view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 450, 370))
        y = 340

        # 模型名称
        name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 90, 25))
        name_label.setStringValue_("模型名称:")
        name_label.setBezeled_(False);
        name_label.setDrawsBackground_(False);
        name_label.setEditable_(False)
        view.addSubview_(name_label)
        name_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(95, y, 340, 25))
        if model_data: name_input.setStringValue_(model_data.get("name", ""))
        view.addSubview_(name_input)
        y -= 35

        # 模型ID
        model_id_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 90, 25))
        model_id_label.setStringValue_("模型ID:")
        model_id_label.setBezeled_(False);
        model_id_label.setDrawsBackground_(False);
        model_id_label.setEditable_(False)
        view.addSubview_(model_id_label)
        model_id_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(95, y, 340, 25))
        if model_data: model_id_input.setStringValue_(model_data.get("model_id", ""))
        view.addSubview_(model_id_input)
        y -= 35

        # API URL
        url_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 90, 25))
        url_label.setStringValue_("API地址:")
        url_label.setBezeled_(False);
        url_label.setDrawsBackground_(False);
        url_label.setEditable_(False)
        view.addSubview_(url_label)
        url_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(95, y, 340, 25))
        if model_data: url_input.setStringValue_(model_data.get("api_url", ""))
        view.addSubview_(url_input)
        y -= 35

        # API Key
        key_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 90, 25))
        key_label.setStringValue_("秘钥:")
        key_label.setBezeled_(False);
        key_label.setDrawsBackground_(False);
        key_label.setEditable_(False)
        view.addSubview_(key_label)
        key_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(95, y, 340, 25))
        if model_data: key_input.setStringValue_(model_data.get("api_key", ""))
        view.addSubview_(key_input)
        y -= 35

        # 启用复选框
        enabled_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 90, 25))
        enabled_label.setStringValue_("启用:")
        enabled_label.setBezeled_(False);
        enabled_label.setDrawsBackground_(False);
        enabled_label.setEditable_(False)
        view.addSubview_(enabled_label)
        enabled_checkbox = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(95, y - 2, 80, 25))
        enabled_checkbox.setButtonType_(AppKit.NSSwitchButton)
        enabled_checkbox.setTitle_("")
        if model_data:
            enabled_checkbox.setState_(
                AppKit.NSControlStateValueOn if model_data.get("enabled", False) else AppKit.NSControlStateValueOff)
        else:
            enabled_checkbox.setState_(AppKit.NSControlStateValueOn)  # 新建默认启用
        view.addSubview_(enabled_checkbox)
        y -= 35

        # 回复字数
        tokens_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 90, 25))
        tokens_label.setStringValue_("回复字数:")
        tokens_label.setBezeled_(False);
        tokens_label.setDrawsBackground_(False);
        tokens_label.setEditable_(False)
        view.addSubview_(tokens_label)
        tokens_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(95, y, 100, 25))
        if model_data:
            tokens_input.setStringValue_(str(model_data.get("max_reply_tokens", 30)))
        else:
            tokens_input.setStringValue_("30")
        view.addSubview_(tokens_input)
        y -= 30

        # ─── 参数建议说明 ───
        tip_title = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 450, 18))
        tip_title.setStringValue_("💡 DeepSeek 模型参数建议（回复字数 / max_tokens）")
        tip_title.setBezeled_(False);
        tip_title.setDrawsBackground_(False)
        tip_title.setEditable_(False)
        tip_title.setFont_(AppKit.NSFont.boldSystemFontOfSize_(11))
        view.addSubview_(tip_title)
        y -= 20

        lines = [
            "deepseek-chat (V3)    | 最小 1   | 推荐 30~200  | 无推理，所有 token 用于回复",
            "deepseek-v4-flash     | 最小 150 | 推荐 200~500 | 推理消耗 token，建议 200+",
            "deepseek-v4-pro       | 最小 150 | 推荐 200~1000 | 同上，长回复可设 1000+"
        ]
        line_height = 16
        for i, text in enumerate(lines):
            line_label = AppKit.NSTextField.alloc().initWithFrame_(
                Foundation.NSMakeRect(0, y - i * line_height, 450, 15))
            line_label.setStringValue_(text)
            line_label.setBezeled_(False);
            line_label.setDrawsBackground_(False)
            line_label.setEditable_(False)
            line_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
            view.addSubview_(line_label)
        y -= len(lines) * line_height + 5

        alert.setAccessoryView_(view)
        if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
            name = name_input.stringValue().strip()
            model_id = model_id_input.stringValue().strip()
            api_url = url_input.stringValue().strip()
            api_key = key_input.stringValue().strip()
            enabled = (enabled_checkbox.state() == AppKit.NSControlStateValueOn)
            max_tokens = int(tokens_input.stringValue()) if tokens_input.stringValue().isdigit() else 30
            if not name or not api_url:
                return

            if not model_id:
                if "deepseek" in api_url.lower():
                    model_id = "deepseek-chat"
                elif "openai" in api_url.lower():
                    model_id = "gpt-3.5-turbo"
                else:
                    model_id = "default"

            models = load_models()
            # 保留原有的 default 标记（除非用户手动编辑了，新建则为 False）
            is_default = model_data.get("default", False) if model_data else False

            new_model = {
                "name": name,
                "model_id": model_id,
                "api_url": api_url,
                "api_key": api_key,
                "enabled": enabled,
                "max_reply_tokens": max_tokens,
                "default": is_default
            }

            if edit_idx is not None:
                models[edit_idx] = new_model
            else:
                models.append(new_model)

            # 如果新建时没有设置默认且无任何默认模型，可将新模型设为默认（可选）
            # if not any(m.get("default") for m in models) and enabled:
            #     new_model["default"] = True

            save_models(models)
            self._refreshCards()

    def deleteModel_(self, sender):
        idx = sender.tag()
        models = load_models()
        if idx < len(models):
            was_default = models[idx].get("default", False)
            del models[idx]
            # 如果删除的是默认模型，且还有剩余启用模型，将第一个启用模型设为默认
            if was_default:
                enabled = [m for m in models if m.get("enabled")]
                if enabled:
                    # 清除所有默认标记后设第一个为默认
                    for m in models:
                        m["default"] = False
                    enabled[0]["default"] = True
            save_models(models)
            self._refreshCards()

    def copyKey_(self, sender):
        idx = sender.tag()
        models = load_models()
        if idx < len(models) and models[idx].get("api_key"):
            pasteboard = AppKit.NSPasteboard.generalPasteboard()
            pasteboard.clearContents()
            pasteboard.setString_forType_(models[idx]["api_key"], AppKit.NSPasteboardTypeString)