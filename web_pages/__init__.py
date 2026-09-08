# web_pages/__init__.py
# 导入即注册：集中 import 各页面模块，触发 register_page 填充 base.PAGE_REGISTRY。
# 任何 `from web_pages.base import WebPageWindow` 都会先执行本文件，保证注册表就绪。
from web_pages import base  # noqa: F401  确保 base 先行（其内部不依赖页面模块）

from web_pages import colors  # noqa: F401  # 气泡/名牌颜色编辑器
from web_pages import basic_config  # noqa: F401  # 宠物右键 · 基本配置（WKWebView 版）
from web_pages import models  # noqa: F401  # 模型管理
from web_pages import chat_shortcuts  # noqa: F401  # 聊天快捷入口
from web_pages import assets  # noqa: F401  # 资产指标（智能录入）
from web_pages import api_tool  # noqa: F401  # AI Tool 工具编辑器
from web_pages import agent  # noqa: F401  # Agent 配置
from web_pages import excel_template  # noqa: F401  # Excel 模板配置（批③）
from web_pages import ppt  # noqa: F401  # PPT 模板配置（批③）
from web_pages import audit_log  # noqa: F401  # AI 审计日志（Web 化）
from web_pages import pet_manager  # noqa: F401  # 管理宠物（Web 化）
from web_pages import sequence  # noqa: F401  # 宠物动作序列管理（Web 化）
from web_pages import action_list  # noqa: F401  # 原子动作管理（Web 化，替代 action_list_manager 原生窗口）
from web_pages import building  # noqa: F401  # 巡游大楼设置（Web 化）
from web_pages import memory  # noqa: F401  # 记忆库（L1/L2/L3 统一语义检索与浏览，向量化批次）
from web_pages import chat  # noqa: F401  # 宠物聊天页面（Web 化，重头）
