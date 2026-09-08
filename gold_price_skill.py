# gold_price_skill.py
import time
import json
import requests
from datetime import datetime, timedelta
from skill_base import BaseSkill
from config import load_config, save_config, load_models

class GoldPriceSkill(BaseSkill):
    def __init__(self, skill_config, skill_index=-1):
        super().__init__(skill_config)
        self.skill_index = skill_index
        self._init_from_config(skill_config)

    def _init_from_config(self, config_dict):
        self.cache_ttl = config_dict.get("cache_ttl", 86400)
        self.last_fetch_date = config_dict.get("last_fetch_date", "")
        self.ai_fallback = config_dict.get("ai_fallback", False)
        self.prompt_template = config_dict.get("prompt_template", "")
        self.sources = []
        sources_text = config_dict.get("sources_text", "")
        if sources_text:
            self.sources = self._parse_sources_text(sources_text)
        elif config_dict.get("sources"):
            for src in config_dict["sources"]:
                self.sources.append({
                    "name": src.get("name", ""),
                    "url": src.get("url", ""),
                    "key": src.get("key", ""),
                    "formula": src.get("formula", ""),
                    "headers": src.get("headers", "")
                })
        if not self.sources:
            self.sources = [{
                "name": "MetalPrice",
                "url": "https://api.metalpriceapi.com/v1/latest?api_key=1f7d6caa0573701bec65cc8f81342fa2&base=USD&currencies=XAU,CNY",
                "formula": "(1 / data['rates']['XAU']) / 31.1035 * data['rates']['CNY']",
                "key": "",
                "headers": ""
            }]

        # 关键修复：只在首次调用时初始化缓存，后续保持缓存数据
        if not hasattr(self, 'cached_data'):
            self.cached_data = None
            self.cached_price = None
            self.last_fetch_timestamp = 0

    def _refresh_config(self):
        if self.skill_index >= 0:
            config = load_config()
            skills = config.get("skills", [])
            if self.skill_index < len(skills):
                new_config = skills[self.skill_index]
                if new_config.get("type") == "gold_price":
                    self.config = new_config
                    self.trigger = new_config.get('trigger', '')
                    self.enabled = new_config.get('enabled', True)
                    self._init_from_config(new_config)

    def _save_last_fetch_date(self):
        config = load_config()
        skills = config.get("skills", [])
        if 0 <= self.skill_index < len(skills):
            skills[self.skill_index]["last_fetch_date"] = self.last_fetch_date
            config["skills"] = skills
            save_config(config)
            print(f"[金价] 已保存 last_fetch_date = {self.last_fetch_date}")
        else:
            print("[金价] 警告：skill_index 无效，无法保存日期")

    def can_handle(self, user_text):
        self._refresh_config()
        return super().can_handle(user_text)

    def execute(self, user_text, chat_window):
        self._refresh_config()
        now = time.time()
        today_str = datetime.now().strftime('%Y-%m-%d')

        print(f"[金价] 当前 last_fetch_date={self.last_fetch_date}, today={today_str}")

        should_fetch = False
        if self.cached_price is None:
            should_fetch = True
            print("[金价] 缓存为空，需要获取")
        elif self.last_fetch_date != today_str:
            now_beijing = datetime.now()
            update_time = now_beijing.replace(hour=7, minute=59, second=0, microsecond=0)
            if now_beijing >= update_time:
                should_fetch = True
                print("[金价] 日期变更且已过更新时刻，需要获取")
            else:
                print("[金价] 日期变更但未到更新时刻，仍使用缓存")
        else:
            print("[金价] 今日已获取，使用缓存")

        if not should_fetch:
            if self.cached_price is not None and self.cached_data is not None:
                reply = self._format_reply(self.cached_price, self.cached_data, from_cache=True)
                return True, reply, None
            else:
                should_fetch = True

        # 遍历数据源获取新数据
        for src in self.sources:
            try:
                url = src["url"]
                key = src.get("key", "")
                if key and "api_key" not in url:
                    sep = "&" if "?" in url else "?"
                    url += f"{sep}api_key={key}"
                headers = {}
                if src.get("headers"):
                    try:
                        headers = json.loads(src["headers"])
                    except Exception as e:
                        print(f"[WARN] 金价数据源 headers JSON 解析失败，已回退为空 headers: {e}")
                resp = requests.get(url, headers=headers, timeout=10)
                if resp.status_code != 200:
                    continue
                data = resp.json()
                formula = src["formula"]
                price = self._eval_formula(formula, data)
                if price is not None:
                    self.cached_price = price
                    self.cached_data = data
                    self.last_fetch_timestamp = now
                    self.last_fetch_date = today_str
                    self._save_last_fetch_date()
                    print(f"[金价] 已更新缓存，日期={today_str}")
                    reply = self._format_reply(price, data, from_cache=False)
                    return True, reply, None
            except Exception:
                continue

        # 所有源失败，若有旧缓存则返回旧数据
        if self.cached_price is not None and self.cached_data is not None:
            reply = self._format_reply(self.cached_price, self.cached_data, from_cache=True)
            return True, reply, None

        return False, "金价查询失败，所有数据源均不可用", None

    def _eval_formula(self, formula, data):
        try:
            safe_globals = {
                "data": data,
                "round": round, "min": min, "max": max, "abs": abs,
                "float": float, "int": int, "str": str,
                "True": True, "False": False, "None": None,
                "__builtins__": {}
            }
            return float(eval(formula, safe_globals))
        except Exception:
            return None

    def _parse_sources_text(self, text):
        sources = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split("|")
            if len(parts) >= 4:
                source = {
                    "name": parts[0].strip(),
                    "url": parts[1].strip(),
                    "key": parts[2].strip(),
                    "formula": parts[3].strip(),
                    "headers": parts[4].strip() if len(parts) >= 5 else ""
                }
                sources.append(source)
            elif len(parts) == 3:
                sources.append({
                    "name": parts[0].strip(),
                    "url": parts[1].strip(),
                    "key": "",
                    "formula": parts[2].strip(),
                    "headers": ""
                })
        return sources

    def _format_reply(self, price, data=None, from_cache=False):
        timestamp = data.get("timestamp") if data else None
        if timestamp:
            dt = datetime.utcfromtimestamp(timestamp) + timedelta(hours=8)
            time_str = dt.strftime('%Y-%m-%d %H:%M') + " (数据更新时间)"
        else:
            time_str = "获取时间未知"

        source_hint = "（数据已缓存）" if from_cache else "（今日已更新）"

        reply = (
            f"参考金价（24小时延迟）{source_hint}\n"
            f"数据时间：{time_str}\n"
            f"国内现货：¥ {price:.2f} /克\n"
        )
        if data and "rates" in data:
            rates = data["rates"]
            xau = rates.get("XAU")
            if xau:
                usd_per_ounce = 1 / xau
                reply += f"国际金价：$ {usd_per_ounce:.2f} /盎司\n"
        return reply