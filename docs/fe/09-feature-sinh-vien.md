# 09 — Khu vực sinh viên

> Đọc kèm: [06-feature-lop-hoc.md](06-feature-lop-hoc.md) (phía giảng viên cùng màn hình),
> [11-xem-zip-submission.md](11-xem-zip-submission.md) (trình xem ZIP), [12-tro-ly-ai.md](12-tro-ly-ai.md).

Toàn bộ nằm trong `src/features/student/`, 18 file, ~2.6k dòng. Không có component nào dùng chung
với giảng viên ngoài `ListPage`, `RowActions`, `FilterBar`, `StepDetailView`, `ResultScopeBadge`.

---

## 1. Route và quyền

| Route | Trang | API chính |
|-------|-------|-----------|
| `/student/classes` | `StudentClassesPage` | `GET /api/v1/student/classes` |
| `/student/classes/:classId` | `StudentClassDetailPage` | `GET /api/v1/student/classes/{id}` + 3 tab |
| `/student/assignments` | `StudentAssignmentsPage` | `GET /api/v1/student/assignments` |
| `/student/assignments/:id` | `StudentAssignmentDetailPage` | `GET /student/assignments/{id}`, `…/{id}/plans`, `GET /results/student/assignment/{id}` |
| `/student/practice` | `StudentPracticePage` | `GET /student/assignments?purpose=PRACTICE` |
| `/student/practice/:id` | `StudentAssignmentDetailPage` | như trên (khác `backPath`) |
| `/student/submissions` | `MySubmissionsPage` | `GET /api/v1/submissions` |
| `/student/submissions/:submissionId/results` | `SubmissionResultPage` | `GET /api/v1/results/{submissionId}` (poll) |
| `/student/submissions/:submissionId/viewer` | `SubmissionZipViewer` | `GET /api/v1/submissions/{id}/tree` |

`AuthGate` yêu cầu role `ROLE_STUDENT` cho tất cả route trên (guard ở `app/router.tsx`).

---

## 2. `StudentClassesPage` (152 dòng)

### 2.1 Bộ lọc

| Chi tiết | Giá trị |
|----------|---------|
| Kiểu filter | **builder** (`key: 'rules'`), 3 field: `name`, `semester` (text), `status` (select) |
| `initialFilters` | `{ rules: [] }` |
| `serializeSearchRules` | chỉ lấy `name`/`semester` có giá trị → `name:xyz;semester:HK1` |
| `serializeStatus` | tách riêng rule `status` → query `status=ACTIVE` |
| `PAGE_SIZE` | 20 (khác mặc định 10 của `useList`) |

`status` **không** đi vào `search` vì backend nhận `status` thành tham số riêng. Nếu gộp vào builder
string, backend sẽ coi cả chuỗi là search text và trả 0 kết quả.

### 2.2 Bảng

| Cột | Width | Ghi chú |
|-----|-------|---------|
| Tên lớp | 280 | `Typography.Link` → `/student/classes/{id}`; `Tooltip` tên đầy đủ |
| Học kỳ | 110 | center |
| Trạng thái | 150 | `Tag` xanh (`ACTIVE`) / xám (`ARCHIVED`) |
| Ngày tạo | 180 | `formatDateTime(createdAt, i18n.language)` |

- Không có cột hành động: tên lớp **là** điểm điều hướng (Review 2026-11-21).
- Sort client-side: 3 cột `sorter: true`, `sortOrder` lấy từ state; `columnSorter.status` xếp theo
  `['ACTIVE','ARCHIVED']` (không theo alphabet, vì `ARCHIVED` < `ACTIVE` về chữ cái nhưng “đã lưu trữ”
  nên đứng sau).
- `tableScrollX = 720` = 280+110+150+180.

```ts
const [sortField, setSortField] = useState<keyof ClassResponse>('createdAt')
const [sortOrder, setSortOrder] = useState<'ascend' | 'descend'>('descend')
```

---

## 3. `StudentClassDetailPage` (97 dòng) + `useStudentClass`

### 3.1 `useStudentClass(classId)` (43 dòng)

- `GET /api/v1/student/classes/{classId}` với `AbortController` (signal **có** truyền).
- Trả `{ klass, loading, error, reload }`; `reload` tăng `version`.

### 3.2 Trang

| Trạng thái | Render |
|------------|--------|
| `loading` | `Spin size="large"` giữa khung 400px |
| `error` | `Result status="error"` + Thử lại + Quay lại |
| `!klass` | `Result status="404"` |
| bình thường | header + banner (nếu lưu trữ) + `Tabs` |

Header: nút back `icon` + `Typography.Title level={3}` với `overflowWrap: 'anywhere'` (tên lớp dài không
làm vỡ layout), bên phải là học kỳ + `Tag` trạng thái.

`isArchived = klass.status === 'ARCHIVED'` → `Alert warning` “lớp đã lưu trữ / chỉ đọc”. Chỉ tab Bài tập
nhận `archived` (nút Nộp bị disable); tab Điểm và Danh sách vẫn xem được.

```tsx
<Tabs defaultActiveKey="assignments" items={[
  { key: 'assignments', children: <StudentClassAssignmentsTab classId={klass.id} archived={isArchived} /> },
  { key: 'scores',      children: <StudentScoresTab classId={klass.id} /> },
  { key: 'students',    children: <StudentRosterTab classId={klass.id} /> },
]} />
```

`Tabs` **không** `destroyOnHidden`: đổi tab giữ state filter của tab kia (mỗi tab tự fetch lần đầu khi
mount, nên chi phí là 3 request khi mở lớp).

---

## 4. Ba tab của lớp

### 4.1 `StudentClassAssignmentsTab` (128 dòng)

Giống `StudentAssignmentsPage` nhưng `classId` được truyền vào fetcher và `useTopicOptions`.

| Chi tiết | Giá trị |
|----------|---------|
| fetcher | `listStudentAssignments(page, size, search, classId, undefined, topic)` |
| `purpose` | `undefined` = cả `GRADED` (tab lớp chỉ có bài của lớp) |
| topic options | `useTopicOptions({ role: 'STUDENT', purpose: 'GRADED', classId })` |
| Cột | Tên (300, link) / Chủ đề (480, ellipsis 2 dòng) / Đã công bố (160) / Hành động (200) |
| `tableScrollX` | 1140 |
| Nút Nộp | `disabled={archived}` |

### 4.2 `StudentScoresTab` (109 dòng) + `useStudentScores` (43)

`GET /api/v1/student/classes/{classId}/my-scores` → `StudentScoresResponse`.

| Field | Cách hiện |
|-------|-----------|
| `total` | `Typography.Title level={3}`, `toFixed(2)`, `—` nếu null |
| `letterGrade` | `Tag` màu theo `GRADE_COLORS` (`A+`/`A` success, `B*`/`C*` info, `D*` warning, `F` error) |
| `gpa` | `toFixed(1)` |
| `entries[]` | bảng 3 cột: loại (`components.typeLabel.<type>`), weight (`×100` → `%`), điểm (`toFixed(2)`) |

Cảnh báo khi `total === null` và có entry `score === null`:

```
`${t('scores.unavailable')}: ${missing.map(e => t(`components.typeLabel.${e.type}`)).join(', ')}`
```

nghĩa là “chưa đủ điểm thành phần để tính tổng”, liệt kê đúng thành phần còn thiếu. Cuối tab có ghi chú
`transcript.exerciseHighestHint` (chính sách lấy điểm cao nhất mỗi bài tập — Review 2026-10-10).

`weight` hiển thị `(weight * 100).toFixed(0)%` — weight là số thực 0..1, không phải phần trăm.

### 4.3 `StudentRosterTab` (47 dòng)

`GET /api/v1/student/classes/{classId}/students` (`listClassRoster`). 2 cột: mã SV (200), họ tên.
`filters={[]}` (không lọc), `rowKey="studentCode"`, `tableScrollX = 480`.

---

## 5. `StudentAssignmentsPage` (125 dòng) và `StudentPracticePage` (111)

Hai trang gần như trùng nhau; khác biệt duy nhất là `purpose` và đích điều hướng.

| | `StudentAssignmentsPage` | `StudentPracticePage` |
|---|---|---|
| `purpose` | `undefined` (mọi bài được giao) | `'PRACTICE'` |
| topic options | `{ role:'STUDENT', purpose:'GRADED' }` | `{ role:'STUDENT', purpose:'PRACTICE' }` |
| link tên | `/student/assignments/{id}` | `/student/practice/{id}` |
| nút Nộp | `/student/assignments/{id}?submit=1` | `/student/practice/{id}?submit=1` |
| `tableScrollX` | 1140 | 980 |

Bộ lọc chung: `search` (text, `submitOnEnter`) + `topic` (select). Chủ đề là **filter exact-match** ở
server, nên phải là pick-list từ API — gõ tự do “quản lý” sẽ không khớp “quản lý sinh viên”
(Review 2026-11-12).

Cột hành động chỉ còn **một** nút Nộp; mở chi tiết bằng cách bấm tên (Review 2026-11-21).

---

## 6. `StudentAssignmentDetailPage` (473 dòng)

### 6.1 `useStudentAssignment(id)` (76 dòng)

| Đặc điểm | Chi tiết |
|----------|----------|
| Song song | `Promise.all([getStudentAssignment, getAssignmentPlans])` |
| Riêng | `getMyAssignmentResults` chạy **độc lập** — lỗi 404/403 (chưa nộp) không làm hỏng trang |
| `id` rỗng | set `loading=false`, `myResults=null`, return sớm |
| Huỷ | `AbortController` truyền signal cho cả 3; bắt `isCancel` |
| Reset | mỗi lần chạy lại: `setError(null)`, `setMyResults(null)` |

### 6.2 `stepAutoText(t, step)` — mô tả bước khi giảng viên không nhập

| `step.type` | Text tự sinh |
|-------------|--------------|
| `HTTP_REQUEST` | `GET /path` + ` (mong đợi 200)` nếu có `expected_status` |
| `DB_QUERY` | dòng đầu của `query`, cắt 120 ký tự + `…` |
| `DB_SCHEMA_CHECK` | `N kiểm tra (TABLE_EXISTS, COLUMN_EXISTS)` — kind duy nhất |
| `DB_MIGRATION` | `N câu lệnh` |
| khác | `null` |

Ưu tiên `step.description` nếu có (UC-04 bước 2: “mô tả nguyên văn”).

### 6.3 Tính điểm hiển thị

```ts
const exerciseScore = myResults?.exerciseScore ?? null   // thang 10, backend đã weighted
const resultRows = myResults?.results ?? []
```

`planScore(planId)` — 2 nguồn:

1. Có row `PLAN` của đúng plan → dùng `score`/`maxScore` của row.
2. Nộp nguyên bài (1 row `FULL`, `planId = null`) → **derive** từ `steps` của row đó:

```ts
const steps = fullRow.steps.filter(s => s.planId === planId && !s.skipped)
const ranWeight = Σ (s.weight ?? 1)
const passedWeight = Σ (s.passed ? s.weight ?? 1 : 0)
score = 10 * passedWeight / ranWeight, max = 10
```

Đúng công thức backend: bỏ `skipped`, chia theo weight **đã chạy** (nên plan có bước bị skip không bị
kéo điểm xuống oan). Không đủ dữ kiện → `null` → hiện `—`.

`planSubmitted(planId)`: có row `PLAN` cho plan, hoặc row `FULL` có step thuộc plan.

| Tình huống | Tag hiện |
|-----------|----------|
| Có điểm | `x.xx / 10.00` xanh nếu ≥ 50% |
| Chưa nộp | `0.00 / 10.00 · Chưa nộp` + Tooltip giải thích |
| Đã nộp nhưng không chấm được | `—` |

Chưa nộp vẫn là **0 điểm** trong điểm cả bài (backend nhân 0 × weight nhưng vẫn giữ weight ở mẫu số),
nên UI phải hiện `0.00`, không phải `—`. `—` chỉ dành cho “không chấm được”.

### 6.4 Deep-link `?submit=1`

```ts
useEffect(() => {
  if (searchParams.get('submit') === '1') {
    setSubmitOpen(true)
    setSearchParams({}, { replace: true })   // xoá query để F5 không mở lại modal
  }
}, [searchParams, setSearchParams])
```

`replace: true` quan trọng: nếu dùng push, nút Back sẽ quay lại URL có `?submit=1` và modal mở lại.

### 6.5 UI

| Vùng | Chi tiết |
|------|----------|
| `backPath` | `/student/practice` nếu path bắt đầu bằng `/student/practice`, ngược lại `/student/assignments` |
| Header | back + tên + `Tag` công bố; phải: “Xem bài nộp” (`/student/submissions?assignmentId=`) và “Nộp bài” |
| Card điểm | chỉ hiện khi có `myResults`; `Statistic` điểm cả bài, màu xanh ≥ 5, đỏ < 5, xám khi null |
| Card mô tả | `pre-wrap`, fallback “chưa có mô tả” |
| Card chi tiết | `Descriptions` các giới hạn: execution/startup timeout (ms), memory (MB), CPU (cores), port |
| Card test plan | `Collapse` mỗi plan; header: tên + `Tag` weight + `Tag` số bước + `Tag` điểm |
| Nút mở rộng tất cả | có khi `plans.length > 0`; set cả `expandedStepIds` và cờ `expandAll` |
| Mỗi step | tên + text (`description` hoặc `stepAutoText`) + `Tag` điểm (`skipped` → “Bỏ qua”) + nút Mở rộng |
| Nội dung step | `StepDetailView model={normalizeStudentStep(step)} variant="contract"` |

`expandAll` là state riêng chứ không suy ra từ `expandedStepIds`, vì người dùng có thể mở lẻ từng bước
sau khi bấm “mở tất cả” — bấm mở lẻ sẽ `setExpandAll(false)` để nhãn nút trở lại “Mở rộng tất cả”.

---

## 7. `SubmitAssignmentModal` (188 dòng)

### 7.1 Props

| Prop | Kiểu |
|------|------|
| `assignmentId` | string |
| `plans` | `PlanResponse[]` |
| `open` / `onClose` | boolean / `() => void` |
| `onSuccess` | `(submissionId: string) => void` |

### 7.2 State

```ts
type SubmitStep = 'idle' | 'uploading' | 'done' | 'error'
file, step, errorMsg, doneSubmissionId, fileInputRef
```

### 7.3 `handleSubmit()` — 2 bước upload

```ts
await form.validateFields()                       // planId không required
if (!file) { setErrorMsg(t('submitModal.fileRequired')); return }
const planId: string | undefined = form.getFieldValue('planId')   // '' khi chọn “tất cả”
const presigned = await requestUploadUrl(assignmentId, file.name, planId)
await uploadZipToStorage(presigned.uploadUrl, file)   // PUT thẳng lên RustFS, KHÔNG qua gateway
setDoneSubmissionId(presigned.submissionId); setStep('done')
```

| Chi tiết | Lý do |
|----------|-------|
| `planId` optional | hợp đồng backend: bỏ trống = chấm **toàn bộ** plan (một lần nộp, một kết quả `FULL`) |
| `planId=""` | `requestUploadUrl` chỉ `params.set('planId', planId)` khi `planId` truthy → chuỗi rỗng bị bỏ, không thành `planId=` |
| `uploadZipToStorage` | `fetch(uploadUrl, { method: 'PUT', body: file, headers: { 'Content-Type': 'application/zip' } })` — **không** qua axios, không gắn Authorization; `!response.ok` → ném `Upload failed: <status>` |
| `destroyOnHidden` | đóng modal huỷ state form + file |
| Nút Xem kết quả | chỉ ở `step === 'done'`: `handleClose()` rồi `onSuccess(id)` |
| Nút Huỷ | `disabled` khi đang upload (tránh huỷ giữa 2 request) |

`accept=".zip"` chỉ là gợi ý của trình duyệt; backend kiểm tra magic bytes và dung lượng thật.

### 7.4 UI theo trạng thái

| `step` | Nội dung |
|--------|----------|
| `idle`/`uploading` | `Select` plan (nếu có plan) + vùng chọn file dashed + `errorMsg` nếu có |
| `uploading` | icon `LoadingOutlined`, nút Submit `loading`, chữ “Đang tải lên…” |
| `done` | `Alert success` + mô tả “kết quả sẽ hiện sau khi chấm” |
| `error` | vẫn ở form, `Alert error` chứa `err.message`: lỗi presign đã được interceptor axios chuẩn hoá, lỗi PUT là `Upload failed: <status>` |

---

## 8. `MySubmissionsPage` (243 dòng)

### 8.1 Nguồn dữ liệu phụ

`fetchAllAssignments(purpose)` — lặp `page` tới khi `page >= meta.pages`, `size = 100`, gọi cho cả
`GRADED` và `PRACTICE` để dựng dropdown lọc theo bài tập. Lỗi → dropdown rỗng, trang vẫn chạy.

### 8.2 Filter + URL

| Filter | Kiểu | Ghi chú |
|--------|------|---------|
| `search` | text, `submitOnEnter` | mã/tên file |
| `assignmentId` | select | option đầu `{ label: 'Tất cả', value: '' }` |

`initialFilters = EMPTY_FILTERS` (object **hoisted** ở module scope). Nếu khai báo `{}` trong thân
component, `useList` coi là filter mới mỗi render và reset filter liên tục (xem `useList.ts:131-140`).
Việc hydrate `assignmentId` từ URL do `useList` làm khi mount — deep-link
`/student/submissions?assignmentId=…` hoạt động dù `initialFilters` rỗng.

### 8.3 Cột

| Cột | Width | Render |
|-----|-------|--------|
| Bài tập | 260 | `AssignmentTitleWithTooltip` (React Query `['student-assignment', id]`, `staleTime` 10 phút) |
| File | 240 | `zipFileName` + Tooltip + `ellipsis` |
| Phạm vi | 220 | `SubmissionScopeCellWithTooltip` |
| Trạng thái | 240 | `Tag` màu + `Badge` “Mới nhất” (`record.latest`) |
| Nộp lúc | 170 | `formatDateTime` |
| Hành động | 110 | `RowActions` 2 mục |

`tableScrollX = 1240` = tổng width (khi cột hành động còn 260 thì bảng bị chồng chữ — Review 2026-11-11).

### 8.4 Hành động

| Mục | Điều kiện | Đích |
|-----|-----------|------|
| Xem kết quả | `disabled` khi `status` **không** phải `DONE`/`FAILED` | `/student/submissions/{id}/results` |
| Xem ZIP | luôn bật | `/student/submissions/{id}/viewer` |

`FAILED` vẫn xem được vì backend ghi result row cho cả lần chạy lỗi; chỉ `PENDING`/`GRADING` là chưa có
gì để xem.

---

## 9. `SubmissionResultPage` (544 dòng)

### 9.1 Nguồn dữ liệu

| Nguồn | Hook | Vai trò |
|-------|------|---------|
| Kết quả bài nộp | `useSubmissionResult(submissionId)` | poll 3 s, tối đa 10 phút (xem [07](07-feature-bai-tap.md) §9) |
| Tên plan | `useQuery(['student-assignment-plans', assignmentId])` | `planName(planId)` |
| Điểm cả bài | `useQuery(['student-assignment-results', assignmentId])` | `exerciseScore`, `staleTime` 60 s |

`assignmentId` lấy từ `results[0]?.assignmentId` — trước khi có kết quả thì 2 query phụ bị `enabled: false`.

### 9.2 Bốn trạng thái render

| Điều kiện | UI |
|-----------|-----|
| `loading && !isReady` | `Spin` lớn |
| `error` | `Result error` + nút về lịch sử |
| `timedOut && !isReady` | `Result warning` “quá thời gian chờ” + Thử lại + về lịch sử |
| `!isReady` | `Spin` + “chưa có kết quả” + gợi ý chờ |

`isReady = results.length > 0`. Không có màn hình “0 điểm” giả: khi chưa có row nào thì chỉ chờ.

### 9.3 Hai thẻ điểm — dễ nhầm

| Thẻ | Công thức | Ý nghĩa |
|-----|-----------|---------|
| `result.submissionScore` | `Σ result.score` / `Σ result.maxScore` | điểm của **lần nộp này** (1 câu → thang 10 của câu đó) |
| `result.assignmentScore` | `exerciseScore` từ `getMyAssignmentResults` | điểm **cả bài** (weighted, câu chưa nộp = 0) |

Trước 2026-11-22 trang chỉ có thẻ đầu, sinh viên nộp 1 câu thấy “10/10” và tưởng đã đủ điểm cả bài.
Thẻ thứ hai là bắt buộc để phân biệt.

### 9.4 `StepEvidence` (87–235)

| Khối | Điều kiện |
|------|----------|
| `actualValue` / `expectedValue` | có giá trị; `Typography.Paragraph code copyable` |
| `errorMessage` | `type="danger"` |
| `assertionDetails` | parse JSON → bảng `kind`/expected/actual/passed (`v ?? '—'`, object → `JSON.stringify`) |

`hasEvidence(step)`: true nếu **bất kỳ** field evidence nào có giá trị (`actualValue`, `expectedValue`,
`errorMessage`, `assertionDetails`, `extractedVars`, `requestUrl`, `requestBody`, `responseStatus != null`).
Dùng chung cho `rowExpandable` và nút mở rộng tất cả để hai nơi không bao giờ lệch nhau; step 204
không body nhưng có request details vẫn mở được.

### 9.5 Bảng step và mở rộng nhiều dòng

```ts
const [expandedKeys, setExpandedKeys] = useState<Key[]>([])
```

- `expandable.expandedRowKeys` + `onExpandedRowsChange` → **multi-expand** (trước là accordion, đóng
  cái này mở cái kia, bất tiện khi so sánh evidence — Review 2026-11-11).
- `rowExpandable: hasEvidence` — step không có evidence thì không có mũi tên.
- Nút “Mở rộng tất cả” chỉ thêm key của các step có evidence; nút “Thu gọn tất cả” xoá key của **mọi**
  step trong result đó (kể cả key lạ) — không ảnh hưởng card khác vì `Set` lọc theo `step.id` của result.

### 9.6 Cấu trúc còn lại

- `ResultScopeBadge` (`FULL`/`PLAN` + tên plan) trong tiêu đề mỗi card result.
- `Tag` weight plan và `Tag` điểm `score / maxScore` (xanh nếu ≥ 50%).
- `Alert info` hiện `summaryLog` nếu có.
- `AiExplanationCard submissionId enabled={isReady}` — xem [12](12-tro-ly-ai.md).
- `backToHistory()` giữ `?assignmentId=` để trang lịch sử mở đúng phạm vi bài tập (Review 2026-11-22).

---

## 10. Hai cell dùng lại

### 10.1 `AssignmentTitle` (19 dòng)

`useQuery(['student-assignment', assignmentId], getStudentAssignment, { staleTime: 10 phút })`.
Một trang N dòng cùng bài tập → **1** request; bài đã xoá → `—`. Bản `WithTooltip` trong
`MySubmissionsPage` dùng **cùng key** nên được dedupe (không thêm request).

### 10.2 `SubmissionScopeCell` (30 dòng)

```ts
scope = planId === null || planId === undefined ? 'FULL' : 'PLAN'
```

Dùng `===` (không `==`) để lint sạch; `planId` vắng mặt (backend cũ) được hiểu là `FULL` và tự đúng khi
backend gửi field. Tên plan resolve qua `['student-assignment-plans', assignmentId]` (10 phút).

---

## 11. Luồng end-to-end của một lần nộp

```
1. SV mở /student/assignments (hoặc tab Bài tập trong lớp, hoặc /student/practice)
     → GET /api/v1/student/assignments?page&size&search&topic[&purpose=PRACTICE]
2. Bấm Nộp → /student/assignments/{id}?submit=1 → modal mở (effect xoá query)
3. Chọn plan (hoặc 'Tất cả') + chọn file .zip
4. POST /api/v1/submissions/presigned-url?assignmentId=&zipFileName=[&planId=]
     → { submissionId, uploadUrl, objectName, expiresInMinutes }
5. PUT <uploadUrl> bằng fetch (thẳng RustFS, Content-Type: application/zip)
6. Server phát event → grading chạy Docker compose + plan/step
7. Nút 'Xem kết quả' → /student/submissions/{submissionId}/results
     → poll GET /api/v1/results/{submissionId} mỗi 3 s tới khi có row
8. Trang kết quả: điểm lần nộp + điểm cả bài + từng plan + từng bước (mở rộng xem evidence)
9. /student/submissions?assignmentId={id}: lịch sử các lần nộp của bài đó
10. Bấm 'Xem ZIP' → /student/submissions/{id}/viewer (xem file 11)
```

---

## 12. API dùng trong khu vực sinh viên

| Hàm | Endpoint |
|-----|----------|
| `listStudentClasses` | `GET /api/v1/student/classes` |
| `getStudentClass` | `GET /api/v1/student/classes/{id}` |
| `listClassRoster` | `GET /api/v1/student/classes/{id}/students` |
| `getMyScores` | `GET /api/v1/student/classes/{id}/my-scores` |
| `listStudentAssignments` | `GET /api/v1/student/assignments` |
| `getStudentAssignment` | `GET /api/v1/student/assignments/{id}` |
| `getAssignmentPlans` | `GET /api/v1/student/assignments/{id}/plans` |
| `getMyAssignmentResults` | `GET /api/v1/results/student/assignment/{id}` |
| `requestUploadUrl` | `POST /api/v1/submissions/presigned-url?assignmentId=&zipFileName=&planId=` |
| `uploadZipToStorage` | `PUT <presigned URL>` bằng `fetch` (RustFS) |
| `listMySubmissions` | `GET /api/v1/submissions` |
| `getResultsBySubmission` (trong `useSubmissionResult`) | `GET /api/v1/results/{submissionId}` |

---

## 13. Cạm bẫy

| Cạm bẫy | Chi tiết |
|---------|----------|
| `initialFilters` tạo object trong thân component | `useList` reset filter mỗi render; phải hoist (`EMPTY_FILTERS`) |
| `planId = ''` | gửi thành `planId=` (khác `undefined`); luôn `\|\| undefined` trước khi gọi API |
| Nhầm điểm lần nộp với điểm cả bài | 2 thẻ riêng; đừng bỏ thẻ `assignmentScore` |
| `—` vs `0.00` | chưa nộp = 0 điểm (hiện 0.00); không chấm được mới là `—` |
| Tag “Chưa nộp” nhưng vẫn 0 điểm | có chủ ý: backend giữ weight ở mẫu số |
| `?submit=1` không `replace` | F5 mở lại modal |
| `useStudentAssignment` coi lỗi results là lỗi trang | results chạy riêng, `.catch` set null |
| Tab lớp không `destroyOnHidden` | đổi tab không reset filter đã nhập |
| Status `FAILED` vẫn xem kết quả được | vì backend ghi result row cho lần chạy lỗi |
