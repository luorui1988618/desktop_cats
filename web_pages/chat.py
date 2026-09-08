# web_pages/chat.py
# 宠物聊天页面（WKWebView 版）—— 页面注册 + 桥接分派。
#
# 渲染：web_ui/chat.html（左侧会话栏 + 消息区 + 输入区）
# 状态：由 chat_session.ChatSession 持有（会话文件 / chat_history / 技能调度 / 图片压缩），
#       页面模块保持无状态，load_data/handle 全部转发给 ctx["session"]。
# 兼容：技能 / agent_dispatcher 把 ChatSession 当作 chat_window 使用（属性与 selector 同名），
#       因此 accounting / ppt / excel / gold_price / agent 调度零改动。
#
# V11.1（2026-09-07）：聊天页右侧主区可内嵌记忆库（iframe srcdoc）。
# 左侧 sidebar 底部新增「记忆库」按钮，funcTab 扩展为 'mem'。
# 路由：
#   action == "memory_payload"  → 把 memory.html 拼装成字符串（含 __PAGE_DATA__）回送前端
#   action == "memory_*"        → 转发到 memory.handle()，frame_id='memFrame'（推送到 iframe）
import os
import re as _re_chat
import sys
import json

from web_pages.base import register_page


def _session(win, ctx):
    try:
        return win._ctx.get("session")
    except Exception:
        return (ctx or {}).get("session")


def load_data(win, controller):
    """注入 window.__PAGE_DATA__（会话列表 + 最近消息窗口 + 命令条 + 头像）。"""
    session = _session(win, controller)
    if session is None:
        return {"pet": {"name": "宠物", "avatar": None, "userAvatar": None,
                        "bubble": [255, 204, 204]},
                "sessions": [], "current": None, "title": "", "messages": [],
                "commands": {"api": [], "skill": []},
                "showReasoning": False, "showToolCalls": True, "maxImages": 5}
    return session.load_data() or {}


# ---------------- V11.1 记忆库嵌入式（iframe srcdoc + 后端转发） ----------------
def _build_memory_html(data):
    """把 web_ui/memory.html 拼成完整 HTML 字符串（含内联 common.css + __PAGE_DATA__）。
    iframe.srcdoc 直接吃这个字符串即可，与 WebPageWindow._build_html_with_data 同模式。
    """
    from web_pages.base import HTML_DIR as _HTML_DIR
    html_path = os.path.join(_HTML_DIR, "memory.html")
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()
    # 1) 内联 common.css（避开 WKWebView loadHTMLString 跨源 stylesheet 拦截）
    css_path = os.path.join(_HTML_DIR, "common.css")
    try:
        with open(css_path, "r", encoding="utf-8") as fc:
            css_text = fc.read()
        css_tag = "<style>\n" + css_text + "\n</style>"
        html, _ = _re_chat.subn(
            r'<link[^>]+href=["\']common\.css["\'][^>]*/?>',
            css_tag, html, count=1, flags=_re_chat.IGNORECASE)
    except Exception:
        pass
    # 2) 注入 __PAGE_DATA__ 到 </head> 前
    inject = "<script>window.__PAGE_DATA__ = %s;</script>" % json.dumps(
        data, ensure_ascii=True)
    return html.replace("</head>", inject + "</head>", 1)


def handle(win, controller, msg):
    """JS bridge 消息 → 路由分派。
    优先级：memory_payload（拉 HTML）> memory 操作（search/browse/tree/fetch_item/reload/close，
    全部转发到 memory.handle() 并把推送目标指向 #memFrame iframe.contentWindow）> chat session。
    iframe 内 messageHandlers.bridge 与父 webview 同源，消息冒泡到父后由本方法统一分发；
    chat.html 自身不发送 search/browse/tree/fetch_item/reload/close 这些 action，
    命名冲突面为零。
    """
    if isinstance(msg, dict):
        action = msg.get("action")
        if action == "memory_payload":
            from web_pages import memory as _mem
            try:
                data = _mem._payload(win, controller) or {}
                html = _build_memory_html(data)
                js = "window.applyMemoryHtml && window.applyMemoryHtml(%s);" % json.dumps(
                    {"html": html}, ensure_ascii=True)
                win._webview.evaluateJavaScript_completionHandler_(js, None)
            except Exception as e:
                import traceback
                traceback.print_exc()
                win._toast("记忆库加载失败: %s" % e, True)
            return
        # iframe 内记忆库操作：原生 action 名直接转发，frame_id='memFrame' 推送到 iframe
        if action in ("search", "browse", "tree", "fetch_item", "reload", "close"):
            from web_pages import memory as _mem
            try:
                _mem.handle(win, controller, msg, frame_id="memFrame")
            except Exception:
                import traceback
                traceback.print_exc()
            return
    # 普通 chat 路由（保持原语义不动）
    session = _session(win, controller)
    if session is not None:
        session.handle_action(msg)


# 聊天窗口物理尺寸——V11 项目域批次①（2026-09-06 用户拍板"按截图实测 1.8×1.5"）：
# 唯一真源 config.get_chat_window_size()；与 chat_window.py 原生回退共用同一段配置。
# 默认 1710×1050，min 800×600；last_* 由 windowWillClose_ 持久化到 config.json。
from config import get_chat_window_size as _cw_size
_cw = _cw_size()
_cw_w = int(_cw.get("width", 1710))
_cw_h = int(_cw.get("height", 1050))
_cw_minw = int(_cw.get("min_width", 800))
_cw_minh = int(_cw.get("min_height", 600))


register_page(
    "chat", "宠物聊天", "chat.html",
    _cw_w, _cw_h, sys.modules[__name__],
    min_width=_cw_minw, min_height=_cw_minh,
)
