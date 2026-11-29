# 08 — Test plan, bước kiểm thử và `StepEditor`

> Đọc kèm: [07-feature-bai-tap.md](07-feature-bai-tap.md) (nơi mở drawer test plan),
> [04-tang-api.md](04-tang-api.md) (`testPlans.ts`, `schema.ts`).

Đây là phần phức tạp nhất của FE: một assignment gồm nhiều **plan**, mỗi plan gồm nhiều **step**,
mỗi step có `config` JSON tuỳ loại. `StepEditor.tsx` một mình dài 1293 dòng.

---

## 1. Cây component

```
TestPlanEditor (95)              useTestPlans: list/create/update/delete plan
├── PlanCard (312)               useTestSteps(assignmentId, plan.id, expanded || editorOpen)
│    ├── RowActions              tạo bước / đổi tên plan / xoá plan
│    ├── RowActions (mỗi step)   mở rộng / sửa / xoá bước
│    ├── StepDetailView          xem read-only (normalizeLecturerStep)
│    └── StepEditor (1293)       form tạo/sửa bước
│         ├── AssertionFields    field phụ thuộc `kind` của assertion
│         ├── ConnectionFields   db_type/db_service/db_port/database/username/password
│         └── SchemaPreview      modal JSON Schema (GET config-schema)
└── Modal tạo plan (name + description)
```

---

## 2. `TestPlanEditor` (95 dòng)

| Prop | Kiểu |
|------|------|
| `assignmentId` | string |
| `archived?` | boolean (mặc định false) |

| State | Dùng cho |
|-------|----------|
| `modalOpen` | modal tạo plan |
| `creating` | loading nút Lưu |
| `form` | form antd |

`handleCreate`:

```ts
const sequenceOrder = plans.length ? Math.max(...plans.map(p => p.sequenceOrder)) + 1 : 0
await create({ ...values, sequenceOrder })
```

| Chi tiết | Lý do |
|----------|-------|
| `sequenceOrder` được **tính ở client** | `CreatePlanRequest` bắt buộc field này; backend không tự sinh |
| Bắt đầu từ 0 | nhất quán với `stepOrder` của step |
| Modal **không** có `weight` | plan mới nhận weight mặc định của server (1); muốn đổi thì sửa sau (hiện `PlanCard` chỉ cho đổi `name`/`description`) |
| Lỗi | `message.error(toMessage(err))`, modal vẫn mở |

Trạng thái: `loading` → `Spin`; `error` → text lỗi (không có nút thử lại, phải đóng/mở drawer);
không có plan → `plan.empty`.

---

## 3. `PlanCard` (312 dòng)

### 3.1 Props / state

| Prop | Kiểu |
|------|------|
| `plan` | `TestPlan` |
| `assignmentId` | string |
| `archived?` | boolean |
| `onDelete` | `(planId) => void` (cha gọi `remove`) |
| `onRename` | `(planId, body) => Promise<unknown>` (cha gọi `update`) |

| State | Kiểu | Dùng cho |
|-------|------|----------|
| `expanded` | boolean | mở danh sách step |
| `expandedStepIds` | `Set<string>` | **nhiều** step mở cùng lúc |
| `stepEditorOpen` | boolean | hiện `StepEditor` |
| `editingStep` | `TestStep \| null` | null = tạo mới |
| `savingStep` | boolean | loading nút Lưu của editor |
| `renameOpen` / `renaming` | boolean | modal đổi tên |

### 3.2 `useTestSteps` chỉ fetch khi cần

```ts
const { steps, loading, error, create, update, remove } =
  useTestSteps(assignmentId, plan.id, expanded || stepEditorOpen)
```

| Chi tiết | Lý do |
|----------|-------|
| Tham số thứ 3 `enabled` | một assignment có thể có 5–10 plan; fetch step của tất cả ngay khi mở drawer là 5–10 request không cần thiết (Review 2026-10-05) |
| `stepEditorOpen` cũng bật | editor cần `steps` để tính biến khả dụng, kể cả khi danh sách đang đóng |
| Khi `enabled=false` | effect `return` sớm, `steps` giữ `[]`, `loading` vẫn `true` (đừng hiển thị “đang tải” dựa trên `loading` khi plan chưa mở) |

### 3.3 Biến khả dụng trong editor

```ts
const stepExtractVars = useMemo(() => steps.flatMap(step => {
  try { return (JSON.parse(step.config).extract ?? []).filter(e => e?.name).map(e => ({ name: e.name, order: step.stepOrder })) }
  catch { return [] }
}), [steps])

const editorVariables = useMemo(() => {
  const names = new Set([...SYSTEM_VARIABLES, ...DYNAMIC_VARIABLES])
  stepExtractVars.forEach(e => { if (!editingStep || e.order < editingStep.stepOrder) names.add(e.name) })
  return [...names]
}, [stepExtractVars, editingStep])
```

| Thành phần | Giá trị |
|-----------|---------|
| `SYSTEM_VARIABLES` | `submission_id`, `assignment_id`, `student_id` |
| `DYNAMIC_VARIABLES` | `$UUID`, `$TIMESTAMP`, `$FAKER_NAME`, `$FAKER_BOOK_TITLE`, `$FAKER_WORD`, `$FAKER_EMAIL` |
| biến từ step trước | chỉ step có `order < editingStep.stepOrder` |

Quy tắc “chỉ step trước” phản ánh executor: biến được tạo theo thứ tự chạy, step sau không thể dùng
biến của step sau nữa. Khi **tạo mới** (`editingStep = null`) thì mọi biến của plan đều hiện — người
dùng tự chọn đúng; đây là điểm khác biệt có chủ ý, không phải bug.

### 3.4 `handleCreateStep(body)`

```ts
if (stepsError) { message.error(toMessage(stepsError)); return }   // không tính được order → đừng tạo
if (stepsLoading) { message.warning(t('common.loading')); return }
const stepOrder = steps.length ? Math.max(...steps.map(s => s.stepOrder)) + 1 : 0
await create({ ...body, stepOrder })
setStepEditorOpen(false)
```

`stepsError` chặn tạo là **có chủ ý**: nếu list lỗi, `steps = []` và bước mới sẽ nhận `stepOrder = 0`,
trùng bước đầu tiên. Lỗi khi tạo hiện `message.error`, editor **vẫn mở** (không đóng trong `catch`).

### 3.5 `handleUpdateStep(body)`

```ts
await update(editingStep.id, { ...body, stepOrder: editingStep.stepOrder })
```

`stepOrder` giữ nguyên (không có UI sắp xếp lại bước). `name` luôn được gửi vì `UpdateStepRequest`
yêu cầu. Sau khi lưu: `setEditingStep(null)` + đóng editor.

### 3.6 Các handler khác

| Handler | Việc |
|---------|------|
| `handleDeleteStep(id)` | `remove(id)`; lỗi → `message.error` |
| `openCreate()` | `editingStep=null`, `expanded=true`, `stepEditorOpen=true` |
| `openEdit(step)` | `editingStep=step`, `expanded=true`, `stepEditorOpen=true` |
| `closeEditor()` | reset cả hai (không lưu) |
| `handleRename(values)` | `onRename(plan.id, values)` → đóng modal; lỗi giữ modal |

### 3.7 UI

| Phần | Chi tiết |
|------|----------|
| Header | tên plan (strong), `Tag #sequenceOrder`, `Tag weight` |
| `RowActions` của plan | Tạo bước / Sửa (đổi tên) / Xoá (confirm); `disabled={archived}` cho cả cụm |
| Nút mở rộng cuối card | “Mở rộng”/“Thu gọn” (`expanded`) |
| Mỗi step | `Tag` loại (`step.typeOptions.<type>`), tên, weight, `RowActions`: Mở rộng/Thu gọn, Sửa (disabled khi archived), Xoá (confirm, disabled khi archived) |
| Nút mở rộng tất cả | chỉ hiện khi có step; so sánh `steps.every(s => expandedStepIds.has(s.id))` |
| Nội dung step mở | `<StepDetailView model={normalizeLecturerStep(step)} variant="full" />` |

⚠️ Step **không** có nút sắp xếp lại thứ tự. Muốn đổi thứ tự phải xoá và tạo lại (hoặc sửa trực tiếp
DB/API). Đây là khoảng trống chức năng đã biết.

---

## 4. `useTestSteps` (68 dòng)

```ts
useTestSteps(assignmentId, planId, enabled = true)
// → { steps, loading, error, refetch, create, update, remove }
```

- `create/update/remove` gọi API rồi `refetch()` (tăng `version`).
- Effect deps: `[assignmentId, planId, enabled, version]`.
- Có `AbortController` (không truyền `signal` vào `listSteps`, chỉ chặn setState sau abort).

---

## 5. Mô hình `config` của một step

`TestStep.config` là **chuỗi JSON**. Hình dạng theo `stepType`:

### 5.1 `HTTP_REQUEST`

```json
{
  "method": "GET",
  "path": "/api/v1/books/${bookId}",
  "expected_status": 200,
  "headers": { "Content-Type": "application/json" },
  "query_params": { "page": "1" },
  "body": { "title": "x" },
  "assertions": [ { "kind": "json_path", "path": "$.id", "exists": true } ],
  "extract": [ { "name": "bookId", "from": "response_body", "expression": "$.id", "as": "scalar", "fallback": "" } ]
}
```

| Field | Bắt buộc | Ghi chú |
|-------|----------|---------|
| `method` | ✔ | 7 method trong `HTTP_METHODS` |
| `path` | ✔ | phải bắt đầu bằng `/` |
| `expected_status` | — | nếu có, executor so status |
| `headers` | — | object string→string; **cấm** header trong `RESTRICTED_HEADERS` |
| `query_params` | — | object |
| `body` | — | object JSON (không phải string) |
| `assertions` | — | 13 `kind` (xem §6.3) |
| `extract` | — | biến tạo ra cho step sau |

`auto_inject_headers` và `data` (data injection nhiều bộ) là field **chỉ có ở advanced JSON** — form
guided không có ô nhập (xem §9).

### 5.2 `DB_QUERY`

```json
{ "query": "SELECT ...", "connection": { "db_type": "postgres", "db_service": "db", "db_port": 5432, "database": "app", "username": "u", "password": "p" }, "expected": { "row_count": 1, "columns": ["id","title"] } }
```

`expected` còn được **mirror** sang `expectedResult` (top-level của step) — theo payload thực tế đã
chạy được (comment 2026-10-05).

### 5.3 `DB_SCHEMA_CHECK`

```json
{ "connection": { … }, "checks": [ { "kind": "COLUMN_EXISTS", "table_name": "books", "column_name": "title", "data_type": "varchar" } ] }
```

4 `kind`: `TABLE_EXISTS` (`table_name`), `COLUMN_EXISTS` (+ `column_name`, optional `data_type`),
`INDEX_EXISTS` (`index_name`), `PRIMARY_KEY` (`table_name`, `column`).

### 5.4 `DB_MIGRATION`

```json
{ "connection": { … }, "statements": ["CREATE TABLE …", "ALTER TABLE …"] }
```

Chỉ statement chuỗi; cảnh báo DDL MySQL hiện dưới form.

### 5.5 `EXTRACT` / `DELAY` (legacy)

Không còn trong dropdown tạo mới (`STEP_TYPES` chỉ 4 loại). Row cũ vẫn render qua union `StepType` +
banner cảnh báo “không còn hỗ trợ”. Không tạo mới được vì validation backend từ chối.

---

## 6. `StepEditor` — cấu trúc và luồng

### 6.1 Props

| Prop | Kiểu | Ghi chú |
|------|------|---------|
| `step?` | `{id?, name?, stepType?, config?, expectedResult?, weight?, timeoutMs?, required?}` | có = chế độ sửa |
| `assignmentId?` | string | dùng để lấy JSON Schema |
| `onSave` | `(body: StepDraft) => Promise<unknown>` | `StepDraft = Omit<StepCreateBody,'stepOrder'>` |
| `onCancel` | `() => void` | |
| `saving` | boolean | loading nút Lưu |
| `disabled?` | boolean | lớp đã lưu trữ |
| `availableVariables?` | `string[]` | từ `PlanCard` |

### 6.2 Hai chế độ: guided và advanced

| Chế độ | Khi nào | Nội dung |
|--------|---------|----------|
| **guided** | `!advanced` và `stepType` thuộc 4 loại | form trực quan theo loại bước |
| **advanced** | `advanced = true` hoặc loại legacy | `TextArea` JSON `configRaw` (+ `expectedRaw` cho DB) |

```ts
const [advanced, setAdvanced] = useState(() => !!step)   // mở bài đã có → advanced
```

Lý do: edit mode mở thẳng JSON đã lưu (an toàn, không mất field lạ); người dùng có thể bấm
**Guided** để chuyển sang form — lúc đó `switchMode(false)` reverse-map JSON → field guided.

| Hàm | Chiều |
|-----|-------|
| `fillHttpGuided(config)` / `fillDbGuided` / `fillSchemaGuided` / `fillMigrationGuided` | advanced → guided |
| `fillAdvancedFromGuided()` | guided → advanced (`JSON.stringify` 2 space) |

`switchMode` kiểm tra JSON hợp lệ trước khi chuyển về guided: parse lỗi hoặc không phải object →
`form.setFields([{name:'configRaw', errors:[t('step.invalidJson')]}])` và **không** đổi chế độ.

### 6.3 `AssertionFields` (98–181) — field theo `kind`

```ts
const kind = Form.useWatch(['assertions', index, 'kind'])
```

| `kind` | Field phụ | Ý nghĩa |
|--------|-----------|---------|
| `status` | `equals` (100–599) | status code bằng |
| `body_structure` | `json` (textarea JSON) | body khớp cấu trúc |
| `body_equals` | `json` | body bằng đúng |
| `json_path` | `path`, `exists` (Switch, default true) | đường dẫn tồn tại |
| `contains` | `text` | body chứa chuỗi |
| `field_equals` | `path`, `equals` | giá trị tại path bằng |
| `array_length` | `path`, `equals` | độ dài mảng |
| `contains_item` | `path`, `equals` | mảng chứa item |
| `json_path_equals` | `path`, `equals` | alias của `field_equals` |
| `greater_than` / `less_than` | `path`, `value` | so sánh số |
| `matches_regex` | `path`, `pattern` | khớp regex |
| `any_of` | `assertions` (mảng con) | OR nhiều assertion |

`buildAssertion` (379–411) map ngược field → object JSON; nhánh `default` dùng `json` + `mustParse`
nên JSON sai sẽ ném `INVALID_JSON` và được `revealField` đưa về đúng tab.

### 6.4 Các `Form.List` và tên field

| Tab | `Form.List` name | Mỗi dòng |
|-----|------------------|----------|
| Tham số | `queryParams` | `enabled`, `key`, `value` |
| Header | `headers` | `enabled`, `key`, `value` |
| Body | `httpBody` (không phải list) | textarea JSON |
| Kiểm thử | `assertions` | `kind` + field phụ |
| Biến | `extracts` | `name`, `from` (default `response_body`), `expression`, `as` (`scalar`/`json`), `fallback` |
| DB_SCHEMA_CHECK | `checks` | `kind`, `table_name`, `column_name`, `data_type`, `index_name`, `column` |
| DB_MIGRATION | `statements` | `sql` |

Tất cả `Tabs` đều `forceRender: true` — **cố ý**: antd chỉ validate field đã mount; tab ẩn mà không
`forceRender` sẽ bỏ qua lỗi. Hệ quả: khi validate fail ở tab ẩn, phải tự chuyển tab. Đó là việc của
`TAB_FOR_FIELD` + `revealField`:

```ts
const TAB_FOR_FIELD = { headers: 'headers', queryParams: 'params', httpBody: 'body', assertions: 'tests', extracts: 'variables' }
```

`revealField(e.errorFields[0].name)` lấy phần tử đầu của `name` (tên list) → `setActiveTab`.

### 6.5 Validation realtime (debounce 500 ms)

`useStepValidation(stepType, previewConfig)` → `POST /api/v1/internal/test-plans/validate-step`.

| Chi tiết | Giá trị |
|----------|---------|
| Debounce | 500 ms |
| Deps | `[stepType, JSON.stringify(config), delay]` |
| Lỗi mạng/500 | coi như `valid: true` (không chặn người dùng vì backend phụ) |
| Hiển thị | `Alert warning` + tối đa 5 lỗi `path: message` |

### 6.6 JSON Schema của loại bước

```ts
useEffect(() => { if (!assignmentId) return; getConfigSchema(assignmentId, stepType).then(setSchema).catch(() => setSchema(null)) }
  , [assignmentId, stepType])
```

`GET /api/v1/internal/assignments/{id}/config-schema?type=<stepType>`; kết quả hiện trong
`SchemaPreview` (modal 900px, có nút Copy). `SchemaPreview` nhận `open={true}` và `onClose={() => setSchema(null)}`
nên đóng modal là mất schema cho tới khi đổi loại bước.

### 6.7 Cảnh báo `httpWarnings()` (chỉ HTTP guided)

| Điều kiện | Mức | Key |
|-----------|-----|-----|
| không có `httpExpectedStatus` **và** không có assertion | warning | `step.noChecksWarn` |
| có body nhưng method `GET`/`HEAD`/`DELETE` | warning | `step.ignoredBodyWarn` |
| header cấm (không phân biệt hoa/thường) | **error** | `step.restrictedHeaderError` |
| có `content-type` viết thường thay vì `Content-Type` | warning | `step.contentTypeCaseWarn` |
| dùng `${var}` không nằm trong `availableVariables`/`DYNAMIC_VARIABLES` | warning | `step.unresolvedVarWarn` |

`RESTRICTED_HEADERS = ['connection','content-length','expect','host','upgrade']` — `java.net.http` từ chối
các header này, còn validator backend **không** chặn, nên editor phải chặn trước khi lưu.

### 6.8 `previewText()` — payload sẽ gửi, đã che bí mật

```ts
redactSecrets: key 'password' | 'authorization' → '***'
```

Chỉ che ở **preview**; payload gửi lên vẫn nguyên (backend lưu config dạng clear text — comment
2026-10-05). Preview dùng `silentParse` nên không báo lỗi JSON, khác `handleOk` dùng `mustParse`.

### 6.9 `handleOk()` — luồng lưu

```
1. form.validateFields() ── lỗi → revealField(errorFields[0].name) → dừng
2. nếu HTTP guided: kiểm tra restricted headers → set lỗi từng dòng + chuyển tab 'headers' → dừng
3. build config theo (guided, stepType):
     HTTP      → buildHttpConfig(values)
     DB_QUERY  → buildDbConfig(values) → {config, expectedResult}
     DB_SCHEMA → buildSchemaConfig(values)
     DB_MIG   → buildMigrationConfig(values)
     advanced  → mustParse(configRaw) + mustParse(expectedRaw)
4. nếu mustParse ném INVALID_JSON → revealField(field) → dừng
5. onSave({ name, description, stepType, config, expectedResult, weight ?? 1, timeoutMs ?? null, required ?? true })
```

`StepEditor` **không** hiện `message.success` và **không** đóng chính nó: `PlanCard` xử lý thành công/thất
bại để editor không bị reset mất dữ liệu khi lỗi (comment 2026-10-05).

### 6.10 Các hàm phụ

| Hàm | Việc |
|-----|------|
| `silentParse(raw)` | parse “im lặng”: rỗng → `undefined`, lỗi → `undefined` |
| `mustParse(raw, field)` | parse “nghiêm”: lỗi → ném `Error('__invalid_json__')` kèm `field` |
| `toPairs(rows)` | mảng `{key,value}` (đã lọc `enabled !== false` và key rỗng) → object |
| `formatBody()` | format JSON body; lỗi → set field error `step.invalidJson` |
| `copyVar(name)` | copy `` `${name}` `` vào clipboard, icon Check 1.2 s |
| `collectUsedVars(values)` | regex `/\$\{([^}]+)\}/g` trên path/body/header/query/dbQuery |
| `enabledHeaders` / `restrictedHeaderIndexes` | lọc header đang bật để kiểm tra |

### 6.11 UI

| Phần | Chi tiết |
|------|----------|
| Wrapper | `div` `minWidth: 0; maxWidth: 100%; overflowX: auto` — chặn form rộng làm cả trang cuộn ngang (2026-11-21) |
| Alert DB | “cần cấu hình connection” cho 3 loại DB |
| Alert auto-inject | hiện khi `allValues.autoInject` có phần tử (chỉ có ở advanced JSON) |
| Tên / mô tả | `Input` / `Input` |
| Loại bước | `Select` 4 loại; đổi loại → `setAdvanced(false)`, `setActiveTab('params')` |
| Chế độ | `Segmented` Guided/Advanced |
| HTTP | method + path (required, `^/`) rồi `Tabs` 5 tab |
| DB | `ConnectionFields` + field riêng |
| Legacy | `Alert warning` “không còn hỗ trợ” |
| Cuối form | weight (`min 1`, default 1), timeout (`min 0`, default null), required (Switch, default true), Lưu/Huỷ |

---

## 7. `ConnectionFields` (31 dòng) và `buildConnection`

| Field | JSON key | Bắt buộc |
|-------|----------|----------|
| `dbType` (select postgres/mysql/mariadb) | `db_type` | — |
| `dbService` | `db_service` (trim) | — |
| `dbPort` (1–65535) | `db_port` | — |
| `dbName` | `database` (trim) | ✔ (form) |
| `dbUser` | `username` | ✔ (form) |
| `dbPassword` | `password` | ✔ (form) |

`buildConnection` chỉ thêm key khi có giá trị → không tạo `{db_type: undefined}`. Một component dùng
chung 3 loại DB để chúng không lệch nhau.

---

## 8. Cấu hình `weight`, `timeoutMs`, `required`

| Field | Ý nghĩa khi chấm |
|-------|------------------|
| `weight` | điểm của bước trong plan (mặc định 1); điểm plan = tổng điểm bước đạt theo weight |
| `timeoutMs` | timeout riêng của bước; `null` = dùng mặc định executor |
| `required` | bước bắt buộc: nếu fail thì các bước sau bị **skipped** (hiện `Tag` “Bỏ qua” trong kết quả) |

---

## 9. ⚠️ Hai vấn đề đã biết trong `StepEditor`

### 9.1 `previewConfig` đọc sai tên field (HTTP guided)

Effect realtime (dòng 244–341) đọc:

```ts
config.method = allValues.method
config.path = allValues.path
config.body = JSON.parse(allValues.body)   // khi bodyMode === 'raw'
... allValues.extract, allValues.data, allValues.autoInject
```

Nhưng form guided đặt tên field là `httpMethod`, `httpPath`, `httpBody`, `extracts` (dòng 919, 923,
1018, 1076). Không có field nào tên `method`/`path`/`body`/`extract`/`data`/`autoInject`.

| Hệ quả | Chi tiết |
|--------|----------|
| `previewConfig` cho HTTP thành `{ method: undefined, path: undefined }` | `JSON.stringify` bỏ key `undefined` → `{}` |
| `useStepValidation` nhận `{}` | backend trả lỗi thiếu `method`/`path`, nên **Alert “vấn đề cấu hình” có thể hiện dù form hợp lệ** |
| `data` / `auto_inject_headers` | không thể nhập ở guided (không có field), và cũng không được preview |

Phần DB **không** bị: effect dùng `dbQuery`, `checks`, `statements`, `buildConnection` — đúng tên field.

Đây là suy luận trực tiếp từ code (đối chiếu tên field), **chưa** kiểm chứng trên môi trường chạy. Nếu
sửa: đổi các khoá trong effect sang `httpMethod`/`httpPath`/`httpBody`/`extracts` (và bỏ các nhánh
`data`/`autoInject` nếu không định hỗ trợ), rồi kiểm tra Alert biến mất với form hợp lệ.

### 9.2 Nút “Huỷ” không reset form

`handleOk` không reset, và nút Huỷ chỉ gọi `onCancel` của cha (`closeEditor` đóng form). Vì `StepEditor`
được render có điều kiện (`{stepEditorOpen && <StepEditor …/>}`), unmount xoá state; mở lại là form mới.
Chỉ cần lưu ý nếu sau này chuyển sang render thường trực.

---

## 10. Luồng tạo một bài kiểm thử hoàn chỉnh

```
Tab Bài tập → RowActions “Test plan” → drawer → TestPlanEditor
  1. [Tạo plan]  → POST /internal/test-plans {name, description, sequenceOrder}
  2. PlanCard: [Mở rộng] → GET /internal/test-plans/{planId}/steps
  3. RowActions plan: [Tạo bước] → StepEditor
       name, stepType, guided/advanced
       HTTP: method, path, headers, params, body, assertions, extracts
       DB  : connection, query/checks/statements, expected
       [Lưu] → PlanCard.handleCreateStep (gán stepOrder = max+1)
              → POST /internal/test-plans/{planId}/steps
              → useTestSteps.refetch()
  4. Sửa bước: GET lại danh sách, mở editor với step → advanced JSON → [Guided] nếu muốn
              → PUT /internal/test-plans/{planId}/steps/{stepId} (stepOrder giữ nguyên)
  5. Xoá bước: confirm → DELETE …/steps/{stepId}
  6. Xoá plan: confirm → DELETE /internal/test-plans/{planId}
```

Chấm điểm: executor chạy các step theo `stepOrder`, cộng điểm theo `weight`, dừng/đánh `skipped` các
bước sau khi một bước `required` fail.

---

## 11. API dùng trong phần này

| Endpoint | Hàm |
|----------|-----|
| `GET /api/v1/internal/assignments/{id}/plans` | `listPlans` |
| `POST /api/v1/internal/assignments/{id}/plans` | `createPlan` |
| `PUT /api/v1/internal/assignments/{id}/plans/{planId}` | `updatePlan` |
| `DELETE /api/v1/internal/assignments/{id}/plans/{planId}` | `deletePlan` |
| `GET /api/v1/internal/test-plans/{planId}/steps` | `listSteps` |
| `POST /api/v1/internal/test-plans/{planId}/steps` | `createStep` |
| `PUT /api/v1/internal/test-plans/{planId}/steps/{stepId}` | `updateStep` |
| `DELETE /api/v1/internal/test-plans/{planId}/steps/{stepId}` | `deleteStep` |
| `POST /api/v1/internal/test-plans/validate-step` | `validateStepConfig` |
| `GET /api/v1/internal/assignments/{id}/config-schema?type=` | `getConfigSchema` |

---

## 12. Dead code liên quan

`StepBuilderForm.tsx`, `HttpStepForm.tsx`, `DbStepForm.tsx`, `useStepBuilder.ts`, `stepBuilder.ts`
**không được dùng** ở đâu (chỉ import lẫn nhau). Chúng là phiên bản “guided form” cũ; `StepEditor`
hiện tại đã thay thế. Đừng sửa chúng để mong đổi hành vi.
