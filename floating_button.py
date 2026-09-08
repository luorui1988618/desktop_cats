# floating_button.py（完整版，已增加异常捕获和弹窗提示）
import warnings
warnings.filterwarnings("ignore", message=r".*ObjCPointerWarning.*")
import AppKit
import Foundation
import objc
from config import save_config


class FloatingButton(AppKit.NSWindow):
    def initWithController_(self, controller):
        rect = Foundation.NSMakeRect(30, 30, 60, 60)
        self = objc.super(FloatingButton, self).initWithContentRect_styleMask_backing_defer_(
            rect,
            AppKit.NSWindowStyleMaskBorderless,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.controller = controller
        self.setOpaque_(False)
        self.setBackgroundColor_(AppKit.NSColor.clearColor())
        self.setLevel_(AppKit.NSFloatingWindowLevel + 1)
        self.setCollectionBehavior_(
            AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces |
            AppKit.NSWindowCollectionBehaviorStationary
        )
        self.setHidesOnDeactivate_(False)
        self.setMovableByWindowBackground_(True)
        self.setHasShadow_(True)
        self.setAcceptsMouseMovedEvents_(True)
        self.setIgnoresMouseEvents_(False)

        view = AppKit.NSView.alloc().initWithFrame_(rect)
        view.setWantsLayer_(True)
        bg_color = AppKit.NSColor.colorWithRed_green_blue_alpha_(0.82, 0.91, 1.0, 0.55)
        if not hasattr(self, '_retained_nscolors'):
            self._retained_nscolors = []
        self._retained_nscolors.append(bg_color)
        view.layer().setBackgroundColor_(bg_color.CGColor())
        view.layer().setCornerRadius_(30)

        label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(15, 15, 30, 30))
        label.setStringValue_("🐾")
        label.setBezeled_(False)
        label.setDrawsBackground_(False)
        label.setEditable_(False)
        label.setSelectable_(False)
        label.setFont_(AppKit.NSFont.systemFontOfSize_(20))
        view.addSubview_(label)

        self.setContentView_(view)
        self.makeKeyAndOrderFront_(None)
        return self

    def openAuditLog_(self, sender):
        """AI 审计日志 → WKWebView 版；异常自动回退原生 AuditLogViewer。"""
        try:
            from web_pages.base import WebPageWindow
            from web_pages import audit_log  # noqa: F401  触发页面注册
            win = WebPageWindow.alloc().initWithPage_context_(
                "audit_log", {"controller": self.controller})
            if win is not None:
                return
            print("[WARN] audit_log Web 窗口创建失败，回退原生窗口")
        except Exception:
            import traceback
            traceback.print_exc()

        # ---- 回退：原生查看窗口 ----
        try:
            from audit_log_viewer import AuditLogViewer
            win = AuditLogViewer.alloc().initWithController_(None)
            if win:
                win.makeKeyAndOrderFront_(None)
            else:
                self._show_alert("审计日志窗口打开失败")
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._show_alert(f"打开审计日志失败:\n{str(e)}")

    def canBecomeKeyWindow(self):
        return True

    def mouseDown_(self, event):
        print("浮窗按钮被点击！", flush=True)
        # 先打印可用的宠物列表
        active = [p["display_name"] for p in self.controller.pets if p.get("status") == "active"]
        inactive = [p["display_name"] for p in self.controller.pets if p.get("status") != "active"]
        print(f"[DEBUG] 激活: {active}, 未激活: {inactive}", flush=True)
        self.showMenu_(event)

    def showMenu_(self, event):
        menu = AppKit.NSMenu.alloc().initWithTitle_("巡游中心")

        item1 = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("管理宠物...", "managePets:", "")
        item1.setTarget_(self)
        menu.addItem_(item1)

        active_pets = [p for p in self.controller.pets if p.get("status") == "active"]
        if active_pets:
            pet_submenu_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("巡游宠物", None, "")
            submenu = AppKit.NSMenu.alloc().initWithTitle_("巡游宠物")
            for pet in active_pets:
                subitem = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                    pet["display_name"], "switchToPet:", "")
                subitem.setTarget_(self)
                subitem.setRepresentedObject_(pet["system_name"])
                submenu.addItem_(subitem)
            pet_submenu_item.setSubmenu_(submenu)
            menu.addItem_(pet_submenu_item)

        inactive_pets = [p for p in self.controller.pets if p.get("status") != "active"]
        if inactive_pets:
            add_submenu_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("+ 巡游宠物", None, "")
            add_menu = AppKit.NSMenu.alloc().initWithTitle_("+ 巡游宠物")
            for pet in inactive_pets:
                add_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                    pet["display_name"], "activatePetFromMenu:", "")
                add_item.setTarget_(self)
                add_item.setRepresentedObject_(pet["system_name"])
                add_menu.addItem_(add_item)
            add_submenu_item.setSubmenu_(add_menu)
            menu.addItem_(add_submenu_item)

        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        building_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("巡游大楼设置...",
                                                                                      "buildingSettings:", "")
        building_item.setTarget_(self)
        menu.addItem_(building_item)

        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        settings_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("设置...", "openSettings:", "")
        settings_item.setTarget_(self)
        menu.addItem_(settings_item)

        # 新增：AI审计日志
        audit_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("AI审计日志", "openAuditLog:", "")
        audit_item.setTarget_(self)
        menu.addItem_(audit_item)

        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        quit_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("退出", "terminate:", "")
        quit_item.setTarget_(self)
        menu.addItem_(quit_item)

        AppKit.NSMenu.popUpContextMenu_withEvent_forView_(menu, event, self.contentView())

    def managePets_(self, sender):
        self.controller.show_manage_window()

    def switchToPet_(self, sender):
        pass

    def activatePetFromMenu_(self, sender):
        system_name = sender.representedObject()
        print(f"[DEBUG] activatePetFromMenu_ called: system_name={system_name}", flush=True)
        pet = next((p for p in self.controller.pets if p["system_name"] == system_name), None)
        if pet:
            self.controller.activate_pet(system_name, pet["display_name"])

    def buildingSettings_(self, sender):
        """巡游大楼设置 → WKWebView 版；异常自动回退原生 NSAlert。"""
        try:
            from web_pages.base import WebPageWindow
            from web_pages import building  # noqa: F401  触发页面注册
            win = WebPageWindow.alloc().initWithPage_context_(
                "building", {"controller": self.controller})
            if win is not None:
                return
            print("[WARN] building Web 窗口创建失败，回退原生设置窗")
        except Exception:
            import traceback
            traceback.print_exc()

        # ---- 回退：原生 NSAlert 设置窗 ----
        try:
            self._building_settings_native()
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._show_alert(f"打开巡游大楼设置失败:\n{str(e)}")

    def _building_settings_native(self):
        """原原生实现（Web 版异常时的回退路径）。"""
        config = self.controller.config
        building = config.setdefault("building", {})
        current_orient = building.get("orientation", "vertical")
        current_max = building.get("max_visible", 5)

        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("巡游大楼设置")
        alert.addButtonWithTitle_("保存")
        alert.addButtonWithTitle_("取消")

        view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 250, 100))

        ori_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 55, 80, 25))
        ori_label.setStringValue_("方向:")
        ori_label.setBezeled_(False)
        ori_label.setDrawsBackground_(False)
        ori_label.setEditable_(False)
        view.addSubview_(ori_label)

        ori_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(80, 50, 150, 25))
        ori_popup.addItemsWithTitles_(["垂直", "水平"])
        if current_orient == "horizontal":
            ori_popup.selectItemAtIndex_(1)
        else:
            ori_popup.selectItemAtIndex_(0)
        view.addSubview_(ori_popup)

        max_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 5, 100, 25))
        max_label.setStringValue_("最大楼层数:")
        max_label.setBezeled_(False)
        max_label.setDrawsBackground_(False)
        max_label.setEditable_(False)
        view.addSubview_(max_label)

        max_slider = AppKit.NSSlider.alloc().initWithFrame_(Foundation.NSMakeRect(100, 5, 140, 25))
        max_slider.setMinValue_(1)
        max_slider.setMaxValue_(5)
        max_slider.setIntValue_(current_max)
        max_slider.setAllowsTickMarkValuesOnly_(True)
        max_slider.setNumberOfTickMarks_(5)
        view.addSubview_(max_slider)

        alert.setAccessoryView_(view)
        if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
            orient = "vertical" if ori_popup.indexOfSelectedItem() == 0 else "horizontal"
            max_val = int(max_slider.intValue())
            building["orientation"] = orient
            building["max_visible"] = max_val
            save_config(config)
            self.controller._apply_building_layout(animated=True)

    def openSettings_(self, sender):
        # Web UI 试点：优先打开 WKWebView 版全局设置（settings_web_window），
        # 失败自动回退到原生版（global_settings），保证任何时候都能打开。
        try:
            from settings_web_window import SettingsWebWindow
            win = SettingsWebWindow.alloc().initWithController_(self.controller)
            if win is not None:
                win.makeKeyAndOrderFront_(None)
                win.orderFrontRegardless()
                return
        except Exception as e:
            print(f"[WARN] Web 版全局设置不可用，回退原生版: {e}")
        try:
            from global_settings import GlobalSettingsWindow
            win = GlobalSettingsWindow.alloc().initWithController_(self.controller)
            if win is None:
                self._show_alert("全局设置窗口创建失败")
            else:
                win.makeKeyAndOrderFront_(None)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._show_alert(f"打开设置失败:\n{str(e)}")

    def _show_alert(self, message):
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("错误")
        alert.setInformativeText_(message)
        alert.runModal()

    def terminate_(self, sender):
        self.controller.quit_app()
