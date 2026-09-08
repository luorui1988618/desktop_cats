# api_tool_editor_window.py
# 「AI Tool 工具」完整 GUI 编辑器：管理 config.json → api_tools.tools 中「工具定义」本身。
# 与 api_tools_config_window（管理聊天唤醒词 tool_commands）区分：本窗管「工具是什么、做什么」。
# 工具定义 = name / description / action(内置通用执行器) / action_config(JSON 参数) / system_hint / enabled。
# 代码注册工具（api_tool_registry.REGISTRY 中的 add_accounting_entries 等）为只读展示，不可在配置中编辑。
# 保存后广播 ApiToolDefDidChange（全局设置卡片即时刷新）；模型真正调用需重启应用（reload_config_tools 在模块导入时执行）。
import AppKit
import Foundation
import objc
import json
from config import load_config, save_config

ACTION_CHOICES = ["append_markdown_table", "append_text", "echo"]


def _make_label_field(title, frame):
    """模块级辅助：生成一个只读小标签（避免类内单段 _label 被 PyObjC 当成 OC selector 校验签名）。"""
    lb = AppKit.NSTextField.alloc().initWithFrame_(frame)
    lb.setStringValue_(title)
    lb.setBezeled_(False)
    lb.setDrawsBackground_(False)
    lb.setEditable_(False)
    lb.setFont_(AppKit.NSFont.systemFontOfSize_(10))
    lb.setTextColor_(AppKit.NSColor.secondaryLabelColor())
    return lb


class ApiToolEditorWindow(AppKit.NSWindow):
    def initWithController_(self, controller):
        # 窗口尺寸加高 600→660，给底部按钮 + ScrollView 充足空间
        # 关键修复：旧版 ScrollView 高度 410 装不下 form 620，schema 标签被滚出可视区
        self = objc.super(ApiToolEditorWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 780, 660),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.controller = controller
        self.setTitle_("AI Tool 工具编辑器")
        self.setReleasedWhenClosed_(False)
        self.setLevel_(AppKit.NSFloatingWindowLevel)

        self._tools = {}
        self._code_tools = []
        self._selected = None
        self._list_rows = []
        # 保留 NSColor 引用，避免 CGColor 临时对象被回收导致 use-after-free
        self._sel_color = AppKit.NSColor.selectedControlColor()

        self._load_tools()
        self._buildUI()
        # 默认选中第一个工具（config 优先，其次代码注册）
        names = list(self._tools.keys()) + [c["name"] for c in self._code_tools]
        if names:
            self._select_tool(names[0])
        self.center()
        self.makeKeyAndOrderFront_(None)
        self.orderFrontRegardless()
        return self

    # ---------- 数据加载 ----------
    def _load_tools(self):
        self._tools = {}
        try:
            tools = (load_config().get("api_tools") or {}).get("tools") or {}
            for name, t in tools.items():
                if not isinstance(t, dict):
                    continue
                self._tools[name] = {
                    "name": name,
                    "description": t.get("description", "") or "",
                    "action": t.get("action", "echo"),
                    "action_config": t.get("action_config", {}) or {},
                    "system_hint": t.get("system_hint", "") or "",
                    "schema": t.get("schema", {}) or {},
                    "enabled": bool(t.get("enabled", True)),
                    "editable": True,
                }
        except Exception as e:
            print(f"[WARN] 加载 api_tools.tools 失败：{e}")
        # 代码注册工具（只读展示真实信息：description / schema / 运行时 system_hint）
        try:
            from api_tool_registry import REGISTRY
            for n in REGISTRY:
                if n not in self._tools:
                    reg = REGISTRY[n] or {}
                    schema = reg.get("schema") or {}
                    fn = {}
                    if isinstance(schema, dict) and schema.get("type") == "function" \
                            and isinstance(schema.get("function"), dict):
                        fn = schema["function"]
                    self._code_tools.append({
                        "name": n,
                        "action": "(代码函数)",
                        "editable": False,
                        "description": fn.get("description", "") if fn else "",
                        "schema": schema,
                        "hint_fn": reg.get("system_hint"),
                    })
        except Exception as e:
            print(f"[WARN] 加载代码注册工具失败：{e}")

    # ---------- UI 构建 ----------
    def _buildUI(self):
        w, h = 780, 660
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, w, h))
        content.setFlipped_(True)
        # 统一白底（与全局设置卡片观感一致；之前是系统浅灰 + 列表白不一致）
        content.setWantsLayer_(True)
        content.layer().setBackgroundColor_(AppKit.NSColor.windowBackgroundColor().CGColor())

        # 顶部说明（h=32，纵向节奏统一为：hint 14~46 / sep 50~51 / 标题 56~78 / ScrollView 82 起）
        hint_h = 32
        hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(20, 14, w - 40, hint_h))
        hint.setStringValue_(
            "管理「模型通过 tool_calls 调用的工具」定义（config.json → api_tools.tools）。"
            "保存后全局设置卡片即时刷新；模型真正调用需重启应用。代码注册工具只读。")
        hint.setMaximumNumberOfLines_(2)
        hint.setLineBreakMode_(AppKit.NSLineBreakByWordWrapping)
        hint.setUsesSingleLineMode_(False)   # ← 关键：NSTextField 默认 single line，需要关掉才能多行换行
        hint.setBezeled_(False)
        hint.setDrawsBackground_(False)
        hint.setEditable_(False)
        hint.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        content.addSubview_(hint)

        # 分割线
        sep = AppKit.NSBox.alloc().initWithFrame_(Foundation.NSMakeRect(20, hint_h + 18, w - 40, 1))
        sep.setBoxType_(AppKit.NSBoxSeparator)
        content.addSubview_(sep)

        # 标题行
        title_y = hint_h + 26
        ll = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(20, title_y, 240, 22))
        ll.setStringValue_("工具列表")
        ll.setBezeled_(False)
        ll.setDrawsBackground_(False)
        ll.setEditable_(False)
        ll.setFont_(AppKit.NSFont.boldSystemFontOfSize_(14))   # 12→14，更醒目
        content.addSubview_(ll)

        fl = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(280, title_y, w - 300, 22))
        fl.setStringValue_("工具定义（选中工具后编辑）")
        fl.setBezeled_(False)
        fl.setDrawsBackground_(False)
        fl.setEditable_(False)
        fl.setFont_(AppKit.NSFont.boldSystemFontOfSize_(14))
        content.addSubview_(fl)

        # 左侧 + 右侧 ScrollView
        # 高度 h-160=500：上方 82 留给标题/分割，下方 [582,610] 28px 留白后是按钮 y=610
        scroll_h = h - 160
        self._list_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(20, title_y + 26, 240, scroll_h))
        self._list_scroll.setHasVerticalScroller_(True)
        self._list_scroll.setAutohidesScrollers_(True)
        self._list_scroll.setBorderType_(AppKit.NSNoBorder)
        self._list_scroll.setDrawsBackground_(True)
        self._list_scroll.setBackgroundColor_(AppKit.NSColor.windowBackgroundColor())
        self._list_container = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 240, 10))
        self._list_container.setFlipped_(True)
        self._list_container.setWantsLayer_(True)
        self._list_container.layer().setBackgroundColor_(AppKit.NSColor.windowBackgroundColor().CGColor())
        self._list_scroll.setDocumentView_(self._list_container)
        content.addSubview_(self._list_scroll)

        # 右侧：表单（包到 ScrollView 内；form 高度 500 内一屏装下，schema label 必可见）
        self._form_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(280, title_y + 26, w - 300, scroll_h))
        self._form_scroll.setHasVerticalScroller_(True)
        self._form_scroll.setAutohidesScrollers_(True)
        self._form_scroll.setBorderType_(AppKit.NSNoBorder)  # 改用 NSNoBorder + 内部白底，避免双层边框
        self._form_scroll.setDrawsBackground_(True)
        self._form_scroll.setBackgroundColor_(AppKit.NSColor.whiteColor())
        form_total_h = 500
        self._form = self._build_form(Foundation.NSMakeRect(0, 0, w - 300, form_total_h))
        self._form_scroll.setDocumentView_(self._form)
        content.addSubview_(self._form_scroll)

        # 底部按钮：统一 30 高 + 字号 13 + sizeWithAttributes 测宽
        btn_y = h - 50

        def make_btn(title, action, x, key=None, key_mask=0):
            ns_title = Foundation.NSString.stringWithString_(title)
            attr = AppKit.NSDictionary.dictionaryWithObject_forKey_(
                AppKit.NSFont.systemFontOfSize_(13), AppKit.NSFontAttributeName)
            text_w = ns_title.sizeWithAttributes_(attr).width
            btn_w = max(80, int(text_w) + 36)
            b = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(x, btn_y, btn_w, 30))
            b.setTitle_(title)
            b.setBezelStyle_(AppKit.NSBezelStyleRounded)
            b.setFont_(AppKit.NSFont.systemFontOfSize_(13))
            b.setTarget_(self)
            b.setAction_(action)
            if key:
                b.setKeyEquivalent_(key)
                b.setKeyEquivalentModifierMask_(key_mask)
            return b, btn_w

        # 左侧操作
        new_btn, w_new = make_btn("+ 新建工具", "addTool:", 20)
        content.addSubview_(new_btn)
        del_btn, w_del = make_btn("删除选中", "deleteTool:", 20 + w_new + 10)
        content.addSubview_(del_btn)
        # 右侧确认（保存 = 默认回车）
        save, w_save = make_btn("保存", "save:", w - 20 - 90, "\r", AppKit.NSCommandKeyMask)
        content.addSubview_(save)
        cancel, w_cancel = make_btn("取消", "cancel:", w - 20 - 90 - w_save - 10)
        content.addSubview_(cancel)

        self.setContentView_(content)

    def _make_label(self, title, frame):
        lb = AppKit.NSTextField.alloc().initWithFrame_(frame)
        lb.setStringValue_(title)
        lb.setBezeled_(False)
        lb.setDrawsBackground_(False)
        lb.setEditable_(False)
        lb.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        lb.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        return lb

    def _default_schema(self, action, name):
        """按 action 生成一份合理默认 schema，避免用户手搓 JSON 出错；可再手动改。"""
        if action == "append_markdown_table":
            return {
                "name": name,
                "description": "把结构化记录按行追加写入账本 md 文件",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "records": {
                            "type": "array",
                            "description": "要写入的记录列表",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "date": {"type": "string", "description": "日期 YYYY-MM-DD"},
                                    "category": {"type": "string", "description": "分类"},
                                    "amount": {"type": "string", "description": "金额"},
                                    "note": {"type": "string", "description": "备注(可选)"},
                                },
                                "required": ["date", "category", "amount"],
                            },
                        }
                    },
                    "required": ["records"],
                },
            }
        if action == "append_text":
            return {
                "name": name,
                "description": "把文本追加到文件",
                "parameters": {
                    "type": "object",
                    "properties": {"text": {"type": "string", "description": "要写入的文本"}},
                    "required": ["text"],
                },
            }
        return {
            "name": name,
            "description": "回显处理结果",
            "parameters": {"type": "object", "properties": {}, "required": []},
        }

    def _build_form(self, frame):
        form = AppKit.NSView.alloc().initWithFrame_(frame)
        form.setFlipped_(True)  # ← 关键：内部 y=0 在 form 顶部，y 累加即视觉上的"从上到下"
        form.setWantsLayer_(True)
        form.layer().setBackgroundColor_(AppKit.NSColor.whiteColor().CGColor())
        fw = frame.size.width
        y = 0
        # 紧凑布局：label 14 / label-to-input 2 / input 20 / 段间隔 6
        # 让总高 < 500，与 ScrollView 高度一致（schema label 必可见、不被滚出）
        LABEL_H = 14
        LBL_GAP = 2
        INPUT_H = 20
        SEG_GAP = 6
        pad_x = 12  # form 内部左右 padding，让输入框不贴边

        def add_single_field(label_text):
            nonlocal y
            form.addSubview_(self._make_label(label_text, Foundation.NSMakeRect(pad_x, y, fw - 2 * pad_x, LABEL_H)))
            fld = AppKit.NSTextField.alloc().initWithFrame_(
                Foundation.NSMakeRect(pad_x, y + LABEL_H + LBL_GAP, fw - 2 * pad_x, INPUT_H))
            fld.setBezeled_(True)
            fld.setDrawsBackground_(True)
            fld.setEditable_(True)
            fld.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            form.addSubview_(fld)
            y += LABEL_H + LBL_GAP + INPUT_H + SEG_GAP
            return fld

        def add_multi_field(label_text, height):
            nonlocal y
            form.addSubview_(self._make_label(label_text, Foundation.NSMakeRect(pad_x, y, fw - 2 * pad_x, LABEL_H)))
            sc = AppKit.NSScrollView.alloc().initWithFrame_(
                Foundation.NSMakeRect(pad_x, y + LABEL_H + LBL_GAP, fw - 2 * pad_x, height))
            sc.setHasVerticalScroller_(True)
            sc.setAutohidesScrollers_(True)
            sc.setBorderType_(AppKit.NSBezelBorder)
            sc.setDrawsBackground_(True)
            sc.setBackgroundColor_(AppKit.NSColor.whiteColor())
            tv = AppKit.NSTextView.alloc().initWithFrame_(sc.bounds())
            tv.setRichText_(False)
            tv.setFont_(AppKit.NSFont.userFixedPitchFontOfSize_(11) or AppKit.NSFont.systemFontOfSize_(11))
            tv.setMinSize_(Foundation.NSMakeSize(fw - 2 * pad_x, height - 8))
            tv.setMaxSize_(Foundation.NSMakeSize(fw - 2 * pad_x, 1.0e7))
            tv.setVerticallyResizable_(True)
            tv.setHorizontallyResizable_(False)
            tv.setAutoresizingMask_(AppKit.NSViewWidthSizable)
            tv.textContainer().setContainerSize_(Foundation.NSMakeSize(fw - 2 * pad_x, 1.0e7))
            tv.textContainer().setWidthTracksTextView_(True)
            sc.setDocumentView_(tv)
            form.addSubview_(sc)
            y += LABEL_H + LBL_GAP + height + SEG_GAP
            return tv

        # 名称 → 描述 → 行为 → action_config → system_hint → schema（自然阅读顺序）
        self._f_name = add_single_field("名称 (name，唯一标识)")
        self._f_desc = add_single_field("描述 (description)")

        # 行为（action）：NSPopUpButton
        form.addSubview_(self._make_label("行为 (action)", Foundation.NSMakeRect(pad_x, y, fw - 2 * pad_x, LABEL_H)))
        self._f_action = AppKit.NSPopUpButton.alloc().initWithFrame_pullsDown_(
            Foundation.NSMakeRect(pad_x, y + LABEL_H + LBL_GAP, fw - 2 * pad_x, INPUT_H), False)
        self._f_action.removeAllItems()
        self._f_action.addItemsWithTitles_(ACTION_CHOICES)
        form.addSubview_(self._f_action)
        y += LABEL_H + LBL_GAP + INPUT_H + SEG_GAP

        # 多行字段（紧凑：action_config/system_hint 80，schema 130 — 一屏装下不滚）
        self._f_action_config = add_multi_field("action_config (JSON，行为参数)", 80)
        self._f_system_hint = add_multi_field("system_hint (运行时注入的补充说明)", 80)
        self._f_schema = add_multi_field("schema (JSON，必填；缺则重启后工具被跳过)", 130)

        # 启用开关
        self._f_enabled = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(pad_x, y, 120, 22))
        self._f_enabled.setButtonType_(AppKit.NSSwitchButton)
        self._f_enabled.setTitle_("启用")
        form.addSubview_(self._f_enabled)
        y += 24

        # 让 form 高度贴合实际内容
        form.setFrameSize_(Foundation.NSMakeSize(fw, max(y, 100)))
        return form

    # ---------- 列表 ----------
    def _rebuild_list(self):
        """重建左侧工具列表。
        关键修复：旧版用 NSBezelStyleRounded 按钮 + setBackgroundColor_(CGColor) 高亮，
        在 macOS 亮色模式下 bezel 仍会画红边框（焦点环残留），且 `setWantsLayer_(True)` 后
        bezel 描边风格不可控。改用 NSCustomButton + setBordered_(False) + 自管 layer 背景。
        """
        for v in list(self._list_container.subviews()):
            v.removeFromSuperview()
        self._list_rows = []
        y = 0
        row_h = 28
        list_w = 240
        all_items = [("config", n, self._tools[n]) for n in self._tools] + \
                    [("code", c["name"], c) for c in self._code_tools]
        for kind, name, item in all_items:
            selected = (self._selected == name)
            display_name = name + (" (代码)" if kind == "code" else "")
            # row 容器：自管高亮
            # 关键：用硬编码 macOS 系统蓝（RGB 0/122/255）而非 system 强调色。
            # alternateSelectedControlColor / controlAccentColor 都会跟随系统强调色，
            # 用户的系统强调色可能是粉/绿，导致「选中项是粉色」看上去像 bug。
            row = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, list_w, row_h))
            row.setWantsLayer_(True)
            if selected:
                # retain NSColor 引用（防止 CGColor 临时对象被 autorelease 提前释放）
                if not hasattr(self, "_list_sel_color"):
                    self._list_sel_color = AppKit.NSColor.colorWithRed_green_blue_alpha_(
                        0.0, 122.0/255.0, 1.0, 1.0)  # macOS 系统蓝 #007AFF
                    self._list_sel_text_color = AppKit.NSColor.whiteColor()
                row.layer().setBackgroundColor_(self._list_sel_color.CGColor())
                row.layer().setCornerRadius_(4)
            # 文字标签
            label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 4, list_w - 20, 20))
            label.setStringValue_(display_name)
            label.setBezeled_(False)
            label.setDrawsBackground_(False)
            label.setEditable_(False)
            label.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            if selected:
                # 必须用 retain 后的颜色（避免 NSColor 临时对象失效导致白底/粉底）
                label.setTextColor_(getattr(self, "_list_sel_text_color", AppKit.NSColor.whiteColor()))
            else:
                label.setTextColor_(AppKit.NSColor.labelColor())
            row.addSubview_(label)
            # 透明 button 覆盖整 row，仅用于点击（无 bezel 外观）
            click = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, list_w, row_h))
            click.setBezelStyle_(AppKit.NSBezelStyleSmallSquare)
            click.setBordered_(False)        # 关键：完全不画 bezel
            click.setTitle_("")
            click.setRefusesFirstResponder_(True)  # 关键：不画焦点环
            click.setWantsLayer_(True)
            click.layer().setBackgroundColor_(AppKit.NSColor.clearColor().CGColor())
            click.setTarget_(self)
            click.setAction_("selectTool:")
            click.setRepresentedObject_(name)
            row.addSubview_(click)
            self._list_container.addSubview_(row)
            self._list_rows.append((name, row, click))
            y += row_h
        self._list_container.setFrame_(Foundation.NSMakeRect(0, 0, list_w, max(y, 10)))
        self._list_scroll.setDocumentView_(self._list_container)

    # ---------- 表单读写 ----------
    def _commit_form(self):
        name = self._selected
        if not name or name not in self._tools:
            return
        item = self._tools[name]
        new_name = (self._f_name.stringValue() or "").strip()
        if not new_name:
            return
        desc = (self._f_desc.stringValue() or "").strip()
        action = self._f_action.titleOfSelectedItem() or "echo"
        try:
            ac_text = str(self._f_action_config.string() or "{}")
            action_config = json.loads(ac_text) if ac_text.strip() else {}
        except Exception:
            action_config = item.get("action_config", {})
        sh = str(self._f_system_hint.string() or "")
        # schema 必填：解析失败则保留原值（save_ 处会拦截）
        try:
            sc_text = str(self._f_schema.string() or "{}")
            schema = json.loads(sc_text) if sc_text.strip() else {}
        except Exception:
            schema = item.get("schema", {})
        enabled = self._f_enabled.state() == AppKit.NSOnState

        updated = {
            "name": new_name,
            "description": desc,
            "action": action,
            "action_config": action_config,
            "system_hint": sh,
            "schema": schema,
            "enabled": enabled,
            "editable": True,
        }
        if new_name != name:
            del self._tools[name]
            self._tools[new_name] = updated
            self._selected = new_name
        else:
            self._tools[name] = updated

    def _select_tool(self, name):
        # 仅当「上一个选中工具」与本次不同、且上一个确在 config 工具中时才先提交，
        # 避免新建工具时残留的旧表单内容把新工具误重命名。
        prev = getattr(self, "_selected", None)
        if prev and prev != name and prev in self._tools:
            self._commit_form()
        self._selected = name
        if name in self._tools:
            item = self._tools[name]
            self._f_name.setStringValue_(item["name"])
            self._f_desc.setStringValue_(item.get("description", ""))
            # action popup 重建为标准通用执行器选项（代码工具分支可能改过 items）
            self._f_action.removeAllItems()
            self._f_action.addItemsWithTitles_(ACTION_CHOICES)
            if item.get("action") in ACTION_CHOICES:
                self._f_action.selectItemWithTitle_(item["action"])
            else:
                self._f_action.selectItemWithTitle_("echo")
            ac = item.get("action_config", {}) or {}
            self._f_action_config.setString_(json.dumps(ac, ensure_ascii=False, indent=1))
            self._f_system_hint.setString_(item.get("system_hint", ""))
            sc = item.get("schema", {}) or {}
            self._f_schema.setString_(json.dumps(sc, ensure_ascii=False, indent=1) if sc else "{}")
            self._f_enabled.setState_(AppKit.NSOnState if item.get("enabled", True) else AppKit.NSOffState)
            self._f_enabled.setTitle_("启用")
            for c in (self._f_name, self._f_desc, self._f_action, self._f_enabled):
                c.setEnabled_(True)
            for c in (self._f_action_config, self._f_system_hint, self._f_schema):
                c.setEditable_(True)
        else:
            # 代码注册工具：只读展示真实注册信息（REGISTRY 内 schema.description / schema JSON / 运行时 system_hint），
            # 让「空窗」变成有用信息。executor 为代码函数，无 action_config；enabled 由注册即固定、不受配置控制。
            code_item = None
            for _c in self._code_tools:
                if _c["name"] == name:
                    code_item = _c
                    break
            self._f_name.setStringValue_(name)
            real_desc = ""
            real_schema = {}
            hint_text = ""
            if code_item:
                real_desc = code_item.get("description") or ""
                real_schema = code_item.get("schema") or {}
                hint_fn = code_item.get("hint_fn")
                if hint_fn:
                    try:
                        hint_text = hint_fn() or ""
                    except Exception:
                        hint_text = ""
            # action popup：代码分支只保留「(代码函数)」一项并选中，锁定不可选其他
            self._f_action.removeAllItems()
            self._f_action.addItemsWithTitles_(["(代码函数)"])
            self._f_action.selectItemWithTitle_("(代码函数)")
            self._f_desc.setStringValue_(real_desc or "(代码注册工具：schema 未提供 description)")
            self._f_action_config.setString_("（代码注册工具：行为由代码函数实现，无 action_config 配置）")
            self._f_system_hint.setString_(hint_text)
            self._f_schema.setString_(json.dumps(real_schema, ensure_ascii=False, indent=1) if real_schema else "{}")
            self._f_enabled.setState_(AppKit.NSOffState)
            self._f_enabled.setTitle_("启用（代码固定）")
            for c in (self._f_name, self._f_desc, self._f_action, self._f_enabled):
                c.setEnabled_(False)
            for c in (self._f_action_config, self._f_system_hint, self._f_schema):
                c.setEditable_(False)
        self._rebuild_list()

    def _clear_form(self):
        self._f_name.setStringValue_("")
        self._f_desc.setStringValue_("")
        self._f_action.selectItemWithTitle_("echo")
        self._f_action_config.setString_("{}")
        self._f_system_hint.setString_("")
        self._f_schema.setString_("{}")
        self._f_enabled.setState_(AppKit.NSOffState)

    # ---------- 动作 ----------
    def selectTool_(self, sender):
        name = sender.representedObject()
        if name:
            self._select_tool(name)

    def addTool_(self, sender):
        base = "new_tool"
        i = 1
        name = base
        while name in self._tools:
            name = f"{base}_{i}"
            i += 1
        # 新建即给一份合理默认 schema（按 echo 生成，用户可改）
        self._tools[name] = {
            "name": name, "description": "", "action": "echo",
            "action_config": {}, "system_hint": "", "schema": self._default_schema("echo", name),
            "enabled": True, "editable": True,
        }
        self._selected = name
        self._rebuild_list()
        self._select_tool(name)

    def deleteTool_(self, sender):
        name = self._selected
        if not name or name not in self._tools:
            return
        del self._tools[name]
        names = list(self._tools.keys()) + [c["name"] for c in self._code_tools]
        self._selected = names[0] if names else None
        self._rebuild_list()
        if self._selected:
            self._select_tool(self._selected)
        else:
            self._clear_form()

    def cancel_(self, sender):
        self.orderOut_(None)

    def save_(self, sender):
        self._commit_form()
        out = {}
        errors = []
        for name, item in self._tools.items():
            if not name:
                errors.append("存在空名称的工具")
                continue
            schema = item.get("schema") or {}
            # schema 必填且须可被 _normalize_schema 接受，否则重启后该工具会被跳过
            try:
                from api_tool_registry import _normalize_schema
                if not _normalize_schema(schema):
                    errors.append(f"工具「{name}」schema 不合法（需含 name + description，或完整 function 结构）")
                    continue
            except Exception:
                pass
            out[name] = {
                "description": item.get("description", ""),
                "action": item.get("action", "echo"),
                "action_config": item.get("action_config", {}) or {},
                "system_hint": item.get("system_hint", ""),
                "schema": schema,
                "enabled": bool(item.get("enabled", True)),
            }
        if errors:
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_("输入有误")
            alert.setInformativeText_("\n".join(errors))
            alert.addButtonWithTitle_("知道了")
            alert.runModal()
            return
        cfg = load_config()
        api_tools = cfg.setdefault("api_tools", {})
        api_tools["tools"] = out
        save_config(cfg)
        try:
            AppKit.NSNotificationCenter.defaultCenter().postNotificationName_object_(
                "ApiToolDefDidChange", self)
        except Exception:
            pass
        self.orderOut_(None)
