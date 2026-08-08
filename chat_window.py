# chat_window.py
import json
import os
import re
import threading
import uuid
from datetime import datetime, timedelta
import requests
import AppKit
import Foundation
import objc
import pygame
import pygame.freetype
from pet import get_chinese_font, get_chinese_freetype_font
from config import ASSETS_DIR, RESOURCE_DIR, load_models, save_models, load_config
from smart_skill import SmartSkill
import time
from chat_message_stack import ChatMessageStack

# ---------- Skill 加载 ----------
def _load_skills():
    config = load_config()
    skill_configs = config.get("skills", [])
    skills = []
    for idx, scfg in enumerate(skill_configs):
        skill_type = scfg.get("type", "")
        if skill_type == "accounting":
            from accounting_skill import AccountingSkill
            skills.append(AccountingSkill(scfg, skill_index=idx))
        elif skill_type == "gold_price":
            from gold_price_skill import GoldPriceSkill
            skills.append(GoldPriceSkill(scfg, skill_index=idx))
        elif skill_type == "ppt":
            from ppt_skill import PPTskill
            skills.append(PPTskill(scfg, skill_index=idx))
        elif skill_type == "excel_report":  # ✅ 添加这一行
            from excel_report_skill import ExcelReportSkill
            skills.append(ExcelReportSkill(scfg, skill_index=idx))
    return skills

# ---------- 会话管理 ----------
def _sessions_dir(pet_system):
    return os.path.join(ASSETS_DIR, pet_system, "sessions")

def _ensure_sessions_dir(pet_system):
    d = _sessions_dir(pet_system)
    os.makedirs(d, exist_ok=True)
    return d

def _load_index(pet_system):
    path = os.path.join(_sessions_dir(pet_system), "index.json")
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if "sessions" not in data:
                    data["sessions"] = []
                if "current_session_id" not in data:
                    data["current_session_id"] = None
                return data
        except:
            pass
    return {"sessions": [], "current_session_id": None}

def _save_index(pet_system, index_data):
    path = os.path.join(_ensure_sessions_dir(pet_system), "index.json")
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(index_data, f, ensure_ascii=False, indent=2)

def _load_session(pet_system, session_id):
    path = os.path.join(_sessions_dir(pet_system), f"{session_id}.json")
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return None

def _save_session(pet_system, session):
    path = os.path.join(_ensure_sessions_dir(pet_system), f"{session['id']}.json")
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(session, f, ensure_ascii=False, indent=2)

def _delete_session_file(pet_system, session_id):
    path = os.path.join(_sessions_dir(pet_system), f"{session_id}.json")
    if os.path.exists(path):
        os.remove(path)

# ---------- 头像裁剪 ----------
def _make_circular_surface(image_path, size):
    bg = pygame.Surface((size, size), pygame.SRCALPHA)
    pygame.draw.circle(bg, (255, 255, 255, 255), (size//2, size//2), size//2)
    if image_path and os.path.exists(image_path):
        try:
            img = pygame.image.load(image_path).convert_alpha()
        except:
            img = None
    else:
        img = None
    if img is None:
        return bg
    scaled = pygame.transform.smoothscale(img, (size, size))
    mask = pygame.Surface((size, size), pygame.SRCALPHA)
    pygame.draw.circle(mask, (255, 255, 255, 255), (size//2, size//2), size//2)
    fg = scaled.copy()
    fg.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    bg.blit(fg, (0, 0))
    return bg

# ---------- 聊天窗口 ----------
class ChatWindow(AppKit.NSObject):
    def initWithPet_side_(self, pet, side):
        self = objc.super(ChatWindow, self).init()
        if self is None:
            return None
        self.pet = pet
        self.side = side
        self.pet_system = pet.system_name
        self._closed = False
        self.is_sending = False
        self.input_height = 85
        self.avatar_size = 32
        self.chat_history = []
        self.current_session_id = None
        self.current_session = None
        self.sessions = []
        self.index_data = None
        self.input_text_view = None
        self.send_btn = None
        self.info_bar = None
        self.input_bg = None
        self.chat_view = None
        self.session_popup = None
        self.pet_name_label = None
        self.session_title_label = None
        self.window = None
        self._last_w = 0
        self._last_h = 0
        self.pet_window = None
        self._local_monitor = None
        self.bubble_rects = []
        self.scroll_to_bottom = False
        self.render_start = 0
        self.RENDER_WINDOW_SIZE = 50

        ai_photo_path = os.path.join(ASSETS_DIR, self.pet_system, "photo.png")
        self.ai_avatar = _make_circular_surface(ai_photo_path, self.avatar_size)
        user_avatar_path = os.path.join(RESOURCE_DIR, "头像.png")
        self.user_avatar = _make_circular_surface(user_avatar_path, self.avatar_size)

        self._green_cg = AppKit.NSColor.greenColor().CGColor()
        self._gray_cg = AppKit.NSColor.grayColor().CGColor()

        self.index_data = _load_index(self.pet_system)
        self.sessions = self.index_data.get("sessions", [])
        current_id = self.index_data.get("current_session_id")
        if not current_id or not any(s["id"] == current_id for s in self.sessions):
            if not self.sessions:
                self._create_new_session("新会话")
                current_id = self.sessions[0]["id"]
            else:
                current_id = self.sessions[0]["id"]
        self.current_session_id = current_id
        self.current_session = _load_session(self.pet_system, self.current_session_id)
        self.chat_history = self.current_session.get("messages", []) if self.current_session else []
        for msg in self.chat_history:
            msg.pop("is_placeholder", None)

        self.skills = _load_skills()
        self.smart_skill = SmartSkill()

        from agent_dispatcher import AgentDispatcher
        self.agent_dispatcher = AgentDispatcher()

        self._build_window()
        # 初始化聊天列表
        self.chat_view.setChatHistory_(self.chat_history)
        self.chat_view.chat_window = self
        return self

    def openFile_(self, file_path):
        """使用默认程序打开文件"""
        try:
            AppKit.NSWorkspace.sharedWorkspace().openFile_(file_path)
        except Exception as e:
            print(f"打开文件失败: {e}")

    def setPetWindow_(self, pet_window):
        self.pet_window = pet_window

    def _build_window(self):
        # 根据宠物设置选择聊天窗口宽度
        size_setting = self.pet.settings.get("chat_window_size", "small")
        size_map = {"small": 520, "medium": 680, "large": 860}
        win_w = size_map.get(size_setting, 520)
        win_h = 680  # 高度保持不变

        style_mask = (AppKit.NSWindowStyleMaskTitled |
                      AppKit.NSWindowStyleMaskClosable |
                      AppKit.NSWindowStyleMaskResizable)
        rect = Foundation.NSMakeRect(0, 0, win_w, win_h)
        win = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, style_mask, AppKit.NSBackingStoreBuffered, False
        )
        win.setTitle_(self.pet.display_name)
        bubble_rgb = self.pet.bubble_color
        bg_color = AppKit.NSColor.colorWithRed_green_blue_alpha_(
            bubble_rgb[0] / 255.0, bubble_rgb[1] / 255.0, bubble_rgb[2] / 255.0, 1.0
        )
        win.setBackgroundColor_(bg_color)
        win.setLevel_(AppKit.NSFloatingWindowLevel)
        win.setCollectionBehavior_(
            AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces |
            AppKit.NSWindowCollectionBehaviorStationary
        )
        win.setHidesOnDeactivate_(False)
        win.setReleasedWhenClosed_(False)
        self.window = win
        self.window.retain()

        content = win.contentView()
        content.setWantsLayer_(True)

        info_bar_h = 60
        info_bar = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, win_h - info_bar_h, win_w, info_bar_h))
        info_bar.setWantsLayer_(True)
        info_bar.layer().setBackgroundColor_(AppKit.NSColor.colorWithWhite_alpha_(0.95, 0.8).CGColor())
        # 设置自适应宽度，顶部固定
        info_bar.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewMinYMargin)
        content.addSubview_(info_bar)
        self.info_bar = info_bar

        self.pet_name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, 35, 150, 20))
        self.pet_name_label.setBezeled_(False);
        self.pet_name_label.setDrawsBackground_(False)
        self.pet_name_label.setEditable_(False);
        self.pet_name_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        info_bar.addSubview_(self.pet_name_label)

        self.session_title_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(160, 35, 200, 20))
        self.session_title_label.setBezeled_(False);
        self.session_title_label.setDrawsBackground_(False)
        self.session_title_label.setEditable_(False);
        self.session_title_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        info_bar.addSubview_(self.session_title_label)

        row3_y = 5
        session_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, row3_y, 40, 20))
        session_label.setStringValue_("会话：");
        session_label.setBezeled_(False);
        session_label.setDrawsBackground_(False)
        session_label.setEditable_(False);
        session_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        info_bar.addSubview_(session_label)

        self.session_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(50, row3_y - 2, 130, 22))
        self.session_popup.setTarget_(self)
        self.session_popup.setAction_("switchSession:")
        info_bar.addSubview_(self.session_popup)
        self._rebuild_session_menu()

        create_btn = self._make_button("创建", 190, row3_y - 2, 60, 22)
        create_btn.setTarget_(self);
        create_btn.setAction_("createSession:")
        info_bar.addSubview_(create_btn)
        edit_btn = self._make_button("编辑", 260, row3_y - 2, 60, 22)
        edit_btn.setTarget_(self);
        edit_btn.setAction_("editSessionTitle:")
        info_bar.addSubview_(edit_btn)
        delete_btn = self._make_button("删除", 330, row3_y - 2, 60, 22)
        delete_btn.setTarget_(self);
        delete_btn.setAction_("deleteCurrentSession:")
        info_bar.addSubview_(delete_btn)

        input_bg = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, win_w, self.input_height))
        input_bg.setWantsLayer_(True)
        input_bg.layer().setBackgroundColor_(AppKit.NSColor.colorWithWhite_alpha_(0.95, 0.8).CGColor())
        # 自适应宽度，底部固定
        input_bg.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewMaxYMargin)
        content.addSubview_(input_bg)
        self.input_bg = input_bg

        shortcut_y = self.input_height - 25
        shortcut_view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(10, shortcut_y, win_w - 20, 22))
        shortcut_view.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewMaxYMargin)
        input_bg.addSubview_(shortcut_view)
        account_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 60, 22))
        account_btn.setTitle_("@记账");
        account_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        account_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        account_btn.setTarget_(self);
        account_btn.setAction_("insertAccountingTemplate:")
        shortcut_view.addSubview_(account_btn)
        gold_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(70, 0, 60, 22))
        gold_btn.setTitle_("@金价")
        gold_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        gold_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        gold_btn.setTarget_(self);
        gold_btn.setAction_("insertGoldPriceTemplate:")
        shortcut_view.addSubview_(gold_btn)
        record_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(140, 0, 70, 22))
        record_btn.setTitle_("@录入")
        record_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        record_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        record_btn.setTarget_(self);
        record_btn.setAction_("insertRecordTemplate:")
        shortcut_view.addSubview_(record_btn)

        # 输入框和发送按钮
        scroll_view = AppKit.NSScrollView.alloc().initWithFrame_(
            Foundation.NSMakeRect(10, 5, win_w - 100, self.input_height - 30))
        scroll_view.setHasVerticalScroller_(False);
        scroll_view.setBorderType_(AppKit.NSBezelBorder)
        scroll_view.setDrawsBackground_(True);
        scroll_view.setBackgroundColor_(AppKit.NSColor.whiteColor())
        scroll_view.setWantsLayer_(True)
        scroll_view.layer().setCornerRadius_(6);
        scroll_view.layer().setBorderWidth_(1)
        scroll_view.layer().setBorderColor_(AppKit.NSColor.lightGrayColor().CGColor())
        input_bg.addSubview_(scroll_view)

        self.input_text_view = AppKit.NSTextView.alloc().initWithFrame_(scroll_view.bounds())
        self.input_text_view.setRichText_(False)
        self.input_text_view.setFont_(AppKit.NSFont.systemFontOfSize_(14))
        self.input_text_view.setBackgroundColor_(AppKit.NSColor.whiteColor())
        self.input_text_view.setEditable_(True);
        self.input_text_view.setSelectable_(True)
        scroll_view.setDocumentView_(self.input_text_view)
        win.setInitialFirstResponder_(self.input_text_view)

        send_btn = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(win_w - 80, (self.input_height - 30) // 2, 70, 30))
        send_btn.setTitle_("发送");
        send_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        send_btn.setTarget_(self);
        send_btn.setAction_("sendMessage:")
        input_bg.addSubview_(send_btn)
        self.send_btn = send_btn

        # 聊天记录区域（原生表格 → 手动布局栈）
        from chat_message_stack import ChatMessageStack
        chat_view_frame = Foundation.NSMakeRect(0, self.input_height, win_w, win_h - info_bar_h - self.input_height)
        self.chat_view = ChatMessageStack.alloc().initWithFrame_(chat_view_frame)
        self.chat_view.chat_window = self
        # 设置自适应，宽度高度同时变化
        self.chat_view.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        content.addSubview_(self.chat_view)

        Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self, 'windowWillClose:', AppKit.NSWindowWillCloseNotification, win
        )

        self._update_info_label()
        self._layout_views()

        self._local_monitor = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            AppKit.NSEventMaskKeyDown,
            lambda event: self._handle_key_event(event)
        )

    def _handle_key_event(self, event):
        if self._closed or not self.window or not self.input_text_view:
            return event
        fr = self.window.firstResponder()
        if fr != self.input_text_view:
            return event
        if event.modifierFlags() & AppKit.NSEventModifierFlagCommand:
            return event
        if event.keyCode() == 36:
            if event.modifierFlags() & AppKit.NSEventModifierFlagShift:
                return event
            else:
                self.sendMessage_(None)
                return None
        return event

    def insertAccountingTemplate_(self, sender):
        template = "@记账 <日期> 支出 日常花费 <子分类> <金额> <备注>"
        if self.input_text_view:
            self.input_text_view.setString_(template)
            end = len(template)
            self.input_text_view.setSelectedRange_(Foundation.NSMakeRange(end, 0))
            self.window.makeFirstResponder_(self.input_text_view)

    def insertGoldPriceTemplate_(self, sender):
        template = "@金价"
        if self.input_text_view:
            self.input_text_view.setString_(template)
            end = len(template)
            self.input_text_view.setSelectedRange_(Foundation.NSMakeRange(end, 0))
            self.window.makeFirstResponder_(self.input_text_view)

    def insertRecordTemplate_(self, sender):
        template = "@录入 指标名称 日期 数值1 [数值2 ...]"
        if self.input_text_view:
            self.input_text_view.setString_(template)
            end = len(template)
            self.input_text_view.setSelectedRange_(Foundation.NSMakeRange(end, 0))
            self.window.makeFirstResponder_(self.input_text_view)

    def _make_button(self, title, x, y, w, h):
        btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(x, y, w, h))
        btn.setTitle_(title); btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        btn.setWantsLayer_(True); btn.layer().setCornerRadius_(6)
        return btn

    # ── 会话管理 ──
    def _rebuild_session_menu(self):
        self.session_popup.removeAllItems()
        if not self.sessions:
            self._create_new_session("新会话", switch=False)
            self.index_data = _load_index(self.pet_system)
            self.sessions = self.index_data.get("sessions", [])
        for s in self.sessions:
            self.session_popup.addItemWithTitle_(s.get("title", "无标题"))
        for idx, s in enumerate(self.sessions):
            if s["id"] == self.current_session_id:
                self.session_popup.selectItemAtIndex_(idx)
                break

    def _create_new_session(self, title="新会话", switch=True):
        new_id = uuid.uuid4().hex[:12]
        now = datetime.now().isoformat()
        session = {"id": new_id, "title": title, "created_at": now, "updated_at": now, "messages": []}
        self.sessions.append({"id": new_id, "title": title, "created_at": now, "updated_at": now, "message_count": 0})
        _save_session(self.pet_system, session)
        self.index_data["sessions"] = self.sessions
        if switch:
            self.current_session_id = new_id
            self.current_session = session
            self.chat_history = []
        self.index_data["current_session_id"] = self.current_session_id
        _save_index(self.pet_system, self.index_data)
        return new_id

    def _save_current_session(self):
        if not self.current_session_id:
            return
        clean_history = []
        for msg in self.chat_history:
            clean_msg = msg.copy()
            clean_msg.pop("is_placeholder", None)
            clean_history.append(clean_msg)
        session_data = {
            "id": self.current_session_id,
            "title": self._get_current_title(),
            "created_at": self.current_session.get("created_at", datetime.now().isoformat()) if self.current_session else datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
            "messages": clean_history
        }
        _save_session(self.pet_system, session_data)
        for s in self.sessions:
            if s["id"] == self.current_session_id:
                s["title"] = session_data["title"]
                s["updated_at"] = session_data["updated_at"]
                s["message_count"] = len(clean_history)
                break
        self.index_data["sessions"] = self.sessions
        self.index_data["current_session_id"] = self.current_session_id
        _save_index(self.pet_system, self.index_data)

    def _get_current_title(self):
        for s in self.sessions:
            if s["id"] == self.current_session_id:
                return s.get("title", "无标题")
        return "无标题"

    def switchSession_(self, sender):
        idx = self.session_popup.indexOfSelectedItem()
        if 0 <= idx < len(self.sessions):
            session_id = self.sessions[idx]["id"]
            if session_id == self.current_session_id:
                return
            self._save_current_session()
            self.current_session_id = session_id
            self.current_session = _load_session(self.pet_system, session_id)
            self.chat_history = self.current_session.get("messages", []) if self.current_session else []
            for msg in self.chat_history:
                msg.pop("is_placeholder", None)
            self.chat_view.setChatHistory_(self.chat_history)
            self._update_info_label()

    def createSession_(self, sender):
        self._save_current_session()
        new_id = self._create_new_session("新会话", switch=True)
        self.current_session = _load_session(self.pet_system, new_id)
        self.chat_history = []
        self.chat_view.setChatHistory_(self.chat_history)
        self._rebuild_session_menu()
        self._update_info_label()

    def editSessionTitle_(self, sender):
        if not self.current_session_id:
            return
        current_title = self._get_current_title()
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("编辑会话名称")
        alert.addButtonWithTitle_("确定"); alert.addButtonWithTitle_("取消")
        input_field = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 200, 24))
        input_field.setStringValue_(current_title)
        alert.setAccessoryView_(input_field)
        if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
            new_title = input_field.stringValue().strip()
            if new_title and new_title != current_title:
                for s in self.sessions:
                    if s["id"] == self.current_session_id:
                        s["title"] = new_title
                        break
                self._save_current_session()
                self._rebuild_session_menu()
                self._update_info_label()

    def deleteCurrentSession_(self, sender):
        if not self.sessions:
            return
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("确认删除会话？")
        alert.setInformativeText_(f"将删除会话“{self._get_current_title()}”，不可恢复。")
        alert.addButtonWithTitle_("删除"); alert.addButtonWithTitle_("取消")
        if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
            return
        del_id = self.current_session_id
        self.sessions = [s for s in self.sessions if s["id"] != del_id]
        _delete_session_file(self.pet_system, del_id)
        if not self.sessions:
            self._create_new_session("新会话", switch=True)
        else:
            self.current_session_id = self.sessions[0]["id"]
            self.current_session = _load_session(self.pet_system, self.sessions[0]["id"])
            self.chat_history = self.current_session.get("messages", []) if self.current_session else []
        self.chat_view.setChatHistory_(self.chat_history)
        self.index_data["sessions"] = self.sessions
        self.index_data["current_session_id"] = self.current_session_id
        _save_index(self.pet_system, self.index_data)
        self._rebuild_session_menu()
        self._update_info_label()

    def _layout_views(self):
        if not self.window or not self.window.contentView():
            return
        content_size = self.window.contentView().bounds().size
        w = content_size.width;
        h = content_size.height
        info_bar_h = 60;
        input_h = self.input_height
        self.info_bar.setFrame_(Foundation.NSMakeRect(0, h - info_bar_h, w, info_bar_h))
        self.input_bg.setFrame_(Foundation.NSMakeRect(0, 0, w, input_h))
        chat_y = input_h;
        chat_h = h - info_bar_h - input_h
        self.chat_view.setFrame_(Foundation.NSMakeRect(0, chat_y, w, max(0, chat_h)))
        send_btn_w = 70
        scroll_w = w - 10 - send_btn_w - 20
        scroll_view = self.input_text_view.enclosingScrollView()
        scroll_view.setFrame_(Foundation.NSMakeRect(10, 5, scroll_w, input_h - 30))
        self.send_btn.setFrame_(Foundation.NSMakeRect(w - send_btn_w - 10, (input_h - 30) // 2, send_btn_w, 30))

    def _check_load_more(self):
        if not self.chat_view:
            return
        if getattr(self, '_loading_more', False):
            return
        scroll_view = self.chat_view.scroll_view
        clip = scroll_view.contentView()
        bounds = clip.bounds()
        total_h = self.chat_view.total_content_height
        visible_h = clip.bounds().size.height

        near_top = (bounds.origin.y + visible_h >= total_h - 10)
        if near_top and self.chat_view.render_start > 0:
            self._loading_more = True
            # 记录视口顶部
            keep_y = bounds.origin.y
            step = max(1, self.chat_view.RENDER_WINDOW_SIZE // 3)  # 步长更小，平滑加载
            new_start = max(0, self.chat_view.render_start - step)
            self.chat_view.render_start = new_start
            self.chat_view._render_messages(keep_offset_oldest_y=keep_y)
            self._loading_more = False

    # ── 右键菜单（气泡复制） ──
    def showBubbleContextMenuEvent_(self, event):
        point = self.chat_view.table_view.convertPoint_fromView_(event.locationInWindow(), None)
        row = self.chat_view.table_view.rowAtPoint_(point)
        if row == -1:
            return
        cell = self.chat_view.table_view.viewAtColumn_row_makeIfNecessary_(0, row, False)
        if cell and cell.bubble_rects:
            content = cell.bubble_rects[0]['content']
            menu = AppKit.NSMenu.alloc().init()
            copy_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                "复制", "copyBubbleText:", ""
            )
            copy_item.setTarget_(self)
            copy_item.setRepresentedObject_(content)
            menu.addItem_(copy_item)
            AppKit.NSMenu.popUpContextMenu_withEvent_forView_(menu, event, self.chat_view)

    def copyBubbleText_(self, sender):
        text = sender.representedObject()
        pasteboard = AppKit.NSPasteboard.generalPasteboard()
        pasteboard.clearContents()
        pasteboard.setString_forType_(text, AppKit.NSPasteboardTypeString)

    # ── 消息分发 ──
    def sendMessage_(self, sender):
        if not self.input_text_view:
            return
        text = self.input_text_view.string().strip()
        if not text or self.is_sending:
            return

        session_id = self.current_session_id

        # ✅ 清空输入框（保留修复）
        def clear_input():
            if self.input_text_view:
                self.input_text_view.setString_("")
                if hasattr(self.input_text_view, 'undoManager'):
                    um = self.input_text_view.undoManager()
                    if um:
                        um.removeAllActions()
                self.input_text_view.setNeedsDisplay_(True)
                self.window.makeFirstResponder_(self.input_text_view)

        clear_input()

        # ✅ 1. 多轮活跃技能检查
        active_skill = self.agent_dispatcher.get_active_skill(session_id)
        if active_skill:
            print(f"[DEBUG] 发现活跃技能: {active_skill.__class__.__name__}")
            start_time = time.time()
            try:
                success, reply, data = active_skill.execute(text, self)
            except Exception as e:
                success = False
                reply = f"技能执行异常：{str(e)}"
            duration_ms = (time.time() - start_time) * 1000

            if reply:
                self.chat_history.append({
                    "role": "assistant",
                    "content": reply,
                    "agent_name": getattr(active_skill, 'display_name', 'PPT'),
                    "status": "completed" if success else "failed"
                })
                self.chat_view.setChatHistory_(self.chat_history)

            # 记录审计日志
            skill_name = getattr(active_skill, 'display_name', active_skill.__class__.__name__)
            dispatch_info = {
                "method": "multi_turn_skill",
                "keyword": getattr(active_skill, 'trigger', '@unknown'),
                "skill_name": skill_name
            }
            agent_info = {
                "id": skill_name,
                "name": skill_name,
                "model": "local"
            }
            tool_call = {
                "tool_name": skill_name,
                "call_time": datetime.now().isoformat(timespec="milliseconds"),
                "parameters": {"user_text": text},
                "raw_response": reply if success else None,
                "success": success,
                "error": None if success else reply,
                "duration_ms": duration_ms
            }
            self.agent_dispatcher.audit.create_log_entry(
                session_id=session_id,
                user_input=text,
                dispatch_info=dispatch_info,
                agent_info=agent_info,
                tool_calls=[tool_call],
                output_content=reply,
                output_type="text",
                total_duration_ms=duration_ms,
                status="success" if success else "failed",
                error_detail=reply if not success else None
            )

            if not hasattr(active_skill, '_sessions') or session_id not in active_skill._sessions:
                self.agent_dispatcher.clear_active_skill(session_id)
            self.is_sending = False
            return
        else:
            print(f"[DEBUG] 没有活跃技能")

        # ✅ 2. PPT 技能特殊处理
        ppt_skill = None
        for skill in self.skills:
            if skill.enabled and skill.can_handle(text):
                if skill.__class__.__name__ == 'PPTskill':
                    ppt_skill = skill
                    break
        if ppt_skill:
            self.chat_history.append({"role": "user", "content": text})
            self.chat_view.setChatHistory_(self.chat_history)

            start_time = time.time()
            error_detail = None
            try:
                success, reply, data = ppt_skill.execute(text, self)
                if not success:
                    error_detail = reply
            except Exception as e:
                import traceback
                success = False
                error_detail = traceback.format_exc()
                reply = f"PPT 技能异常：{str(e)}"
            duration_ms = (time.time() - start_time) * 1000

            if reply:
                self.chat_history.append({
                    "role": "assistant",
                    "content": reply,
                    "agent_name": "PPT",
                    "status": "completed" if success else "failed"
                })
                self.chat_view.setChatHistory_(self.chat_history)

            # 记录审计日志
            dispatch_info = {
                "method": "ppt_skill_command",
                "keyword": "@ppt",
                "skill_name": "PPT"
            }
            agent_info = {
                "id": "ppt_skill",
                "name": "PPT技能",
                "model": "local"
            }
            tool_call = {
                "tool_name": "PPT",
                "call_time": datetime.now().isoformat(timespec="milliseconds"),
                "parameters": {"user_text": text},
                "raw_response": data if success else None,
                "success": success,
                "error": None if success else reply,
                "duration_ms": duration_ms
            }
            self.agent_dispatcher.audit.create_log_entry(
                session_id=session_id,
                user_input=text,
                dispatch_info=dispatch_info,
                agent_info=agent_info,
                tool_calls=[tool_call],
                output_content=reply,
                output_type="text",
                total_duration_ms=duration_ms,
                status="success" if success else "failed",
                error_detail=error_detail
            )

            if hasattr(ppt_skill, '_sessions') and session_id in ppt_skill._sessions:
                self.agent_dispatcher.register_active_skill(session_id, ppt_skill)
            self.is_sending = False
            self._save_current_session()
            return

        # ✅ 3. 普通技能检查
        for skill in self.skills:
            if skill.enabled and skill.can_handle(text):
                self.chat_history.append({"role": "user", "content": text})
                self.chat_view.setChatHistory_(self.chat_history)
                threading.Thread(target=self._execute_skill_async, args=(skill, text), daemon=True).start()
                return

        # ✅ 4. 智能技能检查
        if hasattr(self, 'smart_skill') and self.smart_skill:
            asset_keywords = ["录入", "打开看板", "看板", "记录数据"]
            if any(kw in text for kw in asset_keywords):
                self.chat_history.append({"role": "user", "content": text})
                self.chat_view.setChatHistory_(self.chat_history)
                self.is_sending = True
                threading.Thread(target=self._execute_smart_async, args=(text,), daemon=True).start()
                return

        # ✅ 5. Agent 调度（包含闲聊 Agent）
        agent = self.agent_dispatcher.find_agent_by_keyword(text)
        dispatch_method = "keyword"
        dispatch_keyword = None
        if agent is not None:
            dispatch_keyword = next((kw for kw in agent.get("trigger_keywords", []) if kw in text), None)
        else:
            agent_id = self.agent_dispatcher.identify_agent_by_ai(text)
            if agent_id:
                dispatch_method = "ai_intent"
                agent = self.agent_dispatcher.get_agent_by_id(agent_id)
        if agent is None:
            agent = self.agent_dispatcher.get_agent_by_id("chat")
            dispatch_method = "fallback"
        if agent is None:
            self._append_reply("所有助手都去睡觉了喵...")
            return

        dispatch_info = {
            "method": dispatch_method,
            "keyword": dispatch_keyword,
            "selected_agent": agent["id"]
        }

        # 先检查工具调用
        tool_success, tool_reply, tool_data, tool_call = self._execute_agent_tool(agent, text)
        if tool_success or tool_reply is not None:
            reply = tool_reply
            self.chat_history.append({"role": "user", "content": text})
            self.chat_history.append(
                {"role": "assistant", "content": reply, "agent_name": agent['name'], "status": "completed"})
            self.chat_view.setChatHistory_(self.chat_history)

            error_detail = None if tool_success else reply
            self.agent_dispatcher.audit.create_log_entry(
                session_id=self.current_session_id,
                user_input=text,
                dispatch_info=dispatch_info,
                agent_info={
                    "id": agent["id"],
                    "name": agent["name"],
                    "model": agent.get("model", "default")
                },
                tool_calls=[tool_call] if tool_call else [],
                output_content=reply,
                output_type="text",
                total_duration_ms=tool_call["duration_ms"] if tool_call else 0,
                status="success" if tool_success else "failed",
                error_detail=error_detail
            )

            self.is_sending = False
            self._save_current_session()
            return

        # ✅ 6. 普通对话（闲聊 Agent）- 审计日志由 call_agent 内部记录
        status_msg = ""
        self.chat_history.append({"role": "user", "content": text})
        placeholder_index = len(self.chat_history)
        self.chat_history.append({
            "role": "assistant",
            "content": status_msg,
            "is_placeholder": True,
            "agent_name": agent['name'],
            "status": "processing"
        })
        self.chat_view.setChatHistory_(self.chat_history)
        self.is_sending = True
        # 在 call_agent 调用前添加
        print(f"[DEBUG sendMessage_] 即将调用 call_agent，dispatch_info={dispatch_info}, session_id={self.current_session_id}")

        threading.Thread(
            target=self.agent_dispatcher.call_agent,
            args=(agent, text, self, placeholder_index, self.current_session_id, dispatch_info),
            daemon=True
        ).start()

    def _execute_skill_async(self, skill, text):
        start_time = time.time()
        tool_call = None
        success = False
        reply = ""
        error_detail = None
        display_name = getattr(skill, 'display_name', None) or skill.__class__.__name__
        session_id = self.current_session_id
        try:
            success, reply, data = skill.execute(text, self)
            if success and data and hasattr(skill, 'write_records'):
                write_ok, write_err = skill.write_records(data)
                if not write_ok:
                    reply = write_err
                    success = False
                    error_detail = write_err
            duration_ms = (time.time() - start_time) * 1000
            tool_call = {
                "tool_name": display_name,
                "call_time": datetime.now().isoformat(timespec="milliseconds"),
                "parameters": {"user_text": text},
                "raw_response": data if success else None,
                "success": success,
                "error": None if success else reply,
                "duration_ms": duration_ms
            }
        except Exception as e:
            import traceback
            error_detail = traceback.format_exc()
            reply = f"技能执行异常：{str(e)}"
            success = False
            duration_ms = (time.time() - start_time) * 1000
            tool_call = {
                "tool_name": display_name,
                "call_time": datetime.now().isoformat(timespec="milliseconds"),
                "parameters": {"user_text": text},
                "raw_response": None,
                "success": False,
                "error": f"{str(e)}\n{error_detail[:300]}",
                "duration_ms": duration_ms
            }

        # 如果失败但 error_detail 为空，用 reply 补充
        if not success and not error_detail:
            error_detail = reply

        audit_data = {
            "user_input": text,
            "skill_name": display_name,
            "success": success,
            "tool_call": tool_call,
            "dispatch_method": "skill_command",
            "keyword": skill.trigger if hasattr(skill, 'trigger') else display_name,
            "error_detail": error_detail
        }
        import json
        payload = json.dumps({"reply": reply, "audit": audit_data})
        self.performSelectorOnMainThread_withObject_waitUntilDone_(
            'onSkillResultJson:', payload, False
        )

    def _execute_agent_tool(self, agent, text):
        # 获取该 Agent 允许的工具列表
        allowed_tools = agent.get("tools", [])
        if not allowed_tools:
            return False, None, None, None

        for tool_id in allowed_tools:
            for skill in self.skills:
                if hasattr(skill, 'config') and skill.config.get("type") == tool_id:
                    start = time.time()
                    display_name = getattr(skill, 'display_name', tool_id)
                    try:
                        success, reply, data = skill.execute(text, self)
                        if success and data and hasattr(skill, 'write_records'):
                            write_ok, write_err = skill.write_records(data)
                            if not write_ok:
                                reply = write_err
                                success = False
                        duration = (time.time() - start) * 1000
                        tool_call = {
                            "tool_name": display_name,
                            "call_time": datetime.now().isoformat(timespec="milliseconds"),
                            "parameters": {"user_text": text},
                            "raw_response": data,
                            "success": success,
                            "error": None if success else reply,
                            "duration_ms": duration
                        }
                        return success, reply, data, tool_call
                    except Exception as e:
                        duration = (time.time() - start) * 1000
                        tool_call = {
                            "tool_name": display_name,
                            "call_time": datetime.now().isoformat(timespec="milliseconds"),
                            "parameters": {"user_text": text},
                            "raw_response": None,
                            "success": False,
                            "error": str(e),
                            "duration_ms": duration
                        }
                        return False, f"工具执行异常：{str(e)}", None, tool_call
        return False, None, None, None

    def _execute_smart_async(self, text):
        start_time = time.time()
        success = False
        reply = ""
        tool_call = None
        # 默认名称
        display_name = "智能录入"
        try:
            config = load_config()
            assets = config.get("assets", [])
            for asset in assets:
                asset_name = asset.get("name", "")
                if asset_name and asset_name in text:
                    display_name = f"智能录入-{asset_name}"
                    break
        except:
            pass

        try:
            success, reply, _ = self.smart_skill.process(text, self)
            duration_ms = (time.time() - start_time) * 1000
            tool_call = {
                "tool_name": display_name,
                "call_time": datetime.now().isoformat(timespec="milliseconds"),
                "parameters": {"user_text": text},
                "raw_response": reply,
                "success": success,
                "error": None if success else reply,
                "duration_ms": duration_ms
            }
        except Exception as e:
            reply = f"智能解析异常：{str(e)}"
            duration_ms = (time.time() - start_time) * 1000
            tool_call = {
                "tool_name": display_name,
                "call_time": datetime.now().isoformat(timespec="milliseconds"),
                "parameters": {"user_text": text},
                "raw_response": None,
                "success": False,
                "error": str(e),
                "duration_ms": duration_ms
            }

        audit_data = {
            "user_input": text,
            "skill_name": display_name,
            "success": success,
            "tool_call": tool_call,
            "dispatch_method": "smart_skill",
            "keyword": "@录入"
        }
        import json
        payload = json.dumps({"reply": reply, "audit": audit_data})
        self.performSelectorOnMainThread_withObject_waitUntilDone_(
            'onSkillResultJson:', payload, False
        )

    def on_agent_reply(self, reply):
        self.chat_history.append({"role": "assistant", "content": reply})
        self.chat_view.setChatHistory_(self.chat_history)
        self._save_current_session()
        self.is_sending = False

    def onAgentReplyReplace_(self, info):
        reply = info["reply"]
        idx = info["index"]
        if 0 <= idx < len(self.chat_history):
            self.chat_history[idx]["content"] = reply
            self.chat_history[idx].pop("is_placeholder", None)
            self.chat_history[idx]["status"] = "completed"
        else:
            self.chat_history.append({"role": "assistant", "content": reply,
                                      "agent_name": "助手", "status": "completed"})
        self.chat_view.setChatHistory_(self.chat_history)
        self._save_current_session()
        self.is_sending = False

    def onSkillResultJson_(self, json_str):
        import json
        data = json.loads(json_str)
        reply = data.get("reply", "")
        audit_info = data.get("audit", {})
        skill_name = audit_info.get("skill_name", "本地工具")

        error_detail = audit_info.get("error_detail")
        success = audit_info.get("success", False)

        # 如果技能执行失败但 error_detail 为空，用 reply 补充
        if not success and not error_detail:
            error_detail = reply

        self.chat_history.append({
            "role": "assistant",
            "content": reply,
            "agent_name": skill_name,
            "status": "completed"
        })
        self.chat_view.setChatHistory_(self.chat_history)
        self._save_current_session()
        self.is_sending = False

        dispatch_info = {
            "method": audit_info.get("dispatch_method", "skill"),
            "keyword": audit_info.get("keyword", ""),
            "selected_agent": skill_name
        }
        agent_info = {
            "id": skill_name,
            "name": skill_name,
            "model": "local"
        }
        tool_calls = []
        if audit_info.get("tool_call"):
            tool_calls.append(audit_info["tool_call"])

        status = "success" if success else "failed"

        # ✅ 关键修复：传递 error_detail 参数
        self.agent_dispatcher.audit.create_log_entry(
            session_id=self.current_session_id,
            user_input=audit_info.get("user_input", ""),
            dispatch_info=dispatch_info,
            agent_info=agent_info,
            tool_calls=tool_calls,
            output_content=reply,
            output_type="text",
            total_duration_ms=audit_info.get("tool_call", {}).get("duration_ms", 0),
            status=status,
            error_detail=error_detail
        )

    def _request_ai_raw(self, messages, max_tokens=300, model_name=None):
        models = load_models()
        enabled_models = [m for m in models if m.get("enabled", False)]
        if not enabled_models:
            return "ERROR: 未配置可用模型"
        model = None
        if model_name:
            for m in enabled_models:
                if m.get("name") == model_name:
                    model = m
                    break
        if not model:
            model = enabled_models[0]
        api_url = model["api_url"]
        api_key = model["api_key"]
        model_id = model.get("model_id", "")
        if not model_id:
            if "deepseek" in api_url.lower():
                model_id = "deepseek-chat"
            elif "openai" in api_url.lower():
                model_id = "gpt-3.5-turbo"

        # ✅ 移除了硬编码保底 500，完全信任调用方传入的 max_tokens

        print(f"[_request_ai_raw] 请求 URL: {api_url}, 模型: {model_id}, max_tokens: {max_tokens}")
        print(f"[_request_ai_raw] 消息数量: {len(messages)}, 首条角色: {messages[0]['role'] if messages else '无'}")

        try:
            resp = requests.post(
                api_url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"model": model_id, "messages": messages, "max_tokens": max_tokens, "temperature": 0.1},
                timeout=60
            )

            print(f"[_request_ai_raw] HTTP 状态码: {resp.status_code}")

            if resp.status_code != 200:
                error_detail = ""
                try:
                    error_json = resp.json()
                    if "error" in error_json:
                        error_detail = f", 错误详情: {json.dumps(error_json['error'], ensure_ascii=False)}"
                    else:
                        error_detail = f", 响应体: {resp.text[:500]}"
                except:
                    error_detail = f", 响应体: {resp.text[:500]}"
                return f"ERROR: API 状态码 {resp.status_code}{error_detail}"

            data = resp.json()
            if "choices" not in data or not data["choices"]:
                return f"ERROR: API 响应缺少 choices 字段，完整响应: {json.dumps(data, ensure_ascii=False)[:500]}"

            content = data['choices'][0]['message']['content'].strip()
            if not content:
                return f"ERROR: API 返回了空内容，完整响应: {json.dumps(data, ensure_ascii=False)[:300]}"

            print(f"[_request_ai_raw] 响应内容长度: {len(content)} 字符")
            return content
        except requests.exceptions.Timeout:
            return "ERROR: 请求超时（60秒），请稍后重试"
        except requests.exceptions.ConnectionError as e:
            return f"ERROR: 网络连接失败: {str(e)}"
        except Exception as e:
            return f"ERROR: {str(e)}"

    def _request_api(self, user_text, model_name=None):
        ERROR_REASONS = {400:"格式错误",401:"认证失败",402:"余额不足",422:"参数错误",429:"请求速率达到上限",500:"服务器故障",503:"服务器繁忙"}
        models = load_models()
        enabled_models = [m for m in models if m.get("enabled", False)]
        if not enabled_models:
            self._append_reply("未配置使用中的模型"); return
        model = None
        if model_name:
            for m in enabled_models:
                if m.get("name") == model_name:
                    model = m
                    break
        if not model:
            model = enabled_models[0]
        api_url = model["api_url"]
        api_key = model["api_key"]
        max_tokens = model.get("max_reply_tokens", 30)
        model_id = model.get("model_id", "")
        if not model_id:
            if "deepseek" in api_url.lower(): model_id = "deepseek-chat"
            elif "openai" in api_url.lower(): model_id = "gpt-3.5-turbo"
            else: model_id = "default"
        if "v4" in model_id.lower(): max_tokens = max(max_tokens, 150)
        messages = [{"role": m["role"], "content": m["content"]} for m in self.chat_history[-6:]]
        system_msg = {"role":"system","content":f"你是{self.pet.display_name}，回答简洁，不超过{max_tokens}字。"}
        messages.insert(0, system_msg)
        try:
            resp = requests.post(api_url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"model": model_id, "messages": messages, "max_tokens": max_tokens, "temperature": 0.7},
                timeout=60)
            if resp.status_code == 200:
                data = resp.json(); reply = data['choices'][0]['message']['content'].strip()
            else:
                reason = ERROR_REASONS.get(resp.status_code)
                reply = f"API 错误 {resp.status_code}（{reason}）" if reason else f"API 错误：{resp.status_code}"
        except Exception as e:
            reply = f"网络错误：{str(e)}"
        self._append_reply(reply)

    def _append_reply(self, reply):
        self.chat_history.append({"role": "assistant", "content": reply})
        self.chat_view.setChatHistory_(self.chat_history)
        self._save_current_session()
        self.is_sending = False

    def _update_info_label(self):
        if not self.pet_name_label: return
        self.pet_name_label.setStringValue_(self.pet.display_name)
        self.session_title_label.setStringValue_(self._get_current_title())

    def updatePositionWithPetFrame_side_(self, pet_frame, side):
        screen = AppKit.NSScreen.mainScreen();
        visible = screen.visibleFrame()
        win_size = self.window.frame().size  # 使用窗口实际大小
        win_w, win_h = win_size.width, win_size.height
        if side == "right":
            chat_x = pet_frame.origin.x + pet_frame.size.width + 10
        else:
            chat_x = pet_frame.origin.x - win_w - 10
        chat_x = max(visible.origin.x, min(chat_x, visible.origin.x + visible.size.width - win_w))
        pet_center_y = pet_frame.origin.y + pet_frame.size.height / 2
        chat_y = max(visible.origin.y, min(pet_center_y - win_h / 2, visible.origin.y + visible.size.height - win_h))
        self.window.setFrame_display_animate_(Foundation.NSMakeRect(chat_x, chat_y, win_w, win_h), True, False)
        self.side = side;
        self.window.makeKeyAndOrderFront_(None)
        self.window.makeFirstResponder_(self.input_text_view)

    def close(self):
        if self._local_monitor:
            AppKit.NSEvent.removeMonitor_(self._local_monitor);
            self._local_monitor = None
        if self.window:
            Foundation.NSNotificationCenter.defaultCenter().removeObserver_name_object_(
                self, AppKit.NSWindowWillCloseNotification, self.window
            )
        self._save_current_session()
        self._closed = True
        if self.window:
            self.window = None
        # ✅ 恢复宠物窗口的关键窗口能力，使其可以正常接收鼠标事件
        if self.pet_window:
            self.pet_window.setCanBecomeKeyWindow_(True)
            self.pet_window = None

    def windowWillClose_(self, notification):
        self.close()