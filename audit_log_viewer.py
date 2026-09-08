# audit_log_viewer.py
import AppKit
import Foundation
import objc
import os
import sqlite3
import json
from datetime import datetime, date
from audit_logger import AuditLogger


class _FlippedView(AppKit.NSView):
    """文档视图：y 轴向下增长，便于自上而下堆叠图片卡片。"""
    def isFlipped(self):
        return True

PAGE_SIZE = 30  # 每页20条

def _fmt_bytes(n):
    """把字节数格式化为可读字符串（B/KB/MB）。"""
    try:
        n = int(n or 0)
    except (TypeError, ValueError):
        n = 0
    if n <= 0:
        return "0 B"
    if n < 1024:
        return "%d B" % n
    if n < 1024 * 1024:
        return "%.1f KB" % (n / 1024.0)
    return "%.2f MB" % (n / (1024.0 * 1024.0))


def _compression_percent(orig, comp):
    """返回压缩节省比例，如 '96%'；无数据返回 '—'。"""
    try:
        orig = int(orig or 0)
        comp = int(comp or 0)
    except (TypeError, ValueError):
        return "—"
    if orig <= 0:
        return "—"
    return "%d%%" % int(round((1.0 - comp / orig) * 100))

class AuditLogViewer(AppKit.NSWindow):
    def initWithController_(self, controller=None):
        rect = Foundation.NSMakeRect(0, 0, 1400, 1000)
        self = objc.super(AuditLogViewer, self).initWithContentRect_styleMask_backing_defer_(
            rect,
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.setTitle_("AI审计日志")
        self.setReleasedWhenClosed_(False)

        self.controller = controller
        self.audit = AuditLogger()
        self.db_path = self.audit.db_path
        self.current_page = 0
        self.total_count = 0
        self.current_data = []

        # 筛选条件变量
        self.filter_start_date = None
        self.filter_end_date = None
        self.filter_agent = "全部"
        self.filter_dispatch = "全部"
        self.filter_status = "全部"
        self.filter_input_keyword = ""
        self.filter_output_keyword = ""

        self._build_ui()
        self._load_data()
        self.center()
        self.makeKeyAndOrderFront_(None)
        # 窗口显示后强制布局表格，再同步右侧详情按钮位置（避免初始错位）
        try:
            self.table_view.layoutSubtreeIfNeeded_()
        except Exception:
            pass
        if getattr(self, "detail_pane", None) is not None:
            self._layout_detail_buttons()
        return self

    def _build_ui(self):
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 1400, 1000))
        self.setContentView_(content)

        # ---------- 筛选区域 ----------
        filter_view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, 940, 1380, 50))
        filter_view.setWantsLayer_(True)
        # 保留 NSColor 引用，避免其持有的 CGColor 被提前释放，导致窗口关闭时 layer 访问悬空指针段错误
        filter_color = AppKit.NSColor.colorWithWhite_alpha_(0.95, 0.9)
        self._filter_bg_color = filter_color
        filter_view.layer().setBackgroundColor_(filter_color.CGColor())
        content.addSubview_(filter_view)

        y_center = 10
        # 开始日期
        start_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y_center, 50, 24))
        start_label.setStringValue_("开始日期")
        start_label.setBezeled_(False); start_label.setDrawsBackground_(False); start_label.setEditable_(False)
        start_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        filter_view.addSubview_(start_label)
        self.start_date_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(65, y_center, 100, 24))
        self.start_date_input.setPlaceholderString_("YYYY-MM-DD")
        filter_view.addSubview_(self.start_date_input)

        # 结束日期
        end_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(180, y_center, 50, 24))
        end_label.setStringValue_("结束日期")
        end_label.setBezeled_(False); end_label.setDrawsBackground_(False); end_label.setEditable_(False)
        end_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        filter_view.addSubview_(end_label)
        self.end_date_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(235, y_center, 100, 24))
        self.end_date_input.setPlaceholderString_("YYYY-MM-DD")
        filter_view.addSubview_(self.end_date_input)

        # Agent 下拉
        agent_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(350, y_center, 40, 24))
        agent_label.setStringValue_("Agent")
        agent_label.setBezeled_(False); agent_label.setDrawsBackground_(False); agent_label.setEditable_(False)
        agent_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        filter_view.addSubview_(agent_label)
        self.agent_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(390, y_center-2, 120, 24))
        self.agent_popup.addItemWithTitle_("全部")
        self._populate_agent_list()
        filter_view.addSubview_(self.agent_popup)

        # 调度方式
        dispatch_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(520, y_center, 60, 24))
        dispatch_label.setStringValue_("调度方式")
        dispatch_label.setBezeled_(False); dispatch_label.setDrawsBackground_(False); dispatch_label.setEditable_(False)
        dispatch_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        filter_view.addSubview_(dispatch_label)
        self.dispatch_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(580, y_center-2, 100, 24))
        self.dispatch_popup.addItemsWithTitles_(["全部", "关键词", "AI意图", "兜底"])
        filter_view.addSubview_(self.dispatch_popup)

        # 状态
        status_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(690, y_center, 40, 24))
        status_label.setStringValue_("状态")
        status_label.setBezeled_(False); status_label.setDrawsBackground_(False); status_label.setEditable_(False)
        status_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        filter_view.addSubview_(status_label)
        self.status_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(730, y_center-2, 100, 24))
        self.status_popup.addItemsWithTitles_(["全部", "成功", "失败"])
        filter_view.addSubview_(self.status_popup)

        # 输入关键字
        input_kw_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(840, y_center, 60, 24))
        input_kw_label.setStringValue_("输入关键字")
        input_kw_label.setBezeled_(False); input_kw_label.setDrawsBackground_(False); input_kw_label.setEditable_(False)
        input_kw_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        filter_view.addSubview_(input_kw_label)
        self.input_kw_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(900, y_center, 100, 24))
        filter_view.addSubview_(self.input_kw_input)

        # 输出关键字
        output_kw_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(1010, y_center, 60, 24))
        output_kw_label.setStringValue_("输出关键字")
        output_kw_label.setBezeled_(False); output_kw_label.setDrawsBackground_(False); output_kw_label.setEditable_(False)
        output_kw_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        filter_view.addSubview_(output_kw_label)
        self.output_kw_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(1070, y_center, 100, 24))
        filter_view.addSubview_(self.output_kw_input)

        # 搜索按钮
        search_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(1180, y_center-2, 80, 28))
        search_btn.setTitle_("筛选")
        search_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        search_btn.setTarget_(self)
        search_btn.setAction_("applyFilter:")
        filter_view.addSubview_(search_btn)

        # 重置按钮
        reset_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(1260, y_center-2, 80, 28))
        reset_btn.setTitle_("重置")
        reset_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        reset_btn.setTarget_(self)
        reset_btn.setAction_("resetFilter:")
        filter_view.addSubview_(reset_btn)

        # ---------- 表格视图（左侧字段，支持左右滚动） ----------
        DETAIL_W = 64  # 右侧固定「详情」列宽度
        self.detail_w = DETAIL_W
        scroll_view = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, 50, 1380 - DETAIL_W, 880))
        scroll_view.setHasVerticalScroller_(True)
        scroll_view.setHasHorizontalScroller_(True)   # 字段过多时可左右滚动查看
        scroll_view.setBorderType_(AppKit.NSBezelBorder)
        scroll_view.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        content.addSubview_(scroll_view)
        self.scroll_view = scroll_view

        self.table_view = AppKit.NSTableView.alloc().initWithFrame_(scroll_view.bounds())
        self.table_view.setDelegate_(self)
        self.table_view.setDataSource_(self)
        self.table_view.setAllowsColumnReordering_(False)
        self.table_view.setAllowsColumnResizing_(True)
        self.table_view.setColumnAutoresizingStyle_(AppKit.NSTableViewLastColumnOnlyAutoresizingStyle)
        self.table_view.setRowHeight_(26)

        # 定义列：时间、用户输入、Agent、调度方式、工具调用、状态、思考、Token、输出摘要、图片
        # （「详情」按钮已移至右侧固定列，不随横向滚动移动）
        columns = [
            ("时间", 140),
            ("用户输入", 190),
            ("Agent", 90),
            ("调度方式", 100),
            ("工具调用", 140),
            ("状态", 65),
            ("思考", 110),
            ("Token", 95),
            ("输出摘要", 235),
            ("图片", 150),
        ]
        self.column_keys = [
            "timestamp", "user_input", "agent_name", "dispatch_method",
            "tool_calls", "status", "reasoning", "token",
            "output_summary", "image_size"
        ]
        for i, (title, width) in enumerate(columns):
            col = AppKit.NSTableColumn.alloc().initWithIdentifier_(self.column_keys[i])
            col.headerCell().setStringValue_(title)
            col.setMinWidth_(width)
            col.setMaxWidth_(width if i < len(columns)-1 else 100000)
            # 列头提示：思考模式含义 / Token 官方说明
            if self.column_keys[i] == "reasoning":
                col.setHeaderToolTip_("本次调用是否开启思考模式（推理模型）及思考强度")
            elif self.column_keys[i] == "token":
                col.setHeaderToolTip_(
                    "Token 用量（模型计费单元）。1 个中文词语/英文单词/数字/符号约计 1 个 token；"
                    "不同模型分词不同，实际以模型返回的 usage 为准。")
            self.table_view.addTableColumn_(col)

        scroll_view.setDocumentView_(self.table_view)
        scroll_view.setDelegate_(self)  # 滚动时同步右侧固定详情列按钮位置

        # ---------- 右侧固定「详情」列（不随横向滚动移动） ----------
        DETAIL_W = self.detail_w
        detail_x = 10 + (1380 - DETAIL_W)
        # 取真实表格列头高度：让右侧列内容区与表格内容区同 top，标题独立置于表头行
        header_h = 23
        try:
            hv = self.table_view.headerView()
            if hv is not None and hv.frame().size.height > 0:
                header_h = hv.frame().size.height
        except Exception:
            pass
        self.detail_header_h = header_h
        # 顶部「详情」标题：独立放在表头行，避免压住第一行按钮
        title_lbl = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(detail_x, 50, DETAIL_W, header_h))
        title_lbl.setStringValue_("详情")
        title_lbl.setBezeled_(False); title_lbl.setDrawsBackground_(False); title_lbl.setEditable_(False)
        title_lbl.setAlignment_(AppKit.NSCenterTextAlignment)
        title_lbl.setFont_(AppKit.NSFont.boldSystemFontOfSize_(12))
        content.addSubview_(title_lbl)
        # 详情面板整体下移一个列头高度：其「内容区起点」与左侧表格内容区严格对齐
        self.detail_pane = AppKit.NSView.alloc().initWithFrame_(
            Foundation.NSMakeRect(detail_x, 50 + header_h, DETAIL_W, 880 - header_h))
        self.detail_pane.setWantsLayer_(True)
        detail_bg = AppKit.NSColor.windowBackgroundColor()
        self._detail_pane_bg = detail_bg  # 保留引用，防止关闭时段错误
        self.detail_pane.layer().setBackgroundColor_(detail_bg.CGColor())
        self.detail_pane.setAutoresizingMask_(AppKit.NSViewMinXMargin | AppKit.NSViewHeightSizable)
        content.addSubview_(self.detail_pane)
        # 左侧分隔线
        sep = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 1, 880 - header_h))
        sep.setWantsLayer_(True)
        sep_bg = AppKit.NSColor.separatorColor()
        self._detail_sep_bg = sep_bg  # 保留引用，防止关闭时段错误
        sep.layer().setBackgroundColor_(sep_bg.CGColor())
        self.detail_pane.addSubview_(sep)
        self.detail_buttons = []

        # ---------- 翻页控件 ----------
        self.page_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 15, 300, 24))
        self.page_label.setStringValue_("")
        self.page_label.setBezeled_(False)
        self.page_label.setDrawsBackground_(False)
        self.page_label.setEditable_(False)
        self.page_label.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        content.addSubview_(self.page_label)

        prev_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(900, 10, 80, 28))
        prev_btn.setTitle_("上一页")
        prev_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        prev_btn.setTarget_(self)
        prev_btn.setAction_("prevPage:")
        content.addSubview_(prev_btn)

        next_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(990, 10, 80, 28))
        next_btn.setTitle_("下一页")
        next_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        next_btn.setTarget_(self)
        next_btn.setAction_("nextPage:")
        content.addSubview_(next_btn)

        refresh_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(1080, 10, 80, 28))
        refresh_btn.setTitle_("刷新")
        refresh_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        refresh_btn.setTarget_(self)
        refresh_btn.setAction_("refreshData:")
        content.addSubview_(refresh_btn)

    def _populate_agent_list(self):
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.execute("SELECT DISTINCT agent_name FROM audit_logs WHERE agent_name IS NOT NULL ORDER BY agent_name")
            for row in cursor.fetchall():
                self.agent_popup.addItemWithTitle_(row[0])
            conn.close()
        except Exception as e:
            print(f"[WARN] 审计库加载 Agent 名称列表失败: {e}")

    def _build_where_clause(self):
        conditions = []
        params = []
        start_str = self.start_date_input.stringValue().strip()
        end_str = self.end_date_input.stringValue().strip()
        if start_str:
            conditions.append("timestamp >= ?")
            params.append(start_str + "T00:00:00")
        if end_str:
            conditions.append("timestamp <= ?")
            params.append(end_str + "T23:59:59.999")

        agent = self.agent_popup.titleOfSelectedItem()
        if agent and agent != "全部":
            conditions.append("agent_name = ?")
            params.append(agent)

        dispatch = self.dispatch_popup.titleOfSelectedItem()
        if dispatch == "关键词":
            conditions.append("dispatch_method = 'keyword'")
        elif dispatch == "AI意图":
            conditions.append("dispatch_method = 'ai_intent'")
        elif dispatch == "兜底":
            conditions.append("dispatch_method = 'fallback'")

        status = self.status_popup.titleOfSelectedItem()
        if status == "成功":
            conditions.append("status = 'success'")
        elif status == "失败":
            conditions.append("status = 'failed'")

        input_kw = self.input_kw_input.stringValue().strip()
        if input_kw:
            conditions.append("user_input LIKE ?")
            params.append(f"%{input_kw}%")

        output_kw = self.output_kw_input.stringValue().strip()
        if output_kw:
            conditions.append("output_content LIKE ?")
            params.append(f"%{output_kw}%")

        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        return where, params

    def _load_data(self):
        where, params = self._build_where_clause()
        count_sql = f"SELECT COUNT(*) FROM audit_logs {where}"
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.execute(count_sql, params)
            self.total_count = cursor.fetchone()[0]
        except Exception as e:
            print("查询总数出错:", e)
            self.total_count = 0

        total_pages = max(1, (self.total_count + PAGE_SIZE - 1) // PAGE_SIZE)
        if self.current_page >= total_pages:
            self.current_page = total_pages - 1
        offset = self.current_page * PAGE_SIZE

        query = f"""
            SELECT a.*, 
                   GROUP_CONCAT(t.tool_name || ' (' || CASE WHEN t.success THEN '✓' ELSE '✗' END || ')', ', ') AS tools_summary
            FROM audit_logs a
            LEFT JOIN tool_call_logs t ON a.log_id = t.log_id
            {where}
            GROUP BY a.log_id
            ORDER BY a.timestamp DESC
            LIMIT ? OFFSET ?
        """
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(query, params + [PAGE_SIZE, offset])
            self.current_data = [dict(row) for row in cursor.fetchall()]
            conn.close()
        except Exception as e:
            print("查询出错:", e)
            self.current_data = []

        self._update_page_label()
        self.table_view.reloadData()
        if getattr(self, "detail_pane", None) is not None:
            self._layout_detail_buttons()

    def _update_page_label(self):
        total_pages = max(1, (self.total_count + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page_label.setStringValue_(
            f"共 {self.total_count} 条记录，第 {self.current_page + 1}/{total_pages} 页"
        )

    # ---- 右侧固定详情列：按钮随表格滚动同步位置 ----
    def _layout_detail_buttons(self):
        pane = getattr(self, "detail_pane", None)
        if pane is None:
            return
        tv = self.table_view
        n = len(self.current_data)
        for b in self.detail_buttons:
            b.removeFromSuperview()
        self.detail_buttons = []
        if n == 0:
            return
        cv = self.scroll_view.contentView()
        vis = cv.documentVisibleRect()
        row_h = tv.rowHeight()
        btn_w = 44
        btn_h = 22
        rows = tv.rowsInRect_(vis)
        r0 = int(rows.location)
        rlen = int(rows.length)
        if rlen <= 0 or r0 < 0 or r0 >= n:
            return  # 当前无可见行（如表格尚未完成布局）
        r1 = r0 + rlen - 1
        r1 = min(r1, n - 1)
        for row in range(r0, r1 + 1):
            # 将左侧表格行的矩形直接转换到右侧详情面板本地坐标系，
            # 由 Cocoa 处理翻转/列头等所有偏移，保证逐行像素级对齐。
            row_in_pane = tv.convertRect_toView_(tv.rectOfRow_(row), pane)
            btn_y = row_in_pane.origin.y + (row_h - btn_h) / 2.0
            btn = AppKit.NSButton.alloc().initWithFrame_(
                Foundation.NSMakeRect((self.detail_w - btn_w) / 2.0, btn_y, btn_w, btn_h))
            btn.setTitle_("查看")
            btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
            btn.setControlSize_(AppKit.NSControlSizeSmall)
            btn.setTag_(row)
            btn.setTarget_(self)
            btn.setAction_("viewDetail:")
            pane.addSubview_(btn)
            self.detail_buttons.append(btn)

    def scrollViewDidScroll_(self, scrollView):
        self._layout_detail_buttons()

    def applyFilter_(self, sender):
        self.current_page = 0
        self._load_data()

    def resetFilter_(self, sender):
        self.start_date_input.setStringValue_("")
        self.end_date_input.setStringValue_("")
        self.agent_popup.selectItemAtIndex_(0)
        self.dispatch_popup.selectItemAtIndex_(0)
        self.status_popup.selectItemAtIndex_(0)
        self.input_kw_input.setStringValue_("")
        self.output_kw_input.setStringValue_("")
        self.current_page = 0
        self._load_data()

    def prevPage_(self, sender):
        if self.current_page > 0:
            self.current_page -= 1
            self._load_data()

    def nextPage_(self, sender):
        total_pages = max(1, (self.total_count + PAGE_SIZE - 1) // PAGE_SIZE)
        if self.current_page < total_pages - 1:
            self.current_page += 1
            self._load_data()

    def refreshData_(self, sender):
        self._load_data()

    # ---- 查看详情 ----
    def viewDetail_(self, sender):
        row = int(sender.tag())
        if row < 0 or row >= len(self.current_data):
            return
        record = self.current_data[row]
        log_id = record.get("log_id")
        tool_details = ""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.execute(
                "SELECT * FROM tool_call_logs WHERE log_id = ? ORDER BY seq",
                (log_id,)
            )
            tool_rows = cursor.fetchall()
            if tool_rows:
                for t in tool_rows:
                    tool_details += f"工具名: {t[3]}\n调用时间: {t[4]}\n参数: {t[5]}\n返回数据: {t[6]}\n成功: {'是' if t[7] else '否'}\n错误: {t[8]}\n耗时: {t[9]} ms\n\n"
            conn.close()
        except Exception as e:
            print(f"[WARN] 获取工具调用详情失败: {e}")
            tool_details = "无法获取工具调用详情。"

        detail_str = (
            f"日志ID: {log_id}\n"
            f"会话ID: {record.get('session_id', '')}\n"
            f"时间: {record.get('timestamp', '')}\n"
            f"用户输入: {record.get('user_input', '')}\n"
            f"调度方式: {record.get('dispatch_method', '')}"
        )
        kw = record.get('dispatch_keyword')
        if kw:
            detail_str += f" ({kw})"
        detail_str += f"\nAgent: {record.get('agent_name', '')}\n"
        detail_str += f"Agent模型: {record.get('agent_model', '')}\n"
        detail_str += f"状态: {record.get('status', '')}\n"

        # 思考模式 / 思考强度 / Token 用量
        # 说明：reasoning_effort 为 NULL 表示该记录创建于「思考/Token 追踪」功能上线前，
        # 旧代码未采集这些字段，统一显示「未记录」，避免误导成「关闭/高/0」。
        eff = record.get("reasoning_effort")
        if eff is None:
            detail_str += "思考模式: 未记录（该记录创建于思考/Token 追踪功能上线前）\n"
            detail_str += "思考强度: 未记录\n"
            detail_str += "Token 用量: 未记录\n"
        else:
            eff_map = {"low": "低", "medium": "中", "high": "高", "max": "最高"}
            is_r = record.get("is_reasoning")
            detail_str += f"思考模式: {'开启' if is_r else '关闭'}\n"
            detail_str += f"思考强度: {eff_map.get(eff or 'high', '高')}\n"
            pt = record.get("prompt_tokens") or 0
            ct = record.get("completion_tokens") or 0
            tt = record.get("total_tokens") or 0
            detail_str += f"Token 用量: 输入 {pt} / 输出 {ct} / 总计 {tt}\n"
        if record.get("has_image"):
            orig = record.get("original_image_bytes") or 0
            comp = record.get("compressed_image_bytes") or 0
            cnt = record.get("image_count") or 0
            detail_str += (f"图片: {cnt} 张，原始 {_fmt_bytes(orig)} → "
                           f"压缩后 {_fmt_bytes(comp)}（节省 {_compression_percent(orig, comp)}）\n")
        detail_str += f"输出内容:\n{record.get('output_content', '')}\n"

        # 思维链（思考过程）：仅当确有思考内容时展示
        cot = record.get("reasoning_content")
        if cot:
            detail_str += f"\n思维链（思考过程）:\n{cot}\n"
        elif eff is None:
            detail_str += "\n（该记录创建于思维链追踪功能上线前，无思考过程数据）\n"

        detail_str += f"总耗时: {record.get('total_duration_ms', '')} ms\n\n"
        detail_str += f"工具调用详情:\n{tool_details if tool_details else '无'}"

        self._present_detail_window(detail_str, record)

    # ---- 详情窗口：文本 + 图片缩略图预览（含尺寸/大小明细） ----
    def _parse_image_details(self, record):
        """从 image_details（优先）或 image_paths（旧记录回退）解析图片明细列表。"""
        raw = record.get("image_details")
        if raw:
            try:
                dl = json.loads(raw)
                if isinstance(dl, list):
                    return dl
            except Exception:
                pass
        paths = record.get("image_paths")
        if isinstance(paths, str):
            try:
                paths = json.loads(paths)
            except Exception:
                paths = []
        if isinstance(paths, list) and paths:
            return [{
                "path": p, "width": None, "height": None,
                "original_bytes": record.get("original_image_bytes"),
                "compressed_bytes": record.get("compressed_image_bytes"),
            } for p in paths]
        return []

    def _present_detail_window(self, detail_str, record):
        # 内容一般较多：窗口尽量大（夹屏幕，不同 macOS 屏幕高度差很大，不能写死）
        vis = AppKit.NSScreen.mainScreen().visibleFrame()
        win_w = int(min(1180, vis.size.width - 80))
        win_h = int(min(780, vis.size.height - 60))
        if win_h < 520:
            # 屏幕本身很小时也不能超过可见区
            win_h = min(520, max(int(vis.size.height - 40), 400))
        win = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, win_w, win_h),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered, False)
        if win is None:
            return
        win.setTitle_("日志详情")
        # 该窗口是 _present_detail_window 的局部变量，未持有额外的强引用。
        # 必须设为 False，否则 close() 时 AppKit 释放一次 + Python 代理销毁时再释放一次，
        # 会触发双重释放（segmentation fault）。与其他 Cocoa 窗口保持一致。
        win.setReleasedWhenClosed_(False)
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, win_w, win_h))
        content.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        win.setContentView_(content)

        # 右侧图片栏收窄：仅作缩略图预览，主文本区占大头
        img_w = 240
        body_h = win_h - 20
        text_w = win_w - img_w - 30
        img_x = text_w + 20

        # 左侧：文本详情
        text_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, 10, text_w, body_h))
        text_scroll.setHasVerticalScroller_(True)
        text_scroll.setBorderType_(AppKit.NSBezelBorder)
        text_scroll.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        content.addSubview_(text_scroll)
        text_view = AppKit.NSTextView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, text_w, body_h))
        text_view.setEditable_(False)
        text_view.setRichText_(False)
        text_view.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        text_view.setString_(detail_str)
        text_scroll.setDocumentView_(text_view)

        # 右侧：图片缩略图预览（固定宽度，右贴边；点击可放大查看）
        img_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(img_x, 10, img_w, body_h))
        img_scroll.setHasVerticalScroller_(True)
        img_scroll.setBorderType_(AppKit.NSBezelBorder)
        img_scroll.setAutoresizingMask_(AppKit.NSViewMinXMargin | AppKit.NSViewHeightSizable)
        content.addSubview_(img_scroll)

        doc = _FlippedView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, img_w, body_h))
        doc.setAutoresizingMask_(AppKit.NSViewWidthSizable)
        img_scroll.setDocumentView_(doc)

        details = self._parse_image_details(record)
        # 供大图窗口索引：与 details 同序，冗余保存到 self（本类实例允许动态属性，
        # 与 _detail_wins/_retained_nscolors 同一模式）
        try:
            self._detail_img_paths = [d.get("path") or "" for d in details]
        except Exception:
            self._detail_img_paths = []
        thumb_w = img_w - 20
        thumb_h = 200
        label_h = 32
        gap = 14
        if not details:
            ph = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 10, thumb_w, 24))
            ph.setStringValue_("无图片")
            ph.setBezeled_(False); ph.setDrawsBackground_(False); ph.setEditable_(False)
            ph.setFont_(AppKit.NSFont.systemFontOfSize_(11))
            doc.addSubview_(ph)
        else:
            y = 10
            for idx0, d in enumerate(details):
                path = d.get("path") or ""
                box = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, thumb_w, thumb_h))
                box.setWantsLayer_(True)
                box_bg = AppKit.NSColor.underPageBackgroundColor()
                if not hasattr(self, '_retained_nscolors'):
                    self._retained_nscolors = []
                self._retained_nscolors.append(box_bg)
                box.layer().setBackgroundColor_(box_bg.CGColor())
                doc.addSubview_(box)
                iv = AppKit.NSImageView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, thumb_w, thumb_h))
                iv.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
                nsimg = AppKit.NSImage.alloc().initWithContentsOfFile_(path) if path else None
                if nsimg is not None and nsimg.isValid():
                    iv.setImage_(nsimg)
                else:
                    ph = AppKit.NSTextField.alloc().initWithFrame_(
                        Foundation.NSMakeRect(8, thumb_h / 2 - 10, thumb_w - 16, 20))
                    ph.setStringValue_("（图片文件缺失）")
                    ph.setBezeled_(False); ph.setDrawsBackground_(False); ph.setEditable_(False)
                    ph.setAlignment_(AppKit.NSCenterTextAlignment)
                    ph.setFont_(AppKit.NSFont.systemFontOfSize_(10))
                    box.addSubview_(ph)
                doc.addSubview_(iv)
                # 透明按钮覆盖缩略图 → 点击查看大图（三件套防系统高亮描边/焦点环）
                btn = AppKit.NSButton.alloc().initWithFrame_(
                    Foundation.NSMakeRect(10, y, thumb_w, thumb_h))
                btn.setTitle_("")
                btn.setBordered_(False)
                btn.setRefusesFirstResponder_(True)
                btn.setWantsLayer_(True)
                btn.layer().setBackgroundColor_(AppKit.NSColor.clearColor().CGColor())
                btn.setTarget_(self)
                btn.setAction_("openLargeImage:")
                btn.setTag_(idx0)
                btn.setToolTip_("点击查看大图")
                doc.addSubview_(btn)
                idx = idx0 + 1
                w = d.get("width"); h = d.get("height")
                ob = int(d.get("original_bytes") or 0)
                cb = int(d.get("compressed_bytes") or 0)
                dim = ("%s×%s px" % (w, h)) if (w and h) else "尺寸未知"
                size = "压缩后 %s（原始 %s）" % (_fmt_bytes(cb), _fmt_bytes(ob)) if (ob or cb) else ""
                name = d.get("name") or (d.get("path") or "").rsplit("/", 1)[-1]
                label = AppKit.NSTextField.alloc().initWithFrame_(
                    Foundation.NSMakeRect(10, y + thumb_h + 2, thumb_w, label_h))
                label.setStringValue_(("@image#%d: %s  %s %s" % (idx, name, dim, size)).strip())
                label.setBezeled_(False); label.setDrawsBackground_(False); label.setEditable_(False)
                label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
                doc.addSubview_(label)
                y += thumb_h + label_h + gap
            doc.setFrame_(Foundation.NSMakeRect(0, 0, img_w, max(body_h, y)))

        if not hasattr(self, "_detail_wins"):
            self._detail_wins = []
        self._detail_wins.append(win)
        win.center()
        win.makeKeyAndOrderFront_(None)

    # ---- 点击缩略图：新开大图窗口（等比适配屏幕，可拖拽调整） ----
    def openLargeImage_(self, sender):
        idx = int(sender.tag())
        paths = getattr(self, "_detail_img_paths", None)
        if not paths or not (0 <= idx < len(paths)):
            return
        path = paths[idx]
        if not path or not os.path.exists(path):
            print("[WARN] 大图文件不存在: %s" % path)
            return
        nsimg = AppKit.NSImage.alloc().initWithContentsOfFile_(path)
        if nsimg is None or not nsimg.isValid():
            print("[WARN] 大图加载失败: %s" % path)
            return
        isz = nsimg.size()
        vis = AppKit.NSScreen.mainScreen().visibleFrame()
        iw = isz.width if isz.width > 0 else 1
        ih = isz.height if isz.height > 0 else 1
        # 等比适配屏幕 90%；小图最多放大 2 倍（避免窗口远大于图留大片空白）
        scale = min((vis.size.width * 0.9) / iw, (vis.size.height * 0.9) / ih, 2.0)
        fw = int(max(iw * scale, 360.0))
        fh = int(max(ih * scale, 280.0))
        win = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, fw, fh),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered, False)
        if win is None:
            return
        name = (path.rsplit("/", 1)[-1]) or "大图预览"
        win.setTitle_(name)
        win.setReleasedWhenClosed_(False)
        cv = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, fw, fh))
        cv.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        win.setContentView_(cv)
        iv = AppKit.NSImageView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, fw, fh))
        iv.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        iv.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
        iv.setImage_(nsimg)
        cv.addSubview_(iv)
        if not hasattr(self, "_detail_wins"):
            self._detail_wins = []
        self._detail_wins.append(win)
        win.center()
        win.makeKeyAndOrderFront_(None)

    # ---- NSTableView DataSource ----
    def numberOfRowsInTableView_(self, table_view):
        return len(self.current_data)

    def tableView_objectValueForTableColumn_row_(self, table_view, column, row):
        if row >= len(self.current_data):
            return ""
        record = self.current_data[row]
        key = column.identifier()
        if key == "timestamp":
            ts = record.get("timestamp", "")
            if ts:
                try:
                    return ts[:19]
                except Exception:
                    return ts
            return ""
        elif key == "user_input":
            return record.get("user_input", "")
        elif key == "agent_name":
            return record.get("agent_name", "")
        elif key == "dispatch_method":
            method = record.get("dispatch_method", "")
            if method == "keyword":
                kw = record.get("dispatch_keyword") or ""
                return f"关键词({kw})"
            elif method == "ai_intent":
                return "AI意图"
            elif method == "fallback":
                return "兜底"
            return method or ""
        elif key == "tool_calls":
            return record.get("tools_summary") or ""
        elif key == "status":
            st = record.get("status", "")
            if st == "success":
                return "✔ 成功"
            elif st == "failed":
                return " 失败"
            return st
        elif key == "reasoning":
            # 思考模式 + 思考强度：开启·高 / 关闭 / 未记录（早期记录）
            if record.get("reasoning_effort") is None:
                return "未记录"
            effort_map = {"low": "低", "medium": "中", "high": "高", "max": "最高"}
            is_r = record.get("is_reasoning")
            if is_r:
                eff = record.get("reasoning_effort") or "high"
                return f"开启·{effort_map.get(eff, '高')}"
            return "关闭"
        elif key == "token":
            total = record.get("total_tokens") or 0
            return str(total) if total else "—"
        elif key == "output_summary":
            return record.get("output_content", "")
        elif key == "image_size":
            if record.get("has_image"):
                cnt = record.get("image_count") or 0
                raw = record.get("image_details")
                dims = ""
                if raw:
                    try:
                        dl = json.loads(raw)
                        if dl and dl[0].get("width") and dl[0].get("height"):
                            dims = "%s×%s" % (dl[0]["width"], dl[0]["height"])
                    except Exception:
                        pass
                comp = record.get("compressed_image_bytes") or 0
                if dims:
                    return "%s · 压缩后%s" % (dims, _fmt_bytes(comp))
                orig = record.get("original_image_bytes") or 0
                return "%d张 压缩后%s 原%s" % (cnt, _fmt_bytes(comp), _fmt_bytes(orig))
            return ""
        return ""

    # ---- NSTableView Delegate ----
    def tableView_willDisplayCell_forTableColumn_row_(self, table_view, cell, column, row):
        # 详情按钮已移至右侧固定列（overlay），此处无需处理
        pass
