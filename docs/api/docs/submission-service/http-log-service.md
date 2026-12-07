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
4. Lớn hơn → trả `value.substring(0, 20000) + "...(truncated 20000/N)"` — hợp đồng đánh dấu thống nhất `...(truncated đã-giữ/tổng)`: độ dài dùng để cắt/ghi marker được đo trên `value` sau bước thay query-param nhạy cảm.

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

## 6. Walkthrough từng câu lệnh theo source

### Field, `save`, `headersToJson`

| Câu lệnh/khối | Ý nghĩa thực thi |
|---|---|
| `@Service`, `@RequiredArgsConstructor`, `@Slf4j` | Đăng ký bean; Lombok sinh constructor cho repository/Gson và logger. |
| `MAX_CAPTURE_CHARS = 20_000` | Giới hạn theo `String.length()` sau decode/redaction, không phải byte. |
| `SENSITIVE_HEADERS = Set.of(...)` | Tập tên lowercase chính xác được loại; header không nằm trong tập không bị che bởi method này. |
| `Pattern.compile("(?i)...")` | Biên dịch regex không phân biệt hoa thường cho các query key S3 và `signature`; group 1 giữ key + dấu `=` để replacement giữ tên param. |
| `save(httpLog)`: `try` | Bao cả tạo ID và repository save. |
| `httpLog.setId(UUID.randomUUID())` | Ghi ID mới, ghi đè ID caller truyền vào. |
| `httpLogRepository.save(httpLog)` | Persist entity; kết quả repository không được dùng. |
| `catch (Exception e)` + `log.warn` | Nuốt lỗi save để logging không làm hỏng luồng nghiệp vụ; không catch Error. |
| `headersToJson`: `new HashMap<>()` | Dựng map đã lọc; không bảo đảm thứ tự field JSON. |
| `headers.forEach(...)` | Duyệt từng tên và collection value; input null không được guard. |
| `name.toLowerCase()` + `SENSITIVE_HEADERS.contains` | So tên không phân biệt hoa thường theo default JVM locale; nếu match thì không put. |
| `String.join(", ", values)` | Ghép đa trị bằng dấu phẩy/khoảng trắng. |
| `sanitized.isEmpty() ? null : gson.toJson(sanitized)` | Không còn header thì trả null; nếu có thì serialize object map bằng Gson. |

### `sanitizeUrl`, `isFileContentType`, `truncate`

| Câu lệnh | Ý nghĩa/nhánh |
|---|---|
| `sanitizeUrl`: `url == null` | Trả null ngay, không tạo matcher. |
| `pattern.matcher(url).replaceAll("$1REDACTED")` | Với mỗi query param khớp regex, giữ nguyên tên/key separator từ group 1 và thay value tới `&`, whitespace, quote hoặc apostrophe bằng `REDACTED`. |
| `isFileContentType`: null guard | Null content type được xem là không phải file (`false`). |
| `contentType.split(";")[0]` | Loại bỏ tham số media type sau dấu chấm phẩy (ví dụ charset). |
| `.trim().toLowerCase()` | Chuẩn hóa phần media type theo locale mặc định. |
| Các `startsWith`/`equals` kết hợp `||` | Chỉ các prefix/exact type liệt kê mới thành true; các loại binary khác không tự động được nhận diện. |
| `truncate`: `bytes == null || bytes.length == 0` | Null và mảng byte rỗng cùng trả null. |
| `new String(bytes, UTF_8)` | Decode bytes thành String; byte sequence UTF-8 lỗi được xử lý theo decoder String constructor, không ném validation riêng. |
| regex `replaceAll` | Redact các signed query params trong body trước khi tính độ dài/cắt. |
| `value.length() <= MAX_CAPTURE_CHARS ? value : ...` | Chuỗi sau redaction không vượt trần thì trả nguyên. |
| `substring(0, MAX_CAPTURE_CHARS)` + marker chứa `value.length()` | Cắt theo chỉ số UTF-16 của String tại 20.000 và ghi tổng độ dài sau redaction; có thể cắt giữa surrogate pair. |

### Đặc điểm riêng bản submission-service

`save` ở service này tự gán `UUID.randomUUID()` trước khi gọi repository; bản executor-service có cùng tên helper nhưng không tự gán ID. Không suy rộng hành vi giữa hai class cùng tên.
