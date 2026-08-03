# chat_bubble_cell.py
import AppKit
import Foundation
import objc
import pygame
import os
from chat_window import _make_circular_surface  # 复用现有头像生成

class ChatBubbleCellView(AppKit.NSTableCellView):
    """自定义行视图，绘制聊天气泡"""
    def initWithFrame_(self, frame):
        self = objc.super(ChatBubbleCellView, self).initWithFrame_(frame)
        if self is None:
            return None
        # 公共头像（由外部设置）
        self.ai_avatar = None
        self.user_avatar = None
        self.bubble_rects = []  # 存储当前行的气泡矩形（用于右键复制）
        self.chat_window = None  # 弱引用
        return self

    def setMessageData_(self, msg, ai_avatar, user_avatar):
        """设置消息数据并重绘"""
        self.msg = msg
        self.ai_avatar = ai_avatar
        self.user_avatar = user_avatar
        self.setNeedsDisplay_(True)

    def drawRect_(self, rect):
        if not self.msg:
            return
        msg = self.msg
        content = msg.get('content', '')
        role = msg.get('role', 'assistant')
        agent_name = msg.get('agent_name', '')
        status = msg.get('status', 'completed')
        is_placeholder = msg.get('is_placeholder', False)

        w = self.bounds().size.width
        h = self.bounds().size.height

        # 布局常量
        padding = 10
        bubble_radius = 10
        margin = 8
        avatar_gap = 6
        avatar_size = 32
        max_bubble_width = int(w * 0.65) - avatar_size - avatar_gap

        # 字体和颜色
        text_font = AppKit.NSFont.systemFontOfSize_(15)
        status_font = AppKit.NSFont.systemFontOfSize_(13)
        text_color = AppKit.NSColor.colorWithWhite_alpha_(0.15, 1.0)
        status_text_color = AppKit.NSColor.colorWithWhite_alpha_(0.35, 1.0)
        ai_bubble_color = AppKit.NSColor.colorWithRed_green_blue_alpha_(225/255, 242/255, 253/255, 1.0)
        user_bubble_color = AppKit.NSColor.colorWithRed_green_blue_alpha_(220/255, 248/255, 220/255, 1.0)

        # 状态行高度
        status_area_h = 0
        if role == 'assistant' and agent_name:
            status_area_h = 20

        # 计算文本区域
        lines = self._wrap_text(content, text_font, max_bubble_width - padding * 2)
        bubble_h = 0
        bubble_w = 0
        if lines:
            line_heights = [text_font.boundingRectForFont_().size.height + 4 for _ in lines]  # 粗略行高
            total_text_height = sum(line_heights)
            max_line_w = max([self._text_width(line, text_font) for line in lines])
            bubble_w = min(max_line_w + padding * 2, max_bubble_width)
            bubble_h = total_text_height + padding * 2
        else:
            bubble_h = 0

        total_item_h = status_area_h + bubble_h
        if total_item_h == 0:
            return

        # 定位头像和气泡
        if role == 'assistant':
            avatar_x = margin
            content_x = avatar_x + avatar_size + avatar_gap
            avatar_y = h - total_item_h  # 从上往下绘制，但 y 是底部对齐？我们使用 flipped 坐标系。
            # 由于 NSTableCellView 默认是 flipped 吗？为了简单，我们假设视图已翻转。
        else:
            avatar_x = w - margin - avatar_size
            content_x = avatar_x - avatar_gap - bubble_w
            avatar_y = h - bubble_h

        # 绘制头像（CGImage）
        avatar_surf = self.ai_avatar if role == 'assistant' else self.user_avatar
        if avatar_surf:
            # 将 pygame surface 转为 NSImage
            data = pygame.image.tostring(avatar_surf, 'RGBA')
            rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
                None, avatar_size, avatar_size, 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, avatar_size*4, 32
            )
            mem = rep.bitmapData()
            rep_row = rep.bytesPerRow()
            src_row = avatar_size * 4
            for y in range(avatar_size):
                mem[y*rep_row:y*rep_row+src_row] = data[y*src_row:(y+1)*src_row]
            avatar_img = AppKit.NSImage.alloc().initWithSize_(Foundation.NSMakeSize(avatar_size, avatar_size))
            avatar_img.addRepresentation_(rep)
            avatar_img.drawInRect_(Foundation.NSMakeRect(avatar_x, avatar_y, avatar_size, avatar_size))

        # 绘制状态行
        current_y = avatar_y
        if status_area_h > 0:
            status_text = f"已由 {agent_name} 处理完成" if status != 'processing' else f"由 {agent_name} 处理"
            status_attr = Foundation.NSDictionary.dictionaryWithObjectsAndKeys_(
                status_font, AppKit.NSFontAttributeName,
                status_text_color, AppKit.NSForegroundColorAttributeName,
                None
            )
            status_attr.drawAtPoint_(Foundation.NSMakePoint(content_x, current_y))
            current_y += status_area_h

        # 绘制气泡背景
        if bubble_h > 0:
            bubble_rect = Foundation.NSMakeRect(content_x, current_y, bubble_w, bubble_h)
            bubble_path = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(bubble_rect, bubble_radius, bubble_radius)
            bubble_color = ai_bubble_color if role == 'assistant' else user_bubble_color
            bubble_color.setFill()
            bubble_path.fill()

            # 保存气泡矩形用于右键
            self.bubble_rects = [{'rect': bubble_rect, 'content': content}]

            # 绘制文本
            text_rect = Foundation.NSInsetRect(bubble_rect, padding, padding)
            # 实际上需要逐行绘制，但为简化，我们使用 NSAttributedString 的 drawWithRect
            full_text = content
            if full_text:
                text_attr = Foundation.NSDictionary.dictionaryWithObjectsAndKeys_(
                    text_font, AppKit.NSFontAttributeName,
                    text_color, AppKit.NSForegroundColorAttributeName,
                    None
                )
                full_text.drawInRect_withAttributes_(text_rect, text_attr)

        # 如果是占位消息，覆盖半透明效果
        if is_placeholder:
            overlay = AppKit.NSColor.colorWithWhite_alpha_(0.9, 0.3)
            overlay.setFill()
            AppKit.NSBezierPath.fillRect_(self.bounds())

    def _wrap_text(self, text, font, max_width):
        # 简单的单词/字符换行，返回行列表
        if not text:
            return []
        lines = []
        for paragraph in text.split('\n'):
            current_line = ""
            for char in paragraph:
                test_line = current_line + char
                if self._text_width(test_line, font) <= max_width:
                    current_line = test_line
                else:
                    if current_line:
                        lines.append(current_line)
                    current_line = char
            if current_line:
                lines.append(current_line)
        return lines

    @staticmethod
    def _text_width(text, font):
        attr = Foundation.NSDictionary.dictionaryWithObject_(font, AppKit.NSFontAttributeName)
        size = text.sizeWithAttributes_(attr)
        return size.width

    # 右键菜单复制气泡文本
    def rightMouseDown_(self, event):
        if self.chat_window:
            point = self.convertPoint_fromView_(event.locationInWindow(), None)
            for item in self.bubble_rects:
                if Foundation.NSMouseInRect(point, item['rect'], False):
                    self.chat_window.showBubbleContextMenu_(event)
                    return
        objc.super(ChatBubbleCellView, self).rightMouseDown_(event)