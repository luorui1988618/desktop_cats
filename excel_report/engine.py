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
        """将数据写入模板"""
        if df is None or len(df) == 0:
            print("[DEBUG] 没有数据需要写入")
            return

        first_sheet = wb.worksheets[0]
        sheet_name = first_sheet.title
        sheet = wb[sheet_name]

        # ✅ 构建模板表头映射
        template_headers = {}
        for col_idx in range(1, sheet.max_column + 1):
            header_cell = sheet.cell(row=1, column=col_idx)
            if header_cell.value:
                col_letter = get_column_letter(col_idx)
                template_headers[col_letter] = str(header_cell.value).strip()
        print(f"[DEBUG] 模板表头: {template_headers}")

        # ✅ 数据列名
        df_columns = [str(c).strip() for c in df.columns]
        print(f"[DEBUG] 数据列: {df_columns}")

        # ✅ 建立列映射
        col_mapping = {}
        formula_columns = {}

        for col_idx in range(1, sheet.max_column + 1):
            col_letter = get_column_letter(col_idx)
            cell = sheet.cell(row=2, column=col_idx)
            cell_value = cell.value

            # ✅ ✅ 用 cell.value 是否以 '=' 开头来判断是否是公式
            if cell_value and isinstance(cell_value, str) and cell_value.startswith('='):
                formula_columns[col_letter] = cell_value
                print(f"[DEBUG] 发现公式列: {col_letter} = {cell_value}")
            else:
                # 非公式列，尝试匹配数据
                header_name = template_headers.get(col_letter, '')
                for df_col in df_columns:
                    if df_col.lower().replace(' ', '') == header_name.lower().replace(' ', ''):
                        col_mapping[col_letter] = df_col
                        print(f"[DEBUG] 列映射: {col_letter} ({header_name}) → {df_col}")
                        break

        start_row = 2
        num_rows = len(df)

        # ✅ 填充公式
        import re
        for col_letter, formula in formula_columns.items():
            print(f"[DEBUG] 填充公式列: {col_letter}, 模板: {formula}")
            for row_idx in range(num_rows):
                current_row = start_row + row_idx
                updated_formula = re.sub(r'([A-Z]+)2', r'\g<1>' + str(current_row), formula)
                target_cell = f"{col_letter}{current_row}"
                sheet[target_cell] = updated_formula
                print(f"[DEBUG]   填充: {target_cell} = {updated_formula}")

        # ✅ 写入数据
        for row_idx, (df_idx, row) in enumerate(df.iterrows()):
            current_row = start_row + row_idx
            print(f"[DEBUG] 写入第 {row_idx + 1} 条数据到第 {current_row} 行")

            for col_letter, df_col_name in col_mapping.items():
                if df_col_name in df.columns:
                    value = row[df_col_name]
                    target_cell = f"{col_letter}{current_row}"
                    sheet[target_cell] = value
                    print(f"[DEBUG]   写入: {target_cell} = {value}")

        print(f"[DEBUG] 数据写入完成，共 {num_rows} 行")

    def calculate(self, wb):
        """触发公式计算（openpyxl 不支持完整计算，留空）"""
        print("[DEBUG] 公式将在 Excel 中自动计算")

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
                    except:
                        pass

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
        except:
            pass