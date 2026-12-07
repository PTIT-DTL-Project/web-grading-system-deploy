# DbSchemaCheckExecutor — executor-service

Nơi lưu: `docs/api/docs/executor-service/db-schema-check-executor.md`

Mục đích: giải thích bước `DB_SCHEMA_CHECK`: bốn loại kiểm tra schema, cách dùng SQL của
dialect, cách gộp kết quả thành `AssertionDetail`, và giới hạn thời gian chung.

---

## 1. Tổng quan

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.step.impl` |
| Annotation | `@Component`, `@RequiredArgsConstructor` |
| `type()` | `Constant.DbStep.TYPE_SCHEMA_CHECK` (`DB_SCHEMA_CHECK`) |
| Phụ thuộc | `DbConnectionHelper`, `ObjectMapper` |

## 2. Cấu hình

| Trường | Ý nghĩa |
|---|---|
| `connection.*` | `db_type`, `database`, `username`, `password` |
| `timeout_ms` | Ngân sách cho toàn bộ danh sách check |
| `checks[]` | Mỗi phần tử có `kind` và tham số theo loại |

### Các `kind`

| `kind` | Tham số | Câu SQL dialect |
|---|---|---|
| `TABLE_EXISTS` | `table_name` | `tableExistsSql()` |
| `COLUMN_EXISTS` | `table_name`, `column_name`, `data_type` (tuỳ chọn) | `columnExistsSql()` |
| `PRIMARY_KEY` | `table_name`, `column` | `primaryKeySql()` |
| `INDEX_EXISTS` | `table_name`, `index_name` | `indexExistsSql()` |

## 3. Luồng `execute(ctx)`

1. Đọc `db_type` từ `config.connection`, lấy `hostPort` từ `VariableContext.DB_PORT`.
2. `deadline = now + timeoutMs`.
3. `db.withConnection(...)`: resolve dialect một lần qua `db.resolve(dbType)`, rồi lặp
   `checks`:
   - `remaining <= 0` → `DbStepTimeoutException(SQL_TIMEOUT_ERROR + timeoutMs + "ms")`.
   - `runCheck(conn, dialect, check, max(1, ceil(remaining/1000)))`.
4. `SQLException` → `ERROR` (message qua `DbStepResults.message`).
5. Không lỗi → `passed = mọi detail.passed` → `PASSED`/`FAILED`.

## 4. `runCheck` theo từng loại

### 4.1 `TABLE_EXISTS`

`SELECT COUNT(*) ... table_name = ?`; `ok = count > 0`. Message: `table 'x' exists` /
`table 'x' missing`. Expected luôn `true`.

### 4.2 `COLUMN_EXISTS`

`rs.next()` false không được kiểm tra; code vẫn gọi `rs.getString(1)` trước khi cursor vào row.
Với driver JDBC thông thường, truy cập như vậy phát sinh `SQLException`, nên check cột
không tồn tại có thể làm cả step thành `ERROR` (không tạo detail `FAILED` riêng).

Có dòng: `ok = dialect.sameType(expectedType, actualType)`. Message khi đạt:
`column 'c' is <expected>`, khi hỏng: `column 'c' is <actual>, expected <expected>`.

`data_type` rỗng (`""`) vẫn được so — `sameType` trả false nếu một phía null nhưng `""`
không null; vì vậy check chỉ tồn tại cột nên khai `data_type` bỏ trống sẽ fail. Cấu hình
đúng nên bỏ hẳn key `data_type` nếu không muốn kiểm kiểu.

### 4.3 `PRIMARY_KEY`

`COUNT(*)` join constraint/key_column_usage; `ok = count > 0`. Message:
`PRIMARY KEY (c) on 't'` / `PRIMARY KEY (c) missing on 't'`.

### 4.4 `INDEX_EXISTS`

`COUNT(*)`; message `index 'i' on 't'` / `index 'i' missing on 't'`.

### 4.5 `kind` lạ

`throw new SQLException(UNKNOWN_CHECK_KIND + kind)` → toàn bộ bước `ERROR` (không phải
`FAILED`), vì đây là lỗi cấu hình chứ không phải schema sai.

## 5. Trường hợp biên

| Tình huống | Kết quả |
|---|---|
| `checks` rỗng | `details` rỗng → `PASSED` |
| Check đầu fail, check sau vẫn chạy | Có (không short-circuit) — báo đủ mọi lỗi schema |
| Timeout giữa danh sách | Các detail đã chạy vẫn được lưu, status `ERROR` |
| Cột tồn tại nhưng khác kiểu | `FAILED`, message nêu cả hai kiểu |
| Bảng ở schema khác | PG: chỉ `public`; MySQL: chỉ database hiện tại |

Xem thêm: `db-dialect.md`, `db-connection-helper.md`, `db-step-results.md`.

---

## Chi tiết từng hàm

### `String type()`

`Constant.DbStep.TYPE_SCHEMA_CHECK` (`DB_SCHEMA_CHECK`).

### `GradingStepResult execute(StepContext ctx)`

| Khía cạnh | Nội dung |
|---|---|
| Input | `config.connection.db_type`, `config.checks[]`, `config.timeout_ms` |
| Output | `PASSED` (mọi check đạt) / `FAILED` (có check sai) / `ERROR` (SQL, kind lạ) |

1. Đọc `dbType` từ `config.connection.db_type` (mặc định `postgres`), `hostPort` từ
   `vars[DB_PORT]`, `timeoutMs` (config → `ctx.timeoutMs` → 30.000), `deadline = now + ms`.
2. `withConnection(...)`: `dialect = db.resolve(dbType)` — dùng chung registry với
   `DbConnectionHelper` để SQL và URL luôn cùng engine.
3. Với từng `check`: còn thời gian không (`remaining > 0`) → `runCheck(conn, dialect, check,
   max(1, ceil(remaining/1000)))`; hết → `DbStepTimeoutException`.
4. Gom `AssertionDetail`; `SQLException` → `ERROR` + message; cuối `allMatch` → `PASSED`/
   `FAILED`.

### `private AssertionDetail runCheck(Connection conn, DbDialect dialect, JsonNode check, int timeoutSeconds)`

`switch (check.kind)`:

| kind | SQL dùng | Tham số | Pass khi |
|---|---|---|---|
| `TABLE_EXISTS` | `dialect.tableExistsSql()` | 1: table | `COUNT(*) > 0` |
| `COLUMN_EXISTS` | `dialect.columnExistsSql()` | 1: table, 2: column | `dialect.sameType(expected, actual)` |
| `PRIMARY_KEY` | `dialect.primaryKeySql()` | 1: table, 2: `check.column` | `COUNT(*) > 0` |
| `INDEX_EXISTS` | `dialect.indexExistsSql()` | 1: table, 2: index | `COUNT(*) > 0` |
| khác | — | — | ném `SQLException(UNKNOWN_CHECK_KIND + kind)` → bước `ERROR` |

Chi tiết từng nhánh:

- Gọi `rs.next()` một lần rồi đọc cột 1; kết quả boolean không được kiểm tra. Các câu COUNT
  luôn trả một row. Riêng check cột không có row thì `getString(1)` có thể ném `SQLException`
  và làm step `ERROR`; source không chuyển trường hợp đó thành assertion `FAILED`.
- `COLUMN_EXISTS` khai thiếu `data_type` → `expectedType = ""` → `sameType` trả `false`,
  message nêu kiểu thực tế. Đây là chủ ý: check cột mà không nói kiểu vẫn phải chỉ rõ kiểu
  mong đợi, tránh pass mù.
- `TABLE_EXISTS`/`PRIMARY_KEY`/`INDEX_EXISTS` dùng `expected = true`, `actual = ok` để
  hiển thị dạng boolean trên UI.
- Message nêu tên bảng/cột/index cụ thể, không nêu SQL — an toàn khi gửi sinh viên.

### `private static AssertionDetail assertion(String kind, Object expected, Object actual, boolean passed, String message)`

Factory `AssertionDetail.builder()`; `kind` trùng `check.kind` để FE nhóm theo loại.

## Walkthrough từng câu lệnh theo source

### `type()` và `execute(ctx)`

| Câu lệnh/nhánh | Tác dụng |
|---|---|
| `type()` | Trả `Constant.DbStep.TYPE_SCHEMA_CHECK` để registry định tuyến loại step. |
| `config = ctx.getConfig()` | Lấy JsonNode cấu hình; method không validate schema tại đây. |
| `connection = config.path(CONNECTION)` | Lấy object connection; nếu thiếu, các `path` sau tiếp tục cho node missing. |
| `connection.path(DB_TYPE).asString(DEFAULT_DB_TYPE)` | Lấy engine, mặc định theo constant (hiện `postgres`). |
| Cast `vars.get(DB_PORT)` sang `Integer` | Đọc cổng host từ context; giá trị null/khác kiểu không được kiểm tra trước. |
| Đọc `timeoutMs` qua `asInt(fallback)` | Thứ tự fallback: config → `ctx.timeoutMs` khác null → 30.000 ms. |
| `deadline = now + timeoutMs`; `started = now` | Tạo deadline chung trước khi bắt đầu đo duration. Mỗi check dùng chung một ngân sách, không được cấp lại toàn timeout. |
| Khởi tạo `details` | Tích lũy assertion theo thứ tự cấu hình; detail trước đó được giữ nếu check sau phát sinh SQL error/timeout. |
| `db.withConnection(config, hostPort, timeoutMs, callback)` | Mở connection trong budget truyền vào; callback đóng connection thông qua helper. |
| `dialect = db.resolve(dbType)` | Chọn dialect một lần cho tất cả check trong step. |
| `for (check : config.get(CHECKS))` | Lặp checks theo thứ tự; source không null-check `checks` hoặc validate từng phần tử trước. |
| `remaining = deadline - now` | Tính ngân sách còn lại trước mỗi check. |
| `remaining <= 0` | Ném `DbStepTimeoutException` có message `SQL_TIMEOUT_ERROR` cộng timeout gốc và `ms`; exception được catch như SQLException phía ngoài. |
| Gọi `runCheck(..., max(1, ceil(remaining/1000)))` | Làm tròn thời gian còn lại lên giây, tối thiểu 1 giây, truyền vào timeout từng statement. |
| `catch (SQLException e)` | Bắt lỗi SQL/check kind lạ/timeout và trả `ERROR`; `DbStepResults.message` chuẩn hóa message. Runtime exception do cấu hình sai không thuộc nhánh này. |
| `allMatch(AssertionDetail::isPassed)` | Tất cả check đạt thành PASSED; có ít nhất một detail false thì FAILED; danh sách rỗng cũng PASSED. |
| `buildResult(..., err=null, started)` | Tạo kết quả thường, với duration tính từ `started`. |

### `runCheck(conn, dialect, check, timeoutSeconds)`

| Câu lệnh/nhánh | Tác dụng |
|---|---|
| `kind = check.path("kind").asText()` | Đọc discriminator; thiếu thành chuỗi rỗng, method hiện dùng `asText`. |
| `switch (kind)` | Chọn SQL template do dialect cung cấp; mọi tên bảng/cột/index được truyền qua prepared-statement parameter, không nối vào SQL. |
| `prepareStatement(sql)` | Tạo statement có placeholder; mỗi nhánh tự quản lý statement/resultset bằng try-with-resources. |
| `setString(...)` | Bind tham số theo thứ tự dialect query, ngăn giá trị cấu hình thành cú pháp SQL. |
| `setQueryTimeout(timeoutSeconds)` | Đặt timeout còn lại trên statement trước execute. |
| `executeQuery()` rồi `rs.next()` | Chạy truy vấn catalog; nhánh COUNT mong một row, nhánh COLUMN_EXISTS có thể không có row nhưng source không xử lý boolean của `next()`. |
| `getInt(1) > 0` cho table/PK/index | Chuyển COUNT thành boolean `ok`; expected luôn true. |
| `getString(1)` cho column | Đọc actual data type; nếu không có row, driver có thể ném SQLException thay vì trả type null. |
| `dialect.sameType(expectedType, actualType)` | So sánh alias theo logic từng dialect; kết quả trở thành `passed`, không ném khi mismatch bình thường. |
| `yield assertion(...)` | Trả detail cho đúng một check; không short-circuit các check còn lại khi assertion chỉ fail. |
| `default` | Ném SQLException với `UNKNOWN_CHECK_KIND + kind`; outer catch chuyển cả step thành ERROR. |

### Helper `assertion(...)`

Gọi `AssertionDetail.builder()` gán `kind`, `expected`, `actual`, `passed`, `message`, sau
đó build. Hàm chỉ đóng gói giá trị caller đã tính; không tự chạy check hay biến SQL error thành assertion.
