# 04 — Tầng API: từ axios tới endpoint

> Đọc kèm: [03-xac-thuc-va-phan-quyen.md](03-xac-thuc-va-phan-quyen.md) mục 5 (refresh),
> [05-mau-man-hinh-danh-sach.md](05-mau-man-hinh-danh-sach.md) (cách `useList` gọi fetcher).

---

## 1. Kiến trúc tầng API

```
component / hook
   │  gọi hàm có kiểu (Promise<T>)
   ▼
shared/api/endpoints/<domain>.ts     ← đường dẫn URL + tham số + kiểu body
   │  getData / sendData (hoặc http.* khi cần multipart/delete)
   ▼
shared/api/http.ts                    ← axios instance + 2 interceptor
   │  fetch
   ▼
API gateway  /api/v1/**
```

Quy ước: component **không** biết URL. Nếu phải sửa path, chỉ sửa file endpoint.

---

## 2. Axios instance

```ts
export const http: AxiosInstance = axios.create({ baseURL: '', timeout: 180_000 })
```

| Cấu hình | Giá trị | Vì sao |
|----------|---------|--------|
| `baseURL` | `''` | gọi tương đối `/api/v1/...`; dev được Vite proxy, production same-origin (xem file 01 §5.2) |
| `timeout` | **180 000 ms (3 phút)** | chấm bài/AI generation có thể lâu; timeout ngắn sẽ cắt giữa đường trong khi backend vẫn chạy |
| header mặc định | không set `Content-Type` | axios tự chọn JSON; multipart set thủ công |

---

## 3. Envelope: bóc `{status, message, data, error}`

Gateway và các service trả cùng một envelope. `unwrapEnvelope(body)` quyết định body có phải
envelope hay không bằng **cả ba** điều kiện:

1. là object không phải array, không null;
2. mọi key đều thuộc `{status, message, data, error}`;
3. `status` là `number`.

```ts
const ENVELOPE_KEYS = new Set(['status', 'message', 'data', 'error'])
```

| Kết quả | Hành vi |
|---------|---------|
| Không giống envelope | trả nguyên body (`enveloped: false`) — vd. CSV, text thuần, response không chuẩn |
| Envelope, `status >= 400` | ném `ApiError(status, message, error, 'envelope')` |
| Envelope, `status < 400` | trả `record.data ?? null` (`enveloped: true`) |

Điều kiện “mọi key đều thuộc tập” quan trọng: một DTO có field `status` (ví dụ `ClassResponse`
có `status: 'ACTIVE'`) **không** bị nhận nhầm là envelope vì còn key khác, và vì `status` là string.

⚠️ `data ?? null` biến `data: undefined` thành `null` — endpoint trả `void` vẫn nhận `null`,
không phải `undefined`. Đừng kiểm tra `=== undefined` ở component.

---

## 4. Request interceptor

```ts
http.interceptors.request.use((config) => {
  const session = getSession()
  if (session) config.headers.set('Authorization', `Bearer ${session.accessToken}`)
  return config
})
```

Điểm cố ý: **luôn** gắn token khi có session, kể cả khi token sắp hết hạn (<30s). Bản cũ bỏ qua
token trong cửa sổ đó, khiến request đi anonymous → 401 → tốn thêm một vòng refresh. Nếu token
thực sự chết thì nhánh 401 sẽ gia hạn.

---

## 5. Response interceptor

### 5.1 Nhánh thành công

```ts
const { enveloped, value } = unwrapEnvelope(response.data)
if (!enveloped) return response
response.data = value
return response
```

Nhờ đó `getData<T>()` chỉ cần `return response.data` — component nhận thẳng `T`, không phải
`{status, data}`.

### 5.2 Nhánh lỗi — thứ tự xử lý

```
error.response?.status
  ├─ 401 và request CHƯA retry  → _retried = true → handle401() → retry http(original)
  │      ├─ refresh OK            → gắn token mới, retry 1 lần
  │      └─ refresh fail          → reject error gốc (REFRESH_DEAD đã signOut)
  ├─ 401 và ĐÃ retry             → signOut() → rơi xuống nhánh dưới
  ├─ không có response (status 0) → ApiError(0, '', undefined, 'network')
  ├─ body là envelope lỗi         → ném luôn ApiError từ unwrapEnvelope (giữ message backend)
  └─ còn lại                      → ApiError(status, axios message, undefined, 'http')
```

Vì sao chỉ retry **một** lần: `updateToken(30)` có thể resolve mà không gọi Keycloak (token còn
hạn), nên retry lần hai sẽ giống hệt lần một → vòng lặp vô hạn, promise của caller không bao giờ
settle. Gặp 401 lần hai thì `signOut()` và reject.

### 5.3 `handle401` và `failedQueue`

```ts
let isRefreshing = false
let failedQueue: Array<{ resolve, reject }> = []
```

Khi nhiều request cùng 401:

| Request | Hành vi |
|---------|---------|
| Đầu tiên | `isRefreshing = true`, `await refreshSession()` |
| Đến sau | đẩy `{resolve, reject}` vào `failedQueue` rồi `await` promise đó |
| Refresh xong | `processQueue(null, token)` → mọi waiter resolve cùng token |
| Refresh lỗi | `processQueue(err)` → waiter **reject** (không retry bằng token vừa 401) |

`finally { isRefreshing = false }` luôn chạy, kể cả khi `throw`.

### 5.4 `signOut()`

```ts
clearSession(); clearIdentity()
if (!location.pathname.startsWith('/login')) location.assign('/login')
```

Dùng `window.location.assign` (full load) chứ không `navigate`: session là state module, reload là
cách chắc chắn nhất để mọi thứ (react-query cache, component state) về trạng thái sạch. Guard
`/login` tránh vòng reload khi chính trang login gọi API.

---

## 6. Hai helper `getData` / `sendData`

```ts
getData<T>(url, params?, { signal? }): Promise<T>
sendData<T, B>(url, 'post' | 'put', body?, { signal? }): Promise<T>
```

| Helper | Dùng cho |
|--------|----------|
| `getData` | GET có query params |
| `sendData` | POST/PUT JSON |
| `http.delete(...)` | DELETE (không body) |
| `http.post(url, formData, {headers})` | upload multipart **qua gateway** |
| `fetch` trần | presigned PUT lên storage; SSE của AI chat |

---

## 7. `ApiError` và map lỗi ra chuỗi hiển thị

```ts
class ApiError extends Error {
  status: number
  detail: string | undefined
  kind: 'http' | 'envelope' | 'network'
}
```

`getErrorMessage(error, t)` — thứ tự kiểm tra rất quan trọng:

| Điều kiện | Trả về | Ghi chú |
|-----------|--------|---------|
| không phải `ApiError` | `errors.unknown` | lỗi JS thường (TypeError…) không lộ stack ra UI |
| `kind === 'network'` | `errors.network` | |
| `kind === 'envelope'` | `message` (backend) + `: detail` nếu có | backend là nguồn sự thật |
| `status === 0` hoặc `>= 502` | `errors.network` | gateway chết/offline; axios chỉ nói “status code 502” |
| `status >= 500` | `errors.server` với `{status}` | 500–501 hiện mã lỗi để dễ báo kỹ thuật |
| `404` | `errors.notFound` | |
| `403` | `errors.forbidden` | |
| còn lại | `errors.unknown` | 400/409/422 mà **không** có envelope — hiếm |

Trong component luôn dùng hook, không tự map:

```ts
const toMessage = useApiErrorMessage()
message.error(toMessage(err))
```

`useApiErrorMessage` được `useCallback([t])` — trước đây closure mới mỗi render làm dep array
của consumer không ổn định.

---

## 8. Huỷ request (AbortSignal)

**Thực tế trong `useList`:** `fetcher` chỉ nhận `{ page, size, ...filters }` — **không** nhận
`AbortSignal`. `AbortController` ở `useList` chỉ dùng để **chặn ghi state của request cũ**
(`if (controller.signal.aborted) return`), không huỷ HTTP. Vì vậy:

| Điều xảy ra | Kết quả |
|-------------|---------|
| Người dùng đổi filter khi request trước chưa xong | request cũ vẫn chạy tới server, response bị bỏ |
| `isCancel(err)` được kiểm tra | phòng trường hợp fetcher **có** truyền signal (component tự làm) |

Khi cần huỷ thật (ví dụ trang chi tiết, không phải list), component tự tạo `AbortController` và
truyền `{ signal }` xuống endpoint:

```ts
useEffect(() => {
  const controller = new AbortController()
  listStudents(classId, page, size, { signal: controller.signal })
    .then((data) => { if (!controller.signal.aborted) setRows(data.result) })
    .catch((err) => { if (!isCancel(err)) setError(err) })
  return () => controller.abort()
}, [classId, page])
```

Các hook như `useTranscript`, `useClassDetail`, `useSubmissionResult` dùng đúng mẫu này.

---

## 9. react-query: nơi nào dùng và key nào

Chỉ các màn hình cần cache/chia sẻ dữ liệu mới dùng react-query; màn hình danh sách dùng `useList`.

| Hook | Query key | Endpoint | Ghi chú |
|------|-----------|----------|---------|
| `useAiExplanation` | `['ai-explanation', submissionId]` | GET/POST explain | mutation `setQueryData` để không refetch |
| `useConversations` | `['ai-conversations']` | list conversations | create/rename invalidate |
| `useMessages` | `['ai-messages', conversationId]` | get messages | phân trang 100/lần tới khi hết |
| `useSendMessage` | mutation | post message | invalidate messages |
| `useRunEvents` | không (state + SSE) | get run + SSE | xem file 12 |
| `AssignmentResultsPage` | `['assignment', assignmentId, focusedSubmission]` | getAssignment | chỉ bật khi deep-link |
| `useSubmissionResult` | không (interval 3s) | GET results | xem file 09 |

`QueryClient` mặc định: `refetchOnWindowFocus: false`, `retry: 1` (file 02 §1.3).

---

## 10. Danh mục endpoint theo module

### 10.1 `account.ts`

| Hàm | Method + path | Ghi chú |
|-----|---------------|---------|
| `changePassword(body)` | `POST /api/v1/account/change-password` | body `{username, currentPassword, newPassword}`; browser không gọi Keycloak Admin |

### 10.2 `admin.ts`

| Hàm | Method + path | Ghi chú |
|-----|---------------|---------|
| `importUsers(file, {signal})` | `POST /api/v1/admin/users/import` (multipart) | trả `ImportSummary{created: Record<role, number>, skipped, failed}` |

### 10.3 `assignments.ts`

| Hàm | Method + path |
|-----|---------------|
| `listAssignments(params)` | `GET /api/v1/assignments` (classId, purpose, topic, page, size, search, published) |
| `listAssignmentTopics(purpose, classId?)` | `GET /api/v1/assignments/topics` |
| `getAssignment(id)` | `GET /api/v1/assignments/{id}` |
| `createAssignment(body)` | `POST /api/v1/assignments` |
| `updateAssignment(id, body)` | `PUT /api/v1/assignments/{id}` |
| `deleteAssignment(id)` | `DELETE /api/v1/assignments/{id}` |
| `publishAssignment(id)` | `POST /api/v1/assignments/{id}/publish` |
| `listPlans(assignmentId)` | `GET /api/v1/assignments/{id}/plans` |
| `createPlan` / `updatePlan` / `deletePlan` | `POST` / `PUT` / `DELETE` `…/{id}/plans[/{planId}]` |
| `listSteps(assignmentId, planId)` | `GET …/plans/{planId}/steps` |
| `createStep` / `updateStep` / `deleteStep` | `POST` / `PUT` / `DELETE` `…/steps[/{stepId}]` |
| `listResults(assignmentId, includeSteps?, studentCode?, page?, size?)` | `GET /api/v1/assignments/{id}/results` |
| `listSubmissions(assignmentId, studentCode?, page?, size?)` | `GET /api/v1/assignments/{id}/submissions` |

Hàm nội bộ `toTestStep(dto, planId)` và `toJsonText(value)`: chuẩn hoá `config`/`expectedResult`
về **string JSON** để `StepEditor` parse một kiểu duy nhất. `config` null → `'{}'`.

### 10.4 `classes.ts`

| Hàm | Method + path |
|-----|---------------|
| `listClasses(page, size, search?, status?, {signal})` | `GET /api/v1/classes` |
| `getClass(classId, {signal})` | `GET /api/v1/classes/{id}` |
| `createClass(body)` | `POST /api/v1/classes` |
| `archiveClass(classId)` | `PUT /api/v1/classes/{id}/archive` |
| `listStudents(classId, page, size, {signal})` | `GET /api/v1/classes/{id}/students` |
| `importStudents(classId, file, {signal})` | `POST /api/v1/classes/{id}/students/import` (multipart) |
| `getScoreComponents(classId, {signal})` | `GET /api/v1/classes/{id}/score-components` |
| `saveScoreComponents(classId, body, {signal})` | `PUT /api/v1/classes/{id}/score-components` |
| `getStudentScores(classId, studentCode, {signal})` | `GET …/students/{code}/scores` |
| `setStudentScores(classId, studentCode, body)` | `PUT …/students/{code}/scores` |
| `getTranscript(classId, page, size, search?, {signal})` | `GET …/transcript` (search server-side theo mã/tên) |

### 10.5 `results.ts`

| Hàm | Method + path |
|-----|---------------|
| `getResultsBySubmission(submissionId, {signal})` | `GET /api/v1/results/{submissionId}` |
| `getMyAssignmentResults(assignmentId, {signal})` | `GET /api/v1/results/student/assignment/{assignmentId}` |

`getMyAssignmentResults` không có student id trong path — backend suy từ header `X-User-Id` do
gateway tin cậy gắn vào.

### 10.6 `studentAssignments.ts`

| Hàm | Method + path |
|-----|---------------|
| `listStudentAssignments(page, size, search?, classId?, purpose?, topic?, {signal})` | `GET /api/v1/student/assignments` |
| `listStudentPracticeTopics({signal})` | `GET /api/v1/student/assignments/topics` |
| `getStudentAssignment(id, {signal})` | `GET /api/v1/student/assignments/{id}` |
| `getAssignmentPlans(id, {signal})` | `GET /api/v1/student/assignments/{id}/plans` |

### 10.7 `studentClasses.ts`

| Hàm | Method + path |
|-----|---------------|
| `listStudentClasses(page, size, search?, status?, {signal})` | `GET /api/v1/student/classes` |
| `getStudentClass(classId, {signal})` | `GET /api/v1/student/classes/{id}` |
| `getMyScores(classId, {signal})` | `GET /api/v1/student/classes/{id}/my-scores` |
| `listClassRoster(classId, page, size, {signal})` | `GET /api/v1/student/classes/{id}/students` |

### 10.8 `submissions.ts`

| Hàm | Method + path |
|-----|---------------|
| `listMySubmissions(page, size, search?, assignmentId?, {signal})` | `GET /api/v1/submissions` |
| `requestUploadUrl(assignmentId, zipFileName, planId?)` | `POST /api/v1/submissions/presigned-url` (query params, không body) |
| `uploadZipToStorage(uploadUrl, file)` | **PUT** trực tiếp lên presigned URL bằng `fetch` (không axios, không auth) |
| `getSubmissionTree(submissionId)` | `GET /api/v1/submissions/{id}/tree` |
| `getSubmissionFile(submissionId, path)` | `GET /api/v1/submissions/{id}/file?path=…` |
| `getSubmissionDownloadUrl(submissionId)` | `GET /api/v1/submissions/{id}/download` |

### 10.9 `testPlans.ts`

| Hàm | Method + path |
|-----|---------------|
| `validateStepConfig(stepType, config)` | `POST /api/v1/internal/test-plans/validate-step` → `{valid, errors?}` |

### 10.10 `schema.ts`

| Hàm | Method + path |
|-----|---------------|
| `getConfigSchema(assignmentId, type?)` | `GET /api/v1/internal/assignments/{id}/config-schema?type=…` |

### 10.11 `ai.ts`

| Hàm | Method + path |
|-----|---------------|
| `createConversation(title?)` | `POST /api/v1/ai/conversations` |
| `listConversations(page=0, size=20)` | `GET /api/v1/ai/conversations` |
| `updateConversationTitle(id, title)` | `PUT /api/v1/ai/conversations/{id}` |
| `sendMessage(convId, {text, clientMessageId})` | `POST /api/v1/ai/conversations/{id}/messages` |
| `getMessages(convId, page=0, size=50)` | `GET /api/v1/ai/conversations/{id}/messages` |
| `getRunStatus(runId)` | `GET /api/v1/ai/runs/{runId}` |
| `cancelRun(runId)` | `POST /api/v1/ai/runs/{runId}/cancel` |
| `subscribeRunEvents(runId, afterSequence, onMessage, onError)` | `GET /api/v1/ai/runs/{runId}/events?afterSequence=N` (SSE) |

### 10.12 `aiExplanation.ts`

| Hàm | Method + path |
|-----|---------------|
| `getAiExplanation(submissionId, {signal, assignmentId})` | GET `…/ai/submissions/{sid}/explain` (SV) hoặc `…/ai/assignments/{aid}/submissions/{sid}/explain` (GV); **404 → `null`** |
| `generateAiExplanation(submissionId, assignmentId?)` | POST cùng path, gọi LLM ~5–6s, idempotent |

Lý do tách hai route: mỗi route mang **một** quy tắc phân quyền (bài nộp của chính SV, hoặc bài nộp
trong bài tập GV sở hữu). GV tạo xong, kết quả cache dưới id sinh viên nên SV đọc được ngay.

---

## 11. Bảng chọn công cụ khi thêm call mới

| Tình huống | Dùng |
|-----------|------|
| GET có query | `getData<T>` + `{ signal }` nếu gọi trong effect |
| POST/PUT JSON | `sendData<T, B>` |
| DELETE | `http.delete(url)` + `.then(r => r.data)` |
| Upload multipart **qua gateway** | `http.post(url, form, {headers, signal})` |
| Upload **lên storage** (presigned) | `fetch(uploadUrl, {method:'PUT', body:file})` |
| Stream SSE có auth | `fetch` + đọc `response.body` |
| Tải file | lấy presigned URL rồi mở/navigate |

⚠️ Với presigned URL: **không** gắn `Authorization` của app vào — chữ ký S3 sẽ hỏng. Header
`Content-Type` khi PUT phải khớp lúc tạo URL.
