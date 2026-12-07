# OperationController và OperationService — hợp đồng theo dõi thao tác AI

Tài liệu đối chiếu với source hiện tại tại:

- `src-services/ai-assistant-service/src/main/java/vn/edu/ptit/web_grading_system/ai_assistant_service/controller/OperationController.java`
- `.../service/OperationService.java`
- `.../domain/operation/Operation.java`, `OperationStatus.java`
- `.../dto/response/OperationResponse.java`

`OperationController` cung cấp API đọc trạng thái một thao tác đã ghi trong bảng `ai_operation`. `OperationService` là nơi các luồng nghiệp vụ ghi nhận thao tác theo `idempotencyKey`; controller hiện không gọi service này mà đọc repository trực tiếp.

## 1. Luồng và quyền

| Method + path | Input | Output | Mục đích |
|---|---|---|---|
| `GET /api/v1/ai/operations/{id}` | `id`: UUID trong path | `OperationResponse` JSON, HTTP 200 | Đọc trạng thái, số lần thử và tham chiếu kết quả |

API cần người dùng đã xác thực theo SecurityConfig của dịch vụ. **Lưu ý quan trọng khi đọc source:** tham số `UserPrincipal principal` được inject vào `getOperation` nhưng hiện không được sử dụng; handler không kiểm tra quyền sở hữu operation theo task/cuộc hội thoại. Vì vậy không được hiểu đây là endpoint owner-scoped. Người vận hành cần xem đây là điểm cần quyết định/fix về phân quyền trước khi công bố dữ liệu operation cho người dùng cuối.

## 2. Kiểu dữ liệu lưu trữ và response

### 2.1 `OperationStatus`

Enum hiện có đúng 5 giá trị, phân biệt chữ hoa thường:

| Giá trị | Ý nghĩa trong dữ liệu |
|---|---|
| `PENDING` | Đã ghi nhận, chưa thực thi xong |
| `IN_PROGRESS` | Đang thực thi |
| `SUCCEEDED` | Thực thi thành công |
| `FAILED` | Thực thi thất bại |
| `RECONCILING` | Đang đối soát kết quả chưa xác định |

Không dùng các tên `RUNNING` hoặc `DONE` cho enum này. Chúng không phải giá trị của `OperationStatus` trong source hiện tại.

### 2.2 Bản đồ `Operation` (entity → cột → wire)

| Java field | Kiểu Java / JSON | Cột | Nullable | Ghi chú |
|---|---|---|---|---|
| `id` | `UUID` / chuỗi UUID | `id` | không | Sinh tự động khi insert |
| `taskId` | `UUID` / chuỗi UUID | `task_id` | có | Task liên quan, có thể null |
| `idempotencyKey` | `String` | `idempotency_key` | không | Duy nhất, tối đa 100 ký tự |
| `commandType` | `String` | `command_type` | không | Mã loại thao tác, tối đa 50 ký tự |
| `requestHash` | `String` | `request_hash` | có | Hash request, tối đa 64 ký tự; không trả trong `OperationResponse` |
| `payloadJson` | `String` ánh xạ JSONB | `payload_json` | không | JSON đầu vào nội bộ; không trả qua endpoint này |
| `status` | `OperationStatus` / chuỗi enum | `status` | không | Mặc định `PENDING`, lưu enum dạng tên |
| `resultRef` | `String` ánh xạ JSONB | `result_ref` | có | JSON tham chiếu kết quả; DTO hiện khai báo Java `String`, không phải `JsonNode` |
| `attempts` | `Integer` / số nguyên | `attempts` | không | Mặc định entity là 0; `recordOperation` hiện đặt 1 |
| `nextCheckAt` | `Instant` / ISO-8601 UTC | `next_check_at` | có | Thời điểm kiểm tra tiếp theo |
| `createdAt` | `Instant` / ISO-8601 UTC | `created_at` | có do timestamp DB | Hibernate gán khi tạo |
| `updatedAt` | `Instant` / ISO-8601 UTC | `updated_at` | có | Hibernate cập nhật khi thay đổi |

### 2.3 `OperationResponse`

Response là JSON object, không bọc bằng envelope `ApiResponse` trong controller này. Các field lấy theo thứ tự constructor của record:

```json
{
  "id": "b3a65e46-7c03-4a5a-8e54-0e02e72f7a10",
  "taskId": "9d32f27d-4aad-443d-9df0-1f8420f35c65",
  "idempotencyKey": "ai-create-assignment-2026-001",
  "commandType": "CREATE_ASSIGNMENT",
  "status": "SUCCEEDED",
  "resultRef": "{\"assignmentId\":\"16cebadb-2485-4494-be5b-7f6641887559\"}",
  "attempts": 1,
  "nextCheckAt": null,
  "createdAt": "2026-11-01T10:30:00Z",
  "updatedAt": "2026-11-01T10:30:05Z"
}
```

Trong ví dụ `resultRef` là **chuỗi JSON đã escape** vì DTO khai báo `String`. Không diễn giải field đó như object lồng nếu serializer/source chưa đổi kiểu. Các thuộc tính null có thể xuất hiện thành `null` trong JSON; không có `@JsonInclude` trên record này để cam kết loại bỏ chúng.

## 3. Hàm controller: `getOperation`

**Khai báo:** `getOperation(@AuthenticationPrincipal UserPrincipal principal, @PathVariable UUID id)`.

1. Spring chuyển `{id}` từ chuỗi path sang `UUID`. Chuỗi không đúng định dạng bị từ chối khi bind tham số trước khi vào thân hàm.
2. `operationRepository.findById(id)` truy vấn khóa chính `ai_operation.id`.
3. Nếu không thấy row, `orElseThrow` ném `IllegalArgumentException("Operation not found: " + id)`. `ai-assistant-service` hiện không có `@RestControllerAdvice` riêng để đổi exception này thành 404; không được ghi tài liệu là 404 đã được bảo đảm. Cần xác minh response runtime ở cấu hình triển khai nếu client phụ thuộc mã lỗi cụ thể.
4. Nếu tìm thấy, controller đọc lần lượt 10 field ở `OperationResponse`, không trả `payloadJson` hoặc `requestHash`.
5. `ResponseEntity.ok(...)` trả HTTP 200 cùng JSON object nêu ở §2.3.

**Request:**

```http
GET /api/v1/ai/operations/b3a65e46-7c03-4a5a-8e54-0e02e72f7a10
Authorization: Bearer <access-token>
Accept: application/json
```

Không có request body. Principal không được truyền xuống repository và hiện không tham gia lọc dữ liệu.

### 3.1 Chú giải handler theo từng câu lệnh

| Câu lệnh trong `OperationController` | Tác dụng |
|---|---|
| `@RestController` + `@RequestMapping("/api/v1/ai/operations")` | Đăng ký controller và prefix URL; method-level `@GetMapping("/{id}")` nối thành route GET đầy đủ. |
| `@RequiredArgsConstructor` + `private final OperationRepository operationRepository` | Lombok sinh constructor; Spring inject repository. Controller đọc entity trực tiếp, không gọi `OperationService`. |
| `@AuthenticationPrincipal UserPrincipal principal` | Spring cung cấp principal đã xác thực; biến này hiện không được đọc tiếp trong thân hàm, nên không tạo owner check. |
| `@PathVariable UUID id` | Spring chuyển đoạn `{id}` thành UUID trước khi chạy thân hàm; lỗi format xảy ra ở binding. |
| `Operation op = operationRepository.findById(id)` | Repository tìm theo khóa chính. Giá trị là `Optional<Operation>`, không phải entity nullable. |
| `.orElseThrow(() -> new IllegalArgumentException(...))` | Khi Optional rỗng, tạo và ném exception; không có nhánh fallback/404 tại handler. Supplier chỉ tạo exception khi row không tồn tại. |
| `new OperationResponse(op.getId(), ..., op.getUpdatedAt())` | Sao chép lần lượt 10 thuộc tính công khai từ entity vào DTO theo đúng thứ tự constructor; không đưa `payloadJson` hay `requestHash` vào response. `resultRef` giữ type `String`. |
| `ResponseEntity.ok(...)` | Bọc DTO với HTTP 200; serialization JSON do Spring thực hiện sau khi method return. |

## 4. Các hàm ghi operation trong `OperationService`

Các hàm sau không phải endpoint HTTP; chúng là API nội bộ trong tiến trình. Chúng được ghi ở đây để giải thích nguồn dữ liệu mà endpoint đọc.

### 4.1 `findByIdempotencyKey(String idempotencyKey)`

- Input: chuỗi khóa idempotency, ví dụ `ai-create-assignment-2026-001`.
- Output: `Optional<Operation>` — `Optional.empty()` nếu chưa có row, `Optional.of(entity)` nếu đã ghi.
- Transaction: chỉ đọc.
- Dùng repository `findByIdempotencyKey`; khóa này có unique constraint trong DB.

### 4.2 `recordOperation(UUID taskId, String idempotencyKey, String commandType, String payloadJson)`

1. Tìm operation theo `idempotencyKey`.
2. Nếu đã tồn tại, trả lại entity cũ ngay, không insert bản ghi thứ hai.
3. Nếu chưa tồn tại, tạo entity với `taskId`, `idempotencyKey`, `commandType`, `payloadJson`, `status=PENDING`, `attempts=1`.
4. Gọi repository `save` trong transaction ghi.

Ví dụ dữ liệu đầu vào:

```text
taskId        = 9d32f27d-4aad-443d-9df0-1f8420f35c65
idempotencyKey= ai-create-assignment-2026-001
commandType   = CREATE_ASSIGNMENT
payloadJson   = {"title":"Lab 01 - Book API","classId":"16cebadb-2485-4494-be5b-7f6641887559"}
```

`payloadJson` là chuỗi chứa JSON hợp lệ vì cột entity ánh xạ JSONB; caller chịu trách nhiệm tạo nội dung phù hợp. Unique index vẫn là lớp bảo vệ cuối khi hai request đồng thời cùng khóa.

### 4.3 `markSuccess(String idempotencyKey, String resultRefJson)`

- Tìm operation theo khóa; nếu không có thì hiện tại im lặng không làm gì.
- Nếu có: đặt `status=SUCCEEDED`, gán `resultRef=resultRefJson`, cập nhật `updatedAt=Instant.now()` rồi `save`.
- `resultRefJson` phải là chuỗi JSON mà caller muốn lưu, ví dụ `{"assignmentId":"16cebadb-2485-4494-be5b-7f6641887559"}`.
- Không tăng `attempts` trong hàm này.

### 4.4 `markFailure(String idempotencyKey, String errorMessage)`

- Tìm operation theo khóa; không có thì im lặng không làm gì.
- Nếu có: đặt `status=FAILED`, cập nhật thời gian và `save`.
- **`errorMessage` hiện không được gán vào entity hoặc lưu ở DB.** Vì vậy endpoint không trả thông báo lỗi từ tham số này. Đây là hành vi source hiện tại, không nên suy ra có trường `errorMessage` trong `OperationResponse`.

### 4.5 Walkthrough câu lệnh trong `OperationService`

| Hàm / câu lệnh | Tác dụng |
|---|---|
| `@Transactional(readOnly = true)` trên `findByIdempotencyKey` | Mở transaction chỉ đọc; method trả thẳng `Optional` từ repository, không unwrap hay đổi lỗi. |
| `Optional<Operation> existing = ...findByIdempotencyKey(idempotencyKey)` | Tra khóa idempotency trước khi tạo entity để các lần gọi lặp tuần tự tái sử dụng row hiện có. |
| `if (existing.isPresent()) return existing.get()` | Nhánh đã có row: trả đúng entity cũ, không cập nhật `taskId`, payload, status hoặc attempts. |
| `Operation.builder()...build()` | Chỉ chạy khi chưa tìm thấy row; gán 6 field: task, key, command, payload, `PENDING`, attempts `1`; field khác dùng mặc định entity/DB. |
| `return operationRepository.save(op)` | Gửi entity mới tới repository và trả entity được lưu (bao gồm giá trị ID/timestamp do persistence sinh nếu có). Unique constraint vẫn có thể phát hiện race giữa hai transaction; hàm không tự bắt lỗi đó. |
| `findByIdempotencyKey(...).ifPresent(op -> {...})` trong `markSuccess` | Chỉ vào lambda khi tìm thấy operation; không có `else`, nên key thiếu thì method kết thúc im lặng. |
| `op.setStatus(SUCCEEDED)` | Chuyển trạng thái entity sang thành công. |
| `op.setResultRef(resultRefJson)` | Gán chuỗi tham chiếu kết quả; không parse chuỗi JSON trong hàm này. |
| `op.setUpdatedAt(Instant.now())` | Ghi timestamp hiện tại theo đồng hồ JVM. |
| `operationRepository.save(op)` | Persist thay đổi trong transaction; không tăng attempts. |
| Trong `markFailure`, `setStatus(FAILED)` → `setUpdatedAt(now)` → `save(op)` | Chuyển trạng thái, cập nhật thời gian rồi lưu theo thứ tự đó. Tham số `errorMessage` không được đọc, vì vậy không có message lỗi nào được persist. |

## 5. Mã lỗi và giới hạn hợp đồng

| Tình huống | Hành vi nhìn từ source |
|---|---|
| JWT thiếu/hết hạn | Bị Spring Security chặn trước controller, thông thường 401 |
| Định dạng `{id}` không phải UUID | Lỗi chuyển đổi path của Spring MVC, 400 |
| UUID hợp lệ nhưng không có row | Ném `IllegalArgumentException`; chưa có advice cục bộ map thành 404 |
| Người dùng đã xác thực hỏi ID của người khác | Handler hiện không kiểm tra owner; response tùy việc row có tồn tại. Đây là giới hạn phân quyền cần xử lý riêng |
| Operation tồn tại | 200 + `OperationResponse` |

Tài liệu ghi nhận hành vi hiện có, không xác nhận rằng endpoint đã đáp ứng yêu cầu phân quyền theo chủ sở hữu.

## 6. Sơ đồ dữ liệu end-to-end

```text
luồng nghiệp vụ AI
  └─ OperationService.recordOperation(taskId, idempotencyKey, commandType, payloadJson)
       ├─ lookup ai_operation bằng idempotency_key
       ├─ nếu đã có: trả entity hiện hữu
       └─ nếu chưa có: insert status=PENDING, attempts=1, payload_json=<JSON>
             ├─ thành công → markSuccess(key, resultRefJson)
             │    └─ status=SUCCEEDED, result_ref=<JSONB>, updated_at=now
             └─ thất bại → markFailure(key, errorMessage)
                  └─ status=FAILED (errorMessage hiện không được lưu)

client đã đăng nhập
  └─ GET /api/v1/ai/operations/{id}
       └─ OperationController.getOperation
            ├─ findById(id)
            ├─ map các field công khai sang OperationResponse
            └─ HTTP 200 JSON (không envelope)
```
