"""
输出渲染器：支持 xlsx / md / json / csv
"""

import os
import json
import shutil
import pandas as pd
from datetime import datetime

from .utils import normalize_path


class OutputRenderer:
    """输出渲染器"""

    def get_extension(self, format_type):
        """获取文件扩展名"""
        extensions = {
            'xlsx': 'xlsx',
            'md': 'md',
            'json': 'json',
            'csv': 'csv',
            'txt': 'txt'
        }
        return extensions.get(format_type, 'xlsx')

    def render(self, results, format_type, output_path, **kwargs):
        """渲染输出"""
        format_type = format_type.lower()

        if format_type == 'xlsx':
            return self._render_xlsx(results, output_path)
        elif format_type == 'md':
            return self._render_md(results, output_path, **kwargs)
        elif format_type == 'json':
            return self._render_json(results, output_path)
        elif format_type == 'csv':
            return self._render_csv(results, output_path)
        else:
            return self._render_md(results, output_path, **kwargs)

    def _render_xlsx(self, results, output_path):
        """
        渲染为 Excel
        results 可能是:
        1. Workbook 对象 → 直接保存
        2. dict 键值对 → 转换为 DataFrame 保存
        """
        # ✅ 如果 results 是 Workbook 对象，直接保存
        if hasattr(results, 'save'):
            print(f"[DEBUG] 直接保存 Workbook 到: {output_path}")
            results.save(output_path)
            return output_path

        # 如果 results 是 dict，转换为 DataFrame
        if isinstance(results, dict):
            df = self._results_to_dataframe(results)
            df.to_excel(output_path, index=False)
            return output_path

        # 其他情况，转为 DataFrame
        df = self._results_to_dataframe(results)
        df.to_excel(output_path, index=False)
        return output_path

    def _render_md(self, results, output_path, **kwargs):
        """渲染为 Markdown"""
        template_name = kwargs.get('template_name', '报表')

        lines = [
            f"# {template_name}",
            f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
        ]

        if isinstance(results, dict):
            # 组织成表格
            lines.append("## 计算结果")
            lines.append("")
            lines.append("| 项目 | 数值 |")
            lines.append("|------|------|")

            for key, value in results.items():
                if value is None:
                    value = '（空）'
                elif isinstance(value, list):
                    value = ', '.join(str(v) for v in value)
                lines.append(f"| {key} | {value} |")

        elif isinstance(results, pd.DataFrame):
            lines.append("## 结果数据")
            lines.append("")
            lines.append(results.to_markdown(index=False))

        lines.append("")

        with open(output_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines))

        return output_path

    def _render_json(self, results, output_path):
        """渲染为 JSON"""
        if isinstance(results, dict):
            data = results
        elif isinstance(results, pd.DataFrame):
            data = results.to_dict(orient='records')
        else:
            data = {'results': results}

        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)

        return output_path

    def _render_csv(self, results, output_path):
        """渲染为 CSV"""
        df = self._results_to_dataframe(results)

        if df is not None and not df.empty:
            df.to_csv(output_path, index=False, encoding='utf-8-sig')
        else:
            # 创建空 CSV
            with open(output_path, 'w', encoding='utf-8-sig') as f:
                f.write('')

        return output_path

    def _results_to_dataframe(self, results):
        """将结果转换为 DataFrame"""
        if isinstance(results, pd.DataFrame):
            return results

        if isinstance(results, dict):
            data = []
            for key, value in results.items():
                if isinstance(value, list):
                    for v in value:
                        data.append({'项目': key, '数值': v})
                else:
                    data.append({'项目': key, '数值': value})
            return pd.DataFrame(data)

        return pd.DataFrame()