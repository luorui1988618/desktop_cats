# ppt_skill.py
import os
import re
import json
import requests
import zlib
import base64
import tempfile
from datetime import datetime
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.oxml.ns import qn
from ppt_utils import clear_all_slides
from skill_base import BaseSkill
from config import load_config


def mermaid_to_image(mermaid_code):
    try:
        data = json.dumps({"code": mermaid_code})
        compressed = zlib.compress(data.encode('utf-8'), level=9)
        encoded = base64.urlsafe_b64encode(compressed).decode('ascii')
        url = f"https://mermaid.ink/img/pako:{encoded}?type=png"
        print(f"[Mermaid] 请求 URL: {url[:100]}...")
        resp = requests.get(url, timeout=30)
        print(f"[Mermaid] 响应状态码: {resp.status_code}")
        if resp.status_code == 200:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                f.write(resp.content)
                print(f"[Mermaid] 图片已保存到: {f.name}")
                return f.name
        else:
            print(f"[Mermaid] 响应内容: {resp.text[:200]}")
    except Exception as e:
        print(f"[Mermaid] 转换失败: {e}")
    return None


class PPTskill(BaseSkill):
    _sessions = {}

    STATE_INIT = 0
    STATE_WAIT_TEMPLATE = 1
    STATE_WAIT_CONFIRM = 2

    def __init__(self, skill_config, skill_index=-1):
        super().__init__(skill_config)
        self.skill_index = skill_index
        self._init_from_config(skill_config)

    @property
    def display_name(self):
        return "PPT"

    def _init_from_config(self, config_dict):
        self.trigger = config_dict.get("trigger", "@ppt")
        self.enabled = config_dict.get("enabled", True)
        config = load_config()
        ppt_conf = config.get("ppt", {})
        self.template_dir = ppt_conf.get("template_dir", "ppt_templates")
        self.output_dir = os.path.expanduser(ppt_conf.get("output_dir", "~/Desktop/PPT_Output"))

        templates = ppt_conf.get("templates", [])
        for tmpl in templates:
            if "layouts" not in tmpl:
                config_file = tmpl.get("config_file")
                if config_file:
                    abs_cfg = os.path.join(self.template_dir, config_file)
                    if os.path.exists(abs_cfg):
                        with open(abs_cfg, 'r', encoding='utf-8') as f:
                            data = json.load(f)
                        tmpl["layouts"] = data.get("layouts", [])
                    else:
                        tmpl["layouts"] = []
                else:
                    tmpl["layouts"] = []
        self.templates = templates or []
        if not self.templates:
            if os.path.isdir(self.template_dir):
                for f in os.listdir(self.template_dir):
                    if f.endswith('.pptx'):
                        name = os.path.splitext(f)[0]
                        self.templates.append({"file": f, "name": name, "layouts": []})
        if not self.templates:
            self.templates = [{"file": "", "name": "空白模板", "layouts": []}]
        self._template_names = [t["name"] for t in self.templates]

    def _refresh_config(self):
        if self.skill_index >= 0:
            config = load_config()
            skills = config.get("skills", [])
            if self.skill_index < len(skills):
                new_config = skills[self.skill_index]
                if new_config.get("type") == "ppt":
                    self.config = new_config
                    self._init_from_config(new_config)

    def can_handle(self, user_text):
        self._refresh_config()
        return user_text.strip().lower().startswith(self.trigger.lower())

    def execute(self, user_text, chat_window):
        self._refresh_config()
        session_id = getattr(chat_window, 'current_session_id', 'default')
        print(f"[PPT] execute 被调用, session_id={session_id}, text={user_text[:80]}...")
        state = self._get_state(session_id)
        print(f"[PPT] 当前状态: {state['state']}")

        try:
            if state['state'] == self.STATE_INIT:
                return self._handle_init(user_text, session_id)
            elif state['state'] == self.STATE_WAIT_TEMPLATE:
                return self._handle_template_selection(user_text, session_id)
            elif state['state'] == self.STATE_WAIT_CONFIRM:
                return self._handle_confirm(user_text, session_id, chat_window)
            else:
                return False, "会话状态异常", None
        except Exception as e:
            import traceback
            traceback.print_exc()
            return False, f"PPT 执行异常：{str(e)}", None

    # ---------- 状态机方法 ----------
    def _get_state(self, session_id):
        if session_id not in self._sessions:
            self._sessions[session_id] = {
                'state': self.STATE_INIT,
                'md_path': None,
                'selected_template': None,
                'outline': []
            }
        return self._sessions[session_id]

    def _clear_session(self, session_id):
        if session_id in self._sessions:
            del self._sessions[session_id]

    def _handle_init(self, text, session_id):
        content = text.strip()
        if content.lower().startswith(self.trigger.lower()):
            content = content[len(self.trigger):].strip()
        if not content:
            return False, "请提供 Markdown 文件路径，例如：@ppt /path/to/outline.md", None

        file_path = os.path.expanduser(content)
        if not os.path.isfile(file_path):
            return False, f"文件不存在：{file_path}", None

        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                md_text = f.read()
        except Exception as e:
            return False, f"读取文件失败：{str(e)}", None

        # 移除 YAML 头部
        if md_text.startswith('---'):
            parts = md_text.split('---', 2)
            if len(parts) >= 3:
                md_body = parts[2]
            else:
                md_body = md_text
        else:
            md_body = md_text
        md_body = md_body.strip()

        slides = self._parse_markdown(md_body)

        # 处理 Mermaid 流程图
        for slide in slides:
            if slide.get('type') == 'mermaid':
                code = slide.get('mermaid_code')
                if code:
                    img_path = mermaid_to_image(code)
                    if img_path:
                        slide['type'] = 'image'
                        slide['image_path'] = img_path
                        slide.pop('mermaid_code', None)
                    else:
                        slide['type'] = 'content'
                        slide['body'] = [f"[流程图转换失败]\n{code}"]
                        slide.pop('mermaid_code', None)
                else:
                    slide['type'] = 'content'
                    slide['body'] = ["[流程图代码为空]"]

        # 图片路径固定解析
        IMG_BASE_DIR = os.path.expanduser("~/Library/Mobile Documents/iCloud~md~obsidian/Documents/太极贵人/70-附件")
        import urllib.parse

        def resolve_image_path(img_path):
            if not img_path or os.path.isabs(img_path):
                return img_path
            decoded = urllib.parse.unquote(img_path)
            file_name = os.path.basename(decoded)
            full = os.path.join(IMG_BASE_DIR, file_name)
            if os.path.exists(full):
                return full
            raw_file_name = os.path.basename(img_path)
            full_raw = os.path.join(IMG_BASE_DIR, raw_file_name)
            if os.path.exists(full_raw):
                return full_raw
            return full

        for slide in slides:
            if 'images' in slide:
                slide['images'] = [resolve_image_path(p) for p in slide['images']]
            if 'image_topics' in slide:
                fixed = {}
                for kw, img_path in slide['image_topics'].items():
                    fixed[kw] = resolve_image_path(img_path)
                slide['image_topics'] = fixed

        if not slides:
            return False, "未能从 Markdown 中识别出任何幻灯片内容", None

        base_name = os.path.splitext(os.path.basename(file_path))[0]
        if not slides or slides[0].get('type') != 'title':
            cover_slide = {
                'type': 'title',
                'title': base_name,
                'layout_keywords': ['封面'],  # 强制封面使用封面版式
                'topic_count': 0,
                'tags': [],
                'no_word_export': False,
                'body': [],
                'topics': [],
                'images': [],
                'image_topics': {}
            }
            slides.insert(0, cover_slide)
        else:
            slides[0]['title'] = base_name
            # 确保已有封面幻灯片也包含“封面”关键词
            if 'layout_keywords' not in slides[0] or '封面' not in slides[0]['layout_keywords']:
                slides[0]['layout_keywords'] = ['封面']

        state = self._get_state(session_id)
        state['md_path'] = file_path
        state['outline'] = slides
        state['state'] = self.STATE_WAIT_TEMPLATE

        preview_lines = ["📄 识别出以下幻灯片结构："]
        for i, s in enumerate(slides, 1):
            t = s.get('title', '无标题')
            extra = ""
            if s['type'] == 'image':
                extra = f" [图片: {s.get('image_path', '')}]"
            elif s['type'] == 'table':
                extra = " [表格]"
            elif s['type'] == 'mermaid':
                extra = " [流程图]"
            preview_lines.append(f"  {i}. {t}{extra}")
        preview_lines.append("\n请选择模板（回复编号）：")
        for i, name in enumerate(self._template_names, 1):
            preview_lines.append(f"  {i}. {name}")
        preview_lines.append("输入“取消”放弃。")
        return True, "\n".join(preview_lines), None

    def _handle_template_selection(self, text, session_id):
        choice = text.strip()
        if choice == "取消":
            self._clear_session(session_id)
            return True, "已取消 PPT 生成。", None

        try:
            idx = int(choice) - 1
            if idx < 0 or idx >= len(self.templates):
                return False, f"无效模板编号，请输入 1-{len(self.templates)} 的数字", None
        except ValueError:
            return False, "请输入模板编号或“取消”", None

        state = self._get_state(session_id)
        state['selected_template'] = self.templates[idx]
        state['state'] = self.STATE_WAIT_CONFIRM

        outline = state['outline']
        preview = [f"已选择模板：{self.templates[idx]['name']}"]
        preview.append("将生成以下幻灯片：")
        for i, s in enumerate(outline, 1):
            preview.append(f"  {i}. {s.get('title', '无标题')}")
        preview.append("\n确认生成？输入 y 生成，n 取消。")
        return True, "\n".join(preview), None

    def _handle_confirm(self, text, session_id, chat_window):
        if text.strip().lower() == 'n':
            self._clear_session(session_id)
            return True, "已取消生成。", None
        if text.strip().lower() != 'y':
            return False, "请输入 y 确认生成，或 n 取消。", None

        state = self._get_state(session_id)
        template = state['selected_template']
        outline = state['outline']

        template_path = os.path.join(self.template_dir, template['file'])
        if not os.path.exists(template_path):
            return False, f"模板文件不存在：{template_path}", None

        try:
            prs = Presentation(template_path)
            clear_all_slides(prs)
        except Exception as e:
            return False, f"无法加载模板：{str(e)}", None

        # ---------- 自动分页：后续页强制使用 {2图片} 版式，标题保持一致 ----------
        import copy

        def get_max_images_for_slide(slide_data, template_config):
            # 从版式关键词中获取（如 2图片）
            layout_kws = slide_data.get('layout_keywords', [])
            for kw in layout_kws:
                match = re.match(r'^(\d+)图片$', kw)
                if match:
                    return int(match.group(1))
            # 统计版式中图片占位符数量
            layout = self._get_layout_for_type(prs, slide_data, template_config)
            if layout:
                count = 0
                layouts_cfg = template_config.get("layouts", [])
                for cfg in layouts_cfg:
                    if cfg.get("layout_name") == layout.name:
                        for ph_cfg in cfg.get("placeholders", []):
                            if ph_cfg.get("type", "").startswith("PICTURE") or \
                                    any('图片' in kw for kw in ph_cfg.get("keywords", [])):
                                count += 1
                        break
                if count > 0:
                    return count
            return 1

        expanded_outline = []
        for slide_data in outline:
            image_topics = slide_data.get('image_topics', {})
            if not image_topics:
                expanded_outline.append(slide_data)
                continue

            max_images = get_max_images_for_slide(slide_data, template)
            sorted_keys = sorted(image_topics.keys(),
                                 key=lambda k: int(re.search(r'\d+', k).group()) if re.search(r'\d+', k) else 0)
            total_images = len(sorted_keys)

            if total_images <= max_images:
                expanded_outline.append(slide_data)
            else:
                # 第一页：全部文本主题 + 前 max_images 张图片，使用原版式
                first_page = copy.deepcopy(slide_data)
                first_page['image_topics'] = {k: image_topics[k] for k in sorted_keys[:max_images]}
                expanded_outline.append(first_page)

                # 后续页：标题与首页相同，无文本主题，图片关键词重新编号，强制使用 2图片 版式
                for chunk_start in range(max_images, total_images, max_images):
                    chunk_keys = sorted_keys[chunk_start: chunk_start + max_images]
                    new_image_topics = {}
                    for i, old_key in enumerate(chunk_keys):
                        new_key = f"图片{i + 1}"
                        new_image_topics[new_key] = image_topics[old_key]
                    next_page = {
                        'type': 'content',
                        'title': slide_data.get('title', ''),  # ✅ 标题与首页一致
                        'layout_keywords': ['2图片'],  # ✅ 强制使用纯图片版式
                        'topic_count': 0,
                        'tags': [],
                        'no_word_export': False,
                        'body': [],
                        'topics': [],
                        'images': [],
                        'image_topics': new_image_topics
                    }
                    expanded_outline.append(next_page)

        outline = expanded_outline
        # --------------------------------------------------------

        print("========== PPT 生成调试 ==========")
        for i, slide_data in enumerate(outline):
            print(f"--- 第{i + 1}页 ---")
            print(f"  type: {slide_data.get('type')}")
            print(f"  title: {slide_data.get('title')}")
            print(f"  topic_count: {slide_data.get('topic_count')}")
            for t in slide_data.get('topics', []):
                print(f"    topic: text='{t.get('text')}', keywords={t.get('keywords')}")
            imgs = slide_data.get('image_topics', {})
            if imgs:
                print(f"  images: {list(imgs.keys())}")
        print("==================================")

        for slide_data in outline:
            self._add_slide_from_template(prs, slide_data, template)

        md_path = state.get('md_path', '')
        if md_path:
            base_name = os.path.splitext(os.path.basename(md_path))[0]
        else:
            base_name = "未命名"
        safe_title = re.sub(r'[\\/*?:"<>|]', '', base_name)
        now = datetime.now().strftime('%Y-%m-%d_%H%M%S')
        filename = f"{safe_title}_{now}.pptx"
        output_path = os.path.join(self.output_dir, filename)
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        prs.save(output_path)

        self._clear_session(session_id)

        if hasattr(chat_window, 'openFile_'):
            chat_window.openFile_(output_path)

        return True, f"✅ PPT 已生成：{output_path}\n（文件已自动打开）", None

    # ---------- Markdown 解析 ----------
    def _parse_markdown(self, md_text):
        slides = []
        lines = md_text.strip().split('\n')
        current_slide = None
        body_lines = []
        topics = []
        image_topics = {}
        ignore_content = False
        i = 0

        def is_tag_line(line):
            clean = re.sub(r'<[^>]+>', '', line).strip()
            return clean.startswith('{') and clean.endswith('}') and '{' not in clean[1:-1]

        def collect_block_lines(start_idx):
            content_lines = []
            j = start_idx
            while j < len(lines):
                nxt = lines[j].strip()
                if not nxt:
                    j += 1
                    continue
                clean_nxt = re.sub(r'「[^」]*」', '', nxt).strip()
                if not clean_nxt:
                    j += 1
                    continue
                clean_nxt = re.sub(r'<[^>]+>', '', clean_nxt).strip()
                if clean_nxt.startswith('#') or is_tag_line(clean_nxt):
                    break
                if clean_nxt:
                    content_lines.append(clean_nxt)
                j += 1
            return content_lines, j

        # ✅ 新增：统一清理图片路径中的花括号属性（如 {width=100%}）
        def clean_image_path(raw_path):
            # 移除路径末尾任何 {xxx} 标记（支持中间有空格的情况）
            return re.sub(r'\s*\{.*?\}\s*$', '', raw_path).strip()

        while i < len(lines):
            stripped = lines[i].strip()
            if not stripped:
                i += 1
                continue

            # 清洗 「」 及其内容
            stripped = re.sub(r'「[^」]*」', '', stripped).strip()
            if not stripped:
                i += 1
                continue

            # 标题检测
            heading_level = 0
            heading_text = ""
            if stripped.startswith('# ') and not stripped.startswith('## '):
                heading_level = 1
                heading_text = stripped[2:].strip()
            elif stripped.startswith('## '):
                heading_level = 2
                heading_text = stripped[3:].strip()
            elif stripped.startswith('### '):
                heading_level = 3
                heading_text = stripped[4:].strip()
            elif stripped.startswith('#### '):
                heading_level = 4
                heading_text = stripped[5:].strip()
            elif stripped.startswith('##### '):
                heading_level = 5
                heading_text = stripped[6:].strip()

            if heading_level > 0:
                ignore_content = False
                if current_slide is not None:
                    self._finalize_slide(current_slide, body_lines, topics, [], image_topics)
                    slides.append(current_slide)

                all_tags = re.findall(r'\{(.*?)\}', heading_text)
                clean_title = re.sub(r'\{.*?\}', '', heading_text).strip()
                clean_title = re.sub(r'「[^」]*」', '', clean_title).strip()
                clean_title = re.sub(r'<[^>]+>', '', clean_title).strip()

                if '不做为slider' in all_tags:
                    ignore_content = True
                    current_slide = None
                    body_lines = []
                    topics = []
                    image_topics = {}
                    i += 1
                    continue

                if heading_level == 1:
                    slide_type = 'title'
                elif heading_level == 2:
                    slide_type = 'content' if all_tags else 'section'
                else:
                    slide_type = 'content'

                # 版式关键词拆分组合标签
                layout_kw = []
                for tag in all_tags:
                    if tag.startswith('版式：'):
                        tag = tag[len('版式：'):]
                    if '-' in tag and re.match(r'^\d+', tag):
                        parts = tag.split('-')
                        for part in parts:
                            layout_kw.append(part.strip())
                    else:
                        layout_kw.append(tag)

                current_slide = {
                    'type': slide_type,
                    'title': clean_title,
                    'layout_keywords': layout_kw,
                    'topic_count': 0,
                    'tags': all_tags,
                    'no_word_export': '不导出word' in all_tags
                }
                body_lines = []
                topics = []
                image_topics = {}
                i += 1
                continue

            if ignore_content:
                i += 1
                continue

            if current_slide is None:
                current_slide = {'type': 'content', 'title': '未命名', 'topic_count': 0, 'tags': [],
                                 'no_word_export': False}
                body_lines = []
                topics = []
                image_topics = {}

            # Mermaid 流程图
            if stripped == '```mermaid':
                code_lines = []
                i += 1
                while i < len(lines):
                    if lines[i].strip() == '```':
                        i += 1
                        break
                    code_lines.append(lines[i])
                    i += 1
                if current_slide:
                    self._finalize_slide(current_slide, body_lines, topics, [], image_topics)
                    slides.append(current_slide)
                slides.append({
                    'type': 'mermaid',
                    'title': '流程图',
                    'mermaid_code': '\n'.join(code_lines),
                    'image_path': None,
                    'topic_count': 0,
                    'body': [],
                    'topics': [],
                    'images': [],
                    'image_topics': {}
                })
                current_slide = None
                body_lines = []
                topics = []
                image_topics = {}
                continue

            # 标签行处理
            if is_tag_line(stripped):
                clean_stripped = re.sub(r'<[^>]+>', '', stripped).strip()
                tag_match = re.match(r'\{(.*?)\}', clean_stripped)
                tag = tag_match.group(1).strip()
                remaining = clean_stripped[tag_match.end():].strip()
                remaining = re.sub(r'<[^>]+>', '', remaining).strip()

                if tag.startswith('内容'):
                    content_lines = [remaining] if remaining else []
                    i += 1
                    block_lines, i = collect_block_lines(i)
                    content_lines.extend(block_lines)
                    text = '\n'.join([l for l in content_lines if l.strip()]).strip()
                    if text:
                        text = text.replace('**', '')
                        topics.append({"text": text, "keywords": [tag]})
                    continue

                elif tag.startswith('图片'):
                    i += 1
                    while i < len(lines):
                        nxt = lines[i].strip()
                        if nxt:
                            clean_nxt = re.sub(r'「[^」]*」', '', nxt).strip()
                            clean_nxt = re.sub(r'<[^>]+>', '', clean_nxt).strip()
                            if clean_nxt.startswith('![') and '](' in clean_nxt:
                                img_match = re.search(r'!\[.*?\]\((.*?)\)', clean_nxt)
                                if img_match:
                                    raw_path = img_match.group(1).strip()
                                    # ✅ 使用增强的清理函数
                                    image_topics[tag] = clean_image_path(raw_path)
                                i += 1
                                break
                            else:
                                i += 1
                                break
                        else:
                            i += 1
                    continue

                else:
                    if remaining:
                        topics.append({"text": remaining, "keywords": [tag]})
                        i += 1
                        continue
                    else:
                        i += 1
                        block_lines, i = collect_block_lines(i)
                        text = '\n'.join([l for l in block_lines if l.strip()]).strip()
                        if text:
                            text = text.replace('**', '')
                            topics.append({"text": text, "keywords": [tag]})
                    continue

            # 表格
            if stripped.startswith('|') and stripped.endswith('|'):
                body_lines.append(stripped)
                i += 1
                continue

            # 独立图片
            if stripped.startswith('![') and '](' in stripped:
                img_match = re.search(r'!\[.*?\]\((.*?)\)', stripped)
                if img_match:
                    raw_path = img_match.group(1).strip()
                    clean_path = re.sub(r'\s*\{[^}]*\}\s*$', '', raw_path).strip()
                    if clean_path:
                        topics.append({"text": "", "keywords": ["__image__"], "image_path": clean_path})
                i += 1
                continue

            # 列表项
            if stripped.startswith('- ') or re.match(r'^\d+\.\s', stripped):
                if stripped.startswith('- '):
                    content = stripped[2:].strip()
                else:
                    content = re.sub(r'^\d+\.\s*', '', stripped).strip()
                content = re.sub(r'<[^>]+>', '', content).strip()
                match = re.match(r'\{主题(\d+)\}\s*(.*)', content)
                if match:
                    topic_num = match.group(1)
                    rest = match.group(2)
                    if current_slide is not None:
                        current_slide['topic_count'] = current_slide.get('topic_count', 0) + 1
                    if '：' in rest:
                        title, desc = rest.split('：', 1)
                    elif ':' in rest:
                        title, desc = rest.split(':', 1)
                    else:
                        title = rest
                        desc = ""
                    title_text = title.strip()
                    desc_text = desc.strip()
                    if title_text:
                        topics.append({"text": title_text, "keywords": [f"主题{topic_num}标题"]})
                    if desc_text:
                        topics.append({"text": desc_text, "keywords": [f"主题{topic_num}内容"]})
                else:
                    topics.append({"text": content, "keywords": []})
                i += 1
                continue

            # 普通文本
            body_lines.append(stripped)
            i += 1

        if current_slide is not None and not ignore_content:
            self._finalize_slide(current_slide, body_lines, topics, [], image_topics)
            slides.append(current_slide)

        return slides

    def _finalize_slide(self, slide, body_lines, topics=None, images=None, image_topics=None):
        if topics is None:
            topics = []
        if images is None:
            images = []
        if image_topics is None:
            image_topics = {}
        if body_lines and all(l.startswith('|') and l.endswith('|') for l in body_lines):
            table_data = []
            for line in body_lines:
                # ✅ 跳过表格分隔线 (如 |----|----|)
                if re.match(r'^\|[\s\-:]+\|$', line):
                    continue
                cells = [c.strip() for c in line.split('|')[1:-1]]
                # 排除完全空白的行（可能是分隔线解析结果为空）
                if cells and not all(c == '' for c in cells):
                    table_data.append(cells)
            if table_data:  # 确保有有效数据
                slide['type'] = 'table'
                slide['table_data'] = table_data
        elif slide['type'] == 'image':
            pass
        else:
            slide['body'] = body_lines
        slide['topics'] = topics
        slide['images'] = images
        slide['image_topics'] = image_topics

    # ---------- 幻灯片生成 ----------
    def _add_slide_from_template(self, prs, slide_data, template_config):
        slide_type = slide_data.get('type', 'content')
        layout = self._get_layout_for_type(prs, slide_data, template_config)
        slide = prs.slides.add_slide(layout)

        print(f"\n[生成幻灯片] 标题: {slide_data.get('title')}, 使用版式: {layout.name}")

        # 标题
        title_shape = slide.shapes.title
        if title_shape:
            title_text = re.sub(r'「.*?」', '', str(slide_data.get('title', '')))
            title_text = title_text.replace('**', '')
            title_shape.text = title_text
        else:
            for shape in slide.placeholders:
                if shape.placeholder_format.type == 1:
                    title_text = re.sub(r'「.*?」', '', str(slide_data.get('title', '')))
                    title_text = title_text.replace('**', '')
                    shape.text = title_text
                    break

        # 占位符关键词映射
        layouts_cfg = template_config.get("layouts", [])
        idx_kw_map = {}
        for cfg in layouts_cfg:
            if cfg.get("layout_name") == layout.name:
                for ph_cfg in cfg.get("placeholders", []):
                    idx = ph_cfg.get("idx")
                    if idx is not None:
                        kws = set(ph_cfg.get("keywords", []))
                        idx_kw_map[idx] = kws
                break

        placeholder_by_idx = {}
        for shape in slide.shapes:
            if not shape.is_placeholder:
                continue
            if shape.placeholder_format.type == 1:
                continue
            idx = shape.placeholder_format.idx
            placeholder_by_idx[idx] = {
                "shape": shape,
                "type": shape.placeholder_format.type,
                "used": False
            }

        topics = slide_data.get('topics', [])
        image_topics = slide_data.get('image_topics', {})
        unmatched_texts = []
        unmatched_images = []

        # 填充文本 topic
        for topic in topics:
            text = topic.get("text", "")
            if not text:
                continue
            text = text.replace('**', '')
            text = re.sub(r'「.*?」', '', text)
            kws = set(topic.get("keywords", []))
            matched = False
            for idx, info in placeholder_by_idx.items():
                if info["used"]:
                    continue
                place_kws = idx_kw_map.get(idx, set())
                if kws & place_kws:
                    if info["shape"].has_text_frame:
                        self._fill_text_with_bullet(info["shape"].text_frame, text)
                        info["used"] = True
                        matched = True
                        break
            if not matched:
                for idx, info in placeholder_by_idx.items():
                    if info["used"]:
                        continue
                    if any(kw in info["shape"].name for kw in kws):
                        if info["shape"].has_text_frame:
                            self._fill_text_with_bullet(info["shape"].text_frame, text)
                            info["used"] = True
                            matched = True
                            break
            if not matched:
                unmatched_texts.append(text)

        # 填充图片 topic
        use_contain = False
        from PIL import Image as PILImage

        for kw, img_path in image_topics.items():
            if not img_path or not os.path.exists(img_path):
                unmatched_texts.append(f"[图片缺失: {img_path}]")
                continue
            matched = False
            for idx, info in placeholder_by_idx.items():
                if info["used"]:
                    continue
                place_kws = idx_kw_map.get(idx, set())
                if kw in place_kws and info["type"] == 18:
                    try:
                        placeholder = info["shape"]
                        ph_left = placeholder.left
                        ph_top = placeholder.top
                        ph_width = placeholder.width
                        ph_height = placeholder.height
                        pic_shape = placeholder.insert_picture(img_path)
                        native_w_emu = pic_shape.width
                        native_h_emu = pic_shape.height
                        if native_w_emu <= 0 or native_h_emu <= 0:
                            with PILImage.open(img_path) as pil_img:
                                w_px, h_px = pil_img.size
                            dpi = 96
                            native_w_emu = int(w_px / dpi * 914400)
                            native_h_emu = int(h_px / dpi * 914400)
                        if use_contain:
                            scale = min(ph_width / native_w_emu, ph_height / native_h_emu)
                            new_w = int(native_w_emu * scale)
                            new_h = int(native_h_emu * scale)
                            pic_shape.width = new_w
                            pic_shape.height = new_h
                            pic_shape.left = ph_left + (ph_width - new_w) // 2
                            pic_shape.top = ph_top + (ph_height - new_h) // 2
                            pic_shape.crop_left = 0
                            pic_shape.crop_right = 0
                            pic_shape.crop_top = 0
                            pic_shape.crop_bottom = 0
                        else:
                            pic_shape.left = ph_left
                            pic_shape.top = ph_top
                            pic_shape.width = ph_width
                            pic_shape.height = ph_height
                            aspect_ph = ph_width / ph_height
                            aspect_native = native_w_emu / native_h_emu
                            if aspect_native > aspect_ph:
                                display_width = int(ph_height * aspect_native)
                                crop_total = display_width - ph_width
                                crop_left = crop_total // 2
                                crop_right = crop_total - crop_left
                                pic_shape.crop_left = crop_left
                                pic_shape.crop_right = crop_right
                                pic_shape.crop_top = 0
                                pic_shape.crop_bottom = 0
                            else:
                                display_height = int(ph_width / aspect_native)
                                crop_total = display_height - ph_height
                                crop_top = crop_total // 2
                                crop_bottom = crop_total - crop_top
                                pic_shape.crop_left = 0
                                pic_shape.crop_right = 0
                                pic_shape.crop_top = crop_top
                                pic_shape.crop_bottom = crop_bottom
                        info["used"] = True
                        matched = True
                    except Exception as e:
                        print(f"[警告] 图片填充失败: {e}")
                        info["used"] = True
                        matched = True
                    break
            if not matched:
                unmatched_images.append(img_path)

        # 处理表格：优先使用占位符，否则新建表格形状
        if slide_type == 'table' or slide_data.get('table_data'):
            table_data = slide_data.get('table_data', [])
            if table_data:
                rows = len(table_data)
                cols = max(len(row) for row in table_data) if table_data else 0
                if rows > 0 and cols > 0:
                    # 尝试匹配表格占位符
                    table_placeholder = None
                    for idx, info in placeholder_by_idx.items():
                        if info["used"]:
                            continue
                        if info["type"] == 15 or any('表格' in kw for kw in idx_kw_map.get(idx, set())):
                            table_placeholder = info["shape"]
                            info["used"] = True
                            break

                    if table_placeholder:
                        try:
                            tbl_shape = table_placeholder.insert_table(rows, cols)
                            table = tbl_shape.table
                            for r, row in enumerate(table_data):
                                for c, cell_text in enumerate(row):
                                    if c < cols:
                                        table.cell(r, c).text = str(cell_text)
                            print(f"  [表格填充] 使用表格占位符")
                        except Exception as e:
                            print(f"  [表格填充] 占位符插入失败: {e}")
                            # 回退：创建普通表格形状
                            left = Inches(1)
                            top = Inches(2)
                            width = Inches(8)
                            height = Inches(0.8 * rows)
                            shape = slide.shapes.add_table(rows, cols, left, top, width, height)
                            table = shape.table
                            # 平均分配列宽
                            col_width = int(width / cols)
                            for c_idx in range(cols):
                                table.columns[c_idx].width = col_width
                            for r, row in enumerate(table_data):
                                for c, cell_text in enumerate(row):
                                    if c < cols:
                                        table.cell(r, c).text = str(cell_text)
                    else:
                        # 没有可用占位符，新建表格
                        left = Inches(1)
                        top = Inches(2)
                        width = Inches(8)
                        height = Inches(0.8 * rows)
                        shape = slide.shapes.add_table(rows, cols, left, top, width, height)
                        table = shape.table
                        col_width = int(width / cols)
                        for c_idx in range(cols):
                            table.columns[c_idx].width = col_width
                        for r, row in enumerate(table_data):
                            for c, cell_text in enumerate(row):
                                if c < cols:
                                    table.cell(r, c).text = str(cell_text)
                return slide  # 表格幻灯片处理完直接返回

        # 删除未使用的占位符
        for idx, info in list(placeholder_by_idx.items()):
            if info["used"]:
                continue
            try:
                if info["shape"].name in ["Title", "Subtitle"]:
                    continue
                sp = info["shape"]._element
                if sp is not None:
                    sp.getparent().remove(sp)
            except Exception:
                pass

        # 底部添加未匹配内容
        if unmatched_texts or unmatched_images:
            left = Inches(1)
            top = Inches(5.5)
            for text in unmatched_texts:
                clean_text = text.replace('**', '').replace('「', '').replace('」', '')
                txBox = slide.shapes.add_textbox(left, top, Inches(8), Inches(0.4))
                tf = txBox.text_frame
                p = tf.add_paragraph()
                p.text = clean_text
                p.font.size = Pt(10)
                top += Inches(0.5)
            for img in unmatched_images:
                if os.path.exists(img):
                    slide.shapes.add_picture(img, left, top, Inches(2), Inches(1.5))
                    top += Inches(1.7)
                else:
                    txBox = slide.shapes.add_textbox(left, top, Inches(8), Inches(0.4))
                    tf = txBox.text_frame
                    p = tf.add_paragraph()
                    p.text = f"[图片缺失: {img}]"
                    p.font.size = Pt(10)
                    top += Inches(0.5)

        return slide

    def _fill_text_with_bullet(self, text_frame, text):
        """填充文本，自动移除 ** 和 「」，处理列表符号（彻底防重复）"""
        # 1. 彻底清空：移除所有旧段落
        for paragraph in list(text_frame.paragraphs):
            p = paragraph._p
            p.getparent().remove(p)

        if not text or not text.strip():
            return

        # 2. 过滤「...」和 **
        text = re.sub(r'「.*?」', '', text)
        text = text.replace('**', '')

        # 3. 逐段添加
        paragraphs = text.strip().split('\n')
        for para_text in paragraphs:
            para_text = para_text.strip()
            if not para_text:
                continue

            p = text_frame.add_paragraph()

            # 列表项
            if para_text.startswith('- '):
                content = para_text[2:].strip()
                p.text = content
                pPr = p._p.get_or_add_pPr()
                for child in list(pPr):
                    if child.tag in [qn('a:buChar'), qn('a:buNone')]:
                        pPr.remove(child)
                buChar = pPr.makeelement(qn('a:buChar'), {'char': '●'})
                pPr.append(buChar)
            else:
                p.text = para_text

    def _add_runs_with_bold(self, paragraph, text):
        pattern = re.compile(r'\*\*(.*?)\*\*')
        last_end = 0
        for match in pattern.finditer(text):
            before = text[last_end:match.start()]
            if before:
                run = paragraph.add_run()
                run.text = before
                run.font.bold = False
            bold_text = match.group(1)
            if bold_text:
                run = paragraph.add_run()
                run.text = bold_text
                run.font.bold = True
            last_end = match.end()
        if last_end < len(text):
            after = text[last_end:]
            if after:
                run = paragraph.add_run()
                run.text = after
                run.font.bold = False
        if not pattern.search(text) and text:
            run = paragraph.add_run()
            run.text = text
            run.font.bold = False

    def _get_layout_for_type(self, prs, slide_data, template_config):
        slide_type = slide_data.get('type', 'content')
        topic_count = slide_data.get('topic_count', 0)
        layout_keywords = slide_data.get('layout_keywords', [])

        # 辅助函数：将关键词列表拆分成集合（处理组合标签）
        def keywords_to_set(kw_list):
            result = set()
            for kw in kw_list:
                if '-' in kw and re.match(r'^\d+', kw):
                    parts = kw.split('-')
                    for part in parts:
                        result.add(part.strip())
                else:
                    result.add(kw)
            return result

        # 1. 获取需求关键词集合
        required_set = keywords_to_set(layout_keywords)

        # 2. 遍历所有版式，比较版式关键词集合
        layouts_cfg = template_config.get("layouts", [])
        for cfg in layouts_cfg:
            lname = cfg.get("layout_name")
            layout_kw_list = cfg.get("keywords", [])
            layout_set = keywords_to_set(layout_kw_list)
            if layout_set == required_set:
                for layout in prs.slide_layouts:
                    if layout.name == lname:
                        return layout

        # 3. 版式名称包含关键词匹配（备用）
        for kw in layout_keywords:
            for layout in prs.slide_layouts:
                if kw in layout.name:
                    return layout

        # 4. 按主题数量匹配
        if topic_count > 0:
            target = f"{topic_count}个主题"
            for layout in prs.slide_layouts:
                if layout.name == target:
                    return layout
            best = None
            best_num = 0
            for layout in prs.slide_layouts:
                name = layout.name or ''
                if '个主题' in name:
                    try:
                        num = int(name.split('个')[0].strip())
                        if num <= topic_count and num > best_num:
                            best_num = num
                            best = layout
                    except (ValueError, IndexError):
                        continue
            if best:
                return best

        # 5. 按类型关键词匹配
        type_keywords = {
            'title': ['封面', '标题幻灯片', 'Title Slide'],
            'section': ['过渡页', '节标题', 'Section Header'],
            'image': ['图片', 'Picture'],
            'table': ['表格', 'Table'],
            'content': ['内容', 'Content'],
        }
        keywords = type_keywords.get(slide_type, type_keywords['content'])
        for kw in keywords:
            for layout in prs.slide_layouts:
                if kw.lower() in (layout.name or '').lower():
                    return layout

        # 6. 回退到第一个版式
        return prs.slide_layouts[0]