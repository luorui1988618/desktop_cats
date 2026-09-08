# memory_retrieval/vector.py
# V11 记忆向量库核心模块 —— ChromaDB + 本地 ONNX 中文 embedding（bge-small-zh-v1.5）。
#
# 背景：v1 检索用自建中文 TF-IDF 稀疏向量（memory_retrieval/retriever.py），零第三方依赖但无语义。
# 本模块在不推翻 v1 的前提下新增「稠密向量通道」，让 L1/L2/L3 三层记忆全部进同一向量库，
# 支持按 宠物 / 项目 / 层级 / 分类 过滤的语义检索；v1 TF-IDF 保留为降级后端（embedder=tfidf）。
#
# 分层契约（metadata.layer）：
#   note_md      现有 RAG 语料（corpus_dirs 的 Markdown，知识库 / MVP 文档）
#   chat         L1 会话语料：assets/<宠物>/sessions/<id>.json，按会话分块
#   project_cand L2 项目记录候选：assets/shared/projects/<key>/candidates.json（rejected 不索引）
#   project_md   L2 项目归档：config.projects[].notes_file（Obsidian md，只追加不改写）
#   profile      L3 宠物画像：assets/<宠物>/memory.json profile.items
#   experience   L3 技能经验：assets/shared/experience.json items
#
# 工程约束：
#   - 顶层零第三方 import（chromadb/onnxruntime/tokenizers 全部懒加载），依赖缺失时仅降级不崩。
#   - 索引是派生的只读缓存，永不反向改写真源；增量靠「源文件指纹」判定，变了的组才重建。
#   - 构建/查询都幂等；构建单进程加锁，避免聊天多线程并发触发重复 embed。

import os
import re
import io
import json
import time
import math
import hashlib
import threading

from memory_retrieval.retriever import _tokenize  # 中文 bigram 分词（关键词路共用）

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.normpath(os.path.join(HERE, "..", "assets"))
DEFAULT_MODEL_DIR = os.path.join(ASSETS_DIR, "shared", "models", "bge-small-zh-v1.5")
DEFAULT_STORE_DIR = os.path.normpath(os.path.join(HERE, "..", "assets", "memory", "vector"))

# bge-zh v1.5 官方检索指令（仅 query 侧加前缀；v1.5 对无前缀较鲁棒，这里保守启用）
QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："

LAYER_LABEL = {
    "note_md": "知识库",
    "chat": "会话",
    "project_cand": "项目候选",
    "project_md": "项目归档",
    "profile": "宠物画像",
    "experience": "技能经验",
}

_LAYERS = list(LAYER_LABEL)
# 检索作用域分层（批次③：项目专属 corpus 隔离检索）：
#   全局共享层 = 任何语境（普通会话 / 归属项目会话）都可召回
#   个人层     = 同宠物 chat/profile（会话跨会话共享，仅限本宠物）
#   项目专属层 = 仅「当前会话归属该项目」时召回（project=key 隔离）
GLOBAL_LAYERS = ("note_md", "experience")
PERSONAL_LAYERS = ("chat", "profile")
PROJECT_LAYERS = ("project_cand", "project_md")
# 索引 schema 版本：metadata 结构/语义变更时 +1，强制所有组重建一次（指纹文件带 version 校验）。
# v3 引入结构感知 _split_text；v4 统一 note_md 的 doc id 中段改为绝对路径（v3 用了 rel，
#   与浏览路径的 `note_md::<abs_path>` 不一致，导致检索行点不进 fetch_item）；
#   bump 后首次启动会自动全量重建一次，约 20~30s。
_FP_VERSION = 4
# 分块参数
CHUNK_CHARS = 700          # 长文按 ~700 字分块（embedding 输入上限约 512 token）
CHUNK_OVERLAP = 60


def build_scope_where(pet="", project=None):
    """构造按语境的 chroma where（原样 $or 组合，兼容 chroma 1.5 嵌套逻辑操作符）。

    语义（批次③「项目=按目录隔离」）：
      - 无项目（普通会话）：note_md/experience 全局共享 + 本宠物 chat/profile（pet 缺失回退全宠物）
      - 有项目（归属项目会话）：上述全部 + project=key 的 project_cand/project_md
    返回 None 表示不约束（全库）。仅用 $eq/$and/$or 叶子，避开 $in/$ne 兼容性问题。
    """
    arms = []
    for layer in GLOBAL_LAYERS:
        arms.append({"layer": layer})
    if pet:
        for layer in PERSONAL_LAYERS:
            arms.append({"$and": [{"layer": layer}, {"pet": pet}]})
    else:
        for layer in PERSONAL_LAYERS:
            arms.append({"layer": layer})
    if project:
        for layer in PROJECT_LAYERS:
            arms.append({"$and": [{"layer": layer}, {"project": project}]})
    if not arms:
        return None
    return {"$or": arms}

_BUILD_LOCK = threading.Lock()
_build_busy = False        # 首次全量构建中的标记（避免多线程重复全量构建）


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


# =====================================================================
# 一、本地 ONNX embedding（bge-small-zh-v1.5，512 维）
# =====================================================================
class LocalEmbedder:
    """bge-small-zh-v1.5 ONNX 推理封装：tokenizers 加载词表 + onnxruntime CPU 推理，
    取 [CLS] 输出并 L2 归一化。懒加载；模型/依赖缺失时 ready()=False，调用方降级。"""

    def __init__(self, model_dir=None):
        self.model_dir = model_dir or DEFAULT_MODEL_DIR
        self._tok = None
        self._sess = None
        self._input_names = None
        self._output_name = None
        self._err = None

    def ready(self):
        return self._load() is not None

    def _onnx_file(self):
        """模型文件探测：优先 fp32 model.onnx，缺失回落 int8 量化版 model_quantized.onnx。"""
        for name in ("model.onnx", "model_quantized.onnx"):
            p = os.path.join(self.model_dir, name)
            if os.path.exists(p):
                return p
        return os.path.join(self.model_dir, "model.onnx")

    def _load(self):
        if self._sess is not None:
            return self._sess
        try:
            from tokenizers import Tokenizer
            import onnxruntime as ort
            tok_path = os.path.join(self.model_dir, "tokenizer.json")
            onnx_path = self._onnx_file()
            for p in (tok_path, onnx_path):
                if not os.path.exists(p):
                    raise FileNotFoundError("模型文件缺失: %s" % p)
            tok = Tokenizer.from_file(tok_path)
            tok.enable_truncation(max_length=512)
            sess = ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])
            self._tok = tok
            self._sess = sess
            self._input_names = [i.name for i in sess.get_inputs()]
            self._output_name = sess.get_outputs()[0].name
            return sess
        except Exception as e:
            self._err = str(e)
            return None

    def embed(self, texts, query=False, batch=16):
        """批量编码并 L2 归一化。返回 list[list[float]]；失败返回 None。"""
        if not texts:
            return []
        sess = self._load()
        if sess is None:
            return None
        try:
            import numpy as np
            out = []
            for i in range(0, len(texts), batch):
                chunk = texts[i:i + batch]
                max_len = 0
                rows = []
                for t in chunk:
                    if query and t and not t.startswith(QUERY_PREFIX):
                        t = QUERY_PREFIX + t
                    enc = self._tok.encode(t or "")
                    ids = enc.ids[:512]
                    msk = enc.attention_mask[:512]
                    rows.append((ids, msk))
                    max_len = max(max_len, len(ids))
                if max_len == 0:
                    max_len = 1
                input_ids = np.zeros((len(rows), max_len), dtype=np.int64)
                attn = np.zeros((len(rows), max_len), dtype=np.int64)
                tt = np.zeros((len(rows), max_len), dtype=np.int64)
                for r, (ids, msk) in enumerate(rows):
                    input_ids[r, :len(ids)] = ids
                    attn[r, :len(msk)] = msk
                feed = {}
                for name in self._input_names:
                    key = name.lower()
                    if key == "input_ids":
                        feed[name] = input_ids
                    elif key == "attention_mask":
                        feed[name] = attn
                    elif key == "token_type_ids":
                        feed[name] = tt
                    else:
                        feed[name] = input_ids  # 未知输入给占位，个别模型需 dtype 检查
                hidden = sess.run([self._output_name], feed)[0]  # (B, L, H)
                cls = hidden[:, 0, :]
                norm = np.linalg.norm(cls, axis=1, keepdims=True)
                norm[norm == 0] = 1.0
                out.extend((cls / norm).astype("float32").tolist())
            return out
        except Exception as e:
            self._err = str(e)
            print("[vector] embedding 失败:", e)
            return None


# =====================================================================
# 二、分块 / 文本抽取工具
# =====================================================================
_HEADING_RE = re.compile(r"^#{1,6}\s+\S.*$", re.MULTILINE)


def _cut_long(text, size, overlap):
    """把单段超长文本切成 ≤size 的多块（块间 overlap 尾随重叠，真正生效）。

    切点优先级：句号「。」→ 段落「\\n\\n」→ 换行「\\n」→ 硬切 size；
    断点需落在前半段（≥ size/2）才采纳，避免碎块。
    相邻块保留 overlap 字尾随重叠，防止切点切断语义。
    """
    parts = []
    rest = text
    while len(rest) > size:
        head = rest[:size]
        cut = head.rfind("。")
        if cut < size * 0.5:
            cut = head.rfind("\n\n")
        if cut < size * 0.5:
            cut = head.rfind("\n")
        if cut < size * 0.5:
            cut = size
        if cut < size:
            piece, rest = rest[:cut + 1], rest[cut + 1:]
        else:
            piece, rest = rest[:size], rest[size:]
        piece = piece.strip()
        if piece:
            parts.append(piece)
        if overlap > 0 and rest.strip():
            rest = piece[-overlap:] + rest  # 尾随前块末尾 overlap 字，接上下文
    rest = rest.strip()
    if rest:
        parts.append(rest)
    return parts


def _split_text(text, size=CHUNK_CHARS, overlap=CHUNK_OVERLAP):
    """结构感知切块（2026-09-07 重写；此前仅「长度 + \\n\\n 段落」不认 md 标题，
    overlap 参数声明未使用为死参数）。

    规则：
    - 文本 ≤ size → 单块直接返回。
    - 先按 Markdown 标题（#~###### 起行）识别「语义节」：标题行与其后续内容绑为一节，
      切块尽量不跨节 —— 避免检索块混入两个主题（note_md/project_md 受益）。
      无标题的纯文本（chat 的「用户/助手」轮转、短笔记）整体视作一节，退化为段落级切分。
    - 单节超长 → _cut_long 内部续切（含 overlap 重叠）。
    - 相邻小节累计 ≤ size 才合并（节内块数更少、检索粒度更整）。
    """
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= size:
        return [text]
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    sections = []
    cur = None
    for p in paras:
        if _HEADING_RE.match(p):
            if cur is not None:
                sections.append(cur)
            cur = p
        else:
            cur = p if cur is None else (cur + "\n\n" + p)
    if cur is not None:
        sections.append(cur)
    out = []
    buf = ""
    for sec in sections:
        if len(sec) > size:
            if buf:
                out.append(buf)
                buf = ""
            out.extend(_cut_long(sec, size, overlap))
        elif buf and len(buf) + 2 + len(sec) > size:
            out.append(buf)
            buf = sec
        else:
            buf = (buf + "\n\n" + sec).strip() if buf else sec
    if buf:
        out.append(buf)
    return [b for b in out if b.strip()]


def _messages_to_text(msgs, limit=None):
    """会话消息 → 检索用正文（角色前缀 + 轮次拼接），可选截断条数。"""
    parts = []
    for m in msgs or []:
        if not isinstance(m, dict):
            continue
        role = "用户" if m.get("role") == "user" else "助手"
        content = m.get("content") or ""
        if isinstance(content, list):
            content = " ".join(
                str(c.get("text", "")) for c in content
                if isinstance(c, dict) and c.get("type") == "text")
        content = str(content).strip()
        if not content:
            continue
        parts.append("%s：%s" % (role, content))
    if limit and len(parts) > limit:
        parts = parts[-limit:]
    return "\n\n".join(parts)


def _fp_of(paths):
    """源文件指纹：mtime/size 摘要（组粒度增量重建判定）。"""
    hh = hashlib.sha256()
    for p in sorted(paths):
        try:
            st = os.stat(p)
            hh.update(("%s:%d:%d" % (p, st.st_size, int(st.st_mtime))).encode("utf-8"))
        except OSError:
            hh.update(("%s:missing" % p).encode("utf-8"))
    return hh.hexdigest()[:24]


# =====================================================================
# 三、向量库（ChromaDB 封装 + 五层语料接入）
# =====================================================================
class MemoryVector:
    """统一向量记忆库。单 collection「memory」，metadata 维度 = layer/pet/project/category/status/date。

    组（重建粒度）：
      chat:<宠物> / profile:<宠物> / project_cand:<key> / project_md:<key> / experience / note_md
    指纹存 <store_dir>/.fp/<组>.json，指纹一致则跳过，保证增量零成本。
    """

    def __init__(self, rag_cfg=None, store_dir=None, model_dir=None):
        rag_cfg = rag_cfg or {}
        self.store_dir = self._resolve(store_dir or rag_cfg.get("store_dir") or DEFAULT_STORE_DIR)
        self.model_dir = self._resolve(model_dir or rag_cfg.get("model_dir") or DEFAULT_MODEL_DIR)
        self.top_k = int(rag_cfg.get("top_k", 5) or 5)
        self.corpus_dirs = [self._resolve(d) for d in (rag_cfg.get("corpus_dirs") or [])]
        self._client = None
        self._col = None
        self._embedder = None
        self._fp_dir = os.path.join(self.store_dir, ".fp")
        self._kw_cache = None   # 混合检索关键词快照（见 _kw_snapshot）

    @staticmethod
    def _resolve(p):
        """相对路径按项目根（desktop_cats/）解析，绝对/~ 原样展开。"""
        p = os.path.expanduser(str(p or ""))
        if not p or os.path.isabs(p):
            return p
        return os.path.normpath(os.path.join(HERE, "..", p))

    # ---------- 基础设施 ----------
    @property
    def available(self):
        """依赖/模型就绪才可用；不可用时调用方回落 TF-IDF。"""
        try:
            if self._col is None:
                import chromadb  # noqa: F401
                if not self.embedder_ready:
                    return False
                self._client = chromadb.PersistentClient(path=self.store_dir)
                self._col = self._client.get_or_create_collection(
                    name="memory", metadata={"hnsw:space": "cosine"})
            return True
        except Exception as e:
            print("[vector] ChromaDB 不可用（回落 TF-IDF）:", e)
            return False

    @property
    def embedder_ready(self):
        return self._get_embedder().ready()

    def _get_embedder(self):
        if self._embedder is None:
            self._embedder = LocalEmbedder(self.model_dir)
        return self._embedder

    def _fp_file(self, group):
        return os.path.join(self._fp_dir, "%s.json" % re.sub(r"[^A-Za-z0-9_.-]", "_", group))

    def _fp_ok(self, group, fp, count):
        p = self._fp_file(group)
        try:
            with io.open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            return (d.get("fp") == fp and d.get("count") == count
                    and d.get("version") == _FP_VERSION)
        except Exception:
            return False

    def _fp_save(self, group, fp, count):
        os.makedirs(self._fp_dir, exist_ok=True)
        try:
            with io.open(self._fp_file(group), "w", encoding="utf-8") as f:
                json.dump({"fp": fp, "count": count, "version": _FP_VERSION,
                           "at": _now()}, f, ensure_ascii=False)
        except Exception:
            pass

    # ---------- 各层语料扫描（返回 (group, records) 生成器）----------
    def _pet_dirs(self):
        """assets 下含 sessions/index.json 的目录即宠物。"""
        out = []
        try:
            for name in sorted(os.listdir(ASSETS_DIR)):
                if name in ("shared", ".DS_Store"):
                    continue
                if os.path.isfile(os.path.join(ASSETS_DIR, name, "sessions", "index.json")):
                    out.append(name)
        except OSError:
            pass
        return out

    def _scan_chat(self, pet):
        records = []
        paths = []
        sdir = os.path.join(ASSETS_DIR, pet, "sessions")
        index_path = os.path.join(sdir, "index.json")
        metas = {}
        if os.path.exists(index_path):
            paths.append(index_path)
            try:
                with io.open(index_path, "r", encoding="utf-8") as f:
                    for s in json.load(f).get("sessions", []) or []:
                        metas[s.get("id")] = s
            except Exception:
                metas = {}
        for sid, meta in sorted(metas.items()):
            fpath = os.path.join(sdir, "%s.json" % sid)
            if not os.path.exists(fpath):
                continue
            paths.append(fpath)
            try:
                with io.open(fpath, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue
            text = _messages_to_text(data.get("messages") or [])
            if not text.strip():
                continue
            title = meta.get("title") or "会话 %s" % str(sid)[:8]
            date = (data.get("updated_at") or meta.get("updated_at") or "")[:10]
            # 批次③：会话归属项目（index 条目 project 字段）写入 metadata，
            # 让「项目关联会话」可被 project=key 隔离检索命中 / UI 按项目过滤。
            proj = str(meta.get("project") or "")
            blocks = _split_text(text)
            for n, block in enumerate(blocks):
                records.append((
                    "chat:%s:%s:%d" % (pet, sid, n),
                    block,
                    {"layer": "chat", "pet": pet, "sid": sid,
                     "title": title, "date": date,
                     "source": "聊天记录/%s/%s" % (pet, title),
                     "snippet": block[:120].replace("\n", " "),
                     "category": "", "status": "", "project": proj},
                ))
        return "chat:%s" % pet, records, paths

    def _scan_profile(self, pet):
        records = []
        fpath = os.path.join(ASSETS_DIR, pet, "memory.json")
        if not os.path.exists(fpath):
            return "profile:%s" % pet, [], []
        try:
            with io.open(fpath, "r", encoding="utf-8") as f:
                items = json.load(f).get("profile", {}).get("items", []) or []
        except Exception:
            return "profile:%s" % pet, [], [fpath]
        for it in items:
            text = str(it.get("text") or "").strip()
            if not text:
                continue
            records.append((
                "profile:%s:%s" % (pet, it.get("id") or str(hash(text))),
                text,
                {"layer": "profile", "pet": pet, "title": "画像 · %s" % it.get("type", ""),
                 "date": str(it.get("created") or "")[:10],
                 "source": "画像/%s" % pet,
                 "category": str(it.get("type") or ""),
                 "status": str(it.get("status") or ""),
                 "snippet": text[:120].replace("\n", " "),
                 "project": ""},
            ))
        return "profile:%s" % pet, records, [fpath]

    def _projects(self):
        try:
            from config import load_config
            return load_config().get("projects") or []
        except Exception:
            return []

    def _scan_project_cand(self, key):
        records = []
        cand_file = os.path.join(ASSETS_DIR, "shared", "projects", key, "candidates.json")
        paths = []
        if not os.path.exists(cand_file):
            return "project_cand:%s" % key, [], paths
        paths.append(cand_file)
        try:
            with io.open(cand_file, "r", encoding="utf-8") as f:
                items = json.load(f).get("items", []) or []
        except Exception:
            return "project_cand:%s" % key, [], paths
        for it in items:
            if it.get("status") == "rejected":
                continue
            text = str(it.get("text") or "").strip()
            if not text:
                continue
            records.append((
                "projcand:%s:%s" % (key, it.get("id") or ""),
                text,
                {"layer": "project_cand", "project": key, "title": "项目候选",
                 "date": str(it.get("created") or "")[:10],
                 "source": "项目候选/%s" % key,
                 "category": str(it.get("category") or ""),
                 "status": str(it.get("status") or ""),
                 "snippet": text[:120].replace("\n", " "),
                 "pet": ""},
            ))
        return "project_cand:%s" % key, records, paths

    def _scan_project_md(self, key, notes_file):
        records = []
        paths = []
        if not notes_file:
            return "project_md:%s" % key, [], paths
        p = os.path.expanduser(notes_file)
        if not os.path.exists(p):
            return "project_md:%s" % key, [], paths
        paths.append(p)
        try:
            with io.open(p, "r", encoding="utf-8") as f:
                raw = f.read()
        except Exception:
            return "project_md:%s" % key, [], paths
        # 剥 frontmatter，避免 --- 干扰切块
        body = re.sub(r"^---\s*\n.*?\n---\s*\n", "", raw, flags=re.DOTALL)
        blocks = _split_text(body)
        for n, block in enumerate(blocks):
            records.append((
                "projmd:%s:%d" % (key, n),
                block,
                {"layer": "project_md", "project": key, "title": "项目记录",
                 "date": "",
                 "source": os.path.basename(p),
                 "category": "", "status": "archived",
                 "snippet": block[:120].replace("\n", " "),
                 "pet": ""},
            ))
        return "project_md:%s" % key, records, paths

    def _scan_experience(self):
        records = []
        fpath = os.path.join(ASSETS_DIR, "shared", "experience.json")
        if not os.path.exists(fpath):
            return "experience", [], []
        try:
            with io.open(fpath, "r", encoding="utf-8") as f:
                items = json.load(f).get("items", []) or []
        except Exception:
            return "experience", [], [fpath]
        for it in items:
            text = str(it.get("summary") or it.get("text") or "").strip()
            if not text:
                continue
            records.append((
                "exp:%s" % (it.get("id") or ""),
                text,
                {"layer": "experience", "title": "技能经验",
                 "date": str(it.get("created") or "")[:10],
                 "source": "技能经验库",
                 "category": str(it.get("skill") or it.get("category") or ""),
                 "status": str(it.get("status") or ""),
                 "snippet": text[:120].replace("\n", " "),
                 "pet": "", "project": ""},
            ))
        return "experience", records, [fpath]

    def _scan_note_md(self):
        records = []
        paths = []
        for d in self.corpus_dirs:
            if not os.path.isdir(d):
                continue
            for root, _, files in os.walk(d):
                for fn in sorted(files):
                    if not fn.lower().endswith(".md"):
                        continue
                    p = os.path.join(root, fn)
                    paths.append(p)
                    try:
                        with io.open(p, "r", encoding="utf-8") as f:
                            raw = f.read()
                    except Exception:
                        continue
                    body = re.sub(r"^---\s*\n.*?\n---\s*\n", "", raw, flags=re.DOTALL)
                    rel = os.path.relpath(p, os.path.commonpath(self.corpus_dirs)) \
                        if len(self.corpus_dirs) > 1 else os.path.basename(p)
                    abs_path = os.path.abspath(p)
                    blocks = _split_text(body)
                    for n, block in enumerate(blocks):
                        # doc id 中段用绝对路径（与 _tree_note_md 浏览生成的 id 协议一致），
                        # fetch_item 拿到 path 直接 os.path.exists 就能打开；v3 用 rel 会失败。
                        records.append((
                            "note:%s:%d" % (abs_path, n),
                            block,
                            {"layer": "note_md", "title": os.path.basename(p)[:-3],
                             "date": "", "source": rel,
                             "category": "", "status": "",
                             "snippet": block[:120].replace("\n", " "),
                             "pet": "", "project": ""},
                        ))
        return "note_md", records, paths

    # ---------- 构建（增量）----------
    def _groups(self):
        """枚举全部组。返回 [(group, scan_callable)]。"""
        groups = []
        for pet in self._pet_dirs():
            groups.append((pet, "chat", lambda p=pet: self._scan_chat(p)))
            groups.append((pet, "profile", lambda p=pet: self._scan_profile(p)))
        for proj in self._projects():
            key = proj.get("key")
            if not key:
                continue
            groups.append((key, "project_cand", lambda k=key: self._scan_project_cand(k)))
            groups.append((key, "project_md",
                           lambda k=key, nf=proj.get("notes_file") or "": self._scan_project_md(k, nf)))
        groups.append(("experience", None, self._scan_experience))
        if self.corpus_dirs:
            groups.append(("note_md", None, self._scan_note_md))
        return groups

    def ensure_indexed(self, force=False, progress=None):
        """增量构建：指纹未变且非 force 的组跳过。阻塞；内部加锁防重入。
        progress: 可选回调 progress(done, total, group)。"""
        if not self.available:
            return False
        global _build_busy
        if not force and _build_busy:
            return True
        with _BUILD_LOCK:
            if not force and _build_busy:
                return True
            _build_busy = True
            try:
                groups = self._groups()
                for gi, (gkey, _layer, scan) in enumerate(groups):
                    if progress:
                        progress(gi, len(groups), gkey)
                    try:
                        group_name, records, paths = scan()
                        if not force and self._fp_ok(group_name, _fp_of(paths), len(records)):
                            continue
                        self._upsert_group(group_name, records)
                        self._fp_save(group_name, _fp_of(paths), len(records))
                    except Exception as e:
                        print("[vector] 组构建失败 %s: %s" % (gkey, e))
                return True
            finally:
                _build_busy = False

    def _delete_where(self, group_name):
        """组 → 删除范围（精确到 宠物/项目，避免同层其它组被误删）。"""
        prefix, _, suffix = group_name.partition(":")
        if prefix in ("chat", "profile") and suffix:
            return {"layer": prefix, "pet": suffix}
        if prefix in ("project_cand", "project_md") and suffix:
            return {"layer": prefix, "project": suffix}
        return {"layer": prefix}

    def _upsert_group(self, group_name, records, force_rebuild=True):
        """组级同步：指纹变化的组 = 先删旧向量、再全量 upsert 本组全部记录。

        相比按 id 差量（只 upsert 新增），组级全量能正确处理三类变更：
          ① metadata 字段变更（如批次③ chat.project 打标）——差量只认新 id，旧 id 永不更新；
          ② 源中已删除的条目——差量从不删除残留向量；
          ③ 内容修改——upsert 覆盖。
        代价：组级变更时整组重 embed，但只在源文件指纹变化时发生（低频），可接受。
        """
        try:
            if force_rebuild:
                self._col.delete(where=self._norm_where(self._delete_where(group_name)))
        except Exception:
            pass
        if not records:
            return
        embedder = self._get_embedder()
        ids = [r[0] for r in records]
        texts = [r[1] for r in records]
        metas = [r[2] for r in records]
        embs = embedder.embed(texts)
        if embs is None:
            return
        # chroma 元数据值必须标量且全组类型一致；分 200/批
        B = 200
        for i in range(0, len(ids), B):
            self._col.upsert(
                ids=ids[i:i + B],
                embeddings=embs[i:i + B],
                documents=texts[i:i + B],
                metadatas=metas[i:i + B],
            )

    # ---------- 检索 ----------
    def query(self, text, top_k=None, where=None, exclude_candidate=False):
        """语义检索。where 示例：{"layer":"chat","pet":"瓦猫"} 或 {"project":"p0001"}，
        或 build_scope_where() 生成的完整逻辑 where（顶层含 $or/$and 时原样透传）。
        exclude_candidate=True：剔除 project_cand 层 status=candidate 的待审条目
        （仅注入端用——待审候选未经人确认，不当事实注入 prompt 会造成记忆自证）。
        返回 [{id,layer,pet,project,title,source,date,category,status,text,snippet,score}]。"""
        if not self.available:
            return None
        top_k = top_k or self.top_k
        emb = self._get_embedder().embed([text], query=True)
        if emb is None:
            return None
        w = where
        if w is not None and not (isinstance(w, dict)
                                  and (set(w) & {"$and", "$or"})):
            w = self._norm_where(w)
        try:
            res = self._col.query(
                query_embeddings=emb, n_results=top_k,
                where=w,
                include=["documents", "metadatas", "distances"])
        except Exception as e:
            print("[vector] 检索失败:", e)
            return None
        out = []
        ids = res.get("ids") or [[]]
        docs = res.get("documents") or [[]]
        metas = res.get("metadatas") or [[]]
        dists = res.get("distances") or [[]]
        for i in range(len(ids[0])):
            m = dict(metas[0][i] or {})
            m.setdefault("layer", "")
            if exclude_candidate and m.get("layer") == "project_cand" \
                    and (m.get("status") or "") == "candidate":
                continue
            out.append({
                "id": ids[0][i],
                "layer": m.get("layer", ""),
                "pet": m.get("pet", ""),
                "project": m.get("project", ""),
                "sid": m.get("sid", ""),
                "title": m.get("title", ""),
                "source": m.get("source", ""),
                "date": m.get("date", ""),
                "category": m.get("category", ""),
                "status": m.get("status", ""),
                "text": docs[0][i] or "",
                "snippet": (m.get("snippet") or (docs[0][i] or "")[:120].replace("\n", " ")),
                "score": round(max(0.0, 1.0 - float(dists[0][i])), 4),
            })
        return out

    # ---------- 混合检索（向量 + 关键词双路 RRF + 断档切割） ----------
    # 背景（2026-09-07 用户反馈「检索结果与搜索词毫无关系」）：
    #   bge 语义空间对专名/稀有词（人名、型号、项目名、亲属称谓）召回差；chroma 无阈值机制，
    #   只按 n_results 凑数 → top_k 里堆满「最近的无关」。修复不靠 UI 折叠，而是召回层改造：
    #   ① 关键词路（bigram 词面精确命中）补语义盲区——注意只算 sim>0 的真命中，
    #      零分文档不得参与 RRF（否则给全库每篇注入 ~1/(60+rank) 伪分，噪声排进前几）；
    #   ② RRF(k=60) 双路融合：双路命中 ~0.033 vs 单路凑数 ~0.016，融合分有天然断层；
    #   ③ 最大断档 gap 处切割：断层以上=强命中（展示），以下=弱相关（默认折叠，可找回）。
    # UI 检索（记忆库）走本方法；Agent 注入链路暂仍用 query(exclude_candidate=True)。

    def _kw_snapshot(self):
        """惰性全库关键词快照（bigram 词频 + idf），供关键词路打分复用。

        快照随 chroma 总数变化自动失效重建（count 不一致即重建，避免每次 query 全量拉取）。
        返回 dict {total, ids, docs, metas, doc_vecs, idf} 或 None（不可用/失败→纯向量回退）。
        """
        if not self.available:
            return None
        try:
            cur = self._col.count()
        except Exception:
            cur = -1
        cache = self._kw_cache
        if cache is not None and cur >= 0 and cache.get("total") == cur:
            return cache
        try:
            all_docs = self._col.get(include=["documents", "metadatas"])
        except Exception as e:
            print("[vector] 关键词快照失败（回退纯向量）:", e)
            return None
        ids = all_docs.get("ids") or []
        docs = all_docs.get("documents") or []
        metas = all_docs.get("metadatas") or []
        n = len(docs) or 1
        df = {}
        doc_terms = []
        for d in docs:
            toks = _tokenize(d or "")
            seen = set()
            tf = {}
            for t in toks:
                tf[t] = tf.get(t, 0) + 1
                if t not in seen:
                    seen.add(t)
                    df[t] = df.get(t, 0) + 1
            doc_terms.append(tf)
        idf = {t: math.log((n + 1) / (cnt + 1)) + 1.0 for t, cnt in df.items()}
        doc_vecs = []
        for tf in doc_terms:
            vec = {t: (1.0 + math.log(c)) * idf.get(t, 1.0) for t, c in tf.items()}
            norm = math.sqrt(sum(x * x for x in vec.values())) or 1.0
            doc_vecs.append({t: x / norm for t, x in vec.items()})
        snap = {"total": len(docs), "ids": ids, "docs": docs, "metas": metas,
                "doc_vecs": doc_vecs, "idf": idf}
        self._kw_cache = snap
        return snap

    @staticmethod
    def _kw_rank(snap, text, where=None, exclude_candidate=False):
        """bigram 关键词打分：query 与候选 doc 的 TF-IDF 余弦。
        只返回词面真命中（sim>0）的 [(sim, idx)]，降序——零分文档绝不参与 RRF。
        where 仅支持 layer/pet/project 顶层精确过滤（记忆库 UI scope）；复杂 where 不约束。"""
        idf = snap["idf"]
        qtf = {}
        for t in _tokenize(text):
            qtf[t] = qtf.get(t, 0) + 1
        qv = {t: (1.0 + math.log(c)) * idf.get(t, 1.0) for t, c in qtf.items()}
        qn = math.sqrt(sum(x * x for x in qv.values())) or 1.0
        if qn == 0:
            return []
        qv = {t: x / qn for t, x in qv.items()}
        metas = snap["metas"]
        simple = where and set(where) <= {"layer", "pet", "project"}

        def _ok(m):
            if simple:
                for k in where:
                    if str(m.get(k) or "") != str(where[k]):
                        return False
            if exclude_candidate and m.get("layer") == "project_cand" \
                    and (m.get("status") or "") == "candidate":
                return False
            return True

        idxs = [i for i, m in enumerate(metas) if _ok(m)]
        scored = []
        doc_vecs = snap["doc_vecs"]
        for i in idxs:
            dv = doc_vecs[i]
            if not dv:
                continue
            s = sum(x * dv.get(t, 0.0) for t, x in qv.items())
            if s > 1e-9:
                scored.append((s, i))
        scored.sort(key=lambda p: p[0], reverse=True)
        return scored

    @staticmethod
    def _rrf_gap(order, min_gap=0.005):
        """在 RRF 融合序（按分降序的 [(idx, score)]）上找最大断档。
        返回 (cut, gap)；cut=None 表示无显著断层（分数连续，不强切，避免误杀）。"""
        if len(order) < 2:
            return None, 0.0
        bg, bpos = 0.0, 1
        for i in range(1, len(order)):
            g = order[i - 1][1] - order[i][1]
            if g > bg:
                bg, bpos = g, i
        if bg >= min_gap:
            return bpos, bg
        return None, bg

    def _hybrid_row(self, snap, idx, score, rrf, hit):
        """按 chroma 全量索引位置构造行（与 query() 返回结构同构 + rrf/hit）。"""
        m = dict(snap["metas"][idx] or {})
        m.setdefault("layer", "")
        text = snap["docs"][idx] or ""
        return {
            "id": snap["ids"][idx],
            "layer": m.get("layer", ""),
            "pet": m.get("pet", ""),
            "project": m.get("project", ""),
            "sid": m.get("sid", ""),
            "title": m.get("title", ""),
            "source": m.get("source", ""),
            "date": m.get("date", ""),
            "category": m.get("category", ""),
            "status": m.get("status", ""),
            "text": text,
            "snippet": (m.get("snippet") or text[:120].replace("\n", " ")),
            "score": score,
            "rrf": round(float(rrf), 4),
            "hit": hit,
        }

    def hybrid_query(self, text, top_k=None, where=None, exclude_candidate=False,
                     weak_cap=30, min_gap=0.005):
        """双路混合检索（记忆库 UI 用）。

        - 向量路：query(top_k=30)，补语义盲区之外的常规召回
        - 关键词路：_kw_rank（仅词面真命中），补专名/稀有词精确召回
        - RRF(k=60) 融合 → 最大断档切割：strong = 断层以上；weak = 以下（默认折叠）
        - 无显著断层时：头部融合分 ≥ 0.02（≈双路命中级别）才计入 strong，否则 no_strong=True

        返回 dict：{rows, strong, weak, gap, top_k, mode(hybrid|vector), no_strong}
        行结构与 query() 同构，额外带 rrf（融合分）与 hit（both|vec|kw，来源路）。
        """
        if not self.available:
            return None
        top_k = top_k or self.top_k
        vec = self.query(text, top_k=30, where=where, exclude_candidate=exclude_candidate) or []
        snap = self._kw_snapshot()
        if not snap:
            # 关键词路不可用（快照失败）→ 纯向量回退，行为同旧版
            rows = vec[:top_k]
            return {"rows": rows, "strong": rows, "weak": [], "gap": None,
                    "top_k": top_k, "mode": "vector", "no_strong": not rows}
        kw = self._kw_rank(snap, text, where=where, exclude_candidate=exclude_candidate)
        kw30 = kw[:30]
        kw_set = {i for _s, i in kw30}
        ids2idx = {cid: i for i, cid in enumerate(snap["ids"])}
        vec_by_idx = {}
        for r in vec:
            idx = ids2idx.get(r.get("id"))
            if idx is not None:
                vec_by_idx[idx] = r
        K = 60
        fused = {}
        for rank, idx in enumerate(vec_by_idx):  # vec 已按 score 降序，插入序即排名
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (K + rank + 1)
        for rank, (_s, idx) in enumerate(kw30):
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (K + rank + 1)
        order = sorted(fused.items(), key=lambda p: p[1], reverse=True)
        cut, gap = self._rrf_gap(order, min_gap=min_gap)
        if cut is not None:
            strong_ord, weak_ord = order[:cut], order[cut:]
        else:
            strong_ord = [it for it in order if it[1] >= 0.02][:top_k]
            weak_ord = [it for it in order if it[1] < 0.02]

        def _rows(ord_list):
            out = []
            for idx, rr in ord_list:
                r = vec_by_idx.get(idx)
                if r is not None:
                    out.append(self._hybrid_row(
                        snap, idx, r.get("score") or 0.0, rr,
                        "both" if idx in kw_set else "vec"))
                else:
                    ks = next((s for s, i in kw30 if i == idx), 0.0)
                    out.append(self._hybrid_row(
                        snap, idx, round(max(0.0, min(1.0, ks)), 4), rr, "kw"))
            return out

        strong = _rows(strong_ord)
        weak = _rows(weak_ord)

        # 召回按 RRF 融合分排序（兼顾双路召回），但 row UI 渲染暴露的是 chroma 余弦相似度。
        # RRF 分与 chroma score 没有单调关系 —— 当关键词路把低 chroma（~0.16）文档拽到高
        # RRF 位时，肉眼看就是「0.32 → 0.16 → 0.31」的乱序，强/弱命中都中招。
        # 改为「组内按 chroma score 倒序展示」：召回逻辑不动（仍 RRF + 断档切割），
        # 只调换 strong/weak 各自组内 row 顺序，UI 视觉分数降序。rrf/hit 字段保留供将来切换。
        def _by_score(rs):
            return sorted(rs, key=lambda r: (r.get("score") or 0.0), reverse=True)
        strong = _by_score(strong)
        weak = _by_score(weak)

        rows = (strong + weak)[:top_k + weak_cap]
        return {"rows": rows, "strong": strong, "weak": weak, "gap": gap,
                "top_k": top_k, "mode": "hybrid",
                "no_strong": not strong and bool(weak)}

    @staticmethod
    def _norm_where(where):
        """多键 where dict → chroma 合法形式（1.5 不支持多键 dict，须 $and）。
        空值键自动剔除；单键原样返回；空 dict 返回 None。"""
        if not where:
            return None
        items = [(k, v) for k, v in where.items() if v not in (None, "")]
        if not items:
            return None
        if len(items) == 1:
            return {items[0][0]: items[0][1]}
        return {"$and": [{k: v} for k, v in items]}

    def count(self, layer=None, pet=None, project=None):
        """按层/宠物/项目计数（chroma 1.5 无 count(where)，走 get+ids 长度）。"""
        if not self.available:
            return 0
        where = self._norm_where({
            "layer": layer or "",
            "pet": pet or "",
            "project": project or "",
        })
        try:
            if where:
                # chroma 1.5 怪癖：include=[] 且不带 limit 时返回空；须显式给大 limit
                got = self._col.get(where=where, include=[], limit=100000)
                return len(got.get("ids") or [])
            return self._col.count()
        except Exception:
            return 0

    def total(self):
        """全库向量总数（首次构建判定：0 = 从未建过索引）。"""
        if not self.available:
            return 0
        try:
            return self._col.count()
        except Exception:
            return 0

    def stats(self):
        """各层计数（供 UI/诊断）。"""
        if not self.available:
            return {"available": False}
        st = {"available": True, "layers": {}}
        for layer in _LAYERS:
            st["layers"][layer] = self.count(layer=layer)
        return st

    # ---------- 注入文本（与 retriever.Retriever.retrieve_context 同签名，可替换）----------
    def retrieve_context(self, query_text, top_k=None, max_chars=1500, hit_cb=None, where=None,
                         exclude_candidate=False):
        """返回可直接注入 system prompt 的【相关记忆】文本块；不可用/无结果返回 ""。
        where 传 build_scope_where() 产物可实现「按宠物/项目语境隔离」检索。"""
        results = self.query(query_text, top_k=top_k, where=where,
                             exclude_candidate=exclude_candidate)
        if results is None:
            return ""
        if hit_cb is not None:
            try:
                hit_cb(results)
            except Exception:
                pass
        if not results:
            return ""
        lines = []
        used = 0
        for r in results:
            attr = "- 来源《%s》" % (r["source"] or r["title"] or r["id"])
            if r.get("date"):
                attr += " · %s" % r["date"]
            if r.get("layer"):
                attr += " #" + LAYER_LABEL.get(r["layer"], r["layer"])
                if r.get("pet"):
                    attr += "/" + r["pet"]
                elif r.get("project"):
                    attr += "/" + r["project"]
            text = re.sub(r"\s+", " ", r["text"]).strip()
            if len(text) > 280:
                text = text[:280] + "…"
            block = attr + "\n  " + text
            if used + len(block) > max_chars and lines:
                break
            lines.append(block)
            used += len(block)
        if not lines:
            return ""
        return "【相关记忆（仅供参考，可能不完全准确）】\n" + "\n".join(lines)


def make_vector(rag_cfg=None):
    """构造器：依赖缺失时返回 None（调用方回落 TF-IDF）。"""
    try:
        v = MemoryVector(rag_cfg)
        return v if v.available else None
    except Exception as e:
        print("[vector] 不可用:", e)
        return None


# =====================================================================
# CLI：python -m memory_retrieval.vector index|query|status
# =====================================================================
def main():
    import argparse
    from config import get_rag_config
    ap = argparse.ArgumentParser(description="记忆向量库（chromadb + onnx bge-small-zh）")
    sub = ap.add_subparsers(dest="cmd")
    pi = sub.add_parser("index", help="构建/增量刷新索引")
    pi.add_argument("--force", action="store_true")
    pq = sub.add_parser("query", help="语义检索")
    pq.add_argument("text")
    pq.add_argument("--topk", type=int, default=5)
    pq.add_argument("--layer", default=None)
    pq.add_argument("--pet", default=None)
    pq.add_argument("--project", default=None)
    ps = sub.add_parser("status", help="各层计数")
    args = ap.parse_args()

    v = MemoryVector(get_rag_config())
    if not v.available:
        print("[vector] 不可用：检查 chromadb/onnxruntime 安装与模型文件（%s）" % v.model_dir)
        return 1

    if args.cmd == "index":
        t0 = time.time()
        v.ensure_indexed(force=args.force)
        print("索引完成，耗时 %.1fs" % (time.time() - t0))
        print(json.dumps(v.stats(), ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "query":
        v.ensure_indexed()
        where = {}
        if args.layer:
            where["layer"] = args.layer
        if args.pet:
            where["pet"] = args.pet
        if args.project:
            where["project"] = args.project
        res = v.query(args.text, top_k=args.topk, where=where or None)
        if res is None:
            print("检索不可用")
            return 1
        print("查询: %s%s" % (args.text, ("  过滤=" + str(where)) if where else ""))
        for i, r in enumerate(res, 1):
            print("\n[%d] %s | %s | score=%.3f"
                  % (i, LAYER_LABEL.get(r["layer"], r["layer"]),
                     r.get("pet") or r.get("project") or r.get("source") or "", r["score"]))
            print("    " + (r["snippet"] or ""))
        return 0
    if args.cmd == "status":
        print(json.dumps(v.stats(), ensure_ascii=False, indent=1))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
