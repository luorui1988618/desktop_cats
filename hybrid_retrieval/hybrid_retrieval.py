#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
混合检索原型（阶段 1）：Ontology 结构化过滤 + 向量 RAG + RRF 融合
================================================================
本地运行、零外部依赖（仅需 numpy / pyyaml）。语义层默认使用纯本地
TF-IDF 哈希嵌入；若网络可用，可用 --embedder fastembed 切换到神经模型。

设计对齐：/Users/luorui/Documents/AI-怂咪/20-Areas/AI/记忆系统/ 的设计
- 单一事实源：Markdown 文件（frontmatter = Ontology 层）
- 派生只读索引：向量嵌入（RAG 层）
- 查询时路由 + 融合：RRF 重排，结果带回 [日期·来源] 归因

用法：
  python hybrid_retrieval.py demo
  python hybrid_retrieval.py query "记忆系统怎么分层" --filter "tags:记忆系统" --topk 5
  python hybrid_retrieval.py query "项目中心入口怎么放" --topk 5
"""
import os
import re
import sys
import math
import glob
import argparse
from collections import defaultdict, Counter

import numpy as np
import yaml

# --------------------------------------------------------------------------
# 语料根（默认索引你的真实文档；可经 --corpus 覆盖，可多次传入）
# --------------------------------------------------------------------------
DEFAULT_CORPUS = [
    "/Users/luorui/Documents/AI-怂咪/20-Areas/AI/记忆系统",
    "/Users/luorui/Documents/AI-怂咪/20-Areas/桌面宠物/MVP功能说明",
]


# --------------------------------------------------------------------------
# 嵌入层（可插拔）
# --------------------------------------------------------------------------
class TfidfHashEmbedder:
    """纯本地 TF-IDF 哈希嵌入：字符 n-gram + ASCII 词，L2 归一化。
    零下载、可在中文语料上给出可用的语义/词面相似度。"""
    def __init__(self, dim=4096, ngram=(1, 2)):
        self.dim = dim
        self.ngram = ngram
        self.idf = {}
        self._fit = False

    def _grams(self, text):
        text = re.sub(r"\s+", "", text)
        grams = set()
        for n in self.ngram:
            for i in range(len(text) - n + 1):
                grams.add(text[i:i + n])
        for w in re.findall(r"[A-Za-z0-9_]+", text):
            grams.add(w.lower())
        return grams

    def fit(self, texts):
        df = defaultdict(int)
        for t in texts:
            for g in self._grams(t):
                df[g] += 1
        n = max(1, len(texts))
        self.idf = {g: math.log((n + 1) / (c + 1)) + 1.0 for g, c in df.items()}
        self._fit = True

    def embed(self, text):
        vec = np.zeros(self.dim, dtype=np.float32)
        grams = self._grams(text)
        if not grams:
            return vec
        cnt = Counter(grams)
        for g, f in cnt.items():
            h = abs(hash(g)) % self.dim
            w = (self.idf.get(g, 1.0) * (1.0 + math.log(f))) if self._fit else 1.0
            vec[h] += w
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec = vec / norm
        return vec


class FastEmbedEmbedder:
    """网络可用时的神经嵌入（多语言）。一行切换即可升级语义层。"""
    def __init__(self, model_name="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"):
        from fastembed import TextEmbedding
        self.m = TextEmbedding(model_name=model_name,
                               cache_dir="/Users/luorui/.workbuddy/binaries/python/envs/.fastembed_cache")

    def fit(self, texts):
        pass

    def embed(self, text):
        v = list(self.m.embed([text]))[0]
        return np.asarray(v, dtype=np.float32)


def make_embedder(kind):
    if kind == "fastembed":
        return FastEmbedEmbedder()
    return TfidfHashEmbedder()


# --------------------------------------------------------------------------
# 语料加载 + 分块
# --------------------------------------------------------------------------
def parse_frontmatter(text):
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
    if not m:
        return {}, text
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except Exception:
        meta = {}
    return meta, text[m.end():]


def split_chunks(body, max_chars=700, overlap=140):
    lines = body.split("\n")
    chunks, cur, cur_len = [], [], 0
    for ln in lines:
        if ln.startswith("##") and cur and cur_len > 200:
            chunks.append("\n".join(cur)); cur, cur_len = [], 0
        cur.append(ln); cur_len += len(ln)
        if cur_len > max_chars:
            chunks.append("\n".join(cur)); cur, cur_len = [], 0
    if cur:
        chunks.append("\n".join(cur))
    return [c.strip() for c in chunks if len(c.strip()) > 40]


def load_corpus(roots):
    chunks = []
    for root in roots:
        root = os.path.expanduser(root)
        if not os.path.isdir(root):
            continue
        for fp in sorted(glob.glob(os.path.join(root, "**", "*.md"), recursive=True)):
            with open(fp, "r", encoding="utf-8") as f:
                raw = f.read()
            meta, body = parse_frontmatter(raw)
            rel = os.path.relpath(fp, os.path.commonpath(roots)) if len(roots) > 1 else fp
            for ch in split_chunks(body):
                chunks.append({
                    "idx": len(chunks),
                    "source": rel,
                    "title": str(meta.get("title", os.path.basename(fp))),
                    "tags": meta.get("tags") or [],
                    "date": str(meta.get("date created", "")),
                    "text": ch,
                    "snippet": ch[:120].replace("\n", " "),
                })
    return chunks


# --------------------------------------------------------------------------
# 结构化过滤（Ontology 层）
# --------------------------------------------------------------------------
def structured_filter(meta, query_filter):
    if not query_filter:
        return True
    for clause in query_filter.split(";"):
        clause = clause.strip()
        if not clause:
            continue
        if ":" in clause:
            key, val = clause.split(":", 1)
            key, val = key.strip().lower(), val.strip()
            if key == "tags":
                tags = [str(t) for t in (meta.get("tags") or [])]
                if not any(val.lower() in t.lower() for t in tags):
                    return False
            elif key == "title":
                if val.lower() not in str(meta.get("title", "")).lower():
                    return False
            elif key == "after":
                if str(meta.get("date created", "")) < val:
                    return False
            elif key == "before":
                if str(meta.get("date created", "")) > val:
                    return False
        else:
            if clause.lower() not in str(meta.get("title", "")).lower():
                return False
    return True


# --------------------------------------------------------------------------
# 检索 + RRF 融合
# --------------------------------------------------------------------------
def cosine(a, b):
    return float(np.dot(a, b))


def retrieve(chunks, qvec, qfilter, top_k, k=60):
    # Ontology 候选集（结构化过滤）→ 按日期倒序作为精确序
    has_filter = bool(qfilter and qfilter.strip())
    struct = [c for c in chunks if structured_filter(c, qfilter)]
    onto_order = sorted(struct, key=lambda c: c["date"], reverse=True)
    onto_only = onto_order if has_filter else []

    # 语义序（RAG 层，对全量语料做余弦召回）
    scored = sorted(chunks, key=lambda c: cosine(qvec, c["vec"]), reverse=True)
    sem_order = scored

    # 仅当存在过滤条件时，Ontology 层才参与融合（否则退化为按日期，会稀释语义）
    lists = [sem_order]
    if has_filter:
        lists.append(onto_order)

    scores = {}
    for lst in lists:
        for rank, item in enumerate(lst):
            scores[item["idx"]] = scores.get(item["idx"], 0.0) + 1.0 / (k + rank + 1)

    fused = sorted(scores.keys(), key=lambda i: scores[i], reverse=True)
    by_idx = {c["idx"]: c for c in chunks}
    sem_rank = {c["idx"]: r for r, c in enumerate(sem_order)}
    onto_set = {c["idx"] for c in onto_order}

    results = []
    for i in fused[:top_k]:
        c = by_idx[i]
        results.append({
            "source": c["source"], "title": c["title"], "tags": c["tags"],
            "date": c["date"], "snippet": c["snippet"],
            "fused": scores[i],
            "sem_rank": sem_rank.get(i, None),
            "in_ontology": i in onto_set,
        })
    return results, onto_only, sem_order


def print_results(label, results):
    print(f"\n=== {label}（{len(results)} 条）===")
    for r in results:
        tag = "·归属命中" if r["in_ontology"] else ""
        print(f"  · [{r['source']}]  {r['title']}")
        print(f"    日期 {r['date'] or '—'} | 语义序 {r['sem_rank']+1 if r['sem_rank'] is not None else '—'}{tag}")
        print(f"    摘要: {r['snippet']}...")


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="混合检索原型：Ontology + RAG + RRF")
    sub = ap.add_subparsers(dest="cmd")
    q = sub.add_parser("query", help="单条查询")
    q.add_argument("text")
    q.add_argument("--filter", default="", help="结构化过滤，如 tags:记忆系统;after:2026-09-01")
    q.add_argument("--topk", type=int, default=5)
    q.add_argument("--corpus", action="append", default=DEFAULT_CORPUS)
    q.add_argument("--embedder", default="tfidf", choices=["tfidf", "fastembed"])
    sub.add_parser("demo", help="运行预设对比演示").add_argument("--embedder", default="tfidf", choices=["tfidf", "fastembed"])
    args = ap.parse_args()

    embedder = make_embedder(getattr(args, "embedder", "tfidf"))
    print(f"[索引] 加载语料：{args.corpus if hasattr(args,'corpus') else DEFAULT_CORPUS}")
    chunks = load_corpus(getattr(args, "corpus", DEFAULT_CORPUS))
    print(f"[索引] 共 {len(chunks)} 个分块（来源 Markdown 文件）")

    # 为 chunks 补 meta 兼容字段并嵌入
    for c in chunks:
        c["meta"] = {"tags": c["tags"], "title": c["title"], "date created": c["date"]}
    embedder.fit([c["text"] for c in chunks])
    for c in chunks:
        c["vec"] = embedder.embed(c["text"])
    print(f"[索引] 嵌入完成（{embedder.__class__.__name__}）\n")

    if args.cmd == "query":
        qvec = embedder.embed(args.text)
        res, _, _ = retrieve(chunks, qvec, args.filter, args.topk)
        print(f"\n查询: {args.text}" + (f"  过滤: {args.filter}" if args.filter else ""))
        print_results("混合检索（RAG 语义 + Ontology 过滤 + RRF）", res)
        return

    # demo：对比 ontology-only / rag-only / hybrid
    demos = [
        ("记忆系统的权威方案有哪些？", "tags:记忆系统"),
        ("项目中心入口应该怎么放？", ""),
        ("Graph 多跳关系检索适合什么场景？", ""),
    ]
    for text, flt in demos:
        qvec = embedder.embed(text)
        res, onto_only, sem_order = retrieve(chunks, qvec, flt, 5)
        print(f"\n########## 查询: {text}" + (f"  [过滤 {flt}]" if flt else "") + " ##########")
        # ontology-only（按来源去重展示）
        print("--- Ontology 结构化过滤（按标签/日期精确召回）---")
        if onto_only:
            seen, shown = set(), 0
            for c in onto_only:
                if c["source"] in seen:
                    continue
                seen.add(c["source"]); shown += 1
                print(f"  · [{c['source']}] {c['title']}  (日期 {c['date'] or '—'})")
                if shown >= 5:
                    break
        else:
            print("  （未提供过滤条件，Ontology 层不参与，跳过）")
        # rag-only
        print("--- RAG 向量语义召回（全量语料）---")
        for c in sem_order[:5]:
            print(f"  · [{c['source']}] {c['title']}  摘要: {c['snippet'][:60]}...")
        # hybrid
        print_results("混合（RRF 融合）", res)


if __name__ == "__main__":
    main()
