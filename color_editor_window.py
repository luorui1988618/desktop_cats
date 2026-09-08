# color_editor_window.py
import AppKit
import Foundation
import objc
from config import load_config, save_config

class ColorEditorWindow(AppKit.NSWindow):
    def initWithConfigKey_title_(self, config_key, title):
        self = objc.super(ColorEditorWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 600, 400),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.config_key = config_key
        self.setTitle_(title)
        self.setReleasedWhenClosed_(False)
        self.setLevel_(AppKit.NSFloatingWindowLevel)

        # 编辑弹窗控件引用
        self._edit_name_input = None
        self._edit_color_well = None
        self._edit_r_field = None
        self._edit_g_field = None
        self._edit_b_field = None
        self._updating_color = False   # 防递归标志

        self._row_color = None
        self._row_idx = 0
        self._row_y = 0
        self._edit_idx = None

        self._buildUI()
        self.center()
        self.makeKeyAndOrderFront_(None)
        self.orderFrontRegardless()
        return self

    def _buildUI(self):
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 580, 380))
        content.setFlipped_(True)

        add_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(10, 10, 100, 30))
        add_btn.setTitle_("添加颜色")
        add_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        add_btn.setTarget_(self)
        add_btn.setAction_("addColor:")
        content.addSubview_(add_btn)

        scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 50, 580, 330))
        scroll.setHasVerticalScroller_(True)
        scroll.setBorderType_(AppKit.NSBezelBorder)

        self.list_view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 560, 100))
        self.list_view.setFlipped_(True)
        scroll.setDocumentView_(self.list_view)
        content.addSubview_(scroll)

        self.setContentView_(content)
        self._refreshList()

    def _refreshList(self):
        for sub in self.list_view.subviews():
            sub.removeFromSuperview()
        config = load_config()
        colors = config.get(self.config_key, [])
        y = 10
        for idx, color in enumerate(colors):
            self._row_color = color
            self._row_idx = idx
            self._row_y = y
            row = self._createRow()
            self.list_view.addSubview_(row)
            y += 40
        self.list_view.setFrame_(Foundation.NSMakeRect(0, 0, 560, max(y, 100)))

    def _createRow(self):
        color = self._row_color
        idx = self._row_idx
        y = self._row_y

        row = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 540, 30))

        chip = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 5, 20, 20))
        chip.setWantsLayer_(True)
        rgb = color["rgb"]
        _chip_bg = AppKit.NSColor.colorWithRed_green_blue_alpha_(rgb[0]/255.0, rgb[1]/255.0, rgb[2]/255.0, 1.0)
        if not hasattr(self, '_retained_nscolors'):
            self._retained_nscolors = []
        self._retained_nscolors.append(_chip_bg)
        chip.layer().setBackgroundColor_(_chip_bg.CGColor())
        chip.layer().setBorderWidth_(0.5)
        chip.layer().setBorderColor_(AppKit.NSColor.grayColor().CGColor())
        row.addSubview_(chip)

        rgb_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(30, 5, 120, 20))
        rgb_label.setStringValue_(f"({rgb[0]},{rgb[1]},{rgb[2]})")
        rgb_label.setBezeled_(False); rgb_label.setDrawsBackground_(False); rgb_label.setEditable_(False)
        row.addSubview_(rgb_label)

        name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(160, 5, 150, 20))
        name_label.setStringValue_(color["name"])
        name_label.setBezeled_(False); name_label.setDrawsBackground_(False); name_label.setEditable_(False)
        row.addSubview_(name_label)

        edit_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(380, 0, 60, 28))
        edit_btn.setTitle_("编辑")
        edit_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        edit_btn.setTarget_(self)
        edit_btn.setAction_("editColor:")
        edit_btn.setTag_(idx)
        row.addSubview_(edit_btn)

        del_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(450, 0, 60, 28))
        del_btn.setTitle_("删除")
        del_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        del_btn.setTarget_(self)
        del_btn.setAction_("deleteColor:")
        del_btn.setTag_(idx)
        row.addSubview_(del_btn)

        return row

    def addColor_(self, sender):
        self._edit_idx = None
        self._openEditWindow()

    def editColor_(self, sender):
        idx = sender.tag()
        self._edit_idx = idx
        self._openEditWindow()

    def _openEditWindow(self):
        edit_idx = self._edit_idx
        config = load_config()
        colors = config.get(self.config_key, [])
        is_edit = edit_idx is not None and edit_idx < len(colors)
        current = colors[edit_idx] if is_edit else {"name": "", "rgb": [128, 128, 128]}

        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("编辑颜色" if is_edit else "添加颜色")
        alert.addButtonWithTitle_("保存")
        alert.addButtonWithTitle_("取消")

        view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 320, 140))
        label_x = 0
        control_x = 50
        name_width = 250
        rgb_field_width = 60
        rgb_gap = 5

        y = 105

        # 第一行：颜色名称
        name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(label_x, y, 45, 25))
        name_label.setStringValue_("名称:")
        name_label.setBezeled_(False); name_label.setDrawsBackground_(False); name_label.setEditable_(False)
        view.addSubview_(name_label)

        name_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(control_x, y, name_width, 25))
        name_input.setStringValue_(current["name"])
        view.addSubview_(name_input)
        self._edit_name_input = name_input

        y -= 45

        # 第二行：颜色（吸色器）
        color_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(label_x, y, 45, 25))
        color_label.setStringValue_("颜色:")
        color_label.setBezeled_(False); color_label.setDrawsBackground_(False); color_label.setEditable_(False)
        view.addSubview_(color_label)

        init_rgb = current["rgb"]
        init_color = AppKit.NSColor.colorWithRed_green_blue_alpha_(
            init_rgb[0]/255.0, init_rgb[1]/255.0, init_rgb[2]/255.0, 1.0
        )
        color_well = AppKit.NSColorWell.alloc().initWithFrame_(Foundation.NSMakeRect(control_x, y, 44, 44))
        color_well.setColor_(init_color)
        color_well.setTarget_(self)
        color_well.setAction_("colorWellChanged:")
        view.addSubview_(color_well)
        self._edit_color_well = color_well

        y -= 45

        # 第三行：RGB 值
        rgb_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(label_x, y, 45, 25))
        rgb_label.setStringValue_("RGB:")
        rgb_label.setBezeled_(False); rgb_label.setDrawsBackground_(False); rgb_label.setEditable_(False)
        view.addSubview_(rgb_label)

        r_field = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(control_x, y, rgb_field_width, 25))
        r_field.setStringValue_(str(init_rgb[0]))
        r_field.setTarget_(self)
        r_field.setAction_("rgbFieldChanged:")
        r_field.cell().setSendsActionOnEndEditing_(False)
        view.addSubview_(r_field)
        self._edit_r_field = r_field

        g_field = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(control_x + rgb_field_width + rgb_gap, y, rgb_field_width, 25)
        )
        g_field.setStringValue_(str(init_rgb[1]))
        g_field.setTarget_(self)
        g_field.setAction_("rgbFieldChanged:")
        g_field.cell().setSendsActionOnEndEditing_(False)
        view.addSubview_(g_field)
        self._edit_g_field = g_field

        b_field = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(control_x + (rgb_field_width + rgb_gap) * 2, y, rgb_field_width, 25)
        )
        b_field.setStringValue_(str(init_rgb[2]))
        b_field.setTarget_(self)
        b_field.setAction_("rgbFieldChanged:")
        b_field.cell().setSendsActionOnEndEditing_(False)
        view.addSubview_(b_field)
        self._edit_b_field = b_field

        alert.setAccessoryView_(view)
        response = alert.runModal()

        if response == AppKit.NSAlertFirstButtonReturn:
            name = name_input.stringValue().strip()
            if not name:
                return
            final_color = self._edit_color_well.color()
            rgb = [int(final_color.redComponent()*255),
                   int(final_color.greenComponent()*255),
                   int(final_color.blueComponent()*255)]
            new_color = {"name": name, "rgb": rgb}
            if is_edit:
                colors[edit_idx] = new_color
            else:
                colors.append(new_color)
            config[self.config_key] = colors
            save_config(config)
            self._refreshList()

        self._edit_name_input = None
        self._edit_color_well = None
        self._edit_r_field = None
        self._edit_g_field = None
        self._edit_b_field = None

    # ── 颜色同步：吸色器 → RGB 输入框 ──
    def colorWellChanged_(self, sender):
        if self._updating_color:
            return
        color = sender.color()
        r = int(color.redComponent() * 255)
        g = int(color.greenComponent() * 255)
        b = int(color.blueComponent() * 255)

        self._updating_color = True
        self._edit_r_field.setStringValue_(str(r))
        self._edit_g_field.setStringValue_(str(g))
        self._edit_b_field.setStringValue_(str(b))
        self._updating_color = False

    # ── 颜色同步：RGB 输入框 → 吸色器 ──
    def rgbFieldChanged_(self, sender):
        if self._updating_color:
            return
        try:
            r = int(self._edit_r_field.stringValue())
            g = int(self._edit_g_field.stringValue())
            b = int(self._edit_b_field.stringValue())
            r = max(0, min(255, r))
            g = max(0, min(255, g))
            b = max(0, min(255, b))
        except ValueError:
            return

        new_color = AppKit.NSColor.colorWithRed_green_blue_alpha_(r/255.0, g/255.0, b/255.0, 1.0)
        self._updating_color = True
        self._edit_color_well.setColor_(new_color)
        self._updating_color = False

    def deleteColor_(self, sender):
        idx = sender.tag()
        config = load_config()
        colors = config.get(self.config_key, [])
        if idx < len(colors):
            del colors[idx]
            config[self.config_key] = colors
            save_config(config)
            self._refreshList()
