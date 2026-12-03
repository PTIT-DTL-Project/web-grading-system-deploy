# Tài liệu chi tiết tầng service — submission-service / HttpLogService

Nơi lưu: `docs/api/docs/submission-service/http-log-service.md`

Mục đích: giải thích từng hàm của `HttpLogService` — lớp lưu nhật ký HTTP (request/response) vào bảng `http_logs` với việc **xóa dữ liệu nhạy cảm** (redaction) trước khi lưu. Viết bằng tiếng Việt.

---

## 1. Tổng quan

`HttpLogService` được `HttpLoggingFilter` và các trace aspect (`ControllerTraceAspect`, `ServiceTraceAspect`, `RepositoryTraceAspect`) gọi để ghi nhật ký mỗi request/response ra database — phục vụ debug/điều tra sự cố trên staging. Điểm chính: **mọi nội dung lưu xuống đã được sanitize** — header nhạy cảm bị bỏ, tham số ký tên presigned URL bị che, nội dung bị cắt ở giới hạn an toàn.

| Thành phần | Vai trò |
|-----------|---------|
| `HttpLogService` | Lưu `HttpLog`, sanitize header/URL/body, nhận diện content-type nhị phân |
| `HttpLog` (entity) | Một dòng nhật ký: id, timestamp, direction (`HttpLogDirection`), method, url, headers, body, status v.v. |
| `HttpLogRepository` | JPA repository trên bảng `http_logs` (submission_db) |
| `Gson` (bean từ `GsonConfig`) | Serialize map headers thành JSON string |

---

## 2. Hằng số

| Hằng | Giá trị | Ý nghĩa |
|------|---------|---------|
| `MAX_CAPTURE_CHARS` | 20.000 ký tự | Giới hạn nội dung lưu; vượt → cắt + đánh dấu `...(truncated 20000/N)` |
| `SENSITIVE_HEADERS` | `authorization`, `cookie`, `set-cookie`, `proxy-authorization`, `x-api-key`, `x-gateway-secret` | Header tuyệt đối không lưu |
| `SENSITIVE_QUERY_PARAM_PATTERN` | regex không phân biệt hoa thường | Che tham số ký tên presigned S3: `x-amz-algorithm`, `x-amz-credential`, `x-amz-date`, `x-amz-expires`, `x-amz-signedheaders`, `x-amz-signature`, `signature` → thay giá trị bằng `REDACTED` |

---

## 3. Chi tiết từng hàm

### 3.1 `save(HttpLog httpLog)`

1. `httpLog.setId(UUID.randomUUID())` — id sinh ở đây, caller không cần set.
2. `httpLogRepository.save(httpLog)`.
3. **Bọc try/catch toàn bộ**: lưu log thất bại → `log.warn("Could not save http log", e)` và **không ném** — nhật ký không bao giờ được làm hỏng request nghiệp vụ.

### 3.2 `headersToJson(Map<String, ? extends Collection<String>> headers)` → String

1. Duyệt từng header: tên (lowercase) thuộc `SENSITIVE_HEADERS` → **bỏ hẳn**, không lưu.
2. Header còn lại: join giá trị bằng `", "`.
3. Map rỗng sau sanitize → trả `null` (không lưu chuỗi JSON rỗng); ngược lại `gson.toJson(map)`.

Dùng khi filter/aspect capture headers của request/response. Lưu ý: **token presigned nằm trong URL chứ không phải header** — phần đó do `sanitizeUrl` lo.

### 3.3 `sanitizeUrl(String url)` → String

Chạy regex `SENSITIVE_QUERY_PARAM_PATTERN` trên URL, thay mỗi giá trị tham số nhạy cảm bằng `REDACTED` (giữ tên tham số để vẫn đọc được URL có gì):

```
https://storage…/bucket/submissions/x.zip?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Signature=abc…&X-Amz-Expires=60
→  https://storage…/bucket/submissions/x.zip?X-Amz-Algorithm=REDACTED&X-Amz-Signature=REDACTED&X-Amz-Expires=REDACTED
```

`url = null` → trả `null`. Nếu không sanitize, mỗi log presigned URL sẽ lưu chữ ký S3 (và chữ ký hết hạn vẫn là rò rỉ thông tin cấu hình).

### 3.4 `isFileContentType(String contentType)` → boolean

Nhận diện content-type **nhị phân/lớn** để filter capture placeholder thay vì nội dung (tránh nạp cả file zip vào RAM chỉ để log):

- `multipart/*`, `application/octet-stream`, `image/*`, `video/*`, `audio/*`, `application/zip`, `application/pdf` → `true`.
- Phần trước `;` của header được cắt và lowercase trước khi so (bỏ qua charset). `null` → `false`.

### 3.5 `truncate(byte[] bytes)` → String

1. `null`/rỗng → `null`.
2. Bytes → chuỗi UTF-8, chạy regex presigned-URL (body có thể chứa URL ký tên).
3. ≤ `MAX_CAPTURE_CHARS` → trả nguyên.
4. Lớn hơn → trả `value.substring(0, 20000) + "...(truncated 20000/N)"` — hợp đồng đánh dấu thống nhất `...(truncated đã-giữ/tổng)`: tử số là số ký tự **tại bước này** (các dòng log ở đây chưa redact nên mẫu số là độ dài thô).

---

## 4. Luồng dữ liệu

```
HTTP request/response đi qua service
   ▼
HttpLoggingFilter / TraceAspect capture
   │  header  → headersToJson   (bỏ header nhạy cảm)
   │  URL     → sanitizeUrl     (che tham số ký tên presigned)
   │  body    → isFileContentType ? placeholder : truncate(bytes)
   ▼
HttpLogService.save (id tự sinh)
   ▼
http_logs (submission_db) — luôn 200 nghiệp vụ, log lỗi chỉ warn
```

## 5. Bảng lỗi

| Hiện tượng | Nguyên nhân | Hành vi |
|-----------|-------------|---------|
| Lưu log thất bại | DB lỗi, bảng đầy | `log.warn`, request nghiệp vụ vẫn tiếp tục bình thường |

---

*Tài liệu này là một phần của bộ API reference trong `docs/api/docs/`. Sửa `HttpLogService` / `HttpLoggingFilter` → cập nhật file này trong cùng task.*
