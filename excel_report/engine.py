"""
计算引擎：使用 openpyxl 操作 Excel
"""

import os
import shutil
import tempfile
import re
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from .utils import normalize_path


class ReportEngine:
    """报表计算引擎"""

    def load_template(self, template_path):
        """加载模板"""
        template_path = normalize_path(template_path)

        temp_dir = tempfile.mkdtemp()
        temp_path = os.path.join(temp_dir, 'template.xlsx')
        shutil.copy2(template_path, temp_path)

        wb = load_workbook(temp_path, data_only=False)
        wb._temp_dir = temp_dir
        wb._temp_path = temp_path

        return wb

    def write_data(self, wb, df, input_fields):
        """将数据写入模板（按 input_fields 中的 Sheet 名称和行号，支持多 Sheet）"""
        if df is None or len(df) == 0:
            print("[INFO] 没有数据需要写入")
            return

        # ✅ 按 Sheet 分组，提取每个 Sheet 的字段信息
        sheets_data = {}
        for field in input_fields:
            sheet_name = field.get('sheet', '')
            if not sheet_name:
                print(f"[INFO] 字段 '{field.get('name')}' 缺少 Sheet 信息，跳过")
                continue

            if sheet_name not in sheets_data:
                sheets_data[sheet_name] = {'fields': [], 'min_row': None, 'field_map': {}}

            cell_ref = field.get('cell', '')
            col_letter = ''.join([c for c in cell_ref if c.isalpha()]) if cell_ref else ''
            row_num_str = ''.join([c for c in cell_ref if c.isdigit()]) if cell_ref else '2'
            row_num = int(row_num_str) if row_num_str else 2

            sheets_data[sheet_name]['fields'].append({
                'field_name': field['name'],
                'col_letter': col_letter,
                'row_num': row_num
            })

            if sheets_data[sheet_name]['min_row'] is None or row_num < sheets_data[sheet_name]['min_row']:
                sheets_data[sheet_name]['min_row'] = row_num

        if not sheets_data:
            print("[INFO] 没有有效的输入区域，跳过数据写入")
            return

        # ✅ 字段名 → 数据列名映射（全局）
        df_columns = [str(c).strip() for c in df.columns]
        field_map = {}
        for field in input_fields:
            field_name = field['name']
            for col in df_columns:
                if col.lower().replace(' ', '') == field_name.lower().replace(' ', ''):
                    field_map[field_name] = col
                    print(f"[INFO] 字段匹配: {field_name} → {col}")
                    break

        num_rows = len(df)

        # ✅ 遍历每个 Sheet，写入对应的数据
        for sheet_name, data in sheets_data.items():
            # 检查 Sheet 是否存在
            if sheet_name not in wb.sheetnames:
                print(f"[WARNING] Sheet '{sheet_name}' 不存在于模板中，跳过")
                continue

            sheet = wb[sheet_name]
            fields = data['fields']
            min_row = data['min_row']

            print(f"[INFO] 处理 Sheet: '{sheet_name}', 起始行: {min_row}")

            # ✅ 获取该 Sheet 的表头（第1行）
            template_headers = {}
            for col_idx in range(1, sheet.max_column + 1):
                header_cell = sheet.cell(row=1, column=col_idx)
                if header_cell.value:
                    col_letter = get_column_letter(col_idx)
                    template_headers[col_letter] = str(header_cell.value).strip()

            # ✅ 建立列映射：模板列 → 数据列
            col_mapping = {}
            for col_letter, header_name in template_headers.items():
                for df_col in df_columns:
                    if df_col.lower().replace(' ', '') == header_name.lower().replace(' ', ''):
                        col_mapping[col_letter] = df_col
                        print(f"[INFO]   列映射: {col_letter} ({header_name}) → {df_col}")
                        break

            # 如果表头匹配失败，使用 input_fields 中的列字母
            if not col_mapping:
                print("[INFO]   表头匹配失败，使用 input_fields 中的列字母")
                for field_info in fields:
                    col_letter = field_info['col_letter']
                    field_name = field_info['field_name']
                    if field_name in field_map:
                        col_mapping[col_letter] = field_map[field_name]
                        print(f"[INFO]   字段匹配: {col_letter} ({field_name}) → {field_map[field_name]}")
                    else:
                        # 尝试直接匹配数据列
                        for df_col in df_columns:
                            if df_col.lower().replace(' ', '') == field_name.lower().replace(' ', ''):
                                col_mapping[col_letter] = df_col
                                print(f"[INFO]   直接匹配: {col_letter} ({field_name}) → {df_col}")
                                break

            # ✅ 先填充公式到所有数据行
            for col_idx in range(1, sheet.max_column + 1):
                cell = sheet.cell(row=min_row, column=col_idx)
                if cell.value and isinstance(cell.value, str) and cell.value.startswith('='):
                    formula = cell.value
                    col_letter = get_column_letter(col_idx)
                    print(f"[INFO]   发现公式模板: {col_letter}{min_row} = {formula}")
                    import re
                    for row_idx in range(num_rows):
                        current_row = min_row + row_idx
                        updated_formula = re.sub(r'([A-Z]+)' + str(min_row), r'\g<1>' + str(current_row), formula)
                        target_cell = f"{col_letter}{current_row}"
                        sheet[target_cell] = updated_formula
                        print(f"[INFO]   填充公式: {target_cell} = {updated_formula}")

            # ✅ 写入数据
            for row_idx, (df_idx, row) in enumerate(df.iterrows()):
                current_row = min_row + row_idx
                print(f"[INFO]   写入第 {row_idx + 1} 条数据到第 {current_row} 行")

                for col_letter, df_col_name in col_mapping.items():
                    if df_col_name in df.columns:
                        value = row[df_col_name]
                        target_cell = f"{col_letter}{current_row}"
                        sheet[target_cell] = value
                        print(f"[INFO]      写入: {target_cell} = {value}")

        print(f"[INFO] 数据写入完成，共 {num_rows} 行，涉及 {len(sheets_data)} 个 Sheet")

    def calculate(self, wb):
        """触发公式计算（openpyxl 不支持完整计算，留空）"""
        print("[INFO] 公式将在 Excel 中自动计算")

    def read_output(self, wb, output_fields):
        """读取输出结果"""
        results = {}

        for sheet_name in wb.sheetnames:
            sheet = wb[sheet_name]

            for field in output_fields:
                if isinstance(field, str) and field.startswith('结果_'):
                    parts = field.split('_')
                    if len(parts) >= 3:
                        sheet_name2 = parts[1]
                        cell_ref = parts[2]
                        if sheet_name2 in wb.sheetnames:
                            cell = wb[sheet_name2][cell_ref]
                            results[field] = cell.value

                elif hasattr(wb, 'defined_names') and field in wb.defined_names:
                    try:
                        cells = wb[field]
                        values = []
                        for row in cells:
                            for cell in row:
                                values.append(cell.value)
                        results[field] = values if len(values) > 1 else values[0] if values else None
                    except Exception as e:
                        print(f"[WARN] 读取输出字段 '{field}' 失败，已跳过: {e}")

        if not output_fields:
            for sheet_name in wb.sheetnames:
                sheet = wb[sheet_name]
                for row in sheet.iter_rows():
                    for cell in row:
                        if cell.value is not None:
                            key = f"{sheet_name}_{cell.coordinate}"
                            results[key] = cell.value

        return results

    def close(self, wb):
        """关闭工作簿并清理临时文件"""
        try:
            if hasattr(wb, '_temp_dir'):
                wb.close()
                shutil.rmtree(wb._temp_dir, ignore_errors=True)
        except Exception as e:
            print(f"[WARN] 关闭工作簿/清理临时文件失败: {e}")