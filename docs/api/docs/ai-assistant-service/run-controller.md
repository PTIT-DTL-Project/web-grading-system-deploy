# RunController — đọc, stream và hủy lượt chạy AI

Đối chiếu source:

- `src-services/ai-assistant-service/src/main/java/vn/edu/ptit/web_grading_system/ai_assistant_service/controller/RunController.java`
- `.../domain/run/Run.java`, `RunStatus.java`, `dto/response/RunResponse.java`
- `.../orchestrator/SseBroadcaster.java`, `RunTimelineService.java`, `RunTimelineEvent.java`
- `.../repository/RunEventRepository.java`

Base path: `/api/v1/ai/runs`. Responses status là JSON trực tiếp hoặc stream SSE, không có envelope.

## 1. Endpoint và quyền sở hữu

| Method + path | Param | Kết quả |
|---|---|---|
| `GET /{id}` | `id`: UUID | `RunResponse` |
| `GET /{id}/events?afterSequence=0` | `id`: UUID, cursor số nguyên không âm | `text/event-stream` |
| `POST /{id}/cancel` | `id`: UUID | 200 không body; nếu run không còn active thì vẫn no-op |

Mỗi endpoint tìm run theo ID rồi gọi `verifyOwner(principal, run)`. Hàm này kiểm tra `ConversationRepository.findByIdAndOwnerId(run.conversationId, principal.userId())`; vì vậy caller chỉ đọc/stream/hủy run thuộc conversation của mình. Không tìm thấy hoặc sai owner cùng ném `IllegalArgumentException("Run not found: ...")` để không tiết lộ ID của người khác.

## 2. Kiểu dữ liệu

### 2.1 `RunStatus`

Các giá trị enum chính xác:

- `QUEUED`: đã nhận, chờ worker.
- `RUNNING`: worker đang thực thi.
- `WAITING_USER`: cần người dùng cung cấp thông tin.
- `WAITING_APPROVAL`: có thao tác đang đợi phê duyệt.
- `SUCCEEDED`: hoàn tất thành công.
- `FAILED`: thất bại.
- `CANCELLED`: đã hủy.
- `LIMIT_REACHED`: đã chạm giới hạn xử lý.

`DONE` không phải giá trị của enum hiện tại.

### 2.2 `RunResponse`

| JSON field | Kiểu | Mô tả |
|---|---|---|
| `id` | UUID string | ID run |
| `conversationId` | UUID string | Conversation cha, dùng kiểm quyền sở hữu |
| `status` | enum string | Một trong 8 trạng thái ở trên |
| `errorCode` | string/null | Mã lỗi khi thất bại |
| `errorMessage` | string/null | Mô tả lỗi |
| `startedAt` | ISO-8601 Instant/null | Thời điểm worker bắt đầu |
| `finishedAt` | ISO-8601 Instant/null | Thời điểm kết thúc |

Ví dụ:

```json
{
  "id": "e5f6a7b8-1234-5678-9abc-def012345678",
  "conversationId": "a1b2c3d4-1234-5678-9abc-def012345678",
  "status": "WAITING_APPROVAL",
  "errorCode": null,
  "errorMessage": null,
  "startedAt": "2026-11-01T10:30:05Z",
  "finishedAt": null
}
```

### 2.3 Event replay payload

Khi `RunTimelineService` được inject, mỗi timeline data event là `RunTimelineEvent`:

| Field | Kiểu JSON | Ý nghĩa |
|---|---|---|
| `version` | integer | Schema version, hiện là 1 |
| `runId` | UUID string | Run phát event |
| `sequence` | integer | Số thứ tự tăng dần; dùng làm SSE `id` và cursor |
| `type` | string | Tên event, ví dụ `run.started`, `assistant.delta`, `run.completed` |
| `modelTurn` | integer/null | Lượt gọi mô hình nếu có |
| `itemId` | string/null | ID item liên quan nếu có |
| `timestamp` | ISO-8601 Instant | Thời điểm event được ghi |
| `data` | JSON object/array/scalar | Nội dung event sau redact secret |

Ví dụ một SSE frame hợp lệ:

```text
id: 2
event: run.started
data: {"version":1,"runId":"e5f6a7b8-1234-5678-9abc-def012345678","sequence":2,"type":"run.started","modelTurn":1,"itemId":null,"timestamp":"2026-11-01T10:30:05Z","data":{"status":"RUNNING"}}
```

Đây là định dạng frame cho event replay. Không nhầm với `RunEventDto` persistence/response helper: endpoint phát data đã serialize từ `RunTimelineEvent`.

## 3. `subscribeEvents(principal, id, afterSequence)`

1. Spring bind `{id}` thành UUID; query `runRepository.findById(id)`. Không thấy thì ném `IllegalArgumentException`.
2. `verifyOwner` kiểm tra conversation thuộc user.
3. `afterSequence` mặc định 0. Giá trị âm bị `IllegalArgumentException("afterSequence must be nonnegative")`.
4. Nếu tùy chọn `RunTimelineService timeline` không được inject, gọi `sseBroadcaster.subscribe(id)`:
   - Tạo `SseEmitter` timeout 300.000 ms (5 phút).
   - Đăng ký emitter nhận live event và gửi frame đầu `event: connect`, `data: connected`.
   - Gửi heartbeat `event: heartbeat`, `data: ping` mỗi 15 giây.
   - Nhánh này không có cursor/replay lịch sử.
5. Nếu `timeline` có mặt, gọi `subscribeReplay(id, afterSequence, timeline::listAfter)`:
   - Timeout 180.000 ms (3 phút).
   - Query event lịch sử có `sequence > afterSequence`, sắp tăng dần; event mới đến trong lúc replay được đệm, sau đó merge và sort theo sequence.
   - Mỗi event gửi `id=<sequence>`, `event=<type>`, `data=<JSON RunTimelineEvent>`; sự kiện `run.completed`, `run.failed`, `run.cancelled` đóng emitter.
6. Nếu run đã terminal (`SUCCEEDED`, `FAILED`, `CANCELLED`, `LIMIT_REACHED`) khi đăng ký timeline replay, controller đóng emitter sau khi subscribe.

`RunTimelineService` tăng `ai_run.next_event_sequence`, lưu JSON event vào `ai_run_event`, rồi publish sau transaction commit. Hàm `redact` thay key chứa `secret`, `token`, `password`, `apiKey`, `authorization`, `cookie` bằng `[REDACTED]`; với chuỗi, che Bearer token, inline secret và khóa provider dạng `gsk_`/`sk-` trước khi lưu/phát.

Request:

```http
GET /api/v1/ai/runs/e5f6a7b8-1234-5678-9abc-def012345678/events?afterSequence=1
Authorization: Bearer <access-token>
Accept: text/event-stream
```

Reconnect truyền lại cursor sequence cuối nhận được. `afterSequence=0` lấy toàn bộ lịch sử đã lưu (nếu replay service có mặt).

## 4. `getRunStatus(principal, id)`

1. Tìm run theo ID.
2. Kiểm tra owner bằng conversation.
3. Tạo `RunResponse` bằng bảy giá trị: ID, conversation ID, status, error code/message, startedAt, finishedAt.
4. Trả HTTP 200 và JSON ở §2.2.

## 5. `cancelRun(principal, id)`

1. Tìm run và xác nhận owner.
2. Gọi repository atomic update `cancelActiveRun(id, CANCELLED, Instant.now(), allowedStatuses)`.
3. Danh sách trạng thái được phép cập nhật là `QUEUED`, `RUNNING`, `WAITING_USER`, `WAITING_APPROVAL`. Trạng thái khác không bị thay đổi.
4. Controller không kiểm tra số hàng bị update; nếu run đã terminal/không còn active, endpoint vẫn trả 200 rỗng.

Ví dụ:

```http
POST /api/v1/ai/runs/e5f6a7b8-1234-5678-9abc-def012345678/cancel
Authorization: Bearer <access-token>
```

## 6. Các helper và lưu trữ timeline

- `verifyOwner(principal, run)`: kiểm tra `conversationId + ownerId`; thất bại ném cùng thông báo run không tồn tại.
- `SseBroadcaster.subscribeReplay`: đăng ký subscriber trước khi query history để không mất event phát sinh đồng thời; dùng buffer `pending`, sort theo `sequence`, bỏ event có sequence nhỏ hơn hoặc bằng cursor cuối.
- `SseBroadcaster.subscribe`: nhánh live-only; gửi connect, heartbeat và dọn emitter khi complete/timeout/error.
- `SseBroadcaster.sendTimelineEvent`: gửi event cho các replay subscriber; `sendEvent`/`sendDelta` thuộc nhánh live emitter cũ.
- `RunTimelineService.append`: cấp sequence bằng update có returning trên `ai_run`, redact payload, lưu `RunEvent`, phát sau commit.
- `RunTimelineService.listAfter`: đọc JSON payload có `sequence > afterSequence`; chỉ khôi phục event version 1, JSON hỏng/phiên bản khác bị bỏ qua.

## 7. Lỗi và status

| Tình huống | Source/HTTP |
|---|---|
| Token thiếu/sai | Spring Security chặn, thông thường 401 |
| `{id}` sai định dạng UUID | Spring MVC bind lỗi, 400 |
| Run không tồn tại hoặc không thuộc owner | `IllegalArgumentException`; service không có advice riêng bảo đảm 404 |
| `afterSequence < 0` | Ném `IllegalArgumentException`; chưa có mapping riêng trong module |
| Run terminal khi gọi cancel | Không update; vẫn trả 200 rỗng |
| Client ngắt kết nối/timeout | Emitter bị dọn; client có thể reconnect dùng `afterSequence` |
| SSE replay JSON lỗi khi phát | Emitter completeWithError; lỗi không đổi thành JSON response thông thường |

Module hiện không có `@RestControllerAdvice` riêng. Không mô tả `IllegalArgumentException` thành 400/404 đã được bảo đảm nếu chưa có test HTTP hoặc handler tương ứng.

## 8. Chuỗi sử dụng end-to-end

```text
POST /api/v1/ai/conversations/{conversationId}/messages
  body {"text":"Giải thích kết quả bài nộp"}
  → ConversationService lưu Message + Run(status=QUEUED)
  → trả {conversationId,runId,messageId}

GET /api/v1/ai/runs/{runId}
  → find run → verify conversation owner → RunResponse(status, times, error)

GET /api/v1/ai/runs/{runId}/events?afterSequence=0
  → find run → verify owner → history(sequence > cursor) + live timeline stream
  → client lưu SSE id cuối để reconnect

POST /api/v1/ai/runs/{runId}/cancel
  → find run → verify owner → atomic update nếu status còn active
  → HTTP 200 rỗng, bất kể update có thay đổi row hay không
```
