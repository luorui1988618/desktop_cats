# web_form_window.py
# 通用 Web 表单配置窗口（schema 驱动 · WKWebView）
# ------------------------------------------------------------
# 批①：5 个「纯表单型」下级配置页共用 web_ui/form.html。
#   Python 侧只注册一份 schema（sections/fields + load/save/notify），
#   引擎负责：收集数据注入表单 → 渲染 → 收集控件值 → 校验保存 → 广播通知 → 关闭。
# 回滚：settings_web_window.py 的 openXXX_ 可改回旧窗口类。
#
# 字段类型（渲染用，save 侧自由解析）：
#   switch / text / number / select / textarea / file / dir / note / divider
# file/dir 类型带「选择…」按钮 → 桥接弹原生 NSOpenPanel 回填（保留原生对话框）。

import warnings

warnings.filterwarnings("ignore", message=r".*PyObjCPointer created.*")

import json
import os

import AppKit
import Foundation
import objc
import WebKit

from config import load_config, save_config

HTML_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web_ui", "form.html")


# ================== JS → Python 桥接 ==================
class _FormBridge(AppKit.NSObject):
    """独立 NSObject（方法名即协议，无需声明 WKScriptMessageHandler protocol）。"""

    def initWithWindow_(self, window):
        self = objc.super(_FormBridge, self).init()
        if self is None:
            return None
        self._window = window
        return self

    def userContentController_didReceiveScriptMessage_(self, userContentController, message):
        w = self._window
        if w is not None:
            w._on_bridge_message(message)


# ================== 工具 ==================
def _skill_values(cfg, skill_type, fallback):
    """按 type 在 skills 里找配置；找不到返回 fallback 的浅拷贝。"""
    for s in cfg.get("skills", []) or []:
        if s.get("type") == skill_type:
            return s
    return dict(fallback)


def _skill_index(cfg, skill_type):
    for i, s in enumerate(cfg.get("skills", []) or []):
        if s.get("type") == skill_type:
            return i
    return -1


def _parse_cat_lines(text):
    """「分类: 子1, 子2」行式解析（兼容中英文逗号/冒号），供记账分类使用。"""
    result = {}
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        sep = ":" if ":" in line else ("：" if "：" in line else None)
        if not sep:
            continue
        cat, subs_str = line.split(sep, 1)
        cat = cat.strip()
        if not cat:
            continue
        subs = [s.strip() for s in subs_str.replace("，", ",").split(",") if s.strip()]
        if subs:
            result[cat] = subs
    return result


# ================== 页面 schema 注册 ==================
# 每页: id/title/width/height/notify/sections/load/save
#   load(cfg, ctx) -> dict[str, value]          （value 渲染到控件）
#   save(cfg, values, ctx)                      （写 cfg；校验失败 raise ValueError）
#   ctx: {"skill_index": n, "controller": …}    可选

_DEFAULT_GOLD = {
    "type": "gold_price", "enabled": True, "trigger": "@金价", "cache_ttl": 600,
    "sources_text": ("MetalPrice|https://api.metalpriceapi.com/v1/latest?api_key=1f7d6caa0573701bec65cc8f81342fa2"
                     "&base=USD&currencies=XAU,CNY|| (1 / data['rates']['XAU']) / 31.1035 * data['rates']['CNY']"),
    "usage": "查询国内现货和国际金价（延迟24小时，每日7:59更新）。\n直接输入 @金价 即可，无需参数。",
}

_DEFAULT_ACCOUNTING = {
    "type": "accounting", "enabled": True, "trigger": "@记账", "mode": "hybrid",
    "prompt_template": "你是一个记账助手。今天是 {today}。分类列表：{categories}。从用户输入提取信息，"
                       "输出 JSON：{\"date\":\"...\", \"type\":\"支出/收入\", \"category\":\"...\", "
                       "\"subcategory\":\"...\", \"amount\":..., \"note\":\"...\"}",
    "target_file": "~/Documents/记账.md",
    "usage": "@记账 <日期> <支出/收入> <分类> <子分类> <金额> [备注]\n示例：@记账 2026-06-24 支出 日常花费 餐饮 50 午餐\nAI模式：@记账 今天午饭花了50元",
}

# 空分类时兜底（对齐旧窗口行为）
_DEFAULT_EXP_CATS = {
    "日常花费": ["胡强", "饮料", "文具", "餐饮", "超市", "交通", "大餐", "日用", "生活服务", "AI", "零食", "服饰", "玩具", "医疗", "娱乐"],
    "特殊花费": ["车", "学校", "礼品", "医疗", "宠物", "水费", "电费", "宽带"],
}
_DEFAULT_INC_CATS = {
    "工作收入": ["工资", "奖金", "补贴"],
    "投资收入": ["股票", "基金", "利息"],
    "其他收入": ["红包", "退款", "兼职"],
}

FORM_PAGES = {}


def _register(spec):
    FORM_PAGES[spec["id"]] = spec
    return spec


# ---------- 1. 图片上传（全局视觉图片默认值） ----------
def _load_img(cfg, ctx):
    comp = cfg.get("image_compression", {}) or {}
    max_bytes = comp.get("max_bytes", 5 * 1024 * 1024)
    return {
        "max_images": cfg.get("max_images_per_message", 5),
        "max_dim": comp.get("max_dimension", 2048),
        "mb": "%.2f" % (max_bytes / (1024.0 * 1024.0)),
        "quality": comp.get("jpeg_quality", 80),
    }


def _save_img(cfg, values, ctx):
    errors = []
    try:
        max_images = int(str(values.get("max_images") or "").strip())
        if not (1 <= max_images <= 30):
            errors.append("单次最多图片数需在 1–30 之间")
    except ValueError:
        errors.append("单次最多图片数需为整数（1–30）")

    try:
        max_dim = int(str(values.get("max_dim") or "").strip())
        if not (64 <= max_dim <= 8192):
            errors.append("最大边长需在 64–8192 像素之间")
    except ValueError:
        errors.append("最大边长需为整数（64–8192）")

    try:
        mb = float(str(values.get("mb") or "").strip())
        if not (0.1 <= mb <= 100):
            errors.append("超限提示体积需在 0.1–100 MB 之间")
    except ValueError:
        errors.append("超限提示体积需为数字（0.1–100）")

    try:
        quality = int(str(values.get("quality") or "").strip())
        if not (1 <= quality <= 100):
            errors.append("压缩质量需在 1–100 之间")
    except ValueError:
        errors.append("压缩质量需为整数（1–100）")

    if errors:
        raise ValueError("\n".join(errors))

    cfg["max_images_per_message"] = max_images
    comp = cfg.get("image_compression", {}) or {}
    comp["max_dimension"] = max_dim
    comp["max_bytes"] = int(round(mb * 1024 * 1024))
    comp["jpeg_quality"] = quality
    cfg["image_compression"] = comp


_register({
    "id": "image_upload", "title": "视觉模型图片（全局默认值）", "width": 600, "height": 560,
    "notify": "ImageUploadConfigDidChange",
    "load": _load_img, "save": _save_img,
    "sections": [{
        "title": "压缩与限额",
        "fields": [
            {"type": "note",
             "text": "发送给视觉模型的图片会先压缩（有损：缩放 + JPEG）。以下为<b>全局默认值</b>；"
                     "单个 Agent 可在「Agent 配置」中开启视觉后单独覆盖，不覆盖即使用此处默认。"},
            {"key": "max_images", "type": "number", "label": "单次最多图片数", "min": 1, "max": 30,
             "hint": "一次发送最多包含的图片数（建议 5）"},
            {"key": "max_dim", "type": "number", "label": "最大边长（像素）", "min": 64, "max": 8192,
             "hint": "图片最长边超过此值会等比缩小以节省 token（建议 2048）"},
            {"key": "mb", "type": "number", "label": "超限提示体积（MB）", "min": 0.1, "max": 100, "step": "0.1",
             "hint": "压缩后仍超过此体积会弹窗提示，但不影响发送（建议 5.00）"},
            {"key": "quality", "type": "number", "label": "压缩质量（1-100）", "min": 1, "max": 100,
             "hint": "JPEG 压缩质量，越高越清晰但体积越大（建议 80）"},
        ],
    }],
})

# ---------- 2. 聊天窗口设置（全局设置页第 3 卡） ----------
# 渲染窗口 = chat_session.load_data/switch_session/load_earlier 的下发条数。
# 解析（缺省回落/钳制）唯一真源在 config.get_chat_render_window()；
# 本 spec 仅做表单载入/保存，与 config 层共用同一组 config.chat_render_window 字段。
def _load_chat_window(cfg, ctx):
    rw = cfg.get("chat_render_window") or {}
    return {
        "initial": rw.get("initial", 40),
        "load_earlier_step": rw.get("load_earlier_step", 30),
    }


def _save_chat_window(cfg, values, ctx):
    errors = []
    try:
        initial = int(str(values.get("initial") or "").strip())
        if not (1 <= initial <= 500):
            errors.append("初始渲染条数需在 1–500 之间")
    except ValueError:
        errors.append("初始渲染条数需为整数（1–500）")
    try:
        step = int(str(values.get("load_earlier_step") or "").strip())
        if not (1 <= step <= 500):
            errors.append("滚动补全步长需在 1–500 之间")
    except ValueError:
        errors.append("滚动补全步长需为整数（1–500）")
    if errors:
        raise ValueError("\n".join(errors))
    cfg["chat_render_window"] = {"initial": initial, "load_earlier_step": step}


_register({
    "id": "chat_window", "title": "聊天窗口设置", "width": 600, "height": 500,
    "notify": "ChatWindowConfigDidChange",
    "load": _load_chat_window, "save": _save_chat_window,
    "sections": [{
        "title": "消息加载方式",
        "fields": [
            {"type": "note",
             "text": "进入 / 切换 / 删除会话时，窗口先渲染最近 <b>初始渲染条数</b> 条消息；"
                     "在顶部继续上滑时每次再补 <b>滚动补全步长</b> 条更早消息，直至全部加载完。"
                     "<br>改后对之后打开 / 切换的会话生效（会话打开时读取配置，无需重启 App）。"},
            {"key": "initial", "type": "number", "label": "初始渲染条数", "min": 1, "max": 500,
             "hint": "打开 / 切换会话时一次性渲染最近 N 条（默认 40；更长历史由滚动补齐）"},
            {"key": "load_earlier_step", "type": "number", "label": "滚动补全步长", "min": 1, "max": 500,
             "hint": "上滑到顶时每次再补 N 条更早消息（默认 30）"},
        ],
    }],
})

# ---------- 2b. 记忆检索（RAG 混合检索） ----------
def _load_memory_retrieval(cfg, ctx):
    """读取 config.rag（解析唯一真源 config.get_rag_config，缺失回落默认）。"""
    try:
        from config import get_rag_config
        rag = get_rag_config()
    except Exception:
        rag = {}
    dirs = rag.get("corpus_dirs") or []
    return {
        "enabled": bool(rag.get("enabled", False)),
        "corpus_text": "\n".join(str(d) for d in dirs),
        "top_k": rag.get("top_k", 5),
        "max_context_chars": rag.get("max_context_chars", 1500),
    }


def _save_memory_retrieval(cfg, values, ctx):
    """保存 config.rag。语料目录按行解析；数值做范围校验（配置归配置，不硬编码）。"""
    errors = []
    raw = str(values.get("corpus_text") or "")
    dirs = [ln.strip() for ln in raw.replace("\r", "\n").split("\n") if ln.strip()]
    try:
        top_k = int(str(values.get("top_k") or "").strip())
        if not (1 <= top_k <= 20):
            errors.append("召回条数需在 1–20 之间")
    except ValueError:
        errors.append("召回条数需为整数（1–20）")
    try:
        max_chars = int(str(values.get("max_context_chars") or "").strip())
        if not (200 <= max_chars <= 6000):
            errors.append("注入长度上限需在 200–6000 之间")
    except ValueError:
        errors.append("注入长度上限需为整数（200–6000）")
    if errors:
        raise ValueError("\n".join(errors))
    rag = cfg.get("rag") if isinstance(cfg.get("rag"), dict) else {}
    rag["enabled"] = bool(values.get("enabled"))
    rag["corpus_dirs"] = dirs
    rag["top_k"] = top_k
    rag["max_context_chars"] = max_chars
    rag.setdefault("embedder", "tfidf")
    rag.setdefault("cache_dir", "memory_retrieval/.cache")
    cfg["rag"] = rag


_register({
    "id": "memory_retrieval", "title": "记忆检索设置", "width": 640, "height": 620,
    "notify": "MemoryRetrievalConfigDidChange",
    "load": _load_memory_retrieval, "save": _save_memory_retrieval,
    "sections": [{
        "title": "开关",
        "fields": [
            {"key": "enabled", "type": "switch", "label": "启用记忆检索",
             "hint": "开启后，每次发消息会用当前问题去检索下方语料目录，把最相关的片段连同出处注入给模型作为参考"},
        ],
    }, {
        "title": "语料来源",
        "fields": [
            {"type": "note",
             "text": "每行填一个目录（支持 <code>~</code> 开头），会递归读取其中的 <code>.md</code> 文件。"
                     "检索结果只读，<b>不会修改你的 Markdown</b>。"
                     "<br>保存后下次发消息生效；语料内容有变动会自动重建索引。"},
            {"key": "corpus_text", "type": "textarea", "label": "语料目录", "rows": 6, "mono": True,
             "hint": "建议放「长期有效、值得被反复引用」的笔记；临时草稿不要放进语料"},
        ],
    }, {
        "title": "召回与注入",
        "fields": [
            {"key": "top_k", "type": "number", "label": "召回条数", "min": 1, "max": 20,
             "hint": "每次最多取回几条相关片段（默认 5；调大会更全但更占上下文）"},
            {"key": "max_context_chars", "type": "number", "label": "注入长度上限", "min": 200, "max": 6000,
             "hint": "注入给模型的记忆文本总字符上限（默认 1500），超出部分截断，避免挤占对话"},
        ],
    }],
})

# ---------- 2c. 项目记忆（项目记录蒸馏参数，批次②收尾） ----------
# 写侧本体默认开（与 rag 读侧解耦）；项目蒸馏唯一真源 config.get_memory_project_config()。
def _load_memory_project(cfg, ctx):
    """读取 config.memory.project（唯一真源 config.get_memory_project_config）。"""
    try:
        from config import get_memory_project_config
        m = get_memory_project_config()
    except Exception:
        m = {}
    return {
        "enabled": bool(m.get("enabled", True)),
        "distill_every_n_rounds": m.get("distill_every_n_rounds", 6),
        "cooldown_sec": m.get("cooldown_sec", 120),
        "max_chars": m.get("max_chars", 6000),
    }


def _save_memory_project(cfg, values, ctx):
    """保存 config.memory.project（深合并，保留 memory 段其它子段 distill/audit/experience…）。"""
    errors = []
    try:
        rounds = int(str(values.get("distill_every_n_rounds") or "").strip())
        if not (1 <= rounds <= 100):
            errors.append("轮数间隔需在 1–100 之间")
    except ValueError:
        errors.append("轮数间隔需为整数（1–100）")
    try:
        cooldown = int(str(values.get("cooldown_sec") or "").strip())
        if not (0 <= cooldown <= 3600):
            errors.append("冷却时长需在 0–3600 秒之间")
    except ValueError:
        errors.append("冷却时长需为整数（0–3600）")
    try:
        max_chars = int(str(values.get("max_chars") or "").strip())
        if not (500 <= max_chars <= 20000):
            errors.append("采样上限需在 500–20000 之间")
    except ValueError:
        errors.append("采样上限需为整数（500–20000）")
    if errors:
        raise ValueError("\n".join(errors))
    memory = cfg.get("memory") if isinstance(cfg.get("memory"), dict) else {}
    proj = memory.get("project") if isinstance(memory.get("project"), dict) else {}
    proj["enabled"] = bool(values.get("enabled"))
    proj["distill_every_n_rounds"] = rounds
    proj["cooldown_sec"] = cooldown
    proj["max_chars"] = max_chars
    memory["project"] = proj
    cfg["memory"] = memory


_register({
    "id": "memory_project", "title": "项目记忆设置", "width": 640, "height": 660,
    "notify": "MemoryProjectConfigDidChange",
    "load": _load_memory_project, "save": _save_memory_project,
    "sections": [{
        "title": "开关",
        "fields": [
            {"key": "enabled", "type": "switch", "label": "启用项目记录蒸馏",
             "hint": "归属项目的会话在聊天中会蒸馏出「项目记录候选」（分类：修改/重构/顽固BUG/非代码排查/决策/产物），供在聊天窗中栏审阅与归档。只影响带项目归属的会话，普通聊天不受影响"},
        ],
    }, {
        "title": "蒸馏节奏",
        "fields": [
            {"type": "note",
             "text": "候选在聊天窗中栏「项目记录候选」区审阅：确认后可按<b>每项目独立的归档文件</b>（<code>notes_file</code>，编辑项目时配置）一键归档，<b>只追加、不改写</b>。"
                     "蒸馏<b>成功才推进水位</b>，失败冷却后自然重试。"},
            {"key": "distill_every_n_rounds", "type": "number", "label": "轮数间隔 N", "min": 1, "max": 100,
             "hint": "会话内每积累 N 个提问轮次，蒸馏一次最近 N 轮的增量（默认 6）"},
            {"key": "cooldown_sec", "type": "number", "label": "蒸馏冷却（秒）", "min": 0, "max": 3600,
             "hint": "同一项目同一会话两次蒸馏的最短间隔，防频繁触发（默认 120；模型调用失败另有 60s 冷却）"},
        ],
    }, {
        "title": "采样",
        "fields": [
            {"key": "max_chars", "type": "number", "label": "采样上限（字）", "min": 500, "max": 20000,
             "hint": "单次给蒸馏模型的对话文本预算，超出截取最近内容（默认 6000；会话很长时调大覆盖更完整）"},
        ],
    }],
})

# ---------- 2d. 记忆蒸馏与审计（V11 收尾：蒸馏/审计开关 + N 值 + 纪要上限 可视化） ----------
# 写侧本体默认开（与 rag 读侧解耦）；审计为全局横切总开关。唯一真源 config.get_memory_config / get_memory_audit_config。
def _load_memory_distill(cfg, ctx):
    """读取 config.memory + config.memory.audit（唯一真源 config.get_memory_config / get_memory_audit_config）。"""
    try:
        from config import get_memory_config, get_memory_audit_config
        m = get_memory_config()
        a = get_memory_audit_config()
    except Exception:
        m, a = {}, {}
    return {
        "enabled": bool(m.get("enabled", True)),
        "distill_every_n_rounds": int(m.get("distill_every_n_rounds", 10) or 10),
        "notes_max_entries": int(m.get("notes_max_entries", 20) or 20),
        "audit_enabled": bool(a.get("enabled", True)),
    }


def _save_memory_distill(cfg, values, ctx):
    """保存 config.memory（深合并，保留 audit/experience/project 子段）。"""
    errors = []
    try:
        rounds = int(str(values.get("distill_every_n_rounds") or "").strip())
        if not (1 <= rounds <= 100):
            errors.append("蒸馏轮数间隔需在 1–100 之间")
    except ValueError:
        errors.append("蒸馏轮数间隔需为整数（1–100）")
    try:
        cap = int(str(values.get("notes_max_entries") or "").strip())
        if not (1 <= cap <= 100):
            errors.append("纪要环形上限需在 1–100 之间")
    except ValueError:
        errors.append("纪要环形上限需为整数（1–100）")
    if errors:
        raise ValueError("\n".join(errors))
    memory = cfg.get("memory") if isinstance(cfg.get("memory"), dict) else {}
    memory["enabled"] = bool(values.get("enabled"))
    memory["distill_every_n_rounds"] = rounds
    memory["notes_max_entries"] = cap
    audit = memory.get("audit") if isinstance(memory.get("audit"), dict) else {}
    audit["enabled"] = bool(values.get("audit_enabled"))
    memory["audit"] = audit
    cfg["memory"] = memory


_register({
    "id": "memory_distill", "title": "记忆蒸馏与审计设置", "width": 640, "height": 600,
    "notify": "MemoryDistillConfigDidChange",
    "load": _load_memory_distill, "save": _save_memory_distill,
    "sections": [{
        "title": "开关",
        "fields": [
            {"key": "enabled", "type": "switch", "label": "启用记忆蒸馏（写侧本体）",
             "hint": "会话每 N 轮 / 结束时会蒸馏出「用户画像候选」与「会话纪要」写入记忆库。与读侧 RAG 检索解耦，默认开启"},
            {"key": "audit_enabled", "type": "switch", "label": "启用记忆任务审计",
             "hint": "把记忆相关操作（画像增改 / 纪要追加 / 蒸馏 / 检索命中 / 经验增改）记录到审计库，可在审计日志页「记忆任务」分类查看。默认开启"},
        ],
    }, {
        "title": "蒸馏节奏",
        "fields": [
            {"key": "distill_every_n_rounds", "type": "number", "label": "轮数间隔 N", "min": 1, "max": 100,
             "hint": "会话内每积累 N 个提问轮次，蒸馏一次最近 N 轮的增量（默认 10）"},
            {"key": "notes_max_entries", "type": "number", "label": "纪要环形上限", "min": 1, "max": 100,
             "hint": "「上次聊过…」短程回忆保留的最近纪要条数，超出淘汰最老（默认 20）"},
        ],
    }],
})

# ---------- 3. 金价技能 ----------
def _load_gold(cfg, ctx):
    s = _skill_values(cfg, "gold_price", _DEFAULT_GOLD)
    return {
        "trigger": s.get("trigger", "@金价"),
        "enabled": bool(s.get("enabled", True)),
        "cache_ttl": s.get("cache_ttl", 600),
        "sources_text": s.get("sources_text", "") or "\n".join(
            f"{x.get('name','')}|{x.get('url','')}|{x.get('key','')}|{x.get('formula','')}"
            for x in (s.get("sources", []) or [])),
        "usage": s.get("usage", _DEFAULT_GOLD["usage"]),
    }


def _save_gold(cfg, values, ctx):
    trigger = str(values.get("trigger") or "").strip()
    if not trigger:
        raise ValueError("触发词不能为空")
    try:
        cache_ttl = int(str(values.get("cache_ttl") or "600").strip())
        if cache_ttl < 0:
            raise ValueError
    except ValueError:
        raise ValueError("缓存时间需为非负整数（秒）")
    skill_cfg = _skill_values(cfg, "gold_price", _DEFAULT_GOLD)
    skill_cfg["trigger"] = trigger
    skill_cfg["enabled"] = bool(values.get("enabled"))
    skill_cfg["cache_ttl"] = cache_ttl
    skill_cfg["sources_text"] = str(values.get("sources_text") or "").strip()
    skill_cfg["usage"] = str(values.get("usage") or "").strip()
    idx = _skill_index(cfg, "gold_price")
    if idx < 0:
        cfg.setdefault("skills", []).append(skill_cfg)
    else:
        cfg["skills"][idx] = skill_cfg


_register({
    "id": "gold_price", "title": "金价配置", "width": 680, "height": 800,
    "notify": None,
    "load": _load_gold, "save": _save_gold,
    "sections": [
        {
            "title": "基本",
            "fields": [
                {"key": "trigger", "type": "text", "label": "触发词",
                 "hint": "聊天输入 @金价 触发，可直接修改"},
                {"key": "enabled", "type": "switch", "label": "启用技能"},
                {"key": "cache_ttl", "type": "number", "label": "缓存时间（秒）", "min": 0,
                 "hint": "两次查询间的缓存秒数，默认 600"},
            ],
        },
        {
            "title": "数据源",
            "fields": [
                {"key": "sources_text", "type": "textarea", "label": "数据源配置", "rows": 9, "mono": True,
                 "placeholder": "每行：名称|URL|Key|计算公式，Key 可空\n"
                                "示例：MetalPrice|https://api.metalpriceapi.com/v1/latest?api_key=xxx&base=USD&currencies=XAU,CNY|| (1/data['rates']['XAU'])/31.1035*data['rates']['CNY']",
                 "hint": "每行一个数据源：名称|URL|Key|公式（Key 可空）。多个源会自动加权/回退。"},
            ],
        },
        {
            "title": "使用说明",
            "fields": [
                {"key": "usage", "type": "textarea", "label": "使用说明", "rows": 4,
                 "hint": "展示给模型的使用说明文本"},
            ],
        },
    ],
})

# ---------- 3. Excel 报表技能 ----------
def _load_excel_report(cfg, ctx):
    ec = cfg.get("excel_report", {}) or {}
    return {
        "trigger": ec.get("trigger", "@报表"),
        "display_name": ec.get("display_name", "报表生成"),
        "template_dir": ec.get("template_dir", "excel_templates"),
        "data_dir": ec.get("data_dir", "excel_data"),
        "output_dir": ec.get("output_dir", "~/Desktop/报表输出"),
        "default_format": ec.get("default_format", "md"),
    }


def _save_excel_report(cfg, values, ctx):
    trigger = str(values.get("trigger") or "").strip()
    if not trigger:
        raise ValueError("触发词不能为空")
    ec = cfg.setdefault("excel_report", {})
    ec["trigger"] = trigger
    ec["display_name"] = str(values.get("display_name") or "").strip() or "报表生成"
    ec["template_dir"] = str(values.get("template_dir") or "").strip() or "excel_templates"
    ec["data_dir"] = str(values.get("data_dir") or "").strip() or "excel_data"
    ec["output_dir"] = str(values.get("output_dir") or "").strip() or "~/Desktop/报表输出"
    ec["default_format"] = str(values.get("default_format") or "md").strip()
    # 同步 skills[].trigger / display_name（保持旧行为）
    for skill in cfg.get("skills", []) or []:
        if skill.get("type") == "excel_report":
            skill["trigger"] = trigger
            skill["display_name"] = ec["display_name"]
            break


_register({
    "id": "excel_report", "title": "报表生成配置", "width": 680, "height": 780,
    "notify": None,
    "load": _load_excel_report, "save": _save_excel_report,
    "sections": [
        {
            "title": "基本",
            "fields": [
                {"key": "trigger", "type": "text", "label": "触发词", "hint": "聊天输入 @报表 触发"},
                {"key": "display_name", "type": "text", "label": "显示名称"},
            ],
        },
        {
            "title": "存储路径",
            "fields": [
                {"key": "template_dir", "type": "dir", "label": "模板目录",
                 "hint": "Excel 模板存放目录（相对项目根）"},
                {"key": "data_dir", "type": "dir", "label": "数据目录"},
                {"key": "output_dir", "type": "dir", "label": "输出目录",
                 "hint": "生成报表的输出目录，支持 ~"},
                {"key": "default_format", "type": "select", "label": "默认输出格式",
                 "options": [{"label": "md", "value": "md"}, {"label": "xlsx", "value": "xlsx"},
                             {"label": "json", "value": "json"}, {"label": "csv", "value": "csv"}]},
            ],
        },
        {
            "title": "使用说明（只读）",
            "fields": [
                {"type": "note", "mono": True,
                 "text": "@报表 列表                       查看所有模板\n"
                        "@报表 上传模板 /path/to/模板.xlsx     上传新模板\n"
                        "@报表 配置 模板名 格式=md 路径=~/output  修改模板配置\n"
                        "@报表 删除模板 模板名               删除模板\n"
                        "@报表 上传数据 /path/to/数据.xlsx     上传数据\n"
                        "@报表 生成 模板名                   生成报表\n"
                        "@报表 模板名                        快捷选择模板\n\n"
                        "输出格式：xlsx / md / json / csv"},
            ],
        },
    ],
})

# ---------- 4. AI 记账工具（API-Tool） ----------
def _load_api_accounting(cfg, ctx):
    ac = cfg.get("api_accounting", {}) or {}
    target_file = ac.get("target_file") or (cfg.get("accounting", {}) or {}).get("target_file", "")
    cats = ac.get("categories", {}) or {}
    return {
        "enabled": bool(ac.get("enabled", True)),
        "target_file": target_file or "",
        "categories": json.dumps(cats, ensure_ascii=False, indent=2) if cats else "",
    }


def _save_api_accounting(cfg, values, ctx):
    target_file = str(values.get("target_file") or "").strip()
    if not target_file:
        raise ValueError("账本路径不能为空（可与 @记账 复用同一文件）")
    raw_cats = str(values.get("categories") or "").strip()
    cats = {}
    if raw_cats:
        try:
            parsed = json.loads(raw_cats)
        except Exception as e:
            raise ValueError(f"分类 JSON 解析失败：{e}")
        if not isinstance(parsed, dict):
            raise ValueError("分类配置必须是 JSON 对象（{} 包裹）")
        cats = parsed
    ac = cfg.setdefault("api_accounting", {})
    ac["enabled"] = bool(values.get("enabled"))
    ac["target_file"] = target_file
    ac["categories"] = cats


_register({
    "id": "api_accounting", "title": "AI 记账工具（API-Tool）配置", "width": 680, "height": 760,
    "notify": "ApiAccountingConfigDidChange",
    "pick_filters": {"target_file": ["md", "markdown"]},
    "load": _load_api_accounting, "save": _save_api_accounting,
    "sections": [
        {
            "title": "基本",
            "fields": [
                {"type": "note",
                 "text": "此工具由模型通过 <code>tool_calls</code> 写入账本，与本地 @记账 互不复用逻辑。"
                         "账本默认复用 @记账 同本账；分类留空则自动回退 @记账 的分类配置。"},
                {"key": "enabled", "type": "switch", "label": "启用工具"},
                {"key": "target_file", "type": "file", "label": "账本路径", "kind": "md",
                 "hint": "写入的账本文件（.md），可与 @记账 同一文件"},
            ],
        },
        {
            "title": "分类配置（可选）",
            "fields": [
                {"key": "categories", "type": "textarea", "label": "分类 JSON", "rows": 8, "mono": True,
                 "placeholder": '示例：{"支出": {"日常花费": ["餐饮","交通"]}, "收入": {"工作收入": ["工资"]}}',
                 "hint": "留空则回退 @记账 的分类配置。格式：{类型: {一级: [二级]}}"},
            ],
        },
    ],
})

# ---------- 5. 本地记账技能 ----------
def _load_accounting(cfg, ctx):
    s = _skill_values(cfg, "accounting", _DEFAULT_ACCOUNTING)
    cats = s.get("categories", {}) or {}
    exp = cats.get("支出", {}) or {}
    inc = cats.get("收入", {}) or {}
    fmt = lambda d: "\n".join(f"{k}: {', '.join(v)}" for k, v in d.items())
    return {
        "trigger": s.get("trigger", "@记账"),
        "enabled": bool(s.get("enabled", True)),
        "mode": s.get("mode", "hybrid"),
        "target_file": s.get("target_file", "~/Documents/记账.md"),
        "prompt_template": s.get("prompt_template", _DEFAULT_ACCOUNTING["prompt_template"]),
        "exp_text": fmt(exp),
        "inc_text": fmt(inc),
        "usage": s.get("usage", _DEFAULT_ACCOUNTING["usage"]),
    }


def _save_accounting(cfg, values, ctx):
    trigger = str(values.get("trigger") or "").strip()
    if not trigger:
        raise ValueError("触发词不能为空")
    target_file = str(values.get("target_file") or "").strip()
    if not target_file:
        raise ValueError("目标文件路径不能为空")
    expense_cats = _parse_cat_lines(values.get("exp_text")) or _DEFAULT_EXP_CATS
    income_cats = _parse_cat_lines(values.get("inc_text")) or _DEFAULT_INC_CATS
    skill_cfg = _skill_values(cfg, "accounting", _DEFAULT_ACCOUNTING)
    skill_cfg["trigger"] = trigger
    skill_cfg["enabled"] = bool(values.get("enabled"))
    skill_cfg["mode"] = str(values.get("mode") or "hybrid").strip()
    skill_cfg["target_file"] = target_file
    skill_cfg["prompt_template"] = str(values.get("prompt_template") or "").strip()
    skill_cfg["usage"] = str(values.get("usage") or "").strip()
    skill_cfg["categories"] = {"支出": expense_cats, "收入": income_cats}
    idx = _skill_index(cfg, "accounting")
    if idx < 0:
        cfg.setdefault("skills", []).append(skill_cfg)
    else:
        cfg["skills"][idx] = skill_cfg


_register({
    "id": "accounting", "title": "记账配置（本地技能）", "width": 720, "height": 920,
    "notify": None,
    "load": _load_accounting, "save": _save_accounting,
    "sections": [
        {
            "title": "基本",
            "fields": [
                {"key": "trigger", "type": "text", "label": "触发词", "hint": "聊天输入 @记账 触发"},
                {"key": "enabled", "type": "switch", "label": "启用技能"},
                {"key": "mode", "type": "select", "label": "执行模式",
                 "options": [{"label": "规则解析", "value": "rule_based"},
                             {"label": "AI 解析", "value": "ai"},
                             {"label": "混合解析", "value": "hybrid"}],
                 "hint": "混合 = 规则优先、AI 兜底"},
                {"key": "target_file", "type": "text", "label": "目标文件路径",
                 "hint": "账本 md 文件路径（支持 ~），也可用「选择文件…」"},
            ],
        },
        {
            "title": "AI Prompt 模板",
            "fields": [
                {"key": "prompt_template", "type": "textarea", "label": "Prompt 模板", "rows": 6, "mono": True,
                 "hint": "可用占位符：{today}、{categories}"},
            ],
        },
        {
            "title": "分类（每行：分类: 子分类1, 子分类2）",
            "fields": [
                {"key": "exp_text", "type": "textarea", "label": "支出分类", "rows": 5,
                 "hint": "示例：日常花费: 餐饮, 交通, 超市"},
                {"key": "inc_text", "type": "textarea", "label": "收入分类", "rows": 4,
                 "hint": "示例：工作收入: 工资, 奖金"},
            ],
        },
        {
            "title": "使用说明",
            "fields": [
                {"key": "usage", "type": "textarea", "label": "使用说明", "rows": 4},
            ],
        },
    ],
})


# ================== 引擎窗口 ==================
class WebFormWindow(AppKit.NSWindow):
    """schema 驱动的通用表单窗口。initWithPage_context_(page_id, ctx)"""

    def initWithPage_context_(self, page_id, ctx=None):
        spec = FORM_PAGES.get(page_id)
        if spec is None:
            raise ValueError(f"未注册表单页: {page_id}")
        w, h = spec.get("width", 640), spec.get("height", 720)
        self = objc.super(WebFormWindow, self).initWithContentRect_styleMask_backing_defer_(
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
        self.setTitle_(spec.get("title", page_id))
        self.setReleasedWhenClosed_(False)
        self.setMinSize_(Foundation.NSMakeSize(420, 400))
        self._bridge_registered = False

        wkc = WebKit.WKWebViewConfiguration.alloc().init()
        self._bridge = _FormBridge.alloc().initWithWindow_(self)
        wkc.userContentController().addScriptMessageHandler_name_(self._bridge, "bridge")
        self._bridge_registered = True

        content_bounds = self.contentView().bounds()
        webview = WebKit.WKWebView.alloc().initWithFrame_configuration_(content_bounds, wkc)
        webview.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        self._webview = webview
        self.setContentView_(webview)

        # 用 loadHTMLString 预嵌入 schema → 渲染与数据一次到位（避免依赖 didFinish）
        html = self._build_html_with_data()
        base = Foundation.NSURL.fileURLWithPath_(os.path.dirname(HTML_PATH))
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

    # ---------- 数据收集与注入 ----------
    @objc.python_method
    def _build_html_with_data(self):
        with open(HTML_PATH, "r", encoding="utf-8") as f:
            html = f.read()
        schema_json = json.dumps(self._collect_schema_data(), ensure_ascii=True)
        # 在 </head> 前注入 window.__FORM_SCHEMA__
        inject = "<script>window.__FORM_SCHEMA__ = %s;</script>" % schema_json
        return html.replace("</head>", inject + "</head>", 1)

    @objc.python_method
    def _collect_schema_data(self):
        spec = self._spec
        try:
            cfg = load_config()
        except Exception:
            cfg = {}
        values = spec["load"](cfg, self._ctx) if spec.get("load") else {}
        sections = []
        for sec in spec.get("sections", []):
            fields = []
            for f in sec.get("fields", []):
                fd = dict(f)
                fd["value"] = values.get(f.get("key"))
                fields.append(fd)
            sections.append({"title": sec.get("title"), "fields": fields})
        return {"page": self._page_id, "title": spec.get("title", ""), "sections": sections}

    @objc.python_method
    def _push_schema(self):
        """保存/通知后或 onConfigChanged 推新数据 → reload。"""
        try:
            html = self._build_html_with_data()
            base = Foundation.NSURL.fileURLWithPath_(os.path.dirname(HTML_PATH))
            self._webview.loadHTMLString_baseURL_(html, base)
        except Exception:
            import traceback
            traceback.print_exc()

    @objc.python_method
    def _toast(self, text):
        try:
            js = "window.showToast && window.showToast(%s);" % json.dumps(str(text), ensure_ascii=True)
            self._webview.evaluateJavaScript_completionHandler_(js, None)
        except Exception:
            pass

    @objc.python_method
    def _fill_pick(self, key, path):
        try:
            js = "window.fillPick && window.fillPick(%s, %s);" % (
                json.dumps(str(key)), json.dumps(str(path)))
            self._webview.evaluateJavaScript_completionHandler_(js, None)
        except Exception:
            import traceback
            traceback.print_exc()

    def webView_didFinishNavigation_(self, webView, navigation):
        # 保留接口，loadHTMLString 后数据已在初始化时嵌入；本方法无需再注入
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
        try:
            action = msg.get("action") or ""
            if action == "save":
                self._handle_save(msg.get("values") or {})
            elif action == "cancel":
                self.orderOut_(None)
            elif action == "pick":
                self._handle_pick(msg.get("key"), msg.get("kind"))
            elif action == "resize":
                pass  # 预留
        except Exception:
            import traceback
            traceback.print_exc()

    @objc.python_method
    def _handle_pick(self, key, kind):
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setAllowsMultipleSelection_(False)
        if kind == "dir":
            panel.setCanChooseFiles_(False)
            panel.setCanChooseDirectories_(True)
            panel.setCanCreateDirectories_(True)
        else:
            panel.setCanChooseFiles_(True)
            panel.setCanChooseDirectories_(False)
            filters = (self._spec.get("pick_filters") or {}).get(key)
            if filters:
                panel.setAllowedFileTypes_(filters)

        # ⚠️ 不能同步 runModal：本方法由 WKWebView 桥接回调触发，modal 会死锁主线程。
        def _after_panel(code):
            if code == AppKit.NSModalResponseOK:
                urls = panel.URLs()
                if urls and len(urls) > 0:
                    self._fill_pick(key, urls[0].path())

        panel.beginSheetModalForWindow_completionHandler_(self, _after_panel)

    @objc.python_method
    def _handle_save(self, values):
        spec = self._spec
        try:
            cfg = load_config()
            spec["save"](cfg, values, self._ctx)
        except ValueError as e:
            self._toast(str(e))
            return
        except Exception:
            import traceback
            traceback.print_exc()
            self._toast("保存失败，请查看控制台输出")
            return
        try:
            save_config(cfg)
        except Exception:
            import traceback
            traceback.print_exc()
            self._toast("写回 config.json 失败")
            return
        notify = spec.get("notify")
        if notify:
            try:
                Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
                    notify, None)
            except Exception:
                pass
        self._toast("已保存 ✓")
        self.performSelector_onMainThread_withObject_waitUntilDone_(
            "closeAfterToast:", None, False)

    def closeAfterToast_(self, _):
        self.orderOut_(None)

    # ---------- 窗口 ----------
    @objc.python_method
    def _position_near(self, parent_frame):
        """父窗右下偏移，避免完全盖住主设置窗；越屏则回退 center。"""
        px, py, pw, ph = parent_frame
        w, h = self.frame().size.width, self.frame().size.height
        x, y = px + 56, py - 48
        screen = NSScreenVisible()
        if screen is not None:
            vf = screen
            if x + w > vf.origin.x + vf.size.width or y < vf.origin.y:
                x, y = (vf.origin.x + vf.size.width - w) / 2, (vf.origin.y + vf.size.height - h) / 2
        self.setFrameOrigin_(Foundation.NSMakePoint(x, y))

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


def NSScreenVisible():
    """返回主屏 visibleFrame；headless 下可能失败返回 None。"""
    try:
        return AppKit.NSScreen.mainScreen().visibleFrame()
    except Exception:
        return None
