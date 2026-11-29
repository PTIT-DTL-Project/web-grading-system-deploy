# Frontend (React SPA) — bộ tài liệu chi tiết

> Mục đích: giải thích **toàn bộ** phần frontend của Web Grading System ở mức đọc-hiểu-được-luồng:
> ứng dụng khởi động thế nào, một request đi qua những lớp nào, mỗi trang gồm
> những component gì, mỗi component có prop/state/handler gì, gọi endpoint nào,
> và các quyết định thiết kế (kèm lý do) nằm ở đâu trong code.
>
> Tài liệu được viết từ **mã nguồn thực tế** trong
> `frontend-src/web-grading-system-fe/src/`, không phải từ tài liệu thiết kế.
> Mọi tên file, tên hàm, tên endpoint đều giữ nguyên như trong code.
>
> Tài liệu liên quan: [`../design/phase-4-student-facing.md`](../design/phase-4-student-facing.md)
> (kế hoạch gốc của phía sinh viên), [`../design/grading-full-flow.md`](../design/grading-full-flow.md)
> (luồng chấm bài phía backend), [`../keycloak/clients.md`](../keycloak/clients.md) (client Keycloak).

---

## Mục lục

| # | File | Trả lời câu hỏi |
|---|------|-----------------|
| 1 | [01-kien-truc-va-cau-truc-thu-muc.md](01-kien-truc-va-cau-truc-thu-muc.md) | Ứng dụng dùng công nghệ gì, chia tầng ra sao, thư mục nào chứa gì, thêm một feature mới thì đặt file ở đâu? |
| 2 | [02-khoi-dong-ung-dung.md](02-khoi-dong-ung-dung.md) | Từ `index.html` tới trang đầu tiên: `main.tsx` → `App` → `Providers` → `AuthGate` → router → layout. Bảng route đầy đủ và guard của từng route. |
| 3 | [03-xac-thuc-va-phan-quyen.md](03-xac-thuc-va-phan-quyen.md) | Keycloak-js được cấu hình thế nào, session nằm ở đâu, refresh token chạy ra sao, 401 xử lý thế nào, role nào vào được trang nào? |
| 4 | [04-tang-api.md](04-tang-api.md) | `http.ts` bọc axios làm gì, envelope `{status,message,data,error}` được bóc ở đâu, `ApiError` và `getErrorMessage` map lỗi thế nào, từng module endpoint gọi path nào? |
| 5 | [05-mau-man-hinh-danh-sach.md](05-mau-man-hinh-danh-sach.md) | Vì sao mọi trang danh sách nhìn giống nhau: `useList` + `ListPage` + `FilterBar` + `RowActions` + `standardPagination`. URL filter, debounce, phân trang 0-based. |
| 6 | [06-feature-lop-hoc.md](06-feature-lop-hoc.md) | Trang lớp học (giảng viên): danh sách, chi tiết, 4 tab (bài tập, sinh viên, điểm thành phần, bảng điểm), drawer nhập điểm. |
| 7 | [07-feature-bai-tap.md](07-feature-bai-tap.md) | Bài tập: tạo/sửa/import, publish, test plan, trang kết quả, trang bài nộp, `SubmissionDetailCard`, evidence từng bước. |
| 8 | [08-step-editor-va-cau-hinh-buoc.md](08-step-editor-va-cau-hinh-buoc.md) | `StepEditor` 1293 dòng: guided vs advanced JSON, tab, builder config cho HTTP/DB, validate, redact secret. Cấu trúc JSON của từng loại bước. |
| 9 | [09-feature-sinh-vien.md](09-feature-sinh-vien.md) | Phía sinh viên: lớp của tôi, bài tập, bài luyện tập, nộp bài (presigned URL), trang kết quả polling, AI giải thích. |
| 10 | [10-feature-luyen-tap-admin-va-landing.md](10-feature-luyen-tap-admin-va-landing.md) | Bài luyện tập của giảng viên, trang admin import user CSV, landing page công khai, trang 404, trang không có role. |
| 11 | [11-xem-zip-submission.md](11-xem-zip-submission.md) | Trình xem ZIP: cây thư mục, Monaco editor read-only, tải file/tải cả zip, giới hạn 2 MiB, mobile drawer. |
| 12 | [12-tro-ly-ai.md](12-tro-ly-ai.md) | Sidebar trợ lý AI: conversation, gửi tin, SSE timeline, reducer, reasoning/tool card, resume run đang chạy, auto-scroll. |
| 13 | [13-i18n-theme-va-tien-ich.md](13-i18n-theme-va-tien-ich.md) | i18n vi/en, theme token, format ngày giờ, select search không dấu, các component UI dùng chung còn lại. |
| 14 | [14-luong-end-to-end.md](14-luong-end-to-end.md) | Ghép tất cả lại: luồng đăng nhập, luồng tạo lớp → giao bài → nộp → chấm → xem điểm → AI giải thích; bảng “ai sở hữu state nào”; checklist debug. |
| 15 | [15-react-va-tanstack-ly-thuyet.md](15-react-va-tanstack-ly-thuyet.md) | Lý thuyết React cho người mới đọc code: render, props, `useState`, `useEffect`, `useRef`, `useMemo`/`useCallback`, `useLayoutEffect`, custom hook; TanStack Query (cache, `queryKey`, `staleTime`, mutation); **toàn bộ 16 dependency runtime + 11 dev** (là gì, dùng ở file nào, gói nào cài mà không dùng). |

---

## Bức tranh trong 60 giây

```
Trình duyệt
  │
  ├── GET /                → index.html + bundle Vite
  │      main.tsx          → import i18n, CSS, font Roboto
  │      <StrictMode><App/></StrictMode>
  │        App.tsx         → <Providers> (react-query + antd ConfigProvider + AntdApp)
  │                          └── <AuthGate>  (chờ keycloak.init(), tối đa 20s)
  │                                └── <RouterProvider router={router}/>
  │
  ├── /login               → LoginPage  → redirect sang Keycloak (authorization code + PKCE)
  ├── /classes             → AppLayout + ClassesPage            (LECTURER)
  ├── /student/classes     → AppLayout + StudentClassesPage     (STUDENT)
  ├── /admin/users         → AppLayout + AdminUsersPage         (ADMIN)
  └── ...                  → xem bảng route ở file 02

Mọi call API:
  component/hook → endpoint module (shared/api/endpoints/*) → http.ts (axios)
     → API gateway (/api/v1/**) → service tương ứng
     ← envelope {status,message,data,error} → interceptor bóc `data`
     ← lỗi → ApiError → getErrorMessage() → chuỗi tiếng Việt/Anh hiển thị
```

## Cách đọc tài liệu

- **Mới học React / cần hiểu hook và dependency**: đọc file 15 trước, rồi quay lại 01 → 02.
- **Cần hiểu tổng thể trước**: đọc file 01 → 02 → 14 (luồng end-to-end).
- **Cần sửa một màn hình danh sách**: đọc file 05 trước, rồi tới file feature tương ứng.
- **Cần thêm/sửa một bước chấm bài**: đọc file 08 (cấu trúc config) + file 07 (PlanCard/StepEditor).
- **Cần debug đăng nhập/401**: đọc file 03 + mục 4.3 (interceptor 401) trong file 04.

Quy ước trình bày:

| Ký hiệu | Nghĩa |
|---------|-------|
| `` `src/...` `` | đường dẫn tính từ `frontend-src/web-grading-system-fe/` |
| **Component** | function component export named (trừ khi ghi `default`) |
| *hook* | custom hook trong `features/**/use*.ts` hoặc `shared/hooks/` |
| `GET /api/v1/...` | request thật, tham số query ghi trong ngoặc |
| ⚠️ | điểm dễ sai / bẫy đã từng gặp trong dự án |

## Trạng thái tài liệu

| Hạng mục | Giá trị |
|----------|---------|
| Nguồn | `frontend-src/web-grading-system-fe/src` (138 file `.ts`/`.tsx`) |
| Quy mô bộ tài liệu | 16 file (README + 15 chương), ~6.200 dòng |
| Thời điểm đối chiếu | 2026-11-29 |
| Cách kiểm chứng | đọc trực tiếp từng file trong quá trình viết; số dòng ghi trong tài liệu là số dòng tại thời điểm đối chiếu |
| Phạm vi | chỉ frontend; API chi tiết phía backend xem `docs/api/docs/` |

> Nếu code thay đổi: cập nhật đúng file trong bộ này **trong cùng PR** — tài liệu lệch code
> còn tệ hơn không có tài liệu.
