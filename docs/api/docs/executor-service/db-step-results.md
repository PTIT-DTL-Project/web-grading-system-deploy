# DbStepResults — executor-service

Nơi lưu: `docs/api/docs/executor-service/db-step-results.md`

Mục đích: giải thích factory dùng chung cho kết quả ba bước DB, quy tắc gắn nhãn
`SQLException`, và vì sao lớp này là package-private.

---

## 1. Tổng quan

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.step.impl` |
| Khai báo | `final class DbStepResults` — package-private, constructor private |
| Ai dùng | `DbQueryExecutor`, `DbSchemaCheckExecutor`, `DbMigrationExecutor` |

Lớp chỉ có static method, không phải bean. Nó gom phần tạo `GradingStepResult` và phần
dịch message `SQLException` để ba executor không lặp code.

## 2. `buildResult(...)`

Chữ ký:

```java
static GradingStepResult buildResult(ObjectMapper mapper, StepContext ctx, String stepType,
        StepResultStatus status, List<AssertionDetail> details, String err, long startedMs)
```

| Tham số | Ý nghĩa |
|---|---|
| `mapper` | Jackson `ObjectMapper` để serialize danh sách assertion |
| `ctx` | Nguồn `jobId`, `planId`, `stepId`, `stepOrder`, `stepName` |
| `stepType` | `DB_QUERY` / `DB_SCHEMA_CHECK` / `DB_MIGRATION` |
| `status` | `PASSED` / `FAILED` / `SKIPPED` / `ERROR` |
| `details` | Danh sách `AssertionDetail`; rỗng → cột JSON null |
| `err` | Thông điệp lỗi (null nếu đạt) |
| `startedMs` | Mốc `System.currentTimeMillis()` đầu bước |

Xử lý:

1. Serialize `details`; nếu lỗi serialize thì log warn và để `assertionResult = null`
   thay vì nuốt lặng (review 2026-09-26, Pullfrog round 4).
2. `durationMs = now - startedMs`.
3. `startedAt` dựng từ `startedMs` theo zone hệ thống; `completedAt = now`.
4. Build `GradingStepResult` với đủ job/plan/step/stepType/status/error/duration.

## 3. `message(SQLException e)` — quy tắc gắn nhãn

```text
e instanceof DbConnectionException   → giữ nguyên message (đã có gợi ý dialect)
e instanceof DbStepTimeoutException → giữ nguyên message (SQL_TIMEOUT_ERROR)
còn lại                              → SQL_EXECUTION_ERROR + e.getMessage()
```

Lý do tách: hai exception đầu do `DbConnectionHelper` ném và đã được viết cho người đọc
(gợi ý kiểm tra cổng/credential, hoặc timeout); các `SQLException` còn lại là lỗi câu lệnh
thật sự nên cần tiền tố để phân biệt trong log.

## 4. Trường hợp biên

| Tình huống | Hành vi |
|---|---|
| `details` rỗng | `assertionResult = null` |
| `mapper.writeValueAsString` lỗi | Warn + null, không ném |
| `startedMs` ở tương lai | `durationMs` âm — không kiểm tra, caller truyền đúng |

## 5. Liên kết

- Được gọi ở cuối mỗi executor DB, kể cả nhánh lỗi.
- Ba executor: `db-query-executor.md`, `db-schema-check-executor.md`, `db-migration-executor.md`.
- `DbConnectionHelper` ném hai exception đặc biệt — xem `db-connection-helper.md`.

---

## Chi tiết từng hàm

### `DbStepResults()` — private

Chặn khởi tạo; lớp tiện ích package-private, chỉ ba executor DB dùng.

### `static GradingStepResult buildResult(ObjectMapper mapper, StepContext ctx, String stepType, StepResultStatus status, List<AssertionDetail> details, String err, long startedMs)`

| Khía cạnh | Nội dung |
|---|---|
| Input | mapper, context bước, type, trạng thái, assertion, lỗi (null nếu không), mốc bắt đầu |
| Output | `GradingStepResult` đầy đủ nhưng **không** có request/response HTTP |

1. Serialize `details` → JSON; rỗng → `null` (không phải `"[]"`).
2. Lỗi serialize → log warn kèm `stepId`, gán `null` (không nuốt im lặng — review
   2026-09-26).
3. `now = OffsetDateTime.now()`; `durationMs = now - startedMs`.
4. Build: job/plan/step, `stepOrder`, `stepName`, `stepType`, `status`, `assertionResult`,
   `errorMessage`, `durationMs`, `startedAt = ofInstant(startedMs, systemDefault)`,
   `completedAt = now`.

`startedAt` dựng từ epoch millis chứ không lấy `OffsetDateTime.now()` lúc gọi, nên thời
lượng và mốc bắt đầu nhất quán kể cả khi hàm được gọi sau khi bước đã chạy xong.

### `static String message(SQLException e)`

| Loại exception | Message trả về |
|---|---|
| `DbConnectionException` | nguyên văn (đã có gợi ý dialect) |
| `DbStepTimeoutException` | nguyên văn (`SQL_TIMEOUT_ERROR` + budget) |
| `SQLException` khác | `SQL_EXECUTION_ERROR` + message gốc |

Quy tắc này để sinh viên đọc được "kết nối sai engine" và "hết thời gian" mà không bị
tiền tố "SQL execution failed" làm nhiễu, còn lỗi câu lệnh thật thì được đánh dấu rõ.

## Walkthrough từng câu lệnh trong `DbStepResults`

Lớp là package-private `final`, chỉ được dùng trong package triển khai DB-step; `@Slf4j` cung cấp logger do Lombok sinh. Constructor private rỗng ngăn khởi tạo utility class; không có state instance.

### `buildResult(...)`

| Câu lệnh theo source | Ý nghĩa thực thi |
|---|---|
| `String assertionJson;` | Khai báo biến kết quả serialize, được gán ở cả nhánh try/catch. |
| `details.isEmpty() ? null : mapper.writeValueAsString(details)` | Danh sách trống được lưu DB thành null; nếu không trống thì Jackson serialize danh sách. |
| `catch (Exception e)` | Bắt lỗi serialize thông thường; không bắt `Error` của JVM. |
| `log.warn(..., ctx.getStepId(), e)` | Ghi step ID và exception để lỗi không bị im lặng. |
| `assertionJson = null` | Cho phép vẫn tạo kết quả bước dù phần assertion không serialize được. |
| `OffsetDateTime now = OffsetDateTime.now()` | Chụp thời điểm hoàn tất sau thao tác serialize; cùng giá trị này dùng cho duration và `completedAt`. |
| `GradingStepResult.builder()` | Khởi tạo builder để tránh constructor vị trí dài. |
| `.jobId/.planId/.stepId(ctx...)` | Sao chép danh tính job/plan/step từ `StepContext`. |
| `.stepOrder(...).stepName(...)` | Sao chép thứ tự và tên hiển thị của bước. |
| `.stepType(stepType).status(status)` | Ghi loại bước và trạng thái do executor quyết định. |
| `.assertionResult(assertionJson).errorMessage(err)` | Ghi JSON assertion hoặc null và lỗi/chi tiết lỗi được caller cung cấp. |
| `.durationMs((int) (now.toInstant().toEpochMilli() - startedMs))` | Tính chênh lệch millisecond giữa thời điểm hoàn tất và mốc bắt đầu; ép về `int`, không clamp giá trị âm hoặc overflow. |
| `.startedAt(OffsetDateTime.ofInstant(Instant.ofEpochMilli(startedMs), ZoneId.systemDefault()))` | Chuyển epoch millisecond bắt đầu thành thời gian theo timezone mặc định của JVM. |
| `.completedAt(now).build()` | Đóng builder với đúng mốc `now` đã chụp và trả entity kết quả. |

### `message(SQLException e)`

| Câu lệnh | Ý nghĩa |
|---|---|
| `e instanceof DbConnectionException || e instanceof DbStepTimeoutException` | Nhận diện hai lỗi connection/timeout đã được tạo với thông điệp cuối cùng có tính hướng dẫn. |
| Toán tử `?:` với nhánh `e.getMessage()` | Giữ nguyên message của hai loại đặc biệt. |
| Nhánh còn lại `Constant.Message.Db.SQL_EXECUTION_ERROR + e.getMessage()` | Thêm tiền tố lỗi SQL cho SQLException phát sinh từ câu lệnh; không thay đổi exception gốc. |

### Constructor

`private DbStepResults() {}` không thực thi logic; quyền truy cập private ngăn caller tạo instance, vì mọi hàm của lớp là static.
