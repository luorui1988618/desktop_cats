# chat_shortcuts_window.py
"""聊天快捷入口统一配置窗口（方案 C）。

替代原先的 SkillManagerWindow（管 skills.trigger/启用）与 ApiToolsConfigWindow
（管 tool_commands）。一张表同时管理「技能」与「API 工具」两类聊天触发词，
按 target_type 决定路由目标，保存时通过 chat_shortcuts.save_chat_shortcuts 双向同步回写。

PyObjC 约束：NSView 子类实例不允许动态挂 Python 属性，所有行内子控件引用统一存到
外部 self._row_meta 列表（dict），Save 时从 _row_meta 读回，不在 row 上挂 _xxx。
"""
import AppKit
import Foundation
import objc

from config import load_config, save_config
from chat_shortcuts import (
    get_chat_shortcuts,
    save_chat_shortcuts,
    SKILL_TYPE_TO_ID,
    skill_label,
    agent_label,
)


class ChatShortcutsWindow(AppKit.NSWindow):
    def initWithController_(self, controller):
        self = objc.super(ChatShortcutsWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 600, 440),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered,
            False,
        )
        if self is None:
            return None
        self.controller = controller
        # PyObjC 铁律：NSColor 引用必须存 self（否则临时对象被回收 → CGColor use-after-free）。
        # 注意：动态系统色（windowBackgroundColor / separatorColor 等）不能直接传给 CALayer
        # 的 setBackgroundColor_，会抛 "depythonifying 'pointer', got 'NSDynamicSystemColor'"，
        # 必须显式 .CGColor() 解析。
        self._row_bg_color = AppKit.NSColor.windowBackgroundColor()
        self._row_border_color = AppKit.NSColor.separatorColor()
        self.setReleasedWhenClosed_(False)
        self.setTitle_("聊天快捷入口")
        self._entries = list(get_chat_shortcuts())
        self._row_meta = []  # 每行子控件引用 {trigger,label,type,target,desc,enabled,delete}
        self._buildUI()
        self.center()
        self.makeKeyAndOrderFront_(None)
        return self

    def _buildUI(self):
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 580, 420))
        content.setFlipped_(True)

        hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 10, 560, 20))
        hint.setStringValue_("统一管理所有聊天触发词（技能 / API 工具）。改完下次发消息即生效，无需重启。")
        hint.setBezeled_(False)
        hint.setDrawsBackground_(False)
        hint.setEditable_(False)
        hint.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        content.addSubview_(hint)

        scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 36, 580, 344))
        scroll.setHasVerticalScroller_(True)
        scroll.setBorderType_(AppKit.NSBezelBorder)
        self.doc = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 560, 100))
        self.doc.setFlipped_(True)
        scroll.setDocumentView_(self.doc)
        content.addSubview_(scroll)

        self.setContentView_(content)
        self._rebuild_list()

        # 底部按钮
        add_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(10, 388, 110, 28))
        add_btn.setTitle_("+ 添加")
        add_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        add_btn.setTarget_(self)
        add_btn.setAction_("addRow:")
        content.addSubview_(add_btn)

        cancel_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(410, 388, 80, 28))
        cancel_btn.setTitle_("取消")
        cancel_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        cancel_btn.setTarget_(self)
        cancel_btn.setAction_("cancel:")
        content.addSubview_(cancel_btn)

        save_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(500, 388, 80, 28))
        save_btn.setTitle_("保存")
        save_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save_btn.setKeyEquivalent_("\r")
        save_btn.setTarget_(self)
        save_btn.setAction_("save:")
        content.addSubview_(save_btn)

    # ---------- 列表重建 ----------
    def _rebuild_list(self):
        for sub in self.doc.subviews():
            sub.removeFromSuperview()
        self._row_meta = []
        y = 0
        row_h = 78
        for idx, entry in enumerate(self._entries):
            row = self._make_row(idx, entry, y, row_h)
            self.doc.addSubview_(row)
            y += row_h + 6
        self.doc.setFrame_(Foundation.NSMakeRect(0, 0, 560, max(y, 40)))

    def _make_row(self, idx, entry, y, row_h):
        row = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 560, row_h))
        row.setWantsLayer_(True)
        row.layer().setBackgroundColor_(self._row_bg_color.CGColor())
        row.layer().setBorderWidth_(0.5)
        row.layer().setBorderColor_(self._row_border_color.CGColor())
        row.layer().setCornerRadius_(6)

        cfg = load_config()

        def mk_field(x, w, y_off, ph=""):
            f = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x, y_off, w, 22))
            f.setBezeled_(True)
            f.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
            f.setFont_(AppKit.NSFont.systemFontOfSize_(11))
            if ph:
                f.setPlaceholderString_(ph)
            return f

        # 第一行：触发词 / 显示名 / 目标类型 / 目标 ID
        trig = mk_field(10, 110, 6, "@触发词")
        trig.setStringValue_(entry.get("trigger", ""))
        row.addSubview_(trig)

        label = mk_field(130, 110, 6, "显示名")
        label.setStringValue_(entry.get("label", ""))
        row.addSubview_(label)

        type_pop = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(250, 6, 100, 22))
        type_pop.addItemsWithTitles_(["agent_tool", "skill"])
        type_pop.selectItemWithTitle_(entry.get("target_type", "agent_tool"))
        type_pop.setTarget_(self)
        type_pop.setAction_("typeChanged:")
        # ⚠️ 必须用 setTag_ 而非 setRepresentedObject_：NSPopUpButton 的 representedObject()
        # 会随选中项变化被重置为「所选 menu item 的 representedObject」（未设即为 None），
        # 导致用户一切换类型，typeChanged: 收到 idx=None 而静默失效。tag() 不受选中影响。
        type_pop.setTag_(idx)
        row.addSubview_(type_pop)

        target_pop = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(360, 6, 190, 22))
        row.addSubview_(target_pop)

        # 第二行：说明 / 启用 / 删除
        desc = mk_field(10, 400, 38, "说明（可选）")
        desc.setStringValue_(entry.get("description", ""))
        row.addSubview_(desc)

        enabled = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(420, 38, 70, 22))
        enabled.setButtonType_(AppKit.NSSwitchButton)
        enabled.setTitle_("启用")
        enabled.setState_(AppKit.NSOnState if entry.get("enabled", True) else AppKit.NSOffState)
        row.addSubview_(enabled)

        del_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(500, 38, 50, 22))
        del_btn.setTitle_("删除")
        del_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        del_btn.setTarget_(self)
        del_btn.setAction_("deleteRow:")
        del_btn.setTag_(idx)
        row.addSubview_(del_btn)

        meta = {"trigger": trig, "label": label, "type": type_pop,
                "target": target_pop, "desc": desc, "enabled": enabled}
        self._row_meta.append(meta)

        # 填充目标下拉（依赖 type）
        self._fill_target_popup(target_pop, entry.get("target_type", "agent_tool"),
                                entry.get("target_id", ""))
        return row

    def _fill_target_popup(self, popup, type_, selected_id):
        cfg = load_config()
        popup.removeAllItems()
        if type_ == "skill":
            opts = []
            for s in cfg.get("skills", []) or []:
                t = s.get("type", "")
                opts.append((skill_label(s), SKILL_TYPE_TO_ID.get(t, t + "_skill")))
        else:
            opts = [(agent_label(cfg, a.get("id", "")), a.get("id", ""))
                    for a in cfg.get("agents", []) or []]
        if not opts:
            opts = [("(无可用目标)", "")]
        for title, val in opts:
            popup.addItemWithTitle_(title)
            popup.lastItem().setRepresentedObject_(val)
        for i, (t, v) in enumerate(opts):
            if v == selected_id:
                popup.selectItemAtIndex_(i)
                break

    # ---------- 动作 ----------
    def typeChanged_(self, sender):
        # 行号走 tag()（见 _make_row 注释：representedObject() 会被选中操作重置）
        idx = sender.tag()
        if idx is None or idx < 0 or idx >= len(self._entries):
            return
        new_type = sender.titleOfSelectedItem()
        self._entries[idx]["target_type"] = new_type
        # 默认选第一个目标
        meta = self._row_meta[idx]
        first_id = ""
        cfg = load_config()
        if new_type == "skill":
            for s in cfg.get("skills", []) or []:
                t = s.get("type", "")
                first_id = SKILL_TYPE_TO_ID.get(t, t + "_skill")
                break
        else:
            for a in cfg.get("agents", []) or []:
                first_id = a.get("id", "")
                break
        self._entries[idx]["target_id"] = first_id
        self._fill_target_popup(meta["target"], new_type, first_id)

    def addRow_(self, sender):
        cfg = load_config()
        first_agent = ""
        for a in cfg.get("agents", []) or []:
            first_agent = a.get("id", "")
            break
        self._entries.append({
            "trigger": "@",
            "label": "",
            "target_type": "agent_tool",
            "target_id": first_agent,
            "description": "",
            "enabled": True,
        })
        self._rebuild_list()

    def deleteRow_(self, sender):
        idx = sender.tag()
        if idx is None or idx < 0 or idx >= len(self._entries):
            return
        del self._entries[idx]
        self._rebuild_list()

    def cancel_(self, sender):
        self.orderOut_(None)

    def save_(self, sender):
        # 从 _row_meta 读回每行
        new_entries = []
        errors = []
        seen = set()
        for idx, meta in enumerate(self._row_meta):
            trig = (meta["trigger"].stringValue() or "").strip()
            if not trig:
                errors.append(f"第 {idx+1} 行触发词为空")
                continue
            if not trig.startswith("@"):
                errors.append(f"触发词「{trig}」必须以 @ 开头")
                continue
            if trig in seen:
                errors.append(f"触发词重复：{trig}")
                continue
            seen.add(trig)
            titem = meta["target"].selectedItem()
            target_id = titem.representedObject() if titem else ""
            if not target_id:
                errors.append(f"「{trig}」未选择目标")
                continue
            new_entries.append({
                "trigger": trig,
                "label": (meta["label"].stringValue() or "").strip(),
                "target_type": meta["type"].titleOfSelectedItem(),
                "target_id": target_id,
                "description": (meta["desc"].stringValue() or "").strip(),
                "enabled": meta["enabled"].state() == AppKit.NSOnState,
            })
        if errors:
            AppKit.NSAlert.alertWithMessageText_defaultButton_alternateButton_otherButton_message_(
                "无法保存", "好", None, None, "\n".join(errors)).runModal()
            return

        save_chat_shortcuts(new_entries)
        AppKit.NSNotificationCenter.defaultCenter().postNotificationName_object_(
            "ChatShortcutsDidChange", self)
        self.orderOut_(None)
