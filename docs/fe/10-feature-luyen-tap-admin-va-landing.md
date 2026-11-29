# 10 — Luyện tập (giảng viên), quản trị người dùng và trang công khai

> Đọc kèm: [07-feature-bai-tap.md](07-feature-bai-tap.md) (`CreateAssignmentModal`, `EditAssignmentModal`,
> `TestPlanEditor`), [09-feature-sinh-vien.md](09-feature-sinh-vien.md) (phía sinh viên của practice).

Ba mảng nhỏ nhưng có những quyết định riêng:

| Mảng | File | Dòng |
|------|------|------|
| Practice cho giảng viên | `features/practice/PracticePage.tsx` | 392 |
| Quản trị người dùng | `features/admin/AdminUsersPage.tsx` | 168 |
| Trang công khai | `features/landing/LandingPage.tsx` | 119 |
| Trang phụ | `features/NotFoundPage.tsx` (21), `shared/auth/NoRolePage.tsx` (25) | 46 |

---

## 1. `PracticePage` — vì sao là **một** component cho hai màn hình

Route `/practice` (danh sách) và `/practice/:assignmentId` (chi tiết) cùng do `PracticePage` render.
Không tách 2 page vì:

- chi tiết cần `TestPlanEditor` + `EditAssignmentModal` — cả hai đều đã có trong cây của trang danh sách;
- tách ra sẽ phải nhân đôi state `editing`/`saving`/`pendingId` hoặc đẩy lên context.

```ts
if (assignmentId) { return <chi tiết/> }
return <danh sách/>
```

### 1.1 State

| State | Dùng cho |
|-------|----------|
| `refreshKey` | `refreshToken` của `ListPage` → refetch danh sách |
| `modalOpen`, `creating` | `CreateAssignmentModal` |
| `editing`, `saving` | `EditAssignmentModal` (dùng chung 2 nhánh) |
| `assignment`, `detailLoading`, `detailError`, `detailKey` | chi tiết bài luyện tập |
| `pendingId` | id đang xoá/công bố → disable nút của **đúng dòng đó** |

`pendingId` (Review 2026-11-11) chống double-click: chỉ dòng đang xử lý bị disable, các dòng khác vẫn
thao tác được (khác một cờ `loading` toàn bảng).

### 1.2 Effect tải chi tiết — key theo route, không theo kết quả

```ts
useEffect(() => {
  if (!assignmentId) { setAssignment(null); setDetailError(null); return }
  let cancelled = false
  setDetailLoading(true); setDetailError(null)
  getAssignment(assignmentId).then(...).catch(...).finally(...)
  return () => { cancelled = true }
}, [assignmentId, detailKey])
```

Hai điểm cố ý:

1. **Không** dùng `AbortController` mà dùng cờ `cancelled` — `getAssignment` không nhận `signal`; cờ đủ
   để chặn setState sau khi unmount/đổi id.
2. Nhánh render chi tiết được chọn bằng `if (assignmentId)` **trước** khi xét `assignment`. Nếu gate theo
   dữ liệu (`if (assignment) return detail`), mỗi lần bấm vào một bài sẽ thoáng thấy danh sách (và bắn
   thêm `GET /assignments?purpose=PRACTICE`) — Review 2026-10-27.

### 1.3 Danh sách

| Chi tiết | Giá trị |
|----------|---------|
| `fetcher` | `listAssignments({ purpose: 'PRACTICE', topic, page, size, ...(search ? {search} : {}) })` |
| `search` chỉ thêm khi có | tránh `search=` rỗng trong query string |
| topic options | `useTopicOptions({ role: 'LECTURER', purpose: 'PRACTICE' })` |
| `initialFilters` | `{ search: undefined, topic: undefined }` |
| `headerTitle` | `undefined` — tiêu đề do `Typography.Title` phía trên đảm nhiệm |
| `tableScrollX` | 940 |

Cột: Tên (260, link `/practice/{id}`) / Chủ đề (420, ellipsis 2 dòng) / Trạng thái (150) / Hành động (110).

`RowActions` 5 mục:

| Mục | `hidden` khi | Ghi chú |
|-----|--------------|---------|
| Kết quả | chưa công bố | `/practice/{id}/results` |
| Danh sách bài nộp | chưa công bố | `/practice/{id}/submissions` |
| Công bố | **đã** công bố | `publishAssignment` |
| Sửa | — | mở `EditAssignmentModal` |
| Xoá (danger, confirm) | chưa công bố | chỉ xoá bài đã công bố |

Quy ước “chưa công bố thì không xoá được” đến từ backend (bài nháp phải sửa, không xoá) — UI phản ánh
đúng ràng buộc đó thay vì để người dùng bấm rồi nhận lỗi.

### 1.4 Handler

| Hàm | Việc | Trả về |
|-----|------|--------|
| `handleCreate(values)` | `createAssignment({ ...values, purpose: 'PRACTICE' })`, success → `refetch()` | `void` (ném lại lỗi để modal giữ) |
| `handleDelete(id)` | `deleteAssignment` + `refetch()` | `boolean` thành công |
| `handleSaveEdit(req)` | `updateAssignment(editing.id, req)`; nếu đang ở chi tiết thì `reloadDetail()` | ném lỗi |
| `handlePublish(id)` | `publishAssignment` + `refetch()` + `reloadDetail()` | `void` |
| `handleDeleteInDetail(id)` | chỉ `navigate('/practice')` khi `handleDelete` trả `true` | `void` |

`handleCreate` nhận `values` không có `purpose`/`topic` bắt buộc từ modal (modal đã có `purpose="PRACTICE"`),
nhưng vẫn spread `purpose` để không phụ thuộc vào việc modal có gửi hay không.

### 1.5 Chi tiết

| Vùng | Chi tiết |
|------|----------|
| Wrapper | `maxWidth: 960, margin: '0 auto'` — đọc dễ hơn full width |
| Header | tiêu đề (`assignment?.title` hoặc “Chi tiết”), nút Quay lại, Sửa, và **hoặc** Xoá (`Popconfirm`) **hoặc** Công bố |
| Trạng thái | `detailLoading && !assignment` → Spin; `detailError` → Result + Thử lại; `!assignment` → 404 |
| Card | Chi tiết (chủ đề, trạng thái) / Mô tả / `TestPlanEditor` |

`purpose` **không** hiển thị trong card chi tiết: trang đã hard-scope `PRACTICE` (route + fetcher), hiện thêm
chỉ là nhiễu (Review 2026-11-11).

`editModal` được render ở **cả hai nhánh** vì nhánh chi tiết cũng mở được modal Sửa — trước đây nó chỉ
nằm trong nhánh danh sách nên bấm Sửa ở chi tiết không thấy gì.

---

## 2. `AdminUsersPage` (168 dòng)

### 2.1 Mục đích

Import hàng loạt tài khoản (sinh viên/giảng viên) từ CSV qua Keycloak Admin API (service
`user-service`), và hiển thị báo cáo từng dòng lỗi.

### 2.2 State

| State | Kiểu |
|-------|------|
| `uploading` | boolean |
| `error` | `unknown` |
| `summary` | `ImportSummary \| null` |

### 2.3 Kiểm tra phía client (fail fast, **không** thay server)

```ts
MAX_BYTES = 2 * 1024 * 1024   // 2 MB — mirror UserImportService.MAX_BYTES
MAX_ROWS  = 2000              // mirror UserImportService.MAX_ROWS
```

| Bước | Lỗi hiện |
|------|----------|
| đuôi file `.csv` | `students.importInvalidFile` |
| `file.size > 2 MB` | `admin.fileTooLarge` |
| số dòng dữ liệu > 2000 | `admin.tooManyRows` |

`isHeaderRow(line)`: cột đầu là `username`/`studentcode`/`code` → không tính là dữ liệu. Cùng quy ước
với `ClassService.parseCsv` để đếm dòng khớp server.

Comment trong code nhắc rõ: **giữ 2 phía đồng bộ** khi đổi giới hạn; server vẫn là nguồn sự thật.

### 2.4 Upload

```tsx
<Upload accept=".csv" showUploadList={false} customRequest={() => {}} maxCount={1}
        onChange={({ file }) => { if (file?.originFileObj) void handleImport(file.originFileObj) }} />
```

`customRequest={() => {}}` vô hiệu hoá upload mặc định của antd (nếu không, antd tự POST file lên
`action` mặc định và báo lỗi). File được lấy từ `originFileObj` và gửi bằng `importUsers(file)`.

### 2.5 Kết quả

`ImportSummary` gồm `created` (map role → số lượng), `skipped`, `failed[]` (`row`, `username`, `role`, `reason`).

| Hiển thị | Nội dung |
|----------|----------|
| Tổng | “SV đã tạo: N”, “GV đã tạo: N”, “Bỏ qua: N” |
| Bảng lỗi | 4 cột: dòng / username / role / lý do |

`reasonText(reason)`: map `reason` → i18n key qua `REASON_KEYS`; reason lạ hiện nguyên chuỗi (backend thêm
mã mới sẽ không làm trắng bảng). 9 mã hiện có:

`duplicate_username`, `duplicate_email`, `unknown_role`, `not_enough_columns`,
`blank_username_or_email`, `invalid_input`, `weak_password`, `provider_error`, `role_not_assigned`.

### 2.6 Chi tiết TypeScript

```ts
const hasError = Boolean(error)   // `{error && ...}` không typecheck với unknown
```

`ErrorState` nhận `message={toMessage(error) as string}` và `onRetry={() => setError(null)}` — “thử lại” ở
đây là xoá lỗi để hiện lại form, **không** tự gửi lại file (file đã mất khi `Upload` reset).

### 2.7 `use client`

Dòng `"use client"` ở đầu file là di sản từ mẫu Next.js, không có tác dụng trong Vite. Vô hại nhưng đừng
nhân bản.

---

## 3. `LandingPage` (119 dòng) — trang công khai duy nhất

Route `/` nằm **ngoài** `RequireIdentity`, nên đây là trang duy nhất người chưa đăng nhập xem được
(cùng `/login`). Component tự phân nhánh theo `getIdentity()`:

| Trạng thái | Nội dung |
|------------|----------|
| Chưa đăng nhập | Hero `landing.hero` + nút Đăng nhập (`redirectToKeycloakLogin()`) + 4 feature card |
| Đã đăng nhập | “Xin chào {tên}” + vai trò (`auth.lecturer`/`auth.admin`/`auth.student`) + nút vào hệ thống + Đăng xuất + 4 card |

`handleEnterClasses()`: `STUDENT → /student/classes`, `ADMIN → /admin/users`, còn lại → `/classes`.

| Chi tiết | Lý do |
|----------|-------|
| Tên hiển thị | `lastName + ' ' + firstName`, fallback `email`, cuối cùng `userId` |
| Đăng nhập | `void redirectToKeycloakLogin().catch(console.error)` — lỗi redirect không làm treo trang |
| Đăng xuất | `logout()` rồi `navigate('/login', { replace: true })` |
| Icon | 4 card: `BookOutlined`, `TeamOutlined`, `CheckCircleOutlined`, `FileTextOutlined` |

Các `useCallback` ở đây chỉ để giữ identity ổn định cho effect của React Compiler/ESLint; chi phí không
đáng kể.

---

## 4. Hai trang phụ

### 4.1 `NotFoundPage` (21 dòng)

`Result status="404"` + `errors.pageNotFound` + `errors.pageNotFoundDesc` + nút về `/` (`errors.goHome`).
Là route `*` **bên trong** layout → người dùng vẫn thấy sidebar.

### 4.2 `NoRolePage` (25 dòng)

Route `/no-role`, dùng khi token hợp lệ nhưng không có role trong allow-list. Nội dung: `auth.noRole` +
nút Đăng xuất.

```ts
logout()                      // KHÔNG clearSession()/clearIdentity() trước
navigate('/login', { replace: true })
```

Xem [03-xac-thuc-va-phan-quyen.md](03-xac-thuc-va-phan-quyen.md) §7: `logout()` cần `idToken` còn trong
bộ nhớ để gửi `id_token_hint`; xoá trước sẽ làm logout im lặng không đăng xuất khỏi Keycloak.

---

## 5. So sánh 3 kiểu “practice”

| | Giảng viên `/practice` | Sinh viên `/student/practice` | Trong lớp `/student/classes/:id` tab Bài tập |
|---|---|---|---|
| `purpose` | `PRACTICE` | `PRACTICE` | `undefined` (có `classId`) |
| Tạo/sửa/xoá | có | không | không |
| Test plan | có (`TestPlanEditor`) | chỉ xem | chỉ xem |
| Nộp bài | không | có | có (disable nếu lớp lưu trữ) |

---

## 6. API dùng trong file này

| Hàm | Endpoint |
|-----|----------|
| `listAssignments` | `GET /api/v1/assignments?purpose=PRACTICE&…` |
| `getAssignment` | `GET /api/v1/assignments/{id}` |
| `createAssignment` | `POST /api/v1/assignments` |
| `updateAssignment` | `PUT /api/v1/assignments/{id}` |
| `deleteAssignment` | `DELETE /api/v1/assignments/{id}` |
| `publishAssignment` | `POST /api/v1/assignments/{id}/publish` |
| `importUsers` | `POST /api/v1/admin/users/import` (multipart) |
| `redirectToKeycloakLogin` | chuyển hướng Authorization Code + PKCE |

---

## 7. Cạm bẫy

| Cạm bẫy | Chi tiết |
|---------|----------|
| Gate chi tiết theo `assignment` thay vì `assignmentId` | nháy danh sách + request thừa mỗi lần mở |
| `pendingId` thay bằng `loading` toàn cục | mất khả năng thao tác song song nhiều dòng |
| `Upload` không `customRequest` | antd tự POST và báo lỗi mạng khó hiểu |
| Quên `key={editing.id}` ở `EditAssignmentModal` | form giữ dữ liệu bài trước khi mở bài khác |
| Xoá ở chi tiết rồi `navigate` ngay | điều hướng dù xoá thất bại; phải chờ `handleDelete` trả `true` |
| Đổi `MAX_BYTES`/`MAX_ROWS` một phía | client chặn nhầm hoặc để server trả 413 |
| Thêm role mới | cập nhật `menuForRole` ở `AppLayout`, `RequireRole`, `LandingPage.handleEnterClasses` |
