# web_pages/ppt.py
# 批③ · PPT 模板编辑（ppt_templates/<模板名>/config.json 独立配置 + 主配置 ppt.templates[row]）
# 契约与 ppt_config_window.py 一致：
#   - 独立配置读写 + 主配置同步（name/file/config_file）
#   - keywords 编辑即保存（版式级 / 占位符级）
#   - 上传新文件：原生 NSOpenPanel 选 .pptx → 复制 → 重提取版式（保留旧关键词）→ 保存 → 刷新
#   - 更新占位符：重读 pptx 重提取（保留旧关键词）→ 保存 → 刷新
#   - 刷新缩略图：ppt_utils.generate_thumbnails（soffice 渲染）
#   - 查看缩略图 / 模板文件夹：NSWorkspace（系统通道）
import json
import os
import re
import sys

import AppKit

from config import load_config, save_config
from web_pages.base import register_page

EMU = 914400.0


def _split_kw(text):
    return [k.strip() for k in (text or "").split(",") if k.strip()]


def _base(win):
    row = win._ctx.get("template_index")
    cfg = load_config()
    ppt_conf = cfg.get("ppt", {})
    template_dir = ppt_conf.get("template_dir", "ppt_templates")
    templates = ppt_conf.get("templates", []) or []
    if not (isinstance(row, int) and 0 <= row < len(templates)):
        return None, None, None
    basic = templates[row]
    return row, template_dir, basic


def _read_template(template_dir, basic):
    template = None
    config_file = basic.get("config_file")
    if config_file:
        p = os.path.join(template_dir, config_file)
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    template = json.load(f)
            except Exception:
                template = None
    if not isinstance(template, dict):
        template = dict(basic)
    template.setdefault("layouts", [])
    template["name"] = basic.get("name", template.get("name", ""))
    template["file"] = basic.get("file", template.get("file", ""))
    return template


def _save_template(row, template_dir, basic, template):
    """写独立 config.json + 同步主配置 templates[row]（与旧窗 _save_template_config 一致）。"""
    if not basic.get("config_file"):
        name = template.get("name") or "未命名"
        safe = re.sub(r'[\\/*?:"<>|]', "_", name)
        basic["config_file"] = f"{safe}/config.json"
    abs_config = os.path.join(template_dir, basic["config_file"])
    os.makedirs(os.path.dirname(abs_config), exist_ok=True)
    with open(abs_config, "w", encoding="utf-8") as f:
        json.dump(template, f, ensure_ascii=False, indent=2)
    cfg = load_config()
    templates = cfg.setdefault("ppt", {}).setdefault("templates", [])
    if row < len(templates):
        templates[row]["name"] = template.get("name")
        templates[row]["file"] = template.get("file")
        templates[row]["config_file"] = basic["config_file"]
        save_config(cfg)
    else:
        save_config(cfg)


def _re_extract(template_dir, template):
    """重读 pptx 提取版式与占位符（保留旧关键词映射），与旧窗 _re_extract_layouts 一致。"""
    from pptx import Presentation
    raw_file = template.get("file", "") or ""
    clean_file = raw_file.lstrip("/")
    file_path = os.path.join(template_dir, clean_file)
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"模板文件不存在: {file_path}")
    prs = Presentation(file_path)
    old_layouts = template.get("layouts", []) or []
    old_ph_kw = {}
    old_layout_kw = {}
    for ol in old_layouts:
        lname = ol.get("layout_name")
        old_layout_kw[lname] = ol.get("keywords", []) or []
        for ph in ol.get("placeholders", []) or []:
            idx = ph.get("idx")
            kws = ph.get("keywords", []) or []
            if idx is not None and kws:
                old_ph_kw[(lname, idx)] = kws
    layouts = []
    for layout in prs.slide_layouts:
        placeholders = []
        for ph in layout.placeholders:
            default_text = ph.text if ph.has_text_frame else ""
            keywords = old_ph_kw.get((layout.name, ph.placeholder_format.idx))
            if keywords is None:
                first_line = default_text.strip().split("\n")[0].strip() if default_text.strip() else ""
                keywords = [first_line] if first_line else []
            placeholders.append({
                "idx": ph.placeholder_format.idx,
                "type": str(ph.placeholder_format.type),
                "name": ph.name,
                "left": ph.left, "top": ph.top,
                "width": ph.width, "height": ph.height,
                "default_text": default_text,
                "keywords": keywords,
            })
        layouts.append({
            "layout_name": layout.name,
            "keywords": old_layout_kw.get(layout.name, []),
            "placeholders": placeholders,
        })
    return layouts


def _layout_display(layouts, row, template_dir, template):
    rel = template.get("file", "") or ""
    folder = None
    if rel:
        folder = os.path.abspath(os.path.join(template_dir, os.path.dirname(rel.lstrip("/"))))
    out = []
    for li, layout in enumerate(layouts or []):
        phs = layout.get("placeholders", []) or []
        ph_type = phs[0].get("type", "") if phs else ""
        thumb = False
        if folder:
            thumb = os.path.isfile(os.path.join(folder, "thumbnails", f"layout_{li}.png"))
        out.append({
            "li": li,
            "layout_name": layout.get("layout_name", f"版式 {li + 1}"),
            "keywords_str": ", ".join(layout.get("keywords", []) or []),
            "ph_count": len(phs),
            "ph_type": ph_type,
            "thumb": thumb,
            "placeholders": [
                {
                    "idx": p.get("idx", ""),
                    "type": p.get("type", ""),
                    "name": p.get("name", ""),
                    "left_in": round((p.get("left") or 0) / EMU, 2),
                    "top_in": round((p.get("top") or 0) / EMU, 2),
                    "w_in": round((p.get("width") or 0) / EMU, 2),
                    "h_in": round((p.get("height") or 0) / EMU, 2),
                    "default_text": (p.get("default_text") or "")[:40],
                    "keywords_str": ", ".join(p.get("keywords", []) or []),
                }
                for p in phs
            ],
        })
    return out, folder


def load_data(win, controller):
    row, template_dir, basic = _base(win)
    if basic is None:
        return {"error": "模板不存在或已删除"}
    template = _read_template(template_dir, basic)
    rel = template.get("file", "") or ""
    abs_file = os.path.abspath(os.path.join(template_dir, rel.lstrip("/"))) if rel else ""
    layouts_disp, folder = _layout_display(template.get("layouts", []), row, template_dir, template)
    return {
        "row": row,
        "name": template.get("name", ""),
        "file": abs_file,
        "layouts": layouts_disp,
        "folder": folder,
    }


def handle(win, controller, msg):
    action = msg.get("action")
    if action == "save":
        _save(win, msg.get("values") or {})
    elif action == "kw_layout":
        _kw_layout(win, msg)
    elif action == "kw_ph":
        _kw_ph(win, msg)
    elif action == "upload":
        _upload(win)
    elif action == "update_ph":
        _update_ph(win)
    elif action == "thumbs":
        _thumbs(win)
    elif action == "view_folder":
        _view_folder(win)
    elif action == "view_thumb":
        _view_thumb(win, msg.get("li"))
    elif action == "close":
        win._close()


def _with_template(win, fn):
    row, template_dir, basic = _base(win)
    if basic is None:
        win._toast("模板不存在或已删除", True)
        return
    template = _read_template(template_dir, basic)
    return fn(row, template_dir, basic, template)


def _save(win, values):
    def fn(row, template_dir, basic, template):
        name = (values.get("name") or "").strip()
        if not name:
            win._toast("模板名称不能为空", True)
            return
        template["name"] = name
        _save_template(row, template_dir, basic, template)
        win._toast("已保存 ✓")
        win._close(600)
    _with_template(win, fn)


def _kw_layout(win, msg):
    def fn(row, template_dir, basic, template):
        li = msg.get("li")
        layouts = template.get("layouts", []) or []
        if not (isinstance(li, int) and 0 <= li < len(layouts)):
            return
        layouts[li]["keywords"] = _split_kw(msg.get("keywords"))
        _save_template(row, template_dir, basic, template)
        win._toast("版式关键词已保存")
    _with_template(win, fn)


def _kw_ph(win, msg):
    def fn(row, template_dir, basic, template):
        li, pi = msg.get("li"), msg.get("pi")
        layouts = template.get("layouts", []) or []
        if not (isinstance(li, int) and 0 <= li < len(layouts)):
            return
        phs = layouts[li].get("placeholders", []) or []
        if not (isinstance(pi, int) and 0 <= pi < len(phs)):
            return
        phs[pi]["keywords"] = _split_kw(msg.get("keywords"))
        _save_template(row, template_dir, basic, template)
        win._toast("占位符关键词已保存")
    _with_template(win, fn)


def _upload(win):
    def _on_picked(new_file):
        def fn(row, template_dir, basic, template):
            name = template.get("name") or os.path.splitext(os.path.basename(new_file))[0]
            safe = re.sub(r'[\\/*?:"<>|]', "_", name)
            subdir = os.path.join(template_dir, safe)
            os.makedirs(subdir, exist_ok=True)
            dest = os.path.join(subdir, "template.pptx")
            if os.path.abspath(new_file) != os.path.abspath(dest):
                import shutil
                shutil.copy(new_file, dest)
            template["name"] = safe
            template["file"] = f"{safe}/template.pptx"
            basic["name"] = safe
            basic["file"] = template["file"]
            template["layouts"] = _re_extract(template_dir, template)
            _save_template(row, template_dir, basic, template)
            win._toast(f"上传成功：已提取 {len(template['layouts'])} 个版式")
            win._reload()
        _with_template(win, fn)

    # 桥接回调里禁止同步 runModal（死锁主线程）→ sheet 选文件
    win._pick_file_sheet(["pptx"], on_pick=_on_picked)


def _update_ph(win):
    def fn(row, template_dir, basic, template):
        template["layouts"] = _re_extract(template_dir, template)
        _save_template(row, template_dir, basic, template)
        win._toast(f"占位符已更新（{len(template['layouts'])} 个版式，保留旧关键词）")
        win._reload()
    _with_template(win, fn)


def _thumbs(win):
    row, template_dir, basic = _base(win)
    if basic is None:
        win._toast("模板不存在或已删除", True)
        return
    template = _read_template(template_dir, basic)
    rel = template.get("file", "") or ""
    if not rel:
        win._toast("模板文件路径未配置", True)
        return
    folder = os.path.abspath(os.path.join(template_dir, os.path.dirname(rel.lstrip("/"))))
    if not os.path.isdir(folder):
        win._toast(f"模板目录不存在: {folder}", True)
        return
    try:
        from ppt_utils import generate_thumbnails
        generate_thumbnails(folder)
        win._toast("缩略图已更新")
        win._reload()
    except Exception as e:
        win._toast(f"生成缩略图失败：{e}", True)


def _view_folder(win):
    row, template_dir, basic = _base(win)
    if basic is None:
        return
    template = _read_template(template_dir, basic)
    rel = template.get("file", "") or ""
    folder = os.path.abspath(os.path.join(template_dir, os.path.dirname(rel.lstrip("/")))) if rel else os.path.abspath(template_dir)
    if os.path.isdir(folder):
        AppKit.NSWorkspace.sharedWorkspace().selectFile_inFileViewerRootedAtPath_(None, folder)
    else:
        win._toast("模板文件夹不存在", True)


def _view_thumb(win, li):
    row, template_dir, basic = _base(win)
    if basic is None or not isinstance(li, int):
        return
    template = _read_template(template_dir, basic)
    rel = template.get("file", "") or ""
    if not rel:
        win._toast("模板文件路径未配置", True)
        return
    folder = os.path.join(template_dir, os.path.dirname(rel.lstrip("/")))
    png = os.path.join(folder, "thumbnails", f"layout_{li}.png")
    if os.path.exists(png):
        AppKit.NSWorkspace.sharedWorkspace().openFile_(png)
    else:
        win._toast("该版式暂无缩略图，请先点击「刷新缩略图」", True)


register_page("ppt", "PPT 模板配置", "ppt.html", 920, 780, sys.modules[__name__])
