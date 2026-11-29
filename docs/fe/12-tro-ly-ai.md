# 12 — Trợ lý AI: chat sidebar và thẻ giải thích

> Đọc kèm: [04-tang-api.md](04-tang-api.md) §10 (endpoint), [07-feature-bai-tap.md](07-feature-bai-tap.md) §6
> (nơi đặt `AiExplanationCard` phía giảng viên), [09-feature-sinh-vien.md](09-feature-sinh-vien.md) §9 (phía sinh viên).

Hai tính năng **không liên quan nhau** về backend, chỉ chung chữ “AI”:

| | Chat sidebar | Thẻ giải thích |
|---|---|---|
| Component | `features/ai-chat/*` | `shared/ui/AiExplanationCard.tsx` |
| Service | `ai-agent-service` (SSE) | `ai-assistant-service` (REST) |
| Kích hoạt | người dùng mở panel, gõ tin nhắn | người dùng bấm “Tạo giải thích AI” |
| Dữ liệu | hội thoại, run, timeline | giải thích cho **một** submission |
| Stream | có (SSE qua `fetch`) | không |

---

## 1. `AiChatSidebar` (278 dòng)

```
AppLayout (aiChatOpen) ──► AiChatSidebar { open, onClose }
                             ├── ConversationSelector   (chọn/tạo/đổi tên)
                             ├── RunStatusBar           (trạng thái run)
                             ├── danh sách message + timeline từng run
                             └── ChatInput              (gửi / dừng)
```

Component nằm ở `shared/layout/AppLayout.tsx` (dòng 293), panel CSS `.app-chat-panel` trong
`shared/layout/app-layout.css`:

```css
.app-chat-panel { width: clamp(320px, 38vw, 560px); height: 100vh; position: sticky; top: 0; z-index: 11; }
@media (max-width: 767px) { .app-chat-panel { position: fixed; inset: 0; width: 100vw; height: 100dvh; z-index: 20; } }
```

Khi panel mở, `AppLayout` thêm class `app-main-layout--chat-open`; class này đặt `min-width: 760px` cho nội
dung để bảng dữ liệu không bị bóp méo (bỏ ở mobile).

### 1.1 Props và state

| Tên | Kiểu | Vai trò |
|-----|------|---------|
| `open` | boolean | `false` → `return null` (không render gì, không giữ state DOM) |
| `onClose` | `() => void` | nút X |
| `selectedConvId` | `string \| null` | hội thoại người dùng chọn |
| `activeRunId` | `string \| null` | run đang chạy / vừa gửi |
| `isStopping` | boolean | disable nút Dừng |
| `stopAfterSendRef` | `useRef(false)` | dừng **ngay sau khi** `sendMessage` trả `runId` |
| `pendingMessage` | `{ text, clientMessageId, convId } \| null` | tin nhắn lạc quan (chưa có trong DB) |
| `pendingTitleId` | `string \| null` | chờ backend sinh tiêu đề hội thoại |
| `messagesContainerRef` | ref | đo scroll / auto-scroll |
| `followMessagesRef` | ref boolean | có đang bám đáy không |

`activeConvId = selectedConvId ?? conversations[0]?.id ?? null` — lần đầu mở, tự chọn hội thoại mới nhất
(danh sách đã sort `updatedAt desc` từ backend).

### 1.2 Tin nhắn lạc quan (`pendingMessage`)

```ts
const pendingVisible = pendingMessage != null
  && (pendingMessage.convId == null || pendingMessage.convId === activeConvId)
  && !messages.some(m => m.clientMessageId === pendingMessage.clientMessageId)
```

| Điều kiện | Ý nghĩa |
|-----------|---------|
| `convId == null` | chưa có hội thoại, tin nhắn sẽ tạo hội thoại mới → hiện ngay |
| `convId === activeConvId` | chỉ hiện ở hội thoại đích, không “nhảy” sang hội thoại khác |
| chưa có trong `messages` | server đã trả về message cùng `clientMessageId` → bỏ bản lạc quan |

Effect (dòng 44–48) tự `setPendingMessage(null)` khi message thật xuất hiện. Chuỗi `clientMessageId =
msg-<uuid>` được sinh bằng `crypto.randomUUID()`, gửi kèm request, backend lưu và trả lại → đây là khoá
idempotency để loại bản trùng.

### 1.3 `useRunEvents` — năm giá trị trả về

```ts
const { streamedDelta, timelines, loadedRunIds, activeRun, isStreaming } =
  useRunEvents(activeRunId, historyRunIds, () => { setActiveRunId(null); refetchMessages(); refreshConversations() })
```

| Giá trị | Dùng để |
|---------|---------|
| `streamedDelta` | chữ assistant đang stream (render tạm) |
| `timelines[runId].items` | reasoning + tool card của run đó |
| `loadedRunIds[runId]` | đã tải xong lịch sử run → nếu `!hasTimeline` hiện `aiChat.noTimelineHistory` |
| `activeRun` | `RunStatusBar` |
| `isStreaming` | disable input, hiện indicator |

`historyRunIds` = các `runId` duy nhất trong `messages`, nên **mở lại hội thoại cũ vẫn xem được timeline**
của từng lượt, không chỉ lượt mới.

### 1.4 Khôi phục run đang chạy khi mở lại

```ts
useEffect(() => {
  if (!activeConvId || activeRunId || isMsgsLoading) return
  const latest = [...messages].reverse().find(m => m.role === 'user' && m.runId)?.runId
  if (!latest) return
  getRunStatus(latest).then(run => {
    if (['QUEUED','RUNNING','WAITING_USER','WAITING_APPROVAL'].includes(run.status)) setActiveRunId(latest)
  })
}, [activeConvId, activeRunId, isMsgsLoading, messages])
```

F5 giữa lúc AI đang chạy → không mất stream. Chỉ run **cuối** được kiểm tra (một hội thoại chỉ có một run
active tại một thời điểm). Cờ `cancelled` chặn setState sau khi đổi hội thoại.
### 1.5 `handleSend(text)`

```
1. followMessagesRef = true
2. clientMessageId = msg-<uuid>
3. setPendingMessage({ text, clientMessageId, convId: activeConvId })
4. nếu chưa có hội thoại: createConversation() → setSelectedConvId(id) → setPendingMessage lại với convId mới
5. sendMessage({ targetId, request: { text, clientMessageId } })
6. nếu hội thoại chưa có title: setPendingTitleId(targetConvId)
7. nếu res.runId:
     setActiveRunId(res.runId)
     nếu stopAfterSendRef: cancelRun(runId) → message.info / message.error
8. refreshConversations()
```

| Chi tiết | Lý do |
|----------|-------|
| Bước 4 tạo hội thoại **trước** khi gửi | API gửi tin nhắn cần `conversationId` |
| `setPendingMessage` lần 2 | lần đầu `convId = null` để hiện ngay; sau khi có id phải gắn đúng hội thoại |
| `catch` | xoá pending, `message.error(aiChat.sendFailed)`, ném lỗi để `ChatInput` khôi phục text |
| `stopAfterSendRef` | người dùng bấm Dừng khi request gửi còn bay → chưa có `runId` để huỷ; cờ này huỷ ngay khi run được tạo |

### 1.6 `handleStop()`

| Trạng thái | Hành vi |
|------------|---------|
| `isStopping` | bỏ qua (chống double click) |
| không có `activeRunId` nhưng `isSending`/`pendingMessage` | đặt `stopAfterSendRef = true`, `isStopping = true`, chờ |
| có `activeRunId` | `cancelRun(activeRunId)` → info/error |
| không có gì | return |

### 1.7 Tiêu đề hội thoại do backend sinh

Sau khi gửi tin nhắn đầu, backend đặt tên hội thoại **bất đồng bộ** (gọi LLM). FE poll:

```ts
if (!pendingTitleId) return
const interval = setInterval(refreshConversations, 2000)
const timeout = setTimeout(() => setPendingTitleId(null), 30000)   // bỏ cuộc sau 30 s
```

Effect thứ hai dừng poll khi `conversations` đã có `title` cho id đó. Nếu không có timeout, một lỗi backend
sẽ poll mãi mãi.

### 1.8 Auto-scroll

```ts
useLayoutEffect(() => {
  if (open && container && followMessagesRef.current) container.scrollTop = container.scrollHeight
}, [open, activeConvId, messages, streamedDelta, pendingMessage, timelines])
```

`useLayoutEffect` (không phải `useEffect`) để scroll xảy ra trước paint → không nháy. `followMessagesRef`
được cập nhật bởi `onScroll`: bám đáy khi cách đáy < 80px. Mở một card reasoning/tool gọi `onExpand` →
`followMessagesRef = false` để stream không kéo người dùng khỏi chỗ đang đọc.

### 1.9 Quy tắc render

| Trường hợp | Render |
|------------|--------|
| đang tải và không có pending | `Spin` |
| rỗng hoàn toàn | `Empty` |
| `role === 'user'` | `UserMessage` + timeline của `runId` (nếu có) |
| `role === 'tool'` | `ToolExecutionCard`, **bỏ qua** nếu run đã có timeline (`hasTimeline`) để không lặp card |
| `role === 'assistant'` | `AssistantMessage` |
| `pendingVisible` | `UserMessage` lạc quan + timeline run hiện tại |
| `activeRunId` chưa có message user | timeline của run đó |
| `streamedDelta` chưa có message assistant | `AssistantMessage isStreaming` |
| chưa có delta nhưng đang chờ | `StreamingIndicator` |

Message lịch sử dùng `key={m.id}`, còn timeline dùng `key={item.id}` — id do reducer sinh (`itemId` của
event, fallback `<type>-<sequence>`).

### 1.10 `ChatInput` (84 dòng)

| Chi tiết | Lý do |
|----------|-------|
| Enter (không Shift) gửi | `e.preventDefault()` |
| `e.repeat` bị chặn | giữ phím không gửi liên tục |
| `e.nativeEvent.isComposing` bị chặn | không gửi khi đang gõ tiếng Việt/IME |
| `sendingRef` | chống gửi đúp trước khi `disabled` kịp render |
| `setText('')` trước `await onSend` | cảm giác phản hồi tức thì |
| `catch` → `setText(current => current \|\| trimmed)` | gửi lỗi thì trả lại nội dung, nhưng không đè nếu người dùng đã gõ mới |
| `autoSize={{ minRows: 1, maxRows: 4 }}` | ô nhập lớn dần, tối đa 4 dòng |
| có `onStop` → nút Dừng thay nút Gửi | `AiChatSidebar` truyền `onStop` khi `activeRunId`/`isSending`/`pendingVisible` |

### 1.11 `ConversationSelector` (113 dòng)

- `Select` với `showSearch`, `optionFilterProp="label"`, `filterOption={filterOptionByLabel}` (bỏ dấu khi tìm).
- Label là **string** (không phải JSX) để search hoạt động; icon được thêm lại bằng `optionRender`
  (Review 2026-11-12).
- Nút Sửa mở `Modal` đổi tên: `maxLength 255`, `okButtonProps.disabled` khi rỗng/quá dài, `onPressEnter` lưu.
- Nút Tạo mới (`type="dashed"`) gọi `onNew`.
---

## 2. Hooks của chat

### 2.1 `useConversations` (31 dòng)

| Phần | Chi tiết |
|------|----------|
| `queryKey` | `['ai-conversations']` |
| `queryFn` | `listConversations(0, 30)` |
| trả về | `query.data?.content ?? []` |
| `createConversation` | `createConversation(title?)` → invalidate |
| `renameConversation` | `updateConversationTitle(id, title)` → invalidate |
| `refreshConversations` | `query.refetch` (dùng cho poll title) |

Không phân trang UI: 30 hội thoại gần nhất là đủ cho sidebar.

### 2.2 `useMessages` (26 dòng)

```ts
for (let page = 0; ; page += 1) {
  const batch = await getMessages(conversationId, page, 100)
  content.push(...batch.content)
  if (batch.content.length < 100) break
}
```

Tải **toàn bộ** lịch sử (không infinite scroll) để timeline của mọi run hiện đủ; `enabled:
Boolean(conversationId)`. Hội thoại rất dài sẽ tải nhiều trang tuần tự — chấp nhận trong phạm vi đồ án.

### 2.3 `useSendMessage` (29 dòng)

`mutationFn({ request, targetId })`: `targetId ?? conversationId`; không có id → ném `No active conversation`.
`onSuccess` invalidate `['ai-messages', id]`.

### 2.4 `useRunEvents` (79 dòng) — trái tim của streaming

Hai effect độc lập.

**(a) Poll trạng thái run** khi có `runId`:

```ts
refresh()                       // gọi ngay
setInterval(refresh, 1000)      // rồi mỗi 1 s
// status ∈ SUCCEEDED | FAILED | CANCELLED | LIMIT_REACHED → setIsStreaming(false), onRunComplete()
```

`onRunComplete` chỉ gọi **một lần** (cờ `completed` cục bộ). Cleanup xoá interval.

**(b) SSE cho mọi run đã biết**:

```ts
const ids = [...activeIdsRef.current].sort().join('|')   // runId hiện tại + historyRunIds
for (const id of ids) subscribeRunEvents(id, timelineRef.current[id]?.lastSequence ?? 0, onEvent, onError)
```

| Chi tiết | Lý do |
|----------|-------|
| `afterSequence = lastSequence` | reconnect chỉ nhận event mới, không nhân đôi timeline |
| `activeIdsRef` + `idsKey` | chỉ mở lại SSE khi **tập id** đổi, không phải mỗi lần render |
| `timelineRef` | callback SSE đọc state mới nhất mà không cần đưa `timelines` vào deps |
| `onError('close')` | đánh dấu `loadedRunIds[id] = true` → biết run đã tải xong lịch sử |
| retry 1 s | chỉ với run **đang active** và timeline chưa `terminal` |
| `cleaners` | `abort()` mọi stream + clear timeout khi đổi id/unmount |

### 2.5 `runTimelineReducer` (53 dòng) — hàm thuần, dễ test

`RunTimelineState = { lastSequence, items, answer, terminal, hasTimeline }`.

| Event | Xử lý |
|-------|-------|
| `version !== 1` hoặc `sequence <= lastSequence` | trả nguyên state (chống trùng/lùi) |
| `reasoning.started` | thêm item `RUNNING`, `available: false` |
| `reasoning.delta` | cộng dồn text, `available: true` (tạo item nếu chưa có) |
| `reasoning.completed` | `COMPLETED`; `available` = data hoặc giá trị cũ hoặc có text |
| `tool.started` | thêm item `RUNNING` (name, arguments) |
| `tool.completed` / `tool.failed` | gắn `result`, `status`, `durationMs` |
| `assistant.delta` | cộng dồn `answer` |
| `assistant.replace` | **ghi đè** `answer` (provider sửa lại toàn bộ) |
| `run.completed` / `run.failed` / `run.cancelled` | `terminal = true`; item còn `RUNNING` → reasoning `COMPLETED`, tool `FAILED` kèm “Lượt chạy đã kết thúc trước khi tool hoàn tất.” |

`id = itemId ?? <type>-<sequence>` — event không có `itemId` vẫn có khoá ổn định.

---

## 3. SSE: `subscribeRunEvents` (`shared/api/endpoints/ai.ts`)

`EventSource` không gắn được header `Authorization`, nên dùng `fetch` + đọc body stream:

```ts
const session = await refreshSession()                      // token còn hạn
fetch(`/api/v1/ai/runs/${runId}/events?afterSequence=${n}`, {
  headers: { Authorization: `Bearer ${session.accessToken}`, Accept: 'text/event-stream' },
  signal: controller.signal,
})
const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
```

Bộ parse SSE tối giản: gom `buffer`, cắt theo newline, xử lý `event:`, `id:`, `data:` (nhiều dòng `data` nối
bằng newline), dòng trống → `dispatch()`. Trước khi gọi `onMessage`, event phải qua **4 kiểm tra**:

```ts
event.version === 1 && event.runId === runId
  && event.sequence === Number(eventId) && event.type === eventType
```

JSON hỏng bị bỏ qua im lặng (`catch {}`); stream đóng bình thường → `onError(new Event('close'))`; lỗi mạng →
`onError(new Event('error'))`. Hàm trả `() => controller.abort()`.

⚠️ Token hết hạn giữa stream: `refreshSession()` chỉ chạy **một lần** lúc mở. Stream dài hơn vòng đời token
sẽ bị server cắt; `useRunEvents` retry sau 1 s và lấy token mới. Đây là lý do retry tồn tại, đừng bỏ nó.
---

## 4. Các component hiển thị

| Component | Dòng | Điểm chính |
|-----------|------|------------|
| `AssistantMessage` | 71 | `react-markdown` + `remarkGfm`; mọi link `target="_blank" rel="noopener noreferrer"`; `isStreaming` → con trỏ nhấp nháy; CSS `.ai-assistant-markdown` |
| `UserMessage` | 32 | bong bóng phải, `maxWidth: min(88%, 560px)`, `pre-wrap` |
| `ReasoningCard` | 41 | mở sẵn khi `RUNNING`; nút có `aria-expanded`; text trong `<pre>` `maxHeight 320`; chưa có dữ liệu → “Đang chờ dữ liệu suy luận...”; xong mà không có → “Reasoning không được provider trả về” |
| `ToolExecutionCard` | 106 | `Collapse` 1 item; `Tag` processing/error/success theo `status`; `durationMs`; 2 khối `<pre>` Tham số / Kết quả (`maxHeight` 120 / 150) |
| `RunStatusBar` | 67 | `Tag` theo `RunStatus`: RUNNING / QUEUED / WAITING_USER / FAILED / CANCELLED / SUCCEEDED; `null` → không render |
| `StreamingIndicator` | 31 | chấm xoay + “AI đang suy nghĩ và thực thi...” |
| `ChatInput` | 84 | xem §1.10 |
| `ConversationSelector` | 113 | xem §1.11 |

`ReasoningCard` và `RunStatusBar` còn một số chuỗi tiếng Việt hard-code (“Suy luận lượt…”, “Đang xử lý...”, 
“Hoàn tất”) — chưa i18n hoá hết, khác với phần còn lại của app.

---

## 5. `formatAssistantContent` (92 dòng)

Model hay trả HTML hoặc bảng TSV; sidebar hẹp nên phải làm phẳng trước khi đưa vào Markdown.

### 5.1 `normalizeHtmlFormatting(content)`

| Quy tắc | Thay bằng |
|---------|-----------|
| `<script>`, `<style>` | xoá |
| `<br>` | xuống dòng |
| `<p>`, `<div>`, `<section>`, `<h1..h6>` | hai lần xuống dòng |
| `<table>`, `<tr>` | xuống dòng |
| `<td>`, `<th>` | tab |
| `<li>` | xuống dòng + `- ` |
| `<strong>`, `<b>` | `**` |
| `<em>`, `<i>` | `*` |
| `<code>` | backtick |
| `<span>`, `<a>`, `<u>`, `<small>`, `<mark>` | bỏ thẻ |

Đoạn trong code fence và inline code được giữ nguyên — không phá code của người dùng. `rehypeRaw`
**không** bật, nên HTML còn lại bị ReactMarkdown escape (an toàn XSS).

### 5.2 Bảng bước → Markdown

Nếu một dòng là header TSV khớp `['#','StepOrder','Name','StepType','Config (JSON)','ExpectedResult']`
(không phân biệt hoa thường) và các dòng sau có cột 0, 1 là số, mỗi dòng được render thành:

```md
### <#>. <Name>

**StepOrder:** <n> · **Loại:** `<Type>`

**Config (JSON)** → khối json (pretty)
**ExpectedResult** → khối json (pretty)
```

`formatJson` parse rồi `JSON.stringify(..., 2)`; parse lỗi thì giữ nguyên chuỗi.
---

## 6. `AiExplanationCard` (298 dòng)

### 6.1 Props

| Prop | Kiểu | Ý nghĩa |
|------|------|---------|
| `submissionId` | string | bài nộp cần giải thích |
| `enabled` | boolean | `false` → `return null`; bật khi trang đã có **kết quả chấm** (POST sẽ 404 nếu chưa có) |
| `assignmentId` | string? | có → route giảng viên; không → route sinh viên |

### 6.2 Hai route, hai quy tắc quyền

```ts
assignmentId
  ? `/api/v1/ai/assignments/${assignmentId}/submissions/${submissionId}/explain`
  : `/api/v1/ai/submissions/${submissionId}/explain`
```

| Route | Ai gọi | Backend kiểm |
|-------|--------|--------------|
| `/ai/submissions/{sid}/explain` | sinh viên | submission thuộc chính caller |
| `/ai/assignments/{aid}/submissions/{sid}/explain` | giảng viên | `aid` thuộc caller **và** `sid` thuộc `aid` |

### 6.3 `useAiExplanation` (59 dòng)

| Phần | Chi tiết |
|------|----------|
| `queryKey` | `['ai-explanation', submissionId]` — **không** chứa `assignmentId` |
| `queryFn` | `getAiExplanation(submissionId, { signal, assignmentId })` |
| `enabled` | `enabled && !!submissionId` |
| `generate` | `generateAiExplanation(...)`; `onSuccess` → `setQueryData(queryKey, data)` |
| `retry` | `query.refetch()` |

**GET 404 → `null`**, không phải lỗi: “chưa có giải thích” là trạng thái bình thường. Với route giảng viên,
404 cũng bao trùm “submission không thuộc bài của tôi” — cùng một cách xử lý.

`queryKey` cố tình không có `assignmentId`: một submission chỉ có một giải thích, giảng viên tạo xong thì
sinh viên đọc lại là cache hit (backend cũng cache theo `submissionId`).

### 6.4 Trạng thái UI

| Trạng thái | Render |
|------------|--------|
| `!enabled` | `null` |
| `loading` | `Skeleton` 3 dòng |
| `error` | `Alert error` + nút Thử lại (`retry`) |
| chưa có (`null`) | gợi ý + nút **Tạo giải thích AI** (khi `generating`: class `gemini-btn-generating`, gradient chuyển động + pulse) + dòng trấn an |
| có dữ liệu | `overallSummary` → danh sách `StepAnalysisRow` → “Tạo lúc <thời gian>” |
| `fromCache` | `Tag` “Từ cache” cạnh tiêu đề |

CSS animation `geminiWave` / `geminiPulse` được inject bằng `<style>{geminiWaveStyles}</style>` chỉ trong
nhánh chưa có giải thích — không có file CSS riêng.

### 6.5 `StepAnalysisRow`

| Trường | Hiển thị |
|--------|----------|
| `passed` | icon xanh/đỏ |
| `stepName` | đậm (fallback `—`) |
| `stepType` | `Tag` qua `step.typeOptions.*` |
| `diagnosis` | đoạn văn `pre-wrap` |
| `suspectedLocation` | “Vị trí nghi ngờ: …” |
| `actionableHints` | `Tag` màu info |
| `learningKeywords` | `Tag` tím + icon Google, link `google.com/search?q=…` (`encodeURIComponent`), mở tab mới |

`actionableHints ?? []` và `learningKeywords ?? []`: LLM có thể trả `null`, map trên `null` sẽ nổ (đối xứng
với fix NPE phía `AiExplanationService`).

`telemetryAudit` có trong type nhưng **không render** (placeholder, xem comment trong `types/aiExplanation.ts`).

Lỗi khi bấm Tạo: `generate().catch(err => message.error(toMessage(err)))` — CTA vẫn còn để thử lại (502/mạng
chập chờn là tạm thời).

---

## 7. API dùng trong file này

| Hàm | Endpoint |
|-----|----------|
| `listConversations(page, size)` | `GET /api/v1/ai/conversations?page=&size=` |
| `createConversation(title?)` | `POST /api/v1/ai/conversations` body `{ title? }` |
| `updateConversationTitle(id, title)` | `PUT /api/v1/ai/conversations/{id}` |
| `getMessages(convId, page, size)` | `GET /api/v1/ai/conversations/{id}/messages` |
| `sendMessage(convId, req)` | `POST /api/v1/ai/conversations/{id}/messages` → `{ conversationId, runId, messageId }` |
| `getRunStatus(runId)` | `GET /api/v1/ai/runs/{runId}` |
| `cancelRun(runId)` | `POST /api/v1/ai/runs/{runId}/cancel` |
| `subscribeRunEvents(runId, after)` | `GET /api/v1/ai/runs/{runId}/events?afterSequence=` (SSE qua fetch) |
| `getAiExplanation(sid, { assignmentId })` | `GET …/explain` (404 → `null`) |
| `generateAiExplanation(sid, assignmentId?)` | `POST …/explain` (~5–6 s, idempotent) |

---

## 8. Cạm bẫy

| Cạm bẫy | Chi tiết |
|---------|----------|
| Quên `clientMessageId` | mất cơ chế chống lặp tin nhắn lạc quan |
| Tạo SSE bằng `EventSource` | không gửi được Bearer token → 401 |
| Bỏ `afterSequence` khi reconnect | timeline bị nhân đôi |
| Poll status không cleanup | interval chạy mãi sau khi đóng panel |
| Auto-scroll bằng `useEffect` | nháy hình khi stream nhanh |
| `followMessagesRef` không tắt khi mở card | đang đọc reasoning bị kéo xuống đáy |
| Bật `rehypeRaw` | XSS từ nội dung LLM |
| Đưa `assignmentId` vào queryKey giải thích | mất cache chung giữa giảng viên và sinh viên |
| Bật `AiExplanationCard` khi chưa có kết quả | POST 404, người dùng thấy lỗi vô nghĩa |
| Chuỗi hard-code trong `ReasoningCard`/`RunStatusBar` | chưa đổi theo ngôn ngữ |




