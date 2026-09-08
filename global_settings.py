import warnings

warnings.filterwarnings("ignore", message=r".*PyObjCPointer created.*")

import AppKit
import Foundation
import objc
from config import load_config, save_config
import os, shutil
from ppt_config_window import PPTConfigWindow
import json


# ================== 模块级辅助函数 ==================
def make_vision_icon(size=13):
    """绘制「视觉」线性图标：眼睛轮廓（椭圆描边）+ 瞳孔（实心圆）。

    采用纯描边的线性风格，不使用 emoji，避免在不同系统字体下渲染不一致。
    返回一个 NSImage，可直接放进 NSImageView。
    """
    img = AppKit.NSImage.alloc().initWithSize_(Foundation.NSMakeSize(size, size))
    img.lockFocus()
    try:
        color = AppKit.NSColor.colorWithRed_green_blue_alpha_(0.42, 0.42, 0.47, 1.0)
        # 外轮廓：横向椭圆描边
        outer_h = size * 0.52
        outer_y = (size - outer_h) / 2.0
        outer = Foundation.NSMakeRect(0.6, outer_y, size - 1.2, outer_h)
        path = AppKit.NSBezierPath.bezierPathWithOvalInRect_(outer)
        path.setLineWidth_(1.1)
        color.setStroke()
        path.stroke()
        # 瞳孔：居中实心小圆
        r = size * 0.15
        pupil = Foundation.NSMakeRect((size - r * 2) / 2.0, (size - r * 2) / 2.0, r * 2, r * 2)
        pupil_path = AppKit.NSBezierPath.bezierPathWithOvalInRect_(pupil)
        color.setFill()
        pupil_path.fill()
    finally:
        img.unlockFocus()
    return img


def create_agent_card(window, y):
    """构建多Agent卡片，返回 NSView"""
    config = load_config()
    agents = config.get("agents", [])
    card_width = window.card_width
    bg_gray = window.bg_gray
    border_light = window.border_light

    agent_card_height = 55 + max(len(agents), 1) * 35
    card = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, card_width, agent_card_height))
    card.setWantsLayer_(True)
    card.layer().setBackgroundColor_(bg_gray)
    card.layer().setBorderWidth_(0.5)
    card.layer().setBorderColor_(border_light)
    card.layer().setCornerRadius_(10)

    # 标题行（高度 45）
    title_row = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, agent_card_height - 45, card_width, 45))
    title_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(15, 12, 200, 20))
    title_label.setStringValue_("多Agent管理")
    title_label.setBezeled_(False);
    title_label.setDrawsBackground_(False);
    title_label.setEditable_(False)
    title_label.setFont_(AppKit.NSFont.boldSystemFontOfSize_(14))
    title_row.addSubview_(title_label)

    # 新增按钮，y 改为 4 使其在 45 高度中大致居中
    add_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(card_width - 105, 4, 100, 28))
    add_btn.setTitle_("新增Agent")
    add_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
    add_btn.setTarget_(window)
    add_btn.setAction_("addAgent:")
    title_row.addSubview_(add_btn)
    card.addSubview_(title_row)

    # Agent 列表起点：多下移 5 像素
    y_row = agent_card_height - 80
    type_map = {"orchestrator": "主Agent", "specialist": "子Agent"}
    if agents:
        for agent in agents:
            # 行高调整为 35，按钮 y = 4 垂直居中
            row = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y_row, card_width - 20, 35))
            name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(5, 8, 250, 20))
            agent_type_cn = type_map.get(agent.get("type", ""), "未知")
            name_label.setStringValue_(f"{agent.get('name', '未命名')} ({agent_type_cn})")
            name_label.setBezeled_(False);
            name_label.setDrawsBackground_(False);
            name_label.setEditable_(False)
            name_label.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            row.addSubview_(name_label)

            status_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(260, 8, 80, 20))
            status = "启用" if agent.get("enabled", True) else "禁用"
            status_label.setStringValue_(status)
            status_label.setBezeled_(False);
            status_label.setDrawsBackground_(False);
            status_label.setEditable_(False)
            status_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
            row.addSubview_(status_label)

            # 思考模式 + 思考强度（Agent 级开关）
            # 注意：本行宽度受「配置」按钮（x=card_width-115）限制，
            # 思考标签放在 status 之后、配置按钮之前，避免与按钮重叠。
            think_eff_map = {"low": "低", "medium": "中", "high": "高", "max": "最高"}
            if agent.get("is_reasoning", False):
                eff = think_eff_map.get(agent.get("reasoning_effort", "high"), "高")
                think_text = f"思考: 开启·{eff}"
            else:
                think_text = "思考: 关闭"
            think_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(345, 8, 190, 20))
            think_label.setStringValue_(think_text)
            think_label.setBezeled_(False)
            think_label.setDrawsBackground_(False)
            think_label.setEditable_(False)
            think_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
            think_label.setTextColor_(AppKit.NSColor.controlTextColor())
            row.addSubview_(think_label)

            # 配置按钮，y = 4 垂直居中，X 与新增按钮一致
            config_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(card_width - 115, 4, 100, 28))
            config_btn.setTitle_("配置")
            config_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
            config_btn.setTarget_(window)
            config_btn.setAction_("openAgentConfig:")
            config_btn.setRepresentedObject_(agent.get("id"))
            row.addSubview_(config_btn)
            card.addSubview_(row)
            y_row -= 35
    else:
        empty = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(15, y_row, 200, 20))
        empty.setStringValue_("暂无Agent配置")
        empty.setBezeled_(False);
        empty.setDrawsBackground_(False);
        empty.setEditable_(False)
        empty.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        card.addSubview_(empty)

    return card


def refresh_agent_card(window):
    """刷新多Agent卡片，并调整窗口高度"""
    if not window.agent_card:
        return
    parent = window.agent_card.superview()
    if not parent:
        return
    old_y = window.agent_card.frame().origin.y
    old_height = window.agent_card.frame().size.height
    window.agent_card.removeFromSuperview()
    new_card = create_agent_card(window, old_y)
    parent.addSubview_(new_card)
    window.agent_card = new_card
    new_height = new_card.frame().size.height
    delta = new_height - old_height
    if delta != 0:
        for sub in parent.subviews():
            if sub.frame().origin.y > old_y:
                frame = sub.frame()
                frame.origin.y += delta
                sub.setFrame_(frame)
        content = window.content
        content_rect = content.frame()
        content_rect.size.height += delta
        content.setFrame_(content_rect)
        window_rect = window.frame()
        window_rect.size.height += delta
        window.setFrame_display_animate_(window_rect, True, False)


# ================== 窗口类 ==================
class GlobalSettingsWindow(AppKit.NSWindow):
    def initWithController_(self, controller):
        self = objc.super(GlobalSettingsWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 720, 860),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.controller = controller
        self.setTitle_("全局设置")
        self.setReleasedWhenClosed_(False)

        # ✅ 添加 Excel 模板变更通知监听
        Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self,
            'onExcelTemplateChanged:',
            'ExcelTemplateChanged',
            None
        )

        # ✅ 图片上传配置变更通知监听（保存后刷新卡片摘要）
        Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self,
            'onImageUploadConfigChanged:',
            'ImageUploadConfigDidChange',
            None
        )

        # ✅ AI 记账工具（API-Tool）配置变更通知监听（保存后刷新卡片摘要）
        Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self,
            'onApiAccountingConfigChanged:',
            'ApiAccountingConfigDidChange',
            None
        )

        # ✅ API 工具 / Tool 快捷命令配置变更通知监听（保存后刷新卡片摘要）
        Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self,
            'onApiToolsConfigChanged:',
            'ApiToolsConfigDidChange',
            None
        )

        # ✅ AI Tool 工具定义变更通知监听（编辑器保存后刷新卡片摘要）
        Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self,
            'onApiToolDefChanged:',
            'ApiToolDefDidChange',
            None
        )

        # ✅ 聊天快捷入口变更通知监听（方案 C：统一入口编辑器保存后刷新卡片摘要）
        Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self,
            'onChatShortcutsChanged:',
            'ChatShortcutsDidChange',
            None
        )

        # 颜色缓存
        self._color_cache = {}

        def cg_color(r, g, b, a=1.0):
            key = (r, g, b, a)
            if key not in self._color_cache:
                ns = AppKit.NSColor.colorWithRed_green_blue_alpha_(r / 255.0, g / 255.0, b / 255.0, a)
                # 关键：同时保留 NSColor 引用，确保 CGColor 不被提前释放
                # （CGColor 由 NSColor 内部持有，仅持 CGColor 而释放 NSColor 会导致 use-after-free 崩溃）
                self._color_cache[key] = (ns, ns.CGColor())
            return self._color_cache[key][1]

        self.cg_color = cg_color
        self.bg_gray = cg_color(242, 242, 242, 1.0)
        self.border_light = cg_color(210, 210, 210, 1.0)
        self.border_gray = cg_color(128, 128, 128, 1.0)
        # 状态圆点：启用=绿，禁用=灰
        self.dot_green = cg_color(52, 199, 89, 1.0)
        self.dot_gray = cg_color(190, 190, 195, 1.0)

        self.card_width = 680
        self.agent_card = None
        self._agent_card_first_key = True

        # 设为自身 delegate，便于在窗口重新成为 key（如关闭 Agent 配置子窗口后）
        # 时刷新多Agent卡片，使思考模式/强度的改动即时可见。
        self.setDelegate_(self)

        self._buildUI()
        self.center()
        self.makeKeyAndOrderFront_(None)
        return self

    # ✅ 通知处理方法
    def windowDidBecomeKey_(self, notification):
        """窗口重新成为 key（例如关闭 Agent 配置子窗口后）时，
        刷新多Agent卡片，使思考模式/强度等改动能即时反映。"""
        # 跳过首次成为 key（即窗口初次显示），避免重复构建
        if getattr(self, "_agent_card_first_key", False):
            self._agent_card_first_key = False
            return
        try:
            refresh_agent_card(self)
        except Exception as e:
            print(f"[WARN] 刷新 Agent 卡片失败: {e}")

    def onExcelTemplateChanged_(self, notification):
        """收到 Excel 模板变更通知，刷新界面"""
        print("[DEBUG] 收到 Excel 模板变更通知，刷新全局设置")

        # 重新加载配置，确保数据最新
        from config import load_config
        config = load_config()
        excel_conf = config.get("excel_report", {})
        templates = excel_conf.get("templates", [])
        print(f"[DEBUG] 当前模板数量: {len(templates)}")
        for t in templates:
            print(f"[DEBUG]   - {t.get('name')}")

        # 强制重建 UI
        self._rebuildUI()

        # 确保窗口显示更新
        self.display()

    def onImageUploadConfigChanged_(self, notification):
        """收到图片上传配置变更通知，刷新界面卡片摘要"""
        self._rebuildUI()
        self.display()

    def onApiAccountingConfigChanged_(self, notification):
        """收到 AI 记账工具（API-Tool）配置变更通知，刷新界面卡片摘要"""
        self._rebuildUI()
        self.display()

    def onApiToolsConfigChanged_(self, notification):
        """收到 API 工具 / Tool 快捷命令配置变更通知，刷新界面卡片摘要"""
        self._rebuildUI()
        self.display()

    def onChatShortcutsChanged_(self, notification):
        """聊天快捷入口（方案 C）编辑器保存后刷新全局设置卡片摘要。"""
        try:
            self._rebuildUI()
        except Exception as e:
            print(f"[WARN] 刷新聊天快捷入口卡片失败：{e}")

    def onApiToolDefChanged_(self, notification):
        """收到 AI Tool 工具定义变更通知（编辑器保存后广播），刷新界面卡片摘要"""
        self._rebuildUI()
        self.display()

    def _buildUI(self):
        # 创建滚动视图作为主容器
        scroll_view = AppKit.NSScrollView.alloc().initWithFrame_(self.contentView().bounds())
        scroll_view.setHasVerticalScroller_(True)
        scroll_view.setHasHorizontalScroller_(False)
        scroll_view.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        scroll_view.setBorderType_(AppKit.NSNoBorder)
        scroll_view.setDrawsBackground_(False)
        scroll_view.setBackgroundColor_(AppKit.NSColor.windowBackgroundColor())

        # 创建内容视图
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 680, 100))
        content.setFlipped_(True)
        self.content = content

        config = load_config()
        y = 10

        def card_header(card, title):
            label = AppKit.NSTextField.alloc().initWithFrame_(
                Foundation.NSMakeRect(15, card.frame().size.height - 30, 200, 20))
            label.setStringValue_(title)
            label.setBezeled_(False)
            label.setDrawsBackground_(False)
            label.setEditable_(False)
            label.setFont_(AppKit.NSFont.boldSystemFontOfSize_(14))
            card.addSubview_(label)

        def add_config_button(card, action, represent_key=None):
            btn = AppKit.NSButton.alloc().initWithFrame_(
                Foundation.NSMakeRect(self.card_width - 110, card.frame().size.height - 35, 100, 28))
            btn.setTitle_("配置")
            btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
            btn.setTarget_(self)
            btn.setAction_(action)
            if represent_key:
                btn.setRepresentedObject_(represent_key)
            card.addSubview_(btn)

        # ---------- 1. 气泡颜色卡片 ----------
        bubble_colors = config.get("bubble_colors", [])
        card1 = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, self.card_width, 110))
        card1.setWantsLayer_(True)
        card1.layer().setBackgroundColor_(self.bg_gray)
        card1.layer().setBorderWidth_(0.5)
        card1.layer().setBorderColor_(self.border_light)
        card1.layer().setCornerRadius_(10)
        card_header(card1, "气泡颜色")
        add_config_button(card1, "openColorEditor:", "bubble_colors")

        count_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(15, 50, 150, 20))
        count_label.setStringValue_(f"已配置数量：{len(bubble_colors)}")
        count_label.setBezeled_(False)
        count_label.setDrawsBackground_(False)
        count_label.setEditable_(False)
        count_label.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        card1.addSubview_(count_label)

        max_display = min(len(bubble_colors), 10)
        chip_width = 25
        total_w = max_display * chip_width
        chip_x = self.card_width - 10 - total_w
        for i in range(max_display):
            rgb = bubble_colors[i]["rgb"]
            chip = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(chip_x + i * chip_width, 45, 20, 20))
            chip.setWantsLayer_(True)
            chip.layer().setBackgroundColor_(self.cg_color(*rgb))
            chip.layer().setBorderWidth_(0.3)
            chip.layer().setBorderColor_(self.border_gray)
            card1.addSubview_(chip)
        content.addSubview_(card1)
        y += 124

        # ---------- 2. 名牌文字颜色卡片 ----------
        badge_colors = config.get("badge_text_colors", [])
        card2 = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, self.card_width, 110))
        card2.setWantsLayer_(True)
        card2.layer().setBackgroundColor_(self.bg_gray)
        card2.layer().setBorderWidth_(0.5)
        card2.layer().setBorderColor_(self.border_light)
        card2.layer().setCornerRadius_(10)
        card_header(card2, "名牌文字颜色")
        add_config_button(card2, "openColorEditor:", "badge_text_colors")

        count_label2 = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(15, 50, 150, 20))
        count_label2.setStringValue_(f"已配置数量：{len(badge_colors)}")
        count_label2.setBezeled_(False)
        count_label2.setDrawsBackground_(False)
        count_label2.setEditable_(False)
        count_label2.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        card2.addSubview_(count_label2)

        max_display2 = min(len(badge_colors), 10)
        total_w2 = max_display2 * chip_width
        chip_x2 = self.card_width - 10 - total_w2
        for i in range(max_display2):
            rgb = badge_colors[i]["rgb"]
            chip2 = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(chip_x2 + i * chip_width, 45, 20, 20))
            chip2.setWantsLayer_(True)
            chip2.layer().setBackgroundColor_(self.cg_color(*rgb))
            chip2.layer().setBorderWidth_(0.3)
            chip2.layer().setBorderColor_(self.border_gray)
            card2.addSubview_(chip2)
        content.addSubview_(card2)
        y += 124

        # ---------- 3. 模型卡片 ----------
        # 按能力分组展示：视觉模型单独成组，避免与普通模型混排导致误读。
        # 视觉模型展示「实际生效」的视觉额度（vision_max_reply_tokens），
        # 而不是文本额度（max_reply_tokens）——两者是相互独立的配置项。
        models = config.get("models", [])
        vision_models = [m for m in models if m.get("vision")]
        text_models = [m for m in models if not m.get("vision")]

        ROW_H = 22          # 每行的槽位高度
        GROUP_GAP = 6       # 两组之间的额外间距

        inner_h = 0
        if text_models:
            inner_h += ROW_H + len(text_models) * ROW_H      # 1 个组标题槽 + N 行
        if vision_models:
            if inner_h:
                inner_h += GROUP_GAP
            inner_h += ROW_H + len(vision_models) * ROW_H

        model_card_h = 70 + max(inner_h, 25)
        card3 = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, self.card_width, model_card_h))
        card3.setWantsLayer_(True)
        card3.layer().setBackgroundColor_(self.bg_gray)
        card3.layer().setBorderWidth_(0.5)
        card3.layer().setBorderColor_(self.border_light)
        card3.layer().setCornerRadius_(10)
        card_header(card3, "模型")
        add_config_button(card3, "openModels:")

        y_off = model_card_h - 60
        if models:
            def _group_title(text, yy):
                t = AppKit.NSTextField.alloc().initWithFrame_(
                    Foundation.NSMakeRect(15, yy + 3, self.card_width - 30, 14))
                t.setStringValue_(text)
                t.setBezeled_(False)
                t.setDrawsBackground_(False)
                t.setEditable_(False)
                t.setFont_(AppKit.NSFont.boldSystemFontOfSize_(10))
                t.setTextColor_(AppKit.NSColor.secondaryLabelColor())
                card3.addSubview_(t)

            def _model_row(model, yy, is_vision):
                name = model.get('name', '未命名')
                enabled = model.get('enabled', False)

                # 状态圆点（固定 x=15）
                dot = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(15, yy + 7, 7, 7))
                dot.setWantsLayer_(True)
                dot.layer().setCornerRadius_(3.5)
                dot.layer().setBackgroundColor_(self.dot_green if enabled else self.dot_gray)
                card3.addSubview_(dot)

                # 视觉模型：线性眼睛图标（固定槽位 x=28，保证所有名称左对齐于 x=48）
                if is_vision:
                    iv = AppKit.NSImageView.alloc().initWithFrame_(Foundation.NSMakeRect(28, yy + 4, 13, 13))
                    iv.setImage_(make_vision_icon(13))
                    iv.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
                    card3.addSubview_(iv)

                # 名称（统一左对齐）
                nl = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(48, yy + 2, 300, 16))
                nl.setStringValue_(name)
                nl.setBezeled_(False)
                nl.setDrawsBackground_(False)
                nl.setEditable_(False)
                nl.setFont_(AppKit.NSFont.systemFontOfSize_(11))
                if not enabled:
                    nl.setTextColor_(AppKit.NSColor.secondaryLabelColor())
                card3.addSubview_(nl)

                # 右侧信息：右对齐，视觉模型展示真实生效的视觉额度
                if is_vision:
                    vtok = model.get('vision_max_reply_tokens') or model.get('max_reply_tokens', 0)
                    meta = f"{'已启用' if enabled else '已禁用'} · 视觉 {vtok}"
                else:
                    meta = f"{'已启用' if enabled else '已禁用'} · 回复 {model.get('max_reply_tokens', 30)}"
                ml = AppKit.NSTextField.alloc().initWithFrame_(
                    Foundation.NSMakeRect(self.card_width - 15 - 220, yy + 2, 220, 16))
                ml.setStringValue_(meta)
                ml.setBezeled_(False)
                ml.setDrawsBackground_(False)
                ml.setEditable_(False)
                ml.setFont_(AppKit.NSFont.systemFontOfSize_(11))
                ml.setAlignment_(AppKit.NSTextAlignmentRight)
                ml.setTextColor_(AppKit.NSColor.secondaryLabelColor())
                card3.addSubview_(ml)

            cy = y_off
            if text_models:
                _group_title("普通模型", cy)
                cy -= ROW_H
                for m in text_models:
                    _model_row(m, cy, False)
                    cy -= ROW_H
            if vision_models:
                if text_models:
                    cy -= GROUP_GAP
                _group_title("视觉模型", cy)
                cy -= ROW_H
                for m in vision_models:
                    _model_row(m, cy, True)
                    cy -= ROW_H
        else:
            empty = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(15, y_off, 200, 20))
            empty.setStringValue_("暂无模型配置")
            empty.setBezeled_(False)
            empty.setDrawsBackground_(False)
            empty.setEditable_(False)
            card3.addSubview_(empty)
        content.addSubview_(card3)
        y += model_card_h + 14

        # ---------- 4. 视觉模型图片卡片 ----------
        # 全局图片上传约束：仅与"发图给视觉模型"相关，独立于「模型」卡片的 per-model 额度，
        # 避免"全局 vs 每模型"范围歧义，以及与视觉额度(vision_max_reply_tokens)概念混淆。
        cfg_img = load_config()
        img_comp = cfg_img.get("image_compression", {})
        img_max_images = cfg_img.get("max_images_per_message", 5)
        img_max_dim = img_comp.get("max_dimension", 2048)
        img_mb = round(img_comp.get("max_bytes", 5 * 1024 * 1024) / (1024.0 * 1024.0), 1)
        img_quality = img_comp.get("jpeg_quality", 80)
        img_card_h = 130
        card_img = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, self.card_width, img_card_h))
        card_img.setWantsLayer_(True)
        card_img.layer().setBackgroundColor_(self.bg_gray)
        card_img.layer().setBorderWidth_(0.5)
        card_img.layer().setBorderColor_(self.border_light)
        card_img.layer().setCornerRadius_(10)
        # 标题在 card_header 中位置：y = card.height - 30 = 100，高 20 → 占顶部 10~30 区（与「配置」按钮右上角不冲突，按钮在右、title 在左）
        card_header(card_img, "视觉模型图片（默认值 · 全局）")
        add_config_button(card_img, "openImageUploadConfig:")

        # 配置摘要行：放置在卡的中部偏上，与 title/note 完全错开
        # 卡高 130 → title(100..120) / summary(60..80) / note(10..42)
        img_summary = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(15, 60, self.card_width - 30, 20))
        img_summary.setStringValue_(
            f"最多 {img_max_images} 张 · 最大边长 {img_max_dim}px · 质量 {img_quality}% · 超限 {img_mb}MB 提示")
        img_summary.setBezeled_(False)
        img_summary.setDrawsBackground_(False)
        img_summary.setEditable_(False)
        img_summary.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        card_img.addSubview_(img_summary)

        # 明确标记：此处为全局默认值，单个 Agent 可在「Agent 配置」中开启视觉后单独覆盖
        # 放最底部（y=10, h=32），与上方 title/summary 留出 17px 间距，互不重叠
        img_default_note = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(15, 10, self.card_width - 30, 32))
        img_default_note.setStringValue_(
            "以上为全局默认值；各 Agent 可在自身配置中开启视觉后单独覆盖，不覆盖即使用此处默认。")
        img_default_note.setBezeled_(False)
        img_default_note.setDrawsBackground_(False)
        img_default_note.setEditable_(False)
        img_default_note.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        img_default_note.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        img_default_note.setLineBreakMode_(AppKit.NSLineBreakByWordWrapping)
        img_default_note.setMaximumNumberOfLines_(2)
        card_img.addSubview_(img_default_note)

        content.addSubview_(card_img)
        y += img_card_h + 14

        # ---------- 5. AI Tool 工具 卡片（独立：管理工具「定义」本身） ----------
        # 工具定义 = config.json → api_tools.tools（名称/schema/action/action_config/system_hint）。
        # 代码注册工具（add_accounting_entries 等）在 api_tool_registry 内，不在 config，只读展示不可编辑。
        try:
            tool_defs = (load_config().get("api_tools") or {}).get("tools") or {}
        except Exception:
            tool_defs = {}
        def_items = []
        for tn, td in tool_defs.items():
            if not isinstance(td, dict):
                continue
            act = td.get("action", "echo")
            en = "✔" if td.get("enabled", True) else "✘"
            def_items.append(f"{en}{tn}({act})")
        # 代码注册工具（来自 REGISTRY，排除已在 config 覆盖的）
        try:
            from api_tool_registry import REGISTRY
            code_tools = [n for n in REGISTRY if n not in tool_defs]
            if code_tools:
                def_items.append("代码注册: " + "、".join(code_tools))
        except Exception:
            pass
        def_count = len([i for i in def_items if not i.startswith("代码注册")])
        def_summary = "、".join(def_items) or "（无，仅代码注册工具）"

        card_aitool = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, self.card_width, 134))
        card_aitool.setWantsLayer_(True)
        card_aitool.layer().setBackgroundColor_(self.bg_gray)
        card_aitool.layer().setBorderWidth_(0.5)
        card_aitool.layer().setBorderColor_(self.border_light)
        card_aitool.layer().setCornerRadius_(10)
        card_header(card_aitool, "AI Tool 工具")
        add_config_button(card_aitool, "openApiToolEditor:")

        def_line = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(15, 78, self.card_width - 30, 20))
        def_line.setStringValue_(f"已配置工具（{def_count}）：{def_summary}")
        def_line.setBezeled_(False)
        def_line.setDrawsBackground_(False)
        def_line.setEditable_(False)
        def_line.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        card_aitool.addSubview_(def_line)

        note = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(15, 34, self.card_width - 30, 36))
        note.setStringValue_("工具定义（名称/schema/action/action_config/system_hint）写在 config.json → api_tools.tools。点击「配置」可图形化增删改；新建后重启即生效。")
        note.setBezeled_(False)
        note.setDrawsBackground_(False)
        note.setEditable_(False)
        note.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        note.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        note.setLineBreakMode_(AppKit.NSLineBreakByWordWrapping)
        note.setMaximumNumberOfLines_(2)
        card_aitool.addSubview_(note)

        content.addSubview_(card_aitool)
        y += 148

        # ---------- 6. 聊天快捷入口 卡片（方案 C：统一 skills.trigger 与 tool_commands） ----------
        # 单一数据源 = config.json → chat_shortcuts（由 chat_shortcuts 模块统一管理）。
        # 按 target_type 分组展示：agent_tool =「API 命令」、skill =「技能」。
        try:
            from chat_shortcuts import get_chat_shortcuts
            cs_entries = get_chat_shortcuts()
        except Exception:
            cs_entries = []
        api_items = [e for e in cs_entries if e.get("target_type") == "agent_tool" and e.get("enabled", True)]
        skill_items = [e for e in cs_entries if e.get("target_type") == "skill" and e.get("enabled", True)]
        api_summary = "、".join(f"{e.get('trigger','')}→{e.get('target_id','')}" for e in api_items) or "（无）"
        skill_summary = "、".join(f"{e.get('trigger','')}({e.get('label','')})" for e in skill_items) or "（无）"

        # 卡高 145 的纵向节奏（un-flipped，y 越大越靠上）：
        #   标题 [115,135] / api_line [73,93] / sk_line [45,65] / note [12,40]
        card_cs = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, self.card_width, 145))
        card_cs.setWantsLayer_(True)
        card_cs.layer().setBackgroundColor_(self.bg_gray)
        card_cs.layer().setBorderWidth_(0.5)
        card_cs.layer().setBorderColor_(self.border_light)
        card_cs.layer().setCornerRadius_(10)
        card_header(card_cs, "聊天快捷入口")
        add_config_button(card_cs, "openChatShortcuts:")

        # 摘要行：API 命令
        api_line = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(15, 73, self.card_width - 30, 20))
        api_line.setStringValue_(f"API 命令（{len(api_items)}）：{api_summary}")
        api_line.setBezeled_(False)
        api_line.setDrawsBackground_(False)
        api_line.setEditable_(False)
        api_line.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        card_cs.addSubview_(api_line)

        # 摘要行：技能触发词
        sk_line = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(15, 45, self.card_width - 30, 20))
        sk_line.setStringValue_(f"技能（{len(skill_items)}）：{skill_summary}")
        sk_line.setBezeled_(False)
        sk_line.setDrawsBackground_(False)
        sk_line.setEditable_(False)
        sk_line.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        card_cs.addSubview_(sk_line)

        # 说明
        note = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(15, 12, self.card_width - 30, 28))
        note.setStringValue_("「配置」统一增删改所有聊天触发词（API 工具 / 技能）；下次发消息即生效，无需重启。")
        note.setBezeled_(False)
        note.setDrawsBackground_(False)
        note.setEditable_(False)
        note.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        note.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        note.setLineBreakMode_(AppKit.NSLineBreakByWordWrapping)
        note.setMaximumNumberOfLines_(2)
        card_cs.addSubview_(note)

        content.addSubview_(card_cs)
        y += 159

        # ---------- 7. 本地技能卡片（合并自「智能录入」+ 4 个 skill 参数配置入口） ----------
        # 整合目的：把 chat_window 阶段直接调度的所有本地能力（skills + smart_skill）汇总到一张卡片，
        # 各能力参数配置入口放在卡内。
        # 与「聊天快捷入口」分工：
        #   * 聊天快捷入口 = 触发词层（config.chat_shortcuts）；只管如何挂上 @xxx 快速发起
        #   * 本地技能     = 能力层；管各能力的参数配置（账本、分类、金价源、Excel 模板路径、资产指标…）
        assets = config.get("assets", [])
        n_assets = max(1, len(assets))  # 0 时也要占 1 行占位
        # 卡高节奏（un-flipped，y 越大越靠上）：
        #   标题[H-30,H-10] / 副标题[H-56,H-38] /
        #   "智能录入" 子标题[H-86,H-72] / asset 行 [H-110-((n-1)*35), H-80-((n-1)*35)] /
        #   "技能参数配置" 子标题[last_row_y-50, last_row_y-34] /
        #   4 个按钮[btn_y, btn_y+28]
        # 总高 H = 180 + (n_assets) * 35
        local_card_h = 180 + n_assets * 35
        card_local = AppKit.NSView.alloc().initWithFrame_(
            Foundation.NSMakeRect(10, y, self.card_width, local_card_h))
        card_local.setWantsLayer_(True)
        card_local.layer().setBackgroundColor_(self.bg_gray)
        card_local.layer().setBorderWidth_(0.5)
        card_local.layer().setBorderColor_(self.border_light)
        card_local.layer().setCornerRadius_(10)
        card_header(card_local, "本地技能")

        # 副标题
        sub = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(15, local_card_h - 56, self.card_width - 30, 18))
        sub.setStringValue_("聊天阶段由 chat_window 直接调度的能力（含智能录入、@记账/@金价/@报表 等）；"
                            "触发词在「聊天快捷入口」配置，本卡进入各能力参数配置。")
        sub.setBezeled_(False)
        sub.setDrawsBackground_(False)
        sub.setEditable_(False)
        sub.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        sub.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        sub.setLineBreakMode_(AppKit.NSLineBreakByWordWrapping)
        sub.setMaximumNumberOfLines_(3)
        card_local.addSubview_(sub)

        # —— 子组 1：智能录入（assets 列表 + 每项配置按钮）——
        grp1_hdr = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(15, local_card_h - 86, 200, 14))
        grp1_hdr.setStringValue_("智能录入（assets）")
        grp1_hdr.setBezeled_(False)
        grp1_hdr.setDrawsBackground_(False)
        grp1_hdr.setEditable_(False)
        grp1_hdr.setFont_(AppKit.NSFont.boldSystemFontOfSize_(11))
        card_local.addSubview_(grp1_hdr)

        y_row = local_card_h - 110  # 第 1 行 asset 起点 y
        if assets:
            for asset in assets:
                row = AppKit.NSView.alloc().initWithFrame_(
                    Foundation.NSMakeRect(10, y_row, self.card_width - 20, 30))
                name_label = AppKit.NSTextField.alloc().initWithFrame_(
                    Foundation.NSMakeRect(5, 5, 200, 20))
                name_label.setStringValue_(asset.get("name", "未命名"))
                name_label.setBezeled_(False)
                name_label.setDrawsBackground_(False)
                name_label.setEditable_(False)
                name_label.setFont_(AppKit.NSFont.systemFontOfSize_(12))
                row.addSubview_(name_label)
                count_label5 = AppKit.NSTextField.alloc().initWithFrame_(
                    Foundation.NSMakeRect(210, 5, 100, 20))
                count_label5.setStringValue_(f"指标数：{len(asset.get('indicators', []))}")
                count_label5.setBezeled_(False)
                count_label5.setDrawsBackground_(False)
                count_label5.setEditable_(False)
                count_label5.setFont_(AppKit.NSFont.systemFontOfSize_(11))
                row.addSubview_(count_label5)
                config_btn5 = AppKit.NSButton.alloc().initWithFrame_(
                    Foundation.NSMakeRect(self.card_width - 125, 1, 100, 28))
                config_btn5.setTitle_("配置")
                config_btn5.setBezelStyle_(AppKit.NSBezelStyleRounded)
                config_btn5.setTarget_(self)
                config_btn5.setAction_("openAssetConfig:")
                config_btn5.setRepresentedObject_(asset.get("id"))
                row.addSubview_(config_btn5)
                card_local.addSubview_(row)
                y_row -= 35
        else:
            empty = AppKit.NSTextField.alloc().initWithFrame_(
                Foundation.NSMakeRect(15, y_row, 200, 20))
            empty.setStringValue_("暂无资产配置")
            empty.setBezeled_(False)
            empty.setDrawsBackground_(False)
            empty.setEditable_(False)
            empty.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            card_local.addSubview_(empty)

        # —— 子组 2：技能参数配置（4 个按钮）——
        # y_row 当前 = 最后一 asset 行的起点 y（不再是 0）
        last_row_y = local_card_h - 110 - (n_assets - 1) * 35  # 重新算最末行 y，避免循环里 y_row 漂移

        hdr2_y = last_row_y - 50  # 子标题位置（距末 asset 行底 -6 -14）
        grp2_hdr = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(15, hdr2_y, 200, 14))
        grp2_hdr.setStringValue_("技能参数配置")
        grp2_hdr.setBezeled_(False)
        grp2_hdr.setDrawsBackground_(False)
        grp2_hdr.setEditable_(False)
        grp2_hdr.setFont_(AppKit.NSFont.boldSystemFontOfSize_(11))
        card_local.addSubview_(grp2_hdr)

        btn_y = hdr2_y - 34  # 按钮起点 y
        # ⚠️ 这些窗口原先只能从 SkillManagerWindow（已废弃）打开；本卡片是它们的唯一入口。
        for _x, _title, _action in (
            (15, "记账配置…", "openAccountingSkillConfig:"),
            (135, "金价配置…", "openGoldPriceSkillConfig:"),
            (255, "报表配置…", "openExcelReportSkillConfig:"),
            (375, "账本配置…", "openApiAccountingConfig:"),
        ):
            _b = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(_x, btn_y, 110, 28))
            _b.setTitle_(_title)
            _b.setBezelStyle_(AppKit.NSBezelStyleRounded)
            _b.setTarget_(self)
            _b.setAction_(_action)
            card_local.addSubview_(_b)

        content.addSubview_(card_local)
        y += local_card_h + 14

        # ---------- 7. 多Agent管理卡片 ----------
        self.agent_card = create_agent_card(self, y)
        if self.agent_card:
            content.addSubview_(self.agent_card)
            y += self.agent_card.frame().size.height + 14

        # ---------- 8. PPT 模板卡片 ----------
        ppt_templates = config.get("ppt", {}).get("templates", [])
        ppt_card_height = 80 + max(len(ppt_templates), 1) * 30
        card_ppt = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, self.card_width, ppt_card_height))
        card_ppt.setWantsLayer_(True)
        card_ppt.layer().setBackgroundColor_(self.bg_gray)
        card_ppt.layer().setBorderWidth_(0.5)
        card_ppt.layer().setBorderColor_(self.border_light)
        card_ppt.layer().setCornerRadius_(10)
        card_header(card_ppt, "PPT 模板")
        add_ppt_btn = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(self.card_width - 110, ppt_card_height - 35, 100, 28))
        add_ppt_btn.setTitle_("新增PPT")
        add_ppt_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        add_ppt_btn.setTarget_(self)
        add_ppt_btn.setAction_("addPPT:")
        card_ppt.addSubview_(add_ppt_btn)

        y_off = ppt_card_height - 60
        if ppt_templates:
            for i, tmpl in enumerate(ppt_templates):
                name = tmpl.get("name", "未命名")
                file_name = tmpl.get("file", "")
                info = f"{name}  ({file_name})"
                label = AppKit.NSTextField.alloc().initWithFrame_(
                    Foundation.NSMakeRect(15, y_off - i * 30, self.card_width - 130, 20))
                label.setStringValue_(info)
                label.setBezeled_(False)
                label.setDrawsBackground_(False)
                label.setEditable_(False)
                label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
                card_ppt.addSubview_(label)
                config_btn = AppKit.NSButton.alloc().initWithFrame_(
                    Foundation.NSMakeRect(self.card_width - 110, y_off - i * 30 - 2, 90, 22))
                config_btn.setTitle_("配置")
                config_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
                config_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
                config_btn.setTarget_(self)
                config_btn.setAction_("openPPTConfig:")
                config_btn.setRepresentedObject_(str(i))
                card_ppt.addSubview_(config_btn)
        else:
            empty = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(15, y_off, 200, 20))
            empty.setStringValue_("暂无 PPT 模板")
            empty.setBezeled_(False)
            empty.setDrawsBackground_(False)
            empty.setEditable_(False)
            empty.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            card_ppt.addSubview_(empty)

        content.addSubview_(card_ppt)
        y += ppt_card_height + 14

        # ---------- 9. Excel 模板卡片 ----------
        from excel_report.template_manager import TemplateManager
        template_dir = config.get("excel_report", {}).get("template_dir", "excel_templates")
        tm = TemplateManager(template_dir)
        excel_templates = tm.list_templates()

        excel_card_height = 80 + max(len(excel_templates), 1) * 30
        card_excel = AppKit.NSView.alloc().initWithFrame_(
            Foundation.NSMakeRect(10, y, self.card_width, excel_card_height))
        card_excel.setWantsLayer_(True)
        card_excel.layer().setBackgroundColor_(self.bg_gray)
        card_excel.layer().setBorderWidth_(0.5)
        card_excel.layer().setBorderColor_(self.border_light)
        card_excel.layer().setCornerRadius_(10)
        card_header(card_excel, "📊 Excel 模板")
        add_excel_btn = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(self.card_width - 110, excel_card_height - 35, 100, 28))
        add_excel_btn.setTitle_("新增模板")
        add_excel_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        add_excel_btn.setTarget_(self)
        add_excel_btn.setAction_("addExcelTemplate:")
        card_excel.addSubview_(add_excel_btn)

        y_off_excel = excel_card_height - 60
        if excel_templates:
            for i, tmpl in enumerate(excel_templates):
                name = tmpl.get("name", "未命名")
                file_name = tmpl.get("filename", "")
                output_format = tmpl.get("output_format", "md")
                output_path = tmpl.get("output_path", "默认")
                info = f"{name}  ({file_name} | 输出: {output_format} → {output_path})"
                label = AppKit.NSTextField.alloc().initWithFrame_(
                    Foundation.NSMakeRect(15, y_off_excel - i * 30, self.card_width - 130, 20))
                label.setStringValue_(info)
                label.setBezeled_(False)
                label.setDrawsBackground_(False)
                label.setEditable_(False)
                label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
                card_excel.addSubview_(label)
                config_btn = AppKit.NSButton.alloc().initWithFrame_(
                    Foundation.NSMakeRect(self.card_width - 110, y_off_excel - i * 30 - 2, 90, 22))
                config_btn.setTitle_("配置")
                config_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
                config_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
                config_btn.setTarget_(self)
                config_btn.setAction_("openExcelConfig:")
                config_btn.setRepresentedObject_(str(i))
                card_excel.addSubview_(config_btn)
        else:
            empty = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(15, y_off_excel, 200, 20))
            empty.setStringValue_("暂无 Excel 模板")
            empty.setBezeled_(False)
            empty.setDrawsBackground_(False)
            empty.setEditable_(False)
            empty.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            card_excel.addSubview_(empty)

        content.addSubview_(card_excel)
        y += excel_card_height + 14

        # 调整内容视图高度
        # final_height：保证单卡场景也能撑开窗口（max 820），并给最后一张卡片底部留 40px 呼吸感，
        # 避免滚动到最后时「最后一行紧贴底边」造成的「被遮挡」错觉。
        final_height = max(820, y + 40)
        content.setFrame_(Foundation.NSMakeRect(0, 0, 680, final_height))

        # 将内容视图放入滚动视图
        scroll_view.setDocumentView_(content)

        # 替换窗口内容视图
        old_content = self.contentView()
        if old_content:
            for sub in old_content.subviews():
                sub.removeFromSuperview()
            old_content.addSubview_(scroll_view)
        else:
            self.setContentView_(scroll_view)

        # 设置窗口初始大小：720×860，与 initWithContentRect 保持一致；
        # 若内容总高 + 标题栏超过屏幕可视区，自动夹在屏幕内，溢出部分走 ScrollView 滚动。
        screen = AppKit.NSScreen.mainScreen().visibleFrame()
        target_h = min(860, screen.size.height - 60)
        self.setFrame_display_animate_(
            Foundation.NSMakeRect(self.frame().origin.x, self.frame().origin.y, 720, target_h),
            True, False
        )

    def numberOfRowsInTableView_(self, table):
        if table == self.ppt_table_view:
            config = load_config()
            ppt = config.get("ppt", {})
            return len(ppt.get("templates", []))
        return 0

    def tableView_objectValueForTableColumn_row_(self, table, col, row):
        if table == self.ppt_table_view:
            config = load_config()
            templates = config.get("ppt", {}).get("templates", [])
            if row < len(templates):
                tmpl = templates[row]
                return f"{tmpl['name']}  ({tmpl['file']})"
        return ""

    # ========== 按钮动作 ==========
    def openColorEditor_(self, sender):
        config_key = sender.representedObject()
        from color_editor_window import ColorEditorWindow
        title = "气泡颜色" if config_key == "bubble_colors" else "名牌文字颜色"
        win = ColorEditorWindow.alloc().initWithConfigKey_title_(config_key, title)
        if win:
            win.makeKeyAndOrderFront_(None)
            win.orderFrontRegardless()

    def openImageUploadConfig_(self, sender):
        print("[DEBUG] openImageUploadConfig_ 被点击 (sender={})".format(sender))
        try:
            from image_upload_config_window import ImageUploadConfigWindow
            win = ImageUploadConfigWindow.alloc().initWithController_(self.controller)
            if win is None:
                print("[ERROR] ImageUploadConfigWindow 初始化返回 None")
                return
            # 双重 makeKey + orderFrontRegardless 防被父窗口遮挡（其他 openXxx_ 都这么做）
            win.makeKeyAndOrderFront_(None)
            win.orderFrontRegardless()
            print("[DEBUG] 视觉图片配置窗口已弹出")
        except Exception as e:
            import traceback
            print("[ERROR] 打开视觉图片配置窗口失败：")
            traceback.print_exc()

    def openModels_(self, sender):
        from model_manager import ModelManagerWindow
        win = ModelManagerWindow.alloc().initWithController_(self.controller)
        if win:
            win.makeKeyAndOrderFront_(None)

    def openChatShortcuts_(self, sender):
        """打开「聊天快捷入口」统一编辑器（方案 C：替代原 SkillManager / ApiToolsConfig）。"""
        print("[DEBUG] openChatShortcuts_ 被点击")
        try:
            from chat_shortcuts_window import ChatShortcutsWindow
            win = ChatShortcutsWindow.alloc().initWithController_(self.controller)
            if win is None:
                print("[ERROR] ChatShortcutsWindow 初始化返回 None")
                return
            win.makeKeyAndOrderFront_(None)
            win.orderFrontRegardless()
        except Exception as e:
            import traceback
            print("[ERROR] 打开聊天快捷入口编辑器失败：")
            traceback.print_exc()

    def _open_skill_config_by_type(self, skill_type, module_name, cls_name, init_kind):
        """按 skill.type 定位其索引并打开对应的技能参数配置窗口。

        init_kind: "index" -> initWithSkillIndex_(idx)；"controller" -> initWithController_(self.controller)
        """
        try:
            from config import load_config
            skills = load_config().get("skills", []) or []
            idx = next((i for i, s in enumerate(skills) if s.get("type") == skill_type), -1)
            if idx < 0:
                print(f"[ERROR] 未找到 type={skill_type} 的技能，无法打开配置")
                return
            mod = __import__(module_name)
            cls = getattr(mod, cls_name)
            if init_kind == "index":
                win = cls.alloc().initWithSkillIndex_(idx)
            else:
                win = cls.alloc().initWithController_(self.controller)
            if win is None:
                print(f"[ERROR] {cls_name} 初始化返回 None")
                return
            win.makeKeyAndOrderFront_(None)
            win.orderFrontRegardless()
        except Exception:
            import traceback
            print(f"[ERROR] 打开 {cls_name} 失败：")
            traceback.print_exc()

    def openAccountingSkillConfig_(self, sender):
        """打开本地「记账」技能的参数配置（分类树/账本等）。"""
        self._open_skill_config_by_type("accounting", "accounting_config_window",
                                        "AccountingConfigWindow", "index")

    def openGoldPriceSkillConfig_(self, sender):
        """打开「金价」技能的参数配置。"""
        self._open_skill_config_by_type("gold_price", "gold_price_config_window",
                                        "GoldPriceConfigWindow", "index")

    def openExcelReportSkillConfig_(self, sender):
        """打开「报表生成」技能的参数配置（Excel 报表技能级设置，非单个模板）。"""
        # 注意：Excel 模板卡片里的「配置」打开的是 ExcelTemplateConfigWindow（按模板），
        # 与本处的 ExcelReportConfigWindow（技能级，读 config["excel_report"]）不是同一个窗口。
        self._open_skill_config_by_type("excel_report", "excel_report_config_window",
                                        "ExcelReportConfigWindow", "controller")

    def openApiAccountingConfig_(self, sender):
        """打开 AI 记账工具（API-Tool）配置窗口。"""
        print("[DEBUG] openApiAccountingConfig_ 被点击")
        try:
            from api_accounting_config_window import ApiAccountingConfigWindow
            win = ApiAccountingConfigWindow.alloc().initWithController_(self.controller)
            if win is None:
                print("[ERROR] ApiAccountingConfigWindow 初始化返回 None")
                return
            win.makeKeyAndOrderFront_(None)
            win.orderFrontRegardless()
        except Exception as e:
            import traceback
            print("[ERROR] 打开 AI 记账工具配置窗口失败：")
            traceback.print_exc()

    def openApiToolEditor_(self, sender):
        """打开「AI Tool 工具」编辑器（管理 api_tools.tools 工具定义：name/action/action_config/system_hint）。"""
        print("[DEBUG] openApiToolEditor_ 被点击")
        try:
            from api_tool_editor_window import ApiToolEditorWindow
            win = ApiToolEditorWindow.alloc().initWithController_(self.controller)
            if win is None:
                print("[ERROR] ApiToolEditorWindow 初始化返回 None")
                return
            win.makeKeyAndOrderFront_(None)
            win.orderFrontRegardless()
        except Exception as e:
            import traceback
            print("[ERROR] 打开 AI Tool 工具编辑器失败：")
            traceback.print_exc()

    def openAssetConfig_(self, sender):
        asset_id = sender.representedObject()
        from asset_config_window import AssetConfigWindow
        win = AssetConfigWindow.alloc().initWithAssetId_(asset_id)
        if win:
            win.makeKeyAndOrderFront_(None)
            win.orderFrontRegardless()

    def openAgentConfig_(self, sender):
        agent_id = sender.representedObject()
        print(f"[DEBUG] openAgentConfig_ triggered, agent_id={agent_id}")
        try:
            from agent_config_window import AgentConfigWindow
            win = AgentConfigWindow.alloc().initWithAgentId_(agent_id)
            if win:
                win.makeKeyAndOrderFront_(None)
                win.orderFrontRegardless()
            else:
                print("[DEBUG] AgentConfigWindow init returned None")
        except Exception as e:
            import traceback
            print("[ERROR] Failed to open agent config:")
            traceback.print_exc()

    def addAgent_(self, sender):
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("新增 Agent")
        alert.addButtonWithTitle_("创建")
        alert.addButtonWithTitle_("取消")

        view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 300, 100))
        id_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 75, 60, 24))
        id_label.setStringValue_("ID:")
        id_label.setBezeled_(False);
        id_label.setDrawsBackground_(False);
        id_label.setEditable_(False)
        view.addSubview_(id_label)
        id_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(65, 72, 220, 24))
        view.addSubview_(id_input)

        name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 45, 60, 24))
        name_label.setStringValue_("名称:")
        name_label.setBezeled_(False);
        name_label.setDrawsBackground_(False);
        name_label.setEditable_(False)
        view.addSubview_(name_label)
        name_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(65, 42, 220, 24))
        view.addSubview_(name_input)

        type_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 15, 60, 24))
        type_label.setStringValue_("类型:")
        type_label.setBezeled_(False);
        type_label.setDrawsBackground_(False);
        type_label.setEditable_(False)
        view.addSubview_(type_label)
        type_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(65, 10, 150, 24))
        type_popup.addItemsWithTitles_(["子Agent", "主Agent"])
        view.addSubview_(type_popup)

        alert.setAccessoryView_(view)

        if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
            agent_id = id_input.stringValue().strip()
            agent_name = name_input.stringValue().strip()
            if not agent_id or not agent_name:
                return
            agent_type = "specialist" if type_popup.indexOfSelectedItem() == 0 else "orchestrator"
            new_agent = {
                "id": agent_id,
                "name": agent_name,
                "type": agent_type,
                "description": "",
                "enabled": True,
                "model": "default",
                "tools": [],
                "trigger_keywords": [] if agent_type == "specialist" else None,
                "routing_threshold": 0.7 if agent_type == "orchestrator" else None
            }
            config = load_config()
            agents = config.get("agents", [])
            agents.append(new_agent)
            config["agents"] = agents
            save_config(config)
            # 调用模块函数刷新卡片
            refresh_agent_card(self)

    def _extract_ppt_layouts(self, file_path):
        """从 pptx 文件中提取所有版式及占位符信息，关键词默认使用占位符默认文本"""
        from pptx import Presentation
        import logging
        logger = logging.getLogger(__name__)
        try:
            prs = Presentation(file_path)
        except Exception as e:
            logger.error(f"无法打开模板文件 {file_path}: {e}")
            return []

        layouts = []
        for layout in prs.slide_layouts:
            placeholders = []
            for ph in layout.placeholders:
                default_text = ph.text if ph.has_text_frame else ""
                # 默认关键词：取默认文本第一行有效内容
                if default_text.strip():
                    first_line = default_text.strip().split('\n')[0].strip()
                    keywords = [first_line] if first_line else []
                else:
                    keywords = []

                placeholders.append({
                    "idx": ph.placeholder_format.idx,
                    "type": str(ph.placeholder_format.type),
                    "name": ph.name,
                    "left": ph.left,
                    "top": ph.top,
                    "width": ph.width,
                    "height": ph.height,
                    "default_text": default_text,
                    "keywords": keywords
                })
            layouts.append({
                "layout_name": layout.name,
                "keywords": [],
                "placeholders": placeholders
            })
        logger.info(f"共提取 {len(layouts)} 个版式")
        return layouts

    def addPPT_(self, sender):
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setCanChooseFiles_(True)
        panel.setAllowedFileTypes_(["pptx"])
        panel.setAllowsMultipleSelection_(False)
        if panel.runModal() != AppKit.NSModalResponseOK:
            return
        file_path = panel.URLs()[0].path()
        config = load_config()
        ppt_conf = config.setdefault("ppt", {})
        template_dir = ppt_conf.get("template_dir", "ppt_templates")
        os.makedirs(template_dir, exist_ok=True)

        import re
        base_name = os.path.splitext(os.path.basename(file_path))[0]
        tmpl_name = re.sub(r'[\\/*?:"<>|]', '_', base_name)
        tmpl_subdir = os.path.join(template_dir, tmpl_name)
        os.makedirs(tmpl_subdir, exist_ok=True)
        dest = os.path.join(tmpl_subdir, "template.pptx")
        shutil.copy(file_path, dest)

        # 提取版式信息
        layouts = self._extract_ppt_layouts(dest)

        # 创建独立配置文件
        config_file_rel = f"{tmpl_name}/config.json"
        config_file_abs = os.path.join(template_dir, config_file_rel)
        if not os.path.exists(config_file_abs):
            with open(config_file_abs, 'w', encoding='utf-8') as f:
                json.dump({"name": tmpl_name, "layouts": layouts}, f, ensure_ascii=False, indent=2)

        new_tmpl = {
            "name": tmpl_name,
            "file": f"{tmpl_name}/template.pptx",
            "config_file": config_file_rel
        }
        templates = ppt_conf.setdefault("templates", [])
        templates.append(new_tmpl)
        save_config(config)

        self._rebuildUI()

        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("模板已添加")
        alert.setInformativeText_(f"模板“{tmpl_name}”已保存，建议进入“配置”点击“刷新缩略图”生成版式预览。")
        alert.addButtonWithTitle_("好的")
        alert.runModal()

    def openPPTConfig_(self, sender):
        idx_str = sender.representedObject()
        if idx_str is None:
            return
        try:
            row = int(idx_str)
            config = load_config()
            templates = config.get("ppt", {}).get("templates", [])
            if row < len(templates):
                tmpl = templates[row]
                from ppt_config_window import PPTConfigWindow
                win = PPTConfigWindow.alloc().initWithTemplate_row_(tmpl, row)
                if win is None:
                    print("[PPTConfig] 窗口创建失败，initWithTemplate_row_ 返回 None")
                    return
                win.setReleasedWhenClosed_(False)
                win.makeKeyAndOrderFront_(None)
        except Exception as e:
            import traceback
            print("[PPTConfig] 打开配置窗口失败：")
            traceback.print_exc()

    def _rebuildUI(self):
        """移除旧内容视图，重新构建整个界面，以反映配置更改。"""
        print("[DEBUG] _rebuildUI 被调用")
        # 获取当前内容视图
        content = self.contentView()
        if content:
            # 移除所有子视图
            for sub in content.subviews():
                sub.removeFromSuperview()
        # 重新构建 UI
        self._buildUI()
        # 确保窗口重绘
        self.display()

    # ========== Excel 模板管理 ==========

    def addExcelTemplate_(self, sender):
        """新增 Excel 模板"""
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setCanChooseFiles_(True)
        panel.setAllowedFileTypes_(["xlsx", "xls"])
        panel.setAllowsMultipleSelection_(False)
        if panel.runModal() != AppKit.NSModalResponseOK:
            return
        file_path = panel.URLs()[0].path()
        config = load_config()
        excel_conf = config.setdefault("excel_report", {})
        template_dir = excel_conf.get("template_dir", "excel_templates")
        os.makedirs(template_dir, exist_ok=True)

        import re
        from datetime import datetime
        base_name = os.path.splitext(os.path.basename(file_path))[0]
        tmpl_name = re.sub(r'[\\/*?:"<>|]', '_', base_name)

        # 检查是否已存在同名模板
        from excel_report.template_manager import TemplateManager
        tm = TemplateManager(template_dir)
        existing = tm.get_template_by_name(tmpl_name)

        if existing:
            # 提示是否覆盖
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_(f"模板「{tmpl_name}」已存在")
            alert.setInformativeText_("是否用新文件覆盖旧模板？")
            alert.addButtonWithTitle_("覆盖")
            alert.addButtonWithTitle_("取消")
            if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
                return
            # 覆盖模式
            tm.add_template(file_path, tmpl_name, overwrite=True)
        else:
            # 新增模式
            tm.add_template(file_path, tmpl_name, overwrite=False)

        # ✅ 发送通知刷新界面
        Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
            'ExcelTemplateChanged', None
        )

        self._rebuildUI()

        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("模板已添加")
        alert.setInformativeText_(f"模板“{tmpl_name}”已保存")
        alert.addButtonWithTitle_("好的")
        alert.runModal()

    def openExcelConfig_(self, sender):
        """打开 Excel 模板配置窗口"""
        idx_str = sender.representedObject()
        print(f"[DEBUG] openExcelConfig_ 被调用, idx_str={idx_str}")
        if idx_str is None:
            print("[DEBUG] idx_str 为 None，退出")
            return
        try:
            row = int(idx_str)
            print(f"[DEBUG] row={row}")

            # ✅ 从 templates_meta.json 读取模板列表
            from excel_report.template_manager import TemplateManager
            config = load_config()
            template_dir = config.get("excel_report", {}).get("template_dir", "excel_templates")
            tm = TemplateManager(template_dir)
            templates = tm.list_templates()
            print(f"[DEBUG] templates 数量: {len(templates)}")

            if row < len(templates):
                tmpl = templates[row]
                print(f"[DEBUG] 模板名称: {tmpl.get('name')}")
                from excel_template_config_window import ExcelTemplateConfigWindow
                print("[DEBUG] 导入 ExcelTemplateConfigWindow 成功")
                win = ExcelTemplateConfigWindow.alloc().initWithTemplate_row_(tmpl, row)
                print(f"[DEBUG] 窗口创建结果: {win}")
                if win is None:
                    print("[DEBUG] 窗口创建失败，返回 None")
                    alert = AppKit.NSAlert.alloc().init()
                    alert.setMessageText_("打开配置失败")
                    alert.setInformativeText_("Excel 模板配置窗口创建失败，请查看终端日志。")
                    alert.addButtonWithTitle_("好的")
                    alert.runModal()
                    return
                win.setReleasedWhenClosed_(False)
                win.makeKeyAndOrderFront_(None)
                print("[DEBUG] 窗口已显示")
            else:
                print(f"[DEBUG] row {row} 超出模板范围")
        except Exception as e:
            import traceback
            print(f"[ERROR] openExcelConfig_ 失败: {e}")
            traceback.print_exc()

    def windowWillClose_(self, notification):
        """窗口关闭时移除通知监听"""
        print("[DEBUG] GlobalSettingsWindow 关闭，延迟移除通知监听")
        # 关键：windowWillClose_ 本身是由 NSNotificationCenter 派发 NSWindowWillCloseNotification
        # 时回调的。若在派发过程中同步调用 removeObserver_，会破坏通知中心正在遍历的观察者表，
        # 导致段错误（崩溃栈只剩 app.run()，无任何 Python 帧）。故延迟到下一轮 run loop 再移除。
        self.performSelectorOnMainThread_withObject_waitUntilDone_(
            "cleanupObservers:", None, False
        )

    def cleanupObservers_(self, _):
        """在 windowWillClose_ 派发结束后的下一轮 run loop 移除全部监听，避免悬空 observer。"""
        try:
            nc = Foundation.NSNotificationCenter.defaultCenter()
            nc.removeObserver_(self)
            self.setDelegate_(None)
        except Exception as e:
            import traceback
            traceback.print_exc()