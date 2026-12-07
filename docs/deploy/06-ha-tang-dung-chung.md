# 06 — Hạ tầng dùng chung: PostgreSQL, Keycloak, RustFS, Kafka, Observability

> "Dùng chung" = không thuộc nghiệp vụ nào nhưng mọi service phụ thuộc. Phần này
> giải thích **từng biến cấu hình** của 4 nhóm hạ tầng và **vì sao** chọn giá trị
> đó, kèm các bẫy đã gặp thật.

---

## 1. PostgreSQL (Neon — managed, ngoài cụm)

### 1.1 Cách nối

Cả 6 service đọc **cùng một** Secret `db-secret` (4 key), nhưng **khác `DB_NAME`**
(chart quy định):

```
DB_HOST, DB_PORT, DB_USERNAME, DB_PASSWORD   ← Secret db-secret  (dùng chung)
DB_NAME = assignment_db | submission_db | executor_db | result_db | ai_db
```

| Service | `DB_NAME` |
|---|---|
| course-service | `assignment_db` |
| submission-service | `submission_db` |
| executor-service | `executor_db` |
| result-service | `result_db` |
| ai-assistant-service | `ai_db` |
| api-gateway | — (không dùng) |

Keycloak dùng Secret **riêng** `keycloak-db` với `KEYCLOAK_DB_URL` (JDBC URL đầy
đủ, thường là database `keycloak` riêng) — tách khỏi `db-secret` vì Keycloak không
phải service Spring của đồ án.

### 1.2 Vì sao dùng Neon (serverless Postgres)

| Ưu | Nhược (đã gặp thật) |
|---|---|
| Không phải chạy StatefulSet Postgres trên node 8 GB (tiết kiệm ~300–500 MB + PVC) | Compute **tự suspend** khi rỗi; request đầu tiên phải chờ ~10–15s để wake up |
| Backup, PITR, TLS do nhà cung cấp lo | Phụ thuộc Internet: mất mạng ⇒ mọi API 500 |
| Năm database tách biệt dễ tạo/xoá | Trần connection theo gói ⇒ pool phải nhỏ |

**Hệ quả thiết kế quan trọng:** vì Neon wake-up chậm, readiness probe của
ai-assistant-service trỏ `/actuator/health/readiness` (không chạm DB) thay vì
`/actuator/health` (có indicator `db`). Với timeout 1s mặc định, probe DB sẽ fail
3 lần liên tiếp và kubelet restart pod — đã xảy ra ngày 2026-10-17.

### 1.3 Kiểm tra kết nối

```bash
kubectl -n web-grading get secret db-secret -o jsonpath='{.data.DB_HOST}' | base64 -d; echo
kubectl -n web-grading logs deploy/grading-course-service | grep -i hikari | head
```

Lưu ý: `DB_HOST` sai ⇒ pod vẫn **Ready** (Hikari khởi tạo lazy) nhưng mọi API 500;
`DB_PASSWORD` sai ⇒ `/actuator/health` = DOWN ⇒ readiness fail ⇒ pod không nhận
traffic. Hai kiểu hỏng khác nhau, dễ chẩn đoán nhầm.

---

## 2. Keycloak — OIDC provider

### 2.1 Cấu hình từng biến

| Env | Giá trị | Vai trò / vì sao |
|---|---|---|
| `KC_DB` | `postgres` | Dùng Postgres (Neon), không dùng H2 mặc định |
| `KC_DB_URL` | từ Secret `keycloak-db` | JDBC URL đầy đủ (đã gồm host/port/db) |
| `KC_DB_USERNAME` / `KC_DB_PASSWORD` | từ Secret `keycloak-db` | Credential DB |
| `KC_BOOTSTRAP_ADMIN_USERNAME` / `..._PASSWORD` | từ Secret, `optional: true` | Chỉ dùng ở **lần khởi động đầu** để tạo admin; các lần sau bị bỏ qua |
| `KC_HTTP_PORT` | `8080` | Cổng HTTP trong container (khớp Service/Ingress) |
| `KC_HTTP_ENABLED` | `true` | Cho phép HTTP (TLS do Cloudflare) |
| `KC_HOSTNAME_STRICT` | `true` | Không cho Host header tùy ý quyết định URL sinh ra |
| `KC_HOSTNAME` | `https://web-dev1-keycloak.vucongtuanduong.dpdns.org` | **Issuer** trong token = `<KC_HOSTNAME>/realms/ptit-wgs`. Phải khớp `KEYCLOAK_ISSUER_URI` của gateway |
| `KC_HOSTNAME_ADMIN` | như trên | Host cho Admin Console (dùng khi cần tách host admin) |
| `KC_PROXY` | `edge` | Tin `X-Forwarded-*` từ proxy (Cloudflare/Traefik) ⇒ redirect và URL tuyệt đối đúng scheme `https` |
| `JAVA_OPTS_APPEND` | `-XX:MaxRAMPercentage=60 -XX:InitialRAMPercentage=20 -Xss512k` | Ép heap theo **limit container** (768Mi ⇒ heap ~460Mi), không theo RAM node; `-Xss512k` giảm stack mỗi thread HTTP |
| `KC_METRICS_ENABLED` | `false` | Không scrape Keycloak ⇒ tắt endpoint Micrometer cho gọn |

### 2.2 Vì sao `args: [start-dev]` và điều cần nói thêm

`start-dev` bật chế độ dev: khởi động nhanh, không cần cấu hình cache/cluster, log
cảnh báo rõ "not for production". Với staging 1 node, đây là lựa chọn hợp lý; nếu
lên production phải chuyển sang `start` + `KC_CACHE=ispn` + TLS nội bộ + backup DB.

### 2.3 Realm và client (phần hay bị hỏi)

| Client | Loại | Dùng cho |
|---|---|---|
| `web-grading-fe` | Public, PKCE, **Direct Access Grants OFF** | Trình duyệt (FE React) |
| `wgs-postman` | Public/confidential tuỳ cấu hình, password grant ON | Test API bằng Postman (lấy token bằng password grant) |
| `wgs-user-service` | Confidential, service account có quyền `manage-users` | Gateway gọi Admin API (tìm user, reset password) |
| `wgs-password-verify` | Confidential, password grant ON | Gateway **xác minh mật khẩu hiện tại** khi user đổi mật khẩu |

Vì `web-grading-fe` tắt Direct Access Grants (Phase 3), gateway không thể dùng nó
để verify password ⇒ cần client riêng `wgs-password-verify`. Đây là lý do tồn tại
cặp biến `KEYCLOAK_PASSWORD_CLIENT_ID/SECRET`.

Gateway **không** kiểm tra `azp`/client_id, chỉ verify chữ ký + `iss`, nên token
từ `wgs-postman` đi qua gateway y như token từ FE.

### 2.4 Tài nguyên và vì sao

| Thông số | Giá trị | Lý do |
|---|---|---|
| requests | 100m / 384Mi | Đủ cho 1 realm nhỏ, khởi động nhanh |
| limits | 500m / 768Mi | Có trần để kubelet có căn cứ evict; heap ~460Mi |
| replicas | 1 | Không HA (1 node); `start-dev` cũng không hỗ trợ cluster |

---

## 3. RustFS — object storage S3-compatible

### 3.1 Từng biến

| Env | Giá trị | Vai trò |
|---|---|---|
| `RUSTFS_ROOT_USER` / `RUSTFS_ROOT_PASSWORD` | từ Secret `rustfs-secret` (`RUSTFS_ACCESS_KEY`/`RUSTFS_SECRET_KEY`) | Credential root; **cùng** Secret mà client đọc ⇒ server/client không lệch |
| `args` | `server /data --console-address :9001` | Chạy chế độ server, dữ liệu ở `/data` (PVC), console ở 9001 |
| `RUSTFS_NOTIFY_ENABLE` | `on` | Bật hệ thống event |
| `RUSTFS_NOTIFY_WEBHOOK_ENABLE_PRIMARY` | `on` | Bật webhook "primary" |
| `RUSTFS_NOTIFY_WEBHOOK_ENDPOINT_PRIMARY` | `http://grading-submission-service:8082/api/v1/submissions/webhook/upload-complete` | Khi object upload xong, gọi submission-service |
| `RUSTFS_NOTIFY_WEBHOOK_QUEUE_DIR_PRIMARY` | `/tmp/rustfs-events` | Nơi xếp hàng event khi webhook lỗi (retry) |
| `RUSTFS_OUTBOUND_ALLOW_ORIGINS` | `http://grading-submission-service:8082` | Cho phép RustFS gọi ra đúng origin đó |
| `RUSTFS_CORS_ALLOWED_ORIGINS` | 3 origin (localhost:5173, FE staging, localhost:5174) | Cho browser PUT presigned URL (xem [05](05-ingress-va-cloudflare.md) §6) |
| `image` | `rustfs/rustfs:1.0.5` + `IfNotPresent` | Ghim phiên bản: `latest` + `IfNotPresent` khiến mỗi node giữ bản build đầu tiên ⇒ phiên bản không xác định |
| resources | req 50m/128Mi, lim 500m/512Mi | Rust/tokio không có heap JVM; trần để upload lớn không ăn RAM của pod Java |

### 3.2 Vòng đời một file upload

```
1. FE  → gateway → submission-service: POST /api/v1/submissions/presign
2. submission-service: build objectName = "submissions/<submissionId>.zip"
                       ký presigned PUT bằng SDK (endpoint nội bộ, host public)
3. FE  → PUT https://web-dev1-rustfs-api.../<bucket>/submissions/<id>.zip
4. RustFS lưu file vào PVC, phát webhook tới submission-service
5. submission-service: xác thực, cập nhật DB, publish Kafka `wgs-events-deploy`
6. executor tiêu thụ event → chấm bài
```

Chi tiết dễ sai: `buildObjectName` trả `"submissions/" + submissionId + ".zip"`
(không phải thư mục con ngẫu nhiên) ⇒ nếu đổi quy ước này phải đổi cả nơi đọc.

### 3.3 PVC và dữ liệu

`rustfs-pvc`: 10Gi, `ReadWriteOnce`, storage class mặc định `local-path` ⇒ dữ liệu
nằm trên đĩa node, **không** nhân bản. Mất node = mất file bài nộp (DB vẫn còn
metadata). Đây là lý do phần "Hướng phát triển" của báo cáo có mục backup.

---

## 4. Kafka (Aiven) + Kafka UI

> Cơ chế **SASL/SCRAM**, TLS truststore, chuỗi JAAS và cách chẩn đoán lỗi
> kết nối: xem [docs/kafka/README.md](../kafka/README.md). Mục dưới đây chỉ nêu
> cấu hình đang chạy trong cụm.

### 4.1 Kafka managed

| Thông số | Giá trị | Ghi chú |
|---|---|---|
| Bootstrap | Secret `kafka-aiven-credentials/bootstrap-servers` | Host:port của Aiven |
| Bảo mật | `SASL_SSL` + `SCRAM-SHA-256` | Cả 6 biến liên quan nằm trong Secret (username/password/ca.pem) |
| CA | `/etc/kafka/secrets/ca.pem` (volume từ Secret) | Aiven dùng CA riêng ⇒ phải mount, không dùng CA hệ thống |
| Topic | `wgs-events-deploy` | Khai trong values (`wgs.events.topic`) ⇒ submission dùng để **publish**, executor để **subscribe** |
| Ai dùng | submission-service (producer), executor-service (consumer) | |

Cấu hình Kafka trong pod (chart):

```yaml
env:
  - name: KAFKA_BOOTSTRAP_SERVERS   # secretKeyRef, optional
  - name: KAFKA_USERNAME            # secretKeyRef, optional
  - name: KAFKA_PASSWORD            # secretKeyRef, optional
  - name: KAFKA_CA_PATH             # /etc/kafka/secrets/ca.pem
volumeMounts:
  - name: kafka-ca                  # secret kafka-aiven-credentials, item ca.pem
    mountPath: /etc/kafka/secrets
```

`optional: true` ở 3 biến credential là có chủ đích: service vẫn khởi động được
khi chưa cấu hình Kafka (dùng cho môi trường chỉ test API read). Nhưng khi đó
**upload thành công mà không có event** ⇒ bài nằm mãi `PENDING`.

### 4.2 Kafka UI (chỉ để quan sát)

| Env | Vai trò |
|---|---|
| `KAFKA_CLUSTERS_0_NAME` = `aiven-grading` | Tên hiển thị |
| `KAFKA_CLUSTERS_0_BOOTSTRAPSERVERS` | từ Secret |
| `KAFKA_CLUSTERS_0_PROPERTIES_SECURITY_PROTOCOL` = `SASL_SSL` | |
| `KAFKA_CLUSTERS_0_PROPERTIES_SASL_MECHANISM` = `SCRAM-SHA-256` | |
| `KAFKA_CLUSTERS_0_PROPERTIES_SASL_JAAS_CONFIG` | `ScramLoginModule required username="$(username)" password="$(password)";` — biến `${username}`/`${password}` được `envFrom` bơm vào |
| `SSL_TRUSTSTORE_TYPE` = `PEM`, `SSL_TRUSTSTORE_LOCATION` = `/etc/kafka/secrets/ca.pem` | Truststore PEM |
| `dnsPolicy: None`, nameserver `8.8.8.8`, search `aivencloud.com` | Phân giải tên broker Aiven mà không phụ thuộc DNS cụm |
| resources | req 128Mi (hạ từ 256Mi vì request giữ chỗ vô ích), lim 512Mi |
| readiness | `/actuator/health`, initialDelay 20s |

Kafka UI **không** thuộc đường chạy nghiệp vụ: tắt bằng
`kubectl -n web-grading scale deploy/kafka-ui --replicas=0` khi không cần.

---

## 5. Observability "Lite": Prometheus + Grafana + Tempo

### 5.1 Kiến trúc (không có collector trung gian)

```
service (6 pod) ──pull /actuator/prometheus (30s)──► Prometheus ──query──► Grafana
service (6 pod) ──push OTLP/HTTP :4318────────────► Tempo      ──query──► Grafana
Tempo ──remote_write span metrics / service graph──► Prometheus
```

Không có OTel Collector, không Loki, không Mimir, không Alloy, không Pyroscope,
không Alertmanager, không node-exporter, không kube-state-metrics. Đây là quyết
định vì RAM, được ghi rõ trong `deploy/observability/README.md` ("Do not re-add
them on the 8 GB box").

### 5.2 Prometheus — tham số và ý nghĩa

| Key | Giá trị | Vì sao |
|---|---|---|
| `prometheus.prometheusSpec.retention` | `3d` | 3 ngày đủ để xem lại một buổi demo/kiểm thử |
| `retentionSize` | `1500MB` | Chặn cứng **trước** khi PVC 2Gi đầy (Prometheus còn giữ head chunks) |
| `size` / `storageClassName` | `2Gi` / `local-path` | PVC trên đĩa node |
| `enableRemoteWriteReceiver` | `true` | Để Tempo `remote_write` được metrics vào |
| `scrape_interval` (trong `additionalScrapeConfigs`) | `30s` | Đủ mịn cho dashboard, giảm write amplification |
| `kubernetes_sd_configs.role: pod`, namespace `web-grading` | | Tự phát hiện pod, không cần khai từng Service |
| relabel: `app` ∈ 6 tên service | | Loại Keycloak/RustFS/Kafka UI khỏi scrape |
| relabel: `pod_phase=Running`, `pod_ready=true` | | Không scrape pod đang chết |
| relabel: `container_port ∈ 8080..8084, 8086` | | **Loại sidecar dind (2375)** khỏi scrape |
| **không** dùng `bearer_token_file` | | Token ServiceAccount gắn vào request làm gateway trả 401 trước `permitAll()` ⇒ metric gateway "tối" |
| `kubelet.serviceMonitor.interval` / `cAdvisorInterval` | `30s` / `30s` | cAdvisor mặc định 10s là lãng phí trên 1 node |
| `kubeControllerManager/kubeScheduler/kubeProxy/kubeEtcd.enabled` | `false` | k3s chạy chúng trong 1 process ⇒ nếu bật sẽ có target luôn DOWN |
| `nodeExporter.enabled` / `kubeStateMetrics.enabled` | `false` | **camelCase** là dependency condition được dùng trong values; đã render chart đang pin `92.11.0` và xác nhận không có DaemonSet exporter |
| `alertmanager.enabled` | `false` | Không có ai trực on-call |
| `defaultRules.create` | `false` | Không tạo bộ rule mặc định (tránh alert vô chủ) |
| resources | req 100m/256Mi, lim 500m/768Mi | |

### 5.2.1 Giải thích YAML `kube-prometheus-stack-values.yaml`

File `deploy/observability/charts/kube-prometheus-stack-values.yaml` là **Helm values**, không phải Kubernetes manifest để `kubectl apply`. `deploy/observability/install.sh` tải chart OCI `kube-prometheus-stack` phiên bản `92.11.0`, tạo/cập nhật release `monitoring` trong namespace `observability` và truyền file này bằng `-f`. Các đường dẫn bên dưới là key trong values của chart, không nhất thiết cùng tên với object/resource sau khi render.

```text
kube-prometheus-stack-values.yaml
├── defaultRules
├── grafana
├── prometheusOperator
├── prometheus
├── kubelet
├── kubeControllerManager / kubeScheduler / kubeProxy / kubeEtcd
├── nodeExporter
├── kubeStateMetrics
└── alertmanager
```

#### `defaultRules`

- `defaultRules.create: false`: không tạo các PrometheusRule mặc định của chart. Stack chỉ thu thập và lưu metric; không cài bộ cảnh báo mặc định. Vì Alertmanager cũng tắt nên hiện chưa có pipeline cảnh báo từ stack này.

#### `grafana`

- `enabled: true`: cài Grafana cùng release `monitoring`.
- `defaultDashboardsEnabled: false`: không cài sẵn các dashboard tổng quát của chart. Dashboard có thể được import/tạo thủ công; values không tự dựng dashboard ứng dụng.
- `forceDeployDatasources: true`: vẫn render ConfigMap provision datasource do chart quản lý trong khi datasource sidecar đang tắt. Cấu hình datasource được cung cấp dưới `additionalDataSources`.
- `sidecar.dashboards.enabled: false`: không chạy sidecar theo dõi ConfigMap dashboard.
- `sidecar.datasources.enabled: false`: không chạy sidecar dò ConfigMap datasource. Đây là quyết định để tránh race lúc sidecar ghi file sau khi Grafana đã đọc thư mục provisioning; ConfigMap datasource được mount thẳng vào Pod ở dưới.
- `sidecar.datasources.defaultDatasourceEnabled: false`: tắt datasource mặc định do chart tự thêm. Tên key trong chart là số ít `defaultDatasourceEnabled`; không đổi thành `defaultDatasourcesEnabled`.
- `sidecar.datasources.label` / `labelValue`: đặt metadata selector/label datasource sidecar nếu cơ chế sidecar được dùng. Hiện sidecar bị tắt nên hai giá trị này không có nghĩa là có tiến trình sidecar đang chạy.
- `persistence.enabled: true`, `size: 2Gi`, `storageClassName: local-path`: tạo PVC cục bộ cho dữ liệu Grafana như user và cấu hình/datasource state. `local-path` gắn dữ liệu vào node; PVC này không phải backup ngoài node.
- `resources.requests` và `resources.limits`: request `200m` CPU, `384Mi` RAM; limit `750m` CPU, `768Mi` RAM. Request dùng để scheduler xếp Pod, limit là ngưỡng cgroup; không hiểu limit là mức dùng cố định.
- `adminUser: admin`: tên tài khoản quản trị khởi tạo.
- Không khai `adminPassword` trong YAML. Script lấy `GRAFANA_ADMIN_PASSWORD` từ file gitignored `.env.observability`, escape ký tự Helm đặc biệt rồi truyền `--set-string grafana.adminPassword=...`; như vậy credential không nằm trong Git/values.
- `extraConfigmapMounts`: mount ConfigMap `{{ .Release.Name }}-kube-prometheus-grafana-datasource` (với release cố định `monitoring`, tên thực tế `monitoring-kube-prometheus-grafana-datasource`) vào file `/etc/grafana/provisioning/datasources/datasource.yaml`; `subPath: datasource.yaml` chọn đúng key file và `readOnly: true` không cho container sửa ConfigMap. Mount `subPath` không cập nhật nóng; đổi datasource cần restart Deployment Grafana.
- `additionalDataSources`: khai báo hai nguồn dữ liệu cụ thể:
  - Prometheus: `type: prometheus`, UID cố định `prometheus`, `access: proxy`, URL DNS service trong cluster tới cổng 9090, `isDefault: true`; `editable: false` tránh drift cấu hình qua UI. `jsonData.httpMethod: POST` và `timeInterval: 30s` khớp chu kỳ scrape.
  - Tempo: `type: tempo`, UID `tempo`, URL `http://tempo.observability.svc.cluster.local:3200`; `editable: false`. `tracesToMetrics.datasourceUid: prometheus` liên kết trace sang metric; `streamingEnabled.search: true` bật tìm kiếm streaming; `metrics: false` tránh metric streaming nhưng không tắt truy vấn metrics qua `query_range`.
- `grafana.ini.server.domain`: hostname công khai của Grafana; `root_url: "https://%(domain)s/"` dùng domain làm URL tuyệt đối; `serve_from_sub_path: false` vì Ingress phục vụ ở `/`, không có prefix như `/grafana`.
- `grafana.ini.auth.anonymous.enabled: false`: không cho truy cập ẩn danh; `users.allow_sign_up: false`: tắt tự đăng ký account. Đây là map INI phẳng theo section, không lồng `auth: {anonymous: ...}` vì chart sẽ stringify map con thành giá trị INI không hợp lệ.

#### `prometheusOperator`

- `resources.requests` `50m` CPU / `64Mi` RAM và `limits` `200m` / `256Mi`: giới hạn controller vận hành của Prometheus Operator. Operator theo dõi các custom resources và reconcile Prometheus/Grafana; nó khác Prometheus server là tiến trình scrape/lưu metric.

#### `prometheus`

- `enabled: true`: bật Prometheus server.
- `prometheusSpec.enableRemoteWriteReceiver: true`: mở receiver endpoint cho Tempo metrics-generator remote-write span metrics/service graph vào Prometheus. Đây là luồng Tempo → Prometheus, khác chiều với scrape backend.
- `storageClassName: local-path`, `size: 2Gi`: PVC TSDB của Prometheus trên đĩa local node.
- `retention: 3d`, `retentionSize: "1500MB"`: xóa dữ liệu cũ theo thời gian hoặc khi chạm ngưỡng dung lượng, tránh dùng kín PVC 2Gi. Hai ngưỡng cùng hoạt động; retention size thấp hơn dung lượng PVC để còn chỗ cho TSDB head/chunks.
- `additionalScrapeConfigs: |` là một **chuỗi YAML lồng** được chart đưa vào cấu hình scrape Prometheus:
  - `job_name: backend-services`, `metrics_path: /actuator/prometheus`, `scheme: http`, `scrape_interval: 30s`: scrape endpoint Actuator qua HTTP nội bộ, không đi Ingress.
  - `kubernetes_sd_configs.role: pod` + namespace `web-grading`: Prometheus dùng Kubernetes service discovery để tự tìm Pod trong namespace app. Credential/ServiceAccount ở đây dùng hỏi Kubernetes API để khám phá Pod, không tự động gắn Bearer token vào request scrape đến từng ứng dụng.
  - Các mục `relabel_configs` được áp dụng theo thứ tự. `action: keep` trên nhãn app chỉ giữ 6 service đã nêu; tiếp theo chỉ giữ Pod phase `Running`, readiness `true`, và container port đúng regex `8080|8081|8082|8083|8084|8086`. Bước port loại cổng sidecar DinD 2375; bộ lọc app loại Keycloak/RustFS/Kafka UI.
  - Các rule cuối copy Kubernetes namespace, pod name, app label sang metric labels `namespace`, `pod`, `service`, giúp query như `up{service="api-gateway"}`.
  - Không khai `bearer_token_file`/`tls_config` cho target app: scrape endpoint Actuator không cần token, và Bearer token có thể khiến OAuth resource-server của API Gateway trả 401 trước permit của actuator.
- `prometheus.service.enabled: true`, `type: ClusterIP`: Prometheus chỉ có Service nội bộ để Grafana/Tempo truy cập; values này không tạo Ingress public.
- `prometheus.resources`: request `100m` CPU / `256Mi` RAM; limit `500m` / `768Mi` RAM.

#### Scrape kubelet, exporters và thành phần bị tắt

- `kubelet.serviceMonitor.interval: 30s`, `cAdvisorInterval: 30s`: hạ chu kỳ cAdvisor từ mặc định nhanh hơn để giảm write load trên node đơn; vẫn thu thập metric container nhưng độ phân giải là 30 giây.
- `kubeControllerManager.enabled`, `kubeScheduler.enabled`, `kubeProxy.enabled`, `kubeEtcd.enabled` đều `false`: chart không tạo scrape targets các component control-plane riêng. Trong k3s, các thành phần này không được triển khai thành Pod riêng theo kiểu kubeadm; bật mặc định tạo target không khả dụng.
- `nodeExporter.enabled: false`: không cài DaemonSet exporter metric host.
- `kubeStateMetrics.enabled: false`: không cài exporter trạng thái object Kubernetes.
- `alertmanager.enabled: false`: không chạy Alertmanager. Khi thay đổi bật lại cần đồng thời thiết kế route/receiver thực nhận cảnh báo; chỉ bật chart không tự tạo người trực on-call.
- Hai switch `nodeExporter.enabled` và `kubeStateMetrics.enabled` là dependency condition của chart đã pin; giữ đúng camelCase. Sau khi nâng chart, render lại để xác nhận values vẫn được chart nhận và không xuất hiện DaemonSet/Pod ngoài dự kiến.

#### Cách kiểm tra thay đổi values trước/sau khi cài

```bash
# Pull chart đúng version như install.sh rồi render với cùng values
TMP_CHART_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_CHART_DIR"' EXIT
helm pull oci://ghcr.io/prometheus-community/charts/kube-prometheus-stack \
  --version 92.11.0 -d "$TMP_CHART_DIR"
helm template monitoring "$TMP_CHART_DIR/kube-prometheus-stack-92.11.0.tgz" \
  --namespace observability \
  -f deploy/observability/charts/kube-prometheus-stack-values.yaml >/dev/null
echo 'Helm render thành công'

# Kiểm tra resource quan trọng sau khi cài
kubectl get pods,svc,pvc -n observability
kubectl get servicemonitor,prometheusrule -n observability
kubectl get pods -n observability | grep -E 'node-exporter|kube-state-metrics' || true
```

Render chỉ kiểm tra chart output, không tương đương deploy. Chart có thể render Secret với giá trị mặc định nếu không truyền password, vì vậy lệnh trên ẩn toàn bộ output; không truyền password thật hoặc in/lưu output có Secret vào log/chia sẻ. Script chỉ truyền `--set-string grafana.adminPassword` ở bước cài để không hardcode credential trong values.

### 5.3 Grafana — 3 quyết định đáng nói

1. **Tắt sidecar** (`sidecar.dashboards.enabled: false`,
   `sidecar.datasources.enabled: false`) và **mount trực tiếp** ConfigMap
   datasource vào `/etc/grafana/provisioning/datasources/datasource.yaml`
   (`extraConfigmapMounts` + `forceDeployDatasources: true`).
   *Vì sao:* sidecar ghi file **sau** khi Grafana đã đọc thư mục ⇒ lần cài mới có
   thể lên với danh sách datasource rỗng; sidecar còn cần thêm image từ quay.io và
   RBAC watch ConfigMap.
   *Cái giá:* mount dùng `subPath` nên sửa `additionalDataSources` phải
   `kubectl -n observability rollout restart deploy/monitoring-grafana`.
2. **Khai báo tường minh 2 datasource** (`Prometheus` uid `prometheus` isDefault,
   `Tempo` uid `tempo`) và tắt provisioning mặc định
   (`defaultDatasourceEnabled: false`). *Vì sao:* provisioning mặc định luôn thêm
   datasource Alertmanager, mà Alertmanager không tồn tại ⇒ Grafana hiện một
   datasource chết.
3. **`grafana.ini` phải là host thật** — Helm **không** expand `${...}` trong
   values file, nên giá trị kiểu `"${GRAFANA_DOMAIN:-...}"` sẽ thành domain rác và
   làm hỏng redirect. Hiện tại: `domain` + `root_url` = host public.

Datasource Tempo cần thêm:

| Key | Giá trị | Vì sao |
|---|---|---|
| `jsonData.tracesToMetrics.datasourceUid` | `prometheus` | Nút "View related metrics" trong trace view |
| `jsonData.streamingEnabled.search` | `true` | TraceQL search dùng gRPC trên port 3200 |
| `jsonData.streamingEnabled.metrics` | `false` | Giảm tải; `\| rate()` vẫn chạy qua `query_range` |

### 5.4 Tempo — tham số và bẫy

Helm values của Tempo nằm ở `deploy/observability/charts/tempo-values.yaml`. Script cài chart OCI `grafana-community/tempo` phiên bản chart `2.4.0` (app Tempo `2.10.8`), release `tempo`, namespace `observability`. Các key của chart được lồng dưới `tempo:`; một số cấu hình Helm chart như `persistence` và `serviceMonitor` nằm ở root. Không phải mọi key có tên giống nhau đều thuộc cùng namespace.

| Key | Giá trị | Vì sao |
|---|---|---|
| `tempo.memBallastSizeMbs` | `0` | Tempo 2.x mặc định ballast **1 GiB** ⇒ gấp đôi limit container ⇒ OOMKill liên tục |
| `tempo.extraEnv GOMEMLIMIT` | `800MiB` | Giữ heap Go dưới limit 1Gi (local-blocks cần RAM cho trace buffer) |
| `tempo.retention` | `24h` | Đủ cho debug một ngày |
| `tempo.streamOverHttpEnabled` | `true` | **Bắt buộc**: thiếu cờ này Tempo trả HTTP/1.1 trên 3200 và Grafana báo `http2: frame too large ... looked like an HTTP/1.1 header` |
| `metricsGenerator.enabled` | `true` | Sinh `traces_spanmetrics_*` + service graph ⇒ nguồn cho ô "Span rate" của Traces Drilldown |
| `metricsGenerator.remoteWriteUrl` | `http://monitoring-kube-prometheus-prometheus.observability...:9090/api/v1/write` | Đẩy metric sang Prometheus |
| `metricsGenerator.storage.path` | `/var/tempo/generator/wal` | **Không** dùng `/var/tempo/wal` (WAL của trace storage) — dùng chung sẽ hỏng cả hai |
| `metricsGenerator.processor.local_blocks.flush_to_storage` | `true` | Query được cửa sổ > 1h và không mất dữ liệu khi pod restart |
| `tempo.overrides.defaults.metrics_generator.processors` | `service-graphs`, `span-metrics`, `local-blocks` | Thiếu block này Tempo vẫn chạy generator nhưng **không sinh metric nào** ⇒ "Span rate: No data" |
| probe `liveness/readiness` | `/ready` port **3200** | 3200 là HTTP API; chart mặc định đã đúng, khai tường minh để không bị đổi âm thầm |
| resources | req 100m/256Mi, lim 500m/1Gi | local-blocks giữ trace trong RAM trước khi cắt block |

**Nguyên tắc số 1 khi sửa chart Tempo:** không override `config:` ở cấp gốc. Chart
render `tempo.yaml` từ các khoá dưới `tempo.*`; đặt `config: |` ở gốc sẽ **bỏ qua
im lặng** toàn bộ nhánh `tempo.*` (probe, service, metricsGenerator…).

#### Giải thích cấu trúc `tempo-values.yaml`

- `tempo.repository: grafana/tempo`, `pullPolicy: IfNotPresent`: chọn image repository và chính sách kéo image. Chart version được pin ở install script; tag image không đặt trong values nên dùng app version mặc định mà chart `2.4.0` khai báo.
- `memBallastSizeMbs: 0`: không cấp trước ballast 1 GiB vốn có thể chiếm gần hết RAM limit.
- `extraEnv`: đưa `GOMEMLIMIT=800MiB` vào process Go của Tempo để garbage collector biết ngưỡng heap mục tiêu; đây không phải Kubernetes `resources.limits` thay thế.
- `reportingEnabled: false`: tắt telemetry báo cáo usage về phía phát hành.
- `retention: 24h`: thời gian giữ trace trong backend local; PVC 2Gi bên dưới vẫn là giới hạn dung lượng độc lập.
- `streamOverHttpEnabled: true`: cấu hình endpoint HTTP/2 cho Grafana Tempo datasource streaming; không đồng nghĩa bật gRPC receiver riêng.
- `metricsGenerator.enabled`, `remoteWriteUrl`: chạy metrics-generator và đẩy span metrics/service graph sang URL receiver của Prometheus. `registry.external_labels.source: tempo` đánh dấu origin metric.
- `metricsGenerator.storage.path` và `traces_storage.path`: WAL và block trace tạm của generator đặt trong thư mục riêng dưới `/var/tempo/generator/`; không dùng chung trace storage WAL.
- `metricsGenerator.processor.span_metrics.enable_target_info`: sinh nhãn `target_info` để liên kết service/pod/instance trong trace-to-metrics.
- `processor.service_graphs.wait: 10s`: thời gian chờ ghép span client/server trước khi tạo cạnh service graph.
- `processor.local_blocks.flush_to_storage: true`: flush block sinh bởi local-blocks ra storage để truy vấn và phục hồi qua restart.
- `overrides.defaults.metrics_generator.processors`: danh sách processor được kích hoạt cho tenant mặc định. Khai báo processor dưới `metricsGenerator.processor` mới chỉ định cấu hình; danh sách này mới yêu cầu pipeline chạy chúng.
- `livenessProbe` / `readinessProbe`: gọi `/ready` qua HTTP port 3200; liveness xác định lúc restart container, readiness quyết định Pod có nhận traffic Service. `initialDelaySeconds`, `periodSeconds`, `timeoutSeconds`, `failureThreshold`, `successThreshold` điều khiển nhịp và ngưỡng probe; không thay thế startupProbe ở ứng dụng JVM.
- `resources`: Tempo request `100m` CPU/`256Mi`, limit `500m`/`1Gi`. Local-blocks cần RAM đệm trace nên memory limit lớn hơn request.
- Root `persistence.enabled: true`, `size: 2Gi`, `storageClassName: local-path`: chart tạo PVC gắn tới thư mục local trên node. Đường dẫn dữ liệu bền qua vòng đời Pod nhưng không qua hỏng/mất node.
- Root `serviceMonitor.enabled: false`: không tạo ServiceMonitor để Operator tự scrape metric nội bộ Tempo; Prometheus chỉ nhận metric được metrics-generator remote-write.

Thứ tự dependency khi triển khai: Tempo được cài trước Prometheus trong script, nhưng remote-write URL chỉ hoạt động sau khi Prometheus service sẵn sàng. Vì vậy nếu Tempo khởi động trước, cần xác minh remote-write được retry/metric bắt đầu xuất hiện sau khi release `monitoring` hoàn tất; không xem trạng thái Helm thành công của Tempo là bằng chứng remote-write đã nhận dữ liệu.

### 5.5 Phía ứng dụng: cần gì để có metric/trace

`deploy/observability/templates/application-observability.yaml` là **mẫu để chép/merge thủ công**, không phải manifest cài bằng Helm/Kubernetes; `install.sh` không đọc file này. Chỉ lấy các nhánh `management:` và `logging:` để đồng bộ cấu hình quan sát. Hai nhánh mẫu `server.port: 8082` và `spring.application.name: submission-service` là giá trị của service ví dụ, phải giữ/điều chỉnh theo từng service, không copy đè lên các dịch vụ khác. Bảng dưới mô tả phần observability:

| Key | Giá trị | Vai trò |
|---|---|---|
| `management.endpoints.web.exposure.include` | `health,info,prometheus` | Mở endpoint để Prometheus pull |
| `management.tracing.sampling.probability` | `${OTEL_TRACES_SAMPLING_PROBABILITY:1.0}` | 1.0 = 100% (staging); production nên 0.1–0.3 |
| `management.tracing.export.enabled` | `true` | Bật export trace |
| `management.opentelemetry.tracing.export.otlp.endpoint` | `http://tempo.observability.svc.cluster.local:4318/v1/traces` | Đích OTLP |
| `management.otlp.metrics.export.enabled` | `false` | Prometheus **pull** rồi; bật OTLP metrics sẽ đẩy sang Tempo (không nhận metrics) mỗi 60s |
| `logging.pattern.level` | `%5p [service,%X{traceId:-},%X{spanId:-}]` | In traceId/spanId ra log — **camelCase**, vì micrometer-tracing-bridge-otel đặt MDC key là `traceId` (không phải `trace_id`) |
| `logging.level.root`, `vn.edu.ptit`, `org.springframework.web`, `io.micrometer.tracing` | INFO / DEBUG / INFO / INFO trong mẫu | Mức log ví dụ; điều chỉnh theo service/môi trường, không cần thiết để Prometheus scrape hay Tempo nhận trace |

Các dịch vụ hiện có `management` riêng trong `src-services/<service>/src/main/resources/application.yaml`; khi sửa mẫu phải kiểm tra từng service đã đồng bộ cấu hình thực tế chưa. Mẫu không được tự động nạp chỉ vì nằm dưới `deploy/observability/templates/`.

### 5.6 Ingress Grafana — manifest Kubernetes

`deploy/observability/manifests/ingress/grafana.yaml` là manifest Kubernetes thật, được `install.sh` áp dụng sau Helm release. Nó không cài Grafana; nó chỉ mở route từ Traefik tới Service do Helm tạo.

| YAML field | Tác dụng |
|---|---|
| `apiVersion: networking.k8s.io/v1`, `kind: Ingress` | Chọn API Ingress chuẩn Kubernetes |
| `metadata.name: grafana`, `namespace: observability` | Tạo Ingress tên `grafana` trong namespace chứa Service Grafana |
| annotation `router.entrypoints: web` | Cho Traefik nhận route qua entrypoint HTTP nội bộ `web`; TLS/public hostname được xử lý ở lớp tunnel/edge theo deploy hiện tại |
| `spec.ingressClassName: traefik` | Gán Ingress cho controller Traefik |
| `rules[].host` | Khớp đúng hostname Grafana; phải đồng bộ với `grafana.ini.server.domain` và hostname DNS/tunnel |
| `paths[].path: /`, `pathType: Prefix` | Chuyển toàn bộ path dưới root host vào Grafana |
| backend Service `monitoring-grafana`, port `80` | Trỏ tới Service Grafana do Helm release `monitoring` sinh; đây là port Service, không phải container port Grafana |

`GRAFANA_DOMAIN` trong `.env.observability` hiện chỉ được `install.sh` dùng để in URL cuối cùng; script **không** render hostname vào file Ingress hoặc values. Đổi biến này một mình không đổi route. Nếu đổi domain phải cập nhật Ingress, `grafana.ini.server.domain` (và DNS/tunnel bên ngoài) cùng lúc.

### 5.7 File env và script phối hợp

- `.env.observability.example` là mẫu để copy thành `.env.observability` (gitignored). Bắt buộc thay password mẫu bằng password riêng trước khi cài. Không commit file có secret.
- `install.sh` nạp env, bắt buộc `GRAFANA_ADMIN_PASSWORD`, đặt domain mặc định nếu chưa có, escape dấu `\\` và `,` cho Helm `--set-string`, tải chart OCI và retry riêng bước `helm pull` tối đa 3 lần, tạo namespace nếu chưa có, chạy `helm upgrade --install` cho Tempo rồi kube-prometheus-stack, cuối cùng apply Ingress. Nó không áp dụng `application-observability.yaml`.
- `uninstall.sh` hỏi xác nhận trước khi `helm uninstall monitoring`, `helm uninstall tempo` và xóa Ingress `grafana`. Script không xóa PVC theo chủ ý để giữ metric/trace/Grafana data; kiểm tra và xóa PVC thủ công nếu thực sự muốn xóa dữ liệu.
- `deploy/observability/README.md` là runbook ngắn/quick start. Phần giải thích key values đầy đủ nằm ở mục 5.2.1, 5.4 và 5.5–5.7 của tài liệu này.

### 5.8 Ngân sách RAM của stack

| Thành phần | RAM request | RAM limit |
|---|---|---|
| Prometheus | 256Mi | 768Mi |
| Grafana | 384Mi | 768Mi |
| Tempo | 256Mi | 1Gi |
| prometheus-operator | 64Mi | 256Mi |
| **Tổng** | **960Mi** | **~2,8Gi** |

---

## 6. Thứ tự phụ thuộc khi dựng cụm (và vì sao)

```
1. namespace + Secret        ← mọi pod cần Secret trước khi start
2. PostgreSQL (Neon)         ← ngoài cụm, chỉ cần tồn tại + đúng credential
3. Keycloak                  ← service verify JWT cần issuer sống (không cần lúc boot)
4. RustFS                    ← submission cần endpoint + credential (không cần lúc boot)
5. Kafka (Aiven)             ← producer/consumer cần bootstrap + CA
6. 6 microservice (ArgoCD)   ← phụ thuộc 1..5
7. Ingress                   ← có thể trước hoặc sau, chỉ route
8. Observability             ← sau cùng, chỉ quan sát
```

Vì sao thứ tự này "mềm": hầu hết phụ thuộc là **runtime**, không phải **boot**.
Service vẫn khởi động khi Keycloak/RustFS/Kafka chưa sẵn sàng; lỗi xuất hiện ở
request đầu tiên. Đó là lý do phải có checklist kiểm tra sau deploy
([08](08-van-hanh-va-xu-ly-su-co.md)) chứ không chỉ nhìn "pod Running".

---

## 7. Trạng thái dữ liệu và backup

| Thành phần | Stateful? | Nơi lưu | Backup hiện tại |
|---|---|---|---|
| PostgreSQL (Neon) | Có | Managed | Neon PITR (do nhà cung cấp) |
| RustFS | Có | PVC `rustfs-pvc` 10Gi (`local-path`) | **Chưa có** — nằm trong Hướng phát triển |
| Prometheus | Có | PVC 2Gi | Không cần (metric 3 ngày) |
| Tempo | Có | PVC 2Gi | Không cần (trace 24h) |
| Grafana | Có | PVC 2Gi (dashboard do người dùng tạo) | Nên export JSON dashboard vào Git |
| Kafka (Aiven) | Managed | Aiven | Theo gói Aiven |
| Keycloak | Stateless (DB ở Neon) | `keycloak` DB | Theo Neon |

Câu trả lời mẫu khi bị hỏi "mất node thì sao": mất **file ZIP bài nộp** và
dashboard Grafana cục bộ; dữ liệu nghiệp vụ (điểm, bài tập, user) vẫn còn vì nằm
ở Neon. Đây là ranh giới stateful/stateless được thiết kế có chủ đích.
