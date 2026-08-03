# settings_panel.py
import AppKit
import Foundation
import objc
from config import load_config, save_pets

def show_settings_panel(pet, config, pet_view):
    pet_settings = {}
    if pet_view.controller:
        for p in pet_view.controller.pets:
            if p["system_name"] == pet.system_name:
                pet_settings = p.get("settings", {})
                break

    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_("基本配置")
    alert.setInformativeText_("调整宠物名称、行为和显示")
    alert.addButtonWithTitle_("确定")
    alert.addButtonWithTitle_("取消")

    view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 380, 360))
    y = 320

    # 宠物名称
    name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 80, 25))
    name_label.setStringValue_("宠物名称:")
    name_label.setBezeled_(False); name_label.setDrawsBackground_(False); name_label.setEditable_(False); name_label.setSelectable_(False)
    view.addSubview_(name_label)
    name_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(80, y-2, 290, 25))
    name_input.setStringValue_(pet.display_name)
    view.addSubview_(name_input)
    y -= 35

    # 显示名牌
    badge_checkbox = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 380, 30))
    badge_checkbox.setButtonType_(AppKit.NSButtonTypeSwitch)
    badge_checkbox.setTitle_("显示名牌")
    badge_checkbox.setState_(1 if pet.badge_enabled else 0)
    view.addSubview_(badge_checkbox)
    y -= 35

    # 显示气泡
    bubble_checkbox = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 380, 30))
    bubble_checkbox.setButtonType_(AppKit.NSButtonTypeSwitch)
    bubble_checkbox.setTitle_("显示气泡")
    bubble_checkbox.setState_(1 if pet.bubble_enabled else 0)
    view.addSubview_(bubble_checkbox)
    y -= 35

    # 聊天窗口尺寸
    size_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 100, 25))
    size_label.setStringValue_("聊天窗口尺寸:")
    size_label.setBezeled_(False); size_label.setDrawsBackground_(False); size_label.setEditable_(False); size_label.setSelectable_(False)
    view.addSubview_(size_label)
    size_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(110, y-2, 150, 25))
    size_popup.addItemsWithTitles_(["小", "中", "大"])
    current_size = pet_settings.get("chat_window_size", "small")
    if current_size == "medium":
        size_popup.selectItemAtIndex_(1)
    elif current_size == "large":
        size_popup.selectItemAtIndex_(2)
    else:
        size_popup.selectItemAtIndex_(0)
    view.addSubview_(size_popup)
    y -= 35

    # 宠物大小
    scale_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 80, 25))
    scale_label.setStringValue_("宠物大小:")
    scale_label.setBezeled_(False); scale_label.setDrawsBackground_(False); scale_label.setEditable_(False); scale_label.setSelectable_(False)
    view.addSubview_(scale_label)
    size_slider = AppKit.NSSlider.alloc().initWithFrame_(Foundation.NSMakeRect(80, y, 210, 25))
    size_slider.setMinValue_(0.05)
    screen_height = AppKit.NSScreen.mainScreen().frame().size.height
    max_scale = (screen_height * 0.5) / pet.original_height
    size_slider.setMaxValue_(max_scale)
    size_slider.setFloatValue_(pet.scale)
    view.addSubview_(size_slider)
    size_value_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(295, y, 80, 25))
    size_value_label.setStringValue_(f"{pet.scale:.2f}")
    size_value_label.setBezeled_(False); size_value_label.setDrawsBackground_(False); size_value_label.setEditable_(False); size_value_label.setSelectable_(False)
    view.addSubview_(size_value_label)
    class SliderTarget:
        def __init__(self, label):
            self.label = label
        def adjustScale_(self, sender):
            self.label.setStringValue_(f"{sender.floatValue():.2f}")
    size_target = SliderTarget(size_value_label)
    size_slider.setTarget_(size_target)
    size_slider.setAction_("adjustScale:")
    y -= 35

    # 播放速度
    speed_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 80, 25))
    speed_label.setStringValue_("播放速度:")
    speed_label.setBezeled_(False); speed_label.setDrawsBackground_(False); speed_label.setEditable_(False); speed_label.setSelectable_(False)
    view.addSubview_(speed_label)
    speed_slider = AppKit.NSSlider.alloc().initWithFrame_(Foundation.NSMakeRect(80, y, 210, 25))
    speed_slider.setMinValue_(0.2)
    speed_slider.setMaxValue_(1.5)
    speed_slider.setFloatValue_(pet.animation_speed)
    view.addSubview_(speed_slider)
    speed_value_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(295, y, 80, 25))
    speed_value_label.setStringValue_(f"{pet.animation_speed:.2f}")
    speed_value_label.setBezeled_(False); speed_value_label.setDrawsBackground_(False); speed_value_label.setEditable_(False); speed_value_label.setSelectable_(False)
    view.addSubview_(speed_value_label)
    speed_target = SliderTarget(speed_value_label)
    speed_slider.setTarget_(speed_target)
    speed_slider.setAction_("adjustScale:")
    y -= 35

    # 气泡颜色
    color_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 80, 25))
    color_label.setStringValue_("气泡颜色:")
    color_label.setBezeled_(False); color_label.setDrawsBackground_(False); color_label.setEditable_(False); color_label.setSelectable_(False)
    view.addSubview_(color_label)
    bubble_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(80, y-2, 290, 25))
    _populate_color_menu(bubble_popup, config.get("bubble_colors", []), pet.bubble_color)
    view.addSubview_(bubble_popup)
    y -= 35

    # 名牌文字颜色
    badge_color_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, 80, 25))
    badge_color_label.setStringValue_("名牌文字:")
    badge_color_label.setBezeled_(False); badge_color_label.setDrawsBackground_(False); badge_color_label.setEditable_(False); badge_color_label.setSelectable_(False)
    view.addSubview_(badge_color_label)
    badge_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(80, y-2, 290, 25))
    _populate_color_menu(badge_popup, config.get("badge_text_colors", []), pet.badge_text_color)
    view.addSubview_(badge_popup)
    y -= 35

    alert.setAccessoryView_(view)
    response = alert.runModal()
    if response == AppKit.NSAlertFirstButtonReturn:
        new_name = name_input.stringValue().strip()
        if new_name:
            pet.display_name = new_name
        pet.badge_enabled = (badge_checkbox.state() == 1)
        pet.bubble_enabled = (bubble_checkbox.state() == 1)

        # 聊天窗口尺寸
        size_index = size_popup.indexOfSelectedItem()
        if size_index == 1:
            pet_settings["chat_window_size"] = "medium"
        elif size_index == 2:
            pet_settings["chat_window_size"] = "large"
        else:
            pet_settings["chat_window_size"] = "small"

        bubble_idx = bubble_popup.indexOfSelectedItem()
        bubble_colors = config.get("bubble_colors", [])
        if 0 <= bubble_idx < len(bubble_colors):
            pet.bubble_color = tuple(bubble_colors[bubble_idx]["rgb"])

        badge_idx = badge_popup.indexOfSelectedItem()
        badge_colors = config.get("badge_text_colors", [])
        if 0 <= badge_idx < len(badge_colors):
            pet.badge_text_color = tuple(badge_colors[badge_idx]["rgb"])

        pet.set_scale(size_slider.floatValue())
        pet.animation_speed = speed_slider.floatValue()

        pet_settings["badge_enabled"] = pet.badge_enabled
        pet_settings["bubble_enabled"] = pet.bubble_enabled
        pet_settings["bubble_color"] = list(pet.bubble_color)
        pet_settings["badge_text_color"] = list(pet.badge_text_color)
        pet_settings["scale"] = pet.scale
        pet_settings["animation_speed"] = pet.animation_speed

        save_pets(pet_view.controller.pets)
        return True
    return False


def _populate_color_menu(popup, colors, current_rgb):
    """将颜色列表填充到下拉菜单，并选中当前颜色"""
    popup.removeAllItems()
    for idx, color in enumerate(colors):
        if not isinstance(color, dict):
            continue  # 跳过非字典元素
        title = f"{color['name']} ({color['rgb'][0]},{color['rgb'][1]},{color['rgb'][2]})"
        popup.addItemWithTitle_(title)
        # 设置菜单项图标（色块）
        item = popup.itemAtIndex_(idx)
        if item:
            image = _color_swatch_image(color["rgb"], 16)
            item.setImage_(image)
        if tuple(color["rgb"]) == current_rgb:
            popup.selectItemAtIndex_(idx)
    if popup.indexOfSelectedItem() < 0 and popup.numberOfItems() > 0:
        popup.selectItemAtIndex_(0)


def _color_swatch_image(rgb, size):
    """创建色块 NSImage"""
    image = AppKit.NSImage.alloc().initWithSize_(Foundation.NSMakeSize(size, size))
    image.lockFocus()
    AppKit.NSColor.colorWithRed_green_blue_alpha_(rgb[0]/255.0, rgb[1]/255.0, rgb[2]/255.0, 1.0).set()
    AppKit.NSBezierPath.fillRect_(Foundation.NSMakeRect(0, 0, size, size))
    image.unlockFocus()
    return image