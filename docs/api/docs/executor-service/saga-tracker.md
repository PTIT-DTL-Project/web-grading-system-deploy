# SagaTracker — executor-service

Nơi lưu: `docs/api/docs/executor-service/saga-tracker.md`

Mục đích: giải thích lớp theo dõi tiến trình chấm theo saga, vì sao mọi method nuốt lỗi và
trả `null`, và cách orchestrator dùng id trả về.

---

## 1. Tổng quan

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.grading` |
| Annotation | `@Service`, `@RequiredArgsConstructor`, `@Slf4j` |
| Phụ thuộc | `GradingSagaRepository`, `GradingSagaStepRepository` |
| Ai gọi | `GradingOrchestrator` (begin/step/finishStep/finish), `ResetGradingJobService` (reset dữ liệu) |

Triết lý (Javadoc): *best-effort* — tracking không bao giờ được làm hỏng việc chấm. Mỗi
method bắt mọi `Exception`, log warn, trả `null` (hoặc void). Caller truyền thẳng id nhận
được vào lần gọi sau, kể cả `null`.

## 2. API

### 2.1 `UUID begin(UUID jobId)`

Tạo `GradingSaga` mới cho job, trả `id`. Lỗi → warn `Saga begin failed`, trả `null`.

### 2.2 `UUID step(UUID sagaId, String name, UUID planId, UUID stepId)`

1. `sagaId == null` → trả `null` ngay (không gọi DB).
2. `currentStep(sagaId, name)` cập nhật `current_step` của saga.
3. Tạo `GradingSagaStep` với `stepName`, `planId`, `stepId`, trả `id`.
4. Lỗi bất kỳ → warn `Saga step failed`, `null`.

### 2.3 `void finishStep(UUID stepRowId, SagaStepStatus status, String error)`

`stepRowId == null` → no-op. Tìm dòng, set `status`, `errorMessage`, `completedAt = now`,
lưu. Không tìm thấy → im lặng. Lỗi → warn.

### 2.4 `void finish(UUID sagaId, SagaStatus status)`

`sagaId == null` → no-op. Tìm saga, set `status`, `completedAt`, lưu.

### 2.5 `private currentStep(sagaId, name)`

Cập nhật `current_step` để UI hiển thị "đang ở bước nào"; lỗi chỉ warn.

## 3. Vì sao nuốt lỗi

Các bảng saga là dữ liệu quan sát (observability), không tham gia tính điểm. Nếu DB saga
đầy/lỗi mà ném ra ngoài, một job đang chấm tốt sẽ bị đánh `FAILED` oan. Đổi lại, khi tracking
lỗi thì UI có thể thiếu bước — chấp nhận được.

## 4. Trường hợp biên

| Tình huống | Hành vi |
|---|---|
| `begin` lỗi | `null`; các lần `step` sau cũng no-op vì `sagaId` null |
| `step` lỗi sau khi đã tạo saga | Saga không có step; `finish` vẫn chạy được |
| `finishStep` gọi lại lần hai | Ghi đè status/completedAt |
| Xoá saga giữa chừng (reset) | `findById` rỗng → im lặng |

## 5. Quan hệ

```text
GradingOrchestrator
   │ sagaId = begin(jobId)
   ├── stepId = step(sagaId, "FETCH_CONFIG", planId, stepId)
   ├── finishStep(stepId, DONE, null)
   └── finish(sagaId, SagaStatus.DONE | FAILED)
```

`ResetGradingJobService` xoá `grading_saga_steps` và reset saga về `STARTED` — xem
`reset-grading-job-service.md`.

---

## Chi tiết từng hàm

### `UUID begin(UUID jobId)`

Tạo `GradingSaga(jobId)` và trả id; mọi `Exception` → log warn `Saga begin failed`, trả
`null`. Orchestrator truyền `null` này tiếp và mọi hàm sau tự bỏ qua — tracking là
best-effort, không bao giờ chặn chấm điểm.

### `UUID step(UUID sagaId, String name, UUID planId, UUID stepId)`

| Khía cạnh | Nội dung |
|---|---|
| Input | saga id, tên bước, plan/step id |
| Output | id dòng `GradingSagaStep` hoặc `null` |

1. `sagaId == null` → `null` (saga chưa tạo được).
2. `currentStep(sagaId, name)` — cập nhật `GradingSaga.currentStep` để UI thấy bước đang chạy.
3. Lưu `GradingSagaStep(sagaId, stepName, planId, stepId)`; lỗi → warn, `null`.

Chưa set `status`/`startedAt` — mặc định entity lo; `finishStep` mới đóng dòng.

### `void finishStep(UUID stepRowId, SagaStepStatus status, String error)`

`stepRowId == null` → return. Tìm dòng; không thấy → return (có thể bị reset xoá). Gán
`status`, `errorMessage`, `completedAt = now`, save; lỗi → warn. Không BAO GIỜ ném.

### `void finish(UUID sagaId, SagaStatus status)`

`sagaId == null` → return. Tìm saga; gán `status` + `completedAt`, save; lỗi → warn. Được
gọi ở cả nhánh thành công và thất bại của orchestrator, nên saga luôn có trạng thái cuối
(trừ khi DB chết).

### `private void currentStep(UUID sagaId, String name)`

Tìm saga, set `currentStep = name`, save; null → bỏ qua; lỗi → warn. Tách riêng để `step()`
vẫn tạo được dòng con dù cập nhật saga cha thất bại.

## Walkthrough từng câu lệnh theo source

### `begin(jobId)`

| Câu lệnh | Tác dụng |
|---|---|
| `GradingSaga.builder().jobId(jobId).build()` | Tạo entity saga mới, các giá trị mặc định khác do entity/builder quyết định. |
| `sagaRepository.save(...).getId()` | Lưu rồi trả ID được gán; repository, persistence hoặc đọc ID exception đều bị catch. |
| `catch (Exception)` | Log warn chỉ message, trả null; `Error` không bị bắt. |

### `step(sagaId, name, planId, stepId)`

| Câu lệnh/nhánh | Tác dụng |
|---|---|
| `sagaId == null` | Return null trước try, không gọi repository. |
| `currentStep(sagaId, name)` | Cập nhật parent theo helper best-effort; helper nuốt lỗi riêng nên lỗi parent không ngăn tạo step row. |
| `GradingSagaStep.builder()` | Gán sagaId, stepName, planId, stepId; không gán status/timestamps tại đây. |
| `stepRepository.save(...).getId()` | Lưu child và trả ID; method không có transaction bao ngoài nên cập nhật parent và child save không atomic. |
| `catch (Exception)` | Log warn và trả null; lỗi save child không rollback update parent đã thành công. |

### `finishStep(stepRowId, status, error)`

1. `stepRowId == null` → return không truy vấn.
2. Tìm row qua `findById(...).orElse(null)`; không có row → return im lặng.
3. Gán status và errorMessage đúng giá trị tham số; `completedAt = OffsetDateTime.now()`.
4. Gọi `save(row)`; mọi `Exception` trong lookup/mutation/save được warn rồi nuốt. Gọi lặp
   sẽ ghi đè status/error/completedAt theo lần cuối.

### `finish(sagaId, status)`

Null ID → return. Nếu tìm thấy entity, gán status và thời điểm hoàn tất hiện tại rồi save;
ID không tồn tại là no-op. Lookup/save exception chỉ warn. Không cập nhật currentStep ở đây.

### `currentStep(sagaId, name)`

Luôn có try/catch riêng: lookup saga; chỉ khi tồn tại mới gán `currentStep=name` và save.
Không tìm thấy hoặc exception đều không truyền lên `step()`, do đó child row vẫn được thử lưu
ở bước kế tiếp. Các write saga/step không được gom thành một transaction trong class này.
