# Tài liệu chi tiết luồng API — course-service / AssignmentController

Nơi lưu: `docs/api/docs/course-service/assignment-controller.md`

Mục đích: giải thích chi tiết từng hàm/controller/service trong luồng quản lý bài tập (assignment) của course-service, bao gồm input, output, điều kiện tiên quyết, ví dụ request/response, và các mã lỗi có thể xảy ra. Viết bằng tiếng Việt.

---

## 1. Tổng quan

`AssignmentController` là REST controller của service `course-service`, trỏ về base path `/api/v1/assignments`. Nó cung cấp các endpoint cho giảng viên (LECTURER) để quản lý bài tập: tạo, danh sách, xem chi tiết, cập nhật, xóa mềm, và xuất bản (publish).

Tất cả endpoint đều được bảo vệ bằng `@PreAuthorize("hasRole('LECTURER')")` và nhận `X-User-Id` từ header (giá trị mặc định `"anonymous"` nếu thiếu). Controller giao tiếp với `AssignmentService` để thực hiện logic nghiệp vụ.

| Endpoint | Method | Mục đích | Quyền |
|----------|--------|----------|-------|
| `/api/v1/assignments` | POST | Tạo bài tập mới | LECTURER |
| `/api/v1/assignments` | GET | Lấy danh sách bài tập của mình | LECTURER |
| `/api/v1/assignments/topics` | GET | Lấy danh sách chủ đề (topic) phân biệt | LECTURER |
| `/api/v1/assignments/{id}` | GET | Xem chi tiết một bài tập | LECTURER |
| `/api/v1/assignments/{id}` | PUT | Cập nhật bài tập | LECTURER |
| `/api/v1/assignments/{id}` | DELETE | Xóa mềm (soft-delete) bài tập | LECTURER |
| `/api/v1/assignments/{id}/publish` | POST | Xuất bản bài tập | LECTURER |

---

## 2. DTO liên quan

### 2.1 `CreateAssignmentRequest` (dto/request)
Dùng cho request tạo bài tập. Không dùng `@Builder` (ghi chú trong mã: để tránh Lombok xóa field initializer của no-args constructor, ảnh hưởng Jackson absent-property defaults).

| Trường | Kiểu | Bắt buộc | Mặc định | Mô tả |
|--------|------|----------|----------|-------|
| `title` | String | `@NotBlank` | — | Tên bài tập, không được trống |
| `description` | String | — | null | Mô tả bài tập |
| `classId` | UUID | — | null | ID lớp học sở hữu (bắt buộc nếu GRADED, phải null nếu PRACTICE) |
| `purpose` | AssignmentPurpose | — | `GRADED` | Loại: GRADED (chấm điểm) hoặc PRACTICE (tự luyện) |
| `topic` | String | `@NotBlank` | — | Chủ đề bài tập (ví dụ: "CRUD cơ bản") |
| `gradingStrategy` | GradingStrategy | — | `STUDENT_DOCKER_COMPOSE` | Chiến lược chấm điểm |
| `dockerComposeTemplate` | String | — | null | Template docker-compose (bắt buộc nếu LECTURER_DOCKER_COMPOSE) |
| `dockerComposePort` | Integer | `@NotNull`, 1–65535 | 8080 | Cổng container |
| `startupTimeoutMs` | Integer | `@NotNull`, ≥1 | 60000 | Timeout khởi động (ms) |
| `executionTimeoutMs` | Integer | `@NotNull`, ≥1 | 300000 | Timeout thực thi (ms) |
| `maxMemoryMb` | Integer | `@NotNull`, ≥64 | 256 | Giới hạn bộ nhớ (MB) |
| `maxCpu` | Double | 0.1–16.0 | 0.5 | Giới hạn CPU |

### 2.2 `UpdateAssignmentRequest` (dto/request)
Dùng cho request cập nhật. Có `@Builder`, các trường về số (port, timeout, memory, cpu) là optional (không `@NotNull`) để cho phép cập nhật riêng lẻ.

| Trường | Kiểu | Bắt buộc | Mô tả |
|--------|------|----------|-------|
| `title` | String | `@NotBlank` | Tên mới |
| `description` | String | — | Mô tả mới |
| `classId` | UUID | — | Không được thay đổi nếu khác stored class |
| `topic` | String | `@NotBlank` | Chủ đề mới |
| `gradingStrategy` | GradingStrategy | — | Chiến lược mới |
| `dockerComposeTemplate` | String | — | Template mới |
| `dockerComposePort` | Integer | — | Cổng mới |
| `startupTimeoutMs` | Integer | — | Timeout khởi động mới |
| `executionTimeoutMs` | Integer | — | Timeout thực thi mới |
| `maxMemoryMb` | Integer | — | Bộ nhớ mới |
| `maxCpu` | Double | — | CPU mới |

### 2.3 `AssignmentResponse` (dto/response)
DTO dữ liệu của bài tập; trên wire thường nằm trong trường `data` của `ApiResponse` do `FormatRestResponse`.

| Trường | Kiểu | Mô tả |
|--------|------|-------|
| `id` | UUID | ID bài tập |
| `ownerId` | UUID | ID giảng viên sở hữu |
| `classId` | UUID | ID lớp (null nếu PRACTICE) |
| `title` | String | Tên bài tập |
| `description` | String | Mô tả |
| `purpose` | String | GRADED / PRACTICE |
| `topic` | String | Chủ đề |
| `gradingStrategy` | String | Chiến lược chấm điểm |
| `dockerComposeTemplate` | String | Template compose |
| `dockerComposePort` | Integer | Cổng container |
| `startupTimeoutMs` | Integer | Timeout khởi động |
| `executionTimeoutMs` | Integer | Timeout thực thi |
| `maxMemoryMb` | Integer | Giới hạn RAM |
| `maxCpu` | Double | Giới hạn CPU |
| `published` | Boolean | Đã xuất bản hay chưa |
| `createdAt` | OffsetDateTime | Thời điểm tạo |
| `updatedAt` | OffsetDateTime | Thời điểm cập nhật lần cuối |

---

## 3. Chi tiết từng hàm

### 3.1 `create` — Tạo bài tập mới

**Vị trí:** `AssignmentController.create(...)` → `AssignmentService.create(...)`

**Endpoint:** `POST /api/v1/assignments`

**Header đầu vào:**
- `X-User-Id`: ID giảng viên (String, mặc định `"anonymous"`)

**Request body:** `CreateAssignmentRequest`

**Luồng xử lý (Controller → Service):**

1. **Controller:** Nhận `ownerId` từ header `X-User-Id`, chuyển đổi sang `UUID`. Gọi `assignmentService.create(UUID.fromString(ownerId), request)`. Trả về `ResponseEntity` status `201 CREATED` kèm `AssignmentResponse`.
2. **Service `create`:**
   - Xác định `purpose`: nếu request null thì mặc định `GRADED`.
   - Xác định `classId` và `topic` (trim khoảng trắng).
   - **Kiểm tra GRADED:** nếu `purpose == GRADED` và `classId == null` → ném `BadRequestException("classId is required for GRADED assignments")`. Nếu có `classId` → gọi `requireOwnedClass(ownerId, classId)` để kiểm tra lớp tồn tại và thuộc về giảng viên.
   - **Kiểm tra PRACTICE:** nếu `purpose != GRADED` và `classId != null` → ném `BadRequestException("classId must be null for PRACTICE assignments")`. Điều này giữ ranh giới giữa bài chấm điểm và bài tự luyện bất biến.
   - **Kiểm tra trùng tiêu đề (Review: 2026-12-12 — đổi scope theo yêu cầu người dùng):** trùng tên chỉ bị chặn trong phạm vi của nó, không còn chặn chung cho tất cả các lớp của giảng viên:
     - `GRADED` (có lớp): gọi `assignmentRepository.existsByClassIdAndTitleIgnoreCaseAndPurpose(classId, title, GRADED)` — chỉ trùng khi **cùng lớp** đã có bài cùng tên; hai lớp khác nhau được dùng trùng tên.
     - `PRACTICE` (không thuộc lớp): gọi `assignmentRepository.existsByOwnerIdAndTitleIgnoreCaseAndPurpose(ownerId, title, PRACTICE)` — duy nhất trong thư viện tự luyện của giảng viên.
     - Nếu trùng → `BadRequestException`: GRADED → `"Assignment '<title>' already exists in this class"`; PRACTICE → `"Practice exercise '<title>' already exists"`.
   - **Kiểm tra strategi:** gọi `validateStrategy(strategy, template)`. Nếu `LECTURER_DOCKER_COMPOSE` và template rỗng → ném `BadRequestException`.
   - **Lưu:** xây dựng `Assignment` entity với `published = false`, lưu qua `assignmentRepository.save(...)`, log thông tin.
   - **Trả về:** `assignmentMapper.toResponse(assignment)`.

**Ví dụ request:**
```http
POST /api/v1/assignments
X-User-Id: 2be57808-9203-4150-8f29-19aecbe9f725
Content-Type: application/json

{
  "title": "Bài kiểm tra CRUD quản lý sinh viên",
  "description": "Bài kiểm tra CRUD cơ bản cho API quản lý sinh viên",
  "classId": "03310ff7-b94f-423a-abf2-6332331c9471",
  "purpose": "GRADED",
  "topic": "quản lý sinh viên",
  "gradingStrategy": "STUDENT_DOCKER_COMPOSE",
  "dockerComposePort": 8080,
  "startupTimeoutMs": 60000,
  "executionTimeoutMs": 300000,
  "maxMemoryMb": 256,
  "maxCpu": 0.5
}
```

**Ví dụ phần `data` trong response 201 (đối tượng `AssignmentResponse`; envelope được giải thích ở [`format-rest-response.md`](format-rest-response.md)):**
```json
{
  "id": "16cebadb-2485-4494-be5b-7f6641887559",
  "ownerId": "2be57808-9203-4150-8f29-19aecbe9f725",
  "classId": "03310ff7-b94f-423a-abf2-6332331c9471",
  "title": "Bài kiểm tra CRUD quản lý sinh viên",
  "description": "Bài kiểm tra CRUD cơ bản cho API quản lý sinh viên",
  "purpose": "GRADED",
  "topic": "quản lý sinh viên",
  "gradingStrategy": "STUDENT_DOCKER_COMPOSE",
  "dockerComposePort": 8080,
  "startupTimeoutMs": 60000,
  "executionTimeoutMs": 300000,
  "maxMemoryMb": 256,
  "maxCpu": 0.5,
  "published": false,
  "createdAt": "2026-11-01T03:15:35.384324Z",
  "updatedAt": "2026-11-01T03:15:35.384337Z"
}
```

**Mã lỗi có thể xảy ra:**
- `400 BadRequestException`: `classId` bắt buộc cho GRADED, `classId` phải null cho PRACTICE, tiêu đề đã tồn tại, dockerComposeTemplate thiếu cho LECTURER_DOCKER_COMPOSE, validation `@NotBlank`, `@NotNull`, range.
- `404 ResourceNotFoundException`: `classId` không tìm thấy hoặc không thuộc về giảng viên.
- `401/403`: nếu không có quyền LECTURER hoặc header auth lỗi (xử lý trước bởi Spring Security).

---

### 3.2 `listMine` — Lấy danh sách bài tập của mình

**Vị trí:** `AssignmentController.listMine(...)` → `AssignmentService.listMine(...)`

**Endpoint:** `GET /api/v1/assignments`

**Query params:**
| Param | Kiểu | Bắt buộc | Mặc định | Mô tả |
|-------|------|----------|----------|-------|
| `classId` | UUID | — | null | Lọc theo lớp |
| `purpose` | AssignmentPurpose | — | null | Lọc GRADED / PRACTICE |
| `topic` | String | — | null | Lọc chính xác chủ đề (không phân biệt hoa thường) |
| `published` | Boolean | — | null | Lọc theo trạng thái xuất bản |
| `search` | String | — | null | Tìm kiếm trong tiêu đề hoặc chủ đề (chứa chuỗi, không phân biệt hoa thường) |
| `page` | int | — | 0 | Trang (0-based) |
| `size` | int | — | 20 | Kích thước trang |

**Header đầu vào:** `X-User-Id` (giảng viên sở hữu)

**Luồng xử lý:**
1. Controller tạo `Pageable` từ `page` và `size` (`PageRequest.of(page, size)`).
2. Gọi `assignmentService.listMine(ownerId, classId, purpose, topic, published, search, pageable)`.
3. Service trim `search` và `topic` nếu có. Gọi `assignmentRepository.findMine(ownerId, classId, purpose, topic, published, search, pageable)`.
4. Map từng `Assignment` sang `AssignmentResponse` qua `assignmentMapper::toResponse`, trả về `Page<AssignmentResponse>`.

**Ví dụ request:**
```http
GET /api/v1/assignments?classId=03310ff7-b94f-423a-abf2-6332331c9471&purpose=GRADED&search=CRUD&page=0&size=20
X-User-Id: 2be57808-9203-4150-8f29-19aecbe9f725
```

**Ví dụ response 200 (excerpt: `result[0]` chỉ hiển thị một số field của `AssignmentResponse`):**
```json
{
  "status": 200,
  "message": "Success",
  "data": {
    "meta": { "page": 0, "pageSize": 20, "pages": 1, "total": 1 },
    "result": [
      {
        "id": "16cebadb-2485-4494-be5b-7f6641887559",
        "ownerId": "2be57808-9203-4150-8f29-19aecbe9f725",
        "classId": "03310ff7-b94f-423a-abf2-6332331c9471",
        "title": "Bài kiểm tra CRUD quản lý sinh viên",
        "topic": "quản lý sinh viên",
        "purpose": "GRADED",
        "published": false
      }
    ]
  }
}
```

---

### 3.3 `listTopics` — Lấy danh sách chủ đề phân biệt

**Vị trí:** `AssignmentController.listTopics(...)` → `AssignmentService.listTopics(...)`

**Endpoint:** `GET /api/v1/assignments/topics`

**Query params:**
- `purpose` (AssignmentPurpose, bắt buộc): lọc chủ đề theo loại bài tập.

**Header đầu vào:** `X-User-Id`

**Luồng xử lý:**
1. Controller gọi `assignmentService.listTopics(UUID.fromString(ownerId), purpose)`.
2. Service gọi `assignmentRepository.findDistinctTopics(ownerId, purpose)`.
3. Trả về `List<String>` các chủ đề phân biệt, dùng cho bộ lọc topic ở FE.

**Ví dụ request:**
```http
GET /api/v1/assignments/topics?purpose=GRADED
X-User-Id: 2be57808-9203-4150-8f29-19aecbe9f725
```

**Ví dụ response 200 (danh sách nằm trong `data`; message mặc định):**
```json
{
  "status": 200,
  "message": "Success",
  "data": ["quản lý sinh viên", "CRUD cơ bản", "Xử lý lỗi", "Extract & biến"]
}
```

---

### 3.4 `getById` — Xem chi tiết bài tập

**Vị trí:** `AssignmentController.getById(...)` → `AssignmentService.getById(...)`

**Endpoint:** `GET /api/v1/assignments/{id}`

**Path variable:** `id` (UUID)

**Header đầu vào:** `X-User-Id`

**Luồng xử lý:**
1. Controller gọi `assignmentService.getById(id, UUID.fromString(ownerId))`.
2. Service gọi `requireOwnedAssignment(id, ownerId)`: truy vấn `assignmentRepository.findByIdAndOwnerId(id, ownerId)`. Nếu không tìm thấy → ném `ResourceNotFoundException("Assignment not found: " + id)`.
3. Map sang `AssignmentResponse` qua `assignmentMapper.toResponse`, trả về.

**Ví dụ request:**
```http
GET /api/v1/assignments/16cebadb-2485-4494-be5b-7f6641887559
X-User-Id: 2be57808-9203-4150-8f29-19aecbe9f725
```

**Ví dụ response (200):** `data` là `AssignmentResponse` như mục 3.1; toàn body được bọc trong `ApiResponse` với message mặc định `Success`.

**Mã lỗi:**
- `404`: bài tập không tồn tại hoặc không thuộc về giảng viên gọi.

---

### 3.5 `update` — Cập nhật bài tập

**Vị trí:** `AssignmentController.update(...)` → `AssignmentService.update(...)`

**Endpoint:** `PUT /api/v1/assignments/{id}`

**Path variable:** `id` (UUID)

**Header đầu vào:** `X-User-Id`

**Request body:** `UpdateAssignmentRequest`

**Luồng xử lý (Service `update`):**

1. Gọi `requireOwnedAssignment(id, ownerId)` để lấy assignment hiện tại. Nếu không tìm thấy → `ResourceNotFoundException`.
2. **Kiểm tra immutability của classId:** nếu request cung cấp `classId` và khác với `assignment.getClassId()` đã lưu → ném `BadRequestException("class_id cannot be changed after creation")`. ClassId không bao giờ thay đổi sau khi tạo, để không làm hỏng ranh giới class/practice và không mồ côni điểm số/kết quả.
3. **Kiểm tra strategi:** gọi `validateStrategy()` với strategi mới (hoặc giữ 전략 cũ nếu request null) và template mới (hoặc cũ).
4. **Kiểm tra trùng tiêu đề (Review: 2026-12-12 — scope như create):** GRADED → `assignmentRepository.existsByClassIdAndTitleIgnoreCaseAndPurposeAndIdNot(classId, title, GRADED, id)`; PRACTICE → `assignmentRepository.existsByOwnerIdAndTitleIgnoreCaseAndPurposeAndIdNot(ownerId, title, PRACTICE, id)`. Nếu trùng (trừ bản hiện tại) → `BadRequestException` với message như create.
5. **Cập nhật các trường:** title (trim), topic (trim, bắt buộc không blank, legacy backfill 'Chung'), description (giữ cũ nếu request null), gradingStrategy, dockerComposeTemplate, dockerComposePort, startupTimeoutMs, executionTimeoutMs, maxMemoryMb, maxCpu — chỉ set khi request cung cấp non-null.
6. Lưu qua `assignmentRepository.save(assignment)`, log, trả về `AssignmentResponse`.

**Ví dụ request:**
```http
PUT /api/v1/assignments/16cebadb-2485-4494-be5b-7f6641887559
X-User-Id: 2be57808-9203-4150-8f29-19aecbe9f725
Content-Type: application/json

{
  "title": "Bài kiểm tra CRUD quản lý sinh viên (cập nhật)",
  "topic": "quản lý sinh viên",
  "executionTimeoutMs": 600000
}
```

**Ví dụ response (200):** `data` là `AssignmentResponse` với các giá trị mới; envelope dùng message `Assignment updated`.

**Mã lỗi:**
- `400`: classId không được thay đổi, tiêu đề trùng, validation lỗi.
- `404`: bài tập không tìm thấy.

---

### 3.6 `delete` — Xóa mềm bài tập

**Vị trí:** `AssignmentController.delete(...)` → `AssignmentService.delete(...)`

**Endpoint:** `DELETE /api/v1/assignments/{id}`

**Path variable:** `id` (UUID)

**Header đầu vào:** `X-User-Id`

**Luồng xử lý (Service `delete`):**
1. Gọi `requireOwnedAssignment(id, ownerId)`. Nếu không tìm thấy → `ResourceNotFoundException`.
2. Gán `assignment.setDeletedAt(OffsetDateTime.now())` — soft-delete, không xóa vật lý.
3. Lưu qua `assignmentRepository.save(assignment)`.
4. Log `"Assignment soft-deleted: id=..., title=..."`.
5. Controller trả về `ResponseEntity.ok().build()` (200 OK, không body).

**Ví dụ request:**
```http
DELETE /api/v1/assignments/16cebadb-2485-4494-be5b-7f6641887559
X-User-Id: 2be57808-9203-4150-8f29-19aecbe9f725
```

**Ví dụ response (200):** Rỗng (không body).

---

### 3.7 `publish` — Xuất bản bài tập

**Vị trí:** `AssignmentController.publish(...)` → `AssignmentService.publish(...)`

**Endpoint:** `POST /api/v1/assignments/{id}/publish`

**Path variable:** `id` (UUID)

**Header đầu vào:** `X-User-Id`

**Luồng xử lý (Service `publish`):**
1. Gọi `requireOwnedAssignment(id, ownerId)`. Nếu không tìm thấy → `ResourceNotFoundException`.
2. Nếu `published` chưa true → gán `true`, lưu qua repository, log `"Assignment published: id=..., title=..."`.
3. Nếu đã true rồi → log `"Assignment already published: id=..."`, không thay đổi gì.
4. Trả về `AssignmentResponse` đã map.

**Ví dụ request:**
```http
POST /api/v1/assignments/16cebadb-2485-4494-be5b-7f6641887559/publish
X-User-Id: 2be57808-9203-4150-8f29-19aecbe9f725
```

**Ví dụ response (200):** `data` là `AssignmentResponse` với `published = true`; envelope dùng message `Assignment published`.

---

### 3.8 Chú giải câu lệnh trong `AssignmentController`

Các bảng dưới đây theo đúng thứ tự thực thi trong `AssignmentController.java`; annotation được giải thích cùng method, không tách import/ngoặc/dòng trống. Lưu ý return type Java chưa phải toàn bộ wire body: `FormatRestResponse` bọc response thành công thông thường trong `ApiResponse`, và chuyển `Page` thành `data.meta` + `data.result` (xem [`format-rest-response.md`](format-rest-response.md)).

#### Khai báo lớp và `create`

| Câu lệnh | Ý nghĩa |
|---|---|
| `@Slf4j`, `@RestController`, `@RequestMapping("/api/v1/assignments")` | Sinh logger, đăng ký MVC controller và prefix route. |
| `@RequiredArgsConstructor` + `private final AssignmentService assignmentService` | Lombok tạo constructor cần thiết; Spring inject service. |
| `@PreAuthorize("hasRole('LECTURER')")` | Spring Security kiểm tra role trước khi gọi handler. |
| `@PostMapping` | Gắn method với POST trên prefix lớp. |
| `@ApiMessage("Assignment created")` | Cung cấp message cho `FormatRestResponse`; body thành công trên wire có `message` này. |
| `@RequestHeader(... defaultValue = "anonymous") String ownerId` | Bind header; nếu vắng mặt gán chuỗi `anonymous`. Sau đó `UUID.fromString` sẽ không parse được chuỗi mặc định và ném `IllegalArgumentException`, được global handler map 400; default không có nghĩa anonymous được chấp nhận. |
| `@Valid @RequestBody CreateAssignmentRequest request` | Deserialize JSON rồi chạy Bean Validation trước handler; lỗi field được GlobalExceptionHandler chuẩn hóa. |
| `UUID.fromString(ownerId)` | Chuyển header thành UUID; chuỗi sai format dừng trước service. |
| `assignmentService.create(...)` | Gọi nghiệp vụ; nếu ném exception thì không tạo response success. |
| `ResponseEntity.status(CREATED).body(...)` | Chỉ khi service trả thành công mới tạo HTTP 201 cùng DTO; advice sau đó bọc body JSON. |

#### `listMine`

| Câu lệnh | Ý nghĩa |
|---|---|
| `@PreAuthorize` + `@GetMapping` | Yêu cầu role LECTURER và ánh xạ GET collection. |
| Các `@RequestParam(required=false)` | Bind bộ lọc optional `classId`, `purpose`, `topic`, `published`, `search`; Spring convert UUID/enum/Boolean trước khi method chạy. |
| `page=0`, `size=20` | Cấp default khi query param vắng mặt; giá trị được chuyển vào `PageRequest`. |
| `Pageable pageable = PageRequest.of(page, size)` | Tạo phân trang; page âm hoặc size không hợp lệ bị `PageRequest` từ chối trước khi gọi service. |
| `UUID.fromString(ownerId)` | Chuyển header identity; default `anonymous` cũng gây lỗi UUID thay vì tạo truy vấn anonymous. |
| `assignmentService.listMine(..., pageable)` | Gửi owner, mọi filter và Pageable theo thứ tự tham số của service. |
| `ResponseEntity.ok(...)` | Trả HTTP 200; `FormatRestResponse` biến Page thành envelope pagination ở wire. |

#### `listTopics`

| Câu lệnh | Ý nghĩa |
|---|---|
| `@GetMapping("/topics")` | Đăng ký GET endpoint cụ thể; route này đứng trước/không bị hiểu là `{id}` vì `@GetMapping` khai path tĩnh. |
| `@RequestParam AssignmentPurpose purpose` | Query param bắt buộc; thiếu hoặc enum sai bị Spring binding từ chối. |
| `UUID.fromString(ownerId)` | Chuyển header thành UUID trước khi gọi service. |
| `assignmentService.listTopics(ownerId, purpose)` | Đọc topic phân biệt trong phạm vi owner và purpose. |
| `ResponseEntity.ok(...)` | HTTP 200; list được advice bọc vào `ApiResponse.data`. Vì không có `@ApiMessage`, message mặc định `Success`. |

#### `getById`

| Câu lệnh | Ý nghĩa |
|---|---|
| `@GetMapping("/{id}")` | Ánh xạ GET một resource theo UUID path. |
| `@PathVariable UUID id` | Spring convert path segment; UUID không hợp lệ bị từ chối trước handler. |
| `UUID.fromString(ownerId)` | Parse header identity. |
| `assignmentService.getById(id, ownerId)` | Service thực hiện owner-scoped lookup và mapping. |
| `ResponseEntity.ok(...)` | Trả HTTP 200 cùng body success; advice áp dụng message mặc định `Success`. |

#### `update`

| Câu lệnh | Ý nghĩa |
|---|---|
| `@PutMapping("/{id}")` | Ánh xạ PUT resource theo id. |
| `@ApiMessage("Assignment updated")` | Chọn message trên envelope response. |
| `@Valid @RequestBody UpdateAssignmentRequest request` | Deserialize và validate DTO trước khi gọi service. |
| `UUID.fromString(ownerId)` | Chuyển header; chuỗi không hợp lệ dừng tại đây. |
| `assignmentService.update(id, ownerId, request)` | Gọi luồng kiểm tra sở hữu/bất biến/cập nhật; exception được GlobalExceptionHandler xử lý. |
| `ResponseEntity.ok(...)` | HTTP 200 khi service thành công; response advice bọc DTO. |

#### `delete`

| Câu lệnh | Ý nghĩa |
|---|---|
| `@DeleteMapping("/{id}")`, `@ApiMessage("Assignment deleted")` | Ánh xạ DELETE và gắn message dùng nếu response advice tạo envelope cho body. |
| `assignmentService.delete(id, UUID.fromString(ownerId))` | Parse owner rồi chạy soft-delete ở service; nếu exception, dòng return không chạy. |
| `return ResponseEntity.ok().build()` | Controller tạo status 200, không truyền body. Không tự kết luận wire body có/không có envelope cho null; `ResponseBodyAdvice` là nơi quyết định body nếu Spring gọi advice với null. |

#### `publish`

| Câu lệnh | Ý nghĩa |
|---|---|
| `@PostMapping("/{id}/publish")` + `@ApiMessage("Assignment published")` | Gắn POST publish và message cho success envelope. |
| `UUID.fromString(ownerId)` | Parse identity từ header. |
| `assignmentService.publish(id, ownerId)` | Gọi nghiệp vụ xuất bản; service trả response cả khi đã published trước đó. |
| `ResponseEntity.ok(...)` | HTTP 200 cùng DTO; advice bọc DTO và dùng message annotation. |

## 4. Các hàm helper private trong AssignmentService

### 4.1 `requireOwnedClass(UUID ownerId, UUID classId)`
- **Input:** ownerId, classId.
- **Output:** `CourseClass` nếu tìm thấy.
- **Làm gì:** Truy vấn `courseClassRepository.findByIdAndOwnerId(classId, ownerId)`. Nếu null → ném `ResourceNotFoundException("Class not found: " + classId)`. Dùng để đảm bảo giảng viên chỉ tạo bài GRADED cho lớp sở hữu.

### 4.2 `requireOwnedAssignment(UUID id, UUID ownerId)`
- **Input:** id bài tập, ownerId.
- **Output:** `Assignment` nếu tìm thấy.
- **Làm gì:** Truy vấn `assignmentRepository.findByIdAndOwnerId(id, ownerId)`. Nếu null → ném `ResourceNotFoundException("Assignment not found: " + id)`. Dùng ở tất cả endpoint đọc/ghi chi tiết để kiểm soát sở hữu.

### 4.3 `validateStrategy(GradingStrategy strategy, String template)`
- **Input:** strategi chấm điểm, template docker-compose.
- **Output:** void.
- **Làm gì:** Nếu strategi là `LECTURER_DOCKER_COMPOSE` và template rỗng/null → ném `BadRequestException("dockerComposeTemplate is required for LECTURER_DOCKER_COMPOSE strategy")`.

---

## 5. Mã lỗi tóm tắt

| Mã | Nguyên nhân | Ném từ |
|----|-------------|--------|
| 400 | Validation `@NotBlank`, `@NotNull`, range (`@Min`, `@Max`, `@DecimalMin`, `@DecimalMax`) | Spring Validation / controller |
| 400 | `classId` bắt buộc cho GRADED / phải null cho PRACTICE | `AssignmentService.create` |
| 400 | Tiêu đề đã tồn tại (owner-scoped) | `AssignmentService.create`, `update` |
| 400 | `dockerComposeTemplate` thiếu cho LECTURER_DOCKER_COMPOSE | `AssignmentService.validateStrategy` |
| 400 | Không thể đổi `classId` sau khi tạo | `AssignmentService.update` |
| 404 | Lớp không tìm thấy / không thuộc giảng viên | `AssignmentService.requireOwnedClass` |
| 404 | Bài tập không tìm thấy / không thuộc giảng viên | `AssignmentService.requireOwnedAssignment` |
| 401/403 | Không có quyền LECTURER / auth lỗi | Spring Security (`@PreAuthorize`) |

---

## 6. Luồng dữ liệu từ đầu đến cuối (ví dụ tạo bài)

```
Giảng viên (FE)
   │ POST /api/v1/assignments + body CreateAssignmentRequest + header X-User-Id
   ▼
Gateway (xác thực JWT, stamps X-User-Id từ token)
   │
   ▼
course-service: AssignmentController.create()
   │ 1. Chuyển ownerId String → UUID
   │ 2. Gọi AssignmentService.create(ownerId, request)
   ▼
AssignmentService.create()
   │ 3. Xác định purpose, classId, topic (trim)
   │ 4. Nếu GRADED: requireOwnedClass → kiểm tra lớp tồn tại & sở hữu
   │ 5. Kiểm tra trùng tiêu đề (GRADED: theo lớp · PRACTICE: theo owner)
   │ 6. validateStrategy
   │ 7. Tạo Assignment entity (published=false), lưu repository
   │ 8. Map → AssignmentResponse
   ▼
AssignmentController.create()
   │ 9. Trả về ResponseEntity 201 CREATED + AssignmentResponse
   ▼
Gateway → FE nhận JSON bài tập vừa tạo
```

---

**Tầng service (từng hàm, từng map, bất biến dữ liệu):** xem [`assignment-service.md`](assignment-service.md).

*Tài liệu này được đối chiếu với source hiện tại.*
