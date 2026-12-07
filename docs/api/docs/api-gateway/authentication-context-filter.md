# AuthenticationContextFilter — dữ liệu danh tính từ gateway tới microservice

Source: `src-services/api-gateway/src/main/java/vn/edu/ptit/web_grading_system/api_gateway/filter/AuthenticationContextFilter.java` và `config/GatewayTrustProperties.java`.

Đây là `GlobalFilter` của Spring Cloud Gateway, không phải endpoint/controller. Filter chỉ chuyển tiếp danh tính từ JWT đã được Spring Security xác thực thành các header tin cậy cho service phía sau.

## 1. Hợp đồng dữ liệu

### JWT claims được đọc

| Claim | Kiểu mong đợi | Dùng để |
|---|---|---|
| `sub` | string UUID | `X-User-Id` |
| `email` | string/null | `X-User-Email` |
| `firstName` | string/null | `X-User-FirstName` |
| `lastName` | string/null | `X-User-LastName` |
| `realm_access.roles` | collection string | giao với allowlist để tạo `X-User-Roles` |

Ví dụ claim cần thiết:

```json
{
  "sub": "2be57808-9203-4150-8f29-19aecbe9f725",
  "email": "gv002@ptit.edu.vn",
  "firstName": "Nguyen Van",
  "lastName": "An",
  "realm_access": {"roles": ["ROLE_LECTURER", "offline_access", "ROLE_STUDENT"]}
}
```

### Header được strip và header được tạo

Filter xóa **đúng sáu header** từ request inbound trước mọi nhánh xử lý: `X-User-Id`, `X-User-Email`, `X-User-FirstName`, `X-User-LastName`, `X-User-Roles`, `X-Gateway-Secret`. Sau khi xác thực JWT và có trust secret, filter tạo lại bốn header identity + secret, và tạo `X-User-Roles` chỉ khi ít nhất một role qua allowlist.

Cấu hình hiện tại trong `application.yaml`:

```yaml
gateway:
  security:
    secret: ${GATEWAY_TRUSTED_SECRET:}
    allowed-roles: ${GATEWAY_ALLOWED_ROLES:ROLE_LECTURER,ROLE_STUDENT}
```

Role được so khớp chính xác, sau khi trim; không uppercase, không bỏ `ROLE_`, không sort. Với claim mẫu trên, header ra là `X-User-Roles: ROLE_LECTURER,ROLE_STUDENT` theo thứ tự sau lọc; `offline_access` bị bỏ.

## 2. Hàm `filter(exchange, chain)`

Kiểu vào: `ServerWebExchange`, `GatewayFilterChain`. Kiểu ra: `Mono<Void>`.

1. Tạo bản sao request và xóa sáu header tin cậy nói trên. Xóa trước khi đọc principal để client không thể cài danh tính giả kể cả request không có JWT.
2. Đọc `exchange.getPrincipal()`, chỉ giữ `JwtAuthenticationToken`, rồi lấy `Jwt` đã validate.
3. Không có JWT principal → dùng exchange đã strip và tiếp tục `chain.filter`.
4. Có JWT principal → gọi `withIdentity(cleaned, jwt)`.
5. Chuyển exchange phù hợp xuống gateway route/backend qua `chain.filter`.

Ví dụ client cố giả mạo:

```http
GET /api/v1/classes
Authorization: Bearer <JWT>
X-User-Id: 00000000-0000-0000-0000-000000000000
X-User-Roles: ROLE_ADMIN
X-Gateway-Secret: attacker-value
```

Các header giả bị loại. Backend nhận danh tính lấy từ claim JWT đã xác minh, không nhận giá trị client tự gửi.

## 3. Hàm `withIdentity(exchange, jwt)`

1. Đọc `properties.secret()` từ record `GatewayTrustProperties`.
2. Nếu secret null/rỗng/blank, `AtomicBoolean SECRET_WARNED` bảo đảm log lỗi tối đa một lần. Trả exchange đã strip, không inject bất cứ header identity/trust nào. Request vẫn đi tiếp qua Gateway chain; protected backend sẽ từ chối vì thiếu trust header.
3. Đọc `sub`, `email`, `firstName`, `lastName` từ JWT.
4. Gán các header:
   - UUID subject → `X-User-Id`; nếu claim null thì chuỗi rỗng.
   - email → `X-User-Email`; null thành chuỗi rỗng.
   - firstName → `X-User-FirstName`; null thành chuỗi rỗng.
   - lastName → `X-User-LastName`; null thành chuỗi rỗng.
   - secret cấu hình → `X-Gateway-Secret`.
5. Gọi `allowedRealmRoles(jwt)`. Nếu trả chuỗi khác null, gán `X-User-Roles`; nếu null thì **bỏ hẳn header**, không gửi giá trị rỗng.
6. Tạo exchange mới mang request headers đã thay thế.

## 4. Hàm `allowedRealmRoles(jwt)`

Kiểu vào: `Jwt`. Kiểu ra: chuỗi role ngăn cách bằng dấu phẩy hoặc null.

1. Đọc `allowedRoles` từ `GatewayTrustProperties`. Null/rỗng → null.
2. Đọc claim `realm_access` thành `Map<String,Object>`. Thiếu/sai shape → null.
3. Đọc `roles`; phải là `Collection<?>`. Kiểu khác → null.
4. Chỉ lấy phần tử kiểu String, trim từng role, giữ role nằm trong allowlist **exact match**, loại trùng bằng `distinct()` (thứ tự stream được giữ).
5. Không còn role nào → null; còn role → `String.join(",", matched)`.

Ví dụ:

```text
realm_access.roles = ["ROLE_LECTURER", "offline_access", " ROLE_STUDENT ", "ROLE_LECTURER"]
allowedRoles       = ["ROLE_LECTURER", "ROLE_STUDENT"]
result             = "ROLE_LECTURER,ROLE_STUDENT"
```

## 5. Thứ tự filter và fail-closed

`getOrder()` trả `0`. Spring Security filter chain chạy ở `-100`, nên khi `filter` đọc principal, token đã được xác thực. Nếu `GATEWAY_TRUSTED_SECRET` không được cấu hình, downstream không nhận identity headers và sẽ trả 401 cho route yêu cầu trust; filter không tự trả 401 cho mọi route vì public/probe route vẫn có thể tiếp tục.

Role allowlist hiện mặc định `ROLE_LECTURER,ROLE_STUDENT`; ADMIN không được forward theo cấu hình này trừ khi cấu hình allowlist đổi. Điều này độc lập với `UserImportController`, nơi ADMIN được đọc trực tiếp từ JWT trong gateway handler.

## 6. Ví dụ dữ liệu end-to-end

```text
Input request:
  Authorization: Bearer <JWT đã xác thực>
  X-User-Id: attacker-value                    (inbound, bị strip)
  X-User-Roles: ROLE_ADMIN                     (inbound, bị strip)
  X-Gateway-Secret: attacker-value              (inbound, bị strip)

JWT:
  sub = 2be57808-9203-4150-8f29-19aecbe9f725
  email = gv002@ptit.edu.vn
  firstName = Nguyen Van
  lastName = An
  realm_access.roles = [ROLE_LECTURER, offline_access]

GatewayTrustProperties:
  secret = <GATEWAY_TRUSTED_SECRET>
  allowedRoles = [ROLE_LECTURER, ROLE_STUDENT]

Backend request:
  X-User-Id: 2be57808-9203-4150-8f29-19aecbe9f725
  X-User-Email: gv002@ptit.edu.vn
  X-User-FirstName: Nguyen Van
  X-User-LastName: An
  X-User-Roles: ROLE_LECTURER
  X-Gateway-Secret: <GATEWAY_TRUSTED_SECRET>
```

## 7. Giới hạn và lưu ý triển khai

- Không có DTO/body/HTTP response do filter tạo; request headers là hợp đồng dữ liệu.
- Claim `firstName`/`lastName` không có thì backend nhận chuỗi rỗng. Việc Keycloak đưa hai claim này vào access token phải được cấu hình riêng; không phải claim OIDC chuẩn mà filter tự suy ra.
- Role sai kiểu hoặc không nằm allowlist bị loại; filter không trả lỗi thay cho service.
- Filter chỉ strip sáu tên header đã nêu, không có wildcard xóa mọi header bắt đầu bằng `X-User-`. Không dùng tên header khác để truyền dữ liệu nhạy cảm.
- Secret là shared trust boundary: backend chỉ tin `X-User-*` sau khi `X-Gateway-Secret` hợp lệ; không gửi secret cho browser/client.

## 8. Walkthrough mã nguồn theo từng câu lệnh

Các biểu thức dưới đây đi theo đúng thứ tự trong `AuthenticationContextFilter.java`; import, dấu ngoặc và dòng trống không có thao tác runtime nên không tách riêng.

### 8.1 Khai báo field và `filter`

| Câu lệnh | Tác dụng |
|---|---|
| `@Component`, `@RequiredArgsConstructor`, `@Slf4j` | Đăng ký filter bean; Lombok sinh constructor cho field `properties` và logger `log`. |
| Sáu `private static final String HEADER_*` | Định nghĩa chính xác các tên header mà filter xóa/tạo; constant tránh gõ lệch literal giữa hai đoạn. |
| `AtomicBoolean SECRET_WARNED = new AtomicBoolean(false)` | Tạo cờ dùng chung giữa request/thread để log secret thiếu chỉ một lần trong process; `compareAndSet` bên dưới là thao tác atomic. |
| `private final GatewayTrustProperties properties` | Giữ cấu hình đã bind từ `gateway.security`. |
| `exchange.getRequest().mutate()` | Bắt đầu builder từ request inbound; chưa sửa request gốc trực tiếp. |
| `.headers(headers -> { headers.remove(...) ... })` | Xóa lần lượt sáu header client có thể giả mạo. Xóa chạy vô điều kiện, trước khi biết request có JWT hay không. |
| `.build()` | Hoàn tất request mới đã strip. |
| `exchange.mutate().request(stripped).build()` | Tạo exchange `cleaned` mang request sạch; các nhánh sau đều dùng exchange này, không quay lại request inbound. |
| `cleaned.getPrincipal()` | Nhận principal bất đồng bộ từ exchange/Spring Security dưới dạng `Mono`. |
| `.filter(principal -> principal instanceof JwtAuthenticationToken)` | Giữ lại đúng principal JWT; principal anonymous/khác type làm Mono rỗng. |
| `.cast(JwtAuthenticationToken.class)` | Chuyển kiểu sau khi predicate đảm bảo type; tránh cast principal không phải JWT. |
| `.map(jwtAuth -> withIdentity(cleaned, jwtAuth.getToken()))` | Với JWT, đồng bộ tạo exchange mới từ **cleaned** và JWT đã được xác thực; không lấy claims từ header client. |
| `.defaultIfEmpty(cleaned)` | Khi không có principal JWT, dùng exchange đã strip và không thêm identity. |
| `.flatMap(chain::filter)` | Gọi gateway chain đúng một lần với exchange đã strip hoặc đã được gateway đóng dấu; trả `Mono<Void>` của downstream. |

### 8.2 `withIdentity(exchange, jwt)`

| Câu lệnh | Tác dụng/nhánh |
|---|---|
| `String secret = properties.secret()` | Đọc shared secret đã cấu hình. |
| `if (!StringUtils.hasText(secret))` | Bao gồm null, rỗng và whitespace; nếu thiếu thì fail-closed. |
| `SECRET_WARNED.compareAndSet(false, true)` | Chỉ thread đầu tiên đổi cờ false→true được phép ghi log; các request sau không lặp log. |
| `log.error(...)` | Ghi lỗi cấu hình kèm hướng dẫn env var; không ghi secret value. |
| `return exchange` trong nhánh secret trống | Trả exchange đã sạch nhưng không có identity/trust headers; filter vẫn cho chain chạy, downstream tự từ chối route được bảo vệ. |
| `jwt.getSubject()` và `getClaimAsString(...)` | Đọc `sub`, `email`, `firstName`, `lastName` từ JWT đã validate; helper không truy vấn Keycloak. |
| `exchange.getRequest().mutate()` | Tạo request builder từ request đã strip để không khôi phục giá trị inbound giả. |
| Các `.header(HEADER_..., value != null ? value : "")` | Ghi header từ claims; claim null được biểu diễn bằng chuỗi rỗng, không bỏ ba header identity này. |
| `.header(HEADER_GATEWAY_SECRET, secret)` | Gắn trust secret chỉ ở đường gateway→backend; không được nhận lại từ request inbound vì đã strip. |
| `String roles = allowedRealmRoles(jwt)` | Tính role sau allowlist; giá trị null nghĩa không forward role header. |
| `if (roles != null) requestBuilder.header(HEADER_USER_ROLES, roles)` | Chỉ thêm header role khi có ít nhất một role hợp lệ; không gửi header rỗng. |
| `requestBuilder.build()` rồi `exchange.mutate().request(...).build()` | Đóng request builder, gắn request vào exchange mới và trả kết quả cho bước `.map` trong `filter`. |

### 8.3 `allowedRealmRoles(jwt)`

| Câu lệnh | Tác dụng/nhánh |
|---|---|
| `List<String> allowed = properties.allowedRoles()` | Đọc allowlist theo thứ tự cấu hình. |
| `if (allowed == null || allowed.isEmpty()) return null` | Allowlist vắng/rỗng thì không forward bất kỳ role nào. |
| `jwt.getClaimAsMap("realm_access")` | Lấy claim Keycloak dưới dạng map. |
| `if (realmAccess == null) return null` | Thiếu claim thì fail-closed. |
| `Object rawRoles = realmAccess.get("roles")` | Đọc role mà chưa giả định kiểu. |
| `if (!(rawRoles instanceof Collection<?> values)) return null` | Claim sai shape không được coi như role hợp lệ. |
| `.filter(String.class::isInstance)` | Loại phần tử không phải chuỗi để không cast lỗi. |
| `.map(String.class::cast)` | Sau filter, ép mỗi phần tử sang String. |
| `.map(String::trim)` | Bỏ whitespace đầu/cuối trước khi so sánh. |
| `.filter(allowed::contains)` | Chỉ giữ role khớp chính xác với allowlist; không tự uppercase hoặc bỏ `ROLE_`. |
| `.distinct()` | Loại role lặp, giữ encounter order của stream. |
| `.toList()` | Thu kết quả thành danh sách không dùng để mutate tiếp. |
| `matched.isEmpty() ? null : String.join(",", matched)` | Không có role thì trả null để caller bỏ header; nếu có thì nối bằng dấu phẩy. |

### 8.4 `getOrder()` và properties record

| Câu lệnh | Tác dụng |
|---|---|
| `return 0` trong `getOrder()` | Đặt thứ tự filter là 0; comment source cho biết Spring Security filter chạy ở -100 nên principal đã xác thực trước filter này. |
| `@ConfigurationProperties(prefix = "gateway.security")` | Bind các key `gateway.security.*` từ cấu hình ứng dụng. |
| `record GatewayTrustProperties(String secret, List<String> allowedRoles)` | Khai báo hai giá trị cấu hình bất biến; accessor sinh bởi record là `secret()` và `allowedRoles()`, được filter gọi ở trên. |
