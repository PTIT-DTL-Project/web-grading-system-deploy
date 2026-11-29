# 05 — Mẫu màn hình danh sách (useList + ListPage + FilterBar)

> Đọc kèm: [04-tang-api.md](04-tang-api.md) (endpoint), [06](06-feature-lop-hoc.md)/[07](07-feature-bai-tap.md)/[09](09-feature-sinh-vien.md)
> (các trang dùng mẫu này).

---

## 1. Vì sao có mẫu chung

Trước mẫu này, mỗi trang tự giữ `page`, `loading`, `error`, tự viết `Table` + `Pagination` +
`useEffect` fetch. Hệ quả: mỗi trang xử lý race condition một kiểu, filter không lưu vào URL,
nút “Thử lại” khi lỗi có trang có trang không. Mẫu chung gom 4 việc về một chỗ:

| Việc | Nơi xử lý |
|------|-----------|
| State + fetch + race + phân trang | `shared/hooks/useList.ts` |
| Khung UI (title, filter bar, table, empty, error, pagination) | `shared/ui/ListPage.tsx` |
| Điều khiển filter (text/select/builder) | `shared/ui/FilterBar.tsx` |
| Cột hành động | `shared/ui/RowActions.tsx` |

Trang danh sách điển hình chỉ còn ~3 phần: định nghĩa `columns`, định nghĩa `filters`, và
`fetcher` gọi endpoint.

```tsx
<ListPage<ClassResponse, ClassesFilters>
  fetcher={(params) => listClasses(params.page, params.size, serializeSearchRules(params.rules), serializeStatus(params.rules))}
  filters={filterConfig}
  initialFilters={{ rules: [] }}
  columns={columns}
  rowKey="id"
  headerTitle={t('classes.title')}
  headerActions={<Button …/>}
  refreshToken={refreshToken}
/>
```

---

## 2. `useList` — máy trạng thái của một danh sách

### 2.1 Kiểu

```ts
interface UseListParams<T, F extends ListFilters> {
  fetcher: (params: { page: number; size: number } & F) => Promise<Page<T>>
  filters: F                 // giá trị khởi tạo (initialFilters)
  pageSize?: number          // mặc định 20
  debounceMs?: number        // mặc định 300 (chỉ dùng cho việc ghi URL)
  persistFilters?: boolean   // mặc định true — hydrate từ URL + ghi lại URL
  refreshToken?: number      // tăng số này để ép fetch lại
  submitOnEnter?: boolean    // chế độ “bấm Lọc mới áp dụng”
}
```

```ts
interface UseListResult<T, F> {
  rows: T[]; meta: PageMeta; loading: boolean; error: unknown
  reload(): void                                  // fetch lại trang hiện tại
  page: number; setPage(page: number): void
  filters: F                                      // giá trị đang gõ
  submittedFilters: F                             // giá trị đã áp dụng (đang fetch)
  setFilter(key, value): void                     // gõ → áp dụng ngay (trừ submit mode)
  submitFilterValue(key, value): void             // select: áp dụng ngay cả ở submit mode
  submitFilters(): void                           // nút “Lọc”: áp dụng + về trang 0
  resetFilters(): void                            // nút “Xóa lọc”
}
```

`ListFilters` là interface rỗng `{}` để mọi bộ filter tự mở rộng:

```ts
interface ClassesFilters extends ListFilters { rules: FilterRule[] }
interface AssignmentFilters extends ListFilters { search: string; published?: string }
```

### 2.2 Hai bản filter: `filters` vs `submittedFilters`

```
người dùng gõ
   │ setFilter('search', 'abc')
   ▼
filters = { search: 'abc' }          ← điều khiển value của input
   │
   ├─ submitOnEnter = false → submittedFilters = filters ngay → fetch
   └─ submitOnEnter = true  → chờ submitFilters()/Enter
                                ▼
                          submittedFilters = { search: 'abc' } → fetch
```

Vì sao cần hai bản: ở chế độ submit, input phải hiển thị chữ đang gõ nhưng **không** được fetch
theo từng ký tự (mỗi ký tự = 1 request + 1 lần ghi URL). `submittedFilters` là cái duy nhất nằm
trong dependency array của effect fetch.

### 2.3 `submitFilterValue` — ngoại lệ cho select

Chọn một option là quyết định rời rạc, không phải đang gõ; nếu bắt chờ nút Lọc thì người dùng
tưởng filter hỏng. `submitFilterValue` cập nhật **cả hai** bản rồi `setPage(0)` trong một lần,
tránh bẫy “gọi setFilter rồi submitFilters ngay” (lúc đó `submittedFilters` vẫn là giá trị cũ).

### 2.4 Vòng đời một lần fetch

```ts
useEffect(() => {
  const controller = new AbortController()
  setLoading(true)
  fetcher({ page, size: pageSize, ...submittedFilters })
    .then((data) => { if (controller.signal.aborted) return; setRows(data.result); setMeta(data.meta); setError(null) })
    .catch((err) => { if (controller.signal.aborted || isCancel(err)) return; setError(err) })
    .finally(() => { if (controller.signal.aborted) return; setLoading(false) })
  return () => controller.abort()
}, [page, pageSize, submittedFilters, submitVersion, fetcher])
```

| Thành phần | Vai trò |
|-----------|---------|
| `controller` | chặn request cũ ghi đè state mới (không huỷ HTTP — xem file 04 §8) |
| `submittedFilters` | object mới mỗi lần set → effect chạy |
| `submitVersion` | tăng khi `reload()`, `submitFilters()`, `resetFilters()`, đổi `refreshToken`, đổi `initialFilters` |
| `fetcher` | **phải ổn định** — xem cảnh báo §2.7 |

⚠️ `setError` không reset `rows`. Khi lỗi mà vẫn còn dữ liệu cũ, UI hiện bảng + `Alert`
(xem `ListPage` §3.3); chỉ khi `rows` rỗng mới hiện `ErrorState` toàn khung.

### 2.5 Đồng bộ URL

| Chiều | Code | Chi tiết |
|-------|------|----------|
| Đọc lúc mount | `readFiltersFromUrl()` | mỗi query param được `JSON.parse`; parse fail thì giữ string |
| Gộp | `{ ...filters, ...urlFilters }` | URL thắng giá trị mặc định |
| Ghi | `writeFiltersToUrl(submittedFilters)` sau `debounceMs` | bỏ `''`, `undefined`, `null`; string giữ nguyên, còn lại `JSON.stringify` |
| Cơ chế | `history.replaceState` | không thêm history entry, không remount router |

Ví dụ URL: `/classes?rules=%5B%7B%22field%22%3A%22status%22%2C%22value%22%3A%22ACTIVE%22%7D%5D`
(decode: `rules=[{"field":"status","value":"ACTIVE"}]`).

Vì sao dùng `replaceState` chứ không `navigate`/`setSearchParams`: `navigate` sẽ khiến router
coi như điều hướng mới (scroll reset, có thể remount), còn mục tiêu ở đây chỉ là “F5 vẫn giữ filter”.

### 2.6 Đồng bộ `initialFilters` từ cha

```ts
const lastFiltersRef = useRef(filters)
useEffect(() => {
  if (shallowEqualFilters(lastFiltersRef.current, filters)) return
  lastFiltersRef.current = filters
  setLocalFilters(filters); setSubmittedFilters(filters)
  setSubmitVersion(v => v + 1); setPage(0)
}, [filters])
```

So sánh **theo giá trị primitive**, không theo identity. Hai lý do (comment trong code ghi rõ):

1. `StrictMode` chạy effect 2 lần; nếu dùng cờ “first mount” thì lần thứ hai bị hiểu là cha đổi
   filter và reset mất filter hydrate từ URL — deep link `/student/submissions?assignmentId=…`
   từng bị đổi thành “tất cả bài nộp” vì lỗi này (Review: 2026-11-22).
2. Cha hay truyền literal `initialFilters={{ … }}` (object mới mỗi render); so sánh identity sẽ
   fetch lại vô hạn.

Hệ quả: `initialFilters` chỉ nên chứa **primitive** (string/number/boolean) hoặc mảng được thay
bằng reference mới khi thực sự đổi (như `rules`) — nếu không, thay đổi bên trong object lồng nhau
sẽ không được phát hiện.

### 2.7 ⚠️ `fetcher` phải ổn định

`fetcher` nằm trong dependency array. Nếu truyền arrow function inline **và** hàm đó phụ thuộc
state thay đổi liên tục, mỗi render sẽ tạo hàm mới → fetch lại. Hai cách đang dùng:

| Cách | Ví dụ |
|------|-------|
| Inline + không phụ thuộc state | `ClassesPage` (chỉ dùng `params`) |
| `useCallback` | `AssignmentResultsPage` (phụ thuộc `focusedSubmission`, `studentCode`) |

---

## 3. `ListPage` — khung hiển thị (202 dòng)

### 3.1 Props

| Prop | Kiểu | Mặc định | Ghi chú |
|------|------|----------|---------|
| `fetcher` | `(params) => Promise<Page<T>>` | — | chuyển thẳng cho `useList` |
| `filters` | `FilterConfig<F>[]` | — | cấu hình filter bar |
| `initialFilters` | `F` | — | giá trị mặc định + nguồn đồng bộ |
| `columns` | `TableColumnsType<T>` | — | cột antd |
| `tableScrollX` | number \| string | — | **chỉ** set `scroll.x` khi có giá trị |
| `tableLayout` | `'auto' \| 'fixed'` | — | chuyển cho `Table` |
| `pageSize` | number | 20 | |
| `rowKey` | `keyof T \| (row) => string` | — | |
| `headerTitle` | string | — | `Typography.Title level={4}`, margin 0 |
| `headerActions` | ReactNode | — | nút bên phải title |
| `emptyTitle` | string | — | dùng cho `Empty` **và** `ErrorState.title` |
| `emptyHint` | string | — | dòng phụ 13px, opacity .65 |
| `showTotal` | `(total) => ReactNode` | — | chuyển cho pagination |
| `onRefresh` | `() => void` | — | gọi thêm khi bấm Thử lại |
| `refreshToken` | number | — | tăng để fetch lại (sau mutation) |
| `sortField` / `sortOrder` | `keyof T` / `'ascend'\|'descend'` | — | sort **client-side** trên trang hiện tại |
| `onSortChange` | `(field, order) => void` | — | cho cha giữ state sort |
| `columnSorter` | `Record<string, (a,b)=>number>` | — | comparator đặc biệt (vd. thứ tự ACTIVE trước ARCHIVED) |

### 3.2 Chế độ submit được bật tự động

```ts
const hasSubmitMode = filters.some((f) => f.submitOnEnter || f.type === 'builder')
```

Trang nào có filter builder **hoặc** filter text đánh dấu `submitOnEnter` sẽ tự có nút **Lọc** /
**Xóa lọc** và không fetch theo từng ký tự. `ListPage` truyền `submitOnEnter: hasSubmitMode`
xuống `useList` và `showActions={hasSubmitMode}` xuống `FilterBar`.

### 3.3 Ba trạng thái hiển thị

| Điều kiện | UI |
|-----------|-----|
| `error && rows.length === 0` | `ErrorState` (Result đỏ) + nút Thử lại = `reload()` + `onRefresh?.()` |
| `!error && rows.length === 0 && !loading` | `Empty` + `emptyTitle` + `emptyHint` |
| còn lại | `Alert` lỗi (nếu có) + `Table` (kể cả khi đang loading, antd hiện spinner) |

⚠️ `Alert`/`ErrorState` nhận `error.message` **trực tiếp**, không qua `getErrorMessage`.
Với `ApiError(kind:'network')` message là `''` → tiêu đề trống. Khi cần thông báo thân thiện,
trang nên truyền `emptyTitle` và tự hiện `message.error(toMessage(err))` ở nơi phát sinh lỗi
(các trang hiện tại đều làm vậy cho mutation).

### 3.4 Sort: client-side trên trang hiện tại

`ListPage` **không** gửi `sort` lên server. Nó giữ `localSortField/localSortOrder`, và:

```ts
const comparator = columnSorter?.[String(effectiveSortField)]
if (comparator) return [...rows].sort(comparator)
// ngược lại: null đứng đầu khi ascend; string dùng localeCompare; number trừ nhau
```

`handleTableChange` nhận `sorter` (có thể là array khi multi-sort), lấy phần tử đầu, cập nhật
state, **reset về trang 0** nếu có sort, rồi gọi `onSortChange` để cha đồng bộ (một số trang cần
biết sort để đổi `sortOrder` của cột).

Hệ quả cần biết: sort chỉ đúng trong 20 dòng của trang hiện tại. Với dữ liệu nhiều trang, muốn
sort toàn bộ phải làm ở server (hiện chưa có endpoint nhận `sort`).

### 3.5 Phân trang: 0-based ↔ 1-based

```ts
standardPagination({ meta, currentPage: page, onPageChange: setPage, showTotal })
// → { current: page + 1, pageSize: meta.pageSize, total: meta.total,
//     showSizeChanger: false, onChange: (p) => setPage(p - 1) }
```

`meta.page` từ backend là **0-based**; antd `current` là **1-based**. Quên chuyển sẽ lệch một
trang, hoặc hiện “0” ở ô phân trang.

---

## 4. `FilterBar` (203 dòng)

### 4.1 `FilterConfig`

```ts
interface FilterConfig<F> {
  key: keyof F
  type: 'text' | 'select' | 'builder'
  label: string
  placeholder?: string
  options?: { label: string; value: string }[]
  submitOnEnter?: boolean
  fields?: { name: string; label: string; type: 'text' | 'select'; options?: … }[]
}
```

### 4.2 Ba loại

| Loại | UI | Hành vi |
|------|----|---------|
| `text` | `Input` width 260, `allowClear` | `onChange` → `setFilter`; Enter → submit nếu ở submit mode và có giá trị |
| `select` | `Select` width 260, `showSearch`, `optionFilterProp="label"`, `filterOption={filterOptionByLabel}` | chọn → `submitFilterValue` (áp dụng ngay) |
| `builder` | Tag các luật đã thêm + `Select` chọn field + input/select giá trị | thêm/xoá/sửa luật, mỗi luật là `{field, value}` |

`filterOptionByLabel` (trong `selectSearch.ts`) so khớp không phân biệt hoa/thường **và** không dấu
— cần cho danh sách lớp/sinh viên có tên tiếng Việt.

### 4.3 Builder hoạt động thế nào

`fields` khai báo các trường có thể lọc. `rules` là mảng `{field, value}` nằm trong filters.

| Thao tác | Code | Lưu ý |
|----------|------|-------|
| Thêm luật | chọn field ở `Select` (chỉ hiện field chưa có luật) → `handleAddRule(fieldName)` | luật mới có `value: ''` |
| Sửa giá trị | `handleRuleValueChange(selectedField.name, value)` | chỉ luật **cuối cùng** được sửa (xem dưới) |
| Xoá luật | `Tag closable` → `handleRemoveRule(fieldName)` | xoá theo field, mỗi field tối đa 1 luật |
| Enter trong ô text | `handleSubmitRule()` → `onSubmit?.()` | chỉ submit nếu có giá trị |
| Chọn option của luật select | `handleRuleValueChange` + `handleSubmitRule()` | áp dụng ngay |

⚠️ `selectedField` = `fields.find(f => f.name === rules[rules.length - 1]?.field)` — **luật cuối**.
Vì vậy thứ tự thêm luật quan trọng: muốn sửa luật “name” phải xoá các luật sau nó rồi thêm lại.
Đây là giới hạn đã biết của thiết kế Tag + một ô nhập, không phải bug ngẫu nhiên.

### 4.4 Nút hành động

Chỉ hiện khi `showActions && hasSubmitMode`:

| Nút | Handler | Hành vi |
|-----|---------|---------|
| **Lọc** (`type="primary"`) | `onSubmit` | áp dụng `localFilters` → fetch, về trang 0 |
| **Xóa lọc** | `onClear` | trở về `initialFilters`, fetch, **và ghi URL** ngay (không debounce) |

---

## 5. `RowActions` (114 dòng)

```ts
interface RowAction {
  key: string; label: string; icon?: ReactNode
  danger?: boolean; disabled?: boolean; hidden?: boolean
  confirmTitle?: string; confirmDescription?: string; confirmOkText?: string
  onClick: () => void
}
```

| Hành vi | Chi tiết |
|---------|----------|
| Một nút chính + menu “…” | `primary` giữ visible (vd. “Xem kết quả”), phần còn lại vào `Dropdown` |
| Không có action nào | chỉ render `primary` (hoặc `null`) |
| `hidden` | bị lọc khỏi menu (vd. “Công bố” chỉ cho bài chưa publish) |
| `confirmTitle` | mở `modal.confirm` thay vì chạy ngay; `okButtonProps.danger` theo `danger` |
| `disabled` | disable menu item **và** kiểm tra lại trong `run()` (phòng đường gọi khác) |
| `align` | `center` mặc định — đã đổi từ `right` vì header “Thao tác” căn trái tạo khoảng trống lớn |

Lý do dùng `modal.confirm`: `Popconfirm` không neo được vào item bên trong `Dropdown` (menu
render ở portal khác).

---

## 6. Các component phụ trợ

| Component | Props | Hành vi |
|-----------|-------|---------|
| `ErrorState` | `{title?, message, onRetry}` | `Result status="error"`; có `title` thì message thành `subTitle` |
| `Empty` (antd) | — | dùng trực tiếp trong `ListPage` |
| `ResultScopeBadge` | `{scope}` | tag `FULL` / `PLAN` cho kết quả chấm |
| `ComingSoon` | `{title?, description?}` | placeholder cho trang chưa làm |

---

## 7. Checklist khi tạo trang danh sách mới

1. Khai báo `interface XFilters extends ListFilters` + `initialFilters` (primitive!).
2. Viết `fetcher` **không** phụ thuộc state không ổn định (hoặc `useCallback` đầy đủ deps).
3. Dùng `<ListPage>`; chỉ đặt `tableScrollX` khi bảng thật sự cần cuộn ngang (nếu không sẽ có
   scrollbar lạ — xem comment 2026-11-11 trong `ListPage`).
4. Cột hành động dùng `<RowActions>`; thao tác phá huỷ đặt `confirmTitle`.
5. Sau mutation: tăng `refreshToken` thay vì tự gọi `reload()` (để `ListPage` giữ state sort).
6. Kiểm tra: đổi filter → F5 → filter còn; bấm back sau khi vào chi tiết → filter còn; lỗi mạng
   → có nút Thử lại.
7. Thêm key dịch cho `emptyTitle`, `emptyHint`, `showTotal`.

---

## 8. Bẫy đã gặp (đọc trước khi sửa `useList`/`ListPage`)

| Bẫy | Triệu chứng | Cách tránh |
|------|-------------|-----------|
| `fetcher` inline phụ thuộc state | bảng nhấp nháy, request liên tục | `useCallback` hoặc chỉ dùng `params` |
| Dùng cờ “first mount” trong effect đồng bộ | mất filter từ URL khi reload (StrictMode) | so sánh giá trị như code hiện tại |
| Quên `setPage(0)` khi đổi filter | trang 3 + filter mới → bảng rỗng | `setFilter`/`submitFilters` đã làm; nếu tự viết thì nhớ |
| Quên +1/-1 phân trang | lệch trang, hiện 0 | dùng `standardPagination` |
| `refreshToken` bắt đầu từ 0 | effect bỏ qua lần đầu (điều kiện `> 0`) | tăng từ 0 lên 1 sau mutation là đủ |
| `initialFilters` là object mới mỗi render | fetch lặp | khai báo ngoài component hoặc `useMemo` |
| Sort client-side với dữ liệu nhiều trang | thứ tự sai | hiểu giới hạn; cần sort toàn bộ thì phải làm server |
