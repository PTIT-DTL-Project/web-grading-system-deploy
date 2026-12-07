# DockerComposePatcher — executor-service

Nơi lưu: `docs/api/docs/executor-service/docker-compose-patcher.md`

Mục đích: giải thích phần logic thuần (không Docker) của việc chuẩn bị compose: chọn service
app, xác định container port, chặn directive nguy hiểm, gắn resource limit và publish cổng DB.

---

## 1. Tổng quan

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.docker` |
| Loại | `public final class`, constructor private, static |
| Ai gọi | `GradingOrchestrator` trước `DockerComposeRunner.boot` |
| Vì sao tách | Không dính Docker nên mọi nhánh unit-test được |

## 2. `record EffectiveCompose(serviceName, containerPort, composeFile)`

| Trường | Ý nghĩa |
|---|---|
| `serviceName` | Service app — thứ Testcontainers chờ |
| `containerPort` | Cổng app lắng nghe **trong** container |
| `composeFile` | File compose đã ghi đè (`.yml` hoặc `.yaml`) |

## 3. `writeEffectiveCompose(...)`

Tham số: `workDir`, `gradingStrategy`, `template`, `appPort`, `dockerComposePort`, `maxCpu`,
`maxMemoryMb`, `dbService`, `dbPort`, `dbContainerPort`.

### 3.1 Chọn nguồn compose

| Strategy | Hành vi |
|---|---|
| `LECTURER_DOCKER_COMPOSE` | `template` bắt buộc (blank → `NO_COMPOSE_TEMPLATE`); ghi đè `docker-compose.yml` trong workdir |
| Còn lại (sinh viên tự nộp) | Tìm `docker-compose.yml`; nếu không có thì `docker-compose.yaml`; không có cả hai → `NO_COMPOSE_FILE` |

### 3.2 Parse và kiểm tra cấu trúc

- `load`: SnakeYAML; top-level không phải Map → `NO_TOP_LEVEL`.
- `servicesOf`: thiếu `services` hoặc không phải Map → `NO_SERVICES_SECTION`.
- `services.isEmpty()` → `NO_SERVICES`.

### 3.3 Chọn service app — `identifyAppService`

Duyệt theo thứ tự khai báo, bỏ qua service có tên chứa `db`, `database`, `postgres`,
`mysql`, `mongo`, `redis`, `kafka`, `zipkin`; chọn service đầu tiên có `ports`. Không có →
lấy key đầu tiên.

Hệ quả: service tên `my-db-app` cũng bị bỏ qua (chứa `db`). Đặt tên service rõ ràng
(`app`, `web`, `backend`) để tránh nhầm.

### 3.4 Xác định `containerPort` — `resolveContainerPort`

Đọc `ports` của service app, lấy entry dạng `"host:container"` (theo dấu `:` cuối), parse
phần sau. Không parse được entry nào → `dockerComposePort` (nếu > 0) → `8080`.

Vì sao không tin config: nếu config nói 20000 nhưng app nghe 8080 trong container,
Testcontainers chờ một cổng không được expose và boot timeout. Sự cố 2026-11-06 "Target
port 20000 is not exposed".

### 3.5 Chặn directive nguy hiểm — `rejectUnsafe`

| Kiểm tra | Lỗi |
|---|---|
| `privileged: true` | `PRIVILEGED_MODE_PREFIX + service` |
| `volumes` chứa `/var/run/docker.sock` | `MOUNTS_DOCKER_SOCK_PREFIX + service` |

Chạy cho **mọi** service, không riêng app. Tuy nhiên chỉ nhận `privileged` là Boolean `true` và `volumes` dạng List; long-syntax volume dạng Map hoặc các directive khác không được kiểm tra ở helper này.

### 3.6 Resource limit — `applyLimits`

Tạo `deploy.resources.limits` với `cpus` (String) và/hoặc `memory` (`<n>M`) khi cấu hình
dương. Không có limit nào → không đụng vào `deploy`. Nếu `deploy` là Map, toàn bộ `resources`
cũ bị thay bằng object chỉ chứa `limits`, nên `reservations` cũ cũng mất; `deploy` scalar thì
helper bỏ qua.

### 3.7 Publish cổng DB

Chỉ khi `dbService != null && dbPort != null && dbContainerPort > 0`:

- Service DB không có trong compose → log warn (DB step sẽ fail kết nối với lỗi rõ ràng).
- Có → **thêm** `"<dbPort>:<dbContainerPort>"` vào `ports` (không thay thế entry sẵn có).

### 3.8 Ghi đè cổng app

`ports` của service app bị **thay** bằng `[<appPort>:<containerPort>]` — chỉ một ánh xạ,
tránh xung đột với cổng cũ trong compose.

### 3.9 Ghi file

`new Yaml().dump(compose, writer)` — format lại toàn bộ file; comment trong compose gốc bị
mất. Trả `EffectiveCompose`.

## 4. Trường hợp biên

| Tình huống | Hành vi |
|---|---|
| Compose chỉ có service DB | App service = key đầu tiên (DB) — boot sẽ fail ở bước sau |
| `ports` là chuỗi thay vì list | `resolveContainerPort` bỏ qua, dùng config/8080; bước ghi `ports` vẫn thay được |
| `ports` entry dạng `"8080"` | Không có `:`, bỏ qua entry đó |
| `dbContainerPort = 0` | Không publish DB, không cảnh báo |
| `deploy.resources` đã có `reservations` | Khi chèn limits, source thay cả `resources` bằng object chỉ có `limits`; reservations bị mất |
| Service entry không phải Map hoặc DB `ports` không phải List | Cast unchecked có thể gây `ClassCastException`; không có mapping riêng trong error handling |
| `deploy` là scalar | `applyLimits` bỏ qua nên limits không được chèn |

## 5. Liên kết

- `PortAllocator` cấp `appPort`/`dbPort` trước khi gọi patcher.
- `DockerComposeRunner` nhận `EffectiveCompose` để boot.
- Hằng số: `Constant.DockerCompose`, `Constant.Strategy`, `Constant.Message`.

---

## Chi tiết từng hàm

### `DockerComposePatcher()` — private

Lớp `final` toàn `static`, không trạng thái; chặn khởi tạo để không ai `new`.

### `record EffectiveCompose(String serviceName, int containerPort, Path composeFile)`

Kết quả trả về cho `DockerComposeRunner.boot`: tên service app, port **trong container** mà
app lắng nghe, và đường dẫn file compose đã ghi (có thể là `docker-compose.yaml` nếu file
`.yml` không tồn tại).

### `static EffectiveCompose writeEffectiveCompose(Path workDir, String gradingStrategy, String template, int appPort, int dockerComposePort, Double maxCpu, Integer maxMemoryMb, String dbService, Integer dbPort, Integer dbContainerPort)`

| Khía cạnh | Nội dung |
|---|---|
| Input | thư mục giải nén, chiến lược (`LECTURER_DOCKER_COMPOSE` hay không), template, port cấp cho app, port cấu hình, giới hạn CPU/RAM, service/port DB |
| Output | `EffectiveCompose` |
| Lỗi | `IllegalStateException` cho template/file/services sai hoặc directive nguy hiểm; `IOException` khi đọc/ghi file; YAML parse/cast/runtime error khác không được normalize tại đây |

1. Tính `composeFile = workDir/docker-compose.yml`.
2. Strategy bằng chính xác `LECTURER_DOCKER_COMPOSE`: template null/blank → `NO_COMPOSE_TEMPLATE`; nếu có nội dung thì `Files.writeString` vào file đích, không dùng compose sinh viên.
3. Strategy khác: dùng file `.yml` nếu là regular file; nếu không mới thử `.yaml`; không có file thường nào thì `NO_COMPOSE_FILE`.
4. `load` parse YAML; `servicesOf` lấy Map; map rỗng → `NO_SERVICES`.
5. `identifyAppService` theo thứ tự map; `resolveContainerPort` đọc port trong container.
6. Duyệt toàn bộ `services`: cast value sang Map, `rejectUnsafe`, rồi `applyLimits`. Value sai kiểu có thể ném `ClassCastException`.
7. Thêm DB mapping chỉ khi `dbService`, `dbPort`, `dbContainerPort` đều non-null và container port > 0. Thiếu service → warn; có service thì cast entry sang Map, lấy/tạo List `ports`, rồi append mapping. Kiểu ports không phải List có thể gây `ClassCastException`.
8. Lấy app service dạng Map rồi ghi đè `ports` bằng đúng một entry `appPort:containerPort`.
9. `Yaml.dump` ghi lại toàn bộ YAML và trả `EffectiveCompose`; format/comment gốc không được giữ. IO/parse/cast exceptions không có catch tổng ở hàm này.

### `private static int resolveContainerPort(Map<String,Object> services, String appService, int dockerComposePort)`

1. Service app không tồn tại → `dockerComposePort > 0 ? dockerComposePort : 8080`.
2. Chỉ khi `ports` là List: bỏ phần tử null, gọi `toString().trim()`, lấy substring sau dấu `:` cuối, parse int; entry hỏng thì thử entry kế. Không kiểm tra giá trị port trong range hợp lệ.
3. Không tìm được → `dockerComposePort > 0 ? dockerComposePort : 8080`.

Vì sao đọc từ compose trước: nếu config nói 20000 nhưng app nghe 8080 trong container,
Testcontainers chờ đúng port không được expose và boot timeout (sự cố 2026-11-06).

### `private static Map<String,Object> load(Path composeFile)`

`new Yaml().load(in)`; kết quả không phải `Map` (YAML rỗng, list) → `NO_TOP_LEVEL`.

### `private static Map<String,Object> servicesOf(Map<String,Object> compose)`

`compose["services"]` không phải `Map` → `NO_SERVICES_SECTION`; ngược lại trả map (có thể
rỗng — caller kiểm tra tiếp).

### `private static String identifyAppService(Map<String,Object> services)`

1. Duyệt theo thứ tự YAML; bỏ qua service có tên chứa `db`, `database`, `postgres`, `mysql`,
   `mongo`, `redis`, `kafka`, `zipkin` (không phân biệt hoa thường).
2. Chọn service đầu tiên còn lại **và** có `ports` khác null.
3. Không có → trả service đầu tiên trong map (kể cả là DB) — compose tối giản vẫn boot được,
   nhưng có thể chọn sai nếu sinh viên đặt tên lạ.

### `private static void rejectUnsafe(String name, Map<String,Object> service)`

- `privileged: true` → `IllegalStateException(PRIVILEGED_MODE_PREFIX + name)`.
- Chỉ khi `volumes` là List: phần tử non-null có `toString()` chứa `/var/run/docker.sock` → `MOUNTS_DOCKER_SOCK_PREFIX + name`.

Chạy cho **mọi** service, kể cả DB. Kiểm tra này không nhận volume long syntax dạng Map, không tìm socket trong các trường khác, và không thay thế sandboxing của Docker.

### `private static void applyLimits(Map<String,Object> service, Double maxCpu, Integer maxMemoryMb)`

Dựng `limits` từ `maxCpu > 0` (ghi `cpus` dạng chuỗi) và `maxMemoryMb > 0` (ghi
`"<mb>M"`). Không có giới hạn nào → không sửa service. Có → lấy/tạo `deploy`; nếu đây là Map,
đặt `deploy.resources` thành object mới chỉ chứa `limits`, do đó overwrite cả resources cũ
(ví dụ `reservations`). Nếu `deploy` đã là scalar, bỏ qua việc ghi.

## Walkthrough từng câu lệnh theo source

### Class, `EffectiveCompose` và `writeEffectiveCompose(...)`

| Câu lệnh/nhánh | Tác dụng |
|---|---|
| Private constructor của class `final` | Chặn khởi tạo; mọi API của patcher là static. |
| Record `EffectiveCompose` | Chỉ chứa ba giá trị trả về: service app, container port, path compose đã ghi; không thêm validation riêng. |
| `composeFile = workDir.resolve(DOCKER_COMPOSE_YML)` | Mặc định chọn `docker-compose.yml` làm path đích, kể cả khi sẽ đọc file `.yaml` thay thế. |
| So sánh strategy bằng `LECTURER_DOCKER_COMPOSE.equals(...)` | Chỉ strategy chính xác này mới dùng template giảng viên; null/giá trị lạ đi nhánh artifact sinh viên. |
| Nhánh template null/blank | Ném `IllegalStateException(NO_COMPOSE_TEMPLATE)` trước khi ghi file. |
| `Files.writeString(composeFile, template)` | Ghi/ghi đè compose yml trong workDir; IOException truyền ra caller. |
| Nhánh sinh viên: `Files.isRegularFile(composeFile)` | Nếu false, mới kiểm tra `docker-compose.yaml`; nếu cả hai false thì ném `NO_COMPOSE_FILE`. |
| `load(composeFile)` rồi `servicesOf(compose)` | Parse YAML và lấy top-level services; helper ném khi root/services sai kiểu. |
| `services.isEmpty()` | Ném `NO_SERVICES`; service map rỗng không tới bước select app. |
| `identifyAppService(services)` | Chọn service theo heuristic tên + ports, không dùng trường cấu hình khác như `command`/`expose`. |
| `resolveContainerPort(...)` | Ưu tiên port parse được từ `ports`, rồi config dương, cuối cùng 8080. |
| Vòng `services.entrySet()` | Cast từng value sang `Map<String,Object>` không validate; malformed entry có thể ném ClassCastException/NPE. |
| `rejectUnsafe(name, service)` trước `applyLimits(...)` | Directive bị chặn làm dừng toàn bộ patch trước khi resource limits của entry đó được xử lý. |
| DB guard gồm service/host port/container port non-null và container port > 0 | Chỉ đủ điều kiện này mới xử lý mapping DB; trường hợp thiếu điều kiện im lặng bỏ qua. |
| `services.get(dbService)` | Null thì log warn; non-null cast sang Map unchecked. |
| Lấy `dbSvc.ports` rồi tạo `ArrayList` nếu null | List tồn tại thì append, không deduplicate hoặc kiểm tra mapping trùng; giá trị không phải List có thể gây runtime cast error. |
| `dbPorts.add(dbPort + ":" + dbContainerPort)` | Thêm DB mapping sau các mapping đã khai báo. |
| Lấy app Map rồi `app.put(PORTS, List.of(...))` | Ghi đè tất cả app mappings cũ bằng một mapping; `List.of` tạo immutable list trong object graph, SnakeYAML chỉ đọc để dump. |
| `new Yaml().dump(compose, writer)` | Serialize lại toàn bộ cấu trúc; comment/format gốc mất và writer được đóng bằng try-with-resources. |
| `return new EffectiveCompose(...)` | Trả đúng path đã dump, bao gồm `.yaml` nếu file đó là nguồn được chọn. |

### `load`, `servicesOf` và `identifyAppService`

| Helper | Hành vi theo câu lệnh |
|---|---|
| `load`: `Files.newInputStream` + try-with-resources | Mở file và tự đóng stream. |
| `new Yaml().load(in)` | Parse nội dung; kết quả null/list/scalar không phải Map → `NO_TOP_LEVEL`; YAML parse exception truyền ra. |
| Cast root Map | Generic key/value cast không kiểm tra kiểu các entry bên trong. |
| `servicesOf`: `compose.get(SERVICES)` | Đọc node services; không phải Map → `NO_SERVICES_SECTION`; map rỗng được trả về để caller kiểm tra. |
| `identifyAppService`: lặp entries theo thứ tự Map | Lowercase tên service theo default locale; bỏ qua tên chứa bất kỳ token DB/infrastructure đã liệt kê. |
| Kiểm tra `service instanceof Map` và `map.get(PORTS) != null` | Trả tên candidate đầu tiên có ports khác null; ports rỗng vẫn được coi là có. |
| Fallback `services.keySet().iterator().next()` | Khi không có candidate, chọn key đầu tiên, kể cả service DB; caller đã loại map rỗng trước đó. |

### `resolveContainerPort(services, appService, dockerComposePort)`

Lấy service app từ map; nếu null thì fallback config dương hoặc 8080. Khi `ports` là List,
source bỏ qua item null, chuyển item còn lại bằng `toString()`, trim, lấy phần sau dấu `:`
cuối và `Integer.parseInt`. `NumberFormatException` chỉ bỏ qua item đó để thử phần tử tiếp;
port parse được không được kiểm tra dải 1–65535. Không tìm thấy thì fallback `dockerComposePort`
dương, nếu không 8080.

### `rejectUnsafe` và `applyLimits`

| Helper/nhánh | Tác dụng |
|---|---|
| `Boolean.TRUE.equals(service.get(PRIVILEGED))` | Chỉ Boolean true kích hoạt lỗi; string `"true"` không bị từ chối. |
| Lấy `volumes`; chỉ `instanceof List<?>` | Dạng Map/long syntax không được quét. |
| Duyệt item volume non-null rồi `.toString().contains(DOCKER_SOCK)` | Chỉ cần substring match là ném lỗi; không parse mount source/target. |
| `limits = new LinkedHashMap<>()` | Tạo collection rỗng có thứ tự. |
| `maxCpu != null && maxCpu > 0` | Thêm `cpus` với `String.valueOf(maxCpu)`. |
| `maxMemoryMb != null && maxMemoryMb > 0` | Thêm `memory` dạng `<n>M`. |
| `limits.isEmpty()` | Return sớm, không tạo/chỉnh deploy. |
| `service.computeIfAbsent(DEPLOY, ...)` | Dùng deploy hiện có hoặc tạo LinkedHashMap nếu thiếu/null. |
| `deploy instanceof Map` | Nếu đúng, cast và đặt `resources` thành Map mới chỉ có `limits`; resource fields cũ, gồm `reservations`, bị thay. Nếu scalar, bỏ qua im lặng. |
