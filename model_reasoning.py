# model_reasoning.py
"""推理能力自动探测与模型管理字段回写（展示型，不参与任何逻辑分支）。

设计要点：
- 不引入「手动 is_reasoning 开关」。该字段完全由运行时探测结果驱动，仅用于展示。
- 每个模型累计 20 个回合（一次助手成功响应计 1 回合）；达到第 20 回合时，
  根据该窗口内是否出现过 reasoning_content 把 is_reasoning 写回模型配置。
- 写回采用「变更才保存」策略，避免无意义磁盘写；仅在 20 回合边界触发一次 save_models。
- 不依赖、不读取任何业务配置，符合「配置归配置、底层不硬编码」原则。
- 探测窗口为内存态，随进程重启清零；但已写回的 is_reasoning 字段本身持久化在
  config.json，故卡片角标在重启后依然保留（仅下一次重评估的计数从头开始）。
"""
import threading

from config import load_models, save_models

WINDOW = 20  # 探测窗口：每 20 回合回写一次 is_reasoning

_lock = threading.Lock()
_stats = {}  # model_name -> {"n": int, "hits": int}


def record(model_name, had_reasoning):
    """记录一次模型响应结果，累计到窗口；满 WINDOW 回合则回写 is_reasoning。

    model_name:    模型配置的 name 字段（用于定位写回目标）
    had_reasoning: 本次响应是否包含非空的 reasoning_content
    """
    if not model_name:
        return
    with _lock:
        s = _stats.get(model_name)
        if s is None:
            s = {"n": 0, "hits": 0}
            _stats[model_name] = s
        s["n"] += 1
        if had_reasoning:
            s["hits"] += 1
        if s["n"] >= WINDOW:
            is_reasoning = s["hits"] > 0
            # 重置窗口，进入下一轮采样
            s["n"] = 0
            s["hits"] = 0
            _persist(model_name, is_reasoning)


def snapshot():
    """返回当前内存窗口状态快照（线程安全拷贝），供模型管理展示端渲染探测进度。

    返回 {model_name: {"n": int, "hits": int}}；仅含本进程累计过响应的模型，
    重启清零。展示端用 n 显示「已探测 N/20 回合」，辅助验证写回是否触发。
    """
    with _lock:
        return {k: dict(v) for k, v in _stats.items()}


def _persist(model_name, is_reasoning):
    try:
        models = load_models()
    except Exception as e:
        print(f"[model_reasoning] 读取模型配置失败: {e}")
        return
    if not models:
        return
    changed = False
    for m in models:
        if m.get("name") == model_name:
            if bool(m.get("is_reasoning", False)) != bool(is_reasoning):
                m["is_reasoning"] = bool(is_reasoning)
                changed = True
            break
    if changed:
        try:
            save_models(models)
            print(f"[model_reasoning] 模型「{model_name}」is_reasoning 已更新为 {is_reasoning}（自动探测）")
        except Exception as e:
            print(f"[model_reasoning] 保存模型配置失败: {e}")
