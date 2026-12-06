# API 레퍼런스

Gemini2API의 모든 API 엔드포인트 상세 정보입니다.

## 인증

모든 API 요청에는 인증이 필요합니다. 요청 헤더와 쿼리 파라미터를 포함해 총 5가지 인증 채널을 지원합니다(Gemini 공식 SDK 표준인 `x-goog-api-key` 헤더와 `?key=` 쿼리 파라미터, 기존 호환용 `?token=` 쿼리 파라미터 포함):

### Bearer Token (권장)

```bash
curl -H "Authorization: Bearer sk-당신의키"
```

### API Key 헤더

```bash
curl -H "x-api-key: sk-당신의키"
```

### x-goog-api-key 헤더 (Gemini 공식 SDK)

```bash
curl -H "x-goog-api-key: sk-당신의키"
```

### `?key=` 쿼리 파라미터 (Gemini 공식 SDK)

```bash
curl "http://localhost:5918/gemini/v1beta/models?key=sk-당신의키"
```

### 인증 채널 우선순위 및 주의사항

- **채널 우선순위(총 5개)**: `Authorization: Bearer` → `x-api-key` → `?token=` → `x-goog-api-key` → `?key=`.
  - 앞의 세 가지는 기존 채널로 순서가 그대로 유지됩니다. 새로 추가된 `x-goog-api-key`와 `?key=`(Gemini 공식 SDK 표준 인증 방식)는 앞의 세 채널에서 모두 키가 제공되지 않은 경우에만 폴백으로 읽히므로, "SDK에 자리표시자 키를 넣고 실제 키를 `?token=`으로 전달"하는 기존 연동 방식이 깨지지 않습니다.
- **관리 인터페이스(`/admin/*`) 제한**: 관리 인터페이스 `/admin/*`는 `x-goog-api-key`와 `?key=` 두 신규 채널을 **인식하지 않으며**, 앞의 세 가지(`Authorization: Bearer`, `x-api-key`, `?token=`)만 허용합니다.
- **보안 주의**: 키를 쿼리 파라미터(`?key=` / `?token=`)에 넣으면 리버스 프록시와 컨테이너의 액세스 로그에 노출될 수 있으므로, 가급적 요청 헤더로 전달하는 것을 권장합니다.

> API Key는 `.env` 파일의 `API_KEY` 값 또는 서비스 시작 로그에서 확인 가능합니다.

### 사용할 수 있는 두 가지 키

| 종류 | 출처 | 접근 범위 | 집계 |
|------|------|--------|------|
| `API_KEY`(`.env`) | 첫 시작 시 자동 생성 또는 직접 설정 | 업무 API + `/admin/*`(`ADMIN_API_KEY`를 따로 설정하지 않은 경우) | 안 함 |
| 액세스 키 | 관리자가 패널 "액세스 키" 페이지 또는 `POST /admin/access-keys`로 발급 | **업무 API만**. `/admin/*`에는 접근 불가 | 요청마다 +1 |

액세스 키는 **추가** 계층입니다: `API_KEY`는 항상 모든 권한을 가지며, 액세스 키를 하나도 발급하지 않으면 인증 동작은 이전 버전과 완전히 동일합니다. 액세스 키는 각각 유효 기간, 요청 한도, 바인딩 계정, 허용 모델을 가질 수 있습니다(자세한 내용은 `POST /admin/access-keys`).

액세스 키가 거부될 때(비활성 / 만료 / 한도 초과)의 상태 코드는 401이며, 본문의 `message`에 구체적인 사유가 담깁니다.

## 표준 베어 경로

v1.6.4부터 각 API는 두 가지 경로 형식을 지원합니다:

### 접두사 경로 (제공자별 명시)

아래 엔드포인트 문서에서 사용하는 형식입니다:

- OpenAI: `/openai/v1/chat/completions`, `/openai/v1/models`
- Claude: `/claude/v1/messages`, `/claude/v1/messages/count_tokens`
- Gemini: `/gemini/v1beta/models/{model}:generateContent`, `:streamGenerateContent`

### 표준 베어 경로 (v1.6.4 신규)

주요 SDK가 `base_url`에 접미사 없이 즉시 작동하도록 표준 경로를 노출합니다:

**OpenAI 형식**:
- `/v1/chat/completions`
- `/v1/models`

**Claude 형식**:
- `/v1/messages`
- `/v1/messages/count_tokens`

**Gemini 형식**:
- `/v1beta/models/{model}:generateContent`
- `/v1beta/models/{model}:streamGenerateContent`
- `/v1beta/models`

> [!IMPORTANT]
> **단일 모델**(v1.6.50부터): `GET /v1/models/{model}`(`/openai/v1` 아래도 동일)은 OpenAI 형식으로 모델 하나를 반환합니다. 목록과 같은 기준이며, 목록에 없으면 404 `model_not_found`. OpenAI SDK의 `models.retrieve`용입니다.

> 베어 `/v1/models`는 OpenAI 형식을 반환합니다(하나의 경로로 두 형식을 반환할 수 없음). Claude 형식 모델 목록이 필요하면 `/claude/v1/models`를 사용하세요.

## 🧠 모델과 사고 수준

| 목록에 표시되는 실제 이름 | 웹 이름 | 포지셔닝 | 사용 가능한 구 이름 / 별칭 |
|------|------|------|------|
| `gemini-auto` | Auto | 자동 선택 | `gemini-flash-lite` |
| `gemini-4-hydrogen` | 4 Hydrogen | 일상 작업 | `gemini-flash`, `gemini-hydrogen` |
| `gemini-4-neon` | 4 Neon | 심층 분석 | `gemini-pro`, `gemini-neon` |
| `gemini-4-carbon` | 4 Carbon *(11-24 이전 `4 Argon`)* | 코드 및 복잡한 작업. **계정 하트비트에 해당 모델이 있을 때만 목록에 표시** | `gemini-argon`, `gemini-4-argon`, `gemini-carbon` |

- **웹 실제 이름이 목록에 동적으로 반영됩니다**: `/v1/models`(OpenAI), `/claude/v1/models`, `/gemini/v1beta/models` 등 모델 목록과 패널에는 각 계정의 하트비트가 보고한 Gemini 웹 실제 이름(`gemini-` + 소문자 슬러그)이 하트비트 순서대로 표시됩니다(다중 계정은 합집합으로 중복 제거). `gemini-4-carbon` 같은 비기본 모델은 최소 한 계정의 하트비트에 실제로 포함될 때만 목록에 나타납니다. Google이 웹에서 모델 이름을 바꾸거나 새 모델을 추가하면 다음 하트비트에서 자동으로 반영되며 서비스를 업그레이드할 필요가 없습니다.
- **구 이름·별칭 호환 및 변경 이력 영구 저장**: `gemini-pro` / `gemini-flash` / `gemini-flash-lite`, `gemini-argon` / `gemini-4-argon`, 그리고 버전 번호 없는 계열명(`gemini-neon` / `gemini-hydrogen` / `gemini-carbon`) 등 기존 이름은 목록에 표시되지는 않지만 모두 숨은 별칭으로 계속 호출할 수 있습니다. 또한 하트비트로 한 번이라도 확인된 실제 이름은 `data/`(예: `data/model-names.json`)에 영구 저장되어 재시작 후에도 유지되므로, 추후 Google이 이름을 바꿔도 이전 실제 이름으로 계속 호출할 수 있습니다.
- **초기 시작 폴백**: 서비스 시작 직후 아직 어떤 계정도 하트비트에 성공하지 못한 상태에서는 빈 목록을 방지하기 위해 임시로 `gemini-pro` / `gemini-flash` / `gemini-flash-lite`를 표시하며, 하트비트 성공 후 웹 실제 이름으로 전환됩니다.
- **`gemini-flash-thinking`은 폐지되었습니다**: "flash + 사고 모드"라는 가짜 모델이었을 뿐이며, 이제 사고는 모든 모델이 가진 수준입니다(아래 참고). 기존 클라이언트 호환을 위해 `gemini-flash-thinking`, `gemini-2.5-flash-thinking`, `gemini-2.0-flash-thinking`과 내부 이름 `gemini-3-flash-thinking*`은 **계속 호출할 수 있습니다**(`gemini-4-hydrogen` / `gemini-flash`의 숨은 별칭). 다만 어떤 모델 목록에도 나타나지 않습니다. 사고 내용이 필요하면 수준 파라미터를 지정하세요. 예외: 액세스 키의 "허용 모델"에 `gemini-flash-thinking`이 포함된 경우 그 키의 모델 목록에는 계속 표시됩니다(그것만 허용한 예전 키가 빈 목록을 받지 않도록). 새로 발급하는 키에는 `gemini-4-hydrogen`을 선택하거나 `gemini-flash`를 지정하세요(둘 다 같은 모델로 호환됩니다). ⚠️ 동작 변경: 예전 클라이언트가 수준 없이 `gemini-flash-thinking`을 호출하면 v1.6.42에서는 사고 내용이 반환되었지만 이제는 반환되지 않습니다(요청하지 않은 사고는 반환하지 않음).
- **사고는 3단계**: `low` / `medium` / `high`, 웹의 낮음 / 중간 / 높음에 대응합니다(실측상 `high`가 가장 깊고 가장 느림. `low`와 `medium`의 차이는 실측에서 구분되지 않았습니다).
- **기본값 `low`**: 클라이언트가 **수준을 지정하지 않으면**(사고 파라미터를 전혀 보내지 않은 경우와, 사고는 요청했지만 몇 단계인지 밝히지 않은 경우) "기본 사고 수준"(환경 변수 `DEFAULT_THINKING_LEVEL` 또는 패널의 "설정 → 사고", 저장 즉시 적용·재시작 불필요)을 사용합니다. 출고 기본값은 `low`.
  - ⚠️ **속도 비용**: 실측상 기본 `low`는 사고하지 않을 때보다 **요청당 평균 약 5초 더 걸립니다**(flash 간단한 질문: 6.5 / 8.8초 → 8.6 / 16.6초). 속도가 가장 중요하면 기본값을 **`off`**로 설정하세요(사고 안 함·가장 빠름. 이전 버전에서 파라미터 없이 보낼 때와 업스트림 요청이 완전히 같음). 앞단 프록시에 첫 바이트 타임아웃이 있는 경우(EdgeOne 무료 15초 등) 비스트리밍 요청에 특히 주의하세요.스트리밍에도 비용이 있습니다: 사고를 요청하지 않은 요청은 기본값으로 켠 사고를 반환하지 않으므로 **본문은 사고가 끝난 뒤에 시작됩니다**(그동안 keep-alive 프레임을 보내므로 프록시가 연결을 끊지 않습니다). 추론이 필요한 질문에서 `gemini-pro`의 `low`는 실측 총 36~47초였습니다. 첫 토큰까지의 시간이 중요하면 `off`를 쓰세요. ⚠️ `off`(그리고 기본 수준 자체)는 **수준을 지정하지 않은** 요청에 적용됩니다: 사고 파라미터를 보내지 않은 요청과, 사고는 요청했지만 몇 단계인지 밝히지 않은 요청(Claude Code의 기본 설정 요청이 바로 이런 경우이므로 Claude Code도 기본 수준을 따릅니다). 클라이언트가 **수준을 명시적으로 지정한** 경우(Codex / Cursor가 low/medium/high를 고른 경우, Anthropic이 `budget_tokens`를 보낸 경우, Claude Code의 `/effort max` 등)에는 기본 수준이 적용되지 않습니다. 모든 사고를 끄려면(진짜 가장 빠름) 아래 마스터 스위치(`EXTENDED_THINKING_ENABLED=false`)를 끄세요.
  - 클라이언트가 **사고를 전혀 요청하지 않은** 경우, 기본 수준으로 켠 사고는 **생성에만 쓰이고 절대 반환되지 않습니다**: `reasoning_content` / `thinking` 블록 / 사고 part가 추가되지 않으며 사고하지 않은 응답과 필드 단위로 동일합니다(엄격한 클라이언트도 오류가 나지 않음). 사고 내용은 클라이언트가 **사고를 요청한** 경우(수준 지정 여부와 무관)에만 반환합니다(네이티브 Gemini는 여전히 `includeThoughts`만 봅니다). 기본 수준이 `off`이면 사고는 요청했지만 수준을 밝히지 않은 요청도 사고하지 않으므로 반환할 사고가 없습니다.
- **Claude Code**(최신 버전): 모든 요청에 `adaptive` + `effort: high`(high는 Claude Code의 출고 설정으로, 바꾸지 않으면 매 요청이 이 값)가 붙으므로 별도 설정 없이 여기의 기본 수준(출고 `low`, 속도 우선)을 따릅니다. 특정 세션에서 더 깊이 생각하게 하려면 Claude Code에서 `/effort max`(또는 `xhigh`)를 실행하세요 → high. `/effort low` / `medium`도 해당 수준으로 처리됩니다.
- **마스터 스위치** `EXTENDED_THINKING_ENABLED=false`: 클라이언트가 명시적으로 요청해도 항상 사고하지 않습니다. 이것이 **진짜 가장 빠른** 모드입니다. 패널의 "설정 → 사고 → '사고 허용(마스터 스위치)'"에 항상 표시되며 저장하면 즉시 적용됩니다. 기본 사고 수준과의 역할 분담: 기본 수준은 수준을 지정하지 않은 요청(Claude Code의 기본 설정 요청 포함)만, 마스터 스위치는 수준을 명시한 클라이언트까지 적용됩니다.
- 패널의 "모델 테스트" 페이지는 기존 "사고" 체크박스 대신 **수준 선택**(낮음 / 중간 / 높음, 기본 낮음)을 사용합니다. 선택한 수준은 `reasoning_effort`로 전송되고 사고 과정은 답변 위에 표시됩니다. "기본 수준(파라미터 없음)" 항목도 있습니다: `reasoning_effort`를 보내지 않아 일반 클라이언트와 같은 경로를 타므로 설정의 기본 사고 수준(`off` 포함)의 실제 속도를 측정할 수 있습니다(사고 내용은 규정대로 반환되지 않음).

프로토콜별 수준 지정(**수준을 지정하지 않으면 기본 수준을 사용**하며, 사고를 전혀 요청하지 않은 요청에는 사고를 반환하지 않음):

| 프로토콜 | 파라미터 | 값 → 수준 |
|------|------|------|
| OpenAI `/v1/chat/completions` | `reasoning_effort` | `low` / `medium` / `high`. `minimal` → low, `xhigh` → high. `none` → 사고 안 함. 인식할 수 없는 값 → 기본 수준을 따름(오류 없음) |
| OpenAI `/v1/responses` | `reasoning.effort`(또는 최상위 `reasoning_effort`) | 위와 같음 |
| 모델명 접미사(v1.6.52부터, OpenAI chat / Responses / Anthropic 공통) | `gemini-pro@think=high` | `@think=` 뒤에 `none` / `low` / `medium` / `high`(위와 같은 별칭). 접미사가 요청 본문의 사고 파라미터보다 **우선**하며, 모델명만 지정할 수 있는 클라이언트용 |
| Anthropic `/v1/messages` | `thinking` | `{"type":"enabled","budget_tokens":N}`: `N<2048` → low, `2048–4095` → medium, `≥4096` → high. `{"type":"adaptive"}` 또는 잘못된 budget → `output_config.effort`를 봄: `low` / `medium`은 해당 수준, `xhigh` / `max` → high, `high`(Claude Code의 출고 설정, 명시적 선택이 없는 것으로 간주) 또는 없음 → 기본 수준을 따름. `{"type":"disabled"}` → 사고 안 함. 인식할 수 없는 `type`은 보내지 않은 것으로 처리 |
| Gemini 네이티브 `generateContent` / `streamGenerateContent` | `generationConfig.thinkingConfig` | `thinkingLevel`: `LOW` / `MEDIUM` / `HIGH`(`MINIMAL` → low, 미지정 → 기본 수준을 따름). `thinkingBudget`: `0` → 사고 안 함, `-1`(자동) → 기본 수준을 따름, `>0`은 2048 / 4096 기준으로 구분. 둘 다 주면 `thinkingLevel` 우선. `includeThoughts: true`만 주면 → 기본 수준을 따름. `includeThoughts: true`일 때만 응답에서 사고를 반환(`"thought": true` part) |

## OpenAI 호환 API

### POST /openai/v1/chat/completions

OpenAI 형식의 대화 완성 API입니다.

**요청**:

```bash
curl -X POST http://localhost:5918/openai/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "model": "gemini-2.0-flash",
    "messages": [
      {"role": "user", "content": "안녕하세요"}
    ],
    "stream": false,
    "temperature": 0.7,
    "max_tokens": 1000,
    "conversation_id": "optional-conv-id"
  }'
```

**요청 파라미터**:

| 파라미터 | 타입 | 필수 | 설명 |
|---------|------|------|------|
| `model` | string | ✅ | 모델 ID (예: gemini-flash) |
| `messages` | array | ✅ | 메시지 배열. `content`는 문자열 또는 객체 배열 (멀티모달 지원) |
| `stream` | boolean | ❌ | 스트리밍 응답 (기본값: false) |
| `temperature` | number | ❌ | 응답 창의성 (0.0-2.0, 기본값: 0.7) |
| `max_tokens` | integer | ❌ | 최대 응답 길이 (기본값: 4096) |
| `top_p` | number | ❌ | 누적 확률 샘플링 (0.0-1.0) |
| `conversation_id` | string | ❌ | 대화 컨텍스트 ID (멀티턴 이어가기, 규칙은 아래 "멀티턴 이어가기" 참고) |
| `tools` | array | ❌ | 함수 호출 도구 정의 |

**서드파티 모델에 전달하는 파라미터**(v1.6.49부터): `temperature`, `top_p`, `stop`, `presence_penalty`, `frequency_penalty`, `seed`, `response_format`, `max_tokens` / `max_completion_tokens`, `parallel_tool_calls`, `stream_options`(스트리밍일 때만)를 OpenAI 호환 서드파티 모델과 서드파티 폴백에 그대로 전달합니다(빈 값은 보내지 않고, `parallel_tool_calls`는 도구가 있을 때만 보냄. Anthropic 계열 업스트림에는 `stop`만 전달하며, 새 Claude는 `temperature`와 `top_p`를 함께 받지 않으므로 이 둘은 보내지 않음). Gemini 웹에는 이런 설정이 없으므로 Gemini 경로에서는 무시합니다. `developer` 역할은 `system`으로 처리합니다(Gemini 경로에서는 프롬프트에 포함하고, 서드파티에는 `system`으로 보냄).

**멀티턴 이어가기(`conversation_id`)**: 같은 `conversation_id`의 이후 턴은 업스트림 Gemini의 같은 대화를 이어 갑니다. 최신 사용자 메시지만 보내고, 직전 턴에서 기록한 이어가기 메타데이터(`[cid, rid, rcid]`)를 함께 보냅니다. Gemini 웹의 대화는 특정 계정에 속하므로 이후 턴은 **직전 턴을 처리한 계정에 고정**됩니다. 스트리밍 요청도 똑같이 이어 가지만 스트리밍 응답에는 `conversation_id`가 담기지 않으므로 클라이언트가 직접 붙여야 합니다(비스트리밍에서 붙이지 않으면 서버가 하나 만들어 응답의 `conversation_id` 필드로 돌려줍니다). 아래 중 하나에 해당하면 **자동으로 전체 기록을 다시 보내 새 대화를 시작**합니다(성공하면 새 대화와 계정을 기록하고 다음 턴은 정상적으로 이어 감). 마지막 한 문장만 보내 조용히 컨텍스트를 잃는 일은 없습니다:

- 그 계정을 쓸 수 없음: 만료, 삭제, 이번 액세스 키의 바인딩 계정 밖, 또는 (풀에 계정이 여러 개일 때) 포화;
- 기록된 이어가기 메타데이터를 쓸 수 없음(업그레이드 전에 저장되어 계정이 기록되지 않은 옛 대화 포함: 첫 턴은 전체 기록을 보내고 이후 이어가기로 돌아감);
- 직전 턴을 타사 폴백이 답했거나, 업스트림이 그 턴의 이어가기 지점을 주지 않음;
- 새 턴이 사용자 메시지 한 개가 아님: 도구 결과(`role: "tool"`, 또는 사용자 메시지 안의 `tool_result` 블록)를 담고 있거나, 직전 답변 뒤에 메시지가 여러 개 이어짐;
- Gem 모델을 쓰고 있고 Gem에 바인딩된 계정이 대화의 계정과 다름(Gem 우선).

Google 쪽에서 대화가 정말 만료되어 이어가기 요청이 실패하면 여전히 전체 기록으로 한 번 재시도합니다(타임아웃 제외, [타임아웃](#타임아웃) 참고). 고정한 계정이 실제로 보낼 때에야 쓸 수 없게 된 경우(예: 막 포화됨)에도 똑같이 전체 기록을 다시 보내며, 이번 턴의 사고 수준은 그대로 유지합니다.

**멀티모달 content 형식**:

`content`는 문자열 (텍스트만) 또는 객체 배열 (텍스트와 이미지 지원):

```json
{
  "role": "user",
  "content": [
    {"type": "text", "text": "이것은 무엇입니까"},
    {
      "type": "image_url",
      "image_url": {
        "url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
      }
    }
  ]
}
```

지원되는 content 타입:
- `text`: 순수 텍스트 콘텐츠
- `image_url`: 이미지, Base64 Data URI (`data:image/...;base64,...`) 및 원격 HTTP URL 지원

**메시지 형식**:

```json
{
  "role": "user|assistant|system",
  "content": "텍스트 또는 배열"
}
```

**응답 (비스트리밍)**:

```json
{
  "id": "chatcmpl-xxx",
  "object": "chat.completion",
  "created": 1234567890,
  "model": "gemini-2.0-flash",
  "choices": [
    {
      "index": 0,
      "message": {
        "role": "assistant",
        "content": "응답 텍스트"
      },
      "finish_reason": "stop"
    }
  ],
  "usage": {
    "prompt_tokens": 10,
    "completion_tokens": 50,
    "total_tokens": 60
  },
  "conversation_id": "conv-xxx"
}
```

**응답 (스트리밍)**:

```
data: {"choices":[{"delta":{"content":"응답"}}]}
data: {"choices":[{"delta":{"content":" 텍스트"}}]}
data: [DONE]
```

**에러 응답**:

```json
{
  "error": {
    "message": "오류 설명",
    "type": "invalid_request_error",
    "code": "invalid_model"
  }
}
```

### GET /openai/v1/models

사용 가능한 모델 목록 조회

**요청**:

```bash
curl http://localhost:5918/openai/v1/models \
  -H "Authorization: Bearer sk-당신의키"
```

**응답**:

```json
{
  "object": "list",
  "data": [
    {
      "id": "gemini-auto",
      "object": "model",
      "created": 1234567890,
      "owned_by": "google"
    },
    {
      "id": "gemini-4-hydrogen",
      "object": "model",
      "created": 1234567890,
      "owned_by": "google"
    },
    {
      "id": "gemini-4-neon",
      "object": "model",
      "created": 1234567890,
      "owned_by": "google"
    },
    {
      "id": "gemini-4-carbon",
      "object": "model",
      "created": 1234567890,
      "owned_by": "google"
    }
  ]
}
```

> 💡 **모델 선택 가이드**: 목록에 표시되는 이름은 각 계정의 하트비트가 보고한 Gemini 웹의 실제 이름입니다(구 이름 `gemini-flash-lite` / `gemini-flash` / `gemini-pro` / `gemini-argon`도 별칭으로 계속 호출 가능).
> - `gemini-auto`(웹: `Auto`, 구 `gemini-flash-lite`): 자동 선택 등급. 가장 가볍고 빠르며, 다른 모델이 사용량 제한에 걸렸을 때 대체 옵션으로 활용할 수 있습니다.
> - `gemini-4-hydrogen`(웹: `4 Hydrogen`, 구 `gemini-flash`): 일상 작업용. 가장 빠르며(응답 약 4-5초), **agent / 고빈도 / 고동시성** 시나리오의 기본 선택으로 권장합니다.
> - `gemini-4-neon`(웹: `4 Neon`, 구 `gemini-pro`): 심층 분석용. 최고 품질이지만 지연 시간이 깁니다(응답 약 9-17초, 긴 컨텍스트에서 더 느림).
> - `gemini-4-carbon`(웹: `4 Carbon`, 11-24 이전 `4 Argon` / 구 `gemini-argon`): 코드 및 복잡한 작업용. 계정이 실제로 해당 모델을 가진 경우에만 목록에 표시됩니다.
>
> agent 클라이언트(많은 동시 요청 발행)는 `gemini-4-hydrogen`(`gemini-flash`)을 우선 사용하는 것이 좋습니다. 본 서비스의 스트리밍 인터페이스는 진정한 증분 스트리밍으로, 첫 글자가 생성되는 즉시 푸시를 시작합니다.


### POST /openai/v1/responses

OpenAI Responses API입니다. Chat Completions 대신 최신 Responses 프로토콜을 요구하는 클라이언트(예: 2026년 2월부로 Chat Completions 지원을 중단한 **Codex CLI** — Codex CLI를 gemini2api에 연결하려면 이 엔드포인트가 필요합니다)를 위해 추가되었습니다. 텍스트, 스트리밍, 함수/도구 호출을 지원하며, Gemini 모델과 API 관리에서 구성한 타사 모델 모두에서 사용할 수 있습니다.

**요청**:

```bash
curl -X POST http://localhost:5918/openai/v1/responses \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{
    "model": "gemini-flash",
    "input": "2+2는 얼마인가요?",
    "stream": false
  }'
```

**요청 본문**:

| 파라미터 | 타입 | 필수 | 설명 |
|---------|------|------|------|
| `model` | string | ✅ | 모델 ID (예: `gemini-flash`), 또는 API 관리에서 구성한 타사 모델 |
| `input` | string 또는 array | ✅ | 단일 문자열(사용자 메시지 하나를 축약한 형태), 또는 입력 항목 배열(아래 참고) |
| `instructions` | string | ❌ | 대화 앞에 붙는 시스템/개발자 사전 지시문 |
| `stream` | boolean | ❌ | 스트리밍 활성화 여부 (기본값: false) |
| `tools` | array | ❌ | 도구 호출용 함수 정의, **평면(flat) 구조**: `{"type":"function","name","description","parameters"}` (참고: Chat Completions의 중첩 구조 `{"type":"function","function":{...}}`와 다름) |
| `tool_choice` | string 또는 object | ❌ | `auto`, `none`, `required`, 또는 특정 도구 호출을 강제하는 `{"type":"function","name":"..."}` |
| `temperature` | number | ❌ | 무작위성 (타사 모델에는 전달됨; Gemini 경로에서는 적용되지 않음) |
| `max_output_tokens` | number | ❌ | 최대 응답 길이 (타사 모델에는 전달됨; Gemini 경로에서는 적용되지 않음) |

**`input` 배열 항목 유형**:
- `{"type":"message","role":"user"|"assistant"|"system","content":[...]}` — 콘텐츠 파트: `{"type":"input_text","text":...}`, `{"type":"input_image","image_url":"..."}`, `{"type":"output_text","text":...}`
- `{"type":"function_call","call_id","name","arguments"}` — 이전 어시스턴트의 도구 호출 턴 (멀티턴 히스토리는 직접 다시 전송)
- `{"type":"function_call_output","call_id","output"}` (또는 `"tool_result"`) — 다시 전달하는 도구 실행 결과
- 서드파티 모델(API 관리에서 설정한 모델)로 요청할 때는 `function_call` / `function_call_output`을 OpenAI 네이티브 형식(`assistant.tool_calls`와 `tool_call_id`가 붙은 `tool` 메시지, 연속된 호출은 하나의 assistant 메시지로 합침)으로 전달합니다. `function` 타입 도구만 전달하고 `web_search` 같은 내장 도구는 건너뜁니다. 서드파티가 반환한 도구 호출(스트리밍 포함)은 `function_call` 출력 항목이 됩니다(v1.6.48부터).

**지원하지 않음(조용히 무시하지 않고 명시적으로 오류 반환)**: `previous_response_id` — 이 서버는 서버 측 대화 상태를 유지하지 않습니다. 이 필드를 보내면 조용히 무시하는 대신 400 `invalid_request_error`를 반환합니다. 매 요청마다 전체 대화 내용을 `input`에 담아 다시 보내세요 (Codex CLI는 이미 이렇게 동작합니다).

**응답 (비스트리밍)**:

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
        {"type": "output_text", "text": "2 + 2 = 4", "annotations": []}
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

**응답 (스트리밍)**: 각 이벤트마다 단조 증가하는 `sequence_number`를 포함하는, 공식 프로토콜 순서를 그대로 따르는 명명된 SSE 이벤트 시퀀스입니다. `data: [DONE]` 같은 종료 표시는 **없으며** (이는 Chat Completions 방식의 관례입니다) — 완료는 `response.completed`(실패 시 `response.failed`)로 알립니다:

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
data: {"type":"response.output_text.delta","sequence_number":4,"delta":"2"}

event: response.output_text.done
data: {"type":"response.output_text.done","sequence_number":5,"text":"2 + 2 = 4"}

event: response.content_part.done
data: {"type":"response.content_part.done","sequence_number":6,...}

event: response.output_item.done
data: {"type":"response.output_item.done","sequence_number":7,...}

event: response.completed
data: {"type":"response.completed","sequence_number":8,"response":{...}}
```

도구 호출의 경우, `response.output_item.added`(타입 `function_call`) 다음에는 위의 텍스트 이벤트 대신 `response.function_call_arguments.delta` / `response.function_call_arguments.done` / `response.output_item.done`이 이어집니다.

**함수 호출 예시**:

```bash
curl -X POST http://localhost:5918/openai/v1/responses \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-api-key" \
  -d '{
    "model": "gemini-flash",
    "input": "파리 날씨가 어때요?",
    "tools": [
      {
        "type": "function",
        "name": "get_weather",
        "description": "도시의 날씨를 조회합니다",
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
응답 `output`에는 `function_call` 항목이 포함됩니다:
```json
{"id": "fc_xxx", "type": "function_call", "status": "completed", "call_id": "call_xxx", "name": "get_weather", "arguments": "{\"city\": \"파리\"}"}
```

### POST /openai/v1/images/generations

OpenAI 호환 AI 이미지 생성 API입니다. `prompt`로 이미지 생성을 트리거하며, Base64로 인코딩된 이미지를 `b64_json` 형식으로 반환합니다.

> 표준 베어 경로 `/v1/images/generations`로도 호출할 수 있습니다.

**요청**:

```bash
curl -X POST http://localhost:5918/openai/v1/images/generations \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "model": "gemini-pro",
    "prompt": "a cute cat",
    "n": 1
  }'
```

**요청 파라미터**:

| 파라미터 | 타입 | 필수 | 설명 |
|---------|------|------|------|
| `model` | string | ✅ | 모델 ID (예: gemini-pro) |
| `prompt` | string | ✅ | 생성할 이미지를 설명하는 프롬프트 |
| `n` | integer | ❌ | 생성할 이미지 개수 (기본값: 1) |

**응답**:

```json
{
  "created": 1234567890,
  "data": [
    {
      "b64_json": "iVBORw0KGgoAAAANSUhEUgAA..."
    }
  ]
}
```

> [!TIP]
> 대화 엔드포인트(`/chat/completions`, `/messages`, `:generateContent`)에서 모델이 이미지를 생성하면, 생성된 이미지가 자동으로 응답에 삽입됩니다(markdown 이미지 / Claude image block / Gemini inlineData).

## Claude 호환 API

### POST /claude/v1/messages

Claude 형식의 메시지 생성 API입니다.

**요청**:

```bash
curl -X POST http://localhost:5918/claude/v1/messages \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "model": "gemini-2.0-flash",
    "max_tokens": 1024,
    "messages": [
      {"role": "user", "content": "안녕하세요"}
    ],
    "stream": false
  }'
```

**요청 파라미터**:

| 파라미터 | 타입 | 필수 | 설명 |
|---------|------|------|------|
| `model` | string | ✅ | 모델 ID |
| `max_tokens` | integer | ✅ | 최대 응답 길이 |
| `messages` | array | ✅ | 메시지 배열 |
| `stream` | boolean | ❌ | 스트리밍 응답 |
| `temperature` | number | ❌ | 응답 창의성 |
| `system` | string | ❌ | 시스템 프롬프트 |

**응답**:

```json
{
  "id": "msg-xxx",
  "type": "message",
  "role": "assistant",
  "content": [
    {
      "type": "text",
      "text": "응답 텍스트"
    }
  ],
  "model": "gemini-2.0-flash",
  "stop_reason": "end_turn",
  "stop_sequence": null,
  "usage": {
    "input_tokens": 10,
    "output_tokens": 50
  }
}
```

#### 확장 사고(`thinking`)

| 파라미터 | 타입 | 필수 | 설명 |
|---------|------|------|------|
| `thinking` | object | ❌ | 사고 수준을 지정합니다. **보내지 않으면 업스트림은 "기본 사고 수준"(출고 기본값 `low`)으로 사고하지만, 응답에는 `thinking` 블록을 절대 넣지 않으며 이전과 완전히 동일합니다** |
| `output_config` | object | ❌ | 그 안의 `effort`만 읽으며, `thinking`과 함께 수준을 정합니다(사용법은 아래 `adaptive` 줄 참고). `thinking` 없이 `output_config.effort`만 보내면 효과가 없습니다(사고 파라미터를 보내지 않은 것으로 처리). 형태가 올바르지 않으면(객체가 아니거나 `effort`를 인식할 수 없음) 지정하지 않은 것으로 보며 오류를 내지 않습니다 |

- `{"type":"enabled","budget_tokens":N}`: 켜기. `N`은 `<2048` / `2048–4095` / `>=4096` 기준으로 낮음／중간／높음 3단계에 대응합니다. 유효한 `budget_tokens`가 있으면 그것으로 수준이 정해지며 `output_config.effort`보다 우선합니다.
- `{"type":"adaptive"}`: 켜기. 수준은 `output_config.effort`를 보고 정합니다: `low` / `medium`은 해당 수준, `xhigh` / `max` → high, `high`(Claude Code의 출고 설정, 명시적 선택이 없는 것으로 간주) 또는 없음 → 기본 사고 수준을 따릅니다. `budget_tokens`가 없거나 잘못된 경우도 같음.
- `{"type":"disabled"}` / `{"type":"between_tools"}`: 사고하지 않음(명시적 끄기. 기본 수준이 적용되지 않으며 `output_config.effort`가 무엇이든 무시됨).

사고 내용은 Anthropic 규격의 `thinking` 콘텐츠 블록으로, `text` / `tool_use` 블록**앞에** 반환됩니다. 스트리밍에서는 `content_block_start(thinking)` → `thinking_delta` → `content_block_stop` 순서입니다.

⚠️ **`signature`는 포함하지 않습니다**(유효한 서명을 만들 수 없기 때문입니다. 빈 문자열이나 임의의 서명을 넣는 것이 더 위험합니다 — 클라이언트가 실제 API로 되돌려 보내면 400). 단계는 웹의 낮음 / 중간 / 높음에 대응합니다(실제 계정 측정에서 high가 가장 깊음. low와 medium은 구분되지 않았습니다). `EXTENDED_THINKING_ENABLED=false`이면 `thinking`을 보내도 사고 경로를 사용하지 않습니다.

⚠️ **본문이 시작된 뒤에 도착한 사고 증분은 버려집니다**(스트리밍): Anthropic 블록 순서상 `text` 블록 뒤에 `thinking` 블록을 열거나 이어 붙일 수 없습니다(잃어버린 문자 수는 WARNING으로 기록됩니다). 완전한 사고 체인이 필요하면 블록 순서 제약이 없는 OpenAI 프로토콜의 `reasoning_content`를 사용하세요. 본문은 항상 완전합니다. `thinking`이 객체가 아니면 **보내지 않은 것**으로 처리하고 200을 반환합니다.

### GET /claude/v1/models

Claude 호환 모델 목록

**요청**:

```bash
curl http://localhost:5918/claude/v1/models \
  -H "Authorization: Bearer sk-당신의키"
```

**응답**:

```json
{
  "data": [
    {
      "id": "gemini-auto",
      "type": "model",
      "created_at": "2026-11-24T12:00:00Z",
      "display_name": "gemini-auto"
    },
    {
      "id": "gemini-4-hydrogen",
      "type": "model",
      "created_at": "2026-11-24T12:00:00Z",
      "display_name": "gemini-4-hydrogen"
    },
    {
      "id": "gemini-4-neon",
      "type": "model",
      "created_at": "2026-11-24T12:00:00Z",
      "display_name": "gemini-4-neon"
    },
    {
      "id": "gemini-4-carbon",
      "type": "model",
      "created_at": "2026-11-24T12:00:00Z",
      "display_name": "gemini-4-carbon"
    }
  ]
}
```

### POST /claude/v1/messages/count_tokens

Token 개수 추정

**요청**:

```bash
curl -X POST http://localhost:5918/claude/v1/messages/count_tokens \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "model": "gemini-2.0-flash",
    "messages": [
      {"role": "user", "content": "안녕하세요"}
    ]
  }'
```

**응답**:

```json
{
  "input_tokens": 10
}
```

## Gemini 원생 API

### GET /gemini/v1beta/models

Gemini 모델 목록

**요청**:

```bash
curl http://localhost:5918/gemini/v1beta/models \
  -H "Authorization: Bearer sk-당신의키"
```

### POST /gemini/v1beta/models/{model}:generateContent

Gemini 형식의 콘텐츠 생성

**요청**:

```bash
curl -X POST http://localhost:5918/gemini/v1beta/models/gemini-2.0-flash:generateContent \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "contents": [
      {
        "role": "user",
        "parts": [
          {"text": "안녕하세요"}
        ]
      }
    ],
    "generationConfig": {
      "temperature": 0.7,
      "maxOutputTokens": 1000
    }
  }'
```

### POST /gemini/v1beta/models/{model}:streamGenerateContent

스트리밍 콘텐츠 생성 (Chunked JSON)

**요청**:

```bash
curl -X POST http://localhost:5918/gemini/v1beta/models/gemini-2.0-flash:streamGenerateContent \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "contents": [
      {
        "role": "user",
        "parts": [{"text": "안녕하세요"}]
      }
    ]
  }'
```

## Deep Research API

### POST /gemini/v1beta/deepresearch/

동기식 심화 연구 (계획 → 조사 → 종합 보고서)

**요청**:

```bash
curl -X POST http://localhost:5918/gemini/v1beta/deepresearch/ \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "query": "한국의 AI 산업 현황",
    "max_steps": 5
  }'
```

**응답**:

```json
{
  "status": "completed",
  "query": "한국의 AI 산업 현황",
  "report": "종합 보고서 텍스트",
  "steps": [
    {"type": "planning", "content": "..."},
    {"type": "research", "content": "..."},
    {"type": "synthesis", "content": "..."}
  ]
}
```

### POST /gemini/v1beta/deepresearch/stream

스트리밍 연구 (실시간 진행 상황 푸시)

**요청**:

```bash
curl -X POST http://localhost:5918/gemini/v1beta/deepresearch/stream \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{"query": "한국의 AI 산업 현황"}'
```

**응답** (스트리밍):

```
data: {"step": "planning", "content": "..."}
data: {"step": "research", "content": "..."}
data: {"step": "synthesis", "content": "..."}
data: [DONE]
```

### POST /gemini/v1beta/deepresearch/interact

비동기 작업 모드 (생성 → 폴링 결과)

**요청 (생성)**:

```bash
curl -X POST http://localhost:5918/gemini/v1beta/deepresearch/interact \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{"query": "한국의 AI 산업 현황", "action": "create"}'
```

**응답**:

```json
{
  "task_id": "task-xxx",
  "status": "running"
}
```

**요청 (결과 폴링)**:

```bash
curl http://localhost:5918/gemini/v1beta/deepresearch/interact?task_id=task-xxx \
  -H "Authorization: Bearer sk-당신의키"
```

## 관리 API

### GET /admin/status

서비스 상태 (계정 풀 개요 + 회전 전략)

**요청**:

```bash
curl http://localhost:5918/admin/status \
  -H "Authorization: Bearer sk-당신의키"
```

**응답**:

```json
{
  "total": 2,
  "active": 1,
  "strategy": "round-robin",
  "max_concurrent_per_account": 8,
  "accounts": [
    {
      "id": "account-0",
      "label": "메인 계정",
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
      "label": "예비 계정",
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

| 필드 | 설명 |
|------|------|
| `active` | 외부에 보이는 `status`가 `active`인 계정 수 |
| `accounts[].status` | `active`: 사용 가능. `expired`: 세션이 만료되어 쿠키 교체가 필요함 — 연속 3회 실패, 업스트림 401/403, 그리고 **Google 세션이 로그인 페이지로 리디렉션된 경우**(이때 `is_healthy`는 `false`이며 `last_error`가 비어 있으면 `Google session expired (login redirect)`가 채워짐). 새 쿠키가 들어오면 자동으로 `active`로 돌아갑니다. `disabled`: 비활성화 |
| `accounts[].is_healthy` | 클라이언트 세션을 지금 쓸 수 있는지 여부. `active`인데 `false`이면 일시적인 문제(네트워크 흔들림 등)로, 아직 세션 만료로 판정되지 않은 상태 |
| `accounts[].last_error` / `last_error_at` | 가장 최근 실패의 비식별 요약과 발생 시각 |
| `accounts[].keepalive_mode` | 쿠키를 누가 유지하는지: `server`(기본, 서버가 주기적으로 로테이션) / `browser`(브라우저 유지 확장 프로그램이 전송, 서버는 로테이션하지 않음 — `PUT /admin/accounts/{id}/cookies` 참고) |
| `model_breakers` | 모델 장애 차단기의 패밀리별 상태(`GET /admin/accounts`에도 포함). 상태가 있었던 패밀리만 나열. [Google 측 장애](#google-측-장애) 참고 |
| `model_breakers.*.state` | `closed`: 평소대로 Google 호출; `open`: Google 측 장애 중이라 폴백이 있는 `/v1/chat/completions` 요청은 바로 폴백으로; `half_open`: 열림 기간이 끝나 다음 요청으로 Google을 시험 |
| `model_breakers.*.enabled` | `MODEL_BREAKER_ENABLED`. `false`여도 상태는 기록하지만 Google을 우회하지는 않음 |
| `model_breakers.*.consecutive_failures` | 현재 창에서 장애로 의심되는 실패를 한 서로 다른 요청의 수 |
| `model_breakers.*.open_remaining_seconds` / `retry_at` | `open`일 때 남은 초 / 끝나는 절대 시각(UTC). 그 밖에는 `0` / `null` |
| `model_breakers.*.cooldown_seconds` | 이번(또는 다음) 열림 기간의 초(시험이 실패하면 두 배, 상한 `MODEL_BREAKER_MAX_COOLDOWN`) |
| `model_breakers.*.probe_in_flight` | `half_open`일 때 이미 요청 하나가 Google을 시험 중인지 |
| `model_breakers.*.last_reason` / `last_failure_at` | 차단기가 집계한 마지막 실패(예외 유형 + 상태 코드의 안전한 요약)와 그 시각(UTC) |

### GET /admin/system-info

시스템 정보 (버전/Python/OS/메모리/CPU/PID/실행 모드)

**요청**:

```bash
curl http://localhost:5918/admin/system-info \
  -H "Authorization: Bearer sk-당신의키"
```

**응답**:

```json
{
  "version": "1.0.0",
  "python_version": "3.12.0",
  "os": "Linux",
  "memory_mb": 512,
  "cpu_count": 4,
  "pid": 12345,
  "run_mode": "docker"
}
```

### GET /admin/accounts

모든 계정 목록 및 상태

> 응답은 `GET /admin/status`와 같습니다(`model_breakers`도 포함. 패널 계정 페이지 상단의 차단기 안내가 이 엔드포인트를 읽습니다).

**요청**:

```bash
curl http://localhost:5918/admin/accounts \
  -H "Authorization: Bearer sk-당신의키"
```

**응답**:

```json
{
  "accounts": [
    {
      "id": "account-0",
      "label": "주 계정",
      "status": "active",
      "last_check": "2025-05-17T10:30:00Z",
      "requests_count": 150,
      "models": ["gemini-auto", "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"],
      "models_count": 4
    }
  ]
}
```

### POST /admin/accounts

새 계정 추가

**요청 필드**:

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `psid` | string | 조건부 필수 | `__Secure-1PSID`. `cookies` / `cookie_header`가 없을 때 필수(누락 시 400 `"type": "invalid_request_error"`). 전체 쿠키를 함께 보내면 생략 가능하며, 교차 검증을 위해 함께 전달할 수도 있음 |
| `psidts` | string | ❌ | `__Secure-1PSIDTS`. 전체 쿠키를 보낼 때 생략하거나 검증용으로 전달 가능 |
| `label` | string | ❌ | 계정 라벨. 비우면 계정 id를 사용하며, 지정할 경우 1~64자이고 제어 문자를 포함하지 않아야 함(위반 시 400 `invalid_request_error`) |
| `cookies` | array | ❌ | 전체 쿠키(`BrowserCookie` 배열, 형식은 `PUT /admin/accounts/{id}/cookies`와 동일) |
| `cookie_header` | string | ❌ | 브라우저가 `gemini.google.com`으로 보내는 `Cookie:` 요청 헤더 전체(패널의 "계정 추가"에서 붙여넣는 값) |

**전체 쿠키 안내(v1.6.55부터)**:
- `cookies`와 `cookie_header`는 **둘 중 하나만** 지정할 수 있습니다(`PUT /admin/accounts/{id}/cookies`와 같은 규칙). 둘 중 하나가 포함되면 전체 쿠키 세트로 처리하여 새 계정의 **첫 초기화(첫 `GET /app`) 전**에 해당 계정의 쿠키 저장소(`data/cookies/<hash>.json`, `accounts.json`에는 예전처럼 `psid` / `psidts` 저장)에 장착하고 각 쿠키의 실제 도메인에 맞춰 전송합니다.
- `cookies` 또는 `cookie_header`가 있으면 `psid` / `psidts`는 생략할 수 있으며 세트 안의 `.google.com` `__Secure-1PSID` / `__Secure-1PSIDTS`에서 자동 추출합니다. `psid` / `psidts`를 함께 보낸 경우에는 세트의 값과 일치해야 합니다. 두 필드를 동시에 보내거나, 세트에 `.google.com`의 `__Secure-1PSID`가 없거나, 사용 가능한 google.com 쿠키가 없거나, `psid` / `psidts`가 일치하지 않으면 400(`"type": "invalid_cookies"`)을 반환합니다.
- 두 필드가 모두 없으면 `psid`가 필수이며(누락 시 400 `"type": "invalid_request_error"`), v1.6.54와 동일하게 동작합니다.
- **중복 검사**: 이미 같은 PSID를 가진 계정이 있으면 409(`"type": "duplicate_account"`)를 반환하고 계정을 생성하지 않습니다.
- 오류 메시지, 응답, 로그에는 쿠키 값이 절대 노출되지 않습니다(`/admin/*`의 422 요청 본문 검증 오류도 요청 본문을 되돌려 주지 않음).

**요청 예제(전체 Cookie 헤더, 권장)**:

```bash
curl -X POST http://localhost:5918/admin/accounts \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "cookie_header": "SID=…; HSID=…; SSID=…; APISID=…; SAPISID=…; __Secure-1PSID=g.a000xxx...; __Secure-1PSIDTS=sidts-xxx...; OSID=…; __Secure-OSID=…",
    "label": "새 계정"
  }'
```

**요청 예제(`psid` / `psidts`만 전송)**:

```bash
curl -X POST http://localhost:5918/admin/accounts \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "psid": "g.a000xxx...",
    "psidts": "sidts-xxx...",
    "label": "새 계정"
  }'
```

**응답**:

```json
{
  "status": "ok",
  "account": {
    "id": "account-1",
    "label": "새 계정",
    "status": "active"
  },
  "full_cookie_set": true
}
```

> `full_cookie_set`은 `cookies` 또는 `cookie_header`가 전달되면 `true`, 아니면 `false`입니다.

새로 추가한 계정도 요청 출처에 따라 `keepalive_mode`를 기록합니다(규칙은 `PUT /admin/accounts/{id}/cookies`와 같으며, 패널의 "계정 추가"나 스크립트로 추가한 계정은 `server`). 계정을 삭제해도 그 PSID의 기록은 지워지지 않지만, 같은 쿠키로 다시 추가하면 이번 요청 출처에 따라 다시 기록합니다.

### PATCH /admin/accounts/{id}

계정 라벨 수정(v1.6.55부터)

**요청**:

```bash
curl -X PATCH http://localhost:5918/admin/accounts/account-0 \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{"label": "주 계정"}'
```

- 요청 본문: `{"label": "..."}`. 앞뒤 공백을 제거한 길이가 **1~64자**여야 하고 **제어 문자를 포함하지 않아야** 하며, 그렇지 않으면 400(`"type": "invalid_request_error"`)을 반환합니다.
- 계정을 찾을 수 없으면 404(`"type": "not_found"`)를 반환합니다.

**응답**:

```json
{
  "status": "ok",
  "account": {
    "id": "account-0",
    "label": "주 계정"
  }
}
```

라벨은 `accounts.json`에 원자적으로 저장되어 `GET /admin/status`와 `GET /admin/accounts`에 즉시 반영되며, 라벨만 변경하고 자격 증명, 상태, 유지 방식(`keepalive_mode`)은 건드리지 않습니다.

### DELETE /admin/accounts/{id}

계정 삭제

**요청**:

```bash
curl -X DELETE http://localhost:5918/admin/accounts/account-1 \
  -H "Authorization: Bearer sk-당신의키"
```

**응답**:

```json
{"message": "Account deleted"}
```

### GET /admin/accounts/{id}/check

단일 계정 상태 확인

**요청**:

```bash
curl http://localhost:5918/admin/accounts/account-0/check \
  -H "Authorization: Bearer sk-당신의키"
```

**응답**:

```json
{
  "id": "account-0",
  "status": "active",
  "last_check": "2025-05-17T10:35:00Z"
}
```

### PUT /admin/accounts/{id}/cookies

계정 Cookie 업데이트

**요청**:

```bash
curl -X PUT http://localhost:5918/admin/accounts/account-0/cookies \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "psid": "g.새로운값...",
    "psidts": "sidts-새로운값..."
  }'
```

**응답**:

```json
{"message": "Cookies updated"}
```

**전체 쿠키(v1.6.53부터; Google의 2026-11-20 변경 이후 필수)**: `psid` / `psidts`만 있으면 Gemini가 Google 로그인 페이지로 리디렉션되어 로그아웃된 게스트로 동작합니다(모델은 Auto 하나뿐이고 다른 모델은 모두 400). 서버는 이제 이를 인증 실패로 처리합니다: 리로드는 503을 반환하고 오류 메시지는 "Google now requires the full cookie set (including the OSID cookie of gemini.google.com) … / 谷歌要求完整 Cookie（含 gemini.google.com 的 OSID）…" 입니다. 요청 본문에 아래 두 필드 중 하나를 함께 보내세요(둘 다는 불가):

| 필드 | 설명 |
|------|------|
| `cookies` | 배열. 필드 이름은 `chrome.cookies.Cookie`를 따릅니다: `name`, `value`, `domain` 필수, `path`, `hostOnly`, `secure`, `httpOnly`, `expirationDate` 선택(나머지 필드는 무시). 브라우저 확장 프로그램 1.4.0부터 `chrome.cookies.getAll({url: "https://gemini.google.com/app"})`의 결과를 그대로 보냅니다. google.com과 그 하위 도메인의 쿠키만 받고, 만료된 것은 버립니다 |
| `cookie_header` | 문자열: 브라우저가 `gemini.google.com`으로 보내는 `Cookie:` 요청 헤더 전체(패널의 "Cookie 갱신"에 붙여넣는 것). 요청 헤더에는 도메인 정보가 없으므로 `OSID` / `__Secure-OSID` / `__Host-*`는 `gemini.google.com`의 host-only로, 나머지는 `.google.com`으로 기록합니다 |

- 이 필드가 있으면 계정의 Google 쿠키를 **통째로 교체**합니다(이전 응답에서 캡처한 쿠키도 함께 교체). `psid` / `psidts`는 여전히 필수이며, 세트 안의 `.google.com` `__Secure-1PSID` / `__Secure-1PSIDTS`와 같아야 합니다. 일치하지 않거나, 두 필드를 함께 보내거나, 세트에 `__Secure-1PSID`가 없으면 400(`"type": "invalid_cookies"`).
- 전체 쿠키는 해당 계정의 `data/cookies/<hash>.json`에만 저장되고, `accounts.json`에는 예전처럼 `psid` / `psidts`만 기록합니다. 이후 각 요청은 쿠키의 실제 도메인에 맞춰 보냅니다: `OSID`는 gemini.google.com에만 보내고, accounts.google.com이나 생성 이미지 다운로드용 lh3.google.com에는 보내지 않습니다.
- 두 필드가 모두 없으면 = 구버전 확장 프로그램 / 스크립트로, 동작은 예전과 같습니다(단, 이 두 값만 있는 계정은 위와 같이 인증 실패로 처리됨). PSID가 바뀌지 않았다면 이전에 적용한 전체 쿠키는 그대로 유지되며, 재시작 후에도 남아 있습니다.
- 응답, 오류 메시지, 로그에는 쿠키 값이 나오지 않으며, `/admin/*`의 422(요청 본문 검증 오류)도 요청 본문을 되돌려 주지 않습니다.

```bash
curl -X PUT http://localhost:5918/admin/accounts/account-0/cookies \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "psid": "g.새로운값...",
    "psidts": "sidts-새로운값...",
    "cookie_header": "SID=…; HSID=…; SSID=…; APISID=…; SAPISID=…; __Secure-1PSID=g.새로운값...; __Secure-1PSIDTS=sidts-새로운값...; OSID=…; __Secure-OSID=…"
  }'
```

**유지 방식**: 리로드에 성공하면 요청 출처에 따라 이 계정의 유지 방식을 기록합니다(새 PSID 기준으로 `data/keepalive-modes.json`에 저장되며, PSID의 해시만 저장):

| 요청 | `keepalive_mode` | 효과 |
|------|------|------|
| `X-Gemini2API-Keepalive` 헤더 포함(브라우저 유지 확장 프로그램 v1.3.0부터 전송, 값 형식 `gemini2api-plugin/1.3.0`; 저장소에 포함된 Playwright 갱신 사이드카는 `gemini2api-refresher`를 전송) | `browser` | 서버는 이 계정에 대해 RotateCookies를 더 이상 호출하지 않으며, 브라우저가 로테이션하고 확장 프로그램이 전송합니다 |
| `Origin`이 `chrome-extension://`로 시작(이 헤더를 보내지 않는 구버전 확장 프로그램) | `browser` | 위와 같음 |
| 그 외(패널의 "Cookie 갱신", 스크립트 / curl) | `server` | 서버의 주기적 로테이션으로 되돌립니다 |

성공하면 계정은 즉시 `active`로 돌아가고 연속 실패 수도 초기화됩니다(이어서 `/check`를 호출할 필요 없음). 리로드에 실패하면(503) 아무것도 바뀌지 않습니다. 그 쿠키로 바꾸지 않고, 유지 방식도 계정 상태도 그대로입니다. 요청 출처가 브라우저 유지 확장 프로그램이면 이번 리로드 자체에서도 RotateCookies를 호출하지 않습니다(토큰을 가져오지 못했을 때의 예비 로테이션도 건너뛰므로, 브라우저가 쓰고 있는 세션을 서버가 바꿔 버리지 않습니다).

### POST /admin/reload-cookies

전체 Cookie 갱신

**요청**:

```bash
curl -X POST http://localhost:5918/admin/reload-cookies \
  -H "Authorization: Bearer sk-당신의키"
```

**응답**:

```json
{"message": "Cookies reloaded"}
```

여기서도 전체 쿠키를 받습니다: `cookies` / `cookie_header`(둘 중 하나, 위의 `PUT /admin/accounts/{id}/cookies` 참고). 이때 `psid` / `psidts`는 생략할 수 있으며 세트 안의 `.google.com` `__Secure-1PSID` / `__Secure-1PSIDTS`를 사용합니다. 지정하면 일치해야 하며, 다르면 400.

전체 쿠키는 그 쿠키가 속한 계정에만 적용합니다: 현재 그 `__Secure-1PSID`를 쓰는 계정(실패해도 다른 계정은 시도하지 않음). 해당 계정이 없으면, 계정이 하나뿐인 풀은 그 계정에 그대로 적용하고, 여러 계정의 풀은 아직 자기 전체 쿠키가 없는 계정만 시도합니다. 모든 계정이 이미 가지고 있으면 409(`type: no_matching_account`)를 반환하니, 플러그인에 계정 ID를 넣어 `PUT /admin/accounts/{id}/cookies`를 쓰게 하세요. 전체 쿠키가 없는 요청은 예전처럼 계정을 차례로 시도합니다.

성공하면 요청 출처에 따라 유지 방식을 기록하고 계정은 즉시 `active`로 돌아갑니다(규칙은 `PUT /admin/accounts/{id}/cookies`와 같음).

### GET /admin/health-history

최근 헬스 체크 기록

**요청**:

```bash
curl http://localhost:5918/admin/health-history \
  -H "Authorization: Bearer sk-당신의키"
```

### GET /admin/usage-stats/summary

사용 통계 개요 (누적 요청, 오류율, 지연, 갱신 성공률)

**요청**:

```bash
curl http://localhost:5918/admin/usage-stats/summary \
  -H "Authorization: Bearer sk-당신의키"
```

**응답**:

```json
{
  "total_requests": 1000,
  "error_rate": 0.02,
  "avg_latency_ms": 1500,
  "cookie_refresh_success_rate": 0.98
}
```

### GET /admin/usage-stats/history

히스토리 추이 데이터 (세분화 및 기간 선택 가능)

**요청**:

```bash
curl "http://localhost:5918/admin/usage-stats/history?granularity=hour&hours=24" \
  -H "Authorization: Bearer sk-당신의키"
```

### GET /admin/settings

현재 편집 가능 설정 (그룹별 반환)

**요청**:

```bash
curl http://localhost:5918/admin/settings \
  -H "Authorization: Bearer sk-당신의키"
```

**응답**:

```json
{
  "performance": {
    "rotation_strategy": "round-robin",
    "max_concurrent_per_account": 3
  },
  "rate_limit": {
    "enabled": false,
    "window": 60,
    "max": 10
  }
}
```

### POST /admin/settings

설정 일괄 업데이트 (.env 쓰기 + 메모리 핫 업데이트)

**요청**:

```bash
curl -X POST http://localhost:5918/admin/settings \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "rotation_strategy": "failover",
    "max_concurrent_per_account": 5
  }'
```

### GET /admin/api-keys

API Key 목록 (키 마스킹)

**요청**:

```bash
curl http://localhost:5918/admin/api-keys \
  -H "Authorization: Bearer sk-당신의키"
```

### POST /admin/api-keys

API Key 추가

**요청**:

```bash
curl -X POST http://localhost:5918/admin/api-keys \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "provider": "openai",
    "api_key": "sk-...",
    "model": "gpt-4o"
  }'
```

### DELETE /admin/api-keys/{id}

API Key 삭제

**요청**:

```bash
curl -X DELETE http://localhost:5918/admin/api-keys/key-1 \
  -H "Authorization: Bearer sk-당신의키"
```

### PATCH /admin/api-keys/{id}/label

Key 레이블 수정

**요청**:

```bash
curl -X PATCH http://localhost:5918/admin/api-keys/key-1/label \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{"label": "내 OpenAI Key"}'
```

### POST /admin/api-keys/models

특정 Provider / base_url에서 사용 가능한 모델 목록 탐지 (Key 추가 시 모델 드롭다운 채우기에 사용)

**요청**:

```bash
curl -X POST http://localhost:5918/admin/api-keys/models \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "provider": "openai",
    "api_key": "sk-xxx",
    "base_url": "https://api.openai.com/v1"
  }'
```

### GET /admin/logs

구조화된 로그 페이지 조회 (방향/검색/제한/오프셋 지원)

**요청**:

```bash
curl "http://localhost:5918/admin/logs?direction=desc&search=error&limit=15&offset=0" \
  -H "Authorization: Bearer sk-당신의키"
```

**응답**:

```json
{
  "logs": [
    {
      "id": "log-1",
      "timestamp": "2025-05-17T10:30:00Z",
      "level": "error",
      "message": "Cookie expired",
      "details": {}
    }
  ],
  "total": 100
}
```

**반환 레코드의 소요 시간 필드**:

| 필드 | 타입 | 설명 |
|------|------|------|
| `latency_ms` | number \| null | 요청 소요 시간(밀리초). 스트리밍 요청의 경우 이제 요청 진입 시점부터 스트림 종료(정상 완료, 오류 또는 클라이언트 연결 끊김)까지의 총 소요 시간을 측정합니다. v1.6.55 이하 버전에서는 스트리밍 요청이 응답 시작 시점까지만(약 2–5ms) 잘못 기록되는 측정 버그가 있었습니다. |
| `ttft_ms` | number \| null | 첫 토큰/콘텐츠 도달 시간(TTFT, 밀리초, v1.6.56 추가). 요청 진입 시점부터 첫 본문 텍스트 또는 사고 콘텐츠 프레임이 출력될 때까지의 시간입니다. 비스트리밍 요청이거나 출력된 콘텐츠가 없을 때는 `null`이며, 이전 로그 레코드에는 이 필드가 없습니다. |

### POST /admin/logs/clear

모든 로그 삭제

**요청**:

```bash
curl -X POST http://localhost:5918/admin/logs/clear \
  -H "Authorization: Bearer sk-당신의키"
```

### GET /admin/web-chats

계정의 Gemini 웹 측 세션 목록 조회 (읽기 전용)

**요청**:

```bash
curl http://localhost:5918/admin/web-chats \
  -H "Authorization: Bearer sk-당신의키"
```

**응답**:

```json
{
  "chats": [
    {
      "id": "chat-xxx",
      "title": "세션 제목",
      "created": "2026-06-06T10:00:00Z",
      "pinned": false
    }
  ],
  "total": 50
}
```

### POST /admin/cleanup-web-chats

웹 측 세션 수동 정리. **기본값은 dry-run**으로, 삭제될 세션 목록만 돌려주고 아무것도 삭제하지 않습니다. 목록을 확인한 뒤 `dry_run=false`로 실행하세요.

- **자동 정리는 기본 비활성화 및 화이트리스트 방식**: `CHAT_CLEANUP_ENABLED` 기본값은 `false`입니다. 자동 정리를 활성화해도 **본 서비스가 직접 생성한 업스트림 세션만** 삭제하며, 사용자가 `gemini.google.com` 웹에서 수동으로 생성한 세션은 삭제하지 않습니다(불확실한 상황에서는 일절 삭제하지 않음).
- **두 가지 scope**: `managed`(기본)는 본 서비스가 만든 세션만 건드립니다. `all`은 계정의 **모든** 만료 세션(**사용자가 직접 만든 것 포함**)을 나열/삭제합니다. `all`은 업그레이드 이전에 쌓인 이력 세션(화이트리스트에 없어 자동 정리가 건드리지 못함)의 유일한 출구입니다.
- **`scope=all`의 2단계 확인**: ① `dry_run=true`(기본)로 목록과 `cids`를 받습니다. ② 확인 후 `dry_run=false` + `confirm=true` + `cids`를 **그대로 되돌려 보내** 실행합니다. 삭제 집합은 그 목록 안에서만 취하므로 "3건을 보여주고 7건을 삭제"하는 일이 없습니다.
- **목록은 불완전할 수 있습니다**: 구글은 한 번에 한 페이지만 주고 커서도 없어 "이게 전부"임을 증명할 수 없습니다. `list_complete=false`이면 `would_delete`는 하한값입니다(`would_delete_is_lower_bound=true`). 실행 후 dry-run을 다시 돌려 목록이 빌 때까지 반복하세요.

**요청 파라미터**:

| 파라미터 | 타입 | 필수 | 설명 |
|---------|------|------|------|
| `keep_hours` | number | ❌ | 보존 기간(시간) (기본값: 24, 하한 1) |
| `skip_pinned` | boolean | ❌ | 고정 세션 건너뛰기 (기본값: true) |
| `scope` | string | ❌ | `managed`(기본, 본 서비스 생성분만) 또는 `all`(계정의 모든 만료 세션, 사용자 것 포함) |
| `dry_run` | boolean | ❌ | 기본값 `true`: 목록만 만들고 삭제하지 않음 |
| `confirm` | boolean | ❌ | `scope=all`을 실제로 실행할 때 `true` 필수 |
| `cids` | string[] | ❌ | dry-run 목록의 세션 id를 그대로 되돌려 보냄. `scope=all` 실행 시 **필수**, `scope=managed`에서도 주면 한 번 더 좁힙니다(화이트리스트 ∩ 목록) |

**1단계: 목록 확인(아무것도 삭제하지 않음)**
```bash
curl -X POST http://localhost:5918/admin/cleanup-web-chats \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{"keep_hours": 24, "skip_pinned": true, "scope": "all"}'
```

**응답(dry-run, 동기 반환)**:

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
        {"cid": "c_aaa", "title": "…", "pinned": false, "age_hours": 503.2, "managed": false},
        {"cid": "c_bbb", "title": "…", "pinned": false, "age_hours": 48.6, "managed": true}
      ]
    }
  ]
}
```

**2단계: 확인 후 실행**
```bash
curl -X POST http://localhost:5918/admin/cleanup-web-chats \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "keep_hours": 24,
    "scope": "all",
    "dry_run": false,
    "confirm": true,
    "cids": ["c_aaa", "c_bbb"]
  }'
```

**응답(실행, 백그라운드 비동기 수행 후 즉시 반환)**:

```json
{
  "status": "started",
  "scope": "all",
  "confirmed": 2,
  "message": "정리를 백그라운드에서 시작했습니다. 삭제 집합은 확인된 목록에서만 취합니다. 자세한 내용은 서버 로그를 확인하세요."
}
```

> [!WARNING]
> `scope=all`은 **사용자가 `gemini.google.com`에서 직접 만든 세션**도 삭제하며 복구할 수 없습니다. 먼저 dry-run 목록(`managed: false` 항목이 사용자 것)을 확인한 뒤 실행하세요.

> [!NOTE]
> 실행은 비동기입니다(한 건 삭제마다 0.3초, 많이 쌓인 계정은 수 분 소요). 삭제/실패 건수는 서버 로그에 남습니다. `scope=managed`는 `cids` 없이도 실행할 수 있고(삭제 집합이 이미 화이트리스트로 한정됨), `scope=all`에서 `cids`가 없으면 400을 반환합니다.

### POST /admin/restart

서비스 재시작 (패널 우측 상단 원클릭 재시작, 재시작 후 자동 폴링으로 복구)

**요청**:

```bash
curl -X POST http://localhost:5918/admin/restart \
  -H "Authorization: Bearer sk-당신의키"
```

### GET /admin/check-update

새 버전이 있는지 확인

**요청**:

```bash
curl http://localhost:5918/admin/check-update \
  -H "Authorization: Bearer sk-당신의키"
```

### POST /admin/update

최신 버전으로 업데이트 트리거

**요청**:

```bash
curl -X POST http://localhost:5918/admin/update \
  -H "Authorization: Bearer sk-당신의키"
```

### GET /admin/access-keys

모든 액세스 키 목록 (평문 키, 상태, 사용량, 적용 범위 포함)

**요청**:

```bash
curl http://localhost:5918/admin/access-keys \
  -H "Authorization: Bearer sk-당신의키"
```

**응답**:

```json
{
  "keys": [
    {
      "id": 1,
      "key": "sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
      "name": "홍길동",
      "display_name": "홍길동",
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

`state` 값: `valid`(유효) / `disabled`(비활성) / `pending`(미활성. `duration_days`는 설정됐지만 아직 사용된 적 없음) / `expired`(만료됨) / `quota_exceeded`(한도 초과). 판정은 `disabled` → `expired` → `quota_exceeded` → `pending` → `valid` 우선순위로 단축 평가됩니다.

### GET /admin/access-keys/options

패널 발급 폼의 선택 항목: 계정 풀의 계정과 외부에 노출되는 모델 이름(`GET /v1/models`와 동일한 범위)

**요청**:

```bash
curl http://localhost:5918/admin/access-keys/options \
  -H "Authorization: Bearer sk-당신의키"
```

**응답**:

```json
{
  "accounts": [{"id": "account-0", "label": "메인 계정", "status": "active"}],
  "models": ["gemini-auto", "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"]
}
```

### POST /admin/access-keys

액세스 키 발급

**파라미터**:

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `name` | string | ❌ | 라벨. `count > 1`이면 `name-1`, `name-2` … 로 자동 번호 부여 |
| `count` | integer | ❌ | 한 번에 발급할 개수. 기본 1, **최대 50** |
| `expires_at` | string | ❌ | 절대 만료 시각(ISO8601). `duration_days`와 상호 배타 |
| `duration_days` | number | ❌ | 유효 일수. **지연 활성화**: 소지자의 최초 사용부터 계산 시작 (최대 36500) |
| `request_limit` | integer | ❌ | 요청 한도. 비우면 무제한 |
| `bound_account_ids` | string[] | ❌ | 바인딩 계정. 비우면 제한 없음 |
| `allowed_models` | string[] | ❌ | 허용 모델. 비우면 제한 없음. 구 이름(예: `gemini-flash`)과 새 실제 이름(예: `gemini-4-hydrogen`)은 같은 모델/패밀리로 상호 호환됩니다 |
| `enabled` | boolean | ❌ | 즉시 사용 가능 여부. 기본 `true` |

**요청**:

```bash
curl -X POST http://localhost:5918/admin/access-keys \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "name": "홍길동",
    "duration_days": 7,
    "request_limit": 500,
    "allowed_models": ["gemini-flash"]
  }'
```

응답의 `keys`는 이번에 발급한 모든 키이고, `key`는 그중 첫 번째입니다 (한 개만 발급할 때 바로 쓸 수 있습니다).

> `count`가 0 또는 50 초과면 400, `expires_at`과 `duration_days`를 함께 주면 400, 디스크 기록 실패는 500을 반환합니다 (저장되지 않은 키에 200을 반환하는 일은 절대 없습니다 —— 이미 나눠준 키가 재시작 후 무효가 되기 때문입니다).

### PATCH /admin/access-keys/{id}

키 설정 변경

**요청**:

```bash
# 비활성화
curl -X PATCH http://localhost:5918/admin/access-keys/1 \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{"enabled": false}'

# 요청 한도와 모델 제한 해제
curl -X PATCH http://localhost:5918/admin/access-keys/1 \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{"clear": ["request_limit", "allowed_models"]}'
```

> **JSON의 `null`은 "이 필드를 변경하지 않음"**을 뜻하며 "비우기"가 아닙니다. `expires_at` / `duration_days` / `request_limit` / `bound_account_ids` / `allowed_models`를 실제로 비우려면 필드 이름을 `clear` 배열에 넣어야 합니다. `clear`에 그 밖의 필드 이름이 들어가면 400을 반환합니다.

### DELETE /admin/access-keys/{id}

키 삭제. 사용 중인 클라이언트는 즉시 연결이 끊깁니다.

**요청**:

```bash
curl -X DELETE http://localhost:5918/admin/access-keys/1 \
  -H "Authorization: Bearer sk-당신의키"
```

### POST /admin/access-keys/{id}/reset-usage

`request_count`를 0으로 되돌려 한도를 초과한 키를 다시 쓸 수 있게 합니다.

**요청**:

```bash
curl -X POST http://localhost:5918/admin/access-keys/1/reset-usage \
  -H "Authorization: Bearer sk-당신의키"
```

> **집계 방식**: 모든 업무 요청은 인증 입구에서 원자적으로 증가하며, 단조 증가하고 환불되지 않습니다 (업스트림 오류도 집계됨). **`GET /v1/models`도 집계 대상입니다** —— 일부 클라이언트는 대화마다 모델 목록을 조회하므로 한 번의 대화에 2회 소비합니다. `request_limit`을 설정할 때 여유를 두세요.

### POST /admin/playground/chat/completions

관리 패널의 "모델 테스트" 페이지 전용 대화 테스트 엔드포인트입니다(v1.6.58 추가).

- **인증**: 관리 키를 사용합니다. `ADMIN_API_KEY`를 설정한 경우 `ADMIN_API_KEY`를, 따로 설정하지 않은 경우 `API_KEY`를 사용합니다(액세스 키는 `/admin/*`에 접근 불가).
- **요청 및 응답**: 요청 본문과 응답 형식(`stream: true`일 때의 스트리밍 SSE 포함)은 [`POST /openai/v1/chat/completions`](#post-openaiv1chatcompletions)(`/v1/chat/completions`)과 완전히 동일합니다. 자세한 내용은 해당 섹션을 참고하세요.
- **용도**: 관리 패널의 "모델 테스트" 페이지에서 사용합니다(`ADMIN_API_KEY`를 별도로 설정했을 때 테스트 페이지에서 메시지를 보내면 401이 반환되던 문제를 수정). 외부 클라이언트는 계속 `/v1/chat/completions`(또는 `/openai/v1/chat/completions`)과 업무 키를 사용해야 합니다.

**요청**:

```bash
curl -X POST http://localhost:5918/admin/playground/chat/completions \
  -H "Authorization: Bearer YOUR_ADMIN_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "gemini-flash",
    "messages": [
      {"role": "user", "content": "안녕하세요"}
    ]
  }'
```

### GET /health

헬스 체크 (Docker 프로브 호환)

**요청**:

```bash
curl http://localhost:5918/health
```

**응답**:

```json
{"status":"ok","service":"gemini2api"}
```

## 에러 코드

| 코드 | 설명 |
|------|------|
| 400 | 파라미터 오류 (필수 필드 누락, 잘못된 형식) |
| 401 | 미인증 (API Key 누락 또는 무효) |
| 403 | 금지 (권한 부족) |
| 404 | 찾을 수 없음 (엔드포인트 또는 리소스 없음) |
| 429 | 너무 많은 요청 (속도 제한 초과) |
| 500 | 서버 오류 (내부 오류) |
| 502 | 업스트림 오류 (`api_error`, Google이 답변 대신 실패 상투문을 보낸 경우 포함, [Google 측 장애](#google-측-장애) 참고) |
| 503 | 서비스 사용 불가 (사용 가능한 계정 없음) |
| 504 | 생성 타임아웃 (`timeout_error`, [타임아웃](#타임아웃) 참고) |

## 에러 응답 형식

```json
{
  "error": {
    "message": "오류 설명",
    "type": "error_type",
    "code": "error_code"
  }
}
```

## 요청 예제

### Python (OpenAI SDK)

```python
from openai import OpenAI

client = OpenAI(
    api_key="sk-당신의키",
    base_url="http://localhost:5918/openai/v1"
)

response = client.chat.completions.create(
    model="gemini-2.0-flash",
    messages=[{"role": "user", "content": "안녕하세요"}],
    stream=True
)

for chunk in response:
    print(chunk.choices[0].delta.content or "", end="")
```

### Python (Anthropic SDK)

```python
import anthropic

client = anthropic.Anthropic(
    api_key="sk-당신의키",
    base_url="http://localhost:5918/claude"
)

message = client.messages.create(
    model="gemini-2.0-flash",
    max_tokens=1024,
    messages=[{"role": "user", "content": "안녕하세요"}]
)

print(message.content[0].text)
```

### cURL (스트리밍)

```bash
curl -X POST http://localhost:5918/openai/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-당신의키" \
  -d '{
    "model": "gemini-2.0-flash",
    "messages": [{"role": "user", "content": "안녕하세요"}],
    "stream": true
  }'
```

### JavaScript (fetch)

```javascript
const response = await fetch('http://localhost:5918/openai/v1/chat/completions', {
  method: 'POST',
  headers: {
    'Content-Type': 'application/json',
    'Authorization': 'Bearer sk-당신의키'
  },
  body: JSON.stringify({
    model: 'gemini-2.0-flash',
    messages: [{ role: 'user', content: '안녕하세요' }],
    stream: false
  })
});

const data = await response.json();
console.log(data.choices[0].message.content);
```

## 타임아웃

생성 타임아웃은 **모델 패밀리 단위로 구분**되며(비스트리밍과 스트리밍이 같은 예산) `GENERATE_TIMEOUTS`로 재정의할 수 있습니다(구 설정의 `argon=`도 `carbon`과 동일하게 인식됩니다):

| 모델 패밀리 | 기본 타임아웃 |
|------|------|
| flash-lite | 60초 |
| flash | 120초 |
| pro | 300초 |
| carbon | 300초 |
| 인식되지 않는 패밀리 | 60초 |

이미지 생성으로 추정되는 요청은 위 값과 `GENERATE_TIMEOUT_IMAGE`(기본 180초) 중 **더 큰 쪽**을 채택합니다. 타임아웃은 더 이상 3번 재시도하지 않습니다 —— 실패는 실패입니다.

**스트리밍 요청**도 같은 예산을 따릅니다: 첫 진전(본문·사고·생성 이미지·Canvas의 새 내용)은 예산 안에 도착해야 하며 응답 헤더를 기다리는 시간도 포함됩니다. 그 뒤 진전 사이의 간격도 예산을 넘을 수 없습니다. Google이 요청을 대기열에 세워 두는 동안 60초마다 보내는 내용 없는 하트비트 프레임 `[{"37":[0]}]`은 **진전으로 세지 않으며**, 반복된 프레임이나 대화 메타데이터만 있는 프레임도 마찬가지입니다. 패밀리 예산보다 일찍 끊지는 않습니다: 같은 계정의 pro가 사고 없이 어려운 문제를 풀 때 60초 뒤에 응답 헤더, 89초 뒤에 본문이 오는 것은 정상 답변입니다. 첨부 파일 업로드 시간은 세지 않습니다. 예산이 다 되면 먼저 Google과의 전송을 중단한 뒤 `timeout_error` 이벤트를 클라이언트에 보냅니다.

타임아웃은 **504**, 오류 유형 `timeout_error`로 각 프로토콜 고유의 오류 본문에 담겨 반환됩니다: OpenAI / Gemini 네이티브 / Responses는 `{"error": {..., "type": "timeout_error"}}`, Anthropic은 `{"type": "error", "error": {"type": "timeout_error", ...}}`(예전에는 일반 텍스트 `500 Internal Server Error`라서 SDK가 해석하지 못했고 타임아웃으로 재시도하지도 않았습니다). 스트리밍 요청(도구 호출용 의사 스트리밍 포함)은 이미 200을 반환했으므로 타임아웃은 프로토콜 내 오류 이벤트로 옵니다: OpenAI의 error 프레임은 `type`이 `timeout_error`, `code`가 `504`; Anthropic의 `error` 이벤트와 Gemini 네이티브 NDJSON의 오류 줄은 `type`이 `timeout_error`; Responses의 `response.failed`는 `error.code`가 `timeout_error`입니다. 이미지 생성 엔드포인트 `/v1/images/generations`도 똑같이 504 + `timeout_error`를 반환합니다. 딥 리서치 엔드포인트(`/gemini/v1beta/deepresearch`, 그리고 `/gemini/v1beta/deepresearch/interact`의 비스트리밍 요청)는 504를 반환하며 오류 본문은 `{"detail": "..."}`입니다.

- `FALLBACK_ENABLED`가 켜져 있으면 `/v1/chat/completions`는 클라이언트에 본문을 보내기 전이라면 먼저 타사 폴백을 시도합니다. 나머지 세 프로토콜에는 타사 폴백이 없어 위의 오류를 그대로 반환합니다.
- 타임아웃은 사고 없이 재시도하지 않고, 전체 프롬프트로 재시도하지도 않습니다: 이번 턴의 예산은 이미 다 썼고, 재시도는 클라이언트를 한 라운드 더 기다리게 할 뿐입니다.
- 타임아웃은 Google 쪽이 멈춘 것이지 쿠키가 죽은 것이 아닙니다: 계정의 연속 실패로 세지 않고 계정을 `expired`로 만들지도 않습니다(오류를 한 번 기록하고 짧게 쿨다운할 뿐입니다).
- 연결 단계의 타임아웃(몇 초 만에 돌아와 생성 예산을 다 쓰지 않은 것)은 예전처럼 먼저 같은 계정에서 몇 번 재시도합니다. 재시도를 다 써도 타임아웃으로 처리합니다: 504를 반환하고, 연속 실패로 세지 않으며, 사고 없이 또는 전체 프롬프트로 재시도하지도 않습니다.

> [!IMPORTANT]
> 비스트리밍 경로에서는 생성이 반환되기 전까지 연결에 **0바이트**가 흐릅니다. 즉 유휴 타임아웃이 아니라 **첫 바이트까지**의 타임아웃입니다.
> **pro 비스트리밍은 최대 300초를 무응답으로 기다리게 되어 흔한 앞단 프록시의 첫 바이트 한도를 넘깁니다**(EdgeOne 무료 버전 15초, 많은 리버스 프록시의 기본값 60초). 그러면 클라이언트가 받는 것은 이 서비스의 오류 본문이 아니라 프록시의 504입니다.
> 이 서비스 자체의 타임아웃도 504이지만 위의 JSON 오류 본문(`timeout_error`)이 함께 오므로 프록시의 504와 구분할 수 있습니다.
> 앞단 프록시가 있는 구성에서는 이런 요청에 `stream: true`를 권장합니다(스트리밍은 첫 프레임을 바로 보내고 기다리는 동안 keep-alive 프레임을 보냄). 스트리밍 요청도 위 표의 예산을 따르며 규칙은 위와 같습니다.

## Google 측 장애

Google 측에서 어떤 모델 패밀리 전체에 문제가 생기면(2026-10-26 실측: gemini-flash가 두 차례 장애로 세 계정 모두 영향을 받았고, 같은 계정의 flash-lite와 pro는 정상), 두 가지 형태로 나타납니다: 대기열에서 멈추거나(60초 뒤에 응답 헤더, 이후 60초마다 빈 하트비트 프레임. 위의 [타임아웃](#타임아웃)으로 처리), 1초 남짓 만에 고정된 실패 상투문이 돌아옵니다.

**실패 상투문**: 답변 전체(앞뒤 공백 제거, 연속 공백은 하나로, 대소문자 구분 없음)가 정확히 `I seem to be encountering an error. Can I try something else for you?`(또는 `GEMINI_FAILURE_REPLIES`로 추가한 문장)이면 업스트림 실패로 처리합니다: 다음 계정으로 재시도하고, 모두 실패하면 `/v1/chat/completions`는 먼저 타사 폴백을 시도하며, 그렇지 않으면 **502 `api_error`**를 반환합니다(OpenAI / Gemini 네이티브 / Responses는 `{"error": {..., "type": "api_error"}}`, Anthropic은 `{"type": "error", "error": {"type": "api_error", ...}}`, 이미지 생성 엔드포인트도 502). 스트리밍 요청은 다른 업스트림 오류와 마찬가지로 프로토콜 내 오류 이벤트를 받습니다: OpenAI의 error 프레임은 `type`이 `api_error`, `code`가 `502`; Anthropic의 `error` 이벤트와 Gemini 네이티브 NDJSON의 오류 줄은 `type`이 `api_error`; Responses의 `response.failed`는 `error.code`가 `internal_error`; 딥 리서치 엔드포인트는 예전처럼 500입니다. 이 문장을 포함하거나 이 문장으로 시작할 뿐인 답변, 생성 이미지가 있는 답변은 해당되지 않으며, 사용자가 바로 이 문장을 따라 하라고 한 경우도 해당되지 않습니다. 상투문은 대화 기록에 저장되지 않고, 계정은 짧게 쿨다운할 뿐 연속 실패로 세지 않습니다. 스트리밍 요청은 아직 이 문장이 될 수 있는 첫 부분(답변의 처음 몇 단어뿐)을 보류했다가 다르다고 판명되는 즉시 내보냅니다. v1.6.47부터 Gemini의 '언어 모델' 계열 정형 거절 문구(예: `I'm just a language model, so I can't help you with that.`, 중국어 `我只是一个语言模型，无法提供这方面的帮助。`)도 내장으로 인식해 같은 방식(다른 계정 / 폴백 / 502)으로 처리하지만, 모델 서킷 브레이커에는 집계하지 않습니다(특정 질문에서 매번 나오는 진짜 거절일 수 있기 때문). 비교할 때 둥근 따옴표는 곧은 따옴표로 취급합니다.

**모델 장애 차단기**(`/v1/chat/completions` 전용): 창(`MODEL_BREAKER_WINDOW`, 기본 300초) 안에서 `MODEL_BREAKER_THRESHOLD`(기본 2)개의 **서로 다른 요청**이 같은 모델 패밀리에서 장애로 의심되는 실패 —— 실패 상투문, 데이터를 거의 받지 못한(< 1KB) 비스트리밍 생성 타임아웃, 진전이 한 번도 없는 스트리밍 타임아웃 —— 를 하면 차단기가 `MODEL_BREAKER_COOLDOWN`(기본 60)초 동안 열립니다. 그동안 `FALLBACK_ENABLED`가 켜져 있고 폴백 후보가 있는 `/v1/chat/completions` 요청은 예산을 통째로 기다리지 않고 **타사 폴백이 바로 답합니다**(스트리밍은 여전히 첫 프레임을 바로 받고, 폴백을 기다리는 동안 keep-alive 프레임이 옵니다). 폴백이 답하지 못하면 평소대로 Google을 호출하며 그 뒤 폴백을 반복하지 않습니다. 기간이 끝나면 실제 요청 하나로 Google을 시험합니다: 성공하면 즉시 복구하고, 실패하면 열림 기간을 두 배로 늘립니다(상한 `MODEL_BREAKER_MAX_COOLDOWN`). 폴백이 없는 요청, 다른 프로토콜, 딥 리서치, 이미지 생성은 항상 평소대로 Google을 호출하며 그 결과도 차단기 상태에 반영됩니다. 장애 중인 패밀리만 영향을 받습니다. 패밀리별 상태는 `GET /admin/status`(및 `GET /admin/accounts`)의 `model_breakers`에서 볼 수 있고, 프로세스를 재시작하면 초기화됩니다.
