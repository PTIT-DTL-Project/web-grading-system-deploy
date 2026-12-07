# Tài liệu chi tiết — submission-service / WgsEventsProducer (Kafka event)

Nơi lưu: `docs/api/docs/submission-service/event-wgs-events-producer.md`

Mục đích: giải thích cơ chế publish sự kiện Kafka của submission-service — `WgsEventsProducer`, envelope `WgsEvent`, enum `WgsEventAction`, payload `GradeSubmissionPayload`. Viết bằng tiếng Việt.

---

## 1. Tổng quan

Toàn bộ sự kiện liên dịch vụ của hệ thống đi trên **một topic duy nhất** `wgs-events`, phân biệt hành động bằng trường `action`. Không bao giờ tạo topic mới (free tier Aiven giới hạn 5 topic — quyết định thiết kế ghi ngay trong javadoc của class).

```
SubmissionService.publishGradingIfNotStarted
        │
        ▼
WgsEventsProducer.publishGradeSubmission(payload)
        │  KafkaTemplate.send(topic, key = submissionId, WgsEvent{action=GRADE_SUBMISSION,...})
        ▼
topic wgs-events  ──►  executor-service consumer (tạo GradingJob, chạy chấm)
```

| Thành phần | Vai trò |
|-----------|---------|
| `WgsEventsProducer` | Bean Spring, bọc `KafkaTemplate<String, WgsEvent<?>>` |
| `WgsEvent<T>` | Envelope mọi message trên topic |
| `WgsEventAction` | Enum của submission-service để biểu diễn action khi producer tạo event; executor-service có enum cùng tên nhưng class riêng dùng khi consume |
| `GradeSubmissionPayload` | Dữ liệu chấm bài: `submissionId`, `assignmentId`, `studentId`, `planId`, `rustfsPath` |

Topic mặc định `wgs-events`, override bằng `wgs.events.topic`; source hiện bind trực tiếp field `topic` bằng `@Value("${wgs.events.topic:wgs-events}")`.

---

## 2. Chi tiết từng hàm

### 2.1 `WgsEventsProducer.publishGradeSubmission(GradeSubmissionPayload payload)`

1. `WgsEvent.of(WgsEventAction.GRADE_SUBMISSION, payload)` — dựng envelope: `action = GRADE_SUBMISSION`, `version = 1` (default builder), `timestamp = Instant.now()`, `payload` — **`traceId` để null** (Kafka listener của executor dùng tracing spring-micrometer, không cần truyền tay).
2. `kafkaTemplate.send(topic, payload.getSubmissionId().toString(), event)` — **key = submissionId**:
   - Cùng một bài nộp luôn vào cùng partition → thứ tự message theo bài nộp được bảo toàn.
   - Key giúp các event cùng submission vào cùng partition, nhưng không khử duplicate. `publishGradingIfNotStarted` chỉ skip khi status đã là `GRADING`/`DONE`/`FAILED`; nếu nhiều webhook đến khi status còn `PENDING`, có thể publish nhiều event.
3. Gọi `KafkaTemplate.send` trả về future nhưng method không lưu future, không chờ broker ack và không gắn callback. Sau khi lệnh `send` trả về bình thường, ghi log `Published GRADE_SUBMISSION...`; lỗi đồng bộ khi gọi `send` có thể thoát khỏi method trên luồng `@Async`, còn lỗi hoàn tất gửi bất đồng bộ không được xử lý ở đây. Không thể từ producer này khẳng định retry/reaper sẽ phát lại.

### 2.2 `WgsEvent<T>` — envelope (wire format)

```json
{
  "action": "GRADE_SUBMISSION",
  "version": 1,
  "timestamp": "2026-12-01T09:15:00Z",
  "traceId": null,
  "payload": {
    "submissionId": "…uuid…",
    "assignmentId": "…uuid…",
    "studentId": "…uuid…",
    "planId": null,
    "rustfsPath": "submissions/<submissionId>.zip"
  }
}
```

- Serialize bằng Jackson serializer mặc định của spring-kafka — **tên field plain, không annotation custom**: consumer đọc cùng envelope nên không cần schema registry.
- `version = 1` cho phép sau này thêm trường mà consumer cũ vẫn parse được.

### 2.3 `WgsEventAction.fromString(String)` — helper tĩnh phía submission-service

Trong source của submission-service, null → `UNKNOWN`; chuỗi khác được đưa vào `valueOf`, và `IllegalArgumentException` → `UNKNOWN`. Producer hiện chỉ gửi enum `GRADE_SUBMISSION`, không gọi helper này. Executor-service có enum `WgsEventAction` riêng: implementation consumer của executor xử lý null thành `GRADE_SUBMISSION` (tương thích message cũ), còn action lạ thành `UNKNOWN`; không nhập nhằng hai implementation cùng tên.

### 2.4 Thêm hành động mới

Quy ước ghi trong enum: **thêm `WgsEventAction` mới vào enum, không tạo topic mới**. Payload mới tạo record `XxxPayload` riêng trong package `event`.

---

## 3. Sơ đồ luồng GRADE_SUBMISSION end-to-end

```
RustFS webhook (ObjectCreated:Put, submissions/*.zip)
   ▼
SubmissionWebhookController.handleRustFsWebhook
   ▼ (@Async)
SubmissionService.handleUploadCompleteAsync → handleUploadComplete
   │  submission status PENDING → confirm; đã GRADING/DONE/FAILED → skip
   ▼
SubmissionService.publishGradingIfNotStarted
   ▼
WgsEventsProducer.publishGradeSubmission ──► KafkaTemplate.send(wgs-events, key=submissionId); method không chờ broker ack
   ▼
executor-service consumer (action GRADE_SUBMISSION)
   │  tạo GradingJob (FETCHING → BUILDING → RUNNING → DONE/FAILED)
   │  PUT /api/v1/internal/submissions/{id}/status (cập nhật GRADING/DONE/FAILED)
   ▼
FE sinh viên: GET /api/v1/submissions → status DONE → GET kết quả từ result-service
```

## 4. Bảng lỗi

| Hiện tượng | Nguyên nhân | Hành vi |
|-----------|-------------|---------|
| Lỗi gọi gửi Kafka | `KafkaTemplate.send` ném đồng bộ | Lỗi thoát `publishGradeSubmission`; việc xử lý tiếp thuộc `@Async` infrastructure, không có retry/error callback trong method này |
| Lỗi gửi Kafka bất đồng bộ | Future trả về bởi `send` hoàn tất lỗi | Producer không quan sát future nên source không đảm bảo log lỗi hoặc retry |
| Consumer nhận action lạ | Service khác publish action mới hơn | Executor enum map về `UNKNOWN`; consumer không tìm handler thì warn và return |
| Webhook trùng khi status vẫn PENDING/null | RustFS at-least-once trước khi executor cập nhật status | Có thể publish nhiều event; producer không lưu idempotency key riêng/outbox |
| Webhook tới sau khi status đã GRADING/DONE/FAILED | Pipeline đã chuyển trạng thái | `publishGradingIfNotStarted` bỏ qua theo status trước đó |

---

## 5. Walkthrough từng câu lệnh theo source

### 5.1 `WgsEventsProducer`

| Câu lệnh/annotation | Ý nghĩa thực thi |
|---|---|
| `@Component` | Đăng ký producer làm Spring bean. |
| `@RequiredArgsConstructor` | Lombok sinh constructor cho field `final kafkaTemplate`; field `topic` được Spring inject qua `@Value`. |
| `@Value("${wgs.events.topic:wgs-events}")` | Bind topic từ property, mặc định `wgs-events`; đây là field injection, không phải `@ConfigurationProperties`. |
| `publishGradeSubmission(payload)` | Nhận payload đã được `SubmissionService` build; method không validate payload/null fields riêng. |
| `WgsEvent.of(GRADE_SUBMISSION, payload)` | Dựng envelope; factory set action/payload, ghi timestamp hiện thời và để traceId null. |
| `kafkaTemplate.send(topic, payload.getSubmissionId().toString(), event)` | Gửi record với topic cấu hình, key là submission UUID string và value là event; trả về future không được giữ/chờ/callback trong source. `payload` hoặc submissionId null sẽ gây lỗi đồng bộ khi dereference. |
| `log.info(...)` | Ghi ID và topic sau khi lời gọi send trả về; log này không chứng minh broker đã ack thành công. |

### 5.2 `WgsEvent.of(action, payload)`

| Câu lệnh | Ý nghĩa |
|---|---|
| `WgsEvent.<T>builder()` | Khởi tạo builder có generic type khớp payload. |
| `.action(action).payload(payload)` | Gán discriminator và object payload. |
| `.timestamp(Instant.now().toString())` | Ghi thời gian UTC ISO-8601 dưới dạng string; builder default timestamp bị override bằng giá trị tạo tại đây. |
| `.build()` | Tạo envelope; `version` dùng `@Builder.Default = 1`, còn `traceId` không set nên null. |
| `@Data/@Builder/...` trên class | Lombok tạo bean accessors/builders/constructors; Jackson serialize field plain theo cấu hình Spring Kafka hiện tại. |

### 5.3 `WgsEventAction.fromString` và `GradeSubmissionPayload`

| Câu lệnh | Ý nghĩa |
|---|---|
| `if (action == null) return UNKNOWN` | Null action được quy về sentinel trong submission-service enum. |
| `return valueOf(action)` | Parse chính xác tên enum; không trim hoặc uppercase input. |
| `catch (IllegalArgumentException) { return UNKNOWN; }` | Action không khớp enum được chuyển sentinel, không ném ra caller. |
| Các field payload `UUID`/`String` | `submissionId`, `assignmentId`, `studentId`, `planId`, `rustfsPath` là dữ liệu được serialize; `@Data/@Builder` chỉ sinh accessor/builder, không validation/default. |

### 5.4 Ghi chú về consumer

Executor-service có `WgsEventsConsumer` và enum riêng. Consumer parse JSON, lấy action/payload, tra `handlers`; không có handler thì warn rồi return (offset được ack theo container behavior). Consumer của executor parse null action thành `GRADE_SUBMISSION` trong enum executor, khác với helper `fromString` của submission-service. Lỗi parse/handler được catch trong consumer và log thay vì rethrow, nên source hiện không yêu cầu redelivery từ exception đó.

*Tài liệu này là một phần của bộ API reference trong `docs/api/docs/`. Sửa producer/envelope/payload → cập nhật file này trong cùng task.*
