# controller.py
import os
import AppKit
import Foundation
from config import load_pets, save_pets
from pet_view import PetView
from pet import Pet
from building import BuildingLayout
from pet_window import PetWindow


class PetController:
    def __init__(self, config):
        self.config = config
        self.pets = load_pets()
        for p in self.pets:
            if "window_x" not in p:
                p["window_x"] = None
            if "window_y" not in p:
                p["window_y"] = None
        self.windows = {}
        self.building = BuildingLayout(config)
        self.manage_window = None
        self.floating_button = None

    def start(self):
        active_pets = [p for p in self.pets if p.get("status") == "active"]
        has_saved_positions = any(p.get("window_x") is not None for p in active_pets)

        for pet in active_pets:
            pos = None
            if pet.get("window_x") is not None and pet.get("window_y") is not None:
                pos = (pet["window_x"], pet["window_y"])
            self._add_pet_window(pet["system_name"], pet["display_name"], pos)

        from floating_button import FloatingButton
        self.floating_button = FloatingButton.alloc().initWithController_(self)

        if not has_saved_positions:
            self._apply_building_layout(animated=False)

    def _add_pet_window(self, system_name, display_name, pos=None):
        screen = AppKit.NSScreen.mainScreen()
        visible = screen.visibleFrame()
        if pos:
            x, y = pos
            # 检查是否和其他窗口位置重叠，重叠则偏移
            for wn in self.windows.values():
                if wn and wn.isVisible():
                    f = wn.frame()
                    if abs(f.origin.x - x) < 20 and abs(f.origin.y - y) < 20:
                        offset = len(self.windows) * 30
                        x = visible.origin.x + visible.size.width - 300 - 20 - offset
                        y = visible.origin.y + 20 + offset
                        break
        else:
            # 为新窗口分配独立位置，按已有窗口数量偏移
            offset = len(self.windows) * 30
            x = visible.origin.x + visible.size.width - 300 - 20 - offset
            y = visible.origin.y + 20 + offset
        rect = Foundation.NSMakeRect(x, y, 300, 300)
        window = PetWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, AppKit.NSWindowStyleMaskBorderless, AppKit.NSBackingStoreBuffered, False
        )
        # 关键：显式关闭「关闭时自动释放」，把 PetWindow 的释放时机完全交给 PyObjC
        # 的 Python 代理生命周期管理，避免 close() 时 AppKit 与 PyObjC 各 release 一次
        # 导致的双重释放（segmentation fault）。全项目其他 Cocoa 窗口均如此设置。
        window.setReleasedWhenClosed_(False)
        window.setOpaque_(False)
        window.setBackgroundColor_(AppKit.NSColor.clearColor())
        # 调试：设置半透明背景色确认窗口位置
        window.setLevel_(AppKit.NSFloatingWindowLevel + 2)
        window.setCollectionBehavior_(
            AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces |
            AppKit.NSWindowCollectionBehaviorStationary
        )
        window.setHidesOnDeactivate_(False)
        window.setTitle_(display_name)
        window.setMovableByWindowBackground_(True)
        window.setAcceptsMouseMovedEvents_(True)

        view = PetView.alloc().initWithFrame_(rect)
        view.pet_system = system_name
        view.pet_display = display_name
        view.set_config(self.config)
        view.controller = self
        view._setupPetFromProperties()
        window.setContentView_(view)
        view._resize_window_to_pet()
        # 确保 timer 已启动（_setupPetFromProperties 中创建的 timer 在 setContentView 后才生效）
        if view.timer is None:
            view._setupPetFromProperties()
        window.makeKeyAndOrderFront_(None)

        # 强制窗口在可见区域内
        screen = AppKit.NSScreen.mainScreen()
        visible = screen.visibleFrame()
        frame = window.frame()
        fx, fy = frame.origin.x, frame.origin.y
        fw, fh = frame.size.width, frame.size.height
        if fx + fw > visible.origin.x + visible.size.width or fx < visible.origin.x:
            fx = visible.origin.x + visible.size.width - fw - self.config["window"]["margin"]
        if fy + fh > visible.origin.y + visible.size.height or fy < visible.origin.y:
            fy = visible.origin.y + visible.size.height - fh - self.config["window"]["margin"]
        window.setFrame_display_animate_(Foundation.NSMakeRect(fx, fy, fw, fh), True, False)

        frame = window.frame()
        print(f"[DEBUG] Window {system_name} final frame: {frame}")
        print(f"[DEBUG] Pet rect: {view.pet.rect}, pet.x={view.pet.x}, pet.y={view.pet.y}")
        print(f"[DEBUG] Window content size: {view.bounds().size.width}x{view.bounds().size.height}")

        self.windows[system_name] = window
        return window

    def remove_pet_window(self, system_name):
        window = self.windows.pop(system_name, None)
        if window:
            frame = window.frame()
            for pet in self.pets:
                if pet["system_name"] == system_name:
                    pet["window_x"] = frame.origin.x
                    pet["window_y"] = frame.origin.y
                    break
            save_pets(self.pets)
            view = window.contentView()
            if hasattr(view, 'stopTimer'):
                view.stopTimer()
            window.orderOut_(None)
            window.close()
        # 移除窗口后不再立即布局，以免影响其他窗口
        # 由调用方决定是否重新布局

    def activate_pet(self, system_name, display_name):
        # 如果窗口已存在，直接显示并跳到最前
        existing = self.windows.get(system_name)
        if existing and existing.isVisible():
            existing.setLevel_(AppKit.NSFloatingWindowLevel + 1)
            existing.orderFrontRegardless()
            existing.makeKeyAndOrderFront_(None)
            return

        for pet in self.pets:
            if pet["system_name"] == system_name:
                pet["status"] = "active"
                pos = None
                if pet.get("window_x") is not None and pet.get("window_y") is not None:
                    pos = (pet["window_x"], pet["window_y"])
                self._add_pet_window(system_name, display_name, pos)
                window = self.windows.get(system_name)
                if window:
                    # 激活后提升层级到最前
                    window.setLevel_(AppKit.NSFloatingWindowLevel + 1)
                    window.orderFrontRegardless()
                    window.makeKeyAndOrderFront_(None)
                break
        save_pets(self.pets)
        # 把窗口提到最前
        window = self.windows.get(system_name)
        if window:
            window.orderFrontRegardless()
            window.makeKeyAndOrderFront_(None)
        # 重新布局所有窗口，确保它们分散排列
        self._apply_building_layout(animated=False)

    def deactivate_pet(self, system_name):
        """回家功能"""
        for pet in self.pets:
            if pet["system_name"] == system_name:
                pet["status"] = "inactive"
                break
        save_pets(self.pets)
        self.remove_pet_window(system_name)
        # 移除后重新布局剩余窗口
        self._apply_building_layout(animated=True)

    def _apply_building_layout(self, animated=True):
        active_pets = [p for p in self.pets if p.get("status") == "active"]
        # 过滤出实际存在的窗口
        valid_windows = {k: v for k, v in self.windows.items() if v and v.isVisible()}
        self.building.apply_layout(valid_windows, active_pets, animated)
        for pet in active_pets:
            window = valid_windows.get(pet["system_name"])
            if window:
                frame = window.frame()
                pet["window_x"] = frame.origin.x
                pet["window_y"] = frame.origin.y
        save_pets(self.pets)

    def show_manage_window(self):
        if self.manage_window and self.manage_window.isVisible():
            self.manage_window.makeKeyAndOrderFront_(None)
            return
        # WKWebView 版优先；异常自动回退原生 PetManagerWindow
        try:
            from web_pages.base import WebPageWindow
            from web_pages import pet_manager  # noqa: F401  触发页面注册
            win = WebPageWindow.alloc().initWithPage_context_("pet_manager", {"controller": self})
            if win is not None:
                self.manage_window = win
                return
            print("[WARN] pet_manager Web 窗口创建失败，回退原生窗口")
        except Exception:
            import traceback
            traceback.print_exc()
        try:
            from pet_manager import PetManagerWindow
            self.manage_window = PetManagerWindow.alloc().initWithController_(self)
        except Exception:
            import traceback
            traceback.print_exc()

    def quit_app(self):
        for sys_name, window in self.windows.items():
            frame = window.frame()
            for pet in self.pets:
                if pet["system_name"] == sys_name:
                    pet["window_x"] = frame.origin.x
                    pet["window_y"] = frame.origin.y
                    break
        save_pets(self.pets)
        AppKit.NSApplication.sharedApplication().terminate_(None)