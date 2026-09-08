# web_pages/excel_template.py
# 批③ · Excel 模板配置（excel_templates/templates_meta.json 单模板项）
# 契约与 excel_template_config_window.py 一致：
#   - 保存：改 name/output_format/output_path → 写回 templates_meta.json + ExcelTemplateChanged
#   - 更新：parse_template 重识别 input/output 字段 → update_template → ExcelTemplateChanged
#   - 删除：原生 NSAlert 确认 → delete_template → ExcelTemplateChanged
#   - 打开文件：NSWorkspace（系统默认程序）
#   - 预览：scan_template 结果在 Python 侧聚合（合并同类型区域/行范围/字段/过滤误报）后交给 JS 渲染
import os
import re
import sys

import AppKit

from config import load_config
from web_pages.base import register_page

# 区域类型 → 中文标题；图标由前端按 type 渲染线性 SVG（页面禁用 emoji）
TYPE_META = {
    "config": "配置区",
    "input": "数据区",
    "formula": "公式区",
    "output": "输出区",
    "info": "说明区",
}
FORMATS = ["md", "xlsx", "json", "csv"]


def _template_dir():
    cfg = load_config()
    return cfg.get("excel_report", {}).get("template_dir", "excel_templates")


def _tm():
    from excel_report.template_manager import TemplateManager
    return TemplateManager(_template_dir())


def _row_info(ranges):
    rows = []
    for r in ranges or []:
        if not isinstance(r, str):
            continue
        if ":" in r:
            start_ref, end_ref = r.split(":", 1)
            s = "".join(c for c in start_ref if c.isdigit())
            e = "".join(c for c in end_ref if c.isdigit())
            if s and e:
                rows.append(f"{s}～{e}")
        else:
            row = "".join(c for c in r if c.isdigit())
            if row:
                rows.append(f"第{row}行")
    return ", ".join(sorted(set(rows))) if rows else "未识别"


def _merge_by_type(regions):
    merged = {}
    for region in regions or []:
        t = region.get("type")
        if t not in merged:
            merged[t] = {"names": [], "ranges": []}
        if region.get("name"):
            merged[t]["names"].append(region["name"])
        if region.get("range"):
            merged[t]["ranges"].append(region["range"])
    return merged


_REF_TOKEN = re.compile(r"([A-Za-z]{1,3})(\d+)$")


def _ref_box(ref):
    """解析 Excel 引用（'A5' 单格 / 'A2:A100' 区域，可含 $ 或 'Sheet1!' 表名前缀）
    为归一数字矩形 (c1, r1, c2, r2)，1-based；解析失败返回 None。"""
    try:
        parts = []
        for token in str(ref).split(":"):
            token = token.strip()
            if "!" in token:  # 剥表名前缀
                token = token.rsplit("!", 1)[1]
            token = token.replace("$", "")
            m = _REF_TOKEN.match(token)
            if not m:
                return None
            col = 0
            for ch in m.group(1).upper():
                col = col * 26 + (ord(ch) - 64)
            parts.append((col, int(m.group(2))))
        if not parts:
            return None
        if len(parts) == 1:
            c, r = parts[0]
            return (c, r, c, r)
        (c1, r1), (c2, r2) = parts[0], parts[1]
        return (min(c1, c2), min(r1, r2), max(c1, c2), max(r1, r2))
    except Exception:
        return None


def _boxes_overlap(a, b):
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def _filter_issues(issues, regions):
    """过滤「引用空数据」误报：issue 指向的单元格/区域与 input 区域相交（输入区为空是正常的）则跳过。
    旧实现用字符串子串判断（'A5' in 'A2:A100' 恒 False），对单格命中区间不生效，改为坐标矩形相交判定。"""
    out = []
    for issue in issues or []:
        if "引用空数据" in (issue.get("message") or ""):
            box = _ref_box(issue.get("cell") or "")
            in_input = False
            if box:
                for region in regions or []:
                    if region.get("type") != "input":
                        continue
                    rbox = _ref_box(region.get("range") or "")
                    if rbox and _boxes_overlap(box, rbox):
                        in_input = True
                        break
            if in_input:
                continue
        out.append(issue)
    return out


def _sheet_display(sheet_data):
    regions = sheet_data.get("regions") or []
    merged = _merge_by_type(regions)
    order = {"config": 0, "input": 1, "formula": 2, "output": 3, "info": 4}
    cards = []
    for t in sorted(merged, key=lambda k: order.get(k, 99)):
        d = merged[t]
        card = {"type": t, "title": TYPE_META.get(t, "未识别"),
                "names": d["names"], "row_info": _row_info(d["ranges"])}
        if t == "input":
            card["fields"] = [n.replace("INPUT_", "", 1) for n in d["names"]]
        if t == "formula":
            card["formula_count"] = len(d["names"])
        cards.append(card)
    return {
        "role": sheet_data.get("role", ""),
        "cards": cards,
        "issues": _filter_issues(sheet_data.get("issues"), regions),
    }


def load_data(win, controller):
    row = win._ctx.get("template_index")
    try:
        templates = _tm().list_templates()
    except Exception as e:
        return {"error": f"模板列表读取失败：{e}", "row": row}
    if not (isinstance(row, int) and 0 <= row < len(templates)):
        return {"error": "模板不存在或已删除", "row": row}
    t = templates[row]
    rel = t.get("file_path") or t.get("filename") or ""
    abs_path = os.path.abspath(os.path.join(_template_dir(), rel)) if rel else ""
    out = {
        "row": row,
        "name": t.get("name", ""),
        "filename": rel,
        "file_path": abs_path,
        "output_format": t.get("output_format", "md"),
        "output_path": t.get("output_path") or "",
        "sheets": [],
    }
    if not abs_path or not os.path.exists(abs_path):
        out["scan_error"] = "模板文件不存在，无法预览"
        return out
    try:
        scan = _tm().scan_template(abs_path)
    except Exception as e:
        out["scan_error"] = f"扫描模板失败：{e}"
        return out
    out["sheets"] = [
        {"name": n, **_sheet_display(s)}
        for n, s in (scan.get("sheets") or {}).items()
    ]
    return out


def _resolve_file(win):
    cfg = load_config()
    template_dir = cfg.get("excel_report", {}).get("template_dir", "excel_templates")
    row = win._ctx.get("template_index")
    try:
        templates = _tm().list_templates()
        t = templates[row] if 0 <= row < len(templates) else {}
    except Exception:
        t = {}
    rel = t.get("file_path") or t.get("filename") or ""
    return os.path.abspath(os.path.join(template_dir, rel)) if rel else ""


def handle(win, controller, msg):
    action = msg.get("action")
    if action == "save":
        _save(win, msg.get("values") or {})
    elif action == "open_file":
        _open_file(win)
    elif action == "update":
        _update(win)
    elif action == "delete":
        _delete(win)
    elif action == "close":
        win._close()


def _save(win, values):
    row = win._ctx.get("template_index")
    name = (values.get("name") or "").strip()
    if not name:
        win._toast("模板名称不能为空", True)
        return
    fmt = values.get("output_format") or "md"
    if fmt not in FORMATS:
        fmt = "md"
    path = (values.get("output_path") or "").strip()
    try:
        tm = _tm()
        templates = tm.list_templates()
        if not (0 <= row < len(templates)):
            win._toast("模板不存在或已删除", True)
            return
        templates[row]["name"] = name
        templates[row]["output_format"] = fmt
        templates[row]["output_path"] = path
        meta = tm._load_meta()
        meta["templates"] = templates
        tm._save_meta(meta)
        _post_changed()
    except Exception as e:
        win._toast(f"保存失败：{e}", True)
        return
    win._toast("已保存 ✓")
    win._close(600)


def _open_file(win):
    path = _resolve_file(win)
    if not path or not os.path.exists(path):
        win._alert_sheet("文件不存在", f"模板文件不存在：{path or '(未配置)'}")
        return
    try:
        AppKit.NSWorkspace.sharedWorkspace().openFile_(path)
    except Exception as e:
        win._alert_sheet("打开失败", str(e))


def _update(win):
    path = _resolve_file(win)
    if not path or not os.path.exists(path):
        win._alert_sheet("模板文件不存在", f"文件路径：{path or '(未配置)'}")
        return
    try:
        tm = _tm()
        info = tm.parse_template(path)
        row = win._ctx.get("template_index")
        templates = tm.list_templates()
        if 0 <= row < len(templates):
            tm.update_template(templates[row].get("name"), {
                "input_fields": info.get("input_fields", []),
                "output_fields": info.get("output_fields", []),
            })
        _post_changed()
    except Exception as e:
        win._toast(f"更新模板失败：{e}", True)
        return
    n = len(info.get("input_fields", []))
    win._toast(f"已更新：重新识别到 {n} 个输入字段")


def _delete(win):
    try:
        tm = _tm()
        templates = tm.list_templates()
        row = win._ctx.get("template_index")
        name = templates[row].get("name", "未命名") if 0 <= row < len(templates) else "未命名"
    except Exception as e:
        win._toast(f"删除失败：{e}", True)
        return

    def _do_delete():
        try:
            ok = tm.delete_template(name)
            _post_changed()
        except Exception as e:
            win._toast(f"删除失败：{e}", True)
            return
        if not ok:
            win._toast("删除失败：模板不存在", True)
            return
        win._toast("已删除")
        win._close(600)

    win._confirm_sheet(
        f"确认删除模板「{name}」？", "将删除该模板，不可恢复。",
        ok_title="删除", on_yes=_do_delete, danger=True)


def _post_changed():
    try:
        AppKit.NSNotificationCenter.defaultCenter().postNotificationName_object_(
            "ExcelTemplateChanged", None)
    except Exception:
        pass



register_page("excel_template", "Excel 模板配置", "excel_template.html", 860, 820,
              sys.modules[__name__])
