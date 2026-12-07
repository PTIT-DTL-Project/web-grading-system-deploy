# `InternalTestPlanController` — kiểm tra cấu hình test plan

Source chính: `src-services/course-service/src/main/java/vn/edu/ptit/web_grading_system/course_service/controller/InternalTestPlanController.java`, DTO `dto/internal/ValidateQuestionRequest.java`, `ValidateQuestionResponse.java`, `dto/request/CreatePlanRequest.java`, `CreateStepRequest.java`, service utility `StepConfigValidator.java`.

## 1. Tổng quan và quyền truy cập

Base path: `/api/v1/internal/test-plans`. Các route này kiểm tra cấu trúc; không ghi test plan/step vào database. `SecurityConfig.PUBLIC_PATHS` cho phép `/api/v1/internal/**` qua security chain mà không yêu cầu identity header. Không có kiểm tra owner/role trong controller. Chỉ nên gọi từ workload tin cậy; `permitAll` có nghĩa là route cũng được truy cập qua ingress nếu route được expose.

| Method + path | Ý nghĩa |
|---|---|
| `POST /api/v1/internal/test-plans/validate` | Validate DTO câu hỏi (plan tùy chọn + danh sách steps) và từng `config` |
| `POST /api/v1/internal/test-plans/validate-step` | Validate DTO một step; dùng cùng `CreateStepRequest` như luồng tạo step |
| `GET /api/v1/internal/test-plans/capabilities` | Trả metadata validator và JSON Schema theo step type |

Response validation nghiệp vụ luôn là HTTP 200 với `{valid, errors}`. JSON/body/enum không parse được trước khi vào handler thì được `GlobalExceptionHandler` map thành HTTP 400.

## 2. DTO và kiểu dữ liệu

### `ValidateQuestionRequest`

| JSON field | Java type | Ràng buộc/default |
|---|---|---|
| `plan` | `CreatePlanRequest` hoặc null | `@Valid`, nhưng không có `@NotNull`; có thể bỏ. Nếu có object thì các ràng buộc bên dưới được kiểm tra. |
| `steps` | `List<CreateStepRequest>` | `@NotEmpty`, mỗi phần tử `@Valid`; phải có ít nhất một step. |

### `CreatePlanRequest` — trường `plan` (nếu gửi)

| Field | Kiểu | Bắt buộc/ràng buộc | Default |
|---|---|---|---|
| `name` | String | `@NotBlank` | không có |
| `description` | String/null | tùy chọn | null |
| `sequenceOrder` | Integer | `@NotNull`, `@Min(0)` | null |
| `weight` | Integer | `@Min(1)` | 1 |

`plan` được validate Bean Validation khi có mặt; controller không dùng nó để gọi `StepConfigValidator` và không persist.

### `CreateStepRequest` — từng phần tử `steps`

| Field | Kiểu | Bắt buộc/ràng buộc | Default |
|---|---|---|---|
| `stepOrder` | Integer | `@NotNull`, `@Min(0)` | null |
| `name` | String | `@NotBlank` | không có |
| `description` | String/null | tùy chọn; ghi chú cho sinh viên | null |
| `stepType` | enum `StepType` | `@NotNull` | null |
| `config` | `JsonNode` object | `@NotNull`; cấu trúc do validator kiểm tra | null |
| `expectedResult` | `JsonNode`/null | tùy chọn | null |
| `weight` | Integer | `@Min(1)` | 1 |
| `timeoutMs` | Integer/null | nếu có thì `@Min(1)` | null |
| `required` | Boolean | tùy chọn | true |

Enum `StepType`: `HTTP_REQUEST`, `DB_QUERY`, `DB_SCHEMA_CHECK`, `DB_MIGRATION`, `EXTRACT`, `DELAY`. Hai giá trị cuối parse được thành enum nhưng validator từ chối chúng làm step độc lập.

### `ValidateQuestionResponse`

| Field | Kiểu | Ý nghĩa |
|---|---|---|
| `valid` | boolean | true khi danh sách lỗi rỗng |
| `errors` | `List<ValidationError>` | các lỗi Bean Validation hoặc cấu hình |

Mỗi `ValidationError` có `path` (String) và `message` (String). JSON key là `path`/`message`, không phải `field`/`defaultMessage`.

## 3. `POST /validate` — validate plan cùng các step

Signature: `validate(@Valid @RequestBody ValidateQuestionRequest request, BindingResult bindingResult)`.

Luồng:

1. Spring deserialize body, chạy Bean Validation trên `plan` (nếu khác null), `steps` và từng `CreateStepRequest`.
2. Nếu `BindingResult.hasErrors()`, controller chuyển từng `FieldError` thành `{path: field, message: defaultMessage}` rồi trả HTTP 200, `valid=false`. Khi có lỗi binding, controller trả luôn; không kiểm tra config và không gom lỗi cấu trúc cùng response đó.
3. Nếu DTO hợp lệ, duyệt từng step theo thứ tự, gọi `StepConfigValidator.validateAndSerialize(stepType, config)`.
4. Bắt từng `IllegalArgumentException`, thêm lỗi với path `steps[i].config`; tiếp tục qua các step còn lại.
5. Trả HTTP 200; `valid` bằng `errors.isEmpty()`.

Ví dụ request hợp lệ — `plan` tùy chọn, nhưng nếu gửi thì phải có đủ trường bắt buộc:

```http
POST /api/v1/internal/test-plans/validate
Content-Type: application/json

{
  "plan": {
    "name": "Tạo sinh viên",
    "description": "Kiểm tra API sinh viên",
    "sequenceOrder": 0,
    "weight": 1
  },
  "steps": [
    {
      "stepOrder": 0,
      "name": "Kiểm tra health",
      "description": "",
      "stepType": "HTTP_REQUEST",
      "config": {"method": "GET", "path": "/health"},
      "expectedResult": null,
      "weight": 1,
      "timeoutMs": 5000,
      "required": true
    }
  ]
}
```

Response thành công:

```json
{"valid":true,"errors":[]}
```

Ví dụ lỗi cấu hình (message cụ thể phụ thuộc nhánh kiểm tra đầu tiên gặp phải):

```json
{
  "valid": false,
  "errors": [
    {"path": "steps[0].config", "message": "HTTP_REQUEST: path must start with '/'"}
  ]
}
```

## 4. `POST /validate-step` — validate một step

Signature nhận `@Valid @RequestBody CreateStepRequest` và `BindingResult`; endpoint **không** nhận `ValidateStepRequest` dù DTO đó tồn tại trong package.

1. Lỗi Bean Validation → chuyển các `FieldError` thành `{path,message}`, trả HTTP 200/`valid=false`.
2. Nếu binding hợp lệ, gọi `StepConfigValidator.validateAndSerialize(stepType, config)`.
3. Bắt `IllegalArgumentException` thành lỗi path `config`; trả HTTP 200 với `valid` theo errors.

Ví dụ (các trường không liên quan validator vẫn cần đáp ứng Bean Validation của `CreateStepRequest`):

```http
POST /api/v1/internal/test-plans/validate-step
Content-Type: application/json

{
  "stepOrder": 0,
  "name": "Truy vấn",
  "stepType": "DB_QUERY",
  "config": {
    "query": "SELECT id FROM students",
    "connection": {
      "db_type": "postgres",
      "db_service": "db",
      "db_port": 5432,
      "database": "wgs",
      "username": "postgres",
      "password": "<password>"
    }
  },
  "weight": 1,
  "required": true
}
```

`config` hợp lệ theo validator sẽ trả `{"valid":true,"errors":[]}`. Password chỉ là dữ liệu cấu hình kết nối; không dùng thông tin thật trong ví dụ công khai.

## 5. `GET /capabilities`

Controller trả trực tiếp `StepConfigValidator.capabilities()` dưới dạng JSON node, không có envelope. Response chứa `stepTypes`, `dbConnection`, `httpMethods`, `assertionKinds`, `schemaCheckKinds`, `limits`, `schemas`. Một trích đoạn JSON hợp lệ (không phải toàn bộ response; `schemas` được lược bỏ ở trích đoạn này):

```json
{
  "stepTypes": ["HTTP_REQUEST", "DB_QUERY", "DB_SCHEMA_CHECK", "DB_MIGRATION"],
  "dbConnection": {"required": true, "requiredFields": ["database", "username", "password"]},
  "httpMethods": ["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"],
  "assertionKinds": ["any_of", "array_length", "body_equals", "body_structure", "contains", "contains_item", "field_equals", "greater_than", "json_path", "json_path_equals", "less_than", "matches_regex", "status"],
  "schemaCheckKinds": ["COLUMN_EXISTS", "INDEX_EXISTS", "PRIMARY_KEY", "TABLE_EXISTS"],
  "limits": {"dataMaxItems": 10}
}
```

## 6. `StepConfigValidator` — hàm và quy tắc cấu trúc

Utility tĩnh, không cần Spring bean. Unknown keys được cho phép; config bắt buộc là JSON object. `validateAndSerialize(type, config)` dispatch theo enum, trả JSON string sau khi hợp lệ hoặc ném `IllegalArgumentException`.

- `requireText(node, field, context)`: yêu cầu field tồn tại, khác null và có text theo `JsonNode.asString()` + `StringUtils.hasText`.
- `validateHttp(config)`: cần `method` (đối chiếu HTTP methods không phân biệt hoa thường) và `path` bắt đầu `/`. `expected_status` nếu có phải integer 100–599. `headers`, `query_params` nếu khác null phải là object. Nếu `assertions`/`extract` là array thì kiểm tra từng entry; giá trị khác array hiện không bị chặn ở nhánh này. `data` nếu có phải array không rỗng, tối đa 10 object. `auto_inject_headers` nếu có phải object có value textual.
  - Assertion kinds được cho phép: `status`, `body_structure`, `body_equals`, `json_path`, `contains`, `field_equals`, `array_length`, `contains_item`, `json_path_equals`, `greater_than`, `less_than`, `matches_regex`, `any_of`. Các field bắt buộc được kiểm tra theo kind; `any_of.assertions` phải là array không rỗng và cấm lồng status assertion trực tiếp.
  - Mỗi extract cần `name`, `from`, `expression` dạng có text.
- `validateDbQuery(config)`: `connection` hợp lệ, `query` có text; `expected` nếu khác null phải là object.
- `validateConnection(config, context)`: cần object `connection` với `database`, `username`, `password` có text. `db_type` nếu có chỉ nhận `postgres`, `mysql`, `mariadb`; `database` phải khớp `[A-Za-z0-9_$]+`; `db_port` nếu có phải integer 1–65535.
- `validateSchemaCheck(config)`: connection hợp lệ; `checks` phải array không rỗng; hỗ trợ `TABLE_EXISTS`, `COLUMN_EXISTS`, `INDEX_EXISTS`, `PRIMARY_KEY` với các field tương ứng (`table_name`; `table_name/column_name/data_type`; `index_name/table_name`; `column/table_name`).
- `validateMigration(config)`: connection hợp lệ; `statements` phải array không rỗng gồm các string có text.
- `generateHttpSchema()`, `generateDbQuerySchema()`, `generateSchemaCheckSchema()`, `generateMigrationSchema()`: tạo draft-07 schema cho từng config; schema là metadata hỗ trợ caller, không thay việc gọi validator runtime.
- `connectionSchema()`, `assertionSchema()`, `extractSchema()`, `dataSchema()`, `autoInjectHeadersSchema()`: helper tạo các phần schema.
- `generateSchema(type)`: chọn schema theo step type; step không được hỗ trợ trả lỗi.
- `capabilities()`: ghép danh sách types/methods/kinds, required DB fields, giới hạn `dataMaxItems=10` và schemas vào một object JSON.

`EXTRACT` và `DELAY` hiện bị từ chối như step độc lập; extract chỉ cấu hình bên trong HTTP step. `DB_SCHEMA_CHECK`/`DB_MIGRATION` kiểm tra cấu trúc ở đây; validator không thực thi SQL.

## 7. HTTP errors và giới hạn thực tế

| Tình huống | HTTP/body theo source |
|---|---|
| DTO hợp lệ, config hợp lệ | 200 `{"valid":true,"errors":[]}` |
| Bean Validation trên DTO fail | 200 `{"valid":false,"errors":[{"path":"...","message":"..."}]}` |
| Config fail (`IllegalArgumentException` được controller bắt) | 200 `valid=false`, path `steps[i].config` hoặc `config` |
| JSON malformed, enum `stepType` không parse được, body thiếu/không hợp lệ trước method | 400 qua `GlobalExceptionHandler` (`ApiResponse`, message `Malformed request body` hoặc lỗi validation tương ứng) |
| `steps:[null]` | Phần tử list không có `@NotNull`; có thể qua Bean Validation rồi gây lỗi runtime khi controller gọi `step.getStepType()`. Không xem đây là lỗi validation có response 200 được bảo đảm. |
| DB/internal exception khác | Global handler có safety-net 500 `ApiResponse` |

Lỗi validation thường không trả HTTP 400: controller bắt lỗi binding trong `BindingResult` và tự trả 200. Tuy nhiên, lỗi deserialize xảy ra trước khi controller chạy nên theo luồng global exception handler.

## 8. Luồng end-to-end

```text
ai-assistant-service
  └─ POST /api/v1/internal/test-plans/validate
       body: {plan?, steps:[CreateStepRequest...]}
       └─ course-service SecurityConfig: /api/v1/internal/** permitAll
            └─ InternalTestPlanController.validate
                 ├─ Bean Validation fail → 200 {valid:false, errors:[path,message]}
                 └─ StepConfigValidator.validateAndSerialize cho từng step
                      ├─ IllegalArgumentException → gom lỗi, tiếp tục step kế
                      └─ không lỗi → step hợp lệ
                 └─ 200 {valid, errors}
       └─ caller chỉ tạo pending action khi valid=true
```
