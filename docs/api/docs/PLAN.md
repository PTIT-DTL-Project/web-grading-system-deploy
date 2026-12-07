# PLAN: Viết docs API chi tiết cho tất cả controller/service

Trạng thái: Nội dung tham chiếu ban đầu **đã viết** (29/29 controller/service); đợt rà soát giải thích mã nguồn theo từng câu lệnh đang tiếp tục cho 62 tài liệu nội dung dưới đây.

Thư mục lưu trữ: `docs/api/docs/<service>/<controller-name>.md`. Trạng thái `[x]` ở danh sách nghĩa là đã có tài liệu tham chiếu, không thay thế việc hoàn tất đợt rà soát line-by-line này.

## Tiến độ walkthrough câu lệnh

- Hoàn tất walkthrough source: `api-gateway/authentication-context-filter.md`, `change-password-controller.md`, `user-import-controller.md`; `ai-assistant-service/operation-controller.md`; `course-service/assignment-controller.md`, `assignment-service.md`, `format-rest-response.md`; `executor-service/artifact-service.md`, `assertion-engine.md`, `evidence-redactor.md`, `http-step-executor.md`, `db-connection-helper.md`, `db-dialect.md`, `db-dialect-registry.md`, `db-migration-executor.md`, `db-query-executor.md`, `db-sandbox-service.md`, `db-schema-check-executor.md`, `db-step-results.md`, `docker-compose-patcher.md`, `docker-compose-runner.md`, `http-log-service.md`, `step-executor.md`, `mysql-dialect.md`, `port-allocator.md`, `postgres-dialect.md`, `saga-tracker.md`, `score-calculator.md`, `stale-job-reaper.md`, `step-context.md`, `step-registry.md`, `variable-context.md`; `result-service/result-service.md`; `submission-service/event-wgs-events-producer.md`, `http-log-service.md`, `submission-webhook-controller.md` (36/62).
- Còn lại: rà soát 26 tài liệu nội dung; mỗi mục `[x]` bên dưới mới xác nhận tài liệu đã tồn tại, chưa khẳng định walkthrough từng câu lệnh đã hoàn tất.

## Danh sách tài liệu tham chiếu đã có (29 controller/service ban đầu)

### course-service (7 controller + 8 service)
- [x] `assignment-controller.md` — AssignmentController (tạo/danh sách/chi tiết/cập nhật/xóa mềm/xuất bản bài tập)
- [x] `assignment-grading-controller.md` — AssignmentGradingController (xem kết quả chấm + danh sách nộp bài của giảng viên)
- [x] `class-controller.md` — ClassController (tạo/danh sách/chi tiết/lưu trữ/nhập CSV sinh viên/xem danh sách sinh viên lớp)
- [x] `score-controller.md` — ScoreController (thành phần điểm/nhập điểm thủ công/xem điểm sinh viên/bảng điểm trung bình)
- [x] `student-assignment-controller.md` — StudentAssignmentController (xem bài tập/plan của sinh viên, config đã sanitize)
- [x] `student-class-controller.md` — StudentClassController (xem lớp đã đăng ký/điểm của mình/bạn cùng lớp)
- [x] `test-plan-controller.md` — TestPlanController (tạo plan/step, danh sách, cập nhật, xóa mềm)
- [x] `internal-assignment-controller.md` — InternalAssignmentController (grading config, plans, exists, dry-run, config-schema cho executor/submission)
- [x] `internal-test-plan-controller.md` — InternalTestPlanController (validate plan/step config, capabilities schema cho ai-assistant-service)
- [x] `score-service.md` — **ScoreService** (từng hàm: components/scores/transcript, công thức tổng điểm, quy tắc F, map entity↔DTO, ma trận null-vs-0)
- [x] `test-plan-service.md` — **TestPlanService + StepConfigValidator** (từng hàm plan/step, luật validate config 4 loại bước, map DTO↔entity, internal DTO cho executor)
- [x] `assignment-service.md` — **AssignmentService** (tạo/sửa/publish, bất biến class_id, map request↔entity↔response, ảnh hưởng publish tới điểm EXERCISE)
- [x] `format-rest-response.md` — **FormatRestResponse** (ResponseBodyAdvice, phân nhánh converter/path/body/status, ApiMessage, envelope `ApiResponse`, pagination `ResultPaginationDTO`)
- [x] `assignment-grading-service.md` — **AssignmentGradingService** (màn chấm của giảng viên: owner check, gọi result/submission service, làm giàu roster, tổng hợp sinh viên chưa nộp, phân trang)

### executor-service (2 controller + 27 lớp tầng service)
- [x] `dry-run-controller.md` — DryRunController (chấm thử, không side effect)
- [x] `reset-grading-job-controller.md` — ResetGradingJobController + ResetGradingJobService (reset job, chạy lại chấm điểm)
- [x] `grading-orchestrator.md` — GradingOrchestrator (luồng chấm điểm FETCHING→BUILDING→RUNNING→DONE/FAILED, công thức điểm, biến thay thế, auto_inject_headers, DB sandbox, dry-run)
- [x] Tầng service — một file mỗi class, gom theo package:
  `step/` → `step-executor.md`, `step-registry.md`, `step-context.md`, `http-step-executor.md`,
  `db-query-executor.md`, `db-schema-check-executor.md`, `db-migration-executor.md`,
  `db-step-results.md`;
  `db/` → `db-dialect.md`, `db-dialect-registry.md`, `db-connection-helper.md`,
  `db-sandbox-service.md`, `mysql-dialect.md`, `postgres-dialect.md`;
  `scoring/` → `assertion-engine.md`, `evidence-redactor.md`, `score-calculator.md`,
  `variable-context.md`;
  `docker/` → `docker-compose-patcher.md`, `docker-compose-runner.md`, `stale-job-reaper.md`;
  `infra/` → `artifact-service.md`, `http-log-service.md`, `port-allocator.md`;
  `grading/` → `saga-tracker.md`, `reset-grading-job-service.md` (GradingOrchestrator đã có file riêng ở trên).

### result-service (2 controller + 2 service)
- [x] `result-controller.md` — ResultController (xem kết quả theo submission, xem kết quả bài tập của mình)
- [x] `result-internal-controller.md` — ResultInternalController + ResultService (điểm trung bình có trọng số, by assignment, by submission, tạo kết quả chấm)
- [x] `result-service.md` — **ResultService** (công thức 2 tầng max-per-plan, plan chưa nộp = 0, cách tính plan từ step_results, hạ latest + flush, map request↔entity↔response)

### submission-service (3 controller + 4 service)
- [x] `submission-controller.md` — SubmissionController (presigned-url, danh sách nộp của mình, chi tiết nộp, health, version)
- [x] `submission-internal-controller.md` — SubmissionInternalController (danh sách nộp theo assignment, cập nhật status)
- [x] `submission-webhook-controller.md` — SubmissionWebhookController (webhook RustFS ObjectCreated:Put, khởi động chấm điểm qua Kafka)
- [x] `submission-zip-viewer-controller.md` — SubmissionController (tree/file/download: xem nội dung zip read-only, presigned tải zip)
- [x] `submission-service.md` — **SubmissionService** (từng hàm: requestUpload, handleUploadComplete, listByStudent/listByAssignment, getById, updateStatus, getSubmissionTree/getZipFileContent/getSubmissionDownloadUrl, requireOwnedSubmission, buildTree, detectMime/isTextMime, hằng chống zip bomb, luồng end-to-end)
- [x] `rustfs-service.md` — **RustFSService** (ensureBucketExists, presigned upload/download qua publicMinioClient, buildObjectName, downloadObject, registerWebhookNotification S3 SDK)
- [x] `event-wgs-events-producer.md` — **WgsEventsProducer** (topic wgs-events, envelope WgsEvent, action GRADE_SUBMISSION, key=submissionId; key không tự bảo đảm idempotency hoặc broker ack)
- [x] `http-log-service.md` — **HttpLogService** (lưu http_logs, redact header nhạy cảm + tham số presigned, truncate 20K, isFileContentType)

### ai-assistant-service (5 controller)
- [x] `ai-explanation-controller.md` — AiExplanationController (giải thích AI cho sinh viên/giảng viên, cache-only lecturer)
- [x] `chat-controller.md` — ChatController (tạo/danh sách/chi tiết/cập nhật/xóa cuộc hội thoại, gửi tin nhắn, lấy tin nhắn)
- [x] `operation-controller.md` — OperationController (xem chi tiết thao tác/operation)
- [x] `pending-action-controller.md` — PendingActionController (liệt kê/xem/xác nhận/từ chối pending action)
- [x] `run-controller.md` — RunController (SSE sự kiện run, xem trạng thái run, hủy run)

### api-gateway (2 controller)
- [x] `change-password-controller.md` — ChangePasswordController (đổi mật khẩu tự phục vụ UC-14, không cần token, ApiEnvelope)
- [x] `user-import-controller.md` — UserImportController (nhập bulk tài khoản CSV, chỉ ADMIN, báo cáo chi tiết từng dòng)

## Tiêu chuẩn giải thích mã nguồn (đợt rà soát hiện tại)
Với **mỗi hàm được tài liệu hóa**, bổ sung walkthrough theo đúng thứ tự source, giải thích từng câu lệnh thực thi: gán biến, guard/return sớm, điều kiện và cả hai nhánh, vòng lặp/reactive operator, gọi repository/client/helper, thay đổi trạng thái, map kết quả và dựng response. Gắn phần giải thích với expression/code ngắn đúng từ source; không chỉ viết lại flow mức khái quát.

Không cần mục riêng cho import, ngoặc nhọn, dòng trống hoặc accessor Lombok sinh tự động. Annotation, field initializer, constructor wiring và các getter/setter đơn giản có thể giải thích theo cụm nếu nói rõ tác động/runtime. Mỗi hàm helper ảnh hưởng validation, quyền, thứ tự, idempotency, persistence, concurrency hoặc mapping phải có walkthrough riêng. Giữ sơ đồ end-to-end riêng để nối caller → handler → service/helper → DB/downstream → response.

## Mẫu nội dung cho mỗi file
1. Tổng quan (endpoint, method, mục đích, quyền)
2. DTO liên quan (từng trường, kiểu wire, validation/default/null)
3. Từng hàm: input/output, walkthrough câu lệnh theo source, nhánh thành công/lỗi, request/response và status được source bảo đảm
4. Hàm helper/private ảnh hưởng hành vi, cũng giải thích theo từng câu lệnh
5. Bảng lỗi tóm tắt phân biệt binding, handler, service và advice
6. Luồng dữ liệu end-to-end (dạng sơ đồ văn bản)

## Quy tắc đã tuân thủ
- Viết bằng tiếng Việt
- Không bịa đặt API, đọc source code trước khi viết
- Một file controller/service một file .md
- GradingOrchestrator viết riêng, tập trung vào luồng chấm điểm (FETCHING → BUILDING → RUNNING → DONE/FAILED, DB step, HTTP step, score formula, single-job gate)
