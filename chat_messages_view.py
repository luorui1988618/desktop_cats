import AppKit
import Foundation
import objc
from chat_bubble_cell import ChatBubbleCellView

class ChatMessagesView(AppKit.NSView):
    def initWithFrame_(self, frame):
        self = objc.super(ChatMessagesView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.chat_window = None
        self.chat_history = []
        self.render_start = 0
        self.RENDER_WINDOW_SIZE = 50
        self._updating = False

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

        # 表格
        self.table_view = AppKit.NSTableView.alloc().initWithFrame_(self.scroll_view.bounds())
        self.table_view.setDelegate_(self)
        self.table_view.setDataSource_(self)
        self.table_view.setHeaderView_(None)
        self.table_view.setAllowsColumnReordering_(False)
        self.table_view.setAllowsColumnResizing_(False)
        self.table_view.setColumnAutoresizingStyle_(AppKit.NSTableViewUniformColumnAutoresizingStyle)
        self.table_view.setIntercellSpacing_(Foundation.NSMakeSize(0, 4))
        self.table_view.setBackgroundColor_(AppKit.NSColor.clearColor())

        # 单列，宽度由 layout 动态设置
        col = AppKit.NSTableColumn.alloc().initWithIdentifier_("message")
        self.table_view.addTableColumn_(col)

        self.scroll_view.setDocumentView_(self.table_view)

        # 滚动监听
        self.scroll_view.contentView().setPostsBoundsChangedNotifications_(True)
        Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self, 'scrollViewDidScroll:', AppKit.NSViewBoundsDidChangeNotification,
            self.scroll_view.contentView()
        )

        return self

    def layout(self):
        objc.super(ChatMessagesView, self).layout()
        # ✅ 关键：让 scroll_view 充满父视图
        self.scroll_view.setFrame_(self.bounds())
        # 同步表格宽度
        self._sync_column_width()

    def viewDidMoveToWindow(self):
        objc.super(ChatMessagesView, self).viewDidMoveToWindow()
        if self.window():
            self.layout()

    def _sync_column_width(self):
        if not self.table_view.tableColumns():
            return
        col = self.table_view.tableColumns()[0]
        w = self.bounds().size.width   # 使用实际宽度
        if w > 0:
            col.setMinWidth_(w)
            col.setMaxWidth_(w)
            col.setWidth_(w)

    def scrollViewDidScroll_(self, notification):
        if self.chat_window and not self._updating:
            self._updating = True
            self.chat_window._check_load_more()
            self._updating = False

    def dealloc(self):
        Foundation.NSNotificationCenter.defaultCenter().removeObserver_(self)
        objc.super(ChatMessagesView, self).dealloc()

    def setChatHistory_(self, history):
        self.chat_history = history or []
        self._reset_render_window()
        nc = Foundation.NSNotificationCenter.defaultCenter()
        nc.removeObserver_name_object_(self, AppKit.NSViewBoundsDidChangeNotification,
                                       self.scroll_view.contentView())
        self._sync_column_width()
        self.table_view.reloadData()
        if self.chat_history:
            self._scroll_to_bottom()
        nc.addObserver_selector_name_object_(
            self, 'scrollViewDidScroll:', AppKit.NSViewBoundsDidChangeNotification,
            self.scroll_view.contentView()
        )

    def _reset_render_window(self):
        total = len(self.chat_history)
        self.render_start = max(0, total - self.RENDER_WINDOW_SIZE)

    def _scroll_to_bottom(self):
        count = self.numberOfRowsInTableView_(self.table_view)
        if count > 0:
            self._updating = True
            self.table_view.scrollRowToVisible_(count - 1)
            self._updating = False

    def current_visible_data(self):
        end = min(self.render_start + self.RENDER_WINDOW_SIZE, len(self.chat_history))
        return self.chat_history[self.render_start:end]

    # ---- NSTableViewDataSource ----
    def numberOfRowsInTableView_(self, table_view):
        return len(self.current_visible_data())

    def tableView_viewForTableColumn_row_(self, table_view, column, row):
        ident = "bubble_cell"
        view = table_view.makeViewWithIdentifier_owner_(ident, self)
        if view is None:
            view = ChatBubbleCellView.alloc().initWithFrame_(
                Foundation.NSMakeRect(0, 0, self.bounds().size.width, 0))
            view.setIdentifier_(ident)
        msg = self.current_visible_data()[row]
        view.chat_window = self.chat_window
        view.ai_avatar = self.chat_window.ai_avatar if self.chat_window else None
        view.user_avatar = self.chat_window.user_avatar if self.chat_window else None
        view.setMessageData_(msg)
        return view

    def tableView_heightOfRow_(self, table_view, row):
        visible = self.current_visible_data()
        if row >= len(visible):
            return 50
        msg = visible[row]
        if not msg:
            return 50

        content = msg.get('content', '') or ''
        role = msg.get('role', 'assistant')
        agent_name = msg.get('agent_name', '')

        p = ChatBubbleCellView.PADDING
        has_status = bool(role == 'assistant' and agent_name)
        status_height = ChatBubbleCellView.STATUS_HEIGHT if has_status else 0
        status_gap = ChatBubbleCellView.STATUS_GAP if has_status else 0

        cell_w = self.bounds().size.width
        bubble_max_w = int(cell_w * ChatBubbleCellView.BUBBLE_MAX_RATIO)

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

        total = p + bubble_h + status_gap + status_height + p
        return max(total, 40)

    def tableView_rowViewForRow_(self, table_view, row):
        row_view = AppKit.NSTableRowView.alloc().init()
        row_view.setBackgroundColor_(AppKit.NSColor.clearColor())
        return row_view