# Tài liệu chi tiết luồng API — api-gateway / UserImportController

Nơi lưu: `docs/api/docs/api-gateway/user-import-controller.md`

Mục đích: giải thích chi tiết endpoint nhập bulk tài khoản người dùng (bulk account import, UC-17) của api-gateway, bao gồm input, output, luồng xử lý, ví dụ, và mã lỗi. Viết bằng tiếng Việt.

---

## 1. Tổng quan

`UserImportController` là REST controller của service `api-gateway`, trỏ về base path `/api/v1/admin/users`. Nó cung cấp endpoint nhập hàng loạt tài khoản từ file CSV — một dòng CSV tạo một user Keycloak (sinh viên hoặc giảng viên) với mật khẩu tạm thời và bắt buộc đổi mật khẩu khi đăng nhập lần đầu (`UPDATE_PASSWORD`).

| Endpoint | Method | Mục đích | Quyền |
|----------|--------|----------|-------|
| `/api/v1/admin/users/import` | POST (multipart/form-data) | Nhập bulk tài khoản từ file CSV | Chỉ ADMIN |

**Đặc điểm quan trọng về bảo mật:**
- Endpoint **chỉ ADMIN** qua kiểm tra trong handler (`isAdmin(...)`) — gateway không có `@PreAuthorize` cho routes của mình (roles được stamp cho downstream services), nên kiểm tra này nằm ở controller để có thể kiểm tra kiểm toán.
- Việc bulk-create lecturer là lý do endpoint này chỉ admin — một `LECTURER` không bao giờ được tạo tài khoản cao hơn quyền của mình qua endpoint này.
- Giữ resource server (token cũ/stale trả `401` trước khi handler chạy) và trả các lỗi mà controller xử lý dưới dạng `ApiEnvelope`.
- CSV fields: `username, fullName, email, role?` — `role` là `STUDENT` hoặc `LECTURER` (tuỳ chọn, chấp nhận tiền tố `ROLE_`), blank có nghĩa là `STUDENT` (mặc định an toàn: quyền thấp hơn). Giá trị role không xác định làm lỗi dòng đó, không làm lỗi toàn bộ batch.

Controller giao tiếp với `UserImportService` để thực hiện logic nghiệp vụ.

---

## 2. DTO liên quan

### 2.1 `ApiEnvelope` (dto/web, record)
Thân phản hồi của endpoint.

| Trường | Kiểu | Mô tả |
|--------|------|-------|
| `status` | int | HTTP status |
| `message` | String | Thông điệp (ví dụ `"success"`, hoặc mã máy `"forbidden"`, `"validation_failed"`, `"internal_error"`) |
| `data` | Object | Dữ liệu kèm — khi thành công là `ImportSummary` |

### 2.2 `UserImportService.ImportSummary` (record, nội bộ)
Báo cáo kết quả import batch.

| Trường | Kiểu | Mô tả |
|--------|------|-------|
| `created` | `Map<String, Integer>` | Số lượng tạo thành công theo từng role (`STUDENT`, `LECTURER`) |
| `skipped` | int | Số dòng bị bỏ qua (trùng username có password, trùng email) |
| `failed` | `List<RowResult>` | Danh sách dòng thất bại |

### 2.3 `UserImportService.RowResult` (record, nội bộ)
Kết quả của một dòng CSV.

| Trường | Kiểu | Mô tả |
|--------|------|-------|
| `row` | int | Chỉ số bản ghi import bắt đầu từ 1 sau khi parser bỏ header/dòng rỗng; không nhất thiết bằng số dòng vật lý trong CSV |
| `username` | String | Tên đăng nhập |
| `role` | String | Vai trò |
| `outcome` | String | `created` / `skipped` / `failed` |
| `reason` | String | Lý do (nếu skipped/failed) |

---

## 3. Chi tiết hàm `importUsers`

**Vị trí:** `UserImportController.importUsers(...)` → `UserImportService.importUsers(...)`

**Endpoint:** `POST /api/v1/admin/users/import` (consumes `multipart/form-data`)

**Request part:**
| Part | Kiểu | Bắt buộc | Mô tả |
|------|------|----------|-------|
| `file` | `FilePart` | ✅ | File CSV nhập tài khoản |

**Header đầu vào:** `JwtAuthenticationToken` (từ Spring Security, gateway inject từ JWT)

**Luồng xử lý (Controller → Service):**

1. **Controller:**
   - Nhận `JwtAuthenticationToken authentication` và `FilePart file`.
   - Gọi `isAdmin(authentication)`:
     - Nếu `authentication == null` → `false`.
     - Lấy `Jwt jwt = authentication.getToken()`.
     - Lấy `realmAccess = jwt.getClaimAsMap("realm_access")`. Nếu null → `false`.
     - Lấy `roles = realmAccess.get("roles")`. Nếu không phải `List<?>` → `false`.
     - Chỉ giữ phần tử kiểu `String`; chấp nhận đúng `ADMIN` hoặc `ROLE_ADMIN` (so sánh phân biệt hoa thường, không trim). Role khác không cấp quyền.
   - Nếu không phải admin → trả về `ResponseEntity.status(HttpStatus.FORBIDDEN).body(ApiEnvelope.error(403, "forbidden"))`.
   - Nếu admin → gọi `userImportService.importUsers(file)`.
   - `map(summary -> ResponseEntity.ok(new ApiEnvelope(200, "success", summary)))` → trả về `200 OK` với envelope chứa `ImportSummary`.

2. **Service `UserImportService.importUsers(FilePart file)`:**
   - **Bước 1 — Kiểm tra file:** Lấy `fileName = file.filename()`. Nếu null hoặc không kết thúc bằng `.csv` (không phân biệt hoa thường) → ném `UserImportException.validationFailed()` (mã `validation_failed`, status 400).
   - **Bước 2 — Đọc bytes:** `readBytes(file)` → đọc toàn bộ nội dung file vào `byte[]`. Trong quá trình đọc, nếu tổng kích thước > `MAX_BYTES` (2 MB) → ném `UserImportException.fileTooLarge()` (mã `file_too_large`, status 400). Nếu bytes rỗng → `validationFailed()`.
   - **Bước 3 — Parse CSV:** `parseCsv(bytes)` → `List<String[]>`.
     - Giải mã UTF-8, chia dòng theo `\r?\n`, bỏ qua dòng trống.
     - Chia cột bằng `line.split(",", -1)`: dấu phẩy là delimiter thuần, cột rỗng cuối vẫn được giữ. Parser không hỗ trợ CSV quoting/escape, nên không thể biểu diễn dấu phẩy nằm bên trong tên/email bằng dấu ngoặc kép.
     - Chỉ dòng đầu tiên không rỗng được xét làm header; nếu cột đầu sau trim là `username`, `studentcode`, hoặc `code` (không phân biệt hoa thường) thì bỏ dòng đó.
     - Giới hạn `MAX_ROWS` (2000 bản ghi sau khi bỏ header và dòng rỗng). Nếu quá → `too_many_rows` (400).
   - **Bước 4 — Chạy import:** `runImport(rows)`:
     - Tạo `KeycloakAdminClient.BulkOperations admin = keycloak.bulk()` (một admin token chung cho toàn bộ batch, session memoize nó).
     - Tạo `roleCache` (map role → realm role representation), giải quyết lazy: import chỉ sinh viên không bao giờ đụng đến `ROLE_LECTURER`, nên vắng mặt hoặc không đọc được không làm abort batch.
     - Duyệt các dòng qua `Flux.fromIterable(rows).index().flatMap(..., 3)` (tối đa 3 dòng cùng lúc — tránh Keycloak đơn node trả 400/500/connection reset khi quá 10 concurrently).
     - Thu thập danh sách `RowResult`, gọi `summarize(...)` → `ImportSummary`.
   - **Bước 5 — Xử lý mỗi dòng (`importRow`):**
     - Nếu `cols.length < 3` → `failed` với lý `not_enough_columns`.
     - Chuẩn hóa `username = cols[0].trim().toLowerCase(Locale.ROOT)`. Cùng giá trị đã chuẩn hóa được dùng làm username **và mật khẩu tạm thời**. Ví dụ đầu vào `B22DCCN001` tạo username/mật khẩu ban đầu `b22dccn001` theo chính chuỗi được lower-case; mật khẩu này không phải bí mật an toàn, vì vậy tài khoản phải đổi ở lần đăng nhập đầu (`UPDATE_PASSWORD`).
     - `fullName = cols[1].trim()`, `email = cols[2].trim()`.
     - Nếu `username` hoặc `email` blank → `failed` với lý `blank_username_or_email`.
     - `role = normalizeRole(cols[3] nếu có)`. Nếu role null (giá trị không xác định) → `failed` với lý `unknown_role` (chỉ fail dòng này, không abort batch).
     - **Tra cứu trùng:**
       - `admin.findUserId(username)`: nếu tìm thấy → `completeOrSkip(...)` (xem dưới).
       - Nếu không (empty): `admin.findUserId(email)`: nếu tìm thấy → `skipped` với lý `duplicate_email`.
       - Nếu cả hai đều không tìm thấy → `roleRep(...)` (lấy realm role rep) → `createAndProvision(...)` (tạo user, đặt mật khẩu tạm = username, gán realm role).
     - Xử lý lỗi provider: nếu lỗi là `UserImportException` → ném lại (lỗi file-level). Ngược lại → `failed` với lý `provider_error`.
   - **Bước 6 — Hoàn thành hoặc bỏ qua dòng trùng (`completeOrSkip`):**
     - `admin.hasPassword(userId)`: nếu đã có password → `skipped` với lý `duplicate_username` (tài khoản từ import trước đã có password).
     - Nếu chưa có password (tài liệu bán thành công từ lần import trước bị giữa chừng) → `roleRep(...)` → `setTemporaryPassword(userId, username)` → `assignRealmRoles(userId, [rep])` → `created` (lần này là lần làm cho tài khoản có thể dùng).
   - **Bước 7 — Tạo mới và cung cấp (`createAndProvision`):**
     - Tách tên: `splitName(fullName)` → `[firstName, lastName]` (token đầu tiên là họ/family name = lastName, phần còn lại là tên = firstName). Single token fills both. Blank fills neither → caller fallback sang username cho cả hai.
     - `admin.createUser(username, email, firstName, lastName)`: realm user profile yêu cầu non-blank firstName AND lastName.
     - Nếu `createUser` trả 409 → `skipped` với lý `duplicate_username` (race condition). Nếu 400 → `failed` với lý `invalid_input`. Ngược lại → `provider_error`.
     - Nếu tạo thành công → `setTemporaryPassword(userId, username)` → nếu `applied = false` → `failed` (`weak_password`). Nếu thành công → `assignRealmRoles(userId, [roleRep])` → `created`; nếu gán role thất bại → `failed` (`role_not_assigned`, tài khoản đã có password nhưng có thể chưa có role — re-run sẽ bị skip là duplicate_username, báo cáo phải mô tả chính xác khoảng trống để sửa thủ công).
   - **Bước 8 — Tóm tắt (`summarize`):**
     - Duyệt các `RowResult`: `created` → cộng vào `created[role]`; `skipped` → tăng `skipped`; `failed` → thêm vào danh sách `failed`.
     - Trả về `ImportSummary(created, skipped, failed)`.

**Lưu ý về lỗi hàng dòng:** Lỗi hàng dòng **không làm abort toàn bộ batch** — mỗi dòng thất bại được ghi vào `failed[]`, batch tiếp tục tối đa 3 hàng đồng thời. `row` trong báo cáo là chỉ số 1-based của các record sau khi parse (header và dòng trắng đã bỏ), không phải số dòng vật lý. Lỗi đọc file, vượt dung lượng/giới hạn số record và lỗi authorization mới làm abort request. Sai extension/file rỗng/over-cap có mã 400 tương ứng; lỗi đọc stream không được map riêng nên đi vào handler tổng quát 500. Provider errors trong xử lý user được thu thành `provider_error` trong `failed[]` (HTTP 200), không dùng factory `identityProviderUnavailable()` hiện chưa được gọi. File chỉ có dòng trắng parse thành 0 record và hiện trả summary rỗng thành công.

**Ví dụ request (multipart/form-data):**
```http
POST /api/v1/admin/users/import
Authorization: Bearer <admin-jwt-token>
Content-Type: multipart/form-data

file: (file CSV)
```

**Nội dung file CSV mẫu (UTF-8; header tùy chọn; không đặt tên có dấu phẩy trong dấu ngoặc kép vì parser không hỗ trợ quoting):**
```
username,fullName,email,role
b22dckh024,Nguyen Van A,nguyenvana@example.com,STUDENT
b22dckh025,Tran Thi B,tranthib@example.com,ROLE_LECTURER
```

Cột `role` có thể bỏ hoặc để trống, khi đó mặc định `STUDENT`. `ROLE_LECTURER` được bỏ tiền tố `ROLE_` trước khi kiểm tra. Username được trim và chuyển lowercase, email chỉ trim, không tự lowercase. Các dòng không đủ 3 cột bị ghi vào `failed[]`.

**Ví dụ response (200, thành công):**
```json
{
  "status": 200,
  "message": "success",
  "data": {
    "created": { "STUDENT": 1, "LECTURER": 1 },
    "skipped": 0,
    "failed": []
  }
}
```

**Ví dụ response (200, có dòng thất bại):**
```json
{
  "status": 200,
  "message": "success",
  "data": {
    "created": { "STUDENT": 1, "LECTURER": 0 },
    "skipped": 0,
    "failed": [
      { "row": 3, "username": "badrole", "role": "INVALID", "outcome": "failed", "reason": "unknown_role" }
    ]
  }
}
```

**Ví dụ response (403, không phải admin):**
```json
{
  "status": 403,
  "message": "forbidden",
  "data": null
}
```

**Ví dụ response (400, file quá lớn):**
```json
{
  "status": 400,
  "message": "file_too_large",
  "data": null
}
```

**Ví dụ response (400, quá nhiều dòng):**
```json
{
  "status": 400,
  "message": "too_many_rows",
  "data": null
}
```

**Ví dụ response (400, không phải CSV):**
```json
{
  "status": 400,
  "message": "validation_failed",
  "data": null
}
```

**Ví dụ response khi Keycloak lỗi ở một dòng (HTTP 200):**
```json
{
  "status": 200,
  "message": "success",
  "data": {
    "created": { "STUDENT": 0, "LECTURER": 0 },
    "skipped": 0,
    "failed": [
      { "row": 1, "username": "b22dckh024", "role": "STUDENT", "outcome": "failed", "reason": "provider_error" }
    ]
  }
}
```

Mặc dù `UserImportException.identityProviderUnavailable()` tồn tại, source hiện không gọi factory này trong luồng import. Provider error khi xử lý một dòng được gom thành `failed[]` với `reason=provider_error`, không được bảo đảm trả HTTP 502.

**Ví dụ response (500, lỗi không mong muốn):**
```json
{
  "status": 500,
  "message": "internal_error",
  "data": null
}
```

---

## 4. Chú giải mã nguồn `UserImportController` theo thứ tự câu lệnh

Phần này bám từng câu lệnh thực thi trong `UserImportController.java`; không tính import, dấu ngoặc và boilerplate Lombok.

### 4.1 Khai báo lớp và handler `importUsers`

| Câu lệnh trong source | Tác dụng khi chạy |
|---|---|
| `@Slf4j` | Lombok sinh logger `log` để các exception handler ghi chẩn đoán. |
| `@RestController` | Đăng ký lớp là Spring WebFlux controller; return value được serialize/ghi vào HTTP response. |
| `@RequestMapping("/api/v1/admin/users")` | Đặt prefix cho các route trong lớp. |
| `@RequiredArgsConstructor` + `private final UserImportService userImportService` | Lombok sinh constructor nhận service final; Spring inject service này, controller không tự tạo service. |
| `@PostMapping(value = "/import", consumes = "multipart/form-data")` | Đăng ký POST `/api/v1/admin/users/import` và chỉ nhận request có content type multipart phù hợp. |
| Tham số `JwtAuthenticationToken authentication` | Spring Security cung cấp authentication hiện tại; request không có authentication hợp lệ bị chặn trước handler theo resource-server config. |
| `@RequestPart("file") FilePart file` | Lấy multipart part tên `file` dưới dạng reactive `FilePart`; thiếu part hoặc body không giải mã được có thể đi tới `ServerWebInputException` handler. |
| `if (!isAdmin(authentication))` | Gọi helper kiểm tra claim realm role trước khi gọi service; mọi kết quả false đi nhánh 403. |
| `Mono.just(ResponseEntity.status(FORBIDDEN)...body(ApiEnvelope.error(...)))` | Bọc envelope 403 trong `Mono` để giữ kiểu trả reactive; service không được gọi, nên không có thao tác Keycloak. |
| `return userImportService.importUsers(file)` | Chuyển trách nhiệm đọc/parse/import file sang service; kết quả vẫn là `Mono` nên việc đọc stream không bị chặn đồng bộ tại handler. |
| `.map(summary -> ResponseEntity.ok(new ApiEnvelope(200, "success", summary)))` | Chỉ khi service phát summary thành công mới dựng HTTP 200/envelope; lỗi reactive không bị biến thành success ở `map` mà được xử lý bằng exception handler tương ứng. |

### 4.2 Helper `isAdmin`

| Câu lệnh trong source | Tác dụng và nhánh |
|---|---|
| `if (authentication == null) return false` | Chặn input null; không truy cập token. |
| `Jwt jwt = authentication.getToken()` | Lấy JWT đã được Spring xác thực, không tự parse chuỗi token trong helper. |
| `jwt.getClaimAsMap("realm_access")` | Đọc claim Keycloak `realm_access` dưới dạng map. |
| `if (realmAccess == null) return false` | Claim thiếu/null thì fail-closed. |
| `Object roles = realmAccess.get("roles")` | Đọc giá trị `roles` nhưng chưa giả định type. |
| `if (!(roles instanceof List<?> list)) return false` | Chỉ tiếp tục nếu claim thực sự là list; string/null/object khác đều bị từ chối. |
| `.stream().filter(String.class::isInstance)` | Bỏ phần tử không phải chuỗi thay vì ép kiểu gây `ClassCastException`. |
| `.map(role -> ...startsWith("ROLE_") ? substring(...) : role)` | Chuẩn hóa từng role: chỉ bỏ đúng prefix `ROLE_` ở đầu; không trim và không đổi hoa/thường. |
| `.anyMatch("ADMIN"::equals)` | Cấp quyền khi có ít nhất một role sau chuẩn hóa bằng chính xác `ADMIN`; các role khác không đủ. |

### 4.3 Ba exception handler

| Hàm / câu lệnh | Tác dụng |
|---|---|
| `handleUserImport`: `if (ex.getCause() != null)` | Chỉ log warning kèm cause khi exception có nguyên nhân; không đưa cause ra client. |
| `log.warn("user import failed: {}", ex.code(), ex.getCause())` | Ghi machine code và cause để vận hành tìm lỗi provider/file. |
| `ResponseEntity.status(ex.status()).body(ApiEnvelope.error(ex.status(), ex.code()))` | Dùng status/code do `UserImportException` mang theo; response body vẫn là envelope. |
| `handleUnexpected`: `log.error(..., ex)` | Ghi stack trace đầy đủ cho lỗi ngoài dự kiến. |
| `ResponseEntity.status(INTERNAL_SERVER_ERROR).body(ApiEnvelope.error(..., "internal_error"))` | Không lộ exception message; trả 500 với machine code ổn định. |
| `handleUnreadableBody`: `ResponseEntity.status(BAD_REQUEST)...` | Chuẩn hóa lỗi bind/đọc multipart được Spring báo là `ServerWebInputException` thành 400 `validation_failed`; handler không tự kiểm tra nội dung file. |

## 5. Các `@ExceptionHandler` trong controller

| Handler | Xử lý |
|---------|-------|
| `handleUserImport(UserImportException ex)` | Trả về envelope với `status = ex.status()`, `message = ex.code()`. Cause được log để chẩn đoán, không gửi tới client. |
| `handleUnexpected(Exception ex)` | Safety net: log error, trả về `internal_error`, status 500 — để envelope shape vẫn được bảo toàn. |
| `handleUnreadableBody(ServerWebInputException ex)` | Trả về `validation_failed`, status 400 (multipart không đọc được / thiếu part `file`). |

---

## 5. Mã lỗi tóm tắt

| Mã | Nguyên nhân | Ném từ |
|----|-------------|--------|
| 403 | Không phải ADMIN | `isAdmin(...)` → controller trả về trực tiếp |
| 400 | File không phải CSV / bytes rỗng | `UserImportException.validationFailed()` |
| 400 | Thiếu part `file` hoặc multipart không đọc được ở bước bind | `handleUnreadableBody` |
| 500 | Lỗi khi stream nội dung file không thuộc `UserImportException` | `handleUnexpected` |
| 400 | File quá lớn (> 2 MB) | `UserImportException.fileTooLarge()` |
| 400 | Quá nhiều dòng (> 2000) | `UserImportException.tooManyRows()` |
| 200 + `failed[]` | Lỗi gọi Keycloak trong xử lý một dòng | `UserImportService.importRow` → `provider_error`; factory `identityProviderUnavailable()` hiện không được gọi |
| 200 (có `failed[]`) | Một số dòng CSV lỗi (role không xác định, provider lỗi, ...) | `UserImportService` — dòng thất bại được đưa vào báo cáo, batch tiếp tục |

---

## 6. Luồng dữ liệu từ đầu đến cuối (ví dụ admin nhập bulk tài khoản)

```
Admin (FE)
   │ POST /api/v1/admin/users/import
   │    Authorization: Bearer <admin-jwt>
   │    Content-Type: multipart/form-data
   │    file: users.csv (username,fullName,email,role)
   ▼
api-gateway: UserImportController.importUsers()
   │ 1. Nhận JwtAuthenticationToken, FilePart file
   │ 2. Gọi isAdmin(authentication) → kiểm tra realm_access.roles có "ADMIN"
   │ 3. Nếu không phải admin → trả về 403 {forbidden}
   │ 4. Gọi UserImportService.importUsers(file)
   ▼
UserImportService.importUsers()  (@Service)
   │ 5. Kiểm tra file tên kết thúc .csv, không rỗng, ≤ 2MB, ≤ 2000 dòng
   │ 6. parseCsv → danh sách dòng (bỏ qua header, dòng trống)
   │ 7. Duyệt từng dòng (tối đa 3 cùng lúc):
   │    - username = trim + lowercase(Locale.ROOT); fullName/email được trim, email không tự lowercase
   │    - Kiểm tra blank → failed
   │    - Kiểm tra role (STUDENT/LECTURER, optional ROLE_ prefix) → failed nếu không xác định
   │    - findUserId(username) → có: completeOrSkip (đã có password → skipped duplicate_username; chưa có password → đặt temporary password + gán role → created)
   │    - findUserId(email) → có → skipped duplicate_email
   │    - Không tìm thấy cả hai → createUser → setTemporaryPassword (=username) → assignRealmRoles → created
   │    - Lỗi hàng dòng → failed (không abort batch)
   │ 8. summarize → ImportSummary{created, skipped, failed}
   │ 9. Trả về ImportSummary
   ▼
UserImportController.importUsers()
   │ 10. Trả về 200 OK { status: 200, message: "success", data: ImportSummary }
   ▼
FE hiển thị báo cáo import (số tạo theo role, số bỏ qua, số thất bại kèm lý do)
```

---

*Tài liệu này được đối chiếu với source hiện tại.*
