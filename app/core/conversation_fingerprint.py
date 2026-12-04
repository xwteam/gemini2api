"""隐式会话续接：按 messages 逐条渲染哈希做前缀匹配。

agent 客户端（Claude Code / Codex / Antigravity 经各类网关）不带本服务的非标准
``conversation_id``，只按各自协议每轮重发全量历史。本模块把这些历史变成可匹配的
指纹，让 responses.py / claude.py 像显式 conversation_id 那样自动钉回上一轮的上游
Gemini 会话，只发增量，不再每轮新开一个网页会话（新会话 + 全量历史大首消息更容易
触发上游风控，也留下大量重复的网页会话）。

指纹 = 每条消息经 build_prompt_from_messages 渲染出的文本的 sha256。渲染逐条独立，
单条渲染与全量渲染中该条的贡献一致；三种协议的 messages_raw 最终都过同一个渲染器，
指纹天然同构（OpenAI 的 tool_calls 同级字段与 Anthropic 的 tool_use 块渲染成同一
"[Tool call: …]" 文本，Codex 的 function_call/function_call_output item 也已被
parse_responses_input 拍平）。

匹配语义（resume_delta + ConversationStore.find_implicit_resume）：
新请求 == 存储的上一轮请求哈希链（真前缀）+ 中间段（≤ MAX_REDISPLAY 条 assistant，
**内容不校验**）+ 末尾恰一条 user / tool / function 增量。

中间的 assistant 段不参与哈希校验的原因：它只是客户端把我们上一轮回复回显回来，
续接时本来就不会被发出去；且不校验内容不降低安全性——误续接的门槛落在「完整历史
链前缀匹配」上，等价于显式 conversation_id 的安全模型（知道全部历史 = 本来就能重放）。

回退安全：任何不匹配（历史被截断/压缩、并行任务、更换模型、服务重启丢 store）都
返回 None，调用方保持现行「全量历史、新开会话」行为，零损害。
"""
import hashlib

from app.utils.prompt import build_prompt_from_messages

# 中间段（上一轮 assistant 回显）最多容忍的条数；超过视为非常规形态，回退新会话。
# 正常 agent 循环每轮新增 1 条 assistant 回显（并行工具调用的多个 call 并在同一条
# assistant 消息里）；多轮不回显 tool 结果的客户端也最多积累几条。
MAX_REDISPLAY = 3


def render_message(msg: dict) -> str:
    """单条消息经 build_prompt_from_messages 的渲染文本。

    渲染器逐条独立（"Human: …" / "Assistant: …" / "Tool result: …"），因此单条渲染
    与全量渲染中该条的产出逐字节一致，指纹与首轮全量上下文自然同构。
    """
    return build_prompt_from_messages([msg])


def history_hashes(messages_raw: list[dict]) -> list[str]:
    """逐条渲染哈希链。渲染异常时返回 []（安全侧：不匹配，回退新会话）。"""
    out = []
    try:
        for msg in messages_raw:
            text = render_message(msg)
            if not isinstance(text, str):
                return []
            out.append(hashlib.sha256(text.encode("utf-8")).hexdigest())
    except Exception:
        return []
    return out


def resume_delta(stored_hashes: list[str], new_messages_raw: list[dict]) -> str | None:
    """隐式续接的形态判定与增量提取。

    前置条件（调用方 ConversationStore.find_implicit_resume 已验证）：新请求的哈希链
    以 stored_hashes 为真前缀且更长。本函数只判定「前缀之后的形态」：
    - 中间段 ≤ MAX_REDISPLAY 条且全是 assistant/model（上一轮的回显，续接时被丢弃）；
    - 末尾增量是以下二者之一：
      a) 恰一条 user 消息（普通多轮 / Anthropic 系 tool_result 在 user 消息里）；
      b) 连续 1~N 条 tool/function 消息 —— **并行工具调用**一轮会带回显多个调用的
         assistant（落在中间段）加多条 output，只认「恰一条」会把每个并行轮踢回新会话
         （实测 Codex 的蓝桥杯任务在两个并行轮各断链一次）。多条增量逐条渲染后用
         "\\n\\n" 拼接，与全量渲染中这几条消息的连续形态逐字一致。

    返回增量发送文本（user 单条剥掉 "Human: " 角色前缀）；形态不符或增量为空白时
    返回 None（调用方回退全量历史新开会话）。
    """
    n = len(stored_hashes)
    if n == 0 or len(new_messages_raw) <= n:
        return None
    tail = new_messages_raw[n:]

    if tail[-1].get("role") == "user":
        delta_msgs, mids = tail[-1:], tail[:-1]
    else:
        # 从尾部向前收集连续的 tool/function 增量；收到非 tool 为止
        k = len(tail)
        while k > 0 and tail[k - 1].get("role") in ("tool", "function"):
            k -= 1
        delta_msgs, mids = tail[k:], tail[:k]
        if not delta_msgs:
            return None

    if len(mids) > MAX_REDISPLAY:
        return None
    for m in mids:
        if m.get("role") not in ("assistant", "model"):
            return None

    delta = "\n\n".join(render_message(m) for m in delta_msgs)
    if len(delta_msgs) == 1 and delta.startswith("Human: "):
        delta = delta[len("Human: "):]
    return delta if delta.strip() else None
