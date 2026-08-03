# chat_bubble_cell.py
import warnings
warnings.filterwarnings("ignore", message=r".*PyObjCPointer created.*")

import io
import AppKit
import Foundation
import objc
import pygame


class ChatBubbleCellView(AppKit.NSTableCellView):
    """使用原生控件的气泡行视图"""

    PADDING = 10
    AVATAR_SIZE = 32
    AVATAR_GAP = 8
    BUBBLE_RADIUS = 10
    STATUS_HEIGHT = 16
    STATUS_GAP = 4
    BUBBLE_MAX_RATIO = 0.7
    FONT_SIZE = 14
    CELL_WIDTH = 520  # 固定聊天区域宽度，与窗口一致

    def initWithFrame_(self, frame):
        self = objc.super(ChatBubbleCellView, self).initWithFrame_(frame)
        if self is None:
            return None

        self.setWantsLayer_(True)

        self.layer().setBackgroundColor_(AppKit.NSColor.clearColor().CGColor())

        # 头像
        self.avatar_view = AppKit.NSImageView.alloc().initWithFrame_(
            Foundation.NSMakeRect(0, 0, self.AVATAR_SIZE, self.AVATAR_SIZE))
        self.avatar_view.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
        self.addSubview_(self.avatar_view)

        # 状态标签
        self.status_label = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(0, 0, 200, self.STATUS_HEIGHT))
        self.status_label.setBezeled_(False)
        self.status_label.setDrawsBackground_(False)
        self.status_label.setEditable_(False)
        self.status_label.setSelectable_(False)
        self.status_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        self.status_label.setTextColor_(AppKit.NSColor.grayColor())
        self.addSubview_(self.status_label)

        # 气泡盒子（圆角背景）
        self.bubble_box = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 100, 20))
        self.bubble_box.setWantsLayer_(True)
        self.bubble_box.layer().setCornerRadius_(self.BUBBLE_RADIUS)
        self.bubble_box.layer().setMasksToBounds_(True)
        self.addSubview_(self.bubble_box)
        self.bubble_box.setHidden_(True)

        # 文本视图（置于气泡盒内，带内边距）
        self.message_view = AppKit.NSTextView.alloc().initWithFrame_(self.bubble_box.bounds())
        self.message_view.setEditable_(False)
        self.message_view.setSelectable_(True)
        self.message_view.setDrawsBackground_(False)
        self.message_view.setFont_(AppKit.NSFont.systemFontOfSize_(self.FONT_SIZE))
        self.message_view.setHorizontallyResizable_(False)
        self.message_view.setVerticallyResizable_(False)
        self.message_view.setTextContainerInset_(Foundation.NSMakeSize(self.PADDING, self.PADDING))
        self.message_view.setString_("")
        self.bubble_box.addSubview_(self.message_view)

        # 数据
        self.msg = None
        self.ai_avatar = None
        self.user_avatar = None
        self.chat_window = None
        self.bubble_rects = []
        return self

    def _calc_height(self, width):
        if not self.msg:
            return 40
        content = self.msg.get('content', '') or ''
        role = self.msg.get('role', 'assistant')
        agent_name = self.msg.get('agent_name', '')
        has_status = bool(role == 'assistant' and agent_name)
        status_h = self.STATUS_HEIGHT if has_status else 0
        status_gap = self.STATUS_GAP if has_status else 0
        p = self.PADDING

        # 气泡最大宽度：窗口宽度的 70%
        bubble_max_w = int(width * 0.7)
        if role != 'assistant':
            # 用户消息还需考虑右边距
            max_right_limit = width - p - self.AVATAR_SIZE - self.AVATAR_GAP
            bubble_max_w = min(bubble_max_w, max_right_limit)

        temp_view = AppKit.NSTextView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, bubble_max_w, 100))
        temp_view.setString_(content)
        temp_view.setFont_(AppKit.NSFont.systemFontOfSize_(self.FONT_SIZE))
        temp_view.setTextContainerInset_(Foundation.NSMakeSize(p, p))
        temp_view.setHorizontallyResizable_(False)
        temp_view.setVerticallyResizable_(False)

        paragraph_style = AppKit.NSParagraphStyle.defaultParagraphStyle().mutableCopy()
        paragraph_style.setHeadIndent_(15.0)
        paragraph_style.setFirstLineHeadIndent_(15.0)
        temp_view.setDefaultParagraphStyle_(paragraph_style)

        tc = temp_view.textContainer()
        usable_w = max(10, bubble_max_w - p * 2)
        tc.setContainerSize_(Foundation.NSMakeSize(usable_w, 10000))
        lm = temp_view.layoutManager()
        lm.ensureLayoutForTextContainer_(tc)
        used = lm.usedRectForTextContainer_(tc)

        content_h = used.size.height + p * 2
        bubble_h = max(content_h + 2, 28)

        total = p + bubble_h + status_gap + status_h + p
        return max(total, 40)

    @staticmethod
    def _calc_height_static(msg, width):
        content = msg.get('content', '') or ''
        role = msg.get('role', 'assistant')
        agent_name = msg.get('agent_name', '')
        p = ChatBubbleCellView.PADDING
        has_status = bool(role == 'assistant' and agent_name)
        status_h = ChatBubbleCellView.STATUS_HEIGHT if has_status else 0
        status_gap = ChatBubbleCellView.STATUS_GAP if has_status else 0

        bubble_max_w = int(width * 0.7)
        if role != 'assistant':
            max_right_limit = width - p - ChatBubbleCellView.AVATAR_SIZE - ChatBubbleCellView.AVATAR_GAP
            bubble_max_w = min(bubble_max_w, max_right_limit)

        temp_view = AppKit.NSTextView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, bubble_max_w, 100))
        temp_view.setString_(content)
        temp_view.setFont_(AppKit.NSFont.systemFontOfSize_(ChatBubbleCellView.FONT_SIZE))
        temp_view.setTextContainerInset_(Foundation.NSMakeSize(p, p))
        temp_view.setHorizontallyResizable_(False)
        temp_view.setVerticallyResizable_(False)

        paragraph_style = AppKit.NSParagraphStyle.defaultParagraphStyle().mutableCopy()
        paragraph_style.setHeadIndent_(15.0)
        paragraph_style.setFirstLineHeadIndent_(15.0)
        temp_view.setDefaultParagraphStyle_(paragraph_style)

        tc = temp_view.textContainer()
        usable_w = max(10, bubble_max_w - p * 2)
        tc.setContainerSize_(Foundation.NSMakeSize(usable_w, 10000))
        lm = temp_view.layoutManager()
        lm.ensureLayoutForTextContainer_(tc)
        used = lm.usedRectForTextContainer_(tc)

        content_h = used.size.height + p * 2
        bubble_h = max(content_h + 2, 28)

        total = p + bubble_h + status_gap + status_h + p
        return max(total, 40)

    def setMessageData_(self, msg):
        self.msg = msg
        if msg:
            self.bubble_box.setHidden_(False)
            self._layoutContent()
        else:
            self.bubble_box.setHidden_(True)
        self.setNeedsDisplay_(True)

    def _layoutContent(self):
        if not self.msg:
            return
        w = self.frame().size.width
        if w <= 0:
            w = 520

        content = self.msg.get('content', '') or ''
        role = self.msg.get('role', 'assistant')
        agent_name = self.msg.get('agent_name', '')
        is_placeholder = self.msg.get('is_placeholder', False)

        cell_w = w
        cell_h = self.bounds().size.height
        p = self.PADDING
        avatar_size = self.AVATAR_SIZE

        has_status = bool(role == 'assistant' and agent_name)

        # 气泡最大宽度：窗口宽度的 70%
        bubble_max_w = int(cell_w * 0.7)
        if role != 'assistant':
            max_right_limit = cell_w - p - avatar_size - self.AVATAR_GAP
            bubble_max_w = min(bubble_max_w, max_right_limit)

        self.message_view.setString_(content)
        self.message_view.setFont_(AppKit.NSFont.systemFontOfSize_(self.FONT_SIZE))

        paragraph_style = AppKit.NSParagraphStyle.defaultParagraphStyle().mutableCopy()
        paragraph_style.setHeadIndent_(15.0)
        paragraph_style.setFirstLineHeadIndent_(15.0)
        self.message_view.setDefaultParagraphStyle_(paragraph_style)

        tc = self.message_view.textContainer()
        inset = self.message_view.textContainerInset()
        usable_w = max(10, bubble_max_w - inset.width * 2)
        tc.setContainerSize_(Foundation.NSMakeSize(usable_w, 10000))
        lm = self.message_view.layoutManager()
        lm.ensureLayoutForTextContainer_(tc)
        used = lm.usedRectForTextContainer_(tc)

        content_w = used.size.width + inset.width * 2
        content_h = used.size.height + inset.height * 2
        bubble_w = min(content_w + 2, bubble_max_w)
        bubble_h = max(content_h + 2, 28)

        bubble_bottom_y = p

        status_h = self.STATUS_HEIGHT if has_status else 0

        if role == 'assistant':
            avatar_x = p
            bubble_x = avatar_x + avatar_size + self.AVATAR_GAP
            status_x = bubble_x
            bubble_y = bubble_bottom_y
            status_y = bubble_y + bubble_h + self.STATUS_GAP if has_status else 0
            avatar_y = bubble_y + bubble_h - avatar_size
        else:
            avatar_x = cell_w - p - avatar_size
            bubble_x = avatar_x - self.AVATAR_GAP - bubble_w
            status_x = bubble_x
            bubble_y = bubble_bottom_y
            status_y = bubble_y + bubble_h + self.STATUS_GAP if has_status else 0
            avatar_y = bubble_y + bubble_h - avatar_size

        self.avatar_view.setFrame_(Foundation.NSMakeRect(avatar_x, avatar_y, avatar_size, avatar_size))

        avatar_surf = self.ai_avatar if role == 'assistant' else self.user_avatar
        if avatar_surf:
            ns_img = self._surface_to_nsimage_png(avatar_surf, avatar_size)
            if ns_img:
                self.avatar_view.setImage_(ns_img)

        self.bubble_box.setFrame_(Foundation.NSMakeRect(bubble_x, bubble_y, bubble_w, bubble_h))
        self.message_view.setFrame_(self.bubble_box.bounds())
        tc.setContainerSize_(Foundation.NSMakeSize(usable_w, 10000))

        if is_placeholder:
            bg = AppKit.NSColor.colorWithWhite_alpha_(0.9, 0.5)
        elif role == 'assistant':
            bg = AppKit.NSColor.colorWithRed_green_blue_alpha_(225 / 255, 242 / 255, 253 / 255, 1.0)
        else:
            bg = AppKit.NSColor.colorWithRed_green_blue_alpha_(220 / 255, 248 / 255, 220 / 255, 1.0)
        self.bubble_box.layer().setBackgroundColor_(bg.CGColor())

        if has_status:
            self.status_label.setHidden_(False)
            status_text = f"已由 {agent_name} 处理完成" if self.msg.get(
                'status') != 'processing' else f"由 {agent_name} 处理"
            self.status_label.setStringValue_(status_text)
            self.status_label.setFrame_(Foundation.NSMakeRect(status_x, status_y, bubble_w, self.STATUS_HEIGHT))
        else:
            self.status_label.setHidden_(True)

        self.bubble_rects = [{'rect': self.bubble_box.frame(), 'content': content}]

    def _surface_to_nsimage_png(self, surface, size):
        try:
            buffer = io.BytesIO()
            pygame.image.save(surface, buffer, "PNG")
            buffer.seek(0)
            img_data = buffer.read()
            ns_data = Foundation.NSData.dataWithBytes_length_(img_data, len(img_data))
            ns_img = AppKit.NSImage.alloc().initWithData_(ns_data)
            ns_img.setSize_(Foundation.NSMakeSize(size, size))
            return ns_img
        except Exception as e:
            print("头像转换失败:", e)
            return None

    def rightMouseDown_(self, event):
        if self.chat_window:
            self.chat_window.showBubbleContextMenuEvent_(event)
        else:
            objc.super(ChatBubbleCellView, self).rightMouseDown_(event)