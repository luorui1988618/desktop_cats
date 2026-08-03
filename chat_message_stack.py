# chat_message_stack.py
import AppKit
import Foundation
import objc
from chat_bubble_cell import ChatBubbleCellView

class ChatMessageStack(AppKit.NSView):
    """手动管理气泡的聊天视图（正确顺序：最新在底部，最早在顶部）"""

    def initWithFrame_(self, frame):
        self = objc.super(ChatMessageStack, self).initWithFrame_(frame)
        if self is None:
            return None
        self.chat_window = None
        self.chat_history = []
        self.render_start = 0
        self.RENDER_WINDOW_SIZE = 30          # 可调整为30
        self._updating = False
        self.bubble_views = []
        self.total_content_height = 0

        # 滚动视图
        self.scroll_view = AppKit.NSScrollView.alloc().initWithFrame_(self.bounds())
        self.scroll_view.setHasVerticalScroller_(True)
        self.scroll_view.setHasHorizontalScroller_(False)
        self.scroll_view.setBorderType_(AppKit.NSNoBorder)
        self.scroll_view.setAutohidesScrollers_(True)
        self.scroll_view.setDrawsBackground_(False)
        self.scroll_view.setBackgroundColor_(AppKit.NSColor.clearColor())
        self.scroll_view.contentView().setDrawsBackground_(False)
        self.addSubview_(self.scroll_view)

        # 文档视图
        self.document_view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, self.bounds().size.width, 0))
        self.scroll_view.setDocumentView_(self.document_view)

        # 滚动监听
        self.scroll_view.contentView().setPostsBoundsChangedNotifications_(True)
        Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self, 'scrollViewDidScroll:', AppKit.NSViewBoundsDidChangeNotification,
            self.scroll_view.contentView()
        )

        return self

    def layout(self):
        objc.super(ChatMessageStack, self).layout()
        self.scroll_view.setFrame_(self.bounds())
        doc_frame = self.document_view.frame()
        doc_frame.size.width = self.bounds().size.width
        self.document_view.setFrame_(doc_frame)

    def viewDidMoveToWindow(self):
        objc.super(ChatMessageStack, self).viewDidMoveToWindow()
        if self.window():
            self.layout()
            self.performSelector_withObject_afterDelay_('_scroll_to_bottom', None, 0.0)

    def scrollViewDidScroll_(self, notification):
        if self.chat_window and not self._updating:
            self._updating = True
            clip = self.scroll_view.contentView()
            bounds = clip.bounds()
            visible_h = clip.bounds().size.height
            total_h = self.total_content_height

            # 向上滚动：接近顶部时加载更早消息（增加阈值，避免过早触发）
            if bounds.origin.y + visible_h >= total_h - 20 and self.render_start > 0:
                self.chat_window._check_load_more()

            # 向下滚动：接近底部且不是最新窗口时，重置为最新窗口
            elif bounds.origin.y <= 10 and self.render_start + self.RENDER_WINDOW_SIZE < len(self.chat_history):
                self.render_start = max(0, len(self.chat_history) - self.RENDER_WINDOW_SIZE)
                self._render_messages()
                self.performSelector_withObject_afterDelay_('_scroll_to_bottom', None, 0.0)

            self._updating = False

    def dealloc(self):
        Foundation.NSNotificationCenter.defaultCenter().removeObserver_(self)
        objc.super(ChatMessageStack, self).dealloc()

    def setChatHistory_(self, history):
        self.chat_history = history or []
        self._reset_render_window()
        self._render_messages()
        if self.chat_history:
            self.performSelector_withObject_afterDelay_('_scroll_to_bottom', None, 0.0)

    def _reset_render_window(self):
        total = len(self.chat_history)
        self.render_start = max(0, total - self.RENDER_WINDOW_SIZE)

    def _scroll_to_bottom(self):
        doc_h = self.total_content_height
        clip = self.scroll_view.contentView()
        visible_h = clip.bounds().size.height
        if doc_h > visible_h:
            # 底部是 y=0，所以滚动到底部就是 origin.y = 0
            clip.scrollToPoint_(Foundation.NSMakePoint(0, 0))
        else:
            clip.scrollToPoint_(Foundation.NSMakePoint(0, 0))
        self.scroll_view.reflectScrolledClipView_(clip)

    def _render_messages(self, keep_offset_oldest_y=None):
        for v in self.bubble_views:
            v.removeFromSuperview()
        self.bubble_views = []

        visible = self.current_visible_data()
        if not visible:
            self.document_view.setFrame_(Foundation.NSMakeRect(0, 0, self.bounds().size.width, 0))
            self.total_content_height = 0
            return

        w = self.bounds().size.width
        if w <= 0:
            w = 520

        # 计算高度
        heights = []
        for msg in reversed(visible):
            h = ChatBubbleCellView._calc_height_static(msg, w)
            heights.append(h)

        inter_msg = 6
        padding = 10

        y = 0.0
        for i, msg in enumerate(reversed(visible)):
            h = heights[i]
            cell = ChatBubbleCellView.alloc().initWithFrame_(Foundation.NSMakeRect(0, y, w, h))
            cell.chat_window = self.chat_window
            cell.ai_avatar = self.chat_window.ai_avatar if self.chat_window else None
            cell.user_avatar = self.chat_window.user_avatar if self.chat_window else None
            cell.setMessageData_(msg)
            self.document_view.addSubview_(cell)
            self.bubble_views.append(cell)
            y += h + inter_msg

        self.total_content_height = y + padding
        self.document_view.setFrame_(Foundation.NSMakeRect(0, 0, w, self.total_content_height))

        # 保持位置：更精确地计算第一条消息的 Y 偏移
        if keep_offset_oldest_y is not None:
            # 找到当前显示的第一条消息（visible[0]）在新布局中的 Y 坐标
            # 由于 visible 顺序是 [oldest, ..., newest]，布局从 y=0 开始为 newest，
            # 所以 oldest 对应的 cell 在最后添加（index 对应 heights 最后一个？）
            # 需要仔细处理。简单起见，我们记录视口顶部的相对偏移比例。
            old_total = keep_offset_oldest_y  # 实际上传的是旧的 bounds.origin.y
            # 新内容总高度已知，保持视口位置不变：
            clip = self.scroll_view.contentView()
            max_y = max(0, self.total_content_height - clip.bounds().size.height)
            target_y = min(old_total, max_y)
            clip.scrollToPoint_(Foundation.NSMakePoint(0, target_y))
            self.scroll_view.reflectScrolledClipView_(clip)

    def current_visible_data(self):
        end = min(self.render_start + self.RENDER_WINDOW_SIZE, len(self.chat_history))
        return self.chat_history[self.render_start:end]

    @staticmethod
    def _calc_height_static(msg, width, chat_window):
        """静态高度计算，方便在渲染前预计算"""
        # 临时使用一个 cell 实例来计算，但为了性能，可以提取逻辑
        content = msg.get('content', '') or ''
        role = msg.get('role', 'assistant')
        agent_name = msg.get('agent_name', '')
        p = ChatBubbleCellView.PADDING
        has_status = bool(role == 'assistant' and agent_name)
        status_h = ChatBubbleCellView.STATUS_HEIGHT if has_status else 0
        status_gap = ChatBubbleCellView.STATUS_GAP if has_status else 0

        bubble_max_w = int(width * ChatBubbleCellView.BUBBLE_MAX_RATIO)
        if role != 'assistant':
            max_right_limit = width - p - ChatBubbleCellView.AVATAR_SIZE - ChatBubbleCellView.AVATAR_GAP
            bubble_max_w = min(bubble_max_w, max_right_limit)

        temp_view = AppKit.NSTextView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, bubble_max_w, 100))
        temp_view.setString_(content)
        temp_view.setFont_(AppKit.NSFont.systemFontOfSize_(ChatBubbleCellView.FONT_SIZE))
        temp_view.setTextContainerInset_(Foundation.NSMakeSize(p, p))
        tc = temp_view.textContainer()
        usable_w = max(10, bubble_max_w - p * 2)
        tc.setContainerSize_(Foundation.NSMakeSize(usable_w, 10000))
        lm = temp_view.layoutManager()
        lm.glyphRangeForTextContainer_(tc)
        used = lm.usedRectForTextContainer_(tc)

        bubble_h = used.size.height + p * 2 + 2
        bubble_h = max(bubble_h, 28)
        total = p + bubble_h + status_gap + status_h + p
        return max(total, 40)