import json
import re
import logging

logger = logging.getLogger(__name__)

# 畸形工具调用 JSON 的降级提示。既是发给客户端的文案，也是 is_malformed_tool_result
# 的判定依据——两者共用同一个常量，避免改文案时判定悄悄失效。
MALFORMED_TOOL_NOTICE = "（模型返回的工具调用格式有误，已忽略。请重试或换用 gemini-flash。）"


# 明确的图像生成意图关键词。收窄到「确实在要图」的表达，避免误判
# （如"生成一份报告""create a plan"不该触发生图）。
# 中文：必须是画图/生成图片类；英文：必须含 image/picture/photo/drawing 等图像词。
_IMAGE_INTENT_PATTERNS = (
    "画一", "画个", "画张", "画幅", "画副", "帮我画", "给我画", "画图", "画一张", "画一幅",
    "画个图", "画张图", "画幅图", "画一只", "画只", "画头", "画条",
    "生成图片", "生成一张图", "生成图像", "生成一幅", "生成一张照片", "生成张图", "生成个图",
    "生成海报", "生成插画", "生成一张海报",
    "做一张图", "做个图", "做张图", "做一张海报", "做个海报", "做张海报", "做一张照片",
    "设计一张海报", "设计海报", "设计一张图", "设计张海报", "设计个海报", "设计一幅",
    "画一张海报", "画张海报", "画个海报", "画海报",
    "绘制", "绘一", "画出", "出一张图", "出张图", "p一张", "p个图", "做幅",
    "一张海报", "张海报", "幅海报", "来张图", "来一张图", "来个图",
    "draw a", "draw an", "draw me", "generate an image", "generate a picture",
    "generate an picture", "generate a poster", "create an image", "create a picture",
    "create a photo", "create a poster", "design a poster", "make an image",
    "make a picture", "make a poster", "an image of", "a picture of", "a photo of",
    "a poster of", "image of a", "picture of a", "poster of",
)


# "draw a" / "draw an" 自身不含图像名词，是纯前缀片段。英文里它绝大多数时候就是在
# 要图（"draw a cat" / "draw an elephant"），只有一个收窄的习语宾语闭集是例外
# （"draw a conclusion/distinction/parallel/line/..."）。用负向前瞻排除这个闭集，
# 而不是反过来要求后随图像名词——后者会把 "draw a cat" 这类最常见的英文生图请求
# 也一并排除在外，导致 has_tools 常年为 True、四个 router 全部注入工具 prompt、
# 压制 Gemini 的生图（见 app/routers/openai.py:305 的注释），是本文件曾经出现过的
# 一次过度修正，务必不要重蹈。
#
# R4 曾经把 map/maps、card/cards、line/lines 移出这张闭集，理由是它们既是习语宾语
# 也是真实可画之物（"draw a map of the kingdom"）。该改动已被线上复核实测推翻并
# 回退——不是审美偏好，是两个判错方向的代价不对称：
#
# is_image_generation_intent 只在「客户端声明了 tools」时才有效果——它决定的是要不
# 要压制/丢弃这些 tools、改走工具模拟。于是：
#   - 假阳性（习语被误判成生图意图，如 "draw a line under this discussion" 这类
#     纯习语用法）→ 客户端的 tools 被静默丢弃，agent 的工具循环无声断掉，没有报错、
#     没有日志，调用方根本不知道发生了什么。SEVERE。
#   - 假阴性（真实生图请求未被识别成生图意图）→ 工具 prompt 被注入，这一次的生图
#     可能被压制成文本回复。MILD——用户看得见，换个说法即可重试。
# 因此安全的方向永远是排除更多习语而非更少，哪怕代价是漏掉"draw a map of the
# kingdom"这类真·生图请求的召回率。map/card/line 三组必须留在闭集里，请勿再次
# 移除。
_DRAW_ARTICLE_IDIOM_OBJECTS = (
    "conclusion", "conclusions", "distinction", "distinctions", "parallel", "parallels",
    "line", "lines", "inference", "inferences", "outline", "outlines", "comparison",
    "comparisons", "analogy", "analogies", "attention", "blank", "blanks", "breath",
    "card", "cards", "salary", "crowd", "crowds", "map", "maps",
)
_DRAW_ARTICLE_RE = (
    r"\bdraw an?\b(?!\s+(?:" + "|".join(_DRAW_ARTICLE_IDIOM_OBJECTS) + r")\b)"
)


def _build_ascii_intent_re() -> re.Pattern[str]:
    """把英文模式编译成带 \\b 词边界的正则。
    裸子串匹配会在词内命中（"a photo of" 命中 "data photo of-mode"），\\b 挡掉这类噪声。

    "draw a" / "draw an" 单独处理，见 _DRAW_ARTICLE_RE 上方注释。

    alts 为空（理论上不会发生，除非关键词表被清空）时绝不能 re.compile("")——
    那会匹配任意字符串，等于把 has_tools 判定又打回「全体误判」的老路。
    """
    strong = []
    has_draw_article = False
    for p in _IMAGE_INTENT_PATTERNS:
        if not p.isascii():
            continue
        if p in ("draw a", "draw an"):
            has_draw_article = True
            continue
        strong.append(re.escape(p))

    alts = []
    if strong:
        alts.append(rf"\b(?:{'|'.join(strong)})\b")
    if has_draw_article:
        alts.append(_DRAW_ARTICLE_RE)

    if not alts:
        return re.compile(r"(?!)")  # 永不匹配，安全侧兜底
    return re.compile("|".join(alts))


_ASCII_INTENT_RE = _build_ascii_intent_re()
# 中文没有词边界概念，\b 对 CJK 无意义，保持原样的子串匹配。
_CJK_INTENT_PATTERNS = tuple(p for p in _IMAGE_INTENT_PATTERNS if not p.isascii())


def is_image_generation_intent(text: str) -> bool:
    """判断用户消息是否是明确的「生成图片」意图。
    用于：即使请求带 tools（agent 场景），只要是生图意图就跳过工具模拟、直接走生图。
    收窄匹配避免误判：单独的"生成/create/generate"不算，必须是明确的画图/生成图片表达。

    注意：调用方必须只传「最后一轮用户消息」的文本，不能传整段拍平的 prompt —— 后者
    含 system 提示词、历史轮次与 tool_result 正文，里面的图片字样并不是用户在要图，
    误判会静默丢掉客户端声明的 tools（见 app/utils/prompt.py:last_user_text）。
    """
    if not text:
        return False
    low = text.lower()
    if any(p in low for p in _CJK_INTENT_PATTERNS):
        return True
    return bool(_ASCII_INTENT_RE.search(low))


# 宽松版：图像名词 + 产出动词的组合。用于「流式分流」兜底——
# 误判只是让该请求走非流式 buffered（慢一点点），代价极小；
# 但能兜住关键词没精确覆盖的生图表达，避免漏网走真流式导致图在文字后。
_IMG_NOUNS = ("图", "图片", "图像", "海报", "插画", "照片", "壁纸", "logo", "头像", "封面",
              "image", "picture", "poster", "photo", "drawing", "illustration", "wallpaper", "avatar",
              # 严格判断（is_image_generation_intent）现在用负向前瞻排除 "draw a
              # conclusion/distinction/outline/..." 这一小撮习语闭集（见 _DRAW_ARTICLE_RE），
              # 对这些句子仍返回 False。宽松判断绝不能跟着收窄——它决定生图的加长 POST 超时
              # （180s vs 60s）与 buffered 分流，误判代价极小（多走 buffered），漏判代价是
              # 真·生图超时。补进这两个短语后，凡含 "draw a/an" 的文本（包括这些习语句）
              # has_noun+has_verb 仍必然为 True，宽松判断的结果与 efbdd1d 改动前逐例一致
              # （证据见 tests/unit/test_tools.py::TestMaybeImageGenerationIntentParity）。
              "draw a", "draw an")
_IMG_VERBS = ("画", "生成", "绘", "做", "设计", "出", "整", "来", "搞", "弄", "制作", "帮我", "给我",
              "想要", "要", "想", "需要", "求", "来一", "来个", "来张",
              "draw", "generate", "create", "make", "design", "render", "want", "need")


def maybe_image_generation_intent(text: str) -> bool:
    """宽松判断是否可能是生图意图（用于流式分流兜底，宁可多走 buffered 不漏网）。"""
    if not text:
        return False
    if is_image_generation_intent(text):
        return True
    low = text.lower()
    has_noun = any(n in low for n in _IMG_NOUNS)
    has_verb = any(v in low for v in _IMG_VERBS)
    return has_noun and has_verb


def build_tool_reminder(tools: list[dict], tool_choice=None) -> str:
    """续接轮的**轻量**工具协议重申（几百字节）。

    长会话（几十轮、跨小时）之后，模型对会话开头注入的完整文字协议的遵循度会衰减到
    失效（2026-12-04 真机：6 小时后续接轮模型声称「没有文件读写权限 / 工具配额用完」
    而拒绝按协议回 tool_use）。每轮带一行锚点把注意力拉回协议即可——**完整参数
    schema 只在会话首轮注入一份**，绝不在续接轮重复，否则几十轮续接后 Gemini 网页
    会话上下文会被协议副本撑爆。
    """
    names = []
    for tool in tools or []:
        if isinstance(tool, dict):
            fn = tool.get("function") if isinstance(tool.get("function"), dict) else tool
            if isinstance(fn, dict) and fn.get("name"):
                names.append(fn["name"])
    if not names:
        return ""

    choice_instruction = ""
    if tool_choice == "required":
        choice_instruction = " You MUST use one of the available tools."
    elif tool_choice == "none":
        choice_instruction = " Do NOT use any tools; respond with text only."
    elif isinstance(tool_choice, dict):
        forced = tool_choice.get("function", {})
        forced_name = forced.get("name", "") if isinstance(forced, dict) else ""
        if forced_name:
            choice_instruction = f" You MUST use the tool: {forced_name}."

    return (
        "[Tool protocol reminder: the FULL tool specifications (descriptions and parameter "
        f"schemas) are in the first message of this conversation. They are still in force and "
        f"you are still expected to follow them. Available tools: {', '.join(names)}."
        f"{choice_instruction}\n"
        "To CALL a tool, output a JSON object EXACTLY like this (tool_calls MUST be an array):\n"
        '{"status": "tool_use", "tool_calls": [{"name": "<tool_name>", "arguments": {<args>}}]}\n'
        "To reply with plain text instead, output:\n"
        '{"status": "text", "content": "<your reply>"}]'
    )


def build_tool_prompt(prompt: str, tools: list[dict], tool_choice=None) -> str:
    if not tools:
        return prompt

    tool_descriptions = []
    for tool in tools:
        if isinstance(tool, dict):
            func = tool.get("function", tool)
            name = func.get("name", "")
            desc = func.get("description", "")
            params = func.get("parameters", func.get("input_schema", {}))
            tool_descriptions.append(
                f"- {name}: {desc}\n  Parameters: {json.dumps(params, ensure_ascii=False)}"
            )

    tools_text = "\n".join(tool_descriptions)

    choice_instruction = ""
    if tool_choice == "required":
        choice_instruction = "You MUST use one of the available tools. "
    elif tool_choice == "none":
        choice_instruction = "Do NOT use any tools. Respond with text only. "
    elif isinstance(tool_choice, dict):
        forced_name = tool_choice.get("function", {}).get("name", "")
        choice_instruction = f"You MUST use the tool: {forced_name}. "

    system_block = (
        f"You have access to the following tools:\n{tools_text}\n\n"
        f"{choice_instruction}\n"
        "To CALL a tool, output a JSON object EXACTLY like this (tool_calls MUST be an array):\n"
        '{"status": "tool_use", "tool_calls": [{"name": "<tool_name>", "arguments": {<args>}}]}\n\n'
        "To reply with plain text instead, output:\n"
        '{"status": "text", "content": "<your reply>"}\n\n'
        "STRICT JSON RULES (follow exactly, or the call fails):\n"
        '1. Use double quotes for all keys and string values. Escape inner quotes as \\" and newlines as \\n.\n'
        "2. \"tool_calls\" is ALWAYS a JSON array [ ... ], even for a single call.\n"
        "3. \"arguments\" is a JSON object with the tool's parameters.\n"
        "4. Output ONLY the JSON (a ```json code block is allowed, nothing else).\n\n"
        "Example (calling a tool named run with a command argument):\n"
        '{"status": "tool_use", "tool_calls": [{"name": "run", "arguments": {"command": "ls -la"}}]}\n\n'
        "Example (plain text reply):\n"
        '{"status": "text", "content": "Hello, how can I help?"}'
    )

    return f"{system_block}\n\nUser message: {prompt}"


def _strip_code_fence(text: str) -> str:
    """剥离 markdown 代码块包裹：```json ... ``` 或 ``` ... ```。"""
    s = text.strip()
    if s.startswith("```"):
        # 去掉首行 ``` 或 ```json
        s = re.sub(r"^```[a-zA-Z0-9]*\s*\n?", "", s)
        if s.rstrip().endswith("```"):
            s = s.rstrip()[:-3]
    return s.strip()


def _extract_json_object(text: str) -> str | None:
    """从文本中提取第一个完整的 JSON 对象子串（括号深度扫描，处理字符串与转义）。
    用于模型在 JSON 前后夹带了解释文字的情况。"""
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]
    return None


def _normalize_tool_calls(tc) -> list | None:
    """把 tool_calls 归一成 [{"name","arguments"}] 列表；容忍单对象、容忍 arguments 是字符串。"""
    if isinstance(tc, dict):
        tc = [tc]
    if not isinstance(tc, list):
        return None
    out = []
    for item in tc:
        if not isinstance(item, dict):
            continue
        # 兼容 OpenAI 风格 {"function":{"name","arguments"}} 和简单 {"name","arguments"}
        fn = item.get("function") if isinstance(item.get("function"), dict) else item
        name = fn.get("name")
        if not name:
            continue
        args = fn.get("arguments", {})
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {"_raw": args}
        out.append({"name": name, "arguments": args if isinstance(args, dict) else {}})
    return out or None


def _try_parse(text: str) -> dict | None:
    """尝试把一段文本解析成工具/文本结构，失败返回 None。"""
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    status = parsed.get("status", "")
    # 有 tool_calls 即视为工具调用（容忍缺 status）
    if "tool_calls" in parsed or status == "tool_use":
        calls = _normalize_tool_calls(parsed.get("tool_calls"))
        if calls:
            return {"type": "tool_calls", "tool_calls": calls}
    if status == "text" and "content" in parsed:
        return {"type": "text", "content": parsed["content"]}
    # 整段就是一个工具调用对象 {"name":...,"arguments":...}
    if "name" in parsed and ("arguments" in parsed or "function" in parsed):
        calls = _normalize_tool_calls(parsed)
        if calls:
            return {"type": "tool_calls", "tool_calls": calls}
    return None


def parse_tool_response(text: str) -> dict:
    """解析模型返回的（提示词模拟的）工具调用文本，多层容错。
    Gemini Web 非原生工具模型，常输出被 markdown 包裹/夹带文字/轻微畸形的 JSON，
    逐层尝试挽救；都失败时不把畸形 JSON 当正常文本透传。"""
    if not isinstance(text, str) or not text.strip():
        return {"type": "text", "content": text or ""}

    # 1. 直接解析
    r = _try_parse(text)
    if r:
        return r
    # 2. 剥离 markdown 代码块后解析
    stripped = _strip_code_fence(text)
    if stripped != text:
        r = _try_parse(stripped)
        if r:
            return r
    # 3. 从文本中提取第一个完整 JSON 对象后解析
    candidate = _extract_json_object(stripped)
    if candidate:
        r = _try_parse(candidate)
        if r:
            return r

    # 4. 都失败：判断是否是「残缺/畸形的工具调用 JSON」——若是，不把垃圾透传给客户端
    looks_like_tool = ('"tool_use"' in text or '"tool_calls"' in text
                       or ('"name"' in text and '"arguments"' in text))
    if looks_like_tool:
        logger.warning(f"工具调用 JSON 解析失败，畸形片段不透传: {text[:120]!r}")
        return {"type": "text", "content": MALFORMED_TOOL_NOTICE}

    # 普通文本（非工具意图）原样返回
    return {"type": "text", "content": text}


def is_malformed_tool_result(parsed) -> bool:
    """判断 parse_tool_response 的结果是不是「畸形工具 JSON」的降级提示。"""
    return (
        isinstance(parsed, dict)
        and parsed.get("type") == "text"
        and parsed.get("content") == MALFORMED_TOOL_NOTICE
    )


async def parse_tool_response_with_retry(text: str, regenerate) -> dict:
    """解析工具调用文本；判定为畸形时用 ``regenerate()`` 重新取一次文本，再解析一次。

    **明确不做「截断 JSON 自动修补」**：补全一个被截断的工具调用，等于拿猜出来的参数
    去执行工具（issue #10 里那条被截断的片段就是个超长 alpha 表达式），风险远大于收益。
    宁可这一轮失败让客户端重试，也绝不猜。

    约束：
    - **最多重试一次**，不递归；首次即合法时一次都不重试（不平白加倍延迟）。
    - ``regenerate()`` 抛异常 / 返回空 / 二次仍畸形 → 一律返回**首次**结果。
      重试绝不能把一次"降级成功"变成 500。
    """
    parsed = parse_tool_response(text)
    if regenerate is None or not is_malformed_tool_result(parsed):
        return parsed

    logger.warning("工具调用 JSON 畸形，重新生成一次（仅一次，不修补截断 JSON）")
    try:
        retry_text = await regenerate()
    except Exception as e:
        logger.warning(f"工具调用重试失败，沿用首次降级结果: {e}")
        return parsed

    if not isinstance(retry_text, str) or not retry_text.strip():
        return parsed

    retried = parse_tool_response(retry_text)
    if is_malformed_tool_result(retried):
        logger.warning("工具调用重试后仍畸形，不再重试")
        return parsed
    return retried


def estimate_tokens(text: str) -> int:
    return len(text) // 4
