Đã đọc lại code (Keycloak realm, gateway filter, `ClassStudent`, `StudentClassService`, `ScoreService`, `Submission`, `Result`, `ManualScore`). Đây là mô hình danh tính thực tế của hệ thống.

## Ba tầng ID, đừng lẫn

**`accountId` (Keycloak `sub`, UUID)** là danh tính duy nhất của một con người. Các service **không có bảng user** — Keycloak là nơi lưu tài khoản (realm `ptit-wgs`, 3 role `ROLE_STUDENT`/`ROLE_LECTURER`/`ROLE_ADMIN`, tắt self-registration và trùng email). Trong code, cùng một giá trị UUID này xuất hiện dưới nhiều tên: `studentId`, `studentUserId`, `ownerId`, `lecturerId`, `created_by`.

**`studentCode` (MSSV, chuỗi)** là khoá *nghiệp vụ* trên danh sách lớp, do giảng viên nhập từ CSV (`B22DCCN002`). Nó **không phải** danh tính đăng nhập, và không có ràng buộc toàn cục — cùng một MSSV nằm ở nhiều lớp là bình thường.

**`id` của `BaseEntity`** chỉ là khoá chính từng dòng, không mang ý nghĩa danh tính.

## Nơi từng ID được lưu

| Bảng | Cột | Kiểu | Nguồn |
|---|---|---|---|
| `classes` | `owner_id` | UUID | sub của giảng viên tạo lớp |
| `assignments` | `owner_id` | UUID | sub của giảng viên |
| `class_students` | `student_code`, `student_name`, `email` | text | CSV giảng viên nhập |
| `class_students` | `student_user_id` | UUID, nullable | sub sinh viên, **gán trễ** qua email |
| `submissions` | `student_id` | UUID | `X-User-Id` của sinh viên nộp bài |
| `results` | `student_id` | UUID | sub sinh viên, do executor ghi |
| `student_scores`, `manual_scores` | `student_code` | text | giảng viên nhập điểm / điểm thành phần |

Nghĩa là hệ thống có **hai hệ quy chiếu song song**: hoạt động học tập (nộp bài, chấm) đi theo UUID tài khoản; còn sổ điểm do giảng viên quản lý đi theo MSSV. `class_students` chính là cầu nối giữa hai hệ đó.

## Cây quan hệ

```
Keycloak sub (UUID tài khoản)
├── classes.owner_id ─────────── giảng viên sở hữu lớp
├── assignments.owner_id ─────── giảng viên sở hữu bài tập
├── manual_scores.created_by ─── người nhập điểm
├── class_students.student_user_id ── (gán trễ qua email)
│        └── cùng dòng: student_code ──┬── student_scores.student_code
│                                      └── manual_scores.student_code
├── submissions.student_id ───── sinh viên nộp
└── results.student_id ──────── kết quả chấm bài nộp đó
```

## Luồng đi của danh tính

1. Sinh viên/giảng viên đăng nhập Keycloak, nhận JWT có `sub`, `email`, `realm_access.roles`.
2. Gateway xác thực JWT rồi đóng dấu `X-User-Id` (= `sub`), `X-User-Email`, `X-User-Roles` xuống service. Service **chỉ tin header này**, không bao giờ lấy ID từ body/query của client.
3. Giảng viên tạo lớp → `classes.owner_id = sub`. Tạo bài tập → `assignments.owner_id = sub`.
4. Giảng viên import CSV (`POST /api/v1/classes/{id}/students/import`) → mỗi dòng sinh ra một `class_students` với `student_code`, `student_name`, `email`, và **`student_user_id = NULL` có chủ đích**. Cột UUID trong CSV bị bỏ qua vì nó thường không phải `sub` thật.
5. Sinh viên mở trang lớp của mình → `StudentClassService` gọi `StudentIdentityService.linkStudent(sub, email)` → chạy `UPDATE class_students SET student_user_id = :sub WHERE lower(email) = lower(:email)`. Đây là **gán trễ, idempotent, tự chữa lành**: dòng nào lỡ mang UUID sai cũng bị ghi đè đúng. Từ đây sinh viên mới "nhìn thấy" lớp (`GET /api/v1/student/classes`).
6. Sinh viên nộp bài → `submissions.student_id = sub` (bắt buộc, thiếu thì 400 chứ không lặng lẽ sinh UUID ngẫu nhiên).
7. Executor chấm xong → gọi result-service ghi `results.student_id = sub`, đồng thời cập nhật trạng thái submission.
8. Giảng viên xem điểm: hai nguồn được ghép lại. Điểm thủ công tra theo `(class_id, student_code)`; điểm bài tập tra theo `student_user_id` sang result-service (`/weighted`, `/batch`). Khi giảng viên lọc bảng điểm theo MSSV, `AssignmentGradingService.studentIdFor(roster, studentCode)` dịch ngược `studentCode → student_user_id`.
9. Sinh viên xem điểm của mình: `getMyScores(classId, sub)` → tìm dòng roster có `student_user_id = sub` → lấy `studentCode` → dựng bảng điểm theo MSSV đó.

## Mấy chỗ dễ hiểu nhầm

`lecturerId` không phải tên cột — dưới DB nó là `owner_id`/`created_by`; chỉ ở tầng gọi nội bộ (ví dụ `ai-assistant-service` truyền `lecturerId` sang course-service) mới dùng tên đó, và giá trị vẫn là `sub`.

Trong `class_students`, field tên `studentUserId` chứ không phải `studentId`, đúng để phân biệt với `submissions.student_id` (cũng là UUID tài khoản) và với `student_code` (MSSV). Còn `StudentClassController` lại đặt tên biến header là `studentId` — cùng một giá trị `sub`.

Email là **mối nối duy nhất** giữa tài khoản và roster. CSV thiếu hoặc sai email thì dòng đó vĩnh viễn không được gán, sinh viên không thấy lớp, và điểm bài tập bị tính là 0 thật (không phải null). Hiện chưa có endpoint sửa email của một dòng roster, và re-import sẽ bỏ qua MSSV đã tồn tại — nên sửa sai phải làm ở DB.

Roster chưa gán tài khoản thì `computeExercise` trả `0` chứ không để trống, vì "chưa có tài khoản" đồng nghĩa "chưa nộp gì". Ngược lại, nếu lớp chưa có bài tập `GRADED` nào được publish thì thành phần bài tập là `null` (chưa xác định), tổng điểm để trống thay vì cho cả lớp 0.

Thuộc tính `student_code` trong Keycloak (B22DCCN000) chỉ để hiển thị; backend không đọc nó, nguồn sự thật cho điểm vẫn là `class_students.student_code`.

Nếu bạn muốn, mình có thể thêm đúng phần này thành một mục "Danh tính và ánh xạ người dùng" trong Chương 2 của báo cáo, kèm hình.
