"""Responses 协议的隐式会话续接端到端（mock generate）。

红线：
1. 第一轮必须新开会话（conversation_id 传 ""、prompt 为全量渲染）；
2. 第二轮（全量历史重发）必须钉回同一上游会话（conversation_id = 上一轮返回值、
   只发增量、账号钉回），且响应行为与现行协议完全一致；
3. 任何不匹配/换模型都必须退回现行「全量历史新开会话」，零损害。
"""
import app.core.conversation_store as cs_module
import app.routers.responses as rr

_AUTH = {"Authorization": "Bearer sk-test-key"}


def _fresh_store(monkeypatch, tmp_path):
    """把 responses 路由用的 conversation_store 单例换成 tmp_path 下的空库，防污染真目录。"""
    monkeypatch.setattr(cs_module, "DATA_DIR", tmp_path / "conversations")
    store = cs_module.ConversationStore()
    monkeypatch.setattr("app.routers.responses.conversation_store", store)
    return store


def _fake_generate(monkeypatch, calls, *, text, new_conversation_id, new_account_id):
    """mock generate：记录调用参数，永远返回指定的会话续接点。

    注意内层参数名不能与 new_* 闭包变量重名（否则第一轮 conversation_id="" 会把
    返回的续接点也遮蔽成空串，恰好把 _save_implicit_session 的空 cid 跳过路径踩中）。
    """
    async def fake_generate(prompt, model, conversation_id="", attachments=None, gem_id=None,
                            account_id=None, extended_thinking=False):
        calls.append({"prompt": prompt, "cid": conversation_id, "account": account_id})
        return {"text": text, "conversation_id": new_conversation_id,
                "account_id": new_account_id, "images": []}
    monkeypatch.setattr(rr.gemini_client, "generate", fake_generate)
    # 续接判定要钉回账号：mock 掉账号可用性检查
    monkeypatch.setattr(rr.gemini_client, "account_pinnable", lambda acc: True)


def test_implicit_resume_two_turns_same_gemini_conversation(gem_client, monkeypatch, tmp_path):
    store = _fresh_store(monkeypatch, tmp_path)
    calls = []
    _fake_generate(monkeypatch, calls, text="蓝鲸号已记住", new_conversation_id="c_fakecid1",
                   new_account_id="acc-1")

    turn1 = [{"role": "user", "content": "记住暗号:蓝鲸号5749"}]
    r1 = gem_client.post("/v1/responses", json={"model": "gemini-pro", "input": turn1}, headers=_AUTH)
    assert r1.status_code == 200
    assert calls[0]["cid"] == ""                       # 第一轮：新开会话
    assert "记住暗号:蓝鲸号5749" in calls[0]["prompt"]  # 全量渲染
    assert "蓝鲸号已记住" in r1.text
    assert len(store._conversations) == 1              # 落了隐式会话
    conv = next(iter(store._conversations.values()))
    assert conv.gemini_conv_id == "c_fakecid1" and conv.account_id == "acc-1"
    assert len(conv.request_hashes) == 1

    # 第二轮：客户端重发全量历史（上轮 user + assistant 回显 + 新 user）
    turn2 = turn1 + [{"role": "assistant", "content": "蓝鲸号已记住"},
                     {"role": "user", "content": "我的暗号是什么?"}]
    r2 = gem_client.post("/v1/responses", json={"model": "gemini-pro", "input": turn2}, headers=_AUTH)
    assert r2.status_code == 200
    assert calls[1]["cid"] == '["c_fakecid1", null, null]'             # 续接同一上游会话
    assert calls[1]["prompt"].strip() == "我的暗号是什么?"  # 只发增量
    assert calls[1]["account"] == "acc-1"              # 钉回服务上一轮的账号
    assert "蓝鲸号已记住" in r2.text                    # 响应行为与现行一致


def test_implicit_resume_codex_tool_loop(gem_client, monkeypatch, tmp_path):
    """Codex 工具循环：增量末条是 function_call_output 拍平成的 role=tool 消息。"""
    store = _fresh_store(monkeypatch, tmp_path)
    calls = []
    _fake_generate(monkeypatch, calls, text='{"status": "tool_use", "tool_calls": [{"name": "run", "arguments": {}}]}',
                   new_conversation_id="c_fakecid2", new_account_id="acc-2")

    turn1 = [{"role": "user", "content": "列出文件"}]
    r1 = gem_client.post("/v1/responses", json={
        "model": "gemini-pro", "input": turn1,
        "tools": [{"type": "function", "name": "run", "description": "d",
                   "parameters": {"type": "object", "properties": {}}}],
    }, headers=_AUTH)
    assert r1.status_code == 200

    turn2 = turn1 + [
        {"type": "message", "role": "assistant", "content": "(called tool run with arguments {})"},
        {"type": "function_call_output", "output": "a.txt b.txt"},
    ]
    r2 = gem_client.post("/v1/responses", json={
        "model": "gemini-pro", "input": turn2,
        "tools": [{"type": "function", "name": "run", "description": "d",
                   "parameters": {"type": "object", "properties": {}}}],
    }, headers=_AUTH)
    assert r2.status_code == 200
    assert calls[1]["cid"] == '["c_fakecid2", null, null]'
    # 只发增量 + 轻量协议提醒（长会话遵循度衰减的对策，见 build_tool_reminder）
    assert calls[1]["prompt"].endswith("Tool result: a.txt b.txt")
    assert "Tool protocol reminder" in calls[1]["prompt"]
    assert "run" in calls[1]["prompt"]                      # 提醒里有工具名
    assert len(calls[1]["prompt"]) < 1200                   # 提醒必须是轻量的，不是完整协议


def test_implicit_resume_not_matched_falls_back_to_new_conversation(gem_client, monkeypatch, tmp_path):
    """完全不相关的历史 / 中途换模型 / 截断历史：一律退回全量历史新开会话。"""
    _fresh_store(monkeypatch, tmp_path)
    calls = []
    _fake_generate(monkeypatch, calls, text="答", new_conversation_id="c_cidA", new_account_id="acc-A")

    turn1 = [{"role": "user", "content": "任务A的第一轮"}]
    r1 = gem_client.post("/v1/responses", json={"model": "gemini-pro", "input": turn1}, headers=_AUTH)
    assert r1.status_code == 200

    # 另一个不相关任务：不得续接 cid-A
    other = [{"role": "user", "content": "任务B的第一轮"}]
    r2 = gem_client.post("/v1/responses", json={"model": "gemini-pro", "input": other}, headers=_AUTH)
    assert r2.status_code == 200
    assert calls[1]["cid"] == ""
    assert calls[1]["prompt"].count("任务B的第一轮") == 1

    # 中途换模型：网页会话绑定模型，必须新开
    turn2 = turn1 + [{"role": "assistant", "content": "答"}, {"role": "user", "content": "继续"}]
    r3 = gem_client.post("/v1/responses", json={"model": "gemini-flash", "input": turn2}, headers=_AUTH)
    assert r3.status_code == 200
    assert calls[2]["cid"] == ""

    # 历史被客户端压缩/截断（前缀失配）：退回全量
    turn3 = [{"role": "user", "content": "（压缩后的新历史）"}, {"role": "user", "content": "继续"}]
    r4 = gem_client.post("/v1/responses", json={"model": "gemini-pro", "input": turn3}, headers=_AUTH)
    assert r4.status_code == 200
    assert calls[3]["cid"] == ""


def test_implicit_resume_stream_buffers_then_resumes(gem_client, monkeypatch, tmp_path):
    """流式 + tools（buffered 路径）同样落隐式会话，第二轮续接。"""
    store = _fresh_store(monkeypatch, tmp_path)
    calls = []
    _fake_generate(monkeypatch, calls, text="你好！有什么我可以帮你的吗？",
                   new_conversation_id="c_fakecid3", new_account_id="acc-3")

    tools = [{"type": "function", "name": "read_file", "description": "d",
              "parameters": {"type": "object", "properties": {}}}]
    turn1 = [{"role": "user", "content": "你好"}]
    with gem_client.stream("POST", "/v1/responses", json={
        "model": "gemini-pro", "input": turn1, "stream": True, "tools": tools,
    }, headers=_AUTH) as r:
        body1 = "".join(r.iter_text())
    assert "response.completed" in body1
    assert len(store._conversations) == 1

    turn2 = turn1 + [{"role": "assistant", "content": "你好！有什么我可以帮你的吗？"},
                     {"role": "user", "content": "再见"}]
    with gem_client.stream("POST", "/v1/responses", json={
        "model": "gemini-pro", "input": turn2, "stream": True, "tools": tools,
    }, headers=_AUTH) as r:
        body2 = "".join(r.iter_text())
    assert "response.completed" in body2
    assert calls[1]["cid"] == '["c_fakecid3", null, null]'
    assert calls[1]["prompt"].endswith("再见")
    assert "Tool protocol reminder" in calls[1]["prompt"]
