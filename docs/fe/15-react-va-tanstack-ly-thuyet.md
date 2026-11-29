# 15 — Lý thuyết React & TanStack Query, áp dụng trong project

> Chương này dành cho người **mới đọc code React** (hoặc mới chuyển sang React 19 + TanStack Query).
> Mỗi khái niệm gồm: nó là gì → hoạt động thế nào → **dùng ở file nào trong project này** → cạm bẫy.
>
> Đọc kèm: [04-tang-api.md](04-tang-api.md) (axios/react-query key), [05-mau-man-hinh-danh-sach.md](05-mau-man-hinh-danh-sach.md)
> (`useList`), [12-tro-ly-ai.md](12-tro-ly-ai.md) (hook phức tạp nhất).

---

## 1. Mô hình tư duy: UI = f(state)

React không “cập nhật DOM”. Bạn mô tả **UI trông như thế nào với state hiện tại**, React so sánh kết quả
mới với lần trước rồi mới sửa DOM (reconciliation).

```
state thay đổi
   ▼
component function chạy lại (re-render)  ──►  JSX mới (cây mô tả)
   ▼                                            │
React diff cây mới với cây cũ  ◄────────────────┘
   ▼
chỉ những DOM node thực sự khác mới bị sửa
```

Ba hệ quả trực tiếp, thấy khắp code project:

| Hệ quả | Biểu hiện trong code |
|--------|----------------------|
| Hàm component chạy **nhiều lần** | mọi biến khai báo trong thân hàm bị tạo lại mỗi render → đừng tính toán nặng vô tội vạ |
| Render phải **thuần khiết** | không `setState` trong thân hàm, không gọi API trực tiếp khi render (xem `AiChatSidebar` — mọi call nằm trong hook/effect) |
| State là **bất biến** | `setRows([...rows, item])`, không `rows.push(item)` |

`StrictMode` (bật ở `main.tsx`) cố tình chạy **render 2 lần** và **mount/unmount/mount lại effect** trong dev
để phát hiện side-effect bẩn. Đây là lý do có `lastFiltersRef` trong `useList` và `loginStarted` trong
`LoginPage` — cả hai đều là cách chịu được việc effect chạy hai lần.

---

## 2. Component và props

### 2.1 Component là gì

Một **hàm** nhận `props`, trả về JSX. Tên viết hoa để JSX hiểu là component (`<ListPage />`), không phải thẻ HTML.

```tsx
export function ErrorState({ title, message, onRetry }: ErrorStateProps) {
  return <Result status="error" title={title ?? message} extra={<Button onClick={onRetry}>…</Button>} />
}
```

| Quy ước trong project | Ví dụ |
|----------------------|-------|
| `function` + named export (không `default`, trừ page lazy-load) | `shared/ui/*`, `features/**` |
| Props là object, khai báo `interface XxxProps` ngay trên component | `StepDetailViewProps`, `ListPageProps` |
| Callback prop đặt tên `onXxx` | `onRetry`, `onClose`, `onPageChange` |
| `children` cho layout/wrapper | `Providers`, `ListPage` |
| Không mutate props | mọi nơi (props chỉ đọc) |

### 2.2 `children` và composition

`AppLayout` nhận `children` là `<Outlet />` của router — layout không biết trang con là gì. Đây là lý do
thêm route mới **không** cần sửa layout.

### 2.3 `key` trong danh sách

`key` giúp React nhận ra phần tử nào giữ nguyên khi mảng đổi. Dùng id nghiệp vụ, **không** dùng index nếu
danh sách có thể chèn/xoá:

| Nơi | `key` |
|-----|-------|
| `AssignmentSubmissionsPage` | `row.submissionId` |
| `StudentRosterTab` | `studentCode` (`rowKey="studentCode"`) |
| `AssertionBlock` lồng nhau | `index` — chấp nhận được vì mảng con chỉ đọc, không sắp xếp lại |
| `EditAssignmentModal` | `key={editing.id}` — **dụng ý**: đổi bài đang sửa thì remount form, xoá sạch state cũ |

`key` đổi → React **huỷ** component cũ và tạo mới (mất toàn bộ state bên trong). Đây là cách “reset form” rẻ nhất.

### 2.4 Controlled component

Giá trị input do state quyết định, `onChange` ghi lại state:

```tsx
<Input value={keyword} onChange={(e) => setKeyword(e.target.value)} />
```

antd `Form` bọc pattern này lại (`Form.Item` + `name`). Trong project, form lớn dùng `Form` (StepEditor,
CreateClassModal), form nhỏ dùng `useState` thuần (`ChatInput`, ô tìm kiếm trong `FilterBar`).

---

## 3. `useState` — state cục bộ

### 3.1 API

```ts
const [value, setValue] = useState<T>(initialValue)
const [value, setValue] = useState<T>(() => computeInitial())  // lazy init
```

| Đặc điểm | Giải thích |
|----------|-----------|
| `setValue` là **bất đồng bộ** (theo batch) | đọc `value` ngay sau `setValue` vẫn ra giá trị cũ |
| Cùng giá trị → có thể bỏ qua render | `Object.is` so sánh; object mới luôn khác object cũ |
| Gọi 3 lần `setX` trong một event → **một** render | automatic batching (React 18+) |
| Updater function | `setX(prev => prev + 1)` an toàn khi state mới phụ thuộc state cũ |
| Lazy init | truyền hàm, chỉ chạy lần mount đầu |

### 3.2 State trong project — những chỗ đáng đọc

| File | State | Điểm hay |
|------|-------|----------|
| `shared/hooks/useList.ts` (226) | 8 `useState`: `rows`, `meta`, `loading`, `error`, `page`, `localFilters`, `submittedFilters`, `submitVersion` | `localFilters` khởi tạo **lazy** bằng cách đọc URL (`readFiltersFromUrl`) |
| `features/student/results/useSubmissionResult.ts` (88) | `results`, `loading`, `error`, `timedOut`, `version` | `version` là “công tắc refetch”: `setVersion(v => v + 1)` |
| `features/ai-chat/AiChatSidebar.tsx` (278) | `selectedConvId`, `activeRunId`, `isStopping`, `pendingMessage`, `pendingTitleId` | `pendingMessage` gộp 3 field vào một object để nguyên tử |
| `components/ChatInput.tsx` (84) | `text` | đồng bộ với prop `disabled`, restore khi gửi lỗi |
| `features/classes/tabs/StudentsTab.tsx` | file, kết quả import, đang upload | `customRequest={() => {}}` để antd không tự upload |

#### Ví dụ: lazy init + đọc URL (`useList`)

```ts
const [localFilters, setLocalFilters] = useState<F>(() => {
  if (!persistFilters) return filters
  const urlFilters = readFiltersFromUrl()
  return { ...filters, ...urlFilters } as F
})
```

Nếu viết `useState(readFiltersFromUrl())` (không bọc hàm), `readFiltersFromUrl` chạy **mỗi render** dù chỉ
dùng lần đầu — lãng phí và có thể gây side-effect.

#### Ví dụ: state dẫn xuất — **không** đặt vào state

`AiChatSidebar` tính `pendingVisible` mỗi render thay vì lưu state:

```ts
const pendingVisible = pendingMessage != null
  && (pendingMessage.convId == null || pendingMessage.convId === activeConvId)
  && !messages.some((m) => m.clientMessageId === pendingMessage.clientMessageId)
```

Đây là **derived state** đúng cách: nếu lưu `isPendingVisible` vào `useState` rồi `set` ở 3 nơi, sớm muộn
cũng lệch với `messages`.

### 3.3 Cập nhật object/array

```ts
// đúng
setRows((prev) => [...prev, row])
setFilters((prev) => ({ ...prev, page: 1 }))
setById((prev) => ({ ...prev, [id]: value }))

// sai — React không thấy thay đổi
rows.push(row); setRows(rows)
filters.page = 1; setFilters(filters)
```

### 3.4 Cạm bẫy `useState`

| Cạm bẫy | Ví dụ thật / cách tránh |
|---------|------------------------|
| Đọc state ngay sau `set` | dùng biến local hoặc updater |
| State cũ trong closure của `setTimeout`/`setInterval` | dùng `useRef` để giữ giá trị mới (`hasResultRef`, `pollingRef`) |
| Khởi tạo state bằng props rồi không cập nhật | props đổi không làm state đổi; dùng `key` để remount (`EditAssignmentModal`) |
| Reset form bằng cách set từng field | đổi `key` hoặc gọi `form.resetFields()` |
| Nhiều `useState` liên quan chặt | gộp thành object (như `pendingMessage`) hoặc dùng `useReducer` |---

## 4. `useEffect` — đồng bộ với thế giới bên ngoài

### 4.1 Khi nào dùng

`useEffect` chạy **sau khi React đã commit DOM**. Dùng cho việc không thể làm trong lúc render:

| Việc | Có dùng effect? |
|------|-----------------|
| Gọi API rồi `setState` | ✓ (hoặc react-query, xem §9) |
| `setInterval` / `setTimeout` | ✓ |
| Gắn event listener `window`/`document` | ✓ |
| Đăng ký SSE / WebSocket | ✓ |
| Tính toán từ props/state | ✗ — tính thẳng khi render, hoặc `useMemo` |
| Chạy khi bấm nút | ✗ — để trong event handler |

### 4.2 Vòng đời

```
render ──► commit DOM ──► cleanup effect cũ ──► chạy effect mới
                                                    │
                              (deps đổi / unmount) ◄┘
```

| Deps | Hành vi |
|------|---------|
| không truyền | chạy sau **mọi** render — gần như luôn là lỗi |
| `[]` | chạy một lần sau mount; cleanup khi unmount |
| `[a, b]` | chạy lại khi `a` hoặc `b` đổi (so sánh `Object.is`) |

### 4.3 Ba mẫu effect trong project

#### (a) Fetch + `AbortController` — `useAssignments`, `useTestSteps`, `useStudents`…

```ts
useEffect(() => {
  const controller = new AbortController()
  setLoading(true)
  listAssignments({ classId, purpose, topic, page, size: pageSize }, { signal: controller.signal })
    .then((resp) => { if (!controller.signal.aborted) { setData(resp); setError(null) } })
    .catch((err) => { if (controller.signal.aborted || isCancel(err)) return; setError(err) })
    .finally(() => { if (!controller.signal.aborted) setLoading(false) })
  return () => controller.abort()
}, [classId, purpose, topic, page, pageSize, refreshToken, version])
```

Ba lớp bảo vệ cùng lúc:

| Lớp | Chặn điều gì |
|-----|--------------|
| `AbortController` | request cũ về muộn ghi đè kết quả mới |
| `isCancel(err)` | axios ném `CanceledError` khi abort — không phải lỗi thật |
| `refreshToken`/`version` trong deps | ép chạy lại khi mutation xong |

#### (b) Debounce — `useList` ghi filter lên URL

```ts
useEffect(() => {
  if (!persistFilters) return
  if (debounceTimer.current) clearTimeout(debounceTimer.current)
  debounceTimer.current = setTimeout(() => writeFiltersToUrl(submittedFilters), debounceMs)
  return () => { if (debounceTimer.current) clearTimeout(debounceTimer.current) }
}, [submittedFilters, persistFilters, debounceMs])
```

Cleanup chạy trước lần effect kế tiếp → mỗi lần gõ phím lại huỷ timer cũ. Không có cleanup thì mỗi ký tự
một lần `history.replaceState` (và ở StrictMode là hai lần).

#### (c) Polling có điều kiện dừng — `useSubmissionResult`

```ts
const interval = setInterval(() => {
  if (hasResultRef.current) return
  if (Date.now() - startRef.current > MAX_POLL_MS) { setTimedOut(true); /* clear */ return }
  fetch(controller)
}, POLL_INTERVAL_MS)   // 3000
return () => { controller.abort(); clearInterval(interval) }
```

`MAX_POLL_MS = 10 phút`: nếu result-service chết, dừng và báo `timedOut` thay vì quay mãi.

### 4.4 StrictMode: effect chạy hai lần

Trong dev, `main.tsx` bọc `<StrictMode>` → mọi effect chạy mount → cleanup → mount lại. Effect nào không
idempotent sẽ lộ lỗi ngay:

| Triệu chứng | Nơi đã xử lý |
|-------------|--------------|
| Gọi login 2 lần | `loginStarted = useRef(false)` trong `LoginPage` |
| Reset filter URL về mặc định | `lastFiltersRef` + `shallowEqualFilters` trong `useList` (Review 2026-11-22) |
| Hai interval polling | cleanup `clearInterval` ở mọi effect |

### 4.5 Cạm bẫy `useEffect`

| Cạm bẫy | Cách tránh |
|---------|-----------|
| Thiếu dep → stale closure | khai báo đủ; hàm dùng trong effect nên `useCallback` hoặc khai báo trong effect |
| Dep là object/array tạo mới mỗi render | memo hoá, hoặc phụ thuộc field nguyên thuỷ |
| Quên cleanup → leak, setState sau unmount | luôn `return () => …` |
| Fetch trong effect mà không abort | `AbortController` + kiểm tra `signal.aborted` |
| Dùng effect để tính derived state | tính khi render |

---

## 5. `useRef` — hộp nhớ không gây render

```ts
const ref = useRef<T>(initialValue)
ref.current          // đọc/ghi
```

| Khác `useState` | Hệ quả |
|-----------------|--------|
| Đổi `.current` **không** re-render | dùng cho timer, cờ, DOM node |
| Giữ nguyên giữa các render | giữ giá trị “mới nhất” cho callback/interval |
| Không dùng trong JSX để hiển thị | đổi ref sẽ không cập nhật UI |

### 5.1 Bốn cách project dùng `useRef` (10 chỗ, 8 file)

| Mẫu | Ví dụ | Mục đích |
|-----|-------|----------|
| DOM node | `messagesContainerRef`, `fileInputRef`, `editorRef` (Monaco) | scroll, mở hộp chọn file, lấy instance editor |
| Timer id | `debounceTimer`, `pollingRef` | cleanup chính xác |
| Cờ “đã chạy” | `loginStarted`, `sendingRef`, `hasResultRef`, `stopAfterSendRef` | chặn hành động lặp (đặc biệt dưới StrictMode) |
| Bản sao giá trị mới nhất | `onCompleteRef`, `timelineRef`, `followMessagesRef`, `activeIdsRef` | callback/effect đọc giá trị hiện tại mà không cần thêm dep |

#### Mẫu “latest ref” (rất đáng học)

```ts
const onCompleteRef = useRef(onRunComplete)
onCompleteRef.current = onRunComplete      // cập nhật mỗi render
// trong interval/SSE callback:
onCompleteRef.current?.()
```

Nếu đưa `onRunComplete` vào deps của effect, mỗi lần component cha tạo callback mới (không memo) là effect
bị huỷ và nối lại SSE — sai. Ghi vào ref cho phép effect chỉ phụ thuộc `runId`.

`timelineRef` trong `useRunEvents` làm nhiệm vụ tương tự: callback SSE đọc `timelineRef.current[id]?.lastSequence`
để nối lại đúng chỗ, mà effect không cần phụ thuộc `timelines`.

---

## 6. `useMemo` và `useCallback`

### 6.1 Bản chất

| Hook | Ghi nhớ | Dùng khi |
|------|---------|----------|
| `useMemo(fn, deps)` | **kết quả** của `fn` | tính toán đắt, hoặc cần identity ổn định cho deps |
| `useCallback(fn, deps)` | **chính hàm** | truyền callback xuống component con đã memo, hoặc làm dep của effect |

Cả hai **không** miễn phí: mỗi lần render vẫn so sánh deps. Lạm dụng làm code khó đọc mà không nhanh hơn.

### 6.2 Chỗ dùng thật trong project

| File | Hook | Vì sao cần |
|------|------|-----------|
| `useList.ts` | `useCallback` cho `reload`, `submitFilters`, `setFilter`, `submitFilterValue`, `resetFilters` | các hàm này nằm trong deps của effect fetch; không ổn định → fetch lặp vô hạn |
| `ClassesPage`, `StudentClassesPage`, `AssignmentSubmissionsPage` | `useMemo` cho `columns` | mảng cột của antd `Table` tạo lại mỗi render gây re-render bảng |
| `ListPage.tsx` | `useMemo` cho `sortedRows` | sort lại chỉ khi `rows`/`sorter` đổi |
| `PlanCard.tsx` | `useMemo` cho `stepExtractVars`, `editorVariables` | quét toàn bộ steps để dựng danh sách biến cho autocomplete |
| `useStepBuilder.ts` | `useMemo` cho `parsedConfig` | `JSON.parse` config mỗi render sẽ tốn và tạo object mới liên tục |
| `useSubmissionResult.ts` | `useCallback` cho `fetch` | `fetch` là dep của effect polling |

### 6.3 Quy tắc thực dụng

```
Tính toán nặng (>1ms) hoặc tạo object/array truyền xuống con   → useMemo
Hàm nằm trong deps của useEffect, hoặc prop callback cho con   → useCallback
Còn lại                                                        → viết hàm thường
```

⚠️ Không có `React.memo` trong project: component con vẫn re-render khi cha render. Vì vậy `useMemo` cho
`columns` chủ yếu giữ identity cho antd, không phải “chặn re-render con”.

---

## 7. `useLayoutEffect` — chạy trước khi trình duyệt vẽ

Chỉ dùng **một chỗ**: `AiChatSidebar` (dòng 80).

```ts
useLayoutEffect(() => {
  const container = messagesContainerRef.current
  if (open && container && followMessagesRef.current) container.scrollTop = container.scrollHeight
}, [open, activeConvId, messages, streamedDelta, pendingMessage, timelines])
```

| Vì sao không `useEffect` | Hệ quả nếu dùng `useEffect` |
|--------------------------|-------------------------------|
| `useEffect` chạy **sau** paint → thấy khung hình nhảy từ trên xuống đáy | `useLayoutEffect` chạy trước paint → không nháy |

`followMessagesRef` cho phép người dùng cuộn lên đọc reasoning: khi mở card, ref = `false` → auto-scroll dừng.

---

## 8. Custom hook — đóng gói logic có state

### 8.1 Định nghĩa

Hàm bắt đầu bằng `use`, gọi được hook khác. Không phải “component không có JSX” — nó là **đơn vị tái sử
dụng logic**, mỗi lần gọi có state riêng.

```ts
export function useSubmissionResult(submissionId: string): SubmissionResultState { … }
```

### 8.2 Vì sao project tách hook

| Lý do | Ví dụ |
|-------|-------|
| Trang chỉ còn JSX | `ClassesPage` (list) vs `useList` (fetch/filter/paging) |
| Chia sẻ giữa nhiều trang | `useTopicOptions` dùng ở list + detail |
| Test riêng logic | `runTimelineReducer.test.ts` |
| Che giấu phức tạp | `useRunEvents` 79 dòng thay cho ~300 dòng trong component |

### 8.3 Bản đồ hook của project

| Hook | File | Dòng | Trả về |
|------|------|------|--------|
| `useList` | `shared/hooks/useList.ts` | 226 | `rows, meta, loading, error, page, setPage, filters, setFilter, submitFilters, resetFilters, reload` |
| `useClassDetail` | `features/classes/useClassDetail.ts` | ~40 | class + loading/error/refetch |
| `useStudents` | `features/classes/useStudents.ts` | ~60 | page sinh viên + import |
| `useScoreComponents` | `features/classes/useScoreComponents.ts` | — | draft + save + validate |
| `useTranscript` | `features/classes/useTranscript.ts` | ~80 | bảng điểm + search + phân trang |
| `useAssignments` | `features/assignments/useAssignments.ts` | 87 | page + create/update/remove/publish |
| `useTestSteps` | `features/assignments/useTestSteps.ts` | 68 | steps + create/update/delete |
| `useTestPlans` | `features/assignments/useTestPlans.ts` | — | plans + CRUD |
| `useStepValidation` | `features/assignments/useStepValidation.ts` | — | lỗi validate (debounce 500 ms) |
| `useStepBuilder` | `features/assignments/useStepBuilder.ts` | — | config builder + `parsedConfig` |
| `useAssignmentStudents` | `features/assignments/useAssignmentStudents.ts` | 40 | react-query `StudentOption[]` |
| `useResults` | `features/assignments/useResults.ts` | ~20 | react-query kết quả bài tập |
| `useTopicOptions` | `features/assignments/useTopicOptions.ts` | ~75 | react-query topics |
| `useSubmissionResult` | `features/student/results/useSubmissionResult.ts` | 88 | kết quả + polling + `timedOut` |
| `useConversations` | `features/ai-chat/hooks/useConversations.ts` | 31 | query + 2 mutation |
| `useMessages` | `features/ai-chat/hooks/useMessages.ts` | 26 | query phân trang |
| `useSendMessage` | `features/ai-chat/hooks/useSendMessage.ts` | 29 | mutation + `isSending` |
| `useRunEvents` | `features/ai-chat/hooks/useRunEvents.ts` | 79 | `timelines, loadedRunIds, streamedDelta, activeRun, isStreaming` |
| `useAiExplanation` | `shared/hooks/useAiExplanation.ts` | 59 | query + generate + retry |

### 8.4 Hai kiểu hook trong project

| Kiểu | Cách viết | Ví dụ |
|------|-----------|-------|
| **Tự viết** (`useState` + `useEffect`) | kiểm soát hoàn toàn, phải tự lo abort/cache/loading | `useList`, `useAssignments`, `useTranscript`, `useSubmissionResult` |
| **Bọc react-query** | cache/loading/refetch do thư viện lo | `useAssignmentStudents`, `useResults`, `useAiExplanation`, `useConversations` |

Không có kiểu nào “đúng tuyệt đối”: danh sách có filter/paging phức tạp dùng `useList` để đồng bộ URL; dữ liệu---

## 9. Toàn bộ dependency (không chỉ React)

`package.json` có **16 dependency runtime** và **11 devDependency**. Dưới đây là từng gói: là gì, dùng ở đâu,
và những điểm phải biết khi sửa code.

### 9.1 Bảng tổng

| Gói | Version | Là gì | File dùng | Ghi chú nhanh |
|-----|---------|-------|-----------|----------------|
| `react` | 19.2.8 | thư viện UI | toàn bộ `src` | JSX automatic, `StrictMode` |
| `react-dom` | 19.2.8 | render ra DOM | `main.tsx` | `createRoot` |
| `react-router` | 8.4.0 | router | 25 file | package tên `react-router`, **không** phải `react-router-dom` |
| `antd` | 6.6.5 | component library | 65 file | API antd 6 (`title` thay `message`) |
| `@ant-design/icons` | 6.3.4 | icon | 35 file | `RobotOutlined`, `PlusOutlined`… |
| `@tanstack/react-query` | 5.104.1 | cache/server state | 14 file | xem §11 |
| `axios` | 1.20.0 | HTTP client | 9 file | `http.ts` + `isCancel` |
| `keycloak-js` | 26.2.4 | OIDC client | 1 file | `shared/auth/keycloak.ts` |
| `i18next` | 26.4.2 | i18n core | 4 file | type `TFunction`, `i18n.t` |
| `react-i18next` | 17.0.15 | binding React | 60 file | `useTranslation` |
| `react-markdown` | 10.1.0 | render Markdown | 1 file | `AssistantMessage` |
| `remark-gfm` | 4.0.1 | plugin GFM | 1 file | bảng, strikethrough, task list |
| `rehype-raw` | 7.0.0 | cho phép HTML thô | **0 file** | đã cài nhưng **không dùng** |
| `rehype-sanitize` | 6.0.0 | lọc HTML | **0 file** | đã cài nhưng **không dùng** |
| `@monaco-editor/react` | 4.7.0 | editor Monaco | 1 file | `SubmissionZipViewer` |
| `@fontsource/roboto` | 5.3.0 | font self-host | `main.tsx` | 3 weight: 400/500/700 |

### 9.2 Chi tiết từng gói

#### `react` + `react-dom` (19.2.8)

| Dùng gì | Ở đâu |
|---------|-------|
| `createRoot` | `main.tsx` |
| `StrictMode` | `main.tsx` (bọc `App`) |
| `useState`, `useEffect`, `useRef`, `useMemo`, `useCallback`, `useLayoutEffect` | 50/29/8/6/24/1 file |
| `React.FC<Props>` | component trong `features/ai-chat/components/*`, `shared/ui/*` |
| `ReactNode` | `Providers`, `ListPage` |

React 19: `ref` là prop bình thường (không cần `forwardRef`), JSX không cần `import React` nếu chỉ dùng JSX
(`jsx: react-jsx` trong `tsconfig.app.json`), nhưng project vẫn import `React` khi dùng `React.FC`/`ReactNode`.

#### `react-router` (8.4.0)

| API | Ở đâu |
|-----|-------|
| `createBrowserRouter`, `RouterProvider` | `app/router.tsx`, `app/App.tsx` |
| `Outlet` | `AppLayout` (render trang con) |
| `Navigate` | guard chuyển hướng (`RequireIdentity`, `RequireRole`) |
| `Link` | `LandingPage` |
| `useNavigate` | 18 file (điều hướng sau mutation/đóng modal) |
| `useParams` | 8 file (`classId`, `assignmentId`, `submissionId`) |
| `useSearchParams` | `AssignmentResultsPage`, `StudentAssignmentDetailPage` |
| `useLocation` | `AppLayout` (highlight menu), `StudentAssignmentDetailPage` |
| `MemoryRouter` | chỉ trong test (`RowActions.test.tsx`, …) |

#### `antd` (6.6.5) + `@ant-design/icons`

38 component antd được dùng: `Alert, App, Avatar, Badge, Button, Card, Col, Collapse, ConfigProvider, Descriptions,
Drawer, Dropdown, Empty, Flex, Form, Grid, Input, InputNumber, Layout, List, Menu, Modal, Popconfirm, Result, Row,
Segmented, Select, Skeleton, Space, Spin, Switch, Table, Tabs, Tag, Tooltip, Tree, Typography, Upload`. Riêng
`message` **không** import tĩnh — lấy qua `const { message } = App.useApp()` (7 component làm vậy).

| Nhóm | Component | Nơi dùng |
|------|-----------|----------|
| Layout | `Layout`, `Menu`, `Grid.useBreakpoint` | `AppLayout` |
| Bảng | `Table` | mọi trang danh sách, transcript, kết quả |
| Form | `Form`, `Input`, `Select`, `InputNumber`, `Switch`, `Row/Col` | `StepEditor`, modal tạo/sửa, drawer điểm |
| Phản hồi | `Alert`, `Result`, `Empty`, `Skeleton`, `Spin`, `message` | trạng thái lỗi/rỗng/đang tải |
| Lớp phủ | `Modal`, `Drawer`, `Popconfirm`, `Dropdown` | tạo/sửa, xem ZIP, xác nhận xoá |
| Hiển thị | `Tag`, `Typography`, `Descriptions`, `Card`, `List`, `Collapse`, `Tabs`, `Tooltip`, `Badge`, `Avatar`, `Tree` | khắp nơi |

`App.useApp()` lấy `message`/`modal` có context (không dùng static `message.*`). `ConfigProvider` duy nhất ở
`Providers` (xem [13](13-i18n-theme-va-tien-ich.md) §2).

⚠️ antd 6 đổi API: `Alert title=` (không `message=`), `Drawer/Modal destroyOnHidden`, `Space orientation="vertical"`.

#### `@tanstack/react-query` (5.104.1)

Xem §11. Tóm tắt: 27 `useQuery`, 7 `useMutation`, 6 `useQueryClient`, 3 `invalidateQueries`, 1 `setQueryData`.

#### `axios` (1.20.0)

| Dùng gì | Ở đâu |
|---------|-------|
| `axios.create` | `shared/api/http.ts` (baseURL `/api/v1`, timeout 180 s) |
| `AxiosError`, `InternalAxiosRequestConfig` | interceptor trong `http.ts` |
| `isCancel` | 9 file hook — phân biệt “bị abort” với lỗi thật |

`isCancel` là kiến thức bắt buộc: mọi effect fetch đều abort khi unmount, nếu không lọc `CanceledError` thì
UI sẽ hiện lỗi đỏ mỗi lần đổi trang.

#### `keycloak-js` (26.2.4)

Chỉ `shared/auth/keycloak.ts`. Dùng: khởi tạo instance, `init({ onLoad: 'check-sso', pkceMethod: 'S256' })`,
`login()`, `updateToken(30)`, `logout()`, đọc `tokenParsed` để tạo `identity`. Token **không** persist — xem
[03](03-xac-thuc-va-phan-quyen.md).

#### `i18next` + `react-i18next`

| Dùng gì | Ở đâu |
|---------|-------|
| `i18n.init`, `changeLanguage` | `locales/i18n.ts` |
| `useTranslation()` | 60 file — mọi component có chữ |
| `TFunction` (type) | `shared/api/errors.ts`, `features/auth/passwordRules.ts`, `StudentAssignmentDetailPage.tsx` |

`errors.ts` nhận `t: TFunction` để `getErrorMessage(err, t)` dịch lỗi mà **không** phụ thuộc React — nhờ vậy
hàm này test được và dùng được cả ngoài component.

#### `react-markdown` + `remark-gfm`

Chỉ `AssistantMessage.tsx`: render câu trả lời AI. Cấu hình:

```tsx
<ReactMarkdown remarkPlugins={[remarkGfm]} components={{ a: (props) => <a {...props} target="_blank" rel="noopener noreferrer" /> }}>
  {formatAssistantContent(content)}
</ReactMarkdown>
```

| Quyết định | Lý do |
|-----------|-------|
| Không bật `rehype-raw` | nội dung do LLM sinh → HTML thô là lỗ hổng XSS |
| `rel="noopener noreferrer"` | link do AI trả về, mở tab mới |
| Tiền xử lý `formatAssistantContent` | model hay trả HTML nhẹ (`<br>`, `<b>`) → chuẩn hoá sang Markdown trước khi render |

#### `rehype-raw` + `rehype-sanitize` — cài nhưng không dùng

Cả hai nằm trong `package.json` nhưng **không file nào import**. Chúng là phương án dự phòng nếu sau này
muốn render HTML từ AI: khi đó phải bật **cả hai** (`rehypeRaw` + `rehypeSanitize` với schema cho phép),
không bao giờ bật `rehypeRaw` một mình. Hiện tại `formatAssistantContent` chuyển HTML nhẹ sang Markdown nên
không cần. Nếu dọn dependency, có thể xoá hai gói này.

#### `@monaco-editor/react` (4.7.0)

Chỉ `SubmissionZipViewer.tsx`: xem nội dung file trong ZIP.

| Chi tiết | Giá trị |
|----------|---------|
| Import | `import { Editor } from '@monaco-editor/react'` |
| Type editor | `import { editor } from 'monaco-editor'` → `editor.IStandaloneCodeEditor` |
| Props chính | `language` (từ `mimeToLanguage`), `value`, `options={{ readOnly: true, automaticLayout: true }}` |
| Giới hạn | file > 2 MiB không preview (`MAX_PREVIEW_BYTES`) |

⚠️ `monaco-editor` **không** có trong `dependencies` — nó được npm cài như **peer** của
`@monaco-editor/react` (0.57.0 trong lockfile). Code vẫn import type từ đó, nghĩa là build phụ thuộc vào
việc npm tự cài peer. Nếu đổi package manager (pnpm strict) phải thêm `monaco-editor` tường minh.

#### `@fontsource/roboto` (5.3.0)

`main.tsx` import ba file CSS: `@fontsource/roboto/400.css`, `500.css`, `700.css`. Font nằm trong bundle
(self-host), không gọi Google Fonts — cần cho mạng nội bộ và tránh GDPR. `fontFamily` khai báo trong
`Providers` phải khớp `Roboto`.

### 9.3 DevDependencies

| Gói | Version | Vai trò | Cấu hình / dùng ở đâu |
|-----|---------|---------|------------------------|
| `typescript` | 6.0.3 | type check | `tsc -b` trong build; `tsconfig.app.json` có `verbatimModuleSyntax`, `erasableSyntaxOnly`, `noUnusedLocals` |
| `vite` | 8.2.1 | dev server + bundler | `vite.config.ts`: proxy `/api`, plugin preconnect Keycloak |
| `@vitejs/plugin-react` | 6.0.5 | Fast Refresh + JSX | plugin trong `vite.config.ts` |
| `vitest` | 5.0.5 | test runner | `npm test` = `vitest run`; 10 file test |
| `jsdom` | 29.1.1 | DOM cho test | bật bằng directive `// @vitest-environment jsdom` đầu mỗi file (không có config riêng) |
| `@testing-library/react` | 16.3.3 | render/query | `render`, `renderHook`, `fireEvent`, `waitFor`, `screen` |
| `@testing-library/jest-dom` | 7.0.1 | matcher DOM | `toBeInTheDocument()`… |
| `oxlint` | 1.78.0 | lint | `npm run lint` |
| `@types/node` | 24.13.3 | type Node | `vite.config.ts` (`process.cwd`, `URL`) |
| `@types/react` | 19.2.18 | type React | toàn bộ |
| `@types/react-dom` | 19.2.4 | type react-dom | `main.tsx` |

Test files: `ReasoningCard`, `runTimelineReducer`, `TranscriptTab`, `MySubmissionsPage`, `ai` endpoints,
`keycloak`, `useList`, `RowActions`, `selectSearch`, `StepDetailView`. Không có `vitest.config.ts`: mỗi file tự
khai báo môi trường; test thuần logic (reducer, selectSearch) chạy node, test component chạy jsdom.

### 9.4 Script

| Lệnh | Việc |
|------|------|
| `npm run dev` | Vite dev server (proxy `/api` → `VITE_API_PROXY_TARGET`) |
| `npm run build` | `i18n:check && tsc -b && vite build` → `dist/` |
| `npm run preview` | serve `dist/` |
| `npm run lint` | oxlint |
| `npm test` | vitest run |
| `npm run i18n:check` | so key vi/en (xem [13](13-i18n-theme-va-tien-ich.md) §1.6) |

### 9.5 Gói “không dùng” và gói “dùng rất ít”

| Gói | Tình trạng | Nên làm gì |
|-----|-----------|------------|
| `rehype-raw` | 0 import | xoá, hoặc chỉ bật kèm `rehype-sanitize` |
| `rehype-sanitize` | 0 import | giữ nếu định bật HTML; nếu không, xoá cùng `rehype-raw` |
| `monaco-editor` | không khai báo, chỉ là peer | thêm vào `dependencies` nếu đổi package manager |
| `@fontsource/roboto` | 1 import CSS | giữ — font hiển thị toàn app |---

## 10. Các hook React khác — dùng gì, không dùng gì

### 10.1 `useContext` — 0 lần dùng trực tiếp

Project **không** tự tạo context. Nhưng context vẫn chạy ngầm: `react-i18next`, `ConfigProvider`, `AntdApp`,
`QueryClientProvider` đều là context provider, và `useTranslation()` / `App.useApp()` / `useQueryClient()`
chính là các consumer được đóng gói sẵn.

Khi nào cần tự tạo context: chỉ khi một giá trị phải tới **nhiều tầng** component mà không muốn truyền prop
qua 3–4 lớp (prop drilling). Hiện tại auth dùng biến module + hook (`useIdentity`), theme dùng import tĩnh
`colors`, nên không cần.

### 10.2 `useReducer` — 0 lần dùng, nhưng có reducer

`features/ai-chat/hooks/runTimelineReducer.ts` (53 dòng) export `reduceRunTimeline(state, event)` — một hàm
**thuần** (không đụng React). Nó được dùng trong `useState` updater:

```ts
setTimelines(previous => {
  const next = { ...previous, [id]: reduceRunTimeline(previous[id] ?? emptyRunTimeline(), event) }
  timelineRef.current = next
  return next
})
```

| Cách này | `useReducer` chuẩn |
|----------|---------------------|
| Reducer test được độc lập (`runTimelineReducer.test.ts`) | cũng test được |
| Không có `dispatch`; mỗi event tự gọi `setTimelines` | `dispatch({type, payload})` |
| Cần cập nhật `timelineRef` song song | không cần |
| Hợp khi chỉ một loại event đi qua một chỗ | hợp khi nhiều action rải rác nhiều component |

Với 8 loại event SSE, `useReducer` cũng hợp lý; project chọn hàm thuần vì còn phải giữ `timelineRef` đồng bộ
cho việc nối lại stream.

### 10.3 `useTransition`, `useDeferredValue`, `useId`, `useSyncExternalStore`

**Không dùng.** Ứng dụng không có danh sách đủ lớn để cần render ưu tiên thấp; `useId` không cần vì antd tự
sinh id cho form; không có store ngoài React cần đồng bộ.

### 10.4 `React.lazy` / `Suspense` / ErrorBoundary

**Không dùng**: mọi route import tĩnh trong `router.tsx` → một bundle duy nhất. `useSuspense: false` ở i18n
cũng vì lý do này. Hệ quả: bundle lớn (Monaco nằm trong bundle chính dù chỉ dùng ở trang xem ZIP).

Nếu cải thiện: bọc `SubmissionZipViewer` bằng `React.lazy` + `Suspense` sẽ cắt được Monaco khỏi bundle đầu.

### 10.5 Tổng kết mức dùng hook

| Hook | Số file | Ghi chú |
|------|---------|---------|
| `useState` | 50 | state cục bộ khắp nơi |
| `useEffect` | 29 | fetch, timer, SSE, listener |
| `useCallback` | 24 | chủ yếu để ổn định deps của effect |
| `useRef` | 8 | DOM, timer, cờ, latest value |
| `useMemo` | 6 | columns, parse config, danh sách biến |
| `useLayoutEffect` | 1 | auto-scroll chat |
| `useContext` / `useReducer` / khác | 0 | xem trên |

---

## 11. TanStack Query — server state

### 11.1 Vấn đề nó giải quyết

Fetch bằng `useEffect` (kiểu `useAssignments`) phải tự làm: loading, error, abort, cache, chống gọi trùng,
refetch sau mutation, giữ dữ liệu khi quay lại trang. TanStack Query làm sẵn, đổi lại phải hiểu **cache key**.

| Khái niệm | Nghĩa |
|-----------|-------|
| `queryKey` | danh tính của dữ liệu trong cache (mảng) |
| `queryFn` | hàm fetch; nhận `{ signal }` để abort |
| `staleTime` | bao lâu dữ liệu được coi là “mới” (không refetch) |
| `gcTime` | bao lâu cache của query **không còn ai dùng** bị xoá |
| `enabled` | `false` → không chạy (dùng khi thiếu tham số) |
| `isLoading` / `isPending` | lần tải đầu, chưa có dữ liệu |
| `isFetching` | đang fetch (kể cả refetch nền) |
| `invalidateQueries` | đánh dấu cũ + refetch các query khớp prefix |
| `setQueryData` | ghi thẳng dữ liệu vào cache |

### 11.2 Cấu hình gốc

```ts
new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false, retry: 1 } } })
```

| Mặc định | Giá trị | Vì sao |
|----------|---------|--------|
| `refetchOnWindowFocus` | `false` | dữ liệu chấm bài đổi trong lúc xem, tự refetch làm bảng nhảy |
| `retry` | `1` | chịu lỗi mạng thoáng qua, không retry 4xx |
| `staleTime` | `0` (mặc định) | mỗi lần mount lại fetch; hook nào cần cache lâu tự khai báo |

### 11.3 `useQuery` — ví dụ đầy đủ

```ts
export function useAssignmentStudents(classId: string): UseQueryResult<StudentOption[]> {
  return useQuery({
    queryKey: ['class-students', classId],
    queryFn: () => listStudents(classId, 0, 1000).then((page) => page.result.map(toStudentOption)),
    enabled: !!classId,
    staleTime: 5 * 60 * 1000,
    gcTime: 10 * 60 * 1000,
  })
}
```

| Option | Ở đây | Tác dụng |
|--------|-------|----------|
| `queryKey` | `['class-students', classId]` | mỗi lớp một cache riêng |
| `queryFn` | gọi `listStudents(…, 1000)` | lấy cả sổ lớp, không phụ thuộc bài tập |
| `enabled` | `!!classId` | chưa có classId thì không gọi |
| `staleTime` 5 phút | sổ lớp ít đổi | mở dropdown nhiều lần không gọi lại |
| `gcTime` 10 phút | giữ cache sau khi đóng | quay lại vẫn còn |

### 11.4 Vòng đời một query

```
mount ──► chưa có cache ──► fetch (isLoading=true) ──► data (fresh trong staleTime)
                                                          │
                                             staleTime hết → “stale”
                                                          │
                              mount lại / refetch() / invalidate → fetch nền (isFetching)
                                                          │
                                    không component nào dùng nữa → hết gcTime → xoá cache
```

### 11.5 `queryKey` trong project (17 key)

| Key | File | Ghi chú |
|-----|------|---------|
| `['ai-conversations']` | `useConversations` | danh sách hội thoại (30 gần nhất) |
| `['ai-messages', conversationId]` | `useMessages` | tin nhắn theo hội thoại |
| `['ai-explanation', submissionId]` | `useAiExplanation` | **không** có `assignmentId` (xem [12](12-tro-ly-ai.md) §6.3) |
| `['class-students', classId]` | `useAssignmentStudents` | dropdown sinh viên |
| `['assignment', assignmentId, focusedSubmission]` | `AssignmentResultsPage` | chi tiết bài + bài nộp đang focus |
| `['assignment', resolvedAssignmentId]` | `SubmissionDetailCard` | chi tiết bài |
| `['assignment-plans', assignmentId]` | `SubmissionDetailCard` | plan của bài |
| `['assignment-topics', role, purpose, classId ?? null]` | `useTopicOptions` | topic cho bộ lọc |
| `['results', assignmentId, includeSteps]` | `useResults` | kết quả bài tập |
| `['student-assignment', assignmentId]` | `AssignmentTitle`, `MySubmissionsPage` | tiêu đề bài |
| `['student-assignment-plans', assignmentId]` | `SubmissionResultPage`, `SubmissionScopeCell` | plan (scope) |
| `['student-assignment-results', assignmentId]` | `SubmissionResultPage` | kết quả của tôi |

**Quy tắc đặt key** (đang áp dụng): mảng, phần tử đầu là **loại dữ liệu**, các phần tử sau là **tham số**.
Nhờ vậy `invalidateQueries({ queryKey: ['ai-messages', id] })` chỉ đụng đúng hội thoại, còn
`invalidateQueries({ queryKey: ['ai-messages'] })` (nếu cần) sẽ đụng **mọi** hội thoại — prefix matching.

### 11.6 `useMutation` — 7 chỗ

| Mutation | File | Sau khi xong |
|----------|------|--------------|
| tạo hội thoại | `useConversations` | `invalidateQueries(['ai-conversations'])` |
| đổi tên hội thoại | `useConversations` | như trên |
| gửi tin nhắn | `useSendMessage` | `invalidateQueries(['ai-messages', id])` |
| tạo giải thích AI | `useAiExplanation` | `setQueryData(['ai-explanation', sid], data)` |

Hai chiến lược cập nhật cache:

| Cách | Khi nào | Ví dụ |
|------|---------|-------|
| `invalidateQueries` | server có thể đã tính lại nhiều thứ → cần fetch lại | gửi tin nhắn xong, tải lại danh sách tin |
| `setQueryData` | mutation trả về **đúng** object của query → ghi thẳng, khỏi gọi mạng | POST giải thích trả về nội dung đầy đủ |

`mutateAsync` được dùng khi cần `await`/`try-catch` (hiện lỗi bằng `message.error`); `mutate` khi không cần.

### 11.7 `useQueryClient`

6 chỗ, luôn lấy **trong** component/hook (không import singleton). Dùng cho `invalidateQueries`, `setQueryData`,
`refetchQueries`.

### 11.8 Vì sao project có **hai** kiểu fetch

| Tiêu chí | `useState + useEffect` | `react-query` |
|----------|------------------------|----------------|
| Filter/paging đồng bộ URL | `useList` làm rất tốt | phải tự viết thêm |
| Cache chia sẻ nhiều trang | không có | sẵn |
| Refetch sau mutation | tự tăng `version` | `invalidateQueries` |
| Kiểm soát abort | tự làm | `signal` từ `queryFn` |
| Số dòng cho một danh sách | ~226 (`useList`) nhưng tái dùng | ít hơn cho query đơn lẻ |

Quy ước thực tế: **danh sách có bộ lọc/phân trang → `useList`**; **dữ liệu tra cứu, dùng ở nhiều nơi →
react-query**.

### 11.9 Cạm bẫy TanStack

| Cạm bẫy | Hậu quả | Cách tránh |
|---------|---------|-----------|
| Copy `data` vào `useState` | hai nguồn sự thật, cache đổi mà UI không đổi | dùng `query.data` trực tiếp |
| `queryKey` thiếu tham số | hai trang khác nhau dùng chung cache sai | đưa mọi tham số vào key |
| Quên `enabled` khi tham số rỗng | gọi API với `undefined` | `enabled: !!id` |
| `staleTime` quá dài cho dữ liệu chấm bài | thấy điểm cũ | chỉ đặt `staleTime` cho dữ liệu ít đổi |
| `invalidateQueries` key quá rộng | refetch hàng loạt | dùng key đầy đủ |
| Không dùng `signal` trong `queryFn` | request cũ vẫn chạy khi đổi tham số | nhận `{ signal }` và truyền xuống endpoint |---

## 12. Bảng tra: khái niệm → nơi áp dụng

| Khái niệm | File đọc trước | Dòng/đoạn đáng xem |
|-----------|----------------|--------------------|
| Component + props | `shared/ui/ErrorState.tsx` | toàn file (32 dòng) |
| `children` / layout | `shared/layout/AppLayout.tsx` | chỗ render `<Outlet />` |
| `useState` cơ bản | `features/ai-chat/components/ChatInput.tsx` | `const [text, setText]` + `sendingRef` |
| `useState` + lazy init từ URL | `shared/hooks/useList.ts` | khởi tạo `localFilters` bằng hàm |
| Derived state | `features/ai-chat/AiChatSidebar.tsx` | `pendingVisible` |
| Reset state bằng `key` | `features/assignments/EditAssignmentModal` | `key={editing.id}` (xem [07](07-feature-bai-tap.md)) |
| `useEffect` + abort | `features/assignments/useAssignments.ts` | dòng 42–61 |
| `useEffect` + debounce | `shared/hooks/useList.ts` | effect ghi URL, `debounceTimer` |
| `useEffect` + interval | `features/student/results/useSubmissionResult.ts` | dòng 53–81 |
| `useEffect` + SSE | `features/ai-chat/hooks/useRunEvents.ts` | dòng 43–70 |
| `useEffect` + guard StrictMode | `features/auth/LoginPage.tsx` | `loginStarted` |
| `useRef` DOM | `SubmissionZipViewer` | `editorRef` |
| `useRef` latest value | `useRunEvents` | `onCompleteRef`, `timelineRef` |
| `useRef` cờ chống lặp | `ChatInput` | `sendingRef` |
| `useMemo` columns | `features/classes/ClassesPage.tsx` | `columns` |
| `useMemo` parse nặng | `features/assignments/useStepBuilder.ts` | `parsedConfig` |
| `useCallback` cho effect | `useList` | `reload`, `submitFilters` |
| `useLayoutEffect` | `AiChatSidebar` | auto-scroll |
| Custom hook tự viết | `useAssignments` (87 dòng) | đọc cả file |
| Custom hook bọc query | `useAssignmentStudents` (40 dòng) | đọc cả file |
| Reducer thuần | `runTimelineReducer.ts` + test | 53 dòng |
| Query + mutation + cache | `shared/hooks/useAiExplanation.ts` | 59 dòng |
| Invalidate sau mutation | `useConversations` | 31 dòng |
| `enabled` + `staleTime` | `useAssignmentStudents` | 40 dòng |

---

## 13. Lộ trình đọc code cho người mới

```
1. shared/ui/ErrorState.tsx            (32)   component + props
2. ChatInput.tsx                       (84)   useState + useRef + controlled input
3. useAssignments.ts                   (87)   useEffect + abort + refetch
4. useList.ts                          (226)  nhiều state + debounce + URL + StrictMode
5. useSubmissionResult.ts              (88)   polling + cleanup + ref
6. useRunEvents.ts                     (79)   SSE + latest ref + derived state
7. useConversations.ts                 (31)   useQuery + useMutation + invalidate
8. useAiExplanation.ts                 (59)   query + mutation + setQueryData
9. AiChatSidebar.tsx                   (278)  ghép tất cả lại
```

Mỗi bước trả lời được 3 câu: state nào? effect nào? dữ liệu từ API nào? — là đã đọc được phần lớn codebase.

---

## 14. Cạm bẫy React tổng hợp

| Cạm bẫy | Dấu hiệu | Cách sửa |
|---------|----------|----------|
| Mutate state | UI không đổi dù đã `set` | spread/tạo mảng mới |
| Stale closure | handler/interval đọc giá trị cũ | updater function hoặc `useRef` |
| Thiếu cleanup | warning “setState on unmounted”, leak interval | `return () => cleanup` |
| Effect chạy vô hạn | fetch liên tục | dep là object/array mới mỗi render, hoặc hàm không `useCallback` |
| Fetch không abort | dữ liệu cũ ghi đè dữ liệu mới | `AbortController` + `signal.aborted` |
| `key={index}` cho danh sách đổi | state dính sai dòng, input nhảy | dùng id nghiệp vụ |
| Props → state một lần | props đổi, UI không đổi | `key` remount hoặc tính trực tiếp từ props |
| Copy query data vào state | hai nguồn sự thật | dùng `query.data` |
| `queryKey` thiếu tham số | cache lẫn giữa các trang | key đầy đủ |
| Lạm dụng `useMemo`/`useCallback` | code rối, không nhanh hơn | chỉ dùng khi có lý do (deps/identity) |
| Quên `StrictMode` double effect | login/upload chạy 2 lần ở dev | ref cờ hoặc cleanup idempotent |

---

## 15. Checklist khi thêm một màn hình mới

| Câu hỏi | Trả lời đúng thì… |
|---------|-------------------|
| Dữ liệu là danh sách có lọc/phân trang? | dùng `useList` + `ListPage` |
| Dữ liệu là tra cứu dùng nhiều nơi? | viết `useQuery` với key đầy đủ |
| Có mutation? | `useMutation` + `invalidateQueries`/`setQueryData` |
| Có timer/SSE? | `useEffect` + cleanup + `AbortController` |
| Có giá trị cần đọc trong callback? | `useRef` (latest value) |
| Có tính toán nặng khi render? | `useMemo` |
| Có state chỉ để reset khi đổi id? | dùng `key` thay vì effect |
| Chữ hiển thị | `t()` + thêm key vào **cả** `vi.json` và `en.json` |
| Màu sắc | `colors.*`, không hex |
| Ngày giờ | `formatDateTime` |




tra cứu nhỏ, chia sẻ nhiều nơi dùng react-query.

