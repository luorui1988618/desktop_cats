# gold_price_config_window.py
import AppKit
import Foundation
import objc
from config import load_config, save_config

class GoldPriceConfigWindow(AppKit.NSWindow):
    def initWithSkillIndex_(self, skill_index):
        self.skill_index = skill_index
        self = objc.super(GoldPriceConfigWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 550, 530),   # 增加高度以适应用法区域
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.setTitle_("金价配置")
        self.setReleasedWhenClosed_(False)

        self.config = load_config()
        self.skills = self.config.get("skills", [])
        if 0 <= skill_index < len(self.skills):
            self.skill_config = self.skills[skill_index]
        else:
            self.skill_config = {
                "type": "gold_price",
                "enabled": True,
                "trigger": "@金价",
                "cache_ttl": 600,
                "sources_text": "MetalPrice|https://api.metalpriceapi.com/v1/latest?api_key=1f7d6caa0573701bec65cc8f81342fa2&base=USD&currencies=XAU,CNY|| (1 / data['rates']['XAU']) / 31.1035 * data['rates']['CNY']",
                "usage": "查询国内现货和国际金价（延迟24小时，每日7:59更新）。\n直接输入 @金价 即可，无需参数。"
            }
        self._buildUI()
        self.center()
        return self

    def _buildUI(self):
        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 530, 510))
        content.setFlipped_(True)

        y = 10

        # 触发词
        trig_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 80, 25))
        trig_label.setStringValue_("触发词:"); trig_label.setBezeled_(False); trig_label.setDrawsBackground_(False); trig_label.setEditable_(False)
        content.addSubview_(trig_label)
        self.trigger_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(95, y, 150, 25))
        self.trigger_input.setStringValue_(self.skill_config.get("trigger", "@金价"))
        content.addSubview_(self.trigger_input)
        y += 35

        # 启用
        enabled_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 80, 25))
        enabled_label.setStringValue_("启用:"); enabled_label.setBezeled_(False); enabled_label.setDrawsBackground_(False); enabled_label.setEditable_(False)
        content.addSubview_(enabled_label)
        self.enabled_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(95, y, 80, 25))
        self.enabled_btn.setButtonType_(AppKit.NSSwitchButton)
        self.enabled_btn.setTitle_("启用")
        self.enabled_btn.setState_(AppKit.NSControlStateValueOn if self.skill_config.get("enabled", True) else AppKit.NSControlStateValueOff)
        content.addSubview_(self.enabled_btn)
        y += 35

        # 缓存时间（秒）
        cache_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 80, 25))
        cache_label.setStringValue_("缓存(秒):"); cache_label.setBezeled_(False); cache_label.setDrawsBackground_(False); cache_label.setEditable_(False)
        content.addSubview_(cache_label)
        self.cache_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(95, y, 100, 25))
        self.cache_input.setStringValue_(str(self.skill_config.get("cache_ttl", 600)))
        content.addSubview_(self.cache_input)
        y += 40

        # 数据源配置（多行文本）
        src_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 400, 20))
        src_label.setStringValue_("数据源（每行：名称|URL|Key|计算公式，Key 可空，公式示例：(1/data['rates']['XAU'])/31.1035*data['rates']['CNY']）")
        src_label.setBezeled_(False); src_label.setDrawsBackground_(False); src_label.setEditable_(False)
        src_label.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        content.addSubview_(src_label)
        y += 25
        src_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 500, 180))
        src_scroll.setHasVerticalScroller_(True)
        src_scroll.setBorderType_(AppKit.NSBezelBorder)
        self.sources_text_view = AppKit.NSTextView.alloc().initWithFrame_(src_scroll.bounds())
        self.sources_text_view.setRichText_(False)
        self.sources_text_view.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        if self.skill_config.get("sources_text"):
            self.sources_text_view.setString_(self.skill_config["sources_text"])
        else:
            lines = []
            for src in self.skill_config.get("sources", []):
                lines.append(f"{src.get('name','')}|{src.get('url','')}|{src.get('key','')}|{src.get('formula','')}")
            self.sources_text_view.setString_("\n".join(lines))
        src_scroll.setDocumentView_(self.sources_text_view)
        content.addSubview_(src_scroll)
        y += 190

        # 用法说明编辑区
        usage_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 100, 20))
        usage_label.setStringValue_("使用说明:")
        usage_label.setBezeled_(False); usage_label.setDrawsBackground_(False); usage_label.setEditable_(False)
        usage_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        content.addSubview_(usage_label)
        y += 25
        usage_scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 500, 60))
        usage_scroll.setHasVerticalScroller_(True)
        usage_scroll.setBorderType_(AppKit.NSBezelBorder)
        self.usage_view = AppKit.NSTextView.alloc().initWithFrame_(usage_scroll.bounds())
        self.usage_view.setRichText_(False)
        self.usage_view.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        usage_text = self.skill_config.get("usage", "查询国内现货和国际金价（延迟24小时，每日7:59更新）。\n直接输入 @金价 即可，无需参数。")
        self.usage_view.setString_(usage_text)
        usage_scroll.setDocumentView_(self.usage_view)
        content.addSubview_(usage_scroll)
        y += 70

        # 保存按钮
        save_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(430, y, 100, 30))
        save_btn.setTitle_("保存"); save_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save_btn.setTarget_(self); save_btn.setAction_("saveConfig:")
        content.addSubview_(save_btn)

        self.setContentView_(content)

    def saveConfig_(self, sender):
        trigger = self.trigger_input.stringValue().strip()
        cache_ttl = int(self.cache_input.stringValue()) if self.cache_input.stringValue().isdigit() else 600
        enabled = (self.enabled_btn.state() == AppKit.NSControlStateValueOn)
        sources_text = self.sources_text_view.string().strip()

        self.skill_config["trigger"] = trigger
        self.skill_config["cache_ttl"] = cache_ttl
        self.skill_config["enabled"] = enabled
        self.skill_config["sources_text"] = sources_text
        self.skill_config["usage"] = self.usage_view.string().strip()

        config = load_config()
        skills = config.get("skills", [])
        if 0 <= self.skill_index < len(skills):
            skills[self.skill_index] = self.skill_config
        else:
            skills.append(self.skill_config)
        config["skills"] = skills
        save_config(config)
        self.close()