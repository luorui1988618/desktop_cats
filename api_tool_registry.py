# api_tool_registry.py
"""API 工具注册表：将「能力」注册为 OpenAI 格式 tool，供模型在思考模式下通过 tool_calls 调用。

与 Local skill（应用自己决定调用）不同，api_tools 由【模型】决定何时调用。
关键点：带 tools 的请求，后续每轮必须回传 reasoning_content（见 agent_dispatcher 的 api_tools 循环），否则 API 报 400。
"""
import os
import json
import datetime
from config import load_config


REGISTRY = {}


def register_tool(name, schema, executor, system_hint=None):
    """注册一个 API 工具。

    name        唯一标识
    schema      OpenAI tool 格式
    executor    executor(args_dict) -> str
    system_hint 可选，无参函数，返回本工具需要【运行时】注入 system 提示的补充说明
                （如记账分类树）。运行时读取配置，保证改配置即生效、不写死在 schema 里。
    """
    REGISTRY[name] = {"schema": schema, "executor": executor, "system_hint": system_hint}


def get_api_tools_schema(names):
    """根据配置里的工具名列表，返回 OpenAI tools 数组（只返回已注册的）。"""
    out = []
    for n in (names or []):
        if n in REGISTRY:
            out.append(REGISTRY[n]["schema"])
    return out


def get_api_tools_system_hint(names):
    """聚合指定工具的运行时 system 补充说明，返回字符串（无则空串）。

    用途：把「分类树」等配置化的取值约束在每次请求时注入 system_prompt，
    避免模型自由发明分类名（曾导致 category/subcategory 层级颠倒、写入未分类）。
    """
    parts = []
    for n in (names or []):
        hint_fn = (REGISTRY.get(n) or {}).get("system_hint")
        if not hint_fn:
            continue
        try:
            txt = (hint_fn() or "").strip()
        except Exception:
            txt = ""
        if txt:
            parts.append(txt)
    return "\n\n".join(parts)


def execute_api_tool(name, args):
    """执行指定工具，返回结果字符串（供模型回显到 messages 的 role:tool 消息）。"""
    if name not in REGISTRY:
        return f"[tool error] 未知工具: {name}"
    try:
        return REGISTRY[name]["executor"](args or {})
    except Exception as e:
        import traceback
        return f"[tool error] {name} 执行失败: {e}\n{traceback.format_exc()[:300]}"


# ================== 配置驱动的 API 工具（新建工具只需改 config.json + 重启） ==================
# 设计目标：让「新建一个 API Tool Call」完全走配置，不触碰 chat_window / agent_dispatcher 的
# 派发代码。工具定义（schema + 行为）写在 config.json 的 `api_tools.tools`；行为由一组「通用执行器」
# 按 action 参数化实现，覆盖最常见的「追加到 markdown 表 / 追加文本 / 回显确认」三类需求。
# 加载时机：本模块被 import 时（即应用启动 / 重启时）调用 reload_config_tools()，保证新建工具重启即生效。
import re as _re


def _normalize_schema(raw):
    """把用户给的 tool schema 归一为 OpenAI 完整格式 {"type":"function","function":{...}}。
    允许两种写法：完整格式，或仅内层 function 对象（含 name+description）。"""
    if not isinstance(raw, dict):
        return None
    if raw.get("type") == "function" and isinstance(raw.get("function"), dict):
        return raw
    if "name" in raw and "description" in raw:
        return {"type": "function", "function": raw}
    return None


def _render(template, mapping):
    """安全渲染 {field} 占位符：mapping 为字典，缺失字段渲染为空串（不抛异常）。"""
    if not isinstance(template, str):
        return ""
    mapping = mapping if isinstance(mapping, dict) else {}

    def repl(m):
        return str(mapping.get(m.group(1), ""))
    return _re.sub(r"\{(\w+)\}", repl, template)


def _cfg_append_markdown_table(ac):
    """通用执行器：把 records 逐行追加到 markdown 文件（按 {YYYY-MM} 定位月文件，缺则建表头）。
    配置项（action_config）：target_dir / filename_template（支持 {YYYY-MM}）/ header / row_template / records_field。"""
    target_dir = ac.get("target_dir", "")
    fn_tmpl = ac.get("filename_template", "{YYYY-MM}.md")
    header = ac.get("header", "| 日期 | 备注 |\n|------|------|\n")
    row_tmpl = ac.get("row_template", "| {date} | {note} |\n")
    records_field = ac.get("records_field", "records")

    def _exec(args):
        records = (args or {}).get(records_field)
        if not isinstance(records, list) or not records:
            return "没有可写入的有效记录"
        ym = ""
        for r in records:
            m = _re.match(r"(\d{4})-(\d{2})", str((r or {}).get("date", "")))
            if m:
                ym = f"{m.group(1)}-{m.group(2)}"
                break
        if "{YYYY-MM}" in fn_tmpl:
            if not ym:
                return "记录缺少可用日期(YYYY-MM)，无法定位账本文件"
            filename = fn_tmpl.replace("{YYYY-MM}", ym)
        else:
            filename = fn_tmpl
        if not target_dir:
            return "工具未配置 target_dir，无法写入"
        os.makedirs(target_dir, exist_ok=True)
        path = os.path.join(target_dir, filename)
        if not os.path.isfile(path):
            with open(path, "w", encoding="utf-8") as f:
                f.write(header)
        with open(path, "a", encoding="utf-8") as f:
            for r in records:
                if isinstance(r, dict):
                    f.write(_render(row_tmpl, r))
        lines = [f"✔ 已记录至{filename}："]
        for r in records:
            if isinstance(r, dict):
                lines.append(_render(row_tmpl, r).rstrip("\n"))
        return "\n".join(lines)
    return _exec


def _cfg_append_text(ac):
    """通用执行器：把整段参数按 line_template 渲染后追加到文本文件。
    配置项：target_dir / filename_template（支持 {YYYY-MM}）/ line_template。"""
    target_dir = ac.get("target_dir", "")
    fn_tmpl = ac.get("filename_template", "note.md")
    line_tmpl = ac.get("line_template", "{text}\n")

    def _exec(args):
        if "{YYYY-MM}" in fn_tmpl:
            ym = ""
            m = _re.match(r"(\d{4})-(\d{2})", str((args or {}).get("date", "")))
            if m:
                ym = f"{m.group(1)}-{m.group(2)}"
            if not ym:
                return "缺少可用日期，无法定位文件"
            filename = fn_tmpl.replace("{YYYY-MM}", ym)
        else:
            filename = fn_tmpl
        if not target_dir:
            return "工具未配置 target_dir，无法写入"
        os.makedirs(target_dir, exist_ok=True)
        path = os.path.join(target_dir, filename)
        with open(path, "a", encoding="utf-8") as f:
            f.write(_render(line_tmpl, args or {}))
        return f"✔ 已追加至{filename}"
    return _exec


def _cfg_echo(ac):
    """通用执行器：把参数按 response_template 渲染后回显（不写文件），{json} 为整段参数 JSON。"""
    resp_tmpl = ac.get("response_template", "已处理：{json}")

    def _exec(args):
        mapping = dict(args or {})
        mapping["json"] = json.dumps(args, ensure_ascii=False)
        return _render(resp_tmpl, mapping)
    return _exec


_CFG_BUILDERS = {
    "append_markdown_table": _cfg_append_markdown_table,
    "append_text": _cfg_append_text,
    "echo": _cfg_echo,
}


def reload_config_tools():
    """从 config.json 的 api_tools.tools 加载「配置定义」的工具（配置归配置，无需改代码）。

    调用时机：模块导入时（即应用启动 / 重启时），保证新建工具重启即生效。
    规则：代码注册的工具有优先级；同名配置工具不覆盖代码工具（避免误伤）。
    """
    try:
        cfg = load_config()
        tools = (cfg.get("api_tools") or {}).get("tools") or {}
    except Exception as e:
        print(f"[WARN] 读取 api_tools 配置失败：{e}")
        return
    for name, tcfg in tools.items():
        if not isinstance(tcfg, dict):
            continue
        if not tcfg.get("enabled", True):
            continue
        if name in REGISTRY:
            print(f"[WARN] 配置工具 {name} 与已注册代码工具重名，已忽略")
            continue
        schema = _normalize_schema(tcfg.get("schema"))
        if not schema:
            print(f"[WARN] 工具 {name} 缺少合法 schema，跳过")
            continue
        action = tcfg.get("action", "echo")
        builder = _CFG_BUILDERS.get(action)
        if not builder:
            print(f"[WARN] 工具 {name} 未知 action: {action}，跳过")
            continue
        sh = tcfg.get("system_hint")
        REGISTRY[name] = {
            "schema": schema,
            "executor": builder(tcfg.get("action_config") or {}),
            "system_hint": (lambda s: (lambda: s))(sh) if sh else None,
        }
        print(f"[INFO] 已加载配置工具：{name} (action={action})")


# ================== 配置读取辅助 ==================
def _ac_config():
    return load_config().get("api_accounting", {})


def _ac_categories():
    """分类配置：优先用 api_accounting.categories；为空时回退到旧 @记账 skill 的分类，避免重复维护。

    注意：旧 @记账 的分类树不在顶层 accounting.categories（该键不存在），
    而在 config["skills"][] 中 type=="accounting" 的 ['categories']，
    其结构为 {"支出": {"一级": [二级...]}, "收入": {...}}，与 api 工具一致。
    """
    cfg = _ac_config()
    cats = cfg.get("categories") or {}
    if cats:
        return cats
    for s in (load_config().get("skills", []) or []):
        if s.get("type") == "accounting" and s.get("categories"):
            return s["categories"]
    return {}


def _ac_target_dir():
    cfg = _ac_config()
    raw = os.path.expanduser(cfg.get("target_file", "~/Documents/记账.md"))
    d = os.path.dirname(os.path.abspath(raw))
    os.makedirs(d, exist_ok=True)
    return d


def _ac_get_categories(type_str, cats):
    return cats.get(type_str, {})


def _find_parent(sub, avail):
    """在 avail(一级->{二级列表}) 中查找某个二级名所属的【一级】，找不到返回 None。"""
    for top, subs in avail.items():
        if sub in subs:
            return top
    return None


def _normalize_category(type_str, cats, category, subcategory):
    """把模型可能给出的「分类/子分类」归一到配置的层级结构（完全基于配置，不硬编码）。

    模型常见偏差：
      - 把二级名当一级传（如 category="交通"）；
      - 把二级名当子分类传（如 subcategory="交通"）。
    归一规则：
      1) category 命中一级 → 保留；subcategory 不在该一级下则尝试全局反查；
      2) category 实为某二级 → 上溯到其父一级，原 category 作为 subcategory；
      3) subcategory 命中某二级 → 上溯父一级；
      4) 都未命中 → 回退首个一级 / 其首个二级（避免「未分类·其他」吞掉信息）。
    """
    avail = _ac_get_categories(type_str, cats)
    category = (category or "").strip()
    subcategory = (subcategory or "").strip()

    if category in avail:
        subs = avail[category]
        if subcategory and subcategory in subs:
            return category, subcategory
        # subcategory 不在该一级下，但可能是别的二级
        p = _find_parent(subcategory, avail) if subcategory else None
        if p and p != category:
            return p, subcategory
        # 一级命中但二级未命中且无法反查父级：保留模型给出的二级原值，
        # 不得静默替换成「该一级的第一个二级」（曾因此把 数码/食品/购物/文体 全部篡改为 胡强）。
        return category, (subcategory or (subs[0] if subs else "其他"))

    # category 实为某二级 → 上溯父级
    p = _find_parent(category, avail) if category else None
    if p:
        return p, category

    # subcategory 命中某二级 → 上溯父级
    p2 = _find_parent(subcategory, avail) if subcategory else None
    if p2:
        return p2, subcategory

    if avail:
        first = next(iter(avail))
        # 完全未命中：保留模型给出的分类原值，不静默替换成无关的「第一级·第一二级」。
        return (category or first), (subcategory or (avail[first][0] if avail[first] else "其他"))
    return "未分类", "其他"


def _categories_prompt(cats):
    parts = []
    for main_type, cats_map in cats.items():
        lines = [f"{c}: {', '.join(subs)}" for c, subs in cats_map.items()]
        parts.append(f"{main_type}分类：\n" + "\n".join(lines))
    return "\n\n".join(parts)


# ================== 工具：add_accounting_entries ==================
def add_accounting_entries(args):
    """写账工具：接收结构化记录列表，校验后写入 api_accounting.target_file（与旧 @记账 同一本账）。"""
    records = args.get("records")
    if not isinstance(records, list) or not records:
        return "未提供有效的记账记录（records 为空）"

    cats = _ac_categories()
    today = datetime.datetime.now().strftime("%Y-%m-%d")
    written = []
    warnings = []

    for i, item in enumerate(records):
        if not isinstance(item, dict):
            warnings.append(f"第{i+1}条格式错误，已跳过")
            continue
        type_str = item.get("type", "支出")
        if type_str not in ("支出", "收入"):
            type_str = "支出"
        date_str = (item.get("date") or "").strip()
        if not date_str:
            date_str = today
        try:
            datetime.datetime.strptime(date_str, "%Y-%m-%d")
        except Exception:
            date_str = today
        try:
            amount = float(item.get("amount", 0))
        except (ValueError, TypeError):
            warnings.append(f"第{i+1}条金额无效，已跳过")
            continue
        category = (item.get("category") or "").strip()
        subcategory = (item.get("subcategory") or "").strip()
        category, subcategory = _normalize_category(type_str, cats, category, subcategory)
        note = item.get("note", "") or ""
        written.append({
            "type": type_str, "date": date_str, "category": category,
            "subcategory": subcategory, "amount": amount, "note": note
        })

    if not written:
        return "没有可写入的有效记录：" + "；".join(warnings) if warnings else "记录为空"

    # 按月份分组写入 markdown 表格（复用旧 @记账 的格式：| 日期 | 类型 | 分类 | 子分类 | 金额 | 备注 |）
    month_files = {}
    for rec in written:
        dt = datetime.datetime.strptime(rec["date"], "%Y-%m-%d")
        month_files.setdefault(dt.strftime("%Y-%m"), []).append(rec)

    target_dir = _ac_target_dir()
    # 账本目录已由 _ac_target_dir 校验/创建（即配置指向的合法账本目录）。
    # 月份文件（如 2026-08.md）按自然增长创建：不存在则写入表头后追加，不拒绝——
    # 拒绝「月份文件缺失」反而会把合法的新月份记录（含补记旧账）整批丢弃。
    header = ("| 日期 | 类型 | 分类 | 子分类 | 金额 | 备注 |\n"
              "|------|------|------|--------|------|------|\n")
    try:
        for fp, recs in month_files.items():
            p = os.path.join(target_dir, f"{fp}.md")
            if not os.path.isfile(p):
                with open(p, "w", encoding="utf-8") as f:
                    f.write(header)
            with open(p, "a", encoding="utf-8") as f:
                for d in recs:
                    f.write(f"| {d['date']} | {d['type']} | {d['category']} | {d['subcategory']} | {d['amount']:.2f} | {d['note']} |\n")
    except Exception as e:
        return f"写入账本失败：{e}"

    # 返回格式（用户期望结构）：✔ 已记录至{YYYY-MM}.md： 换行后每行一条
    # 例：
    #   ✔ 已记录至2026-08.md：
    #   2026-08-21 支出 日常花费·零食 100元
    #   2026-08-20 收入 其他收入·退款 29.5元
    _fmt_amt = lambda a: f"{a:.2f}".rstrip("0").rstrip(".")
    lines = []
    for fp in sorted(month_files.keys()):
        lines.append(f"✔ 已记录至{fp}.md：")
        for r in month_files[fp]:
            lines.append(f"{r['date']} {r['type']} {r['category']}·{r['subcategory']} {_fmt_amt(r['amount'])}元")
    result = "\n".join(lines)
    if warnings:
        result += "\n（提示：" + "；".join(warnings) + "）"
    return result


ADD_ACCOUNTING_SCHEMA = {
    "type": "function",
    "function": {
        "name": "add_accounting_entries",
        "description": "记录一笔或多笔收支到账本。当用户想记账、记录支出或收入、提及花钱/赚钱/买东西/报销时使用。",
        "parameters": {
            "type": "object",
            "properties": {
                "records": {
                    "type": "array",
                    "description": "要记录的收支列表，可一次多条",
                    "items": {
                        "type": "object",
                        "properties": {
                            "date": {"type": "string", "description": "日期，格式 YYYY-MM-DD，未提供则用今天"},
                            "type": {"type": "string", "enum": ["支出", "收入"], "description": "收支类型"},
                            "category": {"type": "string", "description": "一级分类，如 日常花费"},
                            "subcategory": {"type": "string", "description": "二级分类，如 餐饮"},
                            "amount": {"type": "number", "description": "金额，正数"},
                            "note": {"type": "string", "description": "备注说明"}
                        },
                        "required": ["type", "category", "subcategory", "amount"]
                    }
                }
            },
            "required": ["records"]
        }
    }
}
def _accounting_system_hint():
    """记账工具的运行时 system 提示：把配置里的分类树连同层级约束交给模型。

    没有这段时模型会自造分类名并把层级填反（曾出现 category="工资"/subcategory="职业收入"、
    category="交通"/subcategory="打车"，全部落到「未分类·其他」）。
    """
    cats = _ac_categories()
    if not cats:
        return ""
    return (
        "[记账分类树] 调用 add_accounting_entries 时，category 必须取下列【一级分类】之一，"
        "subcategory 必须取该一级分类下的【二级分类】之一，不得自造名称、不得把二级填进 category：\n"
        + _categories_prompt(cats)
        + "\n若某笔确实无法归入上表，就选语义最接近的一项，并把原始描述写进 note。"
    )


register_tool("add_accounting_entries", ADD_ACCOUNTING_SCHEMA, add_accounting_entries,
              system_hint=_accounting_system_hint)


# 模块导入即加载配置定义的工具（= 应用启动 / 重启时），满足「新建工具重启即可用」。
# 必须在所有代码注册工具之后调用，使代码工具拥有优先级。
reload_config_tools()
