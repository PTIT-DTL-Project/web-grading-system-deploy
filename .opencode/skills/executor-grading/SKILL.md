---
name: executor-grading
description: Executor-service grading pipeline - Kafka GRADE_SUBMISSION consume, RustFS zip download, Testcontainers compose boot via DinD, HTTP step execution, scoring, result reporting, multi-DBMS DB grading (connection.db_type dialect layer). Use when touching executor-service grading flow, GradingOrchestrator, DockerComposeRunner/Patcher, step executors, DbDialect/service-db package, DB port pre-scan, or the result-service internal write API.
---

# Executor grading pipeline conventions

End-to-end flow: `wgs-events` (key=`submissionId`, envelope `{action:GRADE_SUBMISSION,
version, traceId, payload}`) → `WgsEventsConsumer` → `GradeSubmissionHandler`
(persist `PENDING`, unique `submission_id` = idempotency backstop) → async
`GradingOrchestrator.gradeAsync` → `POST /api/v1/internal/results` (result-service)
+ `PUT /api/v1/internal/submissions/{id}/status` (submission-service, executor-only).

## 1. Single-job gate (load-bearing)

One DinD daemon per pod + tight resources → `GradingOrchestrator`
relies on `@Async` concurrency control (no explicit `Semaphore`);
`gradeAsync` runs sequentially per job. Never parallelize without raising
dind limits AND `replicas`/partition math (`execute-plan-v1.0.md` §7).

## 2. Container boot via Testcontainers library (not CLI)

`DockerComposeRunner` uses Testcontainers `ComposeContainer` against
`DOCKER_HOST=tcp://localhost:2375` (DinD sidecar). The runtime image has no
`docker` CLI, so shelling out to `docker compose` is not an option.
`TESTCONTAINERS_RYUK_DISABLED=true` is set in the chart (Ryuk can't run in-pod).

- **A failed boot must stop its own project.** `DockerComposeRunner.boot` calls
  `stopQuietly(compose)` before rethrowing when `compose.start()` fails. Ryuk is
  disabled, so a timed-out or port-clashing start otherwise leaves the project's
  containers running, their published host port stays bound in the pod netns, and
  the next job dies on `Bind for 0.0.0.0:20000 failed: port is already allocated`
  (incident 2026-10-29).
- **`PortAllocator` probes each candidate port** by binding `0.0.0.0:<port>`
  before handing it out. Pod containers share one network namespace, so the probe
  sees exactly what Docker will see. A port held by something outside the
  allocator (leaked container) is skipped and stays marked for the JVM's life, so
  the next job moves to the next free port instead of failing.
  Covered by `PortAllocatorTest.claim_skipsPortAlreadyBoundInThePod`.
`testcontainers` is a **compile**-scope dep in executor-service `pom.xml`.

## 3. Compose patching is pure logic (`DockerComposePatcher`)

`STUDENT_DOCKER_COMPOSE` requires `docker-compose.yml` in the zip root (else job
`FAILED`); `LECTURER_DOCKER_COMPOSE` writes the assignment template. App service =
first service with `ports`, fallback first service; port rewrite
`<allocated>:<dockerComposePort|8080>` from `PortAllocator` (20000–30000, in-pod
map); `deploy.resources.limits` injected on every service; `privileged:true` and
`docker.sock` mounts are rejected → job `FAILED`. All branches unit-tested, no
daemon needed. DB port patching (Phase 1, 2026-09-26): when any plan step has a
`DB_*` type, `grade()` calls `scanDbRequirements(plans)` — reads the first DB
step's `connection` block (`db_service`, `db_port`, `db_type`), resolves the
engine through `DbDialectRegistry` (unknown `db_type` → job FAILED *before* any
port is claimed; omitted `db_port` → dialect default 5432/3306) →
`PortAllocator.claimDbPort()` (same 20000–30000 BitSet as `claim()`, so app/DB
ports can't collide) →
`writeEffectiveCompose` appends `<hostPort>:<containerPort>` to that service's
`ports` list (never replaces); service missing from compose → WARN only, the DB
step later fails with a clear connection error. Released in `finally`.

## 4. Step execution scope (MVP)

Four step executors are registered in `StepRegistry`: `HTTP_REQUEST`,
`DB_QUERY`, `DB_SCHEMA_CHECK`, `DB_MIGRATION`. Unknown types resolve to a
`FAILED` step row with "Unknown step type" — never throw out of the loop.
Each DB executor runs inside the existing `runSteps` wrapper (after compose
boot). DB executors go through the dialect layer (§8) so
they are engine-agnostic from day one; connection failures wrap with
`Constant.Message.Db` dialect hint, lecturer SQL errors wrap with
`Constant.Message.Db.SQL_EXECUTION_ERROR`.
`planId != null` runs only that plan, else all plans sequentially.
Required-step failure stops the plan (rest `SKIPPED` + persisted rows), next plan
continues. Global `executionTimeoutMs` deadline → job `FAILED`.

## 5. Scoring (`ScoreCalculator`)

`score=(passedWeight/ranWeight)*10.00`, HALF_UP 2 decimals; `SKIPPED` excluded
from both sides; empty run = `0.00`; infra failure = `0`. Per-step item score =
weight if passed else 0. Summary: `Passed X/Y steps (P%), Score: S/10.00` +
`Failed: <step> — <reason>` list.

## 6. Persist-then-report ordering

Write `grading_jobs` `DONE`/`FAILED` (+ `completedAt`, `errorMessage`) BEFORE the
result-service Feign call; Feign and submission-status PATCH are defensive
(try/catch + warn) so a downstream outage never un-does a finished job.
`POST /api/v1/internal/results` → `201 {id}`; the write upserts one row per
`(submission, scope, plan)` (`uk_results_submission_scope_plan`, V9) so executor
retries/re-runs of one submission never stack rows, while `is_latest` flips per
`(student, assignment, plan)` (`V2__..._plan_weight_and_latest.sql` partial unique
index) and is owned by `ResultService.demoteLatestRivals` (flush before promote).
Read side: `GET /api/v1/results/{submissionId}` (public `ResultController`,
gateway-routed) returns one entry per graded plan with step rows; empty list while
queued/grading — callers poll. New internal endpoints need a Postman request with a real response
(or empty response + explicit note when the service can't boot).

## 7. Gotchas
- `AssertionEngine` must be a Spring bean (`@Component`) — `HttpStepExecutor`
  injects it; plain-class + `new` in tests only.
- `VariableContext` is per-job state: `new` per run, never a bean.
- `HttpStepExecutor` targets `http://localhost:${app_port}` — `app_port` must be
  seeded before the first step.
- `WgsEventsConsumer` swallows everything with auto-commit: poison payloads only
  log; the job row is the source of truth, not the offset.
- `GradingJob.rustfsPath` column exists (`V3` migration); handler persists it from
  the event payload for debuggability.
- Zip extraction must reject `..`/absolute entries (zip-slip); covered by
  `ArtifactServiceTest`.

## 8. Crash recovery + saga tracking (v1.2)

- `StaleJobReaper` (`@Scheduled`, `@EnableScheduling` on the app): re-enqueues
  non-terminal jobs (`PENDING`/`FETCHING`/`BUILDING`/`RUNNING`) older than
  `executor.reaper.stale-after-minutes` (default 30), bumps `retry_count`, skips
  past `max-attempts` (default 3). stale-after MUST exceed startup + execution
  timeouts or live jobs get double-graded.
- `SagaTracker` writes `grading_sagas` (one row per `grade()` run) +
  `grading_saga_steps` (phase rows + `STEP:<name>` rows with `plan_id`/`step_id`).
  Best-effort: swallows its own exceptions, returns null — tracking never breaks
  grading. "Which step of which plan is running" = `WHERE status='STARTED'`.
- `Constant.java` — shared constants: `VariableContext` (keys), `HttpStep` (config
  keys), `Assertion` (assertion fields), `DockerCompose` (compose fields),
  `Saga` (step names), `Message` (error/log message strings). All string literal
  keys and messages extracted here — no raw string literals in production code.
  Saga entities have NO `@SQLRestriction`/`deleted_at` and NO `attempt` column
  (best-effort tracking, terminal states need neither).
- `GradingOrchestrator.grade()` uses `safeMessage(e)` helper and `cleanupWorkDir()`
  instead of inline try-with-resources.
- All production code follows Allman bracket style (`{` on next line).
- **Jackson 3 (`tools.jackson`) uses `JsonNode.asString()`, not the deprecated
  `asText()`** — if you touch any code reading a JsonNode, use `.asString()`.
  See `java-spring-boot-backend/SKILL.md` §10 and `AGENTS.md`.

## 9. Multi-DBMS dialect layer + image pre-pull (Axis 1 + Axis 2) (v1.1, 2026-09-26)

Two **orthogonal axes** — never conflate them:

- **Axis 1: how to talk to the DB** (built). Engine comes from explicit
  `connection.db_type` — default `postgres`, allow-set `{postgres, mysql,
  mariadb}` (case-insensitive; `mariadb` = alias of the `mysql` dialect,
  wire-compatible). No auto-inference from compose image names (user decision
  2026-09-26 — a custom `myfork/postgres:15` image still uses the postgres
  dialect). Package `service/db/`:
  - `DbDialect` interface: `keys()`, `defaultPort()`, `jdbcUrl(hostPort, db)`,
    4 schema-check SQLs (`tableExistsSql` → COUNT; `columnExistsSql` → returns
    `data_type` so existence+type = one query; `primaryKeySql`/`indexExistsSql`
    → COUNT), `sameType(expected, actual)` normalization.
  - `PostgresDialect` (5432, `table_schema='public'`, `pg_indexes`,
    alias normalization `character varying`→`varchar` etc.);
    `MysqlDialect` (3306, `table_schema=DATABASE()`,
    `information_schema.statistics`, strips display widths, `tinyint(1)`→boolean;
    URL MUST carry `useSSL=false&allowPublicKeyRetrieval=true` or mysql:8
    caching_sha2 auth fails).
  - `DbDialectRegistry` is **bean-collected** (StepRegistry pattern): adding an
    engine = 1 new `@Component` + maybe 1 driver dep, zero registry edits;
    blank/null key → default engine; unknown key → `IllegalArgumentException`
    listing `Constant.DbConnection.ALLOWED_DB_TYPES` (ordered list, not a
    Set — deterministic message). Guards default engine presence at startup.
  - Two-tier validation: `StepConfigValidator` (course-service) rejects unknown
    `db_type` at save time; `scanDbRequirements()` fails fast during grading
    (legacy rows) **before ports are claimed**. Connection-failure messages use
    `Constant.Message.Db` dialect hint. Drivers: `org.postgresql:postgresql` +
    `com.mysql:mysql-connector-j`, both `runtime` scope.
  - DB_QUERY/DB_MIGRATION SQL stays **lecturer-written** (engine-specific by
    nature); only schema-check SQL + JDBC URLs are dialect-owned.
   - **DB error-labelling rule (durable):** `DbStepResults.message(SQLException)` is the single place that decides the `errorMessage` prefix. `DbConnectionException` (connect retry exhausted) and `DbStepTimeoutException` (budget exhausted) surface their message verbatim; every other `SQLException` is prefixed `Constant.Message.Db.SQL_EXECUTION_ERROR`. The three DB executors call `DbStepResults.message(e)`, never a local variant. `withConnection` throws `DbConnectionException` / `DbStepTimeoutException`; never a plain `SQLException`.
     See `docs/design/vi/db-step-execution-flow-v1.0.md` §7.
   - **Per-step DB budget = one deadline across the list** (`DbQueryExecutor`, `DbSchemaCheckExecutor`, `DbMigrationExecutor`): compute `deadline = now() + timeoutMs` once, give each statement/check its remaining time (clamped ≥ 1 s), throw `DbStepTimeoutException` when spent. Partial results stay in `details`. Never `setQueryTimeout(timeoutMs/1000)` for every item — that is `N × budget`.
- **Axis 2: getting bytes on the box** (built 2026-09-27, PR #20 — Phase 2):
   lecturer registers images; an `@Scheduled` scanner in the executor
   pre-pulls missing ones into each pod's DinD store before grading.
   Realized: `ImageScanner` (`@Scheduled(fixedDelayString =
   "${executor.image-scan.interval-ms:300000}")`) fetches the active
   image list via `CourseInternalClient.images()` (defensive — a
   Feign failure never stalls the pod), warms the pod with
   `DockerImageGateway`/`DockerImageGatewayImpl` (inspect-based
   `present()` + timeout-bounded `pull()` on the shared `DOCKER_HOST`
   DinD client reused by `DockerComposeRunner`), persists per-pod
   warmth in `docker_image_state` (V7 migration, `@SQLRestriction`
   soft-delete, age-based prune at 6× interval to GC Deployment
   pod churn), and backoff-skips FAILED rows for
   `fail-backoff-ms`. Config: `ExecutorProperties.ImageScan`
   nested record (`@Builder`), `spring.task.scheduling.pool.size=4`
   so long pulls never stall `StaleJobReaper`. Tests: 12 new
   (`ImageScannerTest` 8, `DockerImageGatewayImplTest` 2 Docker-gated
   via `Assumptions.assumeTrue`, `DockerImageStateRepositoryTest` 4
   on H2) — all green, 205/205.
   1. `GradingOrchestrator.scanDbRequirements(plans)` is the **named seam** —
      its sibling `ensureImages(List<String>, long)` sits beside it in `grade()`
      (same pre-boot phase, independent concern: Axis 2 image presence vs Axis 1 dialect).
   2. **Two-layer image presence.** Axis 2 now has (a) the `@Scheduled`
      scanner (background warmth, PR #20 — Phase 2) and (b) the **grading-time
      `ENSURE_IMAGES` gate** (slot B, after both port claims + unzip, status
      already `BUILDING`, before `sagaTracker.step(BOOT_COMPOSE)`). The gate is
      **not a saga step** — `Constant.Saga` has no `ENSURE_IMAGES`; `fail()`
      already persists the error. `enabled=false` is byte-for-byte pre-Phase-3.
   3. `DockerComposePatcher.load()`/`servicesOf()` are static and
      side-effect-free — reuse them to enumerate `image:` entries instead of
      re-parsing YAML.
   4. Config follows the `ExecutorProperties` nested-record pattern
      (`ImageScan` record, `@Builder`). Placeholder config exists today
      (`executor.image-scan.*` in `application.yaml`).
   5. Persistence already designed: `docker_images` +
      `assignment_docker_images` (`design-db-v1.0.md` §2.2) — the feature
      needs no schema change; V7 adds the per-pod `docker_image_state`
      table with a partial unique index on `(image_url, pod_id)`.

   6. **Store matching (durable).** `DockerImageGatewayImpl` (via
      `DockerClientFactory`) honors `DOCKER_HOST=tcp://localhost:2375`; the
      containerized compose boot binds
      `DockerClientFactory.getRemoteDockerUnixSocketPath()`, which resolves to
      hardcoded `/var/run/docker.sock` when the scheme is `tcp`, and that bind
      is resolved daemon-side by the `docker:27-dind` sidecar. Only `dind` is
      `privileged: true`, so exactly one daemon exists in the pod — the two
      endpoints reach the same image store. Latent fragility: switching
      `DOCKER_HOST` to a `unix://` scheme or setting
      `TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE` would require this to be
      re-verified.
   7. **Grading-time pull is deliberately backoff-free.** `ensureImages` does
      not consult `docker_image_state` FAIL backoff and has no cross-job
      dedup. The exposure is bounded by the single-job `Semaphore(1)` gate
      (one pull per pod at a time), `present()` short-circuits the steady
      state, and `pull()` is capped by `pullTimeoutMs`. Known gap; tracked,
      not fixed here.

## 10. DB integration tests (Testcontainers 2.x)

Module artifacts renamed in Testcontainers 2.x (managed by the Spring Boot 4 parent BOM — no version needed):
- `org.testcontainers:testcontainers-postgresql` (**not** `org.testcontainers:postgresql`, which 404s at 2.x)
- `org.testcontainers:testcontainers-mysql`
- `org.testcontainers:testcontainers-junit-jupiter`
Class packages: `org.testcontainers.postgresql.PostgreSQLContainer`, `org.testcontainers.mysql.MySQLContainer`.
Guard Docker availability with `org.testcontainers.DockerClientFactory.instance().isDockerAvailable()` (JUnit5 `Assumptions.assumeTrue`) — the suite skips cleanly when Docker is absent.

**Wiring recipe** (see `Db*Test` in `executor-service`): construct a real `DbConnectionHelper(new DbDialectRegistry(List.of(new PostgresDialect())))` and hand it to the executor; a single package-private `TestPostgresContainer` is shared across the three DB test classes, seeded once and kept clean with `DELETE FROM books` between tests. `VariableContext.DB_PORT` must be set to the container's mapped port; `${var}` substitutions in SQL must be quoted in the query string (e.g. `WHERE id = '${bookId}'`).

    - Never place a Docker assumption in `@BeforeAll`: a failing
      `Assumptions.assumeTrue` there aborts the whole class container
      so the pre-existing Mockito tests inside the same class vanish
      (`Tests run: 0, Skipped: 0`). Scope the gate to the container
      tests themselves and keep `@AfterAll` guarded (`stop()` is a
      no-op when the container never started).
    - Testcontainers 2.x package for the PostgreSQL container is
      `org.testcontainers.postgresql.PostgreSQLContainer`; the old
      `org.testcontainers.containers.PostgreSQLContainer` is
      `@Deprecated` in 2.0.5. Both classes are `@Deprecated` in the
      resolved 2.0.5 jars, so either compiles with one warning —
      use the new package.
    - MySQL DDL is non-atomic, so DDL-rollback tests are PostgreSQL
      only; MySQL tests cover connection/auth (`caching_sha2` via
      `useSSL=false&allowPublicKeyRetrieval=true`), schema-check
      dialect SQL, and DML migration commit/rollback.
    - CI test command: `mvn test -Dtest='!*ApplicationTests' -Dsurefire.failIfNoSpecifiedTests=false` runs
      per changed service (the matrix is generated by dorny/paths-filter).
      The flag excludes the pre-existing infra-failing `contextLoads`
      (`*ApplicationTests`) and is required because `api-gateway`
      has exactly one test class which is itself an `*ApplicationTests`,
      so without it the entry selects zero classes and would fail.
      Widen the step to each service as its suite is confirmed
      green — the four other suites were verified locally under
      JDK 21 (course 89, result 26, submission 20) but have no
      CI signal yet.
    - A MySQL COLUMN_EXISTS fixture must include a boolean column
      (e.g. `is_active BOOL`): MySQL stores it as `tinyint(1)`,
      so the check is only observable through the `column_type`
      projection; without it both `column_type` and `data_type`
      normalize identically and the projection is untested.
      Assert the parsed `actual` field (`.asString()`) to pin
      which projection the executor used.
    - **Reflection unit tests for private methods.** `GradingOrchestratorTest` exercises private `scanDbRequirements`/`autoInjectExtracts` through a reflected helper; `ImageEnsureTest` mirrors this for the new private `ensureImages`. When the constructor arity grows (GradingOrchestrator is now 15 positional args across 5 call sites) every site must be updated — the concrete reason the project bans >2 positional args in favor of `@Builder`.

## 11. Package layout (responsibility split, 2026-09-28)

`executor-service` source root `vn.edu.ptit.web_grading_system.executor_service`:

- `service/grading/` — `GradingOrchestrator`, `SagaTracker`, `ResetGradingJobService`
- `service/docker/` (+ `impl/` for `DockerImageGatewayImpl`) — `DockerImageGateway`,
  `DockerComposeRunner`, `DockerComposePatcher`, `ImageScanner`, `StaleJobReaper`
- `service/scoring/` — `ScoreCalculator`, `AssertionEngine`, `VariableContext`
- `service/infra/` — `PortAllocator`, `ArtifactService`, `HttpLogService`
- `service/step/` — `StepExecutor`, `StepRegistry`, `DbStepResults`; executors live in
  `service/step/impl/` (`HttpStepExecutor`, `DbQueryExecutor`, `DbMigrationExecutor`,
  `DbSchemaCheckExecutor`)
- `service/db/` — `DbDialect`, `DbDialectRegistry`, `DbConnectionHelper`; dialect
  implementations in `service/db/impl/` (`MysqlDialect`, `PostgresDialect`)
- `exception/` — `ImagePullException`, `DbConnectionException`, `DbStepTimeoutException`
- `entity/` (singular) and `repository/` (singular) — entity + Spring Data packages.

Rules learned while doing the split:

- An interface's hand-written implementation goes in `<pkg>/impl/`, and tests follow the
  class they primarily exercise (`ImageEnsureTest` → `service/grading/`, `DbDialectTest` →
  `service/db/impl/`). Test helpers `TestMysqlContainer`/`TestPostgresContainer` move with
  their only users (they are package-private).
- Splitting a package turns implicit same-package visibility into hard errors: every
  cross-package reference needs a new explicit import (compile loop: `mvn -q clean compile`
  until clean). Package-private types used from a sub/sibling package must become
  `public` (`DbStepResults` + its two static factories).
- `config/` must NOT be relocated: `logback-spring.xml` hardcodes the FQN
  `…executor_service.config.ReadableLogstashEncoder`, and
  `application.yaml` keys the root logger as `vn.edu.ptit.web_grading_system` (level only —
  safe). Import statements *inside* `config/` still need rewriting when they point at moved
  classes.

## 12. Mock submissions for manual end-to-end grading

`mock/` holds tiny student apps (`<name>/` source + `<name>.zip` to upload) used to
force a known score. Reuse one as the base and change only the controller — the whole
infra (Dockerfile, compose, application.yaml) is already proven to boot and grade.

Contract a mock must satisfy:

- ZIP entries sit at the **root** (no wrapping folder) and `docker-compose.yml` is one of
  them; `STUDENT_DOCKER_COMPOSE` reads it from there. Exclude `target/`, `.mvn/`, `mvnw`
  — the Dockerfile builds with `mvn` from the builder image, so they are dead weight.
- The graded service = first service in YAML order with `ports` whose name is not
  db/database/postgres/mysql/mongo/redis/kafka/zipkin. Its published port is **replaced**
  by `{allocated}:{containerPort}`, where `containerPort` is read from the compose `ports`
  entry (`"host:container"` → container), falling back to `assignments.docker_compose_port`
  then 8080 — never trust the assignment alone, or Testcontainers waits on a port the app
  never exposes. The app must listen on that port AND serve `GET /` with status < 500:
  that is the Testcontainers boot wait, and it runs before any step.
- A wrong-but-valid HTTP response is the way to make a step FAIL. A 4xx/5xx never raises —
  it just fails the status assertion — whereas a crash/app-down is an infra failure: score
  0 but no step rows, so the AI explanation has nothing to analyse.
- `contains` is a raw substring test on the response body. To fail it the value must
  genuinely be absent; wrapping it in an envelope or renaming the field still passes.
- Score is `10 × passedWeight/totalWeight`; a `SKIPPED` step keeps its weight in the
  denominator with 0 passed, so it drags the score down (changed 2026-11-06). A failed `required`
  step stops only the REST OF ITS OWN PLAN, so sibling plans still run and still score.

Existing profiles: `book-app` 10/10 · `book-app-fail-full` 0/10 (POST answers 200 not 201,
GET always 404) · `book-app-fail-half` 5/10 (POST 201 correct, GET 200 but `title` absent
from the body → the `contains` assertion fails while the status assertion passes).

Verify before zipping (cheap, no cluster): `docker compose up -d --build` in the mock dir,
assert the step matrix with curl, then `down -v`. The compose publishes fixed 8080/5432, so
free those ports first. To grade for real: `POST /api/v1/submissions/presigned-url` (the
gateway injects `X-User-Id` from the JWT — a client-sent one is stripped, so a real student
token is required) then PUT the zip to the presigned RustFS URL; the ObjectCreated webhook
is the only grading trigger. The FE already ships that upload UI
(`SubmitAssignmentModal.tsx`).
## 13. Service-layer docs

`docs/api/docs/executor-service/` keeps one `.md` per class under
`service/` (kebab-case filename, e.g. `service/db/DbSandboxService` →
`db-sandbox-service.md`). Each file covers: purpose, dependencies, every public method,
step-by-step flow, edge cases, and links to neighbours. `GradingOrchestrator` has its own
`grading-orchestrator.md`. The list is indexed in `docs/api/docs/PLAN.md`; when a service
class gains/loses a method or changes behaviour, update its file in the same task.

Each file must carry a per-function section (`## Chi tiết từng hàm`, or an appendix
inventory for very large classes) that explains *every* function —
including private helpers and record methods — with purpose, input/output, step-by-step
behaviour and failure path. `http-step-executor.md` is the reference for depth (11 functions,
one subsection each); `grading-orchestrator.md` uses a full inventory table plus pointers
because of its size.