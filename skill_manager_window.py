# skill_manager_window.py
import AppKit
import Foundation
import objc
from config import load_config, save_config

class SkillManagerWindow(AppKit.NSWindow):
    def initWithController_(self, controller):
        self = objc.super(SkillManagerWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 600, 400),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.controller = controller
        self.setTitle_("功能管理")
        self.setReleasedWhenClosed_(False)

        # 持有配置窗口引用，防止被过早释放
        self.accounting_config_window = None

        self._buildUI()
        self.center()
        self.makeKeyAndOrderFront_(None)
        return self

    def _buildUI(self):
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 580, 380))
        content.setFlipped_(True)

        hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 350, 560, 20))
        hint.setStringValue_("已安装的智能功能（Skill），可单独启用/禁用与配置")
        hint.setBezeled_(False); hint.setDrawsBackground_(False); hint.setEditable_(False)
        hint.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        content.addSubview_(hint)

        scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 40, 580, 330))
        scroll.setHasVerticalScroller_(True)
        scroll.setBorderType_(AppKit.NSBezelBorder)

        self.card_container = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 560, 100))
        self.card_container.setFlipped_(True)
        scroll.setDocumentView_(self.card_container)
        content.addSubview_(scroll)

        self.setContentView_(content)
        self._refreshCards()

    def _refreshCards(self):
        for sub in self.card_container.subviews():
            sub.removeFromSuperview()
        config = load_config()
        skills = config.get("skills", [])
        y = 10
        card_width = 560
        for idx, skill in enumerate(skills):
            card = self._create_skill_card(skill, idx)
            card.setFrame_(Foundation.NSMakeRect(10, y, card_width, 70))
            self.card_container.addSubview_(card)
            y += 80
        self.card_container.setFrame_(Foundation.NSMakeRect(0, 0, card_width, max(y, 100)))

    def _create_skill_card(self, skill, idx):
        card = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 560, 70))
        card.setWantsLayer_(True)
        _card_bg = AppKit.NSColor.colorWithWhite_alpha_(0.95, 1.0)
        if not hasattr(self, '_retained_nscolors'):
            self._retained_nscolors = []
        self._retained_nscolors.append(_card_bg)
        card.layer().setBackgroundColor_(_card_bg.CGColor())
        card.layer().setBorderWidth_(0.5)
        card.layer().setBorderColor_(AppKit.NSColor.lightGrayColor().CGColor())
        card.layer().setCornerRadius_(6)

        skill_type = skill.get("type", "未知")
        # 优先显示用户自定义的功能名称
        display_name = skill.get("display_name", "")
        if not display_name:
            name_map = {"accounting": "记账助手", "gold_price": "金价查询"}
            display_name = name_map.get(skill_type, skill_type)

        name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 40, 150, 20))
        name_label.setStringValue_(display_name)
        name_label.setBezeled_(False);
        name_label.setDrawsBackground_(False);
        name_label.setEditable_(False)
        name_label.setFont_(AppKit.NSFont.boldSystemFontOfSize_(13))
        card.addSubview_(name_label)

        trigger_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 20, 200, 16))
        trigger_label.setStringValue_(f"触发词：{skill.get('trigger', '')}")
        trigger_label.setBezeled_(False);
        trigger_label.setDrawsBackground_(False);
        trigger_label.setEditable_(False)
        trigger_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        card.addSubview_(trigger_label)

        # 启用复选框
        enabled = skill.get("enabled", True)
        checkbox = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(220, 38, 80, 25))
        checkbox.setButtonType_(AppKit.NSSwitchButton)
        checkbox.setTitle_("启用")
        checkbox.setState_(AppKit.NSControlStateValueOn if enabled else AppKit.NSControlStateValueOff)
        checkbox.setTarget_(self)
        checkbox.setAction_("toggleSkill:")
        checkbox.setTag_(idx)
        card.addSubview_(checkbox)

        # 配置按钮（向左移，腾出空间）
        config_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(340, 35, 90, 28))
        config_btn.setTitle_("配置")
        config_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        config_btn.setTarget_(self)
        config_btn.setAction_("openSkillConfig:")
        config_btn.setTag_(idx)
        card.addSubview_(config_btn)

        # 功能名称编辑区（第二行）
        fn_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(220, 12, 50, 18))
        fn_label.setStringValue_("功能名：")
        fn_label.setBezeled_(False);
        fn_label.setDrawsBackground_(False);
        fn_label.setEditable_(False)
        fn_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        card.addSubview_(fn_label)

        fn_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(270, 10, 100, 22))
        fn_input.setStringValue_(skill.get("display_name", ""))
        fn_input.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
        fn_input.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        fn_input.setTag_(idx + 1000)  # 通过 tag 查找
        card.addSubview_(fn_input)

        save_name_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(380, 10, 60, 22))
        save_name_btn.setTitle_("保存")
        save_name_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save_name_btn.setTarget_(self)
        save_name_btn.setAction_("saveSkillDisplayName:")
        save_name_btn.setTag_(idx)
        card.addSubview_(save_name_btn)

        return card

    def toggleSkill_(self, sender):
        idx = sender.tag()
        config = load_config()
        skills = config.get("skills", [])
        if 0 <= idx < len(skills):
            skills[idx]["enabled"] = (sender.state() == AppKit.NSControlStateValueOn)
            config["skills"] = skills
            save_config(config)

    def saveSkillDisplayName_(self, sender):
        idx = sender.tag()
        config = load_config()
        skills = config.get("skills", [])
        if 0 <= idx < len(skills):
            # 通过 tag 找到对应的输入框（tag = idx + 1000）
            input_field = None
            for sub in self.card_container.subviews():
                if hasattr(sub, 'subviews'):
                    for v in sub.subviews():
                        if isinstance(v, AppKit.NSTextField) and v.tag() == idx + 1000:
                            input_field = v
                            break
                if input_field:
                    break
            if input_field:
                new_name = input_field.stringValue().strip()
                if new_name:
                    skills[idx]["display_name"] = new_name
                    config["skills"] = skills
                    save_config(config)
                    self._refreshCards()  # 刷新界面显示新名称

    def openSkillConfig_(self, sender):
        idx = sender.tag()
        print(f"[SkillManager] 打开 Skill 配置，索引: {idx}")
        try:
            config = load_config()
            skills = config.get("skills", [])
            if 0 <= idx < len(skills):
                skill = skills[idx]
                skill_type = skill.get("type", "")
                if skill_type == "accounting":
                    from accounting_config_window import AccountingConfigWindow
                    win = AccountingConfigWindow.alloc().initWithSkillIndex_(idx)
                    if win:
                        print("[SkillManager] AccountingConfigWindow 创建成功，准备显示")
                        win.makeKeyAndOrderFront_(None)
                        win.orderFrontRegardless()
                    else:
                        print("[SkillManager]  AccountingConfigWindow 初始化返回 None")
                elif skill_type == "gold_price":
                    from gold_price_config_window import GoldPriceConfigWindow
                    win = GoldPriceConfigWindow.alloc().initWithSkillIndex_(idx)
                    if win:
                        print("[SkillManager] GoldPriceConfigWindow 创建成功，准备显示")
                        win.makeKeyAndOrderFront_(None)
                        win.orderFrontRegardless()
                    else:
                        print("[SkillManager]  GoldPriceConfigWindow 初始化返回 None")
                elif skill_type == "excel_report":
                    print(f"[DEBUG] 打开 Excel Report 配置，索引: {idx}")
                    print(f"[DEBUG] self.controller = {self.controller}")
                    try:
                        from excel_report_config_window import ExcelReportConfigWindow
                        print("[DEBUG] 导入 ExcelReportConfigWindow 成功")
                        win = ExcelReportConfigWindow.alloc().initWithController_(self.controller)
                        print(f"[DEBUG] 窗口创建结果: {win}")
                        if win:
                            win.makeKeyAndOrderFront_(None)
                            win.orderFrontRegardless()
                            print("[DEBUG] 窗口已显示")
                        else:
                            print("[DEBUG] 窗口创建失败，返回 None")
                            # 显示错误提示
                            alert = AppKit.NSAlert.alloc().init()
                            alert.setMessageText_("打开配置失败")
                            alert.setInformativeText_("Excel Report 配置窗口创建失败，请查看终端日志。")
                            alert.addButtonWithTitle_("好的")
                            alert.runModal()
                    except Exception as e:
                        import traceback
                        print(f"[ERROR] 打开 Excel Report 配置失败: {e}")
                        traceback.print_exc()
                        alert = AppKit.NSAlert.alloc().init()
                        alert.setMessageText_("打开配置失败")
                        alert.setInformativeText_(str(e))
                        alert.addButtonWithTitle_("好的")
                        alert.runModal()
                else:
                    print(f"[SkillManager] 未知 Skill 类型: {skill_type}")
            else:
                print(f"[SkillManager]  Skill 索引 {idx} 超出范围")
        except Exception:
            import traceback
            print("[SkillManager] 打开配置窗口时发生异常：")
            traceback.print_exc()
