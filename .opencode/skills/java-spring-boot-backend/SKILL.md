---
name: java-spring-boot-backend
description: Spring Boot backend coding conventions for this project's Java microservices - use when writing or reviewing controllers, DTOs, exception handlers, MapStruct mappers, repositories, or file uploads in src-services/*. Covers ApiResponse envelope, FormatRestResponse auto-wrapping, GlobalExceptionHandler catalog, soft delete with SQLRestriction, MapStruct setup.
---

# Java Spring Boot backend conventions

Applies to all services under `src-services/` (course-service, submission-service,
result-service, executor-service; api-gateway only routes and produces no JSON DTOs).
Each service is an independent Maven project — shared classes are duplicated per
service with only the package changed (no shared module).

Canonical examples live in course-service unless noted. Copy them, don't reinvent.

## 1. Response envelope: ApiResponse<T>

Every client-facing endpoint returns this shape on the wire:

```json
{ "status": 200, "message": "Class created", "data": { }, "error": null }
```

- `status`: real HTTP status as int. `message`: success text or error explanation.
  `error`: short error detail, null on success. `data`: payload, null on error.
- `@JsonInclude(JsonInclude.Include.NON_NULL)` — null fields are omitted from JSON.
- Static factories only: `ApiResponse.ok(data)`, `ok(data, message)`, `error(status, message, errorDetail)`.
- File: `dto/response/ApiResponse.java`.

NEVER wrap responses manually in controllers. See section 2.

## 2. Auto-wrapping via FormatRestResponse (ResponseBodyAdvice)

Controllers return plain types — `ResponseEntity<SomeResponse>`, `Page<SomeResponse>`,
or even `ResponseEntity<Void>`. The advice wraps everything automatically:

- Reads the real HTTP status from the servlet response (`201 Created` works).
- Plain body → `ApiResponse` with status + `@ApiMessage("...")` value or default `"Success"`.
- `Page<T>` body → pagination lives INSIDE data:
  ```json
  "data": { "meta": { "page": 0, "pageSize": 20, "pages": 3, "total": 42 },
            "result": [ ... ] }
  ```
  Built by `ResultPaginationDTO.from(page)` (meta fields: page, pageSize, pages=ceil(total/size), total).
  Controllers just return `Page<T>` — zero pagination code per endpoint.
- Pass-through untouched: bodies already of type `ApiResponse` (exception handler output),
  `String`, `org.springframework.core.io.Resource`, and excluded paths:
  `/api/v1/internal/**`, any `*webhook*` path, `*/health`, `*/version`
  (Feign targets, RustFS callbacks, CI probes must stay raw).
- File-streaming endpoints (`void` + HttpServletResponse) never reach the advice.

Files: `util/FormatRestResponse.java`, `util/annotation/ApiMessage.java`,
`dto/response/ResultPaginationDTO.java`. Add a custom success message with
`@ApiMessage("Students imported")` on the handler method.

## 3. GlobalExceptionHandler catalog

One `@RestControllerAdvice` class per service (`exception/GlobalExceptionHandler.java`),
returning `ApiResponse.error(...)` for every case:

| Exception | HTTP | Notes |
|---|---|---|
| `ResourceNotFoundException` | 404 | entity lookup misses |
| `BadRequestException` / `IllegalArgumentException` | 400 | business rule violations |
| `MethodArgumentNotValidException` | 400 | join field errors into `error` detail |
| `HandlerMethodValidationException` | 400 | Spring 6.1+ routes container-element validation (`List<@Valid T>`) here — MUST be handled or it falls to 500. Detail must include position + field, e.g. `[1].score: must be >= 0.00` (use `getParameterValidationResults()`; `ParameterErrors` → `FieldError.getField()` + `getContainerIndex()`) |
| `ConstraintViolationException` | 400 | |
| `HttpMessageNotReadableException` | 400 | malformed JSON body |
| `MethodArgumentTypeMismatchException` | 400 | bad UUID/path param |
| `MaxUploadSizeExceededException` | 413 | keep BEFORE generic MultipartException handler |
| `MissingServletRequestPartException` | 400 | include part name |
| `MultipartException` | 400 | malformed multipart body |
| `HttpRequestMethodNotSupportedException` | 405 | wrong HTTP verb |
| `MissingServletRequestParameterException` | 400 | includes missing param name |
| `HttpMediaTypeNotSupportedException` | 415 | unsupported Content-Type |
| `NoResourceFoundException` | 404 | unknown URL path |
| `Exception` | 500 | log full stack server-side, return generic message — keep LAST, it swallows everything unhandled |

Rules:
- Custom exceptions are tiny: `ResourceNotFoundException`, `BadRequestException`
  (`extends RuntimeException`, one String constructor).
- Services throw these instead of bare `RuntimeException` for expected failures.
- All error responses use the same envelope — never ad-hoc `{error: ...}` maps.

## 4. Soft delete

`BaseEntity` provides `id` (`@UuidGenerator`), `createdAt`, `updatedAt`, `deletedAt`.

- Annotate every BUSINESS entity with `@SQLRestriction("deleted_at IS NULL")`
  (`org.hibernate.annotations.SQLRestriction`, Hibernate 6+/7 — not deprecated `@Where`).
- NEVER annotate log tables (`HttpLog`) or similar non-domain entities.
- NEVER write `...AndDeletedAtIsNull` in repository derived-query names — the
  restriction appends the filter to every JPA read automatically.
- Delete = `entity.setDeletedAt(OffsetDateTime.now())` + save. Never hard DELETE.
- Caveat: soft-deleted rows are invisible to ALL JPA reads; reading them back
  requires native SQL.

## 5. Mapping with MapStruct

pom.xml wiring per service (this exact setup avoids the Lombok processor clash):

- Properties: `<mapstruct.version>1.6.3</mapstruct.version>`
- Dependency: `org.mapstruct:mapstruct:${mapstruct.version}`
- `maven-compiler-plugin` has TWO executions (`default-compile` AND `default-testCompile`);
  each `annotationProcessorPaths` lists, in order: lombok →
  `org.projectlombok:lombok-mapstruct-binding:0.2.0` → `org.mapstruct:mapstruct-processor`.

Mappers (`mapper/` package):

```java
@Mapper(componentModel = "spring")
public interface ClassMapper {
    ClassResponse toResponse(CourseClass courseClass);
}
```

- Inject mappers via Lombok `@RequiredArgsConstructor` final fields in services.
- Pure entity→DTO field copies go through mappers (enum→String maps via `.name()` automatically).
- Computed/composite assembly (totals, entries combining several sources) stays hand-written —
  do not force it through MapStruct.
- One style only: NO static `from()` factories on DTOs alongside mappers.
- After pom changes, verify generation: check
  `target/generated-sources/annotations/**/*MapperImpl.java` actually contains field setters.

## 6. Lombok trap: @Qualifier is NOT copied

Lombok's generated constructor does not carry field annotations. Two `MinioClient`
beans + `@Qualifier` on a final field silently injects the `@Primary` one everywhere.

Fix (required): write the constructor explicitly with `@Qualifier` on the PARAMETER:

```java
public RustFSService(MinioClient minioClient,
        @Qualifier("publicMinioClient") MinioClient publicMinioClient) {
```

Verify by checking the compiled class has `RuntimeVisibleParameterAnnotations`.

## 7. File upload endpoints

- Configure multipart limits explicitly in `application.yaml` (Spring default is 1MB):
  ```yaml
  servlet:
    multipart:
      max-file-size: 5MB
      max-request-size: 6MB
  ```
- Endpoint takes `@RequestParam("file") MultipartFile file`; Postman sends form-data, key `file`, type File.
- Guard in service before parsing: null/`isEmpty()` → BadRequestException;
  filename must match expected extension (case-insensitive, null-safe).
- Malformed rows are COUNTED as skipped in the result, never silently dropped.
- Stream-read IOException → throw `IllegalStateException` (honest 500), not IllegalArgumentException (would become 400).

## 8. Swagger / OpenAPI (springdoc)

- Boot 4.x requires springdoc **3.x**: `org.springdoc:springdoc-openapi-starter-webmvc-ui:3.1.0`
  (2.x does not support Boot 4). Gateway has no controllers — no springdoc there.
- Per-service `config/OpenApiConfig.java`: `@Bean OpenAPI` with title/version so tabs are
  distinguishable. Docs live at `/swagger-ui.html` (302 → `/swagger-ui/index.html`) and
  `/v3/api-docs` on each service's own port.
- CRITICAL: `FormatRestResponse.isExcluded()` MUST pass through `/v3/api-docs*` and
  `/swagger-ui*` paths — otherwise the advice wraps the OpenAPI JSON in the ApiResponse
  envelope and swagger-ui cannot parse it. Keep the exclusion when editing the advice.
- Security (wired 2026-09-30): each service's `config/SecurityConfig.java` permits
  `/actuator/**`, `/swagger-ui/**`, `/swagger-ui.html`, `/v3/api-docs/**`,
  `/api/v1/internal/**` — submission adds `/api/v1/submissions/webhook/**` — BEFORE
  `anyRequest().authenticated()`. Docs paths must stay reachable without a token
  (comment is already inside each OpenApiConfig.java). `PUBLIC_PATHS` is
  `public static final` because `HeaderAuthenticationFilter.shouldNotFilter` reads it;
  the two lists must stay in sync.
- Verified live: raw openapi json at `/v3/api-docs`, UI 200, business endpoints still enveloped.

## 9. Configuration: @ConfigurationProperties, not @Value

- Grouped settings live in a record per prefix in `config/`:
  ```java
  @ConfigurationProperties(prefix = "rustfs")
  public record RustFsProperties(String endpoint, String publicEndpoint,
          String accessKey, String secretKey, String bucketName) {}
  ```
- Registered by `@ConfigurationPropertiesScan` on the application class.
- Env overrides stay in `application.yaml` placeholders (`rustfs.access-key: ${RUSTFS_ACCESS_KEY:minioadmin}`)
  — Java code never references env vars directly; relaxed binding maps env to yaml to record.
- Inject the properties record (constructor/final field), never re-declare the same
  `@Value` fields in multiple classes — one source of truth.
- `@Value` is allowed ONLY for one-offs like `@Value("${spring.application.name}")`
  inside framework-ish beans (e.g. log-pattern decorators).
- Canonical example: submission-service `config/RustFsProperties.java`,
  `config/SubmissionProperties.java`, consumed by `RustFSConfig`, `RustFSService`,
  `SubmissionService`.

## 10. Gotchas

- Boot 4 auto-configures **Jackson 3** (`tools.jackson.databind.ObjectMapper`) — the old
  `com.fasterxml.jackson.databind.ObjectMapper` is NOT a bean anymore. New code injecting
  an ObjectMapper must import from `tools.jackson.databind`. Exceptions are unchecked there,
  so readTree/writeValueAsString need no throws clauses.
  **`JsonNode.asText()` is deprecated — use `JsonNode.asString()` instead** (`tools.jackson`
  renamed it). All production code already uses `.asString()`; if you write a new one, use
  `.asString()` — do not copy the old `.asText()` habit.

- `Map.of(...)` throws NPE on null VALUES — never feed it nullable data
  (e.g. computed averages). Use `Collections.singletonMap(k, v)` or a HashMap.
- Not-found is ALWAYS `ResourceNotFoundException` (404) — never IllegalArgumentException
  for a missing entity (that maps to 400 and splits the contract).
- Derived Spring Data query names validate at BOOTSTRAP, not compile: a wrong property
  in `findBy...` compiles clean but kills startup (`No property 'X' found`). Property
  name follows the FIELD, not the column (`latest`, not `is_latest`).
- Defensive Feign: wrap client calls that degrade gracefully (e.g. exercise score) in
  try/catch -> log.warn + return null, so a dependency outage never fails the whole endpoint.
  A call whose result is REQUIRED (cannot degrade) must still catch `FeignException` and map
  it to `502 BAD_GATEWAY` (`ResponseStatusException`): otherwise a read timeout
  (`RetryableException`) escapes and surfaces as Boot's generic `500` — no
  `@RestControllerAdvice` in ai-assistant-service to translate it (see `AiExplanationService`
  result fetch, fixed 2026-10-17).
- ENV OVERRIDES CANNOT CARRY UNDERSCORES INSIDE PACKAGE NAMES: relaxed binding turns
  `LOGGING_LEVEL_VN_EDU_PTIT_WEB_GRADING_SYSTEM` into `vn.edu.ptit.web.grading.system`
  (dots), which matches no logger. Alias instead: yaml
  `vn.edu.ptit.web_grading_system: ${app.log.level:INFO}` + env `APP_LOG_LEVEL`.
- LoggingAspect pointcut covers ONLY @Service + @RestController beans — never
  @ControllerAdvice/@Configuration (actuator/advice tracing is pure noise; Boot 4's
  health handler method is named `handle`, which defeats name-based filters).
- Feign `Client`-wrapping @Bean (e.g. audit-logging decorator) must NEVER take an
  injected `Client delegate` parameter: a `@FeignClient(configuration=...)` class runs
  in each client's child context where the wrapper is the SOLE `Client` candidate, so
  the parameter self-resolves -> `BeanCurrentlyInCreationException` at startup.
  Construct the delegate inline instead: `new Client.Default(null, null)` (exactly what
  the framework supplies here — no hc5/okhttp/loadbalancer Client customizations).
- **`/error` must be in `PUBLIC_PATHS`.** Boot renders servlet errors (404 unmapped route,
  405 wrong method, `ResponseStatusException`, 500) on a *fresh* dispatch to `/error` that
  the security chain evaluates again with a cleared context. If `/error` is not permitted it
  answers the entry-point `401` and every real status is masked — a non-owner `403`, a
  `feign.codec.DecodeException` `500`, and even `405` all surfaced as `401`. Bug found and
  fixed 2026-10-17 in `ai-assistant-service` (`SecurityConfig.PUBLIC_PATHS` + `"/error"`).
- **A Feign client calling a sibling controller must bind that service's `ApiResponse<T>`
  envelope, not the raw payload.** Controllers are wrapped by `FormatRestResponse`
  (`{status,message,data,error}`); only `/internal/**` and `/webhook` paths are excluded and
  stay raw. Binding `List<X>`/`X` directly throws `DecodeException: Cannot deserialize value
  of type ... from Object value (token START_OBJECT)`. Bind an `ApiEnvelope<T>` and read
  `.data()` — there is no unwrapping decoder. Reference:
  `ai-assistant-service` `ResultServiceClient`/`CourseServiceClient` (Review: 2026-10-17).
- **JPQL `lower(:param)` on a null String parameter needs an explicit cast on PostgreSQL.**
  Hibernate cannot infer the JDBC type of a null `String` parameter, so PostgreSQL binds it
  as `bytea` and `lower(bytea)` does not exist → `500 InvalidDataAccessResourceUsageException`.
  Always write `lower(cast(:param as string))` (matches the existing `:search` pattern in
  `AssignmentRepository.findMine`). Applies to every `lower(:optionalString)` in `@Query`
  JPQL where the param may be null. Found and fixed 2026-10-26 in `course-service`
  `AssignmentRepository.java` (`findMine`, `findPublishedForStudent`, `findPublishedPractice`).

## 11. Logging

- Every business service has `util/LoggingAspect.java` (`@Aspect`, spring-boot AOP via
  `org.aspectj:aspectjweaver` — Boot 4 has NO `spring-boot-starter-aop` artifact, add
  aspectjweaver directly, version managed by the BOM).
- Aspect traces at **DEBUG**: `-> Class.method(args)` entry (args truncated to 200 chars,
  MultipartFile summarized as name+size), `<- Class.method (Nms)` exit, `!! ...` ERROR on
  exceptions before rethrow.
- Pointcut covers @Service/@RestController/@ControllerAdvice/@RestControllerAdvice/
  @Configuration beans inside the service package; skips noise: HttpLog* classes,
  OpenApiConfig, health/version methods.
- Targeted business lines go in by hand at **INFO** where they mean something:
  operation start/end with counts (e.g. import results), WARN for rejected
  business rules (e.g. duplicate class creation).
- Log level: root stays INFO; every service yaml sets
  `logging.level.vn.edu.ptit.web_grading_system: DEBUG` so aspect traces appear
  while third-party libs stay INFO.
 - Services log JSON to stdout (logback-spring.xml + logstash encoder); locally read the
   console/IntelliJ, in cluster `kubectl logs -n web-grading deploy/<name>` or Loki.
 - Every service also mirrors the same JSON into a local WAL-style rolling file:
   `RollingFileAppender` named `FILE` in the same logback-spring.xml,
   with the path baked to the project dir via Maven resource filtering:
   `@project.basedir@/.log/app.log` (and same prefix in `fileNamePattern`).
   Relative `.log/` follows the JVM working dir, NOT the project — a launch
   from `src-services/` once created a stray `src-services/.log`, hence the
   absolute path. Filtering MUST use `@...@`: spring-boot-starter-parent sets
   `useDefaultDelimiters=false`, so `${project.basedir}` silently never
   substitutes (this also proves `application.yaml` `${...}` placeholders are
   safe). Scope filtering to logback-spring.xml ONLY (include-split in each
   pom) so yaml/SQL resources are never touched. The FILE appender and its root ref share one
   `<springProfile name="!stg &amp; !prod">` block (merged, not split
   across two blocks). `stg | prod` has stdout-only root. Rolling: `app-%d{yyyy-MM-dd}.%i.log` (`%i` = version number on
   size rollover), `maxFileSize=10MB`, `maxHistory=7`, `totalSizeCap=100MB`
   (deletes OLDEST archives first, active file untouched). Encoder reuses that
   service's own `ReadableLogstashEncoder` package. `.log/` dirs are gitignored
   (`**/.log/` in root `.gitignore`; a pre-existing `*.log` rule already covers
   the files). Caveat: IntelliJ runs that don't delegate to Maven copy
   resources unfiltered, leaving a literal `@project.basedir@` dir — harmless,
   app still runs.

## 11.5. Inbound http_log via HttpLoggingFilter (mandatory pattern)

- Every business service persists one INBOUND `http_log` row per request via
  `config/HttpLoggingFilter.java` (`@Component extends OncePerRequestFilter`,
  auto-registered; no HandlerInterceptor — interceptors cannot capture bodies).
- Shape: wrap in `ContentCachingRequestWrapper(request, 32*1024)` +
  `ContentCachingResponseWrapper`; `chain.doFilter`; build with `HttpLog.builder()`
  (`direction=INBOUND`, url via `sanitizeUrl()`, headers via `headersToJson()`,
  bodies via `truncate()`, `port=getLocalPort()`); `saveLog` guarded so logging
  never breaks the request; `copyBodyToResponse()` in `finally`.
- Spring 7 requires the `(request, contentCacheLimit)` constructor (no no-arg ctor);
  32KB cap bounds memory while `truncate()` enforces the 20KB stored cap.
- Skip request wrapping when `isFileContentType(request.getContentType())`
  (multipart/uploads would be buffered in memory); store null bodies.
- `shouldNotFilter`: `/actuator/*`, `/v3/api-docs*`, `/swagger-ui*`,
  `/swagger-ui.html`, `*/health`, `*/version`. Internal + webhook paths ARE logged.
- Outbound symmetry: every `@FeignClient` gets
  `configuration = FeignLoggingConfiguration.class`; `LoggingFeignClient.saveLog`
  stores `responseHeaders` too; Feign config constructs `new Client.Default(null, null)`
  inline, never injects `Client delegate` (startup cycle — see §10).
- Test per filter with `MockHttpServletRequest/Response` + lambda `FilterChain`
  (cast `res` to `HttpServletResponse`): INBOUND row content, exclusions skipped,
  multipart unwrapped + null body, `save()` throw still returns response.

## 11. General conventions

- All updates use `@PutMapping` — NEVER `@PatchMapping` (project-wide convention, keep it uniform).
- Uniqueness: ALWAYS pre-check before insert and fail with a descriptive
  `BadRequestException` (e.g. `"Class 'X' already exists in semester Y"`), even though DB
  unique partial indexes exist. The index is the race-condition backstop only;
  `DataIntegrityViolationException` → 409 CONFLICT is handled in every GlobalExceptionHandler.
  New write endpoints must follow this pattern (pre-check → descriptive error; upsert via
  find-or-create where updates are intended).

- DTO naming: `*Request` / `*Response` in `dto/request`, `dto/response`.
- Thin controllers; business logic in `@Service`; `@Transactional` on writes.
- Validation with jakarta annotations on request DTOs (`@NotBlank`, `@DecimalMin`, ...),
  activated with `@Valid` in the controller.
- List bodies: validate elements via the type argument — `@RequestBody List<@Valid Item>`
  (container-level `@Valid` on a List is deprecated, HV000271). Requires the
  HandlerMethodValidationException handler above.
- Every business service carries `spring-boot-starter-validation`; api-gateway does not
  (no request bodies).
- Identity: `X-User-Id` header, **no longer client-trusted** (Review: 2026-09-30, Pullfrog
  review feat/DAT-8). `security/HeaderAuthenticationFilter` builds a SecurityContext only
  when `X-Gateway-Secret` matches `gateway.security.secret` (env `GATEWAY_TRUSTED_SECRET`,
  constant-time compare, blank config = fail closed → 401), and skips `permitAll` prefixes
  via `shouldNotFilter` so nothing under them can inherit a context. Through the api-gateway
  the value comes from the validated JWT `sub`; the gateway strips client-sent `X-User-*`
  before it looks at the principal. `X-User-Roles` is deliberately **not** propagated —
  no `@PreAuthorize` consumer exists yet, so roles may return only behind this boundary.
  The three copies of the filter/config/properties are byte-identical modulo package; a fix
  must land in all three.
- Student-facing read endpoints live under `/api/v1/student/**` (gateway routes them to
   course-service). They are enrollment + `published` gated via `class_students.student_user_id`
   and sanitize `test_steps.config` (strip `connection`/`extract`/`expected`, drop
   `DELAY`/`EXTRACT` steps) so grading internals/credentials never reach students.
- `test_steps.description` = nullable lecturer-authored problem-set note. FE prefers it
   verbatim over auto-generated text derived from `config` (fallback only when empty).
- Per-plan submission: `submissions.planId` optional; `null` ⇒ executor grades all plans,
   set ⇒ only that plan. `results.is_latest` is unique per `(student_id, assignment_id, plan_id)`
   and `results.plan_weight` carries `test_plans.weight` so the assignment exercise score
   is the weight-weighted average of per-plan scores (`ResultService.weightedScoreByPlan`).
- The lecturer grading view (`ResultService.getByAssignment`) must return the rows that the
  exercise score is *made of* — the best attempt per plan — not the latest attempt. A single
  `perPlanBests` walk feeds both `maxPerPlanAverage` (the grade) and the displayed `results`,
  so the two cannot drift to different attempts (fixed 2026-10-17: detail row said 5 while
  the score said 10). When nothing is scorable, fall back to the latest rows so the detail is
  never blank; keep the `latest` flag on each row so "what was the newest" stays visible.
- Internal service-to-service APIs under `/api/v1/internal/**`: plain DTOs, no envelope,
  called via OpenFeign (`@EnableFeignClients` already on every application class).
  Gateway never routes internal paths.
- Feign target URLs NEVER carry env defaults inline in `@FeignClient`. The URL lives in
  `application.yaml` under a `feign:` block that references the env var, and the annotation
  references only the property:
  ```yaml
  feign:
    result-service:
      url: ${RESULT_SERVICE_URI:http://grading-result-service:8084}
  ```
  ```java
  @FeignClient(name = "result-service", url = "${feign.result-service.url}")
  ```
  For local runs add the env var (e.g. `RESULT_SERVICE_URI=http://localhost:8084`) to the
  service's `.env` file.
- Health/version/webhook endpoints stay raw (probe and CI contracts).
- Tests: small plain-JUnit tests next to the logic they cover (static helpers tested directly,
  pure logic with Mockito mocks); no heavyweight test infra. Run:
  `./mvnw test -Dtest='ClassName'` inside the service directory.
- Compile check per service: `./mvnw -q compile` from `src-services/<service>/`.

## 12. Definition of done — test before reporting

MANDATORY before telling the user a task is done:

1. **Unit tests**: cover every new/changed logic branch — boundaries, error paths,
   and edge cases (empty / null / invalid input / duplicates), not just the happy path.
   Style per §11: plain JUnit + Mockito, static helpers tested directly.
2. **Integration tests (when needed)**: if the change touches component wiring —
   controllers, repositories, Feign clients, config binding, file upload, messaging —
   verify real behavior by booting the service and exercising the actual endpoint
   (curl/Postman, check HTTP status + ApiResponse envelope), or a @SpringBootTest
   when a DB is reachable. Compile success is NOT verification.
3. **Regression**: re-run all existing tests for every touched service
   (`./mvnw test -Dtest='…'`) and fix or explain any failure — never ship with
   silently broken pre-existing tests.
4. **Report honestly**: state what was tested, how, and the result counts in the
   completion message ("verified live: 200 …", "7/7 tests pass"). If something could
   NOT be verified (e.g. no local DB), say so explicitly instead of claiming done.

5. **Postman collection is part of done**: every new public endpoint (and every
   changed endpoint's new param/behavior) gets a request in
   `src-services/docs/api/postman/Web grading service.postman_collection.json` under
   its service folder, with a saved **real** `response` for the happy path (200/201)
   **and** at least one error case (e.g. 404 Not Found, 400). Capture the bodies from
   a live boot of the service — never hand-write or guess response JSON. Internal
   `/api/v1/internal/**` endpoints are included when they have a caller contract worth
   exercising (e.g. `POST /api/v1/internal/results/weighted`). If the service cannot
   be booted in the environment, add the request definition (method/URL/headers/body)
   but leave `response` empty and say so — do not fabricate responses.
   **Gateway-hosted endpoints** (e.g. `POST /api/v1/account/change-password`) go in
   `Web grading service - gateway.postman_collection.json`, in the numbered folder
   that matches the domain (`01 · Lớp học & điểm` … `08 · Tài khoản & quản trị`);
   a throwaway Keycloak probe user (with an **email** — see keycloak skill §4) is the
   way to capture its live responses, and delete the probe afterwards.
   Collection conventions (rebuilt 2026-11-22, keep them):
   - `Authorization: Bearer {{accessToken}}` at **collection** level; folder
     `00 · Token (Keycloak)` mints lecturer/student/admin tokens by password grant
     (`wgs-postman`) and writes `accessToken`/`refreshToken`/`tokenExpiresAt` via test
     scripts — no Postman Environment and no manual token copy.
   - Never send `X-User-Id` / `X-User-Roles` / `X-Gateway-Secret` from Postman: the
     gateway derives them from the JWT and strips caller-supplied values.
   - Ids live in collection variables (`classId`, `assignmentId`, `planId`, `stepId`,
     `submissionId`, `uploadUrl`, …); create-requests fill them in test scripts instead
     of hardcoding UUIDs in URLs.
   - `/api/v1/internal/**` is not gateway-routed: keep it in `99 · Internal` with the
     service ports and say so in the description.
   - **Wrap every script body in `(function () { … })();`.** Postman concatenates the
     collection-level, folder-level and request-level scripts into ONE scope, so a second
     `const data` / `const body` anywhere in that chain aborts the whole script with
     `SyntaxError: Identifier 'data' has already been declared` (seen live 2026-11-22).
     An IIFE keeps each script's locals private and makes the collection composable next
     to user-added scripts.
6. **No all-args positional constructors**: every record constructor call with more
    than 2 positional arguments must use a builder (`X.builder().field(val)...build()`)
    or a named static factory method. This applies at all call sites AND inside helper
    methods. Use `@Builder` on the record (already configured project-wide via Lombok).
    See §§12.6–12.7 for the full rule and examples.

## 12.6. No all-args positional constructors (mandatory)

Every record/POJO constructor call with more than 2 positional arguments must
use Lombok `@Builder` and the builder pattern. Do NOT write:
```java
new MyDto(a.getId(), a.getName(), a.getType(), a.getConfig(), a.getWeight())
```
Do write one of:
```java
// builder inline
MyDto.builder().id(a.getId()).name(a.getName()).type(a.getType())
      .config(a.getConfig()).weight(a.getWeight()).build();
```

## 12.7. Named factory method (recommended)

When the same construction pattern is reused in a stream or helper, extract a
`static X of(Entity e)` method on the DTO (if it does not import the entity,
which would cause a circular dependency):
```java
public static MyDto of(Entity e) {
    return builder().id(e.getId()).name(e.getName())...build();
}
```
Then call sites read `.map(MyDto::of)` instead of a long lambda.
Factories go on the DTO when no entity import is needed; otherwise put the
builder chain directly at the call site in the service.
The rule triggers at >2 positional args — 1-2 arg constructors are fine as-is.

## 12.8. Controller @ExceptionHandler tests must use real Spring resolution

A controller test that calls the `@ExceptionHandler` method directly (or
calls the controller method and catches the raw exception) cannot fail if the
`@ExceptionHandler` annotation is later deleted — it asserts a method's return
value, not that Spring wires the handler. For any new/changed exception handler,
use `MockMvcBuilders.standaloneSetup(new Controller(...)).setControllerAdvice(new GlobalExceptionHandler())` and `perform(...)` so the real `ExceptionHandlerExceptionResolver` runs. `spring-boot-starter-test` is already on every service's classpath. (This caught a `MissingRequestHeaderException` → 500 gap in submission-service.)

## 12.9. Role enforcement: @PreAuthorize over trust-chained X-User-Roles (mandatory)

Roles ride the same trust boundary as identity, so nothing new is exposed:

1. **gateway** — `AuthenticationContextFilter` reads `realm_access.roles` from the validated
   JWT, keeps only `gateway.security.allowed-roles` (default `LECTURER,STUDENT`, yaml, not a
   secret) and forwards `X-User-Roles`, only alongside `X-Gateway-Secret`. Empty intersection
   ⇒ header omitted, never sent empty.
2. **service** — `HeaderAuthenticationFilter` parses the header into `ROLE_`-prefixed
   authorities **only after** `X-Gateway-Secret` matched (`shouldNotFilter` still skips the
   whole filter otherwise). No header ⇒ no authorities ⇒ every `@PreAuthorize` fails closed.
   Strip a caller-supplied `ROLE_` prefix before re-prefixing, so `ROLE_LECTURER` never
   becomes `ROLE_ROLE_LECTURER`.
3. **controller** — `@PreAuthorize("hasRole('LECTURER')")` placed directly above the mapping
   annotation. `@EnableMethodSecurity` is already on every service's `SecurityConfig`.

Split the two rules correctly: a **role** rule answers `403` (`@PreAuthorize`), an
**ownership** rule answers `404` via `ResourceNotFoundException` so an existing id stays
indistinguishable from a missing one. Where one role needs wider data than its own rows,
open a **separate owner-scoped route** in course-service (role-gated AND owner-scoped
before any Feign call) — never a role bypass inside the data service.

`UserPrincipal` is the only role-aware helper; do not hand-roll a `SecurityContextHolder`
reader. `SecurityUtils.hasRole` was removed in the role-split slice (it had zero callers
and its only historical use — the ownership bypass in data-service controllers — is the
anti-pattern §12.9 used to teach). Existing `standaloneSetup` controller tests do **not**
exercise `@PreAuthorize` (the controller is `new`-ed, so there is no proxy) — they keep
passing and must be complemented by a `@WebMvcTest`, never treated as coverage.

## 12.10. @WebMvcTest role-matrix recipe (Spring Boot 4) (mandatory)

Boilerplate for an authorization test, and the five things that break it:

```java
@WebMvcTest(controllers = XController.class)
@Import({SecurityConfig.class, HeaderAuthenticationFilter.class})
@EnableConfigurationProperties(GatewayTrustProperties.class)   // NOT @Import — see (2)
@TestPropertySource(properties = "gateway.security.secret=" + XTest.SECRET)
class XControllerAuthorizationTest {
    @Autowired WebApplicationContext ctx;
    @Autowired FilterChainProxy securityFilterChain;
    @MockitoBean XService xService;      // (1) Boot 4: @MockBean is gone
    @MockitoBean HttpLogService httpLogService;
    private MockMvc mockMvc;

    @BeforeEach void build() {           // (4) chain only — see below
        mockMvc = MockMvcBuilders.webAppContextSetup(ctx).addFilters(securityFilterChain).build();
    }
}
```

1. `@MockitoBean` (from `spring-test`), not `@MockBean` — Spring Boot 4 removed `@MockBean`.
   Besides the controller's own service you must mock `HttpLogService`: `HttpLoggingFilter`
   is a `Filter`, and the `@WebMvcTest` slice includes `Filter` beans, so it fails to build
   without its repository-backed dependency.
2. `@EnableConfigurationProperties(Record.class)`, never `@Import(Record.class)` — a plain
   `@Import` registers the record as an ordinary bean and its constructor gets autowired
   instead of bound from `gateway.security.*` (`No qualifying bean of type 'java.lang.String'`).
3. Dependency: Spring Boot 4 moved the slice annotations out of `spring-boot-test-autoconfigure`.
   Add test-scoped `org.springframework.boot:spring-boot-webmvc-test`; the annotation is
   `org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest`.
4. Build `MockMvc` from the `FilterChainProxy` yourself. The auto-configured `MockMvc` adds
   every `Filter` bean **ahead of** `springSecurityFilterChain`, which inverts the container's
   order (there the chain's `-100` runs first and the chain-external filter copy is a
   `OncePerRequestFilter` no-op). With the order flipped, the outer copy marks the request
   already-filtered, the copy *inside* the chain is skipped, `SecurityContextHolderFilter`
   resets the context, and **every** request answers 401 — including a correct secret.
5. Drive requests with the real trust headers (`X-User-Id` + `X-Gateway-Secret` +
   `X-User-Roles`), not `@WithMockUser`/`user()`: those test a wiring path no request in this
   system takes. Assert the fail-closed case (no `X-User-Roles` ⇒ 403) explicitly — it is the
   property that makes a missing gateway allowlist harmless.

Java note: a text block needs a line terminator after `"""`, so `"""[{"a":1}]"""` is a
compile error (`';' expected`). Use a normal escaped string for one-line JSON.

## 12.11. Two audiences on one resource: split the route, authorize before any downstream read (mandatory)

When the same payload is reachable by two roles under different ownership rules, add a
**second route** — never a second `@PreAuthorize` branch on the existing one. Live case
(UC-18/UC-19): the AI explanation is readable by the student who owns the submission
(`/api/v1/ai/submissions/{submissionId}/explain`, `hasRole('STUDENT')` +
`caller == result.studentId`) and by the lecturer who owns the assignment
(`/api/v1/ai/assignments/{assignmentId}/submissions/{submissionId}/explain`,
`hasRole('LECTURER')` + ownership of that assignment). The lecturer route carries the id the
ownership check runs against. One path answering to both roles is exactly how the removed
`hasRole("LECTURER")` bypass in result-service came about (§12.9).

1. **`@PreAuthorize` is the role gate, the ownership check is a separate step, and both are
   required.** The role says *who* may call; ownership says *which rows*. Failure to
   establish ownership answers `404`, never `403` (§12.9).
2. **Authorize before reading any downstream data.** The lecturer path confirms assignment
   ownership before result-service is called at all, so a foreign submission id cannot even
   be probed. Order: role gate → ownership (in the service that owns the parent) → fetch the
   child rows → guard the pair.
3. **Guard the id pair.** With both a parent and a child id in the path, verify
   `child.parentId == requestedParentId` and answer `404` on mismatch; otherwise a caller can
   pair their own parent id with someone else's child id.
4. **Let the ownership check double as the metadata read.** The owner-scoped
   `GET /api/v1/assignments/{id}` already returns the assignment the prompt needs, so
   authorizing costs no extra call.
5. **Identity-free internal routes carry the implicitly-authorized read.**
   `GET /api/v1/internal/results/submission/{submissionId}` sends no `X-User-Id` and is not
   enveloped; it exists for a caller that has *already* authorized and needs rows the
   identity-checked route refuses (a lecturer is not the submission's owner, so the public
   route answers `403`). It performs no checks of its own — call it only after step 2.
6. **Verify the owner a cache row carries.** A cached row for the submission whose
   `studentId` is not the resolved owner answers `404`; a lecturer-triggered generation
   persists under the **student's** id, which is what warms the cache the student reads next.
7. **An outage on any downstream call is `502`, not `500`, and the guard is written once per
   dependency.** "Not owned" and "no rows" are `404`; "cannot verify" fails closed as
   retryable `502`. Two audiences reading the same dependency must not each hand-roll that
   mapping: the lecturer path once read result-service without the `FeignException` guard the
   student path had, so a timeout escaped as a raw `500`. Route every read of a dependency
   through one helper that owns both the `502` mapping and the empty→`404` check, so the two
   audiences cannot drift. The §22 rule (no DB transaction spanning a remote call) applies to
   the whole authorize step.
8. **Forward `X-User-Roles` when the downstream endpoint is role-gated.** A Feign call to a
   `@PreAuthorize("hasRole('LECTURER')")` route that sends only `X-User-Id` +
   `X-Gateway-Secret` gets `403` (no authorities ⇒ fail closed), and a catch-all
   `FeignException` handler reports that as **502** — a misleading symptom for a missing
   header. Assert only the role this service already verified on its own inbound request;
   forward nothing the caller did not have.

## 12.12. Student-facing read DTOs must not carry executor/grader flags (mandatory)

`test_steps.is_required` is executor cascade semantics: a failing `required` step makes the
following steps `SKIPPED` (`GradingOrchestrator` + `SKIPPED_REQUIRED_FAILED`). It is **not**
"the student must answer this question". Serving it to students — and, worse, to the AI
assistant tools that forward the response body verbatim to the model — made the agent tell
students a step was mandatory.

1. **Split the DTO, do not null the field.** `PlanResponse` /`StepResponse` stay the
   lecturer/executor contract (they feed the step editor's `required` switch and the internal
   `InternalStepDto`). Student reads use `StudentPlanResponse` / `StudentStepResponse`
   (`course-service/dto/response/`), which have no `required` — so no `"required": null` can
   leak into an LLM prompt either. `StudentStepResponse` also drops `expectedResult` (the
   grader's answer key); document **every** deliberate omission in the DTO Javadoc, not just
   the newest one.
2. **Sanitize in the mapper, test the serialized JSON.** `StudentAssignmentService
   .toSanitizedStep` builds the reduced DTO; `StudentAssignmentServiceTest
   .listPlans_neverSerializesRequiredFlag` asserts the serialized payload contains no
   `required` key (compile-time absence alone is not verification).
3. **AI tool schemas need the same discipline.** Tool input schemas that describe a step must
   declare `required` at step level with an explicit description ("bước phụ thuộc — fail thì
   các bước sau SKIPPED; KHÔNG phải 'sinh viên bắt buộc làm câu này'") and must never offer a
   `config.required` property: `StepConfigValidator`/`PlanCorpusTest` reject that key, so
   advertising it in `DomainApiTool.stepConfigSchema()` made the model emit invalid steps.
   Guard schema shape with a test (`DomainApiToolTest.stepSchemaKeepsRequiredAtStepLevelOnly`).

## 12.13. Paged read + optional user filter: filter in the query, return filtered total (mandatory)

A paged roster/transcript without a filter is unusable at 100+ rows, and client-side
filtering is wrong once the server paginates — you would only search the current page.

1. **Filter in the repository query, not in the service.** `ClassStudentRepository
   .findByClassIdFiltered(classId, pattern, pageable)` keeps `meta.total` equal to the
   matched rows, so the FE pager matches the filter. A `Page.empty(pageable)` short-circuit
   for an empty page stays as-is.
2. **Build the LIKE pattern once in the service** (`ScoreService.likePattern`): trim +
   `toLowerCase(Locale.ROOT)`, escape `\`, `%`, `_` (backslash first), wrap in `%...%`,
   and return `null` for blank so one `:searchPattern is null` branch disables the filter.
   The JPQL side must declare `escape '\'`; typed `%`/`_` then stay literal
   (`ClassStudentTranscriptFilterTest.typedWildcardsStayLiteral`).
3. **Keep the parameter optional** (`@RequestParam(required = false)`) so existing callers
   and the AI tools keep working; document the new param in
   `docs/api/docs/<service>/<controller>.md` and in `usecase-flows.md` in the same task.
4. **Search the columns the user thinks in.** For a roster that is code **or** name; a
   filter that only matches the code looks broken to anyone reading names.

## 13. Verification

- Compile success is NOT verification. Tests must pass (`./mvnw test`).
- If the local Postgres container is not running, tests will fail with
  `FATAL: database does not exist` — start it and re-run.
- Pre-existing broken services (e.g. `submission-service`'s missing
  `KafkaTemplate<String, WgsEvent<?>>` bean) are known blockers; document
  them, do not fabricate responses.

## 14. Typed KafkaTemplate for generic event types (mandatory)

When a service uses `KafkaTemplate<String, CustomEvent<?>>` (typed generic),
Spring Kafka auto-config only creates `KafkaTemplate<String, Object>`.
This causes `No qualifying bean of type 'KafkaTemplate<String, CustomEvent<?>>'`.

Fix: create a `KafkaConfig` class in the service's `config/` package that
provides a typed `ProducerFactory` and `KafkaTemplate` bean.
The `application.yaml` already has `spring.kafka.*` properties — inject them via a
`@ConfigurationProperties` record instead of `@Value`:

```java
@Configuration
public class KafkaConfig {
    private final KafkaProperties props;

    public KafkaConfig(KafkaProperties props) { this.props = props; }

    @Bean
    public ProducerFactory<String, MyEvent<?>> producerFactory() {
        Map<String, Object> propsMap = new HashMap<>();
        propsMap.put(ProducerConfig.BOOTSTRAP_SERVERS_CONFIG, props.bootstrapServers());
        String jaasConfig = props.properties().sasl().jaas().config();
        if (jaasConfig != null && !jaasConfig.isBlank()) {
            propsMap.put("sasl.jaas.config", jaasConfig);
        }
        propsMap.put("security.protocol", props.properties().security().protocol());
        propsMap.put("sasl.mechanism", props.properties().sasl().mechanism());
        propsMap.put("ssl.endpoint.identification.algorithm",
                props.properties().ssl().endpoint().identification().algorithm());
        propsMap.put("ssl.truststore.type", props.properties().ssl().truststore().type());
        propsMap.put("ssl.truststore.location",
                props.properties().ssl().truststore().location());
        propsMap.put(ProducerConfig.KEY_SERIALIZER_CLASS_CONFIG, StringSerializer.class);
        propsMap.put(ProducerConfig.VALUE_SERIALIZER_CLASS_CONFIG, JsonSerializer.class);
        return new DefaultKafkaProducerFactory<>(propsMap);
    }
    @Bean
    public KafkaTemplate<String, MyEvent<?>> kafkaTemplate() {
        return new KafkaTemplate<>(producerFactory());
    }
}

// Binds spring.kafka.properties.* / spring.kafka.producer.* — keep the record
// shape aligned with application.yaml or keys silently bind null. Compact
// constructors supply per-node defaults so a dropped yaml subtree degrades
// to defaults instead of NPEing on the next deref.
@ConfigurationProperties(prefix = "spring.kafka")
public record KafkaProperties(
    String bootstrapServers,
    Properties properties,
    Producer producer
) {
    public KafkaProperties {
        if (bootstrapServers == null) bootstrapServers = "localhost:9092";
        if (properties == null) properties = new Properties(null, null, null);
        if (producer == null) producer = new Producer(null, null);
    }
    public record Properties(Security security, Sasl sasl, Ssl ssl) {
        public Properties {
            if (security == null) security = new Security(null);
            if (sasl == null) sasl = new Sasl(null, null);
            if (ssl == null) ssl = new Ssl(null, null);
        }
    }
    public record Security(String protocol) {
        public Security {
            if (protocol == null) protocol = "SASL_SSL";
        }
    }
    public record Sasl(String mechanism, Jaas jaas) {
        public Sasl {
            if (mechanism == null) mechanism = "SCRAM-SHA-256";
            if (jaas == null) jaas = new Jaas(null);
        }
    }
    public record Jaas(String config) {
        public Jaas {
            if (config == null) config = "";
        }
    }
    public record Ssl(Endpoint endpoint, Truststore truststore) {
        public Ssl {
            if (endpoint == null) endpoint = new Endpoint(null);
            if (truststore == null) truststore = new Truststore(null, null);
        }
    }
    public record Endpoint(Identification identification) {
        public Endpoint {
            if (identification == null) identification = new Identification(null);
        }
    }
    public record Identification(String algorithm) {
        public Identification {
            if (algorithm == null) algorithm = "https";
        }
    }
    public record Truststore(String type, String location) {
        public Truststore {
            if (type == null) type = "PEM";
            if (location == null) location = "docker/kafka-ca.pem";
        }
    }
    public record Producer(String acks, Integer retries) {
        public Producer {
            if (acks == null) acks = "all";
            if (retries == null) retries = 3;
        }
    }
}
```

Properties come from `application.yaml` (`spring.kafka.bootstrap-servers`,
`spring.kafka.properties.*`, `spring.kafka.producer.*`).
Use `org.apache.kafka.common.serialization.StringSerializer` for keys.
The `JsonSerializer` handles the custom event type via Jackson.
Cover the binding with a test (`ApplicationContextRunner` + property values
mirroring `application.yaml`, asserting the producer config map — notably
`sasl.jaas.config`, `acks`, `retries`) so a record/yaml shape drift fails
fast instead of silently publishing with nulls.

See `src-services/submission-service/src/main/java/.../config/KafkaConfig.java` for a working example.

## 15. Kafka consumers need @EnableKafka + manual factory (mandatory)

Boot 4 ships NO Kafka auto-configuration (`spring-boot-autoconfigure` contains
zero Kafka classes) and spring-kafka 4.x provides none either — its
`KafkaBootstrapConfiguration` registers ONLY the annotation processor + endpoint
registry, and only when `@EnableKafka` is present. Without it, `@KafkaListener`
methods are silently ignored: context boots fine, no container, no consumer,
zero log output (not even at DEBUG). Verified via jar inspection + bytecode.

Every consuming service therefore needs BOTH (see executor-service
`config/KafkaConfig.java`):

1. `@EnableKafka` on the application class.
2. A `config/KafkaConfig.java` with `ConsumerFactory<String, String>` and a
   `ConcurrentKafkaListenerContainerFactory<String, String>` bean named exactly
   `kafkaListenerContainerFactory` (the default name the post-processor looks up).
   Read props from a `@ConfigurationProperties(prefix = "spring.kafka")` record
   (see §14 for the pattern), never `@Value`. Use
   kafka-clients config constants (`ConsumerConfig.*`, `SslConfigs.*`,
   `SaslConfigs.*`, `CommonClientConfigs.*`), never raw strings. Omit blank
   `sasl.jaas.config` (local runs leave `KAFKA_USERNAME`/`KAFKA_PASSWORD` empty).
   Ack mode via `ContainerProperties.AckMode.valueOf(ackMode)` so yaml stays
   the single source of truth.

Tests must construct `KafkaConfig` via `new KafkaConfig(new KafkaProperties(...))`
— the class has no no-arg constructor. Build a full `KafkaProperties` record
and pass it through the constructor; do NOT use `ReflectionTestUtils.setField()`
on `KafkaConfig` fields (they live on `KafkaProperties`). See
`src-services/executor-service/src/test/java/.../config/KafkaConfigTest.java`.

## 15.5. Executor service production patterns (mandatory)

**Testcontainers must use the containerized constructor.** The
`ComposeContainer(File)` constructor puts testcontainers in Local Compose
mode which requires a host `docker` CLI binary. The runtime image
(`eclipse-temurin:21-jre`) ships no `docker`, so every grading job's boot
step fails. Always use:
```java
new ComposeContainer(new DockerImageName("docker:25.0.5"), composeFile.toFile())
```
Add `import org.testcontainers.utility.DockerImageName`.

**@Async must use a dedicated TaskExecutor with explicit rejection.** Boot's default `applicationTaskExecutor`
has core=8 and unbounded queue, which violates the single-job DinD gate
(§15). Define a bean in the application class:
```java
@Bean(name = "gradingTaskExecutor")
public Executor gradingTaskExecutor() {
    ThreadPoolTaskExecutor executor = new ThreadPoolTaskExecutor();
    executor.setCorePoolSize(1);
    executor.setMaxPoolSize(1);
    executor.setQueueCapacity(10);
    executor.setThreadNamePrefix("grading-");
    executor.initialize();
    return executor;
}
```
Then annotate `@Async("gradingTaskExecutor")` on the grading method.
Keep the default `AbortPolicy` — NEVER `CallerRunsPolicy`: it runs a full
grading inline on the caller thread, which blocks the single Kafka listener
thread past `max.poll.interval.ms` (consumer rebalance) and breaks the gate.
Instead catch `org.springframework.core.task.TaskRejectedException` at every
`gradeAsync` call site (consumer handler, reaper, reset controller): log a
warning and leave the job `PENDING` — the 5-min reaper recovers it.

**StaleJobReaper must never reap RUNNING.** Wall-clock alone cannot tell a live
worker from a dead one, so re-enqueueing `RUNNING` double-grades live jobs
(`startedAt` is stamped at FETCHING onset and the true budget lives in
per-assignment config the reaper can't see). Keep `RUNNING` out of `ACTIVE`.
A dead-`RUNNING` job recovers via manual reset: `ResetGradingJobService.reset()`
accepts every non-terminal status (`PENDING/FETCHING/BUILDING/RUNNING/FAILED`)
and refuses only `DONE` (re-grading it would post a duplicate result row).
Enforce the documented invariant instead: `stale-after-minutes` must exceed
startup + execution timeouts. Saturated reaper submits must NOT burn a retry:
increment `retryCount` only after `gradeAsync` accepts the task.

**StepRegistry must throw IllegalArgumentException.** `GradingOrchestrator.runStep`
catches `IllegalArgumentException` around `stepRegistry.of(...)`. If
`StepRegistry.of()` throws `IllegalStateException`, the guard is dead and
unknown step types abort the whole job with a misleading message.

**ResetResult must carry the GradingJob.** Controllers and event handlers
need the stored job fields (assignmentId, studentId, planId, rustfsPath)
to re-grade correctly — they must not come from the caller's request body.
`ResetResult` carries both the `jobId` and the `GradingJob` object so
callers read fields from the stored data.

**Saga cleanup must delete steps for ALL sagas.** `GradingSagaRepository.findByJobId`
returns a `List<GradingSaga>` (a job can have multiple sagas across attempts).
Iterate the list and delete steps for each saga, not just `findFirstByJobId`.

**firstServiceWithPorts must identify the app service.** A typical student
compose has both a DB and an app service publishing ports. Picking the first
with ports often selects the DB. Use a heuristic that excludes database-named
services (name contains "db", "database", "postgres", "mysql", "mongo", "redis", "kafka").

**Zip extraction drops Unix mode bits — restore wrapper +x.** `java.util.zip`
unzipping ignores entry permissions, so `mvnw`/`gradlew` (755 in git) land
644 in the grading work dir and the DinD `docker build` dies at `RUN ./mvnw`
with "Permission denied" (exit 126). `ArtifactService` re-applies `rwxr-xr-x`
to those two names at the workdir root right after unzip, best-effort only
(never fail grading on a chmod error). Fix belongs in the executor, not the
student Dockerfile — submissions bring their own Dockerfiles.

**Wrapper-only distributionUrls are rewritten to a pinned full Maven.**
Published `maven-wrapper-distribution` artifacts (≈65KB, scripts + wrapper
jar only) contain no Maven binaries, so any submission pointing at one fails
its build deterministically. `ArtifactService` rewrites such URLs to
`executor.maven.pinned-distribution-url` (default: full `apache-maven-3.9.9`)
and drops a stale `distributionSha256Sum` alongside; full-Maven URLs, Gradle
and wrapper-less projects pass through untouched; blank pin disables the
rewrite. Bump the pin deliberately via config/env (`EXECUTOR_MAVEN_PINNED_URL`) —
never resolve "latest" at runtime, grading must stay reproducible.

**Result posting must retry with backoff, skipping validation errors.** `postResult` attempts delivery up to 3 times
with a linear backoff (`attempt * 2000L` ms) between attempts, since tight
retries complete in milliseconds and never outlast a transient outage.
Skip retry on deterministic client errors: a `feign.FeignException` with a
4xx status other than 408/429 is logged once and returned (retrying a
validation 400 just re-posts the same rejected body). Interrupt during sleep
restores the flag and stops retrying.

## 16. Internal reset/rerun API for FAILED grading jobs (mandatory)

`GradeSubmissionHandler` catches `DataIntegrityViolationException` on
`uk_grading_jobs_submission` and previously just logged "skipping" —
FAILED jobs were permanently stuck. Now the handler calls
`ResetGradingJobService.reset()` which resets the job + saga + saga steps
+ step results to allow re-execution.

Every consuming service with a unique constraint on a business key
needs a reset mechanism:

1. **`controller/ResetXxxController.java`** — `@RestController` at
   `/api/v1/internal/grading-jobs` (or the relevant domain), one
   `@PostMapping("/{submissionId}/reset")` accepting a request body with
   the original event params.
2. **`service/ResetXxxService.java`** — `@Transactional` method that:
   - Finds the existing row by business key, returns false if not FAILED
   - Deletes all `grading_step_results` for the job
   - Resets the saga (`resetByJobId` to `STARTED`) and deletes saga steps
   - Resets the job to `PENDING`, clears `errorMessage`/`startedAt`/`completedAt`, increments `retryCount`
   - Does NOT call `gradeAsync` inside `@Transactional` (race condition) — returns `ResetResult` to the caller
3. **Caller calls `gradeAsync` separately** after `reset()` returns and
   the `@Transactional` commits (done in controller and handler catch block).
4. **`GradingJob` entity** needs `traceId` column (add V6 migration) to
   track the original wgs-events trace for debugging.

Repositories needed: `findBySubmissionId`, `deleteByJobId`,
`findFirstByJobId`, `resetByJobId`, `deleteBySagaId`.

Also update §15 to note: `@Transactional` methods must not call `@Async`
inside the same call stack — call it after the method returns to avoid
reading uncommitted rows in the async thread.

## 17. Utility constant classes must not be instantiable (mandatory)

A utility class containing only nested static constant groups must declare
exactly one private no-argument constructor. Do not add a second constructor
while reorganizing constants; duplicate constructors cause
`'Constant()' is already defined` compilation errors. Prefer an empty private
constructor unless an explicit defensive exception is required by the project.

## 18. Review-comment references must be real; bulk writes must be re-keyed per service

Two hard rules surfaced by the Pullfrog review of the Docker-image feature:

1. **Never leave `Pullfrog PR #N` in review comments.** Every `// Review:` marker
   must cite the actual PR number the comment landed in. A `#N` placeholder
   makes the trace unresolvable for future readers and is caught by reviewer
   lint. Audit all comment sites when a PR merges.
2. **Never copy a bulk repository call (a `@Modifying` update, or any call that
   mutates a table keyed by an id) from one service to another without
   verifying which column it binds.** `docker_images.id` and `assignments.id` are
   independent UUID sequences from separate generators — a call keyed on
   `assignment_id` with an image-id argument writes nothing in the normal case
   and silently detaches another lecturer's data if it ever matches. Before
   moving a repository call, trace the `@Param` binding against the argument's
   domain identity, and re-check whether the source service's *comment*
   describes its own behaviour or was copied verbatim.

   Safe-pattern test: if the call's `@Param` name does not match the argument
   you are passing, it is wrong.

## 19. Unreachable cascade is still wrong

If a repository query is guarded by `@SQLRestriction("deleted_at IS NULL")`
(or equivalent), a caller that reaches its post-guard branch has **zero
live rows to touch**. Adding a cascade `@Modifying` write there is a no-op
and adds no value; if the guard's intent is to *refuse* (throw on live rows),
the cascade is unreachable by design and should be removed rather than
added. When in doubt, run a grep for the repository method and read its
`@Query`/derived-name binding before assuming it operates on the same id
space as the caller.

## 20. Package structure: singular names + responsibility split (mandatory)

### 20.1 Package names are singular

Every package name is singular, matching the convention Spring itself uses
(`@Service` → `service`, `@Repository` → `repository`, `@Controller` → `controller`):

`entity`, `repository`, `service`, `config`, `controller`, `mapper`,
`client`, `dto`, `event`, `util`, `exception`.

Never `entities` or `repositories`. This is not optional on any service.

### 20.2 `service/` splits by responsibility

When a `service/` package holds more than roughly six unrelated classes,
split it into job-named subpackages (executor-service uses
`grading/`, `docker/`, `scoring/`, `step/`, `db/`, `infra/`).
Pick the subpackage name from the *job* the class performs, not its
adjective or noun form.

### 20.3 Interface + hand-written impl live in `<pkg>/impl/`

An interface with a hand-written implementation puts the implementation in
`<pkg>/impl/`, and the test for that implementation follows the same path.

Two deliberate exclusions:
- **Spring Data repositories** stay flat — their implementation is a
  Spring-generated proxy, and a physical impl file would conflict.
- **MapStruct mappers** stay flat by default — generated code lands in the
  mapper's own package. Nest them only if `implementationPackage` is set
  explicitly on the `@Mapper` annotation.

### 20.4 Exceptions live in `exception/`

Top-level exception classes are never buried inside `service/` or a subpackage.
They belong in `exception/` at the service root.

### 20.5 `config/` is never relocated

`config/` must not move. `logback-spring.xml` hardcodes the encoder FQN
(`…config.ReadableLogstashEncoder`), and application config keys the root
logger off the service root package. Moving `config/` silently breaks startup
logging. Import statements *inside* `config/` may still need rewriting when a
class it imports is moved elsewhere.

### 20.6 Tests mirror the class they exercise

A test class lives in the package of the class it primarily tests, not in a
flat `service/` mirror. After a split, a test that used to sit next to the
moved class is relocated alongside it.

### 20.7 Splitting a package is not only renames

Classes that shared a package had **no import statements** for each other.
Moving one into a subpackage turns that implicit visibility into a compile
error: add explicit imports for every formerly-adjacent type, then run a
compile loop (`mvn -q clean compile` → fix → repeat) until clean. If a
package-private type is used from the new subpackage, promote it to `public`
and state why in a short in-file comment.

## 12. Structured search filter abstraction

When a list endpoint needs a single `search` query param that supports multiple
fields, use the `spec/filter/` abstraction instead of ad-hoc parsing in the
controller or service.

Package layout:
```
spec/filter/
  FilterParser.java         — generic parser: field:value;field2:value2 → Map<String,String>
  FilterSpecifications.java — reflective composition: AND-s one predicate per non-null field
  LikePatterns.java         — shared LIKE escaping (\ → \\, % → \%, _ → \_)
  InvalidFilterException.java — extends BadRequestException → 400 automatically
  ClassFilter.java          — entity-specific typed record with parse() factory
```

Flow:
1. Controller receives raw `search` string.
2. Service calls `ClassFilter.parse(search)` — validates format, rejects unknown fields with 400.
3. Repository `findMine` receives typed `ClassFilter` and calls
   `CourseClassSpecifications.from(filter)`.
4. `from()` delegates to `FilterSpecifications.compose(filter, builders)` which
   reflects over the record's accessors and AND-s matching specs.

Adding a searchable field = one new constant in `CourseClassAttr.SEARCHABLE` +
one new `xxxMatches()` spec method + one entry in the builders map in `from()`.

Security rules:
- Field names come from a hard-coded allow-list (`CourseClassAttr.SEARCHABLE`);
  unknown fields → 400, never reach SQL as data.
- Values are always bound parameters after escaping — no string concatenation
  into JPQL/SQL.
- Do NOT add `sort` to the search param; if sorting is needed later, it goes
  through its own allow-list because Spring does not validate `Sort` params.

Error semantics: malformed input returns 400 with a message naming the offending
field and listing allowed fields. Blank/null `search` returns unfiltered 200.


## 21. Public endpoint that must never answer 401: split SecurityWebFilterChain (mandatory)

`permitAll()` does NOT guarantee "never 401" on a chain that also carries
`oauth2ResourceServer`: a request with an invalid/expired `Authorization` header hits the
resource-server entry point *before* authorization and gets 401 anyway (Pullfrog review
2026-10-04, `POST /api/v1/account/change-password`). If an endpoint's contract says
"public, and a stray bearer must be ignored" (forced-change login flow would otherwise
loop through the FE's silent-refresh → `/login` redirect):

- Give the path its **own `@Bean @Order(1)` chain** with
  `.securityMatcher(ServerWebExchangeMatchers.pathMatchers("/api/v1/account/**"))`
  (Spring Security 7: `securityMatcher(...)` takes a `ServerWebExchangeMatcher`, not
  varargs — the `pathMatchers` overload is gone) and **no `oauth2ResourceServer`**.
- The main chain keeps `oauth2ResourceServer` and lists only `/actuator/**` (etc.) in
  `PUBLIC_PATHS` — do not leave the public path in both.
- Make exposure **conditional**: `@ConditionalOnProperty(prefix = "rate-limit",
  name = "enabled", havingValue = "true")` on the controller + base default
  `false` in `application.yaml` → an unconfigured deployment answers 404 (fail-closed)
  instead of exposing the path. Local/dev profile sets `true`. This switch is a gate,
  not a limiter — never document 429s for it until a limiter exists.
- **Test the invariant with the filter chain in the path**: `WebTestClient
  .bindToApplicationContext(ctx)` keeps `WebFilterChainProxy` in the route
  (`bindToController` / controller-only tests cannot see it and pass even when the
  split chain regresses). `@AutoConfigureWebTestClient` is unavailable in Boot 4 —
  build the client in `@BeforeEach`. Use `@SpringBootTest(properties =
  "rate-limit.enabled=true")` because the base default now hides the controller.
- Config knob goes through `@ConfigurationProperties` if it grows past the one
  `@ConditionalOnProperty`; a lone boolean switch on the controller is fine as-is.

## 22. No DB transaction across a remote/LLM call; cache races use the index (mandatory)

Review: 2026-10-17, Pullfrog (`ai-assistant-service`).

- **Never put `@Transactional` on a method that performs a Feign/HTTP call or an
  LLM completion.** With Hikari `maximum-pool-size: 10`, one such method holds a
  connection for the whole multi-second round trip and starves concurrent
  requests. Read what you need, call the remote, then persist — each repository
  call already runs in its own short transaction. Same spirit as §16's
  `@Transactional`-must-not-call-`@Async` rule.
- **An idempotency/cache guard that is only an app-level pre-check is a race.**
  Two concurrent requests both miss the check and both insert. Back it with a
  **partial unique index** (`WHERE deleted_at IS NULL`, matching the entity's
  `@SQLRestriction`), ship it as a **new migration** (never edit an
  already-applied `V1`), and handle the loser: catch
  `DataIntegrityViolationException`, re-read the winner's row, return it
  (idempotent) instead of surfacing a 500.
- **A service with no `ApiResponse` envelope / no `GlobalExceptionHandler`**
  (raw-DTO services) must handle that conflict inline — §11's
  "`DataIntegrityViolationException` → 409 in every GlobalExceptionHandler"
  assumes the envelope exists.
- **Never hardcode a value that already lives in a `@ConfigurationProperties`
  record** (e.g. writing an entity's `model_name` as a literal while
  `AiModelProperties.modelName()` holds the configured value). Inject the record
  and read it — one source of truth (§9).
- **Mapping an optional list field must not feed a null stream.** A DTO field
  that can be absent (`actionableHints`, `learningKeywords`) makes
  `stream().flatMap(s -> s.getX().stream())` throw NPE on the null. Use
  `Optional.ofNullable(s.getX()).orElse(List.of()).stream()`.
  Covered by `AiExplanationServiceTest.explainSubmission_doesNotThrow_whenStepHintsAreNull`.

## 23. Local run: no dotenv loader — set the env vars yourself (mandatory)

Services do NOT load `.env` at runtime (no dotenv dependency). An IDE run with
only `GATEWAY_TRUSTED_SECRET` set 502s every `explainSubmission`:
`RESULT_SERVICE_URI`/`COURSE_SERVICE_URI` unset makes Feign fall back to the
in-cluster defaults (`http://grading-result-service:8084`), which do not resolve
off-cluster → `FeignException` → 502. Tell: ~4-5s before the 502 (DNS timeout),
not an instant failure.

Set the whole block in the run config, or use the EnvFile plugin pointed at
`src-services/<service>/.env`: `JDBC_URL`/`DB_*`, `RESULT_SERVICE_URI`,
`COURSE_SERVICE_URI`, `GATEWAY_TRUSTED_SECRET`, `AI_*`. In-cluster these arrive
via the chart's `env`/`secretKeyRef`, so the gap only shows up locally.

Verified 2026-10-17: identical code + secret returned real Groq output on a CLI
run with `.env` sourced, and 502 on an IDE run missing the two URI vars.

## 24. Intentional contract change → rewrite the stale test, never delete the coverage (mandatory)

When a validation is deliberately relaxed (e.g. `gradingStrategy` no longer
required, defaults to `STUDENT_DOCKER_COMPOSE`), the failing test is the stale
artifact, not the production bug. Do not weaken or delete it silently, and do
not revert the product change to make CI green. Rewrite it to encode the new
contract:

- **Omitted field → default applied.** Stub the downstream client, execute with
  the field absent, assert success and capture the outbound DTO
  (`ArgumentCaptor`) to assert the default value actually reached the wire.
  Example: `CreateAssignmentToolTest.defaultsToStudentDockerComposeWhenStrategyMissing`.
- **Validation that still exists keeps its guard.** If a sibling rule survives
  (e.g. `LECTURER_DOCKER_COMPOSE` still needs `dockerComposeTemplate`), keep a
  test that asserts `INVALID_ARGUMENTS` + `verifyNoInteractions(client)` so the
  "reject before the outbound call" property stays covered.
- **Guard the LLM-facing schema too.** A tool whose `inputSchema` dropped a
  field from `required` needs a test parsing `getToolDefinition().inputSchema()`
  and asserting the field is absent from `required`; otherwise the model starts
  asking users for a value the server now defaults.
- Symptom to recognise: the old test now returns a *different* error code, not
  the same one. Missing downstream stubs make Mockito return `null`, which
  surfaces as `CREATE_ASSIGNMENT_ERROR`/`IllegalStateException` instead of
  `INVALID_ARGUMENTS` — that means execution walked past validation, i.e. the
  new behavior works.

## 25. Field becomes fixed → backfill legacy rows with a Flyway migration

When a previously selectable value becomes a server-side constant (e.g. every
assignment is now `STUDENT_DOCKER_COMPOSE`), changing the default is not enough:
rows written before the change keep the old value and downstream branches on it
(`DockerComposePatcher` still takes the lecturer-compose path).

- Add `V<n>__<date>__<purpose>.sql` under `src/main/resources/db/migration/`
  with an idempotent `UPDATE ... WHERE <column> = '<old value>'`.
- Leave adjacent columns that belong to the old mode untouched (e.g.
  `docker_compose_template`) — nulling them loses lecturer-authored data for no
  benefit.
- Keep the old enum constant and API validation while direct API callers may
  still send it; only the data is normalised.
- Verify current data before writing the migration:
  `GET /api/v1/assignments?size=100` and count `gradingStrategy` values. Dev was
  already 10/10 normalised, so the migration is a no-op there but protects
  stg/prod.

## 26. Java record DTOs — canonical constructor, not @Builder (ai-assistant-service plan module)

When creating new record DTOs in `ai-assistant-service` (or any service), use Java records
with canonical constructors. Do NOT use Lombok `@Builder` on records — the project's Lombok
version does not generate working `@Builder` methods on records (builder methods like
`.field(val)` are not found at compile time).

**Record DTO pattern** (used in `ai-assistant-service/dto/plan/`):

```java
public record PlanConfigResult(
        String assignmentTitle,
        String assignmentTopic,
        List<PlanStepConfig> plans,
        String configJson,
        List<String> warnings,
        List<String> errors,
        boolean valid
) {
    public record PlanStepConfig(
            String planName,
            String description,
            Integer sequenceOrder,
            Integer weight,
            List<StepConfig> steps
    ) {
        public record StepConfig(
                Integer stepOrder,
                String name,
                String stepType,
                String config,
                Integer stepOrderOverride
        ) {
        }
    }
}
```

**Construction:** Use the canonical constructor directly (`new X(a, b, c)`), not
`X.builder()`. The ">2 positional args → @Builder" rule (§12.6) applies to regular
classes, not records — records' canonical constructors are the idiomatic way to
construct them.

**Record accessor:** Use `fieldName()` (e.g. `intent.steps()`, `result.valid()`),
NOT `getFieldName()` (e.g. `intent.getSteps()`, `result.getValid()`).

**Regular classes (not records):** Continue using `@Builder` + `@Data` + Lombok
(e.g. `CreatePlanRequest`, `CreateStepRequest` in `ai-assistant-service/client/dto/`).

**Record + @Builder conflict:** If you add `@Builder` to a record, compilation fails
with `cannot find symbol method fieldName(java.lang.String)` on builder calls and
`cannot find symbol method fieldName()` on accessor calls. Remove `@Builder` and use
canonical constructors instead.




## 27. Aggregate scores: a weight is only comparable inside its own parent

`plan.weight` is **relative to its assignment** — 4 plans at weight 100 (total 400) is
as legal as 1 plan at weight 10. Summing those weights across assignments is a silent
scoring bug: with a 4×100 assignment at 7.25 and a 1×10 assignment at 10.00, the pooled
formula produced `(10·100×3 + 0·100 + 10·10)/410 = 7.32`, i.e. the second assignment was
worth 2.4% of the class score instead of 50%.

- **Two levels, always:** inside a parent, weight-weighted; across parents, a plain
  average (one parent, one vote) unless the parent itself carries a stored weight in the
  DB (`assignment.weight` does not exist — do not invent one implicitly).
- **Division precision:** divide at the inner level with `scale 6, HALF_UP`, round only
  once at the end (`scale 2`) — rounding each parent then averaging loses a hundredth
  (10/10/9 across three plans is a real case).
- **Missing child still counts:** an unsubmitted plan contributes `0 × weight` and keeps
  its weight in its own parent's denominator, but a parent with no plans at all is
  skipped instead of scoring 0.
- **Write the reason in the method javadoc** when the formula changes, with a
  `Review: <date>` line and the concrete before/after numbers; this number is a grade,
  not a metric.
- **Tests:** one case per level plus the cross-parent case that punishes the old formula
  (`7.25 + 10.00 → 8.63`, not 7.32), and update the docs that state the formula:
  `docs/design/usecase-flows.md` (EXERCISE chain), `docs/api/docs/result-service/*`,
  `docs/api/API-TEST-GUIDE.md`, and the FE hint string that describes it.

## 28. "Not done" is a zero, not a missing score (course total)

`ScoreService.buildScores` / `transcript` leave `total`, `letterGrade` and `gpa` null only
when a component is genuinely unknown. For the auto-graded `EXERCISE` component that means
**nothing published to grade** or **result-service unreachable** — never "the student has
not submitted":

- an unlinked roster row (`class_students.student_user_id` null) can never submit → `0`;
- result-service already reports `0.00` for "no attempt", and a `null` average (failed
  stepless run) is normalised to `0` in `computeExercise` (single) and in `transcript`
  (batch). **`Map.getOrDefault(id, ZERO)` is NOT that normalisation**: a student whose only
  attempt is a stepless `FAILED` FULL run is *present* in the batch map with a null value,
  and `getOrDefault` hands the null straight back — read the value first and fall back
  explicitly (`scored != null ? scored : ZERO`), otherwise the transcript stays blank while
  the single-student read shows a total (fixed 2026-11-22);
- a failed batch or an empty published-assignment list returns `usable=false` → component
  stays null, so an outage does not silently grade the whole class 0 and an unpublished
  assignment does not fail everyone.

Consequence: a 0 sub-score still forces `F` (`evaluateGrade`), so entering only the manual
components and leaving the exercise at 0 now yields a real total and an F instead of a blank
cell. Keep the FE in step: `TranscriptTab` renders a null `EXERCISE` as 0 with an
"chưa chấm" tooltip, manual components keep the empty state. Document the rule in
`docs/api/docs/course-service/score-controller.md` and `docs/design/usecase-flows.md`
(UC-01 step 5/6 + the EXERCISE chain), and cover both directions with tests: unlinked row →
total computed, result-service throwing → total null.

## 29. Untracked source files break CI — check `git status` in `src-services` before pushing (mandatory)

`src-services/` is its own repo (`web-grading-system-backend-services`), separate from the
deploy repo. `git status` in the deploy repo says nothing about it. A new DTO or Flyway
migration left untracked there compiles locally (the ignore rule is irrelevant — the file
simply exists) and then fails CI on the pushed branch:

```
[ERROR] SubmissionController.java:[11,69] cannot find symbol
  symbol: class SubmitterIdentity
```

Before any `git push` touching `src-services`, run:

```bash
cd src-services && git status --short   # must show no ?? for src/main or src/test
```

Then verify the build from a clean tree, because an incremental `compile` may report
"Nothing to compile - all classes are up to date" and hide the failure:

```bash
cd src-services/submission-service && ./mvnw -B -o -DskipTests clean compile
```

Symptom pattern: the referencing class is committed and pushed, the referenced class is
not — so the error only ever appears in CI, never in the author's IDE.

Related durable conventions from the same fix:
- submission-service captures the submitter beyond the id: `X-User-Email`,
  `X-User-FirstName`, `X-User-LastName` (gateway-stamped from the JWT) are folded into
  `SubmitterIdentity` at presigned-url time and stored in `student_email`/`student_name`
  (`V2__2026-12-07__submission_identity.sql`). Blank header parts become `null`, never `""`,
  because course-service matches roster rows by email.
- A column the entity maps under `ddl-auto: validate` needs its migration committed in the
  same commit as the mapping; otherwise the app starts locally (stale DB) and dies on a
  fresh database.

## 30. A write API called by a retrying client must be idempotent on its natural key (mandatory)

`POST /api/v1/internal/results` is called by executor-service, which retries up to
three times on any exception and re-runs a job after a reset. A handler that always
`save(new Entity())` therefore mints one row per call, and the row count stops
meaning anything:

- one submission graded six times left six `results` rows for the same plan, each
  with its own step evidence (own container port, own faker data);
- the result page totals the rows of a submission as if each row were a different
  plan, so six `9.00` rows rendered `54.00/60.00` and six identical plan cards.

Rules that follow:

1. Pick the natural key of the write (`submission_id + scope + plan_id` here) and
   make the handler an upsert: update the existing row in place, keep its `id`,
   replace its child rows (here `step_results`, otherwise the detail table shows
   both attempts).
2. Enforce the key in the schema, not just in the handler. `plan_id` is nullable,
   so a plain unique index does not constrain FULL rows (every NULL is distinct):
   use an expression index over `COALESCE(plan_id, '000…'::uuid)` with
   `WHERE deleted_at IS NULL`.
3. Ship a cleanup migration with the fix, and promote a surviving row back to
   `is_latest` only when no other live row holds that slot (`idx_results_latest`
   is unique over it).
4. Never let a read depend on the writer being correct: if a screen sums rows, it
   must first collapse them by the same natural key (FE `collapseAttempts`).
5. Read paths over such a table need an explicit `ORDER BY` — the by-submission
   read used none and handed a stale attempt to the FE.

## 28. PG internal type aliases in `sameType` + dedupe joined failure verdicts

Two defects surfaced together as one UI symptom (2026-12-11): a step failed with
`COLUMN_EXISTS: expected int4, got integer; COLUMN_EXISTS: expected int4, got integer`.

### 28.1 Normalize BOTH naming families in `sameType`

Lecturers write the type PG's `\d` and `pg_type` show (`int4`, `int8`, `int2`, `float4`);
`information_schema` reports the long forms (`integer`, `bigint`, `smallint`, `real`).
A `sameType` that only maps long→short failed every integer column — a false negative on
a perfectly matching schema. When adding a type-comparison normalizer, seed the alias
table from **both** sources: information_schema display names AND the catalog's internal
aliases. Test each alias explicitly (`sameType("int4", "integer")`).

### 28.2 Dedupe byte-identical verdicts when joining the error line

`joinFailedVerdicts` joins one **line per failed assertion** — with `\n`, not `"; "`:
the FE renders `errorMessage` with `pre-wrap`, so newline-joined verdicts read as
separate sentences instead of one merged blob (2026-12-11, "nó cứ gộp hết vào"). Collapse
each verdict's internal whitespace (`replaceAll("\\s+", " ")`) so a verdict carrying a
body with newlines stays one line. Two distinct checks can also fail with a byte-identical
verdict (two integer columns, same wrong type) — collect into a `LinkedHashSet` (first
occurrence wins) before the ≤5-then-`…(N more)` truncation. Do not dedupe the assertion
*details* table — each check stays a row; only the human summary line collapses.

### 28.3 Dedupe at the verdict source when a step exposes two inputs for one check

When a step config exposes two ways to declare the same check (`expected_status` field AND
a `status` row in `assertions[]`), authored data can carry both — the executor then emits
the same verdict twice and the result UI looks like a retry glitch (repeated rows in the
details table, repeated text in the joined error line). Fix at the engine, not the data:
after evaluating, drop later verdicts identical on (kind, expected, actual, passed,
message); verdicts that differ on ANY field stay, so genuinely distinct checks survive.
Do not try to "fix" it only in the editor — existing rows keep both fields forever.
(2026-12-11, CRUD assignment: every HTTP step failed twice.)

## 31. Duplicate-title validation: scope = the resource's own container (2026-12-12)

Uniqueness checks must validate against the scope the user actually perceives, not the
owner. Assignment titles first rejected duplicates per LECTURER across ALL classes —
one title reused in a different class was blocked ("Assignment 'Lab 01' already exists")
and confused demo users. Rule now: GRADED assignments → `existsByClassIdAndTitleIgnoreCase
AndPurpose(classId, title, GRADED)` (per class); PRACTICE (classId null) → per owner
library. Apply the same principle to classes (per owner+semester), plans (per
assignment), steps (per plan): find the entity's natural parent and scope the check
there. Error messages should name the scope ("already exists in this class").

## 32. Student result sanitization: hide the ANSWER KEY, not one field (2026-12-12)

`ResultController.stripSensitiveStepDetails` went through four policies in one day —
strip-all → keep-expectations → status-only `expectedValue` → dedicated
`expected_status` column — each revert driven by new information, landing on the
user's product line: the grader's expected values are LECTURER-ONLY, because a
student who sees them tailors output to match instead of implementing correctly.
Hiding only `assertionDetails` was NOT enough; a re-audit against the live DB showed
the same answer key in two other fields:
- `expectedValue` is the raw `test_steps.expected_result` JSON — the answer key
  itself. `StudentStepResponse` (plans outline) already omits that field for the
  same reason; the result row must too.
- `errorMessage` is not free text: `GradingOrchestrator#joinFailedVerdicts` builds
  `"<kind>: expected <expected>, got <actual>"` per failed check, so it quotes the
  answers in prose (`"field_equals: expected Nam Cao, got"`). 426/5462 live
  `step_results` rows carried this. Drop the whole message when
  `mentionsExpectedValue()` matches `\bexpected\b` (case-insensitive); a partial
  line still tells the student what to change. Technical failures ("request timed
  out", "DB step SQL error: ...") carry no expectation and stay visible.
- Still stripped: `assertionDetails`, `extractedVars`, `dbQueryLogs`, `stackTrace`,
  row-level `summaryLog` (it embeds the same failed-verdict text).
- Kept for students: `actualValue` (their own output), `requestUrl`/`requestBody`,
  `passed`/`skipped`/`score`/`weight`, `responseStatus`, `durationMs`. Expected
  status additionally visible via the plans outline (`sanitizeConfig` keeps
  `expected_status`, drops `connection`/`extract`/`expected`/`assertions`).
Lessons: (1) trace each field to its origin before judging it safe — one answer can
live in three fields; (2) a message built from verdicts leaks like the verdict
array, so sanitize the message too; (3) audit against real rows (`psql` on the
deployed DB) instead of only reading code — `expected_value` was 0/5462 but
`error_message` was the actual leak; (4) do not build schema/infrastructure
(columns + migrations) for a display slice the user may reverse — confirm the
product line first; (5) when a policy flips, revert to the confirmed state in git
rather than stacking another layer on top.
