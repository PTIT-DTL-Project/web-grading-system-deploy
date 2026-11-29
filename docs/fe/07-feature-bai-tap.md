# 07 — Feature Bài tập (giảng viên): quản lý, bài nộp, kết quả

> Đọc kèm: [08-step-editor-va-cau-hinh-buoc.md](08-step-editor-va-cau-hinh-buoc.md) (test plan + step),
> [11-xem-zip-submission.md](11-xem-zip-submission.md) (trình xem ZIP), [12-tro-ly-ai.md](12-tro-ly-ai.md) (`AiExplanationCard`).

---

## 1. Bản đồ component và route

| Route | Component | Vai trò |
|-------|-----------|---------|
| (trong tab lớp) | `AssignmentTab` | CRUD bài tập của một lớp |
| `/classes/:classId/assignments/:assignmentId/results` | `AssignmentResultsPage` | bảng điểm theo sinh viên + chi tiết từng bài chấm |
| `/classes/:classId/assignments/:assignmentId/submissions` | `AssignmentSubmissionsPage` | danh sách bài nộp (file ZIP) |
| `/classes/:classId/assignments/:assignmentId/submissions/:submissionId/viewer` | `SubmissionZipViewerPage` | xem nội dung ZIP (file 11) |
| `/practice/:assignmentId/results` | `AssignmentResultsPage` (không `classId`) | bài luyện tập: không có cột/lọc sinh viên |
| `/practice/:assignmentId/submissions` | `AssignmentSubmissionsPage` (không `classId`) | |

```
features/assignments/
├── useAssignments.ts          list + create/update/delete/publish (dùng ở AssignmentTab)
├── CreateAssignmentModal.tsx  tạo bài (kèm 5 tham số runtime)
├── EditAssignmentModal.tsx     sửa bài
├── useTopicOptions.ts         option cho Select chủ đề (react-query)
├── useAssignmentStudents.ts   option sinh viên cho Select lọc (react-query)
├── AssignmentResultsPage.tsx  bảng điểm + StepTable + deep-link SubmissionDetailCard
├── AssignmentSubmissionsPage.tsx  danh sách bài nộp (ListPage)
├── LecturerStepEvidence.tsx   panel bằng chứng từng bước (bản giảng viên)
├── SubmissionDetailCard.tsx   thẻ chi tiết một bài nộp (dùng chung với trang sinh viên)
├── TestPlanEditor.tsx / PlanCard.tsx / StepEditor.tsx   → file 08
└── ImportModal.tsx, StepBuilderForm.tsx, HttpStepForm.tsx, DbStepForm.tsx,
    useStepBuilder.ts, stepBuilder.ts                  → dead code (xem §12)
```

---

## 2. Kiểu dữ liệu chính (`shared/types/assignment.ts`, 216 dòng)

| Type | Trường quan trọng | Ghi chú |
|------|-------------------|---------|
| `AssignmentPurpose` | `'GRADED' \| 'PRACTICE'` | quyết định có `classId` hay không |
| `AssignmentResponse` | `id, classId?, ownerId, title, description, topic, purpose, published, gradingStrategy, dockerComposePort, startupTimeoutMs, executionTimeoutMs, maxMemoryMb, maxCpu, createdAt` | `classId` null với `PRACTICE` |
| `CreateAssignmentRequest` | như trên, bỏ `id/createdAt/published` | `classId` chỉ gửi khi `GRADED` |
| `TestPlan` | `id, assignmentId, name, description, sequenceOrder, weight` | weight mặc định 1 |
| `TestStep` | `id, planId, name, stepType, order, weight, config: string` | `config` là **chuỗi JSON**, không phải object |
| `StepResponseDto` | `type`, các field cấu hình đã parse | dùng cho form |
| `SubmissionResponse` | `id, assignmentId, studentId, studentCode?, studentName?, zipFileName, status, latest, createdAt` | `studentCode/Name` có thể null (sinh viên rời lớp) |
| `StudentResultResponse` | `studentUserId, studentCode?, studentName?, exerciseScore, results: AssignmentResultResponse[]` | một dòng / sinh viên |
| `AssignmentResultResponse` | `id, submissionId, assignmentId, planId, scope: 'FULL'\|'PLAN', score, maxScore, status, completedAt, steps` | `scope` quyết định nhãn |
| `AssignmentResultStepResponse` | `id, stepName, stepType, order, weight, passed: boolean\|null, skipped, score, durationMs, actualValue, expectedValue, errorMessage, assertionDetails, extractedVars, requestUrl, requestBody, responseStatus` | `passed === null` = chưa có phán quyết |

⚠️ `TestStep.config` là **string**: mọi nơi đọc cấu hình phải `JSON.parse` (có try/catch), và mọi nơi
ghi phải `JSON.stringify`. Đây là nguồn lỗi phổ biến nhất khi thêm field mới cho step.

---

## 3. `useAssignments` (87 dòng)

```ts
useAssignments({ classId?, purpose?, topic?, page=0, pageSize=20, refreshToken=0 })
// → { data: Page<AssignmentResponse> | null, loading, error, refetch,
//     create, update, remove, publish }
```

| Phần | Chi tiết |
|------|----------|
| Fetch | `listAssignments({classId, purpose, topic, page, size}, {signal})`, deps `[classId, purpose, topic, page, pageSize, refreshToken, version]` |
| `refetch()` | `setVersion(v => v+1)` |
| `create/update/remove/publish` | gọi endpoint rồi **tự `refetch()`** — người gọi không cần refetch thêm (nhưng `AssignmentTab` vẫn gọi `refetch()` sau create để chắc chắn modal đóng với dữ liệu mới) |
| Huỷ | `AbortController` + `isCancel` |

Điểm khác `useList`: hook này trả `Page` nguyên object (`data.meta`, `data.result`), không tách `rows/meta`.
Đó là lý do `AssignmentTab` viết `const dataSource = data?.result ?? []`.

---

## 4. `CreateAssignmentModal` (92 dòng)

### 4.1 Props

| Prop | Kiểu |
|------|------|
| `open` | boolean |
| `classId?` | string |
| `ownerId` | string |
| `purpose?` | `AssignmentPurpose` (mặc định `GRADED`) |
| `onCreated` / `onCancel` | `() => void` |
| `creating` | boolean |
| `createFn` | `(req: CreateAssignmentRequest) => Promise<unknown>` |

### 4.2 Form và giá trị mặc định

| Field | Control | Mặc định | Ghi chú |
|-------|---------|----------|---------|
| `title` | `Input` | — | required |
| `description` | `TextArea` | — | optional → `undefined` nếu rỗng |
| `topic` | `Input` | — | required (chuỗi tự do, khác filter ở tab) |
| `dockerComposePort` | `InputNumber` 1..65535 | 8080 | |
| `startupTimeoutMs` | `InputNumber` | 60000 | |
| `executionTimeoutMs` | `InputNumber` | 300000 | |
| `maxMemoryMb` | `InputNumber` | 256 | |
| `maxCpu` | `InputNumber` step .1 | 0.5 | |

### 4.3 `handleOk`

```ts
const values = await form.validateFields()
await createFn({
  ...(purpose === 'GRADED' ? { classId } : {}),
  ownerId, purpose, title: values.title, description: values.description || undefined,
  topic: values.topic,
  dockerComposePort: values.dockerComposePort ?? 8080,
  startupTimeoutMs: values.startupTimeoutMs || 60000,
  executionTimeoutMs: values.executionTimeoutMs || 300000,
  maxMemoryMb: values.maxMemoryMb || 256,
  maxCpu: values.maxCpu || 0.5,
})
```

| Chi tiết | Lý do |
|----------|-------|
| `...(purpose === 'GRADED' ? { classId } : {})` | `PRACTICE` không thuộc lớp; gửi `classId` sẽ bị từ chối |
| `catch { return }` | `AssignmentTab.handleCreate` đã hiện `message.error`; modal **giữ nguyên dữ liệu** để sửa |
| Nhiều `??` + `\|\|` | `\|\|` cho số (0 là “chưa nhập” → default), `??` cho port (0 không hợp lệ nhưng `??` giữ nguyên 0 → backend từ chối, đúng hơn là âm thầm đổi) |

5 tham số runtime (`dockerComposePort`, timeout, memory, cpu) được chuyển cho executor khi chấm;
đổi chúng **sau khi** đã có bài nộp không làm thay đổi kết quả cũ.

---

## 5. `EditAssignmentModal` (108 dòng)

| Khác `Create` | Lý do |
|--------------|-------|
| Không có `classId`, `purpose`, `ownerId` | bài tập không đổi lớp/chủ sở hữu; backend từ chối |
| Không có `gradingStrategy` | server cố định `STUDENT_DOCKER_COMPOSE` (comment 2026-10-27) |
| `open` luôn `true` khi được render | cha render có điều kiện `{editing && <EditAssignmentModal key={editing.id} open …/>}` — `key` buộc remount khi đổi bài, nên `initialValues` luôn đúng |
| `saveFn` do cha truyền | cha hiện `message.error` và **throw** để modal ở lại |

---

## 6. `AssignmentSubmissionsPage` (159 dòng)

### 6.1 Dữ liệu

```ts
const fetcher = useCallback(
  ({page, size, studentCode}) => listSubmissions(assignmentId ?? '', studentCode, page, size),
  [assignmentId],
)
```

| Chi tiết | Lý do |
|----------|-------|
| `EMPTY_FILTERS` khai báo **ngoài** component | identity ổn định cho effect đồng bộ `initialFilters` (Review 2026-10-18) |
| `fetcher` bọc `useCallback` | `useList` có `fetcher` trong deps |
| `studentCode` do server lọc | khác trang kết quả: ở đây filter là server-side |
| `refreshKey` | nút “Làm mới” tăng số → `ListPage` fetch lại, không mất filter |

### 6.2 Cột

| Cột | width | Ghi chú |
|-----|------:|---------|
| Sinh viên | 180 | `studentCode` + `studentName` (secondary); cả hai null → 8 ký tự đầu của `studentId` |
| File | 260 | `zipFileName` + `ellipsis={{ tooltip }}` |
| Trạng thái | 140 | `Tag` màu theo `statusColor` |
| Mới nhất | 130 | `Tag blue` “Mới nhất” hoặc `—` |
| Thời gian nộp | 180 | `formatDateTime` |
| Thao tác | 110 | 2 action |

`statusColor`: `PENDING` vàng, `PASSED`/`DONE` xanh lá, `GRADING` xanh dương, `FAILED` đỏ, còn lại default.

### 6.3 Hai action

| Action | Điều hướng |
|--------|-----------|
| Xem kết quả | `` `${base}/results?student=${r.studentId}&submission=${r.id}` `` |
| Xem ZIP | `` `${base}/submissions/${r.id}/viewer` `` |

URL deep-link mang **cả** `student` (lọc client-side) và `submission` (mở thẳng chi tiết) — xem §7.1.

---

## 7. `AssignmentResultsPage` (373 dòng)

Đây là trang phức tạp nhất của feature: nó vừa là bảng điểm, vừa là trang chi tiết khi deep-link.

### 7.1 Hai chế độ theo query string

| Query | Chế độ | Dữ liệu |
|-------|--------|---------|
| không có | bảng điểm cả lớp | `listResults(assignmentId, true, studentCode, page, size)` |
| `?student=<userId>` | bảng điểm lọc theo sinh viên | fetch **toàn bộ lớp** (`undefined` page/size) rồi `rows.filter(studentUserId === focusedStudent)` |
| `?submission=<id>` | thẻ chi tiết một bài | `fetcher` trả Page rỗng ngay, **không gọi** `listResults`; render `SubmissionDetailCard` |

Vì sao chế độ `?student` fetch hết: sinh viên được chọn có thể không nằm ở trang 1, mà filter theo
`studentId` (userId) không phải `studentCode` nên không dùng được filter server-side của bảng. Đây là
đánh đổi có chủ ý, chỉ dùng cho deep-link.

```ts
const visibleRows = focusedStudent ? rows.filter(r => r.studentUserId === focusedStudent) : rows
```

### 7.2 `fetcher` short-circuit

```ts
({page, size, studentCode}) => {
  if (focusedSubmission) return Promise.resolve({ result: [], meta: {page:0,pageSize:0,pages:0,total:0} })
  return listResults(assignmentId ?? '', true,
    focusedStudent ? undefined : studentCode,
    focusedStudent ? undefined : page,
    focusedStudent ? undefined : size)
}
```

Mẹo `meta.pageSize: 0`: `standardPagination` không được render ở chế độ này nên giá trị 0 không gây
chia cho 0; mục đích là “Page rỗng hợp lệ” để `useList` không báo lỗi.

### 7.3 `StepTable` — vì sao phải hoist

`StepTable` từng được khai báo **bên trong** thân render của trang. Mỗi lần cha render, React thấy
một function component mới (identity khác) → unmount/remount → mất `expandedKeys`. Hệ quả: đổi filter
hoặc sang trang là các dòng đang mở bị đóng. Nay `StepTable` ở module level (comment 2026-11-11),
state mở rộng được giữ.

Các cột: tên bước, loại (`t('step.typeOptions.<type>', {defaultValue})`), kết quả (Skipped / Chờ / Đạt /
Không đạt), điểm `score/weight`, thời gian `ms`. `rowExpandable` = có ít nhất một trường bằng chứng.
Nút **Mở rộng tất cả / Thu gọn tất cả** tính `allExpanded` từ `expandableKeys`.

### 7.4 Bảng ngoài: mỗi dòng một sinh viên

| Cột | Nội dung |
|-----|----------|
| Sinh viên | `studentCode` (fallback 8 ký tự `studentUserId`) + `studentName` |
| Điểm bài tập | `exerciseScore` hoặc `—` |
| (mở rộng) | `AiExplanationCard` cho bài chấm **mới nhất** + bảng các lần chấm |

### 7.5 Chọn bài chấm để giải thích AI

```ts
const target = [...record.results].sort((a,b) => (b.completedAt ?? '').localeCompare(a.completedAt ?? ''))[0]
```

| Lý do | Chi tiết |
|-------|----------|
| Trước đây gắn ở **mọi** dòng con | sinh viên có nhiều lần chấm (FULL + từng plan) bị lặp cùng một nhận xét |
| Sắp theo `completedAt` giảm dần | result-service trả nhiều dòng không `ORDER BY`; chọn index 0 là không xác định |
| Chỉ một thẻ / sinh viên | đúng ý nghĩa “nhận xét cho sinh viên này” |

`div id={`submission-${target.submissionId}`}` cho phép CSS/scroll tới phần tử khi cần.

### 7.6 Bảng trong: các lần chấm

| Cột | Render |
|-----|--------|
| Plan | `ResultScopeBadge scope planName` |
| Điểm / Điểm tối đa | số hoặc `—` |
| Trạng thái | `Tag` xanh `PASSED`, đỏ `FAILED`, default khác |

`scope` có fallback: `r.scope ?? (planId == null ? 'FULL' : 'PLAN')` — dữ liệu cũ chưa có `scope` vẫn
hiện nhãn đúng.

### 7.7 Trạng thái

| Điều kiện | UI |
|-----------|-----|
| `loading && !rows.length` | `Spin` giữa trang (return sớm) |
| `error && rows.length` | `Alert` đỏ + nút Thử lại, **vẫn giữ bảng cũ** |
| `error && !rows.length` | `ErrorState` |
| `!loading && !error && !visibleRows.length` | `Empty` (`noStudentResults` nếu đang lọc theo sinh viên, ngược lại `noResults`) |

Lưu ý: `FilterBar` của trang này dùng `showActions` + `onSubmit={reload}` (không phải submit filter) —
chọn sinh viên trong `select` áp dụng ngay qua `setFilter`; nút Lọc chỉ để tải lại.

### 7.8 `useAssignmentStudents`

```ts
useAssignmentStudents(classId) // react-query, key ['assignment-students', classId]
```

Trả `{data: {label,value}[]}` từ roster lớp; `enabled: !!classId` nên bài `PRACTICE` không gọi API.

---

## 8. `LecturerStepEvidence` (197 dòng)

Panel mở rộng của `StepTable`, nhận `step: LecturerStep` (mọi field **optional** để chịu được backend
cũ chưa có field mới).

| Khối | Điều kiện hiện | Render |
|------|----------------|--------|
| Actual value | có | `Paragraph code copyable`, pre-wrap |
| Expected value | có | như trên |
| Error message | có | `type="danger"` |
| Assertions | parse được mảng | `Table` 4 cột: kind, expected, actual, passed (icon xanh/đỏ) |
| Request | có `requestUrl` hoặc `requestBody` | URL `code`, body `ellipsis rows=6` + “Xem thêm” |
| Extracted vars | có | `prettyJson` |

| Hàm | Việc |
|-----|------|
| `parseAssertions(raw)` | `JSON.parse` → phải là array → lọc phần tử object; lỗi/không phải array → `null` |
| `prettyJson(raw)` | parse rồi stringify 2 space; lỗi → trả nguyên chuỗi |

Giới hạn 20 assertion (`slice(0,20)`) + dòng “và N mục khác” để không làm panel cao vô hạn.

⚠️ `LecturerStepEvidence` và `StepEvidence` (trong `SubmissionDetailCard`) **cố ý tách riêng** dù nội
dung hiện giống nhau: bản giảng viên được phép hiện cấu hình thô/ID nội bộ mà bản sinh viên không
được. Đừng gộp nếu chưa có quyết định rõ (comment 2026-10-12).

---

## 9. `SubmissionDetailCard` (510 dòng)

Dùng chung cho sinh viên (`SubmissionDetailPage`) và giảng viên (deep-link từ bài nộp).

### 9.1 Props

| Prop | Kiểu | Ghi chú |
|------|------|---------|
| `submissionId` | string | |
| `assignmentId?` | string | nếu không có → lấy `results[0].assignmentId` |
| `onBack?` | `() => void` | không có → `window.history.back()` |
| `backLabelKey?` | string | mặc định `result.backToSubmissions` |
| `planName?` | `(planId) => string \| null` | giảng viên truyền vào để **không** gọi endpoint student-only |
| `title?` | ReactNode | như trên, tránh gọi `GET /student/assignments/{id}` |

### 9.2 Dữ liệu

| Nguồn | Điều kiện |
|-------|----------|
| `useSubmissionResult(submissionId)` | luôn |
| `listPlans(resolvedAssignmentId)` | chỉ khi **không** có `planName` prop |
| `getAssignment(resolvedAssignmentId)` | chỉ khi **không** có `title` prop |

Cả hai `useQuery` có `staleTime: 10 phút`.

### 9.3 `useSubmissionResult` (88 dòng) — polling

| Tham số | Giá trị |
|---------|---------|
| `POLL_INTERVAL_MS` | 3000 |
| `MAX_POLL_MS` | 600000 (10 phút) |
| `isReady` | `results.length > 0` |

```
mount → fetch ngay → setInterval 3s
  ├─ có results (>0)      → clearInterval, isReady = true
  ├─ quá 10 phút rỗng     → clearInterval, timedOut = true
  └─ unmount              → abort + clearInterval
```

Comment trong code: lần chấm `FAILED` **vẫn** ghi result row, nên poll rỗng kéo dài nghĩa là report
chưa bao giờ tới (result-service chết) — dừng và báo thay vì quay vô hạn.

### 9.4 Bốn trạng thái render

| Điều kiện | UI |
|-----------|-----|
| `loading && !isReady` | `Spin` lớn giữa khung 400px |
| `error` | `Result status="error"` + `toMessage` + nút quay lại |
| `timedOut && !isReady` | `Result status="warning"` + Thử lại (`retry`) + quay lại |
| `!isReady` | “Chưa có kết quả” + hint (đang chấm) |
| `isReady` | nội dung |

### 9.5 Nội dung khi có kết quả

- `totalScore = Σ score`, `totalMax = Σ maxScore` hiển thị bằng `Statistic`.
- Mỗi `ResultResponse` một `Card`: badge scope + plan name, điểm, trạng thái, bảng bước.
- Bảng bước: `StepEvidence` khi mở rộng; nút mở rộng/thu gọn tất cả dựa trên `hasEvidence(step)`
  (cùng hàm dùng cho `rowExpandable`, nên nút không bao giờ mở một dòng không thể mở).
- `AiExplanationCard` cho bài chấm đang xem.

---

## 10. Luồng end-to-end của feature

```
1. Giảng viên: tab Bài tập → [Tạo bài tập]
     POST /api/v1/internal/assignments {classId, ownerId, purpose:GRADED, title, topic, runtime…}

2. Thêm test plan + step (file 08) → POST /internal/test-plans, /internal/test-steps

3. [Công bố] → POST /api/v1/internal/assignments/{id}/publish
     → sinh viên thấy bài trong /student/assignments

4. Sinh viên nộp ZIP → POST /api/v1/submissions (submission-service)
     → trạng thái PENDING, executor chấm, ghi result

5. Giảng viên xem:
     /submissions   GET /api/v1/internal/assignments/{id}/submissions?page&size&studentCode
       → [Xem ZIP]  → /submissions/{sid}/viewer
       → [Xem kết quả] → /results?student=<uid>&submission=<sid>
                          GET /api/v1/results/{sid} (poll 3s)
     /results       GET /api/v1/internal/assignments/{id}/results
       → mở rộng dòng → GET /api/v1/ai-explanations?submissionId=…
```

---

## 11. API dùng trong feature

| Endpoint | Hàm |
|----------|-----|
| `GET /api/v1/internal/assignments` | `listAssignments` |
| `POST /api/v1/internal/assignments` | `createAssignment` |
| `PUT /api/v1/internal/assignments/{id}` | `updateAssignment` |
| `DELETE /api/v1/internal/assignments/{id}` | `deleteAssignment` |
| `POST /api/v1/internal/assignments/{id}/publish` | `publishAssignment` |
| `GET /api/v1/internal/assignments/{id}` | `getAssignment` |
| `GET /api/v1/internal/assignments/{id}/results` | `listResults` |
| `GET /api/v1/internal/assignments/{id}/submissions` | `listSubmissions` |
| `GET /api/v1/internal/assignments/{id}/plans` | `listPlans` |
| `GET /api/v1/results/{submissionId}` | `getResultsBySubmission` |
| `GET /api/v1/internal/assignments/{id}/students` | roster cho filter |

---

## 12. Dead code — đừng dùng lại

| File | Tình trạng |
|------|-----------|
| `ImportModal.tsx` (170 dòng) | **không được import ở đâu** — UI import hàng loạt bài tập, chưa nối vào trang nào |
| `StepBuilderForm.tsx`, `HttpStepForm.tsx`, `DbStepForm.tsx`, `useStepBuilder.ts`, `stepBuilder.ts` | chỉ import lẫn nhau; `StepEditor.tsx` (đang dùng) không dùng chúng |

Hệ quả: sửa những file này **không** thay đổi hành vi ứng dụng. Nếu định dùng lại, phải kiểm tra
`stepBuilder.ts` còn khớp schema `config` hiện tại hay không (schema đã đổi sau khi các file này bị bỏ).

---

## 13. Bẫy

| Bẫy | Triệu chứng | Cách tránh |
|------|-------------|-----------|
| `TestStep.config` bị coi là object | `[object Object]` trong form / backend 400 | luôn `JSON.parse`/`stringify` |
| `focusedSubmission` không short-circuit | gọi `listResults` cả lớp rồi bỏ đi | giữ nhánh `Promise.resolve` trong `fetcher` |
| Component khai báo trong render | state mở rộng reset | hoist ra module level (như `StepTable`) |
| Gắn `AiExplanationCard` cho mọi result | lặp nhận xét | chọn đúng một result mới nhất |
| `studentCode` filter cho deep-link `?student=` | không lọc được (khác userId) | lọc client-side như hiện tại |
| Dùng `GET /student/assignments/{id}` ở trang giảng viên | 403 | dùng `getAssignment` (internal/lecturer) |
| Poll không giới hạn | tab quay mãi | `MAX_POLL_MS` 10 phút + `timedOut` |
