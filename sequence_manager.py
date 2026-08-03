# sequence_manager.py
import AppKit
import Foundation
import objc
from assets_loader import get_available_actions, load_sequences, save_sequences

class StepEditor:
    """步骤编辑窗口"""
    def __init__(self, pet, steps, callback):
        self.pet = pet
        self.steps = steps[:]   # 副本
        self.callback = callback

        # 宽度、高度加倍
        self.window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 840, 760),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        self.window.setTitle_("编辑步骤")
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 820, 720))
        content.setFlipped_(True)

        # 滚动区域
        self.scroll_view = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(15, 50, 790, 620))
        self.scroll_view.setHasVerticalScroller_(True)
        content.addSubview_(self.scroll_view)

        self.list_view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 770, 10))
        self.list_view.setFlipped_(True)
        self.scroll_view.setDocumentView_(self.list_view)

        # 底部按钮
        add_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(15, 10, 100, 30))
        add_btn.setTitle_("新增")
        add_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        add_btn.setTarget_(self)
        add_btn.setAction_("addRow:")
        content.addSubview_(add_btn)

        save_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(705, 10, 100, 30))
        save_btn.setTitle_("保存并关闭")
        save_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save_btn.setTarget_(self)
        save_btn.setAction_("saveAndClose:")
        content.addSubview_(save_btn)

        self.window.setContentView_(content)
        self.window.center()

        self.rows = []
        self._rebuild()
        self.window.makeKeyAndOrderFront_(None)

    def _rebuild(self):
        # 清除旧视图
        for sub in self.list_view.subviews():
            sub.removeFromSuperview()
        self.rows = []

        y = 5
        row_height = 35   # 适当加高
        available_width = 770  # 列表视图宽度
        # 控件重新布局，宽度充分利用
        popup_width = 280
        stepper_x = popup_width + 20
        label_width = 40
        btn_gap = 35   # 每个小按钮之间的间距
        # 步进器 + 标签
        stepper_w = 20
        up_btn_w = 30
        down_btn_w = 30
        del_btn_w = 30

        for idx, (action, count) in enumerate(self.steps):
            row = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, available_width, row_height))

            # 动作弹出按钮
            action_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(10, 3, popup_width, 25))
            available = get_available_actions(self.pet.system_name)
            action_popup.addItemsWithTitles_(available)
            if action in available:
                action_popup.selectItemWithTitle_(action)
            else:
                action_popup.selectItemAtIndex_(0)
            row.addSubview_(action_popup)

            # 频次标签
            freq_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(stepper_x, 8, label_width, 20))
            freq_label.setStringValue_(str(count))
            freq_label.setBezeled_(False)
            freq_label.setDrawsBackground_(False)
            freq_label.setEditable_(False)
            freq_label.setSelectable_(False)
            freq_label.setTag_(idx)
            row.addSubview_(freq_label)

            # 步进器
            stepper = AppKit.NSStepper.alloc().initWithFrame_(Foundation.NSMakeRect(stepper_x + label_width, 3, stepper_w, 25))
            stepper.setMinValue_(0)
            stepper.setMaxValue_(999)
            stepper.setIntValue_(count)
            stepper.setValueWraps_(False)
            stepper.setIncrement_(1)
            stepper.setTarget_(self)
            stepper.setAction_("stepperChanged:")
            stepper.setTag_(idx)
            row.addSubview_(stepper)

            # 按钮组起始 X
            btn_x = stepper_x + label_width + stepper_w + 20

            up_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(btn_x, 3, up_btn_w, 25))
            up_btn.setTitle_("▲")
            up_btn.setBezelStyle_(AppKit.NSBezelStyleSmallSquare)
            up_btn.setTarget_(self)
            up_btn.setAction_("moveUp:")
            up_btn.setTag_(idx)
            row.addSubview_(up_btn)

            down_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(btn_x + btn_gap, 3, down_btn_w, 25))
            down_btn.setTitle_("▼")
            down_btn.setBezelStyle_(AppKit.NSBezelStyleSmallSquare)
            down_btn.setTarget_(self)
            down_btn.setAction_("moveDown:")
            down_btn.setTag_(idx)
            row.addSubview_(down_btn)

            del_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(btn_x + btn_gap*2, 3, del_btn_w, 25))
            del_btn.setTitle_("✕")
            del_btn.setBezelStyle_(AppKit.NSBezelStyleSmallSquare)
            del_btn.setTarget_(self)
            del_btn.setAction_("deleteRow:")
            del_btn.setTag_(idx)
            row.addSubview_(del_btn)

            self.list_view.addSubview_(row)
            self.rows.append((row, action_popup, stepper, freq_label))
            y += row_height + 5

        self.list_view.setFrame_(Foundation.NSMakeRect(0, 0, available_width, max(y, 30)))

    def stepperChanged_(self, sender):
        idx = sender.tag()
        for _, _, stepper, label in self.rows:
            if stepper.tag() == idx:
                label.setStringValue_(str(sender.intValue()))
                self.steps = self._read_rows()
                break

    def _read_rows(self):
        seq = []
        for _, popup, stepper, _ in self.rows:
            action = popup.titleOfSelectedItem()
            count = stepper.intValue()
            seq.append((action, count))
        return seq

    def addRow_(self, sender):
        actions = get_available_actions(self.pet.system_name)
        if actions:
            self.steps.append((actions[0], 0))
            self._rebuild()

    def moveUp_(self, sender):
        idx = sender.tag()
        if idx > 0:
            self.steps = self._read_rows()
            self.steps[idx], self.steps[idx-1] = self.steps[idx-1], self.steps[idx]
            self._rebuild()

    def moveDown_(self, sender):
        idx = sender.tag()
        if idx < len(self.steps)-1:
            self.steps = self._read_rows()
            self.steps[idx], self.steps[idx+1] = self.steps[idx+1], self.steps[idx]
            self._rebuild()

    def deleteRow_(self, sender):
        idx = sender.tag()
        if 0 <= idx < len(self.steps):
            self.steps = self._read_rows()
            del self.steps[idx]
            self._rebuild()

    def saveAndClose_(self, sender):
        new_steps = self._read_rows()
        self.callback(new_steps)
        self.window.close()


class SequenceManagerWindow(AppKit.NSWindow):
    """动作序列管理窗口"""
    def initWithPet_view_(self, pet, pet_view):
        # 窗口加倍
        self = objc.super(SequenceManagerWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 1200, 800),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.pet = pet
        self.pet_view = pet_view
        self.setTitle_("动作序列管理 - " + pet.display_name)
        self.setReleasedWhenClosed_(False)
        self._build()
        self.center()
        self.makeKeyAndOrderFront_(None)
        return self

    def _build(self):
        # 顶层容器，预留顶部按钮区域
        container = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 1180, 780))
        container.setFlipped_(True)

        # 顶部新增按钮
        add_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(10, 10, 100, 30))
        add_btn.setTitle_("新增序列")
        add_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        add_btn.setTarget_(self)
        add_btn.setAction_("addSequence:")
        container.addSubview_(add_btn)

        # 滚动区域，剩余空间
        scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 50, 1180, 720))
        scroll.setHasVerticalScroller_(True)
        scroll.setBorderType_(AppKit.NSBezelBorder)

        self.cardContainer = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 1160, 100))
        self.cardContainer.setFlipped_(True)
        scroll.setDocumentView_(self.cardContainer)

        container.addSubview_(scroll)
        self.setContentView_(container)
        self._refresh()

    def _refresh(self):
        for sub in self.cardContainer.subviews():
            sub.removeFromSuperview()

        sequences = load_sequences(self.pet.system_name)
        y = 10
        card_width = self.cardContainer.frame().size.width - 40   # 自适应

        for idx, seq in enumerate(sequences):
            card = self._create_card(seq, idx, y, card_width)
            self.cardContainer.addSubview_(card)
            y += card.frame().size.height + 10

        # 设置容器高度
        self.cardContainer.setFrame_(Foundation.NSMakeRect(0, 0, card_width + 40, max(y + 10, 100)))

    def _create_card(self, seq, idx, y, card_width):
        card = AppKit.NSBox.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, card_width, 100))
        card.setTitlePosition_(AppKit.NSNoTitle)
        card.setBoxType_(AppKit.NSBoxCustom)
        card.setBorderColor_(AppKit.NSColor.gridColor())
        card.setBorderWidth_(1)
        card.setCornerRadius_(6)
        cv = AppKit.NSView.alloc().initWithFrame_(card.contentView().bounds())
        card.setContentView_(cv)

        # 名称标签
        name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 70, 200, 20))
        name_label.setStringValue_(f"名称：{seq['name']}")
        name_label.setBezeled_(False)
        name_label.setDrawsBackground_(False)
        name_label.setEditable_(False)
        cv.addSubview_(name_label)

        # 预览文本：多行显示，折行不省略
        preview = " → ".join(f"{a}×{c}" for a, c in seq["steps"])
        preview_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 30, card_width - 170, 40))
        preview_label.setStringValue_(preview)
        preview_label.setBezeled_(False)
        preview_label.setDrawsBackground_(False)
        preview_label.setEditable_(False)
        preview_label.setSelectable_(False)
        preview_label.setLineBreakMode_(AppKit.NSLineBreakByWordWrapping)
        preview_label.setMaximumNumberOfLines_(0)   # 不限制行数
        cv.addSubview_(preview_label)

        # 按钮区域
        btn_y = 10
        btn_x = card_width - 160   # 右对齐
        edit_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(btn_x, btn_y, 50, 28))
        edit_btn.setTitle_("编辑")
        edit_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        edit_btn.setTarget_(self)
        edit_btn.setAction_("editSequence:")
        edit_btn.setTag_(idx)
        cv.addSubview_(edit_btn)

        rename_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(btn_x + 55, btn_y, 50, 28))
        rename_btn.setTitle_("改名")
        rename_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        rename_btn.setTarget_(self)
        rename_btn.setAction_("renameSequence:")
        rename_btn.setTag_(idx)
        cv.addSubview_(rename_btn)

        del_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(btn_x + 110, btn_y, 50, 28))
        del_btn.setTitle_("删除")
        del_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        del_btn.setTarget_(self)
        del_btn.setAction_("deleteSequence:")
        del_btn.setTag_(idx)
        cv.addSubview_(del_btn)

        return card

    def addSequence_(self, sender):
        seqs = load_sequences(self.pet.system_name)
        name = f"新序列{len(seqs)+1}"
        seqs.append({"name": name, "steps": []})
        save_sequences(self.pet.system_name, seqs)
        self.pet.reload_sequences()
        self._refresh()

    def editSequence_(self, sender):
        idx = sender.tag()
        seqs = load_sequences(self.pet.system_name)
        seq = seqs[idx]
        def callback(new_steps):
            seq["steps"] = new_steps
            save_sequences(self.pet.system_name, seqs)
            self.pet.reload_sequences()
            self._refresh()
        StepEditor(self.pet, seq["steps"], callback)

    def renameSequence_(self, sender):
        idx = sender.tag()
        seqs = load_sequences(self.pet.system_name)
        seq = seqs[idx]
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("重命名序列")
        alert.addButtonWithTitle_("确定")
        alert.addButtonWithTitle_("取消")
        input_field = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 200, 24))
        input_field.setStringValue_(seq["name"])
        alert.setAccessoryView_(input_field)
        if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
            new_name = input_field.stringValue().strip()
            if new_name:
                seq["name"] = new_name
                save_sequences(self.pet.system_name, seqs)
                self.pet.reload_sequences()
                self._refresh()

    def deleteSequence_(self, sender):
        idx = sender.tag()
        seqs = load_sequences(self.pet.system_name)
        del seqs[idx]
        save_sequences(self.pet.system_name, seqs)
        self.pet.reload_sequences()
        self._refresh()
