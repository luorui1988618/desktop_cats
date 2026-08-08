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
    card.layer().setCornerRadius_(8)

    # 标题行（高度 45）
    title_row = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, agent_card_height - 45, card_width, 45))
    title_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(15, 12, 200, 20))
    title_label.setStringValue_("多Agent管理")
    title_label.setBezeled_(False);
    title_label.setDrawsBackground_(False);
    title_label.setEditable_(False)
    title_label.setFont_(AppKit.NSFont.boldSystemFontOfSize_(13))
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
            Foundation.NSMakeRect(0, 0, 700, 900),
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

        # 颜色缓存
        self._color_cache = {}

        def cg_color(r, g, b, a=1.0):
            key = (r, g, b, a)
            if key not in self._color_cache:
                ns = AppKit.NSColor.colorWithRed_green_blue_alpha_(r / 255.0, g / 255.0, b / 255.0, a)
                self._color_cache[key] = ns.CGColor()
            return self._color_cache[key]

        self.cg_color = cg_color
        self.bg_gray = cg_color(242, 242, 242, 1.0)
        self.border_light = cg_color(210, 210, 210, 1.0)
        self.border_gray = cg_color(128, 128, 128, 1.0)

        self.card_width = 660
        self.agent_card = None

        self._buildUI()
        self.center()
        self.makeKeyAndOrderFront_(None)
        return self

    # ✅ 通知处理方法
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
            label.setFont_(AppKit.NSFont.boldSystemFontOfSize_(13))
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
        card1.layer().setCornerRadius_(8)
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
        y += 120

        # ---------- 2. 名牌文字颜色卡片 ----------
        badge_colors = config.get("badge_text_colors", [])
        card2 = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, self.card_width, 110))
        card2.setWantsLayer_(True)
        card2.layer().setBackgroundColor_(self.bg_gray)
        card2.layer().setBorderWidth_(0.5)
        card2.layer().setBorderColor_(self.border_light)
        card2.layer().setCornerRadius_(8)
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
        y += 120

        # ---------- 3. 模型卡片 ----------
        models = config.get("models", [])
        model_card_h = 70 + max(len(models), 1) * 25
        card3 = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, self.card_width, model_card_h))
        card3.setWantsLayer_(True)
        card3.layer().setBackgroundColor_(self.bg_gray)
        card3.layer().setBorderWidth_(0.5)
        card3.layer().setBorderColor_(self.border_light)
        card3.layer().setCornerRadius_(8)
        card_header(card3, "模型")
        add_config_button(card3, "openModels:")

        y_off = model_card_h - 60
        if models:
            for i, model in enumerate(models):
                name = model.get('name', '未命名')
                enabled = model.get('enabled', False)
                status = "已启用" if enabled else "已禁用"
                tokens = model.get('max_reply_tokens', 30)
                info = f"{name} | {status} | 回复字数：{tokens}"
                label = AppKit.NSTextField.alloc().initWithFrame_(
                    Foundation.NSMakeRect(15, y_off - i * 25, self.card_width - 30, 20))
                label.setStringValue_(info)
                label.setBezeled_(False)
                label.setDrawsBackground_(False)
                label.setEditable_(False)
                label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
                card3.addSubview_(label)
        else:
            empty = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(15, y_off, 200, 20))
            empty.setStringValue_("暂无模型配置")
            empty.setBezeled_(False)
            empty.setDrawsBackground_(False)
            empty.setEditable_(False)
            card3.addSubview_(empty)
        content.addSubview_(card3)
        y += model_card_h + 10

        # ---------- 4. 功能管理卡片 ----------
        skills = config.get("skills", [])
        skill_card_h = 70 + max(len(skills), 1) * 25
        card4 = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, self.card_width, skill_card_h))
        card4.setWantsLayer_(True)
        card4.layer().setBackgroundColor_(self.bg_gray)
        card4.layer().setBorderWidth_(0.5)
        card4.layer().setBorderColor_(self.border_light)
        card4.layer().setCornerRadius_(8)
        card_header(card4, "功能管理")
        add_config_button(card4, "openSkillManager:")

        y_off4 = skill_card_h - 60
        name_map = {"accounting": "记账助手", "gold_price": "金价查询"}
        if skills:
            for i, skill in enumerate(skills):
                skill_type = skill.get("type", "未知")
                display_name = skill.get('display_name', name_map.get(skill_type, skill_type))
                trigger = skill.get("trigger", "")
                enabled = "启用" if skill.get("enabled", True) else "禁用"
                info = f"{display_name} | 触发词：{trigger} | {enabled}"
                label = AppKit.NSTextField.alloc().initWithFrame_(
                    Foundation.NSMakeRect(15, y_off4 - i * 25, self.card_width - 30, 20))
                label.setStringValue_(info)
                label.setBezeled_(False)
                label.setDrawsBackground_(False)
                label.setEditable_(False)
                label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
                card4.addSubview_(label)
        else:
            empty = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(15, y_off4, 200, 20))
            empty.setStringValue_("暂无功能")
            empty.setBezeled_(False)
            empty.setDrawsBackground_(False)
            empty.setEditable_(False)
            card4.addSubview_(empty)
        content.addSubview_(card4)
        y += skill_card_h + 10

        # ---------- 5. 智能录入卡片 ----------
        assets = config.get("assets", [])
        card5_height = 80 + max(len(assets), 1) * 35
        card5 = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, self.card_width, card5_height))
        card5.setWantsLayer_(True)
        card5.layer().setBackgroundColor_(self.bg_gray)
        card5.layer().setBorderWidth_(0.5)
        card5.layer().setBorderColor_(self.border_light)
        card5.layer().setCornerRadius_(8)
        card_header(card5, "智能录入")

        y_row5 = card5_height - 60
        if assets:
            for asset in assets:
                row = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y_row5, self.card_width - 20, 30))
                name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(5, 5, 200, 20))
                name_label.setStringValue_(asset.get("name", "未命名"))
                name_label.setBezeled_(False)
                name_label.setDrawsBackground_(False)
                name_label.setEditable_(False)
                name_label.setFont_(AppKit.NSFont.systemFontOfSize_(12))
                row.addSubview_(name_label)
                count_label5 = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(210, 5, 100, 20))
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
                card5.addSubview_(row)
                y_row5 -= 35
        else:
            empty = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(15, y_row5, 200, 20))
            empty.setStringValue_("暂无资产配置")
            empty.setBezeled_(False)
            empty.setDrawsBackground_(False)
            empty.setEditable_(False)
            empty.setFont_(AppKit.NSFont.systemFontOfSize_(12))
            card5.addSubview_(empty)
        content.addSubview_(card5)
        y += card5_height + 10

        # ---------- 6. 多Agent管理卡片 ----------
        self.agent_card = create_agent_card(self, y)
        if self.agent_card:
            content.addSubview_(self.agent_card)
            y += self.agent_card.frame().size.height + 10

        # ---------- 7. PPT 模板卡片 ----------
        ppt_templates = config.get("ppt", {}).get("templates", [])
        ppt_card_height = 80 + max(len(ppt_templates), 1) * 30
        card_ppt = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, self.card_width, ppt_card_height))
        card_ppt.setWantsLayer_(True)
        card_ppt.layer().setBackgroundColor_(self.bg_gray)
        card_ppt.layer().setBorderWidth_(0.5)
        card_ppt.layer().setBorderColor_(self.border_light)
        card_ppt.layer().setCornerRadius_(8)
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
        y += ppt_card_height + 10

        # ---------- 8. Excel 模板卡片 ----------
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
        card_excel.layer().setCornerRadius_(8)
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
        y += excel_card_height + 10

        # 调整内容视图高度
        final_height = max(780, y + 20)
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

        # 设置窗口初始大小
        self.setFrame_display_animate_(
            Foundation.NSMakeRect(self.frame().origin.x, self.frame().origin.y, 700, 700),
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

    def openModels_(self, sender):
        from model_manager import ModelManagerWindow
        win = ModelManagerWindow.alloc().initWithController_(self.controller)
        if win:
            win.makeKeyAndOrderFront_(None)

    def openSkillManager_(self, sender):
        from skill_manager_window import SkillManagerWindow
        win = SkillManagerWindow.alloc().initWithController_(self.controller)
        if win:
            win.makeKeyAndOrderFront_(None)
            win.orderFrontRegardless()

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
        print("[DEBUG] GlobalSettingsWindow 关闭，移除通知监听")
        Foundation.NSNotificationCenter.defaultCenter().removeObserver_name_object_(
            self, 'ExcelTemplateChanged', None
        )