# DbMigrationExecutor — executor-service

Nơi lưu: `docs/api/docs/executor-service/db-migration-executor.md`

Mục đích: giải thích bước `DB_MIGRATION`: chạy danh sách câu lệnh trong một transaction,
giới hạn thời gian theo deadline chung, và cảnh báo về atomicity khác nhau giữa
PostgreSQL với MySQL/MariaDB.

---

## 1. Tổng quan

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.step.impl` |
| Annotation | `@Component`, `@RequiredArgsConstructor` |
| `type()` | `Constant.DbStep.TYPE_MIGRATION` (`DB_MIGRATION`) |
| Phụ thuộc | `DbConnectionHelper`, `ObjectMapper` |

## 2. Cấu hình bước

| Trường | Ý nghĩa |
|---|---|
| `statements[]` | Danh sách câu SQL, mỗi câu có thể chứa `${var}` |
| `timeout_ms` | Ngân sách thời gian cho **toàn bộ** danh sách |
| `connection.*` | Như các bước DB khác |

## 3. Luồng `execute(ctx)`

1. Tính `timeoutMs` (config → `ctx.timeoutMs` → 30.000) và `deadline = now + timeoutMs`.
2. `db.withConnection(...)`:
   - `conn.setAutoCommit(false)`.
   - Với từng câu:
     - `remaining = deadline - now`; `<= 0` → `DbStepTimeoutException(SQL_TIMEOUT_ERROR +
       timeoutMs + "ms")`.
     - `prepareStatement(substitute(stmt))`.
     - `ps.setQueryTimeout(max(1, ceil(remaining/1000)))` — mỗi câu chỉ được dùng phần ngân
       sách còn lại.
     - `executeUpdate()`.
   - Thành công hết → `commit()`.
   - `SQLException` → `rollback()` rồi ném lại.
   - `finally`: `setAutoCommit(true)`.
3. `SQLException` → `ERROR` với `DbStepResults.message(e)` (giữ message gốc nếu là connection/
   timeout).
4. Không lỗi → `PASSED`, không assertion, không biến trích xuất.

## 4. Atomicity — điểm phải hiểu đúng

| Engine | DDL trong transaction |
|---|---|
| PostgreSQL | Atomic thật: DDL + DML cùng commit/rollback |
| MySQL, MariaDB | DDL gây **implicit commit** (`CREATE/ALTER/DROP TABLE`, `CREATE/DROP INDEX`, `TRUNCATE`, …) |

Hệ quả với MySQL: migration gồm DDL rồi một câu lỗi thì DDL đã commit vĩnh viễn,
`rollback()` không hoàn tác được, nhưng bước vẫn báo `ERROR` mà không nói rõ schema đã bị
migrate một phần. Đây là best-effort, được ghi rõ trong Javadoc (dẫn MySQL §15.3.3 và
MariaDB "SQL statements Causing an Implicit Commit").

`commit`/`rollback` không bị giới hạn bởi deadline; lock wait khi commit do server chặn
(MySQL: `innodb_lock_wait_timeout`). Deadline được kiểm tra giữa các câu; statement timeout được làm tròn lên giây và tối thiểu 1 giây nên không phải hard interrupt chính xác tại deadline.

## 5. Trường hợp biên

| Tình huống | Kết quả |
|---|---|
| `statements` rỗng | Không chạy gì, `commit()` → `PASSED` (nên tránh cấu hình rỗng) |
| Câu lỗi giữa chừng (PG) | Rollback toàn bộ → `ERROR` |
| Câu lỗi sau DDL (MySQL) | DDL đã áp dụng, `ERROR`, schema lệch một phần |
| Hết ngân sách giữa các câu | `DbStepTimeoutException` → rollback (trừ DDL MySQL) |
| Connection lỗi | `DbConnectionException` → `ERROR` với gợi ý dialect |

Xem thêm: `db-connection-helper.md`, `db-step-results.md`, `db-query-executor.md`.

---

## Chi tiết từng hàm

### `String type()`

`Constant.DbStep.TYPE_MIGRATION` (`DB_MIGRATION`).

### `GradingStepResult execute(StepContext ctx)`

| Khía cạnh | Nội dung |
|---|---|
| Input | `config.statements[]` (chuỗi SQL, có thể chứa `${var}`), `config.timeout_ms` |
| Output | `PASSED` khi mọi câu chạy xong và commit; `ERROR` khi bất kỳ câu nào lỗi |
| Assertion | không có — bước này chỉ thi hành migration, không kiểm kết quả |

1. Đọc `config`, `hostPort`, `timeoutMs`; tính `deadline = now + timeoutMs` (config →
   `ctx.timeoutMs` → 30.000) — **một** hạn chung cho toàn bộ danh sách, không phải mỗi câu.
2. Gọi `withConnection(...)`; `setAutoCommit(false)` để yêu cầu transaction JDBC.
3. Với từng `stmt` trong `config.statements`:
   - `remaining = deadline - now`; `<= 0` → `DbStepTimeoutException` (message
     `SQL_TIMEOUT_ERROR + timeoutMs`).
   - `ctx.getVariableContext().substitute(stmt.asText())`, rồi `prepareStatement` cho câu SQL đã
     thay biến.
   - `setQueryTimeout(max(1, ceil(remaining/1000)))`; làm tròn lên giây và clamp tối thiểu 1.
   - `executeUpdate()` chạy câu lệnh; số dòng cập nhật không được dùng để tạo assertion.
4. Commit sau khi toàn bộ danh sách hoàn tất; `SQLException` → `rollback()` rồi ném lại;
   `finally` gọi `setAutoCommit(true)`. Nếu rollback/reset cũng ném SQLException, lỗi cleanup
   có thể thay thế lỗi gốc.
5. Ngoài `withConnection`: `SQLException` → `ERROR` + `DbStepResults.message(e)`; thành công →
   `PASSED`. Runtime exception do config malformed không bị catch tại đây.

### Walkthrough từng câu lệnh theo source

| Câu lệnh/nhánh | Tác dụng |
|---|---|
| `type()` | Trả `Constant.DbStep.TYPE_MIGRATION` để registry chọn executor. |
| `config = ctx.getConfig()` | Lấy cấu hình step, không validate `statements` tại đây. |
| Cast `vars.get(DB_PORT)` sang `Integer` | Lấy host port từ `VariableContext`; null/sai kiểu không có guard ở method. |
| `timeoutMs = config.path(...).asInt(fallback)` | Fallback config → `ctx.timeoutMs` nếu có → 30.000 ms. |
| `deadline = currentTimeMillis() + timeoutMs` | Tạo hạn chung trước khi gọi helper; check deadline diễn ra giữa các statements, không interrupt statement đang chạy. |
| `started = currentTimeMillis()` | Mốc duration được lưu trong `GradingStepResult`. |
| `details = new ArrayList<>()` | Danh sách assertion luôn rỗng; migration không tạo assertion hoặc extracted variables. |
| `db.withConnection(config, hostPort, timeoutMs, callback)` | Mở connection dùng cấu hình/dialect và truyền timeout kết nối. |
| `conn.setAutoCommit(false)` | Tắt auto-commit trước khối `try` nội bộ; nếu chính lệnh này lỗi, lệnh `finally` bên dưới chưa được vào. |
| Vòng `for` qua `config.get(STATEMENTS)` | Duyệt nguyên thứ tự; thiếu/null hoặc node không iterable có thể gây runtime exception thay vì result ERROR. |
| Tính `remaining` và so `<= 0` | Hết budget giữa hai câu thì ném `DbStepTimeoutException` dạng SQLException. |
| `stmt.asText()` rồi `substitute(...)` | Chuyển node sang text và thay `${...}` bằng VariableContext trước khi prepare. |
| `conn.prepareStatement(sql)` | Tạo statement từ SQL; không bind parameter riêng vì biến đã được nội suy thành chuỗi. |
| `ps.setQueryTimeout(max(1, ceil(remaining/1000.0)))` | Đặt timeout của JDBC driver; clamp tối thiểu 1 giây có thể dài hơn thời gian còn lại, và chỉ driver mới quyết định mức tuân thủ. |
| `ps.executeUpdate()` | Thi hành statement và bỏ qua số dòng ảnh hưởng; câu query trả ResultSet không phải dạng được hỗ trợ ở đây. |
| Try-with-resources của `PreparedStatement` | Đóng statement sau mỗi câu, kể cả khi execute phát sinh SQLException. |
| `conn.commit()` | Chỉ chạy sau khi vòng lặp hết bình thường; lệnh commit không được kiểm tra deadline. |
| `catch (SQLException e)` trong callback | Gọi rollback rồi rethrow để helper/outer catch nhận lỗi; nếu rollback lỗi, SQLException cleanup có thể thay thế lỗi ban đầu. |
| `finally { conn.setAutoCommit(true); }` | Thử bật lại auto-commit khi đã vào khối try; SQLException ở cleanup có thể che lỗi trước đó. |
| `catch (SQLException e)` ngoài cùng | Tạo `GradingStepResult(ERROR)` với message đã chuẩn hóa bởi `DbStepResults.message`. Runtime exception không được bắt tại executor này. |
| Return cuối | Nếu helper hoàn tất không exception, tạo `PASSED`, `details` rỗng và `err=null` (bao gồm danh sách statements rỗng). |

### Giới hạn đã biết

PostgreSQL: DDL transactional nên rollback thật sự hoàn nguyên. MySQL/MariaDB: DDL
(`CREATE/ALTER/DROP TABLE`, `CREATE/DROP INDEX`, `TRUNCATE`) gây implicit commit — rollback
không hoàn nguyên được, schema có thể đã migrate một phần dù bước báo `ERROR` (MySQL
§15.3.3). Deadline chỉ được kiểm tra giữa các câu; query timeout làm tròn lên giây, tối thiểu
1 giây. `commit`/`rollback` không bị chặn bởi budget; lock wait lúc commit do server giới hạn
(`innodb_lock_wait_timeout`).
