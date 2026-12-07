# StepExecutor — executor-service

Nơi lưu: `docs/api/docs/executor-service/step-executor.md`

Mục đích: giải thích hợp đồng (interface) mà mọi loại bước chấm phải thực hiện, cách
`GradingOrchestrator` dùng nó, và các ràng buộc khi thêm một loại bước mới.

---

## 1. Tổng quan

`StepExecutor` là interface SPI của tầng chấm điểm: mỗi loại bước (`HTTP`, `DB_QUERY`,
`DB_SCHEMA_CHECK`, `DB_MIGRATION`, …) là một `@Component` implements interface này và
tự đăng ký vào `StepRegistry`. Bản thân interface không có trạng thái, không phụ thuộc
Spring — nó chỉ khai báo hai method.

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.step` |
| Loại | `public interface` |
| Bean | Không (là hợp đồng, các implementation mới là bean) |
| Ai gọi | `StepRegistry.of(type)` trả về implementation, `GradingOrchestrator` gọi `execute(ctx)` |

## 2. Hai method của hợp đồng

### 2.1 `String type()`

Trả về khoá định danh loại bước, khớp với trường `step_type` trong cấu hình chấm
(grading config) mà course-service trả về. Khoá này là duy nhất trên toàn bộ các
implementation — `StepRegistry` ném `IllegalStateException` ngay khi khởi động nếu hai
bean khai báo cùng một `type()`.

Giá trị thực tế trong hệ thống: xem `StepRegistry` và các lớp trong `step/impl/`.

### 2.2 `GradingStepResult execute(StepContext ctx)`

Chạy một bước với tham số trong `ctx` và trả về kết quả đã chuẩn hoá để lưu xuống
`grading_step_results`.

Đầu vào `StepContext` gồm: `jobId`, `planId`, `stepId`, `stepOrder`, `stepName`,
`config` (JsonNode của bước), `variableContext` (biến thay thế `${...}`), `timeoutMs`.

Theo convention, implementation nên điền các trường liên quan trong `GradingStepResult`; interface không validate các trường này:

| Trường | Ý nghĩa |
|---|---|
| `status` | `PASSED` / `FAILED` / `SKIPPED` / `ERROR` |
| `requestUrl/Headers/Body`, `responseStatusCode/Headers/Body` | Bằng chứng thô của bước HTTP |
| `assertionResult` | JSON danh sách `AssertionDetail` |
| `extractedVariables` | Biến đã trích, dạng JSON object |
| `errorMessage`, `stackTrace` | Lỗi và stack trace (nếu có) |
| `durationMs`, `startedAt`, `completedAt` | Thời gian chạy bước |

`GradingStepResult` **không** có cột điểm/trọng số: điểm do `GradingOrchestrator` tính từ
`status` + `weight` trong cấu hình bước (mặc định 1) qua `ScoreCalculator`, rồi mới ghi
vào kết quả plan. Executor chỉ cần trả trạng thái và bằng chứng đúng.

## 3. Ràng buộc khi thêm loại bước mới

1. Tạo class `@Component` implements `StepExecutor` trong `service/step/impl/`.
2. `type()` trả về chuỗi không trùng với bất kỳ executor nào khác (nếu trùng, ứng dụng
   không khởi động được — xem `StepRegistry`).
3. Theo convention, `execute()` nên chuyển lỗi có thể dự đoán thành `GradingStepResult(ERROR)`.
   Interface không enforce điều này; trong luồng chấm thường, `GradingOrchestrator.runStep`
   bắt `Exception` và persist status `ERROR` cho step (sau đó required/flow policy quyết định
   có dừng plan hay không). Lỗi `Error` không thuộc catch đó.
4. Mọi giá trị nhạy cảm trong `config`/response phải đi qua `EvidenceRedactor` trước khi
   ghi vào kết quả, vì log và kết quả được đẩy sang result-service và hiển thị cho sinh viên.
5. Tôn trọng `ctx.getTimeoutMs()` (nếu loại bước có timeout riêng) và không chặn vô hạn.

## 4. Quan hệ với các lớp khác

```text
GradingOrchestrator
   │  stepType = step.getStepType()
   ▼
StepRegistry.of(stepType)
   │  Map<String, StepExecutor>
   ▼
StepExecutor.execute(new StepContext(...))
   ├── HTTP            → HttpStepExecutor
   ├── DB_QUERY        → DbQueryExecutor
   ├── DB_SCHEMA_CHECK → DbSchemaCheckExecutor
   └── DB_MIGRATION    → DbMigrationExecutor
   ▼
GradingStepResult (lưu DB + đẩy sang result-service)
```

## 5. Mã lỗi liên quan

| Tình huống | Nơi phát sinh | Kết quả |
|---|---|---|
| `step_type` không có executor | `StepRegistry.of` | `IllegalArgumentException`; luồng chấm thường catch riêng và persist `FAILED` với `UNKNOWN_STEP_TYPE + type` |
| `execute()` ném `Exception` hoặc lưu result lỗi | `GradingOrchestrator.runStep` | Catch và persist step `ERROR`; plan/job policy được quyết định ở orchestrator |
| Hai executor cùng `type()` | `StepRegistry` constructor | `IllegalStateException`, ứng dụng dừng khởi động |
| Executor ném `Exception` | `GradingOrchestrator.runStep` | Persist step `ERROR`; interface không tự quyết định job status |
| Executor trả null | Caller khi dùng result | Interface không chặn; xử lý phụ thuộc caller. Luồng chấm thường sẽ lỗi khi save null và đi qua catch `ERROR`; không coi đây là output hợp lệ |

---

## Chi tiết từng hàm

### `String type()`

Trả về chuỗi định danh loại bước (`HTTP_REQUEST`, `DB_QUERY`, …). Hợp đồng: duy nhất
trong toàn bộ bean `StepExecutor`, không đổi giá trị giữa các phiên bản vì plan đã lưu
trong DB tham chiếu đúng chuỗi này. `StepRegistry` gọi hàm này lúc khởi động để dựng map;
trùng khoá → `IllegalStateException`, ứng dụng không lên.

### `GradingStepResult execute(StepContext ctx)`

| Khía cạnh | Nội dung |
|---|---|
| Input | `StepContext` có field reference final gồm job/plan/step id, `stepOrder`, `stepName`, `config` (JsonNode), `variableContext`, `timeoutMs`; các object được tham chiếu có thể mutable |
| Output | Hợp đồng trả `GradingStepResult`; interface không validate null hoặc áp đặt status theo loại lỗi |
| Side effect được phép | Implementation có thể đọc/ghi `variableContext`, ghi `http_logs`, gửi HTTP tới app sinh viên, chạy SQL sandbox |
| Side effect bị cấm | đổi trạng thái `GradingJob`, nộp kết quả cho result-service — orchestrator giữ độc quyền |

Trình tự chuẩn một implementation:

1. Interface không có implementation: nó chỉ khai báo `type()` và `execute(ctx)`, không đọc config hoặc áp timeout.
2. Implementation tự đọc context, thực hiện HTTP/SQL/schema check và tự chọn bằng chứng/status.
3. Nên trả `GradingStepResult` không null với các trường liên quan; interface không enforce completeness.
4. Nếu implementation ném `Exception`, luồng chấm thường bắt trong `GradingOrchestrator.runStep` và persist step `ERROR`; dry-run cũng có nhánh catch riêng. Đây không đồng nghĩa cả job luôn `FAILED`.
5. Các field của `StepContext` là `final`, nhưng `JsonNode config` và `VariableContext` được truyền bằng reference; không kết luận toàn bộ object graph bất biến.

`score`/`weight` không nằm trong kết quả: orchestrator tự tính từ `status` + `weight`
trong config bước.

## Walkthrough từng câu lệnh trong interface

`StepExecutor` không có field, constructor, default method hay thân hàm thực thi:

| Khai báo | Ý nghĩa |
|---|---|
| `String type();` | Abstract method: implementation trả key định tuyến. Interface không tự kiểm tra rỗng, uniqueness hay ổn định key; `StepRegistry` chịu trách nhiệm phát hiện duplicate khi dựng map. |
| `GradingStepResult execute(StepContext ctx);` | Abstract method nhận context và trả result. Không có `throws` checked exception, validation, catch, timeout enforcement hoặc status mapping trong interface. Runtime exception vẫn có thể được ném bởi implementation. |

### Caller policy của `GradingOrchestrator.runStep`

Trong luồng chấm, orchestrator tra `stepRegistry.of(stepType)` trước; unknown type được persist
thành `FAILED`. Sau đó gọi `executor.execute(new StepContext(...))` và lưu result;
`catch (Exception)` persist `ERROR` nếu execute hoặc save ném. `Error` không bị bắt bởi nhánh
này. Đây là hành vi caller, không phải bảo đảm do interface cung cấp.
