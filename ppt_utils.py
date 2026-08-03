# ppt_utils.py
import os
import subprocess
import shutil
import tempfile
from pptx import Presentation

def clear_all_slides(prs):
    """删除所有幻灯片（保留母版）"""
    while len(prs.slides) > 0:
        rId = prs.slides._sldIdLst[0].get(
            '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
        )
        prs.part.drop_rel(rId)
        del prs.slides._sldIdLst[0]
    return prs

def generate_thumbnails(template_dir, template_filename="template.pptx"):
    pptx_path = os.path.join(template_dir, template_filename)
    if not os.path.exists(pptx_path):
        raise FileNotFoundError(f"模板文件不存在: {pptx_path}")

    print(f"[缩略图] 加载模板: {pptx_path}")
    prs = Presentation(pptx_path)
    slide_count = len(prs.slides)
    print(f"[缩略图] 幻灯片数量: {slide_count}")

    if slide_count == 0:
        # 如果模板没有幻灯片（纯母版），则采用之前为每个版式创建一页的方案
        print("[缩略图] 原模板无幻灯片，为每个版式创建临时页")
        clear_all_slides(prs)
        for idx, layout in enumerate(prs.slide_layouts):
            slide = prs.slides.add_slide(layout)
            if slide.shapes.title:
                slide.shapes.title.text = layout.name
        slide_count = len(prs.slides)
        # 保存临时母版文件（稍后用）
        temp_master = tempfile.mktemp(suffix=".pptx")
        prs.save(temp_master)
        source_for_all = temp_master
    else:
        source_for_all = pptx_path

    # 准备输出目录
    thumbnails_dir = os.path.join(template_dir, "thumbnails")
    os.makedirs(thumbnails_dir, exist_ok=True)

    # 对每一页分别导出
    for slide_idx in range(slide_count):
        # 创建临时单页文件
        prs_single = Presentation(source_for_all)
        # 删除除当前页外的所有幻灯片
        slides_to_keep = [slide_idx]
        # 从后往前删除，避免索引错乱
        for i in range(len(prs_single.slides) - 1, -1, -1):
            if i not in slides_to_keep:
                rId = prs_single.slides._sldIdLst[i].get(
                    '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
                )
                prs_single.part.drop_rel(rId)
                del prs_single.slides._sldIdLst[i]

        # 保存单页文件
        temp_single = tempfile.mktemp(suffix=".pptx")
        prs_single.save(temp_single)

        # 导出图片
        export_img_dir = tempfile.mkdtemp()
        try:
            cmd = [
                "soffice", "--headless", "--convert-to", "png",
                "--outdir", export_img_dir, temp_single
            ]
            print(f"[缩略图] 导出第 {slide_idx} 页: {' '.join(cmd)}")
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if result.returncode != 0:
                print(f"[缩略图] soffice 错误: {result.stderr}")
                continue

            # 查找生成的图片（通常为 temp_single.png 或 类似）
            png_files = [f for f in os.listdir(export_img_dir) if f.lower().endswith('.png')]
            if png_files:
                # 取第一个（应该只有一个）
                src = os.path.join(export_img_dir, png_files[0])
                dst = os.path.join(thumbnails_dir, f"layout_{slide_idx}.png")
                shutil.copy2(src, dst)
                print(f"[缩略图] 已保存 {dst}")
            else:
                print(f"[缩略图] 警告: 第 {slide_idx} 页未生成图片")
        finally:
            # 清理临时文件
            if os.path.exists(temp_single):
                os.remove(temp_single)
            shutil.rmtree(export_img_dir, ignore_errors=True)

    # 清理母版临时文件（如果创建了）
    if slide_count > 0 and source_for_all != pptx_path and os.path.exists(source_for_all):
        os.remove(source_for_all)

    # 如果原始模板是纯母版且被修改过，需要还原
    if len(prs.slides) == 0 and source_for_all != pptx_path:
        # 重新打开原始文件并清空幻灯片
        prs_original = Presentation(pptx_path)
        clear_all_slides(prs_original)
        prs_original.save(pptx_path)
        print("[缩略图] 已还原纯母版模板")

    print(f"[缩略图] 完成，共生成 {len(os.listdir(thumbnails_dir))} 张缩略图")