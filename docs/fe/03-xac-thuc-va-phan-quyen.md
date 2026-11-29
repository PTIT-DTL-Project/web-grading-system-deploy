# 03 — Xác thực và phân quyền

> Đọc kèm: [04-tang-api.md](04-tang-api.md) mục 4 (interceptor 401) — hai file này mô tả
> hai nửa của cùng một cơ chế. Tài liệu client Keycloak: [`../keycloak/clients.md`](../keycloak/clients.md).

---

## 1. Mô hình bảo mật (và vì sao chọn như vậy)

| Quyết định | Thực tế trong code | Lý do |
|-----------|--------------------|-------|
| Authorization Code + PKCE (S256) | `keycloak.init({ pkceMethod: 'S256' })` | SPA là public client, không giữ được secret; PKCE chống chặn code |
| Không có form mật khẩu trong app | `LoginPage` chỉ redirect; comment: “browser never sees a credential” | XSS không đọc được mật khẩu; ROPC đã bị bỏ |
| Token **chỉ trong bộ nhớ** | module-scope `let session` + `keycloak` instance; không `localStorage`/`sessionStorage` cho token | XSS không lấy được refresh token dài hạn |
| Refresh bằng `updateToken(30)` | `refreshOnce()` | keycloak-js tự POST refresh token, token mới lại nằm trong bộ nhớ |
| Logout full-page | `keycloak.logout({ redirectUri })` | phải kết thúc SSO session ở Keycloak, nếu chỉ revoke bằng XHR thì lần `/login` sau tự đăng nhập lại |
| Chỉ 3 role | `LECTURER` \| `STUDENT` \| `ADMIN` | allow-list ở `sessionFromTokens`, route tự khai `RequireRole` |

Hệ quả cần biết khi vận hành: **mở tab mới = đăng nhập lại** (trừ khi SSO cookie còn, khi đó
`check-sso` im lặng lấy session mới). Đây là đánh đổi có chủ đích.

---

## 2. Cấu hình

```ts
const AUTHORITY = import.meta.env.VITE_KEYCLOAK_AUTHORITY ?? ''
const CLIENT_ID = import.meta.env.VITE_KEYCLOAK_CLIENT_ID ?? 'web-grading-fe'
const THIRD_PARTY_CHECK_TIMEOUT_MS = 15_000
```

`keycloakConfig()` parse `AUTHORITY` bằng regex `^(https?://[^/]+)/realms/([^/]+)/?$` →
`{ url, realm, clientId }`. Nếu không khớp, ném `Error` với `name = 'KeycloakConfigError'` và
message nêu **đúng tên biến env** + giá trị nhận được. `AuthGate` hiển thị nguyên văn message này
(xem file 02, mục 1.4).

| Sai cấu hình | Biểu hiện |
|--------------|-----------|
| Thiếu `VITE_KEYCLOAK_AUTHORITY` | `KeycloakConfigError … got: (unset)` ngay khi init |
| Sai dạng (thiếu `/realms/`) | cùng lỗi trên |
| Đúng dạng nhưng sai host/realm | `init()` fail (404 `/.well-known/openid-configuration`) → `ErrorState` |
| Đúng authority nhưng khác `KEYCLOAK_ISSUER_URI` của gateway | đăng nhập OK, **mọi API 401** |

---

## 3. State của module (`shared/auth/keycloak.ts`, 353 dòng)

```ts
let keycloak: Keycloak | null = null       // instance duy nhất
let session: AuthSession | null = null      // session suy ra từ token, chỉ trong RAM
let initPromise: Promise<void> | null = null // init idempotent
let refreshPromise: Promise<AuthSession> | null = null // dedupe refresh trong tab
```

```ts
export interface AuthSession {
  accessToken: string
  refreshToken: string
  userId: string      // claim `sub`
  email: string
  firstName: string
  lastName: string
  role: Role          // 'LECTURER' | 'STUDENT' | 'ADMIN'
}
```

### 3.1 `sessionFromTokens()` — nơi duy nhất map JWT → session

1. `decodeJwt(access_token)` (base64url → JSON; không verify chữ ký — việc verify là của gateway).
2. Lấy roles từ `realm_access.roles` (và `resource_access[CLIENT_ID].roles` nếu backend gắn client role —
   xem `Role` handling trong file; hàm gộp cả hai nguồn).
3. Bỏ tiền tố `ROLE_` (`ROLE_LECTURER` → `LECTURER`).
4. `find` theo allow-list `LECTURER | STUDENT | ADMIN`; **không** lấy role đầu tiên bất kỳ.
5. Không có role hợp lệ → `throw new Error('token_no_allowed_role')`.
6. Trả `AuthSession` với `sub`, `email`, `firstName`, `lastName` (mặc định `''`).

⚠️ `ADMIN` được admit có chủ đích (import user hàng loạt). Nó không “rơi” sang route
giảng viên/sinh viên vì mỗi route vẫn có `RequireRole` riêng.

### 3.2 `getSession()` / `clearSession()`

| Hàm | Việc |
|-----|------|
| `getSession()` | trả `session` nếu có đủ `accessToken`, `refreshToken`, `role`; ngược lại `null`. Đồng bộ, không chạm storage |
| `clearSession()` | `session = null` **và** `keycloak?.clearToken()` |

`clearSession()` phải xoá cả token của keycloak-js, nếu không hai nguồn sự thật lệch nhau
(đây cũng là điều `logout()` nhắc tới).

---

## 4. Khởi tạo: `initAuth()` → `runInit()`

`initAuth()` cache `initPromise`; gọi bao nhiêu lần cũng chỉ init một lần.

```ts
const options: KeycloakInitOptions = {
  onLoad: 'check-sso',
  pkceMethod: 'S256',
  checkLoginIframe: false,
  messageReceiveTimeout: THIRD_PARTY_CHECK_TIMEOUT_MS,
}
if (!hasAuthCallback()) options.silentCheckSsoRedirectUri = `${origin}/silent-check-sso.html`
```

| Nhánh | Điều kiện | Hành vi |
|-------|-----------|---------|
| Callback OIDC | URL có `state` + (`code` hoặc `error`), ở hash hoặc query | **không** cấu hình silent SSO để authorization response được xử lý trước |
| Init thường | — | `check-sso` + iframe `silent-check-sso.html` |
| Timeout third-party cookie | lỗi chứa chuỗi `'3rd party check iframe'` | tạo instance mới, bỏ `silentCheckSsoRedirectUri`, init lại → `check-sso` dùng redirect `prompt=none` toàn trang |
| Init fail khác | — | gán `keycloak = kc` rồi ném lỗi (AuthGate hiện ErrorState; **không** redirect để tránh vòng lặp reload) |
| `authenticated === false` | — | **không** redirect; router vẫn mount để landing page hiện cho khách |
| `authenticated === true` | — | `session = buildSession(kc)` |

`hasAuthCallback()` kiểm tra cả `window.location.hash` và `search` — keycloak-js trả response
trong hash (`response_mode=fragment`), nhưng vẫn chấp nhận query cho flow khác.

`buildSession(kc)` trả `null` nếu thiếu `authenticated/token/refreshToken/tokenParsed`;
ngược lại `sessionFromTokens({access_token, refresh_token})`. **Không** tự tính expiry:
keycloak-js quản lý freshness bằng `updateToken(30)`.

---

## 5. Refresh

```ts
refreshSession()   // dedupe trong tab
  └─ exclusiveRefresh()
       └─ navigator.locks ? locks.request('wgs.token.refresh', refreshOnce) : refreshOnce()
```

`refreshOnce()`:

1. `await kc.updateToken(30)` — renew nếu access token còn < 30s.
2. Nếu throw:
   - `!kc.authenticated || !kc.token || !kc.refreshToken` → `clearSession()` + `throw REFRESH_DEAD` (`'refresh_failed'`).
   - ngược lại → `throw REFRESH_UNREACHABLE` (`'refresh_unreachable'`), **giữ** session.
3. Nếu resolve: `buildSession(kc)`; `null` → `clearSession()` + `REFRESH_DEAD`.
4. Thành công: gán `session = next`, trả về.

| Hằng | Giá trị | Ai dùng |
|------|---------|---------|
| `REFRESH_DEAD` (private) | `'refresh_failed'` | `http.ts` → `signOut()` |
| `REFRESH_UNREACHABLE` (export) | `'refresh_unreachable'` | `http.ts` giữ session, chỉ fail request hiện tại |

Vì sao phân loại dựa trên **token state của keycloak-js** chứ không dựa vào HTTP status: khi
gặp `400 invalid_grant`, keycloak-js xoá token **và** reject trong cùng một tick; còn lỗi mạng
thì token vẫn còn. Đọc token state là cách phân biệt đáng tin duy nhất tại thời điểm catch.

`exclusiveRefresh()` dùng Web Locks để **tuần tự hoá giữa các tab**. Từ Phase 3 mỗi tab giữ
token riêng (memory-only) nên lock không còn tác dụng “dedupe”, chỉ còn serialize; comment
trong code ghi rõ điều này để người sau không tưởng là dedupe cross-tab.

---

## 6. Login và logout

### 6.1 `redirectToKeycloakLogin()`

```ts
const redirectUri = sessionStorage.getItem('wgs.postLoginUrl')
  ?? `${window.location.origin}${window.location.pathname}`
sessionStorage.removeItem('wgs.postLoginUrl')
return kc.login({ redirectUri })
```

- `wgs.postLoginUrl` do `RequireIdentity`/`RequireRole` ghi lại khi chặn deep link.
- Hàm trả promise **không bao giờ settle** khi navigation bắt đầu → call site chỉ dùng `.catch()`.
- Chưa init (`keycloak === null`) → reject `keycloak_not_initialized`.

### 6.2 `LoginPage` (127 dòng)

| Cơ chế | Chi tiết |
|---------|----------|
| Tự redirect khi mount | `useEffect` gọi `startLogin()` |
| Guard StrictMode | `loginStarted = useRef(false)`; effect thứ hai không redirect lần nữa (nếu không: 2 authorize + 2 PKCE verifier) |
| Đã đăng nhập | `getIdentity() !== null` → `<Navigate to="/" replace/>` |
| Lý do guard này | callback Keycloak quay về `/login`; không guard → vòng lặp `/login ↔ Keycloak` |
| UI khi đang chuyển hướng | chỉ `<Spin size="large"/>` (không nháy card) |
| UI khi redirect bị chặn | card giới thiệu + message lỗi `auth.networkError` + nút đăng nhập để thử lại |

### 6.3 `logout()`

```ts
if (!keycloak) return clearSession()
void keycloak.logout({ redirectUri: `${window.location.origin}/login` })
```

| Chi tiết | Ý nghĩa |
|----------|---------|
| Full-page redirect | keycloak-js build `…/logout?client_id&id_token_hint&post_logout_redirect_uri`, rồi `location.replace()` |
| **Không** gọi `clearSession()` trước | `clearToken()` sẽ xoá `idToken` → `id_token_hint` rỗng → Keycloak hiện trang “logged out” của nó |
| Yêu cầu phía realm | client phải có `post.logout.redirect.uris` chứa `${origin}/login`, nếu không cũng ra trang logout của Keycloak |
| Callback sau logout | reload → `AuthGate` init lại → `check-sso` thấy SSO đã chết → `LoginPage` hiện form đăng nhập |
| Chưa init | chỉ `clearSession()` (đăng xuất cục bộ) |

Ba nơi gọi `logout()`: `AppLayout.handleLogout`, `NoRolePage`, `AuthGate` (nhánh `token_no_allowed_role`).
Cả ba đều **không** clear session trước.

---

## 7. `identity.ts` — nguồn duy nhất đọc user

```ts
export function getIdentity(): Identity | null   // { role, userId, email, firstName, lastName }
export function clearIdentity(): void             // = clearSession()
```

Component **không** đọc thẳng `getSession()` để lấy user (trừ `AppLayout` cần `lastName/firstName`
và `SubmissionResultPage` không cần). `getIdentity()` là seam để sau này đổi nguồn identity
mà không sửa page.

---

## 8. Ma trận lỗi xác thực

| Triệu chứng trên UI | Nguyên nhân | Cách xử lý |
|--------------------|-------------|-----------|
| Spinner mãi rồi ErrorState `auth.initFailed` | Keycloak không truy cập được / sai authority / quá 20s | kiểm tra `VITE_KEYCLOAK_AUTHORITY`, mạng tới Keycloak |
| ErrorState kèm message `VITE_KEYCLOAK_AUTHORITY must have the form …` | env sai dạng | sửa env, build lại (biến được nhúng lúc build) |
| `Result` vàng “tài khoản chưa được gán quyền” | JWT không có role trong allow-list | gán role ở Keycloak (realm role `LECTURER`/`STUDENT`/`ADMIN`) |
| Bị đá về `/no-role` | đã đăng nhập nhưng sai role cho route | dùng đúng vai hoặc đăng xuất |
| Đăng nhập xong quay lại đúng trang cũ | `wgs.postLoginUrl` | — |
| Mọi API 401 dù vừa đăng nhập | gateway validate issuer/audience khác | so `VITE_KEYCLOAK_AUTHORITY` với `KEYCLOAK_ISSUER_URI` của gateway |
| API 401 lần đầu, sau đó tự chạy | access token hết hạn, refresh thành công | bình thường (1 lần retry) |
| Bị đá về `/login` giữa chừng | refresh trả `REFRESH_DEAD` (grant chết) | đăng nhập lại |
| Mất mạng tạm thời, vài request lỗi nhưng **không** bị đăng xuất | `REFRESH_UNREACHABLE` | session được giữ, request đó fail |
| Sau logout, bấm đăng nhập lại vẫn vào luôn | `post.logout.redirect.uris` thiếu / Keycloak không kết thúc SSO | kiểm tra cấu hình client |

---

## 9. Đổi mật khẩu (không bắt buộc)

`features/auth/ChangePasswordModal.tsx` (111 dòng) mở từ dropdown user.

| Thành phần | Chi tiết |
|-----------|----------|
| Form fields | `currentPassword`, `newPassword`, `confirmPassword` |
| Validate | `newPasswordRules(t)` + rule khớp confirm |
| Submit | `changePassword({ username, currentPassword, newPassword })` → gateway → password-verify service (ROPC) |
| Thành công | `message.success`, đóng modal |
| Thất bại | `message.error(toMessage(err))` |

`passwordRules.ts` mirror policy realm (`length(8) and specialChars(1) and upperCase(1) and digits(1)`).
`notUsername` **không** kiểm tra được ở browser — realm chặn phía server. Comment trong file ghi rõ,
và validator được viết để không hiện 2 lỗi chồng khi mật khẩu quá ngắn.

Luồng **bắt buộc** đổi mật khẩu (temporary password) do Keycloak tự render trang `UPDATE_PASSWORD`
trong authorization flow — FE không có màn hình riêng cho việc này.
