# Tài liệu chi tiết luồng API — submission-service / SubmissionWebhookController

Nơi lưu: `docs/api/docs/submission-service/submission-webhook-controller.md`

Mục đích: giải thích chi tiết webhook RustFS của submission-service, bao gồm input, output, luồng xử lý, ví dụ, và mã lỗi. Viết bằng tiếng Việt.

---

## 1. Tổng quan

`SubmissionWebhookController` là REST controller của service `submission-service`, trỏ về base path `/api/v1/submissions/webhook`. Nó cung cấp endpoint nhận sự kiện từ RustFS (object storage) khi sinh viên PUT file zip nộp bài hoàn thành. Đây là **một trong những trigger duy nhất** để khởi động quy trình chấm điểm (kèm theo `ResetGradingJobController` của executor-service cho việc chạy lại chấm điểm).

| Endpoint | Method | Mục đích | Gửi bởi |
|----------|--------|----------|---------|
| `/api/v1/submissions/webhook/upload-complete` | POST | Nhận sự kiện RustFS `ObjectCreated:Put` trên object `submissions/*.zip`, khởi tạo chấm điểm | RustFS (ObjectCreated:Put webhook) |

**Không kiểm tra identity** — webhook đến từ RustFS (object storage infrastructure), không có JWT hay header auth. Controller chỉ lọc sự kiện theo tên sự kiện (`ObjectCreated:Put`) và đường dẫn object (`submissions/` + kết thúc `.zip`).

Controller giao tiếp với `SubmissionService.handleUploadCompleteAsync(...)` để xử lý sự kiện.

---

## 2. DTO liên quan (webhook payload)

### 2.1 `RustFsPayload` (dto/webhook)
Toàn bộ payload gửi từ RustFS webhook.

| Trường | Kiểu | Mô tả |
|--------|------|-------|
| `rootEventName` | String | Tên sự kiện gốc (mapped từ JSON `EventName`) |
| `rootKey` | String | Tên object gốc (mapped từ JSON `Key`) |
| `records` | `List<RustFsRecord>` | Danh sách bản ghi sự kiện |

Ghi chú: Dùng `@JsonIgnoreProperties(ignoreUnknown = true)` để bỏ qua các trường không xác định từ RustFS.

### 2.2 `RustFsRecord` (dto/webhook)
Một bản ghi sự kiện trong payload.

| Trường | Kiểu | Mô tả |
|--------|------|-------|
| `eventName` | String | Tên sự kiện của bản ghi (ví dụ `ObjectCreated:Put`) |
| `s3` | `RustFsS3` | Thông tin object storage (bucket, object) |

### 2.3 `RustFsS3` (lớp lồng bên trong RustFsRecord)
| Trường | Kiểu | Mô tả |
|--------|------|-------|
| `object` | `RustFsS3Object` | Thông tin object |

### 2.4 `RustFsS3Object` (lớp lồng bên trong RustFsS3)
| Trường | Kiểu | Mô tả |
|--------|------|-------|
| `key` | String | Tên/đường dẫn object (ví dụ `submissions/c49eb1e3-...zip`) |
| `size` | long | Kích thước object (bytes) |

---

## 3. Chi tiết hàm `handleRustFsWebhook`

**Vị trí:** `SubmissionWebhookController.handleRustFsWebhook(...)` → `SubmissionService.handleUploadCompleteAsync(...)`

**Endpoint:** `POST /api/v1/submissions/webhook/upload-complete`

**Request body:** `RustFsPayload`

**Luồng xử lý:**

1. **Controller:** Nhận `RustFsPayload payload`.
   - Lấy `records = payload.getRecords()`.
   - Nếu `records` null hoặc rỗng → log `"RustFS empty payload."`, trả về `ResponseEntity.ok().build()` (200 OK, không làm gì).
   - Log `"RustFS webhook received: {} event(s)"` với số lượng records.
   - Duyệt từng `RustFsRecord record` trong `records`:
     - **Lọc sự kiện:** Nếu `record.getEventName()` null hoặc **không chứa** `ObjectCreated:Put` → bỏ qua (`continue`).
     - **Kiểm tra object:** Nếu `record.getS3()` null hoặc `record.getS3().getObject()` null → `continue`.
     - Lấy `rawKey = record.getS3().getObject().getKey()`.
     - Giải mã URL: `decodedKey = URLDecoder.decode(rawKey, StandardCharsets.UTF_8)`.
     - **Lọc đường dẫn object:** Nếu `decodedKey` **không bắt đầu bằng** `submissions/` **hoặc** **không kết thúc bằng** `.zip` → bỏ qua (`continue`).
     - Log `"Submission upload detected: key={}, size={}"`.
     - Gọi `submissionService.handleUploadCompleteAsync(decodedKey)` — xử lý bất đồng bộ (`@Async`).
   - Trả về `ResponseEntity.ok().build()` (200 OK) sau khi đã phân phối tất cả sự kiện hợp lệ.

2. **Service `SubmissionService.handleUploadCompleteAsync(String objectName)` (@Async):**
   - Gọi `handleUploadComplete(objectName)`.

3. **Service `SubmissionService.handleUploadComplete(String objectName)` (có `@Transactional`, nhưng luồng gọi này self-invocation nên transaction advice không được áp dụng):**
   - Truy vấn `submissionRepository.findByRustfsPath(objectName)`. Nếu null → log warn `"Webhook received for unknown object: {}"`, trả về.
   - Lấy `previous = submission.getStatus()`.
   - Nếu `previous == null` hoặc `previous == PENDING`:
     - Đặt `submission.setStatus(PENDING)`, lưu.
     - Log `"Upload confirmed by webhook: id={}, objectName={}"`.
   - Ngược lại (đã GRADING/DONE/FAILED):
     - Log `"Webhook ignored, submission already {}: id={}"` — **không hồi quy status** (tránh webhook trùng/làm muộn làm quay về trạng thái cũ).
   - Gọi `publishGradingIfNotStarted(submission, previous)`.

4. **Phương thức `publishGradingIfNotStarted(Submission submission, SubmissionStatus previous)`:**
   - Nếu `previous` là `GRADING`, `DONE`, hoặc `FAILED` → log `"Grading message skipped (already {}): id={}"`, trả về (không publish lại).
   - Ngược lại → publish sự kiện `GradeSubmissionPayload` qua `wgsEventsProducer.publishGradeSubmission(...)` với:
     - `submissionId`
     - `assignmentId`
     - `studentId`
     - `planId`
     - `rustfsPath`
   - Sự kiện này được gửi đến Kafka topic `wgs-events`, executor-service consumer (`GRADE_SUBMISSION`) nhận và tạo `GradingJob` để chạy chấm điểm.

**Ví dụ request body (RustFS webhook):**
```json
{
  "Records": [
    {
      "eventName": "ObjectCreated:Put",
      "s3": {
        "object": {
          "key": "submissions/c49eb1e3-1234-5678-90ab-cdef12345678.zip",
          "size": 7253
        }
      }
    }
  ]
}
```

**Ví dụ response (200):** Rỗng (không body).

**Response trong các nhánh được xử lý bình thường:** 200 OK rỗng, kể cả payload không có record hợp lệ hoặc object không tìm thấy. Đây không phải bảo đảm với mọi input: body không parse được, `payload`/record/key null hoặc key có percent-encoding sai có thể phát sinh exception trước khi return 200; controller này không bắt các lỗi đó.

---

## 4. Mã lỗi / xử lý đặc biệt

| Tình huống | Xử lý |
|------------|-------|
| Payload `records` null hoặc rỗng | Log `"RustFS empty payload."`, trả về 200 OK |
| Body literal null, record null, key null hoặc URL encoding lỗi | Có thể ném exception trước response 200; controller không có handler riêng cho các lỗi này |
| `eventName` không chứa `ObjectCreated:Put` | Bỏ qua bản ghi đó |
| `s3` hoặc `s3.object` null | Bỏ qua bản ghi đó |
| Object key không bắt đầu `submissions/` hoặc không kết thúc `.zip` | Bỏ qua bản ghi đó |
| `objectName` không tìm thấy submission nào | Log warn `"Webhook received for unknown object: {}"`, trả về (không làm gì) |
| Submission đã GRADING/DONE/FAILED | Bỏ qua publish grading (không hồi quy status), log thông báo |
| Webhook bị gửi nhiều lần (duplicate) | Chỉ bỏ qua nếu đã quan sát status `GRADING`/`DONE`/`FAILED`; khi nhiều webhook cùng xử lý status `PENDING`/null, source không bảo đảm chỉ publish một event |

---

## 5. Luồng dữ liệu từ đầu đến cuối (ví dụ sinh viên PUT zip lên RustFS)

```
Sinh viên (FE)
   │ 1. PUT file zip lên RustFS uploadUrl (từ presigned-url)
   ▼
RustFS
   │ 2. Lưu object `submissions/<uuid>.zip`
   │ 3. Phát sự kiện ObjectCreated:Put đến webhook submission-service
   ▼
submission-service: SubmissionWebhookController.handleRustFsWebhook()
   │ 4. Nhận payload RustFsPayload
   │ 5. Lọc eventName = ObjectCreated:Put, key bắt đầu submissions/ kết thúc .zip
   │ 6. Gọi submissionService.handleUploadCompleteAsync(decodedKey)
   ▼
SubmissionService.handleUploadCompleteAsync()  (@Async)
   │ 7. Gọi handleUploadComplete(objectName)
   ▼
SubmissionService.handleUploadComplete()  (self-call; @Transactional không qua proxy)
   │ 8. Tìm submission theo rustfsPath = objectName
   │ 9. Nếu status PENDING/null → giữ PENDING, lưu
   │    Nếu đã GRADING/DONE/FAILED → bỏ qua (không hồi quy)
   │ 10. Gọi publishGradingIfNotStarted(submission, previous)
   │     - Nếu previous là GRADING/DONE/FAILED → bỏ qua publish
   │     - Ngược lại → publish GradeSubmissionPayload đến Kafka (wgs-events)
   ▼
Kafka (wgs-events) → executor-service consumer (GRADE_SUBMISSION)
   │ 11. Tạo GradingJob (status=PENDING), chạy chấm điểm
   │     (xem chi tiết tài liệu grading-orchestrator.md)
   │ 12. Sau khi chấm xong, executor gọi submission-service
   │     PUT /api/v1/internal/submissions/{id}/status → status = DONE/FAILED
   ▼
FE/sinh viên xem status qua GET /api/v1/submissions hoặc course-service grading view
```

---

## 6. Lý do thiết kế quan trọng

| Quyết định | Lý do |
|------------|-------|
| Trả 200 cho các nhánh bình thường/không liên quan | Event bị lọc hoặc object không tìm thấy không làm webhook retry; input lỗi trước khi đi tới return vẫn có thể phát sinh exception |
| Không hồi quy status khi đã GRADING/DONE/FAILED | Tránh webhook trùng/gửi làm muộn làm quay lại trạng thái cũ, gây lỗi chấm điểm |
| `@Async` trên `handleUploadCompleteAsync` | Controller gọi qua Spring proxy và trả sau khi task được dispatch; xử lý DB/Kafka chạy nền, nhưng không chờ xác nhận thành công |
| Chỉ lọc `submissions/*.zip` | Bỏ qua các sự kiện object khác trên cùng bucket (ví dụ metadata, log) |

---

*Tài liệu này được đối chiếu với source hiện tại.*

## 7. Walkthrough từng câu lệnh thực thi

### 7.1 `handleRustFsWebhook(payload)`

| Câu lệnh theo source | Tác dụng/nhánh |
|---|---|
| `@RestController`, `@RequestMapping(...)`, `@RequiredArgsConstructor` | Đăng ký controller tại prefix webhook và sinh constructor inject `SubmissionService`. |
| `@PostMapping("/upload-complete")` | Ghép với class prefix thành POST `/api/v1/submissions/webhook/upload-complete`. |
| `@RequestBody RustFsPayload payload` | Jackson bind body; method không khai `@Valid`, vì vậy controller không có Bean Validation gate tại đây. |
| `payload.getRecords()` | Lấy list record; source không null-guard chính `payload`, nên body JSON literal null có thể ném lỗi trước response 200. |
| `records == null || records.isEmpty()` | Payload hợp lệ nhưng records thiếu/null/rỗng được coi là không có event; `||` ngăn gọi `isEmpty()` khi null. |
| `log.info("RustFS empty payload.")` | Ghi nhận body rỗng và không log toàn bộ payload. |
| `return ResponseEntity.ok().build()` | Kết thúc sớm bằng 200 với body rỗng. |
| `log.info("RustFS webhook received...", records.size())` | Ghi số lượng records trước khi lặp. |
| `for (RustFsRecord record : records)` | Duyệt mỗi event record; các record không hợp lệ không làm hỏng vòng lặp nếu bị guard. |
| `record.getEventName() != null && contains("ObjectCreated:Put")` | Chỉ vào xử lý khi eventName có substring này; so sánh phân biệt hoa thường. Nếu record null thì dereference có thể lỗi vì không có null guard cho record. |
| `record.getS3() == null || record.getS3().getObject() == null` | Bỏ qua event không có S3 object; short-circuit ngăn dereference object khi s3 null. |
| `getKey()` rồi `URLDecoder.decode(rawKey, UTF_8)` | Đọc key và decode form URL UTF-8; dấu `+` được decoder xử lý theo semantics URLDecoder. Source không guard key null. |
| Điều kiện `startsWith("submissions/") && endsWith(".zip")` | Chỉ nhận key đúng prefix và suffix, phân biệt hoa thường; key khác đi qua ngoài if mà không dispatch. |
| `log.info(...decodedKey..., size)` | Ghi object key/kích thước từ event; không log body/credentials. |
| `handleUploadCompleteAsync(decodedKey)` | Chuyển công việc cho service method `@Async`; controller không chờ Kafka hay grading hoàn thành. |
| `return ResponseEntity.ok().build()` cuối method | Trả 200 rỗng sau khi dispatch xong các record hợp lệ; không xác nhận mọi async work đã thành công. |

### 7.2 DTO bind RustFS

| DTO/source | Tác dụng |
|---|---|
| `RustFsPayload.@JsonProperty("EventName")` → `rootEventName` | Bind metadata root event nhưng controller hiện không đọc field này. |
| `@JsonProperty("Key")` → `rootKey` | Bind root object key nhưng controller xử lý key bên trong từng record thay vì field này. |
| `@JsonProperty("Records")` → `records` | Bind danh sách record từ JSON field viết hoa. |
| `@JsonIgnoreProperties(ignoreUnknown=true)` | Bỏ qua field RustFS không được model khai báo. |
| `RustFsRecord.eventName`, `s3`; `RustFsS3.bucket`, `object`; `RustFsObject.key`, `size`, `eTag` | Jackson bind nested object; Lombok `@Data` tạo accessors. Trong handler chỉ dùng `eventName`, `s3.object.key`, `size`; bucket/eTag/root metadata không tham gia filter. |

### 7.3 Service side-effect được gọi

| Câu lệnh | Tác dụng |
|---|---|
| `handleUploadCompleteAsync(objectName)` gọi `handleUploadComplete(objectName)` | Proxy `@Async` của Spring chuyển lời gọi vào executor async khi được gọi qua bean; `@EnableAsync` bật cơ chế này. |
| `findByRustfsPath(objectName).orElse(null)` | Tìm submission; không tìm thấy chuyển Optional empty thành null. |
| `submission == null` → warn + `return` | Object không gắn submission nào không publish event. |
| `previous = submission.getStatus()` | Chụp trạng thái cũ để quyết định idempotency sau khi cập nhật entity. |
| `previous == null || previous == PENDING` | Chỉ status chưa xử lý mới được xác nhận upload. |
| `setStatus(PENDING)` + `save` | Giữ trạng thái PENDING và persist; webhook không chuyển submission sang GRADING. |
| Nhánh status khác | Chỉ log, không ghi ngược status về PENDING. |
| `publishGradingIfNotStarted(submission, previous)` | Dùng status cũ: GRADING/DONE/FAILED thì return; null/PENDING thì build payload và gọi producer. Không có lock/idempotency row nên hai invocation đồng thời cùng thấy PENDING vẫn có thể publish duplicate. |
| `@Transactional` trên `handleUploadComplete` | Có trên method nhưng lời gọi nội bộ từ `handleUploadCompleteAsync` không qua proxy transaction; không khẳng định một transaction bao toàn flow webhook. Repository vẫn áp dụng transaction riêng; không có transactional outbox. |
