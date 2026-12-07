# DbSandboxService — executor-service

Nơi lưu: `docs/api/docs/executor-service/db-sandbox-service.md`

Mục đích: giải thích cách reset database của sinh viên giữa các plan (drop + create), vì
sao phải nối vào database hệ thống, và xử lý riêng của PostgreSQL.

---

## 1. Tổng quan

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.db` |
| Annotation | `@Component` |
| Phụ thuộc | `DbConnectionHelper`, Jackson `ObjectMapper` |
| Ai gọi | `GradingOrchestrator` sau mỗi plan, trước plan kế tiếp |

Mục tiêu: mỗi plan bắt đầu với DB sạch, không thấy dữ liệu plan trước để lại. Container
app + DB vẫn sống suốt job; chỉ nội dung DB bị reset.

## 2. `resetDatabase(JsonNode connectionConfig, Integer hostPort)`

| Khía cạnh | Nội dung |
|---|---|
| Input | Khối cấu hình connection của bài nộp, cổng host của DB |
| Output | Không (void) |
| Lỗi | `RuntimeException` bọc `SQLException` với message nêu tên database |

### Luồng

1. Đọc `connection.database`; rỗng/blank → **no-op** (bài không dùng DB).
2. Đọc `connection.db_type`, mặc định `postgres`.
3. `buildSystemConfig`: copy khối `connection`, thay `database` bằng DB hệ thống
   (`postgres` cho PG, `mysql` cho MySQL/MariaDB), bọc lại thành `{"connection": {...}}`.
4. `db.withConnection(systemConfig, hostPort, RESET_TIMEOUT_MS, ...)`:
   - Với PostgreSQL: chạy `PG_TERMINATE_CONNECTIONS` trước, vì còn connection đang mở
     (app sinh viên) thì `DROP DATABASE` sẽ fail.
   - `DROP DATABASE` rồi `CREATE DATABASE` theo dialect.
5. Bọc `SQLException` thành `RuntimeException` để orchestrator fail job với thông điệp rõ.

### Vì sao nối vào DB hệ thống

Không thể `DROP DATABASE` đang là database hiện tại của connection. Nối vào `postgres`/
`mysql` rồi drop DB đích là cách duy nhất qua JDBC thuần.

## 3. SQL theo dialect

| db_type | DROP | CREATE |
|---|---|---|
| `mysql`, `mariadb` | `MYSQL_DROP_DB` | `MYSQL_CREATE_DB` |
| còn lại | `PG_DROP_DB` | `PG_CREATE_DB` |

Chuỗi SQL nằm trong `Constant.DbSandbox`, có `.formatted(database)`.

## 4. Trường hợp biên

| Tình huống | Hành vi |
|---|---|
| Không khai `database` | Bỏ qua, không lỗi |
| `db_type` lạ | Rơi vào nhánh mặc định PG |
| DB đang có connection mở (PG) | Đã terminate trước khi drop |
| Timeout/reset lỗi | `RuntimeException` → job `FAILED` |
| Tên database chứa ký tự lạ | Executor không validate target name trước khi nội suy vào SQL DROP/CREATE; `requireSafeDatabase` chỉ kiểm tra tên system database dùng trong JDBC URL. Luồng course-service hiện validate `connection.database` bằng `[A-Za-z0-9_$]+`, nhưng executor dựa vào validation upstream. |

## 5. Liên kết

- `DbConnectionHelper.withConnection` — xem `db-connection-helper.md`.
- Gọi trong `GradingOrchestrator` giữa các plan — xem `grading-orchestrator.md`.
- Hằng số: `Constant.DbSandbox` (`RESET_TIMEOUT_MS`, `PG_TERMINATE_CONNECTIONS`, …).

---

## Chi tiết từng hàm

### `DbSandboxService(DbConnectionHelper db, ObjectMapper mapper)`

Lưu hai phụ thuộc; `mapper` là Jackson 3 dùng để deep-copy block `connection`.

### `void resetDatabase(JsonNode connectionConfig, Integer hostPort)`

| Khía cạnh | Nội dung |
|---|---|
| Input | config bước + port DB |
| Output | không (void) |
| No-op | `connection.database` rỗng/blank — không có gì để reset |
| Lỗi | mọi `SQLException` bọc `RuntimeException("DB sandbox reset failed for database 'x': ...")` |

1. Đọc `database`, `db_type` (mặc định `postgres`).
2. `withConnection(buildSystemConfig(...), hostPort, RESET_TIMEOUT_MS, action)`.
3. Trong action: PostgreSQL chạy `pg_terminate_backend` cho mọi kết nối tới DB đích trước
   (nếu không, `DROP DATABASE` fail vì còn session); MySQL/MariaDB bỏ qua bước này.
4. `DROP DATABASE` (nếu tồn tại) rồi `CREATE DATABASE` — thứ tự cố định để DB trắng.
5. Lỗi SQL → RuntimeException để orchestrator fail job với thông điệp rõ, thay vì lỗi
   assertion khó hiểu sau đó.

### `JsonNode buildSystemConfig(JsonNode connectionConfig, String dbType)`

Tạo `{"connection": {...}}` mới: deep-copy từng field của block gốc rồi ghi đè `database`
bằng DB hệ thống (`mysql` cho MySQL/MariaDB, `postgres` cho phần còn lại). Nhờ vậy kết nối
để DROP/CREATE không trỏ vào chính DB đang bị xoá. Bản gốc không bị sửa.

### `String getDropSql(String dbType, String database)`

`switch`: MySQL/MariaDB → `MYSQL_DROP_DB`, còn lại → `PG_DROP_DB`; `formatted(database)`.
Target `database` không được `requireSafeDatabase` kiểm tra tại đây: JDBC URL của callback
được dựng từ system database sau khi `buildSystemConfig` thay thế field này. Target được
nội suy thẳng vào SQL, nên executor phụ thuộc vào validation `[A-Za-z0-9_$]+` upstream; gọi
helper trực tiếp với chuỗi không hợp lệ có thể tạo SQL không an toàn.

### `String getCreateSql(String dbType, String database)`

Tương tự với `MYSQL_CREATE_DB` / `PG_CREATE_DB`, giữ nguyên charset/collation mặc định của
image. Luôn chạy ngay sau DROP trong cùng action.

## Walkthrough từng câu lệnh theo source

### Constructor và `resetDatabase(connectionConfig, hostPort)`

| Câu lệnh/nhánh | Tác dụng |
|---|---|
| Constructor gán `db`, `mapper` | Giữ helper JDBC và Jackson mapper làm dependency; class không dùng Lombok-generated constructor. |
| `connBlock = connectionConfig.path(CONNECTION)` | Lấy phần connection từ config; input null không có guard. |
| `database = ...asString("")` | Đọc DB target, thiếu/null chuyển thành chuỗi rỗng. |
| `database.isBlank()` | Blank trả về ngay, không mở kết nối hoặc ghi log. |
| Đọc `dbType` với `DEFAULT_DB_TYPE` | Thiếu key dùng postgres; giá trị hiện có không được normalize ở executor. |
| `buildSystemConfig(connectionConfig, dbType)` | Tạo copy độc lập và đổi DB đích sang database hệ thống để có thể drop target. |
| `db.withConnection(...RESET_TIMEOUT_MS, callback)` | Mở kết nối vào system database bằng hostPort và timeout cố định. Target DB không phải database của JDBC session. |
| `conn.createStatement()` | Tạo statement dùng cho các lệnh quản trị; try-with-resources sẽ đóng. |
| Nếu `"postgres".equals(dbType)` | Chỉ literal postgres mới chạy `PG_TERMINATE_CONNECTIONS`; mariadb/mysql bỏ qua. |
| `stmt.execute(PG_TERMINATE_CONNECTIONS.formatted(database))` | Nội suy target name vào câu kết thúc session PostgreSQL; không dùng bind parameter. |
| `stmt.execute(getDropSql(...))` | Drop database nếu tồn tại theo template dialect. |
| `stmt.execute(getCreateSql(...))` | Tạo database trắng ngay sau drop; không có transaction bao quanh hai lệnh. |
| `catch (SQLException e)` | Bọc thành `RuntimeException` có tên target database và giữ cause; lỗi runtime khác không bị catch. |

### `buildSystemConfig(connectionConfig, dbType)`

| Câu lệnh | Tác dụng |
|---|---|
| `switch (dbType)` | `mysql`/`mariadb` chọn `MYSQL_SYSTEM_DB`; mọi giá trị khác chọn `PG_SYSTEM_DB`. |
| `conn = connectionConfig.path(CONNECTION)` | Lấy node cần copy. |
| `mapper.createObjectNode()` | Tạo object mới, không mutate input. |
| `conn.properties().forEach(...)` | Deep-copy từng field, gồm cả credential và field không nhận diện. |
| `copy.put(DATABASE, systemDb)` | Ghi đè database cũ để URL trỏ tới system DB. Đây là lý do target DB không đi qua validation URL của `DbDialect`. |
| Tạo outer ObjectNode và set CONNECTION | Định dạng lại JSON thành root config mà `DbConnectionHelper` nhận. |

### `getDropSql(...)` và `getCreateSql(...)`

Cả hai dùng switch chính xác trên string `dbType`: `mysql`/`mariadb` chọn template MySQL;
nhánh còn lại chọn PostgreSQL. `.formatted(database)` nội suy target trực tiếp, không kiểm
tra tên ở hai helper. Do đó an toàn dựa trên `StepConfigValidator` của course-service khi
config đi qua luồng CRUD/validate thông thường; executor không lặp lại kiểm tra này.
