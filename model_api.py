# model_api.py
"""统一的模型 HTTP 调用层。

替代原先散落在以下三处的重复 requests.post 逻辑：
  - chat_window._request_ai_raw  （已废弃：原记账技能调用方已于 2026-08-29 改走 call_completion，现无调用者）
  - chat_window._request_api      （死代码，无调用者）
  - agent_dispatcher.call_agent 内联的 _post 闭包（闲聊/所有 agent 实际走的路）

设计要点：
  - 返回结构化 dict（ok / content / reasoning / tool_calls / error / status_code），
    上层可同时拿到正文与思考过程（reasoning_content），便于在聊天框展示思维链。
  - 不读取、不依赖任何业务配置（max_tokens / 视觉额度等由调用方决定），
    以符合「配置归配置、不在底层硬编码」的原则。
  - 仅依赖 requests / json，无重资产 import，可被 chat_window 与 agent_dispatcher 共用。
"""
import json
import os
import re
import base64
import tempfile
import requests
from PIL import Image

# ---------------------------------------------------------------------------
# DeepSeek DSML 工具调用兜底解析
# 部分场景（thinking + tools 组合）模型会把工具调用以 DSML 文本块塞进 content，
# 而非标准 OpenAI tool_calls 字段。若不解析，就会出现「模型说已记录、实际没写库」的假成功。
# ---------------------------------------------------------------------------
DSML_OPEN = "<｜｜DSML｜｜tool_calls>"
DSML_CLOSE = "</｜｜DSML｜｜tool_calls>"
_DSML_INVOKE_RE = re.compile(r'<｜｜DSML｜｜invoke name="([^"]+)"\s*>(.*?)</｜｜DSML｜｜invoke>', re.DOTALL)
_DSML_PARAM_RE = re.compile(r'<｜｜DSML｜｜parameter name="([^"]+)" string="(true|false)">(.*?)</｜｜DSML｜｜parameter>', re.DOTALL)


def _parse_dsml_tool_calls(content):
    """从 content 解析 DeepSeek 的 DSML 工具调用块，返回 (tool_calls_list, cleaned_content)。

    tool_calls_list 元素与 OpenAI 一致：{"id","type":"function","function":{"name","arguments"(json str)}}。
    content 不含 DSML 块时返回 ([], content) 原样返回。
    """
    if DSML_OPEN not in content:
        return [], content
    start = content.find(DSML_OPEN)
    end = content.find(DSML_CLOSE)
    if end == -1:
        return [], content
    block = content[start + len(DSML_OPEN):end]
    calls = []
    for im in _DSML_INVOKE_RE.finditer(block):
        name = im.group(1)
        body = im.group(2)
        args = {}
        for pm in _DSML_PARAM_RE.finditer(body):
            pname = pm.group(1)
            is_str = (pm.group(2) == "true")
            pval = pm.group(3)
            try:
                args[pname] = pval if is_str else json.loads(pval)
            except Exception:
                args[pname] = pval
        calls.append({
            "id": "dsml_" + name + "_" + str(len(calls)),
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
        })
    cleaned = (content[:start] + content[end + len(DSML_CLOSE):]).strip()
    return calls, cleaned


def _strip_dsml(content):
    """仅剥离 DSML 工具调用块（不解析），用于流式回复里避免把原始标签回显给用户。"""
    if DSML_OPEN not in content:
        return content
    start = content.find(DSML_OPEN)
    end = content.find(DSML_CLOSE)
    if end == -1:
        return content
    return (content[:start] + content[end + len(DSML_CLOSE):]).strip()


def _default_model_id(api_url):
    """根据 api_url 推断兜底 model_id。"""
    low = (api_url or "").lower()
    if "deepseek" in low:
        return "deepseek-chat"
    if "openai" in low:
        return "gpt-3.5-turbo"
    return "default"


def is_chat_model(m):
    """该模型是否具备对话能力（type 缺省视为 chat，兼容旧配置）。

    type 语义：chat=仅对话 / embedding=仅向量嵌入 / both=对话+嵌入。
    聊天/视觉等对话链路一律先经此过滤，防 embedding-only 模型被误选为主模型。
    """
    return (m or {}).get("type", "chat") != "embedding"


def select_model(models, model_name=None):
    """从模型配置列表里挑选一个对话模型（排除仅嵌入模型）。

    - model_name 不为空时，优先按 name 精确匹配；
    - 否则取第一个「已启用」的模型；
    - 若全部未启用，退回列表首个（避免空模型直接报错）。
    """
    if not models:
        return None
    chat_pool = [m for m in models if is_chat_model(m)]
    if not chat_pool:
        return None
    enabled = [m for m in chat_pool if m.get("enabled", False)]
    pool = enabled or chat_pool
    if model_name:
        for m in pool:
            if m.get("name") == model_name:
                return m
    return pool[0]


def select_vision_model(models):
    """返回第一个「启用且标记 vision」的对话模型；无则 None。

    与 agent_dispatcher._get_vision_model 等价，供记账技能等直接走 model_api 的调用方复用，
    避免再穿透 agent_dispatcher 造成循环 import。
    """
    if not models:
        return None
    for m in models:
        if m.get("enabled", False) and m.get("vision") and is_chat_model(m):
            return m
    return None


def build_image_blocks(images):
    """把 images 转成 OpenAI 多模态 image_url 内容块列表（记账 / 聊天视觉通道共用）。

    images 元素可为 {"path": ...} 或纯路径字符串，与 chat_window.saved_images 结构一致。
    读取失败的图片会被跳过（仅打印日志），不阻断其余图片。
    """
    blocks = []
    for im in (images or []):
        img_path = im.get('path') if isinstance(im, dict) else im
        try:
            with open(img_path, 'rb') as f:
                b64 = base64.b64encode(f.read()).decode('utf-8')
            ext = os.path.splitext(img_path)[1].lower().lstrip('.') or 'png'
            if ext == 'jpg':
                ext = 'jpeg'
            blocks.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/{ext};base64,{b64}"}
            })
        except Exception as e:
            print(f"[model_api] 读取图片失败: {e}")
    return blocks


def _inject_images(messages, images):
    """把 images 注入到最后一条 user 消息（OpenAI 多模态 content 数组格式）。

    图片块由 build_image_blocks 统一构造，与 agent_dispatcher 视觉通道共用同一套转码逻辑。
    images 元素可为 {"path": ...} 或纯路径字符串。
    原地改写最后一条 user 消息的 content；若没有 user 消息则追加一条。
    """
    if not images:
        return messages
    target = None
    for m in reversed(messages):
        if m.get("role") == "user":
            target = m
            break
    if target is None:
        target = {"role": "user", "content": ""}
        messages.append(target)
    content = target.get("content")
    if isinstance(content, str):
        content = [{"type": "text", "text": content}] if content else []
    elif isinstance(content, list):
        pass  # 已是多模态
    else:
        content = []
    content.extend(build_image_blocks(images))
    target["content"] = content
    return messages


# ---------------------------------------------------------------------------
# 逐 Agent 视觉压缩覆盖（V8.1）：全局 image_compression 为默认值，
# 单个 Agent 可在「Agent 配置」中开启视觉后，单独覆盖其中任意项。
# 解析 / 重压逻辑与 chat_window._compress_image 共用同一套语义（缩放 + 转 JPEG）。
# ---------------------------------------------------------------------------

def resolve_vision_compression(agent_config, global_config):
    """返回某 Agent 生效的视觉图片压缩配置。

    Agent 的 vision_image_compression 覆盖优先，全局 image_compression 兜底。
    字段：max_dimension / max_bytes / jpeg_quality / max_images_per_message。
    代码中的数值仅为兜底默认值，实际以 config.json 为准。
    """
    g = (global_config or {}).get("image_compression", {}) or {}
    g_max_images = (global_config or {}).get("max_images_per_message", 5)
    override = ((agent_config or {}).get("vision_image_compression") or {}) if agent_config else {}
    return {
        "max_dimension": override.get("max_dimension", g.get("max_dimension", 2048)),
        "max_bytes": override.get("max_bytes", g.get("max_bytes", 5 * 1024 * 1024)),
        "jpeg_quality": override.get("jpeg_quality", g.get("jpeg_quality", 80)),
        "max_images_per_message": override.get("max_images_per_message", g_max_images),
    }


def recompress_images_for_vision(images, effective_cfg, tmp_dir=None):
    """按 effective_cfg 对图片二次下采样重编码（仅 Agent 覆盖比全局更严时有意义）。

    images 元素为 {"path": ...} 或纯路径字符串（与 saved_images / build_image_blocks 一致）。
    仅当 effective_cfg 存在且确实需要下采样/转码时才生成新文件，否则原样返回。
    返回同结构的新列表；新文件落在 tmp_dir（默认新建临时目录）下。
    """
    if not effective_cfg:
        return images
    max_dim = int(effective_cfg.get("max_dimension", 2048) or 2048)
    quality = int(effective_cfg.get("jpeg_quality", 80) or 80)
    td = tmp_dir or tempfile.mkdtemp(prefix="vision_recomp_")
    out = []
    for im in (images or []):
        path = im.get("path") if isinstance(im, dict) else im
        if not path or not os.path.exists(path):
            out.append(im)
            continue
        try:
            with Image.open(path) as img:
                w, h = img.size
                if max(w, h) <= max_dim:
                    # 最长边已不超过上限，无需下采样；保留原图（已是全局压缩产物）
                    out.append(im)
                    continue
                rgb = img.convert("RGB")
                if w >= h:
                    nw, nh = max_dim, max(1, int(round(h * max_dim / w)))
                else:
                    nh, nw = max_dim, max(1, int(round(w * max_dim / h)))
                rgb = rgb.resize((nw, nh), Image.LANCZOS)
                out_path = os.path.join(td, os.path.basename(path))
                rgb.save(out_path, "JPEG", quality=quality)
                # 若原图是 .jpg/.jpeg，basename 已同名；否则补后缀，避免 build_image_blocks 误判类型
                if not out_path.lower().endswith((".jpg", ".jpeg")):
                    out_path2 = out_path + ".jpg"
                    os.rename(out_path, out_path2)
                    out_path = out_path2
                if isinstance(im, dict):
                    new_im = dict(im)
                    new_im["path"] = out_path
                    out.append(new_im)
                else:
                    out.append(out_path)
        except Exception as e:
            print(f"[recompress] 跳过 {path}: {e}")
            out.append(im)
    return out


def _build_payload(model_id, messages, max_tokens, temperature, extra_json, reasoning, tools=None, tool_choice=None):
    """构造补全请求体（非流式与流式共用，保证思考模式等参数语义一致）。"""
    payload = {
        "model": model_id,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
    }
    if extra_json:
        payload.update(extra_json)
    # API 工具调用（思考模式 + tools）：工具 schema 直接并入 payload，由模型决定是否 tool_calls。
    # 注意：带 tools 的请求，后续每轮必须回传 assistant 消息的 reasoning_content，否则 API 报 400。
    if tools:
        payload["tools"] = tools
    # tool_choice 强制调用：用于 @ai记账 等「必须调用工具」的场景，避免模型因历史对话
    # 误判「已记录」而只回文本、跳过工具。仅在强制场景下传入。
    if tool_choice:
        payload["tool_choice"] = tool_choice

    # 推理模型思考模式控制（DeepSeek 等支持 thinking / reasoning_effort 的模型）。
    # reasoning: {"enabled": bool, "effort": "low"|"medium"|"high"|"max"|None}
    #   enabled=True  → 开启思考，按 effort 控制强度（不传则模型默认 high）
    #   enabled=False → 显式关闭思考（DeepSeek 默认开启，必须显式 disabled 才能真正关掉）
    #   None          → 不传任何思考参数，沿用模型默认行为（不覆盖用户/模型默认）
    if reasoning is not None:
        if reasoning.get("enabled"):
            payload["thinking"] = {"type": "enabled"}
            eff = reasoning.get("effort")
            if eff and eff != "none":
                payload["reasoning_effort"] = eff
        else:
            payload["thinking"] = {"type": "disabled"}
    return payload


def call_completion(model, messages, max_tokens=300, temperature=0.1,
                    timeout=60, request_kwargs=None, extra_json=None, reasoning=None,
                    images=None, tools=None, tool_choice=None):
    """向模型发起一次补全请求，返回结构化结果。

    返回 dict 字段：
      ok           bool   是否成功拿到合法响应
      content      str    正文（已 strip）
      reasoning    str    思考过程 reasoning_content（已 strip；非推理模型为空串）
      tool_calls   list   原生工具调用（若有）
      usage        dict   本次请求的 token 用量（prompt_tokens / completion_tokens / total_tokens），失败为 {}
      error        str    失败原因（ok=False 时有值）
      status_code  int    HTTP 状态码（成功为 200，网络异常为 0）
    """
    if not model:
        return _fail("未配置可用模型", 0)

    api_url = model.get("api_url")
    api_key = model.get("api_key")
    model_id = model.get("model_id") or _default_model_id(api_url)
    if not api_url or not api_key:
        return _fail("模型缺少 api_url 或 api_key", 0)

    # 多模态：若调用方传入 images，则注入到最后一条 user 消息（与 agent_dispatcher 同格式）
    if images:
        _inject_images(messages, images)

    payload = _build_payload(model_id, messages, max_tokens, temperature, extra_json, reasoning, tools, tool_choice)

    # 组装请求参数；默认强制直连，避免继承到 WorkBuddy 等环境注入的本地代理
    # （如 http://127.0.0.1:56972，需鉴权且不可用于真实外网请求，会令请求失败）。
    # 仅当调用方显式提供 proxies 时才使用它（例如配置文件中 global_api.proxy）。
    req_kwargs = dict(request_kwargs or {})
    if "proxies" not in req_kwargs:
        req_kwargs["proxies"] = {"http": None, "https": None}

    try:
        resp = requests.post(
            api_url,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=timeout,
            **req_kwargs,
        )

        if resp.status_code != 200:
            detail = ""
            try:
                ej = resp.json()
                if "error" in ej:
                    detail = f", 错误详情: {json.dumps(ej['error'], ensure_ascii=False)}"
                else:
                    detail = f", 响应体: {resp.text[:500]}"
            except Exception:
                detail = f", 响应体: {resp.text[:500]}"
            return _fail(f"API 状态码 {resp.status_code}{detail}", resp.status_code)

        data = resp.json()
        if "choices" not in data or not data["choices"]:
            return _fail(
                f"API 响应缺少 choices 字段，完整响应: {json.dumps(data, ensure_ascii=False)[:500]}",
                200,
            )

        msg = data["choices"][0].get("message", {})
        content = (msg.get("content") or "").strip()
        reasoning = (msg.get("reasoning_content") or "").strip()
        tool_calls = msg.get("tool_calls") or []
        # 兜底：模型可能把工具调用以 DSML 文本块塞进 content（尤其 thinking+tools 组合）。
        # 仅在工具调用上下文（本次传入了 tools）才把 DSML 当作 tool_calls 执行，避免误吞普通文本。
        # 注意：_parse_dsml_tool_calls 总会剥离 DSML 残块，content 不再含原始标签。
        dsml_calls, content = _parse_dsml_tool_calls(content)
        if not tool_calls and tools:
            tool_calls = dsml_calls
        return {
            "ok": True,
            "content": content,
            "reasoning": reasoning,
            "tool_calls": tool_calls,
            "usage": data.get("usage") or {},
            "error": "",
            "status_code": 200,
        }
    except requests.exceptions.Timeout:
        return _fail("请求超时，请稍后重试", 0)
    except requests.exceptions.ConnectionError as e:
        return _fail(_friendly_network_error(e), 0)
    except Exception as e:
        return _fail(str(e), 0)


def stream_completion(model, messages, max_tokens=300, temperature=0.1,
                       timeout=60, request_kwargs=None, extra_json=None, reasoning=None,
                       images=None, tools=None):
    """流式补全：返回一个生成器，逐块 yield 结构化事件 dict。

    事件类型：
      {"type": "content",   "text": str}            正文增量（delta.content）
      {"type": "reasoning", "text": str}            思考过程增量（delta.reasoning_content）
      {"type": "done",      "usage": dict, "finish_reason": str|None}
                                                    流正常结束（usage 来自末块，需服务端启用 include_usage）
      {"type": "error",     "error": str, "status_code": int}
                                                    任意阶段失败（网络/HTTP/流式中断），先 yield 再结束

    失败时先 yield 一个 error 事件再 return；上层据此决定是「整体失败」还是「部分正文+中断提示」。
    与 call_completion 共用 _build_payload，保证思考模式等参数语义完全一致。
    """
    if not model:
        yield {"type": "error", "error": "未配置可用模型", "status_code": 0}
        return
    api_url = model.get("api_url")
    api_key = model.get("api_key")
    model_id = model.get("model_id") or _default_model_id(api_url)
    if not api_url or not api_key:
        yield {"type": "error", "error": "模型缺少 api_url 或 api_key", "status_code": 0}
        return

    # 多模态：与 call_completion 同逻辑，仅在最后一条 user 消息注入图片
    if images:
        _inject_images(messages, images)

    payload = _build_payload(model_id, messages, max_tokens, temperature, extra_json, reasoning, tools)
    payload["stream"] = True
    # 请求 usage 随最后一个 chunk 返回（DeepSeek / OpenAI 兼容）
    payload["stream_options"] = {"include_usage": True}

    req_kwargs = dict(request_kwargs or {})
    if "proxies" not in req_kwargs:
        req_kwargs["proxies"] = {"http": None, "https": None}

    try:
        resp = requests.post(
            api_url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            },
            json=payload,
            timeout=timeout,
            stream=True,
            **req_kwargs,
        )
    except requests.exceptions.Timeout:
        yield {"type": "error", "error": "请求超时，请稍后重试", "status_code": 0}
        return
    except requests.exceptions.ConnectionError as e:
        yield {"type": "error", "error": _friendly_network_error(e), "status_code": 0}
        return
    except Exception as e:
        yield {"type": "error", "error": str(e), "status_code": 0}
        return

    if resp.status_code != 200:
        detail = ""
        try:
            ej = resp.json()
            if "error" in ej:
                detail = f", 错误详情: {json.dumps(ej['error'], ensure_ascii=False)}"
            else:
                detail = f", 响应体: {resp.text[:500]}"
        except Exception:
            detail = f", 响应体: {resp.text[:500]}"
        yield {"type": "error", "error": f"API 状态码 {resp.status_code}{detail}", "status_code": resp.status_code}
        return

    usage = {}
    finish_reason = None
    try:
        for line in resp.iter_lines(decode_unicode=True):
            if not line:
                continue
            if not line.startswith("data:"):
                continue
            data_str = line[len("data:"):].strip()
            if data_str == "[DONE]":
                break
            try:
                chunk = json.loads(data_str)
            except Exception:
                continue
            choices = chunk.get("choices")
            if choices:
                delta = choices[0].get("delta", {})
                if delta.get("content") is not None:
                    # 流式回复里若夹带 DSML 工具调用残块，剥离后再回显，避免把原始标签暴露给用户
                    yield {"type": "content", "text": _strip_dsml(delta["content"])}
                if delta.get("reasoning_content") is not None:
                    yield {"type": "reasoning", "text": delta["reasoning_content"]}
                fr = choices[0].get("finish_reason")
                if fr:
                    finish_reason = fr
            if chunk.get("usage"):
                usage = chunk["usage"]
    except requests.exceptions.ChunkedEncodingError:
        # 连接被服务端提前关闭：已产出的 token 仍然有效，按正常结束处理
        pass
    except Exception as e:
        yield {"type": "error", "error": f"流式读取异常：{str(e)}", "status_code": 0}
        return
    finally:
        try:
            resp.close()
        except Exception:
            pass

    yield {"type": "done", "usage": usage, "finish_reason": finish_reason}


def _fail(error, status_code):
    return {
        "ok": False,
        "content": "",
        "reasoning": "",
        "tool_calls": [],
        "usage": {},
        "error": error,
        "status_code": status_code,
    }


def _friendly_network_error(e):
    """把 requests 底层网络异常翻译成对用户友好的提示（避免暴露 urllib3 长堆栈）。"""
    s = str(e)
    if any(k in s for k in ("Failed to resolve", "NameResolutionError",
                            "nodename nor servname", "getaddrinfo",
                            "Name or service not known")):
        return ("网络连接失败：域名解析（DNS）出错，本机无法找到 API 服务器地址。"
                "请检查网络/Wi-Fi 或刷新 DNS 缓存后重试（如刚切换网络或开启 VPN，可稍候再试）。")
    if "Max retries exceeded" in s:
        return "网络连接失败：多次重试仍无法连接，请检查网络后重试。"
    if "Connection refused" in s:
        return "网络连接被拒绝，请确认 API 地址与端口是否正确。"
    return f"网络连接失败，请检查网络后重试。（详情：{s[:200]}）"
