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
| `WgsEventAction` | Enum phân biệt hành động: hiện có `GRADE_SUBMISSION`, `UNKNOWN` (fallback khi deserialize hành động lạ) |
| `GradeSubmissionPayload` | Dữ liệu chấm bài: `submissionId`, `assignmentId`, `studentId`, `planId`, `rustfsPath` |

Topic mặc định `wgs-events`, override bằng `wgs.events.topic` (`@Value` duy nhất ở đây vì là cấu hình framework-level của spring-kafka; mọi cấu hình nghiệp vụ khác dùng `@ConfigurationProperties`).

---

## 2. Chi tiết từng hàm

### 2.1 `WgsEventsProducer.publishGradeSubmission(GradeSubmissionPayload payload)`

1. `WgsEvent.of(WgsEventAction.GRADE_SUBMISSION, payload)` — dựng envelope: `action = GRADE_SUBMISSION`, `version = 1` (default builder), `timestamp = Instant.now()`, `payload` — **`traceId` để null** (Kafka listener của executor dùng tracing spring-micrometer, không cần truyền tay).
2. `kafkaTemplate.send(topic, payload.getSubmissionId().toString(), event)` — **key = submissionId**:
   - Cùng một bài nộp luôn vào cùng partition → thứ tự message theo bài nộp được bảo toàn.
   - Webhook RustFS có thể bắn nhiều lần; consumer + `publishGradingIfNotStarted` (bỏ qua nếu đã `GRADING`/`DONE`/`FAILED`) đảm bảo idempotent, không chấm trùng.
3. Log "Published GRADE_SUBMISSION: submissionId=..., topic=...". **Không dùng callback** — nếu Kafka lỗi, exception bắn ra từ `@Async` thread của `handleUploadCompleteAsync`, chỉ log; submission vẫn `PENDING`, được reaper/stale-job xử lý lại (xem executor-service `GradingOrchestrator`).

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

### 2.3 `WgsEventAction.fromString(String)` — helper tĩnh

`valueOf` an toàn: action lạ hoặc null → `UNKNOWN` thay vì `IllegalArgumentException`. Consumer dùng nó để bỏ qua message của service phiên bản mới hơn mà không làm chết consumer group.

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
WgsEventsProducer.publishGradeSubmission ──► Kafka wgs-events, key=submissionId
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
| Message không gửi được (Kafka sập) | `KafkaTemplate.send` throw trong `@Async` thread | Chỉ log; submission đứng `PENDING`; webhook trùng sau này hoặc cơ chế reset job sẽ kích hoạt lại |
| Consumer nhận action lạ | Service khác publish action mới hơn | `UNKNOWN` → bỏ qua, không crash consumer group |
| Webhook trùng / gửi muộn | RustFS at-least-once | Bỏ qua ở `publishGradingIfNotStarted` (status đã không còn PENDING) |

---

*Tài liệu này là một phần của bộ API reference trong `docs/api/docs/`. Sửa producer/envelope/payload → cập nhật file này trong cùng task.*
