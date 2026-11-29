# 14 — Các luồng end-to-end

> Chương này nối các mảnh của 13 chương trước thành **luồng sử dụng thật**. Mỗi bước ghi rõ: ai làm, màn
> hình nào, gọi API gì, dữ liệu vào/ra, và hỏng thì hiện gì.

| Luồng | Vai trò | Chương chi tiết |
|-------|---------|------------------|
| 1. Đăng nhập và vào hệ thống | mọi người | [03](03-xac-thuc-va-phan-quyen.md) |
| 2. Chuẩn bị lớp học | giảng viên | [06](06-feature-lop-hoc.md) |
| 3. Soạn bài tập và test plan | giảng viên | [07](07-feature-bai-tap.md), [08](08-step-editor-va-cau-hinh-buoc.md) |
| 4. Sinh viên nộp bài | sinh viên | [09](09-feature-sinh-vien.md), [11](11-xem-zip-submission.md) |
| 5. Chấm và xem kết quả | cả hai | [07](07-feature-bai-tap.md), [09](09-feature-sinh-vien.md) |
| 6. Nhập điểm và bảng điểm | giảng viên | [06](06-feature-lop-hoc.md) |
| 7. Bài luyện tập | cả hai | [10](10-feature-luyen-tap-admin-va-landing.md) |
| 8. Giải thích bằng AI | cả hai | [12](12-tro-ly-ai.md) |
| 9. Import tài khoản | admin | [10](10-feature-luyen-tap-admin-va-landing.md) |

---

## 1. Đăng nhập và vào hệ thống

```
mở /  ──► LandingPage (công khai)
   │  chưa đăng nhập: [Đăng nhập] → redirectToKeycloakLogin() (PKCE S256)
   ▼
Keycloak /realms/<realm>/protocol/openid-connect/auth?code_challenge=…
   │  đăng nhập xong → /auth/callback?code=…&state=…
   ▼
LoginPage chờ AuthGate.initAuth(): exchange code → token (giữ trong bộ nhớ)
   │  sessionFromTokens(): strip ROLE_, allow-list → identity {userId, role, name}
   ▼
RequireIdentity ─► có role? ── có ──► AppLayout + route theo menu
                      └─ không ─► /no-role (đăng xuất)
```

| Bước | Màn hình / hàm | API |
|------|----------------|-----|
| 1 | `LandingPage` (`features/landing/LandingPage.tsx`) | không |
| 2 | `redirectToKeycloakLogin()` (`shared/auth/keycloak.ts`) | Keycloak authorize |
| 3 | `initAuth()` | token endpoint (PKCE) |
| 4 | `sessionFromTokens()` | không (đọc claim) |
| 5 | `RequireIdentity` / `RequireRole` (`shared/auth/`) | không |

**Bất biến**: token chỉ nằm trong bộ nhớ (không `localStorage`); F5 → `check-sso` im lặng; refresh chết hẳn
(không refresh được) → `signOut()`; refresh lỗi mạng → **giữ** phiên (`refresh_unreachable`).

**Hỏng**: Keycloak không tới được sau 20 s watchdog → màn hình lỗi + nút thử lại; token thiếu role →
`/no-role`. Chi tiết ở [03](03-xac-thuc-va-phan-quyen.md).

---

## 2. Giảng viên chuẩn bị lớp

```
/classes ──► [Tạo lớp] CreateClassModal ──► POST /api/v1/classes
   │                                        (status mặc định ACTIVE)
   ▼
/classes/:id ──┬─ tab Bài tập   (AssignmentsTab)
               ├─ tab Sinh viên (StudentsTab) ──► POST /classes/{id}/students/import (CSV)
               ├─ tab Thành phần điểm (ScoreComponentsTab) ──► PUT /classes/{id}/score-components
               └─ tab Bảng điểm (TranscriptTab) ──► GET /classes/{id}/transcript
```

| Bước | Việc | Điều kiện hợp lệ |
|------|------|-------------------|
| 2.1 | tạo lớp (tên, môn, học kỳ) | tên không rỗng |
| 2.2 | import sinh viên | CSV đúng cột `studentCode, fullName, email` |
| 2.3 | cấu hình thành phần điểm | `FINAL_EXAM` bắt buộc; weight ≥ 0.4; tổng = 1 (±0.001); mỗi weight ∈ [0.001, 1] |
| 2.4 | lưu điểm | mọi thành phần không phải `EXERCISE`; `EXERCISE` do hệ thống tự tính |
| 2.5 | lưu trữ lớp | `PUT /classes/{id}/archive` → không nộp bài mới được |

Thứ tự validate ở `validateDraft` rất quan trọng — sai thứ tự sẽ báo lỗi khó hiểu (xem
[06](06-feature-lop-hoc.md) §5).

---

## 3. Soạn bài tập + test plan

```
AssignmentsTab [Tạo bài tập] ──► CreateAssignmentModal ──► POST /assignments {classId, title, …}
   ▼
GET /assignments/{id}/plans ──► TestPlanEditor
   │  [Thêm kế hoạch] ──► POST /assignments/{id}/plans {name, sequenceOrder = max+1 ?? 0}
   ▼
PlanCard [Thêm bước] ──► StepEditor (guided | advanced)
   │  POST /assignments/{id}/plans/{planId}/steps {stepOrder = max+1 ?? 0, …}
   ▼
[Công bố] ──► POST /assignments/{id}/publish  (chỉ khi có ≥ 1 plan + ≥ 1 step)
```

| Bước | State/UI | Ghi chú |
|------|----------|---------|
| 3.1 | `CreateAssignmentModal` | `purpose=GRADED`, `classId` từ route |
| 3.2 | `TestPlanEditor` | chưa có weight ở modal tạo plan |
| 3.3 | `PlanCard` | chỉ fetch steps khi mở rộng hoặc mở editor (`expanded \|\| stepEditorOpen`) |
| 3.4 | `StepEditor` | `config` gửi lên là **chuỗi JSON** |
| 3.5 | nút Công bố | `hidden` khi đã công bố |

**Bất biến**: không có UI đổi `stepOrder` — thứ tự = thứ tự tạo; bước mới luôn `max + 1`. Biến extracted
chỉ tham chiếu được bước **trước** nó (xem [08](08-step-editor-va-cau-hinh-buoc.md) §4).

---

## 4. Sinh viên nộp bài

```
/student/classes/:id ──► tab Bài tập ──► [Nộp] (disable nếu lớp ARCHIVED)
/student/assignments/:id ──► SubmitAssignmentModal
   1. chọn file .zip + (tuỳ chọn) plan
   2. POST /submissions/presigned-url?assignmentId=&zipFileName=[&planId=]
        → { submissionId, uploadUrl, objectName, expiresInMinutes }
   3. PUT <uploadUrl>  (fetch, Content-Type: application/zip, KHÔNG Authorization)
   4. đóng modal, điều hướng /student/submissions/{id}/results
```

| Tình huống | Hành vi |
|------------|---------|
| chọn plan cụ thể | `planId` có giá trị; kết quả scope `PLAN` |
| không chọn plan | bỏ `planId`; kết quả scope `FULL` |
| upload lỗi | modal ở bước 2, `Alert` lỗi, thử lại được |
| nộp lại | backend đánh dấu `latest`; trang kết quả chỉ hiện bản mới nhất |
| ZIP lỗi | submission `FAILED`, trang kết quả hiện lỗi chấm |

Điểm quan trọng: file đi **thẳng** lên storage, không qua gateway. Nếu mạng chặn domain storage, bước 3
fail trong khi bước 2 thành công — submission đã tạo nhưng chưa có file (trạng thái `PENDING` rồi `FAILED`).

---

## 5. Chấm bài và xem kết quả

```
executor (backend) nhận submission PENDING → chạy từng step → ghi kết quả
   ▼
SubmissionResultPage: poll GET /api/v1/results/{submissionId} mỗi 3 s (tối đa 10 phút)
   │   PENDING/GRADING → spinner + “đang chấm”
   │   DONE            → điểm bài nộp + điểm bài tập + từng bước + evidence
   └─ FAILED          → Alert lỗi + nút xem ZIP
   ▼
[Tạo giải thích AI] ──► POST /ai/submissions/{id}/explain   (xem luồng 8)
```

| Màn hình | Dữ liệu |
|----------|---------|
| `SubmissionResultPage` (sinh viên) | `getResultsBySubmission` + `AiExplanationCard` |
| `AssignmentResultsPage` (giảng viên) | `GET /assignments/{id}/results` (phân trang), mở `SubmissionDetailCard` |
| `AssignmentSubmissionsPage` (giảng viên) | `GET /assignments/{id}/submissions` + nút xem ZIP |

**Hai loại điểm** dễ nhầm:

| Điểm | Ý nghĩa |
|------|---------|
| `submissionScore` | điểm của **lần nộp** này (theo các step của plan đã chọn) |
| `assignmentScore` | điểm **cao nhất** của sinh viên trong bài tập (dùng để tính điểm quá trình) |

Khi chưa có kết quả, `AiExplanationCard` nhận `enabled=false` (POST sẽ 404 vì chưa có grading row).

---

## 6. Nhập điểm và bảng điểm

```
TranscriptTab (GET /classes/{id}/transcript)
   │  chọn 1 dòng ──► StudentScoreDrawer
   │       GET  /classes/{id}/students/{code}/scores   → scoreMap
   │       PUT  /classes/{id}/students/{code}/scores   (chỉ thành phần đã nhập, KHÔNG có EXERCISE)
   ▼
refetch transcript → điểm tổng cập nhật
```

| Quy tắc | Chi tiết |
|---------|----------|
| `EXERCISE` | tự động từ bài tập đã chấm; gửi lên `PUT` sẽ bị 400 |
| thành phần thiếu | `Alert` cảnh báo + ô trống, không coi là 0 |
| làm tròn | hiển thị 1 chữ số thập phân; tính toán bằng số thực |
| học kỳ | lọc bằng ô tìm kiếm dạng builder `name:x;semester:y` |

---

## 7. Bài luyện tập (practice)

```
GV: /practice ──► [Tạo] ──► POST /assignments {purpose: PRACTICE, ownerId}
                ──► soạn plan/step như bài tập
                ──► [Công bố] ──► POST /assignments/{id}/publish

SV: /student/practice ──► GET /student/assignments?purpose=PRACTICE
    ──► /student/practice/:id ──► nộp như bài tập (không có lớp)
```

| Khác biệt so với bài tập | Practice |
|--------------------------|----------|
| `classId` | không có |
| hiển thị cho sinh viên | chỉ khi `published` |
| ảnh hưởng điểm quá trình | không |
| xoá | chỉ bài **chưa** công bố |

---

## 8. Giải thích bằng AI

```
trang kết quả có grading rows
   ▼
AiExplanationCard (enabled=true)
   │ GET  /ai/submissions/{id}/explain                    (sinh viên)
   │ GET  /ai/assignments/{aid}/submissions/{id}/explain  (giảng viên)
   │   200 → hiện nội dung (có thể fromCache)
   │   404 → null → hiện nút “Tạo giải thích AI”
   ▼
[Tạo giải thích AI] ──► POST cùng URL ──► ~5–6 s ──► setQueryData → render ngay
```

| Quy tắc | Lý do |
|---------|-------|
| Không tự generate khi mount | mỗi lần gọi là một lượt LLM tốn tiền/thời gian |
| `enabled=false` khi chưa có kết quả | POST 404 vô nghĩa |
| 404 của GET → `null` | “chưa tạo” không phải lỗi |
| `queryKey` không chứa `assignmentId` | một submission một giải thích, dùng chung cache |

---

## 9. Admin import tài khoản

```
/admin/users ──► [Import tài khoản] (Upload .csv)
   │ client check: đuôi .csv, ≤ 2 MB, ≤ 2000 dòng dữ liệu (bỏ header)
   ▼
POST /api/v1/admin/users/import (multipart)
   ▼
{ created: {STUDENT: n, LECTURER: m}, skipped, failed: [{row, username, role, reason}] }
   ▼
bảng tổng + bảng dòng lỗi (reason → i18n, lạ → nguyên chuỗi)
```

| Mã lỗi backend | Nghĩa |
|----------------|-------|
| `duplicate_username`, `duplicate_email` | đã tồn tại |
| `unknown_role` | role không thuộc STUDENT/LECTURER |
| `not_enough_columns`, `blank_username_or_email`, `invalid_input` | dòng sai định dạng |
| `weak_password` | chính sách mật khẩu Keycloak từ chối |
| `provider_error` | Keycloak lỗi |
| `role_not_assigned` | tạo được nhưng chưa gán role |

---

## 10. Ma trận quyền

| Chức năng | ADMIN | LECTURER | STUDENT |
|-----------|-------|----------|---------|
| `/classes`, `/classes/:id` | — | ✓ | — |
| `/assignments/*`, `/practice` | — | ✓ | — |
| `/student/*` | — | — | ✓ |
| `/admin/users` | ✓ | — | — |
| `/` (landing) | ✓ | ✓ | ✓ |
| `/no-role` | ✓ | ✓ | ✓ |

Admin **không** xem được lớp/bài tập: không có route, và `RequireRole` chặn ở tầng router (không chỉ ẩn
menu).

---

## 11. Điểm chung của mọi luồng

| Nguyên tắc | Nơi cài đặt |
|-----------|-------------|
| Loading / error / empty phải có đủ ba trạng thái | `ListPage`, `ErrorState`, `Empty` |
| Lỗi API hiển thị qua `getErrorMessage` | [04](04-tang-api.md) §6 |
| Không gọi API trực tiếp trong JSX | chỉ trong hook/page |
| Filter nằm trên URL | `useList` (`history.replaceState`) |
| Không dùng `message` tĩnh | `App.useApp()` |
| Ngày giờ qua `formatDateTime` | [13](13-i18n-theme-va-tien-ich.md) §3 |
| Đổi role/menu → sửa `menuForRole` + `RequireRole` + `LandingPage.handleEnterClasses` | [02](02-khoi-dong-ung-dung.md) |
---

## 12. State thuộc về ai

| State | Nơi giữ | Vòng đời |
|-------|---------|----------|
| token, `identity` | `shared/auth` (biến module, không persist) | đến khi reload/đăng xuất |
| filter danh sách | URL (`?search=&status=&page=`) | reload vẫn còn, share link được |
| dữ liệu server | react-query cache (theo `queryKey`) | `staleTime` mặc định 0, giữ khi điều hướng qua lại |
| trang hiện tại | `useList` state, đồng bộ từ `?page=` | đổi filter → reset về 0 |
| form đang sửa | state cục bộ của modal (`useState`) | đóng modal → mất |
| bước đang mở trong plan | `PlanCard` (`expanded`) | remount trang → đóng |
| tin nhắn AI đang stream | `useRunEvents` + reducer | đóng sidebar → cleanup, mất phần chưa persist |
| submission đang chấm | `SubmissionDetailCard` poll | rời trang → cleanup interval |

Hệ quả: **không** cần global store (không có Redux/Zustand). Muốn dữ liệu sống qua điều hướng → đặt vào
`queryKey` của react-query; muốn sống qua reload → đặt vào URL.

---

## 13. Checklist debug

| Triệu chứng | Kiểm tra đầu tiên |
|-------------|-------------------|
| Trắng trang, không lỗi console | `AuthGate` có đang chờ `initAuth()`? (`20s` watchdog) |
| 401 dồn dập | refresh token chết → `signOut`; xem `REFRESH_DEAD` trong [03](03-xac-thuc-va-phan-quyen.md) |
| 403 trên một API | role trong token, `RequireRole`, và quyền sở hữu resource phía backend |
| Danh sách trống dù có dữ liệu | `meta.page` 0-based vs `current` 1-based; filter trên URL còn sót |
| Đổi filter mà bảng không nhảy trang 1 | `useList` phải reset `page` khi `submittedFilters` đổi |
| Nút “Nộp bài” mờ | lớp `ARCHIVED`, hoặc assignment chưa `published` |
| Upload xong nhưng kẹt “đang chấm” | presigned PUT thất bại (domain storage/CORS), hoặc executor chưa nhận |
| Không thấy nút “Tạo giải thích AI” | chưa có kết quả chấm → `enabled=false` |
| Chat AI không stream | SSE 401 (token hết hạn), proxy chặn stream, hoặc `runId` đã terminal |
| Ngày giờ lệch 7 tiếng | quên `formatDateTime` (ghim `Asia/Ho_Chi_Minh`) |
| Chữ hiện `step.foo.bar` | thiếu key trong **cả** `vi.json` và `en.json`; chạy `npm run i18n:check` |

Lệnh nhanh:

```bash
npm run i18n:check   # lệch key giữa vi/en
npm run lint         # oxlint
npm test             # vitest (RowActions, StepDetailView, …)
npx tsc -b           # type error (build đã bao gồm)
```

