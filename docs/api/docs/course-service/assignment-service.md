# AssignmentService — bài tập & publish (course-service)

Bổ sung cho `assignment-controller.md`. Tài liệu mô tả từng hàm, từng map DTO ↔ entity, các bất biến
(immutable) và ảnh hưởng của `publish` tới điểm `EXERCISE`.

- Lớp: `course-service/service/AssignmentService.java`
- Mapper: `course-service/mapper/AssignmentMapper.java` (MapStruct, `componentModel = "spring"`)
- Bảng DB: `assignments` (soft-delete), `course_classes`
- Controller: `AssignmentController` (`/api/v1/assignments`), `StudentAssignmentController` (đọc phía sinh viên)

---

## 1. Hai loại bài tập

| `purpose` | `classId` | Ai thấy | Vào điểm lớp? |
|---|---|---|---|
| `GRADED` | **bắt buộc**, lớp phải thuộc giảng viên | sinh viên trong lớp (sau khi publish) | **có** — nguồn của thành phần `EXERCISE` |
| `PRACTICE` | **bắt buộc null** | mọi sinh viên (sau khi publish), không cần enrollment | không |

Ranh giới này được chốt **lúc tạo** và không đổi được về sau (`class_id cannot be changed after creation`).

---

## 2. Bảng tổng hợp hàm

| Hàm | Input | Output | Ghi chú |
|---|---|---|---|
| `create(ownerId, CreateAssignmentRequest)` | UUID + DTO | `AssignmentResponse` | `@Transactional`, `published=false` |
| `listMine(ownerId, classId, purpose, topic, published, search, pageable)` | 7 tham số | `Page<AssignmentResponse>` | ủy quyền cho repository |
| `listTopics(ownerId, purpose)` | 2 tham số | `List<String>` | topic distinct |
| `getById(id, ownerId)` | 2 UUID | `AssignmentResponse` | 404 nếu không sở hữu |
| `update(id, ownerId, UpdateAssignmentRequest)` | 2 UUID + DTO | `AssignmentResponse` | partial update |
| `delete(id, ownerId)` | 2 UUID | `void` | soft-delete |
| `publish(id, ownerId)` | 2 UUID | `AssignmentResponse` | idempotent |

Helper private: `requireOwnedClass`, `requireOwnedAssignment`, `validateStrategy`.

---

## 3. Chi tiết từng hàm

### 3.1 `create(UUID ownerId, CreateAssignmentRequest request)`

Input (`CreateAssignmentRequest`, tất cả field + ràng buộc):

| Trường | Kiểu | Bắt buộc | Mặc định | Ràng buộc |
|---|---|---|---|---|
| `title` | String | ✔ `@NotBlank` | — | duy nhất theo owner, không phân biệt hoa/thường |
| `description` | String | ✖ | null | |
| `classId` | UUID | tuỳ `purpose` | null | `GRADED`: bắt buộc + phải thuộc owner; `PRACTICE`: phải null |
| `purpose` | `AssignmentPurpose` | ✖ | `GRADED` | `GRADED` / `PRACTICE` |
| `topic` | String | ✔ `@NotBlank` | — | `trim()`; null nếu rỗng |
| `gradingStrategy` | `GradingStrategy` | ✖ | `STUDENT_DOCKER_COMPOSE` | `STUDENT_DOCKER_COMPOSE` / `LECTURER_DOCKER_COMPOSE` |
| `dockerComposeTemplate` | String | điều kiện | null | bắt buộc khi strategy = `LECTURER_DOCKER_COMPOSE` |
| `dockerComposePort` | Integer | ✖ | `8080` | `@NotNull @Min(1) @Max(65535)` |
| `startupTimeoutMs` | Integer | ✖ | `60000` | `@NotNull @Min(1)` |
| `executionTimeoutMs` | Integer | ✖ | `300000` | `@NotNull @Min(1)` |
| `maxMemoryMb` | Integer | ✖ | `256` | `@NotNull @Min(64)` |
| `maxCpu` | Double | ✖ | `0.5` | `@NotNull @DecimalMin("0.1") @DecimalMax("16.0")` |

Thứ tự kiểm tra (giữ nguyên để thông điệp lỗi khớp tài liệu):

```
1. purpose rỗng → GRADED
2. nếu GRADED:   classId == null            → 400 "classId is required for GRADED assignments"
                 requireOwnedClass(...)      → 404 "Class not found: {classId}"
   nếu PRACTICE: classId != null            → 400 "classId must be null for PRACTICE assignments"
3. title = trim(title)
   existsByOwnerIdAndTitleIgnoreCase(owner,title) → 400 "Assignment '{title}' already exists"
4. validateStrategy(strategy, template)
   LECTURER_DOCKER_COMPOSE && template rỗng  → 400 "dockerComposeTemplate is required for LECTURER_DOCKER_COMPOSE strategy"
5. save(...) với published = false
```

Lưu ý: `title` duy nhất trên **toàn bộ bài của một giảng viên**, không phải theo lớp — nên không thể
đặt trùng tên cho một bài `GRADED` và một bài `PRACTICE`.

### 3.2 `listMine(...)`

Không xử lý nghiệp vụ, chỉ chuẩn hoá đầu vào rồi gọi
`assignmentRepository.findMine(ownerId, classId, purpose, topic, published, search, pageable)`:

| Tham số | Chuẩn hoá |
|---|---|
| `search` | trim; rỗng → `null` (không lọc) |
| `topic` | trim; rỗng → `null` |
| `classId`, `purpose`, `published` | truyền nguyên (null = không lọc) |

Output: `Page<AssignmentResponse>` (đã bọc `ResultPaginationDTO` ở tầng response advice).

### 3.3 `listTopics(ownerId, purpose)`

`findDistinctTopics(ownerId, purpose)` → danh sách `String` đã distinct, dùng cho bộ lọc topic ở FE.
`purpose` null = gộp cả hai loại.

### 3.4 `getById(id, ownerId)`

`requireOwnedAssignment` → map. 404 khi bài không tồn tại **hoặc** của giảng viên khác (không phân biệt).

### 3.5 `update(id, ownerId, UpdateAssignmentRequest)`

| Trường | Kiểu | Bắt buộc | Nếu null | Nếu có giá trị |
|---|---|---|---|---|
| `title` | String | ✔ `@NotBlank` | — (400 từ validation) | `trim()` rồi đổi; kiểm tra trùng (trừ chính nó) |
| `description` | String | ✖ | giữ nguyên | thay |
| `classId` | UUID | giữ nguyên | chỉ chấp nhận **đúng giá trị cũ**; khác → 400 `class_id cannot be changed after creation` |
| `topic` | String ✔ `@NotBlank` | — (400 từ validation) | trim + thay |
| `gradingStrategy` | enum | giữ nguyên | thay |
| `dockerComposeTemplate` | String | giữ nguyên | thay |
| `dockerComposePort` `@Min(1) @Max(65535)` | Integer | giữ nguyên | thay |
| `startupTimeoutMs` | Integer | giữ nguyên | thay |
| `executionTimeoutMs` | Integer | giữ nguyên | thay |
| `maxMemoryMb` | Integer | giữ nguyên | thay |
| `maxCpu` `@DecimalMin(0.1) @DecimalMax(16.0)` | Double | giữ nguyên | thay |

`validateStrategy` chạy trên **giá trị hiệu lực** (request nếu có, ngược lại giá trị đang lưu), nên
không thể "lách" bằng cách đổi strategy mà bỏ trống template.

### 3.6 `delete(id, ownerId)`

Soft-delete: set `deletedAt = now`, lưu. Không xoá plan/step/result (chúng vẫn còn nhưng không truy vấn
được qua assignment đã xoá). Service trả `void`; controller hiện tạo `ResponseEntity.ok().build()` nên status được controller tạo là 200, không phải 204. Wire body có thể chịu ảnh hưởng của `FormatRestResponse` khi body null; không khẳng định body rỗng nếu chưa kiểm tra runtime.

### 3.7 `publish(id, ownerId)` — quan trọng cho tính điểm

```
requireOwnedAssignment
if published != true:
    published = true; save; log "Assignment published"
else:
    log "Assignment already published"      // idempotent, không lỗi
return AssignmentResponse
```

Ảnh hưởng dây chuyền:

| Hệ quả | Ở đâu |
|---|---|
| Sinh viên thấy bài trong `GET /api/v1/student/assignments` | course-service |
| Bài `GRADED` bắt đầu được tính vào `EXERCISE` | `ScoreService.computeExercise` — chỉ lấy `published = true` |
| Bài `PRACTICE` xuất hiện cho mọi sinh viên (không cần enrollment) | student query |
| `internalExists` trả `true` cho executor | `TestPlanService.internalExists` |

Vì vậy một bài `GRADED` còn draft **không** kéo điểm `EXERCISE` của cả lớp xuống 0 — đây là lý do có
điều kiện `published = true` trong cả ba chỗ (single read, transcript, batch).

---

## 4. Map `Assignment` ↔ `AssignmentResponse` (AssignmentMapper)

MapStruct map theo tên; các trường enum được đổi sang `String`:

| Entity `Assignment` | DTO `AssignmentResponse` | Quy tắc |
|---|---|---|
| `id` | `id` | |
| `ownerId` | `ownerId` | |
| `classId` | `classId` | null với `PRACTICE` |
| `title` | `title` | |
| `description` | `description` | |
| `purpose` (`AssignmentPurpose`) | `purpose` (String) | `GRADED` / `PRACTICE` |
| `topic` | `topic` | |
| `gradingStrategy` (`GradingStrategy`) | `gradingStrategy` (String) | enum name |
| `dockerComposeTemplate` | `dockerComposeTemplate` | |
| `dockerComposePort` | `dockerComposePort` | |
| `startupTimeoutMs` | `startupTimeoutMs` | |
| `executionTimeoutMs` | `executionTimeoutMs` | |
| `maxMemoryMb` | `maxMemoryMb` | |
| `maxCpu` | `maxCpu` | |
| `published` | `published` | |
| `createdAt`, `updatedAt` (`BaseEntity`) | `createdAt`, `updatedAt` | |
| `deletedAt` | — | không expose |

## 5. Map `CreateAssignmentRequest` → `Assignment` (thủ công trong `create`)

| Request | Entity | Quy tắc |
|---|---|---|
| `title` | `title` | `trim()` |
| `description` | `description` | nguyên văn |
| `classId` | `classId` | đã validate theo `purpose` |
| `purpose` | `purpose` | `null → GRADED` |
| `topic` | `topic` | `trim()`; rỗng → `null` |
| `gradingStrategy` | `gradingStrategy` | |
| `dockerComposeTemplate` | `dockerComposeTemplate` | |
| `dockerComposePort` | `dockerComposePort` | |
| `startupTimeoutMs` | `startupTimeoutMs` | |
| `executionTimeoutMs` | `executionTimeoutMs` | |
| `maxMemoryMb` | `maxMemoryMb` | |
| `maxCpu` | `maxCpu` | |
| — | `ownerId` | từ JWT (`X-User-Id`) |
| — | `published` | luôn `false` khi tạo |

---

## 6. Bảng lỗi

| HTTP | Điều kiện | Thông điệp |
|---|---|---|
| 400 | `GRADED` thiếu class | `classId is required for GRADED assignments` |
| 400 | `PRACTICE` có class | `classId must be null for PRACTICE assignments` |
| 400 | trùng title (create) | `Assignment '{title}' already exists` |
| 400 | trùng title (update) | `Assignment '{title}' already exists` |
| 400 | đổi class khi update | `class_id cannot be changed after creation` |
| 400 | thiếu template | `dockerComposeTemplate is required for LECTURER_DOCKER_COMPOSE strategy` |
| 400 | body sai kiểu/validation DTO | `ApiResponse`: message `Malformed request body` hoặc `Validation failed`; lỗi field được nối thành chuỗi trong field `error` (không phải `errors[]`) |
| 404 | không sở hữu / không tồn tại | `Assignment not found: {id}` |
| 404 | lớp không thuộc owner | `Class not found: {classId}` |
| 409 | vi phạm ràng buộc DB | `Resource already exists or violates a constraint` |

---

## 7. Luồng dữ liệu

```
POST /api/v1/assignments
  {title, description, classId, purpose:GRADED, topic, gradingStrategy, dockerComposePort, ...}
    → AssignmentController.create (ownerId từ JWT)
    → purpose mặc định GRADED
    → GRADED: requireOwnedClass | PRACTICE: classId phải null
    → title unique theo owner
    → validateStrategy
    → INSERT assignments (published=false, owner_id=sub)
    → 201; body thành công được `FormatRestResponse` bọc trong `ApiResponse.data`

PUT /api/v1/assignments/{id}/publish
    → AssignmentController.publish
    → requireOwnedAssignment
    → published=true (idempotent)
    → 200; body thành công nằm trong `ApiResponse.data`
    ↓  (hiệu lực)
    GET /api/v1/student/assignments        → sinh viên thấy bài
    ScoreService.computeExercise           → bài GRADED đã publish vào điểm EXERCISE
```

---

## 8. Walkthrough mã nguồn theo từng câu lệnh

Các bảng dưới đây theo đúng thứ tự các câu lệnh thực thi trong `AssignmentService.java`. Các lời gọi builder được tách theo field để có thể tra chính xác field nào đi từ request vào entity. Import, dấu ngoặc và dòng trống không mang thao tác runtime nên không tách riêng.

### 8.1 Helper `requireOwnedClass` và `requireOwnedAssignment`

| Câu lệnh | Tác dụng |
|---|---|
| `courseClassRepository.findByIdAndOwnerId(classId, ownerId)` | Truy vấn lớp đồng thời theo ID và owner; lớp của giảng viên khác được xem như không tìm thấy. |
| `.orElseThrow(() -> new ResourceNotFoundException("Class not found: " + classId))` | Trả entity nếu có; nếu Optional rỗng thì ném 404-domain exception với ID lớp. Supplier chỉ chạy ở nhánh rỗng. |
| `assignmentRepository.findByIdAndOwnerId(id, ownerId)` | Truy vấn bài theo ID và owner, giữ cùng ranh giới ownership cho mọi thao tác. |
| `.orElseThrow(() -> new ResourceNotFoundException("Assignment not found: " + id))` | Không phân biệt bài không tồn tại và bài thuộc owner khác; cả hai cùng thành not-found. |

### 8.2 Helper `validateStrategy`

1. Điều kiện `strategy == LECTURER_DOCKER_COMPOSE` chỉ bật kiểm tra template cho chiến lược compose do giảng viên cung cấp.
2. `!StringUtils.hasText(template)` xem `null`, chuỗi rỗng hoặc chỉ whitespace là thiếu nội dung.
3. Nếu cả hai vế đúng, ném `BadRequestException`; strategy khác hoặc template có nội dung thì method kết thúc bình thường.

### 8.3 `create(ownerId, request)`

| Câu lệnh/nhóm lệnh theo source | Ý nghĩa |
|---|---|
| `request.getPurpose() != null ? ... : GRADED` | Chọn purpose; null được chuẩn hóa thành `GRADED` trước mọi kiểm tra tiếp theo. |
| `UUID classId = request.getClassId()` | Lưu classId request vào biến cục bộ để dùng cho validate và entity. |
| `hasText(topic) ? topic.trim() : null` | Trim topic có chữ; null/rỗng/whitespace thành null. Bean Validation thường đã từ chối `@NotBlank`, nhưng service vẫn thực hiện chuẩn hóa riêng. |
| `if (purpose == GRADED)` | Chọn nhánh theo purpose hiệu lực. |
| `if (classId == null) throw BadRequestException(...)` | GRADED không có lớp thì dừng ngay; không query repository khác. |
| `requireOwnedClass(ownerId, classId)` | Khi GRADED có classId, yêu cầu lớp tồn tại và thuộc owner. Kết quả entity chỉ dùng để xác nhận điều kiện. |
| `else if (classId != null) throw ...` | Với purpose không phải GRADED (hiện enum còn PRACTICE), cấm gắn classId. |
| `String title = request.getTitle().trim()` | Chuẩn hóa tiêu đề trước khi kiểm tra uniqueness/lưu; source trông đợi validation controller đã loại null/blank. |
| `existsByOwnerIdAndTitleIgnoreCase(ownerId, title)` | Kiểm tra trùng trong toàn bộ bài của owner, không phân biệt hoa thường và không giới hạn theo class/purpose. |
| `log.warn(...)` rồi `throw BadRequestException(...)` | Nếu trùng, ghi chi tiết owner/title/purpose vào log rồi kết thúc create bằng lỗi 400; không gọi save. |
| `validateStrategy(request.getGradingStrategy(), request.getDockerComposeTemplate())` | Kiểm tra template theo strategy được request gửi; default strategy ở DTO/entity được dùng nếu request null. |
| `Assignment.builder()` và `.classId(classId)` | Bắt đầu entity mới và gán lớp đã validate (null hợp lệ cho PRACTICE). |
| `.ownerId(ownerId)` | Gán giảng viên từ identity do controller/gateway truyền, không lấy owner từ body. |
| `.title(title)`, `.description(request.getDescription())` | Gán tiêu đề đã trim và mô tả nguyên văn/null từ request. |
| `.purpose(purpose)`, `.topic(topic)` | Gán purpose đã default và topic đã trim/chuẩn hóa. |
| `.gradingStrategy(...)`, `.dockerComposeTemplate(...)` | Gán strategy/template; việc bắt buộc template đã được `validateStrategy` kiểm tra. |
| `.dockerComposePort(...)`, `.startupTimeoutMs(...)`, `.executionTimeoutMs(...)`, `.maxMemoryMb(...)`, `.maxCpu(...)` | Sao chép từng giới hạn thực thi từ DTO vào entity; range/null validation thuộc DTO/controller. |
| `.published(false).build()` | Bài mới luôn là draft dù client có cố gửi trạng thái publish (DTO tạo không nhận field này). |
| `assignmentRepository.save(...)` | Persist entity trong transaction; kết quả gán lại vào `assignment` để dùng ID/timestamp do persistence cung cấp. |
| `log.info(...)` | Ghi ID/title/class/purpose sau khi save thành công; không chạy nếu save ném lỗi. |
| `assignmentMapper.toResponse(assignment)` | Chuyển entity đã lưu sang DTO trả về; `deletedAt` không expose theo mapper. |

### 8.4 `listMine`, `listTopics`, `getById`

| Hàm và câu lệnh | Ý nghĩa |
|---|---|
| `listMine`: `hasText(search) ? search.trim() : null` | Trim chuỗi tìm kiếm; chuỗi rỗng thành null để repository không áp filter search. |
| `hasText(topic) ? topic.trim() : null` | Chuẩn hóa topic tương tự; classId/purpose/published/pageable được giữ nguyên. |
| `findMine(ownerId, classId, purpose, t, published, q, pageable)` | Ủy quyền lọc/phân trang cho repository; owner luôn là điều kiện đầu vào. |
| `.map(assignmentMapper::toResponse)` | Map từng row trong `Page` sang response, giữ metadata phân trang của Page. |
| `listTopics`: `findDistinctTopics(ownerId, purpose)` | Trả kết quả repository trực tiếp; purpose null (nếu caller truyền) nghĩa theo truy vấn lấy cả loại. |
| `getById`: `requireOwnedAssignment(id, ownerId)` | Lấy đúng entity owner-scoped hoặc ném not-found. |
| `assignmentMapper.toResponse(...)` | Chuyển entity tìm được sang DTO; không truy vấn thêm. |

### 8.5 `update(id, ownerId, request)`

| Câu lệnh/nhóm lệnh | Ý nghĩa |
|---|---|
| `Assignment assignment = requireOwnedAssignment(id, ownerId)` | Tải entity có quyền sở hữu trước khi sửa; không tìm thấy thì dừng toàn bộ update. |
| `request.getClassId() != null && !request.getClassId().equals(assignment.getClassId())` | Chỉ khi request có classId và khác giá trị lưu mới từ chối; null hoặc gửi lại đúng ID được chấp nhận. |
| `validateStrategy(effectiveStrategy, effectiveTemplate)` | Tính strategy/template hiệu lực bằng request nếu khác null, nếu không lấy giá trị cũ; validate cặp giá trị sau merge, tránh đổi strategy làm mất template bắt buộc. |
| `String title = request.getTitle().trim()` | Chuẩn hóa title trước uniqueness và set; DTO validation yêu cầu title không blank. |
| `existsByOwnerIdAndTitleIgnoreCaseAndIdNot(ownerId, title, id)` | Tìm bài khác cùng owner trùng title, loại trừ chính ID đang update. Nếu có thì ném 400 và chưa mutate entity. |
| Tính biến `strategy` từ request hoặc entity hiện có | Giữ strategy cũ nếu field request null; dùng giá trị hiệu lực này khi set. |
| `assignment.setTitle(title)` | Cập nhật title đã trim. |
| `setTopic(hasText(request.getTopic()) ? trim : null)` | Gán topic đã chuẩn hóa; nếu null/rỗng sẽ thành null trong service, dù DTO `@NotBlank` thông thường chặn request đó trước controller. |
| `setDescription(request != null ? request : old)` | Null nghĩa là giữ mô tả cũ; không có nhánh clear description bằng null trong cách merge này. |
| `if (request.getClassId() != null) setClassId(...)` | Gán lại chỉ khi có giá trị; trước đó đã đảm bảo giá trị này bằng classId cũ. |
| `setGradingStrategy(strategy)` | Ghi strategy hiệu lực, bao gồm strategy cũ khi request bỏ qua field. |
| `setDockerComposeTemplate(request != null ? request : old)` | Merge template; null giữ giá trị cũ. |
| Các `if (dockerComposePort/startupTimeoutMs/executionTimeoutMs/maxMemoryMb/maxCpu != null)` | Mỗi khối chỉ set field tương ứng khi request có giá trị; field khác không bị reset về default. |
| `log.info(...)` | Ghi nhận ID/title sau khi cập nhật in-memory; lưu phía dưới vẫn có thể thất bại. |
| `assignmentRepository.save(assignment)` | Persist thay đổi trong transaction. |
| `assignmentMapper.toResponse(saved)` | Chỉ map entity sau khi save thành công rồi return DTO. |

### 8.6 `delete(id, ownerId)` và `publish(id, ownerId)`

| Hàm/câu lệnh | Ý nghĩa |
|---|---|
| Delete: `requireOwnedAssignment(...)` | Kiểm tra row và owner trước side effect. |
| `assignment.setDeletedAt(OffsetDateTime.now())` | Đánh dấu thời điểm xóa mềm theo clock JVM; không gọi repository delete vật lý. |
| `assignmentRepository.save(assignment)` | Lưu cờ/timestamp xóa mềm trong transaction. |
| `log.info(...)` | Ghi log sau khi save; method return `void`. |
| Publish: `requireOwnedAssignment(...)` | Tải entity có kiểm tra owner. |
| `if (!Boolean.TRUE.equals(assignment.getPublished()))` | Xem null và false đều là chưa publish; chỉ true mới vào nhánh idempotent. |
| `assignment.setPublished(true)` | Chuyển trạng thái thành published. |
| `assignment = assignmentRepository.save(assignment)` | Lưu và thay biến local bằng entity repository trả về. |
| `log.info("Assignment published...")` | Log nhánh vừa chuyển trạng thái. |
| `else log.info("Assignment already published...")` | Nếu đã true, không save lại và không đổi state. |
| `assignmentMapper.toResponse(assignment)` | Map entity đã lưu hoặc entity đã published sẵn sang response trong cả hai nhánh. |

Các method `create`, `update`, `delete`, `publish` có `@Transactional`; repository writes chạy trong transaction của method. `listMine`, `listTopics`, `getById` không khai transaction annotation riêng trong class hiện tại.
