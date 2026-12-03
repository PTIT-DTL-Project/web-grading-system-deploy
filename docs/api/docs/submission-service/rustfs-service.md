# Tài liệu chi tiết tầng service — submission-service / RustFSService

Nơi lưu: `docs/api/docs/submission-service/rustfs-service.md`

Mục đích: giải thích từng hàm của `RustFSService` — lớp duy nhất giao tiếp với RustFS/MinIO (object storage) của submission-service. Viết bằng tiếng Việt.

---

## 1. Tổng quan

`RustFSService` bọc **hai MinIO client** + một **AWS S3 SDK client** dùng một lần:

| Client | Endpoint | Dùng cho |
|--------|----------|----------|
| `minioClient` (MinIO SDK) | `rustfs.endpoint` (địa chỉ nội bộ cluster) | `bucketExists`, `makeBucket`, `getObject` (server→storage, trong mạng nội bộ) |
| `publicMinioClient` (MinIO SDK, bean `@Qualifier("publicMinioClient")`) | `rustfs.publicEndpoint` (địa chỉ trình duyệt nhìn thấy) | `getPresignedObjectUrl` — URL này trình duyệt PUT/GET thẳng, nên phải trỏ tới endpoint công khai, nếu không browser không truy cập được |
| `S3Client` (AWS SDK, tạo cục bộ trong `registerWebhookNotification`) | `rustfs.endpoint` | Đăng ký bucket notification (webhook) một lần khi tạo bucket |

Cấu hình (`@ConfigurationProperties`, không `@Value`):

- `RustFsProperties(prefix="rustfs")`: `endpoint`, `publicEndpoint`, `accessKey`, `secretKey`, `bucketName`.
- `SubmissionProperties(prefix="submission")`: `presignedUrlExpiryMinutes` — thời hạn (phút) của mọi URL presigned.

Đối tượng lưu trữ: bucket cấu hình trong `rustfs.bucketName`, object key dạng `submissions/<submissionId>.zip` (đặt bởi `buildObjectName`).

---

## 2. Chi tiết từng hàm

### 2.1 `ensureBucketExists()`

**Gọi lại trước MỌI thao tác** (idempotent, tự khởi tạo):

1. `minioClient.bucketExists(bucketName)` — kiểm tra bucket nội bộ.
2. Chưa tồn tại → `makeBucket(..., objectLock = true)` (object lock chống xóa/sửa object sau khi đã chấm) và log "Created bucket".
3. Vừa tạo bucket mới → gọi luôn `registerWebhookNotification()` (xem 2.5) để đăng ký sự kiện — bucket đã có sẵn từ trước thì webhook đã được đăng ký ở lần trước, không cần lại.
4. Bất kỳ Exception nào → `RuntimeException("Failed to ensure bucket exists")` → handler tổng → 500.

### 2.2 `generatePresignedUploadUrl(String objectName)` → String

URL để **trình duyệt sinh viên PUT trực tiếp** file zip lên storage (không đi qua gateway nên không tốn băng thông backend):

1. `ensureBucketExists()`.
2. `publicMinioClient.getPresignedObjectUrl(method = PUT, bucket, object, expiry = presignedUrlExpiryMinutes phút)`.
3. Lỗi → `RuntimeException("Failed to generate presigned upload URL")` → 500.

Gọi từ `SubmissionService.requestUpload`.

### 2.3 `buildObjectName(UUID submissionId)` → String

Trả `"submissions/" + submissionId + ".zip"`. Được gọi trong `requestUpload` để ghi `rustfsPath` **trước khi file tồn tại** — nhờ key deterministic, webhook sau đó tra được submission bằng `rustfsPath`.

### 2.4 `downloadObject(String objectName)` → `byte[]`

Tải nguyên object về RAM (server→server, qua endpoint nội bộ):

1. `ensureBucketExists()`.
2. `minioClient.getObject(bucket, object)` → `readAllBytes()`.
3. Lỗi → `RuntimeException("Failed to download object from storage")` → 500.

**Cảnh báo:** tải toàn bộ vào RAM. Người gọi phải tự giới hạn kích thước — `SubmissionService` chặn ở `MAX_ZIP_BYTES` (10 MB) ngay sau khi tải (vì không có cách hỏi size rẻ hơn trước khi tải). Gọi từ `getSubmissionTree` và `getZipFileContent`.

### 2.5 `generatePresignedDownloadUrl(String objectName)` → String

Đối xứng với 2.2 nhưng `method = GET`: URL cho trình duyệt **tải** zip trực tiếp từ storage. Gọi từ `SubmissionService.getSubmissionDownloadUrl`. Quyền được kiểm trước ở `requireOwnedSubmission` — URL phát hành chỉ sau khi caller hợp lệ.

### 2.6 `registerWebhookNotification()` — private

Đăng ký bucket notification để RustFS đẩy sự kiện upload về submission-service (webhook, xem `submission-webhook-controller.md`):

1. Tạo `S3Client` cục bộ: `endpointOverride(rustfs.endpoint)`, region `US_EAST_1` (bắt buộc của AWS SDK nhưng RustFS bỏ qua), credentials tĩnh từ `RustFsProperties`, `forcePathStyle(true)` (storage tự host dùng path-style `http://host:port/bucket/object` thay vì virtual-host style).
2. Cấu hình notification: **queue** với ARN `arn:rustfs:sqs::primary:webhook`, sự kiện `S3_OBJECT_CREATED_PUT`, filter: prefix `submissions/` **và** suffix `.zip` — chỉ object nộp bài mới触发 webhook, upload khác bị lọc bỏ ngay tầng storage.
3. `putBucketNotificationConfiguration` thay toàn bộ cấu hình (API S3 semantics: không merge).
4. Lỗi → **chỉ log error, KHÔNG ném** — webhook là tính năng phụ, thiếu nó service vẫn chạy (nhưng submission sẽ không tự chuyển trạng thái; chỉ xử lý được khi webhook hoạt động). Bucket thường đã tồn tại (đã đăng ký từ lần deploy đầu) nên hàm này hầu như không chạy lại.

---

## 3. Luồng dữ liệu qua RustFSService

```
                    ┌──────── upload (presigned PUT, trình duyệt) ────────┐
                    │  publicMinioClient.generatePresignedUploadUrl       │
                    ▼                                                     │
  FE ─────────────► RustFS (publicEndpoint)                                │
                    │                                                     │
                    └──────── download (presigned GET, trình duyệt) ──────► generatePresignedDownloadUrl
                                                                          
  submission-service ──downloadObject (endpoint nội bộ)──► RustFS ── bytes zip
                    (tree/file preview)                                     ▲
                                                                            │ object key
  SubmissionService.buildObjectName = submissions/<submissionId>.zip ────────┘
```

## 4. Bảng lỗi

| Mã | Nguyên nhân | Hàm |
|----|-------------|-----|
| 500 | Bucket tạo/ktra thất bại | `ensureBucketExists` |
| 500 | Sinh presigned PUT URL thất bại | `generatePresignedUploadUrl` |
| 500 | Sinh presigned GET URL thất bại | `generatePresignedDownloadUrl` |
| 500 | Download object thất bại (storage sập, sai key) | `downloadObject` |
| (log) | Đăng ký webhook thất bại | `registerWebhookNotification` — không làm hỏng request |

---

*Tài liệu này là một phần của bộ API reference trong `docs/api/docs/`. Sửa `RustFSService` → cập nhật file này trong cùng task.*
