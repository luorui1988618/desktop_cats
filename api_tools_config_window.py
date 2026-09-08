# api_tools_config_window.py
# 全局配置「API 工具 / Tool 快捷命令」管理窗：集中增删改「模型通过 tool_calls 调用」的聊天唤醒词命令。
# 配置归配置：触发词与目标 Agent 全部存于 config.json 的 `tool_commands`，
# 由聊天窗口 _resolve_api_tool_agent 实时读取（改完下次发消息即生效，无需重启）。
# 与「技能快捷命令」（@报表 / @记账 等）区分：本窗只管 API-Tool 类命令。
import AppKit
import Foundation
import objc
import json
from config import load_config, save_config


class ApiToolsConfigWindow(AppKit.NSWindow):
    def initWithController_(self, controller):
        self = objc.super(ApiToolsConfigWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 620, 480),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.controller = controller
        self.setTitle_("API 工具 / Tool 快捷命令")
        self.setReleasedWhenClosed_(False)
        self.setLevel_(AppKit.NSFloatingWindowLevel)

        self._cmds = []
        self._rows = []          # 每行 NSView 列表，仅用于定位/重建
        self._row_meta = []      # 每行子控件引用 {enabled,trigger,agent,desc}（不能挂在 NSView 上）
        self._scroll = None
        self._rows_container = None

        self._buildUI()
        self.center()
        self.makeKeyAndOrderFront_(None)
        self.orderFrontRegardless()
        return self

    # ---------- 构建 UI ----------
    def _buildUI(self):
        w, h = 620, 480
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, w, h))
        content.setFlipped_(True)

        # 顶部说明
        hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(20, 16, w - 40, 44))
        hint.setStringValue_(
            "以下为「模型通过 tool_calls 写库」的聊天唤醒词命令（如 @ai记账）。\n"
            "触发词与目标 Agent 存于 config.json → tool_commands，改完下次发消息即生效。")
        hint.setMaximumNumberOfLines_(2)
        hint.setBezeled_(False)
        hint.setDrawsBackground_(False)
        hint.setEditable_(False)
        hint.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        content.addSubview_(hint)

        # 列标题
        headers = [("", 20), ("触发词", 90), ("目标 Agent", 240), ("说明", 410)]
        for title, x in headers:
            if not title:
                continue
            hl = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x, 70, 150, 16))
            hl.setStringValue_(title)
            hl.setBezeled_(False)
            hl.setDrawsBackground_(False)
            hl.setEditable_(False)
            hl.setFont_(AppKit.NSFont.systemFontOfSize_(10))
            hl.setTextColor_(AppKit.NSColor.secondaryLabelColor())
            content.addSubview_(hl)

        # 滚动容器（命令列表）
        scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(20, 92, w - 40, h - 180))
        scroll.setHasVerticalScroller_(True)
        scroll.setHasHorizontalScroller_(False)
        scroll.setBorderType_(AppKit.NSBezelBorder)
        container = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, w - 40, 10))
        container.setFlipped_(True)
        scroll.setDocumentView_(container)
        content.addSubview_(scroll)
        self._scroll = scroll
        self._rows_container = container

        # 底部：添加 / 取消 / 保存
        add = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(20, h - 70, 130, 30))
        add.setTitle_("+ 添加命令")
        add.setBezelStyle_(AppKit.NSBezelStyleRounded)
        add.setTarget_(self)
        add.setAction_("addRow:")
        content.addSubview_(add)

        cancel = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(w - 220, h - 70, 90, 30))
        cancel.setTitle_("取消")
        cancel.setBezelStyle_(AppKit.NSBezelStyleRounded)
        cancel.setTarget_(self)
        cancel.setAction_("cancel:")
        content.addSubview_(cancel)

        save = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(w - 120, h - 70, 100, 30))
        save.setTitle_("保存")
        save.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save.setTarget_(self)
        save.setAction_("save:")
        content.addSubview_(save)

        self.setContentView_(content)

        self._load_cmds()
        self._rebuild_rows()

    def _agent_ids(self):
        try:
            return [a.get("id", "") for a in load_config().get("agents", []) if a.get("id")]
        except Exception:
            return []

    def _load_cmds(self):
        cfg = load_config()
        raw = cfg.get("tool_commands") or []
        self._cmds = []
        for c in raw:
            if isinstance(c, dict):
                self._cmds.append({
                    "trigger": (c.get("trigger") or "").strip(),
                    "agent": (c.get("agent") or "").strip(),
                    "description": c.get("description", "") or "",
                    "enabled": bool(c.get("enabled", True)),
                })

    def _rebuild_rows(self):
        for v in list(self._rows_container.subviews()):
            v.removeFromSuperview()
        self._rows = []
        self._row_meta = []
        agent_ids = self._agent_ids()
        y = 4
        row_h = 36
        for i, cmd in enumerate(self._cmds):
            row, meta = self._make_row(i, cmd, agent_ids, y)
            self._rows_container.addSubview_(row)
            self._rows.append(row)
            self._row_meta.append(meta)
            y += row_h + 4
        self._rows_container.setFrame_(Foundation.NSMakeRect(0, 0, self._rows_container.frame().size.width, max(y, 1)))
        # 刷新 scroll 文档视图高度
        self._scroll.setDocumentView_(self._rows_container)

    def _make_row(self, idx, cmd, agent_ids, y):
        row = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, self._rows_container.frame().size.width, 36))

        # 启用开关
        box = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(0, 6, 60, 22))
        box.setButtonType_(AppKit.NSButtonTypeSwitch)
        box.setTitle_("启用")
        box.setState_(AppKit.NSOnState if cmd.get("enabled", True) else AppKit.NSOffState)
        row.addSubview_(box)

        # 触发词
        trig = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(70, 6, 150, 24))
        trig.setStringValue_(cmd.get("trigger", ""))
        trig.setBezeled_(True)
        trig.setDrawsBackground_(True)
        trig.setEditable_(True)
        trig.setPlaceholderString_("@命令")
        row.addSubview_(trig)

        # 目标 Agent
        popup = AppKit.NSPopUpButton.alloc().initWithFrame_pullsDown_(Foundation.NSMakeRect(230, 6, 150, 24), False)
        ids = list(agent_ids)
        if cmd.get("agent") and cmd.get("agent") not in ids:
            ids = [cmd.get("agent")] + ids
        if not ids:
            ids = [""]
        popup.removeAllItems()
        popup.addItemsWithTitles_(ids)
        if cmd.get("agent") in ids:
            popup.selectItemWithTitle_(cmd.get("agent"))
        row.addSubview_(popup)

        # 说明
        desc = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(390, 6, row.frame().size.width - 390 - 36, 24))
        desc.setStringValue_(cmd.get("description", ""))
        desc.setBezeled_(True)
        desc.setDrawsBackground_(True)
        desc.setEditable_(True)
        desc.setPlaceholderString_("可选说明")
        row.addSubview_(desc)

        # 删除
        del_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(row.frame().size.width - 32, 6, 28, 24))
        del_btn.setTitle_("×")
        del_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        del_btn.setTarget_(self)
        del_btn.setAction_("deleteRow:")
        # 删除按钮的 RepresentedObject 改为 row index（外部 _row_meta 替代 row._xxx）
        # ⚠️ PyObjC 不允许对 NSView 实例动态挂 Python 属性（ivar 内存布局敏感 → AttributeError），
        # 因此所有子控件引用统一存到外部 list dict，不在 row 上挂 _enabled/_trigger/...。
        del_btn.setRepresentedObject_(idx)
        row.addSubview_(del_btn)

        meta = {
            "enabled": box,
            "trigger": trig,
            "agent": popup,
            "desc": desc,
        }
        return row, meta

    # ---------- 动作 ----------
    def addRow_(self, sender):
        agent_ids = self._agent_ids()
        first = agent_ids[0] if agent_ids else ""
        self._cmds.append({"trigger": "@", "agent": first, "description": "", "enabled": True})
        self._rebuild_rows()

    def deleteRow_(self, sender):
        idx = sender.representedObject()
        try:
            idx = int(idx)
            if 0 <= idx < len(self._cmds):
                self._cmds.pop(idx)
                self._rebuild_rows()
        except Exception as e:
            print(f"[WARN] deleteRow 失败：{e}")

    def cancel_(self, sender):
        self.orderOut_(None)

    def save_(self, sender):
        # 从每行控件回读（控件引用在外部 _row_meta，不在 row 上）
        out = []
        errors = []
        seen = {}
        for meta in self._row_meta:
            enabled = meta["enabled"].state() == AppKit.NSOnState
            trigger = (meta["trigger"].stringValue() or "").strip()
            agent = meta["agent"].titleOfSelectedItem() or ""
            desc = (meta["desc"].stringValue() or "").strip()
            if not trigger:
                errors.append("存在空的触发词，请补全或删除该行")
                continue
            if not agent:
                errors.append(f"命令「{trigger}」未选择目标 Agent")
                continue
            if trigger in seen:
                errors.append(f"触发词重复：{trigger}")
            seen[trigger] = True
            out.append({
                "trigger": trigger,
                "agent": agent,
                "description": desc,
                "enabled": enabled,
            })

        if errors:
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_("输入有误")
            alert.setInformativeText_("\n".join(errors))
            alert.addButtonWithTitle_("知道了")
            alert.runModal()
            return

        cfg = load_config()
        cfg["tool_commands"] = out
        save_config(cfg)

        try:
            AppKit.NSNotificationCenter.defaultCenter().postNotificationName_object_(
                "ApiToolsConfigDidChange", self)
        except Exception:
            pass

        self.orderOut_(None)
