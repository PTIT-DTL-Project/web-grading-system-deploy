# 02 — Khởi động ứng dụng, router và khung layout

> Đọc kèm: [03-xac-thuc-va-phan-quyen.md](03-xac-thuc-va-phan-quyen.md) (chi tiết Keycloak),
> [05-mau-man-hinh-danh-sach.md](05-mau-man-hinh-danh-sach.md) (khung nội dung từng trang).

---

## 1. Chuỗi khởi động

```
index.html
  └─ <script type="module" src="/src/main.tsx">
       main.tsx
         ├─ import '@fontsource/roboto/{400,500,700}.css'
         ├─ import './locales/i18n'     ← phải chạy TRƯỚC khi render (Providers đọc i18n.language)
         ├─ import './index.css'
         └─ createRoot(#root).render(<StrictMode><App/></StrictMode>)
              App.tsx
                └─ <Providers>
                     └─ <QueryClientProvider>       (react-query)
                          └─ <ConfigProvider>       (theme antd + locale vi/en)
                               └─ <AntdApp>         (message/modal/notification theo context)
                                    └─ <AuthGate>
                                         ├─ state='initializing' → <Spin/> toàn màn hình
                                         ├─ state='failed'       → <ErrorState> + nút Thử lại (reload)
                                         └─ state='ready'        → <RouterProvider router={router}/>
                                                                     └─ matched route
                                                                          ├─ /login (không layout)
                                                                          └─ <RequireIdentity><AppLayout/></RequireIdentity>
```

### 1.1 `main.tsx` (14 dòng)

| Dòng | Việc | Vì sao quan trọng |
|------|------|-------------------|
| `import './locales/i18n'` | khởi tạo i18next đồng bộ với resource JSON | `Providers` gọi `useTranslation()` ngay lần render đầu; nếu import sau, `i18n.language` chưa có → antd locale sai |
| `import '@fontsource/roboto/...'` | self-host font, không gọi Google Fonts | CSP/không phụ thuộc mạng ngoài |
| `<StrictMode>` | dev mount effect 2 lần | nhiều chỗ có guard `useRef`/`alive` để chống redirect hoặc fetch trùng (xem 1.4) |

### 1.2 `App.tsx` (11 dòng)

Chỉ lồng `Providers` quanh `AuthGate`. Comment trong code nói rõ lý do tồn tại `AuthGate`:
`keycloak.init()` là async, còn `RequireIdentity`/`RequireRole`/`AppLayout` đọc
`getIdentity()` **đồng bộ** lúc render — mount router trước khi init xong sẽ khiến mọi
lần reload trông như chưa đăng nhập và bị đá về `/login`.

### 1.3 `providers.tsx` (46 dòng)

| Thành phần | Cấu hình | Ghi chú |
|-----------|----------|---------|
| `QueryClient` | `refetchOnWindowFocus: false`, `retry: 1` | tránh refetch/retry storm; độ “tươi” do từng query tự khai (`staleTime`) |
| `ConfigProvider` | `colorPrimary`, `colorLink`, `colorBgLayout`, `colorBgContainer`, `borderRadius: 6`, `fontFamily: Roboto…` | **một** ConfigProvider duy nhất cho cả app (quy ước dự án) |
| locale antd | `viVN` khi `i18n.language === 'vi'`, còn lại `enUS` | đổi ngôn ngữ ở header → `Providers` re-render → đổi locale antd |
| `<AntdApp>` | context cho `App.useApp()` | nhờ đó component dùng `message`/`modal` có theme + locale, không dùng API static |

⚠️ Vì `ConfigProvider` bọc ngoài `RouterProvider`, mọi trang đều có theme; nhưng `AuthGate`
lỗi vẫn nằm trong `AntdApp` nên `ErrorState`/`Result` hiển thị đúng.

### 1.4 `AuthGate.tsx` (108 dòng) — máy trạng thái

```ts
type InitState = 'initializing' | 'ready' | 'failed'
const INIT_TIMEOUT_MS = 20_000
```

| Bước | Code | Giải thích |
|------|------|-----------|
| 1 | `useEffect` + `alive` + `watchdog` | StrictMode chạy effect 2 lần; chỉ lần thứ hai được `setState`, watchdog của lần một bị clear |
| 2 | `initAuth()` | idempotent: module giữ `initPromise`, gọi lại trả cùng promise |
| 3 | `.then(() => setState('ready'))` | router chỉ mount khi session đã sẵn sàng |
| 4 | `.catch(e)` | `console.error` + `setState('failed')` |
| 5 | watchdog 20s | dài hơn `THIRD_PARTY_CHECK_TIMEOUT_MS` (15s) của adapter + thời gian init fallback |

Ba nhánh lỗi được phân biệt:

| Trường hợp | Điều kiện | UI |
|-----------|-----------|-----|
| Token không có role hợp lệ | `error.message === 'token_no_allowed_role'` | `Result status="warning"` + nút **Đăng xuất** gọi `logout()` (reload sẽ lặp lại đúng lỗi này) |
| Cấu hình sai | `error.name === 'KeycloakConfigError'` | `ErrorState` hiện **nguyên văn** message (có tên biến env) + nút Thử lại = `window.location.reload()` |
| Lỗi khác / timeout | còn lại | `ErrorState` message `auth.initFailed` + Thử lại |

Lý do Retry là full reload: một adapter Keycloak đã init dở không được tái sử dụng.

---

## 2. Bảng route đầy đủ (`src/app/router.tsx`, 191 dòng)

Router dùng `createBrowserRouter`. Cấu trúc lồng:

```
createBrowserRouter([
  { path: '/login', element: <LoginPage/> },              // công khai, KHÔNG layout
  { index: true,  element: <LandingPage/> },               // '/' công khai
  { element: <RequireIdentity/>, children: [
      { element: <AppLayout/>, children: [ …toàn bộ route nội bộ…,
                                           {path:'no-role'}, {path:'*'} ] }
  ]}
])
```

| # | Path | Guard | Component | Ghi chú |
|---|------|-------|-----------|---------|
| 1 | `/login` | — | `LoginPage` | tự redirect sang Keycloak; đã đăng nhập thì `<Navigate to="/" replace/>` |
| 2 | `/` | — | `LandingPage` | công khai; có nút đăng nhập hoặc nút vào app theo role |
| 3 | `/classes` | `RequireRole LECTURER` | `ClassesPage` | danh sách lớp |
| 4 | `/classes/:classId` | LECTURER | `ClassDetailPage` | 4 tab |
| 5 | `/classes/:classId/assignments/:assignmentId/results` | LECTURER | `AssignmentResultsPage` | bảng điểm cả lớp; `?submission=<id>` mở `SubmissionDetailCard` |
| 6 | `/classes/:classId/assignments/:assignmentId/submissions` | LECTURER | `AssignmentSubmissionsPage` | danh sách bài nộp |
| 7 | `/classes/:classId/assignments/:assignmentId/submissions/:submissionId/viewer` | LECTURER | `SubmissionZipViewer` | xem zip |
| 8 | `/practice` | LECTURER | `PracticePage` | danh sách bài luyện tập |
| 9 | `/practice/:assignmentId/results` | LECTURER | `AssignmentResultsPage` | `classId` undefined → `base` khác |
| 10 | `/practice/:assignmentId/submissions` | LECTURER | `AssignmentSubmissionsPage` | |
| 11 | `/practice/:assignmentId` | LECTURER | `PracticePage` | route detail (cùng component, đọc `useParams`) |
| 12 | `/student/classes` | `RequireRole STUDENT` | `StudentClassesPage` | |
| 13 | `/student/classes/:classId` | STUDENT | `StudentClassDetailPage` | tab bài tập / bảng điểm / thành viên |
| 14 | `/student/assignments` | STUDENT | `StudentAssignmentsPage` | bài tập của các lớp đã tham gia |
| 15 | `/student/assignments/:id` | STUDENT | `StudentAssignmentDetailPage` | `?submit=1` mở modal nộp |
| 16 | `/student/practice` | STUDENT | `StudentPracticePage` | bài luyện tập công khai trong hệ |
| 17 | `/student/practice/:id` | STUDENT | `StudentAssignmentDetailPage` | dùng lại trang chi tiết, `backPath` = `/student/practice` |
| 18 | `/student/submissions` | STUDENT | `MySubmissionsPage` | lịch sử nộp |
| 19 | `/student/submissions/:submissionId/results` | STUDENT | `SubmissionResultPage` | polling + AI |
| 20 | `/student/submissions/:submissionId/viewer` | STUDENT | `SubmissionZipViewer` | |
| 21 | `/admin/users` | `RequireRole ADMIN` | `AdminUsersPage` | import CSV |
| 22 | `/no-role` | (trong AppLayout) | `NoRolePage` | dùng khi role sai; cũng là đích của `RequireRole` |
| 23 | `*` | (trong AppLayout) | `NotFoundPage` | 404 trong khung app |

Điểm cần nhớ:

- Mọi route nội bộ đều nằm dưới **hai** lớp: `RequireIdentity` (đăng nhập) rồi `AppLayout` (khung).
- `RequireRole` **bọc element**, không phải route object → không có layout riêng cho từng role.
- `/no-role` cố tình **không** có `RequireRole`: nếu bọc, user sai role sẽ bị đá vòng tròn.
- `*` nằm trong layout nên người đã đăng nhập thấy 404 trong khung; khách thấy `LoginPage`/`LandingPage` trước.

---

## 3. Hai guard

### 3.1 `RequireIdentity` (20 dòng)

```tsx
const identity = getIdentity()
useEffect(() => { if (!identity) sessionStorage.setItem('wgs.postLoginUrl', window.location.href) }, [identity])
if (!identity) return <Navigate to="/login" replace />
return <Outlet />
```

| Chi tiết | Ý nghĩa |
|----------|---------|
| `getIdentity()` đồng bộ | đọc từ session trong bộ nhớ, không có async/await ở guard |
| `wgs.postLoginUrl` | lưu deep link (kể cả query) để `redirectToKeycloakLogin()` quay lại đúng trang sau khi đăng nhập |
| `replace` | không để lại `/login` trong history |
| `<Outlet/>` | render route con (chính là `AppLayout`) |

### 3.2 `RequireRole` (29 dòng)

```tsx
if (!identity) return <Navigate to="/login" replace />
if (identity.role !== role) return <Navigate to="/no-role" replace />
return <>{children}</>
```

Vì sao sai role về `/no-role` chứ không về trang chủ: tránh vòng lặp guard (trang chủ của
role kia lại chặn tiếp). `/no-role` chỉ có nút Đăng xuất.

### 3.3 `NoRolePage` (25 dòng)

Hiển thị `auth.noRole` + nút gọi `logout()` rồi `navigate('/login')`. **Không** gọi
`clearSession()` trước `logout()` — lý do ở file 03, mục 6.

---

## 4. `AppLayout` — khung sau đăng nhập (296 dòng)

File: `src/shared/layout/AppLayout.tsx` + `app-layout.css`.

### 4.1 Hằng số và menu

```ts
const SIDER_WIDTH = 224
const SIDER_COLLAPSED_WIDTH = 80
function menuKeyFor(role) { LECTURER→'/classes'; ADMIN→'/admin/users'; else '/student/classes' }
```

| Role | Menu (key → label i18n) |
|------|--------------------------|
| LECTURER | `/classes` (`nav.classes`, icon `ReadOutlined`), `/practice` (`nav.practiceExercises`, `CodeOutlined`) |
| ADMIN | `/admin/users` (`nav.adminUsers`, `UserAddOutlined`) |
| STUDENT | `/student/classes` (`TeamOutlined`), `/student/assignments` (`ReadOutlined`), `/student/practice` (`CodeOutlined`), `/student/submissions` (`HistoryOutlined`) |

`selectedKey = items.find(item => location.pathname.startsWith(item.key))?.key ?? ''`
— nhờ đó `/student/assignments/123` vẫn sáng mục “Bài tập”.

### 4.2 State

| State | Kiểu | Dùng cho |
|-------|------|----------|
| `sidebarCollapsed` | boolean | thu gọn sider trên desktop (rail 80px) |
| `mobileNavOpen` | boolean | Drawer điều hướng dưới breakpoint `lg` |
| `changePwdOpen` | boolean | mở `ChangePasswordModal` |
| `aiChatOpen` | boolean | mở `AiChatSidebar` (panel bên phải) |

`Grid.useBreakpoint()` cho `screens.lg`, `screens.md`. Chú ý: `screens.lg === false` (không
phải `!screens.lg`) vì lần render đầu breakpoint là `undefined` — dùng `!` sẽ nháy rail trên desktop.

### 4.3 Hành vi

| Hành vi | Code | Ghi chú |
|---------|------|---------|
| Chưa có identity | `if (!identity) return <Navigate to="/login" replace/>` | phòng thủ thêm cho route đã qua `RequireIdentity` |
| Logo | `<Link to={menuKeyFor(role)}>` nền `colors.primary`, cao 72px | user đã đăng nhập không bị đẩy ra landing |
| Thu gọn sider | nút tròn trong header (chỉ `screens.lg`), icon trái/phải | `collapsedWidth` = 0 khi `lg === false` để nhường chỗ cho Drawer |
| Mở menu mobile | nút `ReadOutlined` trong header khi `!screens.lg` | mở `Drawer` width 280 |
| Chọn menu mobile | `setMobileNavOpen(false)` rồi `navigate(key)` | đóng drawer trước khi điều hướng |
| Nút trợ lý AI | `type="primary" ghost`, icon `RobotOutlined` | label `ai.assistant` chỉ hiện từ `md` |
| Đổi ngôn ngữ | `Segmented` VI/EN, `changeLanguage(value)` | lưu `wgs.lang` vào localStorage |
| Tag role | `auth.lecturer` / `auth.admin` / `auth.student` | màu `primaryLight` + chữ `primary` |
| Dropdown user | tên đầy đủ (disabled), email (disabled), divider, Đổi mật khẩu, divider, Đăng xuất | tên hiển thị cắt 24 ký tự |
| Đăng xuất | `handleLogout` = `logout()` + `navigate('/login',{replace:true})` | **không** clear session trước (file 03) |
| Nội dung | `Content` padding 24/12, bên trong một `div` surface `flex:1`, `minHeight: 360` | để `Outlet` (vd. zip viewer) cao full khung, không cần `calc()` |

Tên hiển thị:

```ts
const fullName = [session?.lastName, session?.firstName].filter(Boolean).join(' ').trim()
const displayName = fullName || session?.email || identity.userId
```

⚠️ Dùng `||` chứ không `??`: `sessionFromTokens` mặc định claim thiếu thành chuỗi rỗng,
`??` sẽ không fallback và header trống.

### 4.4 Cây component

```
AppLayout
├── <Sider> (224 / 80 / 0)
│    ├── <Link> logo + tagline
│    └── <Menu mode="inline"> items theo role
├── <Layout>
│    ├── <Header>  [nút menu mobile] [nút thu gọn] [Trợ lý AI] [VI|EN] [Tag role] [Dropdown user]
│    │    └── <ChangePasswordModal open={changePwdOpen}/>
│    └── <Content> → <div surface> → <Outlet/>
├── <Drawer> nav mobile (chỉ render khi mở)
└── <AiChatSidebar open={aiChatOpen}/>
```

---

## 5. Bản đồ điều hướng giữa các trang

| Từ | Tới | Cách |
|----|-----|------|
| `/` (landing, chưa đăng nhập) | Keycloak | `redirectToKeycloakLogin()` |
| `/` (đã đăng nhập) | `/classes` \| `/admin/users` \| `/student/classes` | nút “Vào hệ thống” theo role |
| `/login` | `/` | `<Navigate>` khi đã có identity |
| `/classes` | `/classes/:id` | click tên lớp (không còn nút “Mở”) |
| `/classes/:id` tab Bài tập | `/classes/:id/assignments/:aid/results` \| `/submissions` | `RowActions` |
| `/classes/:id/assignments/:aid/submissions` | `…/results?student=<userId>&submission=<sid>` | nút “Xem kết quả” |
| `…/submissions` | `…/viewer` | nút “Xem zip” |
| `/student/assignments` | `/student/assignments/:id` | click tiêu đề |
| `/student/assignments/:id` | `/student/submissions/:sid/results` | sau khi nộp (`SubmitAssignmentModal onSuccess`) |
| `/student/submissions` | `…/results` \| `…/viewer` | `RowActions` |
| Bất kỳ trang chi tiết | trang danh sách cha | nút quay lại (`backPath`/`base`) |

`AssignmentResultsPage` và `AssignmentSubmissionsPage` tự chọn tiền tố:

```ts
const isPractice = !classId
const base = isPractice ? `/practice/${assignmentId}` : `/classes/${classId}/assignments/${assignmentId}`
```

---

## 6. Những chỗ dễ sửa sai

| Tình huống | Triệu chứng | Nguyên nhân |
|-----------|-------------|-------------|
| Thêm route nhưng quên `RequireRole` | user role khác vẫn vào được URL | guard chỉ nằm ở element, không ở menu |
| Đổi path nhưng quên `base` trong results/submissions | nút back 404 | `base` được tính từ `classId` chứ không từ `location` |
| Sửa `main.tsx` đổi thứ tự import i18n | antd locale sai, một số chuỗi hiện tiếng Anh | `Providers` đọc `i18n.language` ở render đầu |
| Bọc thêm `ConfigProvider` trong feature | theme cục bộ lệch, message mất locale | quy ước chỉ một ConfigProvider ở `providers.tsx` |
| Dùng `!screens.lg` thay `=== false` | sider nháy khi reload desktop | breakpoint `undefined` lần render đầu |
