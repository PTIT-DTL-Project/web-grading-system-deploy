# Tài liệu chi tiết tầng service — submission-service / SubmissionService

Nơi lưu: `docs/api/docs/submission-service/submission-service.md`

Mục đích: giải thích **từng hàm** của `SubmissionService` (tầng service của submission-service) — bao gồm chữ ký, input/output, luồng xử lý từng bước, các hằng số bảo vệ, và mã lỗi. Đây là nơi chứa gần như toàn bộ logic nghiệp vụ của service (controller chỉ là lớp mỏng). Viết bằng tiếng Việt.

---

## 1. Tổng quan

```
SubmissionController ─┐
SubmissionInternalController ─┤→ SubmissionService ──→ SubmissionRepository (submission_db)
SubmissionWebhookController ─┘         │
                                       ├──→ RustFSService (RustFS/MinIO: presigned URL, download object)
                                       ├──→ CourseServiceClient (Feign → course-service: ownerId của assignment)
                                       ├──→ WgsEventsProducer (Kafka topic wgs-events: GRADE_SUBMISSION)
                                       └──→ EntityManager (persist submission trong cùng transaction)
```

| Thành phần | Vai trò |
|-----------|---------|
| `SubmissionService` | Logic nghiệp vụ: tạo submission, xác nhận upload, danh sách/chi tiết, cập nhật trạng thái, xem nội dung zip (tree/file/download) |
| `SubmissionRepository` | JPA repository trên bảng `submissions` (submission_db) |
| `RustFSService` | Giao tiếp RustFS/MinIO bằng MinIO SDK (presigned PUT/GET, download bytes) |
| `CourseServiceClient` | Feign client, duy nhất 1 hàm: lấy `ownerId` của assignment (dùng để cho giảng viên sở hữu lớp xem submission) |
| `WgsEventsProducer` | Publish message Kafka `GRADE_SUBMISSION` để executor-service chạy chấm điểm |
| `SubmissionMapper` | MapStruct: `Submission` (entity) → `SubmissionResponse` (DTO) |
| `SubmissionProperties` | `@ConfigurationProperties(prefix="submission")`: `presignedUrlExpiryMinutes` (thời hạn URL presigned) |

Entity `Submission` (bảng `submissions`, có `@SQLRestriction("deleted_at IS NULL")` — xóa mềm):

| Cột | Kiểu | Mô tả |
|-----|------|-------|
| `id` | UUID | Khóa chính (sinnh ở `requestUpload`) |
| `assignment_id` | UUID | Bài tập được nộp (bắt buộc) |
| `student_id` | UUID | Sinh viên nộp (bắt buộc) |
| `plan_id` | UUID | Null = nộp toàn bộ assignment; có giá trị = nộp cho một plan cụ thể |
| `rustfs_path` | String | Object key trên RustFS, dạng `submissions/<submissionId>.zip` |
| `zip_file_name` | String | Tên file zip gốc (dùng cho `?search`) |
| `status` | String | `PENDING` → `GRADING` → `DONE`/`FAILED` |
| `latest` | Boolean | Bài nộp mới nhất của cặp (assignment, student); `findAllLatestByAssignmentAndStudent` chỉ trả các dòng `latest = true` |
| `created_at` / `updated_at` / `deleted_at` | từ `BaseEntity` | Audit |

---

## 2. Hằng số bảo vệ (chống zip bomb / OOM)

| Hằng | Giá trị | Ý nghĩa |
|------|---------|---------|
| `MAX_ZIP_ENTRIES` | 5.000 | Số entry tối đa trong zip khi build tree; vượt → `BadRequestException` |
| `MAX_ZIP_BYTES` | 10 MB | Tổng bytes zip tải vào bộ nhớ khi xem trước; vượt → `BadRequestException` ("Zip too large to preview") |
| `MAX_FILE_CONTENT_BYTES` | 2 MB | Bytes tối đa trả về cho nội dung 1 entry; quá → cắt, `truncated = true` |
| `PLAIN_TEXT_FILE_NAMES` | makefile, readme, .gitignore, .dockerignore, ... | Tên file KHÔNG có extension nhưng luôn là text |

Các hằng áp dụng cho cả `getSubmissionTree` lẫn `getZipFileContent` (cả hai đều tải nguyên zip vào RAM trước khi duyệt).

---

## 3. Hàm nghiệp vụ chính

### 3.1 `requestUpload(UUID assignmentId, UUID studentId, String zipFileName, UUID planId)` → `PresignedUrlResponse`

**`@Transactional`.** Được gọi từ `SubmissionController.requestUpload` (POST `/api/v1/submissions/presigned-url`).

**Luồng:**
1. `submissionRepository.findAllLatestByAssignmentAndStudent(assignmentId, studentId)` — trả các submission cũ đang `latest = true`. **Mỗi dòng đều bị đặt `latest = false`** (không chỉ dòng đầu): nếu một race trước đó để lại nhiều dòng `latest = true`, lần nộp này tự động gộp lại (self-healing). Chạy trong transaction hiện có nên việc hạ cờ + insert mới commit atomically.
2. Sinh `submissionId = UUID.randomUUID()`, dựng `objectName = submissions/<submissionId>.zip` (qua `rustfsService.buildObjectName`).
3. Lưu submission mới: `status = PENDING`, `latest = true`, `rustfsPath = objectName`. Dùng `entityManager.persist(...)` (không cần repository.save).
4. `rustfsService.generatePresignedUploadUrl(objectName)` — URL presigned PUT (MinIO SDK, dùng `publicMinioClient` — endpoint công khai để trình duyệt PUT trực tiếp).
5. Trả `PresignedUrlResponse`: `submissionId`, `uploadUrl`, `objectName`, `expiresInMinutes` (từ `submission.presignedUrlExpiryMinutes`).

**Lỗi:** `500` nếu RustFS không sinh được URL (`RuntimeException` từ `RustFSService`).

**Ý nghĩa thiết kế:** submission được tạo **trước** khi file thực sự tồn tại trên RustFS (trạng thái `PENDING` = chờ upload). File upload xong webhook sẽ "đóng dấu" (xem 3.2). Nhờ vậy object key có thể deterministically dựng từ `submissionId` trước khi upload.

---

### 3.2 `handleUploadComplete(String objectName)` — xác nhận upload từ webhook

**Có annotation `@Transactional`, nhưng lời gọi webhook hiện đi qua `handleUploadCompleteAsync` rồi gọi method này bằng self-invocation.** Spring proxy cho `@Async` chỉ bọc method async; lời gọi nội bộ `handleUploadComplete(objectName)` không đi qua proxy transaction, nên không được đảm bảo chạy trong một transaction bao trọn method này. Các thao tác repository vẫn có transaction theo cấu hình repository riêng.

**Luồng:**
1. `submissionRepository.findByRustfsPath(objectName)`. Không tìm thấy → **chỉ log warn, KHÔNG ném lỗi** (webhook có thể tới trước khi submission record nhìn thấy được, hoặc object lạ). Trả về bình thường để webhook trả 200.
2. Đọc `previous = submission.getStatus()`:
   - `previous` là `null` hoặc `PENDING` → giữ `status = PENDING`, save (đóng dấu upload đã xác nhận).
   - Ngược lại (`GRADING`/`DONE`/`FAILED`) → **không hạ cấp trạng thái**, chỉ log "Webhook ignored". Webhook RustFS có thể gửi trùng/nhiều lần cho cùng object.
3. `publishGradingIfNotStarted(submission, previous)` (xem 3.4).

---

### 3.3 `handleUploadCompleteAsync(String objectName)` — wrapper `@Async`

Wrapper gắn `@Async` để controller không chặn thread HTTP khi kích hoạt xử lý. Spring proxy chạy method này trên thread pool riêng; thân hàm gọi trực tiếp `handleUploadComplete(objectName)` trên cùng instance. Vì là self-invocation, annotation `@Transactional` của method 3.2 không được kích hoạt qua proxy ở luồng webhook này. Webhook chỉ biết lời gọi async đã được dispatch, không chờ DB/Kafka/grading hoàn tất.

---

### 3.4 `publishGradingIfNotStarted(Submission submission, SubmissionStatus previous)` — private

Chỉ bỏ qua khi trạng thái đã quan sát trước đó thuộc `{GRADING, DONE, FAILED}`. Nếu hai webhook xử lý đồng thời khi cả hai cùng đọc `PENDING`/null, source hiện không có lock/idempotency record để đảm bảo chỉ publish một event. Trường hợp còn lại gọi `wgsEventsProducer.publishGradeSubmission(...)` với payload:

```json
{
  "submissionId": "…", "assignmentId": "…", "studentId": "…",
  "planId": null,
  "rustfsPath": "submissions/<id>.zip"
}
```

Message được key bằng `submissionId` trên Kafka để cùng key đi cùng partition và giữ thứ tự theo key; đây không tự nó đảm bảo idempotency. Executor-service consumer nhận `GRADE_SUBMISSION`, tạo hoặc nhận diện job theo logic consumer/orchestrator và bắt đầu chấm (đổi status sang `GRADING` qua internal API).

---

### 3.5 `listByStudent(UUID studentId, UUID assignmentId, String search, Pageable pageable)` → `Page<SubmissionResponse>`

**`@Transactional(readOnly = true)`.** Dữ liệu cho màn "Bài nộp của tôi" của sinh viên. Có **4 tổ hợp** query tùy `assignmentId` và `search`:

| `assignmentId` | `search` | Query |
|---|---|---|
| null | rỗng/null | `findByStudentIdOrderByCreatedAtDesc` |
| null | có | `findByStudentIdAndZipFileNameContainingIgnoreCase…` (tìm theo **tên file zip**, ignore case) |
| có | rỗng/null | `findByStudentIdAndAssignmentIdOrderByCreatedAtDesc` |
| có | có | kết hợp cả hai điều kiện |

**Ghi chú:** tìm kiếm chỉ chạy trên `zipFileName` vì `Assignment` nằm trong `assignment_db` (database khác), không join được sang title. Kết quả map qua `submissionMapper.toResponse`.

---

### 3.6 `listByAssignment(UUID assignmentId, Pageable pageable)` → `Page<SubmissionResponse>`

**`@Transactional(readOnly = true)`.** Danh sách bài nộp của **một assignment** — chỉ gọi từ `SubmissionInternalController` (course-service gọi khi dựng view chấm điểm của giảng viên; route công khai tương đương đã bị bỏ vì chỉ có role check, không owner check).

- `pageable.isUnpaged()` → query đầy đủ không phân trang, gói vào `PageImpl` (dành cho caller muốn toàn bộ).
- Ngược lại → phân trang bình thường, sắp xếp `createdAt DESC`.

**Không có lọc trạng thái**: trả mọi submission của assignment (mọi status), để giảng viên nhìn thấy cả bài chưa chấm xong.

---

### 3.7 `getById(UUID id)` → `SubmissionResponse`

**`@Transactional(readOnly = true)`.** Tìm theo id, không thấy → `ResourceNotFoundException` (404). **Không kiểm quyền tại đây** — quyền được kiểm ở controller (`SubmissionController.getById`: chỉ cho chủ submission đọc; giảng viên đi qua endpoint khác của course-service). Giữ chữ ký sạch cho các caller/test nội bộ.

---

### 3.8 `updateStatus(UUID id, String status)`

**`@Transactional`.** Chỉ gọi từ `SubmissionInternalController.updateStatus` (PUT `/api/v1/internal/submissions/{id}/status`) — executor-service báo tiến độ chấm (`GRADING` → `DONE`/`FAILED`).

- Không thấy submission → `ResourceNotFoundException` (404).
- `status` không hợp lệ (không thuộc 4 giá trị enum) → `IllegalArgumentException` → 400 (handler của `GlobalExceptionHandler`). Chuyển đổi bằng `SubmissionStatus.valueOf(status)`.

---

## 4. Nhóm hàm xem nội dung zip (zip viewer)

Ba hàm `getSubmissionTree`, `getZipFileContent`, `getSubmissionDownloadUrl` đều mở đầu bằng **`requireOwnedSubmission`** (xem 4.1) rồi thao tác với zip.

### 4.1 `requireOwnedSubmission(UUID submissionId, UUID callerId)` → `Submission` — private

Nơi tập trung kiểm quyền "ai được đụng vào submission này":

1. `findById` → không thấy → `ResourceNotFoundException` ("Submission not found: <id>").
2. `submission.getStudentId().equals(callerId)` → là chủ → cho qua.
3. Ngược lại → gọi `courseServiceClient.getAssignmentOwner(submission.getAssignmentId())` (Feign, có trace span `client.course-service.getAssignmentOwner`) → so `ownerId` của assignment với `callerId`:
   - Khớp → là giảng viên sở hữu lớp → cho qua.
   - Không khớp → `ResourceNotFoundException` (404). **Trả 404 thay vì 403** theo quy ước dự án: không phân biệt được "không tồn tại" và "không có quyền", tránh dò submission.

### 4.2 `getSubmissionTree(UUID submissionId, UUID callerId)` → `SubmissionZipTreeResponse`

1. `requireOwnedSubmission` (404 nếu không có quyền).
2. `rustfsService.downloadObject(rustfsPath)` — tải nguyên zip về RAM.
3. Zip lớn hơn `MAX_ZIP_BYTES` (10 MB) → `BadRequestException`.
4. `buildTree(submissionId, zipBytes)` (xem 4.5) — dựng cây folder/file.

### 4.3 `getZipFileContent(UUID submissionId, String path, UUID callerId)` → `SubmissionZipFileResponse`

1. `requireOwnedSubmission`.
2. `sanitizeZipPath(path)`: trim; rỗng → 400; bắt đầu `/` hoặc chứa `..` → 400 (chống zip slip).
3. Tải zip (giới hạn 10 MB như trên).
4. Duyệt `ZipInputStream` tìm entry đúng bằng `sanitizedPath`; không thấy → `ResourceNotFoundException` (404).
5. `detectMime(sanitizedPath)` → `isBinary = !isTextMime(mime)`:
   - **Nhị phân** → trả luôn: `content = null`, `isBinary = true`, message "File nhị phân, không thể xem trước trong editor".
   - **Văn bản** (mime là `text/*`, `application/json`, `application/xml`, hoặc hậu tố `+xml`/`+json`) → đọc nội dung:
     - `entry.getSize()` **< 0** (zip streaming, không biết trước size): đọc toàn entry vào `ByteArrayOutputStream` (buffer 8KB), chặn ở `MAX_FILE_CONTENT_BYTES`, `size` lấy từ số bytes thực đọc.
     - Size **>= 0**: nếu `size > 2 MB` → `truncated = true`, chỉ đọc 2 MB đầu.
6. Chuyển bytes → chuỗi UTF-8. `truncated = true` → message "File quá lớn, chỉ hiển thị phần đầu (2048KB)".
7. Trả `SubmissionZipFileResponse` (`submissionId`, `path`, `size`, `mime`, `isBinary`, `content`, `truncated`, `message`).

Lỗi khác (`IOException` v.v.) → gói thành `RuntimeException("Failed to read file from submission zip")` → 500 (log đầy đủ stack). `ResourceNotFoundException`/`BadRequestException` được ném xuyên qua nguyên trạng (rethrow).

### 4.4 `getSubmissionDownloadUrl(UUID submissionId, UUID callerId)` → `SubmissionZipDownloadResponse`

1. `requireOwnedSubmission` — sinh viên chủ sở hữu HOẶC giảng viên sở hữu lớp mới được tải (javadoc ghi rõ).
2. `rustfsService.generatePresignedDownloadUrl(rustfsPath)` — URL presigned GET (MinIO SDK, `publicMinioClient`, hạn `presignedUrlExpiryMinutes`).
3. Trả `{ submissionId, downloadUrl, expiresInMinutes }`. Trình duyệt FE dùng URL này tải zip trực tiếp từ RustFS, không đi qua gateway.

### 4.5 `buildTree(UUID submissionId, byte[] zipBytes)` → `SubmissionZipTreeResponse` — private

Thuật toán dựng cây 2 pha:

**Pha 1 — duyệt entry:**
- Bỏ qua file hệ thống: entry bắt đầu `__MACOSX/` hoặc là `.DS_Store`.
- Chặn zip slip: path bắt đầu `/` hoặc chứa `..` → `BadRequestException`.
- Đếm entry; vượt `MAX_ZIP_ENTRIES` (5.000) → `BadRequestException`.
- Tạo `ZipTreeNode` cho mỗi entry: `type = folder` nếu `entry.isDirectory()` (path được cắt dấu `/`), còn lại `file` có `size`, `mime`. Ghi vào `nodeByPath` (LinkedHashMap giữ thứ tự).
- Lỗi đọc zip → `RuntimeException("Failed to read submission zip")` → 500.

**Pha 2 — nối parent-child:**
- Nút gốc ảo `root` (path rỗng, type folder).
- Duyệt trên **bản copy** danh sách nút (tránh `ConcurrentModificationException` — trong vòng lặp có thể thêm nút ngược lại `nodeByPath`).
- Mỗi nút: `parentPath = parentPathOf(path)` (cắt phần sau dấu `/` cuối).
  - `parentPath` rỗng → nút là con trực tiếp của `root`.
  - Có parent trong `nodeByPath` → nối vào `parent.getChildren()`.
  - **Không có parent** (zip có `a/b.txt` nhưng không có entry `a/`) → tự sinh **folder ngầm định**, nối vào root, và cũng đăng ký vào `nodeByPath` để các nút cùng thư mục sau đó nối đúng chỗ.

### 4.6 Các helper nhỏ (private)

| Hàm | Chức năng |
|-----|-----------|
| `sanitizeZipPath(String)` | Trim; rỗng → 400 "Path is required"; bắt đầu `/` hoặc chứa `..` → 400 "Invalid path". Trả path đã sạch. |
| `entryName(String)` | Lấy tên sau dấu `/` cuối (ví dụ `src/Main.java` → `Main.java`). |
| `stripTrailingSlash(String)` | Cắt dấu `/` cuối (entry thư mục trong zip kết thúc bằng `/`). |
| `parentPathOf(String)` | Phần đường dẫn cha (ví dụ `src/Main.java` → `src`; `Main.java` → `""`). |

### 4.7 `detectMime(String path)` → String — private

Quy tắc nhận diện MIME (theo thứ tự ưu tiên):

1. **Tên file đặc biệt:** `dockerfile`, `dockerfile.*`, `*.dockerfile` → `text/x-dockerfile`; `mvnw`/`gradlew` → `text/x-shellscript`; `PLAIN_TEXT_FILE_NAMES` (makefile, readme, license, .gitignore, .dockerignore, .editorconfig, ...) hoặc bắt đầu `.env` → `text/plain`.
2. **Theo extension:** `.java` → `text/x-java`, `.py` → `text/x-python`, `.js` → `text/javascript`, `.ts` → `text/typescript`, `.md` → `text/markdown`, `.txt`/`.properties`/`.log` → `text/plain`, `.json` → `application/json`, `.xml` → `application/xml`, `.html` → `text/html`, `.css` → `text/css`, `.kt` → `text/x-kotlin`, `.go` → `text/x-go`, `.rs` → `text/x-rust`, `.c`/`.cpp`/`.h` → `text/x-c`, `.yml`/`.yaml` → `text/yaml`, `.toml` → `text/toml`, `.ini`/`.cfg` → `text/ini`, `.sql` → `text/x-sql`, `.sh` → `text/x-shellscript`, `.bat` → `text/x-batch`.
3. Mặc định: `application/octet-stream` (nhị phân).

### 4.8 `isTextMime(String mime)` → boolean — private

Text **không chỉ là `text/*`**: gồm cả `application/json`, `application/xml`, mọi mime có hậu tố `+xml` (vd `image/svg+xml`) và `+json`. `null` → không phải text. Nhờ vậy `pom.xml`, `package.json`, file SVG vẫn xem được trong editor.

---

## 5. Hàm phụ trợ tracing

`traceFeign(String spanName, Supplier<T>)` và `traceFeign(String spanName, Runnable)` — private.

- Tạo Micrometer Tracer span với tên cho trước, chạy call trong `SpanInScope`, ghi `span.error(ex)` khi lỗi, luôn `span.end()` trong `finally`.
- Dùng cho Feign call `getAssignmentOwner` để trace giữa submission-service và course-service hiện đầy đủ trên Zipkin/Jaeger.
- `tracer == null` (unlikely) → chạy call thẳng.

`presignedUrlExpiryMinutes()` — private, chỉ đọc từ `SubmissionProperties` (1 nguồn cấu hình, không `@Value` rải rác).

---

## 6. Bảng lỗi tổng hợp

| Mã | Nguyên nhân | Hàm ném |
|----|-------------|---------|
| 400 | `status` không thuộc enum `SubmissionStatus` | `updateStatus` → `IllegalArgumentException` |
| 400 | `path` rỗng / chứa `..` / tuyệt đối | `getZipFileContent` → `sanitizeZipPath` |
| 400 | Zip lớn hơn 10 MB khi xem trước | `getSubmissionTree`, `getZipFileContent` |
| 400 | Zip chứa path không an toàn hoặc > 5.000 entry | `buildTree` |
| 404 | Submission không tồn tại | `getById`, `updateStatus`, `requireOwnedSubmission` |
| 404 | Caller không phải chủ sở hữu / giảng viên sở hữu lớp (trả 404, không 403) | `requireOwnedSubmission` |
| 404 | Entry không tìm thấy trong zip | `getZipFileContent` |
| 500 | RustFS lỗi (URL/download) | `RustFSService` (qua `requestUpload`, `getSubmissionTree`, `getZipFileContent`, `getSubmissionDownloadUrl`) |
| 500 | Lỗi đọc zip không lường trước | `buildTree`, `getZipFileContent` |

---

## 7. Luồng end-to-end (nộp bài → chấm)

```
Sinh viên (FE)
  1. POST /api/v1/submissions/presigned-url?assignmentId=…&zipFileName=…[&planId=…]
     │  requestUpload: hạ latest của submission cũ → insert PENDING → presigned PUT URL
     ▼
  2. FE PUT file zip thẳng lên RustFS bằng uploadUrl (không qua gateway)
     ▼
RustFS webhook → POST /api/v1/submissions/webhook/upload-complete
     │  ObjectCreated:Put, key=submissions/<id>.zip
     ▼
  3. handleUploadCompleteAsync → handleUploadComplete
     │  tìm submission theo rustfsPath (không thấy → log warn, vẫn 200)
     │  status PENDING → giữ; đã GRADING/DONE/FAILED → không hạ cấp
     │  publishGradingIfNotStarted → Kafka wgs-events (key = submissionId)
     ▼
executor-service consumer GRADE_SUBMISSION
     │  tạo GradingJob, PUT /api/v1/internal/submissions/{id}/status → GRADING → DONE/FAILED
     ▼
  4. FE GET /api/v1/submissions?page=0&size=20[&search=…][&assignmentId=…]
     │  listByStudent (tìm theo tên file zip, lọc theo assignment)
     ▼
  5. FE GET /api/v1/submissions/{id}            → getById (chỉ chủ sở hữu)
     FE GET /api/v1/submissions/{id}/tree       → getSubmissionTree (owner + zip ≤ 10 MB)
     FE GET /api/v1/submissions/{id}/file?path= → getZipFileContent (text ≤ 2 MB)
     FE GET /api/v1/submissions/{id}/download   → getSubmissionDownloadUrl (presigned GET)
```

---

*Tài liệu này là một phần của bộ API reference chi tiết trong `docs/api/docs/`. Đồng bộ với code tại thời điểm viết; sửa code → sửa tài liệu trong cùng task.*
