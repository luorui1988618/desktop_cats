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
        "badge_text_color": [0, 100, 0],
        "chat_window_size": "small"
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
            "max_reply_tokens": 30
        }
    ],
    "global_api": {
        "proxy": ""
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
            "enabled": True
        },
        {
            "id": "accounting",
            "name": "记账助手",
            "type": "specialist",
            "description": "处理财务记录、分类、查询",
            "trigger_keywords": ["记账", "花了", "消费", "买了", "收入"],
            "tools": ["accounting_skill"],
            "model": "default",
            "enabled": True
        },
        {
            "id": "gold_analysis",
            "name": "黄金分析",
            "type": "specialist",
            "description": "金价查询、指标录入、看板打开",
            "trigger_keywords": ["黄金", "金价", "CPI", "非农", "美元指数"],
            "tools": ["gold_price_skill", "gold_data_skill"],
            "model": "default",
            "enabled": True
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
        except:
            pass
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
    return config.get("models", [])


def save_models(models):
    config = load_config()
    config["models"] = models
    save_config(config)