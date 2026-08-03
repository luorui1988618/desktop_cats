# building.py
import AppKit
import Foundation

class BuildingLayout:
    def __init__(self, config):
        self.config = config
        building = config.get("building", {})
        self.orientation = building.get("orientation", "vertical")
        self.spacing = building.get("spacing", 0)
        self.margin = config["window"]["margin"]

    def apply_layout(self, windows, active_pets, animated=True):
        if not windows or not active_pets:
            return
        screen = AppKit.NSScreen.mainScreen()
        visible = screen.visibleFrame()
        vx, vy, vw, vh = visible.origin.x, visible.origin.y, visible.size.width, visible.size.height
        margin = self.margin
        spacing = max(self.spacing, 10)

        sorted_pets = sorted(active_pets, key=lambda p: p["system_name"])

        if self.orientation == "vertical":
            cursor_y = vy + vh - margin
            for pet in sorted_pets:
                window = windows.get(pet["system_name"])
                if not window or not window.isVisible():
                    continue
                ww = window.frame().size.width
                wh = window.frame().size.height
                target_y = cursor_y - wh
                if target_y < vy:
                    # 空间不够时从底部继续往上排，而不是跳过
                    cursor_y = vy + vh - margin
                    target_y = cursor_y - wh
                x = vx + vw - margin - ww
                window.setFrame_display_animate_(Foundation.NSMakeRect(x, target_y, ww, wh), True, animated)
                window.orderFront_(None)
                cursor_y = target_y - spacing
        else:  # horizontal
            cursor_x = vx + margin
            for pet in sorted_pets:
                window = windows.get(pet["system_name"])
                if not window or not window.isVisible():
                    continue
                ww = window.frame().size.width
                wh = window.frame().size.height
                if cursor_x + ww > vx + vw - margin:
                    break
                y = vy + vh - margin - wh
                window.setFrame_display_animate_(Foundation.NSMakeRect(cursor_x, y, ww, wh), True, animated)
                window.orderFront_(None)
                cursor_x += ww + spacing