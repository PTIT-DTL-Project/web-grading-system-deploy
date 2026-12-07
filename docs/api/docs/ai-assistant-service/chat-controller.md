# ChatController và ConversationService — hội thoại AI

Source đối chiếu:

- `src-services/ai-assistant-service/src/main/java/vn/edu/ptit/web_grading_system/ai_assistant_service/controller/ChatController.java`
- `.../service/ConversationService.java`
- Request: `dto/request/CreateConversationRequest.java`, `SendMessageRequest.java`, `UpdateConversationTitleRequest.java`
- Response: `dto/response/ConversationResponse.java`, `MessageResponse.java`, `SendMessageResponse.java`

Controller khai báo base path `/api/v1/ai/conversations`. JSON trả trực tiếp theo DTO hoặc `Page`, **không có envelope** `{status,message,data,error}` ở service này.

## 1. Danh sách endpoint

| Method + path | Body | Kết quả |
|---|---|---|
| `POST /api/v1/ai/conversations` | `CreateConversationRequest`, optional | 201 + `ConversationResponse` |
| `GET /api/v1/ai/conversations?page=0&size=20` | — | 200 + `Page<ConversationResponse>` của user hiện tại |
| `GET /api/v1/ai/conversations/{id}` | — | 200 + một conversation |
| `PUT /api/v1/ai/conversations/{id}` | `UpdateConversationTitleRequest` | 200 + conversation sau sửa |
| `DELETE /api/v1/ai/conversations/{id}` | — | 204, không body |
| `POST /api/v1/ai/conversations/{id}/messages` | `SendMessageRequest` | 202 + IDs của message/run |
| `GET /api/v1/ai/conversations/{id}/messages?page=0&size=50` | — | 200 + `Page<MessageResponse>` |

Mọi handler lấy `UserPrincipal` từ Spring Security. Với endpoint có conversation ID, service truy vấn theo cả `(conversationId, principal.userId())`, không chỉ theo ID.

## 2. DTO và định dạng từng trường

### 2.1 Request

**`CreateConversationRequest`** là class có field `title: String`, body optional, không gắn `@Valid` hoặc constraint trong source hiện tại. `null`, chuỗi rỗng hoặc chỉ có whitespace được lưu thành `null`; giá trị có nội dung được `trim()`.

```json
{"title":"  Hỏi về bài tập  "}
```

Kết quả title lưu là `"Hỏi về bài tập"`. Có thể tạo hội thoại với body `{"title":null}` hoặc không gửi body.

**`UpdateConversationTitleRequest`** là record:

| JSON field | Kiểu | Bắt buộc | Quy tắc |
|---|---|---|---|
| `title` | string | Có | `@NotBlank`, `@Size(max=255)`; service trim hai đầu |

**`SendMessageRequest`** là class:

| JSON field | Kiểu | Bắt buộc | Quy tắc/hiệu lực |
|---|---|---|---|
| `text` | string | Có | `@NotBlank`; được lưu vào `Message.content` |
| `clientMessageId` | string/null | Không | Mã idempotency do FE cấp trong phạm vi conversation; nếu đã có message cùng mã thì trả lại IDs cũ |
| `expectedTaskVersion` | integer/null | Không | Có trong DTO nhưng `ConversationService.sendMessage` hiện không đọc; không có tác dụng kiểm tra phiên bản ở source hiện tại |

Ví dụ hợp lệ:

```json
{
  "text": "Tạo bài tập CRUD quản lý sách, có bước POST và GET.",
  "clientMessageId": "fe-msg-000042",
  "expectedTaskVersion": 1
}
```

### 2.2 Response

**`ConversationResponse`**: `id` (UUID), `ownerId` (UUID), `title` (string/null), `activeTaskId` (UUID/null), `createdAt` và `updatedAt` (`Instant`, ISO-8601 UTC).

**`SendMessageResponse`**: `conversationId`, `runId`, `messageId` — đều UUID được serialize thành chuỗi.

**`MessageResponse`**: `id`, `conversationId`, `runId` (UUID); `role`, `content`, `toolCallId`, `toolName`, `toolArguments`, `toolResult`, `clientMessageId` (string/null); `sequenceNo` (integer); `createdAt` (`Instant`). Field tool có thể null đối với message `user`; trường `toolArguments`/`toolResult` là String trong record, không tự mặc định là object JSON lồng.

Ví dụ message user:

```json
{
  "id": "19d0c1e2-1234-5678-9abc-def012345678",
  "conversationId": "a1b2c3d4-1234-5678-9abc-def012345678",
  "runId": "e5f6a7b8-1234-5678-9abc-def012345678",
  "role": "user",
  "content": "Tạo bài tập CRUD quản lý sách.",
  "toolCallId": null,
  "toolName": null,
  "toolArguments": null,
  "toolResult": null,
  "clientMessageId": "fe-msg-000042",
  "sequenceNo": 1,
  "createdAt": "2026-11-01T10:30:05Z"
}
```

## 3. Giải thích từng handler và service

### 3.1 `createConversation(principal, request)`

`POST /api/v1/ai/conversations`, `request` có thể null.

1. Chọn title: chỉ giữ khi request khác null, title khác null và không blank.
2. Trim title; title không hợp lệ/không được gửi thì entity lưu `null`.
3. Tạo `Conversation` với `ownerId=principal.userId()` và title đã chuẩn hóa; repository `save` sinh ID/timestamp.
4. `mapToResponse` chiếu đúng 6 field thành `ConversationResponse`; trả 201.

### 3.2 `listConversations(principal, pageable)`

`GET /?page=0&size=20`.

1. Controller mặc định `page=0`, `size=20` rồi tạo `PageRequest.of(page,size)`.
2. Service gọi `findByOwnerIdOrderByUpdatedAtDesc(principal.userId(), pageable)` — chỉ lấy hội thoại của caller, mới cập nhật trước.
3. Mỗi entity được ánh xạ qua `mapToResponse`; trả `Page` trực tiếp.

Ví dụ `Page` rút gọn (metadata thực tế còn các thuộc tính `pageable`/`sort` do Spring Data serialize):

```json
{
  "content": [{
    "id": "a1b2c3d4-1234-5678-9abc-def012345678",
    "ownerId": "e4ab4157-8970-4169-90fb-b88d788a124c",
    "title": "Hỏi về bài tập",
    "activeTaskId": null,
    "createdAt": "2026-11-01T10:30:00Z",
    "updatedAt": "2026-11-01T10:30:00Z"
  }],
  "number": 0,
  "size": 20,
  "totalElements": 1,
  "totalPages": 1,
  "first": true,
  "last": true,
  "empty": false
}
```

### 3.3 `getConversation(principal, id)`

1. `id` được Spring parse thành UUID.
2. Repository tìm bằng `findByIdAndOwnerId(id, principal.userId())`.
3. Thiếu ID hoặc ID của người khác đều đi cùng nhánh `IllegalArgumentException("Conversation not found")`.
4. Có entity thì map thành response và trả 200.

### 3.4 `updateConversationTitle(principal, id, request)`

1. `@Valid` kiểm tra title không blank và tối đa 255 ký tự.
2. Service tìm conversation theo ID + owner; không khớp thì ném `IllegalArgumentException`.
3. Gọi `title.trim()`, đặt lên entity, save rồi map thành `ConversationResponse`.
4. Trả 200. Đây là PUT chỉ cập nhật title, không thay `ownerId`, task hoặc messages.

### 3.5 `deleteConversation(principal, id)`

Service tìm conversation theo ID + owner. Nếu tìm thấy gọi `conversationRepository.delete(conv)`; controller trả 204 không body. Source dùng repository delete, không tự đặt `deletedAt` trong handler/service này. Hành vi cascade của message/run phụ thuộc mapping entity/DB, không suy diễn từ API doc.

### 3.6 `sendMessage(principal, id, request)`

`POST /{id}/messages`.

1. Bean Validation từ `@Valid` yêu cầu `text` không blank.
2. Tìm conversation bằng ID và `principal.userId()`, nếu sai owner thì dừng.
3. Nếu `clientMessageId` có nội dung, tìm message theo `(conversationId, clientMessageId)`. Có rồi thì trả `SendMessageResponse` chứa `conversationId`, `msg.runId`, `msg.id`, không insert bản ghi mới và không chạy agent lần nữa.
4. Nếu là message mới: `sequenceNo = findMaxSequenceNo(conversationId) + 1`. Nếu sequence đầu tiên và title null, bật cờ `needsTitle`.
5. Tạo `Run`: `conversationId`, email caller, danh sách role đã xác thực chỉ giữ `ROLE_STUDENT`/`ROLE_LECTURER` (distinct, sort, nối bằng dấu phẩy), `status=QUEUED`, `version=1`.
6. Tạo message với `role="user"`, `content=request.text`, `runId` vừa tạo, client ID và sequence number; save cả run lẫn message trong transaction.
7. Đăng ký worker sau khi transaction commit: `runWorker.processRunAsync(runId)`. Nếu đây là message đầu và title chưa có, gọi `titleWorker.generateAsync(conversationId, firstQuestion)` sau commit.
8. Trả 202 với `SendMessageResponse`. 202 có nghĩa yêu cầu đã được nhận; không khẳng định LLM/run đã hoàn tất.

Ví dụ request đầy đủ:

```http
POST /api/v1/ai/conversations/a1b2c3d4-1234-5678-9abc-def012345678/messages
Authorization: Bearer <access-token>
Content-Type: application/json

{"text":"Tạo bài tập CRUD quản lý sách.","clientMessageId":"fe-msg-000042","expectedTaskVersion":1}
```

Response:

```json
{
  "conversationId": "a1b2c3d4-1234-5678-9abc-def012345678",
  "runId": "e5f6a7b8-1234-5678-9abc-def012345678",
  "messageId": "19d0c1e2-1234-5678-9abc-def012345678"
}
```

`expectedTaskVersion` trong ví dụ chỉ minh họa DTO field; source chưa dùng nó. FE retry phải gửi lại đúng `clientMessageId` trong cùng conversation để tránh tạo message/run trùng.

### 3.7 `getMessages(principal, id, pageable)`

1. Controller mặc định `page=0`, `size=50`.
2. Service xác nhận conversation thuộc caller bằng `findByIdAndOwnerId`.
3. Truy vấn `findByConversationIdOrderBySequenceNoAsc(id,pageable)`, map từng row qua `mapMessageToResponse`.
4. Trả `Page<MessageResponse>` trực tiếp, theo thứ tự sequence tăng dần.

### 3.8 Hai mapper private

- `mapToResponse(Conversation c)`: `id`, `ownerId`, `title`, `activeTaskId`, `createdAt`, `updatedAt`. Không đọc message hoặc run.
- `mapMessageToResponse(Message m)`: chép lần lượt `id`, `conversationId`, `runId`, `role`, `content`, `toolCallId`, `toolName`, `toolArguments`, `toolResult`, `clientMessageId`, `sequenceNo`, `createdAt`; không parse chuỗi arguments/result thành JSON node.

## 4. Luồng client đầy đủ

```text
1. POST /api/v1/ai/conversations
   body {"title":"Hỏi về bài tập"} (hoặc body rỗng)
   → 201 ConversationResponse, FE lưu id

2. POST /api/v1/ai/conversations/{id}/messages
   body {"text":"...", "clientMessageId":"fe-msg-000042"}
   → transaction lưu Message + Run(QUEUED)
   → sau commit worker được chạy
   → 202 {conversationId,runId,messageId}

3. GET /api/v1/ai/runs/{runId} hoặc GET /api/v1/ai/runs/{runId}/events
   → theo dõi status / SSE timeline (xem run-controller.md)

4. GET /api/v1/ai/conversations/{id}/messages?page=0&size=50
   → đọc hội thoại và câu trả lời theo sequenceNo

5. PUT /api/v1/ai/conversations/{id}
   body {"title":"Bài tập CRUD sách"}
   → đổi tiêu đề; DELETE cùng path xóa conversation, trả 204
```

## 5. Lỗi và status

| Tình huống | Source/HTTP |
|---|---|
| Thiếu token hoặc token sai | Spring Security chặn, thường 401 |
| `text` blank hoặc title cập nhật blank/quá 255 | `@Valid`/Bean Validation, request lỗi 400 |
| UUID sai định dạng | Spring MVC không bind được, 400 |
| Conversation thiếu hoặc không thuộc caller | Service ném `IllegalArgumentException("Conversation not found")`; module không có `@RestControllerAdvice` riêng map thành 404, nên không cam kết 404 |
| `page < 0`, `size <= 0` | `PageRequest.of` ném `IllegalArgumentException`; chưa có validate/map riêng trong controller |
| Message đã nhận với cùng client ID | Không phải lỗi; trả lại run/message IDs trước đó |
| Gửi message mới | 202 Accepted; worker xử lý sau transaction commit |
| Xóa thành công | 204 No Content |
