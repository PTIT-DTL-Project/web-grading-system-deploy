# Phụ Lục Cấu Hình Toàn Diện: Tất Cả Tùy Chọn Trong Hệ Thống Chấm Bài

> **Status:** Canonical reference for every configurable option in the grading pipeline
> **Scope:** Assignment config, test plan config, test step config, assertion config, extract config, executor service properties, HTTP client config, scoring config, deployment config
> **Audience:** Lecturers configuring assignments, developers modifying grading engine, DevOps deploying services
> **Related:** `grading-full-flow.md` (full flow explanation) · `http-test-plan-config.md` (technical schema) · `http-grading-execution-plan.md` (execution details)

---

## Mục Lục

1. [Assignment-Level Config](#1-assignment-level-config)
2. [Test Plan Config](#2-test-plan-config)
3. [Test Step Config](#3-test-step-config)
4. [Assertion Config](#4-assertion-config)
5. [Extract Config](#5-extract-config)
6. [GraderConfig DTO (Internal)](#6-graderconfig-dto-internal)
7. [Executor Service Properties](#7-executor-service-properties)
8. [HTTP Client Config](#8-http-client-config)
9. [Variable Resolution](#9-variable-resolution)
10. [Scoring Formula](#10-scoring-formula)
11. [Deployment Config](#11-deployment-config)
12. [Docker Compose Template](#12-docker-compose-template)
13. [Bảng Tổng Hợp](#13-bảng-tổng-hợp)
14. [Frontend Configuration UI](#14-frontend-configuration-ui)
15. [DB Isolation Sandbox](#15-db-isolation-sandbox)
16. [Dry-Run Mode](#16-dry-run-mode)

---

## 1. Assignment-Level Config

Cấu hình ở cấp **Assignment** — do giảng viên thiết lập khi tạo đề bài.

### 1.1 Các Trường Của Assignment

| Trường | Kiểu | Bắt buộc | Mô tả | Ví dụ |
|--------|------|----------|--------|-------|
| `title` | String | ✅ | Tên đề bài hiển thị cho giảng viên và SV | `"Bài tập quản lý sách"` |
| `description` | String | ❌ | Mô tả chi tiết yêu cầu | `"Tạo CRUD sách với REST API"` |
| `graderConfig` | GraderConfig | ✅ | Cấu hình chấm (xem mục 6) | (xem bên dưới) |
| `plans` | List\<Plan\> | ✅ | Danh sách kế hoạch chấm | (xem mục 2) |

### 1.2 Các Loại Grading Strategy

| Strategy | Mô tả | Docker Compose |
|----------|--------|----------------|
| `STUDENT_DOCKER_COMPOSE` | Sinh viên cung cấp app qua Docker Compose | Cần dockerComposeTemplate |
| (Future: `INLINE_CODE`) | Sinh viên nộp code, executor build & run | Không cần template |

---

## 2. Test Plan Config

Plan là nhóm các bước chấm, có trọng số trong scoring.

### 2.1 Các Trường Của Plan

| Trường | Kiểu | Bắt buộc | Mặc định | Mô tả | Ví dụ |
|--------|------|----------|----------|--------|-------|
| `id` | UUID | ✅ | — | Định danh duy nhất của plan | `"550e8400-e29b-41d4-a716-446655440000"` |
| `name` | String | ✅ | — | Tên plan (cho người đọc) | `"grade-books"` |
| `description` | String | ❌ | `""` | Mô tả plan | `"Kiểm tra CRUD sách"` |
| `sequenceOrder` | int | ✅ | — | Thứ tự chạy (nếu nhiều plan) | `1` |
| `weight` | int | ✅ | `1` | Trọng số plan trong tính điểm | `1` |
| `steps` | List\<Step\> | ✅ | — | Danh sách các bước | (xem mục 3) |

### 2.2 Kế Hoạch Chấm Nhiều Plan

Khi 1 assignment có nhiều plan, các plan chạy theo `sequenceOrder`. Plan đầu tiên FAIL → plan sau KHÔNG chạy.

```
Plan 1 (sequenceOrder=1, weight=1): 6 steps → PASSED
Plan 2 (sequenceOrder=2, weight=1): 4 steps → NOT RUN (vì plan 1 đã fail ở bước 3)
```

---

## 3. Test Step Config

Step là một HTTP request đơn lẻ trong plan. Xem [grading-full-flow.md §4.2](#422-test-step--tất-cả-các-trường-cấu-hình) cho giải thích chi tiết từng trường.

### 3.1 Bảng Tổng Hợp Các Trường Step

| Trường | Kiểu | Bắt buộc | Mặc định | Mô tả |
|--------|------|----------|----------|--------|
| `method` | String | ✅ | — | HTTP method: GET, POST, PUT, PATCH, DELETE |
| `path` | String | ✅ | — | URL path (có thể chứa `${var}`) |
| `expected_status` | int | ❌ | — | HTTP status mong đợi (khuyến khích dùng) |
| `extract` | List\<Extract\> | ❌ | `[]` | Trích xuất biến từ response |
| `assertions` | List\<Assertion\> | ❌ | `[]` | Điều kiện kiểm tra response |
| `data` | List\<Object\> | ❌ | `[]` | Danh sách dữ liệu lặp (data-driven), mỗi bản ghi chạy 1 lần step |
| `required` | boolean | ❌ | `false` | FAIL step → plan dừng? |
| `timeoutMs` | long | ❌ | Từ config toàn cục | Timeout HTTP request (ms) |

### 3.2 Các Giá Trị Hợp Lệ Của `method`

| Giá trị | Ý nghĩa | Ví dụ |
|---------|----------|-------|
| `GET` | Lấy dữ liệu | `/api/v1/books` |
| `POST` | Tạo mới | `/api/v1/books` |
| `PUT` | Cập nhật toàn bộ | `/api/v1/books/123` |
| `PATCH` | Cập nhật một phần | `/api/v1/books/123` |
| `DELETE` | Xóa | `/api/v1/books/123` |

> **`timeoutMs` cross-cutting:** DB steps (`DB_QUERY`, `DB_SCHEMA_CHECK`, `DB_MIGRATION`) cũng đọc `timeoutMs` từ **step config** (`"timeoutMs": <ms>`), fallback vào `ctx.timeoutMs()` (giống HTTP). Xem `Constant.DbStep.TIMEOUT_MS`. Toàn bộ danh sách `statements[]` / `checks[]` chia một budget đó, không phải mỗi item.

### 3.3 Các Giá Trị Hợp Lệ Của `expected_status`

| Giá trị | Ý nghĩa | Thường dùng khi |
|---------|----------|-----------------|
| `200` | OK | GET, PUT, PATCH thành công |
| `201` | Created | POST tạo mới thành công |
| `204` | No Content | DELETE thành công |
| `400` | Bad Request | Dữ liệu không hợp lệ |
| `404` | Not Found | Tài nguyên không tồn tại |

### 3.4 Ví Dụ Full Step

```json
{
  "method": "POST",
  "path": "/api/v1/books",
  "expected_status": 201,
  "extract": [
    { "name": "bookId", "from": "response_body", "expression": "$.id" }
  ],
  "assertions": [
    { "kind": "STATUS", "equals": 201 },
    { "kind": "JSON_PATH", "path": "$.id", "exists": true },
    { "kind": "CONTAINS", "text": "Test Book" }
  ],
  "required": true,
  "timeoutMs": 5000
}
```

### 3.5 Vòng Lặp Dữ Liệu (Data-Driven Loop)

Step có thể chạy nhiều lần với dữ liệu khác nhau qua khối `data[]`. Mỗi bản ghi trong `data[]` sẽ sinh ra 1 lần thực thi step, với các trường trong bản ghi được substitute vào `${...}` trong path/body/query_params/headers. Biến `${index}` (chỉ số bắt đầu từ 0) cũng có sẵn.

Ví dụ: tạo 4 sách khác nhau trong 1 step, extract ra `bookId_0`, `bookId_1`, ... để bước sau dùng:

```json
{
  "method": "POST",
  "path": "/api/v1/books",
  "data": [
    {"title": "Sách A", "year": 1941},
    {"title": "Sách B", "year": 1950},
    {"title": "Sách C", "year": 1960},
    {"title": "Dế Mèn Phiêu Lưu Ký", "year": 1941}
  ],
  "body": {"title": "${title}", "author": "Tô Hoài", "year": ${year}},
  "expected_status": 201,
  "extract": [
    { "name": "bookId_${index}", "from": "response_body", "expression": "$.id" }
  ]
}
```

**Giới hạn an toàn (Loop Safety Governor):**
- Validator từ chối `data[]` inline vượt quá 10 phần tử (400 lúc lưu step).
- Runtime cắt bớt (truncate) nếu mảng biến danh sách truyền vào vượt quá 20 phần tử, tránh crash executor khi sinh viên trả mảng lớn.

### 3.6 DB Steps (`DB_QUERY` / `DB_SCHEMA_CHECK` / `DB_MIGRATION`) — block `connection`

Ba step type DB dùng chung block `connection` để kết nối vào DB trong docker-compose của sinh viên.
Chi tiết: [design-db-v1.0.md §2.3](design-db-v1.0.md).

| Trường | Kiểu | Bắt buộc | Mặc định | Mô tả |
|--------|------|----------|----------|--------|
| `db_type` | String | ❌ | `postgres` | Engine: `postgres` \| `mysql` \| `mariadb` (không phân biệt hoa thường) — chọn JDBC dialect (`DbDialectRegistry` trong executor). `mariadb` = alias của `mysql` (wire-compatible). Giá trị khác → 400 lúc lưu step |
| `db_service` | String | ✅ (thực tế) | — (không có mặc định) | Tên service DB **đúng key trong `docker-compose.yml`**. Executor publish cổng của service này ra host để bước DB kết nối. Bỏ trống → không publish cổng → bước DB lỗi kết nối |
| `db_port` | int | ❌ | Theo engine: 5432 / 3306 | Port DB nghe trong container |
| `database` | String | **✅** | — | Tên database (**bắt buộc**) |
| `username` | String | **✅** | — | Tài khoản (**bắt buộc**) |
| `password` | String | **✅** | — | Mật khẩu (**bắt buộc**) |

```json
{
  "connection": {
    "db_type": "mysql",
    "db_service": "db",
    "database": "bookstore",
    "username": "root",
    "password": "root"
  },
  "query": "SELECT title FROM books"
}
```

Lưu ý multi-DBMS:
- Dialect quyết định URL JDBC + SQL kiểm tra schema engine-specific (`service/db/` trong executor-service). SQL của `DB_QUERY`/`DB_MIGRATION` do giảng viên viết → tự chịu đặc thù engine.
- Driver nạp sẵn: `org.postgresql:postgresql` + `com.mysql:mysql-connector-j` (mysql/mariadb) — scope `runtime`.
- Validation hai tầng: `StepConfigValidator` (course-service) chặn `db_type` lạ lúc lưu; executor fail-fast lúc chấm (legacy rows) trước khi cấp port.
- DB executors are **built and registered** in `StepRegistry`: `DB_QUERY`, `DB_SCHEMA_CHECK`, `DB_MIGRATION` now resolve to real executors (previously `UNKNOWN_STEP_TYPE` → `FAILED`). Connection failures wrap with `Constant.Message.Db` dialect hint; lecturer SQL errors wrap with `Constant.Message.Db.SQL_EXECUTION_ERROR`. Each executor runs inside the existing `runSteps` wrapper (after compose boot); a separate grading-time gate (`ENSURE_IMAGES`, UC-13 Step 2) ensures declared images before boot.
  - **`DB_MIGRATION` atomicity is engine-dependent:** PostgreSQL honours the "commit-all-or-rollback-all" guarantee for both DDL and DML. MySQL and MariaDB force an implicit commit on DDL statements (`CREATE/ALTER/DROP TABLE`, `CREATE/DROP INDEX`, `TRUNCATE` — MySQL §15.3.3, MariaDB "SQL statements Causing an Implicit Commit"), so a DDL migration followed by a failing statement is best-effort: the DDL is already durably applied, `rollback()` has nothing to undo, and the step reports `ERROR` without indicating the schema is partially migrated. A lecturer on MySQL/MariaDB should keep DDL and DML in separate steps or expect this behaviour.

#### 3.6.1 `DB_MIGRATION` — Chuẩn Hóa/Seed Dữ Liệu Trước Khi Chấm

**Trường config:**

| Trường | Kiểu | Bắt buộc | Mặc định | Mô tả |
|--------|------|----------|----------|-------|
| `statements` | String[] | ✅ | — | Mảng câu SQL chạy tuần tự; mỗi phần tử là 1 string khác rỗng. Không được trống |
| `timeoutMs` | int | ❌ | 30000 (hoặc timeout của job) | Ngân sách thời gian cho toàn bộ các statement |

**Cách chạy:** mỗi statement được thay biến (`${bookId_0}`, `${$FAKER_EMAIL}`, `${$UUID}`…) rồi `executeUpdate()` lần lượt **trong 1 transaction** — PostgreSQL commit-all-or-rollback-all; MySQL/MariaDB auto-commit DDL (xem lưu ý atomicity ở trên). Step **PASSED khi tất cả statement chạy hết không lỗi** — không có assertions, không có `expected`.

**Ví dụ 1 — Reset + seed dữ liệu trước khi sinh viên nộp bài chấm lại:**

```json
{
  "connection": {
    "db_type": "postgres",
    "db_service": "db",
    "database": "bookstore",
    "username": "root",
    "password": "root"
  },
  "timeoutMs": 20000,
  "statements": [
    "DELETE FROM order_items WHERE order_id IN (SELECT id FROM orders)",
    "DELETE FROM orders",
    "DELETE FROM books",
    "INSERT INTO books (title, author, year, price) VALUES ('Lap trinh Java', 'GV002', 2024, 150000)",
    "INSERT INTO books (title, author, year, price) VALUES ('${$FAKER_BOOK_TITLE}', 'Unknown', 2020, 99000)"
  ]
}
```

**Ví dụ 2 — Thêm cột mới để ép sinh viên phải nâng cấp schema (dùng chung docker-compose database):**

```json
{
  "connection": { "db_type": "mysql", "db_service": "db", "database": "bookstore", "username": "root", "password": "root" },
  "statements": [
    "ALTER TABLE books ADD COLUMN isbn VARCHAR(20) NULL",
    "UPDATE books SET isbn = CONCAT('ISBN-', LPAD(id, 4, '0'))"
  ]
}
```

**Lưu ý:**
- Dùng `${$UUID}` / `${$TIMESTAMP}` trong INSERT khi muốn dữ liệu seed khác nhau giữa các lượt chấm (tránh unique constraint).
- Khuyến nghị tách DDL và DML thành 2 step `DB_MIGRATION` riêng nếu dùng MySQL/MariaDB (do implicit commit).
- statements là **SQL của giảng viên** — khi sinh viên xem plan qua API, trường này bị ẩn (sanitize); sinh viên chỉ biết "có bước migration" chứ không thấy SQL.

#### 3.6.2 `DB_QUERY` — Kiểm Tra Dữ Liệu Bằng SQL

**Trường config:**

| Trường | Kiểu | Bắt buộc | Mặc định | Mô tả |
|--------|------|----------|----------|-------|
| `query` | String | ✅ | — | Câu SQL (thường là `SELECT`), được thay biến rồi `executeQuery()` |
| `expected` | Object | ❌ | — | Đối tượng kỳ vọng: `row_count` (int), `columns` (String[] tên cột). Bỏ qua nếu không có |
| `timeoutMs` | int | ❌ | 30000 | Timeout truy vấn |

**Cách chạy:** thay biến vào `query` → mở JDBC connection → `executeQuery()` → **chỉ đếm số dòng + đọc metadata tên cột** (không đọc giá trị từng dòng, không gắn dữ liệu vào kết quả) → so với `expected` (có khai báo trường nào mới so trường đó; không có `expected` → chỉ PASSED khi SQL chạy không lỗi).

**Ví dụ 1 — Kiểm tra số dòng và cột sau khi API tạo sách:**

```json
{
  "connection": {
    "db_type": "postgres",
    "db_service": "db",
    "database": "bookstore",
    "username": "root",
    "password": "root"
  },
  "query": "SELECT id, title, author, price FROM books WHERE id = ${bookId_0}",
  "expected": {
    "row_count": 1,
    "columns": ["id", "title", "author", "price"]
  }
}
```

**Ví dụ 2 — Đếm số dòng sinh ra từ loop `data[]`:**

```json
{
  "connection": { "db_type": "postgres", "db_service": "db", "database": "bookstore", "username": "root", "password": "root" },
  "query": "SELECT title FROM books WHERE author = 'Tô Hoài'",
  "expected": { "row_count": 4 }
}
```

**Ví dụ 3 — Chỉ chạy SQL (không so kỳ vọng), dùng làm tiền đề cho bước sau:**

```json
{
  "connection": { "db_type": "mysql", "db_service": "db", "database": "bookstore", "username": "root", "password": "root" },
  "query": "SELECT MAX(year) FROM books"
}
```

**Lưu ý:**
- Chỉ có `row_count` + tên cột được so khớp — không thể assert giá trị từng ô dữ liệu (thiết kế để không rò rỉ dữ liệu chấm). Muốn kiểm tra giá trị cụ thể, làm qua HTTP API + assertions.
- `expected.columns` so theo **tên cột trả về** (column label), đúng thứ tự như khai báo, so sánh không phân biệt hoa thường (viết `ID` hay `id` đều khớp với `id`).
- `${bookId_0}` ở ví dụ 1 là biến extract từ bước HTTP trước — đúng cơ chế substitute như `path`/`body` của HTTP step.
- `query` là SQL của giảng viên — bị ẩn khi sinh viên xem plan (sanitize); sinh viên chỉ thấy `expected` để biết dữ liệu phải có.

#### 3.6.3 `DB_SCHEMA_CHECK` — Kiểm Tra Cấu Trúc CSDL

**Trường config:**

| Trường | Kiểu | Bắt buộc | Mô tả |
|--------|------|----------|-------|
| `checks` | Object[] | ✅ | Mảng check, không được rỗng; mỗi phần tử có `kind` + các trường tùy kind |
| `timeoutMs` | int | ❌ | Timeout cho toàn bộ checks |

**Bốn kind hợp lệ (validate lúc lưu — kind lạ bị chặn):**

| `kind` | Trường bắt buộc | Kiểm tra gì |
|--------|-----------------|-------------|
| `TABLE_EXISTS` | `table_name` | Bảng tồn tại |
| `COLUMN_EXISTS` | `table_name`, `column_name`, `data_type` | Cột tồn tại **và đúng kiểu dữ liệu** — so sánh sau chuẩn hóa, không phân biệt hoa thường (`varchar` ≡ `character varying`) |
| `INDEX_EXISTS` | `index_name`, `table_name` | Index tồn tại trên bảng |
| `PRIMARY_KEY` | `table_name`, `column` | Cột là khóa chính (⚠️ tên trường là `column`, **không phải** `column_name`) |

**Cách chạy:** executor tự dịch từng check thành truy vấn engine-specific (`information_schema` / `pg_constraint` cho postgres; engine khác theo `DbDialect`) — **giảng viên không viết SQL nào cho bước này**. Mỗi check trả PASSED/FAILED riêng trong `details`; có 1 check FAILED → step FAILED.

**Ví dụ — Ép sinh viên tạo đúng schema (bảng, kiểu cột, PK, index):**

```json
{
  "connection": {
    "db_type": "postgres",
    "db_service": "db",
    "database": "bookstore",
    "username": "root",
    "password": "root"
  },
  "timeoutMs": 15000,
  "checks": [
    { "kind": "TABLE_EXISTS", "table_name": "books" },
    { "kind": "TABLE_EXISTS", "table_name": "orders" },
    { "kind": "COLUMN_EXISTS", "table_name": "books", "column_name": "title", "data_type": "varchar" },
    { "kind": "COLUMN_EXISTS", "table_name": "books", "column_name": "price", "data_type": "numeric" },
    { "kind": "PRIMARY_KEY", "table_name": "books", "column": "id" },
    { "kind": "INDEX_EXISTS", "table_name": "books", "index_name": "idx_books_author" }
  ]
}
```

**Lưu ý:**
- Vì executor tự sinh SQL, toàn bộ `checks` **hiển thị nguyên vẹn cho sinh viên** khi xem plan — đây chính là "đáp án cấu trúc" sinh viên được biết để implement (khác với `query`/`statements` bị ẩn).
- `data_type` nên viết theo tên chuẩn ngắn (`varchar`, `integer`, `numeric`, `timestamp`) — executor tự chuẩn hóa so với tên dài của engine.
- Không có `connection`-less variant: mọi check đều chạy trên DB trong docker-compose của sinh viên đã publish port.

#### 3.6.4 Combo End-to-End: Migration → API → Query → Schema Check

Thứ tự điển hình của một plan có DB (3.6.1–3.6.3 ghép với HTTP step):

| # | Step type | Config cốt lõi | Vai trò |
|---|-----------|----------------|---------|
| 1 | `DB_MIGRATION` | `statements[]` DROP/INSERT seed | Dọn + tạo dữ liệu đầu vào |
| 2 | `HTTP_REQUEST` | POST `/api/v1/books` + `extract` `bookId_0` | Sinh viên implement đúng API, lấy biến |
| 3 | `DB_QUERY` | `query` SELECT WHERE id = `${bookId_0}` + `expected.row_count: 1` | Xác nhận API **ghi đúng xuống DB** (không chỉ trả 200) |
| 4 | `DB_SCHEMA_CHECK` | `checks[]` bảng/cột/PK/index | Xác nhận cấu trúc CSDL đúng chuẩn giảng viên đặt ra |

Nếu bước 2 trả `201 Created` nhưng không ghi dòng nào vào DB, bước 3 FAILED với `row_count expected 1, actual 0` — đây là lý do plan chấm bài thực hành luôn kèm DB steps thay vì chỉ assertions HTTP.

### 3.7 Ví Dụ Toàn Bộ Cấu Hình Phức Tức Nhất

Kịch bản: **giảng viên muốn kiểm thử API quản lý sách có filter/search, yêu cầu đăng nhập trước, và phải tạo dữ liệu trước khi filter.** Config dưới đây kết hợp hầu hết tính năng Phase 1: login lấy token, tạo 4 sách khác nhau qua `data[]`, extract toàn bộ danh sách (`as: "json"`), extract với `fallback`, filter search, kiểm tra độ dài mảng, kiểm tra giá trị lớn hơn, kiểm tra định dạng regex, và `any_of` cho định dạng ngày linh hoạt.

```json
{
  "method": "POST",
  "path": "/api/v1/auth/login",
  "body": {"username": "lecturer", "password": "secret"},
  "expected_status": 200,
  "extract": [
    { "name": "accessToken", "from": "response_body", "expression": "$.accessToken" }
  ]
}
```

```json
{
  "method": "POST",
  "path": "/api/v1/books",
  "headers": {"Authorization": "Bearer ${accessToken}"},
  "data": [
    {"title": "Sách A", "year": 1941, "price": 100},
    {"title": "Sách B", "year": 1950, "price": 150},
    {"title": "Sách C", "year": 1960, "price": 200},
    {"title": "Dế Mèn Phiêu Lưu Ký", "year": 1941, "price": 120}
  ],
  "body": {"title": "${title}", "author": "Tô Hoài", "year": ${year}, "price": ${price}},
  "expected_status": 201,
  "extract": [
    { "name": "bookId_${index}", "from": "response_body", "expression": "$.id" },
    { "name": "wholeList", "from": "response_body", "expression": "$", "as": "json", "fallback": "[]" }
  ]
}
```

```json
{
  "method": "GET",
  "path": "/api/v1/books",
  "headers": {"Authorization": "Bearer ${accessToken}"},
  "query_params": {"title": "Dế Mèn"},
  "expected_status": 200,
  "assertions": [
    { "kind": "status", "equals": 200 },
    { "kind": "array_length", "path": "$", "equals": 1 },
    { "kind": "contains_item", "path": "$[*].title", "equals": "Dế Mèn Phiêu Lưu Ký" },
    { "kind": "greater_than", "path": "$[0].price", "value": 100 },
    { "kind": "matches_regex", "path": "$[0].isbn", "pattern": "^ISBN-\\d{4}$" },
    { "kind": "any_of", "assertions": [
      { "kind": "matches_regex", "path": "$[0].published_date", "pattern": "^\\d{4}-\\d{2}-\\d{2}$" },
      { "kind": "matches_regex", "path": "$[0].published_date", "pattern": "^\\d{2}/\\d{2}/\\d{4}$" }
    ]}
  ]
}
```

**Giải thích luồng chạy:**

| Bước | Hành động | Kết quả lưu biến |
|------|-----------|------------------|
| 1 | POST `/api/v1/auth/login` | `accessToken` = token JWT từ response |
| 2 | POST `/api/v1/books` ×4 (qua `data[]`) | `bookId_0`…`bookId_3`, `wholeList` = chuỗi JSON toàn bộ danh sách |
| 3 | GET `/api/v1/books?title=D%E1%BB%89%20M%C3%A8n` + header `Authorization: Bearer ${accessToken}` | Kiểm tra filter trả về đúng 1 cuốn, giá trị lớn hơn 100, ISBN khớp regex, ngày xuất bản khớp 1 trong 2 định dạng |

**Lưu ý:**
- `accessToken` từ bước 1 được dùng lại ở bước 2 và 3 qua `${accessToken}` trong header.
- `bookId_${index}` tạo ra 4 biến riêng biệt (mỗi lần lặp một giá trị), bước sau có thể dùng `${bookId_0}`…`${bookId_3}`.
- `wholeList` lưu toàn bộ mảng JSON (do `as: "json"`), có thể dùng `${wholeList}` trong bước sau để xem danh sách đầy đủ.
- Nếu bước 3 trả về mảng rỗng, `array_length` = 0 → FAILED (không crash job).
- `any_of` chỉ cần 1 trong 2 định dạng ngày khớp → PASSED, giúp sinh viên linh hoạt về định dạng ngày.

---

## 4. Assertion Config

### 4.1 Bảng Tổng Hợp Các Loại Assertion

| Kind | Cấu hình | Kiểm tra gì | Ví dụ |
|------|----------|--------------|--------|
| `status` | `{ "kind": "status", "equals": 200 }` | HTTP status code | So sánh actual == expected |
| `contains` | `{ "kind": "contains", "text": "hello" }` | Substring trong response body | actualBody.contains(text) |
| `json_path` | `{ "kind": "json_path", "path": "$.id", "exists": true }` | Trường tồn tại trong JSON | JsonPath.compile(path).read(body) != null |
| `body_equals` | `{ "kind": "body_equals", "json": { "id": "abc" } }` | Toàn bộ body bằng nhau | Gson deep equals |
| `body_structure` | `{ "kind": "body_structure", "json": { "id": "" } }` | Cấu trúc JSON (không giá trị) | Same key set, same types |
| `field_equals` | `{ "kind": "field_equals", "path": "$.id", "equals": "${bookId}" }` | 1 field = giá trị kỳ vọng | JsonPath read + equals |
| `array_length` | `{ "kind": "array_length", "path": "$", "equals": 4 }` | Độ dài mảng tại JsonPath | Số phần tử mảng == expected |
| `contains_item` | `{ "kind": "contains_item", "path": "$[*].title", "equals": "X" }` | Mảng chứa phần tử có giá trị | Phần tử nào đó bằng expected |
| `json_path_equals` | `{ "kind": "json_path_equals", "path": "$.id", "equals": "${bookId}" }` | Giá trị trường = biến/giá trị | Hỗ trợ số, boolean, chuỗi |
| `greater_than` | `{ "kind": "greater_than", "path": "$.price", "value": 100 }` | Giá trị số lớn hơn expected | Số > expected |
| `less_than` | `{ "kind": "less_than", "path": "$.price", "value": 100 }` | Giá trị số nhỏ hơn expected | Số < expected |
| `matches_regex` | `{ "kind": "matches_regex", "path": "$.code", "pattern": "^ABC-\\d+$" }` | Giá trị khớp regex | Regex matches |
| `any_of` | `{ "kind": "any_of", "assertions": [ {...}, {...} ] }` | Ít nhất 1 điều kiện con đúng | Toán tử OR |

> Kind là chữ thường và phân biệt hoa/thường — validator (`StepConfigValidator`) và executor (`AssertionEngine`) đều dùng chữ thường. Viết hoa sẽ rớt validation lúc lưu step.

### 4.2 Chi Tiết Từng Loại

#### status

```json
{ "kind": "status", "equals": 200 }
```

| `equals` | Khi nào dùng |
|----------|--------------|
| `200` | Lấy dữ liệu thành công |
| `201` | Tạo mới thành công |
| `204` | Xóa thành công |
| `400` | Dữ liệu không hợp lệ |
| `404` | Không tìm thấy tài nguyên |

#### contains

```json
{ "kind": "contains", "text": "Test Book" }
```

- **Phân biệt chữ hoa/thường**: `Test Book` ≠ `test book`
- **Tìm trong toàn bộ response body** (string)
- Dùng kiểm tra: `body.contains(text)`

#### json_path

```json
{ "kind": "json_path", "path": "$.id", "exists": true }
```

| `path` | Ý nghĩa | Ví dụ response | Kết quả |
|--------|----------|-----------------|----------|
| `$.id` | Trường ở root | `{"id":"abc"}` | `"abc"` |
| `$.author.name` | Trường lồng nhau | `{"author":{"name":"A"}}` | `"A"` |
| `$..id` | Đệ quy tất cả `id` | `{"a":{"id":"1"}}` | `["1"]` |
| `$.items[0]` | Phần tử mảng | `{"items":[{"id":"a"}]}` | `{"id":"a"}` |
| `$.items[*]` | Tất cả phần tử | `{"items":[{"id":"a"},{"id":"b"}]}` | `[{"id":"a"},{"id":"b"}]` |

| `exists` | Ý nghĩa |
|----------|----------|
| `true` | Kiểm tra trường **có tồn tại** |
| `false` | Kiểm tra trường **không tồn tại** |

#### body_equals

```json
{ "kind": "body_equals", "json": { "id": "abc-123", "title": "Test Book" } }
```

- So sánh JSON response với JSON kỳ vọng
- **Không phân biệt thứ tự field**: `{"a":1,"b":2}` == `{"b":2,"a":1}`
- **Giá trị phải khớp chính xác**
- Dùng Gson deep equals

#### body_structure

```json
{ "kind": "body_structure", "json": { "id": "", "title": "" } }
```

- So sánh **cấu trúc** (có những trường nào), **không so sánh giá trị**
- Field name phải khớp, key set phải bằng nhau (unordered)
- Kiểu dữ liệu phải khớp (string, number, boolean, object, array)
- Giá trị trong expected **bị bỏ qua** (để `""` thay vì giá trị thật)

#### field_equals

```json
{ "kind": "field_equals", "path": "$.id", "equals": "${book1Id}" }
```

- Đọc giá trị tại JsonPath `path` từ response body
- Thay thế `${var}` trong `equals` bằng giá trị từ `VariableContext`
- So sánh `actual == expected` (chuỗi)
- Khi body null hoặc path không tồn tại → FAIL
- **Dùng để chống hardcode**: dùng `${var}` thay vì literal

### 4.3 Kết Quả Assertion

| Kết quả | Khi nào | Action |
|---------|----------|--------|
| **PASS** | Assertion đúng | Tiếp tục |
| **FAIL** | Assertion sai | Ghi log, step FAIL |

---

## 5. Extract Config

### 5.1 Bảng Tổng Hợp

| Trường | Kiểu | Bắt buộc | Mô tả | Ví dụ |
|--------|------|----------|--------|-------|
| `name` | String | ✅ | Tên biến (dùng trong `${tên}`) | `"bookId"` |
| `from` | String | ✅ | Nguồn dữ liệu | `"response_body"` |
| `expression` | String | ✅ | JsonPath | `"$.id"` |
| `as` | String | ❌ | `"scalar"` | Kiểu lưu: `"scalar"` (chuỗi đơn) hoặc `"json"` (toàn bộ object/mảng) |
| `fallback` | String | ❌ | `""` | Giá trị mặc định nếu JsonPath không tìm thấy / lỗi, tránh crash job |

### 5.2 Các Giá Trị Của `from`

| Giá trị | Mô tả | Hiện tại hỗ trợ |
|----------|--------|-----------------|
| `response_body` | Trích từ body response HTTP | ✅ Có |

### 5.3 Các Dạng JsonPath Được Hỗ Trợ

| JsonPath | Ý nghĩa | Ví dụ |
|----------|----------|-------|
| `$.fieldName` | Trường ở root | `$.id` |
| `$.parent.child` | Trường lồng nhau | `$.author.name` |
| `$.items[0]` | Phần tử mảng (index 0) | `$.items[0]` |
| `$.items[-1]` | Phần tử cuối | `$.items[-1]` |
| `$.items[*]` | Tất cả phần tử | `$.items[*]` |
| `$..fieldName` | Đệ quy tất cả | `$..id` |

### 5.4 Quy Tắc Tên Biến

- Chỉ chứa: chữ cái, số, dấu gạch dưới
- Phân biệt chữ hoa/thường
- `${bookId}` ≠ `${bookid}`
- Dùng camelCase: `${bookId}`, `${studentName}`

### 5.5 Lưu ý runtime: EXTRACT / DELAY độc lập

`StepConfigValidator` chấp nhận config của step type `EXTRACT` (`variables[]`) và `DELAY`
(`duration_ms`), nhưng `StepRegistry` hiện chỉ có executor cho `HTTP_REQUEST`, `DB_QUERY`,
`DB_SCHEMA_CHECK`, `DB_MIGRATION`. Step `EXTRACT`/`DELAY` độc lập sẽ FAIL `UNKNOWN_STEP_TYPE`
lúc chấm — cơ chế tạo biến duy nhất đang chạy là `extract[]` nằm trong HTTP step (§5.1–5.3).

---

## 6. GraderConfig DTO (Internal)

`GraderConfig` là object nội bộ được `GradingOrchestrator` đọc từ course-service qua `AssignmentGradingConfigDto`.

### 6.1 Các Trường Của GraderConfig

| Trường | Kiểu | Mô tả | Ví dụ |
|--------|------|--------|-------|
| `gradingStrategy` | String | Chiến lược chấm | `"STUDENT_DOCKER_COMPOSE"` |
| `ports` | List\<PortMapping\> | Cổng cần map | `[{"dockerComposePort":8080}]` |
| `startupTimeoutMs` | Long | Timeout chờ app boot | `10000` |
| `executionTimeoutMs` | Long | Timeout toàn bộ grading | `60000` |
| `maxCpu` | String | CPU limit | `"500m"` |
| `maxMemoryMb` | Long | RAM limit (MB) | `512` |

### 6.2 Port Mapping

| Trường | Mô tả | Ví dụ |
|--------|--------|-------|
| `dockerComposePort` | Port trong Docker Compose template | `8080` |
| (mapped auto) | Port cấp bởi PortAllocator (20000-30000) | `24567` |

Quy tắc: URL app sinh viên = `http://localhost:{mappedPort}`

---

## 7. Executor Service Properties

Cấu hình trong `application.yaml` của executor-service. Đọc qua `@ConfigurationProperties` record.

### 7.1 Grading Properties (`grading.*`)

| Property | Kiểu | Mặc định | Mô tả |
|----------|------|----------|--------|
| `grading.task-core-pool-size` | int | `1` | Số thread tối thiểu cho grading pool |
| `grading.task-max-pool-size` | int | `2` | Số thread tối đa cho grading pool |
| `grading.task-queue-capacity` | int | `10` | Queue capacity khi pool đầy |
| `grading.task-keep-alive-seconds` | int | `60` | Thời gian giữ thread idle |
| `grading.pool-name` | String | `"grading-task-executor"` | Tên thread pool |
| `grading.dind.image` | String | `"docker:27-dind"` | Docker-in-Docker image |
| `grading.dind.cpu` | String | `"500m"` | CPU cho DinD container |
| `grading.dind.memory` | String | `"512m"` | RAM cho DinD container |
| `grading.dind-privileged` | boolean | `true` | DinD cần privileged mode |
| `grading.stale-job-reaper.interval-ms` | long | `300000` | Interval kiểm tra stale job (5 phút) |
| `grading.stale-job-reaper.stale-after-minutes` | int | `30` | Thời gian coi job là stale |
| `grading.stale-job-reaper.max-attempts` | int | `3` | Số lần retry tối đa |
| `grading.step-completion-timeout-ms` | long | `60000` | Timeout chờ step hoàn thành (1 phút) |
| `grading.result-service.retry.max-attempts` | int | `3` | Retry khi gọi result-service |
| `grading.result-service.retry.base-delay-ms` | long | `2000` | Base delay giữa retry (2 giây) |
| `grading.grading-notification.url` | String | `""` | Webhook URL thông báo |
| `grading.grading-notification.connect-timeout` | int | `10` | Connection timeout webhook |
| `grading.grading-notification.read-timeout` | int | `10` | Read timeout webhook |
| `grading.grading-notification.max-payload-size` | int | `10485760` | Max payload webhook (10MB) |

### 7.2 Resource Properties (`resource.*`)

| Property | Kiểu | Mô tả |
|----------|------|--------|
| `resource.type` | String | Loại storage: `"rustfs"` |
| `resource.endpoint` | String | RustFS endpoint URL |
| `resource.bucket-name` | String | Bucket name |
| `resource.region` | String | Region |
| `resource.access-key` | String | Access key (secret) |
| `resource.secret-key` | String | Secret key (secret) |

### 7.3 Course Service Properties (`course-service.*`)

| Property | Kiểu | Mô tả |
|----------|------|--------|
| `course-service.url` | String | URL course-service |
| `course-service.username` | String | Basic auth username |
| `course-service.password` | String | Basic auth password |

### 7.4 Result Service Properties (`result-service.*`)

| Property | Kiểu | Mô tả |
|----------|------|--------|
| `result-service.url` | String | URL result-service |
| `result-service.username` | String | Basic auth username |
| `result-service.password` | String | Basic auth password |

### 7.5 Submission Service Properties (`submission.service.*`)

| Property | Kiểu | Mô tả |
|----------|------|--------|
| `submission.service.url` | String | URL submission-service |
| `submission.service.username` | String | Basic auth username |
| `submission.service.password` | String | Basic auth password |

### 7.6 Internal Properties (`internal.*`)

| Property | Kiểu | Mô tả |
|----------|------|--------|
| `internal.kafka.topic` | String | Kafka topic: `"GRADE_SUBMISSION"` |
| `internal.kafka.group-id` | String | Consumer group ID |
| `internal.kafka.bootstrap-servers` | String | Kafka bootstrap servers |
| `internal.kafka.auto-offset-reset` | String | Offset reset: `"earliest"` |
| `internal.kafka.enable-auto-commit` | boolean | Auto commit |
| `internal.kafka.max-poll-records` | int | Max poll records |
| `internal.kafka.session-timeout-ms` | int | Session timeout |
| `internal.kafka.heartbeat-interval-ms` | int | Heartbeat interval |

### 7.7 Kafka Consumer Properties (`kafka.consumer.*`)

| Property | Kiểu | Mặc định | Mô tả |
|----------|------|----------|--------|
| `kafka.consumer.key-deserializer` | String | `StringDeserializer` | Deserializer cho key |
| `kafka.consumer.value-deserializer` | String | `KafkaJsonDeserializer` | Deserializer cho value |
| `kafka.consumer.value-class` | String | `SubmissionGradingEvent.class` | Java class cho JSON |
| `kafka.consumer.properties.spring.json.type.mapping` | String | `SubmissionGradingEvent=vn.edu.ptit...` | Type mapping |
| `kafka.consumer.properties.spring.json.trusted.packages` | String | `"*"` | Trusted packages |

### 7.8 Logging Properties

| Property | Mô tả | Giá trị |
|----------|--------|---------|
| Spring profile active | Xác định môi trường | `stg`, `prod`, hoặc `!stg & !prod` |
| File log path | Nơi lưu log file | `${project.basedir}/logs/` (dev) |
| Log pattern | Console pattern | `%d{yyyy-MM-dd HH:mm:ss} [%thread] %-5level %logger{36} - %msg%n` |

---

## 8. HTTP Client Config

### 8.1 HttpClient Configuration

| Property | Giá trị | Mô tả |
|----------|---------|--------|
| Implementation | `java.net.http.HttpClient` | JDK 21 built-in |
| Connect timeout | 10 seconds | Timeout kết nối |
| HTTP version | HTTP_1_1 | Dùng HTTP/1.1 |
| Instance | Singleton (bean) | Reused across requests |
| Execution | `sendAsync()` + Virtual Thread | Phase 4: `HttpClient.sendAsync().join()` chạy trên `Executors.newVirtualThreadPerTaskExecutor()`. Step treo/io chậm chỉ chiếm virtual thread (rẻ), không block platform thread. |

### 8.2 Per-Step Timeout

- Từ `step.timeoutMs` (cấu hình step)
- Mặc định: `grading.step-completion-timeout-ms` từ application.yaml
- Áp dụng cho HttpRequest: `HttpRequest.timeout(Duration.ofMillis(timeoutMs))`

### 8.3 Request Building

```
1. VariableContext.substitute(path) → thay ${varName}
2. Build URI: http://localhost:{port}{path} + query string
3. Build HttpRequest với method, headers, body
4. Gửi qua virtual thread executor: sendAsync().join()
```

### 8.4 Response Handling

| Trường hợp | Xử lý |
|------------|--------|
| 2xx | Parse body, run assertions |
| 4xx/5xx | Parse body (nếu có), run assertions, status != expected → FAIL |
| Timeout | `HttpTimeoutException` → ERROR step |
| Connection refused | ERROR step, log warning (root cause unwrapped from CompletionException) |
| Empty body | Handle gracefully, assertions trên body sẽ fail |

---

## 9. Variable Resolution

### 9.1 VariableContext

`VariableContext` là object **per-job** (mỗi grading job có 1 instance). Lưu trữ các biến được trích xuất từ response body. Các giá trị được lưu dưới dạng **Object** (không chỉ chuỗi), nên một biến chứa mảng/đối tượng JSON (từ `extract as: "json"`) có thể được truy cập sâu ở bước sau.

### 9.2 Quy Trình Thay Biến

```
1. Bước trước extract biến → VariableContext.put(name, value)
2. Bước sau sử dụng ${name} trong path → VariableContext.substitute(path)
3. Thay thế: /api/books/${bookId} → /api/books/abc-123
4. Biến không tìm thấy → giữ nguyên ${bookId} trong path
```

### 9.3 autoInjectExtracts

Tự động thêm extract entries vào bước trước khi bước sau cần biến đó.

### 9.4 Biến Động Nội Bổ Sung (Built-in Dynamic Variables)

Một số biến được hệ thống sinh tự động, giảng viên không cần định nghĩa trước. Tên biến bắt đầu bằng ký hiệu `$`:

| Biến | Ý nghĩa | Ví dụ |
|------|---------|-------|
| `${$UUID}` | Chuỗi UUID ngẫu nhiên, sinh mới mỗi lần tham chiếu | `550e8400-e29b-41d4-a716-446655440000` |
| `${$TIMESTAMP}` | Thời gian Unix (milliseconds) | `1787654321000` |
| `${$FAKER_NAME}` | Họ tên giả ngẫu nhiên | `Nguyen Van A` |
| `${$FAKER_BOOK_TITLE}` | Tên sách giả kèm số ngẫu nhiên | `Lap trinh Java @1234` |
| `${$FAKER_WORD}` | Từ giả ngẫu nhiên | `alpha` |
| `${$FAKER_EMAIL}` | Email giả ngẫu nhiên | `alpha1234@gmail.com` |

**Lưu ý:** Biến động sinh mới **mỗi lần** được tham chiếu. Nếu dùng `${$UUID}` ở 2 bước khác nhau, mỗi bước nhận một UUID khác nhau — dùng khi cần tránh trùng dữ liệu (unique constraint) giữa các lượt chấm.

### 9.5 Truy Cập Sâu (Deep Access)

Biến đã lưu dưới dạng JSON có thể truy cập sâu bằng JsonPath trong `${...}`:

| Biến | Ý nghĩa | Ví dụ |
|------|---------|-------|
| `${books[0].id}` | Phần tử đầu tiên của mảng `audio`, trường `id` | `b1` |
| `${books[*].id}` | Tất cả trường `id` của mảng | `["b1","b2"]` |
| `${books[-1].id}` | Phần tử cuối cùng của mảng | `b2` |

Nếu biến cơ sở không tồn tại hoặc path không khớp → chuỗi rỗng `""` (không crash job).

### 9.6 Quy Tắc Tên Biến

| Quy tắc | Mô tả |
|----------|--------|
| Ký tự hợp lệ | Chữ cái, số, dấu gạch dưới |
| Phân biệt | Case-sensitive |
| Phạm vi | Per-job (không chia sẻ giữa các job) |
| Overwrite | Biến cùng tên sẽ bị ghi đè |
| Lifecycle | Được tạo khi extract, xóa khi job kết thúc |
| Token `$` | Bắt đầu bằng `$` là biến động nội built-in, **không được đặt tên biến lecturer trùng** |

---

## 10. Scoring Formula

### 10.1 Công Thức

```
Score = (passedWeight / ranWeight) × 10.00
```

### 10.2 Định Nghĩa Các Biến

| Biến | Ý nghĩa |
|------|----------|
| `passedWeight` | Tổng weight các bước PASSED |
| `ranWeight` | Tổng weight các bước PASSED + FAILED (không tính SKIPPED) |
| `10.00` | Điểm tối đa |

### 10.3 Quy Tắc

| Quy tắc | Mô tả |
|----------|--------|
| SKIPPED | Không tính cả passedWeight lẫn ranWeight |
| Chia cho 0 | Nếu ranWeight = 0 (all skipped) → Score = 0 |
| Làm tròn | HALF_UP, 2 decimal places |
| Ví dụ: 2/3 pass | `(2/3) × 10 = 6.67` |
| Ví dụ: 3/3 pass | `(3/3) × 10 = 10.00` |
| Ví dụ: 0/3 pass | `(0/3) × 10 = 0.00` |

### 10.4 Ví Dụ Tính Điểm

| Steps | Status | Passed Weight | Ran Weight | Score |
|-------|--------|---------------|------------|-------|
| 3 steps | P, P, P | 3 | 3 | 10.00 |
| 3 steps | P, P, F | 2 | 3 | 6.67 |
| 3 steps | P, F, F | 1 | 3 | 3.33 |
| 3 steps | P, S, S | 1 | 1 | 10.00 |
| 6 steps | P, P, P, P, P, P | 6 | 6 | 10.00 |

---

## 11. Deployment Config

### 11.1 Kubernetes Deployment (config-services)

| Trường | Giá trị | Mô tả |
|--------|---------|--------|
| `replicas` | `{{ .Values.replicaCount \| default 2 }}` | Số pod (mặc định 2) |
| `replicaCount` (values-stg) | `2` | Số replica ở stg; bắt buộc 2 để chấm song song |
| `strategy.rollingUpdate` | `maxSurge: 0, maxUnavailable: 1` | Chặn pod thứ 3 khi rollout (node 8 GB) |

### 11.2 dev-scale.sh Commands

| Command | Hành động | ArgoCD |
|---------|------------|--------|
| `bash dev-scale.sh <service> on` | Scale về 2 | Default |
| `bash dev-scale.sh <service> on <n>` | Scale về n | Suspended (tạm) |
| `bash dev-scale.sh <service> off` | Scale về 0 | Suspended |

### 11.3 Logback Profile Gating

| Profile | Output |
|---------|--------|
| `!stg & !prod` (dev) | Console + File (`${project.basedir}/logs/`) |
| `stg` | Console only (stdout → Loki) |
| `prod` | Console only (stdout → Loki) |

### 11.4 Resource Filtering

| Pattern | Xử lý |
|---------|--------|
| `@project.basedir@` | Maven lọc → absolute path |
| `${property.xxx}` | Not filtered (safety) |
| `${spring.application.name}` | Filtered (framework internal) |

### 11.5 Docker Compose Patcher Rules

| Rule | Hành động |
|------|-----------|
| Port rewrite | `<allocated>:<dockerComposePort\|8080>` |
| Privileged check | `privileged:true` → REJECT |
| Docker socket check | Mount `/var/run/docker.sock` → REJECT |
| Resource limits | Inject CPU/Memory limits |

---

## 12. Docker Compose Template

### 12.1 Cấu Hình Tối Thiểu

```yaml
services:
  app:
    image: student-app:latest
    ports:
      - "8080:8080"
```

### 12.2 Cấu Hình Đầy Đủ

```yaml
services:
  app:
    image: student-book-api:latest
    ports:
      - "8080:8080"
    environment:
      - SPRING_PROFILES_ACTIVE=test
      - SPRING_DATASOURCE_URL=jdbc:h2:mem:testdb
    command: ["sh", "-c", "sleep 5 && java -jar app.jar"]
```

### 12.3 Các Trường Của Service

| Trường | Bắt buộc | Mô tả |
|--------|----------|--------|
| `image` | ✅ | Docker image |
| `ports` | ✅ | Ít nhất 1 port (để xác định service chính) |
| `environment` | ❌ | Biến môi trường |
| `command` | ❌ | Override command |
| `volumes` | ❌ | Mount volumes |
| `depends_on` | ❌ | Service phụ thuộc |

### 12.4 Quy Tắc Xác Định Service Chính

1. Service đầu tiên có trường `ports` → là app chính
2. Port mặc định: `8080` nếu không chỉ định trong compose template
3. Executor-service map port: `{allocated_port}:{docker_compose_port}`

---

## 13. Bảng Tổng Hợp

### 13.1 Tất Cả Các Loại Assertion

| Kind | Cấu hình | Kiểm tra |
|------|----------|----------|
| `status` | `{ "kind": "status", "equals": 200 }` | HTTP status code |
| `contains` | `{ "kind": "contains", "text": "hello" }` | Substring trong body |
| `json_path` | `{ "kind": "json_path", "path": "$.id", "exists": true }` | Trường tồn tại |
| `body_equals` | `{ "kind": "body_equals", "json": { ... } }` | Body bằng nhau |
| `body_structure` | `{ "kind": "body_structure", "json": { ... } }` | Cấu trúc khớp |
| `field_equals` | `{ "kind": "field_equals", "path": "$.id", "equals": "${bookId}" }` | 1 field = giá trị |
| `array_length` | `{ "kind": "array_length", "path": "$", "equals": 4 }` | Độ dài mảng |
| `contains_item` | `{ "kind": "contains_item", "path": "$[*].title", "equals": "X" }` | Mảng chứa mục |
| `json_path_equals` | `{ "kind": "json_path_equals", "path": "$.id", "equals": "${bookId}" }` | Giá trị trường bằng biến |
| `greater_than` | `{ "kind": "greater_than", "path": "$.price", "value": 100 }` | Giá trị > expected |
| `less_than` | `{ "kind": "less_than", "path": "$.price", "value": 100 }` | Giá trị < expected |
| `matches_regex` | `{ "kind": "matches_regex", "path": "$.code", "pattern": "^ABC-\\d+$" }` | Khớp regex |
| `any_of` | `{ "kind": "any_of", "assertions": [ {...} ] }` | Ít nhất 1 điều kiện con đúng |

### 13.2 Tất Cả Các HTTP Methods

| Method | expected_status | Mô tả |
|--------|----------------|--------|
| `GET` | 200 | Lấy dữ liệu |
| `POST` | 201 | Tạo mới |
| `PUT` | 200 | Cập nhật toàn bộ |
| `PATCH` | 200 | Cập nhật một phần |
| `DELETE` | 204 | Xóa |

### 13.3 Tất Cả Các Kết Quả Step

| Status | Khi nào |
|--------|----------|
| `PASSED` | HTTP + assertions đều OK |
| `FAILED` | Có assertion sai hoặc HTTP status không khớp |
| `ERROR` | Lỗi xảy ra (timeout, connection, parse) |
| `SKIPPED` | Bị bỏ do bước required trước FAIL |

### 13.4 Tất Cả Các Trường Step

| Trường | Bắt buộc | Kiểu | Mô tả |
|--------|----------|------|--------|
| `method` | ✅ | String | HTTP method |
| `path` | ✅ | String | URL path |
| `expected_status` | ❌ | int | Status mong đợi |
| `extract` | ❌ | List | Trích biến |
| `assertions` | ❌ | List | Điều kiện kiểm tra |
| `data` | ❌ | List | Danh sách dữ liệu lặp (data-driven) |
| `required` | ❌ | boolean | Bắt buộc? |
| `timeoutMs` | ❌ | long | Timeout |

### 13.5 Tất Cả Các Trường Extract

| Trường | Bắt buộc | Mô tả |
|--------|----------|--------|
| `name` | ✅ | Tên biến |
| `from` | ✅ | Nguồn (response_body) |
| `expression` | ✅ | JsonPath |
| `as` | ❌ | Kiểu lưu: `scalar` (chuỗi đơn) hoặc `json` (toàn bộ object/mảng) |
| `fallback` | ❌ | Giá trị mặc định nếu JsonPath không tìm thấy / lỗi |

### 13.6 Tất Cả Các Trường GraderConfig

| Trường | Mô tả |
|--------|--------|
| `gradingStrategy` | Chiến lược chấm |
| `ports` | Danh sách port mapping |
| `startupTimeoutMs` | Timeout boot app |
| `executionTimeoutMs` | Timeout toàn bộ |
| `maxCpu` | CPU limit |
| `maxMemoryMb` | RAM limit |

### 13.7 Tất Cả Các Biến Số Làm Tròn Scoring

| Biến | Giá trị | Mô tả |
|------|---------|--------|
| Số decimal | 2 | HALF_UP |
| Điểm max | 10.00 | Điểm tối đa |
| SKIPPED | Không tính | Không计入 passed/ran weight |

---

## 14. Frontend Configuration UI (Test Step Editor)

### 14.1 Tổng Quan

Giao diện Frontend (React + Ant Design) tại `frontend-src/web-grading-system-fe/src/features/assignments/` cung cấp form trực quan để giảng viên cấu hình test step mà không cần viết JSON thủ công.

### 14.2 Các Thành Phần Chính

| File | Mô tả |
|------|-------|
| `StepEditor.tsx` | Form soạn step cũ (guided + advanced JSON), giữ lại cho tương thích ngược |
| `StepBuilderForm.tsx` | Form cha chọn step type, render form con tương ứng |
| `HttpStepForm.tsx` | Form HTTP_REQUEST đầy đủ (method, path, headers, query, body, assertions, extracts, data[], auto_inject_headers) |
| `DbStepForm.tsx` | Form DB step (connection, query/checks/statements, expected result) |
| `stepBuilder.ts` | Helpers build/reverse config JSON giữa form và backend |
| `useStepBuilder.ts` | Hook quản lý state form, validation, submit |

### 14.3 Các Trường Hỗ Trợ Trong Form HTTP

| Trường | Mô tả |
|------|-------|
| Method | GET, POST, PUT, PATCH, DELETE, HEAD, OPTIONS |
| Path | Bắt buộc, bắt đầu bằng `/` |
| Expected Status | 100–599 |
| Headers | Danh sách key/value, có thể enable/disable |
| Query Params | Danh sách key/value, có thể enable/disable |
| Body | None hoặc Raw JSON |
| Assertions | Danh sách assertion (xem mục 4.1) |
| Extracts | Danh sách biến extract với `as` (scalar/json) và `fallback` |
| Data Rows | Mảng dữ liệu lặp (tối đa 10 dòng), mỗi dòng sinh 1 request |
| Auto Inject Headers | Tự động tiêm header auth vào bước sau |
| Weight / Timeout / Required | Cấu hình bước chấm |

### 14.4 Ví Dụ Config JSON Tự Động Sinh Từ Form

Khi giảng viên điền form và nhấn Lưu, hệ thống tự động sinh JSON config tương ứng:

```json
{
  "method": "POST",
  "path": "/api/v1/books",
  "headers": {"Authorization": "Bearer ${accessToken}"},
  "data": [
    {"title": "Sách A", "year": 1941},
    {"title": "Sách B", "year": 1950}
  ],
  "body": {"title": "${title}", "author": "Tô Hoài", "year": ${year}},
  "expected_status": 201,
  "extract": [
    {"name": "bookId", "from": "response_body", "expression": "$.id", "as": "scalar", "fallback": ""}
  ],
  "assertions": [
    {"kind": "status", "equals": 201},
    {"kind": "array_length", "path": "$", "equals": 2}
  ]
}
```

### 14.5 Lệnh Kiểm Tra FE

```bash
cd frontend-src/web-grading-system-fe
npm run lint          # Kiểm tra lỗi code style
npm run i18n:check    # Kiểm tra vi.json / en.json đồng bộ
npx tsc -b            # Kiểm tra TypeScript
npm run build         # Build production
```

### 14.6 Lưu Ý Khi Sử Dụng

- **Guided mode** khuyến khích dùng cho lecturer không quen JSON.
- **Advanced mode** cho phép edit JSON thô trực tiếp.
- Biến động `${$UUID}`, `${$TIMESTAMP}`, `${$FAKER_*}` có sẵn để chọn trong panel biến.
- `data[]` giới hạn tối đa 10 dòng để tránh quá tải executor.

---

## 15. DB Isolation Sandbox

Mỗi grading job chạy trên một DB container cô isolates (được claim port riêng qua `PortAllocator.claimDbPort()`). Các bước `DB_QUERY` / `DB_SCHEMA_CHECK` / `DB_MIGRATION` kết nối vào DB qua `${db_port}` trong `VariableContext`.

### 15.1 Reset DB giữa các plan

Khi một assignment có nhiều plan, các plan chạy trên cùng một compose container (app + DB). Để tránh dữ liệu từ plan trước làm ảnh hưởng plan sau, executor reset DB sau mỗi plan:

1. Kết nối vào DB hệ thống (`postgres` cho PostgreSQL, `mysql` cho MySQL/MariaDB) qua JDBC.
2. Ngắt kết nối các session đang kết nối tới DB mục tiêu (PostgreSQL: `pg_terminate_backend`).
3. `DROP DATABASE IF EXISTS <db>; CREATE DATABASE <db>;` — tạo lại DB trống.

Điều này đảm bảo mỗi plan bắt đầu với DB sạch, không bị rác dữ liệu từ plan trước.

### 15.2 Các hằng số (`Constant.DbSandbox`)

| Hằng số | Giá trị | Mô tả |
|---------|---------|-------|
| `PG_SYSTEM_DB` | `"postgres"` | DB hệ thống để kết nối admin (PostgreSQL) |
| `MYSQL_SYSTEM_DB` | `"mysql"` | DB hệ thống để kết nối admin (MySQL/MariaDB) |
| `PG_DROP_DB` | `"DROP DATABASE IF EXISTS %s"` | SQL drop database (PostgreSQL) |
| `PG_CREATE_DB` | `"CREATE DATABASE %s"` | SQL create database (PostgreSQL) |
| `PG_TERMINATE_CONNECTIONS` | `SELECT pg_terminate_backend(...) WHERE datname = '%s'` | Ngắt kết nối session cũ (PostgreSQL) |
| `MYSQL_DROP_DB` | `"DROP DATABASE IF EXISTS %s"` | SQL drop database (MySQL/MariaDB) |
| `MYSQL_CREATE_DB` | `"CREATE DATABASE %s"` | SQL create database (MySQL/MariaDB) |
| `RESET_TIMEOUT_MS` | `30000` | Timeout cho kết nối reset |

### 15.3 Luồng chạy

```
Job bắt đầu
  └─> Claim appPort + dbPort
  └─> Boot compose: App + DB
  └─> Chạy Plan 1
  └─> Reset DB (drop + recreate)
  └─> Chạy Plan 2 (trên DB sạch)
  └─> ...
  └─> Dọn dẹp compose container, giải phóng port
Job kết thúc
```

Lưu ý: `DB_MIGRATION` trên MySQL/MariaDB gây implicit commit trên DDL (`CREATE/ALTER/DROP`, `TRUNCATE`). Nếu migration thất bại giữa chừng, DDL đã thực thi không thể rollback. Giảng viên nên tách DDL và DML thành các step riêng.

---

## 16. Dry-Run Mode

### 16.1 Tổng quan

Dry-run cho phép giảng viên chạy thử cấu hình chấm bài trước khi áp dụng cho toàn khóa học. Executor chạy toàn bộ flow (boot compose, chạy các step) nhưng **không** ghi điểm vào result-service và **không** cập nhật trạng thái submission. Kết quả trả về là báo cáo chi tiết từng bước.

### 16.2 Endpoint

```
POST /api/v1/internal/assignments/{id}/dry-run
```

**Headers:** `X-User-Id`, `X-Gateway-Secret` (lecturer only)

**Body:**
```json
{
  "referenceCodeZipUrl": "rustfs://bucket/ref-code-123.zip",
  "plans": [
    {
      "id": "...",
      "name": "Plan 1",
      "sequenceOrder": 1,
      "weight": 10,
      "steps": [
        {
          "stepOrder": 1,
          "name": "Login",
          "stepType": "HTTP_REQUEST",
          "config": {
            "method": "POST",
            "path": "/api/v1/auth/login",
            "body": {"username": "lecturer", "password": "secret"},
            "extract": [{"name": "accessToken", "from": "response_body", "expression": "$.accessToken"}],
            "auto_inject_headers": {"Authorization": "Bearer ${accessToken}"}
          },
          "weight": 1,
          "required": true
        }
      ]
    }
  ]
}
```

**Trả về:**
```json
{
  "dryRunId": "...",
  "steps": [
    {
      "stepOrder": 1,
      "stepName": "Login",
      "stepType": "HTTP_REQUEST",
      "status": "PASSED",
      "durationMs": 340,
      "extractedVariables": {"accessToken": "abc-123"},
      "errorMessage": null
    }
  ],
  "summary": "Passed 1/1 steps (100%), Score: 10.00/10.00"
}
```

### 16.3 Luồng chạy

```
Lecturer gọi POST /api/v1/internal/assignments/{id}/dry-run
  └─> Course-service gọi Executor dry-run endpoint
  └─> Executor download reference code zip từ RustFS
  └─> Claim appPort + dbPort
  └─> Boot compose (App + DB)
  └─> Chạy tất cả các step (không lưu điểm)
  └─> Dọn d.compose container, giải phóng port
  └─> Trả báo cáo chi tiết từng bước
```

### 16.4 Lưu ý

- Không có side effect: không ghi điểm vào result-service, không cập nhật submission-status.
- Mỗi step trong báo cáo có `status` (PASSED/FAILED/ERROR/SKIPPED), `durationMs`, `extractedVariables`, và `errorMessage` (nếu có).
- Nếu một step required fail, các step sau được đánh dấu SKIPPED.
- Thời gian timeout mặc định cho dry-run là 5 phút (300_000 ms).

---

## 17. JSON Schema cho Step Config

### 17.1 Tổng quan

Endpoint `GET /api/v1/internal/assignments/{id}/config-schema` trả về JSON Schema (draft-07) mô tả cấu trúc config của bước `HTTP_REQUEST`. Frontend dùng schema này để validate real-time trước khi lưu step vào course-service, giúp giảng viên phát hiện lỗi cấu hình sớm mà không cần chờ backend phản hồi.

### 17.2 Endpoint

```
GET /api/v1/internal/assignments/{id}/config-schema
```

**Headers:** `X-User-Id`, `X-Gateway-Secret` (lecturer only)

**Trả về:** JSON Schema document (draft-07) mô tả toàn bộ cấu trúc config của `HTTP_REQUEST` step, bao gồm:

| Thuộc tính | Mô tả |
|------------|-------|
| `method` | HTTP method (GET/POST/PUT/PATCH/DELETE/HEAD/OPTIONS), bắt đầu bằng `/` |
| `path` | URL path, bắt buộc bắt đầu bằng `/` |
| `expected_status` | Số nguyên 100–599 |
| `headers` | Object name → string value |
| `query_params` | Object name → string value |
| `body` | JSON body (tùy chọn) |
| `assertions` | Mảng các assertion (status, json_path, contains, field_equals, array_length, contains_item, json_path_equals, greater_than, less_than, matches_regex, any_of, body_equals, body_structure) |
| `extract` | Mảng các extract entry (name, from, expression, as, fallback) |
| `data` | Mảng các dòng dữ liệu cho data[] loop (tối đa 10) |
| `auto_inject_headers` | Object name → string template, tiêm vào bước sau |

### 17.3 Ví dụ schema (đoạn trích)

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "title": "HTTP_REQUEST step config",
  "type": "object",
  "required": ["method", "path"],
  "properties": {
    "method": {
      "type": "string",
      "enum": ["GET","POST","PUT","PATCH","DELETE","HEAD","OPTIONS"]
    },
    "path": {
      "type": "string",
      "pattern": "^/"
    },
    "expected_status": {
      "type": "integer",
      "minimum": 100,
      "maximum": 599
    },
    "assertions": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["kind"],
        "properties": {
          "kind": {
            "type": "string",
            "enum": ["status","body_structure","body_equals","json_path","contains","field_equals","array_length","contains_item","json_path_equals","greater_than","less_than","matches_regex","any_of"]
          },
          "path": { "type": "string" },
          "equals": { },
          "text": { "type": "string" },
          "pattern": { "type": "string" },
          "value": { },
          "pattern": { "type": "string" },
          "exists": { "type": "boolean" },
          "json": { },
          "assertions": { "type": "array" }
        }
      }
    },
    "extract": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["name","from","expression"],
        "properties": {
          "name": { "type": "string" },
          "from": { "type": "string" },
          "expression": { "type": "string" },
          "as": { "type": "string", "enum": ["scalar","json"] },
          "fallback": { "type": "string" }
        }
      }
    },
    "data": {
      "type": "array",
      "items": { "type": "object" }
    },
    "auto_inject_headers": {
      "type": "object"
    }
  }
}
```

### 17.4 Lưu ý

- Schema được sinh từ `StepConfigValidator.generateHttpSchema()` và luôn đồng bộ với validation logic backend. Nếu validator thay đổi, schema cũng thay đổi theo.
- Schema chỉ mô tả cấu trúc nhận diện được (syntactic validation). Các ràng buộc chéo (ví dụ: `data` entries phải là object) được kiểm tra thêm bởi `StepConfigValidator.validateAndSerialize`.
- Endpoint là internal, không được exposing qua API gateway — chỉ executor-service và course-service nội bộ có thể gọi.
