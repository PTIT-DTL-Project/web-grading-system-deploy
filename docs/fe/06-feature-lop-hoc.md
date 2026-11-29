# 06 — Feature Lớp học (giảng viên)

> Đọc kèm: [05-mau-man-hinh-danh-sach.md](05-mau-man-hinh-danh-sach.md) (mẫu `useList`/`ListPage`),
> [07-feature-bai-tap.md](07-feature-bai-tap.md) (tab Bài tập dùng chung `useAssignments`),
> [08-step-editor-va-cau-hinh-buoc.md](08-step-editor-va-cau-hinh-buoc.md) (test plan trong drawer).

---

## 1. Bản đồ component

```
/classes
└── ClassesPage                      danh sách lớp của giảng viên
     └── CreateClassModal            tạo lớp

/classes/:classId
└── ClassDetailPage
     ├── useClassDetail              GET /classes/{id}
     └── <Tabs>
          ├── AssignmentTab          bài tập của lớp (GRADED)
          │    ├── useAssignments    GET /assignments?classId&purpose=GRADED
          │    ├── CreateAssignmentModal / EditAssignmentModal
          │    └── <Drawer><TestPlanEditor/></Drawer>   → PlanCard → StepEditor
          ├── StudentsTab            danh sách sinh viên + import CSV
          │    └── useStudents       GET /classes/{id}/students
          ├── ScoreComponentsTab     cấu hình trọng số thành phần điểm
          │    └── useScoreComponents GET/PUT /classes/{id}/score-components
          └── TranscriptTab          bảng điểm cả lớp
               ├── useTranscript     GET /classes/{id}/transcript
               └── StudentScoreDrawer GET/PUT /classes/{id}/students/{code}/scores
```

---

## 2. `ClassesPage` (`features/classes/ClassesPage.tsx`, 215 dòng)

### 2.1 State

| State | Kiểu | Dùng cho |
|-------|------|----------|
| `createOpen` | boolean | mở `CreateClassModal` |
| `refreshToken` | number | tăng sau khi tạo/archve → `ListPage` fetch lại |
| `sortField` | `keyof ClassResponse` (mặc định `createdAt`) | cột đang sort |
| `sortOrder` | `'ascend' \| 'descend'` (mặc định `descend`) | chiều sort |
| `archivingId` | `string \| null` | disable nút archive của đúng dòng đang xử lý |

### 2.2 Filter: builder 3 trường + serialize

```ts
interface FilterRule { field: 'name' | 'semester' | 'status'; value: string }
interface ClassesFilters extends ListFilters { rules: FilterRule[] }
```

| Hàm | Việc | Ví dụ |
|-----|------|-------|
| `serializeSearchRules(rules)` | ghép `name`/`semester` thành `field:value;…`, bỏ rỗng | `[{field:'name',value:'CNTT'}]` → `'name:CNTT'` |
| `serializeStatus(rules)` | tìm đúng luật `status`, trả string hoặc `undefined` | → `'ACTIVE'` |

Backend nhận `search` dạng chuỗi `field:value;` (không phải JSON) — đây là định dạng của endpoint
`GET /api/v1/classes`, không phải do FE tự nghĩ ra.

### 2.3 Cột

| Cột | Render | Ghi chú |
|-----|--------|---------|
| Tên lớp | `Typography.Link` + `Tooltip` → `navigate('/classes/:id')` | tên lớp **là** điểm điều hướng; nút “Mở” đã bị bỏ (2026-11-21) |
| Học kỳ | text, center, width 110 | |
| Trạng thái | `Tag` xanh `ACTIVE` / `Tag` xám + icon `?` + tooltip `ARCHIVED` | tooltip giải thích lớp đã lưu trữ |
| Ngày tạo | `formatDateTime` | |
| Thao tác | `Popconfirm` + nút `Lưu trữ` (chỉ `ACTIVE`) | `loading={archivingId === row.id}` |

Mỗi cột có `sorter: true` và `sortOrder` chỉ khác `null` khi đang là cột sort — cần thiết để antd
hiện đúng mũi tên.

### 2.4 `handleArchive(classId)`

```ts
setArchivingId(classId)
try { await archiveClass(classId); message.success(t('classes.archived')); setRefreshToken(v => v+1) }
catch (err) { message.error(toMessage(err)) }
finally { setArchivingId(null) }
```

Archive là **PUT** (không phải DELETE): lớp bị đánh dấu `ARCHIVED` và trở thành chỉ đọc, dữ liệu
điểm/bài nộp vẫn còn.

### 2.5 Cấu hình `ListPage`

| Prop | Giá trị | Vì sao |
|------|---------|--------|
| `tableLayout` | `"fixed"` | cột đều nhau, tên lớp không đẩy cột khác |
| `tableScrollX` | `840` | tổng width các cột |
| `pageSize` | 20 | khớp `PAGE_SIZE` |
| `columnSorter.status` | thứ tự `ACTIVE` trước `ARCHIVED` | sort theo alphabet sẽ ra `ACTIVE`/`ARCHIVED` tình cờ đúng, nhưng khai báo tường minh |

---

## 3. `CreateClassModal` (88 dòng)

| Prop | Kiểu |
|------|------|
| `open` | boolean |
| `onClose` | `() => void` |
| `onCreated` | `() => void` (cha tăng `refreshToken`) |

| Field | Rule | Lý do |
|-------|------|-------|
| `name` | required + `whitespace: true`, max **255** | `VARCHAR(255)` |
| `semester` | required + `whitespace`, max **20** | `VARCHAR(20)` — vượt sẽ thành 409 chung chung từ Postgres, nên chặn ở client là **có tác dụng thật** |

`handleFinish`: `createClass` → `message.success` → `form.resetFields()` → `onClose()` → `onCreated()`.
Khi lỗi: **giữ modal mở** và hiện `toMessage(error)`, để người dùng sửa ngay (400/409 đều có message
mô tả từ backend).

---

## 4. `ClassDetailPage` (106 dòng)

### 4.1 Trạng thái

| Nhánh | UI |
|-------|-----|
| `loading` | `Spin size="large"` giữa khung 400px |
| `error` | `Result status="error"` + message `toMessage(error)` + nút **Thử lại** (`reload`) + **Quay lại** (`/classes`) |
| `!klass` (không lỗi, không loading) | `Result status="404"` |
| có dữ liệu | header + banner lưu trữ + `Tabs` |

### 4.2 Header

- Nút quay lại (`ArrowLeftOutlined` → `/classes`) **nằm cạnh tiêu đề**, không nằm trong `PageHeader`.
- `Typography.Title level={3}` với `overflowWrap: 'anywhere'` — tên lớp dài không làm vỡ layout.
- Bên phải: học kỳ + `Tag` trạng thái (màu từ `colors.statusArchived/statusActive`).

### 4.3 Hợp đồng prop của 4 tab

Tất cả tab nhận cùng một bộ (trừ `TranscriptTab` không cần `archived`):

| Prop | Ý nghĩa |
|------|---------|
| `classId` | id lớp |
| `archived` | `klass.status === 'ARCHIVED'` → mọi nút sửa/xoá bị disable |
| `refreshToken` | tăng khi `refreshAll()` → tab tự `reload()` |
| `onSaved` | gọi sau mutation thành công → cha tăng `refreshToken` + `reload()` lớp |

`refreshAll` của cha:

```ts
const refreshAll = useCallback(() => { setRefreshToken(v => v + 1); reload() }, [reload])
```

⚠️ `reload()` trong `useClassDetail` không phải `useCallback` — nó là arrow mới mỗi render, nên
`refreshAll` cũng mới mỗi render. Hiện không gây loop vì `refreshAll` chỉ được truyền xuống tab,
không nằm trong effect deps của tab (tab dùng `onSaved?.()` trong handler).

### 4.4 `useClassDetail(classId)` (43 dòng)

| Trả về | Kiểu |
|--------|------|
| `klass` | `ClassResponse \| null` |
| `loading` | boolean |
| `error` | unknown |
| `reload` | `() => void` — tăng `version` nội bộ |

Effect phụ thuộc `[classId, version]`, có `AbortController`, bỏ qua setState khi đã abort, và
`.finally` cũng kiểm tra abort (tránh `setLoading(false)` của request cũ).

---

## 5. `AssignmentTab` (335 dòng)

### 5.1 Props và state

| Prop | Kiểu |
|------|------|
| `classId` | string |
| `ownerId` | string (lấy từ `klass.ownerId`) |
| `archived?` | boolean |
| `refreshToken?` | number |
| `onSaved?` | `() => void` |

| State | Kiểu | Dùng cho |
|-------|------|----------|
| `page` | number | phân trang (0-based) |
| `topic` | string | filter chủ đề (chính xác, server-side) |
| `modalOpen` | boolean | modal tạo bài tập |
| `plansFor` | `AssignmentResponse \| null` | mở drawer test plan cho bài này |
| `creating` / `saving` | boolean | trạng thái submit modal |
| `editing` | `AssignmentResponse \| null` | modal sửa |
| `pendingId` | `string \| null` | disable `RowActions` của dòng đang xử lý |

### 5.2 Dữ liệu

```ts
const { options: topicOptions } = useTopicOptions({ role: 'LECTURER', purpose: 'GRADED', classId })
const { data, loading, error, refetch, create, update, remove, publish } = useAssignments({
  classId, purpose: 'GRADED', topic: topic || undefined, page, refreshToken,
})
```

| Quyết định | Lý do (comment trong code) |
|-----------|------------------------------|
| `topic` là `Select` lấy từ API topics, không phải `Input` | filter chủ đề là **exact match**: gõ “quản lý” không khớp “quản lý sinh viên” → 0 dòng (báo lỗi 2026-11-12) |
| `Select` có `showSearch` + `filterOptionByLabel` | danh sách chủ đề dài, tên tiếng Việt |
| Đổi topic → `setPage(0)` | tránh trang cũ vượt quá số trang của kết quả mới |
| Test plan nằm trong `Drawer`, không phải row mở rộng | bảng có `scroll.x`, sửa trong vùng cuộn làm browser pan mỗi khi focus → nhãn bị cắt (2026-11-21) |

### 5.3 Handler

| Handler | Luồng |
|---------|-------|
| `handleCreate(values)` | `create({...values, classId, ownerId, purpose:'GRADED'})` → success → `onSaved()`; lỗi → `message.error` **và `throw`** để modal giữ dữ liệu |
| `handleDelete(id)` | `remove(id)` → success → `onSaved()` |
| `handleSaveEdit(req)` | `update(editing.id, req)` → success → đóng modal → `onSaved()`; lỗi → `throw` |
| `handlePublish(id)` | `publish(id)` → success → `onSaved()` |

`pendingId` bao quanh delete/publish; các handler đều `finally { setPendingId(null) }`.

### 5.4 Cột

| Cột | width | Ghi chú |
|-----|------:|---------|
| Tiêu đề | 260 | `Paragraph ellipsis rows=2` + `strong` |
| Chủ đề | 420 | ellipsis 2 dòng; rỗng → `—` |
| Trạng thái | 140 | `Tag green` Công bố / `Tag` Nháp |
| Ngày tạo | 150 | `toLocaleDateString(locale, { timeZone: 'Asia/Ho_Chi_Minh' })` |
| Thao tác | 110 | `RowActions` |

`scroll={{ x: 1080 }}` = tổng width (260+420+140+150+110). Trước đây để 1420 khi cột thao tác
còn 440 → có scrollbar “ma”.

### 5.5 `RowActions` của mỗi dòng

| Action | Điều kiện hiện | Điều kiện disable | Việc |
|--------|----------------|-------------------|------|
| Test plan | luôn | — | `setPlansFor(record)` |
| Kết quả | `published` | — | `/classes/:id/assignments/:aid/results` |
| Danh sách bài nộp | `published` | — | `…/submissions` |
| Công bố | `!published` | `archived` | `publish` |
| Sửa | luôn | `archived` | `setEditing` |
| Xoá | luôn | `archived` | confirm rồi `handleDelete` |

### 5.6 Drawer test plan

```tsx
<Drawer open={!!plansFor} width="min(880px, 94vw)" destroyOnHidden>
  {plansFor && <TestPlanEditor assignmentId={plansFor.id} archived={archived} />}
</Drawer>
```

`destroyOnHidden` (antd 6, thay `destroyOnClose`) đảm bảo mở bài khác thì state cũ (plan đang sửa,
form đang mở) bị xoá. Chi tiết `TestPlanEditor`/`PlanCard`/`StepEditor` ở file 07 và 08.

---

## 6. `StudentsTab` (146 dòng)

### 6.1 Props/state

| Thành phần | Chi tiết |
|-----------|----------|
| Props | `{classId, archived?, refreshToken?, onSaved?}` |
| State | `page` (0-based), `uploading` |
| Dữ liệu | `useStudents(classId, page, 20)` |

### 6.2 Import CSV

```tsx
<Upload accept=".csv" showUploadList={false} customRequest={() => {}} maxCount={1} disabled={archived}
  onChange={({ file }) => { if (file?.originFileObj) handleImport(file.originFileObj) }}>
  <Button loading={uploading}>{t('students.import')}</Button>
</Upload>
```

| Chi tiết | Lý do |
|----------|-------|
| `customRequest={() => {}}` | chặn `Upload` tự POST; ta tự gọi `importStudents` để dùng axios (token, envelope, lỗi) |
| Kiểm tra đuôi `.csv` trước khi gửi | tránh upload nhầm file, backend chỉ nhận CSV |
| Link tải mẫu `/samples/students-import.csv` | file tĩnh trong `public/samples/` |
| `handleImport` | `importStudents(classId, file)` → success với `{imported, skipped}` → `onSaved?.()` + `reload()` |
| Lỗi | `message.error(toMessage(err))` |

Định dạng CSV mẫu: `studentCode,studentName,email` (dòng đầu là header). Backend bỏ qua dòng
trùng mã sinh viên và trả `skipped`.

### 6.3 Hiển thị

| Trạng thái | UI |
|-----------|-----|
| lỗi + không có dòng | `ErrorState` + nút Thử lại |
| lỗi + có dòng | `ErrorState` trong `div` (vẫn giữ dữ liệu cũ bên dưới) |
| rỗng, không loading | khung `Empty` tự vẽ (không dùng `Empty` antd) + hint |
| có dòng | `Table` với `tableLayout="fixed"`, `scroll={{x:'max-content'}}`, pagination 0↔1 |

---

## 7. `useStudents` (51 dòng)

```ts
useStudents(classId, page, pageSize): { rows, meta, loading, error, reload }
```

- `EMPTY_META` để lần render đầu không deref `undefined` khi tính `meta.page + 1`.
- Effect deps `[classId, page, pageSize, internalVersion]`; `reload` tăng `internalVersion`.
- Bỏ qua `isCancel(err)` và mọi setState sau abort.

---

## 8. `ScoreComponentsTab` (224 dòng)

### 8.1 Khái niệm

Mỗi lớp có 4 thành phần điểm (`ScoreComponentType`):

| Type | Nguồn điểm | Ghi chú |
|------|-----------|---------|
| `ATTENDANCE` | nhập tay | |
| `EXERCISE` | **tự động** từ kết quả bài tập đã chấm | không được gửi trong `PUT .../scores` (400) |
| `FINAL_EXAM` | nhập tay | bắt buộc, trọng số ≥ 0.4 |
| `ASSIGNMENT` | nhập tay | |

`type` là duy nhất trong một lớp; tổng `weight` phải = 1.

### 8.2 State

| State | Kiểu | Dùng cho |
|-------|------|----------|
| `draftRows` | `ScoreComponentResponse[]` | bản nháp người dùng đang sửa |
| `addOpen` | boolean | modal thêm thành phần |
| `addType` | `ScoreComponentType \| null` | loại chọn trong modal |
| `addWeight` | number (mặc định 0.1) | trọng số trong modal |
| `submitting` | boolean | disable nút lưu |

Hai effect: một đồng bộ `draftRows = rows` khi `!loading` (sau fetch/reload), một gọi `reload()`
khi `refreshToken` đổi.

### 8.3 Handler

| Handler | Việc |
|---------|------|
| `availableTypes(used)` | 4 loại trừ loại đã dùng |
| `handleAdd` | reset `addType=null`, `addWeight=0.1`, mở modal |
| `handleCreate` | không chọn loại → `message.warning`; ngược lại push vào `draftRows` (**chưa gọi API**) |
| `handleWeightChange(type, w)` | cập nhật tại chỗ; `null` → 0.1 |
| `handleDelete(type)` | bỏ khỏi `draftRows` (chưa gọi API) |
| `handleSave` | `validateDraft()` → lỗi thì `message.error`; OK thì `save(draftRows)` |

Điểm quan trọng: **thêm/xoá chỉ là nháp**, chỉ `handleSave` mới gọi `PUT` và gửi **toàn bộ mảng**
(backend thay thế cấu hình, không patch từng phần tử).

### 8.4 `validateDraft()` — thứ tự kiểm tra

| # | Điều kiện | Message key |
|---|-----------|-------------|
| 1 | phải có `FINAL_EXAM` | `components.validation.finalExamRequired` |
| 2 | `FINAL_EXAM.weight >= 0.4` | `components.validation.finalExamWeight` |
| 3 | `\|Σ weight - 1\| <= 0.001` | `components.validation.sumNotOne` (kèm `sum.toFixed(3)`) |
| 4 | mỗi weight trong `[0.001, 1]` | `components.validation.weightRange` |

Dùng epsilon 0.001 vì weight là số thực (`0.1 + 0.2 + 0.7 !== 1` trong IEEE-754).

UI còn hiện tổng trọng số và trạng thái hợp lệ (`sumValid`) để người dùng thấy trước khi bấm lưu.

### 8.5 `useScoreComponents` (55 dòng)

| Trả về | Ghi chú |
|--------|---------|
| `rows`, `loading`, `error` | GET khi mount / `reload` |
| `reload()` | tăng `internalVersion` |
| `save(next)` | `saveScoreComponents(classId, next)` rồi `setRows(result)` — dùng response làm state, không refetch |

`save` tạo `AbortController` rồi `abort()` trong `finally`: không có ý định huỷ giữa đường, nhưng
giữ request không treo nếu component unmount (axios sẽ reject, `finally` chạy).

---

## 9. `TranscriptTab` (175 dòng)

### 9.1 State

| State | Kiểu | Ghi chú |
|-------|------|---------|
| `page` | number | 0-based |
| `search` | string | giá trị đang gõ |
| `appliedSearch` | string | giá trị đã debounce **350 ms**, mới là tham số gửi server |
| `drawerStudent` | `{code, name} \| null` | mở `StudentScoreDrawer` |

Effect debounce: `setTimeout(350)` → `setAppliedSearch(search.trim())` + `setPage(0)`; cleanup clear
timer. Đổi filter mà không reset trang sẽ nhảy qua trang 1 của kết quả lọc.

### 9.2 Cột động — điểm dễ hiểu sai

Cột thành phần điểm được sinh từ `rows[0].entries`, **không** hard-code:

```ts
...(rows.length > 0 && rows[0].entries
  ? rows[0].entries.map(entry => ({
      title: <Tooltip title={auto ? t('transcript.exerciseHighestHint') : undefined}>
               <span>{`${label} (${(entry.weight * 100).toFixed(0)}%)`}</span>
             </Tooltip>,
      render: (entries) => {
        const score = entries.find(e => e.type === entry.type)?.score
        if (entry.type === 'EXERCISE') return <strong>{score ?? 0}</strong>
        return score ?? t('common.empty')
      },
    }))
  : [])
```

| Quy tắc | Lý do |
|---------|-------|
| Hiện **cả** `EXERCISE` | trước đây bị lọc → lớp 10/30/60 chỉ hiện 2 cột, trông như thiếu điểm bài tập (2026-11-21) |
| `EXERCISE` thiếu điểm → hiện **0** | không nộp bài = 0 điểm bài tập; giảng viên cần con số để quét cả lớp |
| Thành phần nhập tay thiếu điểm → `—` | ở đó số 0 là **sai sự thật** (chưa ai nhập) |
| Header dùng `t('components.typeLabel.<TYPE>')` + `(NN%)` | không hiện enum thô |

Cột cố định: `studentCode` (left, 160), `studentName` (left, 240), `total` 110, `letterGrade` 130
(Tag màu theo `GRADE_COLORS`), `gpa` 90, thao tác (right, 180).

`GRADE_COLORS`: A+/A → `success`, B+/B/C+/C → `info`, D+/D → `warning`, F → `error`.

### 9.3 Trạng thái rỗng

| Điều kiện | Thông báo |
|-----------|-----------|
| `appliedSearch` rỗng | `transcript.empty` + `transcript.emptyHint` |
| có `appliedSearch` | `transcript.noMatch` + `noMatchHint` (kèm từ khoá) |

### 9.4 `useTranscript` (63 dòng)

```ts
useTranscript(classId, page, pageSize, search?): { rows, meta, loading, error, reload }
```

`search` nằm trong deps → đổi từ khoá là query lại. Hook phòng thủ dữ liệu:
`Array.isArray(data?.result) ? data.result : []` và `data.meta ?? {page, pageSize, pages:0, total:0}`
(endpoint này từng trả về hình dạng khác trước khi chuẩn hoá).

---

## 10. `StudentScoreDrawer` (150 dòng)

### 10.1 Props

| Prop | Kiểu | Ghi chú |
|------|------|---------|
| `classId` | string | |
| `studentCode` | string | |
| `studentName` | string | tiêu đề |
| `visible` | boolean | (không phải `open` — component tự map sang `Drawer open`) |
| `onClose` | `() => void` | |
| `onSave?` | `() => void` | cha reload bảng điểm |
| `entries?` | `StudentScoreEntryResponse[]` | dữ liệu từ dòng transcript, dùng cho lần render đầu |

### 10.2 `scoreMap` và loại trừ EXERCISE

```ts
const [scoreMap, setScoreMap] = useState<Record<ScoreComponentType, number | null>>(() => {
  const m = {} as Record<ScoreComponentType, number | null>
  entries.forEach(e => { if (e.type !== 'EXERCISE') m[e.type] = e.score })
  return m
})
```

| Chi tiết | Lý do |
|----------|-------|
| Khởi tạo từ `entries` | drawer hiện số liệu ngay, không chờ GET |
| Effect khi `visible` | GET `/students/{code}/scores` (có `signal` + `retryKey`); khi xong, ghi đè `scoreMap` từ response |
| Bỏ `EXERCISE` khỏi `scoreMap` | backend **từ chối** `EXERCISE` trong `PUT .../scores` (400); UI chỉ hiện nó như dòng read-only “tự động chấm” |
| `retryKey` | nút Thử lại tăng key → effect chạy lại |

### 10.3 `handleSave`

```ts
const payload = Object.entries(scoreMap)
  .filter(([_, v]) => v !== null && v !== undefined)
  .map(([k, v]) => ({ componentType: k as ScoreComponentType, score: Number(v) }))
await setStudentScores(classId, studentCode, payload)
message.success(t('scores.saved')); onSave?.(); onClose()
```

Chỉ gửi thành phần **đã nhập** (không gửi `null`) — backend hiểu là “chưa có điểm”, không phải 0.

### 10.4 UI

| Phần | Chi tiết |
|------|----------|
| `Drawer` | `placement="right"`, width `screens.md ? 480 : '100%'`, `destroyOnHidden` |
| Loading lần đầu | `Spin tip` (chỉ khi chưa có `entries`) |
| Lỗi | text đỏ + nút Thử lại (`retryKey`) |
| Mỗi thành phần | label `t('components.typeLabel.<TYPE>') (NN%)` + `InputNumber min 0 max 10 precision 2` |
| `EXERCISE` | dòng opacity .7 + tooltip “tự động chấm”, không có input |
| Không có dữ liệu | `scores.unavailable` |
| Footer | Huỷ / Lưu (Lưu disabled khi `loading`) |

`title` có fallback tiếng Việt hard-code nếu thiếu key dịch — điểm không đẹp, nhưng tránh tiêu đề rỗng.

---

## 11. Luồng nghiệp vụ của feature

### 11.1 Tạo lớp → cấu hình → giao bài

```
ClassesPage  [Tạo lớp]
  → CreateClassModal → POST /api/v1/classes  (status ACTIVE)
  → refreshToken++ → danh sách có lớp mới
  → click tên lớp → ClassDetailPage
       ├─ tab Sinh viên: Upload CSV → POST /classes/{id}/students/import
       ├─ tab Thành phần điểm: thêm ATTENDANCE/FINAL_EXAM/ASSIGNMENT (EXERCISE tự có khi chấm)
       │    → PUT /classes/{id}/score-components  (Σweight = 1, FINAL_EXAM ≥ 0.4)
       └─ tab Bài tập: [Tạo bài tập] → POST /assignments (purpose GRADED, published=false)
            → RowActions “Test plan” → TestPlanEditor → thêm plan/steps
            → RowActions “Công bố” → POST /assignments/{id}/publish
```

### 11.2 Nhập điểm tay

```
TranscriptTab (GET /classes/{id}/transcript)
  → click “Nhập điểm” trên một dòng
  → StudentScoreDrawer: GET /classes/{id}/students/{code}/scores
  → sửa InputNumber (0..10)
  → [Lưu] → PUT /classes/{id}/students/{code}/scores  (chỉ thành phần đã nhập)
  → onSave → TranscriptTab.reload() → total/letterGrade/gpa cập nhật
```

`total` là `null` khi còn thành phần thiếu điểm, nên bảng điểm có thể hiện `—` ở tổng dù đã nhập
một phần — đúng nghiệp vụ, không phải lỗi.

### 11.3 Điểm bài tập tự động đi vào bảng điểm thế nào

1. Sinh viên nộp bài → executor chấm → result-service lưu kết quả.
2. `EXERCISE` được course-service tổng hợp từ kết quả các bài `GRADED` đã công bố (không do FE tính).
3. `GET /transcript` trả `entries` có `EXERCISE` + `score` (hoặc null).
4. FE hiển thị `score ?? 0` cho `EXERCISE` (xem §9.2).

FE **không** gọi endpoint riêng để “chốt” điểm bài tập; mọi tổng hợp nằm ở backend.

---

## 12. API và type dùng trong feature

| Endpoint | Hàm | Dùng ở |
|----------|-----|--------|
| `GET /api/v1/classes` | `listClasses` | ClassesPage |
| `POST /api/v1/classes` | `createClass` | CreateClassModal |
| `GET /api/v1/classes/{id}` | `getClass` | useClassDetail |
| `PUT /api/v1/classes/{id}/archive` | `archiveClass` | ClassesPage |
| `GET /api/v1/classes/{id}/students` | `listStudents` | useStudents |
| `POST /api/v1/classes/{id}/students/import` | `importStudents` | StudentsTab |
| `GET/PUT /api/v1/classes/{id}/score-components` | `getScoreComponents`/`saveScoreComponents` | useScoreComponents |
| `GET/PUT /api/v1/classes/{id}/students/{code}/scores` | `getStudentScores`/`setStudentScores` | StudentScoreDrawer |
| `GET /api/v1/classes/{id}/transcript` | `getTranscript` | useTranscript |

Type: `ClassResponse`, `ClassStatus`, `ClassStudentResponse`, `CreateClassRequest`, `ImportStudentsResponse`
(`shared/types/class.ts`); `ScoreComponentType`, `ScoreComponentResponse`, `StudentScoreEntryResponse`,
`StudentScoresResponse`, `TranscriptEntryResponse`, `StudentScoreRequest` (`shared/types/score.ts`).

---

## 13. Bẫy và quyết định đã gặp

| Vấn đề | Cách xử lý hiện tại |
|--------|---------------------|
| Bảng bài tập bị pan khi focus input trong row mở rộng | chuyển test plan sang `Drawer` (2026-11-21) |
| 5 nút link mỗi dòng làm bảng rộng quá viewport | `RowActions` + menu “…” (2026-11-21) |
| Lọc chủ đề bằng text tự do trả 0 dòng | `Select` lấy từ `/assignments/topics` (2026-11-12) |
| Cột thao tác căn phải tạo khoảng trống lớn | `RowActions align="center"` |
| Đổi filter khi đang ở trang > 0 | luôn `setPage(0)` |
| `semester` dài → 409 khó hiểu | validate max 20 ở client |
| `EXERCISE` bị gửi lên `PUT scores` → 400 | loại khỏi `scoreMap` và payload |
| Tổng trọng số lệch do số thực | epsilon 0.001 |

---

## 14. Ghi chú về `useClasses.ts`

`features/classes/useClasses.ts` (50 dòng) là **dead code**: không file nào import. Nó có effect
fetch danh sách lớp nhưng **không** có `search` trong dependency array (nếu dùng sẽ lỗi stale filter).
Đừng dùng lại; `ClassesPage` đi qua `useList`. Có thể xoá trong một PR dọn dẹp, kèm cập nhật tài liệu này.
