# web_pages/base.py
# ------------------------------------------------------------
# 批②/③ 通用 WebPageWindow 骨架。
# 每页：page_id → (title, html 文件名, w, h, page_module)
#   page_module 提供 load_data(win, controller) -> dict
#             handle(win, controller, msg)
# 注入：loadHTMLString 预嵌入 window.__PAGE_DATA__（与 WebFormWindow 同模式）
# 桥接：{"action": "...", ...} → page_module.handle
# ------------------------------------------------------------
import warnings

warnings.filterwarnings("ignore", message=r".*PyObjCPointer created.*")

import json
import os

import AppKit
import Foundation
import WebKit
import objc

HTML_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web_ui")


# ================== JS → Python 桥接 ==================
class _PageBridge(AppKit.NSObject):
    def initWithWindow_(self, window):
        self = objc.super(_PageBridge, self).init()
        if self is None:
            return None
        self._window = window
        return self

    def userContentController_didReceiveScriptMessage_(self, userContentController, message):
        w = self._window
        if w is not None:
            w._on_bridge_message(message)


# ================== 页面注册表 ==================
PAGE_REGISTRY = {}


def register_page(page_id, title, html_filename, width, height, module,
                  min_width=None, min_height=None):
    """page_module = sys.modules[__name__]（在该文件底部调用时 module 已有 load_data/handle）。

    min_width / min_height 为可选：默认 480×360；聊天页传 800×600（config.chat_window）。
    """
    PAGE_REGISTRY[page_id] = {
        "id": page_id,
        "title": title,
        "html": html_filename,
        "width": width,
        "height": height,
        "min_width": min_width if min_width is not None else 480,
        "min_height": min_height if min_height is not None else 360,
        "module": module,
    }


# ================== 窗口 ==================
class WebPageWindow(AppKit.NSWindow):
    """通用 Web 页面窗口：渲染 web_ui/<page>.html 并桥接 page_module.handle。"""

    def initWithPage_context_(self, page_id, ctx=None):
        spec = PAGE_REGISTRY.get(page_id)
        if spec is None:
            raise ValueError(f"未注册 Web 页: {page_id}")
        w, h = spec["width"], spec["height"]
        self = objc.super(WebPageWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, w, h),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable
            | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered, False)
        if self is None:
            return None
        self._page_id = page_id
        self._spec = spec
        self._ctx = ctx or {}
        self._ctx.setdefault("controller", self._ctx.get("controller"))
        self.setTitle_(spec["title"])
        self.setReleasedWhenClosed_(False)
        # 最小尺寸约束：来自 register_page(..., min_width, min_height)，
        # 缺省 480×360（其它 Web 页兼容），聊天页传 800×600。
        try:
            min_w = int(spec.get("min_width", 480))
            min_h = int(spec.get("min_height", 360))
        except (TypeError, ValueError):
            min_w, min_h = 480, 360
        self.setMinSize_(Foundation.NSMakeSize(min_w, min_h))
        self._bridge_registered = False
        # web 版异步确认弹窗的 token 调度：{token: {"on_yes":..,"on_no":..,"danger":bool}}
        self._confirm_tokens = {}
        self._confirm_seq = 0

        wkc = WebKit.WKWebViewConfiguration.alloc().init()
        self._bridge = _PageBridge.alloc().initWithWindow_(self)
        wkc.userContentController().addScriptMessageHandler_name_(self._bridge, "bridge")
        self._bridge_registered = True

        content_bounds = self.contentView().bounds()
        webview = WebKit.WKWebView.alloc().initWithFrame_configuration_(content_bounds, wkc)
        webview.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        self._webview = webview
        self.setContentView_(webview)

        html = self._build_html_with_data()
        base = Foundation.NSURL.fileURLWithPath_(HTML_DIR)
        webview.loadHTMLString_baseURL_(html, base)

        self.setDelegate_(self)
        parent_frame = self._ctx.get("parent_frame")
        if parent_frame:
            self._position_near(parent_frame)
        else:
            self.center()
        self.makeKeyAndOrderFront_(None)
        self.orderFrontRegardless()
        return self

    # ---------- 注入数据 / 重载 ----------
    @objc.python_method
    def _build_html_with_data(self):
        """组装页面：内联 common.css（避开 WKWebView loadHTMLString 跨源 stylesheet 拦截）
        + 预嵌入 window.__PAGE_DATA__，最后交给 webview 渲染。
        """
        import re as _re
        html_path = os.path.join(HTML_DIR, self._spec["html"])
        with open(html_path, "r", encoding="utf-8") as f:
            html = f.read()
        # 1) 内联 common.css：替换 <link rel="stylesheet" href="common.css">（若有）
        css_path = os.path.join(HTML_DIR, "common.css")
        try:
            with open(css_path, "r", encoding="utf-8") as fc:
                css_text = fc.read()
            css_tag = "<style>\n" + css_text + "\n</style>"
            html, n = _re.subn(
                r'<link[^>]+href=["\']common\.css["\'][^>]*/?>',
                css_tag, html, count=1, flags=_re.IGNORECASE)
            # 若 HTML 本来就没有 link（如 form.html 内联），跳过即可
        except Exception:
            n = 0
        # 2) 注入数据
        module = self._spec["module"]
        data = module.load_data(self, self._ctx.get("controller")) or {}
        inject = "<script>window.__PAGE_DATA__ = %s;</script>" % json.dumps(
            data, ensure_ascii=True)
        # 3) 通用确认弹层（删除等危险操作必须走它；WKWebView 无 confirm/prompt 支持）
        #    - 支持 danger:true 切 btn-danger-solid（粉）
        #    - 支持 token：点按钮时若带 token 则走桥接回调通知 Python
        #      （用于 Python 侧 _confirm_sheet 的 web 版异步确认）
        # 3) 通用确认弹层（删除等危险操作必须走它；WKWebView 无 confirm/prompt 支持）
        #    - 自带【自愈式 watchdog】：每 800ms 检查意外的 [data-wb-mask="1"] 残留，
        #      配合 ESC / Cmd+. 强制 hide，避免桥接异常时 mask 卡死导致按钮不可点。
        #    - 支持 danger:true 切 btn-danger-solid（粉）
        #    - 支持 token：点按钮时若带 token 则走桥接回调通知 Python
        #      （用于 Python 侧 _confirm_sheet 的 web 版异步确认）
        helper = (
            "<script>"
            "(function(){"
            "var _m=null,_okCb=null;"
            "function box(){"
            "if(_m)return _m;"
            "var d=document.createElement('div');d.className='wb-mask';"
            "d.setAttribute('data-wb-mask','1');"  # 自家标记，便于 watchdog 精准清理
            "d.innerHTML='<div class=\"wb-dialog\">'"
            "+'<div class=\"wb-title\"></div>'"
            "+'<div class=\"wb-msg\"></div>'"
            "+'<div class=\"wb-btns\">'"
            "+'<button type=\"button\" class=\"btn btn-default wb-cancel\">取消</button>'"
            "+'<button type=\"button\" class=\"btn wb-ok\">确认</button>'"
            "+'</div></div>';"
            "d.addEventListener('click',function(e){"
            "var c=e.target.closest?e.target.closest('.wb-cancel'):null;"
            "if(c){hide();finish(false);}"
            "});"
            "var ok=d.querySelector('.wb-ok');"
            "ok.addEventListener('click',function(){hide();finish(true);});"
            "function finish(yes){"
            "var cb=_okCb;_okCb=null;"
            "if(cb){if(yes){if(cb.onOk)cb.onOk();}else{if(cb.onCancel)cb.onCancel();}"
            "if(cb.token&&window.webkit&&window.webkit.messageHandlers&&window.webkit.messageHandlers.bridge){"
            "window.webkit.messageHandlers.bridge.postMessage("
            "JSON.stringify({action:'__confirm_result__',token:cb.token,yes:yes}));"
            "}}}"
            "_m=d;return d;}"
            "function hide(){if(_m&&_m.parentNode)_m.parentNode.removeChild(_m);_m=null;}"
            # ========== 自愈式 watchdog（2026-09-03 增）：周期性兜底清理 ==========
            # 场景兜底：若 showConfirm 调用后 Python 的 on_yes/on_no 异常、或 bridge postMessage
            # 抛错、未来某次改动误把 mask 残留——UI 会进入「mask 仍显示但事件链路不通」的
            # 不可点状态。这里每 800ms 检查：自家创建的 .wb-mask[data-wb-mask="1"] 节点，若
            # 当前 _okCb 为空（即 mask 已无对应回调在等），主动清掉。
            # 同时 ESC / Cmd+. 全程强制 hide+sweep，避免 sheet 死锁。
            "function sweep(){try{"
            "var stale=document.querySelectorAll('.wb-mask[data-wb-mask=\"1\"]');"
            "stale.forEach(function(n){"
            "if(!_okCb&&n.parentNode){n.parentNode.removeChild(n);if(_m===n)_m=null;}"
            "});"
            "}catch(e){}}"
            "setInterval(sweep,800);"
            "document.addEventListener('keydown',function(e){"
            "if(e.key==='Escape'||(e.key==='.'&&(e.metaKey||e.ctrlKey))){hide();sweep();}"
            "},true);"
            "window.showConfirm=function(o){"
            "o=o||{};"
            "var d=box();"
            "var t=d.querySelector('.wb-title'),msg=d.querySelector('.wb-msg'),ok=d.querySelector('.wb-ok');"
            "t.textContent=o.title||'请确认';"
            "msg.textContent=o.message||'';"
            "ok.textContent=o.okText||'确认';"
            "ok.className='btn wb-ok'+(o.danger?' btn-danger-solid':' btn-primary');"
            "_okCb={onOk:o.onOk,onCancel:o.onCancel,token:o.token||null};"
            "document.body.appendChild(d);"
            "setTimeout(function(){ok.focus();},0);"
            "return d;};"
            "})();"
            "</script>"
        )
        # 通用选区复制（⌘C/⌃C）：base.py 统一注入，覆盖所有 Web 页面，
        # 无需各 HTML 重复实现。逻辑：排除输入框/可编辑区自身选区、任意非空文本
        # 选区 → execCommand('copy') + toast（优先 window.showToast，缺则自建一次性 toast）。
        # 只接管复制；粘贴交由各页专属逻辑（聊天页 ⌘V/⌃V 输入框读板回填）。
        copy_helper = (
            "<script>"
            "(function(){"
            "if(window.__globalCopyBound__)return;window.__globalCopyBound__=true;"
            "function txt(){var s=window.getSelection();return (s&&!s.isCollapsed)?(s.toString()||''):'';}"
            "function editing(t){if(!t||!t.tagName)return false;var g=t.tagName;"
            "if(g==='TEXTAREA'||g==='INPUT'){try{return t.selectionStart!=null&&t.selectionEnd!=null&&t.selectionStart!==t.selectionEnd;}catch(e){return false;}}"
            "if(t.isContentEditable)return true;return false;}"
            "function toast(m,err){"
            "if(window.showToast){try{window.showToast(m,!!err);return;}catch(e){}}"
            "var el=document.createElement('div');el.textContent=m;"
            "el.style.cssText='position:fixed;left:50%;bottom:24px;transform:translateX(-50%);"
            "background:rgba(0,0,0,.78);color:#fff;padding:6px 14px;border-radius:6px;"
            "font-size:13px;z-index:99999;pointer-events:none;opacity:0;transition:opacity .18s';"
            "if(err)el.style.background='rgba(200,40,40,.85)';"
            "document.body.appendChild(el);requestAnimationFrame(function(){el.style.opacity='1';});"
            "setTimeout(function(){el.style.opacity='0';setTimeout(function(){if(el.parentNode)el.parentNode.removeChild(el);},200);},1500);}"
            "document.addEventListener('keydown',function(e){"
            "if(e.isComposing)return;"
            "if(!(e.metaKey||e.ctrlKey)||e.altKey)return;"
            "var k=(e.key||'').toLowerCase();"
            "if(k!=='c')return;"
            "if(editing(e.target))return;"
            "var t=txt();if(!t)return;"
            "e.preventDefault();"
            "var ok=false;try{ok=document.execCommand('copy');}catch(err){ok=false;}"
            "if(ok){toast('已复制');}else{toast('复制失败，请右键复制',true);}"
            "});"
            "})();"
            "</script>"
        )
        html = html.replace("</body>", helper + copy_helper + "</body>", 1)
        # 若内联 CSS 注入了 <style>...</style>，在 </head> 前合并；否则按原逻辑
        if n == 0:
            return html.replace("</head>", inject + "</head>", 1)
        return html.replace("</head>", inject + "</head>", 1)

    @objc.python_method
    def _reload(self):
        try:
            html = self._build_html_with_data()
            base = Foundation.NSURL.fileURLWithPath_(HTML_DIR)
            self._webview.loadHTMLString_baseURL_(html, base)
        except Exception:
            import traceback
            traceback.print_exc()

    @objc.python_method
    def _toast(self, text, is_error=False):
        try:
            js = "window.showToast && window.showToast(%s, %s);" % (
                json.dumps(str(text)), "true" if is_error else "false")
            self._webview.evaluateJavaScript_completionHandler_(js, None)
        except Exception:
            pass

    @objc.python_method
    def _close(self, delay_ms=0):
        if delay_ms > 0:
            self.performSelector_withObject_afterDelay_("delayedClose:", None, delay_ms / 1000.0)
        else:
            self.orderOut_(None)

    # ---------- 桥接回调安全模态（禁止 runModal） ----------
    # WKWebView 的 script message handler 回调栈里同步 runModal 会死锁主线程
    # （modal session 无法呈现 → app 假死 → 所有点击失效）。
    # 统一走 beginSheet…completionHandler 异步 sheet，逻辑在 completion 里续跑。
    @objc.python_method
    def _alert_sheet(self, title, message="", ok_title="确定", on_close=None):
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(str(title))
        if message:
            alert.setInformativeText_(str(message))
        alert.addButtonWithTitle_(str(ok_title))
        cb = on_close if on_close is not None else (lambda code: None)
        alert.beginSheetModalForWindow_completionHandler_(self, cb)

    @objc.python_method
    def _confirm_sheet(self, title, message="", ok_title="确认", on_yes=None,
                       on_no=None, danger=False):
        """走前端 web 版确认弹窗（与新框架样式一致，danger=True 显示粉按钮）。
        异步：点击后通过桥接回调触发 on_yes / on_no，原 NSAlert sheet 已弃用
        （弹窗样式与全局新框架割裂，且 WKWebView 上下文下 NSAlert 看起来突兀）。"""
        self._confirm_seq += 1
        token = "cfm_%d" % self._confirm_seq
        self._confirm_tokens[token] = {"on_yes": on_yes, "on_no": on_no, "danger": danger}
        try:
            payload = json.dumps({
                "title": title, "message": message, "okText": ok_title,
                "danger": danger, "token": token,
            }, ensure_ascii=True)
            js = "window.showConfirm && window.showConfirm(%s);" % payload
            self._webview.evaluateJavaScript_completionHandler_(js, None)
        except Exception:
            import traceback
            traceback.print_exc()
            # 前端未就绪时降级：直接当作取消，避免误删
            try:
                del self._confirm_tokens[token]
            except KeyError:
                pass
            if on_no:
                on_no()

    @objc.python_method
    def _pick_file_sheet(self, allowed_types=None, choose_dirs=False, on_pick=None):
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setAllowsMultipleSelection_(False)
        panel.setCanChooseFiles_(not choose_dirs)
        panel.setCanChooseDirectories_(choose_dirs)
        panel.setCanCreateDirectories_(choose_dirs)
        if allowed_types:
            panel.setAllowedFileTypes_(allowed_types)

        def _cb(code):
            if code == AppKit.NSModalResponseOK:
                urls = panel.URLs()
                if urls and len(urls) > 0 and on_pick:
                    on_pick(urls[0].path())

        panel.beginSheetModalForWindow_completionHandler_(self, _cb)

    def delayedClose_(self, _):
        self.orderOut_(None)

    def webView_didFinishNavigation_(self, webView, navigation):
        # 页面就绪后把 first responder 交给 WKWebView：
        # JS 的 focus() 只影响 DOM 焦点，若 NSWindow 的 first responder 不在 WKWebView，
        # 键盘事件（含 ⌘C/⌘V 复制粘贴）就不会送达 —— 这里确保响应链落在 webview 上。
        # （本 App 无主菜单/Edit 菜单，复制粘贴依赖 WKWebView 直接收到按键事件，故必须保证响应链）
        try:
            if webView is not None:
                self.makeFirstResponder_(webView)
        except Exception:
            pass

    # ---------- 桥接消息 ----------
    @objc.python_method
    def _on_bridge_message(self, message):
        body = message.body()
        if body is None:
            return
        raw = str(body) if not isinstance(body, str) else body
        try:
            msg = json.loads(raw)
        except Exception:
            return
        # 内置消息：web 版确认弹窗结果（_confirm_sheet 异步回传）
        if isinstance(msg, dict) and msg.get("action") == "__confirm_result__":
            token = msg.get("token")
            yes = bool(msg.get("yes"))
            entry = self._confirm_tokens.pop(token, None) if token else None
            if entry is not None:
                try:
                    if yes:
                        if entry.get("on_yes"):
                            entry["on_yes"]()
                    else:
                        if entry.get("on_no"):
                            entry["on_no"]()
                except Exception:
                    import traceback
                    traceback.print_exc()
            return
        try:
            self._spec["module"].handle(self, self._ctx.get("controller"), msg)
        except Exception:
            import traceback
            traceback.print_exc()
            self._toast("操作失败，请查看控制台", True)

    # ---------- 定位 ----------
    @objc.python_method
    def _position_near(self, parent_frame):
        px, py, pw, ph = parent_frame
        w, h = self.frame().size.width, self.frame().size.height
        x, y = px + 56, py - 48
        try:
            vf = AppKit.NSScreen.mainScreen().visibleFrame()
            if x + w > vf.origin.x + vf.size.width or y < vf.origin.y:
                x, y = (vf.origin.x + vf.size.width - w) / 2, (vf.origin.y + vf.size.height - h) / 2
        except Exception:
            pass
        self.setFrameOrigin_(Foundation.NSMakePoint(x, y))

    # ---------- 窗口清理 ----------
    def windowWillClose_(self, notification):
        self.performSelectorOnMainThread_withObject_waitUntilDone_(
            "cleanupObservers:", None, False)

    def cleanupObservers_(self, _):
        try:
            if self._bridge_registered:
                self._webview.configuration().userContentController() \
                    .removeScriptMessageHandlerForName_("bridge")
                self._bridge_registered = False
                self._bridge = None
            Foundation.NSNotificationCenter.defaultCenter().removeObserver_(self)
            self.setDelegate_(None)
        except Exception:
            import traceback
            traceback.print_exc()
