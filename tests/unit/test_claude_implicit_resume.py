"""Claude（/v1/messages）协议的隐式会话续接端到端（mock generate）。

Claude Code 不带会话 id、每轮重发全量历史（Anthropic 协议没有会话概念），
续接必须完全由服务端指纹匹配驱动。工具循环轮的增量是含 tool_result 块的
user 消息。
"""
import app.core.conversation_store as cs_module
import app.routers.claude as rc

_AUTH = {"x-api-key": "sk-test-key", "anthropic-version": "2023-06-01"}


def _fresh_store(monkeypatch, tmp_path):
    monkeypatch.setattr(cs_module, "DATA_DIR", tmp_path / "conversations")
    store = cs_module.ConversationStore()
    # claude.py 的续接逻辑复用 responses.py 的 _implicit_resume_lookup/_save_implicit_session，
    # 后者在 responses 模块里查 conversation_store 单例
    monkeypatch.setattr("app.routers.responses.conversation_store", store)
    return store


def _fake_generate(monkeypatch, calls, *, text, new_conversation_id, new_account_id):
    async def fake_generate(prompt, model, conversation_id="", attachments=None, gem_id=None,
                            account_id=None, extended_thinking=False):
        calls.append({"prompt": prompt, "cid": conversation_id, "account": account_id})
        return {"text": text, "conversation_id": new_conversation_id,
                "account_id": new_account_id, "images": []}
    monkeypatch.setattr(rc.gemini_client, "generate", fake_generate)
    monkeypatch.setattr(rc.gemini_client, "account_pinnable", lambda acc: True)


def _post(gem_client, messages, **extra):
    body = {"model": "gemini-pro", "max_tokens": 1024, "messages": messages, **extra}
    return gem_client.post("/v1/messages", json=body, headers=_AUTH)


def test_claude_implicit_resume_two_turns(gem_client, monkeypatch, tmp_path):
    store = _fresh_store(monkeypatch, tmp_path)
    calls = []
    _fake_generate(monkeypatch, calls, text="银鹰号3311 已记住", new_conversation_id="c_claude1",
                   new_account_id="acc-1")

    turn1 = [{"role": "user", "content": [{"type": "text", "text": "记住暗号:银鹰号3311"}]}]
    r1 = _post(gem_client, turn1)
    assert r1.status_code == 200
    assert calls[0]["cid"] == ""
    assert "记住暗号:银鹰号3311" in calls[0]["prompt"]
    assert len(store._conversations) == 1

    # 第二轮：Claude Code 重发全量历史（含 system 不变也照发），增量是 tool_result 块
    turn2 = turn1 + [
        {"role": "assistant", "content": [{"type": "text", "text": "银鹰号3311 已记住"}]},
        {"role": "user", "content": [{"type": "tool_result",
                                      "content": [{"type": "text", "text": "工具输出 ABC"}]}]},
    ]
    r2 = _post(gem_client, turn2, tools=[{"name": "read_file", "description": "d",
                                          "input_schema": {"type": "object", "properties": {}}}],
               stream=True)
    body = "".join(r2.iter_text()) if hasattr(r2, "iter_text") else r2.text
    assert r2.status_code == 200
    assert calls[1]["cid"] == '["c_claude1", null, null]'   # 续接同一上游会话
    assert "[Tool result: 工具输出 ABC]" in calls[1]["prompt"]  # 只发增量
    assert calls[1]["account"] == "acc-1"


def test_claude_implicit_resume_plain_text_turn(gem_client, monkeypatch, tmp_path):
    store = _fresh_store(monkeypatch, tmp_path)
    calls = []
    _fake_generate(monkeypatch, calls, text="好的", new_conversation_id="c_claude2",
                   new_account_id="acc-2")

    turn1 = [{"role": "user", "content": "记住:我的暗号是金鲤7788"}]
    r1 = _post(gem_client, turn1)
    assert r1.status_code == 200
    assert len(store._conversations) == 1

    turn2 = turn1 + [{"role": "assistant", "content": "好的"},
                     {"role": "user", "content": "我的暗号是什么?"}]
    r2 = _post(gem_client, turn2)
    assert r2.status_code == 200
    assert calls[1]["cid"] == '["c_claude2", null, null]'
    assert calls[1]["prompt"].strip() == "我的暗号是什么?"
    # 响应仍是标准 Anthropic 形态
    assert r2.json()["content"][0]["type"] == "text"


def test_claude_no_resume_for_unrelated_history(gem_client, monkeypatch, tmp_path):
    _fresh_store(monkeypatch, tmp_path)
    calls = []
    _fake_generate(monkeypatch, calls, text="答", new_conversation_id="c_claude3",
                   new_account_id="acc-3")

    r1 = _post(gem_client, [{"role": "user", "content": "任务甲"}])
    assert r1.status_code == 200
    r2 = _post(gem_client, [{"role": "user", "content": "任务乙"}])
    assert r2.status_code == 200
    assert calls[1]["cid"] == ""            # 不相关历史：不续接
    assert "任务乙" in calls[1]["prompt"]
