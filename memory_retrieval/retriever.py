# memory_retrieval/retriever.py
# 混合检索（Hybrid Retrieval）核心模块 —— 纯标准库实现，零第三方依赖，
# 可在 desktop_cats 的 app venv (Python 3.11) 直接 import，无需联网下载模型。
#
# 设计对齐 V11 记忆系统设计方案：
#   - Ontology 层：frontmatter(title/date/tags) 即结构化 schema，做精确过滤（零额外成本）。
#   - RAG 层：中文 TF-IDF（CJK 二元 + 拉丁词）做语义召回，架构预留 fastembed 神经嵌入切换点。
#   - 融合：RRF(Reciprocal Rank Fusion, k=60) 多列表融合；当前为 [语义] (+可选 [结构化序])，
#           后续可低成本并入 Graph 层。
#   - 单一事实源：只读取 Markdown 真源；索引为派生只读缓存，永不反向改写。
#   - 归因：每条结果带回 source/date/tags，供上层拼 [日期·来源] 式注入。

import os
import re
import json
import math
import pickle
import hashlib
from datetime import datetime

# 索引缓存版本：检索代码逻辑变更时自增，使旧缓存自动失效（避免「改了代码却还在用旧 pickle」）
RAG_INDEX_VERSION = 6

CJK_RE = re.compile(r"[\u3400-\u9fff\uF900-\uFAFF\u3000-\u303F]")
LATIN_RE = re.compile(r"[a-zA-Z0-9_]+")
FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def _tokenize(text):
    """轻量分词：拉丁词直接取；CJK 取字符二元，无需 jieba。

    刻意不取 CJK 一元：中文单字（「的」「是」「功」「怎」）几乎出现在所有文档中，
    IDF 极低却数量庞大，会在余弦里稀释掉「记账」「落库」这类真正有区分度的词，
    导致检索退化成「按常见字排序」。仅当整段只有一个字时才保留该单字做保底。
    """
    tokens = []
    for m in LATIN_RE.findall(text):
        if len(m) >= 2:
            tokens.append(m.lower())
    # 按 CJK / 非 CJK 分段，每段内做二元
    for seg in re.split(r"([\u3000-\u9fff\uf900-\ufaff]+)", text):
        if not seg:
            continue
        if CJK_RE.search(seg):
            chars = list(seg)
            if len(chars) == 1:
                tokens.append(chars[0])
                continue
            for i in range(len(chars) - 1):
                tokens.append(chars[i] + chars[i + 1])  # 仅二元
    return tokens


def _parse_frontmatter(raw):
    """极简 frontmatter 解析，仅支持 key: value / key: [a, b] / key: "x" 形式。"""
    fm = {"title": "", "date": "", "tags": [], "source": ""}
    m = FRONTMATTER_RE.match(raw)
    if not m:
        return fm, raw
    body = raw[m.end():]
    block = m.group(1)
    for line in block.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip().lower()
        v = v.strip()
        if k in ("title", "date", "source"):
            fm[k] = v.strip("\"'")
        elif k == "tags":
            if v.startswith("[") and v.endswith("]"):
                inner = v[1:-1]
                fm["tags"] = [t.strip().strip("\"'") for t in inner.split(",") if t.strip()]
            else:
                fm["tags"] = [v] if v else []
    # title 缺省回退：首行 # 标题
    if not fm["title"]:
        for line in body.splitlines():
            if line.startswith("# "):
                fm["title"] = line[2:].strip()
                break
    return fm, body


def _doc_to_markdown(doc):
    """把虚拟文档 dict 合成带 frontmatter 的 Markdown，复用同一套切分/索引逻辑。

    无 pyyaml 依赖，故手写 frontmatter；tag 用 [a, b] 形式，与 _parse_frontmatter 兼容。
    """
    lines = ["---"]
    title = str(doc.get("title") or doc.get("source") or "").replace("\n", " ")
    lines.append("title: %s" % title)
    if doc.get("date"):
        lines.append("date: %s" % doc["date"])
    tags = doc.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    tags = [str(t) for t in tags]
    if tags:
        lines.append("tags: [%s]" % ", ".join(tags))
    lines.append("---")
    lines.append("")
    lines.append(str(doc.get("text") or ""))
    return "\n".join(lines)


def _messages_to_text(msgs):
    """会话消息 → 检索用正文。按 4 条（约两轮）分段，便于后续按段切块。"""
    parts = []
    buf = []
    for m in msgs:
        if not isinstance(m, dict):
            continue
        role = "用户" if m.get("role") == "user" else "助手"
        content = m.get("content") or ""
        if isinstance(content, list):
            # 多模态 content（含图片块）只取文本片段
            content = " ".join(
                str(c.get("text", "")) for c in content if isinstance(c, dict) and c.get("type") == "text"
            )
        content = str(content).strip()
        if not content:
            continue
        buf.append("%s：%s" % (role, content))
        if len(buf) >= 4:
            parts.append("\n\n".join(buf))
            buf = []
    if buf:
        parts.append("\n\n".join(buf))
    return "\n\n".join(parts)


def session_docs(sessions_dir, current_session_id=None, cross_session=True,
                 exclude_recent=20, max_sessions=50, pet_name=""):
    """把某宠物的会话目录（assets/<宠物>/sessions）转成可索引的虚拟文档列表。

    cross_session=False 时只索引当前会话；exclude_recent 只在当前会话上生效——
    当前会话尾部已进入对话上下文，重复索引等于把同样内容塞两遍，还会挤占注入预算。
    """
    if not sessions_dir or not os.path.isdir(sessions_dir):
        return []
    index_path = os.path.join(sessions_dir, "index.json")
    metas = []
    if os.path.exists(index_path):
        try:
            with open(index_path, "r", encoding="utf-8") as f:
                metas = json.load(f).get("sessions", []) or []
        except Exception:
            metas = []
    if not metas:
        # index.json 缺失时退回扫目录
        try:
            for fn in sorted(os.listdir(sessions_dir)):
                if fn.endswith(".json") and fn != "index.json":
                    metas.append({"id": fn[:-5]})
        except OSError:
            return []
    metas = sorted(metas, key=lambda s: s.get("updated_at") or "", reverse=True)
    if max_sessions and max_sessions > 0:
        metas = metas[:max_sessions]
    docs = []
    for meta in metas:
        sid = meta.get("id")
        if not sid:
            continue
        if not cross_session and sid != current_session_id:
            continue
        path = os.path.join(sessions_dir, "%s.json" % sid)
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        msgs = data.get("messages") or []
        if sid == current_session_id and exclude_recent and exclude_recent > 0:
            msgs = msgs[:-exclude_recent] if len(msgs) > exclude_recent else []
        if not msgs:
            continue
        docs.append({
            "source": "聊天记录/%s/%s" % (pet_name or "宠物", meta.get("title") or sid[:8]),
            "title": meta.get("title") or "会话 %s" % sid[:8],
            "date": (data.get("updated_at") or data.get("created_at") or "")[:10],
            "tags": ["聊天记录"] + ([pet_name] if pet_name else []),
            "text": _messages_to_text(msgs),
        })
    return docs


class Retriever:
    def __init__(self, corpus_dirs=None, top_k=5, embedder="tfidf", cache_dir=None,
                 docs=None, cache_key="default"):
        """corpus_dirs: Markdown 语料目录（项目/Obsidian/技能库）。
        docs: 外部注入的虚拟文档（如聊天会话），元素为
              {"source","title","date","tags","text"}，与 corpus_dirs 并列参与索引。
        cache_key: 多作用域共用同一 cache_dir 时用于隔离缓存文件（chat/skill/project 各自一份）。
        """
        self.corpus_dirs = [os.path.expanduser(d) for d in (corpus_dirs or [])]
        self.docs = list(docs or [])
        self.cache_key = cache_key or "default"
        self.top_k = top_k
        self.embedder = embedder
        self.cache_dir = cache_dir or os.path.join(os.path.dirname(__file__), ".cache")
        self._chunks = None
        self._idf = None
        self._built_signature = None

    # ---------- 索引构建 ----------
    def _signature(self):
        """语料签名：用于判断缓存是否失效（文档 mtime/size 变化、注入文档内容变化、
        或检索代码版本变更即失效）。"""
        h = hashlib.sha256()
        h.update(f"v{RAG_INDEX_VERSION}".encode("utf-8"))
        h.update(f"key={self.cache_key}".encode("utf-8"))
        for d in self.corpus_dirs:
            if not os.path.isdir(d):
                continue
            for root, _, files in os.walk(d):
                for fn in sorted(files):
                    if not fn.lower().endswith(".md"):
                        continue
                    p = os.path.join(root, fn)
                    try:
                        st = os.stat(p)
                        h.update(f"{p}:{st.st_size}:{int(st.st_mtime)}".encode("utf-8"))
                    except OSError:
                        pass
        h.update(f"topk={self.top_k}".encode("utf-8"))
        # 注入文档（会话语料等）——没有 mtime 可依，直接对内容摘要
        for doc in self.docs:
            h.update(str(doc.get("source", "")).encode("utf-8"))
            h.update(str(doc.get("text", "")).encode("utf-8"))
        h.update(f"docs={len(self.docs)}".encode("utf-8"))
        return h.hexdigest()

    def _cache_file(self):
        return os.path.join(self.cache_dir, f"index_{self.cache_key}.pkl")

    def _load_cache(self):
        sig = self._signature()
        if not sig:
            return False
        cache_file = self._cache_file()
        if not os.path.exists(cache_file):
            return False
        try:
            with open(cache_file, "rb") as f:
                data = pickle.load(f)
            if data.get("signature") != sig:
                return False
            self._chunks = data["chunks"]
            self._idf = data["idf"]
            self._built_signature = sig
            return True
        except Exception:
            return False

    def _save_cache(self):
        os.makedirs(self.cache_dir, exist_ok=True)
        sig = self._signature()
        cache_file = self._cache_file()
        try:
            with open(cache_file, "wb") as f:
                pickle.dump({"signature": sig, "chunks": self._chunks, "idf": self._idf}, f)
            self._built_signature = sig
        except Exception as e:
            print(f"[RAG] 索引缓存写入失败（不影响功能）: {e}")

    def _split_chunks(self, raw, rel_path):
        fm, body = _parse_frontmatter(raw)
        # 剥离 Setext 标题下划线 / 水平分隔线（纯 = 或 - 重复行），避免污染块标题与正文
        body = re.sub(r"(?m)^[=\-]{3,}\s*$", "", body)
        # 按 markdown 标题切分（# 到 ####），无标题段归为「概述」
        segments = re.split(r"(?m)^(#{1,4})\s+(.+)$", body)
        chunks = []
        parts = []
        if len(segments) > 1:
            pre = segments[0]
            if pre.strip():
                parts.append(("概述", pre))
            idx = 1
            while idx < len(segments):
                title = segments[idx + 1]
                text = segments[idx + 2] if idx + 2 < len(segments) else ""
                parts.append((title.strip(), text))
                idx += 3
        else:
            parts.append(("概述", body))
        for title, text in parts:
            text = text.strip()
            if not text:
                continue
            # 每块最多 ~800 字符，过长按段落再切
            paras = [p for p in text.split("\n\n") if p.strip()]
            buf_text = ""
            for p in paras:
                if buf_text and len(buf_text) + len(p) > 800:
                    chunks.append(self._make_chunk(fm, title, buf_text, rel_path))
                    buf_text = p
                else:
                    buf_text = (buf_text + "\n\n" + p).strip() if buf_text else p
            if buf_text:
                chunks.append(self._make_chunk(fm, title, buf_text, rel_path))
        return chunks

    def _make_chunk(self, fm, heading, text, rel_path):
        # 索引文本 = 标题×2 + 小标题 + 文件名 + 正文。
        # 标题/文件名重复加权：像「记账」这类只出现在标题与文件名里的词才能被召回。
        # 展示仍用原始 text，索引文本只用于向量化，不参与归因展示。
        title = fm.get("title") or heading or ""
        fname = os.path.basename(rel_path or "")
        index_text = " ".join([str(title), str(title), str(heading or ""), fname, text or ""])
        return {
            "source": rel_path,
            "title": title,
            "heading": heading,
            "date": fm.get("date") or "",
            "tags": fm.get("tags") or [],
            "text": text,
            "index_text": index_text,
            "snippet": text[:120].replace("\n", " "),
            "terms": None,  # 延迟到 build 时填 TF 词频
        }

    def _build_tfidf(self, chunks):
        # 先统计 df
        df = {}
        for c in chunks:
            toks = _tokenize(c.get("index_text") or c["text"])
            c["terms"] = {}
            seen = set()
            for t in toks:
                c["terms"][t] = c["terms"].get(t, 0) + 1
                if t not in seen:
                    seen.add(t)
                    df[t] = df.get(t, 0) + 1
        n = len(chunks) or 1
        idf = {t: math.log((n + 1) / (cnt + 1)) + 1.0 for t, cnt in df.items()}
        # 转 tf-idf 向量并归一化
        for c in chunks:
            vec = {}
            for t, tf in c["terms"].items():
                vec[t] = (1.0 + math.log(tf)) * idf.get(t, 1.0)
            norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
            c["vec"] = {t: v / norm for t, v in vec.items()}
        return idf

    def build(self, force=False):
        if self._chunks is not None and not force:
            return
        if not force and self._load_cache():
            return
        chunks = []
        for d in self.corpus_dirs:
            if not os.path.isdir(d):
                print(f"[RAG] 语料目录不存在，跳过: {d}")
                continue
            for root, _, files in os.walk(d):
                for fn in files:
                    if not fn.lower().endswith(".md"):
                        continue
                    p = os.path.join(root, fn)
                    try:
                        with open(p, "r", encoding="utf-8") as f:
                            raw = f.read()
                    except Exception as e:
                        print(f"[RAG] 读取失败 {p}: {e}")
                        continue
                    rel = os.path.relpath(p, os.path.commonpath(self.corpus_dirs)) if len(self.corpus_dirs) > 1 else os.path.basename(p)
                    chunks.extend(self._split_chunks(raw, rel))
        # 注入文档（会话语料等非 Markdown 来源）：合成带 frontmatter 的 md 后走同一套切分
        for doc in self.docs:
            try:
                chunks.extend(self._split_chunks(_doc_to_markdown(doc), str(doc.get("source") or "注入文档")))
            except Exception as e:
                print(f"[RAG] 注入文档索引失败，跳过 {doc.get('source')}: {e}")
        self._chunks = chunks
        # 全局唯一 cid（跨文件累加），作为融合/去重的稳定 join 键，避免按文件内枚举导致的碰撞
        for i, c in enumerate(self._chunks):
            c["cid"] = i
        self._idf = self._build_tfidf(chunks)
        self._save_cache()

    # ---------- 检索 ----------
    def _embed_query(self, text):
        toks = _tokenize(text)
        tf = {}
        for t in toks:
            tf[t] = tf.get(t, 0) + 1
        vec = {}
        for t, cnt in tf.items():
            idf = self._idf.get(t, 1.0)
            vec[t] = (1.0 + math.log(cnt)) * idf
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {t: v / norm for t, v in vec.items()}

    @staticmethod
    def _cosine(a, b):
        # 小词典点积
        if not a or not b:
            return 0.0
        if len(a) > len(b):
            a, b = b, a
        return sum(v * b.get(t, 0.0) for t, v in a.items())

    @staticmethod
    def _structured_filter(chunk, qfilter):
        if not qfilter:
            return True
        for key, val in qfilter.items():
            val = str(val).lower()
            if key == "tags":
                tags = [str(t).lower() for t in chunk.get("tags", [])]
                if val not in tags:
                    return False
            elif key == "source":
                if val not in str(chunk.get("source", "")).lower():
                    return False
            elif key == "date":
                if val not in str(chunk.get("date", "")):
                    return False
        return True

    def retrieve(self, query, top_k=None, filters=None):
        if self._chunks is None:
            self.build()
        top_k = top_k or self.top_k
        qvec = self._embed_query(query)
        chunks = self._chunks or []

        # 结构化过滤集（Ontology 层）
        struct = [c for c in chunks if self._structured_filter(c, filters)]
        # 过滤条件命中时，候选池收紧到过滤集（精确约束）；否则在全量语料上做语义召回
        if filters and struct:
            candidate_pool = struct
        else:
            candidate_pool = chunks
        # Ontology 层：只有「确实给了过滤条件且命中」时才参与融合。
        # 无过滤时 struct == 全量语料，此时若仍并入 RRF，等于给每块按日期再打一遍分，
        # 会把语义排序稀释成「文件顺序 + 语义」的混合，实测会把语义 top1 挤下去。
        onto_order = sorted(struct, key=lambda c: c.get("date") or "", reverse=True) \
            if (filters and struct) else []

        # 语义序（RAG 层）：仅在候选池内做余弦召回
        sem_order = sorted(candidate_pool, key=lambda c: self._cosine(qvec, c.get("vec", {})), reverse=True)

        # RRF 融合
        scores = {}
        k = 60
        for rank, c in enumerate(sem_order):
            cid = c.get("cid", id(c))
            scores[cid] = scores.get(cid, 0) + 1.0 / (k + rank + 1)
        if onto_order:
            for rank, c in enumerate(onto_order):
                cid = c.get("cid", id(c))
                scores[cid] = scores.get(cid, 0) + 1.0 / (k + rank + 1)

        fused = sorted(scores.keys(), key=lambda cid: scores[cid], reverse=True)
        by_cid = {c.get("cid", id(c)): c for c in chunks}
        results = []
        for cid in fused[:top_k]:
            c = by_cid.get(cid)
            if c and c not in results:
                results.append(c)
            if len(results) >= top_k:
                break
        return results

    def retrieve_context(self, query, top_k=None, filters=None, max_chars=1500,
                         hit_cb=None):
        """返回一个可直接注入 system prompt 的 [相关记忆] 文本块（带来源/日期/标签归因）。

        无结果时返回空字符串，便于上层安全拼接。长度受 max_chars 预算约束，
        避免单次注入过长挤占对话上下文。
        hit_cb：可选回调 hit_cb(results)，在召回完成后触发（记忆任务审计用；
        不传则零开销，不改变默认行为）。
        """
        results = self.retrieve(query, top_k=top_k, filters=filters)
        if hit_cb is not None:
            try:
                hit_cb(results)
            except Exception:
                pass
        if not results:
            return ""
        lines = []
        used = 0
        for c in results:
            attr = f"- 来源《{c['source']}》"
            if c.get("date"):
                attr += f" · {c['date']}"
            if c.get("tags"):
                attr += " #" + " #".join(c["tags"])
            text = re.sub(r"\s+", " ", c["text"]).strip()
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


# ---------------- CLI ----------------
def _default_corpus():
    base = os.path.expanduser("~/Documents/AI-怂咪/20-Areas")
    return [
        os.path.join(base, "AI/记忆系统"),
        os.path.join(base, "桌面宠物/MVP功能说明"),
    ]


def main():
    import argparse
    ap = argparse.ArgumentParser(description="混合检索（纯标准库）")
    sub = ap.add_subparsers(dest="cmd")

    pi = sub.add_parser("index", help="构建/刷新索引")
    pi.add_argument("--corpus", nargs="*", default=None, help="语料目录（默认两个真实目录）")

    pq = sub.add_parser("query", help="检索")
    pq.add_argument("text", help="查询文本")
    pq.add_argument("--corpus", nargs="*", default=None)
    pq.add_argument("--filter", action="append", default=[], help="结构化过滤，格式 key:value，可多次")
    pq.add_argument("--topk", type=int, default=5)
    args = ap.parse_args()

    corpus = args.corpus if args.corpus else _default_corpus()
    r = Retriever(corpus, top_k=getattr(args, "topk", 5) or 5)

    if args.cmd == "index":
        r.top_k = 5
        r.build(force=True)
        print(f"索引完成：{len(r._chunks)} 个分块，来自 {len(corpus)} 个目录")
        return
    if args.cmd == "query":
        flt = {}
        for f in args.filter:
            if ":" in f:
                k, v = f.split(":", 1)
                flt[k.strip()] = v.strip()
        res = r.retrieve(args.text, top_k=args.topk, filters=flt)
        print(f"查询: {args.text}" + (f"  过滤={flt}" if flt else ""))
        for i, c in enumerate(res, 1):
            print(f"\n[{i}] 来源={c['source']} | 标题={c['title']} | 日期={c['date'] or '—'} | 标签={','.join(c['tags']) or '—'}")
            print(f"    {c['snippet']}")
        return
    ap.print_help()


if __name__ == "__main__":
    main()
