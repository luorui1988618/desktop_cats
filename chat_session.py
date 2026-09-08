# chat_session.py
# 宠物聊天页面 WKWebView 版 —— 会话控制器（替代 ChatWindow 的原生 UI 角色）。
#
# 背景：chat_window.ChatWindow 是「业务调度 + 原生视图」耦合实现。本文件将业务调度
#       （会话 IO / 技能·Agent 分发 / 审计 / 图片压缩）原样移植，视图调用全部收敛为
#       evaluateJavaScript 推送，页面渲染交给 web_ui/chat.html（左侧会话栏布局）。
# 入口：pet_view 双击宠物聊天 → 优先 Web（本类 + web_pages.chat），异常回退原生 ChatWindow。
# 兼容：技能与 agent_dispatcher 仍把本对象当作 chat_window 使用（.agent_dispatcher /
#       .openFile_ / onAgentReplyReplace_ 等 selector 同名保留），因此技能与调度器零改动。
#
# 线程模型（与原生一致）：
#   - WKWebView evaluateJavaScript 必须在主线程；
#   - 流式回调来自后台线程 → performSelectorOnMainThread 切主线程（onAgentStreamToken_ 等）；
#   - 桥接 handle_action（选图/粘贴/发送）均在主线程。
import json
import AppKit


# 聊天页面 WKWebView 端使用的真实「用法」来源 —— 直接读 entry.usage（用户在
# chat_shortcuts 编辑弹层填的值），其次 config 中 skill / agent 的 usage 字段首行
# （由用户或开发者配置的真实示例），不再在前端/此处拍脑门派生占位。
def _command_usage_for(entry, cfg):
    """根据 chat_shortcut entry 解析该命令在聊天窗口 chip 上要展示的「用法」字符串。

    优先级:
      1) entry.usage                    —— 用户在「聊天快捷入口」编辑器里写的用法
                                           (覆盖一切派生,允许个性化定制)
      2) skill.accounting_skill         → cfg.skills[].type=='accounting'   .usage
         skill.gold_price_skill         → cfg.skills[].type=='gold_price'   .usage
         skill.ppt_skill                → cfg.skills[].type=='ppt'          .usage
         skill.excel_report_skill       → cfg.skills[].type=='excel_report' .usage
         agent_tool.<id>                → cfg.agents[].id==<id>             .usage

    字段约定: usage 多行字符串 —— 首行为「用法格式」,其后行是「示例/说明」。
    chip 仅展示首行;如未配置则回退 "<...>"。

    拼接规则: 首行若已以 trigger 开头(常见 agent 自我描述),chip 直接显示首行;
            否则拼成 "<trigger> <首行>"(skill 用法常常省略前缀)。
    """
    # 1) 用户在入口编辑器里手填的用法(优先级最高)
    entry_usage = (entry.get("usage") or "").strip()
    if entry_usage:
        first_line = entry_usage.split("\n", 1)[0].strip() or "<...>"
    else:
        # 2) 从 skill / agent 的 .usage 字段派生
        target_type = entry.get("target_type", "")
        target_id = entry.get("target_id", "") or ""
        usage_full = ""
        if target_type == "skill":
            try:
                from chat_shortcuts import ID_TO_SKILL_TYPE
                st = ID_TO_SKILL_TYPE.get(target_id)
            except Exception:
                st = None
            if st:
                for s in cfg.get("skills", []) or []:
                    if s.get("type") == st:
                        usage_full = s.get("usage") or ""
                        break
        elif target_type == "agent_tool" and target_id:
            for a in cfg.get("agents", []) or []:
                if a.get("id") == target_id:
                    usage_full = a.get("usage") or ""
                    break
        first_line = (usage_full.split("\n", 1)[0].strip()
                      if usage_full else "")
        if not first_line:
            first_line = "<...>"

    trig = (entry.get("trigger") or "").strip()
    if not trig:
        return first_line
    # 真实首行以 trigger 开头(agent 自描述常见) → 直接用首行,避免双 trigger
    if first_line.startswith(trig):
        return first_line
    return f"{trig} {first_line}"
import os
import re
import io
import shutil
import uuid
import time
import threading
from datetime import datetime

import AppKit
import Foundation
import objc

from config import ASSETS_DIR, RESOURCE_DIR, load_config, save_config, get_show_reasoning, set_show_reasoning, get_show_tool_calls, set_show_tool_calls, get_chat_render_window
from smart_skill import SmartSkill

# V11 记忆系统批次②：会话蒸馏（轮次 / 会话结束 → 画像候选 + 纪要）。
# 模块不依赖 AppKit；本文件只在保存/切换等触发点调用其非阻塞入口。
import memory_distill

# V11 记忆系统批次③：技能经验蒸馏（导入即向 audit_logger 注册审计后钩子——
# 技能 / API 工具成功调用 → 后台蒸馏经验候选 → 全局 assets/shared/experience.json）。
import experience_distill

# V11 项目域批次②：项目记录（L2）蒸馏 + 候选载体。
# project_distill 零 AppKit，只在保存/切换等触发点调用其非阻塞入口；
# project_store 提供候选读写与归档（写项目 notes_file）。
import project_store
import project_distill

# ---------- 会话文件 IO ----------
# 原与原生 PyObjC 聊天窗口同置于 chat_window.py；原生窗口下线后抽出为独立
# chat_store.py（零 AppKit 依赖），Web 链路直接复用，数据格式不变。
from chat_store import (
    _load_index, _save_index, _load_session, _save_session, _delete_session_file,
    _TOOL_COMMANDS_FALLBACK,
)


def _format_bytes(n):
    """人类可读字节数（与原生 format_bytes 一致）。"""
    try:
        n = int(n or 0)
    except (TypeError, ValueError):
        n = 0
    if n < 0:
        return "?"
    if n < 1024:
        return "%d B" % n
    if n < 1024 * 1024:
        return "%.1f KB" % (n / 1024.0)
    return "%.2f MB" % (n / 1024.0 / 1024.0)


def _img_to_data_url(path, max_dim=320, quality=80, fmt="JPEG"):
    """读图 → 缩放 → base64 dataURL。用于消息缩略图 / 头像 / 大图。
    失败返回 None（不抛错，前端自行占位）。"""
    if not path or not os.path.isfile(path):
        return None
    try:
        from PIL import Image as PILImage
        im = PILImage.open(path)
        im.load()
    except Exception:
        return None
    try:
        w, h = im.size
        if w <= 0 or h <= 0:
            return None
        scale = max_dim / float(max(w, h))
        if scale < 1.0:
            nw = max(1, int(round(w * scale)))
            nh = max(1, int(round(h * scale)))
            im = im.resize((nw, nh), PILImage.LANCZOS)
        if fmt == "PNG" or im.mode in ("RGBA", "LA", "P"):
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            mime = "image/png"
        else:
            if im.mode != "RGB":
                im = im.convert("RGB")
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=quality, optimize=True)
            mime = "image/jpeg"
        import base64
        return "data:%s;base64,%s" % (mime, base64.b64encode(buf.getvalue()).decode("ascii"))
    except Exception:
        return None


def _chat_render_window():
    """聊天记录渲染窗口配置 —— 委托 config.get_chat_render_window()（唯一真源）。

    返回值 (initial, step)：initial = 打开/切换会话初始渲染条数；
    step = load_earlier 滚动到顶的补全步长。解析逻辑（缺省回落/钳制）在
    config.py，与全局设置页「聊天窗口设置」共用，避免双实现漂移。
    """
    return get_chat_render_window()


def _load_skills():
    """加载本地技能实例（与 chat_window._load_skills 同源）。"""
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
        elif skill_type == "excel_report":
            from excel_report_skill import ExcelReportSkill
            skills.append(ExcelReportSkill(scfg, skill_index=idx))
    return skills


class ChatSession(AppKit.NSObject):
    """聊天 Web 会话：业务层（同原生 ChatWindow），UI 通过 window（WebPageWindow）推送。"""

    def initWithPet_side_(self, pet, side):
        self = objc.super(ChatSession, self).init()
        if self is None:
            return None
        self.pet = pet
        self.side = side
        self.pet_system = pet.system_name
        self.pet_window = None
        self.window = None            # WebPageWindow（bind_window 时注入）
        self._closed = False
        self._ready = False           # JS 侧就绪（收到 ready 消息后置 True）
        self.is_sending = False
        self.chat_history = []
        self.current_session_id = None
        self.current_session = None
        self.sessions = []
        self.index_data = None
        self.pending_images = []      # 待发图片（压缩后 jpg 的元信息）
        self._pending_seq = 0         # 待发图 idx（前端移除用）
        self._thumb_cache = {}        # path -> dataURL 缩略图（避免反复重算）
        self._stream_last_push = 0.0  # 流式推送节流
        self._loaded_min_i = 0        # 消息已下发窗口的最小编号（load_earlier 用）
        self._loading_earlier = False
        # V11 项目域批次①：项目条目（config.projects）的内存缓存；写时落盘后失效。
        self._projects_cache = None
        # V11 项目域批次②：项目记录蒸馏完成回调（弱引用注册，防模块级钩子持有 self 造成泄漏）
        self._register_project_distill_hook()

        # 头像 dataURL（缺图返回 None，前端占位）
        photo = os.path.join(ASSETS_DIR, self.pet_system, "photo.png")
        self.ai_avatar_url = _img_to_data_url(photo, max_dim=96, fmt="PNG")
        ua = os.path.join(RESOURCE_DIR, "头像.png")
        self.user_avatar_url = _img_to_data_url(ua, max_dim=96, fmt="PNG")

        # 会话初始化（与原生 ChatWindow.initWithPet_side_ 同逻辑）
        self.index_data = _load_index(self.pet_system)
        self.sessions = self.index_data.get("sessions", [])
        current_id = self.index_data.get("current_session_id")
        if not current_id or not any(s["id"] == current_id for s in self.sessions):
            if not self.sessions:
                self._create_new_session("新会话", switch=False)
            current_id = self.sessions[0]["id"] if self.sessions else None
        self.current_session_id = current_id
        self.current_session = _load_session(self.pet_system, self.current_session_id) \
            if current_id else None
        self.chat_history = self.current_session.get("messages", []) if self.current_session else []
        for msg in self.chat_history:
            msg.pop("is_placeholder", None)

        self.skills = _load_skills()
        self.smart_skill = SmartSkill()
        from agent_dispatcher import AgentDispatcher
        self.agent_dispatcher = AgentDispatcher()
        self._cleanup_orphan_pending()
        return self

    # ================== 窗口绑定 / 生命周期 ==================
    def setPetWindow_(self, pet_window):
        """宠物窗口引用：关闭聊天时恢复其 canBecomeKeyWindow（与原生语义一致）。"""
        self.pet_window = pet_window

    @objc.python_method
    def bind_window(self, win):
        """窗口创建完成后绑定；注册窗口关闭通知（保存会话 + 清理）。"""
        self.window = win
        if win is not None:
            try:
                win.setTitle_(self.pet.display_name)
            except Exception:
                pass
            Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
                self, 'onChatWindowClose:', AppKit.NSWindowWillCloseNotification, win)
            # 聊天快捷入口 / API 工具命令变更 → 刷新命令条
            Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
                self, 'onShortcutsChanged:', 'ChatShortcutsDidChange', None)
            Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
                self, 'onToolCommandsChanged:', 'ApiToolsConfigDidChange', None)

    def onChatWindowClose_(self, notification):
        self.close()

    def onShortcutsChanged_(self, notification):
        self._push_commands()

    def onToolCommandsChanged_(self, notification):
        self._push_commands()

    def close(self):
        """窗口关闭：保存当前会话、清理观察者、复位状态（与原生 close 语义一致）。"""
        try:
            self._save_current_session()
        except Exception:
            pass
        self._maybe_end_distill()
        try:
            self._clear_pending_images(delete_files=False)
        except Exception:
            pass
        try:
            Foundation.NSNotificationCenter.defaultCenter().removeObserver_(self)
        except Exception:
            pass
        # V11 项目域批次②：注销项目蒸馏完成钩子（PyObjC 不支持弱引用，必须显式注销）
        try:
            hook = getattr(self, "_proj_done_hook", None)
            if hook is not None:
                project_distill.unregister_done_hook(hook)
                self._proj_done_hook = None
        except Exception:
            pass
        self._closed = True
        win = self.window
        self.window = None
        if self.pet_window is not None:
            try:
                self.pet_window.setCanBecomeKeyWindow_(True)
            except Exception:
                pass
            self.pet_window = None
        if win is not None:
            try:
                win.orderOut_(None)
            except Exception:
                pass

    @objc.python_method
    def tick(self):
        """pet_view 每帧驱动调用（与原生 ChatWindow 同形接口）。

        Web 版无原生渲染队列：流式推送由 performSelectorOnMainThread_ 回调 +
        40ms 节流（_stream_render）自管理，此处为空实现，仅保证 pet_view
        的 `self.chat_window.tick()` 调用链一致、不抛异常。
        """

    # ================== 数据加载（页面 load_data 注入） ==================
    @objc.python_method
    def load_data(self):
        """组装 window.__PAGE_DATA__：初始会话列表 + 最近窗口消息 + 命令条 + 头像。"""
        sessions_view = []
        # V11 项目域：全局列表只列普通会话（归属项目会话在项目工作台中栏）
        for s in self.sessions:
            if s.get("project"):
                continue
            sessions_view.append({
                "id": s.get("id"),
                "title": s.get("title", "无标题"),
                "updated_at": s.get("updated_at", ""),
                "message_count": s.get("message_count", 0),
            })
        # 初始下发最近 initial 条（config.chat_render_window.initial，默认 40；
        # 与原生 RENDER_WINDOW 一致的精神；更多由 load_earlier 补齐）
        _win_initial, _ = _chat_render_window()
        total = len(self.chat_history)
        start = max(0, total - _win_initial)
        self._loaded_min_i = start
        msgs = self._view_messages(self.chat_history[start:total], base_i=start)
        return {
            "pet": {
                "name": self.pet.display_name,
                "avatar": self.ai_avatar_url,
                "userAvatar": self.user_avatar_url,
                "bubble": list(self.pet.bubble_color or (255, 204, 204)),
            },
            "showReasoning": bool(get_show_reasoning()),
            "showToolCalls": bool(get_show_tool_calls()),
            "maxImages": self._max_images(),
            "sessions": sessions_view,
            "current": self.current_session_id,
            "title": self._get_current_title(),
            "messages": msgs,
            "commands": self._commands(),
            # V11 项目域批次②：初始即带项目列表 + 当前会话归属（刷新后自动展开中栏）
            "projects": [self._project_view(p) for p in self._get_projects()],
            "currentProject": self._current_project_key(),
        }

    @objc.python_method
    def _commands(self):
        """快捷命令条：chat_shortcuts 单一数据源，按 target_type 分组。

        每项多带一个 `usage` 字段 —— 由 skill/agent 在 config 中配置的
        真实 `usage` 字段首行(用法格式;其后是示例/说明)。前端 chip 直接展示。
        """
        api, skill = [], []
        try:
            from chat_shortcuts import get_chat_shortcuts
            cs = [e for e in get_chat_shortcuts() if e.get("enabled", True)]
        except Exception:
            cs = []
        try:
            cfg = load_config()
        except Exception:
            cfg = {}
        for e in cs:
            trig = e.get("trigger", "")
            label = e.get("label") or trig
            usage = _command_usage_for(e, cfg)
            item = {"trigger": trig, "label": label, "usage": usage}
            (api if e.get("target_type") == "agent_tool" else skill).append(item)
        return {"api": api, "skill": skill}

    @objc.python_method
    def _view_messages(self, msgs, base_i=0):
        """把原始 chat_history 切片转成视图消息（图片 path → 缩略 dataURL）。"""
        out = []
        for off, msg in enumerate(msgs):
            v = {
                "i": base_i + off,
                "role": msg.get("role", "assistant"),
                "content": msg.get("content", "") or "",
                "agent_name": msg.get("agent_name", ""),
                "status": msg.get("status", ""),
                "reasoning": msg.get("reasoning", "") or "",
                "reasoning_expanded": bool(msg.get("reasoning_expanded", True)),
                "tool_calls": msg.get("tool_calls") or [],
            }
            imgs = msg.get("images") or []
            v_imgs = []
            for im in imgs:
                if isinstance(im, dict) and im.get("path"):
                    v_imgs.append({
                        "path": im.get("path"),
                        "name": im.get("name", ""),
                        "width": im.get("width"),
                        "height": im.get("height"),
                        "url": self._thumb(im.get("path")),
                    })
            v["images"] = v_imgs
            out.append(v)
        return out

    @objc.python_method
    def _thumb(self, path):
        """消息图片缩略图 dataURL（带缓存）。"""
        if path in self._thumb_cache:
            return self._thumb_cache[path]
        url = _img_to_data_url(path, max_dim=360, quality=78)
        self._thumb_cache[path] = url
        return url

    # ================== JS 桥接入口 ==================
    @objc.python_method
    def handle_action(self, msg):
        """页面 bridge → handle → 本方法（主线程）。msg 为 dict。"""
        if not isinstance(msg, dict):
            return
        action = msg.get("action")
        try:
            if action == "ready":
                self._ready = True
                # V11 项目域批次①：前端就绪后推送项目列表（侧栏左侧项目卡）
                self._push_projects()
                # V11 收尾：推送当前宠物会话纪要（短程回忆「上次聊过…」）
                self._push_notes()
            elif action == "get_notes":
                # V11 收尾：前端主动拉取当前宠物会话纪要（切换会话后刷新用）
                self._push_notes()
            elif action == "send":
                self.handle_send(msg.get("text") or "")
            elif action == "switch":
                self.switch_session(msg.get("id"))
            elif action == "new":
                # V11 项目域：普通新建不带 project；项目展开面板「在此项目新建会话」带 project（显式归属）
                self.new_session(msg.get("project") or None)
            elif action == "proj_new_session":
                # 项目入口新建会话（拍板③：仅从项目列表进入发起才计入）payload={key}
                self.new_session((msg.get("payload") or {}).get("key") or None)
            elif action == "proj_sessions":
                # 项目展开面板拉取该项目关联会话 payload={key}
                self._push_proj_sessions((msg.get("payload") or {}).get("key"))
            elif action == "proj_tree":
                # 项目展开面板拉取 vault_dir 文件树 payload={key}
                self._push_proj_tree((msg.get("payload") or {}).get("key"))
            elif action == "proj_read":
                # 预览项目文件 payload={key, path(相对 vault_dir)}
                self._push_proj_read((msg.get("payload") or {}).get("key"),
                                     (msg.get("payload") or {}).get("path"))
            elif action == "rename":
                self.rename_session(msg.get("id"), msg.get("title") or "")
            elif action == "del":
                self.delete_session(msg.get("id"))
            elif action == "load_earlier":
                self.load_earlier()
            elif action == "pick_img":
                self.pick_images()
            elif action == "paste_img":
                self.add_pending_from_data(msg.get("data"))
            elif action == "rm_pending":
                self.remove_pending(msg.get("idx"))
            elif action == "toggle_reasoning":
                self.set_msg_reasoning(msg.get("i"), bool(msg.get("expanded")))
            elif action == "set_reasoning":
                self.set_show_reasoning(bool(msg.get("on")))
            elif action == "set_tool_calls":
                self.set_show_tool_calls(bool(msg.get("on")))
            elif action == "large_img":
                self.push_large_image(msg.get("path"))
            elif action == "read_clipboard":
                self._read_clipboard()
            elif action == "open_file":
                self.openFile_(msg.get("path") or "")
            elif action == "proj_list":
                # 项目卡初始化/刷新（前端打开聊天窗或新增/修改后调用）
                self._push_projects()
            elif action == "proj_add":
                # 新建项目：payload = {name, key, vault_dir?, notes_file?, displayed?}
                self.add_project(msg.get("payload") or {})
            elif action == "proj_update":
                # 编辑项目：payload = {key, name?, vault_dir?, notes_file?, displayed?}
                self.update_project(msg.get("payload") or {})
            elif action == "proj_remove":
                # 软删（不在桌面显示）：payload = {key}；数据保留，下拉/隐藏仍可见
                self.remove_project(msg.get("payload") or {})
            elif action == "proj_toggle_displayed":
                # 桌面显示开关：payload = {key, displayed}
                self.toggle_project_displayed(msg.get("payload") or {})
            elif action == "proj_toggle_archived":
                # 归档开关：payload = {key, archived}（独立于桌面显示，2026-09-07 档 A）
                self.toggle_project_archived(msg.get("payload") or {})
            elif action == "proj_candidates":
                # 项目记录候选（L2）拉取：payload = {key}
                self._push_proj_candidates((msg.get("payload") or {}).get("key"))
            elif action == "proj_candidate_add":
                # 人写项目记录：payload = {key, text, category?} → 直接 confirmed
                self._proj_candidate_add(msg.get("payload") or {})
            elif action == "proj_candidate_confirm":
                # 人审确认：payload = {key, id}
                self._proj_candidate_status(msg.get("payload") or {}, "confirmed")
            elif action == "proj_candidate_reject":
                # 人审忽略：payload = {key, id} → rejected（后续同类不再打扰）
                self._proj_candidate_status(msg.get("payload") or {}, "rejected")
            elif action == "proj_candidate_update":
                # 精修文本/分类：payload = {key, id, text?, category?}
                self._proj_candidate_update(msg.get("payload") or {})
            elif action == "proj_candidate_remove":
                # 删除候选：payload = {key, id}
                self._proj_candidate_remove(msg.get("payload") or {})
            elif action == "proj_candidate_archive":
                # 归档到项目 md（只追加 + 幂等键）：payload = {key, id}
                self._proj_candidate_archive(msg.get("payload") or {})
            else:
                print(f"[chat_session] 未处理动作: {action}")
        except Exception:
            import traceback
            traceback.print_exc()
            self._toast("操作失败，请查看控制台", is_error=True)

    @objc.python_method
    def _read_clipboard(self):
        """读取系统剪贴板回填输入框（⌘V/⌃V 粘贴接管，不依赖系统 paste 路由）。

        App 无 Edit 主菜单 → WKWebView 内 ⌘V 的 keyEquivalent → paste 路由不可靠
        （与 ⌘C 同源），故 ⌘V/⌃V 统一由前端 keydown 接管后走本方法：
        文本优先 → JS clipboard_text 插入光标处；无文本但有图片 → 直接走
        add_pending_from_data 管线（转 PNG + 压缩 + 待发预览）；均无 → 空文本回推。
        handle_action 在主线程 → NSPasteboard 与 _js 均安全。
        """
        try:
            pb = AppKit.NSPasteboard.generalPasteboard()
            value = pb.stringForType_("public.utf8-plain-text")
            if value is not None and value.strip():
                self._js({"kind": "clipboard_text", "text": value})
                return
        except Exception:
            import traceback
            traceback.print_exc()
        # 无文本 → 尝试图片（截图 / 复制图片等，macOS 常见 public.png / public.tiff）
        try:
            import base64
            pb = AppKit.NSPasteboard.generalPasteboard()
            data = pb.dataForType_("public.png")
            if not data:
                data = pb.dataForType_("public.tiff")
            if not data:
                self._js({"kind": "clipboard_text", "text": ""})
                return
            b64 = base64.b64encode(bytes(data)).decode("ascii")
            info = self.add_pending_from_data(b64)
            if info:
                self._toast("已粘贴图片")
            else:
                self._toast("剪贴板图片无法解析", is_error=True)
        except Exception:
            import traceback
            traceback.print_exc()
            self._js({"kind": "clipboard_text", "text": ""})

    # ================== 推送（Python → JS） ==================
    @objc.python_method
    def _js(self, payload_obj):
        """evaluateJavaScript 推送。必须在主线程调用；window.__onPush__ 已由页面定义。"""
        win = self.window
        if win is None:
            return
        try:
            js = "window.__onPush__ && window.__onPush__(%s);" % json.dumps(
                payload_obj, ensure_ascii=True)
            win._webview.evaluateJavaScript_completionHandler_(js, None)
        except Exception:
            pass

    @objc.python_method
    def _toast(self, text, is_error=False):
        win = self.window
        if win is not None:
            win._toast(text, is_error=is_error)

    @objc.python_method
    def _push_sessions(self):
        """侧栏会话列表 + 当前标题刷新。

        V11 项目域：全局列表只列未归属项目的普通会话（项目会话在项目展开面板独立管理）；
        归属判定 index 条目的 project 字段（空 = 普通会话）。
        """
        sessions_view = [{
            "id": s.get("id"), "title": s.get("title", "无标题"),
            "updated_at": s.get("updated_at", ""), "message_count": s.get("message_count", 0),
        } for s in self.sessions if not s.get("project")]
        self._js({"kind": "sessions", "sessions": sessions_view,
                  "current": self.current_session_id, "title": self._get_current_title(),
                  # V11 项目域：当前会话归属项目（项目会话在主区时前端自动展开对应中栏）
                  "currentProject": self._current_project_key()})

    @objc.python_method
    def _register_project_distill_hook(self):
        """注册「项目记录蒸馏完成」钩子：worker 在后台线程落盘后 → 切主线程刷新候选。

        PyObjC 的 NSObject 子类**不支持 weakref**（实测 weakref.ref 抛 TypeError），
        故钩子以强引用持有 self；必须由 close() 显式 unregister_done_hook 注销，
        避免模块级钩子表累积持有 ChatSession 造成窗口泄漏。
        """
        try:
            self._proj_done_hook = lambda key: self._proj_distill_done(key)
            project_distill.register_done_hook(self._proj_done_hook)
        except Exception as _e:
            print("[project_distill] 注册完成钩子失败:", _e)
            self._proj_done_hook = None

    @objc.python_method
    def _proj_distill_done(self, project_key):
        """后台线程：切主线程推送候选（_js 必须在主线程）。"""
        try:
            self.performSelectorOnMainThread_withObject_waitUntilDone_(
                'onProjCandDone:', str(project_key or ""), False)
        except Exception:
            pass

    def onProjCandDone_(self, project_key):
        """主线程：项目记录蒸馏完成 → 刷新中栏「项目记录候选」列表。"""
        try:
            self._push_proj_candidates(str(project_key))
        except Exception:
            pass

    @objc.python_method
    def _current_project_key(self):
        """当前会话的归属项目（index 条目 project 字段；空 = 普通会话）。"""
        cid = self.current_session_id
        for s in self.sessions:
            if s.get("id") == cid:
                return s.get("project") or None
        return None

    @objc.python_method
    def _project_of_session(self, session_id):
        """任意会话的归属项目编号（index 条目 project 字段）；无归属返回 None。

        项目蒸馏的触发闸门：只有显式归属（从项目入口新建、index 打了 project 标）
        的会话才会产出 L2 项目记录候选；普通聊天提及项目不归属、不蒸馏。
        """
        sid = str(session_id or "")
        if not sid:
            return None
        for s in self.sessions:
            if str(s.get("id") or "") == sid:
                return s.get("project") or None
        return None

    @objc.python_method
    def _push_msg(self, i):
        """推送单条消息视图（流式/状态更新）。"""
        if 0 <= i < len(self.chat_history):
            v = self._view_messages(self.chat_history[i:i + 1], base_i=i)
            if v:
                self._js({"kind": "msg_update", "i": i, "msg": v[0]})

    @objc.python_method
    def _push_all(self):
        """全量重绘：整窗状态（会话列表 + 当前消息窗口）。"""
        total = len(self.chat_history)
        start = min(self._loaded_min_i, total)
        self._loaded_min_i = start
        msgs = self._view_messages(self.chat_history[start:total], base_i=start)
        self._js({
            "kind": "full",
            "showReasoning": bool(get_show_reasoning()),
            "showToolCalls": bool(get_show_tool_calls()),
            # V11 项目域：全局会话列表只列普通会话（归属项目会话在项目展开面板）
            "sessions": [{
                "id": s.get("id"), "title": s.get("title", "无标题"),
                "updated_at": s.get("updated_at", ""), "message_count": s.get("message_count", 0),
            } for s in self.sessions if not s.get("project")],
            "current": self.current_session_id,
            "title": self._get_current_title(),
            "messages": msgs,
            # V11 项目域批次①：全量推送带上项目列表（避免前端再调 proj_list）
            "projects": [self._project_view(p) for p in self._get_projects()],
            # V11 项目域：当前会话归属项目（三栏工作台自动展开用）
            "currentProject": self._current_project_key(),
        })

    @objc.python_method
    def _push_commands(self):
        self._js({"kind": "commands", "commands": self._commands()})

    @objc.python_method
    def _push_sending(self, on):
        self._js({"kind": "sending", "on": bool(on)})

    @objc.python_method
    def _push_notes(self):
        """推送当前宠物的会话纪要给前端（短程回忆「上次聊过…」区）。

        纪要存于 per-pet memory.json 的 notes.entries（蒸馏写入，纯已落盘内容，
        不含 candidate），与候选隔离一致。pet 级数据，不随会话切换变化。
        """
        items = []
        try:
            import memory_store
            items = memory_store.notes_items(self.pet_system) or []
        except Exception:
            import traceback
            traceback.print_exc()
        self._js({"kind": "notes", "items": items})

    # ================== 项目域（V11 批次①：聊天窗口左侧项目卡） ==================
    # 唯一持久层：config.projects（顶层列表）；初始留空，不预置 desktop_cats。
    # 字段契约：{key(系统编号 p0001…), name(人读名), vault_dir, notes_file,
    #           enabled(True), displayed(True: 在桌面宠物卡片显示),
    #           archived(False: 侧栏是否降透明/标记"已归档"),
    #           created, updated}。
    # key 语义（2026-09-06 用户拍板）：由系统自动分配 p + 4 位序号，人不可填、
    # 创建后不可改；目录/会话标记用 key 的值。name 才是人读名。
    # displayed vs archived 语义（2026-09-07 档 A 解耦）：
    #   displayed=False → 仅"桌面宠物卡片不显示该条目"，侧栏仍正常深色可点开。
    #   archived=True   → 仅"侧栏降透明"标记"已归档"，不影响桌面卡片显示。
    #   两字段独立，可同时为 true（既不显示在桌面、侧栏也降透明）。
    # 软删（proj_remove action）改语义为 archived=True（侧栏降透明，data 保留可恢复）。
    # 安全协议：vault / notes_file 字段仅记录路径，永不主动写用户 vault（A 主只读；
    # 批次②才会按 notes_file 追加，本期不做）。
    @staticmethod
    @objc.python_method
    def _next_project_id(plist):
        """分配系统编号：扫描现有 key 中 'p\\d+' 的最大序号 +1，返回 'p%04d'。

        软删/隐藏条目不释放编号（历史数据、目录、会话标记已占用 → 不复用）；
        手填的旧式 ASCII key 不参与取 max（视为 0），从 p0001 起不冲突。
        """
        mx = 0
        for p in plist or []:
            k = str(p.get("key") or "")
            if k[:1] == "p" and k[1:].isdigit():
                try:
                    mx = max(mx, int(k[1:]))
                except ValueError:
                    pass
        return "p%04d" % (mx + 1)

    @objc.python_method
    def _get_projects(self):
        """读 config.projects（顶层列表）；缺省回落空列表。内存缓存命中。"""
        if self._projects_cache is not None:
            return self._projects_cache
        try:
            cfg = load_config()
            plist = cfg.get("projects")
            if not isinstance(plist, list):
                plist = []
            # 规整：非字典剔除 + 字段补齐
            norm = []
            for p in plist:
                if not isinstance(p, dict):
                    continue
                norm.append(self._coerce_project(p))
            self._projects_cache = norm
            # 一次性迁移（2026-09-07 档 A：补 archived 字段）。若 plist 中任一旧条目
            # 缺 archived，原 entry 写回时 _coerce_project 会用 False 兜底，但 plist
            # 本身的 dict 仍可能没字段；这里整体刷一次 save 落档。
            if plist and any(isinstance(x, dict) and "archived" not in x for x in plist):
                self._save_projects(norm)
            return norm
        except Exception:
            return []

    @objc.python_method
    def _save_projects(self, plist):
        """写 config.projects（顶层列表）+ save_config；写后清缓存。"""
        try:
            cfg = load_config()
            cfg["projects"] = plist
            save_config(cfg)
            self._projects_cache = list(plist)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._toast(f"项目保存失败: {e}", is_error=True)

    @objc.python_method
    def _coerce_project(self, p):
        """规整单条项目 dict：补齐字段、剥离非法类型；不做校验（key 校验在 add/update 时）。"""
        try:
            key = p.get("key")
        except Exception:
            key = None
        try:
            name = p.get("name")
        except Exception:
            name = ""
        return {
            "key": str(key) if key else "",
            "name": str(name) if name else "",
            "vault_dir": str(p.get("vault_dir") or "") or "",
            "notes_file": str(p.get("notes_file") or "") or "",
            "enabled": bool(p.get("enabled", True)),
            "displayed": bool(p.get("displayed", True)),
            "archived": bool(p.get("archived", False)),
            "created": str(p.get("created") or ""),
            "updated": str(p.get("updated") or ""),
        }

    @objc.python_method
    def _project_view(self, p):
        """前端视图：剥离 created/updated（UI 不展示），保留人读关键字段。"""
        return {
            "key": p.get("key", ""),
            "name": p.get("name", ""),
            "vault_dir": p.get("vault_dir", ""),
            "notes_file": p.get("notes_file", ""),
            "enabled": bool(p.get("enabled", True)),
            "displayed": bool(p.get("displayed", True)),
            "archived": bool(p.get("archived", False)),
        }

    @objc.python_method
    def _push_projects(self):
        """推送项目列表给前端 kind=projects。"""
        try:
            plist = self._get_projects()
            view = [self._project_view(p) for p in plist]
            self._js({"kind": "projects", "projects": view})
        except Exception:
            import traceback
            traceback.print_exc()

    @objc.python_method
    def list_projects(self):
        """对外接口（推 + 缓存命中）。"""
        self._push_projects()

    @objc.python_method
    def add_project(self, payload):
        """新建项目。payload: {name, vault_dir?, notes_file?, displayed?}。

        校验：name 必填（非空）；key = 系统自动分配编号（p%04d，人不可填、
        不可重复、软删不释放）；完成后 _push_projects 推回。
        """
        try:
            name = (payload.get("name") or "").strip()
            if not name:
                self._toast("项目名不能为空", is_error=True)
                return
            plist = self._get_projects()
            key = self._next_project_id(plist)
            # 防御：极端编号撞车时自增重试（理论不触发——编号单调递增不释放）
            while any(p.get("key") == key for p in plist):
                key = self._next_project_id(list(plist) + [{"key": key}])
            now = datetime.now().isoformat(timespec="seconds")
            entry = self._coerce_project({
                "key": key,
                "name": name,
                "vault_dir": payload.get("vault_dir") or "",
                "notes_file": payload.get("notes_file") or "",
                "enabled": True,
                "displayed": bool(payload.get("displayed", True)),
                "created": now,
                "updated": now,
            })
            plist.append(entry)
            self._save_projects(plist)
            self._push_projects()
            self._toast(f"已新建项目「{name}」（编号 {key}）")
        except Exception:
            import traceback
            traceback.print_exc()
            self._toast("新建项目失败，请查看控制台", is_error=True)

    @objc.python_method
    def update_project(self, payload):
        """编辑项目。payload: {key, name?, vault_dir?, notes_file?, displayed?}。

        按编号定位；缺失字段不动；编号不可改（改名需删建）。
        """
        try:
            key = str(payload.get("key") or "").strip()
            if not key:
                self._toast("项目编号缺失", is_error=True)
                return
            plist = self._get_projects()
            for p in plist:
                if p.get("key") == key:
                    if "name" in payload and (payload.get("name") or "").strip():
                        p["name"] = str(payload.get("name")).strip()
                    if "vault_dir" in payload:
                        p["vault_dir"] = str(payload.get("vault_dir") or "")
                    if "notes_file" in payload:
                        p["notes_file"] = str(payload.get("notes_file") or "")
                    if "displayed" in payload:
                        p["displayed"] = bool(payload.get("displayed"))
                    if "archived" in payload:
                        p["archived"] = bool(payload.get("archived"))
                    p["updated"] = datetime.now().isoformat(timespec="seconds")
                    self._save_projects(plist)
                    self._push_projects()
                    self._toast("已保存 ✓")
                    return
            self._toast(f"未找到项目: {key}", is_error=True)
        except Exception:
            import traceback
            traceback.print_exc()
            self._toast("保存项目失败，请查看控制台", is_error=True)

    @objc.python_method
    def remove_project(self, payload):
        """归档（侧栏降透明）：archived=True（数据保留，可恢复显示）。"""
        try:
            key = str(payload.get("key") or "").strip()
            if not key:
                self._toast("项目编号缺失", is_error=True)
                return
            plist = self._get_projects()
            for p in plist:
                if p.get("key") == key:
                    p["archived"] = True
                    p["updated"] = datetime.now().isoformat(timespec="seconds")
                    self._save_projects(plist)
                    self._push_projects()
                    self._toast("已归档（侧栏降透明；数据保留，可恢复）")
                    return
            self._toast(f"未找到项目: {key}", is_error=True)
        except Exception:
            import traceback
            traceback.print_exc()
            self._toast("归档项目失败，请查看控制台", is_error=True)

    @objc.python_method
    def toggle_project_displayed(self, payload):
        """桌面显示开关：displayed=True/False。"""
        try:
            key = str(payload.get("key") or "").strip()
            if not key:
                return
            displayed = bool(payload.get("displayed", True))
            plist = self._get_projects()
            for p in plist:
                if p.get("key") == key:
                    p["displayed"] = displayed
                    p["updated"] = datetime.now().isoformat(timespec="seconds")
                    self._save_projects(plist)
                    self._push_projects()
                    return
        except Exception:
            import traceback
            traceback.print_exc()

    @objc.python_method
    def toggle_project_archived(self, payload):
        """归档开关：archived=True/False（独立于桌面显示）。"""
        try:
            key = str(payload.get("key") or "").strip()
            if not key:
                return
            archived = bool(payload.get("archived", False))
            plist = self._get_projects()
            for p in plist:
                if p.get("key") == key:
                    p["archived"] = archived
                    p["updated"] = datetime.now().isoformat(timespec="seconds")
                    self._save_projects(plist)
                    self._push_projects()
                    return
        except Exception:
            import traceback
            traceback.print_exc()

    # ================== 项目记录候选（V11 项目域批次②：L2 人审 + 归档） ==================
    # 载体：project_store（assets/shared/projects/<key>/candidates.json）；
    # 归档：只追加写项目 notes_file（幂等键 <!-- proj-cand:<id> -->），失败仅 WARN 不丢数据。

    @objc.python_method
    def _proj_candidate_add(self, payload):
        """人写项目记录：直接 confirmed（人写无需再审），落盘后推回候选列表。"""
        try:
            key = str(payload.get("key") or "").strip()
            text = str(payload.get("text") or "").strip()
            if not key or not text:
                self._toast("记录内容不能为空", is_error=True)
                return
            item = project_store.add_item(key, text,
                                          category=payload.get("category") or "",
                                          source="人", status="confirmed")
            if item:
                self._toast("已新增项目记录")
            else:
                self._toast("新增失败（项目不存在或内容为空）", is_error=True)
            self._push_proj_candidates(key)
        except Exception:
            import traceback
            traceback.print_exc()
            self._toast("新增项目记录失败，请查看控制台", is_error=True)

    @objc.python_method
    def _proj_candidate_status(self, payload, status):
        """人审定：confirmed=确认 / rejected=忽略。"""
        try:
            key = str(payload.get("key") or "").strip()
            item_id = str(payload.get("id") or "").strip()
            if not key or not item_id:
                return
            if not project_store.set_status(key, item_id, status):
                self._toast("操作失败（条目不存在）", is_error=True)
                return
            self._toast("已确认" if status == "confirmed" else "已忽略")
            self._push_proj_candidates(key)
        except Exception:
            import traceback
            traceback.print_exc()
            self._toast("人审失败，请查看控制台", is_error=True)

    @objc.python_method
    def _proj_candidate_update(self, payload):
        """精修候选文本 / 分类（人改，模型不悄悄改人已确认条目）。"""
        try:
            key = str(payload.get("key") or "").strip()
            item_id = str(payload.get("id") or "").strip()
            if not key or not item_id:
                return
            if not project_store.update_item(key, item_id,
                                             text=payload.get("text", None),
                                             category=payload.get("category", None)):
                self._toast("精修失败（条目不存在或文本为空）", is_error=True)
                return
            self._toast("已保存")
            self._push_proj_candidates(key)
        except Exception:
            import traceback
            traceback.print_exc()
            self._toast("精修失败，请查看控制台", is_error=True)

    @objc.python_method
    def _proj_candidate_remove(self, payload):
        """删除候选（前端已走删除确认弹层）。"""
        try:
            key = str(payload.get("key") or "").strip()
            item_id = str(payload.get("id") or "").strip()
            if not key or not item_id:
                return
            if not project_store.remove_item(key, item_id):
                self._toast("删除失败（条目不存在）", is_error=True)
                return
            self._toast("已删除")
            self._push_proj_candidates(key)
        except Exception:
            import traceback
            traceback.print_exc()
            self._toast("删除失败，请查看控制台", is_error=True)

    @objc.python_method
    def _proj_candidate_archive(self, payload):
        """归档到项目 md：只追加 + 幂等键；未配置 notes_file 时提示先配置。"""
        try:
            key = str(payload.get("key") or "").strip()
            item_id = str(payload.get("id") or "").strip()
            if not key or not item_id:
                return
            res = project_store.archive_item(key, item_id)
            if not res.get("ok"):
                self._toast(res.get("error") or "归档失败", is_error=True)
            elif res.get("already"):
                self._toast("该条已归档过，未重复写入")
            else:
                self._toast("已归档到项目文件")
            self._push_proj_candidates(key)
        except Exception:
            import traceback
            traceback.print_exc()
            self._toast("归档失败，请查看控制台", is_error=True)

    # ================== 项目会话 / 文件树（V11 项目域：项目展开面板） ==================
    # 会话归属：index sessions 条目 project 字段（值=项目编号）。全局列表过滤 project
    # 会话（独立管理，拍板③），项目面板按 key 过滤展示。文件树只读用户 vault（A 主只读协议）。

    _TREE_TEXT_EXT = {".md", ".markdown", ".txt", ".json", ".py", ".html", ".htm",
                      ".csv", ".yaml", ".yml", ".log", ".ini", ".conf", ".js",
                      ".ts", ".css", ".java", ".swift", ".xml", ".sql", ".sh"}
    _TREE_IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic"}
    _TREE_SKIP_NAMES = {".git", ".obsidian", ".trash", ".DS_Store", "__pycache__",
                        ".idea", ".vscode", "node_modules", ".venv", "venv", "dist", "build"}
    _TREE_MAX_DEPTH = 4
    _TREE_MAX_NODES = 400
    _PROJ_READ_MAX = 512 * 1024  # 预览上限 512KB，超限截断提示
    _NAT_SPLIT = re.compile(r'(\d+)')  # 自然排序：数字段按整数比较

    @staticmethod
    @objc.python_method
    def _natural_key(s):
        """自然排序键：'MVP说明V2.0' < 'MVP说明V10.0'（数字作整数）。

        同时让 dash / 下划线 / 点 等标点切出的子段正常参与比较，
        避免出现 V10 跑到 V2 前等字典序问题。
        """
        parts = ChatSession._NAT_SPLIT.split(s.lower())
        out = []
        for t in parts:
            if t.isdigit():
                out.append(int(t))
            else:
                out.append(t)
        return out

    @staticmethod
    @objc.python_method
    def _tree_kind(name):
        ext = os.path.splitext(name)[1].lower()
        if ext in ChatSession._TREE_IMG_EXT:
            return "img"
        if ext in ChatSession._TREE_TEXT_EXT:
            return "txt"
        return "other"

    @staticmethod
    @objc.python_method
    def _scan_tree(vault, rel, depth, counter):
        """递归扫 vault 目录 → 节点列表（相对路径 p、类型 k、children c）。

        - rel = 相对 vault 的 posix 路径（"" = 根）；
        - depth 递减，counter[0] 累计节点数，超 _TREE_MAX_NODES 停止并返回 None；
        - 隐藏目录 / 常见库目录跳过；目录在前、文件按名排序。
        """
        if depth <= 0 or counter[0] >= ChatSession._TREE_MAX_NODES:
            return None
        base = vault if not rel else os.path.join(vault, rel)
        try:
            entries = sorted(os.scandir(base),
                             key=lambda e: (not e.is_dir(), ChatSession._natural_key(e.name)))
        except OSError:
            return None
        nodes = []
        for e in entries:
            if counter[0] >= ChatSession._TREE_MAX_NODES:
                break
            if e.name.startswith(".") or e.name in ChatSession._TREE_SKIP_NAMES:
                continue
            child_rel = e.name if not rel else rel + "/" + e.name
            try:
                is_dir = e.is_dir()
            except OSError:
                continue
            if is_dir:
                counter[0] += 1
                children = ChatSession._scan_tree(vault, child_rel, depth - 1, counter)
                node = {"n": e.name, "p": child_rel, "k": "dir"}
                if children:
                    node["c"] = children
                if counter[0] >= ChatSession._TREE_MAX_NODES:
                    node["trunc"] = True
                nodes.append(node)
            else:
                counter[0] += 1
                nodes.append({"n": e.name, "p": child_rel,
                              "k": ChatSession._tree_kind(e.name)})
        return nodes

    @objc.python_method
    def _push_proj_tree(self, key):
        """项目展开 → 推送 vault_dir 目录树（kind=proj_tree）。"""
        try:
            key = str(key or "").strip()
            if not key:
                return
            p = next((x for x in self._get_projects() if x.get("key") == key), None)
            if p is None:
                self._js({"kind": "proj_tree", "key": key, "tree": None,
                          "error": "项目不存在"})
                return
            vault = os.path.expanduser(str(p.get("vault_dir") or "").strip())
            if not vault or not os.path.isdir(vault):
                self._js({"kind": "proj_tree", "key": key, "tree": None,
                          "error": "未配置 vault 目录或目录不存在"})
                return
            counter = [0]
            tree = self._scan_tree(vault, "", ChatSession._TREE_MAX_DEPTH, counter)
            self._js({"kind": "proj_tree", "key": key, "vault": vault,
                      "tree": tree or [], "trunc": counter[0] >= ChatSession._TREE_MAX_NODES})
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._js({"kind": "proj_tree", "key": str(key or ""), "tree": None,
                      "error": f"读取目录失败: {e}"})

    @objc.python_method
    def _push_proj_read(self, key, path):
        """预览项目文件（kind=proj_read 文本 / kind=large_img 图片，复用既有 lightbox）。

        安全：path 必须解析到 vault_dir 内（realpath 前缀校验，防 ../ 逃逸）；
        文本只读渲染，永不写 vault（A 主只读协议）。
        """
        try:
            key = str(key or "").strip()
            path = str(path or "").strip()
            if not key or not path:
                return
            p = next((x for x in self._get_projects() if x.get("key") == key), None)
            if p is None:
                return
            vault = os.path.realpath(os.path.expanduser(str(p.get("vault_dir") or "").strip()))
            if not vault or not os.path.isdir(vault):
                self._toast("未配置 vault 目录", is_error=True)
                return
            full = os.path.realpath(os.path.join(vault, path))
            if full != vault and not full.startswith(vault + os.sep):
                self._toast("路径越界，已拒绝", is_error=True)
                return
            if not os.path.isfile(full):
                self._toast("文件不存在", is_error=True)
                return
            ext = os.path.splitext(full)[1].lower()
            if ext in ChatSession._TREE_IMG_EXT:
                # 图片：直接复用大图 lightbox（读 dataURL 在 push_large_image 内部）
                self.push_large_image(full)
                return
            try:
                size = os.path.getsize(full)
            except OSError:
                size = 0
            truncated = size > ChatSession._PROJ_READ_MAX
            with open(full, "rb") as f:
                raw = f.read(ChatSession._PROJ_READ_MAX)
            if b"\x00" in raw[:4096]:
                self._toast("二进制文件暂不支持内联预览", is_error=True)
                return
            text = raw.decode("utf-8", errors="replace")
            if truncated:
                text += "\n\n…（文件过大，已截断预览，仅显示前 512KB）"
            self._js({"kind": "proj_read", "key": key, "path": path, "title": path,
                      "content": text})
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._toast(f"预览失败: {e}", is_error=True)

    @objc.python_method
    def _push_proj_sessions(self, key):
        """推送某项目关联会话（index sessions 中 project==key）。"""
        try:
            key = str(key or "").strip()
            if not key:
                return
            view = [{
                "id": s.get("id"), "title": s.get("title", "无标题"),
                "updated_at": s.get("updated_at", ""), "message_count": s.get("message_count", 0),
            } for s in self.sessions if s.get("project") == key]
            self._js({"kind": "proj_sessions", "key": key, "sessions": view,
                      "current": self.current_session_id})
        except Exception as e:
            print(f"[chat_session] _push_proj_sessions 失败: {e}")

    @objc.python_method
    def _project_notes_file(self, key):
        """项目归档目标 md（config.projects 该 key 的 notes_file）；空串 = 未配置。"""
        try:
            for p in self._get_projects():
                if str(p.get("key") or "") == str(key or ""):
                    return str(p.get("notes_file") or "")
        except Exception:
            pass
        return ""

    @objc.python_method
    def _push_proj_candidates(self, key):
        """推送某项目的 L2 记录候选（kind=proj_candidates，含项目归档文件配置）。

        候选来自 assets/shared/projects/<key>/candidates.json（蒸馏产出 + 人写）；
        前端在中栏「项目记录候选」区渲染，人可确认/忽略/编辑/删除/归档。
        """
        try:
            key = str(key or "").strip()
            if not key:
                return
            rows = project_store.items(key)
            self._js({"kind": "proj_candidates", "key": key, "items": rows,
                      "notesFile": self._project_notes_file(key)})
        except Exception as e:
            print(f"[chat_session] _push_proj_candidates 失败: {e}")

    # ================== 会话管理（业务同原生，推送替换视图） ==================
    def _get_current_title(self):
        for s in self.sessions:
            if s["id"] == self.current_session_id:
                return s.get("title", "无标题")
        return "无标题"

    def _create_new_session(self, title="新会话", switch=True, project=None):
        new_id = uuid.uuid4().hex[:12]
        now = datetime.now().isoformat()
        session = {"id": new_id, "title": title, "created_at": now, "updated_at": now, "messages": []}
        # V11 项目域批次①：归属项目（仅当从项目入口新建）→ index 条目打 project 标，
        # 值 = 项目编号（p0001…）。会话内容文件不重复存（归属看 index 即可）。
        entry = {"id": new_id, "title": title, "created_at": now,
                 "updated_at": now, "message_count": 0}
        if project:
            entry["project"] = str(project)
        self.sessions.append(entry)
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
            "created_at": self.current_session.get("created_at", datetime.now().isoformat())
            if self.current_session else datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
            "messages": clean_history,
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
        # V11 批次②：每轮落盘后触发轮次蒸馏检查（幂等限流，不阻塞；失败仅 WARN）
        try:
            memory_distill.maybe_round_distill(
                self.pet_system, self.current_session_id, history=self.chat_history)
        except Exception as _e:
            print("[memory_distill] 轮次蒸馏触发失败:", _e)
        # V11 项目域批次②：归属项目的会话 → 并行触发项目记录（L2）轮次蒸馏
        self._maybe_project_round_distill(self.current_session_id,
                                          history=self.chat_history)

    def _maybe_end_distill(self, session_id=None):
        """会话结束蒸馏：离开当前会话 / 删除前触发（全量画像候选 + 纪要）。

        - session_id 缺省 = 当前会话（用内存 chat_history 采样）；
        - 指定会话（删除非当前会话）→ 从会话文件读消息采样后触发，
          避免文件随后被删除造成的读竞争；
        - 水位 / 冷却在 memory_distill 内部判定，重复调用零成本。
        """
        try:
            if session_id is None:
                session_id = self.current_session_id
            if not session_id:
                return
            if session_id == self.current_session_id:
                msgs = list(self.chat_history)
            else:
                _sess = _load_session(self.pet_system, session_id)
                msgs = list(_sess.get("messages") or []) if _sess else []
            if not msgs:
                return
            memory_distill.run_session_end_distill(
                self.pet_system, session_id, messages=msgs)
        except Exception as _e:
            print("[memory_distill] 会话结束蒸馏触发失败:", _e)
        # V11 项目域批次②：归属项目的会话 → 并行触发项目记录（L2）结束蒸馏
        self._maybe_project_end_distill(session_id, messages=msgs)

    @objc.python_method
    def _maybe_project_round_distill(self, session_id, history=None):
        """项目记录轮次蒸馏闸门：会话显式归属项目才触发（普通聊天不归属、不蒸馏）。"""
        try:
            pk = self._project_of_session(session_id)
            if not pk:
                return
            project_distill.maybe_round_distill(pk, session_id, history=history)
            self._push_proj_candidates(pk)
        except Exception as _e:
            print("[project_distill] 轮次蒸馏触发失败:", _e)

    @objc.python_method
    def _maybe_project_end_distill(self, session_id, messages=None):
        """项目记录结束蒸馏闸门：离开/关闭/删除会话前触发（水位去重）。"""
        try:
            pk = self._project_of_session(session_id)
            if not pk:
                return
            msgs = messages
            if msgs is None:
                if session_id == self.current_session_id:
                    msgs = list(self.chat_history)
                else:
                    _sess = _load_session(self.pet_system, session_id)
                    msgs = list(_sess.get("messages") or []) if _sess else []
            if not msgs:
                return
            project_distill.run_session_end_distill(pk, session_id, messages=msgs)
            self._push_proj_candidates(pk)
        except Exception as _e:
            print("[project_distill] 结束蒸馏触发失败:", _e)

    def switch_session(self, session_id):
        if not session_id or session_id == self.current_session_id:
            return
        if not any(s["id"] == session_id for s in self.sessions):
            return
        try:
            self._save_current_session()
        except Exception:
            pass
        # V11 批次②：离开当前会话 → 结束蒸馏（水位去重，重复触发零成本）
        self._maybe_end_distill()
        self.current_session_id = session_id
        self.current_session = _load_session(self.pet_system, session_id)
        self.chat_history = self.current_session.get("messages", []) if self.current_session else []
        for msg in self.chat_history:
            msg.pop("is_placeholder", None)
        _win_initial, _ = _chat_render_window()
        total = len(self.chat_history)
        self._loaded_min_i = max(0, total - _win_initial)
        self._push_all()
        self._push_notes()

    def new_session(self, project=None):
        try:
            self._save_current_session()
        except Exception:
            pass
        # V11 批次②：离开当前会话 → 结束蒸馏
        self._maybe_end_distill()
        # V11 项目域批次①：项目归属校验——project 必须在 config.projects 存在（显式入口拍板③）
        if project:
            projects = self._get_projects()
            if not any(p.get("key") == str(project) for p in projects):
                project = None
        new_id = self._create_new_session("新会话", switch=True, project=project)
        self.current_session = _load_session(self.pet_system, new_id)
        self.chat_history = []
        self._loaded_min_i = 0
        self._push_all()
        self._push_notes()
        self._push_sending(False)
        if project:
            # 项目面板保持最新（前端展开时再拉也可，这里主动刷一次减少闪烁）
            self._push_proj_sessions(str(project))

    def rename_session(self, session_id, new_title):
        new_title = (new_title or "").strip()
        if not new_title:
            return
        hit = False
        for s in self.sessions:
            if s["id"] == session_id:
                s["title"] = new_title
                hit = True
                break
        if not hit:
            return
        if session_id == self.current_session_id:
            try:
                self._save_current_session()
            except Exception:
                pass
        else:
            # 非当前会话：直接写对应会话文件标题
            sess = _load_session(self.pet_system, session_id)
            if sess:
                sess["title"] = new_title
                sess["updated_at"] = datetime.now().isoformat()
                _save_session(self.pet_system, sess)
        self.index_data["sessions"] = self.sessions
        _save_index(self.pet_system, self.index_data)
        self._push_sessions()

    def delete_session(self, session_id):
        if not any(s["id"] == session_id for s in self.sessions):
            return
        was_current = (session_id == self.current_session_id)
        if was_current:
            try:
                self._save_current_session()
            except Exception:
                pass
            # V11 批次②：删除前先把当前会话蒸馏掉（采样在删文件前完成）
            self._maybe_end_distill()
        else:
            # 非当前会话：文件尚在 → 读消息采样后蒸馏，再删文件
            self._maybe_end_distill(session_id)
        self.sessions = [s for s in self.sessions if s["id"] != session_id]
        _delete_session_file(self.pet_system, session_id)
        if was_current:
            if not self.sessions:
                self._create_new_session("新会话", switch=True)
            else:
                self.current_session_id = self.sessions[0]["id"]
                self.current_session = _load_session(self.pet_system, self.sessions[0]["id"])
                self.chat_history = self.current_session.get("messages", []) \
                    if self.current_session else []
            for msg in self.chat_history:
                msg.pop("is_placeholder", None)
            _win_initial, _ = _chat_render_window()
            total = len(self.chat_history)
            self._loaded_min_i = max(0, total - _win_initial)
        self.index_data["sessions"] = self.sessions
        self.index_data["current_session_id"] = self.current_session_id
        _save_index(self.pet_system, self.index_data)
        if was_current:
            self._push_all()
        else:
            self._push_sessions()

    def load_earlier(self):
        """向上滚动到顶：加载更早消息窗口（步长 config.chat_render_window.load_earlier_step）。"""
        if self._loading_earlier:
            return
        self._loading_earlier = True
        try:
            if self._loaded_min_i <= 0:
                self._js({"kind": "earlier", "messages": [], "done": True})
                return
            _, step = _chat_render_window()
            new_min = max(0, self._loaded_min_i - step)
            msgs = self._view_messages(
                self.chat_history[new_min:self._loaded_min_i], base_i=new_min)
            self._loaded_min_i = new_min
            self._js({"kind": "earlier", "messages": msgs,
                      "done": new_min <= 0})
        finally:
            self._loading_earlier = False

    # ================== 思考过程 ==================
    def set_msg_reasoning(self, i, expanded):
        if isinstance(i, int) and 0 <= i < len(self.chat_history):
            self.chat_history[i]["reasoning_expanded"] = expanded
            try:
                self._save_current_session()
            except Exception:
                pass

    def set_show_reasoning(self, on):
        try:
            set_show_reasoning(on)
        except Exception as e:
            print(f"[chat_session] 保存 show_reasoning 失败: {e}")
        self._js({"kind": "show_reasoning", "on": bool(on)})

    def set_show_tool_calls(self, on):
        """「显示工具」开关：写入 config.show_tool_calls，并同步前端折叠态展示。"""
        try:
            set_show_tool_calls(on)
        except Exception as e:
            print(f"[chat_session] 保存 show_tool_calls 失败: {e}")
        self._js({"kind": "show_tool_calls", "on": bool(on)})

    # ================== 图片：选图 / 粘贴 / 待发列表 ==================
    def _max_images(self):
        try:
            return int(load_config().get("max_images_per_message", 5))
        except Exception:
            return 5

    def _pending_images_dir(self):
        return os.path.join(ASSETS_DIR, "chat_images", "_pending")

    def _image_compression_config(self):
        try:
            cfg = load_config()
            ic = cfg.get("image_compression")
            if isinstance(ic, dict):
                return ic
        except Exception:
            pass
        return {}

    def _compress_image(self, raw_path, base):
        """与原生 _compress_image 同源：压缩为 JPEG q80 / max_dimension。"""
        cfg = self._image_compression_config()
        max_dim = int(cfg.get("max_dimension", 2048))
        max_bytes = int(cfg.get("max_bytes", 5 * 1024 * 1024))
        quality = int(cfg.get("jpeg_quality", 80))
        pending_dir = self._pending_images_dir()
        out_path = os.path.join(pending_dir, base + ".jpg")
        temp_files = []
        try:
            from PIL import Image as PILImage
            img = None
            try:
                img = PILImage.open(raw_path)
            except Exception:
                img = None
            if img is None:
                try:
                    ns = AppKit.NSImage.alloc().initWithContentsOfFile_(raw_path)
                    if ns:
                        tiff = ns.TIFFRepresentation()
                        if tiff:
                            rep = AppKit.NSBitmapImageRep.imageRepWithData_(tiff)
                            png = rep.representationUsingType_properties_(
                                AppKit.NSBitmapImageFileTypePNG, None)
                            png_path = os.path.join(pending_dir, base + "_via_ns.png")
                            with open(png_path, "wb") as f:
                                f.write(png)
                            temp_files.append(png_path)
                            img = PILImage.open(png_path)
                except Exception as e:
                    print("图片解码失败:", e)
                if img is None:
                    return False, None, {}
            w, h = img.size
            resized = False
            if w > max_dim or h > max_dim:
                scale = max_dim / float(max(w, h))
                nw = max(1, int(round(w * scale)))
                nh = max(1, int(round(h * scale)))
                img = img.resize((nw, nh), PILImage.LANCZOS)
                resized = True
            if img.mode in ("RGBA", "LA", "P"):
                if img.mode == "P":
                    img = img.convert("RGBA")
                bg = PILImage.new("RGB", img.size, (255, 255, 255))
                mask = img.split()[-1]
                bg.paste(img, mask=mask)
                img = bg
            else:
                img = img.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality, optimize=True)
            final = buf.getvalue()
            with open(out_path, "wb") as f:
                f.write(final)
            orig = os.path.getsize(raw_path)
            over_size = len(final) > max_bytes
            fw, fh = img.size
            return True, out_path, {
                "resized": resized, "original_bytes": orig, "final_bytes": len(final),
                "over_size": over_size, "width": fw, "height": fh,
                "orig_width": w, "orig_height": h,
            }
        except Exception as e:
            print("图片压缩失败:", e)
            return False, None, {}
        finally:
            for tf in temp_files:
                try:
                    os.remove(tf)
                except Exception:
                    pass

    def pick_images(self):
        """点「图片」按钮：原生文件面板（sheet），多选，逐个压缩加入待发。"""
        win = self.window
        if win is None:
            return
        max_n = self._max_images()

        def _on_pick(path):
            if not path:
                return
            remaining = max_n - len(self.pending_images)
            if remaining <= 0:
                self._toast("已达到本次最多上传图片数（%d 张）" % max_n, is_error=True)
                return
            info = self.add_pending_from_path(path)
            if info and info.get("over_size"):
                self._toast("图片压缩后仍超过大小限制（已按压缩版发送）")

        try:
            panel = AppKit.NSOpenPanel.openPanel()
            panel.setCanChooseFiles_(True)
            panel.setCanChooseDirectories_(False)
            panel.setAllowsMultipleSelection_(True)
            panel.setAllowedFileTypes_(["png", "jpg", "jpeg", "gif", "webp", "heic", "tiff", "bmp"])

            def _cb(code):
                if code == AppKit.NSModalResponseOK:
                    urls = panel.URLs()
                    if not urls:
                        return
                    # 逐张添加（多选同一次面板内多次回调）
                    for url in urls:
                        _on_pick(url.path())
                        if max_n - len(self.pending_images) <= 0:
                            break

            panel.beginSheetModalForWindow_completionHandler_(win, _cb)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._toast("打开图片面板失败: %s" % str(e), is_error=True)

    def _add_pending_record(self, path, name, info):
        """把压缩产物写入 pending_images 并推送预览。"""
        self.pending_images.append({
            "idx": self._pending_seq,
            "path": path,
            "name": name,
            "ext": "jpg",
            "over_size": info.get("over_size", False),
            "original_bytes": info.get("original_bytes", 0),
            "final_bytes": info.get("final_bytes", 0),
            "width": info.get("width"),
            "height": info.get("height"),
        })
        self._pending_seq += 1
        self._push_pending()
        return info

    def add_pending_from_path(self, raw_path):
        """本地图片 → 压缩 → 待发列表（与原生 _add_image_from_path 同源）。"""
        if not raw_path:
            return None
        if len(self.pending_images) >= self._max_images():
            return None
        ext = os.path.splitext(raw_path)[1].lower().lstrip('.')
        allowed = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'heic', 'tiff', 'bmp'}
        if ext not in allowed:
            return None
        pending_dir = self._pending_images_dir()
        os.makedirs(pending_dir, exist_ok=True)
        base = "%d_%s" % (int(time.time() * 1000), uuid.uuid4().hex[:6])
        raw = os.path.join(pending_dir, base + "_raw." + (ext if ext != 'jpeg' else 'jpg'))
        try:
            shutil.copyfile(raw_path, raw)
        except Exception as e:
            print("复制图片失败:", e)
            return None
        ok, out_path, info = self._compress_image(raw, base)
        try:
            if os.path.isfile(raw):
                os.remove(raw)
        except Exception:
            pass
        if not ok or not out_path:
            return None
        self._add_pending_record(out_path, os.path.basename(raw_path), info)
        return info

    def add_pending_from_data(self, data_b64):
        """粘贴图片（JS 端 fileReader → base64）→ 转 PNG 临时文件 → 压缩加入。"""
        if not data_b64:
            return None
        if len(self.pending_images) >= self._max_images():
            self._toast("已达到本次最多上传图片数（%d 张）" % self._max_images(), is_error=True)
            return None
        try:
            import base64
            raw_bytes = base64.b64decode(data_b64)
        except Exception:
            return None
        try:
            img = AppKit.NSImage.alloc().initWithData_(raw_bytes)
            if not img:
                return None
            tiff = img.TIFFRepresentation()
            if not tiff:
                return None
            rep = AppKit.NSBitmapImageRep.imageRepWithData_(tiff)
            png_data = rep.representationUsingType_properties_(
                AppKit.NSBitmapImageFileTypePNG, None)
            if not png_data:
                return None
        except Exception as e:
            print("粘贴图片转换失败:", e)
            return None
        pending_dir = self._pending_images_dir()
        os.makedirs(pending_dir, exist_ok=True)
        base = "%d_%s" % (int(time.time() * 1000), uuid.uuid4().hex[:6])
        raw = os.path.join(pending_dir, base + "_raw.png")
        try:
            with open(raw, 'wb') as f:
                f.write(png_data)
        except Exception as e:
            print("保存粘贴图片失败:", e)
            return None
        ok, out_path, info = self._compress_image(raw, base)
        try:
            if os.path.isfile(raw):
                os.remove(raw)
        except Exception:
            pass
        if not ok or not out_path:
            return None
        info = self._add_pending_record(out_path, "粘贴图片.png", info)
        if info.get("over_size"):
            self._toast("图片压缩后仍超过大小限制（已按压缩版发送）")
        return info

    def remove_pending(self, idx):
        """按 idx 移除待发图（idx 为前端展示序号）。"""
        for pos, im in enumerate(self.pending_images):
            if im.get("idx") == idx:
                p = im.get("path")
                self.pending_images.pop(pos)
                try:
                    if p and os.path.isfile(p):
                        os.remove(p)
                except Exception:
                    pass
                self._push_pending()
                return

    @objc.python_method
    def _push_pending(self):
        """把当前 pending 列表整体推给前端（含缩略图与压缩汇总）。"""
        items = []
        for im in self.pending_images:
            items.append({
                "idx": im.get("idx"),
                "name": im.get("name", ""),
                "url": self._thumb(im.get("path")),
                "over_size": im.get("over_size", False),
                "orig": im.get("original_bytes", 0),
                "final": im.get("final_bytes", 0),
            })
        total_orig = sum(int(im.get("original_bytes", 0) or 0) for im in self.pending_images)
        total_final = sum(int(im.get("final_bytes", 0) or 0) for im in self.pending_images)
        summary = ""
        if total_orig > 0:
            ratio = int(round((1.0 - total_final / float(total_orig)) * 100)) if total_orig else 0
            summary = "原 %s → 压缩后 %s（压缩 %d%%）" % (
                _format_bytes(total_orig), _format_bytes(total_final), ratio)
        self._js({"kind": "pending", "items": items, "summary": summary,
                  "max": self._max_images()})

    def _consume_pending_images(self, session_id):
        """发送时把待发图复制到会话目录（与原生同源），返回 saved 元信息。"""
        pending = list(self.pending_images)
        self.pending_images = []
        if not pending:
            return []
        session_dir = os.path.join(ASSETS_DIR, "chat_images", session_id)
        try:
            os.makedirs(session_dir, exist_ok=True)
        except Exception as e:
            print("创建聊天图片目录失败:", e)
            return []
        saved = []
        for im in pending:
            src = im.get('path')
            if not src or not os.path.isfile(src):
                continue
            ext = im.get('ext') or 'png'
            base = "%d_%s.%s" % (int(time.time() * 1000), uuid.uuid4().hex[:8], ext)
            dest = os.path.join(session_dir, base)
            try:
                shutil.copyfile(src, dest)
                saved.append({
                    "path": dest,
                    "name": im.get('name', base),
                    "original_bytes": int(im.get('original_bytes', 0) or 0),
                    "final_bytes": int(im.get('final_bytes', 0) or 0) or os.path.getsize(dest),
                    "width": im.get('width'),
                    "height": im.get('height'),
                })
                try:
                    os.remove(src)
                except Exception:
                    pass
            except Exception as e:
                print("保存聊天图片失败:", e)
        return saved

    def _clear_pending_images(self, delete_files=True):
        for im in self.pending_images:
            if delete_files:
                try:
                    p = im.get('path')
                    if p and os.path.isfile(p):
                        os.remove(p)
                except Exception:
                    pass
        self.pending_images = []

    def _cleanup_orphan_pending(self):
        try:
            d = self._pending_images_dir()
            if os.path.isdir(d):
                for fn in os.listdir(d):
                    try:
                        os.remove(os.path.join(d, fn))
                    except Exception:
                        pass
        except Exception:
            pass

    def push_large_image(self, path):
        """返回原图 dataURL（lightbox 用）。"""
        url = _img_to_data_url(path, max_dim=4096, quality=85)
        self._js({"kind": "large_img", "path": path, "url": url})

    # ================== 发送主流程（业务同原生 sendMessage_） ==================
    def handle_send(self, raw_text):
        if self.is_sending:
            return
        raw_text = (raw_text or "").strip()
        pending = list(self.pending_images)
        if not raw_text and not pending:
            return

        session_id = self.current_session_id
        saved_images = self._consume_pending_images(session_id) if pending else []
        has_image = bool(saved_images)
        image_paths = [i['path'] for i in saved_images]
        image_details = [{
            "path": i.get("path"), "name": i.get("name", ""),
            "width": i.get("width"), "height": i.get("height"),
            "original_bytes": i.get("original_bytes", 0),
            "compressed_bytes": i.get("final_bytes", 0),
        } for i in saved_images]
        total_orig_bytes = sum(int(i.get("original_bytes", 0) or 0) for i in saved_images)
        total_comp_bytes = sum(int(i.get("final_bytes", 0) or 0) for i in saved_images)
        display_content = raw_text if raw_text else "[图片]"
        effective_text = raw_text
        image_only = bool(has_image and not raw_text)

        # 清空输入与预览（JS 侧 pending_clear + 自身 pending 已消费）
        self._js({"kind": "pending_clear"})
        self._push_sending(True)

        # 追加用户消息
        user_msg = {"role": "user", "content": display_content}
        if has_image:
            user_msg["images"] = saved_images
        self.chat_history.append(user_msg)
        self._push_msg(len(self.chat_history) - 1)

        # ---- 1. 多轮活跃技能 ----
        active_skill = self.agent_dispatcher.get_active_skill(session_id)
        if active_skill:
            start_time = time.time()
            try:
                if has_image and getattr(active_skill, 'config', {}).get('type') == 'accounting':
                    success, reply, data = active_skill.execute(effective_text, self, images=saved_images)
                else:
                    success, reply, data = active_skill.execute(effective_text, self)
            except Exception as e:
                success = False
                reply = "技能执行异常：%s" % str(e)
            duration_ms = (time.time() - start_time) * 1000
            if reply:
                self.chat_history.append({
                    "role": "assistant", "content": reply,
                    "agent_name": getattr(active_skill, 'display_name', 'PPT'),
                    "status": "completed" if success else "failed",
                })
            self._record_tool_call_audit(
                session_id=session_id, user_input=display_content, reply=reply,
                success=success, duration_ms=duration_ms,
                skill_name=getattr(active_skill, 'display_name', active_skill.__class__.__name__),
                keyword=getattr(active_skill, 'trigger', '@unknown'), agent_model="本地技能",
                raw_response=data if success else None, error_detail=None if success else reply,
                has_image=has_image, image_count=len(saved_images), image_paths=image_paths,
                original_image_bytes=total_orig_bytes, compressed_image_bytes=total_comp_bytes,
                image_details=image_details, method="multi_turn_skill",
                extra_skill=active_skill,
            )
            if not hasattr(active_skill, '_sessions') or session_id not in active_skill._sessions:
                self.agent_dispatcher.clear_active_skill(session_id)
            self.is_sending = False
            self._push_all()
            self._push_sending(False)
            return

        # ---- 2. PPT 技能特殊处理 ----
        ppt_skill = None
        for skill in self.skills:
            if skill.enabled and skill.can_handle(effective_text):
                if skill.__class__.__name__ == 'PPTskill':
                    ppt_skill = skill
                    break
        if ppt_skill:
            start_time = time.time()
            error_detail = None
            try:
                success, reply, data = ppt_skill.execute(effective_text, self)
                if not success:
                    error_detail = reply
            except Exception as e:
                import traceback
                success = False
                error_detail = traceback.format_exc()
                reply = "PPT 技能异常：%s" % str(e)
            duration_ms = (time.time() - start_time) * 1000
            if reply:
                self.chat_history.append({
                    "role": "assistant", "content": reply,
                    "agent_name": "PPT", "status": "completed" if success else "failed",
                })
            self._record_tool_call_audit(
                session_id=session_id, user_input=display_content, reply=reply,
                success=success, duration_ms=duration_ms, skill_name="PPT",
                keyword="@ppt", agent_model="本地技能", raw_response=data if success else None,
                error_detail=error_detail, has_image=has_image, image_count=len(saved_images),
                image_paths=image_paths, original_image_bytes=total_orig_bytes,
                compressed_image_bytes=total_comp_bytes, image_details=image_details,
                method="ppt_skill_command",
            )
            if hasattr(ppt_skill, '_sessions') and session_id in ppt_skill._sessions:
                self.agent_dispatcher.register_active_skill(session_id, ppt_skill)
            self.is_sending = False
            self._save_current_session()
            self._push_all()
            self._push_sending(False)
            return

        # ---- 3. 普通技能 ----
        for skill in self.skills:
            if skill.enabled and skill.can_handle(effective_text):
                _acct_imgs = saved_images if (has_image and getattr(skill, 'config', {}).get('type') == 'accounting') else None
                img_meta = {
                    "has_image": has_image, "image_count": len(saved_images),
                    "image_paths": image_paths,
                    "original_image_bytes": total_orig_bytes,
                    "compressed_image_bytes": total_comp_bytes,
                    "image_details": image_details,
                }
                threading.Thread(target=self._execute_skill_async,
                                 args=(skill, effective_text, _acct_imgs, img_meta), daemon=True).start()
                return

        # ---- 4. 智能技能 ----
        if self.smart_skill:
            asset_keywords = ["录入", "打开看板", "看板", "记录数据"]
            if any(kw in effective_text for kw in asset_keywords):
                self.is_sending = True
                threading.Thread(target=self._execute_smart_async, args=(effective_text,), daemon=True).start()
                return

        # ---- 5. Agent 调度 ----
        agent = self._resolve_api_tool_agent(effective_text)
        if agent is not None:
            dispatch_method = "api_tool_trigger"
            dispatch_keyword = self._api_tool_trigger_matched
            effective_text = self._strip_api_tool_trigger(effective_text)
        else:
            if image_only:
                agent = self.agent_dispatcher.get_default_vision_agent()
                dispatch_method = "image_only_default"
                dispatch_keyword = None
            else:
                agent = self.agent_dispatcher.find_agent_by_keyword(effective_text)
                dispatch_method = "keyword"
                dispatch_keyword = None
                if agent is not None:
                    dispatch_keyword = next((kw for kw in agent.get("trigger_keywords", [])
                                             if kw in effective_text), None)
                else:
                    agent_id = self.agent_dispatcher.identify_agent_by_ai(effective_text)
                    if agent_id:
                        dispatch_method = "ai_intent"
                        agent = self.agent_dispatcher.get_agent_by_id(agent_id)
            if agent is None:
                agent = self.agent_dispatcher.get_agent_by_id("chat")
                dispatch_method = "fallback"
        if agent is None:
            self._append_reply("所有助手都去睡觉了喵...")
            return

        dispatch_info = {"method": dispatch_method, "keyword": dispatch_keyword,
                         "selected_agent": agent["id"]}

        # 先检查工具调用
        tool_success, tool_reply, tool_data, tool_call = self._execute_agent_tool(
            agent, effective_text, saved_images if has_image else None)
        if tool_success or tool_reply is not None:
            reply = tool_reply
            self.chat_history.append({"role": "assistant", "content": reply,
                                      "agent_name": agent['name'], "status": "completed"})
            error_detail = None if tool_success else reply
            self.agent_dispatcher.audit.create_log_entry(
                session_id=self.current_session_id, user_input=display_content,
                dispatch_info=dispatch_info,
                agent_info={"id": agent["id"], "name": agent["name"],
                            "model": agent.get("model", "default")},
                tool_calls=[tool_call] if tool_call else [],
                output_content=reply, output_type="text",
                total_duration_ms=tool_call["duration_ms"] if tool_call else 0,
                status="success" if tool_success else "failed",
                error_detail=error_detail,
                has_image=has_image, image_count=len(saved_images),
                image_paths=image_paths, original_image_bytes=total_orig_bytes,
                compressed_image_bytes=total_comp_bytes, image_details=image_details,
            )
            self.is_sending = False
            self._save_current_session()
            self._push_all()
            self._push_sending(False)
            return

        # ---- 6. 普通对话（闲聊 Agent，多模态）----
        placeholder_index = len(self.chat_history)
        self.chat_history.append({
            "role": "assistant", "content": "", "is_placeholder": True,
            "agent_name": agent['name'], "status": "processing",
        })
        self._push_msg(placeholder_index)
        self.is_sending = True
        _on_token, _on_reasoning, _on_tool_calls = self._make_stream_callbacks(placeholder_index)
        if not get_show_reasoning():
            _on_reasoning = None
        threading.Thread(
            target=self.agent_dispatcher.call_agent,
            args=(agent, effective_text, self, placeholder_index, self.current_session_id, dispatch_info),
            kwargs={'images': saved_images if has_image else None,
                    'has_image': has_image,
                    'image_count': len(saved_images),
                    'image_paths': image_paths,
                    'original_image_bytes': total_orig_bytes,
                    'compressed_image_bytes': total_comp_bytes,
                    'image_details': image_details,
                    'on_token': _on_token,
                    'on_reasoning': _on_reasoning,
                    'on_tool_calls': _on_tool_calls},
            daemon=True,
        ).start()

    # ---- 发送辅助 ----
    def _record_tool_call_audit(self, **kw):
        """技能类路径统一审计（active skill / PPT）。extra_skill 用于活跃技能细节。"""
        session_id = kw["session_id"]
        dispatch_info = {"method": kw["method"], "keyword": kw["keyword"],
                         "skill_name": kw["skill_name"]}
        agent_info = {"id": kw["skill_name"], "name": kw["skill_name"],
                      "model": kw["agent_model"]}
        tool_call = {
            "tool_name": kw["skill_name"],
            "call_time": datetime.now().isoformat(timespec="milliseconds"),
            "parameters": {"user_text": kw["user_input"], "has_image": kw["has_image"]},
            "raw_response": kw["raw_response"],
            "success": kw["success"],
            "error": None if kw["success"] else kw["error_detail"] or kw["reply"],
            "duration_ms": kw["duration_ms"],
        }
        extra_skill = kw.get("extra_skill")
        try:
            self.agent_dispatcher.audit.create_log_entry(
                session_id=session_id, user_input=kw["user_input"],
                dispatch_info=dispatch_info, agent_info=agent_info,
                tool_calls=[tool_call], output_content=kw["reply"],
                output_type="text", total_duration_ms=kw["duration_ms"],
                status="success" if kw["success"] else "failed",
                error_detail=None if kw["success"] else kw["error_detail"] or kw["reply"],
                has_image=kw["has_image"], image_count=kw["image_count"],
                image_paths=kw["image_paths"],
                original_image_bytes=kw["original_image_bytes"],
                compressed_image_bytes=kw["compressed_image_bytes"],
                image_details=kw["image_details"],
                is_reasoning=getattr(extra_skill, "_last_is_reasoning", False) if extra_skill else False,
                reasoning_effort=getattr(extra_skill, "_last_effort", None) if extra_skill else None,
                prompt_tokens=getattr(extra_skill, "_last_prompt", None) if extra_skill else None,
                completion_tokens=getattr(extra_skill, "_last_completion", None) if extra_skill else None,
                total_tokens=getattr(extra_skill, "_last_total", None) if extra_skill else None,
                reasoning_content=getattr(extra_skill, "_last_reasoning", None) if extra_skill else None,
            )
        except Exception as e:
            print("[chat_session] 审计失败:", e)

    def _append_reply(self, reply):
        self.chat_history.append({"role": "assistant", "content": reply})
        self._save_current_session()
        self.is_sending = False
        self._push_all()
        self._push_sending(False)

    def _execute_skill_async(self, skill, text, images=None, img_meta=None):
        """普通技能后台执行（同原生）；完成后主线程回调 onSkillResultJson_。"""
        start_time = time.time()
        _img = img_meta or {}
        tool_call = None
        success = False
        reply = ""
        error_detail = None
        display_name = getattr(skill, 'display_name', None) or skill.__class__.__name__
        try:
            if images:
                success, reply, data = skill.execute(text, self, images=images)
            else:
                success, reply, data = skill.execute(text, self)
            if success and data and hasattr(skill, 'write_records'):
                write_ok, write_err = skill.write_records(data)
                if not write_ok:
                    reply = write_err
                    success = False
                    error_detail = write_err
            duration_ms = (time.time() - start_time) * 1000
        except Exception as e:
            import traceback
            error_detail = traceback.format_exc()
            reply = "技能执行异常：%s" % str(e)
            success = False
            duration_ms = (time.time() - start_time) * 1000
        if not success and not error_detail:
            error_detail = reply
        tool_call = {
            "tool_name": display_name,
            "call_time": datetime.now().isoformat(timespec="milliseconds"),
            "parameters": {"user_text": text},
            "raw_response": None,
            "success": success,
            "error": None if success else reply,
            "duration_ms": duration_ms,
        }
        audit_data = {
            "user_input": text, "skill_name": display_name, "success": success,
            "tool_call": tool_call,
            "dispatch_method": "skill_command",
            "keyword": skill.trigger if hasattr(skill, 'trigger') else display_name,
            "error_detail": error_detail,
            "has_image": _img.get("has_image", False),
            "image_count": _img.get("image_count", 0),
            "image_paths": _img.get("image_paths"),
            "original_image_bytes": _img.get("original_image_bytes", 0),
            "compressed_image_bytes": _img.get("compressed_image_bytes", 0),
            "image_details": _img.get("image_details"),
            "is_reasoning": getattr(skill, "_last_is_reasoning", False),
            "reasoning_effort": getattr(skill, "_last_effort", None),
            "prompt_tokens": getattr(skill, "_last_prompt", None),
            "completion_tokens": getattr(skill, "_last_completion", None),
            "total_tokens": getattr(skill, "_last_total", None),
            "reasoning_content": getattr(skill, "_last_reasoning", None),
        }
        payload = json.dumps({"reply": reply, "audit": audit_data})
        self.performSelectorOnMainThread_withObject_waitUntilDone_(
            'onSkillResultJson:', payload, True)

    def _execute_smart_async(self, text):
        start_time = time.time()
        success = False
        reply = ""
        display_name = "智能录入"
        try:
            config = load_config()
            for asset in config.get("assets", []):
                asset_name = asset.get("name", "")
                if asset_name and asset_name in text:
                    display_name = "智能录入-%s" % asset_name
                    break
        except Exception:
            pass
        try:
            success, reply, _ = self.smart_skill.process(text, self)
            duration_ms = (time.time() - start_time) * 1000
        except Exception as e:
            reply = "智能解析异常：%s" % str(e)
            success = False
            duration_ms = (time.time() - start_time) * 1000
        audit_data = {
            "user_input": text, "skill_name": display_name, "success": success,
            "dispatch_method": "smart_skill", "keyword": "@录入",
            "error_detail": None if success else reply,
        }
        payload = json.dumps({"reply": reply, "audit": audit_data})
        self.performSelectorOnMainThread_withObject_waitUntilDone_(
            'onSkillResultJson:', payload, True)

    def _resolve_api_tool_agent(self, text):
        """文本以某 API-Tool 触发词开头 → 返回 Agent；否则 None。"""
        self._api_tool_trigger_matched = None
        for cmd in self._load_tool_commands():
            if not cmd.get("enabled", True):
                continue
            trig = cmd.get("trigger", "")
            if (text or "").startswith(trig):
                self._api_tool_trigger_matched = trig
                return self.agent_dispatcher.get_agent_by_id(cmd.get("agent"))
        return None

    def _strip_api_tool_trigger(self, text):
        t = getattr(self, "_api_tool_trigger_matched", None)
        if t and (text or "").startswith(t):
            return (text or "")[len(t):].strip()
        return (text or "").strip()

    def _load_tool_commands(self):
        try:
            cfg = load_config()
            raw = cfg.get("tool_commands")
            if not isinstance(raw, list) or not raw:
                return list(_TOOL_COMMANDS_FALLBACK)
            out = []
            for item in raw:
                if not isinstance(item, dict):
                    continue
                trig = (item.get("trigger") or "").strip()
                aid = (item.get("agent") or "").strip()
                if not trig or not aid:
                    continue
                out.append({
                    "trigger": trig, "agent": aid,
                    "description": item.get("description", "") or "",
                    "enabled": bool(item.get("enabled", True)),
                })
            return out if out else list(_TOOL_COMMANDS_FALLBACK)
        except Exception:
            return list(_TOOL_COMMANDS_FALLBACK)

    def _execute_agent_tool(self, agent, text, images=None):
        """Agent 允许的工具 → 匹配 skill 执行（同原生）。"""
        allowed_tools = agent.get("tools", [])
        if not allowed_tools:
            return False, None, None, None
        for tool_id in allowed_tools:
            for skill in self.skills:
                if hasattr(skill, 'config') and skill.config.get("type") == tool_id:
                    start = time.time()
                    display_name = getattr(skill, 'display_name', tool_id)
                    try:
                        if tool_id == 'accounting' and images:
                            success, reply, data = skill.execute(text, self, images=images)
                        else:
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
                            "raw_response": data, "success": success,
                            "error": None if success else reply, "duration_ms": duration,
                        }
                        return success, reply, data, tool_call
                    except Exception as e:
                        duration = (time.time() - start) * 1000
                        tool_call = {
                            "tool_name": display_name,
                            "call_time": datetime.now().isoformat(timespec="milliseconds"),
                            "parameters": {"user_text": text},
                            "raw_response": None, "success": False,
                            "error": str(e), "duration_ms": duration,
                        }
                        return False, "工具执行异常：%s" % str(e), None, tool_call
        return False, None, None, None

    # ================== 流式回调（主线程 selector，推送 JS） ==================
    def _make_stream_callbacks(self, idx):
        def on_token(text):
            self.performSelectorOnMainThread_withObject_waitUntilDone_(
                'onAgentStreamToken:', {"index": idx, "text": text}, False)

        def on_reasoning(text):
            self.performSelectorOnMainThread_withObject_waitUntilDone_(
                'onAgentStreamReasoning:', {"index": idx, "text": text}, False)

        def on_tool_calls(calls):
            # 工具每轮执行完即推前端（后台线程 → 主线程），实现「边执行边显」的卡片流。
            self.performSelectorOnMainThread_withObject_waitUntilDone_(
                'onAgentToolCalls:', {"index": idx, "calls": calls}, False)

        return on_token, on_reasoning, on_tool_calls

    def onAgentStreamToken_(self, info):
        idx = info.get("index")
        text = info.get("text", "")
        if not isinstance(idx, int) or not (0 <= idx < len(self.chat_history)):
            return
        msg = self.chat_history[idx]
        msg["content"] = (msg.get("content") or "") + text
        msg.pop("is_placeholder", None)
        if msg.get("status") == "processing":
            msg["status"] = "streaming"
        self._stream_render(idx)

    def onAgentStreamReasoning_(self, info):
        idx = info.get("index")
        text = info.get("text", "")
        if not isinstance(idx, int) or not (0 <= idx < len(self.chat_history)):
            return
        msg = self.chat_history[idx]
        msg["reasoning"] = (msg.get("reasoning") or "") + text
        self._stream_render(idx)

    def onAgentToolCalls_(self, info):
        """工具循环每轮执行完 → 增量写入 tool_calls 并节流重渲染（agent_dispatcher 经主线程调用）。"""
        idx = info.get("index")
        calls = info.get("calls") or []
        if not isinstance(idx, int) or not (0 <= idx < len(self.chat_history)):
            return
        msg = self.chat_history[idx]
        msg["tool_calls"] = calls
        msg.pop("is_placeholder", None)
        if msg.get("status") == "processing":
            msg["status"] = "streaming"
        self._stream_render(idx)

    def _stream_render(self, idx):
        """流式渲染节流 ≥40ms（同原生），仅推送单条。"""
        now = time.time()
        if now - getattr(self, "_last_stream_render", 0) < 0.04:
            return
        self._last_stream_render = now
        self._push_msg(idx)

    def on_agent_reply(self, reply):
        """call_agent 无占位符完成路径（agent_dispatcher 经主线程调用）。"""
        self.chat_history.append({"role": "assistant", "content": reply})
        self._save_current_session()
        self.is_sending = False
        self._push_all()
        self._push_sending(False)

    def onAgentReplyReplace_(self, info):
        """call_agent 流式完成：替换占位符并保存（agent_dispatcher 经主线程调用）。"""
        reply = info["reply"]
        idx = info["index"]
        if 0 <= idx < len(self.chat_history):
            self.chat_history[idx]["content"] = reply
            self.chat_history[idx]["reasoning"] = info.get("reasoning", "")
            self.chat_history[idx].pop("is_placeholder", None)
            self.chat_history[idx]["status"] = "completed"
        else:
            self.chat_history.append({"role": "assistant", "content": reply,
                                      "reasoning": info.get("reasoning", ""),
                                      "agent_name": "助手", "status": "completed"})
        self._save_current_session()
        self.is_sending = False
        self._push_all()
        self._push_sending(False)

    def onSkillResultJson_(self, json_str):
        """技能后台执行完成（主线程）：追加回复 + 审计。"""
        data = json.loads(json_str)
        reply = data.get("reply", "")
        audit_info = data.get("audit", {})
        skill_name = audit_info.get("skill_name", "本地工具")
        error_detail = audit_info.get("error_detail")
        success = audit_info.get("success", False)
        if not success and not error_detail:
            error_detail = reply
        self.chat_history.append({
            "role": "assistant", "content": reply,
            "agent_name": skill_name, "status": "completed",
        })
        self._save_current_session()
        self.is_sending = False
        dispatch_info = {
            "method": audit_info.get("dispatch_method", "skill"),
            "keyword": audit_info.get("keyword", ""), "selected_agent": skill_name,
        }
        agent_info = {"id": skill_name, "name": skill_name, "model": "本地技能"}
        tool_calls = []
        if audit_info.get("tool_call"):
            tool_calls.append(audit_info["tool_call"])
        try:
            self.agent_dispatcher.audit.create_log_entry(
                session_id=self.current_session_id,
                user_input=audit_info.get("user_input", ""),
                dispatch_info=dispatch_info, agent_info=agent_info,
                tool_calls=tool_calls, output_content=reply, output_type="text",
                total_duration_ms=audit_info.get("tool_call", {}).get("duration_ms", 0),
                status="success" if success else "failed",
                error_detail=error_detail,
                has_image=audit_info.get("has_image", False),
                image_count=audit_info.get("image_count", 0),
                image_paths=audit_info.get("image_paths"),
                original_image_bytes=audit_info.get("original_image_bytes", 0),
                compressed_image_bytes=audit_info.get("compressed_image_bytes", 0),
                image_details=audit_info.get("image_details"),
                is_reasoning=audit_info.get("is_reasoning", False),
                reasoning_effort=audit_info.get("reasoning_effort"),
                prompt_tokens=audit_info.get("prompt_tokens"),
                completion_tokens=audit_info.get("completion_tokens"),
                total_tokens=audit_info.get("total_tokens"),
                reasoning_content=audit_info.get("reasoning_content"),
            )
        except Exception as e:
            print("[chat_session] 技能审计失败:", e)
        self._push_all()
        self._push_sending(False)

    # ================== 外部接口（技能 / 宠物视图兼容） ==================
    def openFile_(self, file_path):
        """技能生成文件后用默认程序打开。"""
        try:
            if file_path:
                AppKit.NSWorkspace.sharedWorkspace().openFile_(file_path)
        except Exception as e:
            print(f"打开文件失败: {e}")

    def _request_ai_raw(self, messages, max_tokens=300, model_name=None):
        """[已废弃] 兼容保留（同原生标注），新代码勿用。"""
        from model_api import call_completion, select_model
        from config import load_models
        models = load_models()
        model = select_model(models, model_name)
        if not model:
            return "ERROR: 未配置可用模型"
        result = call_completion(model, messages, max_tokens=max_tokens, temperature=0.1)
        if not result["ok"]:
            return "ERROR: %s" % result["error"]
        if not result["content"]:
            return "ERROR: API 返回了空内容（reasoning 长度 %s）" % len(result.get("reasoning", ""))
        return result["content"]

    def updatePositionWithPetFrame_side_(self, pet_frame, side):
        """宠物移动时窗口跟随（与原生同语义）。"""
        win = self.window
        if win is None or win is None:
            return
        try:
            screen = AppKit.NSScreen.mainScreen()
            visible = screen.visibleFrame()
            win_size = win.frame().size
            win_w, win_h = win_size.width, win_size.height
            if side == "right":
                chat_x = pet_frame.origin.x + pet_frame.size.width + 10
            else:
                chat_x = pet_frame.origin.x - win_w - 10
            chat_x = max(visible.origin.x, min(chat_x, visible.origin.x + visible.size.width - win_w))
            pet_center_y = pet_frame.origin.y + pet_frame.size.height / 2
            chat_y = max(visible.origin.y,
                         min(pet_center_y - win_h / 2, visible.origin.y + visible.size.height - win_h))
            win.setFrame_display_animate_(
                Foundation.NSMakeRect(chat_x, chat_y, win_w, win_h), True, False)
        except Exception as e:
            print(f"[chat_session] updatePosition 失败: {e}")
