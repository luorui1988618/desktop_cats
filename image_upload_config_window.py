# image_upload_config_window.py
# 全局配置「视觉模型图片」卡片的编辑小窗：集中管理图片上传约束。
# 与气泡颜色编辑器一致，作为独立 NSWindow 弹出（非 sheet）。
import AppKit
import Foundation
import objc
from config import load_config, save_config


class ImageUploadConfigWindow(AppKit.NSWindow):
    def initWithController_(self, controller):
        self = objc.super(ImageUploadConfigWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 480, 380),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.controller = controller
        self.setTitle_("视觉模型图片")
        self.setReleasedWhenClosed_(False)
        self.setLevel_(AppKit.NSFloatingWindowLevel)

        # 控件引用
        self._max_images_field = None
        self._max_dim_field = None
        self._max_mb_field = None
        self._quality_field = None

        self._buildUI()
        self.center()
        self.makeKeyAndOrderFront_(None)
        self.orderFrontRegardless()
        return self

    def _buildUI(self):
        w, h = 480, 380
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, w, h))
        content.setFlipped_(True)

        cfg = load_config()
        comp = cfg.get("image_compression", {})
        max_images = cfg.get("max_images_per_message", 5)
        max_dim = comp.get("max_dimension", 2048)
        max_bytes = comp.get("max_bytes", 5 * 1024 * 1024)
        quality = comp.get("jpeg_quality", 80)
        max_mb = round(max_bytes / (1024.0 * 1024.0), 2)

        # 说明（提示有损压缩 + 默认值语义）
        hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(20, 18, w - 40, 48))
        hint.setStringValue_(
            "发送给视觉模型的图片会先压缩（有损：缩放 + JPEG）。\n"
            "以下为全局默认值；单个 Agent 可在「Agent 配置」中开启视觉后单独覆盖，不覆盖即使用此处默认。")
        hint.setMaximumNumberOfLines_(2)
        hint.setBezeled_(False)
        hint.setDrawsBackground_(False)
        hint.setEditable_(False)
        hint.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        content.addSubview_(hint)

        # 每项：label+field 在 y 行，下方紧跟一行说明（小字灰）
        #   块高 56：行(22) + 间距(6) + 说明(16) + 块间距(12)
        label_w = 175
        field_x = 200
        field_w = 150
        row_h = 56
        y = 68

        self._max_images_field = self._make_field_row(
            content, "单次最多图片数", str(max_images), y, label_w, field_x, field_w,
            "一次发送最多包含的图片数（建议 5）")
        y += row_h
        self._max_dim_field = self._make_field_row(
            content, "最大边长（像素）", str(max_dim), y, label_w, field_x, field_w,
            "图片最长边超过此值会等比缩小以节省 token（建议 2048）")
        y += row_h
        self._max_mb_field = self._make_field_row(
            content, "超限提示体积（MB）", "%.2f" % max_mb, y, label_w, field_x, field_w,
            "压缩后仍超过此体积会弹窗提示，但不影响发送（建议 5.00）")
        y += row_h
        self._quality_field = self._make_field_row(
            content, "压缩质量（1-100）", str(quality), y, label_w, field_x, field_w,
            "JPEG 压缩质量，越高越清晰但体积越大（建议 80）")
        y += row_h

        # 按钮
        cancel = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(w - 210, y + 6, 90, 30))
        cancel.setTitle_("取消")
        cancel.setBezelStyle_(AppKit.NSBezelStyleRounded)
        cancel.setTarget_(self)
        cancel.setAction_("cancel:")  # PyObjC：方法名 cancel_ → 选择器 cancel:
        content.addSubview_(cancel)

        save = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(w - 110, y + 6, 90, 30))
        save.setTitle_("保存")
        save.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save.setTarget_(self)
        save.setAction_("save:")  # PyObjC：方法名 save_ → 选择器 save:
        content.addSubview_(save)

        self.setContentView_(content)

    def _make_field_row(self, parent, label, value, y, label_w, field_x, field_w, hint_text):
        """创建一行：左 label + 右 field + 下方小字说明。返回 field。"""
        lbl = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(20, y, label_w, 22))
        lbl.setStringValue_(label)
        lbl.setBezeled_(False)
        lbl.setDrawsBackground_(False)
        lbl.setEditable_(False)
        lbl.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        parent.addSubview_(lbl)

        field = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(field_x, y, field_w, 22))
        field.setStringValue_(value)
        field.setBezeled_(True)
        field.setDrawsBackground_(True)
        field.setEditable_(True)
        parent.addSubview_(field)

        # 下方说明（小字、灰）
        hint = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(20, y + 26, 440, 16))
        hint.setStringValue_(hint_text)
        hint.setBezeled_(False)
        hint.setDrawsBackground_(False)
        hint.setEditable_(False)
        hint.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        hint.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        parent.addSubview_(hint)

        return field

    @staticmethod
    def _to_int(field, default):
        try:
            return int(str(field.stringValue()).strip())
        except (ValueError, AttributeError):
            return default

    def cancel_(self, sender):
        """取消：仅关闭，不写配置。"""
        self.orderOut_(None)

    def save_(self, sender):
        """保存：校验后写入 config.json，并广播变更通知。"""
        max_images = self._to_int(self._max_images_field, -1)
        max_dim = self._to_int(self._max_dim_field, -1)
        quality = self._to_int(self._quality_field, -1)
        try:
            mb = float(str(self._max_mb_field.stringValue()).strip())
        except (ValueError, AttributeError):
            mb = -1

        errors = []
        if not (1 <= max_images <= 30):
            errors.append("单次最多图片数需在 1–30 之间")
        if not (64 <= max_dim <= 8192):
            errors.append("最大边长需在 64–8192 像素之间")
        if not (0.1 <= mb <= 100):
            errors.append("超限提示体积需在 0.1–100 MB 之间")
        if not (1 <= quality <= 100):
            errors.append("压缩质量需在 1–100 之间")
        if errors:
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_("输入有误")
            alert.setInformativeText_("\n".join(errors))
            alert.addButtonWithTitle_("知道了")
            alert.runModal()
            return

        max_bytes = int(round(mb * 1024 * 1024))

        cfg = load_config()
        cfg["max_images_per_message"] = max_images
        comp = cfg.get("image_compression", {})
        comp["max_dimension"] = max_dim
        comp["max_bytes"] = max_bytes
        comp["jpeg_quality"] = quality
        cfg["image_compression"] = comp
        save_config(cfg)

        # 通知全局配置窗口刷新卡片摘要
        try:
            AppKit.NSNotificationCenter.defaultCenter().postNotificationName_object_(
                "ImageUploadConfigDidChange", self)
        except Exception:
            pass

        self.orderOut_(None)