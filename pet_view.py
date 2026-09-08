# pet_view.py
import os
import pygame
import AppKit
import Foundation
import objc
from pet import Pet
from assets_loader import get_available_actions, get_chinese_font
from config import DEFAULT_CONFIG, save_config
from settings_panel import show_settings_panel
from sequence_manager import SequenceManagerWindow

class PetView(AppKit.NSView):
    def initWithFrame_(self, frame):
        self = objc.super(PetView, self).initWithFrame_(frame)
        if self is None:
            return None

        self.config = DEFAULT_CONFIG
        self.pet_system = None
        self.pet_display = None
        self.pet = None
        self.controller = None
        self.chat_window = None

        self.mouse_inside = False
        # 不再需要自定义菜单相关属性，但保留以兼容旧代码（可忽略）
        self.menu_active = False
        self.menu_buttons = []
        self.menu_button_w = 90
        self.menu_button_h = 28
        self.menu_spacing = 2
        self.menu_padding = 4
        self.col_spacing = 10

        self.pygame_surface = pygame.Surface((int(frame.size.width), int(frame.size.height)), pygame.SRCALPHA)
        self.clock = pygame.time.Clock()
        self.tracking_area = None
        self.updateTrackingAreas()

        self.timer = None

        self.dragging = False
        self.drag_start = Foundation.NSPoint(0, 0)
        self.drag_offset = Foundation.NSPoint(0, 0)

        # 双击手势识别器
        double_click = AppKit.NSClickGestureRecognizer.alloc().initWithTarget_action_(self, "handleDoubleClick:")
        double_click.setNumberOfClicksRequired_(2)
        double_click.setDelaysPrimaryMouseButtonEvents_(False)
        self.addGestureRecognizer_(double_click)
        print("✔ 双击手势识别器已添加")

        return self

    # 必须返回 True 才能接收事件
    def acceptsFirstResponder(self):
        return True

    def handleDoubleClick_(self, gesture):
        """双击时打开聊天窗口"""
        print("🖱️ 双击手势被触发")
        if not self.pet:
            print(" pet 对象为空")
            return
        point = gesture.locationInView_(self)
        x, y = point.x, self.bounds().size.height - point.y
        print(f"双击位置: ({x:.1f}, {y:.1f}), 宠物 rect: {self.pet.rect}")
        if self.pet.rect.collidepoint(x, y):
            print("✔ 双击在宠物身上，准备打开聊天窗口")
            self._open_chat()
        else:
            print(" 双击不在宠物身上")

    # ---------- 以下方法保持不变 ----------
    def _setupPetFromProperties(self):
        if not self.pet_system or not self.pet_display:
            return
        pet_settings = {}
        if self.controller:
            for p in self.controller.pets:
                if p["system_name"] == self.pet_system:
                    pet_settings = p.get("settings", {})
                    break
        self.current_pet_system = self.pet_system
        self.pet = Pet(self.pet_system, self.pet_display, self.config, pet_settings)

        saved_scale = pet_settings.get("scale")
        if saved_scale is not None:
            self.pet.set_scale(saved_scale)
        else:
            target_height = self.config["display"]["target_pet_height"]
            if self.pet.original_height > target_height:
                auto_scale = target_height / self.pet.original_height
            else:
                auto_scale = 1.0
            auto_scale *= 2.0 / 3.0
            self.pet.set_scale(auto_scale)
            pet_settings["scale"] = auto_scale
            if self.controller:
                for p in self.controller.pets:
                    if p["system_name"] == self.pet_system:
                        p["settings"] = pet_settings
                        break
                save_pets(self.controller.pets)

        self.pet.window_width = self.pygame_surface.get_width()
        self.pet.window_height = self.pygame_surface.get_height()
        self.pet.x = self.pet.window_width - self.pet.rect.width - 20
        self.pet.rect.topleft = (self.pet.x, self.pet.y)

        if self.timer is None:
            self.timer = Foundation.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                1.0 / self.config["display"]["fps"],
                self,
                objc.selector(self.tick_, signature=b'v@:@'),
                None,
                True
            )

    def set_config(self, config):
        self.config = config
        if self.pet:
            self.pet.apply_config(config)

    def switch_pet(self, new_system, new_display):
        if not self.pet or new_system == self.current_pet_system:
            return
        old_cx = self.pet.x + self.pet.rect.width / 2.0
        old_cy = self.pet.y + self.pet.rect.height / 2.0
        self.pet = Pet(new_system, new_display, self.config)
        saved_scale = self.config["pet"]["default_scale"]
        if saved_scale != DEFAULT_CONFIG["pet"]["default_scale"]:
            self.pet.set_scale(saved_scale)
        else:
            target_height = self.config["display"]["target_pet_height"]
            auto_scale = (target_height / self.pet.original_height) if self.pet.original_height > target_height else 1.0
            auto_scale *= 2.0 / 3.0
            self.pet.set_scale(auto_scale)
            self.config["pet"]["default_scale"] = auto_scale
            save_config(self.config)
        self.pet.window_width = self.pygame_surface.get_width()
        self.pet.window_height = self.pygame_surface.get_height()
        self.pet.x = max(self._menu_required_width(), min(old_cx - self.pet.rect.width/2.0,
                          self.pet.window_width - self.pet.rect.width))
        self.pet.y = max(self._bubble_required_height(), min(old_cy - self.pet.rect.height/2.0,
                          self.pet.window_height - self.pet.rect.height - 50))
        self.pet.rect.topleft = (self.pet.x, self.pet.y)
        self.current_pet_system = new_system
        self._resize_window_to_pet()

    def _menu_required_width(self):
        panel_padding = self.menu_padding
        col_width = self.menu_button_w
        col_spacing = self.col_spacing
        seq_names = [s["name"] for s in self.pet.sequences] if self.pet and self.pet.sequences else []
        num_left = len(seq_names)
        num_right = 3
        max_rows = max(num_left, num_right)
        panel_content_width = col_width * 2 + col_spacing
        panel_w = panel_content_width + panel_padding * 2
        left_margin = 15
        return panel_w + left_margin

    def _bubble_required_height(self):
        if not self.pet or not self.pet.bubble_enabled:
            return 40
        if self.mouse_inside or self.pet.auto_bubble_active:
            text = self.pet.current_quote if self.mouse_inside else self.pet.auto_bubble_text
            if text:
                font = get_chinese_font(16)
                if font:
                    lines = self.pet._wrap_text(text, font, max_width=150)
                    line_height = font.get_sized_height() + 2
                    return max(40, len(lines) * line_height + 16)
        return 40

    def tick_(self, timer):
        if not self.pet:
            return
        self.pet.menu_min_width = self._menu_required_width()
        self.pet.bubble_min_height = self._bubble_required_height()
        self.pygame_surface.fill((0, 0, 0, 0))
        self.pet.is_hovered = self.mouse_inside
        self.pet.update()
        self.pet.draw(self.pygame_surface, show_bubble=self.mouse_inside)
        # 不再绘制自定义菜单
        # if self.menu_active:
        #     self._draw_side_menu()
        self.setNeedsDisplay_(True)
        # 驱动聊天窗口刷新
        if self.chat_window and not self.chat_window._closed:
            try:
                self.chat_window.tick()
            except Exception:
                pass

    def drawRect_(self, rect):
        data = pygame.image.tostring(self.pygame_surface, 'RGBA')
        width, height = self.pygame_surface.get_size()
        rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
            None, width, height, 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, width * 4, 32
        )
        mem = rep.bitmapData()
        row_bytes = width * 4
        rep_row_bytes = rep.bytesPerRow()
        for y in range(height):
            src_start = y * row_bytes
            dst_start = y * rep_row_bytes
            mem[dst_start:dst_start+row_bytes] = data[src_start:src_start+row_bytes]
        image = AppKit.NSImage.alloc().initWithSize_(Foundation.NSMakeSize(width, height))
        image.addRepresentation_(rep)
        image.drawInRect_(self.bounds())

    def updateTrackingAreas(self):
        if self.tracking_area:
            self.removeTrackingArea_(self.tracking_area)
        self.tracking_area = AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(),
            (AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingMouseMoved |
             AppKit.NSTrackingActiveInKeyWindow),
            self,
            None
        )
        self.addTrackingArea_(self.tracking_area)

    def _update_mouse_from_event(self, event):
        point = self.convertPoint_fromView_(event.locationInWindow(), None)
        x, y = point.x, self.bounds().size.height - point.y
        self.mouse_inside = self.pet.rect.collidepoint(x, y) if self.pet else False

    def mouseEntered_(self, event):
        self._update_mouse_from_event(event)

    def mouseMoved_(self, event):
        self._update_mouse_from_event(event)

    def mouseExited_(self, event):
        self.mouse_inside = False

    def mouseDown_(self, event):
        point = self.convertPoint_fromView_(event.locationInWindow(), None)
        x, y = point.x, self.bounds().size.height - point.y

        # 移除旧菜单处理
        # if self.menu_active:
        #     for rect, label in self.menu_buttons:
        #         if rect.collidepoint(x, y):
        #             self._handle_menu_action(label)
        #             self.menu_active = False
        #             return
        #     self.menu_active = False
        #     return

        if self.pet and self.pet.rect.collidepoint(x, y):
            self.dragging = True
            window = self.window()
            if window:
                self.drag_start = window.frame().origin
                mouse_screen = window.convertPointToScreen_(event.locationInWindow())
                self.drag_offset = Foundation.NSPoint(
                    mouse_screen.x - self.drag_start.x,
                    mouse_screen.y - self.drag_start.y
                )

    def mouseDragged_(self, event):
        if not self.dragging:
            return
        window = self.window()
        if not window:
            return
        mouse_screen = window.convertPointToScreen_(event.locationInWindow())
        new_x = mouse_screen.x - self.drag_offset.x
        new_y = mouse_screen.y - self.drag_offset.y
        window.setFrameOrigin_(Foundation.NSPoint(new_x, new_y))
        if self.controller:
            self.controller._apply_building_layout(animated=False)

    def mouseUp_(self, event):
        self.dragging = False

    def _open_chat(self):
        if not hasattr(self, '_opening_chat'):
            self._opening_chat = False
        if self._opening_chat:
            return
        self._opening_chat = True

        if not self.pet or not self.window():
            self._opening_chat = False
            return

        pet_frame = self.window().frame()
        screen = AppKit.NSScreen.mainScreen()
        visible = screen.visibleFrame()
        pet_center_x = pet_frame.origin.x + pet_frame.size.width / 2
        screen_center_x = visible.origin.x + visible.size.width / 2
        side = "right" if pet_center_x < screen_center_x else "left"

        pet_win = self.window()
        pet_win.setCanBecomeKeyWindow_(False)

        if self.chat_window is not None:
            if self.chat_window._closed or not self.chat_window.window:
                self.chat_window = None
            else:
                try:
                    self.chat_window.updatePositionWithPetFrame_side_(pet_frame, side)
                except Exception:
                    self.chat_window = None
                finally:
                    self._opening_chat = False
                return

        try:
            # ---- WKWebView 版聊天（唯一实现；原生 PyObjC ChatWindow 已下线） ----
            from web_pages.base import WebPageWindow
            from web_pages import chat as _chat_page  # noqa: F401  触发页面注册
            from chat_session import ChatSession
            session = ChatSession.alloc().initWithPet_side_(self.pet, side)
            session.setPetWindow_(pet_win)
            win = WebPageWindow.alloc().initWithPage_context_(
                "chat", {"controller": self.controller, "session": session})
            if win is None:
                raise RuntimeError("chat Web 窗口创建失败")
            session.bind_window(win)
            session.updatePositionWithPetFrame_side_(pet_frame, side)
            self.chat_window = session
            print("[chat] 已打开 WKWebView 版聊天窗口", flush=True)
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"[ERROR] 聊天窗口打开失败（无原生回退）: {e}", flush=True)
            self.chat_window = None
        finally:
            self._opening_chat = False

    # ─── 原生右键菜单 ───
    def rightMouseDown_(self, event):
        point = self.convertPoint_fromView_(event.locationInWindow(), None)
        x, y = point.x, self.bounds().size.height - point.y
        if not self.pet or not self.pet.rect.collidepoint(x, y):
            return

        menu = AppKit.NSMenu.alloc().init()
        menu.setTitle_("宠物操作")

        # 切换序列子菜单
        if self.pet.sequences:
            seq_menu = AppKit.NSMenu.alloc().init()
            seq_menu.setTitle_("切换序列")
            for seq in self.pet.sequences:
                seq_name = seq["name"]
                item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                    seq_name, "switchSequence:", ""
                )
                item.setTarget_(self)
                item.setRepresentedObject_(seq_name)
                seq_menu.addItem_(item)
            # 父级菜单项
            seq_parent = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                "切换序列", None, ""
            )
            seq_parent.setSubmenu_(seq_menu)
            menu.addItem_(seq_parent)

        # 恢复默认
        restore_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "恢复默认", "restoreDefaultSequence:", ""
        )
        restore_item.setTarget_(self)
        menu.addItem_(restore_item)

        menu.addItem_(AppKit.NSMenuItem.separatorItem())

        # 基本配置
        settings_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "基本配置", "openSettings:", ""
        )
        settings_item.setTarget_(self)
        menu.addItem_(settings_item)

        # 动作序列
        seq_mgr_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "动作序列", "openSequenceManager:", ""
        )
        seq_mgr_item.setTarget_(self)
        menu.addItem_(seq_mgr_item)

        # 使用更可靠的弹出方法
        AppKit.NSMenu.popUpContextMenu_withEvent_forView_(menu, event, self)

    # ─── 菜单动作 ───
    def switchSequence_(self, sender):
        seq_name = sender.representedObject()
        if seq_name and self.pet:
            self.pet.play_sequence(seq_name)
            self._resize_window_to_pet()

    def restoreDefaultSequence_(self, sender):
        if self.pet:
            self.pet.restore_sequence()
            self._resize_window_to_pet()

    def openSettings_(self, sender):
        """基本配置 → WKWebView 版（每次打开重新 load_config，颜色列表/顺序永远最新）。

        原生 settings_panel 持有启动时内存 config，颜色在 Web 配置页修改后
        下拉框不更新；Web 页 load_data 每次都读服务端 config.json，天然规避。
        任何异常自动回退原生 NSAlert 面板，保证功能不丢、不静默失败。
        """
        try:
            from web_pages.base import WebPageWindow
            from web_pages import basic_config  # noqa: F401  触发页面注册
            window = self.window()
            parent_frame = None
            if window is not None:
                f = window.frame()
                parent_frame = (f.origin.x, f.origin.y, f.size.width, f.size.height)
            ctx = {
                "pet_view": self,
                "pet": self.pet,
                "controller": self.controller,
                "pet_system": self.pet.system_name if self.pet is not None else self.pet_system,
                "parent_frame": parent_frame,
            }
            win = WebPageWindow.alloc().initWithPage_context_("basic_config", ctx)
            if win is not None:
                return
            print("[WARN] basic_config Web 窗口创建失败，回退原生面板")
        except Exception:
            import traceback
            traceback.print_exc()

        # ---- 回退：原生 NSAlert 面板 ----
        window = self.window()
        if hasattr(window, 'setCanBecomeKeyWindow_'):
            window.setCanBecomeKeyWindow_(False)
        try:
            if show_settings_panel(self.pet, self.config, self):
                self._resize_window_to_pet()
        finally:
            if hasattr(window, 'setCanBecomeKeyWindow_'):
                window.setCanBecomeKeyWindow_(True)

    def openSequenceManager_(self, sender):
        """动作序列 → WKWebView 版；任何异常自动回退原生 SequenceManagerWindow。"""
        window = self.window()
        try:
            from web_pages.base import WebPageWindow
            from web_pages import sequence  # noqa: F401  触发页面注册
            pet_system = self.pet.system_name if self.pet is not None else self.pet_system
            frame = None
            if window is not None:
                f = window.frame()
                frame = (f.origin.x, f.origin.y, f.size.width, f.size.height)
            ctx = {
                "pet_view": self,
                "pet": self.pet,
                "controller": self.controller,
                "pet_system": pet_system,
                "display_name": self.pet.display_name if self.pet is not None else pet_system,
                "parent_frame": frame,
            }
            win = WebPageWindow.alloc().initWithPage_context_("sequence", ctx)
            if win is not None:
                win.setTitle_("动作序列管理 - %s" % ctx["display_name"])
                return
            print("[WARN] sequence Web 窗口创建失败，回退原生窗口")
        except Exception:
            import traceback
            traceback.print_exc()

        # ---- 回退：原生窗口 ----
        if hasattr(window, 'setCanBecomeKeyWindow_'):
            window.setCanBecomeKeyWindow_(False)
        try:
            SequenceManagerWindow.alloc().initWithPet_view_(self.pet, self)
        finally:
            if hasattr(window, 'setCanBecomeKeyWindow_'):
                window.setCanBecomeKeyWindow_(True)
        self.pet.reload_sequences()
        self._resize_window_to_pet()

    def _resize_window_to_pet(self):
        if not self.pet:
            return
        cat_w = self.pet.rect.width
        cat_h = self.pet.rect.height
        badge_h = self.pet.badge_image.get_height() if self.pet.badge_image and self.pet.badge_enabled else 0
        bubble_h = self._bubble_required_height()
        extra_h = bubble_h + 6 + badge_h + 10
        menu_width = self._menu_required_width()
        new_w = max(cat_w + menu_width + 10, self.config["window"]["initial_width"])
        new_h = max(cat_h + extra_h + 20, self.config["window"]["initial_height"])

        window = self.window()
        if window is None:
            return
        frame = window.frame()
        old_x = frame.origin.x
        old_bottom_y = frame.origin.y
        new_frame = Foundation.NSMakeRect(old_x, old_bottom_y, new_w, new_h)
        window.setFrame_display_animate_(new_frame, True, False)

        self.pet.window_width = new_w
        self.pet.window_height = new_h
        self.pygame_surface = pygame.Surface((int(new_w), int(new_h)), pygame.SRCALPHA)
        self.updateTrackingAreas()

        print(f"[DEBUG] Resized window to {new_w}x{new_h}, pet rect: {self.pet.rect}")

    def stopTimer(self):
        if self.timer:
            self.timer.invalidate()
            self.timer = None