# API 文檔

本文檔詳細說明 Gemini2API 的所有 API 端點、請求格式和回應格式。

## 認證

所有 API 請求都需要有效的 API Key。支援請求標頭與查詢參數共 5 條認證通道（含 Gemini 官方 SDK 標準的 `x-goog-api-key` 請求標頭與 `?key=` 查詢參數，以及歷史相容的 `?token=` 查詢參數）：

**方式 1：Authorization Header（推薦）**
```bash
curl -H "Authorization: Bearer sk-your-api-key" http://localhost:5918/...
```

**方式 2：x-api-key Header**
```bash
curl -H "x-api-key: sk-your-api-key" http://localhost:5918/...
```

**方式 3：x-goog-api-key Header（Gemini 官方 SDK）**
```bash
curl -H "x-goog-api-key: sk-your-api-key" http://localhost:5918/...
```

**方式 4：`?key=` 查詢參數（Gemini 官方 SDK）**
```bash
curl "http://localhost:5918/...?key=sk-your-api-key"
```

### 認證通道優先級與注意事項

- **通道優先級（共 5 條）**：`Authorization: Bearer` → `x-api-key` → `?token=` → `x-goog-api-key` → `?key=`。
  - 前三條為歷史通道，順序保持不變；新增的 `x-goog-api-key` 與 `?key=`（Gemini 官方 SDK 標準認證方式）只在前三條都沒給出金鑰時才兜底讀取，不會打斷「SDK 裡填佔位金鑰 + 真正金鑰放 `?token=`」的既有接法。
- **管理介面限制**：管理介面 `/admin/*` **不認** `x-goog-api-key` 與 `?key=` 這兩條新通道，只認前三條（`Authorization: Bearer`、`x-api-key`、`?token=`）。
- **安全提醒**：把金鑰放在查詢參數裡（`?key=` / `?token=`）時，金鑰可能出現在反向代理與容器的存取日誌裡，建議優先使用請求標頭傳遞金鑰。

> **注意：** API Key 在首次啟動時自動生成，格式為 `sk-` 前綴 + 32 位隨機字元。

### 兩種可用的金鑰

| 類型 | 來源 | 能存取 | 計數 |
|------|------|--------|------|
| `API_KEY`（`.env`） | 首次啟動自動生成，或自行設定 | 業務 API + `/admin/*`（未單獨設定 `ADMIN_API_KEY` 時） | 不計 |
| 存取金鑰 | 管理員在面板「存取金鑰」頁或 `POST /admin/access-keys` 簽發 | **只有業務 API**，存取不到 `/admin/*` | 每個請求 +1 |

存取金鑰是**附加**的一層：`API_KEY` 始終保有全部權限，一把存取金鑰都不簽發時認證行為與舊版完全一致。存取金鑰可以各自帶有效期、請求數上限、綁定帳號與允許模型，詳見 `POST /admin/access-keys`。

存取金鑰失效時的狀態碼：已停用／已到期／已超額都回傳 401，回應內文裡的 `message` 會說明具體原因。

## 路徑說明

自 v1.6.4 起，每家介面同時支援兩套路徑：

**帶前綴路徑（三家明確區分）：**
- OpenAI：`/openai/v1`
- Claude：`/claude/v1`
- Gemini：`/gemini/v1beta`

**標準裸路徑（v1.6.4 新增，主流 SDK 填 base_url 無需加後綴開箱即用）：**
- OpenAI：`/v1/chat/completions`、`/v1/models`
- Claude：`/v1/messages`、`/v1/messages/count_tokens`
- Gemini：`/v1beta/models/{model}:generateContent`、`:streamGenerateContent`、`/v1beta/models`

> **單個模型**（v1.6.50 起）：`GET /v1/models/{model}`（同樣掛在 `/openai/v1` 下）按 OpenAI 格式回傳單個模型物件，口徑與列表一致；不在列表裡回 404 `model_not_found`，供 OpenAI SDK 的 `models.retrieve` 使用。

> **重要：** 裸 `/v1/models` 回傳 OpenAI 格式（同一路徑無法同時回傳兩種格式）；需要 Claude 格式的模型列表請用 `/claude/v1/models`。

## 🧠 模型與思考檔位

| 列出的真實名字 | 網頁名字 | 定位 | 可用的舊名／別名 |
|------|------|------|------|
| `gemini-auto` | Auto | 自動選擇 | `gemini-flash-lite` |
| `gemini-4-hydrogen` | 4 Hydrogen | 日常 | `gemini-flash`、`gemini-hydrogen` |
| `gemini-4-neon` | 4 Neon | 深度分析 | `gemini-pro`、`gemini-neon` |
| `gemini-4-carbon` | 4 Carbon（11-24 前叫 `4 Argon`） | 程式碼與複雜任務；**帳號心跳有該模型時才列出** | `gemini-argon`、`gemini-4-argon`、`gemini-carbon` |

- **隨帳號心跳動態列出網頁真實名字**：每個帳號的心跳會直接取回網頁上的真實模型名（`gemini-` + slug），跨帳號取聯集並保留心跳返回順序；`gemini-4-carbon` 等非基礎模型只在至少一個帳號心跳確實回報時才列出。Google 改名或上新模型後會自動跟著變，不用升級服務。
  - **舊名與改名歷史繼續可用（隱藏別名，不再列出）**：`gemini-pro` / `gemini-flash` / `gemini-flash-lite` / `gemini-argon` / `gemini-4-argon` 以及不帶版本號的類別名（`gemini-neon` / `gemini-hydrogen` / `gemini-carbon`，Auto 本身無版本號）皆可照常呼叫（回應裡的 `model` 欄位維持回顯請求傳入的名字）。心跳給過的舊真實名字也會持久化保存在 `data/` 中（如 `data/model-names.json`），重啟不丟，將來 Google 再改名時舊真實名字仍可繼續呼叫。
  - **冷啟動兜底**：服務剛啟動、還沒有任何帳號心跳成功時，模型列表暫時顯示 `gemini-pro` / `gemini-flash` / `gemini-flash-lite`（不會空列表），拿到心跳後切換為網頁真實名字。
- **`gemini-flash-thinking` 已下線**：它只是「flash + 思考模式」的假模型，思考現在是每個模型都有的檔位（見下）。為相容舊客戶端，`gemini-flash-thinking`、`gemini-2.5-flash-thinking`、`gemini-2.0-flash-thinking` 以及內部名 `gemini-3-flash-thinking*` **仍然可以呼叫**（隱藏別名，等同 `gemini-4-hydrogen` / `gemini-flash`），只是不再出現在任何模型清單裡；想要思考內容請改傳檔位參數。 例外：存取金鑰的「允許模型」裡勾過 `gemini-flash-thinking` 的，這把金鑰取得的模型清單裡仍會列出它（免得只勾了它的舊金鑰拿到空清單），新簽發的金鑰請改選 `gemini-4-hydrogen`（寫舊名 `gemini-flash` 也完全互通）。⚠️ 行為變化：舊客戶端不傳檔位呼叫 `gemini-flash-thinking` 時，v1.6.42 會回傳思考內容，現在不再回傳（未請求的思考一律不回傳）。
- **思考三檔**：`low` / `medium` / `high`，對應網頁上的低 / 中 / 高三檔（實測 `high` 想得最深、也最慢；`low` 與 `medium` 的差別在實測裡分不太開）。
- **預設檔 `low`**：客戶端**沒指定檔位**時（沒傳思考參數的，和要了思考但沒說幾檔的），使用「預設思考檔位」（環境變數 `DEFAULT_THINKING_LEVEL`，或面板「設定 → 思考」，儲存即時生效、無需重啟），出廠 `low`。
  - ⚠️ **速度代價**：實測預設 `low` 比不思考**平均每個請求多約 5 秒**（flash 簡單題 6.5 / 8.8 秒 → 8.6 / 16.6 秒）。最重視速度就把預設檔設成 **`off`**（不思考、最快，與舊版不傳參數時送往上游的請求完全一樣）。前置代理有首位元組逾時的（如 EdgeOne 免費版 15 秒）尤其要留意非流式請求。串流請求也有代價：沒提思考的請求，依預設檔位開啟的思考不回傳，**正文要等思考完成才開始輸出**（期間只有保活幀，連線不會被代理切斷），pro 遇到需要推理的題目 `low` 檔實測總耗時 36～47 秒 —— 對首字延遲敏感就用 `off`。⚠️ `off`（以及預設檔本身）管的是**沒指定檔位**的請求：沒傳思考參數的，和要了思考但沒說幾檔的（Claude Code 出廠請求就是這種，所以 Claude Code 預設也跟隨預設檔）。客戶端**明確指定了檔位**的（Codex / Cursor 選了 low/medium/high、Anthropic 給了 `budget_tokens`、Claude Code `/effort max` 等）預設檔管不到；要所有請求都不思考（真正最快），請關閉下方的總開關 `EXTENDED_THINKING_ENABLED=false`。
  - 客戶端**完全沒提思考**時，依預設檔替它開的思考**只用於生成，絕不回傳**：回應裡不會多出 `reasoning_content` / `thinking` 區塊 / 思考 part，結構與不思考時逐欄位一致（嚴格校驗的客戶端不會因此報錯）。客戶端**要了思考**（不論有沒有給檔位）才回傳思考內容（Gemini 原生仍只看 `includeThoughts`）。預設檔是 `off` 時，「要了思考但沒給檔位」的請求也不思考，自然沒有思考可回傳。
- **Claude Code**（新版）：每個請求都帶 `adaptive` + `effort: high`（high 是 Claude Code 的出廠值，不換檔時每個請求都是它），所以預設跟隨這裡的預設檔（出廠 low，速度優先）；想讓某個會話想得更深，在 Claude Code 裡執行 `/effort max`（或 `xhigh`）→ high；`/effort low` / `medium` 也照檔。
- **總開關** `EXTENDED_THINKING_ENABLED=false`：一律不思考，連客戶端明確要求的思考也忽略，這才是**真正最快**的模式。面板「設定 → 思考 →「允許思考（總開關）」」裡一直顯示、儲存即時生效；與「預設思考檔位」的分工：預設檔位管沒指定檔位的請求（含 Claude Code 出廠請求），總開關連明確指定了檔位的也管。
- 面板「模型測試」頁改用**檔位選擇**（低 / 中 / 高，預設低）取代原本的「思考」勾選框，所選檔位以 `reasoning_effort` 送出，思考過程顯示在回答上方。 另有「依預設檔位（不傳參數）」一項：不帶 `reasoning_effort`，與一般客戶端走同一條路，可用來實測設定中「預設思考檔位」（含 `off`）的實際速度（思考內容依規定不回傳）。

各協議的檔位寫法（**沒指定檔位則使用預設檔**；完全沒提思考的請求，思考不回傳）：

| 協議 | 參數 | 取值 → 檔位 |
|------|------|------|
| OpenAI `/v1/chat/completions` | `reasoning_effort` | `low` / `medium` / `high`；`minimal` → low，`xhigh` → high；`none` → 不思考；認不出的值 → 跟隨預設檔（不報錯） |
| OpenAI `/v1/responses` | `reasoning.effort`（或頂層 `reasoning_effort`） | 同上 |
| 模型名後綴（v1.6.52 起，OpenAI chat / Responses / Anthropic 通用） | `gemini-pro@think=high` | `@think=` 後接 `none` / `low` / `medium` / `high`（同上別名）；後綴**優先於**請求體裡的思考參數，給只能填模型名的客戶端用 |
| Anthropic `/v1/messages` | `thinking` | `{"type":"enabled","budget_tokens":N}`：`N<2048` → low，`2048–4095` → medium，`≥4096` → high；`{"type":"adaptive"}` 或 budget 無效 → 看 `output_config.effort`：`low` / `medium` 照檔，`xhigh` / `max` → high，`high`（Claude Code 出廠值，視同沒專門選檔）或沒給 → 跟隨預設檔；`{"type":"disabled"}` → 不思考；認不出的 `type` 視同沒傳 |
| Gemini 原生 `generateContent` / `streamGenerateContent` | `generationConfig.thinkingConfig` | `thinkingLevel`：`LOW` / `MEDIUM` / `HIGH`（`MINIMAL` → low，未指定 → 跟隨預設檔）；`thinkingBudget`：`0` → 不思考，`-1`（自動）→ 跟隨預設檔，`>0` 按 2048 / 4096 切點分檔；兩者都給時以 `thinkingLevel` 為準；只給 `includeThoughts: true` → 跟隨預設檔；`includeThoughts: true` 才在回應裡回傳思考（`"thought": true` 的 part） |

## OpenAI 相容 API（`/openai/v1`）

### GET /models

列出所有可用模型。

**請求：**
```bash
curl http://localhost:5918/openai/v1/models \
  -H "Authorization: Bearer sk-your-api-key"
```

**回應：**
```json
{
  "object": "list",
  "data": [
    {
      "id": "gemini-auto",
      "object": "model",
      "created": 1715970000,
      "owned_by": "gemini"
    },
    {
      "id": "gemini-4-hydrogen",
      "object": "model",
      "created": 1715970000,
      "owned_by": "gemini"
    },
    {
      "id": "gemini-4-neon",
      "object": "model",
      "created": 1715970000,
      "owned_by": "gemini"
    },
    {
      "id": "gemini-4-carbon",
      "object": "model",
      "created": 1715970000,
      "owned_by": "gemini"
    }
  ]
}
```

> 💡 **模型選擇建議**：四個模型對應不同的速度／品質權衡（清單隨帳號心跳顯示網頁真實名字；舊名 `gemini-flash`、`gemini-pro`、`gemini-flash-lite`、`gemini-argon` 仍可作為隱藏別名繼續呼叫）：
> - `gemini-4-hydrogen`（對應網頁 4 Hydrogen，舊名 `gemini-flash`）：日常主力，速度快（回應約 4-5 秒），適合 **agent / 高頻 / 高並發**場景，建議作為預設選擇。
> - `gemini-4-carbon`（對應網頁 4 Carbon，11-24 前叫 4 Argon，舊名 `gemini-argon`）：面向程式碼與複雜任務；只有帳號心跳確實回報該模型時才會出現在清單裡。
> - `gemini-auto`（對應網頁 Auto，舊名 `gemini-flash-lite`）：自動選擇、最輕量最快的檔位，Pro/Flash 被限額時可作為可用兜底。
> - `gemini-4-neon`（對應網頁 4 Neon，舊名 `gemini-pro`）：深度分析、品質最高但較慢（回應約 9-17 秒，長上下文更慢），適合對品質要求高、不在意延遲的場景。
>
> agent 類客戶端（會並發發起大量請求）建議優先用 `gemini-4-hydrogen`（或舊名 `gemini-flash`）。本服務的串流介面為真正的增量串流，首字一生成即開始推送。

### POST /chat/completions

發送對話請求，支援流式和非流式回應。

**請求體：**
```json
{
  "model": "gemini-2.5-pro",
  "messages": [
    {"role": "user", "content": "你好"}
  ],
  "stream": false,
  "temperature": 0.7,
  "max_tokens": 2048,
  "conversation_id": "optional-conv-id",
  "tools": [],
  "tool_choice": "auto"
}
```

**參數說明：**

| 參數 | 類型 | 必填 | 說明 |
|------|------|------|------|
| `model` | string | ✅ | 模型名稱（如 gemini-flash） |
| `messages` | array | ✅ | 訊息陣列，每個訊息包含 role 和 content。`content` 可以是字串或物件陣列（支援多模態） |
| `stream` | boolean | ❌ | 是否流式輸出（預設 false） |
| `temperature` | number | ❌ | 溫度參數，0-2（預設 0.7） |
| `max_tokens` | number | ❌ | 最大回應 token 數 |
| `conversation_id` | string | ❌ | 對話 ID，用於多輪續接（規則見下方「多輪續接」） |
| `tools` | array | ❌ | 函數定義陣列 |
| `tool_choice` | string | ❌ | 工具選擇策略（auto/required/none） |

**轉給第三方模型的參數**（v1.6.49 起）：`temperature`、`top_p`、`stop`、`presence_penalty`、`frequency_penalty`、`seed`、`response_format`、`max_tokens` / `max_completion_tokens`、`parallel_tool_calls`、`stream_options`（只在串流時帶）原樣轉給 OpenAI 相容的第三方模型與第三方兜底（空值不帶，`parallel_tool_calls` 只在帶了工具時才帶；Anthropic 類上游只轉 `stop`，`temperature` / `top_p` 不轉，新版 Claude 不接受兩者同時出現）；Gemini 網頁版沒有這些開關，Gemini 路徑忽略它們。`developer` 角色按 `system` 處理（Gemini 路徑拼進提示詞，轉第三方時改成 `system`）。

**多輪續接（`conversation_id`）**：同一個 `conversation_id` 的後續輪次接著上游 Gemini 的同一個對話往下聊，只送最新一則使用者訊息，並帶上上一輪記下的續接中繼資料（`[cid, rid, rcid]`）。網頁版的對話屬於某個特定帳號，所以後續輪次**釘在服務上一輪的那個帳號上**。流式請求同樣續接，但流式回應裡不回傳 `conversation_id`，要由用戶端自己帶上（非流式不帶時服務端會產生一個，在回應的 `conversation_id` 欄位裡回給你）。下列任一情況都**自動改送完整歷史、新開一個對話**（成功後記下新對話與帳號，下一輪照常續接），絕不只送最後一句而悄悄丟掉上下文：

- 那個帳號不可用：已過期、被刪除、不在本次存取金鑰綁定的帳號裡，或（池中有多個帳號時）剛好滿載；
- 記下的續接中繼資料用不了（含升級前存下、沒記帳號的舊對話：第一輪送完整歷史，之後恢復續接）；
- 上一輪是第三方兜底回答的，或上游那一輪沒給出續接點；
- 新的一輪不只是一則使用者訊息：帶著工具結果（`role: "tool"`，或使用者訊息裡的 `tool_result` 區塊），或上一輪回答之後連著來了好幾則訊息；
- 用的是 Gem 模型，且 Gem 綁定的帳號與對話記錄的帳號不一致（以 Gem 為準）。

谷歌那邊對話真的過期、續接請求失敗時，仍會自動用完整歷史重試一次（超時除外，見[超時](#超時)）。釘住的帳號到真正送出請求時才不可用（例如剛好被搶滿），同樣改送完整歷史，這一輪的思考檔位保持不變。

**多模態 content 格式**：

`content` 可以是字串（純文字）或物件陣列（支援文字和圖片）：

```json
{
  "role": "user",
  "content": [
    {"type": "text", "text": "這是什麼"},
    {
      "type": "image_url",
      "image_url": {
        "url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
      }
    }
  ]
}
```

支援的 content 類型：
- `text`：純文字內容
- `image_url`：圖片，支援 Base64 Data URI（`data:image/...;base64,...`）和遠端 HTTP URL

**非流式回應：**
```json
{
  "id": "chatcmpl-xxx",
  "object": "chat.completion",
  "created": 1715970000,
  "model": "gemini-2.5-pro",
  "choices": [
    {
      "index": 0,
      "message": {
        "role": "assistant",
        "content": "你好！有什麼我可以幫助你的嗎？"
      },
      "finish_reason": "stop"
    }
  ],
  "usage": {
    "prompt_tokens": 10,
    "completion_tokens": 20,
    "total_tokens": 30
  },
  "conversation_id": "optional-conv-id"
}
```

**流式回應（SSE 格式）：**
```
data: {"choices":[{"delta":{"content":"你"},"index":0}]}
data: {"choices":[{"delta":{"content":"好"},"index":0}]}
data: [DONE]
```

### POST /responses

OpenAI Responses API。為需要新版 Responses 協議（而非 Chat Completions）的客戶端提供支援——例如 **Codex CLI**，它在 2026 年 2 月起砍掉了對 Chat Completions 的支援，要把 Codex CLI 接到 gemini2api 就得靠這個介面。支援文字對話、流式輸出、工具（函數）呼叫，Gemini 模型和 API 管理裡設定的第三方模型都能用。

**請求**：
```bash
curl -X POST http://localhost:5918/openai/v1/responses \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{
    "model": "gemini-flash",
    "input": "1+1等於幾？",
    "stream": false
  }'
```

**請求體**：

| 參數 | 類型 | 必填 | 說明 |
|------|------|------|------|
| `model` | string | ✅ | 模型名稱，如 `gemini-flash`，或 API 管理裡設定的第三方模型 |
| `input` | string 或 array | ✅ | 字串（等同一條 user 訊息的簡寫），或輸入條目陣列（見下） |
| `instructions` | string | ❌ | 系統/開發者前置說明，加在對話最前面 |
| `stream` | boolean | ❌ | 是否流式回傳，預設 false |
| `tools` | array | ❌ | 函數呼叫工具定義，**扁平格式**：`{"type":"function","name","description","parameters"}`（注意：跟 Chat Completions 的巢狀格式 `{"type":"function","function":{...}}` 不一樣） |
| `tool_choice` | string 或 object | ❌ | `auto`、`none`、`required`，或 `{"type":"function","name":"..."}` 指定必須呼叫某個工具 |
| `temperature` | number | ❌ | 隨機性（會透傳給第三方模型；Gemini 路徑不生效） |
| `max_output_tokens` | number | ❌ | 最大輸出長度（會透傳給第三方模型；Gemini 路徑不生效） |

**`input` 陣列條目類型**：
- `{"type":"message","role":"user"|"assistant"|"system","content":[...]}` —— 內容區塊：`{"type":"input_text","text":...}`、`{"type":"input_image","image_url":"..."}`、`{"type":"output_text","text":...}`
- `{"type":"function_call","call_id","name","arguments"}` —— 歷史裡助手呼叫工具的那一輪（多輪續聊需要客戶端自己重發完整歷史）
- `{"type":"function_call_output","call_id","output"}`（或 `"tool_result"`）—— 客戶端回傳的工具執行結果
- 請求的是第三方模型（API 管理裡設定的）時，`function_call` / `function_call_output` 按 OpenAI 原生格式轉發（`assistant.tool_calls` + 帶 `tool_call_id` 的 `tool` 訊息，連續的呼叫併進同一條 assistant 訊息）；只轉發 `function` 類型的工具，`web_search` 等內建工具會被略過；第三方回傳的工具呼叫（含串流）會變成 `function_call` 輸出項（v1.6.48 起）。

**明確不支援（會報錯，不會假裝支援）**：`previous_response_id`——本服務不儲存伺服器端對話狀態，傳了這個欄位會回傳 400 `invalid_request_error`，而不是悄悄忽略。請每次請求都在 `input` 裡帶上完整對話歷史（Codex CLI 本身就是這麼做的）。

**回應（非流式）**：
```json
{
  "id": "resp_xxx",
  "object": "response",
  "created_at": 1715970000,
  "status": "completed",
  "model": "gemini-flash",
  "output": [
    {
      "id": "msg_xxx",
      "type": "message",
      "role": "assistant",
      "status": "completed",
      "content": [
        {"type": "output_text", "text": "1+1等於2", "annotations": []}
      ]
    }
  ],
  "usage": {
    "input_tokens": 10,
    "input_tokens_details": {"cached_tokens": 0},
    "output_tokens": 5,
    "output_tokens_details": {"reasoning_tokens": 0},
    "total_tokens": 15
  },
  "previous_response_id": null,
  "instructions": null,
  "error": null
}
```

**回應（流式）**：嚴格按官方協議順序發送帶命名的 SSE 事件，每個事件都帶遞增的 `sequence_number`。**沒有** `data: [DONE]` 結尾標記（那是 Chat Completions 的老約定）——完成訊號是 `response.completed`（失敗是 `response.failed`）：

```
event: response.created
data: {"type":"response.created","sequence_number":0,"response":{...}}

event: response.in_progress
data: {"type":"response.in_progress","sequence_number":1,...}

event: response.output_item.added
data: {"type":"response.output_item.added","sequence_number":2,...}

event: response.content_part.added
data: {"type":"response.content_part.added","sequence_number":3,...}

event: response.output_text.delta
data: {"type":"response.output_text.delta","sequence_number":4,"delta":"1"}

event: response.output_text.done
data: {"type":"response.output_text.done","sequence_number":5,"text":"1+1等於2"}

event: response.content_part.done
data: {"type":"response.content_part.done","sequence_number":6,...}

event: response.output_item.done
data: {"type":"response.output_item.done","sequence_number":7,...}

event: response.completed
data: {"type":"response.completed","sequence_number":8,"response":{...}}
```

工具呼叫場景下，`response.output_item.added`（類型 `function_call`）之後跟的是 `response.function_call_arguments.delta` / `response.function_call_arguments.done` / `response.output_item.done`，而不是上面的文字事件。

**工具呼叫範例**：
```bash
curl -X POST http://localhost:5918/openai/v1/responses \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{
    "model": "gemini-flash",
    "input": "查一下巴黎的天氣",
    "tools": [
      {
        "type": "function",
        "name": "get_weather",
        "description": "取得指定城市的天氣",
        "parameters": {
          "type": "object",
          "properties": {
            "city": {"type": "string"}
          },
          "required": ["city"]
        }
      }
    ]
  }'
```
回應 `output` 裡會含有一個 `function_call` 條目：
```json
{"id": "fc_xxx", "type": "function_call", "status": "completed", "call_id": "call_xxx", "name": "get_weather", "arguments": "{\"city\": \"巴黎\"}"}
```

### POST /images/generations

AI 生成圖片。透過 `prompt` 觸發圖片生成，回傳 `b64_json` 格式的圖片資料。

> 同時支援裸路徑 `POST /v1/images/generations` 與帶前綴路徑 `POST /openai/v1/images/generations`。

**請求：**
```bash
curl -X POST http://localhost:5918/openai/v1/images/generations \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{"model":"gemini-pro","prompt":"a cute cat","n":1}'
```

**請求體：**
```json
{
  "model": "gemini-pro",
  "prompt": "a cute cat",
  "n": 1
}
```

**參數說明：**

| 參數 | 類型 | 必填 | 說明 |
|------|------|------|------|
| `model` | string | ✅ | 模型名稱（如 gemini-pro） |
| `prompt` | string | ✅ | 圖片描述提示詞 |
| `n` | number | ❌ | 生成圖片數量（預設 1） |

**回應：**
```json
{
  "created": 1715970000,
  "data": [
    {"b64_json": "iVBORw0KGgoAAAANSUhEUgAA..."}
  ]
}
```

> **提示：** 三家對話介面（OpenAI/Claude/Gemini）在偵測到回應中含有生成圖片時，也會自動將圖片嵌入回覆（OpenAI 以 markdown 圖片語法、Claude 以 image block、Gemini 以 inlineData 形式）。

## Claude 相容 API（`/claude/v1`）

### GET /models

列出所有可用模型。

**請求：**
```bash
curl http://localhost:5918/claude/v1/models \
  -H "Authorization: Bearer sk-your-api-key"
```

**回應：**
```json
{
  "data": [
    {
      "id": "gemini-auto",
      "type": "model",
      "display_name": "gemini-auto"
    },
    {
      "id": "gemini-4-hydrogen",
      "type": "model",
      "display_name": "gemini-4-hydrogen"
    },
    {
      "id": "gemini-4-neon",
      "type": "model",
      "display_name": "gemini-4-neon"
    },
    {
      "id": "gemini-4-carbon",
      "type": "model",
      "display_name": "gemini-4-carbon"
    }
  ]
}
```

### GET /models/{id}

取得特定模型詳情。

**請求：**
```bash
curl http://localhost:5918/claude/v1/models/gemini-4-neon \
  -H "Authorization: Bearer sk-your-api-key"
```

### POST /messages

發送訊息請求（Claude 格式）。

**請求體：**
```json
{
  "model": "gemini-2.5-pro",
  "max_tokens": 1024,
  "messages": [
    {"role": "user", "content": "你好"}
  ],
  "stream": false
}
```

**回應：**
```json
{
  "id": "msg-xxx",
  "type": "message",
  "role": "assistant",
  "content": [
    {
      "type": "text",
      "text": "你好！有什麼我可以幫助你的嗎？"
    }
  ],
  "model": "gemini-2.5-pro",
  "stop_reason": "end_turn",
  "stop_sequence": null,
  "usage": {
    "input_tokens": 10,
    "output_tokens": 20
  }
}
```

#### 擴展思考（`thinking`）

| 參數 | 類型 | 必填 | 說明 |
|------|------|------|------|
| `thinking` | object | ❌ | 指定思考檔位。**不傳時上游依「預設思考檔位」（出廠 `low`）思考，但回應裡絕不出 `thinking` 區塊，回應結構與舊版逐字節一致** |
| `output_config` | object | ❌ | 只讀其中的 `effort`，配合 `thinking` 定檔位（用法見下方 `adaptive` 一行）。單獨給 `output_config.effort`、沒給 `thinking` 時不起作用（按沒傳思考參數處理）；形態不對（不是物件、`effort` 認不出）視同沒給，不報錯 |

- `{"type":"enabled","budget_tokens":N}`：開啟。`N` 按 `<2048` / `2048–4095` / `≥4096` 分成低／中／高三檔。`budget_tokens` 合法時以它為準，優先於 `output_config.effort`。
- `{"type":"adaptive"}`：開啟，檔位看 `output_config.effort`：`low` / `medium` 照檔，`xhigh` / `max` → high，`high`（Claude Code 出廠值，視同沒專門選檔）或沒給 → 跟隨預設思考檔位；`budget_tokens` 缺失/無效時同此。
- `{"type":"disabled"}` / `{"type":"between_tools"}`：不思考（明確關閉，不受預設檔影響；`output_config.effort` 給什麼都不管）。

思考內容以 Anthropic 規範的 `thinking` 內容區塊回傳，排在 `text` / `tool_use` 區塊**之前**；流式下是 `content_block_start(thinking)` → `thinking_delta` → `content_block_stop`。

⚠️ **不帶 `signature`**（本服務造不出合法簽名，發空串／自造串更糟：客戶端回傳給真 API 會 400）。檔位對應網頁的低 / 中 / 高三檔（真機實測 high 想得最深；low 與 medium 分不太開）。全域開關 `EXTENDED_THINKING_ENABLED=false` 時即使傳了也不走思考路徑。

⚠️ **正文開始之後才到的思考增量會被丟掉**（流式）：Anthropic 的區塊順序不允許在 `text` 之後再開或再續 `thinking` 區塊（會打一條 WARNING 說明丟了多少字元）。需要完整思考鏈請用 OpenAI 協議的 `reasoning_content`。正文永遠完整。`thinking` 傳成非物件時按**沒傳**處理、照常回 200。

### POST /messages/count_tokens

估算訊息的 token 數。

**請求體：**
```json
{
  "model": "gemini-2.5-pro",
  "messages": [
    {"role": "user", "content": "你好"}
  ]
}
```

**回應：**
```json
{
  "input_tokens": 10
}
```

## Gemini 原生 API（`/gemini/v1beta`）

### GET /models

列出所有可用模型。

**請求：**
```bash
curl http://localhost:5918/gemini/v1beta/models \
  -H "Authorization: Bearer sk-your-api-key"
```

### POST /models/{model}:generateContent

生成內容（非流式）。

**請求體：**
```json
{
  "contents": [
    {
      "role": "user",
      "parts": [{"text": "你好"}]
    }
  ],
  "generationConfig": {
    "temperature": 0.7,
    "maxOutputTokens": 2048
  }
}
```

**回應：**
```json
{
  "candidates": [
    {
      "content": {
        "role": "model",
        "parts": [{"text": "你好！有什麼我可以幫助你的嗎？"}]
      },
      "finishReason": "STOP"
    }
  ],
  "usageMetadata": {
    "promptTokenCount": 10,
    "candidatesTokenCount": 20,
    "totalTokenCount": 30
  }
}
```

### POST /models/{model}:streamGenerateContent

流式生成內容（Chunked JSON 格式）。

**請求體：**
```json
{
  "contents": [
    {
      "role": "user",
      "parts": [{"text": "你好"}]
    }
  ]
}
```

**流式回應：**
```
[{"candidates":[{"content":{"parts":[{"text":"你"}]}}]}]
[{"candidates":[{"content":{"parts":[{"text":"好"}]}}]}]
```

## 管理 API（`/admin`）

### GET /status

取得服務狀態和帳號池概覽。

**請求：**
```bash
curl http://localhost:5918/admin/status \
  -H "Authorization: Bearer sk-your-api-key"
```

**回應：**
```json
{
  "total": 2,
  "active": 1,
  "strategy": "round-robin",
  "max_concurrent_per_account": 8,
  "accounts": [
    {
      "id": "account-0",
      "label": "主帳號",
      "psid": "g.a0****x0yz",
      "status": "active",
      "request_count": 152,
      "error_count": 1,
      "active_requests": 0,
      "last_used": "2026-10-26T03:58:10.512014+00:00",
      "cooling_down": false,
      "is_healthy": true,
      "consecutive_failures": 0,
      "consecutive_empty": 0,
      "empty_count": 0,
      "last_success_at": "2026-10-26T03:58:12.104233+00:00",
      "last_error": "",
      "last_error_at": null,
      "models": ["gemini-auto", "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"],
      "models_count": 4,
      "keepalive_mode": "browser"
    },
    {
      "id": "account-1",
      "label": "備用帳號",
      "psid": "g.a0****k9qr",
      "status": "expired",
      "request_count": 87,
      "error_count": 0,
      "active_requests": 0,
      "last_used": "2026-10-24T14:40:02.338190+00:00",
      "cooling_down": false,
      "is_healthy": false,
      "consecutive_failures": 0,
      "consecutive_empty": 0,
      "empty_count": 0,
      "last_success_at": "2026-10-24T14:40:05.901123+00:00",
      "last_error": "Google session expired (login redirect)",
      "last_error_at": null,
      "models": ["gemini-auto", "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"],
      "models_count": 4,
      "keepalive_mode": "server"
    }
  ],
  "model_breakers": {
    "flash": {
      "state": "open",
      "enabled": true,
      "consecutive_failures": 2,
      "open_remaining_seconds": 41.2,
      "retry_at": "2026-10-26T09:01:03.402771+00:00",
      "cooldown_seconds": 60.0,
      "probe_in_flight": false,
      "last_reason": "GeminiFailureReply (HTTP 502)",
      "last_failure_at": "2026-10-26T09:00:03.402771+00:00"
    }
  }
}
```

| 欄位 | 說明 |
|------|------|
| `active` | 對外 `status` 為 `active` 的帳號數 |
| `accounts[].status` | `active`：可用；`expired`：工作階段已失效，需要換 cookie —— 包括連續失敗 3 次、上游回 401/403，以及**Google 工作階段被導回登入頁**（此時 `is_healthy` 為 `false`，`last_error` 為空時補上 `Google session expired (login redirect)`）；換上新 cookie 後自動回到 `active`。`disabled`：已停用 |
| `accounts[].is_healthy` | 用戶端工作階段目前是否可用。`active` 但為 `false` 表示暫時不可用（如網路抖動），尚未判定為工作階段失效 |
| `accounts[].last_error` / `last_error_at` | 最近一次失敗的去敏摘要與時間 |
| `accounts[].keepalive_mode` | cookie 由誰保活：`server`（預設，伺服器端定時輪換）/ `browser`（由瀏覽器保活擴充功能推送，伺服器端不輪換，見 `PUT /admin/accounts/{id}/cookies`） |
| `model_breakers` | 模型故障熔斷各族的狀態（`GET /admin/accounts` 同樣帶這個欄位），只列有過狀態的族，見[谷歌端故障](#谷歌端故障) |
| `model_breakers.*.state` | `closed`：照常呼叫谷歌；`open`：谷歌端故障中，開了兜底的 `/v1/chat/completions` 請求直接走兜底；`half_open`：開放期已到，下一個請求去試探谷歌 |
| `model_breakers.*.enabled` | `MODEL_BREAKER_ENABLED`；為 `false` 時照常記錄狀態，但絕不繞開谷歌 |
| `model_breakers.*.consecutive_failures` | 目前視窗裡疑似故障地失敗過的不同請求個數 |
| `model_breakers.*.open_remaining_seconds` / `retry_at` | `open` 時還剩多少秒 / 到點的絕對時間（UTC）；其他狀態為 `0` / `null` |
| `model_breakers.*.cooldown_seconds` | 本次（或下一次）開放期的秒數（試探失敗會翻倍，封頂 `MODEL_BREAKER_MAX_COOLDOWN`） |
| `model_breakers.*.probe_in_flight` | `half_open` 時是否已有一個請求在試探谷歌 |
| `model_breakers.*.last_reason` / `last_failure_at` | 最近一次計入熔斷的失敗（例外類型 + 狀態碼的安全摘要）與時間（UTC） |

### GET /system-info

取得系統資訊。

**請求：**
```bash
curl http://localhost:5918/admin/system-info \
  -H "Authorization: Bearer sk-your-api-key"
```

**回應：**
```json
{
  "version": "1.1.0",
  "python_version": "3.12.0",
  "server_time": "2025/05/17 10:30:00",
  "os": "Linux 6.17.0",
  "memory_usage": 256,
  "memory_total": 2048,
  "cpu_percent": 15.5,
  "pid": 12345,
  "run_mode": "Docker",
  "uptime_seconds": 3600
}
```

### GET /accounts

列出所有帳號。

> 回應與 `GET /admin/status` 相同（同樣帶 `model_breakers`，面板帳號頁頂部的熔斷提示讀的就是這個介面）。

**請求：**
```bash
curl http://localhost:5918/admin/accounts \
  -H "Authorization: Bearer sk-your-api-key"
```

**回應：**
```json
{
  "accounts": [
    {
      "id": "account-0",
      "label": "主帳號",
      "healthy": true,
      "last_check": "2025-05-17T10:30:00Z",
      "request_count": 150
    }
  ]
}
```

### POST /accounts

新增帳號。

**請求欄位：**

| 欄位 | 類型 | 必填 | 說明 |
|------|------|------|------|
| `psid` | string | 條件必填 | `__Secure-1PSID`；未帶 `cookies` / `cookie_header` 時必填（缺失回傳 400 `"type": "invalid_request_error"`）；帶了整套 Cookie 時可省略，也可同時傳入做一致性校驗 |
| `psidts` | string | ❌ | `__Secure-1PSIDTS`；帶了整套 Cookie 時可省略或傳入校驗 |
| `label` | string | ❌ | 帳號標籤；不填時用帳號 id，填了須為 1～64 個字元、不含控制字元（否則 400 `invalid_request_error`） |
| `cookies` | array | ❌ | 整套 Cookie（`BrowserCookie` 陣列，格式同 `PUT /admin/accounts/{id}/cookies`） |
| `cookie_header` | string | ❌ | 瀏覽器發給 `gemini.google.com` 的整段 `Cookie:` 請求標頭（面板「新增帳號」貼上的就是它） |

**整套 Cookie 說明（v1.6.55 起）：**
- `cookies` 與 `cookie_header` **二選一**（語意與 `PUT /admin/accounts/{id}/cookies` 相同）：帶了任一個即依整套 Cookie 處理，在新帳號**首次初始化（首次 `GET /app`）前**裝入其 Cookie 罐（`data/cookies/<hash>.json`，`accounts.json` 照舊只存 `psid` / `psidts`），並依 Cookie 的真實網域發送。
- 帶整套 Cookie 時，`psid` / `psidts` 可以不填，伺服器會自動從整套裡 `.google.com` 的 `__Secure-1PSID` / `__Secure-1PSIDTS` 擷取；若同時填了 `psid` / `psidts`，必須與整套裡的值一致。以下情況均回傳 400（`"type": "invalid_cookies"`）：同時傳了 `cookies` 與 `cookie_header`、整套裡缺少 `.google.com` 的 `__Secure-1PSID`、沒有可用的 google.com Cookie、或傳入的 `psid` / `psidts` 與整套不一致。
- 兩者都不帶時：`psid` 必填（缺失回傳 400 `"type": "invalid_request_error"`），行為與 v1.6.54 一致。
- **查重**：若池中已有帳號使用相同的 PSID，回傳 409（`"type": "duplicate_account"`），不會建立新帳號。
- 錯誤訊息、回應與日誌中絕不暴露任何 Cookie 值（`/admin/*` 的 422 請求體驗證錯誤也不回顯請求體）。

**請求範例（整段 Cookie，推薦）：**
```bash
curl -X POST http://localhost:5918/admin/accounts \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{
    "cookie_header": "SID=…; HSID=…; SSID=…; APISID=…; SAPISID=…; __Secure-1PSID=g.a000xxx...; __Secure-1PSIDTS=sidts-xxx...; OSID=…; __Secure-OSID=…",
    "label": "新帳號"
  }'
```

**請求範例（僅 PSID / PSIDTS）：**
```bash
curl -X POST http://localhost:5918/admin/accounts \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{
    "psid": "g.a000xxx...",
    "psidts": "sidts-xxx...",
    "label": "新帳號"
  }'
```

**回應：**
```json
{
  "status": "ok",
  "account": {
    "id": "account-2",
    "label": "新帳號",
    "status": "active"
  },
  "full_cookie_set": true
}
```

> `full_cookie_set` 為布林值：請求帶了 `cookies` 或 `cookie_header` 時為 `true`，否則為 `false`。

新增的帳號同樣依請求來源記錄 `keepalive_mode`（規則同 `PUT /admin/accounts/{id}/cookies`，面板「新增帳號」和腳本新增的是 `server`）。刪除帳號不會清掉它那個 PSID 的記錄，但用同一份 cookie 加回來時會依這次的來源重新記錄。

### PATCH /admin/accounts/{id}

修改指定帳號的標籤（v1.6.55 起）。

**請求：**
```bash
curl -X PATCH http://localhost:5918/admin/accounts/account-0 \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{"label": "主帳號"}'
```

- 請求體：`{"label": "..."}`。去除首尾空白後的長度必須為 **1～64 個字元**且**不可包含控制字元**，否則回傳 400（`"type": "invalid_request_error"`）。
- 帳號不存在時回傳 404（`"type": "not_found"`）。

**回應：**
```json
{
  "status": "ok",
  "account": {
    "id": "account-0",
    "label": "主帳號"
  }
}
```

只更新帳號標籤，不更動憑據、帳號狀態或保活方式；標籤會原子寫回 `accounts.json`，並在 `GET /admin/status` 與 `GET /admin/accounts` 中立即反映。

### DELETE /accounts/{id}

刪除帳號。

**請求：**
```bash
curl -X DELETE http://localhost:5918/admin/accounts/account-1 \
  -H "Authorization: Bearer sk-your-api-key"
```

**回應：**
```json
{"status": "ok", "message": "Account deleted"}
```

### GET /accounts/{id}/check

檢測單個帳號狀態。

**請求：**
```bash
curl http://localhost:5918/admin/accounts/account-0/check \
  -H "Authorization: Bearer sk-your-api-key"
```

**回應：**
```json
{
  "id": "account-0",
  "healthy": true,
  "message": "Account is healthy"
}
```

### POST /reload-cookies

重新載入 Cookie（從 .env 或指定值）。

**請求體（可選）：**
```json
{
  "psid": "g.a000new...",
  "psidts": "sidts-new..."
}
```

**回應：**
```json
{
  "status": "ok",
  "message": "Cookies reloaded successfully",
  "healthy": true
}
```

同樣接受整套 Cookie：`cookies` / `cookie_header`（二選一，見下面 `PUT /admin/accounts/{id}/cookies`）。這時 `psid` / `psidts` 可以不填，取整套裡 `.google.com` 的 `__Secure-1PSID` / `__Secure-1PSIDTS`；填了就必須一致，否則 400。

帶整套 Cookie 時只換給這套 Cookie 所屬的帳號：目前用的就是這個 `__Secure-1PSID` 的帳號（失敗也不再試別的帳號）。找不到時，單帳號的池照舊換給那唯一的帳號；多帳號的池只試還沒有自己整套 Cookie 的帳號，都有的話回傳 409（`type: no_matching_account`），請在外掛裡填帳號 ID，改走 `PUT /admin/accounts/{id}/cookies`。不帶整套 Cookie 時照舊逐個帳號試。

成功後同樣依請求來源記錄 `keepalive_mode`，該帳號立即恢復為 `active`（規則同 `PUT /admin/accounts/{id}/cookies`）。

### PUT /admin/accounts/{id}/cookies

更新特定帳號的 Cookie。

**請求體：**
```json
{
  "psid": "g.a000new...",
  "psidts": "sidts-new..."
}
```

**回應：**
```json
{
  "status": "ok",
  "message": "Cookies updated"
}
```

**整套 Cookie（v1.6.53 起；Google 2026-11-20 改版後必需）**：只有 `psid` / `psidts` 時，Gemini 會被導向 Google 登入頁、以未登入訪客身份執行（只剩一個 Auto 模型，其他模型一律 400）。伺服器端現在把這種情況判為驗證失敗：這次 reload 回傳 503，錯誤訊息是「谷歌要求完整 Cookie（含 gemini.google.com 的 OSID），請把瀏覽器插件升級到 1.4.0 或在面板貼上整段 Cookie」。請求體裡再帶下面兩個欄位之一（二選一）：

| 欄位 | 說明 |
|------|------|
| `cookies` | 陣列，欄位名照 `chrome.cookies.Cookie`：`name`、`value`、`domain` 必填，`path`、`hostOnly`、`secure`、`httpOnly`、`expirationDate` 選填（多餘欄位忽略）。瀏覽器擴充功能 1.4.0 起推送的就是 `chrome.cookies.getAll({url: "https://gemini.google.com/app"})` 的結果。只收 google.com 及其子網域的 Cookie，已過期的丟掉 |
| `cookie_header` | 字串：瀏覽器發給 `gemini.google.com` 的整段 `Cookie:` 請求標頭（面板「更新 Cookie」貼上的就是它）。請求標頭裡沒有網域資訊：`OSID` / `__Secure-OSID` / `__Host-*` 依 `gemini.google.com` 的 host-only 記錄，其餘依 `.google.com` |

- 帶了就把該帳號的 Google Cookie **整套換上**（之前從回應裡擷取的也一併換掉）。`psid` / `psidts` 仍然必填，且必須與整套裡 `.google.com` 的 `__Secure-1PSID` / `__Secure-1PSIDTS` 一致；不一致、兩個欄位同時給、或整套裡沒有 `__Secure-1PSID` 時回傳 400（`"type": "invalid_cookies"`）。
- 完整 Cookie 只存在該帳號的 `data/cookies/<hash>.json`；`accounts.json` 照舊只回寫 `psid` / `psidts`。之後每個請求依 Cookie 的真實網域發送：`OSID` 只發給 gemini.google.com，不會發到 accounts.google.com 或生成圖下載用的 lh3.google.com。
- 不帶這兩個欄位 = 舊版擴充功能 / 舊腳本，行為與之前一致（但只有這兩個值的帳號會被判為驗證失敗，見上）。PSID 沒變時，之前換上的整套 Cookie 保留，重啟後也還在。
- 回應、錯誤訊息和日誌裡都不會出現 Cookie 值；`/admin/*` 的 422 請求體驗證錯誤也不回顯請求體。

```bash
curl -X PUT http://localhost:5918/admin/accounts/account-0/cookies \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-你的API金鑰" \
  -d '{
    "psid": "g.新的值",
    "psidts": "sidts-新的值",
    "cookie_header": "SID=…; HSID=…; SSID=…; APISID=…; SAPISID=…; __Secure-1PSID=g.新的值; __Secure-1PSIDTS=sidts-新的值; OSID=…; __Secure-OSID=…"
  }'
```

**保活方式**：reload 成功後，依請求來源記下這個帳號由誰保活（記在新 PSID 名下，保存在 `data/keepalive-modes.json`，只存 PSID 的雜湊）：

| 請求來源 | `keepalive_mode` | 效果 |
|------|------|------|
| 帶請求標頭 `X-Gemini2API-Keepalive`（瀏覽器保活擴充功能 v1.3.0 起會帶，值形如 `gemini2api-plugin/1.3.0`；倉庫自帶的 Playwright 續期邊車帶 `gemini2api-refresher`） | `browser` | 伺服器端不再對該帳號呼叫 RotateCookies，由瀏覽器輪換、擴充功能推送 |
| `Origin` 以 `chrome-extension://` 開頭（相容不帶上述標頭的舊版擴充功能） | `browser` | 同上 |
| 其他（面板「更新 Cookie」、腳本 / curl） | `server` | 交回伺服器端定時輪換 |

成功後該帳號立即恢復為 `active`、連續失敗數歸零，不需要再呼叫 `/check`。reload 失敗（503）時什麼都不改：不換上這份 cookie，也不改保活方式和帳號狀態。來源是瀏覽器保活擴充功能時，這次 reload 本身也不會呼叫 RotateCookies（取 token 失敗後的備援輪換同樣跳過，免得替瀏覽器把它正在用的工作階段換掉）。

### GET /health-history

取得最近的健康檢查記錄。

**請求：**
```bash
curl http://localhost:5918/admin/health-history \
  -H "Authorization: Bearer sk-your-api-key"
```

### GET /usage-stats/summary

取得使用統計概覽。

**請求：**
```bash
curl http://localhost:5918/admin/usage-stats/summary \
  -H "Authorization: Bearer sk-your-api-key"
```

**回應：**
```json
{
  "total_requests": 1000,
  "error_rate": 0.02,
  "avg_latency_ms": 2500,
  "cookie_rotation_success_rate": 0.98
}
```

### GET /usage-stats/history

取得歷史趨勢數據。

**查詢參數：**
- `granularity`：時間粒度（minute/hour/day，預設 hour）
- `hours`：查詢時間範圍（預設 24）

**請求：**
```bash
curl "http://localhost:5918/admin/usage-stats/history?granularity=hour&hours=24" \
  -H "Authorization: Bearer sk-your-api-key"
```

### GET /settings

取得當前可編輯配置。

**請求：**
```bash
curl http://localhost:5918/admin/settings \
  -H "Authorization: Bearer sk-your-api-key"
```

**回應：**
```json
{
  "performance": {
    "max_concurrent_per_account": 3,
    "rotation_strategy": "round-robin"
  },
  "rate_limit": {
    "enabled": false,
    "window": 60,
    "max": 10
  }
}
```

### POST /settings

批量更新配置。

**請求體：**
```json
{
  "max_concurrent_per_account": 5,
  "rotation_strategy": "failover",
  "rate_limit_enabled": true
}
```

**回應：**
```json
{
  "status": "ok",
  "message": "Settings updated"
}
```

### GET /api-keys

列出所有 API Key。

**請求：**
```bash
curl http://localhost:5918/admin/api-keys \
  -H "Authorization: Bearer sk-your-api-key"
```

### POST /api-keys

新增 API Key。

**請求體：**
```json
{
  "provider": "openai",
  "key": "sk-xxx...",
  "label": "My OpenAI Key"
}
```

### DELETE /api-keys/{id}

刪除 API Key。

**請求：**
```bash
curl -X DELETE http://localhost:5918/admin/api-keys/key-123 \
  -H "Authorization: Bearer sk-your-api-key"
```

### PATCH /admin/api-keys/{id}/label

修改 Key 標籤。

**請求：**
```bash
curl -X PATCH http://localhost:5918/admin/api-keys/key-1/label \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{"label": "我的 OpenAI Key"}'
```

### GET /api-keys/export

匯出所有 Key。預設脫敏；加 `?reveal=true` 取明文。

**請求：**
```bash
curl "http://localhost:5918/admin/api-keys/export?reveal=true" \
  -H "Authorization: Bearer sk-your-api-key"
```

### POST /admin/api-keys/models

探測某 Provider / base_url 下可用的模型列表（用於新增 Key 時填充模型下拉）。

**請求：**
```bash
curl -X POST http://localhost:5918/admin/api-keys/models \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{
    "provider": "openai",
    "api_key": "sk-xxx",
    "base_url": "https://api.openai.com/v1"
  }'
```

### POST /admin/restart

重啟服務（面板右上角一鍵重啟，重啟後自動輪詢恢復）。

**請求：**
```bash
curl -X POST http://localhost:5918/admin/restart \
  -H "Authorization: Bearer sk-your-api-key"
```

### GET /admin/check-update

檢查是否有新版本。

**請求：**
```bash
curl http://localhost:5918/admin/check-update \
  -H "Authorization: Bearer sk-your-api-key"
```

### POST /admin/update

觸發更新到最新版本。

**請求：**
```bash
curl -X POST http://localhost:5918/admin/update \
  -H "Authorization: Bearer sk-your-api-key"
```

### GET /logs

取得結構化日誌。

**查詢參數：**
- `direction`：排序方向（asc/desc，預設 desc）
- `search`：搜尋關鍵字
- `limit`：每頁記錄數（預設 15）
- `offset`：分頁偏移

**請求：**
```bash
curl "http://localhost:5918/admin/logs?limit=15&offset=0" \
  -H "Authorization: Bearer sk-your-api-key"
```

**回傳記錄耗時欄位：**

| 欄位 | 類型 | 說明 |
|------|------|------|
| `latency_ms` | number \| null | 請求耗時（毫秒）。串流請求現已量測從請求進入直到串流結束（正常完成、發生錯誤或用戶端中斷連線）的總耗時；v1.6.55 及更早版本中串流請求誤只記錄到回應開始時（約 2–5ms），屬於統計 bug。 |
| `ttft_ms` | number \| null | 首字／首條內容耗時（TTFT，毫秒，v1.6.56 新增）：從請求進入直到發出首條內文文字或思考內容幀的時間；非串流請求或未輸出任何內容時為 `null`，舊日誌記錄不含此欄位。 |

### POST /logs/clear

清空所有日誌。

**請求：**
```bash
curl -X POST http://localhost:5918/admin/logs/clear \
  -H "Authorization: Bearer sk-your-api-key"
```

### GET /model-mapping

取得所有模型映射。

**請求：**
```bash
curl http://localhost:5918/admin/model-mapping \
  -H "Authorization: Bearer sk-your-api-key"
```

### POST /admin/model-mapping

新增或更新模型映射。

**請求體：**
```json
{
  "alias": "gpt-4o",
  "target": "gemini-2.5-pro"
}
```

### DELETE /admin/model-mapping/{alias}

刪除模型映射。

**請求：**
```bash
curl -X DELETE http://localhost:5918/admin/model-mapping/gpt-4o \
  -H "Authorization: Bearer sk-your-api-key"
```

### GET /admin/web-chats

列出帳號在 Gemini 網頁端的會話（唯讀）。

**請求：**
```bash
curl http://localhost:5918/admin/web-chats \
  -H "Authorization: Bearer sk-your-api-key"
```

**回應：**
```json
{
  "chats": [
    {
      "id": "chat-xxx",
      "title": "對話標題",
      "pinned": false,
      "created_at": "2026-06-05T12:00:00Z"
    }
  ]
}
```

### POST /admin/cleanup-web-chats

手動清理網頁會話。**出廠是 dry-run**：預設只列出「將要被刪除的會話」，什麼都不刪；核對清單後再帶 `dry_run=false` 執行。

- **自動清理預設關閉且採用白名單機制**：`CHAT_CLEANUP_ENABLED` 預設值為 `false`。開啟自動清理後，服務端僅依白名單清理**本服務自己建立的上游會話**，不會刪除使用者在 `gemini.google.com` 網頁上手動建立的會話（任何不確定情形一律不刪）。
- **兩個 scope**：`managed`（預設）只動本服務自己建立的會話；`all` 按時間列出/刪除帳號下**所有**逾期會話，**包含你自己在網頁上建的**。`all` 是升級前就堆在帳號裡的歷史會話唯一的出口（它們不在白名單內，自動清理碰不到）。
- **`scope=all` 的兩步確認**：① `dry_run=true`（預設）拿到清單與 `cids`；② 核對後帶 `dry_run=false` + `confirm=true` + 把 `cids` **原樣回傳**執行。刪除集合嚴格只在回傳的清單裡取 —— 確認幾條就刪幾條，不會出現「清單給你看 3 條、實際刪掉 7 條」。
- **清單可能不全**：谷歌一次只給一頁會話，沒有游標就證明不了「這就是全部」。`list_complete=false` 時 `would_delete` 只是下界（`would_delete_is_lower_bound=true`），刪完再跑一遍 dry-run，直到清單為空。

**請求體**：

| 參數 | 類型 | 必填 | 說明 |
|------|------|------|------|
| `keep_hours` | number | ❌ | 保留多少小時內的會話，預設 24（下界 1 小時） |
| `skip_pinned` | boolean | ❌ | 是否跳過置頂會話，預設 true |
| `scope` | string | ❌ | `managed`（預設，只刪本服務自建的）或 `all`（帳號下所有逾期會話，含使用者自己的） |
| `dry_run` | boolean | ❌ | 預設 `true`：只出清單不刪東西 |
| `confirm` | boolean | ❌ | `scope=all` 真執行時必須為 `true` |
| `cids` | string[] | ❌ | dry-run 清單裡的會話 id，原樣回傳。`scope=all` 真執行時**必填**；`scope=managed` 給了也會再收一層（白名單 ∩ 清單） |

**第一步：看清單（什麼都不刪）**
```bash
curl -X POST http://localhost:5918/admin/cleanup-web-chats \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{"keep_hours": 24, "skip_pinned": true, "scope": "all"}'
```

**回應（dry-run，同步回傳）**：
```json
{
  "status": "dry-run",
  "scope": "all",
  "would_delete": 2,
  "cids": ["c_aaa", "c_bbb"],
  "list_ok": true,
  "list_complete": true,
  "would_delete_is_lower_bound": false,
  "accounts": [
    {
      "account_id": "account-0",
      "listed": 7,
      "listed_limit": 300,
      "would_delete": 2,
      "list_ok": true,
      "list_complete": true,
      "to_delete": [
        {"cid": "c_aaa", "title": "……", "pinned": false, "age_hours": 503.2, "managed": false},
        {"cid": "c_bbb", "title": "……", "pinned": false, "age_hours": 48.6, "managed": true}
      ]
    }
  ]
}
```

**第二步：確認後執行**
```bash
curl -X POST http://localhost:5918/admin/cleanup-web-chats \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{
    "keep_hours": 24,
    "scope": "all",
    "dry_run": false,
    "confirm": true,
    "cids": ["c_aaa", "c_bbb"]
  }'
```

**回應（執行，後台非同步跑，立即回傳）**：
```json
{
  "status": "started",
  "scope": "all",
  "confirmed": 2,
  "message": "清理已在後台開始，刪除集合只在確認的清單裡取，結果見服務端日誌"
}
```

> [!WARNING]
> `scope=all` 會刪到**你自己在 `gemini.google.com` 上建立的會話**，且無法恢復。請先看 dry-run 清單（`managed: false` 的那幾條就是你自己的），確認之後再執行。

> [!NOTE]
> 執行是後台非同步的（每刪一個間隔 0.3 秒，重度堆積帳號可能要幾分鐘）：刪了多少、失敗多少在服務端日誌裡。`scope=managed` 不帶 `cids` 也能直接執行（刪除集合本來就只在白名單裡），`scope=all` 不帶 `cids` 會回傳 400。

### GET /admin/access-keys

列出所有存取金鑰（含明文金鑰、狀態、用量與權限範圍）。

**請求：**
```bash
curl http://localhost:5918/admin/access-keys \
  -H "Authorization: Bearer sk-your-api-key"
```

**回應：**
```json
{
  "keys": [
    {
      "id": 1,
      "key": "sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
      "name": "張三",
      "display_name": "張三",
      "enabled": true,
      "created_at": "2026-10-20T03:00:00+00:00",
      "expires_at": null,
      "duration_days": 7,
      "activated_at": null,
      "request_limit": 500,
      "request_count": 0,
      "bound_account_ids": null,
      "allowed_models": ["gemini-flash"],
      "last_used_at": null,
      "state": "pending"
    }
  ]
}
```

`state` 取值：`valid`（有效）／`disabled`（已停用）／`pending`（未啟動，設定了 `duration_days` 但還沒被用過）／`expired`（已到期）／`quota_exceeded`（已超額）。判定按 `disabled` → `expired` → `quota_exceeded` → `pending` → `valid` 的優先級短路。

### GET /admin/access-keys/options

面板簽發表單的候選項：帳號池裡的帳號 + 對外可見的模型名（口徑與 `GET /v1/models` 一致）。

**請求：**
```bash
curl http://localhost:5918/admin/access-keys/options \
  -H "Authorization: Bearer sk-your-api-key"
```

**回應：**
```json
{
  "accounts": [{"id": "account-0", "label": "主帳號", "status": "active"}],
  "models": ["gemini-auto", "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"]
}
```

### POST /admin/access-keys

簽發存取金鑰。

**參數：**

| 欄位 | 類型 | 必填 | 說明 |
|------|------|------|------|
| `name` | string | ❌ | 標籤；`count > 1` 時自動編號為 `name-1`、`name-2`…… |
| `count` | integer | ❌ | 一次簽發幾把，預設 1，**上限 50** |
| `expires_at` | string | ❌ | 絕對到期時間（ISO8601），與 `duration_days` 互斥 |
| `duration_days` | number | ❌ | 有效天數，**惰性啟動**：持有人首次使用才開始計時（上限 36500） |
| `request_limit` | integer | ❌ | 請求數上限，留空＝不限 |
| `bound_account_ids` | string[] | ❌ | 綁定帳號，留空＝不限制 |
| `allowed_models` | string[] | ❌ | 允許模型，留空＝不限制（寫舊名或新真實名字完全互通，按同一個模型／模型族比對） |
| `enabled` | boolean | ❌ | 是否立即可用，預設 `true` |

**請求：**
```bash
curl -X POST http://localhost:5918/admin/access-keys \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{
    "name": "張三",
    "duration_days": 7,
    "request_limit": 500,
    "allowed_models": ["gemini-flash"]
  }'
```

回應裡 `keys` 是本次簽發的全部金鑰，`key` 是其中第一把（方便單把簽發時直接取用）。

> `count` 傳 0 或大於 50 回傳 400；`expires_at` 與 `duration_days` 同時給出回傳 400；寫入磁碟失敗回傳 500（絕不會在沒存下來的情況下回 200，否則發出去的金鑰重啟後就失效了）。

### PATCH /admin/access-keys/{id}

修改金鑰設定。

**請求：**
```bash
# 停用
curl -X PATCH http://localhost:5918/admin/access-keys/1 \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{"enabled": false}'

# 清空請求數上限與模型限制
curl -X PATCH http://localhost:5918/admin/access-keys/1 \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{"clear": ["request_limit", "allowed_models"]}'
```

> **JSON 裡傳 `null` 表示「不改這個欄位」**，不是「清空」。要真的清空 `expires_at` / `duration_days` / `request_limit` / `bound_account_ids` / `allowed_models`，必須把欄位名放進 `clear` 陣列。`clear` 裡出現其它欄位名回傳 400。

### DELETE /admin/access-keys/{id}

撤銷金鑰，使用它的用戶端立即斷線。

**請求：**
```bash
curl -X DELETE http://localhost:5918/admin/access-keys/1 \
  -H "Authorization: Bearer sk-your-api-key"
```

### POST /admin/access-keys/{id}/reset-usage

把 `request_count` 清零，已超額的金鑰可繼續使用。

**請求：**
```bash
curl -X POST http://localhost:5918/admin/access-keys/1/reset-usage \
  -H "Authorization: Bearer sk-your-api-key"
```

> **計數口徑**：每個業務請求在認證入口原子 +1，單調不減、不退還（上游報錯也算）。**`GET /v1/models` 同樣計數** —— 有些用戶端每輪對話前都會列一次模型，等於一輪消耗 2 次，設定 `request_limit` 時要留餘量。

### POST /admin/playground/chat/completions

管理面板「模型測試」頁專用的對話測試介面（v1.6.58 新增）。

- **認證：** 使用管理金鑰——單獨設定了 `ADMIN_API_KEY` 時使用 `ADMIN_API_KEY`，否則回退使用 `API_KEY`（存取金鑰無法存取 `/admin/*`）。
- **請求體與回應：** 請求體參數與回應格式（含 `stream: true` 時的串流 SSE 回應）與 [`POST /chat/completions`](#post-chatcompletions)（即 `/v1/chat/completions`）完全相同，詳見該節說明。
- **用途：** 供管理面板的「模型測試」頁使用，修復單獨設定 `ADMIN_API_KEY` 時測試頁發送訊息回傳 401 的問題。外部用戶端仍應使用 `/v1/chat/completions`（或 `/openai/v1/chat/completions`）與業務金鑰。

**請求：**
```bash
curl -X POST http://localhost:5918/admin/playground/chat/completions \
  -H "Authorization: Bearer YOUR_ADMIN_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "gemini-flash",
    "messages": [
      {"role": "user", "content": "你好"}
    ]
  }'
```

## 系統 API

### GET /health

健康檢查（Docker 探針適配）。

**請求：**
```bash
curl http://localhost:5918/health
```

**回應：**
```json
{"status":"ok","service":"gemini2api"}
```

## 錯誤碼

| 狀態碼 | 說明 |
|--------|------|
| 200 | 成功 |
| 400 | 參數錯誤 |
| 401 | 未認證（API Key 無效或缺失） |
| 403 | 禁止（API Key 無效） |
| 500 | 伺服器錯誤 |
| 502 | 上游錯誤（`api_error`），包括谷歌回了一句固定的失敗套話代替回答，見[谷歌端故障](#谷歌端故障) |
| 503 | 服務不可用（無可用帳號） |
| 504 | 生成超時（`timeout_error`：上游遲遲不出結果，依超時預算掐斷），見[超時](#超時) |

**錯誤回應格式：**
```json
{
  "error": {
    "message": "Invalid API key",
    "type": "invalid_request_error"
  }
}
```

## 速率限制

如果啟用了速率限制（`RATE_LIMIT_ENABLED=true`），超過限制的請求會返回 429 狀態碼：

```json
{
  "error": {
    "message": "Rate limit exceeded",
    "type": "rate_limit_error"
  }
}
```

## 超時

生成超時**按模型族分層**（非流式與流式同一個預算），可用 `GENERATE_TIMEOUTS` 覆寫（舊配置寫 `argon=` 仍接受並等同 `carbon`）：

| 模型族 | 預設超時 |
|------|------|
| flash-lite | 60 秒 |
| flash | 120 秒 |
| pro | 300 秒 |
| carbon | 300 秒 |
| 認不出的族 | 60 秒 |

疑似生圖的請求與 `GENERATE_TIMEOUT_IMAGE`（預設 180 秒）**取大**。超時不再重試三遍 —— 失敗就是失敗。

**流式請求**同樣受這個預算約束：第一次進展（內文 / 思考 / 生成圖片 / Canvas 有了新內容）必須在預算內到達，等回應標頭的時間也算在內；之後相鄰兩次進展的間隔同樣不能超過預算。谷歌排隊時每 60 秒送一個不含任何內容的心跳幀 `[{"37":[0]}]`，它**不算進展**；重複的幀、只帶對話中繼資料的幀也不算。不會比族預算更早掐斷：同帳號 pro 不開思考做難題時，60 秒才回回應標頭、89 秒才出內文是正常回答。附件上傳的時間不計入。到點後服務會先中止與谷歌的傳輸，再把 `timeout_error` 事件送給用戶端。

超時回 **504**，錯誤類型 `timeout_error`，用各協議自己的錯誤內文：OpenAI / Gemini 原生 / Responses 是 `{"error": {..., "type": "timeout_error"}}`，Anthropic 是 `{"type": "error", "error": {"type": "timeout_error", ...}}`（過去是純文字的 `500 Internal Server Error`，SDK 解析不了、也不會依超時重試）。流式請求（含帶工具的偽流式）已經回過 200，超時是協議內的錯誤事件：OpenAI 的 error 幀 `type` 為 `timeout_error`、`code` 為 `504`；Anthropic 的 `error` 事件與 Gemini 原生 NDJSON 的錯誤行 `type` 為 `timeout_error`；Responses 的 `response.failed` 裡 `error.code` 為 `timeout_error`。生圖介面 `/v1/images/generations` 同樣回 504 + `timeout_error`；深度研究介面（`/gemini/v1beta/deepresearch`，以及 `/gemini/v1beta/deepresearch/interact` 的非流式請求）回 504，錯誤內文是 `{"detail": "..."}`。

- 開了 `FALLBACK_ENABLED` 時，`/v1/chat/completions` 在還沒向用戶端送出內文前會先嘗試第三方兜底，兜到了就不報錯；另外三個協議沒有第三方兜底，直接回上面的錯誤。
- 超時不會退回不思考重試，也不會用完整 prompt 重試：這一輪的預算已經花完，再試只會讓用戶端再等一整輪。
- 超時是谷歌那邊卡住、不是 cookie 失效：不計入帳號的連續失敗，不會因此把帳號標成 `expired`（只記一次錯誤、短暫冷卻）。
- 建立連線階段的超時（幾秒就回來、沒吃掉生成預算）照舊先在同一帳號上重試幾次；重試用完也按超時處理：回 504、不計入連續失敗、不再退回不思考或用完整 prompt 重試。

> [!IMPORTANT]
> 非流式路徑在生成回傳之前**連線上是零位元組輸出**，所以這是**首位元組**超時而不是閒置超時。
> **pro 非流式最長要乾等 300 秒，會超過常見前置代理的首位元組上限**（EdgeOne 免費版 15 秒，不少反向代理預設 60 秒），這時用戶端拿到的是代理的 504 而不是本服務的錯誤內文。
> 本服務自己的超時同樣是 504，但帶上面的 JSON 錯誤內文（`timeout_error`），據此可以和代理的 504 區分開。
> 有前置代理的部署建議對這類請求直接用 `stream: true`（流式先送首幀、等待期間有保活幀）；流式請求同樣受上表的預算約束，規則見上。

## 谷歌端故障

谷歌那邊某個模型族整體出問題時（2026-10-26 實測 gemini-flash 兩段故障，三個帳號都中招，同帳號的 flash-lite、pro 正常），表現有兩種：排隊卡住（60 秒才回回應標頭，之後每 60 秒一個空心跳幀，按上面的[超時](#超時)處理），或者 1 秒左右就回一句固定的失敗套話。

**失敗套話**：整段回答（去掉首尾空白、連續空白壓成一個、不分大小寫）恰好是 `I seem to be encountering an error. Can I try something else for you?`（或 `GEMINI_FAILURE_REPLIES` 裡追加的某句）時，按上游失敗處理：換下一個帳號重試；全部失敗時 `/v1/chat/completions` 先試第三方兜底，否則回 **502 `api_error`**（OpenAI / Gemini 原生 / Responses 是 `{"error": {..., "type": "api_error"}}`，Anthropic 是 `{"type": "error", "error": {"type": "api_error", ...}}`，生圖介面同樣 502）。流式請求與別的上游錯誤一樣是協議內的錯誤事件：OpenAI 的 error 幀 `type` 為 `api_error`、`code` 為 `502`；Anthropic 的 `error` 事件與 Gemini 原生 NDJSON 的錯誤行 `type` 為 `api_error`；Responses 的 `response.failed` 裡 `error.code` 為 `internal_error`；深度研究介面照舊回 500。包含這句、以它開頭、帶生成圖片的回答都不算，使用者本來就讓模型複述這句時也不算。套話不會寫進對話紀錄，帳號只短暫冷卻、不計入連續失敗。流式請求會先扣住還可能長成這句的開頭（只影響回答開頭這一小段），確認不是才放出去。 v1.6.47 起，谷歌的「語言模型」類拒答套話（如 `我只是一个语言模型，无法提供这方面的帮助。`、`I'm just a language model, so I can't help you with that.`）同樣內建識別、同樣換帳號 / 兜底 / 502，但不計入模型熔斷（它也可能是某個問題每次都會觸發的真拒答）。 比較時彎引號按直引號算。

**模型故障熔斷**（只作用於 `/v1/chat/completions`）：視窗（`MODEL_BREAKER_WINDOW`，預設 300 秒）內有 `MODEL_BREAKER_THRESHOLD`（預設 2）個**不同請求**在同一個模型族上疑似故障地失敗——失敗套話、幾乎沒收到資料（< 1KB）的非流式生成超時、一次進展都沒有的流式超時——熔斷就打開 `MODEL_BREAKER_COOLDOWN`（預設 60）秒。這期間開了 `FALLBACK_ENABLED` 且有兜底候選的 `/v1/chat/completions` 請求**直接由第三方兜底回答**，不再先白等一個預算（流式請求照常先收到首幀，等兜底期間有保活幀）；兜底沒答出來就照常呼叫谷歌，之後不再重複兜底。到期後放一個真實請求去試探谷歌：成功立即恢復，失敗開放期翻倍（封頂 `MODEL_BREAKER_MAX_COOLDOWN`）。沒開兜底的請求、其他協議、深度研究、生圖一律照常呼叫谷歌，它們的結果照樣更新熔斷狀態；只影響故障的那個族。各族狀態見 `GET /admin/status`（和 `GET /admin/accounts`）的 `model_breakers`；行程重啟後清空。

## 最佳實踐

1. **使用 conversation_id 維持上下文**：對於需要多輪對話的場景，使用相同的 conversation_id
2. **實現重試邏輯**：對於 5xx 錯誤實現指數退避重試
3. **監控使用統計**：定期檢查 `/admin/usage-stats/summary` 了解服務狀態
4. **定期更新 Cookie**：監控帳號健康狀態，及時更新過期 Cookie
5. **使用流式輸出**：對於長回應，使用 `stream: true` 改善使用者體驗
