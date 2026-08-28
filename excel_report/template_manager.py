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
        print(f"[INFO] ========== 开始解析模板 ==========")
        print(f"[INFO] 文件路径: {file_path}")
        wb = load_workbook(file_path, data_only=False)

        input_fields = []
        output_fields = []
        input_ranges = []
        output_ranges = []

        # 1. 打印所有命名区域
        print(f"[INFO] 检查命名区域...")
        if hasattr(wb, 'defined_names'):
            defined_names = wb.defined_names
            print(f"[INFO] 发现 {len(defined_names)} 个命名区域:")
            for name in defined_names:
                print(f"  - {name}")
        else:
            print("[DEBUG] wb 没有 defined_names 属性")
            return {'input_fields': [], 'output_fields': [], 'input_ranges': [], 'output_ranges': [], 'sheet_names': []}

        # 2. 筛选 INPUT_ 开头的命名区域
        # print(f"[DEBUG] 筛选 INPUT_ 开头的命名区域...")
        for name, range_obj in wb.defined_names.items():
            if name.startswith('INPUT_'):
                # print(f"[DEBUG] ✅ 匹配到 INPUT_ 命名区域: {name}")
                try:
                    # 方法1: 通过 wb[name] 获取
                    try:
                        cells = wb[name]
                        # print(f"[DEBUG]   wb[name] 成功, 类型: {type(cells)}")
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
                                    # print(f"[DEBUG]   从第一行提取了 {len(input_fields)} 个字段")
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

        print(f"[INFO] 共识别 {len(input_fields)} 个输入字段")
        print(f"[INFO] ========== 解析完成 ==========")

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

        print(f"[INFO] ========== add_template 被调用 ==========")
        print(f"[INFO] file_path = {file_path}")
        print(f"[INFO] name = {name}")
        print(f"[INFO] output_format = {output_format}")
        print(f"[INFO] output_path = {output_path}")
        print(f"[INFO] overwrite = {overwrite}")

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

    def scan_template(self, file_path):
        """
        扫描模板，返回每个单元格的类型和状态
        返回结构：
        {
            "sheets": {
                "Sheet1": {
                    "role": "data",
                    "cells": {"A1": {"type": "header", "value": "日期"}, ...},
                    "data_range": {"start_row": 2, "end_row": 4, "start_col": 1, "end_col": 4},
                    "issues": [{"severity": "warning", "cell": "D3", "message": "..."}],
                    "regions": [
                        {"type": "config", "name": "CONFIG_税率", "range": "A1:B1"},
                        {"type": "input", "name": "INPUT_日期", "range": "A2:A100"},
                    ]
                }
            }
        }
        """
        wb = load_workbook(file_path, data_only=False)
        result = {"sheets": {}}

        for sheet_name in wb.sheetnames:
            sheet = wb[sheet_name]
            sheet_result = {
                "role": self._identify_sheet_role(sheet, wb),
                "cells": {},
                "data_range": self._detect_data_range(sheet),
                "issues": [],
                "regions": self._detect_regions(sheet, wb)
            }

            # 扫描每个单元格
            for row in sheet.iter_rows():
                for cell in row:
                    cell_key = cell.coordinate
                    cell_info = {
                        "type": self._get_cell_type(cell),
                        "value": cell.value,
                        "data_type": cell.data_type,
                        "row": cell.row,
                        "column": cell.column
                    }
                    # 检查是否在命名区域中
                    for region in sheet_result["regions"]:
                        if self._cell_in_range(cell.coordinate, region["range"]):
                            cell_info["region"] = region["type"]
                            break
                    sheet_result["cells"][cell_key] = cell_info

            # 诊断问题
            sheet_result["issues"] = self._diagnose_sheet(sheet, sheet_result)

            result["sheets"][sheet_name] = sheet_result

        return result

    def _identify_sheet_role(self, sheet, wb):
        """识别 Sheet 的角色"""
        sheet_name = sheet.title

        # 1. 通过 Sheet 名称后缀识别
        if sheet_name.endswith('_配置') or sheet_name.endswith('_config'):
            return 'config'
        elif sheet_name.endswith('_数据') or sheet_name.endswith('_data'):
            return 'data'
        elif sheet_name.endswith('_公式') or sheet_name.endswith('_formula'):
            return 'formula'
        elif sheet_name.endswith('_输出') or sheet_name.endswith('_output'):
            return 'output'
        elif sheet_name.endswith('_说明') or sheet_name.endswith('_info'):
            return 'info'

        # 2. 通过命名区域前缀识别
        if hasattr(wb, 'defined_names'):
            for name in wb.defined_names:
                if name.startswith('CONFIG_'):
                    return 'config'
                elif name.startswith('INPUT_'):
                    return 'data'
                elif name.startswith('FORMULA_'):
                    return 'formula'
                elif name.startswith('OUTPUT_'):
                    return 'output'
                elif name.startswith('INFO_'):
                    return 'info'

        # 3. 默认：尝试智能检测
        return self._smart_detect_sheet_role(sheet)

    def _smart_detect_sheet_role(self, sheet):
        """智能检测 Sheet 角色"""
        # 检查是否有公式
        has_formula = False
        has_data = False
        for row in sheet.iter_rows(max_row=min(sheet.max_row, 20)):
            for cell in row:
                if cell.data_type == 'f' or (isinstance(cell.value, str) and cell.value.startswith('=')):
                    has_formula = True
                elif cell.value and cell.data_type != 'f':
                    has_data = True

        if has_formula and not has_data:
            return 'formula'
        elif has_data and not has_formula:
            return 'data'
        elif has_formula and has_data:
            return 'data'
        return 'info'

    def _detect_data_range(self, sheet):
        """检测数据区域边界"""
        min_row = None
        max_row = None
        min_col = None
        max_col = None

        for row in sheet.iter_rows():
            for cell in row:
                if cell.value is not None:
                    if min_row is None:
                        min_row = cell.row
                    else:
                        min_row = min(min_row, cell.row)
                    max_row = cell.row if max_row is None else max(max_row, cell.row)
                    if min_col is None:
                        min_col = cell.column
                    else:
                        min_col = min(min_col, cell.column)
                    max_col = cell.column if max_col is None else max(max_col, cell.column)

        if min_row is None:
            return {"start_row": 1, "end_row": 1, "start_col": 1, "end_col": 1}

        return {
            "start_row": min_row,
            "end_row": max_row,
            "start_col": min_col,
            "end_col": max_col
        }

    def _detect_regions(self, sheet, wb):
        """检测所有命名区域"""
        regions = []
        if not hasattr(wb, 'defined_names'):
            return regions

        for name, range_obj in wb.defined_names.items():
            region_type = self._get_region_type(name)
            if not region_type:
                continue

            try:
                if hasattr(range_obj, 'destinations'):
                    for sheet_title, range_str in range_obj.destinations:
                        if sheet_title == sheet.title:
                            regions.append({
                                "type": region_type,
                                "name": name,
                                "range": range_str
                            })
                        break
            except:
                pass

        return regions

    def _get_region_type(self, name):
        """根据命名区域名称获取区域类型"""
        if name.startswith('CONFIG_'):
            return 'config'
        elif name.startswith('INPUT_'):
            return 'input'
        elif name.startswith('FORMULA_'):
            return 'formula'
        elif name.startswith('OUTPUT_'):
            return 'output'
        elif name.startswith('INFO_'):
            return 'info'
        return None

    def _get_cell_type(self, cell):
        """获取单元格类型"""
        if cell.data_type == 'f' or (isinstance(cell.value, str) and cell.value.startswith('=')):
            return 'formula'
        elif cell.value is not None:
            return 'data'
        else:
            return 'empty'

    def _cell_in_range(self, cell_coord, range_str):
        """检查单元格是否在指定范围内"""
        if ':' not in range_str:
            return cell_coord == range_str

        start_ref, end_ref = range_str.split(':')
        # 简化实现：仅检查行列范围
        # 实际应解析 A1 格式
        return False  # 简化返回

    def _diagnose_sheet(self, sheet, sheet_result):
        """诊断 Sheet 中的问题（排除输入区域空值）"""
        issues = []
        cells = sheet_result.get("cells", {})
        regions = sheet_result.get("regions", [])

        # ✅ 获取所有输入区域的单元格范围
        input_cells = set()
        for region in regions:
            if region.get("type") == "input":
                range_str = region.get("range", "")
                # 解析范围，收集所有单元格坐标
                if ':' in range_str:
                    # 范围：A2:A100
                    start_ref, end_ref = range_str.split(':')
                    start_col = ''.join([c for c in start_ref if c.isalpha()])
                    start_row = int(''.join([c for c in start_ref if c.isdigit()]))
                    end_col = ''.join([c for c in end_ref if c.isalpha()])
                    end_row = int(''.join([c for c in end_ref if c.isdigit()]))
                    start_col_idx = ord(start_col) - 65
                    end_col_idx = ord(end_col) - 64
                    for col_idx in range(start_col_idx, end_col_idx):
                        for row_idx in range(start_row, end_row + 1):
                            input_cells.add(f"{chr(65 + col_idx)}{row_idx}")
                else:
                    # 单个单元格：A2
                    input_cells.add(range_str)

        # 检查公式引用空数据
        for cell_key, cell_info in cells.items():
            if cell_info.get("type") == "formula":
                formula = str(cell_info.get("value", ""))
                # 提取公式中引用的所有单元格
                import re
                refs = re.findall(r'([A-Z]+)(\d+)', formula)
                for col_letter, row_num_str in refs:
                    ref_cell = f"{col_letter}{row_num_str}"
                    # ✅ 如果引用的单元格在输入区域内，跳过（正常行为）
                    if ref_cell in input_cells:
                        continue
                    # 检查引用的单元格是否有值
                    if ref_cell in cells:
                        ref_value = cells[ref_cell].get("value")
                        if ref_value is None or ref_value == "":
                            issues.append({
                                "severity": "warning",
                                "cell": cell_key,
                                "message": f"公式 {formula} 引用空数据 {ref_cell}",
                                "suggestion": f"请检查 {ref_cell} 是否应该被填充"
                            })

        return issues