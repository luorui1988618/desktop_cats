class BaseSkill:
    """所有 Skill 的基类"""
    def __init__(self, config, skill_index=0):
        self.config = config
        self.trigger = config.get('trigger', '')
        self.enabled = config.get('enabled', True)

    @property
    def display_name(self):
        """从配置读取功能名称，若缺失则用默认映射"""
        name = self.config.get('display_name', '')
        if name:
            return name
        type_name = self.config.get('type', '')
        defaults = {
            'accounting': '记账助手',
            'gold_price': '金价查询'
        }
        return defaults.get(type_name, type_name)

    def can_handle(self, user_text: str) -> bool:
        """检查用户输入是否以触发词开头"""
        return user_text.startswith(self.trigger) if self.trigger else False

    def execute(self, user_text: str, chat_window, images=None) -> tuple:
        """执行技能。images 为可选多模态图片列表（仅记账等视觉技能使用）。"""
        raise NotImplementedError

    def get_edit_view(self, parent_window):
        return None