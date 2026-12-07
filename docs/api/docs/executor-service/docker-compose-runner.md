# DockerComposeRunner — executor-service

Nơi lưu: `docs/api/docs/executor-service/docker-compose-runner.md`

Mục đích: giải thích cách executor boot docker-compose của bài nộp bằng Testcontainers
trên DinD, cách chờ app sẵn sàng, và cách dọn container khi boot thất bại.

---

## 1. Tổng quan

`DockerComposeRunner` là `@Service` bọc `ComposeContainer` của Testcontainers. Nó không
gọi docker CLI (image executor không có CLI), chỉ nói chuyện với daemon qua
`DOCKER_HOST=tcp://localhost:2375` — sidecar DinD.

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.docker` |
| Annotation | `@Service`, `@Slf4j` |
| Ai gọi | `GradingOrchestrator` ở giai đoạn `BUILDING` |

## 2. Kiểu dữ liệu

### 2.1 `record RunningCompose(ComposeContainer compose, String host, int port) implements AutoCloseable`

| Trường | Ý nghĩa |
|---|---|
| `compose` | Container đang chạy, cần để stop |
| `host` | Host mà app lắng nghe (Testcontainers trả về) |
| `port` | Cổng ánh xạ ra host, dùng để gọi HTTP/DB |

`close()` gọi `stopQuietly(compose)` — orchestrator dùng try-with-resources để bảo đảm
container dừng dù chấm thành công hay thất bại.

## 3. `boot(EffectiveCompose effective, long startupTimeoutMs)`

| Khía cạnh | Nội dung |
|---|---|
| Input | `effective` — compose đã vá (service name, container port, file), `startupTimeoutMs` |
| Output | `RunningCompose` |
| Lỗi | Ném lại `RuntimeException` của Testcontainers sau khi đã dọn container |

### Các bước

1. Tạo `ComposeContainer(new DockerImageName("docker:25.0.5"), effective.composeFile())`.
2. `withExposedService(serviceName, containerPort, Wait.forHttp("/")...)`:
   - Chờ HTTP `/` trả mã `< 500` — chấp nhận 2xx/3xx/4xx vì nhiều app trả 404 ở root
     nhưng đã sẵn sàng nhận request nghiệp vụ; chỉ 5xx mới coi là chưa lên.
   - `withStartupTimeout(startupTimeoutMs * 2)` cho riêng wait strategy — rộng hơn timeout
     tổng để app còn kịp build/khởi động.
3. `withBuild(true)`: cho phép compose `build:` (bài nộp hay có Dockerfile riêng).
4. `withStartupTimeout(startupTimeoutMs)`: trần tổng cho cả project.
5. `compose.start()`.
6. Nếu start ném `RuntimeException`: gọi `stopQuietly(compose)` rồi ném lại.
   - Lý do (comment trong code): start lỗi vẫn để lại container của project; Ryuk bị tắt nên
     không ai dọn, cổng host bị giữ và job sau chết với `port is already allocated`.
     Sự cố tham chiếu: `Bind for 0.0.0.0:20000 failed`, 2026-10-29.
7. Lấy `host`/`port` qua `getServiceHost` / `getServicePort`, log `Grading container up`,
   trả `RunningCompose`.

## 4. `stopQuietly(ComposeContainer)`

Bọc `compose.stop()` trong try/catch, chỉ log warn (`COMPOSE_STOP_FAILED`) — dọn dẹp
không được phép che lỗi gốc.

## 5. Trường hợp biên

| Tình huống | Hành vi |
|---|---|
| App không trả status < 500 từ `/` trong timeout wait strategy | Start timeout → stop container → ném lỗi; status 4xx được chấp nhận, 5xx không |
| Compose file sai/không build được | `RuntimeException` → stop → ném lỗi |
| Image không có trong registry | Lỗi pull, cùng đường xử lý |
| `stop()` lỗi | Log warn, không ném |

## 6. Liên kết

- `DockerComposePatcher` tạo ra `EffectiveCompose` (vá service, cổng, build context).
- `PortAllocator` cấp cổng host trước khi boot để tránh trùng.
- `GradingOrchestrator` gọi `boot(...)` rồi dùng `host:port` cho các bước HTTP.
- Xem thêm: `docker-compose-patcher.md`, `port-allocator.md`, `grading-orchestrator.md`.

---

## Chi tiết từng hàm

### `record RunningCompose(ComposeContainer compose, String host, int port) implements AutoCloseable`

Giữ container đang chạy + địa chỉ app để executor HTTP gọi. `close()` uỷ quyền
`stopQuietly(compose)` — dùng try-with-resources trong orchestrator để dọn container kể cả
khi bước/assertion ném.

### `RunningCompose boot(DockerComposePatcher.EffectiveCompose effective, long startupTimeoutMs)`

| Khía cạnh | Nội dung |
|---|---|
| Input | compose đã vá, budget khởi động (ms) |
| Output | `RunningCompose` với host/port thật do Testcontainers trả |
| Lỗi | ném lại `RuntimeException` gốc sau khi đã dọn container |

1. `new ComposeContainer(new DockerImageName("docker:25.0.5"), file)` — image chỉ chứa
   docker CLI; daemon là DinD qua `DOCKER_HOST`.
2. `.withExposedService(service, containerPort, Wait.forHttp("/")
   .forStatusCodeMatching(s -> s < 500).withStartupTimeout(startupTimeoutMs * 2))` — app
   được coi là lên khi `GET /` trả status < 500; 4xx được chấp nhận, 5xx thì không.
3. `.withBuild(true)` — luôn build lại image từ Dockerfile sinh viên.
4. `.withStartupTimeout(startupTimeoutMs)` — hạn cho toàn bộ compose.
5. `compose.start()`; nếu ném `RuntimeException` thì `stopQuietly(compose)` rồi rethrow, vì
   boot fail vẫn có thể để lại container giữ port (Ryuk bị tắt).
6. Sau start mới lấy `host`/`port`, log rồi trả `RunningCompose`. Lỗi ở bước lấy host/port nằm
   ngoài catch cleanup nên không được dọn bởi `boot()` này.

### `private static void stopQuietly(ComposeContainer compose)`

`compose.stop()` trong try/catch `Exception`; lỗi chỉ log warn
`COMPOSE_STOP_FAILED` + message. Exception không ném ra caller; `Error` không bị bắt. Helper
dùng ở cả `close()` và nhánh start lỗi, nên stop exception không che lỗi gốc.

## Walkthrough từng câu lệnh theo source

### `RunningCompose.close()` và `boot(effective, startupTimeoutMs)`

| Câu lệnh/nhánh | Tác dụng |
|---|---|
| Record fields `compose`, `host`, `port` | Giữ ComposeContainer cần stop và địa chỉ app để caller chạy HTTP steps. |
| `close()` → `stopQuietly(compose)` | Cho phép try-with-resources tự dọn compose sau khi caller nhận được RunningCompose. |
| `new ComposeContainer(new DockerImageName("docker:25.0.5"), composeFile.toFile())` | Tạo Testcontainers Compose runner; Docker daemon được truy cập qua cấu hình môi trường DOCKER_HOST, không qua Docker CLI trong executor image. |
| `.withExposedService(serviceName, containerPort, ...)` | Khai báo service/port cần chờ; không chờ mọi service trong compose. |
| `Wait.forHttp("/")` | Dùng HTTP probe ở path `/` cho service app. |
| `.forStatusCodeMatching(status -> status < 500)` | Chấp nhận response dưới 500 (bao gồm 4xx); 5xx không thỏa readiness predicate. |
| `.withStartupTimeout(Duration.ofMillis(startupTimeoutMs * 2L))` | Gán budget wait strategy gấp đôi input; phép nhân không được validate overflow. |
| `.withBuild(true)` | Bật build compose services có cấu hình build; không phải chỉ build service app. |
| `.withStartupTimeout(Duration.ofMillis(startupTimeoutMs))` | Cấu hình timeout tổng của ComposeContainer, riêng với timeout được gán cho wait strategy. |
| Khởi tạo/fluent chain ngoài try | Runtime exception ở khâu dựng container/configuration không đi qua nhánh cleanup. |
| `try { compose.start(); }` | Bắt đầu project; việc build/pull/start/readiness xảy ra bên trong Testcontainers. |
| `catch (RuntimeException e)` | Chỉ khi `start()` ném RuntimeException thì gọi stopQuietly rồi rethrow cùng exception. Error không bị bắt. |
| `getServiceHost(serviceName, containerPort)` | Lấy host đã resolve bởi Testcontainers sau khi start. |
| `getServicePort(serviceName, containerPort)` | Lấy port được publish ra host; có thể khác containerPort. Cả hai lời gọi nằm ngoài try/catch cleanup. |
| Log `Grading container up` | Chỉ ghi thông tin endpoint sau khi start và đọc host/port thành công. |
| `return new RunningCompose(...)` | Chuyển quyền cleanup cho caller; nếu lấy host/port ném lỗi trước return, boot không tự stop compose. |

### `stopQuietly(compose)`

Gọi `compose.stop()` trong try. `catch (Exception)` log warn bằng `COMPOSE_STOP_FAILED` và
message exception, rồi return bình thường; không rethrow exception thường nên lỗi cleanup
không che lỗi start/caller. `Error` vẫn truyền ra ngoài.
