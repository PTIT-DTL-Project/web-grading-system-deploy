# Demo files — tổng hợp đường dẫn

Danh mục các file dùng khi chuẩn bị demo: config chấm bài (JSON sẵn để tạo plan/step), bài nộp
mẫu (ZIP), và tài liệu tra cứu. Đường dẫn tính từ root repo
(`web-grading-system-deploy/`).

> Ghi chú nhanh: **không có file `.json` chứa config chấm bài** — tất cả config demo đều nằm
> trong file Markdown dạng block `json` để copy-paste. Thư mục `mock/` chỉ chứa ZIP bài nộp
> hoặc mã nguồn đã giải nén.

---

## 1. Config chấm bài (để tạo plan / step trên UI)

| Mục đích | File | Nội dung |
|---|---|---|
| **Demo chính** — bộ config sẵn để tạo plan + step | `docs/guide/book-service-test-data.md` | 2 plan: `CRUD Basic` (weight 10, 8 step), `Validation & Search` (weight 5, 9 step). Mỗi step 1 block `json` đúng schema `StepConfigValidator`, assertion chỉ dùng loại `AssertionEngine` chấm được (`status`, `contains`, `json_path`, `body_equals`, `body_structure`). Cuối file có thứ tự tạo (`sequenceOrder`/`stepOrder`). |
| **Đề khó** — đủ nhánh engine (CRUD, schema, FK, transaction, rollback) | `docs/design/grading-config/assignment-crud-hard-test-plan.md` | 3 câu = 3 plan (weight 30/35/35), 61 step. Có request body tạo assignment + plan + step. **Mục 9:** executor reset DB sau mỗi plan → phải nộp từng câu một (`planId` trên presigned URL), không nộp 1 ZIP chấm cả 3. |
| **Tra cứu format config** | `docs/design/grading-config-reference.md` | Bảng field từng loại step, 13 loại assertion, block `connection` cho DB step, ví dụ config phức tạp nhất. |

## 2. Bài nộp mẫu (ZIP để sinh viên nộp)

Thư mục: `mock/` — mọi file `*.zip` dưới đây nộp trực tiếp qua presigned URL.

### 2.1 Bộ book — dùng chung với `docs/guide/book-service-test-data.md`

| File | Mô tả |
|---|---|
| `mock/book-app.zip` | Mock app Java (Spring Boot) — bản gốc để test pipeline chấm. |
| `mock/book-app-mock.zip` | **44 MB** — bản đóng gói kèm dependencies, dùng khi sandbox không tải được Maven. |
| `mock/book-app-login-v1.zip` | Biến thể có thêm login (Python) — dùng cho demo xác thực. |
| `mock/book-crud-solution.zip` | Bài giải đạt gần hết — dùng làm "bài đúng" khi demo. |
| `mock/book-app-fail-half.zip` | Cố tình sai ~một nửa số bước — dùng để demo trường hợp fail một phần, thấy `SKIPPED`. |
| `mock/book-app-fail-full.zip` | Cố tình sai toàn bộ — dùng để demo điểm 0 và cascade skip. |

### 2.2 Bài giải các đề khác (Python, mỗi ZIP 1 app)

| File | Đề tương ứng |
|---|---|
| `mock/library-management-solution.zip` | Quản lý thư viện |
| `mock/order-management-solution.zip` | Quản lý đơn hàng |
| `mock/inventory-management-solution.zip` | Quản lý kho hàng |
| `mock/grades-management-solution.zip` | Hệ thống chấm điểm |
| `mock/hospital-management-solution.zip` | Hệ thống quản lý bệnh viện (nhiều câu) |
| `mock/hospital-integrated-solution.zip` | Bệnh viện — câu lịch hẹn tích hợp |
| `mock/asset-management-solution.zip` | Quản lý tài sản |
| `mock/student-management-solution.zip` | Đề xử lý lỗi |
| `mock/student-management-solution-full/student-management-solution-full.zip` | Câu 1: Tạo sinh viên mới (bản đầy đủ) — ZIP **phẳng** (5 file ở root: `README.md`, `app.py`, `Dockerfile`, `docker-compose.yml`, `requirements.txt`), đóng lại ngày 2026-12-12 có kèm `README.md` |
| `mock/class-student-fk-solution.zip` | Plan "Tạo lớp và liên kết sinh viên" (kiểm tra FK) |
| `mock/lecturer-class-student-auth-solution.zip` | Plan "Tạo liên kết Giảng viên → Lớp → Sinh viên" (có auth) |
| `mock/skipped-submission.zip` | Bài Java OOP Practice — sinh ra `SKIPPED` có kiểm soát, để demo cascade |

### 2.3 Mã nguồn đã giải nén (không phải file nộp)

Mỗi thư mục dưới `mock/` là bản giải nén tương ứng với 1 ZIP cùng tên:
`mock/book-app/`, `mock/book-app-fail-full/`, `mock/book-app-fail-half/`,
`mock/book-app-login-v1/`, `mock/book-crud-solution/`, `mock/class-student-fk-solution/`,
`mock/grades-management-solution/`, `mock/hospital-integrated-solution/`,
`mock/hospital-management-solution/`, `mock/inventory-management-solution/`,
`mock/lecturer-class-student-auth-solution/`, `mock/library-management-solution/`,
`mock/order-management-solution/`, `mock/skipped-submission/`,
`mock/student-management-solution/`, `mock/student-management-solution-full/`,
`mock/asset-management-solution/`. Mỗi thư mục có `README.md` ghi rõ gắn với đề nào.

## 3. Tài liệu luồng & API (khi demo cần giải thích)

| File | Dùng để |
|---|---|
| `docs/design/usecase-flows.md` | Luồng end-to-end từng use case (tạo đề → nộp → chấm → xem điểm), có request/response mẫu. |
| `docs/design/grading-full-flow.md` | Luồng chấm đầy đủ qua các service (submission → executor → result). |
| `docs/design/http-test-plan-config.md` | Schema config HTTP step + hành vi executor. |
| `docs/design/grading-assertion-engine-test-plan.md` | Bộ test cho assertion engine, kèm config mẫu từng assertion. |
| `docs/api/docs/result-service/result-controller.md` | API kết quả: giảng viên thấy gì, sinh viên thấy gì (bộ lọc `stripSensitiveStepDetails`). |
| `src-services/docs/api/postman/FULL_FLOW_TESTING_GUIDE.md` | Kịch bản Postman chạy full luồng thay cho UI. |
| `src-services/docs/api/postman/Web grading service - gateway.postman_collection.json` | Collection Postman gọi qua gateway (chính). |
| `src-services/docs/api/postman/Web grading service - verbose evidence.postman_collection.json` | Biến thể có assert evidence chi tiết (`assertionDetails`, `extractedVars`). |

## 4. Gợi ý kịch bản demo ngắn

1. Tạo assignment "Lab 01 Book Service" → tạo 2 plan + các step copy từ
   `docs/guide/book-service-test-data.md`.
2. Sinh viên nộp `mock/book-crud-solution.zip` → demo trường hợp đạt gần hết.
3. Nộp lại bằng `mock/book-app-fail-half.zip` → demo fail một phần + `SKIPPED` cascade.
4. Mở màn kết quả: dưới góc giảng viên thấy `assertionDetails` đầy đủ; đăng nhập sinh viên thấy
   bị lọc (không có bảng Kiểm tra/Kỳ vọng, không có `expectedValue`, `errorMessage` chứa đáp án).
5. Nếu demo multi-plan: dùng `docs/design/grading-config/assignment-crud-hard-test-plan.md` và
   nộp từng câu một theo mục 9.

Review: 2026-12-12 — danh mục file demo do người dùng yêu cầu.
