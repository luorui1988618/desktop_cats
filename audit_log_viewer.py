# audit_log_viewer.py
import AppKit
import Foundation
import objc
import sqlite3
from datetime import datetime, date
from audit_logger import AuditLogger

PAGE_SIZE = 30  # 每页20条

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
        return self

    def _build_ui(self):
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 1400, 1000))
        self.setContentView_(content)

        # ---------- 筛选区域 ----------
        filter_view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, 940, 1380, 50))
        filter_view.setWantsLayer_(True)
        filter_view.layer().setBackgroundColor_(
            AppKit.NSColor.colorWithWhite_alpha_(0.95, 0.9).CGColor()
        )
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

        # ---------- 表格视图 ----------
        scroll_view = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, 50, 1380, 880))
        scroll_view.setHasVerticalScroller_(True)
        scroll_view.setBorderType_(AppKit.NSBezelBorder)
        content.addSubview_(scroll_view)

        self.table_view = AppKit.NSTableView.alloc().initWithFrame_(scroll_view.bounds())
        self.table_view.setDelegate_(self)
        self.table_view.setDataSource_(self)
        self.table_view.setAllowsColumnReordering_(False)
        self.table_view.setAllowsColumnResizing_(True)
        self.table_view.setColumnAutoresizingStyle_(AppKit.NSTableViewUniformColumnAutoresizingStyle)

        # 定义列：时间、用户输入、Agent、调度方式、工具调用、状态、输出摘要、操作
        columns = [
            ("时间", 160),
            ("用户输入", 220),
            ("Agent", 100),
            ("调度方式", 120),
            ("工具调用", 160),
            ("状态", 80),
            ("输出摘要", 280),
            ("操作", 70),  # 操作列
        ]
        self.column_keys = [
            "timestamp", "user_input", "agent_name", "dispatch_method",
            "tool_calls", "status", "output_summary", "action"
        ]
        for i, (title, width) in enumerate(columns):
            col = AppKit.NSTableColumn.alloc().initWithIdentifier_(self.column_keys[i])
            col.headerCell().setStringValue_(title)
            col.setMinWidth_(width)
            col.setMaxWidth_(width if i < len(columns)-1 else 100)
            # 为操作列设置 NSButtonCell
            if self.column_keys[i] == "action":
                btn_cell = AppKit.NSButtonCell.alloc().init()
                btn_cell.setTitle_("查看")
                btn_cell.setBezelStyle_(AppKit.NSBezelStyleRounded)
                btn_cell.setControlSize_(AppKit.NSControlSizeSmall)
                col.setDataCell_(btn_cell)
            self.table_view.addTableColumn_(col)

        scroll_view.setDocumentView_(self.table_view)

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
        except:
            pass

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

    def _update_page_label(self):
        total_pages = max(1, (self.total_count + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page_label.setStringValue_(
            f"共 {self.total_count} 条记录，第 {self.current_page + 1}/{total_pages} 页"
        )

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
        row = self.table_view.clickedRow()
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
        except:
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
        detail_str += f"输出内容:\n{record.get('output_content', '')}\n"
        detail_str += f"总耗时: {record.get('total_duration_ms', '')} ms\n\n"
        detail_str += f"工具调用详情:\n{tool_details if tool_details else '无'}"

        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("日志详情")
        alert.setInformativeText_(detail_str)
        alert.addButtonWithTitle_("确定")
        alert.runModal()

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
                except:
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
        elif key == "output_summary":
            return record.get("output_content", "")
        elif key == "action":
            # 返回按钮标题
            return "查看"
        return ""

    # ---- NSTableView Delegate ----
    def tableView_willDisplayCell_forTableColumn_row_(self, table_view, cell, column, row):
        # 为操作列的按钮设置 target/action 和 tag
        if column.identifier() == "action" and isinstance(cell, AppKit.NSButtonCell):
            cell.setTarget_(self)
            cell.setAction_("viewDetail:")
        # 其他列不做额外处理