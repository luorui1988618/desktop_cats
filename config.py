# config.py
import os
import json

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

CONFIG_FILE = os.path.join(BASE_DIR, "config.json")
PETS_FILE = os.path.join(BASE_DIR, "pets.json")
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
RESOURCE_DIR = os.path.join(BASE_DIR, "资源")
BADGE_IMAGE = os.path.join(RESOURCE_DIR, "边框.png")

DEFAULT_CONFIG = {
    "window": {
        "initial_width": 500,
        "initial_height": 400,
        "position": "bottom-right",
        "margin": 20
    },
    "chat_render_window": {
        "initial": 40,
        "load_earlier_step": 30
    },
    # 聊天窗口物理尺寸——V11 项目域批次①拍板（2026-09-06 用户拍板"按截图实测 1.8×1.5"）：
    # 默认 1710×1050（实测宽≈950 / 高≈700 → ×1.8 / ×1.5）；min_* 防止拖拽过小；
    # 上限 = 屏幕可见区留 8pt 边距（_build_window 内按 visibleFrame 计算，放得下不压）；
    # last_* 关闭时由 chat_window.windowWillClose_ 写回（存 content 尺寸，防止 titlebar 漂移）。
    "chat_window": {
        "width": 1710,
        "height": 1050,
        "min_width": 800,
        "min_height": 600,
        "last_width": 0,
        "last_height": 0
    },
    "rag": {
        "enabled": False,
        "corpus_dirs": [
            "~/Documents/AI-怂咪/20-Areas/AI/记忆系统",
            "~/Documents/AI-怂咪/20-Areas/桌面宠物/MVP功能说明"
        ],
        "top_k": 5,
        # 检索后端：onnx = ChromaDB 稠密向量（本地 bge-small-zh-v1.5，语义检索，默认）；
        #         tfidf = 自建中文稀疏向量（v1 零依赖实现，模型/依赖缺失时自动降级）。
        "embedder": "onnx",
        # 批次③ 项目专属 corpus 隔离检索：True = 注入端按语境构造 where——
        #   普通会话召回 note_md/experience/本宠物 chat/profile，不召回任何项目语料；
        #   归属项目会话额外召回该项目 project_cand(confirmed/archived)/project_md。
        #   False = 全库检索（v2 初版行为，不隔离）。
        "isolate_project": True,
        # 本地 embedding 模型与向量库目录（相对路径按项目根解析；assets 下随宠物共享）
        "model_dir": "assets/shared/models/bge-small-zh-v1.5",
        "store_dir": "assets/memory/vector",
        "max_context_chars": 1500,
        "cache_dir": "memory_retrieval/.cache"
    },
    # V11 记忆系统阶段2批次②：会话蒸馏（写侧生成逻辑）。
    # 属记忆本体功能（默认开启，频次低：每 N 轮一次 + 会话结束一次），
    # 与 RAG（读侧，默认关闭）解耦，勿混用两段配置。
    "memory": {
        "enabled": True,
        "distill_every_n_rounds": 10,
        "notes_max_entries": 20,
        "distill_model": "",
        "distill_max_chars": 12000,
        # 记忆任务审计（全局横切能力）：记录任务执行时间/类型/变更内容，落 audit.db。
        "audit": {
            "enabled": True,
            "include_retrieve": True,
            "max_entries": 2000
        },
        # 技能经验库（批次③）：全局一份 assets/shared/experience.json。
        # enabled=调用成功即蒸馏总开关；cooldown_sec=同技能冷却去抖；
        # archive_path=「归档到 Obsidian」目标 md（人读共享文件，config 可配）。
        "experience": {
            "enabled": True,
            "cooldown_sec": 300,
            "max_chars": 2000,
            "archive_path": "~/Documents/AI-怂咪/20-Areas/桌面宠物/技能经验库.md"
        },
        # 项目域 L2 记录（assets/shared/projects/<key>/）：per-project 候选 + 人审归档。
        # enabled=项目记录蒸馏总开关；distill_every_n_rounds=每 N 轮蒸馏一次增量；
        # cooldown_sec=同项目同会话冷却去抖；max_chars=单次采样字符预算。
        "project": {
            "enabled": True,
            "distill_every_n_rounds": 6,
            "cooldown_sec": 120,
            "max_chars": 6000
        }
    },
    "show_reasoning": False,
    "show_tool_calls": True,
    "display": {
        "fps": 30,
        "bubble_extra_height": 100,
        "menu_area_width": 230,
        "target_pet_height": 200
    },
    "bubble": {
        "auto_interval_min": 300,
        "auto_interval_max": 600,
        "auto_duration_min": 120,
        "auto_duration_max": 240,
        "enabled": True
    },
    "bubble_colors": [
        {"name": "薄荷绿", "rgb": [181, 228, 210]},
        {"name": "樱花粉", "rgb": [255, 204, 204]},
        {"name": "奶油黄", "rgb": [255, 243, 176]},
        {"name": "婴儿蓝", "rgb": [185, 215, 238]},
        {"name": "薰衣草紫", "rgb": [221, 204, 242]},
        {"name": "蜜瓜橙", "rgb": [255, 218, 185]},
        {"name": "天空灰", "rgb": [210, 210, 225]}
    ],
    "badge_text_colors": [
        {"name": "深绿", "rgb": [0, 100, 0]},
        {"name": "墨绿", "rgb": [0, 80, 0]},
        {"name": "白色", "rgb": [255, 255, 255]},
        {"name": "黑色", "rgb": [0, 0, 0]},
        {"name": "金色", "rgb": [255, 215, 0]},
        {"name": "粉色", "rgb": [255, 105, 180]},
        {"name": "浅蓝", "rgb": [173, 216, 230]},
        {"name": "橙色", "rgb": [255, 165, 0]}
    ],
    "default_pet_settings": {
        "scale": 0.12,
        "animation_speed": 0.4,
        "random_move": False,
        "show_mood": False,
        "badge_enabled": True,
        "bubble_enabled": True,
        "bubble_color": [255, 204, 204],
        "badge_text_color": [0, 100, 0]
    },
    "quotes": [
        "今天也是元气满满的一天喵～",
        "铲屎的，你在看什么呀？",
        "好想睡个懒觉... zzz",
        "小鱼干藏在哪里了？",
        "摸摸我的头，会有好运哦！",
        "窗外的小鸟好有趣！",
        "你说我可爱，我听到了～",
        "今天的太阳好暖和～",
        "在想什么？想我了吗？",
        "喵呜～",
        "本喵有点无聊，陪我玩嘛",
        "桌子上的东西是给我的吗？",
        "我好像又胖了一点点...",
        "不要点那个，点我！",
        "喵生苦短，及时行乐"
    ],
    "default_sequence": [
        ["小狗睡觉", 10],
        ["小狗起床", 1],
        ["小狗站立", 0]
    ],
    "fonts": {
        "search_paths": [
            ["/System/Library/Fonts/PingFang.ttc", 0],
            ["/System/Library/Fonts/PingFang.ttc", 1],
            ["/System/Library/Fonts/STHeiti Light.ttc", 0],
            ["/System/Library/Fonts/STHeiti Medium.ttc", 0],
            ["/Library/Fonts/Arial Unicode.ttf", None]
        ]
    },
    "building": {
        "orientation": "vertical",
        "max_visible": 5,
        "spacing": 0
    },
    "models": [
        {
            "name": "DeepSeek-V3",
            "api_url": "https://api.deepseek.com/v1/chat/completions",
            "api_key": "",
            "status": "inactive",
            "max_reply_tokens": 30,
            # 视觉模式【独立】的输出额度，仅在带图请求时生效。
            # 与 max_reply_tokens 分开，避免为看图而抬高闲聊额度造成 token 浪费。
            "vision_max_reply_tokens": 4000
        }
    ],
    "global_api": {
        "proxy": ""
    },
    # V8 多模态：聊天图片存储与单次上限
    "chat_images_dir": "assets/chat_images",
    "max_images_per_message": 5,
    # V8 多模态：上传前压缩（先压缩再上传模型，避免浪费 token）
    # - max_dimension：单张最长边像素上限，超出自动等比缩放
    # - max_bytes：压缩后若仍超过此体积（字节），提示用户（仅提示，仍发送压缩版）
    # - jpeg_quality：压缩质量（1-100），统一转 JPEG 上传
    "image_compression": {
        "max_dimension": 2048,
        "max_bytes": 5242880,
        "jpeg_quality": 80
    },
    # config.py 的 DEFAULT_CONFIG 中添加/修改
    "accounting": {
        "enabled": True,
        "target_file": "~/Documents/记账.md",
        "parsing_mode": "rule_based",
        "trigger": "@记账",
        "expense_categories": {
            "日常花费": ["餐饮", "交通", "购物", "娱乐", "日用", "通讯"],
            "特殊花费": ["医疗", "旅行", "人情", "大件", "其他"]
        },
        "income_categories": {
            "工作收入": ["工资", "奖金", "补贴"],
            "投资收入": ["股票", "基金", "利息"],
            "其他收入": ["红包", "退款", "兼职"]
        }
    },
    "skills": [
        {
            "type": "accounting",
            "enabled": True,
            "trigger": "@记账",
            "mode": "hybrid",
            "prompt_template": "你是一个记账助手。今天是 {today}。分类列表：{categories}。从用户输入提取信息，输出 JSON：{\"date\":\"...\", \"type\":\"支出/收入\", \"category\":\"...\", \"subcategory\":\"...\", \"amount\":..., \"note\":\"...\"}",
            "target_file": "~/Documents/记账.md",
            "categories": {
                "支出": {
                    "日常花费": ["餐饮", "交通", "购物", "娱乐", "日用", "通讯"],
                    "特殊花费": ["医疗", "旅行", "人情", "大件", "其他"]
                },
                "收入": {
                    "工作收入": ["工资", "奖金", "补贴"],
                    "投资收入": ["股票", "基金", "利息"],
                    "其他收入": ["红包", "退款", "兼职"]
                }
            }
        }
    ],
    # config.py 中 DEFAULT_CONFIG 增加
    "assets": [
        {
            "id": "gold",
            "name": "黄金",
            "dashboard": "黄金看板.md",
            "data_dir": "金融数据",
            "indicators": [
                {"id": "gold_price", "name": "黄金价格", "file": "黄金价格.md", "columns": ["日期", "价格(美元)"], "frequency": "日"},
                {"id": "cpi", "name": "CPI", "file": "CPI.md", "columns": ["日期", "前值", "预期", "公布值"], "frequency": "月"},
                {"id": "ppi", "name": "PPI", "file": "PPI.md", "columns": ["日期", "前值", "预期", "公布值"], "frequency": "月"},
                {"id": "fedrate", "name": "美联储利率", "file": "美联储利率.md", "columns": ["日期", "利率(%)"], "frequency": "不定期"},
                {"id": "ustreasury", "name": "美债收益率", "file": "美债收益率.md", "columns": ["日期", "2年期", "5年期", "10年期", "30年期"], "frequency": "日"},
                {"id": "northfarm", "name": "非农就业", "file": "非农就业.md", "columns": ["日期", "新增(万)", "失业率(%)"], "frequency": "月"},
                {"id": "dxy", "name": "美元指数", "file": "美元指数.md", "columns": ["日期", "收盘价"], "frequency": "日"},
                {"id": "cbuy", "name": "央行购金", "file": "央行购金.md", "columns": ["季度", "购金量(吨)"], "frequency": "季"},
                {"id": "vix", "name": "VIX恐慌指数", "file": "VIX恐慌指数.md", "columns": ["日期", "收盘价"], "frequency": "日"}
            ]
        }
    ],
    "agents": [
        {
            "id": "orchestrator",
            "name": "主Agent",
            "type": "orchestrator",
            "description": "负责意图识别和任务分发",
            "model": "deepseek-v4-flash",
            "routing_threshold": 0.7,
            "enabled": True,
            # 是否允许处理用户上传的图片（关闭时忽略图片，仅按文字理解并提示用户）
            "allow_vision": True
        },
        {
            "id": "accounting",
            "name": "记账助手",
            "type": "specialist",
            "description": "处理财务记录、分类、查询",
            "trigger_keywords": ["记账", "花了", "消费", "买了", "收入"],
            "tools": ["accounting_skill"],
            "model": "default",
            "enabled": True,
            "allow_vision": True
        },
        {
            "id": "gold_analysis",
            "name": "黄金分析",
            "type": "specialist",
            "description": "金价查询、指标录入、看板打开",
            "trigger_keywords": ["黄金", "金价", "CPI", "非农", "美元指数"],
            "tools": ["gold_price_skill", "gold_data_skill"],
            "model": "default",
            "enabled": True,
            "allow_vision": False
        }
    ]
}


def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                config = json.load(f)
                config = _migrate_old_colors(config)   # 迁移旧格式
                return _fill_defaults(config)
        except Exception as e:
            print(f"配置文件已损坏，正在重建: {e}")
            os.remove(CONFIG_FILE)
    config = DEFAULT_CONFIG.copy()
    save_config(config)

    # 迁移旧 accounting 配置到 skills
    if "accounting" in config and isinstance(config["accounting"], dict):
        old = config["accounting"]
        # 检查是否已经有 accounting skill
        skills = config.get("skills", [])
        has_accounting = any(s.get("type") == "accounting" for s in skills)
        if not has_accounting:
            new_skill = {
                "type": "accounting",
                "enabled": old.get("enabled", True),
                "trigger": old.get("trigger", "@记账"),
                "mode": old.get("parsing_mode", "hybrid"),
                "prompt_template": old.get("prompt_template", "你是一个记账助手..."),
                "target_file": old.get("target_file", "~/Documents/记账.md"),
                "categories": {
                    "支出": old.get("expense_categories", {}),
                    "收入": old.get("income_categories", {})
                }
            }
            # 如果 prompt_template 不在旧配置中，使用默认值
            if "prompt_template" not in old:
                new_skill["prompt_template"] = "你是一个记账助手。今天是 {today}。分类列表：{categories}。从用户输入提取信息，输出 JSON：{\"date\":\"...\", \"type\":\"支出/收入\", \"category\":\"...\", \"subcategory\":\"...\", \"amount\":..., \"note\":\"...\"}"
            skills.append(new_skill)
            config["skills"] = skills
        # 删除旧字段
        del config["accounting"]
        
        save_config(config)

    return config


def save_config(config):
    try:
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"保存配置失败: {e}")


def get_show_reasoning():
    """是否将推理模型的思考过程（reasoning_content）展示在聊天框中。"""
    return bool(load_config().get("show_reasoning", False))


def set_show_reasoning(value):
    cfg = load_config()
    cfg["show_reasoning"] = bool(value)
    save_config(cfg)


def get_show_tool_calls():
    """是否在聊天框中展示工具调用卡片。"""
    return bool(load_config().get("show_tool_calls", True))


def set_show_tool_calls(value):
    cfg = load_config()
    cfg["show_tool_calls"] = bool(value)
    save_config(cfg)


def get_chat_render_window():
    """聊天记录渲染窗口配置（config.chat_render_window，缺省 40/30）。

    唯一真源：聊天会话加载窗口（chat_session._chat_render_window 委托本函数）
    与全局设置页「聊天窗口设置」共用，避免两处独立解析漂移。

    返回值 (initial, step)：initial = 打开/切换会话初始渲染条数；
    step = load_earlier 滚动到顶的补全步长。代码数字仅作文案缺省值，
    不得覆盖配置（修改原则：配置归配置）。
    """
    try:
        cfg = load_config().get("chat_render_window") or {}
    except Exception:
        cfg = {}
    try:
        initial = int(cfg.get("initial", 40))
    except (TypeError, ValueError):
        initial = 40
    try:
        step = int(cfg.get("load_earlier_step", 30))
    except (TypeError, ValueError):
        step = 30
    return max(1, initial), max(1, step)


def get_chat_window_size():
    """返回聊天窗口物理尺寸配置字典（config.chat_window）。

    唯一真源：chat_window._build_window / windowWillClose_。
    返回字段：width / height（默认尺寸）、min_width / min_height（最小尺寸约束）、
    last_width / last_height（上次关闭时持久化的尺寸，0 表示尚未持久化）。

    字段缺失回落 DEFAULT_CONFIG（修改原则：配置归配置）。
    """
    try:
        cfg = load_config().get("chat_window") or {}
    except Exception:
        cfg = {}
    default = DEFAULT_CONFIG.get("chat_window", {})
    merged = dict(default)
    merged.update(cfg)
    return merged


def set_chat_window_last_size(width, height):
    """聊天窗口关闭时持久化当前尺寸到 config.chat_window.last_width / last_height。

    异常仅 WARN，绝不抛：窗口关闭路径必须不阻断。
    """
    try:
        cfg = load_config()
        if "chat_window" not in cfg or not isinstance(cfg.get("chat_window"), dict):
            cfg["chat_window"] = {}
        try:
            cfg["chat_window"]["last_width"] = int(width)
        except (TypeError, ValueError):
            cfg["chat_window"]["last_width"] = 0
        try:
            cfg["chat_window"]["last_height"] = int(height)
        except (TypeError, ValueError):
            cfg["chat_window"]["last_height"] = 0
        save_config(cfg)
    except Exception as _e:
        print(f"[config] 持久化 chat_window 尺寸失败: {_e}")


def _accounting_ledger_dir(full_cfg):
    """记账目录 = accounting 技能 target_file 的父目录（账本按月落盘处，Obsidian 150-Finance 等）。

    与 corpus_dirs 分离的真源：记账目录只在记账技能配置一处维护，
    RAG 读取侧自动跟随，换记账目录后无需在 rag.corpus_dirs 二次登记。
    返回 None 表示无可并入目录（未启用/未配置/目录不存在）。
    """
    try:
        skills = (full_cfg or {}).get("skills") or []
    except Exception:
        return None
    for s in skills:
        if not isinstance(s, dict):
            continue
        if s.get("type") == "accounting" and s.get("enabled"):
            tf = str(s.get("target_file") or "").strip()
            if tf:
                d = os.path.dirname(os.path.expanduser(tf))
                if d and os.path.isdir(d):
                    return d
    return None


def get_rag_config():
    """返回 RAG（混合检索）配置字典，缺失字段回落 DEFAULT_CONFIG，保证调用方始终拿到完整结构。

    corpus_dirs 里自动并入记账目录（accounting 技能 target_file 的父目录）：
    让账本（含「旅游」等消费记录）成为 note_md 语料的一部分被记忆检索召回。
    配置真源仍各自独立——corpus_dirs 是手工语料列表，记账目录从 skills[] 推导，
    二者任何一方变更都能正确反映；调用方（vector 扫描 / 记忆库预览 / 全局设置展示）
    统一读本函数，口径一致。
    """
    try:
        full_cfg = load_config()
        cfg = full_cfg.get("rag") or {}
    except Exception:
        full_cfg = None
        cfg = {}
    default = DEFAULT_CONFIG.get("rag", {})
    merged = dict(default)
    merged.update(cfg)
    ldir = _accounting_ledger_dir(full_cfg)
    if ldir:
        dirs = list(merged.get("corpus_dirs") or [])
        key = os.path.normpath(ldir)
        dup = any(os.path.normpath(os.path.expanduser(d)) == key for d in dirs)
        if not dup:
            dirs.append(ldir)
        merged["corpus_dirs"] = dirs
    return merged


def is_rag_enabled():
    """RAG 是否启用（默认关闭，需显式开启；开启后聊天流会注入检索到的记忆上下文）。"""
    return bool(get_rag_config().get("enabled", False))


def set_rag_enabled(value):
    cfg = load_config()
    if "rag" not in cfg or not isinstance(cfg.get("rag"), dict):
        cfg["rag"] = {}
    cfg["rag"]["enabled"] = bool(value)
    save_config(cfg)


def get_memory_config():
    """返回 V11 记忆蒸馏（写侧）配置字典，缺失字段回落 DEFAULT_CONFIG。

    唯一真源：memory_distill 模块的触发阈值 / 纪要环形窗口 / 蒸馏模型。
    代码数字仅作文案缺省值，不得覆盖配置（修改原则：配置归配置）。
    """
    try:
        cfg = load_config().get("memory") or {}
    except Exception:
        cfg = {}
    default = DEFAULT_CONFIG.get("memory", {})
    merged = dict(default)
    merged.update(cfg)
    return merged


def is_memory_distill_enabled():
    """记忆蒸馏是否启用（写侧本体功能，默认开启）。"""
    return bool(get_memory_config().get("enabled", True))


def get_memory_audit_config():
    """记忆任务审计配置（config.memory.audit，全局横切，非 per-pet）。

    唯一真源：memory_audit 模块的 enabled / include_retrieve / max_entries。
    · enabled：总开关（默认开，落 audit.db memory_task_logs 表）；
    · include_retrieve：是否记录读侧检索命中（默认开，但受 RAG enabled 双重控制）；
    · max_entries：环形保留条数上限（超出淘汰最老）。
    独立深合并，避免 get_memory_config 的浅合并把用户子段整段覆盖丢默认。
    """
    default = (DEFAULT_CONFIG.get("memory", {}).get("audit", {}) or {})
    try:
        cfg = load_config().get("memory", {}).get("audit") or {}
    except Exception:
        cfg = {}
    merged = dict(default)
    for k, v in (cfg or {}).items():
        merged[k] = v if v is not None else default.get(k)
    return merged


def is_memory_audit_enabled():
    """记忆任务审计是否启用（总开关）。"""
    return bool(get_memory_audit_config().get("enabled", True))


def get_memory_experience_config():
    """技能经验库配置（config.memory.experience，全局共享，非 per-pet）。

    唯一真源：experience_distill / experience_store / UI 的经验触发阈值与归档目标。
    · enabled：技能/API 工具调用成功即蒸馏总开关（默认开）；
    · cooldown_sec：同技能冷却去抖秒数（防连发轰炸，默认 300）；
    · max_chars：单条经验采样字符预算；
    · archive_path：「归档到 Obsidian」目标 md 路径（~ 展开，可配置）。
    独立深合并，避免 get_memory_config 的浅合并把用户子段整段覆盖丢默认。
    """
    default = (DEFAULT_CONFIG.get("memory", {}).get("experience", {}) or {})
    try:
        cfg = load_config().get("memory", {}).get("experience") or {}
    except Exception:
        cfg = {}
    merged = dict(default)
    for k, v in (cfg or {}).items():
        merged[k] = v if v is not None else default.get(k)
    return merged


def is_memory_experience_enabled():
    """技能经验蒸馏是否启用（默认开）。"""
    return bool(get_memory_experience_config().get("enabled", True))


def get_memory_project_config():
    """项目域 L2 记录配置（config.memory.project，per-project 候选 + 人审归档）。

    唯一真源：project_distill / project_store / 聊天窗项目工作台的蒸馏阈值。
    · enabled：项目记录蒸馏总开关（默认开）；
    · distill_every_n_rounds：每 N 个 user 轮次蒸馏一次项目增量；
    · cooldown_sec：同项目同会话冷却去抖秒数；
    · max_chars：单次采样字符预算。
    独立深合并，避免 get_memory_config 的浅合并把用户子段整段覆盖丢默认。
    """
    default = (DEFAULT_CONFIG.get("memory", {}).get("project", {}) or {})
    try:
        cfg = load_config().get("memory", {}).get("project") or {}
    except Exception:
        cfg = {}
    merged = dict(default)
    for k, v in (cfg or {}).items():
        merged[k] = v if v is not None else default.get(k)
    return merged


def is_memory_project_enabled():
    """项目记录蒸馏是否启用（默认开）。"""
    return bool(get_memory_project_config().get("enabled", True))


def _fill_defaults(config):
    def update(d, u):
        for k, v in u.items():
            if k not in d:
                d[k] = v
            elif isinstance(v, dict) and isinstance(d[k], dict):
                update(d[k], v)
    update(config, DEFAULT_CONFIG)
    return config


def _migrate_old_colors(config):
    """将旧的字典格式颜色转换为列表格式"""
    for key in ["bubble_colors", "badge_text_colors"]:
        old = config.get(key)
        if isinstance(old, dict):
            new_list = []
            for name, rgb in old.items():
                new_list.append({"name": name, "rgb": rgb})
            config[key] = new_list
    return config


# ---------- 宠物列表管理 ----------
def load_pets():
    if os.path.exists(PETS_FILE):
        try:
            with open(PETS_FILE, 'r', encoding='utf-8') as f:
                pets = json.load(f)
                default_settings = DEFAULT_CONFIG["default_pet_settings"].copy()
                for pet in pets:
                    if "settings" not in pet:
                        pet["settings"] = default_settings.copy()
                    else:
                        for k, v in default_settings.items():
                            if k not in pet["settings"]:
                                pet["settings"][k] = v
                if not all("system_name" in p and "display_name" in p for p in pets):
                    return _migrate_from_assets()
                return pets
        except Exception as e:
            print(f"[WARN] pets.json 读取/校验失败，回退从 assets 迁移: {e}")
    return _migrate_from_assets()


def save_pets(pets):
    with open(PETS_FILE, 'w', encoding='utf-8') as f:
        json.dump(pets, f, ensure_ascii=False, indent=2)


def _migrate_from_assets():
    pets = []
    if os.path.isdir(ASSETS_DIR):
        for name in os.listdir(ASSETS_DIR):
            full = os.path.join(ASSETS_DIR, name)
            if os.path.isdir(full) and not name.startswith('.'):
                pets.append({
                    "display_name": name,
                    "system_name": name,
                    "status": "active" if len(pets) == 0 else "inactive",
                    "settings": DEFAULT_CONFIG["default_pet_settings"].copy()
                })
    if not pets:
        default_system = "xiaogou"
        default_display = "小狗"
        old_actions = []
        for item in os.listdir(ASSETS_DIR):
            if os.path.isdir(os.path.join(ASSETS_DIR, item)) and not item.startswith('.'):
                old_actions.append(item)
        if old_actions:
            os.makedirs(os.path.join(ASSETS_DIR, default_system), exist_ok=True)
            for act in old_actions:
                src = os.path.join(ASSETS_DIR, act)
                dst = os.path.join(ASSETS_DIR, default_system, act)
                if not os.path.exists(dst):
                    os.rename(src, dst)
        pets.append({
            "display_name": default_display,
            "system_name": default_system,
            "status": "active",
            "settings": DEFAULT_CONFIG["default_pet_settings"].copy()
        })
    save_pets(pets)
    return pets


# ---------- 模型列表管理 ----------
def load_models():
    config = load_config()
    models = config.get("models", [])
    if not isinstance(models, list):
        return []
    # type 迁移兜底：旧条目缺 type 视为 chat（仅对话）；embedding=仅向量嵌入、both=对话+嵌入
    for m in models:
        if isinstance(m, dict) and not m.get("type"):
            m["type"] = "chat"
    return models


def save_models(models):
    config = load_config()
    config["models"] = models
    save_config(config)