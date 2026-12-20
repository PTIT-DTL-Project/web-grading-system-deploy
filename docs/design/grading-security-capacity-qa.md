# Phân tích kỹ thuật: cách ly DinD & sức chứa hàng đợi executor-service

Tài liệu gồm 2 phần phân tích chuyên sâu + bộ câu hỏi phản biện để tự kiểm tra trước khi bảo vệ.

---

## PHẦN 1 — Câu 1: DinD `privileged` — mô hình đe dọa & phòng thủ hiện có

### 1.1 Kiến trúc thực thi (đọc từ code/deploy)

Mỗi executor pod gồm 2 container chia sẻ **pod network namespace** (nên `localhost` là chung):

```
Pod executor-service
├── container "executor-service"  (JVM, resources: 500m CPU / 512Mi limit)
│     env DOCKER_HOST=tcp://localhost:2375
│     volumeMount: dind-storage → /var/lib/docker   ← app container mount trực tiếp data dir của DinD
└── container "dind"               (docker:27-dind, securityContext.privileged=true)
      env DOCKER_TLS_CERTDIR=""    → daemon nghe tcp://0.0.0.0:2375, KHÔNG auth/TLS
      volumeMount: dind-storage → /var/lib/docker   (emptyDir, không sizeLimit)
      resources: 1000m CPU / 1Gi limit
```

Luồng boot bài nộp:

1. `DockerComposePatcher.writeEffectiveCompose()` — parse compose của SV (hoặc template GV), chọn app service, inject port + `deploy.resources.limits`, reject unsafe.
2. `DockerComposeRunner.boot()` — Testcontainers `ComposeContainer` với image `docker:25.0.5` làm CLI client, `withBuild(true)`, wait `Wait.forHttp("/")` status < 500, timeout `startupTimeoutMs`.
3. Container sinh viên chạy **bên trong network/namespace của DinD** — một Docker daemon lồng trong container privileged của pod.

### 1.2 Attacker model — sinh viên kiểm soát gì

Sinh viên kiểm soát toàn bộ nội dung zip nộp: `Dockerfile`, `docker-compose.yml`, source code, script build. Cụ thể có thể:

- Build image tùy ý (`FROM` bất kỳ registry, `RUN` lệnh bất kỳ trong Dockerfile).
- Khai báo compose service với directive bất kỳ miễn qua được `rejectUnsafe`.
- Code trong app container thực thi syscall/network tùy ý trong phạm vi cho phép.

### 1.3 Phòng thủ hiện có — chính xác đến từng lớp

| Lớp | Cơ chế | Code | Giới hạn thực tế |
|---|---|---|---|
| Compose filter | Reject `privileged: true`, volume chứa chuỗi `docker.sock` | `DockerComposePatcher.rejectUnsafe()` | Chỉ check 2 pattern trên service map; **không** parse mount source/dest, không check `cap_add`, `network_mode`, `pid`/`ipc` mode, `devices`, `security_opt`, `sysctls`, `include`/`extends` remote, `build` context URL |
| Resource limit | Inject `deploy.resources.limits.cpus/memory` mọi service | `applyLimits()` | Compose v2 honor được cho non-swarm; **không** set `pids_limit`, `storage-opt size`, `ulimits`, `tmpfs` size → fork bomb vẫn spam process table (dù CPU throttle), disk vẫn unbounded |
| Port isolation | Chỉ publish `appPort:containerPort` và `dbPort:dbContainerPort` | `writeEffectiveCompose()` | Container trong DinD default bridge vẫn **egress tự do** qua NAT → reach pod network → gọi thẳng course/submission/result-service, thậm chí K8s API nếu biết địa chỉ |
| Timeout | `startupTimeoutMs` (60s), `executionTimeoutMs` (300s), per-step `timeoutMs`, HTTP client timeout, JDBC `setQueryTimeout` | Orchestrator + executors | Chặn được treo/fork-bomb-kéo-dài, nhưng **không** chặn attack nhanh trong 5 phút budget |
| Concurrency gate | `gradingTaskExecutor` core=max=1, queue=10, ×2 pod | `ExecutorServiceApplication` | Tối đa 2 job độc hại đồng thời toàn cụm |
| Artifact safety | Zip-slip check (`target.startsWith(destDir)`), chmod wrapper, pin Maven URL | `ArtifactService` | **Không** giới hạn uncompressed size / số entry / file count → zip bomb hợp lệ về mặt path vẫn đầy disk |
| Cleanup | `RunningCompose.close()` → `compose.stop()`, release ports, `cleanupWorkDir` | try-with-resources + finally | Tốt; nhưng nếu JVM pod bị kill -9 giữa job → container mồ côi trong DinD (Ryuk disabled, `TESTCONTAINERS_RYUK_DISABLED=true`) — StaleJobReaper chỉ re-enqueue, **không dọn container cũ** |

### 1.4 Các đường tấn công còn mở (phân tích theo severity)

**A. Docker API unauthenticated trên 2375 — nghiêm trọng nhất.**

`DOCKER_TLS_CERTDIR=""` khiến daemon trong DinD lắng nghe `tcp://0.0.0.0:2375` không auth. Container độc trong DinD bridge network reach được gateway IP của DinD → gọi Docker API trực tiếp → `POST /containers/create` với `HostConfig.Privileged=true`, mount path tùy ý **của DinD container** ("host" từ góc nhìn DinD). Vì DinD chạy privileged trên node, container privileged lồng trong DinD kế thừa khả năng truy cập device/cgroup của host kernel — đây là vector escape kinh điển (cgroup `release_agent`, mount `/dev`, v.v.). `rejectUnsafe` không thể chặn vì attack không qua compose file.

**B. Bypass `rejectUnsafe` qua compose semantics.**

- `volumes: ["/var/run:/host"]` → `/host/docker.sock` (chuỗi `docker.sock` không xuất hiện trong volume spec).
- Mount `/`, `/etc`, `/proc`, `/sys` của DinD container → đọc/ghi filesystem "host" của DinD.
- `cap_add: [SYS_ADMIN, NET_ADMIN, DAC_READ_SEARCH]`, `security_opt` thiếu `no-new-privileges`, `network_mode: host` (trong DinD = network của DinD container = pod netns → reach thẳng localhost services).
- `include:` với remote URL hoặc `extends:` → DinD fetch cấu hình ngoài (SSRF).

**C. Resource exhaustion không bị chặn.**

- Disk: `dind-storage` emptyDir không `sizeLimit`; Docker build context + image layers + writable container layers đều nằm trên node disk → `docker build` vài chục GB hoặc app ghi file liên tục fill disk **của cả node**, ảnh hưởng mọi pod.
- PIDs: không `pids_limit` → fork bomb tạo hàng trăm nghìn process; memory limit sẽ OOMKill container nhưng pid exhaustion/CPU throttle có thể làm cả DinD ì ạch trước khi bị kill.
- Memory: `deploy.resources.limits` chỉ áp cho service containers; bản thân DinD daemon + build process (RUN steps) không chịu limit đó theo cách rõ ràng — build nặng chạy trong DinD với limit 1Gi của sidecar.

**D. Zip bomb ở tầng artifact.**

`unzip()` chỉ check path traversal, không đếm tổng byte giải nén → zip vài trăm KB có thể giải nén hàng chục GB vào `tempDir` trên node disk.

**E. Pod-level hardening vắng mặt.**

Deployment không set `securityContext` cho app container (`runAsNonRoot`, `readOnlyRootFilesystem`, `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]`, `seccompProfile`), không NetworkPolicy, không PodSecurity label. App container còn mount `dind-storage` → `/var/lib/docker` — tức JVM process đọc/ghi trực tiếp docker data dir của DinD (có vẻ phục vụ Testcontainers nhưng mở thêm bề mặt).

### 1.5 Kết luận & hướng xử lý

Phòng thủ hiện tại là **"chặn ở lớp mô tả" (compose YAML)** chứ không phải **"chặn ở lớp runtime"**. Đề xuất theo lớp:

1. **Runtime isolation**: inner containers chạy dưới `runsc` (gVisor) hoặc rootless Docker; tách DinD sang node pool riêng với taint/NetworkPolicy deny-all egress.
2. **Siết filter**: parse compose đúng chuẩn (hoặc whitelist key), cấm `include`/`extends`/remote build, mọi mount có source là absolute host path, `cap_add`, `network_mode` ≠ bridge nội bộ, `pid`/`ipc`/`uts` host; inject `pids_limit`, `read_only: true` + `tmpfs`, `security_opt: no-new-privileges`, `storage-opt: size=`.
3. **Daemon hardening**: bật TLS cho 2375 hoặc bind daemon chỉ trên interface mà inner bridge không reach được; tốt nhất là không cho inner container thấy daemon port.
4. **Quota**: `sizeLimit` cho emptyDir, đếm uncompressed bytes trong `unzip()`, giới hạn số entry/file size đơn lẻ.
5. **K8s**: `securityContext` đầy đủ cho app container, NetworkPolicy egress chỉ allow DNS + các service Feign cần thiết.

---

## PHẦN 2 — Câu 3: sức chứa khi 60 sinh viên nộp cùng lúc

### 2.1 Mô hình hàng đợi thực tế (từ code)

```
Kafka topic wgs-events (groupId=executor-group, 2 consumer/pod)
   │ max-poll-records=1, ack-mode=RECORD, auto-commit
   ▼
WgsEventsConsumer.consume()  ── parse envelope, route handler (đồng bộ, nhanh)
   ▼
GradeSubmissionHandler.handle()
   ├── INSERT grading_jobs (PENDING)         ← durable backlog trong DB
   └── gradingOrchestrator.gradeAsync()      ← @Async("gradingTaskExecutor")
            │
            ▼ ThreadPoolTaskExecutor: core=1, max=1, queueCapacity=10  (MỖI POD)
        grade() → doGrade()                  ← 1 job chạy tại 1 thời điểm / pod
```

Thông số then chốt:

- **2 pod** (`replicaCount: 2`) × **1 worker thread** = **2 job chấm đồng thời toàn cụm**.
- **Queue in-memory**: 10/pod → buffer tổng **20 job**. Job thứ 21+ nhận `TaskRejectedException` → handler chỉ log warn, row `PENDING` trong DB chờ.
- **StaleJobReaper**: `@Scheduled(fixedDelay=300000)` (5 phút), nhặt job `PENDING/FETCHING/BUILDING` có `startedAt|createdAt` cũ hơn `staleAfterMinutes=30`, `retryCount < maxAttempts=3`. Chỉ khi `gradeAsync` submit thành công mới `retryCount++`; bị reject thì `continue` (không đốt lượt).
- **Thời gian/job**: worst-case = `startupTimeoutMs`(60s) + `executionTimeoutMs`(300s) + overhead ≈ **~6 phút**; bài CRUD điển hình ~**1.5–3 phút** (boot 20–40s + vài chục HTTP step).

### 2.2 Tính toán kịch bản 60 bài / 5 phút

Giả sử mọi event đến trước khi 60 bài xử lý xong (consumer ghi DB rất nhanh — không phải bottleneck):

- **t = 0–5 phút**: 60 event được consume → 60 row `PENDING`. Mỗi pod nhận ~30 event, submit vào executor: 1 running + 10 queued thành công, ~19/pod bị reject → tổng **20 job trong buffer**, **40 job chỉ là row PENDING**.
- **Job trong buffer**: 2 chạy song song. Với mean 3 phút/job → 20 job ≈ 10 lượt × 3 phút ≈ **30 phút** để xả hết buffer.
- **40 job backlog**: phải chờ `createdAt` quá 30 phút → sớm nhất **t ≈ 30–35 phút** reaper mới re-enqueue. Từ đó mỗi chu kỳ 5 phút reaper nhét thêm job vào slot trống.
- **Xử lý backlog**: 40 job / 2 worker × 3 phút ≈ **60 phút** nữa.

→ **Makespan ≈ 90–120 phút** cho bài cuối cùng. Nếu bài nặng (gần 6 phút/job): buffer xả ~60 phút, backlog thêm ~120 phút → **~3 giờ**.

### 2.3 Vì sao thiết kế này tệ đúng lúc cần nhất

- Reaper được thiết kế cho **crash recovery** (job kẹt do pod chết), không phải **work distributor**. Ngưỡng 30 phút hợp lý để tránh double-grade job đang chạy, nhưng áp cho job `PENDING` **chưa từng chạy** là phạt vô lý — job chưa chạy không thể "đang sống".
- `queueCapacity=10` là buffer RAM, hoàn toàn có thể nâng hàng trăm mà không đổi semantics (row DB vẫn là source of truth, reaper vẫn là backstop). Đây là "điểm nghẽn nhân tạo".
- Không có priority/fairness: 60 SV deadline giống nhau thì FIFO ngầm định qua Kafka offset + thứ tự reaper — SV nộp cuối trong cùng batch có thể bị xếp sau vô hạn nếu lớp lớn hơn.
- Quan sát quan trọng: submission vẫn `PENDING` suốt ~90 phút — nếu FE không hiển thị "vị trí hàng đợi" thì SV không biết phải chờ bao lâu.

### 2.4 Phương án cải thiện (theo effort)

1. **Config-only (làm ngay)**: giảm `EXECUTOR_REAPER_STALE_AFTER_MINUTES` xuống ~5 phút **và** sửa `isStale` để `PENDING` (chưa `startedAt`) dùng ngưỡng riêng ngắn hơn; tăng `queueCapacity` lên 200–500; cân nhắc `maxPoolSize=2` nếu RAM cho phép (đánh đổi: 2 DinD job/pod tranh CPU 500m).
2. **Dispatcher thật**: thay reaper-dispatch bằng scheduled poll `findByStatus(PENDING)` mỗi 2–5 giây → submit executor; hoặc cho consumer tự retry submit với backoff. Bỏ hẳn `TaskRejectedException` path khỏi đường nóng.
3. **Scale**: thêm replica executor (mỗi pod ~1.5Gi limit — node ~7.6Gi đang khít, cần dọn workload khác), hoặc node pool riêng cho executor.
4. **UX**: expose vị trí queue / ETA vào submission status để SV không refresh lo lắng.

---

## PHẦN 3 — Câu hỏi phản biện tương tự (tự hỏi trước khi bị hỏi)

Các câu hỏi cùng "họ" với Câu 1 (isolation) và Câu 3 (throughput/reliability), kèm điểm yếu thật trong code.

### A. Bảo mật & cách ly

1. **Zip bomb**: `ArtifactService.unzip` không giới hạn uncompressed bytes/entry count → zip nhỏ → đầy disk node.
2. **Compose `include:`/`extends:`/remote `build:`**: `rejectUnsafe` không bắt → DinD fetch remote resource (SSRF + supply chain).
3. **Secret plaintext trong executor DB**: `GradingStepResult`/`HttpLog` lưu `requestHeaders`/`requestBody`/`responseBody` nguyên bản; `Authorization`/password trong step config nằm raw trong Postgres executor. `EvidenceRedactor` chỉ chạy lúc build `StepResultItem` gửi result-service.
4. **Prompt injection vào AI explanation**: `actualValue`/`errorMessage`/`stackTrace` của app độc đi thẳng vào prompt LLM — app có thể trả text chỉ thị model. Ảnh hưởng giới hạn ở explanation (không đổi điểm) nhưng vẫn làm GV đọc sai.
5. **Webhook RustFS không rõ xác thực**: route public `/api/v1/submissions/webhook` — cần verify có check signature của RustFS không, nếu không ai POST đúng `objectName` pattern cũng trigger được `GRADE_SUBMISSION`.

### B. Reliability pipeline

6. **Consumer nuốt exception → mất event**: `WgsEventsConsumer.consume` catch-all + auto-commit → nếu insert `grading_jobs` fail, không có row nào cho reaper → submission `PENDING` vĩnh viễn, im lặng.
7. **`postResult` fail 3 lần → job vẫn DONE**: điểm không tới result-service nhưng job/submission đã `DONE` → trạng thái không nhất quán, không outbox.
8. **Pod chết giữa RUNNING**: reaper cố tình skip `RUNNING` → job kẹt vĩnh viễn, chỉ reset thủ công; không có lease/heartbeat.
9. **Reaper `maxAttempts=3` bỏ rơi job xấu**: job fail liên tục hết 3 lượt → ở lại trạng thái cũ, không FAILED, không alert.
10. **Race reaper vs handler**: cùng re-enqueue một submission → dựa hoàn toàn vào unique constraint `submission_id`; cần guard status trong `grade()` trước khi chạy (job đã DONE không được chạy lại).

### C. Đúng đắn chấm điểm

11. **Multi-plan scoring**: `planId=null` → chấm tất cả plans, `ScoreCalculator` trả 1 điểm /10 trên toàn bộ outcomes, `planWeight` gửi kèm là weight của plan được chọn — decomposition theo plan nằm ở result-service; cần giải thích được không mâu thuẫn.
12. **`autoInjectExtracts` heuristic**: tự đoán `${var}` cần extract từ step liền trước; response thiếu field → extract `""` → step sau fail khó chẩn đoán. Có `fallback` + warn nhưng vẫn "magic".
13. **`localhost:{app_port}` vs DB port**: giải thích được port publish DinD → pod netns; câu ngược "nếu DinD publish port trùng appPort claim?" → `PortAllocator` + compose port rewrite là chỗ cần trả lời chắc.

### D. AI explanation

14. **Cache stale sau re-grade**: reset grading job → result mới nhưng `ai_explanations` cũ vẫn serve (cache key chỉ `submission_id+category`, không version theo result).
15. **Race LLM call**: check-then-act + unique index chỉ chặn duplicate row, không chặn 2 LLM call đồng thời → tốn token; cần per-submission lock.

### E. Câu "tổng hợp"

16. **"Sửa 1 thứ duy nhất trong 1 tuần?"** — (a) NetworkPolicy egress + siết `rejectUnsafe` (bảo mật, rẻ), hoặc (b) dispatcher thay reaper-30phút (UX deadline). Tùy nhóm muốn khoe mảng nào.
17. **"Tự chấm điểm yếu nhất hệ thống?"** — trả lời trung thực 3 điểm: DinD privileged + filter bypass được; queue 20 + reaper 30 phút; consumer nuốt exception mất event im lặng. Thừa nhận + roadmap > chối.

---

## Checklist trước khi bảo vệ

- [ ] Xác nhận `HttpLogService`/`GradingStepResult` có redact lúc persist không (nếu không → chuẩn bị trả lời câu secret plaintext).
- [ ] Kiểm tra webhook RustFS có signature verification.
- [ ] Tính sẵn bảng throughput: 2 pod × 1 thread × ~3 phút/bài ≈ 40 bài/giờ; so với sĩ số.
- [ ] Chuẩn bị sơ đồ pipeline Kafka → handler → orchestrator → DinD → step executors → result-service.
- [ ] Đọc lại `StaleJobReaper.isStale` — nắm rõ `startedAt` null với PENDING dùng `createdAt`.
