# ResultService — lưu kết quả chấm & công thức điểm bài tập (result-service)

Đây là **nguồn duy nhất** của công thức điểm `EXERCISE` mà course-service đọc về.
Tài liệu bổ sung cho `result-controller.md` và `result-internal-controller.md`.

- Lớp: `result-service/service/ResultService.java`
- Bảng DB: `results`, `step_results` (đều soft-delete)
- Client: `CourseServicePlansClient` (Feign, đọc trọng số plan), `Tracer` (span)
- Controller dùng service này: `ResultController`, `ResultInternalController`

---

## 1. Mô hình dữ liệu

```
results (1 dòng = 1 lần chấm của 1 phạm vi)
  id, submission_id, assignment_id, student_id
  plan_id          null  = chấm cả bài (scope FULL)
                   có id = chấm 1 plan (scope PLAN)
  scope            FULL | PLAN        (suy ra từ plan_id, không nhận từ client)
  plan_weight      trọng số plan tại thời điểm chấm (dự phòng khi course-service chết)
  score, max_score (mặc định 10.00)
  status           PENDING | RUNNING | DONE | FAILED
  summary_log
  is_latest        chỉ 1 dòng latest cho mỗi (student, assignment, scope/plan)
  started_at, completed_at

step_results (1 dòng = 1 bước trong lần chấm đó)
  id, result_id, plan_id, step_id, step_order, step_name, step_type
  passed, skipped, weight, score
  actual_value, expected_value, error_message, duration_ms
  assertion_details, extracted_vars, request_url, request_body, response_status
  db_query_count, db_query_logs, stack_trace, peak_memory_mb
```

`step_results` là **bằng chứng** của điểm: từ đó result-service dựng lại điểm từng plan.

---

## 2. Bảng tổng hợp hàm

| Hàm | Input | Output | Dùng bởi |
|---|---|---|---|
| `weightedScoreByPlan(assignmentIds, studentId)` | `List<UUID>`, UUID | `BigDecimal` (0–10) hoặc `null` | course-service `computeExercise` |
| `weightedScoreByPlanBatch(assignmentIds, studentIds)` | 2 `List<UUID>` | `Map<UUID, BigDecimal>` | course-service `transcript` |
| `getByAssignment(assignmentId, studentUserId, includeSteps)` | UUID, UUID (nullable), boolean | `List<AssignmentResultGroupResponse>` | course-service `results()` |
| `getBySubmissionId(submissionId)` | UUID | `List<ResultResponse>` | FE poll kết quả 1 bài nộp |
| `createResult(CreateResultRequest)` | DTO | UUID (id mới) | executor-service (internal) |

Private: `maxPerPlanAverage`, `perPlanBests`, `higher`, `gradedRows`, `normalized`, `planSubtotals`,
`stepsByResultIds`, `coursePlanWeights`, `toResponse`, `toStepResponse`; record `PlanKey`, `PlanBest`,
`PlanBests`, `CachedPlans`.

---

## 3. Công thức điểm (phần quan trọng nhất)

### 3.1 Hai tầng

```
TẦNG 1 — trong một bài tập:
    score_assignment = Σ(score_plan × weight_plan) / Σ(weight_plan)
    (plan chưa nộp = 0 điểm nhưng VẪN cộng weight vào mẫu số)

TẦNG 2 — giữa các bài tập:
    exercise = Σ(score_assignment) / số_bài_đã_tính
    (mỗi bài một phiếu, không phụ thuộc số plan/weight của bài đó)
```

Điểm của một plan lấy từ **lần chấm tốt nhất** (max), không phải lần mới nhất.
Nhờ vậy sinh viên nộp lại một file lỗi không làm mất điểm cao trước đó.

### 3.2 Ví dụ số

Tầng 1 — bài có 4 plan, weight `100/100/100/10`, điểm tốt nhất `10/10/9/(chưa nộp)`:

```
(10×100 + 10×100 + 9×100 + 0×10) / 310 = 2900/310 = 9.354839
```

Tầng 2 — bài A = `7.25`, bài B = `10.00`:

```
(7.25 + 10.00) / 2 = 8.625 → 8.63
```

Nếu cộng trực tiếp mọi plan của mọi bài (cách cũ) thì bài 4 plan weight 100 sẽ nặng gấp 40 lần bài
1 plan weight 10 — vì vậy mới phải tách hai tầng.

### 3.3 Quy tắc làm tròn

| Bước | Scale | Ghi chú |
|---|---|---|
| `normalized(score, maxScore)` | 4 | quy đổi điểm plan về thang 10 |
| `planSubtotals` (từ step) | 4 | `10 × passedWeight / ranWeight` |
| tầng 1 (trong bài) | 6 | **chưa** làm tròn hiển thị |
| tầng 2 (kết quả cuối) | 2, `HALF_UP` | làm tròn **một lần** ở đây |

Ví dụ vì sao không làm tròn sớm: 3 plan `10/10/9` → `9.666667`; nếu làm tròn thành `9.67` rồi mới
trung bình với bài `10.00` sẽ ra `9.84`, trong khi đúng phải là `9.83`.

### 3.4 Plan "chưa nộp" và plan "không chấm được"

| Tình huống | Điểm plan | Vào mẫu số? |
|---|---|---|
| Có result `PLAN` với `score/maxScore` hợp lệ | theo điểm chuẩn hoá | có |
| Không có result nào cho plan đó | `0` | **có** (weight vẫn cộng) |
| Chỉ có 1 lần `FAILED` scope `FULL` (executor không post step) | — | **không** (không có gì để quy cho plan) |
| Plan có step nhưng tổng weight = 0 | bị bỏ qua | không |

Vì vậy: sinh viên chưa nộp bài nào = `0.00`; còn sinh viên chỉ có một lần chấm `FAILED` không step =
`null` (chưa xác định).

### 3.5 Cách tính điểm 1 plan từ `step_results` (`planSubtotals`)

```
ran(plan)    = Σ weight của mọi step có planId        // step SKIPPED vẫn tính vào ran
passed(plan) = Σ weight của step có passed=true và skipped=false
score(plan)  = 10 × passed / ran                      // scale 4; ran = 0 → bỏ qua
```

Khác với `ScoreCalculator` của executor (bỏ step skipped khỏi cả tử và mẫu): ở đây **step bị skip vẫn
kéo điểm plan xuống** vì nó đã được "chạy" nhưng không đạt.

---

## 4. Chi tiết từng hàm

### 4.1 `weightedScoreByPlan(List<UUID> assignmentIds, UUID studentId)`

```
rows = results.findByAssignmentIdInAndStudentId(assignmentIds, studentId)
rows rỗng                        → BigDecimal.ZERO           (chưa nộp gì = 0.00)
stepsByResult = stepsByResultIds(rows)                        (1 query cho mọi result)
perPlan       = perPlanBests(rows, stepsByResult)
planWeights   = coursePlanWeights(assignmentIds)              (Feign + cache 5')
return maxPerPlanAverage(perPlan, planWeights, assignmentIds) // có thể null
```

### 4.2 `weightedScoreByPlanBatch(List<UUID> assignmentIds, List<UUID> studentIds)`

- Input rỗng (một trong hai) → `Map.of()`.
- 1 query `findByAssignmentIdInAndStudentIdIn` cho tất cả sinh viên.
- Gom `rows` theo `studentId`; sinh viên **không có dòng nào** → `0.00`.
- Mỗi sinh viên còn lại: `perPlanBests` + `maxPerPlanAverage` (dùng chung `planWeights` đã cache).

Output: `LinkedHashMap<studentId, điểm>` — **có thể chứa value `null`** cho sinh viên chỉ có lần chấm
`FAILED` không step (xem §7).

### 4.3 `maxPerPlanAverage(perPlan, allPlanWeights, assignmentIds)` — hàm lõi

```
if perPlan.best rỗng                       → null            (không có attempt nào chấm được)

plansByAssignment = {}
for assignmentId in assignmentIds:
    nếu allPlanWeights có assignment đó → đưa toàn bộ plan + weight thật vào
for key in perPlan.best:
    putIfAbsent(key.planId, carried weight hoặc 1)             (chỉ khi course-service không trả)

for (assignment, plans) in plansByAssignment:
    weightedSum = Σ(score_plan × weight_plan)                  (thiếu → score = 0)
    weightTotal = Σ(weight_plan)
    nếu weightTotal == 0 → bỏ qua bài này
    assignmentSum += weightedSum / weightTotal   (scale 6)
    scoredAssignments++

nếu scoredAssignments == 0 → null
return assignmentSum / scoredAssignments         (scale 2, HALF_UP)
```

Ghi chú: `putIfAbsent` nghĩa là **weight thật từ course-service luôn thắng** weight lưu trên row.

### 4.4 `perPlanBests(rows, stepsByResult)`

| Loại row | Cách lấy điểm plan |
|---|---|
| `scope = PLAN` và `planId != null` | `normalized(score, maxScore)`; bỏ qua nếu null |
| `scope = FULL` (hoặc dữ liệu cũ) | `planSubtotals(steps của row)` → mỗi plan một điểm |

Mỗi `(assignmentId, planId)` giữ **điểm cao nhất**; hoà thì **lần sớm hơn thắng**.
`carried` lưu weight đọc từ row (`planWeight`, mặc định `1`) để dùng khi course-service không trả.

### 4.5 `gradedRows(attempts, stepsByResult)` — chọn dòng để hiển thị

1. Lấy tập `resultId` của các best row trong `perPlanBests`.
2. Trả các row trong tập đó (**đúng bằng chứng của điểm**).
3. Nếu tập rỗng (ví dụ chỉ có `FAILED` FULL) → trả các row `latest = true` để màn chi tiết không trống.

Nhờ vậy màn chi tiết không bao giờ hiện "điểm 10 nhưng dòng bên dưới là 5" (lỗi đã sửa 2026-10-17).

### 4.6 `normalized(score, maxScore)`

```
null nếu score null / maxScore null / maxScore == 0
ngược lại: score × 10 / maxScore, scale 4 HALF_UP
```

Không bao giờ ném exception (dữ liệu rác chỉ cho ra `null`).

### 4.7 `stepsByResultIds(rows)`

1 query `findByResultIdIn(ids)` rồi `groupingBy(StepResult::getResultId)` — tránh N+1.

### 4.8 `coursePlanWeights(Set<UUID> assignmentIds)`

| Bước | Chi tiết |
|---|---|
| cache | `ConcurrentHashMap<assignmentId, CachedPlans>`; TTL **5 phút** |
| cache hit | dùng luôn, không gọi Feign |
| cache miss | `plansClient.plans(assignmentId)` → `Map<planId, weight>` (weight null → 1) |
| lỗi Feign | log warn, **không cache**, trả về không có assignment đó → `maxPerPlanAverage` dùng carried weight |

Lỗi không được cache để hệ thống tự phục hồi ngay khi course-service sống lại.

### 4.9 `getByAssignment(UUID assignmentId, UUID studentUserId, boolean includeSteps)`

`@Transactional(readOnly = true)`.

```
rows = results.findByAssignmentId(assignmentId)
nếu studentUserId != null: lọc rows theo studentId
rows rỗng → List.of()
stepsByResult  = stepsByResultIds(rows)
planWeights    = coursePlanWeights({assignmentId})
gom theo studentId
mỗi sinh viên:
    perPlan       = perPlanBests(attempts, stepsByResult)
    exerciseScore = maxPerPlanAverage(perPlan, planWeights, {assignmentId})
    results       = gradedRows(attempts, stepsByResult) → toResponse(row,
                        includeSteps ? steps của row : null)
```

Output: `List<AssignmentResultGroupResponse>` — mỗi phần tử `{studentUserId, exerciseScore, results[]}`.
`steps` = `null` khi `includeSteps = false` (khác với "không có step").

### 4.10 `getBySubmissionId(UUID submissionId)`

`findBySubmissionId` → mỗi row map `toResponse(result, steps của row)` — **luôn kèm steps**.
Đây là endpoint FE poll sau khi nộp bài: rỗng = chưa chấm xong.

### 4.11 `createResult(CreateResultRequest)` — executor gọi

#### Validate

| Điều kiện | Lỗi (400) |
|---|---|
| thiếu `submissionId` / `assignmentId` / `studentId` / `score` | `submissionId, assignmentId, studentId and score are required` |
| `status` không thuộc `ResultStatus` | `Unknown result status: {status}` |
| `stepResults[].stepType` không thuộc `StepType` | `Unknown step type: {type}` |

`status` null → `DONE`. `scope` **suy ra**: `planId == null ? FULL : PLAN` (client không gửi scope).

#### Hạ `latest` của lần chấm trước

| Scope mới | Dòng bị hạ |
|---|---|
| `FULL` | **mọi** row `latest = true` của `(studentId, assignmentId)` — vì 1 dòng FULL đã gộp cả bài, giữ thêm row PLAN sẽ bị tính hai lần |
| `PLAN` | chỉ row `latest = true` của đúng `(studentId, assignmentId, planId)` |

Sau khi set `latest = false`, gọi **`saveAllAndFlush`** trước khi insert. Lý do: Hibernate flush INSERT
trước UPDATE trong cùng transaction, nên nếu không flush sớm, row mới `latest = true` sẽ đụng unique
index `idx_results_latest` khi row cũ vẫn còn `true` → 409, và executor âm thầm mất báo cáo
(Review 2026-10-12, phát hiện bằng Postman).

#### Insert

| Trường `Result` | Giá trị |
|---|---|
| `submissionId`, `assignmentId`, `studentId`, `planId` | từ request |
| `scope` | suy ra như trên |
| `planWeight` | request |
| `score` | request |
| `maxScore` | request, null → `10.00` |
| `status` | request hoặc `DONE` |
| `summaryLog` | request |
| `latest` | `true` |
| `completedAt` | `now` |

#### Insert `step_results`

Với từng `StepResultItem`: `stepType` null → `HTTP_REQUEST`; `passed`/`skipped` null → `false`;
`weight` null → `1`; `score` null → `0`; các trường bằng chứng (assertion, request/response, DB log,
stack trace, memory) copy nguyên văn — **executor đã redact trước khi gửi**.

Trả về `id` của `Result` vừa tạo.

### 4.12 Hành vi ở tầng controller bọc quanh service (quan trọng khi làm báo cáo)

`ResultController` không chỉ gọi service — nó còn kiểm soát **ai được xem gì**:

| Endpoint | Kiểm tra | Hành vi |
|---|---|---|
| `GET /api/v1/results/{submissionId}` | thiếu `X-User-Id` | 403 `Caller identity required` |
| | là `ROLE_LECTURER` (so khớp **chính xác**, không phải contains) | được xem mọi submission (deep-link từ màn chấm) |
| | là sinh viên, không sở hữu submission | 403 `Not owner of submission` |
| | là sinh viên, sở hữu | trả kết quả **đã lọc** (xem bảng dưới) |
| `GET /api/v1/results/student/assignment/{assignmentId}` | thiếu `X-User-Id` | 403 |
| | không có kết quả | trả group rỗng với `exerciseScore = 0`, `results = []` |
| | có kết quả | group của chính caller, đã lọc |

Bộ lọc cho sinh viên (`stripSensitiveStepDetails`) — Review: 2026-12-12, quyết định
cuối của người dùng: bảng **"Chi tiết kiểm tra" là dành riêng cho giảng viên** — nếu SV
thấy kỳ vọng từng check (json_path, contains, body_equals...) thì sẽ chủ động sửa output
cho khớp thay vì làm đúng. SV chỉ thấy mức kết quả:

| Giữ | Bỏ |
|---|---|
| `id`, `stepId`, `stepOrder`, `stepName`, `stepType`, `planId` | `assertionDetails` (bảng Kiểm tra/Kỳ vọng/Thực tế — chỉ GV) |
| `requestUrl`, `requestBody` | `expectedValue` (JSON `expected_result` — đáp án) |
| `actualValue` (output của SV) | `errorMessage` **nếu** chứa đáp án (`mentionsExpectedValue` — dạng `"status: expected 201, got 400"`); lỗi kỹ thuật như `"request timed out"` vẫn giữ |
| | `extractedVars` (cách bắt token/biến) |
| | `dbQueryLogs`, `stackTrace` (debug nội bộ) |
| `score`, `passed`, `skipped`, `weight`, `durationMs`, `responseStatus` | |
| ở mức result: `id`, `submissionId`, `assignmentId`, `studentId`, `planId`, `planWeight`, `scope`, `score`, `maxScore`, `status`, `latest`, `startedAt`, `completedAt` | `summaryLog` (có thể chứa chi tiết nội bộ) |

Lý do ẩn cả `expectedValue`/`errorMessage` (Review: 2026-12-12, rà lại trên DB thật):
bảng check đã ẩn nhưng `expectedValue` và phần chữ của `errorMessage` chính là cùng
đáp án đó ở dạng khác (`"field_equals: expected Nam Cao, got"`), nên chỉ ẩn bảng là
chưa đủ.

Kỳ vọng từng bước còn có sẵn ở kênh khác: `GET /api/v1/student/assignments/{id}/plans`
(`sanitizeConfig` đã bỏ `connection`/`extract`/`expected`/`assertions` nhưng giữ
`expected_status` — Review 2026-11-06), nên SV luôn biết "mong đợi 200" từ dàn ý bài.

Giảng viên nhận payload đầy đủ (không lọc).

---

## 5. Map DTO ↔ entity

### 5.1 `CreateResultRequest` → `Result`

| Request | Entity | Quy tắc |
|---|---|---|
| `submissionId` | `submissionId` | bắt buộc |
| `assignmentId` | `assignmentId` | bắt buộc |
| `studentId` | `studentId` | bắt buộc |
| `planId` | `planId` | |
| — | `scope` | `planId == null ? FULL : PLAN` |
| `planWeight` | `planWeight` | |
| `score` | `score` | bắt buộc |
| `maxScore` | `maxScore` | null → `10.00` |
| `status` | `status` | null → `DONE` |
| `summaryLog` | `summaryLog` | |
| — | `latest` | `true` |
| — | `completedAt` | `now()` |

### 5.2 `CreateResultRequest.StepResultItem` → `StepResult`

| Item | Entity | Quy tắc |
|---|---|---|
| `planId`, `stepId`, `stepOrder`, `stepName` | cùng tên | |
| `stepType` | `stepType` | null → `HTTP_REQUEST` |
| `passed`, `skipped` | `passed`, `skipped` | null → `false` |
| `weight` | `weight` | null → `1` |
| `score` | `score` | null → `0` |
| `actualValue`, `expectedValue`, `errorMessage`, `durationMs` | cùng tên | |
| `assertionDetails`, `extractedVars`, `requestUrl`, `requestBody`, `responseStatus`, `dbQueryCount`, `dbQueryLogs`, `stackTrace`, `peakMemoryMb` | cùng tên | bằng chứng đã redact |
| — | `resultId` | id của `Result` vừa insert |

### 5.3 `Result` → `ResultResponse` (map thủ công, `toResponse`)

| Entity | DTO | Ghi chú |
|---|---|---|
| `id`, `submissionId`, `assignmentId`, `studentId`, `planId`, `planWeight` | cùng tên | |
| `scope` (enum) | `scope` (String) | `.name()`; null giữ null |
| `score`, `maxScore` | cùng tên | |
| `status` (enum) | `status` (String) | `.name()` |
| `summaryLog`, `latest`, `startedAt`, `completedAt` | cùng tên | |
| (steps) | `steps` | `null` = "không yêu cầu", `[]` = "không có step" |

### 5.4 `StepResult` → `StepResultResponse` (`toStepResponse`)

| Entity | DTO |
|---|---|
| `id`, `planId`, `stepId`, `stepOrder`, `stepName` | cùng tên |
| `stepType` (enum) | `stepType` (String) |
| `passed`, `skipped`, `weight`, `score` | cùng tên |
| `actualValue`, `expectedValue`, `errorMessage`, `durationMs` | cùng tên |
| `assertionDetails`, `extractedVars`, `requestUrl`, `requestBody`, `responseStatus`, `dbQueryCount`, `dbQueryLogs`, `stackTrace`, `peakMemoryMb` | cùng tên |

### 5.5 Nhóm cho màn giảng viên (`AssignmentResultGroupResponse`)

| Trường | Nguồn |
|---|---|
| `studentUserId` | key của nhóm `studentId` |
| `exerciseScore` | `maxPerPlanAverage(...)` — cùng công thức với `weightedScoreByPlan` |
| `results` | `gradedRows(...)` map qua `toResponse` |

## 6. Bảng lỗi

| HTTP | Hàm | Thông điệp |
|---|---|---|
| 400 | `createResult` | `submissionId, assignmentId, studentId and score are required` |
| 400 | `createResult` | `Unknown result status: {status}` |
| 400 | `createResult` | `Unknown step type: {type}` |
| 400 | bean validation | `Validation failed` + `errors[]` |
| 409 | `createResult` | `Resource already exists or violates a constraint` (đụng unique index `latest`) |
| 403 | `getBySubmissionId` | sinh viên đọc bài nộp của người khác (kiểm tra ở controller) |
| 404 | `ResultController` | không có kết quả / không thuộc quyền |

---

## 7. Ma trận "null hay 0" (góc nhìn result-service)

| Input | `weightedScoreByPlan` | `weightedScoreByPlanBatch` |
|---|---|---|
| Không có row nào | `0` (BigDecimal.ZERO) | `0` cho sinh viên đó |
| Có row nhưng mọi plan không chấm được (FAILED FULL, không step) | `null` | `null` trong map |
| Có plan chấm được, plan khác chưa nộp | trung bình có plan chưa nộp = 0 | giống |
| `assignmentIds` rỗng | `0` (rows rỗng) | `Map.of()` |
| course-service chết | vẫn tính, dùng `planWeight` lưu trên row | giống |

Điểm khác biệt cuối bảng là lý do course-service phải xử lý `null` riêng cho từng đường đọc
(`computeExercise` map null → 0; batch thì không) — xem `score-service.md` §8.

---

## 8. Luồng dữ liệu

```
executor-service (sau mỗi plan / cả bài)
  POST /api/v1/internal/results
    { submissionId, assignmentId, studentId, planId?, planWeight?, score, maxScore?,
      status?, summaryLog?, stepResults:[{planId, stepId, stepOrder, stepName, stepType,
      passed, skipped, weight, score, actualValue, expectedValue, …}] }
      → ResultInternalController.create
      → ResultService.createResult
          ├── validate bắt buộc
          ├── scope = planId == null ? FULL : PLAN
          ├── hạ latest của scope tương ứng + saveAllAndFlush
          ├── insert results (latest=true)
          └── insert step_results (bằng chứng)
      ← 201 { id }

course-service (khi tính điểm EXERCISE)
  POST /api/v1/internal/results/weighted        { assignmentIds, studentId }
      → weightedScoreByPlan
      ← { "average": 7.25 }                    (hoặc null)

  POST /api/v1/internal/results/weighted-batch  { assignmentIds, studentIds }
      → weightedScoreByPlanBatch
      ← { "<studentUuid>": 7.25, ... }

course-service (màn chấm của giảng viên)
  GET /api/v1/internal/results/assignment/{assignmentId}?studentUserId=&includeSteps=
      → getByAssignment
      ← [{ studentUserId, exerciseScore, results:[{…, steps?:[…]}] }]

FE (poll sau khi nộp)
  GET /api/v1/results/{submissionId}
      → getBySubmissionId
      ← [{ id, planId, scope, score, maxScore, status, summaryLog, latest, steps:[…] }]
```

## 9. Walkthrough câu lệnh theo source

### 9.1 Wiring và `weightedScoreByPlan`

| Source statement | Ý nghĩa thực thi |
|---|---|
| Constructor 4 tham số có `@Autowired` | Spring inject repository, client, tracer và gán từng field; `tracer` có thể được inject khi tracing bật. |
| Constructor 3 tham số | Ủy quyền constructor đầy đủ với `tracer=null`, phục vụ nơi khởi tạo/test không có tracing. |
| `ConcurrentHashMap<UUID,CachedPlans>` và TTL 5 phút | Cache trọng số theo assignment, có thể truy cập an toàn đồng thời; bản thân cache không tự expire mà hàm đọc kiểm tra TTL. |
| `findByAssignmentIdInAndStudentId(assignmentIds, studentId)` | Nạp result rows của sinh viên trong các assignment được yêu cầu. |
| `if (rows.isEmpty()) return BigDecimal.ZERO` | Không có attempt nào được biểu diễn thành 0, khác với có attempt nhưng không chấm được. |
| `stepsByResultIds(rows)` | Nạp step evidence theo lô, tránh query step cho từng result trong luồng này. |
| `perPlanBests(rows, stepsByResult)` | Quy đổi từng result thành best score mỗi plan. |
| `coursePlanWeights(new HashSet<>(assignmentIds))` | Loại assignment trùng trước khi gọi/cache plan weights. |
| `maxPerPlanAverage(...)` | Tính công thức hai tầng; có thể trả null nếu không có attempt scorable. |

### 9.2 `weightedScoreByPlanBatch`

| Câu lệnh | Ý nghĩa/nhánh |
|---|---|
| Kiểm tra null/rỗng của hai list | Nếu thiếu assignment hoặc student thì trả `Map.of()` immutable và không chạm repository. |
| `findByAssignmentIdInAndStudentIdIn(...)` | Lấy rows cho tất cả assignments/students trong một lần truy vấn. |
| `stepsByResultIds(rows)` và `coursePlanWeights(...)` | Tính trước hai dữ liệu dùng chung cho từng sinh viên. |
| `new LinkedHashMap<>()` cho `byStudent` | Giữ thứ tự row khi gom dữ liệu; `computeIfAbsent(...).add(row)` tạo bucket cho student đầu tiên rồi thêm mọi row. |
| `new LinkedHashMap<>()` cho `out` | Kết quả giữ thứ tự của `studentIds` khi được put. |
| `new HashSet<>(assignmentIds)` | Tạo tập dùng chung cho `maxPerPlanAverage`. |
| `for (UUID sid : studentIds)` | Duyệt input students, bao gồm người không có result row. |
| `byStudent.getOrDefault(sid, List.of())` | Sinh viên không có bucket được xem là không có attempts. |
| `attempts.isEmpty()` → `out.put(sid, ZERO); continue` | Ghi 0 cho chưa nộp và bỏ phần tính best của student đó. |
| Hai dòng `perPlanBests` + `out.put(...maxPerPlanAverage...)` | Với student có rows, tính riêng best rồi lưu score; null được phép làm value trong `LinkedHashMap`. |
| `return out` | Trả map mutable nội bộ đã hoàn tất; method không bọc bằng immutable map. |

### 9.3 `maxPerPlanAverage`

| Câu lệnh/khối | Ý nghĩa |
|---|---|
| `perPlan.best()` và `perPlan.carried()` | Tách score/result tốt nhất khỏi weight fallback đọc từ result rows. |
| `if (best.isEmpty()) return null` | Không có plan nào chấm được thì không thể tạo điểm; course weights một mình không biến attempt failed thành 0. |
| Tạo `LinkedHashMap plansByAssignment` | Giữ nhóm assignment rồi mới tính weighted average nội bộ. |
| Vòng `assignmentIds` | Lấy weights từ course-service cache/response; chỉ chép assignment khi weights tồn tại và không rỗng. |
| `new LinkedHashMap<>(weights)` | Sao chép để có thể bổ sung plan lấy từ result mà không sửa map cache. |
| Vòng `best.keySet()` | Bổ sung plan có result nhưng course-service không trả plan. |
| `computeIfAbsent(...).putIfAbsent(planId, carried.getOrDefault(key, 1))` | Tạo nhóm assignment nếu thiếu; course weight có sẵn không bị ghi đè, nếu thiếu thì dùng carried weight hoặc 1. |
| `plansByAssignment.isEmpty()` | Trả null nếu sau hai nguồn không có plan nào để tính. |
| Khởi tạo `assignmentSum=ZERO`, `scoredAssignments=0` | Chuẩn bị tổng điểm assignment và mẫu số tầng 2. |
| Vòng entry assignment | Mỗi assignment có weightedSum/weightTotal riêng; weight không so chéo giữa assignments. |
| Vòng plan: `weight`, `BigDecimal.valueOf(weight)` | Chuyển trọng số nguyên sang decimal. |
| `best.containsKey(PlanKey) ? best...score() : ZERO` | Plan không có result được tính điểm 0 nhưng vẫn được cộng weight vào mẫu số. |
| Cập nhật `weightedSum` và `weightTotal` | Cộng score×weight và mọi weight của plan. |
| `weightTotal.signum() == 0` → `continue` | Không tính assignment có tổng weight 0, không tăng số assignment tầng 2. |
| `weightedSum.divide(weightTotal, 6, HALF_UP)` | Tính điểm nội bộ assignment với scale 6 để không làm tròn sớm về 2 chữ số. |
| `scoredAssignments++` | Mỗi assignment có mẫu số khác 0 đóng góp đúng một phiếu ở tầng 2. |
| `scoredAssignments == 0` → null | Không có assignment nào có thể tính. |
| Chia `assignmentSum` cho số assignment ở scale 2 `HALF_UP` | Là lần làm tròn cuối của kết quả cross-assignment. |

### 9.4 `perPlanBests`, `higher`, `gradedRows`, `normalized`

| Method/câu lệnh | Ý nghĩa |
|---|---|
| `perPlanBests`: tạo hai `LinkedHashMap` | Lưu best attempt và carried weight theo thứ tự gặp. |
| Vòng `for (Result r : rows)` | Phân loại từng attempt. |
| Điều kiện `scope == PLAN && planId != null` | Chỉ row PLAN có plan ID dùng score tổng của row; các row khác đi qua decomposition FULL/legacy. |
| `normalized(score,maxScore)` và `if (n != null)` | Row PLAN score null/max null/max zero bị bỏ qua, không tạo best hoặc carried weight. |
| `best.merge(key, new PlanBest(...), ResultService::higher)` | Insert lần đầu hoặc gọi `higher` để giữ score lớn hơn; tie giữ row cũ. |
| `carried.putIfAbsent(key, planWeight != null ? planWeight : 1)` | Chỉ ghi fallback weight đầu tiên cho key. |
| Nhánh FULL/legacy `planSubtotals(stepsByResult.getOrDefault(...))` | Không có step rows thì dùng list rỗng, tạo map không có plan subtotal. |
| Vòng subtotals và `best.merge(...)` | Mỗi plan subtotal của run được ghép với cùng Result row làm evidence. |
| `higher`: so sánh null trước | Hai score null thì trả `a`; chỉ một null thì giữ bên không null. |
| `bScore.compareTo(aScore) > 0 ? b : a` | Thay best chỉ khi b lớn hơn; bằng nhau giữ a, tức attempt gặp trước. |
| `gradedRows`: lấy ID row từ `perPlanBests(...).best().values()` | Dựa cùng logic score để xác định row evidence. |
| `.collect(toSet())` rồi lọc attempts | Tập hợp result ID của ít nhất một plan best; lọc giữ thứ tự nguồn `attempts`. |
| `if (!rows.isEmpty()) return rows` | Ưu tiên row thực sự dùng tính điểm. |
| Fallback lọc `Boolean.TRUE.equals(latest)` | Nếu không có evidence scorable, hiển thị các row latest để màn chi tiết không trống. |
| `normalized`: null score/max hoặc `maxScore.signum()==0` | Trả null thay vì chia lỗi. |
| `score.multiply(TEN).divide(maxScore,4,HALF_UP)` | Quy đổi về thang 10, scale 4; không thay entity gốc. |

### 9.5 `planSubtotals` và `stepsByResultIds`

| Câu lệnh | Ý nghĩa |
|---|---|
| Hai `LinkedHashMap` `ran`/`passed` | Tích lũy trọng số tổng và trọng số đạt theo plan. |
| Vòng steps, `planId == null` → `continue` | Step không thể quy cho plan bị bỏ hoàn toàn. |
| `w = weight != null ? weight : 1` | Thiếu weight dùng 1. |
| `ran.merge(planId, w, Integer::sum)` | Mọi step được cộng vào mẫu số, kể cả skipped/failed. |
| `!TRUE(skipped) && TRUE(passed)` | Chỉ step không skipped và passed đúng boolean mới được cộng vào tử số; short-circuit skipped trước. |
| `passed.merge(...)` | Cộng weight đạt cho plan. |
| Tạo `out` rồi vòng `ran.entrySet()` | Chỉ các plan có step được xét. |
| `value != null && value != 0` | Bỏ tổng ran bằng 0; không chia cho zero. |
| `TEN * passed.getOrDefault(plan,0) / ran` | Tính điểm thang 10 scale 4; không có weight đạt thì tử là 0. |
| `stepsByResultIds`: `rows.isEmpty()` | Trả map immutable rỗng, không query repository. |
| `findByResultIdIn(rows.stream().map(Result::getId).toList())` | Một truy vấn lấy steps cho toàn bộ result IDs. |
| `.stream().collect(groupingBy(StepResult::getResultId))` | Gom step theo resultId để downstream tra cứu bằng map. |

### 9.6 `coursePlanWeights`

| Câu lệnh/nhánh | Ý nghĩa |
|---|---|
| Tạo `out`, chụp `now` một lần | Map kết quả và mốc thời gian chung cho lượt xử lý. |
| Vòng assignment IDs | Mỗi assignment được tra cache riêng. |
| `planWeightCache.get(assignmentId)` | Lấy cache entry nếu đã có. |
| `cached != null && now - atMillis < TTL` | Hit chỉ khi entry còn hạn; ghi weight vào out rồi `continue`, không gọi Feign. |
| `new LinkedHashMap weights` | Chuẩn bị map weight cho cache miss. |
| `if (tracer == null)` | Gọi Feign trực tiếp ở môi trường không có tracer. |
| Nhánh có tracer: `nextSpan().name(...).start()` | Tạo span riêng cho call downstream. |
| `try (Tracer.SpanInScope scope = tracer.withSpan(span))` | Đặt span làm current trong lúc gọi Feign; resource scope tự đóng khi thoát try. |
| `plansClient.plans(assignmentId)` | Lấy plan/weight từ course-service. |
| `plans != null` và vòng PlanWeight | Null response không gây vòng lặp; row chỉ thêm khi `id != null`; weight null dùng 1. |
| `catch (Throwable ex)` trong tracing branch | Đánh dấu span error nếu span tồn tại rồi rethrow; không biến Error thành response bình thường tại đây. |
| `finally { span.end() }` | Kết thúc span trên cả success/failure. |
| `planWeightCache.put(... new CachedPlans(weights, now))` | Chỉ cache sau khi call/parsing thành công; kể cả danh sách null cũng cache map rỗng trong 5 phút. |
| `out.put(assignmentId, weights)` | Trả weights cho caller. |
| Outer `catch (Exception e)` | Log warn và không cache exception; caller fallback sang carried weights. Error không thuộc `Exception` không bị outer catch này nuốt. |
| `return out` | Map thiếu assignment chính là dấu hiệu Feign lỗi hoặc assignment chưa có weight trả về. |

### 9.7 `getByAssignment`, `getBySubmissionId` và mapper

| Câu lệnh | Ý nghĩa |
|---|---|
| `findByAssignmentId(assignmentId)` | Lấy result rows của assignment; quyền owner được course-service kiểm trước khi gọi theo source comment. |
| Nếu `studentUserId != null`, stream filter theo ID | Giới hạn dữ liệu cho một student; null giữ toàn bộ class. |
| Rows rỗng → `List.of()` | Trả collection immutable rỗng, không query steps/plan weights. |
| `stepsByResultIds` + `coursePlanWeights(Set.of(assignmentId))` | Nạp evidence theo lô và weights trước khi grouping. |
| `byStudent.computeIfAbsent(...).add(row)` | Gom attempts của từng student theo thứ tự xuất hiện. |
| `byStudent.forEach` | Với mỗi student, tính per-plan best rồi tạo một group. |
| `maxPerPlanAverage(...)` | Dùng cùng công thức với transcript; có thể null nếu không có score scorable. |
| `gradedRows(...).stream().map(...)` | Chỉ map rows cấu thành score, hoặc latest fallback; step list được lấy từ batch map. |
| `includeSteps ? steps : null` | False truyền null cho mapper để response thể hiện “không yêu cầu”; true truyền list, kể cả list rỗng. |
| `getBySubmissionId`: repository stream | Lấy mọi result của submission, map từng row rồi `.toList()`. |
| `findByResultId(result.getId())` | Với mỗi result, truy vấn riêng step rows; source hiện tại là N+1 theo số result. |
| `toResponse` builder | Copy IDs, score/status/time/evidence; enum scope/status thành `.name()` nếu không null; steps null giữ null, còn list được map qua `toStepResponse`. |
| `toStepResponse` builder | Copy từng field evidence; `stepType` enum thành name hoặc null; không redact hoặc lọc ở mapper này. |

### 9.8 `createResult(request)`

| Câu lệnh/khối | Ý nghĩa/nhánh |
|---|---|
| `@Transactional` | Bao các thay đổi latest, insert result và step rows trong cùng transaction. |
| Điều kiện bốn field bắt buộc | Bất kỳ ID bắt buộc hoặc score null thì ném `IllegalArgumentException` trước query/write. |
| Parse `status` | Null dùng `DONE`; ngược lại `ResultStatus.valueOf` yêu cầu enum spelling đúng. |
| `catch (IllegalArgumentException)` của status | Đổi lỗi parse sang message `Unknown result status: ...`. |
| `scope = planId == null ? FULL : PLAN` | Suy scope từ plan ID, không đọc scope từ request. |
| Chọn query previous theo scope | FULL tìm tất cả latest của student+assignment; PLAN chỉ tìm đúng plan. |
| Vòng previous `setLatest(false)` | Hạ cờ ở entity đang được transaction quản lý. |
| `saveAllAndFlush(previous)` | Flush UPDATE hạ latest trước INSERT mới để tránh unique index collision; source gọi cả khi list rỗng. |
| `Result.builder()` | Map request fields vào entity, gán scope, default maxScore `10.00`, status đã parse, latest true và completedAt hiện tại. |
| `resultRepository.save(...)` | Persist parent trước để lấy `result.getId()` cho step rows. |
| `if (request.getStepResults() != null)` | Null nghĩa không tạo step rows; empty list thì vào nhánh nhưng không iterate. |
| Vòng item và parse stepType | Null default `HTTP_REQUEST`; value khác phải khớp `StepType.valueOf`, sai thì ném IllegalArgumentException và transaction rollback. |
| Build `StepResult` | Gán resultId, thông tin plan/step/type; passed/skipped chỉ true khi `Boolean.TRUE`; weight default 1, score default ZERO; evidence fields copy nguyên văn. |
| `stepResultRepository.save(...)` | Persist từng item trong vòng lặp (không dùng saveAll). |
| `return result.getId()` | Trả ID parent mới; response HTTP do controller bọc phía ngoài. |
