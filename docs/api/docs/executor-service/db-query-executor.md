# DbQueryExecutor — executor-service

Nơi lưu: `docs/api/docs/executor-service/db-query-executor.md`

Mục đích: giải thích bước `DB_QUERY`: chạy câu SQL của giảng viên, so khớp `row_count` và
danh sách cột, sinh `AssertionDetail`, và các giới hạn timeout.

---

## 1. Tổng quan

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.step.impl` |
| Annotation | `@Component`, `@RequiredArgsConstructor` |
| `type()` | `Constant.DbStep.TYPE_QUERY` (`DB_QUERY`) |
| Phụ thuộc | `DbConnectionHelper`, Jackson `ObjectMapper` |

## 2. Cấu hình bước (`config`)

| Trường | Ý nghĩa |
|---|---|
| `query` | Câu SQL, có thể chứa `${var}` |
| `timeout_ms` | Timeout riêng; thiếu thì dùng `ctx.timeoutMs`, cuối cùng mặc định 30.000 ms |
| `expected.row_count` | Số dòng kỳ vọng (tuỳ chọn) |
| `expected.columns` | Danh sách tên cột kỳ vọng, so khớp **theo thứ tự**, không phân biệt hoa thường (tuỳ chọn) |
| `connection.*` | `db_type`, `database`, `username`, `password` |

Cổng DB lấy từ `VariableContext` với key `Constant.VariableContext.DB_PORT` — do
orchestrator đặt sau khi boot container.

## 3. Luồng `execute(ctx)`

1. `substitute(query)` để thay biến `${...}`.
2. Lấy `hostPort`, tính `timeoutMs`, `timeoutSeconds = ceil(ms/1000)`.
3. `db.withConnection(config, hostPort, timeoutMs, ...)`:
   - Tạo `Statement`, `setQueryTimeout(timeoutSeconds)`.
   - `executeQuery`, đọc `ResultSetMetaData.getColumnLabel(i)` cho từng cột (giữ alias
     `AS`), rồi đếm dòng bằng `while (rs.next())`.
4. Nếu `expected` là object:
   - Có `row_count` → thêm assertion `ASSERT_ROW_COUNT` với message
     `row_count expected %d, actual %d`.
   - Có `columns` → so khớp số lượng và từng vị trí (lowercase hai phía); thêm assertion
     `ASSERT_COLUMNS`, message `columns matched` hoặc `columns mismatch: expected ..., actual ...`.
5. `SQLException` → `buildResult(ERROR, details, DbStepResults.message(e), started)`.
6. Không lỗi: `passed = mọi AssertionDetail.passed`; trả `PASSED`/`FAILED`.

## 4. Điểm thiết kế đáng chú ý

- **Không có assertion nào** (không khai `expected`) → `details` rỗng, `allMatch` trên
  danh sách rỗng là `true` → bước `PASSED` miễn câu SQL chạy được. Đây là hành vi có chủ
  đích: bước chỉ kiểm tra "query không lỗi".
- **Cột so theo thứ tự**: `SELECT *` khác thứ tự cột sẽ fail; giảng viên nên viết `SELECT`
  tường minh hoặc dùng alias.
- **Kết nối lỗi** → `ERROR` kèm gợi ý dialect (`CONNECTION_DIALECT_PREFIX`), khác với lỗi
  câu lệnh có tiền tố `SQL_EXECUTION_ERROR`.
- **Ghi chú bảo mật trong Javadoc**: biến thay thế có thể đến từ response của app sinh viên
  (`extract[]`), nên khuyến nghị chỉ dùng biến hệ thống như `${submission_id}`; DB chấm là
  DB dùng một lần của chính sinh viên nên phạm vi ảnh hưởng hẹp.

## 5. Trường hợp biên

| Tình huống | Kết quả |
|---|---|
| `query` rỗng | `executeQuery("")` → `SQLException` → `ERROR` |
| `expected.columns` rỗng | So khớp 0 cột với số cột thực → fail nếu query trả cột |
| Query trả cột trùng tên | `columns` chứa cả hai, so khớp vị trí vẫn đúng |
| Timeout DB | Driver ném `SQLException` → `ERROR` (message có tiền tố SQL_EXECUTION_ERROR) |
| `hostPort` null | `DbConnectionException` → `ERROR` |

Xem thêm: `db-connection-helper.md`, `db-step-results.md`, `assertion-engine.md`.

---

## Chi tiết từng hàm

### `String type()`

`Constant.DbStep.TYPE_QUERY` (`DB_QUERY`).

### `GradingStepResult execute(StepContext ctx)`

| Khía cạnh | Nội dung |
|---|---|
| Input | `config.query` (có thể chứa `${var}`), `config.expected`, `config.timeout_ms` |
| Output | `PASSED` / `FAILED` (assertion) / `ERROR` (SQL) |
| Biến đọc | `DB_PORT` do orchestrator đặt sau khi DB container lên |

1. `query` = substitute biến trên `config.query` (mặc định `""`).
2. `hostPort = (Integer) vars.get(DB_PORT)`; `timeoutMs` = config → `ctx.timeoutMs` → 30.000;
   `timeoutSeconds = ceil(ms/1000)`.
3. `withConnection(config, hostPort, timeoutMs, action)`.
4. Trong action: `Statement.setQueryTimeout(timeoutSeconds)`; chạy `executeQuery`; đọc
   `ResultSetMetaData` lấy **column label** theo thứ tự; đếm số dòng bằng `while(rs.next())`.
5. `expected` (nếu là object):
   - `row_count`: so bằng số, tạo assertion `row_count`.
   - `columns`: so **danh sách theo thứ tự**, lowercase hai vế, độ dài phải bằng nhau;
     assertion `columns` (expected/actual là list gốc để hiển thị).
6. Không khai `expected` object → `details` rỗng → `PASSED` (chỉ cần query chạy được).
7. `SQLException` → `DbStepResults.buildResult(ERROR, details, message(e))`; **không** ném.
8. Cuối: `allMatch(passed)` → `PASSED`/`FAILED`, `err = null`.

Lưu ý: chỉ đếm dòng và kiểm cột, **không** trả dữ liệu — muốn kiểm giá trị phải dùng
assertion trong câu SQL (`WHERE ...`) hoặc bước `DB_MIGRATION` + `HTTP_REQUEST`.

### `private static AssertionDetail assertion(String kind, Object expected, Object actual, boolean passed, String message)`

Factory builder cho `AssertionDetail`; giữ `expected`/`actual` dạng `Object` để chứa cả số
lẫn list, message do caller soạn sẵn (không i18n).

## Walkthrough từng câu lệnh theo source

### `type()` và setup trong `execute(ctx)`

| Câu lệnh | Ý nghĩa |
|---|---|
| `type()` trả `Constant.DbStep.TYPE_QUERY` | Trả discriminator để registry nhận diện executor là `DB_QUERY`. |
| `JsonNode config = ctx.getConfig()` | Lấy config hiện tại của step. |
| `config.path(QUERY).asText("")` | Đọc SQL string; node thiếu dùng chuỗi rỗng. Source hiện dùng `asText`, khác convention Jackson 3 của repo (`asString`). |
| `variableContext.substitute(...)` | Thay token trong SQL trước khi mở DB connection; biến missing có thể thành chuỗi rỗng. |
| Ép `vars.get(DB_PORT)` sang `(Integer)` | Đọc cổng host do orchestrator đặt; sai kiểu có thể gây `ClassCastException`. |
| `config.path(TIMEOUT_MS).asInt(fallback)` | Lấy timeout step; fallback là `ctx.timeoutMs` nếu khác null, nếu không 30.000 ms. |
| `Math.ceil(timeoutMs / 1000.0)` rồi cast int | Đổi millisecond sang giây và làm tròn lên để không cắt mất phần lẻ. |
| `started = currentTimeMillis()` | Bắt đầu duration sau khi đọc/substitute config. |
| `new ArrayList<AssertionDetail>()` | Tạo accumulator; khi SQL lỗi, những detail đã tạo trước lỗi (thường chưa có do assertions chạy sau query) được truyền sang result. |
| `int[] rowCount = {0}` | Dùng holder mutable để lambda JDBC callback tăng bộ đếm. |
| `new ArrayList<String>()` cho columns | Thu nhãn cột theo đúng thứ tự metadata. |

### JDBC callback và assertion config

| Câu lệnh/nhánh | Ý nghĩa thực thi |
|---|---|
| `db.withConnection(config, hostPort, timeoutMs, conn -> ...)` | Dùng helper chọn dialect, retry kết nối và đóng connection sau callback. |
| `conn.createStatement()` trong try-with-resources | Tạo Statement và tự close khi callback rời block, kể cả khi query lỗi. |
| `stmt.setQueryTimeout(timeoutSeconds)` | Yêu cầu JDBC driver giới hạn thời gian query; timeout kết nối do helper quản lý là budget khác. |
| `stmt.executeQuery(query)` | Thực thi SQL như query trả ResultSet; SQL không phải query phù hợp ném SQLException. |
| `rs.getMetaData()` | Lấy metadata result set. |
| Vòng `i=1..getColumnCount()` | JDBC index bắt đầu từ 1; lấy `getColumnLabel(i)` nên giữ alias `AS`, rồi append theo thứ tự. |
| `while (rs.next()) { rowCount[0]++; }` | Đếm toàn bộ rows, không đọc/lưu cell values. |
| `expected = config.path(EXPECTED)` và `expected.isObject()` | Chỉ kiểm assertion khi expected là JSON object; thiếu/sai type thì bỏ qua kiểm tra expected. |
| `expected.has(ROW_COUNT)` | Nếu field hiện diện, ép sang int và so bằng với row count. |
| `assertion(...)` cho row_count | Ghi expected/actual số và message có giá trị cụ thể; không ném khi mismatch. |
| `expected.has(COLUMNS)` | Nếu field hiện diện, đọc cấu hình cột. |
| `expected.get(COLUMNS).forEach(...)` | Thu expected labels, lowercase bằng locale mặc định; source không kiểm tra field có phải array trước khi gọi `forEach`. |
| Vòng columns actual | Lowercase từng actual label. |
| `actCols.size() == expCols.size()` | Chỉ so từng vị trí nếu hai list bằng chiều dài. |
| Vòng index so `actCols.get(i).equals(expCols.get(i))` | So không phân biệt case do đã lowercase, nhưng vẫn phân biệt thứ tự; mismatch đặt false rồi break. |
| `assertion(..., expCols, columns, ok, message)` | Lưu expected đã lowercase và actual labels nguyên bản; mismatch không ném. |

### Nhánh kết quả và helper `assertion`

| Câu lệnh | Ý nghĩa |
|---|---|
| `catch (SQLException e)` | Bắt SQLException từ mở kết nối, timeout JDBC, hoặc chạy query; các lỗi runtime khác không được bắt ở method này. |
| `DbStepResults.message(e)` | Giữ nguyên message cho `DbConnectionException`/`DbStepTimeoutException`; các SQLException khác thêm prefix `SQL_EXECUTION_ERROR`. |
| `buildResult(ERROR, details, ..., started)` | Tạo result ERROR và return ngay; không tiếp tục assertion/pass aggregation. |
| `details.stream().allMatch(AssertionDetail::isPassed)` | Không có assertion nào thì `allMatch` trả true; assertion false chỉ đổi status FAILED, không exception. |
| Ternary PASSED/FAILED rồi `buildResult(..., err=null, ...)` | Query thành công + mọi detail đạt → PASSED; mismatch → FAILED; lỗi message null ở nhánh thường. |
| `assertion(...)`: `AssertionDetail.builder()` | Gán kind, expected, actual, passed, message lần lượt và build DTO; factory không đánh giá điều kiện, caller truyền kết quả đã tính. |
