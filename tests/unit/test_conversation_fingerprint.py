"""conversation_fingerprint 的渲染一致性与匹配语义。

红线：单条渲染必须与全量渲染中该条的产出逐字节一致（指纹同构性的根基）；
所有形态不符/截断/无增长的情形必须返回 None（安全侧回退新会话）。
"""
from app.core.conversation_fingerprint import history_hashes, render_message, resume_delta
from app.utils.prompt import build_prompt_from_messages


def test_single_render_equals_full_contribution():
    msgs = [
        {"role": "system", "content": "你是助手"},
        {"role": "user", "content": "你好"},
        {"role": "assistant", "content": "回答", "tool_calls": [
            {"function": {"name": "run", "arguments": '{"cmd": "ls"}'}}]},
        {"role": "tool", "content": "file_a file_b"},
    ]
    full = build_prompt_from_messages(msgs)
    per_msg = "\n\n".join(render_message(m) for m in msgs)
    assert full == per_msg


def test_hashes_stable_and_sensitive():
    h1 = history_hashes([{"role": "user", "content": "你好"}])
    h2 = history_hashes([{"role": "user", "content": "你好"}])
    assert h1 == h2 and len(h1[0]) == 64
    assert h1 != history_hashes([{"role": "user", "content": "你好!"}])
    # content 块形态与字符串形态语义相同时渲染一致 → 指纹一致
    assert history_hashes([{"role": "user", "content": [{"type": "text", "text": "你好"}]}]) == h1


def test_resume_delta_plain_user_turn():
    stored = history_hashes([{"role": "user", "content": "第一轮"}])
    new_msgs = [{"role": "user", "content": "第一轮"},
                {"role": "assistant", "content": "答"},
                {"role": "user", "content": "第二轮问题"}]
    assert resume_delta(stored, new_msgs) == "第二轮问题"


def test_resume_delta_codex_tool_loop():
    """Codex 形态：增量末条是 role=tool 的工具输出（function_call_output 拍平产物）。"""
    stored = history_hashes([{"role": "user", "content": "列出文件"},
                             {"role": "assistant", "content": "(called tool run with arguments {})"},
                             {"role": "tool", "content": "a.txt"}])
    new_msgs = stored and [
        {"role": "user", "content": "列出文件"},
        {"role": "assistant", "content": "(called tool run with arguments {})"},
        {"role": "tool", "content": "a.txt"},
        {"role": "assistant", "content": "这是 a.txt 的内容：[Tool result: a.txt]"},
        {"role": "tool", "content": "FILE_CONTENT_ABC"},
    ]
    assert resume_delta(stored, new_msgs) == "Tool result: FILE_CONTENT_ABC"


def test_resume_delta_parallel_tool_calls():
    """并行工具调用：一轮回显 1 条 assistant（含多个 call）+ 连续多条 tool output。

    实测（Codex 蓝桥杯任务）此前形态判定只认「末尾恰一条增量」，每个并行轮都被
    踢回新会话、把任务断成多段；放宽为连续多条 tool 增量后必须能续上。
    """
    stored = history_hashes([{"role": "user", "content": "查一下"},
                             {"role": "assistant", "content": "(called tool run with arguments {})"},
                             {"role": "tool", "content": "out1"}])
    new_msgs = [
        {"role": "user", "content": "查一下"},
        {"role": "assistant", "content": "(called tool run with arguments {})"},
        {"role": "tool", "content": "out1"},
        {"role": "assistant", "content": "(called tool load_deps …)(called tool run …)"},
        {"role": "tool", "content": "DEPS_OK"},
        {"role": "tool", "content": "CMD_OUT"},
        {"role": "tool", "content": "THIRD_OUT"},
    ]
    assert resume_delta(stored, new_msgs) == (
        "Tool result: DEPS_OK\n\nTool result: CMD_OUT\n\nTool result: THIRD_OUT")


def test_resume_delta_claude_tool_result_block():
    """Claude 形态：增量是含 tool_result 块的 user 消息，渲染后剥掉 Human: 前缀。"""
    stored = history_hashes([{"role": "user", "content": "查一下"}])
    new_msgs = [{"role": "user", "content": "查一下"},
                {"role": "assistant", "content": [
                    {"type": "text", "text": "好的"},
                    {"type": "tool_use", "name": "read_file", "input": {"path": "/x"}}]},
                {"role": "user", "content": [
                    {"type": "tool_result", "content": "文件内容"}]}]
    delta = resume_delta(stored, new_msgs)
    assert "[Tool result: 文件内容]" in delta
    assert not delta.startswith("Human: ")


def test_resume_delta_rejects_bad_shapes():
    base = [{"role": "user", "content": "第一轮"},
            {"role": "assistant", "content": "答"},
            {"role": "user", "content": "第二轮"}]
    stored = history_hashes(base)

    # 无增长（重放同一轮）
    assert resume_delta(stored, base) is None
    # 增量末条是 assistant
    assert resume_delta(stored, base + [{"role": "assistant", "content": "x"}]) is None
    # 中间段里混进了 user（非常规形态，不猜）
    assert resume_delta(stored, base + [{"role": "user", "content": "y"},
                                        {"role": "assistant", "content": "x"},
                                        {"role": "user", "content": "z"}]) is None
    # 中间段超过 MAX_REDISPLAY 条
    long_mid = base + [{"role": "assistant", "content": f"r{i}"} for i in range(5)] \
        + [{"role": "user", "content": "新"}]
    assert resume_delta(stored, long_mid) is None
    # 增量空白
    assert resume_delta(stored, base + [{"role": "user", "content": "   "}]) is None
    # 空存储链
    assert resume_delta([], base) is None


def test_tool_reminder_is_lightweight_and_anchoring():
    """续接轮的协议提醒:短(几百字节,不是完整 schema)、含工具名、含两种 JSON 形状、
    含强制工具约束;无工具时为空。完整协议只在首轮注入,续接轮重复会撑爆会话上下文。"""
    from app.utils.tools import build_tool_reminder
    tools = [
        {"type": "function", "name": "read_file", "description": "Read a file",
         "parameters": {"type": "object", "properties": {"path": {"type": "string"},
                                                          "x": "y" * 400}}},
        {"type": "function", "name": "exec_command", "description": "Run",
         "parameters": {"type": "object", "properties": {}}},
    ]
    r = build_tool_reminder(tools)
    assert 0 < len(r) < 700                     # 轻量:远小于完整 schema
    assert "read_file" in r and "exec_command" in r
    assert '"status": "tool_use"' in r and '"status": "text"' in r
    forced = build_tool_reminder(tools, {"function": {"name": "read_file"}})
    assert "You MUST use the tool: read_file." in forced
    assert build_tool_reminder([]) == ""
