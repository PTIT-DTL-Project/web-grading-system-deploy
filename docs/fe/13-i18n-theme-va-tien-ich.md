# 13 — i18n, theme và các tiện ích dùng chung

> Đọc kèm: [01-kien-truc-va-cau-truc-thu-muc.md](01-kien-truc-va-cau-truc-thu-muc.md) §1 (stack),
> [05-mau-man-hinh-danh-sach.md](05-mau-man-hinh-danh-sach.md) (`ListPage`, `FilterBar`, `RowActions`),
> [11-xem-zip-submission.md](11-xem-zip-submission.md) (Monaco).

Chương này gom những thứ mọi màn hình đều dùng: đa ngôn ngữ, bảng màu, định dạng thời gian và các
component nhỏ trong `shared/ui`.

---

## 1. Đa ngôn ngữ (i18n)

### 1.1 Cấu hình — `src/locales/i18n.ts` (37 dòng)

```ts
void i18n.use(initReactI18next).init({
  resources: { vi: { translation: vi }, en: { translation: en } },
  lng: initialLang(),
  fallbackLng: 'en',
  interpolation: { escapeValue: false },
  react: { useSuspense: false },
})
```

| Quyết định | Lý do |
|-----------|-------|
| `useSuspense: false` | resource là JSON import sẵn, không cần chờ; bật Suspense chỉ thêm boundary vô ích |
| `fallbackLng: 'en'` | thiếu key tiếng Việt thì rơi về tiếng Anh thay vì hiện raw key |
| `escapeValue: false` | React đã escape; bật sẽ hiện `&amp;` trong UI |
| `import './locales/i18n'` ở `main.tsx` **trước** `App` | `Providers` đọc `i18n.language` ngay lần render đầu |

`initialLang()`: `localStorage['wgs.lang'] === 'en' ? 'en' : 'vi'` — mặc định **tiếng Việt**; guard
`typeof localStorage === 'undefined'` cho môi trường test/SSR.

```ts
export const LANG_KEY = 'wgs.lang'
export async function changeLanguage(lang: Lang) {
  localStorage.setItem(LANG_KEY, lang)
  await i18n.changeLanguage(lang)
}
```

### 1.2 Chuyển ngôn ngữ trên UI

`AppLayout` header render `Segmented` hai lựa chọn `VI` / `EN`, value = `i18n.language`, `onChange` gọi
`void changeLanguage(value as Lang)`. Đổi ngôn ngữ **không** reload trang: mọi `t()` re-render, `ConfigProvider`
đổi `locale` antd (xem §2.3).

### 1.3 Hai file resource

| File | Dòng | Vai trò |
|------|------|---------|
| `src/locales/vi.json` | 627 | nguồn chính (ngôn ngữ mặc định) |
| `src/locales/en.json` | 627 | bản dịch, **phải** cùng tập key |

Tổng: **563 key** (kiểm tra bằng `i18n:check`).

### 1.4 Cấu trúc key

Đa số là namespace theo màn hình/nghiệp vụ:

| Namespace | Số key | Dùng ở |
|-----------|--------|--------|
| `app` | 3 | tên app, tiêu đề chung |
| `common` | 28 | Lưu / Huỷ / Thử lại / Có / Không / Đang tải… |
| `nav` | 13 | sidebar, thu gọn/mở rộng |
| `auth` | 24 | đăng nhập, vai trò, đổi mật khẩu, no-role |
| `classes` / `detail` | 27 / 9 | danh sách + chi tiết lớp |
| `assignment` / `assignments` | 39 / 28 | bài tập (giảng viên / sinh viên) |
| `plan` | 4 | kế hoạch chấm |
| `step` | 125 | **nhiều nhất** — step editor, assertion, DB check, câu mô tả |
| `students` / `components` / `transcript` / `scores` | 16 / 21 / 17 / 4 | tab trong lớp |
| `submitModal` / `submission` / `result` | 13 / 28 / 32 | nộp bài, xem ZIP, kết quả |
| `assignments`, `practice`, `landing` | 28 / 4 / 7 | danh sách, trang chủ |
| `ai` / `aiChat` | 17 / 21 | thẻ giải thích / chat |
| `admin` | 23 | import người dùng |
| `errors` | 8 | 404, lỗi mạng |

⚠️ **Ngoại lệ**: 5 key nằm phẳng ở gốc, không thuộc namespace nào:

| Key | Giá trị (vi) |
|-----|--------------|
| `schemaTitle` | “JSON Schema chuẩn” |
| `importTitle` | “Nhập Postman / OpenAPI” |
| `importPlaceholder` | “Dán JSON collection hoặc spec vào đây” |
| `importInvalidFile` | “Hãy dán nội dung JSON” |
| `importPreview` | “Tạo được {{count}} bước” |

Đây là di sản từ giai đoạn đầu của step editor. Khi sửa, đừng đổi tên (nhiều component đang trỏ tới), và
đừng nhân bản thêm key phẳng mới — dùng namespace.

### 1.5 Nội suy và fallback

| Mẫu | Ví dụ |
|-----|-------|
| Nội suy | `t('importPreview', { count: steps.length })` → “Tạo được 3 bước” |
| Fallback khi key có thể chưa có | `t('step.typeOptions.' + type, { defaultValue: type })` |
| Dịch theo điều kiện | `t(identity.role === 'LECTURER' ? 'auth.lecturer' : 'auth.student')` |

Không dùng pluralization (`_one`/`_other`) — tiếng Việt không biến đổi hình thái, các câu số lượng đều
viết dạng “{{count}} bước”.

### 1.6 `i18n:check` — chặn build khi lệch key

`scripts/i18n-check.mjs`: flatten cả hai JSON thành tập đường dẫn `a.b.c`, so sánh hai chiều:

```
Missing in en.json:  <các key chỉ có ở vi>
Missing in vi.json:  <các key chỉ có ở en>
→ process.exit(1)
```

Chạy tự động trong `npm run build` (`i18n:check && tsc -b && vite build`), nên **không thể** merge một
key chỉ tồn tại ở một ngôn ngữ. Chạy riêng: `npm run i18n:check`.

Quy ước: thêm key mới → thêm **cả hai** file trong cùng commit, giữ nguyên thứ tự nhóm để diff dễ đọc.
---

## 2. Theme

### 2.1 `shared/theme/tokens.ts` (36 dòng)

Toàn bộ màu nằm ở đây, **không** hard-code hex trong TSX/CSS (quy ước ghi ngay đầu file).

| Token | Giá trị | Dùng cho |
|-------|---------|----------|
| `primary` | `#C8102E` | đỏ trường — nút chính, nav active, brand |
| `primaryHover` | `#A00C24` | hover/pressed |
| `primaryLight` | `#FFF5F5` | nền nhạt của vùng được chọn |
| `layoutBg` | `#F5F6F8` | nền trang sau card |
| `surface` | `#FFFFFF` | nền card/panel |
| `textOnPrimary` | `#FFFFFF` | chữ trên nền đỏ |
| `border` | `#F0F0F0` | divider, viền |
| `statusActive` / `statusArchived` | `#23C181` / `#BFBFBF` | trạng thái lớp |
| `success` / `warning` / `error` / `info` | `#23C181` / `#F59E0B` / `#EF4444` / `#3B82F6` | ngữ nghĩa |
| `neutral` | `#6B7280` | chữ phụ, disabled |

Đổi màu thương hiệu = đổi `primary` + các sắc độ dẫn xuất trong **một** file này.

### 2.2 `ConfigProvider` — `app/providers.tsx` (46 dòng)

```tsx
<ConfigProvider
  locale={i18n.language === 'vi' ? viVN : enUS}
  theme={{ token: {
    colorPrimary: colors.primary, colorLink: colors.primary,
    colorBgLayout: colors.layoutBg, colorBgContainer: colors.surface,
    borderRadius: 6, fontFamily: "Roboto, -apple-system, 'Segoe UI', sans-serif",
  } }}
><AntdApp>{children}</AntdApp></ConfigProvider>
```

| Quyết định | Lý do |
|-----------|-------|
| **Một** `ConfigProvider` duy nhất ở gốc | không màn hình nào tự bọc provider riêng (dễ lệch theme) |
| `token` thay vì `components` | muốn thống nhất toàn cục; chưa có ghi đè theo component |
| `AntdApp` | `App.useApp()` cho `message`/`modal`/`notification` có context + theme |
| `fontFamily` Roboto | font được import trong `main.tsx` qua `@fontsource/roboto` (400/500/700) |

Quy ước: **không** gọi `message.success()` tĩnh. Dùng `const { message } = App.useApp()` để message nằm
trong cây React (đúng theme + đúng `ConfigProvider`).

### 2.3 `QueryClient`

```ts
new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false, retry: 1 } } })
```

Tắt refetch khi focus (Review 2026-10-05): dữ liệu chấm bài có thể đổi trong lúc đang xem, tự refetch sẽ
làm bảng nhảy. Retry 1 lần cho lỗi mạng thoáng qua; lỗi 4xx không nên retry (axios interceptor đã xử lý 401).

### 2.4 Không có dark mode

Chưa hỗ trợ `theme.darkAlgorithm`. Mọi bảng màu giả định nền sáng; nếu thêm dark mode phải soát lại các
chỗ hard-code `'#fff'` trong style inline (còn khá nhiều trong `AiChatSidebar`, `ToolExecutionCard`).

---

## 3. Định dạng

### 3.1 `formatDateTime(iso, lang)` — `shared/format/formatDateTime.ts` (18 dòng)

```ts
if (iso === null || iso === undefined) return ''
try {
  return new Intl.DateTimeFormat(lang, {
    dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Ho_Chi_Minh',
  }).format(new Date(iso))
} catch { return iso }
```

| Quyết định | Lý do |
|-----------|-------|
| Ghim `Asia/Ho_Chi_Minh` | backend lưu UTC; để mặc định thì máy cấu hình UTC sẽ hiện giờ UTC (Review 2026-10-10) |
| `catch` trả `iso` | ngày hỏng hoặc `lang` lạ → hiện nguyên chuỗi, **không** để ô trống |
| `null`/`undefined` → `''` | ô bảng trống thay vì “Invalid Date” |
| `lang` truyền vào | `i18n.language` quyết định định dạng ngày |

Đây là **helper định dạng duy nhất** trong `src/shared/format/`. Điểm số được format tại chỗ (`score.toFixed(1)`,
`weight * 100`), không có helper riêng — xem [06-feature-lop-hoc.md](06-feature-lop-hoc.md) và
[09-feature-sinh-vien.md](09-feature-sinh-vien.md).

### 3.2 Nơi dùng

| Màn hình | Cột |
|----------|-----|
| `MySubmissionsPage` | Thời gian nộp |
| `SubmissionResultPage` | thời gian chấm từng step |
| `AssignmentSubmissionsPage` | Thời gian nộp |
| `AiExplanationCard` | “Tạo lúc …” |---

## 4. `shared/ui` — các component còn lại

Đã trình bày ở chương khác: `ListPage`, `FilterBar`, `RowActions`, `StandardPagination`
([05](05-mau-man-hinh-danh-sach.md)); `AiExplanationCard` ([12](12-tro-ly-ai.md)). Dưới đây là phần còn lại.

### 4.1 `StepDetailView` (412 dòng) + `stepDetail.ts` (123 dòng)

Component hiển thị chi tiết **một bước chấm** cho cả hai đối tượng:

| Variant | Ai xem | Nội dung |
|---------|--------|----------|
| `contract` | sinh viên | request (method, path, query, headers, body) + status mong đợi; **che bí mật** |
| `full` | giảng viên | tất cả: assertion, extract, connection DB, timeout, required, check kỹ thuật |

#### `stepDetail.ts` — chuẩn hoá hai hình dạng dữ liệu

```ts
interface StepDetailModel { order, name, description, stepType, weight, timeoutMs, required?, config }
```

| Hàm | Việc |
|-----|------|
| `normalizeLecturerStep(step: TestStep)` | `config` là **chuỗi JSON** → parse |
| `normalizeStudentStep(step: StepResponse)` | `type` thay cho `stepType`, `config` đã là object, **không** có `required` |
| `parseConfig(raw)` | object → nguyên; chuỗi → `JSON.parse` (lỗi/rỗng → `null`); không phải object → `null` |
| `isRecord(v)` | object không phải array |
| `stringPairs(v)` | object → mảng `[key, string]` để render bảng |
| `maskHeaders(pairs)` | giá trị của key nhạy cảm → `***`, **giữ key** |
| `maskSensitiveValues(v)` | che đệ quy trong body/query (mọi độ sâu) |

`SENSITIVE_KEYS` (17 khoá, lowercase): `authorization`, `cookie`, `set-cookie`, `proxy-authorization`, `x-api-key`,
`x-gateway-secret`, `password`, `passwd`, `pwd`, `pass`, `secret`, `token`, `api_key`, `apikey`, `access_token`,
`refresh_token`, `auth`.

Danh sách này **phản chiếu** `HttpLogService` phía backend (Review 2026-10-09) — sửa một bên phải sửa bên kia,
nếu không sinh viên sẽ thấy header mà log backend đã che.

#### Cấu trúc render

```
header:  #<order>  <name>  <Tag loại bước>  Trọng số: <weight>   (full: timeout, Tag Bắt buộc)
         <description>
config null → “JSON không hợp lệ”
HTTP_REQUEST     → method + path + status, query, headers, body, (full) assertions, extracts
DB_QUERY         → (full) connection, query, expected {row_count, columns}
DB_SCHEMA_CHECK  → (full) connection, từng check diễn giải thành câu, (full) bảng field thô
DB_MIGRATION     → (full) connection, từng statement
DELAY            → “Chờ <ms> ms”
EXTRACT          → từng extract diễn giải
```

#### `AssertionBlock` — render theo dữ liệu, không theo `switch(kind)`

Với mỗi assertion: `Tag` kind (dịch qua `step.assertionKindOptions.*`), rồi **mọi** field còn lại:

- scalar → bảng `label: value` (`ASSERTION_FIELD_LABELS` dịch 7 field phổ biến: `path`, `equals`, `text`,
  `exists`, `value`, `pattern`, `json`; field lạ hiện nguyên tên);
- object/array → `JsonBlock` pretty-print;
- `assertions` lồng nhau (`any_of`) → đệ quy với `depth + 1`, thụt lề 16px mỗi cấp.

Đặc biệt: `kind === 'json_path'` mà **không** có `exists` → thêm dòng “Tồn tại: Có”, vì grader coi thiếu
`exists` là “phải tồn tại”. Trước đây view dùng `switch` nên 7 loại assertion (`json_path_equals`,
`array_length`, `contains_item`, `greater_than`, `less_than`, `matches_regex`, `any_of`) chỉ hiện mỗi Tag
rỗng (Review 2026-11-21).

#### Câu tiếng Việt thay cho từ vựng grader

| Hàm | Ví dụ |
|-----|-------|
| `checkSentence` | `TABLE_EXISTS books` → “Bảng «books» phải tồn tại”; `COLUMN_EXISTS books.id bigint` → “Cột «id» trong bảng «books» phải có kiểu bigint” |
| `expectedQueryRows` | `{row_count: 1, columns: ['id','name']}` → 2 dòng “Số dòng mong đợi: 1”, “Cột mong đợi: id, name”; field lạ hiện nguyên key |
| `extractSentence` | “`bookId` ← body.id (từ response body)” |

`checkFields` là bảng field thô cho giảng viên (`Object.entries(check)`).

#### Điểm cần biết

- Không tự fetch: nhận `model` đã chuẩn hoá, nên dùng được ở mọi nơi có step.
- `model.config === null` → chỉ hiện header + “JSON không hợp lệ”; **không** ném lỗi.
- `ConnectionBlock` chỉ render ở `full`; `password` trong connection hiện nguyên văn — chỉ giảng viên thấy.

### 4.2 `ErrorState` (32 dòng)

```tsx
<Result status="error" title={title ?? message} subTitle={title ? message : undefined}
        extra={<Button type="primary" onClick={onRetry}>{t('common.retry')}</Button>} />
```

| Prop | Ý nghĩa |
|------|---------|
| `title` | tiêu đề chung của màn hình (tuỳ chọn) |
| `message` | lý do cụ thể (bắt buộc) |
| `onRetry` | luôn có — màn hình lỗi phải có đường thoát |

Không có `title` → `message` làm tiêu đề. Dùng khi load thất bại và **không còn gì** để hiển thị (khác
`Alert` dùng khi vẫn còn nội dung cũ).

### 4.3 `ResultScopeBadge` (23 dòng)

| `scope` | Render |
|---------|--------|
| `FULL` | `Tag` xanh “Toàn bài” |
| `PLAN` | `Tag` “<tên plan>” (`planName ?? '—'`) |
| khác/`null`/`undefined` | `null` |

Trường hợp thứ ba là chủ ý (Review 2026-10-10): backend cũ chưa trả `scope`, gắn nhãn `PLAN` sẽ sai. Không
có `planName` thì hiện `—`, không vỡ layout.

### 4.4 `ComingSoon` (20 dòng)

`Typography.Title` (nếu có `title`) + `Empty` “Sắp ra mắt”. Placeholder của các phase chưa làm; hiện
**không còn route nào dùng** — giữ lại cho tính năng tiếp theo, đừng xoá nếu chưa soát `router.tsx`.

### 4.5 `StandardPagination` (28 dòng)

Đã giải thích ở [05](05-mau-man-hinh-danh-sach.md) §3: chuyển `meta.page` (0-based) ↔ `current` (1-based) của
antd và tắt `showSizeChanger`.
### 4.6 `selectSearch.ts` (28 dòng)

Tìm kiếm trong `Select` bỏ dấu tiếng Việt và không phân biệt hoa thường:

```ts
fold(value) = value.normalize('NFD').replace(/[\u0300-\u036f]/g, '')
                   .replace(/đ/g, 'd').replace(/Đ/g, 'D').toLowerCase()
filterOptionByLabel(input, option) = fold(input) ⊆ fold(label) || fold(input) ⊆ fold(value)
```

| Chi tiết | Lý do |
|----------|-------|
| So khớp cả `label` **và** `value` | nhãn “B22DCKH024 — Vũ Công Tuấn Dương”: gõ mã hay gõ tên đều trúng |
| `đ → d` thủ công | NFD không tách `đ` (không phải dấu tổ hợp) |
| `input` rỗng → `true` | hiện toàn bộ danh sách |
| Dùng cho `FilterBar` select và `ConversationSelector` | một quy tắc tìm kiếm cho mọi select |

Component dùng: truyền `filterOption={filterOptionByLabel}` và `optionFilterProp="label"` (antd 6 không
tự gọi hàm này nếu thiếu `optionFilterProp`).


---

## 5. Cạm bẫy

| Cạm bẫy | Chi tiết |
|---------|----------|
| Thêm key chỉ ở `vi.json` | `npm run build` fail ở `i18n:check` |
| Hard-code hex trong TSX | lệch theme; phải dùng `colors.*` |
| Gọi `message.success` tĩnh | mất theme/context; dùng `App.useApp()` |
| Đổi `primary` mà quên `primaryHover`/`primaryLight` | hover và nền nhạt lệch tông |
| Format ngày bằng `toLocaleString()` trần | hiện UTC trên máy UTC; dùng `formatDateTime` |
| Dùng `formatDateTime` cho số/điểm | helper này chỉ dành cho ngày giờ |
| Che bí mật ở backend nhưng quên `StepDetailView` | sinh viên vẫn thấy header/body gốc trong contract |
| Sửa `SENSITIVE_KEYS` một phía | log backend và UI lệch nhau |




