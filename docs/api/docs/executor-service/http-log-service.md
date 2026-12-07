# HttpLogService — executor-service

Nơi lưu: `docs/api/docs/executor-service/http-log-service.md`

Mục đích: giải thích cách lưu log HTTP của từng lần gọi trong bước chấm, cách che header/
query nhạy cảm, cách cắt bớt body lớn và vì sao lưu log không được làm hỏng bài chấm.

---

## 1. Tổng quan

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.infra` |
| Annotation | `@Service`, `@Slf4j`, `@RequiredArgsConstructor` |
| Phụ thuộc | `HttpLogRepository`, `Gson` |
| Ai gọi | `HttpStepExecutor` (sau mỗi request) |

## 2. Hằng số

| Hằng | Giá trị | Ý nghĩa |
|---|---|---|
| `MAX_CAPTURE_CHARS` | `20_000` | Trần ký tự body/response lưu vào DB |
| `SENSITIVE_HEADERS` | authorization, cookie, set-cookie, proxy-authorization, x-api-key, x-gateway-secret | Header bị loại khỏi JSON |
| `SENSITIVE_QUERY_PARAM_PATTERN` | regex pre-signed URL (x-amz-*, signature) | Thay giá trị bằng `REDACTED` |

## 3. Các method

### 3.1 `save(HttpLog httpLog)`

Gọi `httpLogRepository.save` trong try/catch, chỉ log warn khi lỗi. Lý do: log HTTP là dữ
liệu phụ; mất một dòng log không được phép làm bước chấm `ERROR`.

### 3.2 `headersToJson(Map<String, ? extends Collection<String>> headers)`

- Lọc bỏ các header trong `SENSITIVE_HEADERS` (so sánh lowercase).
- Ghép nhiều giá trị bằng `", "`.
- Trả `null` khi không còn header nào — tránh lưu chuỗi `{}` vô nghĩa.

### 3.3 `sanitizeUrl(String url)`

Thay mọi query param thuộc nhóm pre-signed (`X-Amz-Signature`, `X-Amz-Credential`, …,
`signature`) bằng `REDACTED`, giữ tên param. URL null → null.

### 3.4 `isFileContentType(String contentType)`

Trả true cho `multipart/*`, `application/octet-stream`, `image/*`, `video/*`, `audio/*`,
`application/zip`, `application/pdf` (bỏ phần sau `;`). Dùng để quyết định không lưu body
nhị phân vào log.

### 3.5 `truncate(byte[] bytes)`

1. `null`/rỗng → `null`.
2. Decode UTF-8, chạy `sanitizeUrl`-pattern trên toàn chuỗi (body có thể chứa pre-signed URL).
3. Nếu dài hơn 20.000 ký tự: giữ 20.000 ký tự đầu + hậu tố
   `...(truncated 20000/<độ dài gốc>)`.

Quy ước hậu tố dùng chung với các chỗ cắt khác trong hệ thống (review 2026-10-11, phase
A3): `kept/input-chars-at-this-stage`; ở đây mẫu số là độ dài thô vì body chưa bị che header.

## 4. Trường hợp biên

| Tình huống | Hành vi |
|---|---|
| DB log lỗi/đầy | Warn, bước chấm vẫn chạy tiếp |
| Header trùng tên khác hoa thường | Bị lọc vì so sánh lowercase |
| Body nhị phân | Caller phải kiểm `isFileContentType` trước khi gọi `truncate` |
| Chuỗi UTF-8 bị cắt giữa ký tự | Cắt theo `String.length()` (ký tự Java), không theo byte |

## 5. Liên kết

- Ghi bởi `HttpStepExecutor` — xem `http-step-executor.md`.
- `EvidenceRedactor` che dữ liệu trong `GradingStepResult`; `HttpLogService` che dữ liệu
  trong bảng `http_logs`. Hai lớp bổ sung nhau, không thay thế nhau.

---

## Chi tiết từng hàm

### `void save(HttpLog httpLog)`

`httpLogRepository.save` trong try/catch; lỗi DB chỉ log warn `Could not save http log`.
Log HTTP là bằng chứng phụ — mất một dòng không được phép làm hỏng bước chấm.

### `String headersToJson(Map<String, ? extends Collection<String>> headers)`

| Khía cạnh | Nội dung |
|---|---|
| Input | headers (nhiều giá trị mỗi tên) |
| Output | JSON object hoặc `null` nếu rỗng sau lọc |

1. So tên header lowercase với `SENSITIVE_HEADERS` (`authorization`, `cookie`, `set-cookie`,
   `proxy-authorization`, `x-api-key`, `x-gateway-secret`).
2. Không nhạy cảm → gộp giá trị bằng `", "`.
3. Rỗng → `null` (cột JSON null thay vì `{}`).

Header lạ (ví dụ `x-auth-token`) **không** bị che — đây là log operator, không phải bằng
chứng gửi sinh viên.

### `String sanitizeUrl(String url)`

Regex `([?&](x-amz-...|signature)=)[^&\s"']*` thay bằng `$1REDACTED` — che chữ ký
presigned URL (RustFS/S3) trước khi lưu; `null` → `null`.

### `boolean isFileContentType(String contentType)`

Bỏ phần sau `;`, trim, lowercase; `true` với `multipart/*`, `application/octet-stream`,
`image/*`, `video/*`, `audio/*`, `application/zip`, `application/pdf`. Dùng để quyết định
không lưu body nhị phân vào cột text.

### `String truncate(byte[] bytes)`

| Khía cạnh | Nội dung |
|---|---|
| Input | body thô |
| Output | chuỗi UTF-8, tối đa 20.000 ký tự + marker, hoặc `null` |

1. null/rỗng → `null` (phân biệt "không có body" với "body rỗng").
2. Giải mã UTF-8, rồi **che chữ ký presigned** trong body bằng cùng regex của `sanitizeUrl`
   (link presigned có thể nằm trong JSON response).
3. Dài hơn 20.000 → cắt + `"...(truncated 20000/<độ dài>)"`; marker dùng chung với
   result-service (phase A3), mẫu số là độ dài **sau** khi che.

## Walkthrough từng câu lệnh theo source

### Khởi tạo, `save`, `headersToJson`

| Câu lệnh/khối | Ý nghĩa |
|---|---|
| `@Service`, `@RequiredArgsConstructor`, `@Slf4j` | Đăng ký bean; Lombok sinh constructor cho repository/Gson và logger. |
| `SENSITIVE_HEADERS` | Tập key lấy từ `Constant.HttpHeader` cộng literal `x-gateway-secret`; so sánh sau lowercase. |
| `save(httpLog)` | Bắt đầu try, gọi `httpLogRepository.save(httpLog)`; bản executor **không** tự gán UUID trong method này. |
| `catch (Exception e)` | Log warn và không ném lỗi DB ra caller; không bắt `Error`. |
| `headersToJson`: tạo `HashMap` | Tạo map đã lọc; iteration/JSON order không được bảo đảm. |
| `headers.forEach` | Duyệt mọi entry; không có guard cho map, key hoặc collection null. |
| `name.toLowerCase()` | Chuẩn hóa tên theo default JVM locale trước kiểm tra tập sensitive. |
| Nếu không nhạy cảm: `sanitized.put(name, String.join(", ", values))` | Giữ tên header theo nguyên spelling đầu vào và gộp các value bằng `, `. |
| Return ternary | Map rỗng → null; còn dữ liệu → JSON từ Gson. |

### `sanitizeUrl`, `isFileContentType`, `truncate`

| Câu lệnh | Ý nghĩa/nhánh |
|---|---|
| `sanitizeUrl`: null guard | Null URL trả null. |
| `matcher(url).replaceAll("$1REDACTED")` | Regex case-insensitive giữ nguyên query key và thay value nhạy cảm; các params khác không đổi. |
| `isFileContentType`: null guard | Null trả false. |
| `split(";")[0].trim().toLowerCase()` | Bỏ media-type parameters, trim và lowercase theo locale mặc định. |
| Chuỗi `startsWith`/`equals` | Đánh dấu các loại trong allowlist binary; method chỉ phân loại, không tự thay nội dung body. |
| `truncate`: null/empty guard | Không có bytes hoặc body rỗng trả null. |
| `new String(bytes, UTF_8)` | Decode toàn bộ byte array sang String trước khi giới hạn; không cắt byte thô. |
| `SENSITIVE_QUERY_PARAM_PATTERN.matcher(value).replaceAll(...)` | Redact signed URL xuất hiện trong body trước khi đo length. |
| Ternary theo `value.length() <= 20_000` | Nếu không quá trần trả chuỗi đã redact nguyên vẹn. |
| `substring(0, MAX_CAPTURE_CHARS)` + marker dùng `value.length()` | Nếu dài hơn, cắt theo UTF-16 index và marker ghi độ dài sau redaction; không bảo toàn boundary surrogate pair. |

### Khác biệt so với submission-service

Class executor-service không tạo ID khi save; caller phải cung cấp ID theo entity lifecycle. Phần sanitize header/URL/body có cùng logic, nhưng hai class là source độc lập.
