"""
模板管理模块
"""

import os
import json
import shutil
import re
from datetime import datetime
from openpyxl import load_workbook

from .utils import normalize_path, safe_filename, get_timestamp


class TemplateManager:
    """模板管理器"""

    def __init__(self, template_dir):
        self.template_dir = normalize_path(template_dir)
        self.meta_file = os.path.join(self.template_dir, 'templates_meta.json')
        os.makedirs(self.template_dir, exist_ok=True)

    def _load_meta(self):
        """加载元信息"""
        if os.path.exists(self.meta_file):
            try:
                with open(self.meta_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except:
                pass
        return {'templates': []}

    def _save_meta(self, meta):
        """保存元信息"""
        print(f"[DEBUG] ========== _save_meta 被调用 ==========")
        print(f"[DEBUG] meta 内容: {json.dumps(meta, ensure_ascii=False, indent=2)}")
        print(f"[DEBUG] 保存路径: {self.meta_file}")
        with open(self.meta_file, 'w', encoding='utf-8') as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        print(f"[DEBUG] 保存完成")

        with open(self.meta_file, 'w', encoding='utf-8') as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)

    def parse_template(self, file_path):
        """解析模板：识别输入区、输出区"""
        print(f"[DEBUG] ========== 开始解析模板 ==========")
        print(f"[DEBUG] 文件路径: {file_path}")
        wb = load_workbook(file_path, data_only=False)

        input_fields = []
        output_fields = []
        input_ranges = []
        output_ranges = []

        # 1. 打印所有命名区域
        print(f"[DEBUG] 检查命名区域...")
        if hasattr(wb, 'defined_names'):
            defined_names = wb.defined_names
            print(f"[DEBUG] 发现 {len(defined_names)} 个命名区域:")
            for name in defined_names:
                print(f"  - {name}")
        else:
            print("[DEBUG] wb 没有 defined_names 属性")
            return {'input_fields': [], 'output_fields': [], 'input_ranges': [], 'output_ranges': [], 'sheet_names': []}

        # 2. 筛选 INPUT_ 开头的命名区域
        print(f"[DEBUG] 筛选 INPUT_ 开头的命名区域...")
        for name, range_obj in wb.defined_names.items():
            if name.startswith('INPUT_'):
                print(f"[DEBUG] ✅ 匹配到 INPUT_ 命名区域: {name}")
                try:
                    # 方法1: 通过 wb[name] 获取
                    try:
                        cells = wb[name]
                        print(f"[DEBUG]   wb[name] 成功, 类型: {type(cells)}")
                        if hasattr(cells, '__iter__') and not isinstance(cells, str):
                            for i, row in enumerate(cells):
                                if i == 0:
                                    for j, cell in enumerate(row):
                                        field_name = str(cell.value) if cell.value else f"字段{j + 1}"
                                        input_fields.append({
                                            'name': field_name,
                                            'type': 'text',
                                            'sheet': cell.parent.title if hasattr(cell, 'parent') else '',
                                            'cell': cell.coordinate if hasattr(cell, 'coordinate') else ''
                                        })
                                    print(f"[DEBUG]   从第一行提取了 {len(input_fields)} 个字段")
                                    break
                    except Exception as e2:
                        print(f"[DEBUG]   wb[name] 失败: {e2}")

                    # 方法2: 通过 range_obj.destinations
                    if hasattr(range_obj, 'destinations'):
                        print("[DEBUG]   尝试 range_obj.destinations 方法")
                        for sheet_title, range_str in range_obj.destinations:
                            print(f"[DEBUG]   sheet: {sheet_title}, range: {range_str}")
                            sheet = wb[sheet_title]
                            self._parse_range_or_cell(sheet, sheet_title, range_str, input_fields)
                    else:
                        # 方法3: 通过 attr_text 或 text 获取范围字符串
                        if hasattr(range_obj, 'attr_text'):
                            range_str = range_obj.attr_text
                        elif hasattr(range_obj, 'text'):
                            range_str = range_obj.text
                        else:
                            range_str = str(range_obj)
                        print(f"[DEBUG]   通过 range_str: {range_str}")
                        if '!' in range_str:
                            parts = range_str.split('!')
                            sheet_title = parts[0].strip("'")
                            range_part = parts[1]
                            sheet = wb[sheet_title]
                            self._parse_range_or_cell(sheet, sheet_title, range_part, input_fields)

                except Exception as e:
                    print(f"[DEBUG]   解析失败: {e}")
                    import traceback
                    traceback.print_exc()
            else:
                print(f"[DEBUG] 跳过: {name} (不以 INPUT_ 开头)")

        print(f"[DEBUG] 共识别 {len(input_fields)} 个输入字段")
        print(f"[DEBUG] ========== 解析完成 ==========")

        return {
            'input_fields': input_fields,
            'output_fields': output_fields,
            'input_ranges': input_ranges,
            'output_ranges': output_ranges,
            'sheet_names': wb.sheetnames
        }

    def _parse_range_or_cell(self, sheet, sheet_title, range_str, input_fields, name=None):
        """解析范围或单个单元格，提取字段名（优先使用表头）"""
        range_str = range_str.strip()
        print(f"[DEBUG]   _parse_range_or_cell: {range_str}, name={name}")

        if ':' in range_str:
            # 范围：如 A1:B3
            start_ref, end_ref = range_str.split(':')
            start_col = ''.join([c for c in start_ref if c.isalpha()])
            start_row = int(''.join([c for c in start_ref if c.isdigit()]))
            end_col = ''.join([c for c in end_ref if c.isalpha()])
            end_row = int(''.join([c for c in end_ref if c.isdigit()]))

            start_col_idx = ord(start_col) - 65
            end_col_idx = ord(end_col) - 64

            for col_letter in range(start_col_idx, end_col_idx):
                # ✅ 使用表头（第1行）作为字段名
                header_cell = sheet.cell(row=1, column=col_letter + 1)
                field_name = str(header_cell.value) if header_cell.value else f"列{chr(65 + col_letter)}"
                input_fields.append({
                    'name': field_name,
                    'type': 'text',
                    'sheet': sheet_title,
                    'cell': f"{chr(65 + col_letter)}{start_row}"
                })
            print(f"[DEBUG]   从范围提取了 {len(input_fields)} 个字段")
        else:
            # 单个单元格：如 A2
            col_letter = ''.join([c for c in range_str if c.isalpha()])
            row_num = int(''.join([c for c in range_str if c.isdigit()]))

            # ✅ 使用表头（第1行）作为字段名
            header_cell = sheet.cell(row=1, column=ord(col_letter) - 64)
            field_name = str(header_cell.value) if header_cell.value else f"列{col_letter}"

            input_fields.append({
                'name': field_name,
                'type': 'text',
                'sheet': sheet_title,
                'cell': range_str
            })
            print(f"[DEBUG]   从单个单元格提取字段: {field_name} ({range_str})")

    def get_template_by_name(self, name):
        """根据名称获取模板"""
        meta = self._load_meta()
        for t in meta['templates']:
            if t['name'] == name:
                return t
        return None

    def add_template(self, file_path, name, output_format='md', output_path=None, overwrite=False):
        """
        添加或更新模板
        - overwrite=True: 如果已存在同名模板，更新它
        - overwrite=False: 如果已存在同名模板，返回现有模板ID，不创建新文件
        """

        print(f"[DEBUG] ========== add_template 被调用 ==========")
        print(f"[DEBUG] file_path = {file_path}")
        print(f"[DEBUG] name = {name}")
        print(f"[DEBUG] output_format = {output_format}")
        print(f"[DEBUG] output_path = {output_path}")
        print(f"[DEBUG] overwrite = {overwrite}")

        meta = self._load_meta()

        # 检查是否已存在同名模板
        existing = None
        existing_index = -1
        for i, t in enumerate(meta['templates']):
            if t['name'] == name:
                existing = t
                existing_index = i
                break

        # 如果已存在且不覆盖，返回现有模板ID
        if existing and not overwrite:
            print(f"[DEBUG] 模板 '{name}' 已存在，不覆盖")
            return existing['id']

        # 生成新文件名
        filename = f"{safe_filename(name)}_{get_timestamp()}.xlsx"
        dest_path = os.path.join(self.template_dir, filename)

        # 如果已存在且覆盖模式，删除旧文件
        if existing and overwrite:
            old_file = existing.get('file_path')
            if old_file and os.path.exists(old_file):
                try:
                    os.remove(old_file)
                    print(f"[DEBUG] 已删除旧模板文件: {old_file}")
                except Exception as e:
                    print(f"[DEBUG] 删除旧文件失败: {e}")

        # 复制模板文件
        shutil.copy2(file_path, dest_path)
        print(f"[DEBUG] 模板文件已复制: {dest_path}")

        # 解析模板
        try:
            info = self.parse_template(dest_path)
        except Exception as e:
            # 解析失败，删除已复制的文件
            if os.path.exists(dest_path):
                os.remove(dest_path)
            raise e

        if existing and overwrite:
            # 更新现有模板
            existing['file_path'] = dest_path
            existing['filename'] = filename
            existing['output_format'] = output_format or existing.get('output_format', 'md')
            if output_path:
                existing['output_path'] = output_path
            existing['input_fields'] = info.get('input_fields', [])
            existing['output_fields'] = info.get('output_fields', [])
            existing['updated_at'] = get_timestamp()
            self._save_meta(meta)
            print(f"[DEBUG] 模板 '{name}' 已更新")
            return existing['id']
        else:
            # 新增模板
            template_id = f"tpl_{get_timestamp()}"
            meta['templates'].append({
                'id': template_id,
                'name': name,
                'file_path': dest_path,
                'filename': filename,
                'output_format': output_format,
                'output_path': output_path,
                'input_fields': info.get('input_fields', []),
                'output_fields': info.get('output_fields', []),
                'created_at': get_timestamp(),
                'updated_at': get_timestamp()
            })
            self._save_meta(meta)
            print(f"[DEBUG] 模板 '{name}' 已新增")
            return template_id

    def delete_template(self, name):
        """删除模板"""
        meta = self._load_meta()
        for i, t in enumerate(meta['templates']):
            if t['name'] == name:
                # 删除文件
                try:
                    file_path = t.get('file_path')
                    if file_path and os.path.exists(file_path):
                        os.remove(file_path)
                        print(f"[DEBUG] 已删除模板文件: {file_path}")
                except Exception as e:
                    print(f"[DEBUG] 删除文件失败: {e}")
                del meta['templates'][i]
                self._save_meta(meta)
                return True
        return False

    def list_templates(self):
        """列出所有模板"""
        meta = self._load_meta()
        return meta['templates']

    def get_template_info(self, name):
        """获取模板信息"""
        meta = self._load_meta()
        for t in meta['templates']:
            if t['name'] == name:
                return t
        return None

    def template_exists(self, name):
        """检查模板是否存在"""
        return self.get_template_info(name) is not None

    def update_template(self, name, updates):
        """更新模板配置"""
        meta = self._load_meta()
        for t in meta['templates']:
            if t['name'] == name:
                for key, value in updates.items():
                    t[key] = value
                t['updated_at'] = get_timestamp()
                self._save_meta(meta)
                return True
        return False