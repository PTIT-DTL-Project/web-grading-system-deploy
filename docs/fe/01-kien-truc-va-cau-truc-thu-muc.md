# 01 — Kiến trúc và cấu trúc thư mục

> Đọc kèm: [02-khoi-dong-ung-dung.md](02-khoi-dong-ung-dung.md) (thứ tự khởi động),
> [04-tang-api.md](04-tang-api.md) (lớp gọi API), [14-luong-end-to-end.md](14-luong-end-to-end.md)
> (ghép các luồng nghiệp vụ).

---

## 1. Stack thực tế của ứng dụng

| Thành phần | Version (đọc từ `package.json` + `node_modules`) | Dùng ở đâu |
|-----------|--------------------------------------------------|-----------|
| React | **19.2.8** | toàn bộ UI, `StrictMode` bật ở `main.tsx` |
| TypeScript | 6.0.3 | `tsc -b` trong `npm run build` |
| Vite | 8.2.1 | dev server + proxy `/api`, build ra `dist/` |
| antd | **6.6.5** | mọi component UI; API antd 6 (`title` thay `message` cho `Alert`, `orientation` cho `Space`…) |
| @ant-design/icons | 6.3.4 | icon trong menu, nút, trạng thái |
| react-router | **8.4.0** (package `react-router`, không phải `react-router-dom`) | `createBrowserRouter`, `RouterProvider`, `useNavigate`, `useParams`, `useSearchParams` |
| @tanstack/react-query | 5.104.1 | các query/mutation ở trang kết quả, AI chat, AI explanation |
| axios | 1.20.0 | `shared/api/http.ts` (timeout 180s, interceptor) |
| keycloak-js | 26.2.4 | `shared/auth/keycloak.ts` (authorization code + PKCE) |
| i18next + react-i18next | 26.4.2 / 17.0.15 | `src/locales/*.json`, `useTranslation()` |
| @monaco-editor/react | 4.7.0 | `SubmissionZipViewer` (xem file trong zip) |
| react-markdown + remark-gfm | 10.1.0 / 4.0.1 | render câu trả lời của trợ lý AI |
| oxlint | 1.78.0 | `npm run lint` |
| vitest + testing-library | 5.0.5 / 16.3.3 | test cạnh code (`.test.ts(x)`) |

Danh mục **đầy đủ** 16 dependency runtime + 11 devDependency (là gì, dùng ở file nào, gói nào cài mà không
dùng) nằm ở [15-react-va-tanstack-ly-thuyet.md](15-react-va-tanstack-ly-thuyet.md) §9.

Không có: Redux/Zustand, CSS-in-JS library ngoài antd, `react-router-dom`,
`axios-mock-adapter`. State toàn cục duy nhất là **session trong bộ nhớ** (`shared/auth/keycloak.ts`)
và **react-query cache** cho các màn hình cần cache.

---

## 2. Ba tầng và luật phụ thuộc

```
src/
├── app/        vỏ ứng dụng: bootstrap, provider, router, AuthGate
│               (biết mọi feature, nhưng feature KHÔNG import ngược lại app/)
│
├── features/   từng miền nghiệp vụ, mỗi thư mục tự chứa page + hook + modal + tab
│   ├── auth/ classes/ assignments/ practice/
│   ├── student/ submissions/ admin/ landing/ ai-chat/
│   └── NotFoundPage.tsx
│
└── shared/     hạ tầng dùng chung, không biết gì về nghiệp vụ cụ thể
    ├── api/       http client, error mapping, endpoints/*.ts, types/
    ├── auth/      keycloak adapter, identity, guard component
    ├── hooks/     useList, useAiExplanation
    ├── ui/        ListPage, FilterBar, RowActions, StepDetailView, AiExplanationCard…
    ├── layout/    AppLayout (khung sau khi đăng nhập)
    ├── theme/     token màu/kích thước
    ├── format/    formatDateTime
    └── locales/   i18n.ts + vi.json + en.json
```

Luật (đang được tuân thủ trong code):

1. `features/**` được import `shared/**`, không được import `features/**` khác —
   ngoại lệ có chủ đích: `shared/layout/AppLayout.tsx` import
   `features/auth/ChangePasswordModal` và `features/ai-chat/AiChatSidebar`, vì hai thứ đó
   là một phần của khung (header), không phải nội dung route.
2. `shared/**` không import `shared/api/endpoints/*` từ trong `features/**`.
3. Mỗi feature tự khai báo hook đọc dữ liệu riêng; chỉ hook dùng ≥ 2 feature mới lên `shared/hooks/`.
4. Endpoint luôn nằm trong `shared/api/endpoints/<domain>.ts`; **không** gọi `axios`/`fetch`
   trực tiếp trong component (ngoại lệ: upload ZIP lên presigned URL và SSE của AI chat —
   cả hai cố tình bỏ qua axios, xem file 04 và 12).

---

## 3. Cây thư mục chi tiết (các file quan trọng)

| Đường dẫn | Vai trò |
|-----------|---------|
| `src/main.tsx` | mount React, import i18n trước khi render, import font Roboto + `index.css` |
| `src/index.css` | reset + vài class layout (`app-layout.css`, `assistant-message.css` được import tại component) |
| `src/app/App.tsx` | `<Providers><AuthGate/></Providers>` |
| `src/app/providers.tsx` | `QueryClientProvider` + `ConfigProvider` (theme, locale antd) + `AntdApp` |
| `src/app/AuthGate.tsx` | chờ `initAuth()` tối đa 20s, lỗi thì `ErrorState`, xong mới mount router |
| `src/app/router.tsx` | toàn bộ route (bảng đầy đủ ở file 02) |
| `src/shared/auth/keycloak.ts` | adapter Keycloak-js: init, session, refresh, logout |
| `src/shared/auth/identity.ts` | `getIdentity()` — nguồn duy nhất đọc user hiện tại |
| `src/shared/auth/RequireIdentity.tsx` | chặn route khi chưa đăng nhập |
| `src/shared/auth/RequireRole.tsx` | chặn route khi sai role |
| `src/shared/api/http.ts` | axios instance + 2 interceptor + `getData`/`sendData` |
| `src/shared/api/errors.ts` | `ApiError`, `getErrorMessage`, `useApiErrorMessage` |
| `src/shared/api/endpoints/*.ts` | 12 module, mỗi module một nhóm endpoint (bảng ở file 04) |
| `src/shared/types/*.ts` | DTO khớp JSON backend; `envelope.ts`, `pagination.ts` là kiểu hạ tầng |
| `src/shared/hooks/useList.ts` | state máy danh sách: page, filters, debounce, URL, abort |
| `src/shared/hooks/useAiExplanation.ts` | query + mutation cho AI giải thích bài nộp |
| `src/shared/ui/ListPage.tsx` | khung trang danh sách (title + filter + table + pagination) |
| `src/shared/ui/FilterBar.tsx` | 3 loại filter: text, select, builder (nhiều luật) |
| `src/shared/ui/RowActions.tsx` | cột hành động: 1 nút chính + menu “…” + confirm |
| `src/shared/ui/StepDetailView.tsx` | render cấu hình một bước chấm bài (2 biến thể) |
| `src/shared/ui/stepDetail.ts` | chuẩn hoá step + mask secret |
| `src/shared/ui/AiExplanationCard.tsx` | thẻ AI giải thích (dùng chung GV/SV) |
| `src/shared/layout/AppLayout.tsx` | khung sau đăng nhập: sider, header, ngôn ngữ, user menu, chat AI |
| `src/locales/vi.json`, `en.json` | toàn bộ chuỗi hiển thị, **phải khớp key** |
| `src/locales/i18n.ts` | khởi tạo i18next, `changeLanguage`, lưu `wgs.lang` |
| `scripts/i18n-check.mjs` | script CI kiểm tra 2 file locale khớp key |
| `public/silent-check-sso.html` | trang iframe cho silent SSO của keycloak-js |
| `public/samples/users-import.csv` | file mẫu cho import user (admin) |
| `public/samples/students-import.csv` | file mẫu cho import sinh viên vào lớp |

Các file feature lớn nhất (để định vị nhanh):

| File | Số dòng | Nội dung |
|------|--------:|----------|
| `features/assignments/StepEditor.tsx` | 1293 | form cấu hình bước chấm bài (guided + JSON) |
| `features/assignments/HttpStepForm.tsx` | 603 | form HTTP kiểu cũ (không còn được dùng, xem file 08) |
| `features/student/assignments/StudentAssignmentDetailPage.tsx` | 473 | trang chi tiết bài của sinh viên |
| `features/student/results/SubmissionResultPage.tsx` | 544 | trang kết quả + polling + AI |
| `features/assignments/SubmissionDetailCard.tsx` | 510 | thẻ kết quả dùng chung GV/SV |
| `features/submissions/SubmissionZipViewer.tsx` | 392 | xem zip |
| `features/ai-chat/AiChatSidebar.tsx` | 278 | sidebar trợ lý AI |

---

## 4. Một request đi qua những lớp nào

Ví dụ: giảng viên mở `/classes`, bảng lớp học gọi API.

```
ClassesPage.tsx
  ├─ <ListPage fetcher={...} filters={...} …/>
  │    └─ useList({ fetcher, filters: initialFilters, pageSize })
  │         └─ fetcher({ page: 0, size: 20, rules: [...] })
  │              └─ listClasses(page, size, search, status)
  │                   └─ getData('/api/v1/classes', { page, size, search })
  │                        └─ http.get(...)            ← axios instance
  │                             ├─ request interceptor: gắn Bearer token
  │                             └─ response interceptor: bóc envelope, 401 → refresh → retry 1 lần
  └─ nhận Page<ClassResponse> = { meta, result }
       ├─ meta → StandardPagination (current = meta.page + 1)
       └─ result → <Table columns=… />
```

Chiều ngược lại (lỗi):

```
axios error (status 409, envelope {status:409,message:'Class name already exists'})
  → unwrapEnvelope ném ApiError(409, message, undefined, 'envelope')
  → component: const toMessage = useApiErrorMessage(); message.error(toMessage(err))
  → getErrorMessage: kind 'envelope' → hiển thị nguyên message backend (tiếng Anh)
```

---

## 5. Cấu hình build-time và dev proxy

### 5.1 Biến môi trường (Vite chỉ nhúng biến `VITE_*`)

| Biến | Bắt buộc | Ý nghĩa | Nếu sai |
|------|----------|---------|---------|
| `VITE_KEYCLOAK_AUTHORITY` | ✅ | issuer, dạng `https://<host>/realms/<realm>` | `keycloakConfig()` ném `KeycloakConfigError`, AuthGate hiện đúng message |
| `VITE_KEYCLOAK_CLIENT_ID` | ❌ | mặc định `web-grading-fe` (public + PKCE) | sai client → Keycloak trả `invalid_client` / `unauthorized_client` |
| `VITE_API_PROXY_TARGET` | chỉ dev | đích của proxy `/api/**`; mặc định `http://localhost:30195` | dev gọi 404/ECONNREFUSED, production **không** set biến này |

`VITE_KEYCLOAK_AUTHORITY` phải trùng `KEYCLOAK_ISSUER_URI` của gateway, nếu không token
FE lấy được sẽ bị gateway từ chối (401) dù đăng nhập thành công.

### 5.2 Vì sao dev phải proxy

`vite.config.ts` forward `/api` sang gateway. Lý do ghi trong chính file: gateway
**không có CORS filter**, nên request cross-origin kèm `Authorization` sẽ bị preflight
chặn. Proxy giữ browser ở một origin duy nhất, đúng như production (FE host route `/api`
sang gateway). Dev server còn chèn `<link rel="preconnect">` tới origin Keycloak để
giảm ~150–250 ms cho mỗi lần reload (probe third-party cookie + iframe silent check).

### 5.3 Script

| Lệnh | Làm gì |
|------|--------|
| `npm run dev` | Vite dev server (mặc định 5173), proxy `/api` |
| `npm run lint` | oxlint |
| `npm test` | vitest run (test nằm cạnh code: `useList.test.tsx`, `RowActions.test.tsx`, `keycloak.test.ts`, `TranscriptTab.test.tsx`, `MySubmissionsPage.test.tsx`, `ReasoningCard.test.tsx`, `runTimelineReducer.test.ts`, `StepDetailView.test.tsx`, `selectSearch.test.ts`, `ai.test.ts`) |
| `npm run i18n:check` | fail nếu `vi.json` và `en.json` lệch key |
| `npm run build` | `i18n:check` → `tsc -b` → `vite build` (build **không** chạy nếu thiếu key dịch) |
| `npm run preview` | serve `dist/` |

---

## 6. Quy ước code đang dùng

| Quy ước | Chi tiết |
|---------|----------|
| Export | component export **named** (`export function ClassesPage()`); chỉ `App` và `SubmissionZipViewer` là `default` |
| Import | đường dẫn tương đối (`../../shared/ui/ListPage`), **không** alias `@/` |
| Type | `import type { … }` cho DTO; không dùng `any` ở API boundary (trừ payload config bước chấm bài — JSON tự do) |
| Chuỗi hiển thị | không hard-code; thêm key vào **cả** `vi.json` và `en.json` |
| Message/notification | `const { message } = App.useApp()` — không gọi `message.*` static (mất theme + locale) |
| Modal xác nhận xoá | `RowActions` với `confirmTitle`, hoặc `Popconfirm` |
| Ngày giờ | `formatDateTime(value, i18n.language)` (múi giờ `Asia/Ho_Chi_Minh`) |
| Màu | `colors` trong `shared/theme/tokens.ts`, không viết mã màu mới trong component |
| Comment “Review: …” | comment giải thích **vì sao** một quyết định được chọn, kèm ngày/người review; giữ nguyên khi sửa code liên quan |

---

## 7. Checklist thêm một feature mới

1. Tạo `src/features/<domain>/` với `<Domain>Page.tsx` + `use<Domain>.ts` (nếu cần) + modal/tab.
2. Thêm type vào `src/shared/types/` nếu DTO chưa có.
3. Thêm endpoint vào `src/shared/api/endpoints/<domain>.ts` (dùng `getData`/`sendData`; nếu cần `AbortSignal` thì nhận `options`).
4. Đăng ký route trong `src/app/router.tsx`, bọc `<RequireRole role="…">` đúng vai.
5. Thêm mục menu trong `AppLayout` nếu là trang cấp 1 (nhớ `menuKeyFor`).
6. Thêm key dịch vào **cả hai** file locale rồi chạy `npm run i18n:check`.
7. Nếu là màn hình danh sách: dùng `ListPage` + `useList`, không tự viết `Table` + state phân trang.
8. Viết test cho phần logic thuần (reducer, serialize filter, format) — không cần test UI thuần.
9. Cập nhật tài liệu trong `docs/fe/` (file feature tương ứng + `14-luong-end-to-end.md` nếu thêm luồng).
