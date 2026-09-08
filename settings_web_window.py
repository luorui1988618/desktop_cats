import warnings

warnings.filterwarnings("ignore", message=r".*PyObjCPointer created.*")

import AppKit
import Foundation
import WebKit
import objc
import json
import os
import shutil
import re

from config import load_config, save_config, get_chat_render_window, get_rag_config


# ================== WKWebView 全局设置窗口（试点） ==================
# 说明：UI 层改为 WKWebView 加载本地 HTML（web_ui/settings.html），
#       Python 仅负责：收集配置数据注入页面 + 桥接按钮事件打开本地子窗口。
#       回滚方案：floating_button.openSettings_ 已做 try/except 回退旧窗口。

HTML_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web_ui", "settings.html")


# ================== JS → Python 桥接类 ==================
class _Bridge(AppKit.NSObject):
    """WKScriptMessageHandler 桥接：独立 NSObject 子类（不能混入 formal protocol ——
    本环境 pyobjc 12.2.2 下 protocol 的 metaclass 与 NSObject 冲突，会 metaclass conflict；
    且 PyObjC 对协议方法「方法名即协议」，不声明协议亦可桥接）。
    独立类同时避免 WKWebView retain 窗口造成循环引用。"""

    def initWithWindow_(self, window):
        self = objc.super(_Bridge, self).init()
        if self is None:
            return None
        self._window = window  # 窗口关闭时 cleanupObservers 会置 None 打破循环
        return self

    def userContentController_didReceiveScriptMessage_(self, userContentController, message):
        w = self._window
        if w is not None:
            w._on_bridge_message(message)


class SettingsWebWindow(AppKit.NSWindow):
    """全局设置 —— Web UI 试点版（NSWindow 壳 + WKWebView 内容）。"""

    def initWithController_(self, controller):
        self = objc.super(SettingsWebWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 760, 900),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable
            | AppKit.NSWindowStyleMaskResizable | AppKit.NSWindowStyleMaskMiniaturizable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.controller = controller
        self.setTitle_("全局设置")
        self.setReleasedWhenClosed_(False)
        self._first_key = True
        self._bridge_registered = False

        # 通知监听：任一配置变更 → 重新收集数据推送到页面
        nc = Foundation.NSNotificationCenter.defaultCenter()
        for name in ("ExcelTemplateChanged", "ImageUploadConfigDidChange",
                     "ApiAccountingConfigDidChange", "ApiToolsConfigDidChange",
                     "ApiToolDefDidChange", "ChatShortcutsDidChange",
                     "ChatWindowConfigDidChange", "MemoryRetrievalConfigDidChange",
                     "MemoryProjectConfigDidChange", "MemoryDistillConfigDidChange"):
            nc.addObserver_selector_name_object_(self, "onConfigChanged:", name, None)

        # ---- WKWebView ----
        wkc = WebKit.WKWebViewConfiguration.alloc().init()
        self._bridge = _Bridge.alloc().initWithWindow_(self)
        wkc.userContentController().addScriptMessageHandler_name_(self._bridge, "bridge")
        self._bridge_registered = True

        content_bounds = self.contentView().bounds()
        webview = WebKit.WKWebView.alloc().initWithFrame_configuration_(content_bounds, wkc)
        webview.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        webview.setNavigationDelegate_(self)
        self._webview = webview
        self.setContentView_(webview)

        # 加载本地 HTML
        url = Foundation.NSURL.fileURLWithPath_(HTML_PATH)
        webview.loadFileURL_allowingReadAccessToURL_(url, url.URLByDeletingLastPathComponent())

        self.setDelegate_(self)
        self.center()
        self.makeKeyAndOrderFront_(None)
        self.orderFrontRegardless()
        return self

    # ================== 数据收集（Python → JS） ==================
    @objc.python_method
    def _collect_data(self):
        try:
            config = load_config()
        except Exception:
            config = {}

        data = {}

        # 1/2. 颜色卡
        for key in ("bubble_colors", "badge_text_colors"):
            colors = config.get(key, []) or []
            data["bubble_colors" if key == "bubble_colors" else "badge_colors"] = {
                "count": len(colors),
                "swatches": [c.get("rgb", [200, 200, 200]) for c in colors[:12]],
            }

        # 3. 聊天窗口设置卡（config.chat_render_window，解析唯一真源 config.get_chat_render_window）
        _rw_i, _rw_s = get_chat_render_window()
        data["chat_window"] = {"initial": _rw_i, "load_earlier_step": _rw_s}

        # 4. 记忆检索卡（config.rag；解析唯一真源 config.get_rag_config）
        _rag = get_rag_config()
        data["memory_retrieval"] = {
            "enabled": bool(_rag.get("enabled", False)),
            "corpus_count": len(_rag.get("corpus_dirs") or []),
            "top_k": int(_rag.get("top_k", 5) or 5),
            "embedder": _rag.get("embedder", "tfidf"),
            "max_context_chars": int(_rag.get("max_context_chars", 1500) or 1500),
        }

        # 4b. 项目记忆卡（config.memory.project；唯一真源 config.get_memory_project_config）
        try:
            from config import get_memory_project_config
            _mproj = get_memory_project_config()
        except Exception:
            _mproj = {}
        projects = config.get("projects")
        data["memory_project"] = {
            "enabled": bool(_mproj.get("enabled", True)),
            "distill_every_n_rounds": int(_mproj.get("distill_every_n_rounds", 6) or 6),
            "cooldown_sec": int(_mproj.get("cooldown_sec", 120) or 120),
            "max_chars": int(_mproj.get("max_chars", 6000) or 6000),
            "project_count": len(projects) if isinstance(projects, list) else 0,
        }

        # 4d. 记忆蒸馏与审计卡（config.memory + config.memory.audit；唯一真源 config.get_memory_config / get_memory_audit_config）
        try:
            from config import get_memory_config, get_memory_audit_config
            _md = get_memory_config()
            _ma = get_memory_audit_config()
        except Exception:
            _md, _ma = {}, {}
        data["memory_distill"] = {
            "enabled": bool(_md.get("enabled", True)),
            "distill_every_n_rounds": int(_md.get("distill_every_n_rounds", 10) or 10),
            "notes_max_entries": int(_md.get("notes_max_entries", 20) or 20),
            "audit_enabled": bool(_ma.get("enabled", True)),
        }

        # 5. 模型卡
        models = config.get("models", []) or []
        text_models, vision_models = [], []
        for m in models:
            if (m or {}).get("type") == "embedding":
                continue  # 仅嵌入模型不进聊天/视觉候选
            enabled = bool(m.get("enabled", False))
            if m.get("vision"):
                vtok = m.get("vision_max_reply_tokens") or m.get("max_reply_tokens", 0)
                meta = ("已启用" if enabled else "已禁用") + " · 视觉 " + str(vtok)
                vision_models.append({"name": m.get("name", "未命名"), "enabled": enabled, "meta": meta})
            else:
                meta = ("已启用" if enabled else "已禁用") + " · 回复 " + str(m.get("max_reply_tokens", 30))
                text_models.append({"name": m.get("name", "未命名"), "enabled": enabled, "meta": meta})
        data["models"] = {"text": text_models, "vision": vision_models}

        # 6. 视觉模型图片卡
        img_comp = config.get("image_compression", {}) or {}
        data["image_upload"] = {
            "max_images": config.get("max_images_per_message", 5),
            "max_dimension": img_comp.get("max_dimension", 2048),
            "quality": img_comp.get("jpeg_quality", 80),
            "mb": round(img_comp.get("max_bytes", 5 * 1024 * 1024) / (1024.0 * 1024.0), 1),
        }

        # 7. AI Tool 工具卡
        tool_defs = (config.get("api_tools") or {}).get("tools") or {}
        items = []
        for tn, td in tool_defs.items():
            if isinstance(td, dict):
                items.append({"name": tn, "enabled": bool(td.get("enabled", True))})
        code_tools = []
        try:
            from api_tool_registry import REGISTRY
            code_tools = [n for n in REGISTRY if n not in tool_defs]
        except Exception:
            pass
        data["ai_tools"] = {"items": items, "count": len(items), "code": code_tools}

        # 8. 聊天快捷入口卡
        try:
            from chat_shortcuts import get_chat_shortcuts
            entries = get_chat_shortcuts()
        except Exception:
            entries = []
        api_items = [e for e in entries if e.get("target_type") == "agent_tool" and e.get("enabled", True)]
        skill_items = [e for e in entries if e.get("target_type") == "skill" and e.get("enabled", True)]
        data["chat_shortcuts"] = {
            "api": [{"trigger": e.get("trigger", ""), "target": e.get("target_id", "")} for e in api_items],
            "skills": [{"trigger": e.get("trigger", ""), "label": e.get("label", "")} for e in skill_items],
            "api_count": len(api_items),
            "skill_count": len(skill_items),
        }

        # 9. 本地技能卡（智能录入 assets + 技能参数配置）
        # 两段共用 row() 助手，前端统一渲染为「名称 | 配置」两栏。
        # 计数类元数据（分类数 / 数据源 / 模板数）已移除——这类信息在「配置」弹层中可见，
        # 入口列表只承担职责引导，不重复暴露中间态数字。
        assets = config.get("assets", []) or []
        data["local_skills"] = {
            "assets": [{"name": a.get("name", "未命名"),
                        "indicators": len(a.get("indicators", []) or []),
                        "id": a.get("id", "")} for a in assets],
            "skills": self._compute_skill_meta(config),
        }

        # 10. 多 Agent 卡
        type_map = {"orchestrator": "主Agent", "specialist": "子Agent"}
        think_eff_map = {"low": "低", "medium": "中", "high": "高", "max": "最高"}
        agents = []
        for a in (config.get("agents", []) or []):
            enabled = bool(a.get("enabled", True))
            if a.get("is_reasoning", False):
                eff = think_eff_map.get(a.get("reasoning_effort", "high"), "高")
                think = "开启·" + eff
            else:
                think = "关闭"
            agents.append({
                "id": a.get("id", ""),
                "name": a.get("name", "未命名"),
                "type": type_map.get(a.get("type", ""), "未知"),
                "enabled": enabled,
                "meta": ("已启用" if enabled else "已禁用") + " · 思考: " + think,
            })
        data["agents"] = agents

        # 11. PPT 模板卡
        ppt = config.get("ppt", {}) or {}
        data["ppt"] = [{"name": t.get("name", "未命名"), "file": t.get("file", "")}
                       for t in (ppt.get("templates", []) or [])]

        # 12. Excel 模板卡
        try:
            from excel_report.template_manager import TemplateManager
            template_dir = (config.get("excel_report") or {}).get("template_dir", "excel_templates")
            tm = TemplateManager(template_dir)
            data["excel"] = [{"name": t.get("name", "未命名"), "file": t.get("filename", "")}
                             for t in tm.list_templates()]
        except Exception:
            data["excel"] = []

        # 13. 技能经验库卡（批次③，全局共享；读 assets/shared/experience.json）
        try:
            import experience_store
            _rows = experience_store.items()
            _st = {"total": len(_rows)}
            for _r in _rows:
                _k = _r.get("status") or "candidate"
                _st[_k] = _st.get(_k, 0) + 1
                if _r.get("archived"):
                    _st["archived"] = _st.get("archived", 0) + 1
            data["memory_experience"] = {
                "stats": _st,
                "archive_path": experience_store.archive_path(),
            }
        except Exception:
            data["memory_experience"] = {"stats": {"total": 0},
                                         "archive_path": ""}

        return data

    @objc.python_method
    def _compute_skill_meta(self, config):
        """「技能参数配置」每个技能的关键参数（用户关心的实际配置，非中间态计数）。

        字段严格对应 config 真实 key（不编造）：
        - 记账助手(accounting)   → 执行模式 = skills[].type=="accounting".mode（回退 config["accounting"].parsing_mode）
        - 金价查询(gold_price)   → 缓存时间 = skills[].type=="gold_price".cache_ttl（分钟）
        - 报表生成(excel_report) → 输出目录 = config["excel_report"].output_dir（折叠显示）
        - 账本(api_accounting)   → 账本目录 = config["api_accounting"].target_file 的目录（折叠显示）
        """
        items = []
        skills = config.get("skills") or []

        # 记账助手：执行模式
        acc_skill = next((s for s in skills if s.get("type") == "accounting"), None) or {}
        acc_cfg = config.get("accounting") or {}
        mode = acc_skill.get("mode") or acc_cfg.get("parsing_mode") or "未配置"
        acc_name = acc_skill.get("display_name") or acc_cfg.get("display_name") or "记账助手"
        items.append({
            "name": acc_name,
            "meta": "执行模式：" + str(mode),
            "type": "accounting",
        })

        # 金价查询：缓存时间
        gp = next((s for s in skills if s.get("type") == "gold_price"), None) or {}
        ttl = gp.get("cache_ttl")
        gp_name = gp.get("display_name") or "金价查询"
        cache_txt = ("缓存 " + str(ttl) + " 分钟") if ttl is not None else "未配置缓存"
        items.append({
            "name": gp_name,
            "meta": "缓存时间：" + cache_txt,
            "type": "gold_price",
        })

        # 报表生成：输出目录
        er = config.get("excel_report") or {}
        er_name = er.get("display_name") or "报表生成"
        out_dir = er.get("output_dir") or ""
        out_disp = self._fold_path(out_dir) if out_dir else "未配置"
        items.append({
            "name": er_name,
            "meta": "输出目录：" + out_disp,
            "type": "excel_report",
        })

        # 账本：账本目录（取 target_file 的目录部分，折叠显示）
        aa = config.get("api_accounting") or {}
        book_file = aa.get("target_file") or ""
        book_disp = self._fold_path(os.path.dirname(book_file)) if book_file else "未配置"
        items.append({
            "name": "账本",
            "meta": "账本目录：" + book_disp,
            "type": "api_accounting",
        })

        return items

    @objc.python_method
    def _fold_path(self, p, tail=2, max_len=34):
        """把超长文件路径折叠为『~/…/末尾N段』，避免设置页列表撑破布局。

        - 把 /Users/<user> 替换成 ~
        - 短于 max_len 直接返回
        - 过长则保留 ~ + … + 末尾 tail 段
        """
        if not p:
            return ""
        home = os.path.expanduser("~")
        disp = p.replace(home, "~") if p.startswith(home) else p
        if len(disp) <= max_len:
            return disp
        parts = [x for x in disp.split("/") if x]
        if len(parts) <= tail + 1:
            return disp
        return "/".join(["~", "…"] + parts[-tail:])

    @objc.python_method
    def _push_data(self):
        """把收集到的数据注入页面并触发重渲染。

        必须经 window.refresh()（重取 __SETTINGS_DATA__ 更新 DATA 快照再渲染）；
        直接调 renderSettings() 会读到页面加载时的空 DATA 快照，数据永不显示。
        """
        try:
            js = ("window.__SETTINGS_DATA__ = %s;"
                  "(window.refresh || window.renderSettings)();"
                  % json.dumps(self._collect_data(), ensure_ascii=True))
            self._webview.evaluateJavaScript_completionHandler_(js, None)
        except Exception:
            import traceback
            traceback.print_exc()

    # ================== WebKit 导航回调 ==================
    def webView_didFinishNavigation_(self, webView, navigation):
        self._push_data()

    # ================== JS → Python 桥接 ==================
    @objc.python_method
    def _on_bridge_message(self, message):
        body = message.body()
        if body is None:
            return
        raw = str(body) if not isinstance(body, str) else body
        try:
            msg = json.loads(raw)
        except Exception:
            print(f"[WARN] 桥接消息解析失败: {raw[:200]}")
            return
        try:
            self._dispatch(msg)
        except Exception:
            import traceback
            print(f"[ERROR] 桥接处理失败: {msg}")
            traceback.print_exc()

    @objc.python_method
    def _dispatch(self, msg):
        action = msg.get("action") or "open"
        win = msg.get("win", "")
        if action == "open":
            if win == "color":
                self.openColorEditor_(msg.get("key"))
            elif win == "models":
                self.openModels_()
            elif win == "chat_window":
                self.openChatWindowConfig_()
            elif win == "memory_retrieval":
                self.openMemoryRetrievalConfig_()
            elif win == "memory":
                self.openMemoryPage_()
            elif win == "memory_project":
                self.openMemoryProjectConfig_()
            elif win == "memory_distill":
                self.openMemoryDistillConfig_()
            elif win == "memory_experience":
                self.openMemoryExperienceConfig_()
            elif win == "image_upload":
                self.openImageUploadConfig_()
            elif win == "ai_tool":
                self.openApiToolEditor_()
            elif win == "chat_shortcuts":
                self.openChatShortcuts_()
            elif win == "skill":
                self.openSkillConfig_(msg.get("type"))
            elif win == "asset":
                self.openAssetConfig_(msg.get("id"))
            elif win == "agent":
                self.openAgentConfig_(msg.get("id"))
            elif win == "ppt":
                self.openPPTConfig_(msg.get("index"))
            elif win == "excel":
                self.openExcelConfig_(msg.get("index"))
            else:
                print(f"[WARN] 全局设置未知 win 路由: {win}（页面新卡片但 Python 侧未加载？请重启 App）")
        elif action == "add":
            if win == "agent":
                self.addAgent_()
            elif win == "ppt":
                self.addPPT_()
            elif win == "excel":
                self.addExcelTemplate_()
        elif action == "refresh":
            self._push_data()

    # ================== 打开本地子窗口 ==================
    @objc.python_method
    def _show(self, win):
        if win is not None:
            win.makeKeyAndOrderFront_(None)
            win.orderFrontRegardless()

    @objc.python_method
    def _show_form(self, page_id, extra=None, title=None):
        """打开 schema 驱动的通用 Web 表单窗口（web_form_window）。"""
        from web_form_window import WebFormWindow
        ctx = dict(extra or {})
        ctx["parent_frame"] = self._parent_frame()
        try:
            win = WebFormWindow.alloc().initWithPage_context_(page_id, ctx)
        except Exception:
            import traceback
            traceback.print_exc()
            return None
        self._show(win)
        return win

    @objc.python_method
    def _show_web_page(self, page_id, extra=None):
        """打开批②/③ 通用 Web 页面窗口（web_pages.base.WebPageWindow）。"""
        from web_pages.base import WebPageWindow
        ctx = dict(extra or {})
        ctx["parent_frame"] = self._parent_frame()
        try:
            win = WebPageWindow.alloc().initWithPage_context_(page_id, ctx)
        except Exception:
            import traceback
            traceback.print_exc()
            return None
        self._show(win)
        return win

    @objc.python_method
    def _parent_frame(self):
        """父窗口 frame 展开为 4 元组 (x, y, w, h)。

        不能 tuple(self.frame()) —— PyObjC 对 NSRect 的序列化是 (origin, size) 两个结构体，
        _position_near 里按 4 值解包会 ValueError（所有子窗打开即崩的根因）。"""
        f = self.frame()
        return (f.origin.x, f.origin.y, f.size.width, f.size.height)

    def openColorEditor_(self, key):
        """气泡 / 名牌颜色编辑器 → Web 化。"""
        self._show_web_page("colors", {"color_key": key, "controller": self.controller})

    def openModels_(self, sender=None):
        """模型管理 → Web 化。"""
        self._show_web_page("models", {"controller": self.controller})

    def openChatWindowConfig_(self, sender=None):
        """聊天窗口设置（初始渲染条数 / 滚动补全步长）→ Web 表单窗。"""
        self._show_form("chat_window", {"controller": self.controller})

    def openMemoryRetrievalConfig_(self, sender=None):
        """记忆检索（RAG 混合检索）设置 → Web 表单窗。

        控制聊天时是否把本地 Markdown 记忆语料检索结果注入 system prompt。
        """
        self._show_form("memory_retrieval", {"controller": self.controller})

    @objc.python_method
    def openMemoryPage_(self, sender=None):
        """记忆库（L1/L2/L3 统一语义检索与分层浏览）→ Web 页面窗。"""
        self._show_web_page("memory", {"controller": self.controller})

    def openMemoryProjectConfig_(self, sender=None):
        """项目记忆（项目记录蒸馏参数，批次②收尾）→ Web 表单窗。

        控制归属项目的会话是否蒸馏「项目记录候选」及节奏（每 N 轮 / 冷却 / 采样上限）。
        """
        self._show_form("memory_project", {"controller": self.controller})

    def openMemoryDistillConfig_(self, sender=None):
        """记忆蒸馏与审计（V11 收尾）→ Web 表单窗。

        控制写侧蒸馏本体（启用 / 轮数间隔 / 纪要环形上限）与横切记忆任务审计的总开关；
        保存即时生效（蒸馏下一轮按新 N、审计开关即时启停），无需重启。
        """
        self._show_form("memory_distill", {"controller": self.controller})

    def openMemoryExperienceConfig_(self, sender=None):
        """技能经验库（批次③，全局共享）→ Web 页面窗。

        列表查看蒸馏候选 / 人审定 / 编辑删除 / 归档 Obsidian。
        """
        self._show_web_page("memory_experience", {"controller": self.controller})

    def openImageUploadConfig_(self, sender=None):
        """图片上传约束 → Web 表单窗。"""
        self._show_form("image_upload", {"controller": self.controller})

    def openChatShortcuts_(self, sender=None):
        """聊天快捷入口 → Web 化。"""
        self._show_web_page("chat_shortcuts", {"controller": self.controller})

    def openApiToolEditor_(self, sender=None):
        """AI Tool 工具编辑器 → Web 化。"""
        self._show_web_page("api_tool", {"controller": self.controller})

    def openSkillConfig_(self, skill_type):
        """按 skill.type 打开技能参数配置 → 全部走通用 Web 表单窗。"""
        page_map = {"accounting": "accounting", "gold_price": "gold_price",
                    "excel_report": "excel_report", "api_accounting": "api_accounting"}
        page_id = page_map.get(skill_type)
        if not page_id:
            print(f"[WARN] 未知技能类型: {skill_type}")
            return
        ctx = {"controller": self.controller}
        if skill_type in ("accounting", "gold_price"):
            skills = load_config().get("skills", []) or []
            idx = next((i for i, s in enumerate(skills) if s.get("type") == skill_type), -1)
            ctx["skill_index"] = idx
        self._show_form(page_id, ctx)

    def openAssetConfig_(self, asset_id):
        """资产指标配置（智能录入）→ Web 化。"""
        self._show_web_page("assets", {"asset_id": asset_id, "controller": self.controller})

    def openAgentConfig_(self, agent_id):
        """Agent 配置 → Web 化。"""
        if not agent_id:
            return
        self._show_web_page("agent", {"agent_id": agent_id, "controller": self.controller})

    def openPPTConfig_(self, index):
        """PPT 模板编辑 → Web 化。"""
        if index is None:
            return
        self._show_web_page("ppt", {"template_index": int(index), "controller": self.controller})

    def openExcelConfig_(self, index):
        """Excel 模板配置 → Web 化。"""
        if index is None:
            return
        try:
            self._show_web_page("excel_template", {"template_index": int(index), "controller": self.controller})
        except Exception:
            import traceback
            traceback.print_exc()

    # ================== 新增类操作 ==================
    # ⚠️ 这些方法由 WKWebView 桥接回调触发：**禁止同步 runModal**——
    # 桥接回调栈里跑 modal session 会死锁主线程（app 假死、所有点击失效）。
    # 一律改用 beginSheet…completionHandler 异步模态，逻辑放 completion 里续跑。
    def addAgent_(self, sender=None):
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("新增 Agent")
        alert.addButtonWithTitle_("创建")
        alert.addButtonWithTitle_("取消")

        view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 300, 100))
        id_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 75, 60, 24))
        id_label.setStringValue_("ID:")
        id_label.setBezeled_(False)
        id_label.setDrawsBackground_(False)
        id_label.setEditable_(False)
        view.addSubview_(id_label)
        id_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(65, 72, 220, 24))
        view.addSubview_(id_input)

        name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 45, 60, 24))
        name_label.setStringValue_("名称:")
        name_label.setBezeled_(False)
        name_label.setDrawsBackground_(False)
        name_label.setEditable_(False)
        view.addSubview_(name_label)
        name_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(65, 42, 220, 24))
        view.addSubview_(name_input)

        type_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 15, 60, 24))
        type_label.setStringValue_("类型:")
        type_label.setBezeled_(False)
        type_label.setDrawsBackground_(False)
        type_label.setEditable_(False)
        view.addSubview_(type_label)
        type_popup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(65, 10, 150, 24))
        type_popup.addItemsWithTitles_(["子Agent", "主Agent"])
        view.addSubview_(type_popup)

        alert.setAccessoryView_(view)
        # 控件引用挂到窗口实例，避免 completion 执行前被 GC（NSView 弱持有）
        self._agent_dlg = {"id": id_input, "name": name_input, "type": type_popup}

        def _after_modal(code):
            dlg = getattr(self, "_agent_dlg", None)
            self._agent_dlg = None
            if dlg is None:
                return
            if code != AppKit.NSAlertFirstButtonReturn:
                return
            agent_id = dlg["id"].stringValue().strip()
            agent_name = dlg["name"].stringValue().strip()
            if not agent_id or not agent_name:
                return
            agent_type = "specialist" if dlg["type"].indexOfSelectedItem() == 0 else "orchestrator"
            new_agent = {
                "id": agent_id, "name": agent_name, "type": agent_type,
                "description": "", "enabled": True, "model": "default",
                "tools": [],
                "trigger_keywords": [] if agent_type == "specialist" else None,
                "routing_threshold": 0.7 if agent_type == "orchestrator" else None,
            }
            config = load_config()
            agents = config.get("agents", []) or []
            agents.append(new_agent)
            config["agents"] = agents
            save_config(config)
            self._push_data()

        alert.beginSheetModalForWindow_completionHandler_(self, _after_modal)

    @objc.python_method
    def _extract_ppt_layouts(self, file_path):
        from pptx import Presentation
        import logging
        logger = logging.getLogger(__name__)
        try:
            prs = Presentation(file_path)
        except Exception as e:
            logger.error(f"无法打开模板文件 {file_path}: {e}")
            return []
        layouts = []
        for layout in prs.slide_layouts:
            placeholders = []
            for ph in layout.placeholders:
                default_text = ph.text if ph.has_text_frame else ""
                if default_text.strip():
                    first_line = default_text.strip().split("\n")[0].strip()
                    keywords = [first_line] if first_line else []
                else:
                    keywords = []
                placeholders.append({
                    "idx": ph.placeholder_format.idx, "type": str(ph.placeholder_format.type),
                    "name": ph.name, "left": ph.left, "top": ph.top,
                    "width": ph.width, "height": ph.height,
                    "default_text": default_text, "keywords": keywords,
                })
            layouts.append({"layout_name": layout.name, "keywords": [], "placeholders": placeholders})
        return layouts

    def addPPT_(self, sender=None):
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setCanChooseFiles_(True)
        panel.setAllowedFileTypes_(["pptx"])
        panel.setAllowsMultipleSelection_(False)

        def _after_panel(code):
            if code != AppKit.NSModalResponseOK:
                return
            urls = panel.URLs()
            if not urls or len(urls) == 0:
                return
            file_path = urls[0].path()
            config = load_config()
            ppt_conf = config.setdefault("ppt", {})
            template_dir = ppt_conf.get("template_dir", "ppt_templates")
            os.makedirs(template_dir, exist_ok=True)
            base_name = os.path.splitext(os.path.basename(file_path))[0]
            tmpl_name = re.sub(r'[\\/*?:"<>|]', "_", base_name)
            tmpl_subdir = os.path.join(template_dir, tmpl_name)
            os.makedirs(tmpl_subdir, exist_ok=True)
            dest = os.path.join(tmpl_subdir, "template.pptx")
            shutil.copy(file_path, dest)
            layouts = self._extract_ppt_layouts(dest)
            config_file_rel = f"{tmpl_name}/config.json"
            config_file_abs = os.path.join(template_dir, config_file_rel)
            if not os.path.exists(config_file_abs):
                with open(config_file_abs, "w", encoding="utf-8") as f:
                    json.dump({"name": tmpl_name, "layouts": layouts}, f,
                              ensure_ascii=False, indent=2)
            templates = ppt_conf.setdefault("templates", [])
            templates.append({"name": tmpl_name, "file": f"{tmpl_name}/template.pptx",
                              "config_file": config_file_rel})
            save_config(config)
            self._push_data()
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_("模板已添加")
            alert.setInformativeText_(
                f"模板“{tmpl_name}”已保存，建议进入“配置”点击“刷新缩略图”生成版式预览。")
            alert.addButtonWithTitle_("好的")
            alert.beginSheetModalForWindow_completionHandler_(self, lambda _code: None)

        panel.beginSheetModalForWindow_completionHandler_(self, _after_panel)

    def addExcelTemplate_(self, sender=None):
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setCanChooseFiles_(True)
        panel.setAllowedFileTypes_(["xlsx", "xls"])
        panel.setAllowsMultipleSelection_(False)

        def _finish_added(file_path, tmpl_name):
            """成功新增后的收尾（sheet 弹出 + 刷新）。"""
            self._push_data()
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_("模板已添加")
            alert.setInformativeText_(f"模板“{tmpl_name}”已保存")
            alert.addButtonWithTitle_("好的")
            alert.beginSheetModalForWindow_completionHandler_(self, lambda _code: None)

        def _after_panel(code):
            if code != AppKit.NSModalResponseOK:
                return
            urls = panel.URLs()
            if not urls or len(urls) == 0:
                return
            file_path = urls[0].path()
            config = load_config()
            excel_conf = config.setdefault("excel_report", {})
            template_dir = excel_conf.get("template_dir", "excel_templates")
            base_name = os.path.splitext(os.path.basename(file_path))[0]
            tmpl_name = re.sub(r'[\\/*?:"<>|]', "_", base_name)
            from excel_report.template_manager import TemplateManager
            tm = TemplateManager(template_dir)
            existing = tm.get_template_by_name(tmpl_name)
            if not existing:
                tm.add_template(file_path, tmpl_name, overwrite=False)
                Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
                    "ExcelTemplateChanged", None)
                _finish_added(file_path, tmpl_name)
                return
            # 已存在 → sheet 询问是否覆盖
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_(f"模板「{tmpl_name}」已存在")
            alert.setInformativeText_("是否用新文件覆盖旧模板？")
            alert.addButtonWithTitle_("覆盖")
            alert.addButtonWithTitle_("取消")

            def _after_confirm(confirm_code):
                if confirm_code != AppKit.NSAlertFirstButtonReturn:
                    return
                tm.add_template(file_path, tmpl_name, overwrite=True)
                Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
                    "ExcelTemplateChanged", None)
                _finish_added(file_path, tmpl_name)

            alert.beginSheetModalForWindow_completionHandler_(self, _after_confirm)

        panel.beginSheetModalForWindow_completionHandler_(self, _after_panel)

    # ================== 窗口事件 ==================
    def onConfigChanged_(self, notification):
        """任一配置变更通知 → 重推数据刷新页面。"""
        self._push_data()

    def windowDidBecomeKey_(self, notification):
        """子配置窗口关闭回到本窗口时刷新页面数据。"""
        if self._first_key:
            self._first_key = False
            return
        self._push_data()

    def windowWillClose_(self, notification):
        self.performSelectorOnMainThread_withObject_waitUntilDone_(
            "cleanupObservers:", None, False)

    def cleanupObservers_(self, _):
        """移除通知监听与桥接 handler，打破 WKWebView 的 retain 循环。"""
        try:
            if self._bridge_registered:
                self._webview.configuration().userContentController() \
                    .removeScriptMessageHandlerForName_("bridge")
                self._bridge_registered = False
                self._bridge = None  # 释放桥接对窗口的引用
            Foundation.NSNotificationCenter.defaultCenter().removeObserver_(self)
            self.setDelegate_(None)
        except Exception:
            import traceback
            traceback.print_exc()
