"""
数据加载模块
"""

import os
import pandas as pd
from .utils import normalize_path, get_timestamp


class DataLoader:
    """数据加载器"""

    def load_data_file(self, file_path):
        """加载数据文件（支持 xlsx, xls, csv）"""
        file_path = normalize_path(file_path)

        if file_path.endswith('.csv'):
            return pd.read_csv(file_path)
        else:
            return pd.read_excel(file_path)

    def validate_fields(self, df, expected_fields):
        """验证字段是否匹配"""
        df_columns = [str(c).strip() for c in df.columns]

        # 匹配字段名（忽略大小写和空格）
        matched = []
        errors = []

        for expected in expected_fields:
            found = False
            for col in df_columns:
                if col.lower().replace(' ', '') == expected.lower().replace(' ', ''):
                    matched.append(col)
                    found = True
                    break
            if not found:
                errors.append(f'缺少字段：{expected}')

        # 如果有额外的字段，警告但不阻止
        extra = [c for c in df_columns if c not in matched]
        if extra:
            errors.append(f'额外字段：{", ".join(extra)}')

        return len(errors) == 0, errors

    def preview_data(self, df, n=5):
        """生成数据预览"""
        if df is None or len(df) == 0:
            return '（无数据）'

        lines = []
        # 表头
        headers = list(df.columns)
        lines.append('| ' + ' | '.join(headers) + ' |')
        lines.append('| ' + ' | '.join(['---'] * len(headers)) + ' |')

        # 数据行
        for i in range(min(n, len(df))):
            row = df.iloc[i]
            values = [str(v)[:30] for v in row]
            lines.append('| ' + ' | '.join(values) + ' |')

        if len(df) > n:
            lines.append(f'... 共 {len(df)} 条记录')

        return '\n'.join(lines)

    def save_data(self, df, data_dir, template_name, timestamp):
        """保存数据到本地"""
        os.makedirs(data_dir, exist_ok=True)
        filename = f"{template_name}_数据_{timestamp}.xlsx"
        file_path = os.path.join(data_dir, filename)
        df.to_excel(file_path, index=False)
        return file_path

    def get_data_fields(self, df):
        """从 DataFrame 获取字段列表"""
        return [{'name': str(c), 'type': self._infer_type(df[c])} for c in df.columns]

    def _infer_type(self, series):
        """推断字段类型"""
        if pd.api.types.is_numeric_dtype(series):
            return 'number'
        elif pd.api.types.is_datetime64_any_dtype(series):
            return 'date'
        else:
            return 'text'