# ChangePasswordController — đổi mật khẩu tự phục vụ

Source đối chiếu:

- `src-services/api-gateway/src/main/java/vn/edu/ptit/web_grading_system/api_gateway/web/ChangePasswordController.java`
- `.../web/ChangePasswordRequest.java`, `ApiEnvelope.java`
- `.../service/PasswordChangeService.java`, `ChangePasswordException.java`

## 1. Route, điều kiện bật và bảo mật

| Thuộc tính | Giá trị |
|---|---|
| Method/path | `POST /api/v1/account/change-password` |
| Request | JSON `ChangePasswordRequest` |
| Success | HTTP 204, body rỗng |
| Failure | JSON `ApiEnvelope(status,message,data)` |
| Bật/tắt | Controller chỉ đăng ký khi `rate-limit.enabled=true` |
| Bearer token | Không bắt buộc; route có security chain riêng để token cũ không chặn màn hình buộc đổi mật khẩu |

Nếu `rate-limit.enabled` false hoặc không khai báo, controller không tồn tại trong application context nên route thường trả 404. Điều kiện bật này **không có nghĩa** controller đã tự rate-limit: code hiện tại không gọi limiter. Chỉ bật public endpoint sau khi hạ tầng chống brute force phù hợp được cấu hình.

Thứ tự service được thiết kế chống user enumeration: xác thực password hiện tại trước khi lookup tài khoản; sai password và không tìm thấy username cùng trả `current_password_invalid`.

## 2. Cấu trúc dữ liệu

### 2.1 Request `ChangePasswordRequest`

| Field JSON | Kiểu | Bắt buộc | Mục đích |
|---|---|---|---|
| `username` | string | Có, `@NotBlank` | Username hoặc email mà Keycloak cho phép dùng để đăng nhập |
| `currentPassword` | string | Có, `@NotBlank` | Mật khẩu hiện tại để xác minh |
| `newPassword` | string | Có, `@NotBlank` | Mật khẩu thay thế, kiểm tra theo policy của realm |

Không có min/max length khai báo trong record. Policy mật khẩu mới do Keycloak quyết định. Service cũng tự kiểm tra blank để không phụ thuộc riêng vào Bean Validation.

```json
{
  "username": "b22dckh024",
  "currentPassword": "<mat-khau-hien-tai>",
  "newPassword": "<mat-khau-moi-theo-policy-realm>"
}
```

Không ghi mật khẩu thật vào log, tài liệu chia sẻ hoặc shell history.

### 2.2 Response `ApiEnvelope`

Record có đúng ba field; không có `error` field:

| Field | Kiểu | Ý nghĩa |
|---|---|---|
| `status` | integer | HTTP status được lặp lại trong body |
| `message` | string | Mã máy để FE ánh xạ i18n, không phải câu hiển thị trực tiếp |
| `data` | object/null | `null` trong các lỗi hiện có |

Success 204 không có body/envelope. Ví dụ lỗi:

```json
{"status":400,"message":"current_password_invalid","data":null}
```

## 3. `changePassword(request)` — chi tiết từng bước

1. Spring bind JSON thành `ChangePasswordRequest` và validate `@NotBlank` do tham số controller có `@Valid`. Controller trả kiểu reactive `Mono<ResponseEntity<Void>>`.
2. Gọi `PasswordChangeService.changePassword(request)`.
3. Service tự kiểm tra `username`, `currentPassword`, `newPassword` bằng `StringUtils.hasText`. Thiếu/blank → `validation_failed` (400).
4. `verifyCurrentPassword(request)` gọi Keycloak `verifyPassword(username,currentPassword)` **trước mọi user lookup**.
   - Error từ provider được đổi thành `identity_provider_unavailable` (502).
   - Kết quả `false` → `current_password_invalid` (400).
   - `true` → mới gọi `lookupAndReset`.
5. `lookupAndReset` gọi `findUserId(username)`.
   - Provider error → `identity_provider_unavailable` (502).
   - `Mono.empty()` (không có username) → `current_password_invalid` (400), cùng mã với password sai.
   - Có user ID → gọi `resetPassword(userId,newPassword)`.
6. Nếu Keycloak trả `applied=false`, password mới vi phạm policy → `weak_password` (400). Nếu true, service trả `Mono.empty()`.
7. Controller `.then(...)` chỉ phát `ResponseEntity.noContent()` sau khi Mono service hoàn thành; HTTP 204 không chứa nội dung nào.

### Ví dụ request thành công

```http
POST /api/v1/account/change-password
Content-Type: application/json

{"username":"b22dckh024","currentPassword":"<current>","newPassword":"<new-policy-compliant>"}
```

Response: `204 No Content`.

## 4. Exception handlers

| Handler | Input/error | Output |
|---|---|---|
| `handleChangePassword(ChangePasswordException)` | Lỗi nghiệp vụ/service có code và status đã định nghĩa | HTTP `ex.status()`, body `{status,message:ex.code(),data:null}`; cause chỉ log |
| `handleValidation(HandlerMethodValidationException)` | Validation handler arguments | 400 + `validation_failed` |
| `handleUnreadableBody(ServerWebInputException)` | JSON không đọc được, body thiếu/sai shape | 400 + `validation_failed` |
| `handleUnexpected(Exception)` | Lỗi không dự kiến | log stacktrace phía server; 500 + `internal_error` |
| `validationFailed()` private static | Tạo response validation đồng nhất | 400 + `validation_failed` |

## 5. Mã phản hồi

| HTTP | `message` | Điều kiện |
|---:|---|---|
| 204 | Không có body | Đổi mật khẩu thành công |
| 400 | `current_password_invalid` | Password hiện tại sai **hoặc** username không tồn tại |
| 400 | `weak_password` | Keycloak từ chối password mới theo realm policy |
| 400 | `validation_failed` | Field blank/thiếu, JSON malformed hoặc body không hợp lệ |
| 502 | `identity_provider_unavailable` | Keycloak không truy cập được trong verify/lookup/reset |
| 500 | `internal_error` | Lỗi ngoài các nhóm dự kiến |
| 404 | Không có response DTO bảo đảm | Controller không được đăng ký khi `rate-limit.enabled` false; routing tùy gateway config |

## 6. Mã nguồn hỗ trợ và data-flow

- `ChangePasswordRequest.of(username,currentPassword,newPassword)`: factory đặt tên; Jackson vẫn bind canonical record constructor. Không có normalize/trim password trong DTO.
- `ApiEnvelope.error(HttpStatus,message)`: chuyển `HttpStatus.value()` thành integer, luôn đặt `data=null`.
- `PasswordChangeService.changePassword`: validate lần hai rồi gọi `verifyCurrentPassword`.
- `verifyCurrentPassword`: xác thực hiện tại, map provider exception, chỉ password đúng mới đi tiếp.
- `lookupAndReset`: lookup tài khoản rồi reset; `switchIfEmpty` được đặt sau `onErrorMap` để phân biệt provider error với username vắng mặt.
- Controller không trả `userId`, password, Keycloak token hoặc admin response về trình duyệt.

```text
Browser
  └─ POST JSON {username,currentPassword,newPassword}
       └─ ChangePasswordController.changePassword
            └─ PasswordChangeService.changePassword
                 ├─ blank? → 400 validation_failed
                 └─ verifyPassword(username,currentPassword)
                      ├─ provider lỗi → 502 identity_provider_unavailable
                      ├─ false → 400 current_password_invalid
                      └─ true → findUserId(username)
                           ├─ empty → 400 current_password_invalid
                           └─ id → resetPassword(id,newPassword)
                                ├─ provider lỗi → 502 identity_provider_unavailable
                                ├─ applied=false → 400 weak_password
                                └─ applied=true → 204 No Content
```

## 7. Walkthrough từng câu lệnh trong Controller và Service

### 7.1 Khai báo và handler `ChangePasswordController.changePassword`

| Source | Tác dụng |
|---|---|
| `@RestController`, `@RequestMapping("/api/v1/account")` | Đăng ký handler MVC và prefix route. |
| `@ConditionalOnProperty(prefix="rate-limit", name="enabled", havingValue="true")` | Chỉ tạo bean khi property bằng chuỗi `true`; đây là điều kiện tồn tại của route, không triển khai rate limiter. |
| `@RequiredArgsConstructor` + field `private final PasswordChangeService` | Lombok sinh constructor để Spring inject service. |
| `@PostMapping("/change-password")` | Đăng ký POST endpoint dưới prefix. |
| `@Valid @RequestBody ChangePasswordRequest request` | Spring đọc JSON thành record và chạy validation constraints trước thân hàm. |
| `passwordChangeService.changePassword(request)` | Bắt đầu reactive service flow; lỗi từ Mono vẫn là lỗi, không bị catch trong handler. |
| `.then(Mono.fromSupplier(() -> ResponseEntity.noContent().build()))` | Chờ upstream Mono hoàn tất rồi mới tạo ResponseEntity 204. `then` bỏ giá trị upstream; nếu upstream lỗi thì supplier không chạy và exception handlers nhận lỗi. |

### 7.2 Các handler lỗi và `validationFailed()`

| Source statement | Tác dụng |
|---|---|
| `handleChangePassword`: `if (ex.getCause() != null)` | Chỉ log khi có provider cause; lỗi nghiệp vụ không có cause thì không ghi warning này. |
| `log.warn(..., ex.code(), ex.getCause())` | Giữ cause trong log để chẩn đoán; response chỉ lộ machine code. |
| `ResponseEntity.status(ex.status()).body(ApiEnvelope.error(...))` | Dùng status/code gắn trên exception; lỗi không chuyển thành success response. |
| `handleValidation(...)` → `return validationFailed()` | Không tự dựng detail từ exception; chuẩn hóa Bean Validation handler error về cùng factory. |
| `handleUnreadableBody(...)` → `return validationFailed()` | JSON thiếu/sai shape đi cùng mã 400 `validation_failed`. |
| `handleUnexpected`: `log.error(..., ex)` | Ghi stack trace server-side cho lỗi ngoài dự kiến. |
| `ResponseEntity.status(INTERNAL_SERVER_ERROR)...` | Trả 500 envelope với code cố định `internal_error`; không gửi exception message. |
| `validationFailed()` tạo `ResponseEntity.status(BAD_REQUEST)` | Chọn HTTP 400. |
| `.body(ApiEnvelope.error(BAD_REQUEST, "validation_failed"))` | Tạo body `{status:400,message:"validation_failed",data:null}`; factory chuyển enum status thành số nguyên. |

### 7.3 `PasswordChangeService.changePassword`

| Câu lệnh | Tác dụng/nhánh |
|---|---|
| `StringUtils.hasText(request.username())` | Kiểm tra username khác null/rỗng/whitespace. |
| Các điều kiện `currentPassword()` và `newPassword()` | Áp cùng phép kiểm tra cho hai mật khẩu; dùng `||` nên gặp field đầu tiên blank thì các biểu thức sau có thể short-circuit. |
| Nhánh `return Mono.error(validationFailed())` | Trả lỗi reactive 400, không gọi Keycloak. Đây là kiểm tra phòng thủ bổ sung ngoài `@Valid`. |
| `return verifyCurrentPassword(request)` | Chỉ khi ba field đều có text mới bắt đầu verify; method trả Mono rỗng khi hoàn tất thành công. |

### 7.4 `verifyCurrentPassword(request)`

| Operator/câu lệnh | Tác dụng/nhánh |
|---|---|
| `keycloak.verifyPassword(username,currentPassword)` | Xác thực credential hiện tại trước khi tra user ID; thứ tự này ngăn dò username. |
| `.onErrorMap(error -> identityProviderUnavailable(error))` | Đổi provider failure thành exception nghiệp vụ 502; kết quả boolean không bị đổi. |
| `.flatMap(correct -> ...)` | Chờ boolean rồi chọn nhánh bất đồng bộ. |
| `correct ? lookupAndReset(request) : Mono.error(currentPasswordInvalid())` | `true` mới cho tra cứu/reset; `false` tạo cùng lỗi 400 cho mọi username. |

### 7.5 `lookupAndReset(request)`

| Operator/câu lệnh | Tác dụng/nhánh |
|---|---|
| `keycloak.findUserId(username)` | Tra user sau khi chứng minh được mật khẩu hiện tại; kết quả là Mono có thể rỗng. |
| `.onErrorMap(...)` | Chuyển lỗi provider thành 502 trước khi xử lý empty. |
| `.switchIfEmpty(Mono.defer(...currentPasswordInvalid()))` | Chỉ xử lý Mono rỗng (username không có) thành cùng lỗi sai password; `defer` tạo lỗi tại lúc subscription và vị trí sau `onErrorMap` giữ nguyên lỗi provider đã map. |
| `.flatMap(userId -> keycloak.resetPassword(...))` | Chỉ khi tìm được ID mới gọi reset mật khẩu mới. |
| `.onErrorMap(...)` trên reset | Chuyển lỗi gọi provider/reset thành 502. |
| `.flatMap(applied -> applied ? Mono.empty() : Mono.error(weakPassword()))` | `true` hoàn tất rỗng để controller phát 204; `false` nghĩa policy Keycloak từ chối password và phát lỗi 400. |

### 7.6 DTO factory và envelope helper

| Source | Tác dụng |
|---|---|
| `ChangePasswordRequest.of(username,currentPassword,newPassword)` | Factory đặt tên gọi canonical record constructor với đúng thứ tự ba field; không trim/hash/normalize password. Jackson không cần gọi factory mà bind record constructor. |
| `new ApiEnvelope(status.value(), message, null)` trong `ApiEnvelope.error` | Chuyển `HttpStatus` thành integer cho field `status`, giữ machine code và đặt `data=null`; helper không tự tạo ResponseEntity hay đổi HTTP status line. |
