# Hướng dẫn chi tiết: Luồng chấm bài và Cấu hình trong Web Grading System

*File này tổng hợp toàn bộ thông tin về cách hệ thống chạy chấm bài, từ cấu hình của giảng viên cho đến việc trả về điểm cho sinh viên.*

---

## PHẦN A — Cấu hình chấm bài nằm ở đâu, hình dạng ra sao

### A1. Nguồn cấu hình: Course Service

Giảng viên cấu hình trong **Course Service**, lưu vào 2 entity chính: **Assignment** và **TestPlan + TestStep**.

#### Assignment — Cấu hình mức bài tập

Assignment chứa các cài đặt tổng quát cho cách chấm bài bài tập này.

| Field | Ý nghĩa |
| --- | --- |
| `gradingStrategy` | `STUDENT_DOCKER_COMPOSE` (mặc định — dùng file compose của sinh viên) hoặc `LECTURER_DOCKER_COMPOSE` (dùng template compose của giảng viên). |
| `dockerComposeTemplate` | Nội dung file compose mẫu (chỉ dùng khi `gradingStrategy = LECTURER`). |
| `dockerComposePort` | Port container app lắng nghe (fallback, thường 8080). |
| `startupTimeoutMs` | Thời gian tối đa chờ app boot xong. |
| `executionTimeoutMs` | Tổng budget thời gian chạy toàn bộ steps. |
| `maxMemoryMb` / `maxCpu` | Giới hạn resource áp vào mọi service trong compose. |

#### TestPlan + TestStep — Cây test do giảng viên soạn

TestPlan có `sequenceOrder`, `weight`. TestStep có `stepOrder`, `stepType`, `config` (JSON string), `expectedResult`, `weight`, `timeoutMs`, `required`.

**stepType** có 4 loại:

*   **HTTP_REQUEST** — Bắn HTTP request vào app vừa boot, assert response.
*   **DB_QUERY** — Chạy SQL trên DB trong compose, so `row_count` / `columns`.
*   **DB_SCHEMA_CHECK** — Kiểm tra table/column/PK/index tồn tại đúng kiểu.
*   **DB_MIGRATION** — Chạy các statement SQL của giảng viên trong 1 transaction.

**Ví dụ config của một HTTP step** (được validate bởi StepConfigValidator trước khi lưu):

```json
{
  "method": "POST",
  "path": "/api/books",
  "headers": {"Content-Type": "application/json"},
  "body": "{\"title\": \"${bookTitle}\", \"year\": ${year}}",
  "query_params": {"page": "1"},
  "expected_status": 201,
  "assertions": [
    {"kind": "json_path_equals", "path": "$.id", "equals": "${expectedId}"},
    {"kind": "field_equals", "path": "$.title", "equals": "${bookTitle}"},
    {"kind": "array_length", "path": "$.items", "equals": 3}
  ],
  "extract": [
    {"name": "bookId", "from": "response_body", "expression": "$.id", "as": "scalar"}
  ],
  "auto_inject_headers": {"Authorization": "Bearer ${accessToken}"},
  "data": [{"title": "Sách A"}, {"title": "Sách B"}]
}
```

**Và connection block của DB step**:

```json
{
  "connection": {
    "db_service": "postgres",       // tên service trong compose
    "db_port": 5432,                // port container (default theo dialect)
    "db_type": "postgres",          // postgres | mysql | mariadb
    "database": "bookdb",
    "username": "app", "password": "app"
  },
  "query": "SELECT count(*) FROM books",
  "expected": {"row_count": 5, "columns": ["count"]}
}
```

#### A2. Executor lấy config bằng 2 Feign call

Khi nhận event, **GradingOrchestrator.doGrade()** gọi **CourseInternalClient** (internal API, không qua gateway):

*   `GET /api/v1/internal/assignments/{id}` → `AssignmentGradingConfigDto`.
*   `GET /api/v1/internal/assignments/{id}/plans` → `List<InternalPlanDto>` (mỗi plan chứa `List<InternalStepDto>` với `config` là JSON string).

Hai phía được **TestPlanService** map thẳng từ entity DB sang DTO (xem `TestPlanService.java:259-309`).

---

## PHẦN B — Từng bước: từ file zip của SV → điểm số

### Bước 0 — Trigger

Sinh viên nộp bài:
1. FE xin presigned URL.
2. Upload zip thẳng lên RustFS (S3-compatible).
3. RustFS bắn webhook về submission-service.
4. SubmissionService lưu submission, publish Kafka event `GRADE_SUBMISSION {submissionId, assignmentId, studentId, planId?, rustfsPath}` lên topic `wgs-events`.

### Bước 1 — WgsEventsConsumer + GradeSubmissionHandler

Consumer parse envelope, route theo `action` tới handler. Handler:

1. **Insert GradingJob PENDING** (unique `submission_id` → idempotent; job cũ FAILED thì reset + chấm lại).
2. **Ghi log RECEIVED** vào grading_logs.
3. **Gọi gradingOrchestrator.gradeAsync()** — `@Async("gradingTaskExecutor")`, chạy nền.

### Bước 2 — GradingOrchestrator.doGrade() — 5 pha

#### Pha 1: FETCH_CONFIG

*   `patchSubmission(submissionId, "GRADING")` — báo submission-service đổi status.
*   `sagaTracker.begin(jobId)` mở saga.
*   `courseInternalClient.gradingConfig(assignmentId) + .plans(assignmentId)`.
*   Nếu event có `planId` → chỉ giữ plan đó (chấm từng plan riêng); sort plan theo `sequenceOrder`.
*   `scanDbRequirements(plans)`: duyệt mọi step type bắt đầu `DB_`, parse `config.connection`:
    *   `db_type` resolve qua `DbDialectRegistry` (postgres/mysql/mariadb; alias được fold) — unknown engine → fail job ngay, trước khi tốn công tải/boot.
    *   `db_port` không hợp lệ → lấy default của dialect (5432/3306).
    *   Nhiều DB step với connection khác nhau → chỉ connection đầu tiên được dùng, warn log (không hỗ trợ multi-DB).
    *   Kết quả `DbRequirements{present, dbService, dbContainerPort, dbType, database}` quyết định có claim `dbPort` và patch compose không.

#### Pha 2: DOWNLOAD_ARTIFACT + BUILDING

*   `artifactService.fetchWorkDir(submissionId, rustfsPath)`: tải `submission.zip` từ RustFS (MinIO client) về `tempDir/<submissionId>/`, giải nén (chặn zip-slip `../`), chmod lại `mvnw / gradlew` (zip làm mất +x), patch `maven-wrapper.properties` nếu trỏ tới wrapper-distribution không có binary.
*   `portAllocator.claim()` → `appPort` (vd 20001); nếu có DB step → `claimDbPort()` thêm `dbPort`.
*   `DockerComposePatcher.writeEffectiveCompose(workDir, strategy, template, appPort, dockerComposePort, maxCpu, maxMemoryMb, dbService, dbPort, dbContainerPort)` — chỗ "cấu hình gặp bài":
    *   **LECTURER_DOCKER_COMPOSE**: ghi `dockerComposeTemplate` của giảng viên ra `docker-compose.yml` trong workDir (bỏ qua compose của SV).
    *   **STUDENT_DOCKER_COMPOSE**: dùng `docker-compose.yml|yaml` trong zip của SV; thiếu file → fail.
    *   Parse YAML → `identifyAppService()`: chọn service "app" = service có `ports` và tên không chứa db/postgres/mysql/mongo/redis/kafka/zipkin; fallback = service đầu tiên.
    *   `resolveContainerPort()`: đọc port container từ `ports` của app service (vd `"20000:8080"` → 8080) — không tin config vì app có thể listen port khác.
    *   `rejectUnsafe()`: từng service: cấm `privileged: true` và mount `docker.sock`.
    *   `applyLimits()`: ghi `deploy.resources.limits.cpus/memory` từ `maxCpu / maxMemoryMb`.
    *   Nếu có DB step: add (không replace) `dbPort:dbContainerPort` vào `ports` của `dbService` — để JDBC từ pod connect được `localhost:dbPort`.
    *   Ghi đè `ports` của app service = `appPort:containerPort` duy nhất → app publish đúng 1 port host.
    *   Dump YAML ngược lại file compose.
*   `DockerComposeRunner.boot(effective, startupTimeoutMs)`: dùng Testcontainers `ComposeContainer` (image `docker:25.0.5` làm client) boot compose trên DinD daemon (`DOCKER_HOST=tcp://localhost:2375`), `withBuild(true)` (build image nếu compose cần), wait strategy `Wait.forHttp("/")` status < 500 trên containerPort, timeout `startupTimeoutMs`. Trả `RunningCompose{host, port}` — port là host port thực tế map ra. Nếu boot fail → `stopQuietly` dọn container mồ côi trước khi ném lỗi.

#### Pha 3: RUN_STEPS — nốt then chốt nhất

Đây là nơi config test "chấm" app đang chạy:

*   **Job → RUNNING.** Tạo `VariableContext` — bộ biến `${...}` dùng chung cả job:
    *   **Built-in**: `app_port` (:= host port app vừa boot), `db_port` (nếu có), `submission_id`, `assignment_id`, `student_id`.
    *   **Runtime**: biến do step trước extract ra (vd `accessToken`, `bookId`) — lưu dạng Object, hỗ trợ deep access `${books[0].id}` qua JsonPath.
    *   **Dynamic $-prefixed sinh on-the-fly khi substitute**: `$UUID`, `$TIMESTAMP`, `$FAKER_NAME`, `$FAKER_EMAIL`, `$FAKER_BOOK_TITLE`, `$FAKER_WORD`. `VariableContext.java`.
*   **deadline** = now + `executionTimeoutMs` — vượt → fail cả job.

Với mỗi plan (đã sort), với mỗi step (sort theo `stepOrder`):

1. **autoInjectExtracts(steps)** — chạy 1 lần per plan, trước khi loop:
    * **Phase 1**: map biến → step index từ các `extract[]` đã khai báo sẵn.
    * **Phase 2**: duyệt ngược các step; step nào config chứa `${var}` mà chưa có producer đứng trước → tự thêm `extract {name: var, expression: "$.var"}` vào step liền trước (i-1). Tức giảng viên viết `${bookId}` ở step 3 thì executor tự bắt step 2 extract `$.bookId` từ response — không cần khai báo tay.
2. **Parse step.config JSON** → lỗi thì persist step `ERROR`.
3. **injectPlanHeaders(config, injectedHeaders, vars)**: merge `auto_inject_headers` tích lũy trong plan vào `headers` của step hiện tại (substitute `${accessToken}` ...). Header step tự khai báo được ưu tiên.
   Sau khi step chạy → `harvestAutoInjectHeaders` gom `auto_inject_headers` của nó cho các step sau (vd step login khai báo `Authorization: Bearer ${accessToken}`).
4. **runStep()** → `stepRegistry.of(stepType)` → `executor.execute(StepContext{jobId, planId, stepId, config, vars, timeoutMs})`:
   * **HTTP_REQUEST** → `HttpStepExecutor`:
     * `execute()`: nếu config có `data[]` → `executeDataLoop()` (chạy step cho từng row, thay `${index}` + field của row vào config, truncate >20 row; aggregate PASSED chỉ khi mọi iteration pass); ngược lại `executeSingle()`.
     * `executeSingle()`: substitute mọi `${...}` trong `method/path/query_params/headers/body` → URL = `http://localhost:{app_port}{path}` → build `HttpRequest` (method, timeout `timeoutMs`, auto `Content-Type: application/json` khi có body) → `sendAsync` trên virtual thread → nhận status + body + headers.
     * `assertionEngine.evaluateHttp(status, body, config, vars)` — chấm:
       * `expected_status` → so status code.
       * `assertions[]` theo `kind`: `status`, `contains`, `json_path` (exists), `body_equals` (so JSON exact), `body_structure` (so cấu trúc key), `field_equals` (JsonPath + so giá trị, expected được substitute biến), `array_length`, `contains_item`, `json_path_equals`, `greater_than`, `less_than`, `matches_regex`, `any_of`. Mỗi assertion → 1 `AssertionDetail{kind, expected, actual, passed, message}`; dedup verdict trùng.
     * `extract[]`: đọc response bằng JsonPath (`.id ...`), `as: scalar|json`, `fallback` khi miss → `vars.put(name, value)` cho step sau dùng.
     * Tổng hợp → `GradingStepResult{status: PASSED|FAILED|ERROR, request/response đầy đủ, assertionResult JSON, extractedVariables JSON, durationMs} + lưu HttpLog` (request/response log riêng).
   * **DB_QUERY** → `DbQueryExecutor`: substitute `query` → `DbConnectionHelper.withConnection(config, dbPort, timeoutMs, ...)`: resolve dialect → build JDBC URL `jdbc:<engine>://localhost:{db_port}/{database}` → `DriverManager.getConnection` retry tối đa 5 lần (DB container có thể chưa init xong), tôn trọng budget `timeoutMs` → chạy `stmt.executeQuery` với `setQueryTimeout` → đếm `row_count` + lấy column labels → so với `expected.row_count / expected.columns` (so sánh lowercase, exact thứ tự).
   * **DB_SCHEMA_CHECK** → `DbSchemaCheckExecutor`: với mỗi `check` trong `checks[]`, `kind ∈ TABLE_EXISTS | COLUMN_EXISTS | PRIMARY_KEY | INDEX_EXISTS` → dùng SQL của dialect (information_schema ...) → 1 `AssertionDetail` per check. `COLUMN_EXISTS` còn so `data_type` qua `dialect.sameType` (chuẩn hoá kiểu giữa PG/MySQL).
   * **DB_MIGRATION** → `DbMigrationExecutor`: `autoCommit=false`, chạy lần lượt `statements[]` (substitute biến từng câu), `commit` khi tất cả OK, `rollback` khi có câu lỗi → ERROR. Lưu ý atomicity chỉ đảm bảo trên Postgres; MySQL DDL implicit-commit.
5. **Sau mỗi step**: `persist() / stepResultRepository.save()` 1 row `GradingStepResult`; `sagaTracker.finishStep(stepRow, DONE|FAILED)`. FAILED/ERROR + `required=true` → `planStopped=true` → các step còn lại của plan `skipStep()` (status SKIPPED, weight vẫn tính vào mẫu số điểm).
6. **Sau mỗi plan**: nếu có DB step → `dbSandbox.resetDatabase(firstDbConfig, dbPort)` — connect vào system DB (postgres / mysql), `pg_terminate_backend + DROP DATABASE + CREATE DATABASE` → plan sau chạy trên DB sạch.

#### Pha 4: SCORE_REPORT

*   **ScoreCalculator.score(outcomes, 10)**: `score = 10 × Σ(weight các step PASSED, không SKIPPED) / Σ(weight tất cả step)`. Step SKIPPED tính vào mẫu nhưng 0 vào tử → bị trừ điểm.
*   **buildSummary()**: `"Passed x/y steps (z%), Score: s/10.00. Failed: <step> — <lý do>"`.
*   **Job → DONE**, `postResult() → resultServiceClient.create(...)`: gửi score, maxScore=10, status, summaryLog, planWeight, và `stepResults[]` — mỗi item chứa passed/skipped/weight/score + evidence ( `actualValue = response body đã EvidenceRedactor.redact rồi truncate 20k`, `expectedValue`, `assertionDetails`, `extractedVars`, `requestUrl/requestBody/responseStatus`, `dbQueryCount/dbQueryLogs`, `stackTrace`).
*   **Retry 3 lần**, không retry lỗi 4xx.
*   **patchSubmission(submissionId, "DONE")**, saga → DONE.

#### Đường fail

Bất kỳ lỗi infra nào (fetch config, download, boot compose, timeout tổng) → `fail()`: job FAILED + errorMessage → `postResult` score 0 status FAILED → submission FAILED → saga FAILED. Lỗi ở 1 step không fail job — chỉ ảnh hưởng điểm step đó.

#### Cleanup (finally)

*   `RunningCompose.close() → compose.stop()` (tắt stack SV).
*   `portAllocator.release(appPort, dbPort)`.
*   `cleanupWorkDir` xóa toàn bộ thư mục giải nén.

---

## PHẦN C — Tóm tắt "cấu hình → bài" trong 1 sơ đồ

```
Assignment (strategy, compose template, timeouts, cpu/mem)
      + TestPlan[] → TestStep[] (type, config JSON, weight, required)
           │
           ▼  student nộp zip → RustFS → webhook → Kafka GRADE_SUBMISSION
   executor-service
      1. Fetch config+plans từ course-service
      2. scanDbRequirements → biết có cần DB port không, validate engine
      3. Tải+giải nén zip SV → workDir
      4. DockerComposePatcher: chọn compose (template GV hay của SV),
         tìm app service, đọc container port, cấm privileged/docker.sock,
         inject cpu/mem limits, publish appPort + dbPort
      5. ComposeContainer boot trên DinD, chờ HTTP / < 500
      6. runSteps: VariableContext(app_port, db_port, ids)
         per plan → autoInjectExtracts → per step:
           substitute ${var} → dispatch StepExecutor
           HTTP_REQUEST: gọi localhost:app_port, AssertionEngine chấm,
                         extract biến cho step sau, data[] loop
           DB_*: JDBC localhost:db_port, dialect postgres/mysql
           → GradingStepResult + weight vào ScoreCalculator
         required fail → skip phần còn lại của plan
         hết plan → reset DB (drop/create) cho plan sau
      7. ScoreCalculator → /10 → result-service.create (kèm evidence
         đã redact) → submission DONE/FAILED
```

### Các điểm then chốt cần nhớ:

*   **Compose quyết định môi trường chạy**; **step quyết định tiêu chí chấm**; **VariableContext** là keo nối dữ liệu giữa các step (extract → `${var}` → headers/body/assertion của step sau).
*   **`required=true`** tạo "điểm gãy": fail 1 step required → cả phần còn lại của plan SKIPPED và ăn 0 điểm.
*   **Mọi thứ chạy tuần tự 1 job/pod (single DinD)** — throughput bị giới hạn bởi `startupTimeoutMs` + `executionTimeoutMs` mỗi bài.
*   **TLS remove** xảy ra ở Cloudflare edge, traffic bên trong cụm k3s là HTTP thuần.
*   **Kafka SASL** đến Aiven dùng SCRAM-SHA-256, cần `ca.pem` truststore cho TLS.
*   **CORS** bắt buộc cho file upload RustFS phải khớp origin FE.

---
