# PendingActionController và WriteApprovalService — duyệt thao tác ghi của AI

Tài liệu đối chiếu source:

- `src-services/ai-assistant-service/src/main/java/vn/edu/ptit/web_grading_system/ai_assistant_service/controller/PendingActionController.java`
- `.../service/WriteApprovalService.java`, `OrderedWritePlanService.java`
- `.../domain/task/PendingAction.java`, `.../repository/PendingActionRepository.java`
- `.../tools/ToolResult.java`

Pending action là bản ghi chờ người dùng xác nhận trước khi AI gọi một tool có tác động ghi dữ liệu nghiệp vụ. Bản ghi lưu tên tool, JSON arguments, trạng thái, hạn hiệu lực và kết quả. API không nhận body cho các endpoint confirm/reject: ID nằm trong path, danh tính lấy từ `UserPrincipal`.

## 1. Endpoint và định dạng chung

Base path: `/api/v1/ai/pending-actions`. Tất cả response là JSON trực tiếp, không bọc `ApiResponse`.

| Method + path | Kết quả |
|---|---|
| `GET /conversation/{conversationId}` | Mảng các pending action của conversation |
| `GET /{id}` | Một pending action |
| `POST /{id}/confirm` | Thực thi tool đã được duyệt, trả trạng thái và `ToolResult` |
| `POST /{id}/reject` | Đánh dấu từ chối, trả trạng thái action |

Các endpoint cần JWT hợp lệ. Chủ sở hữu được xác định gián tiếp: `PendingAction.runId` → `Run.conversationId` → `Conversation.ownerId`. Không có `@PreAuthorize` ở controller; vai trò được kiểm tra lúc tạo đề xuất (`propose`) và thực thi xác nhận (`confirm`).

## 2. Mô hình dữ liệu

### 2.1 `PendingAction` trong DB

| Field | Kiểu wire/lưu | Có thể null? | Vai trò |
|---|---|---|---|
| `id` | UUID, JSON string | không sau insert | Khóa bản ghi |
| `taskId` | UUID, JSON string | có | ID kế hoạch ghi tuần tự nếu có |
| `runId` | UUID, JSON string | nullable theo entity | Run tạo ra đề xuất |
| `type` | chuỗi, hiện `CONFIRM` khi `propose` tạo | không | Loại action |
| `questionJson` | JSONB lưu bằng String | có theo entity | JSON arguments gửi cho tool |
| `optionsJson` | JSONB lưu bằng String | có theo entity | JSON metadata; hiện có `toolName` |
| `resultJson` | JSONB lưu bằng String | có | JSON của `ToolResult` sau confirm |
| `status` | chuỗi | không | Bắt đầu `PENDING`; các nhánh dùng `EXECUTING`, `COMPLETED`, `UNKNOWN`, `FAILED`, `REJECTED`, `SUPERSEDED` |
| `expiresAt` | `Instant`, chuỗi ISO-8601 UTC | có theo entity | `propose` đặt hạn hiện tại + 30 phút |
| `createdAt` | `Instant`, chuỗi ISO-8601 UTC | sinh tự động | Thời điểm tạo |

Các trạng thái trên là chuỗi, không phải enum Java trong entity. Chỉ repository method `findPendingByConversationId` lọc `status='PENDING'`, sắp theo `createdAt DESC`.

### 2.2 `questionJson`, `optionsJson`, `resultJson`

Ví dụ một action được tạo cho tool `createAssignment`:

```json
{
  "questionJson": {
    "title": "Lab 01 - Book API",
    "classId": "16cebadb-2485-4494-be5b-7f6641887559",
    "purpose": "GRADED"
  },
  "optionsJson": {
    "toolName": "createAssignment"
  },
  "status": "PENDING",
  "expiresAt": "2026-11-01T11:00:00Z"
}
```

`questionJson` phải khớp schema arguments của tool cụ thể. Trường ví dụ ở trên minh họa cấu trúc, không thay thế schema do tool/course-service validate. `view()` parse hai JSONB field thành JSON node/object trong response; không trả nguyên chuỗi đã escape.

## 3. Response shape chính xác

### GET list/detail và POST reject

`WriteApprovalService.view()` tạo `LinkedHashMap` với các khóa theo thứ tự:

```json
{
  "pendingActionId": "b3a65e46-7c03-4a5a-8e54-0e02e72f7a10",
  "status": "PENDING",
  "toolName": "createAssignment",
  "arguments": {
    "title": "Lab 01 - Book API",
    "classId": "16cebadb-2485-4494-be5b-7f6641887559",
    "purpose": "GRADED"
  },
  "expiresAt": "2026-11-01T11:00:00Z"
}
```

Nếu `resultJson != null`, thêm trường `result` chứa JSON đã parse. `GET list` trả array của shape này. `GET detail` trả một object. `POST reject` cũng trả shape này sau khi `status` được đổi thành `REJECTED`.

### POST confirm

`confirm()` trả map ngoài với ba trường `pendingActionId`, `status`, `result`. `result` là `ToolResult`:

```json
{
  "pendingActionId": "b3a65e46-7c03-4a5a-8e54-0e02e72f7a10",
  "status": "COMPLETED",
  "result": {
    "success": true,
    "code": "OK",
    "retryable": false,
    "message": null,
    "data": {
      "assignmentId": "16cebadb-2485-4494-be5b-7f6641887559"
    },
    "correlationId": null
  }
}
```

Tên field của `ToolResult` là `success` (boolean), `code` (string), `retryable` (boolean), `message` (string/null), `data` (object tùy tool), `correlationId` (string/null). Jackson có thể serialize các field null thành `null`; lớp DTO không khai báo bỏ null.

## 4. Giải thích từng handler

### 4.1 `list(principal, conversationId)`

`GET /conversation/{conversationId}`. Controller chuyển `UUID conversationId` và principal cho `service.list`. Service:

1. Tìm conversation bằng cặp `(id, principal.userId())`; không thấy thì ném `IllegalArgumentException("Không tìm thấy cuộc trò chuyện")`.
2. Gọi `findPendingByConversationId(conversationId)`. Query lấy các hàng status `PENDING`, mới nhất trước.
3. Ánh xạ từng entity qua `view()`. Kết quả array có thể rỗng.

Lưu ý: `list` không lọc `expiresAt` trong query hoặc stream. Action quá hạn nhưng còn status `PENDING` vẫn có thể xuất hiện trong danh sách; `confirm` sẽ từ chối action hết hạn.

### 4.2 `get(principal, id)`

`GET /{id}`. Service `owned()` tìm action theo ID, lấy run từ `action.runId`, sau đó kiểm tra conversation thuộc `principal.userId()`. Nếu không tìm thấy action hoặc conversation không thuộc user, service ném `IllegalArgumentException("Không tìm thấy yêu cầu")`. Khi hợp lệ, `view()` parse JSON metadata và trả detail như §3.

### 4.3 `confirm(principal, id)`

`POST /{id}/confirm`, không có body. Quy trình gồm ba pha để không giữ transaction DB trong lúc gọi tool/network:

1. **Giữ bản ghi trong transaction mới:** dùng `TransactionTemplate` với `PROPAGATION_REQUIRES_NEW`; `lockedOwned()` đọc row với pessimistic write lock và kiểm tra owner. Chỉ chấp nhận `status=PENDING` và chưa hết hạn. Đọc `toolName` từ `optionsJson`, tìm tool đã đăng ký, kiểm tra tool có `effectType=DOMAIN_WRITE` và principal có một role trong `requiredRoles`.
2. **Đánh dấu và thực thi ngoài transaction:** đặt status `EXECUTING`; tạo `AgentContext` từ principal, run, conversation, roles và gateway secret. Đọc arguments JSON từ `questionJson`, gọi `tool.execute(arguments, context)`. Riêng tool `createAssignment`, service chép object arguments rồi thêm `idempotencyKey="ai-" + pendingActionId` trước khi gọi. Exception khi gọi tool được đổi thành `ToolResult.error("UNKNOWN_OUTCOME", ...)`, vì không thể khẳng định thao tác phía xa chưa commit.
3. **Ghi kết quả trong transaction:** kết quả thành công → status `COMPLETED`; lỗi code `UNKNOWN_OUTCOME` → `UNKNOWN`; lỗi khác → `FAILED`. Serialize `ToolResult` vào `resultJson`. Nếu thành công, `taskId != null` và ordered plan đang được cấu hình, gọi `orderedPlans.advance(taskId, toolName, result.data)`.
4. Trả `{pendingActionId, status, result}`.

`confirm` không trả mã HTTP đặc biệt cho kết quả nghiệp vụ thất bại; controller luôn bọc giá trị service bằng `ResponseEntity.ok(...)` nếu không có exception. Vì vậy `FAILED`/`UNKNOWN` có thể vẫn là HTTP 200 với `result.success=false`.

### 4.4 `reject(principal, id)`

`POST /{id}/reject`, không body. Trong transaction mới, `lockedOwned()` khóa row và xác thực owner. Chỉ `PENDING` được từ chối; trạng thái khác ném `IllegalStateException`. Nếu hợp lệ, đổi status thành `REJECTED`, sau đó trả `view(action)`. Reject không gọi tool và không tạo kết quả mới.

## 5. Các hàm hỗ trợ của `WriteApprovalService`

### 5.1 `propose(tool, args, context)` — tạo action chờ duyệt

Được agent gọi nội bộ, không phải endpoint public. Chạy `REQUIRES_NEW`.

1. `runId` hoặc `userId` null → `ToolResult` lỗi `APPROVAL_CONTEXT_MISSING`.
2. Tool không phải `DOMAIN_WRITE`, roles thiếu hoặc không giao với `requiredRoles` → `FORBIDDEN`.
3. Nếu có ordered write plan nhưng `tool.name` khác `currentTool()` → `PLAN_OUT_OF_ORDER`.
4. Với `DomainApiTool`, validate arguments; lỗi được trả thẳng làm `ToolResult`.
5. Lấy action đang `PENDING` của conversation, chỉ giữ action còn hạn. Nếu action cùng run (hoặc `runId` null) vẫn chờ, trả `PENDING_ACTION_EXISTS`. Action từ run khác bị đánh dấu `SUPERSEDED` trước khi tạo mới.
6. Serialize `args` vào `questionJson`, `{"toolName":"<tool-name>"}` vào `optionsJson`; tạo row `type=CONFIRM`, `status=PENDING`, `expiresAt=now+30 phút`, `runId=context.runId`, `taskId` theo active plan nếu có.
7. Trả ToolResult thành công có `data` gồm `status=AWAITING_CONFIRMATION`, `pendingActionId`, `toolName`, `arguments`.

Ví dụ kết quả data do agent nhận:

```json
{
  "status": "AWAITING_CONFIRMATION",
  "pendingActionId": "b3a65e46-7c03-4a5a-8e54-0e02e72f7a10",
  "toolName": "createAssignment",
  "arguments": {"title": "Lab 01 - Book API", "classId": "16cebadb-2485-4494-be5b-7f6641887559"}
}
```

### 5.2 `pendingForChat(context)`

Xác nhận conversation thuộc user; tìm action PENDING khác run hiện tại và chưa hết hạn. Nếu tìm thấy, parse `toolName` từ `optionsJson`, parse arguments từ `questionJson`, lấy mô tả tool từ danh sách `AgentTool`, rồi tạo record `ChatPendingAction(id, originRunId, taskId, toolName, description, arguments)`. Nếu không có thì `Optional.empty()`. JSON hỏng thì ném `IllegalStateException`, không âm thầm bỏ action.

### 5.3 `confirmFromChat` / `rejectFromChat`

Tìm action qua `pendingForChat`, bắt buộc ID yêu cầu khớp action đang chờ của cuộc hội thoại. Sau đó dựng `UserPrincipal` từ `AgentContext` và chuyển sang `confirm`/`reject`. Không nhận ID rồi thực thi mù nếu action không phải action hiện hành trong chat.

### 5.4 `activeWritePlan`, `startWritePlan`, `supersedeWritePlan`

Đây là adapter tùy chọn tới `OrderedWritePlanService`:

- `activeWritePlan`: trả plan đang hoạt động hoặc `Optional.empty()` nếu bean không được inject.
- `startWritePlan`: khởi tạo plan từ request và danh sách writer tools; nếu service không có thì empty.
- `supersedeWritePlan`: đánh dấu kế hoạch cũ bị thay thế; no-op nếu không có bean.

Injection được đánh dấu `@Autowired(required=false)`, nên các nhánh không có ordered plan là hành vi được hỗ trợ.

### 5.5 `owned`, `lockedOwned`, `view`, `principal`

- `owned`: đọc action không khóa, lần theo run → conversation và xác nhận owner.
- `lockedOwned`: cùng logic owner nhưng lấy action bằng `findLockedById` để bảo vệ chuyển trạng thái đồng thời.
- `view`: tạo response map, parse JSON từ `optionsJson`, `questionJson`, và nếu có `resultJson`. JSON lỗi → `IllegalStateException("Yêu cầu duyệt không hợp lệ")`.
- `principal(context)`: chuyển user ID/email/roles từ `AgentContext` thành `UserPrincipal` với `SimpleGrantedAuthority` cho các lời gọi từ chat.
- `Reservation`: record nội bộ giữ tool, arguments, roles, conversation ID, run ID giữa pha transaction và pha gọi tool.

## 6. Hành vi lỗi đúng theo source hiện tại

| Lỗi/nhánh | Lớp trả/ném | Ghi chú HTTP |
|---|---|---|
| Chưa đăng nhập | Spring Security | Bị chặn trước controller |
| UUID path sai định dạng | Spring MVC binding | 400 |
| Không tìm thấy/không thuộc owner | `IllegalArgumentException` | `ai-assistant-service` không có advice riêng map lỗi này thành 404; không cam kết 404 |
| Trạng thái không còn PENDING / hết hạn | `IllegalStateException` | Không được đổi thành 400 trong tài liệu khi chưa có exception mapping |
| Thiếu role khi xác nhận | `SecurityException` | Tool không chạy; mapping mặc định phụ thuộc servlet error handling |
| Tool ném lỗi khi confirm | Chuyển thành `ToolResult UNKNOWN_OUTCOME` | Thường HTTP 200; phải xem `status` và `result.success`, không chỉ HTTP code |
| Tool trả lỗi nghiệp vụ | `FAILED` + `ToolResult` | Thường HTTP 200 |
| `resultJson` serialize lỗi | `IllegalStateException` trong pha ghi cuối | Response lỗi; thao tác xa có thể đã xảy ra, cần đối soát |

Không có `@ControllerAdvice` trong module hiện tại, nên các exception không được tài liệu hóa như `400/404/502` đã xử lý chuẩn hóa. Đây là ranh giới giữa “kết quả nghiệp vụ trong body” và “exception của framework”.

## 7. Quy trình end-to-end

```text
AgentRuntime
  └─ AgentTool có EffectType.DOMAIN_WRITE
       └─ WriteApprovalService.propose(tool, args, AgentContext)
            ├─ kiểm tra role, thứ tự plan, JSON arguments, action chờ cũ
            ├─ INSERT ai_pending_action:
            │    run_id, task_id, type=CONFIRM,
            │    question_json=<tool arguments>, options_json={toolName},
            │    status=PENDING, expires_at=now+30m
            └─ ToolResult.data.status=AWAITING_CONFIRMATION

Client (đã đăng nhập)
  ├─ GET /conversation/{conversationId}
  │    └─ verify conversation owner → array view(PENDING)
  ├─ GET /{pendingActionId}
  │    └─ verify owner theo run → conversation → owner → object view
  ├─ POST /{pendingActionId}/confirm
  │    ├─ lock row + verify owner/status/expiry/tool role
  │    ├─ status=EXECUTING; commit reservation
  │    ├─ gọi tool với arguments + idempotencyKey nếu createAssignment
  │    ├─ status=COMPLETED | FAILED | UNKNOWN; lưu ToolResult JSON
  │    └─ HTTP 200 {pendingActionId,status,result}
  └─ POST /{pendingActionId}/reject
       └─ lock + verify owner + status=PENDING → REJECTED → object view
```
