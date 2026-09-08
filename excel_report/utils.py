"""
Excel Report Skill 工具函数
"""

import os
import re
from datetime import datetime


def normalize_path(path):
    """标准化路径（支持 ~ 展开）"""
    if not path:
        return path
    path = os.path.expanduser(path)
    path = os.path.abspath(path)
    return path


def get_timestamp():
    """获取时间戳（用于文件名）"""
    return datetime.now().strftime('%Y%m%d_%H%M%S')


def safe_filename(name):
    """生成安全的文件名"""
    return re.sub(r'[\\/*?:"<>|]', '_', name)


def validate_value(value, rule):
    """验证单个值"""
    if not rule:
        return True, None

    rule_type = rule.get('type')
    rule_value = rule.get('value')
    message = rule.get('message', '值无效')

    if rule_type == 'required':
        if value is None or str(value).strip() == '':
            return False, message
    elif rule_type == 'gt':
        try:
            if float(value) <= float(rule_value):
                return False, message
        except (TypeError, ValueError):
            return False, f'无法比较：{value}'
    elif rule_type == 'lt':
        try:
            if float(value) >= float(rule_value):
                return False, message
        except (TypeError, ValueError):
            return False, f'无法比较：{value}'
    elif rule_type == 'regex':
        if not re.match(rule_value, str(value)):
            return False, message

    return True, None