"""OpenAI Responses API（POST /responses）。挂载见 app/main.py（/v1、/openai/v1 前缀）。
Gemini 路径复用 account_pool + 现有工具模拟机制；第三方模型见 responses_thirdparty.py。"""
import asyncio
import json
import logging
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.config import settings
from app.core.request_timing import responses_has_content, track_first_content
from app.core.account_pool import account_pool as gemini_client
from app.core.access_context import ensure_model_allowed, record_token_usage, scoped_conversation_id
from app.core.conversation_store import conversation_store
from app.core.conversation_fingerprint import history_hashes, resume_delta
from app.core.gemini_client import (classify_error,
                                    is_timeout_error, parse_effort_request, resolve_thinking,
                                    split_think_suffix)
from app.core.responses_protocol import (
    parse_responses_input, build_responses_object, new_response_id, ResponsesStreamEncoder,
)
from app.core.thinking_stream import HiddenThoughts, drop_thought_events
from app.core.stream import iter_with_keepalive, SSE_KEEPALIVE_FRAME, sse_keepalive_during
from app.routers.openai import _images_to_markdown, _resume_target
from app.utils.tools import build_tool_prompt, build_tool_reminder, parse_tool_response_with_retry, estimate_tokens
from app.utils.prompt import build_prompt_from_messages, extract_attachments

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Responses"])


def _error(status: int, message: str, error_type: str = "invalid_request_error",
          param: str | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={
        "error": {"message": message, "type": error_type, "param": param, "code": None},
    })


def _generation_error(exc: Exception) -> JSONResponse:
    """Gemini 生成失败的非流式错误响应。

    超时 → classify_error 的 504 / timeout_error；其它失败维持原来的 502 api_error（只改超时
    这一类，不顺手改别的错误的状态码）。
    """
    if is_timeout_error(exc):
        status, err_type, _ = classify_error(exc)
        return _error(status, str(exc), error_type=err_type)
    return _error(502, str(exc), error_type="api_error")


def _stream_failed(enc: ResponsesStreamEncoder, exc: Exception) -> str:
    """流式路径的 response.failed：超时的 error.code 是 timeout_error，其它照旧 internal_error。"""
    if is_timeout_error(exc):
        return enc.failed(str(exc), code=classify_error(exc)[1])
    return enc.failed(str(exc))


def _request_params(body: dict) -> dict:
    params = {}
    for key in ("tools", "tool_choice", "temperature", "top_p", "max_output_tokens",
               "store", "truncation", "parallel_tool_calls", "text"):
        if key in body and body[key] is not None:
            params[key] = body[key]
    return params


def _normalize_tool_choice_for_prompt(tool_choice):
    """Responses 的 tool_choice 指定工具用扁平形状 {"type":"function","name":"x"}；
    build_tool_prompt 期望嵌套形状 {"type":"function","function":{"name":"x"}}。"""
    if isinstance(tool_choice, dict) and "function" not in tool_choice and "name" in tool_choice:
        return {"type": tool_choice.get("type", "function"),
               "function": {"name": tool_choice["name"]}}
    return tool_choice


async def _build_output_items(text: str, has_tools: bool, regenerate=None) -> tuple[list[dict], str]:
    """把模型原始回复文本组装成 Responses output 数组。返回 (output_items, 剩余文本估算用)。

    ``regenerate`` 为可选的「重新取一次模型文本」闭包：工具调用 JSON 畸形时用它重试
    一次（仅一次，绝不修补截断的 JSON），见 app/utils/tools.parse_tool_response_with_retry。
    """
    output = []
    if has_tools:
        parsed = await parse_tool_response_with_retry(text, regenerate)
        if parsed["type"] == "tool_calls":
            for tc in parsed["tool_calls"]:
                output.append({
                    "id": f"fc_{uuid.uuid4().hex}", "type": "function_call", "status": "completed",
                    "call_id": f"call_{uuid.uuid4().hex[:24]}", "name": tc["name"],
                    "arguments": json.dumps(tc.get("arguments", {}), ensure_ascii=False),
                })
            return output, ""
        text = parsed.get("content", text)
    output.append({
        "id": f"msg_{uuid.uuid4().hex}", "type": "message", "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    })
    return output, text


async def _implicit_resume_lookup(messages_raw: list[dict], resolved_model: str,
                                  gem_account_id: str | None):
    """隐式续接查找（指纹与安全语义见 app/core/conversation_fingerprint.py）。

    agent 客户端（Codex / 经网关的 Antigravity 等）不带本服务的 conversation_id，
    只按协议每轮重发全量历史；这里把历史变成哈希链，命中已存会话时返回
    (conv, 续接参数, 钉回账号, 增量文本, 增量消息列表)，调用方只发增量、接同一上游
    Gemini 会话。Gem 绑定账号的场景跳过（Gem 优先级更高）；模型变了不续接（网页会话绑定模型）。
    未命中返回 (None, "", gem_account_id, "", [])，调用方保持全量历史新开会话的现行行为。
    """
    conv = None
    hashes = history_hashes(messages_raw)
    if hashes and gem_account_id is None:
        conv = await conversation_store.find_implicit_resume(
            messages_raw, hashes, scoped_conversation_id("implicit_"))
        if conv is not None and conv.model != resolved_model:
            conv = None
    if conv is None:
        logger.info(f"implicit resume: no match for {len(messages_raw)}-message history; "
                    f"starting a new upstream conversation")
        return None, "", gem_account_id, "", []
    resume_meta, pinned = _resume_target(conv, gem_account_id, None)
    if not resume_meta:
        return None, "", gem_account_id, "", []
    delta_text = resume_delta(conv.request_hashes, messages_raw)
    if not delta_text:
        return None, "", gem_account_id, "", []
    delta_messages = messages_raw[len(conv.request_hashes):]
    return conv, resume_meta, pinned, delta_text, delta_messages


async def _save_implicit_session(conv, model: str, new_cid: str, account_id: str,
                                 messages_raw: list[dict]) -> None:
    """生成成功后落隐式续接点：更新命中会话的续接参数与本轮指纹，或新建隐式会话。

    生成失败 / 回空的调用点不落（旧续接点保留：下一轮匹配上旧会话继续接它）。
    隐式会话 id 收进当前访问密钥的命名空间（scoped_conversation_id），跨 key 不串。
    """
    if not new_cid:
        logger.info(f"implicit resume: upstream returned no conversation id; skip saving")
        return
    hashes = history_hashes(messages_raw)
    if not hashes:
        logger.info(f"implicit resume: history fingerprint render failed; skip saving")
        return
    if conv is None:
        conv = await conversation_store.create(
            scoped_conversation_id("implicit_" + uuid.uuid4().hex[:16]), model)
    conv.gemini_conv_id = new_cid
    conv.account_id = account_id or ""
    conv.request_hashes = hashes
    await conversation_store.update(conv)
    logger.info(f"implicit resume: saved continuation point {conv.id} -> {new_cid} "
                f"({len(hashes)} history hashes, account {conv.account_id or '-'})")


@router.post("/responses")
async def create_response(request: Request):
    body = await request.json()
    # 模型名后缀 @think=档位（见 gemini_client.split_think_suffix），档位优先于 reasoning.effort
    model, think_from_suffix = split_think_suffix(body.get("model", ""))
    input_data = body.get("input")
    instructions = body.get("instructions")
    stream = bool(body.get("stream", False))
    tools_raw = body.get("tools") or []
    tool_choice = _normalize_tool_choice_for_prompt(body.get("tool_choice"))
    previous_response_id = body.get("previous_response_id")

    _reasoning = body.get("reasoning") or {}
    _eff = ""
    if isinstance(_reasoning, dict):
        _eff = str(_reasoning.get("effort") or "").strip()
    if not _eff:
        _eff = str(body.get("reasoning_effort") or "").strip()
    # 与 /v1/chat/completions 同一套决策（见 gemini_client.resolve_thinking）：
    # low/medium/high 各走各的档，minimal 夹到 low、xhigh 夹到 high，none = 不思考；
    # **不传 → "默认思考档位"设置**（出厂 low），但思考只给上游用、不出 reasoning 输出项。
    _plan = resolve_thinking(think_from_suffix if think_from_suffix is not None
                             else parse_effort_request(_eff))
    extended_thinking = _plan.upstream
    show_thinking = _plan.show

    if previous_response_id:
        return _error(400, "previous_response_id is not supported by this server "
                          "(no server-side conversation state); resend full history in 'input'.",
                     param="previous_response_id")

    if input_data is None or (isinstance(input_data, (list, str)) and len(input_data) == 0):
        return _error(400, "input must contain at least one message", param="input")

    messages_raw = parse_responses_input(input_data, instructions)
    if not any(m.get("role") == "user" for m in messages_raw):
        return _error(400, "input must contain at least one user message", param="input")

    model_mapping = request.app.state.model_mapping
    resolved_model = model_mapping.resolve(model)
    gem_mapping = getattr(request.app.state, "gem_mapping", None)
    gem_id = None
    gem_account_id = None
    if gem_mapping:
        gem_info = gem_mapping.resolve(resolved_model)
        if gem_info:
            gem_id = gem_info.get("gem_id")
            gem_account_id = gem_info.get("account_id") or None
            resolved_model = gem_info.get("base_model") or "gemini-pro"

    ensure_model_allowed(model, resolved_model)

    request_params = _request_params(body)

    if not gemini_client.is_gemini_model(resolved_model):
        from app.core.responses_thirdparty import dispatch_thirdparty_responses
        # 第三方走 OpenAI chat 原生的 tool_calls / tool_call_id（Gemini 路径仍用拍成文本的 messages_raw）
        result = await dispatch_thirdparty_responses(
            request, resolved_model,
            parse_responses_input(input_data, instructions, native_tool_calls=True),
            tools_raw, tool_choice, stream, request_params,
        )
        if result is not None:
            return result
        return _error(400, f"Model '{model}' is not a Gemini model and has no third-party "
                          f"entry configured", param="model")

    # 隐式续接：按哈希前缀自动钉回上一轮的上游 Gemini 会话，只发增量（见
    # _implicit_resume_lookup）。命中时增量作为用户消息，附一段**轻量**工具协议提醒
    # （build_tool_reminder，几百字节）——长会话后模型对会话开头注入的完整协议遵循度
    # 会衰减到失效（2026-12-04 真机：模型声称「没有工具权限」拒绝按协议回 tool_use），
    # 锚点把注意力拉回；完整参数 schema 只在新会话首轮注入一份，续接轮重复会撑爆
    # 会话上下文。附件只传增量消息里的（历史附件已在会话里，重传会造成同名文件
    # 新旧版本混在会话中）。
    implicit_conv, resume_meta, pinned_account, resume_delta_text, delta_messages = \
        await _implicit_resume_lookup(messages_raw, resolved_model, gem_account_id)
    if resume_meta:
        prompt = resume_delta_text
        attachments = extract_attachments(delta_messages)
    else:
        implicit_conv = None
        prompt = build_prompt_from_messages(messages_raw)
        attachments = extract_attachments(messages_raw)
    has_tools = bool(tools_raw)
    if has_tools:
        if resume_meta:
            reminder = build_tool_reminder(tools_raw, tool_choice)
            if reminder:
                prompt = reminder + "\n\n" + prompt
        else:
            prompt = build_tool_prompt(prompt, tools_raw, tool_choice)

    if stream:
        return StreamingResponse(
            track_first_content(
                _stream_gemini_response(request, prompt, resolved_model, has_tools, attachments,
                                        gem_id, gem_account_id, request_params, extended_thinking,
                                        show_thinking,
                                        implicit_conv=implicit_conv, resume_meta=resume_meta,
                                        pinned_account=pinned_account, messages_raw=messages_raw),
                responses_has_content),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    try:
        result = await gemini_client.generate(prompt, resolved_model, resume_meta, attachments,
                                              gem_id=gem_id, account_id=pinned_account,
                                              extended_thinking=extended_thinking)
    except Exception as e:
        # 扩展思维链路径失败：先原样退回非思维链重试一次（同 chat/completions 的兜底策略）。
        # 超时不退回（预算已经花完，再试会让客户端再等一整轮），直接回 504 timeout_error。
        if extended_thinking and not is_timeout_error(e):
            logger.warning(f"extended-thinking request failed, retrying normal: {e}")
            show_thinking = False   # 这一轮确实没思考
            try:
                result = await gemini_client.generate(prompt, resolved_model, resume_meta, attachments,
                                                      gem_id=gem_id, account_id=pinned_account,
                                                      extended_thinking=False)
            except Exception as e2:
                return _generation_error(e2)
        else:
            return _generation_error(e)

    text = result.get("text", "")
    # AI 生成图片：沿用 chat/completions 的既有做法，Markdown 图片链接嵌入文字内容（design §4.3）
    gen_images = result.get("images") or []
    if gen_images:
        md = _images_to_markdown(gen_images, request)
        text = (md + "\n" + text.strip()) if text.strip() else md
    async def _regenerate_for_tools() -> str:
        r = await gemini_client.generate(prompt, resolved_model, resume_meta, attachments,
                                         gem_id=gem_id, account_id=pinned_account,
                                         extended_thinking=extended_thinking)
        return r.get("text", "")

    await _save_implicit_session(implicit_conv, resolved_model,
                                 result.get("conversation_id", ""),
                                 result.get("account_id") or "", messages_raw)
    output, _ = await _build_output_items(text, has_tools, _regenerate_for_tools)
    thoughts = result.get("thoughts") or ""
    if show_thinking and thoughts:
        output = [{"type": "reasoning", "id": new_response_id().replace("resp_", "rs_"),
                  "summary": [{"type": "summary_text", "text": thoughts}]}] + output
    usage = {"input_tokens": estimate_tokens(prompt), "output_tokens": estimate_tokens(text)}
    _record_usage(resolved_model, prompt, text, thoughts)
    obj = build_responses_object(model=resolved_model, status="completed", output=output,
                                 request_params=request_params, usage=usage,
                                 instructions=instructions)
    return JSONResponse(content=obj)


def _record_usage(model: str, prompt: str, text: str, thoughts: str = "") -> None:
    """按-key 用量落账（只统计、不限额）。

    思考链计进 output：官方 API 对 thinking token 按 output 计费，这里跟着官方口径走
    （协议回给客户端的 usage 一个字不改）。幂等由 record_token_usage 自己保证。
    ⚠️ 必须留在生成器自己的函数体里，不能挪进 asyncio.create_task 的协程。
    """
    record_token_usage(model, estimate_tokens(prompt),
                       estimate_tokens(text or "") + estimate_tokens(thoughts or ""))


async def _stream_gemini_response(request, prompt, model, has_tools, attachments, gem_id,
                                  gem_account_id, request_params, extended_thinking=False,
                                  show_thinking=False, implicit_conv=None, resume_meta="",
                                  pinned_account=None, messages_raw=None):
    response_id = new_response_id()
    enc = ResponsesStreamEncoder(response_id, model, request_params)
    yield enc.created()
    yield enc.in_progress()

    if has_tools:
        # 只有工具调用才走非流式收集（同 openai.py 的 buffered 门禁）：tool_calls 必须拿到
        # 完整 JSON 才能解析。附件不再挡在这里（底层 generate_stream 本就先上传附件再对话）。
        # Codex CLI 恒带 tools，这条分支必走——generate() 阻塞期间必须有心跳，否则首字节超时。
        gen_task = asyncio.create_task(gemini_client.generate(prompt, model, resume_meta, attachments,
                                                              gem_id=gem_id, account_id=pinned_account,
                                                              extended_thinking=extended_thinking))
        try:
            async for ping in sse_keepalive_during(gen_task):
                yield ping
        except BaseException:          # GeneratorExit / CancelledError on client disconnect
            gen_task.cancel()
            if gen_task.done() and not gen_task.cancelled():
                gen_task.exception()   # 取回异常，避免 asyncio 在 GC 时打印 "Task exception was never retrieved"
            raise
        try:
            result = gen_task.result()
        except Exception as e:
            # 扩展思维链路径失败：先原样退回非思维链重试一次（超时不退回，见非流式路径）
            if extended_thinking and not is_timeout_error(e):
                logger.warning(f"extended-thinking stream(buffered) failed, retrying normal: {e}")
                try:
                    result = await gemini_client.generate(prompt, model, resume_meta, attachments,
                                                          gem_id=gem_id, account_id=pinned_account,
                                                          extended_thinking=False)
                except Exception as e2:
                    yield _stream_failed(enc, e2)
                    return
            else:
                yield _stream_failed(enc, e)
                return
        text = result.get("text", "")
        thoughts = result.get("thoughts") or ""
        gen_images = result.get("images") or []
        if gen_images:
            md = _images_to_markdown(gen_images, request)
            text = (md + "\n" + text.strip()) if text.strip() else md
        # 此处只发过 created/in_progress/keepalive，还没发任何 output 块，重试是安全的。
        async def _regenerate_for_tools() -> str:
            r = await gemini_client.generate(prompt, model, resume_meta, attachments,
                                             gem_id=gem_id, account_id=pinned_account,
                                             extended_thinking=extended_thinking)
            return r.get("text", "")

        # 畸形工具 JSON 的重试要再跑一整轮上游 generate()——这条流早就开了（created/
        # in_progress/keepalive 已发），裸 await 会在已开的连接上制造一次远超单个 keepalive
        # 间隔的死寂（issue #10 followup F2）。用与上面 gen_task 相同的 task + keepalive 续心跳。
        build_task = asyncio.create_task(_build_output_items(text, has_tools, _regenerate_for_tools))
        try:
            async for ping in sse_keepalive_during(build_task):
                yield ping
        except BaseException:          # GeneratorExit / CancelledError on client disconnect
            build_task.cancel()
            if build_task.done() and not build_task.cancelled():
                build_task.exception()   # 取回异常，避免 asyncio 在 GC 时打印 "Task exception was never retrieved"
            raise
        output, _ = build_task.result()
        for idx, item in enumerate(output):
            if item["type"] == "function_call":
                for frame in enc.function_call(item["id"], idx, item["call_id"],
                                               item["name"], item["arguments"]):
                    yield frame
            else:
                msg_id = item["id"]
                for frame in enc.text_message_start(msg_id, idx):
                    yield frame
                full_text = item["content"][0]["text"]
                for frame in enc.text_message_end(msg_id, idx, full_text):
                    yield frame
        await _save_implicit_session(implicit_conv, model, result.get("conversation_id", ""),
                                     result.get("account_id") or "", messages_raw)
        usage = {"input_tokens": estimate_tokens(prompt), "output_tokens": estimate_tokens(text)}
        _record_usage(model, prompt, text, thoughts)
        completed_output = output
        if show_thinking and thoughts:
            completed_output = [{"type": "reasoning", "id": new_response_id().replace("resp_", "rs_"),
                                 "summary": [{"type": "summary_text", "text": thoughts}]}] + output
        yield enc.completed(completed_output, usage)
        return

    # 真流式路径：无工具/附件，逐块转发
    msg_id = f"msg_{uuid.uuid4().hex}"
    for frame in enc.text_message_start(msg_id, 0):
        yield frame
    full_text = ""
    final_images = []
    thoughts = ""
    streamed_any = False
    final_conv_id = ""
    final_account_id = ""
    # 这条路径不逐帧转发思考（只在收尾的 reasoning 项里给出 final.thoughts），所以 thoughts
    # 事件一律在 iter_with_keepalive 之前滤掉：思考期间对保活计时器就是静默，到点照发保活帧。
    # 否则上游每隔几秒一个 thoughts 事件，整段思考期间一个保活帧都不发（见 thinking_stream）。
    upstream = drop_thought_events(
        gemini_client.generate_stream(prompt, model, resume_meta, attachments,
                                      gem_id=gem_id, account_id=pinned_account,
                                      extended_thinking=extended_thinking),
        HiddenThoughts())
    try:
        async for _kind, evt in iter_with_keepalive(upstream):
            if _kind == "ping":
                yield SSE_KEEPALIVE_FRAME
                continue
            if evt.get("type") == "delta":
                delta = evt.get("text", "")
                if delta:
                    streamed_any = True
                    full_text += delta
                    yield enc.text_delta(msg_id, 0, delta)
            elif evt.get("type") == "final":
                final_text = evt.get("text", full_text)
                if final_text.startswith(full_text) and len(final_text) > len(full_text):
                    tail = final_text[len(full_text):]
                    if tail:
                        yield enc.text_delta(msg_id, 0, tail)
                full_text = final_text
                final_images = evt.get("images") or []
                thoughts = evt.get("thoughts") or ""
                final_conv_id = evt.get("conversation_id", "") or ""
                final_account_id = evt.get("account_id", "") or ""
    except Exception as e:
        # 扩展思维链路径失败且尚未流出任何内容：退回非流式非思维链重试一次（超时不退回）
        if extended_thinking and not streamed_any and not is_timeout_error(e):
            logger.warning(f"extended-thinking stream failed, retrying normal: {e}")
            # 重试是一整轮非流式生成：用 task + keepalive 续心跳，别制造一段死寂
            retry_task = asyncio.create_task(gemini_client.generate(
                prompt, model, resume_meta, attachments,
                gem_id=gem_id, account_id=pinned_account, extended_thinking=False))
            try:
                async for ping in sse_keepalive_during(retry_task):
                    yield ping
            except BaseException:          # GeneratorExit / CancelledError on client disconnect
                retry_task.cancel()
                if retry_task.done() and not retry_task.cancelled():
                    retry_task.exception()
                raise
            try:
                result = retry_task.result()
            except Exception as e2:
                yield _stream_failed(enc, e2)
                return
            full_text = result.get("text", "")
            final_images = result.get("images") or []
            if full_text:
                yield enc.text_delta(msg_id, 0, full_text)
        else:
            yield _stream_failed(enc, e)
            return

    if final_images:
        md = _images_to_markdown(final_images, request)
        full_text = (md + "\n" + full_text.strip()) if full_text.strip() else md

    await _save_implicit_session(implicit_conv, model, final_conv_id,
                                 final_account_id, messages_raw)
    for frame in enc.text_message_end(msg_id, 0, full_text):
        yield frame
    output = [{"id": msg_id, "type": "message", "role": "assistant", "status": "completed",
              "content": [{"type": "output_text", "text": full_text, "annotations": []}]}]
    if show_thinking and thoughts:
        output = [{"type": "reasoning", "id": new_response_id().replace("resp_", "rs_"),
                  "summary": [{"type": "summary_text", "text": thoughts}]}] + output
    usage = {"input_tokens": estimate_tokens(prompt), "output_tokens": estimate_tokens(full_text)}
    _record_usage(model, prompt, full_text, thoughts)
    yield enc.completed(output, usage)
