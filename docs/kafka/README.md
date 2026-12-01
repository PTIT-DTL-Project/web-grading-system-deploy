# Kafka trên Aiven — SASL/SCRAM, TLS và cấu hình trong repo

> **Mục đích:** giải thích **cơ chế** đằng sau 6 dòng cấu hình Kafka trong repo:
> `security.protocol`, `sasl.mechanism`, `sasl.jaas.config`, truststore PEM và
> hostname verification. Đọc xong có thể tự dựng lại kết nối từ một client bất kỳ,
> đọc được log lỗi và biết phải sửa ở đâu.
>
> **Phạm vi:** submission-service (producer), executor-service (consumer), Kafbat UI.
> Không đi sâu vào thiết kế topic/envelope — phần đó ở
> [`../design/dind-kafka-aiven-plan.md`](../design/dind-kafka-aiven-plan.md).
>
> **Đọc kèm:** [deploy/06 §4](../deploy/06-ha-tang-dung-chung.md#4-kafka-aiven--kafka-ui)
> · [deploy/07 — Secrets](../deploy/07-secrets-va-bien-moi-truong.md)
> · [design/dind-kafka-aiven-plan.md](../design/dind-kafka-aiven-plan.md)

---

## 1. TL;DR

- Kafka **không** tự mã hoá đường truyền và **không** tự xác thực client. Aiven bật cả hai, client phải khai đúng.
- `SASL_SSL` = **TLS** (mã hoá + xác thực server) **rồi** **SASL** (xác thực client) ở bên trong.
- Repo dùng **SASL/SCRAM-SHA-256**: password không bao giờ gửi qua mạng, chỉ gửi một *proof* tính từ salt + nonce; hai bên xác thực lẫn nhau.
- Aiven dùng **CA riêng**, không nằm trong `cacerts` của JVM ⇒ phải mount `ca.pem` và khai `ssl.truststore.type=PEM`, nếu không sẽ gặp `PKIX path building failed`.
- Mọi credential đi qua biến `KAFKA_*` → Secret `kafka-aiven-credentials`; **không** có trong `values.yaml` hay image.

| Thuật ngữ | Nghĩa trong ngữ cảnh này |
|---|---|
| **TLS** | Mã hoá kênh TCP; client kiểm tra certificate của broker có do CA tin cậy ký và **đúng hostname** không |
| **SASL** | Khung bắt tay xác thực (RFC 4422), chạy **bên trong** kênh TLS đã thiết lập |
| **SCRAM** | Cơ chế SASL dùng challenge-response có salt (RFC 5802/7677) — thứ repo đang dùng |
| **JAAS** | Cách Kafka client cấu hình login module: một chuỗi `LoginModule required username=... password=...;` |
| **Truststore** | Tập certificate mà client tin; ở đây là một file PEM chứa CA của Aiven |
| **ACL** | Phân quyền theo topic/group — tầng thứ ba, độc lập với xác thực |

---

## 2. Ba lớp bảo mật của một kết nối Kafka

```
┌────────────────────────────────────────────────────────────┐
│ 3. Authorization (ACL) — user này được produce/fetch gì    │
├────────────────────────────────────────────────────────────┤
│ 2. Authentication (SASL) — user này là ai, chứng minh sao  │
├────────────────────────────────────────────────────────────┤
│ 1. Transport (TLS) — có ai đọc/sửa được gói tin không      │
└────────────────────────────────────────────────────────────┘
```

Ba lớp độc lập. Bật TLS mà không bật SASL thì broker vẫn cho **bất kỳ ai** produce/fetch. Bật SASL mà không bật TLS (`SASL_PLAINTEXT`) thì credential bị lộ trên đường truyền.

### 2.1 `security.protocol` chọn tổ hợp nào

| Giá trị | TLS | SASL | Dùng khi |
|---|---|---|---|
| `PLAINTEXT` | ✗ | ✗ | chỉ dev localhost |
| `SSL` | ✓ | ✗ | xác thực bằng **mTLS** (client certificate) |
| `SASL_PLAINTEXT` | ✗ | ✓ | **không dùng** — credential đi trần |
| `SASL_SSL` | ✓ | ✓ | **repo dùng** — chuẩn của mọi Kafka managed |

---

## 3. SASL là gì

SASL không phải một thuật toán; nó là **khung** để client và server thoả thuận một *cơ chế* xác thực. Kafka nhét SASL vào giao thức nhị phân của mình qua ba bước:

```
Client                                              Broker
  │  1. ApiVersions  (hai bên biết nhau hỗ trợ gì)       │
  │─────────────────────────────────────────────────────>│
  │  2. SaslHandshake: client đề xuất, server chọn       │
  │     mechanism = SCRAM-SHA-256                        │
  │<─────────────────────────────────────────────────────│
  │  3. SaslAuthenticate: các frame của mechanism        │
  │     (với SCRAM là 2 request/response)                │
  │<─────────────────────────────────────────────────────│
  │  4. Metadata / Produce / Fetch                       │
```

- **KIP-152** tách `SaslAuthenticate` khỏi `SaslHandshake` để lỗi xác thực trả về đúng error code (`SASL_AUTHENTICATION_FAILED`) thay vì đóng socket — nhờ vậy client log được lý do thật.
- Mechanism phải **khớp hai phía**. Client khai `SCRAM-SHA-256`, broker chỉ bật `PLAIN` ⇒ handshake trả `UnsupportedSaslMechanismException`, không phải lỗi sai mật khẩu.

### 3.1 Các mechanism Kafka hỗ trợ

| Mechanism | Cơ chế | Password gửi qua mạng? | Ghi chú |
|---|---|---|---|
| `PLAIN` | username/password trong một frame | **có**, dù đã nằm trong TLS | đơn giản, Aiven có hỗ trợ |
| `SCRAM-SHA-256` | challenge-response, HMAC-SHA-256 | **không** | repo dùng |
| `SCRAM-SHA-512` | như trên, HMAC-SHA-512 | **không** | cùng credential, chỉ đổi `sasl.mechanism` |
| `GSSAPI` | Kerberos | không (ticket) | cần KDC, không dùng ở đây |
| `OAUTHBEARER` | JWT/OAuth token | không | cần token endpoint |

Aiven Kafka hỗ trợ **SCRAM-SHA-256, SCRAM-SHA-512 và PLAIN**. Với Aiven, cùng một user có thể dùng 256 hoặc 512 — đổi mechanism không cần tạo lại user.

---

## 4. SCRAM hoạt động thế nào

### 4.1 Server không lưu password

Khi tạo user, Aiven sinh `salt` ngẫu nhiên và tính sẵn:

```
SaltedPassword = PBKDF2-HMAC-SHA-256(password, salt, iterations)
ClientKey      = HMAC-SHA-256(SaltedPassword, "Client Key")
StoredKey      = SHA-256(ClientKey)                    ← server lưu cái này
ServerKey      = HMAC-SHA-256(SaltedPassword, "Server Key")  ← và cái này
```

Server lưu `salt`, `iterations`, `StoredKey`, `ServerKey`. Không có password, cũng không có `ClientKey`. Vì vậy dump database của broker **không** lộ mật khẩu để đăng nhập chỗ khác (khác hẳn `PLAIN`).

### 4.2 Bốn message

```
Client                                            Broker
  │ SaslAuthenticate: n,,n=avnadmin,r=<cnonce>         │   client-first
  │───────────────────────────────────────────────────>│
  │ r=<cnonce><snonce>,s=<base64 salt>,i=<iterations>  │   server-first
  │<───────────────────────────────────────────────────│
  │ c=biws,r=<cnonce><snonce>,p=<base64 proof>         │   client-final
  │───────────────────────────────────────────────────>│
  │ v=<base64 ServerSignature>                         │   server-final
  │<───────────────────────────────────────────────────│
```

- `n,,` = GS2 header: không hỗ trợ channel binding, không có authzid.
- `r` = nonce; client gửi nonce của mình, server nối thêm nonce của server ⇒ **chống replay** vì mỗi phiên nonce khác nhau.
- `s`, `i` = salt và số vòng lặp để client tính lại `SaltedPassword`.
- `c=biws` = base64 của `n,,` (giữ nguyên GS2 header trong `AuthMessage`).

Client tính:

```
AuthMessage     = client-first-bare + "," + server-first + "," + client-final-without-proof
ClientSignature = HMAC-SHA-256(StoredKey, AuthMessage)
ClientProof     = ClientKey XOR ClientSignature
```

Server tính lại `ClientSignature`, XOR với `proof` để lấy `ClientKey`, băm và so với `StoredKey`. Khớp ⇒ xác thực xong. Nó cũng gửi lại `ServerSignature = HMAC-SHA-256(ServerKey, AuthMessage)` để **client kiểm tra ngược** — đây là *mutual authentication*: chặn được kẻ giả làm broker (phishing proxy) vì họ không có `ServerKey`.

### 4.3 Vì sao password không lộ

| Kẻ tấn công thấy gì | Làm được gì |
|---|---|
| `salt`, `iterations`, `cnonce`, `snonce`, `proof` | phải đoán password rồi chạy PBKDF2 để thử — **offline dictionary**, chỉ hiệu quả nếu password yếu |
| Toàn bộ phiên (không có TLS) | vẫn không lấy được password; nhưng đọc/sửa được message ⇒ phải có TLS |
| DB của broker | chỉ có `StoredKey`/`ServerKey`; không thể giả làm client |

Nói cách khác: SCRAM biến việc “đọc được password” thành “phải brute-force có salt”, và biến việc “giả làm broker” thành bất khả thi nếu không có `ServerKey`. Nhưng SCRAM **không** bảo vệ dữ liệu — đó là việc của TLS, nên vẫn phải `SASL_SSL`.

---

## 5. Luồng kết nối đầy đủ tới Aiven

```
1. DNS:    submission-service  ──resolve──> xxxx.aivencloud.com
2. TCP:    connect  <host>:23886
3. TLS:    ClientHello → ServerHello + certificate
           client kiểm tra: chuỗi cert dẫn tới CA trong ca.pem
                            hostname khớp SAN của cert
           (ssl.endpoint.identification.algorithm=https)
4. SASL:   SaslHandshake(SCRAM-SHA-256) → SCRAM 2 vòng → authenticated
5. Kafka:  Metadata request → broker trả danh sách broker + topic
6. Lặp:    client mở kết nối MỚI tới từng broker trong metadata,
           và với MỖI broker phải làm lại TLS + SASL
7. Produce/Fetch trên kết nối đã xác thực
```

Điểm dễ bỏ sót: **bootstrap server chỉ để lấy metadata**. Sau đó client nối trực tiếp tới địa chỉ trong `advertised.listeners` của từng broker. Vì vậy certificate của **mọi** broker phải khớp hostname và do cùng CA ký — không chỉ riêng địa chỉ bootstrap.

---

## 6. Cấu hình trong repo

### 6.1 Biến môi trường

| Biến | Ví dụ | Dùng ở đâu |
|---|---|---|
| `KAFKA_BOOTSTRAP_SERVERS` | `<host>.aivencloud.com:23886` | `spring.kafka.bootstrap-servers` |
| `KAFKA_USERNAME` | `avnadmin` | tham số `username` trong JAAS |
| `KAFKA_PASSWORD` | *(secret)* | tham số `password` trong JAAS |
| `KAFKA_CA_PATH` | `docker/kafka-ca.pem` (local) / `/etc/kafka/secrets/ca.pem` (pod) | `ssl.truststore.location` |

Mẫu ở [`src-services/.env.example`](../../src-services/.env.example) dòng 40–46; giá trị thật nằm trong `src-services/*/.env` (đã gitignore, **không commit**).

> **Bẫy:** `.env.example` còn khai `KAFKA_SECURITY_PROTOCOL` và `SPRING_KAFKA_PROPERTIES_SECURITY_PROTOCOL`, nhưng hiện **không code nào đọc** hai biến này: submission đọc `spring.kafka.properties.*` từ YAML, executor đọc key phẳng `spring.kafka.security-protocol`. Đổi chúng không có tác dụng; muốn đổi protocol thì sửa YAML hoặc thêm đúng key mà client đang dùng.

### 6.2 submission-service (producer)

[`src-services/submission-service/src/main/resources/application.yaml`](../../src-services/submission-service/src/main/resources/application.yaml) dòng 5–16:

```yaml
spring:
  kafka:
    bootstrap-servers: ${KAFKA_BOOTSTRAP_SERVERS:localhost:9092}
    properties:
      security.protocol: SASL_SSL
      sasl.mechanism: SCRAM-SHA-256
      sasl.jaas.config: "org.apache.kafka.common.security.scram.ScramLoginModule required username=\"${KAFKA_USERNAME:}\" password=\"${KAFKA_PASSWORD:}\";"
      ssl.endpoint.identification.algorithm: https
      ssl.truststore.type: PEM
      ssl.truststore.location: ${KAFKA_CA_PATH:docker/kafka-ca.pem}
```

Binding: record [`KafkaProperties.java`](../../src-services/submission-service/src/main/java/vn/edu/ptit/web_grading_system/submission_service/config/KafkaProperties.java) ánh xạ đúng cấu trúc lồng (`properties.sasl.jaas.config`).

[`KafkaConfig.java`](../../src-services/submission-service/src/main/java/vn/edu/ptit/web_grading_system/submission_service/config/KafkaConfig.java) dựng `ProducerFactory` **thủ công**. Theo ghi chú trong chính file này, bản Spring Boot 4 của project không cung cấp Kafka auto-configuration (spring-kafka 4.x cũng vậy), nên thiếu bean là `KafkaTemplate` không tồn tại và mọi lời gọi publish fail ngay lúc khởi động. Vì thế các key `spring.kafka.*` chỉ có tác dụng khi có class tự đọc chúng.

### 6.3 executor-service (consumer)

[`application.yaml`](../../src-services/executor-service/src/main/resources/application.yaml) dòng 5–17 dùng **key phẳng**, không lồng:

```yaml
spring:
  kafka:
    bootstrap-servers: ${KAFKA_BOOTSTRAP_SERVERS:localhost:9092}
    security-protocol: SASL_SSL
    sasl-mechanism: SCRAM-SHA-256
    sasl-jaas-config: "org.apache.kafka.common.security.scram.ScramLoginModule required username=\"${KAFKA_USERNAME:}\" password=\"${KAFKA_PASSWORD:}\";"
    ssl-endpoint-identification-algorithm: https
    ssl-truststore-type: PEM
    ssl-truststore-location: ${KAFKA_CA_PATH:docker/kafka-ca.pem}
```

Đây **không phải** key chuẩn của Spring Boot; chúng hoạt động vì [`KafkaProperties.java`](../../src-services/executor-service/src/main/java/vn/edu/ptit/web_grading_system/executor_service/config/KafkaProperties.java) của executor là một record tự định nghĩa, và [`KafkaConfig.java`](../../src-services/executor-service/src/main/java/vn/edu/ptit/web_grading_system/executor_service/config/KafkaConfig.java) tự `cfg.put(...)` từng key (dòng 42–54). Copy nguyên khối YAML này sang service khác sẽ **không** có tác dụng. Đổi lại, record có default ngay trong code (`SASL_SSL`, `SCRAM-SHA-256`, `PEM`, `docker/kafka-ca.pem`) nên thiếu env vẫn khởi động được.

### 6.4 Giải phẫu chuỗi JAAS

```
org.apache.kafka.common.security.scram.ScramLoginModule required username="u" password="p";
└──────────────────┬──────────────────────────────┘ └──┬──┘ └────────┬────────┘
          login module class            control flag   các option
```

| Thành phần | Ý nghĩa |
|---|---|
| `ScramLoginModule` | lớp của **client**, không phải server; Kafka dùng nó để chạy SCRAM |
| `required` | module này **phải** thành công thì mới coi là đăng nhập (các flag khác: `requisite`, `sufficient`, `optional`) |
| `username=` / `password=` | option do module đọc; **không** có property `sasl.username` riêng trong Kafka client |
| dấu `;` cuối | kết thúc entry; thiếu nó ⇒ `IllegalArgumentException: Could not find a ... entry in the JAAS configuration` |

Quy tắc quote:

- Trong YAML, chuỗi được bao bằng `"` nên dấu `"` bên trong phải viết `\"` (YAML unescape) — JVM nhận được `username="avnadmin"`.
- Password chứa `"` hoặc `\` phải escape; an toàn nhất là dùng password chỉ gồm chữ/số (Aiven sinh dạng `AVNS_...`).
- `${KAFKA_PASSWORD:}` do **Spring** thay thế lúc load YAML, **không** phải Kafka. Kafka không hiểu `${env:...}` trong JAAS.

### 6.5 TLS / truststore

| Key | Giá trị | Vì sao |
|---|---|---|
| `ssl.truststore.type` | `PEM` | file `.pem` là text; JKS/PKCS12 cần `keytool` và mật khẩu. Hỗ trợ từ Kafka 2.7 (KIP-651) |
| `ssl.truststore.location` | đường dẫn file | local: `docker/kafka-ca.pem` tương đối với working dir của service; pod: `/etc/kafka/secrets/ca.pem` |
| `ssl.endpoint.identification.algorithm` | `https` | bật kiểm tra hostname; để trống = tắt = mất khả năng chống MITM dù CA đúng |

Aiven ký certificate broker bằng **CA riêng của Aiven** (tải ở trang service → *CA certificate*). JVM mặc định chỉ tin CA công cộng trong `cacerts`, nên thiếu file này sẽ lỗi ngay bước TLS, trước cả khi SCRAM chạy.

### 6.6 Kubernetes / Helm

Secret [`kafka-aiven-credentials`](../../deploy/setup-namespace.sh) (tạo ở `deploy/setup-namespace.sh` dòng 64–72) có 4 key:

| Key | Nội dung |
|---|---|
| `username` | `avnadmin` (hoặc user riêng) |
| `password` | password Aiven |
| `bootstrap-servers` | `host:port` |
| `ca.pem` | certificate CA (file, mount thành volume) |

Chart [`config-services/submission-service/templates/deployment.yaml`](../../config-services/submission-service/templates/deployment.yaml) dòng 89–113 và [`executor-service`](../../config-services/executor-service/templates/deployment.yaml) dòng 70–128 bơm 4 biến qua `secretKeyRef` rồi mount `kafka-ca` vào `/etc/kafka/secrets`.

`optional: true` ở các `secretKeyRef` là **có chủ đích**: service vẫn boot khi chưa cấu hình Kafka, dùng cho môi trường chỉ test API. Hệ quả: upload thành công nhưng không có event ⇒ bài nằm `PENDING` mãi. Khi thấy hiện tượng đó, kiểm tra secret trước khi nghi code.

### 6.7 Kafbat UI

[`deploy/kafka-ui/deployment.yaml`](../../deploy/kafka-ui/deployment.yaml) dòng 30–56 dùng `envFrom` để có `username`/`password`, rồi nội suy bằng `$(username)` trong `KAFKA_CLUSTERS_0_PROPERTIES_SASL_JAAS_CONFIG` (Kubernetes thay `$(VAR)` bằng biến đã khai trước đó). Ba biến TLS tương ứng là `..._SSL_TRUSTSTORE_TYPE=PEM`, `..._SSL_TRUSTSTORE_LOCATION=/etc/kafka/secrets/ca.pem`, `..._SSL_ENDPOINT_IDENTIFICATION_ALGORITHM=https`. Pod này còn đặt `dnsPolicy: None` + nameserver `8.8.8.8` + search `aivencloud.com` để phân giải tên broker Aiven mà không phụ thuộc DNS của cụm.

---

## 7. Kiểm tra kết nối từ ngoài cụm

```bash
# 1. TLS có đúng CA và đúng hostname không (không cần credential)
openssl s_client -connect <host>:23886 -servername <host> \
  -CAfile src-services/executor-service/docker/kafka-ca.pem \
  -verify_hostname <host> -verify_return_error </dev/null

# 2. Đọc secret đang dùng trong cụm
kubectl -n web-grading get secret kafka-aiven-credentials \
  -o jsonpath='{.data.bootstrap-servers}' | base64 -d; echo

# 3. Liệt kê topic bằng kcat (thay user/pass của bạn)
kcat -b <host>:23886 \
  -X security.protocol=SASL_SSL \
  -X sasl.mechanism=SCRAM-SHA-256 \
  -X sasl.username="$KAFKA_USERNAME" \
  -X sasl.password="$KAFKA_PASSWORD" \
  -X ssl.ca.location=src-services/executor-service/docker/kafka-ca.pem \
  -L
```

Trong cụm, xem log lúc khởi động:

```bash
kubectl -n web-grading logs deploy/grading-submission-service | grep -i -m 20 'kafka\|sasl\|ssl'
```

Không in `KAFKA_PASSWORD` ra terminal/log: dùng `printenv KAFKA_USERNAME` để kiểm tra biến đã có, và để client tự đọc biến môi trường.

---

## 8. Bảng lỗi thường gặp

| Thông báo | Nguyên nhân | Sửa |
|---|---|---|
| `SaslAuthenticationException: Authentication failed ...` (phần sau tuỳ broker) | sai user/pass, password đã rotate mà pod chưa restart, hoặc Secret thiếu nên `${KAFKA_USERNAME:}` = rỗng | cập nhật Secret rồi `rollout restart` |
| `SSLHandshakeException: PKIX path building failed ... unable to find valid certification path` | thiếu/sai `ca.pem`, hoặc `KAFKA_CA_PATH` trỏ sai chỗ trong pod | mount đúng `/etc/kafka/secrets/ca.pem`, kiểm tra `key: ca.pem` |
| `SSLHandshakeException: No subject alternative names present` / `No name matching <host> found` | certificate không khớp hostname đang kết nối (thường do dùng IP) | dùng đúng DNS name broker; giữ `ssl.endpoint.identification.algorithm=https` |
| `UnsupportedSaslMechanismException` | `sasl.mechanism` không được broker bật | dùng `SCRAM-SHA-256` (hoặc 512) |
| `SaslException: Unable to find login module class` | thiếu `kafka-clients` đúng version hoặc sai tên class trong JAAS | kiểm tra dependency; dùng đúng `org.apache.kafka.common.security.scram.ScramLoginModule` |
| `ConfigException: No serviceName defined in either JAAS or Kafka config` | đang dùng `Krb5LoginModule` (Kerberos) cho SCRAM | đổi login module |
| `IllegalArgumentException: Could not find a ... entry in the JAAS configuration` | thiếu dấu `;`, hoặc YAML unescape sai dấu `"` | so lại chuỗi sau khi Spring resolve |
| `TopicAuthorizationException` | user đúng nhưng thiếu ACL cho topic/group | cấp ACL ở Aiven (nếu bật) |
| `TimeoutException: Topic ... not present in metadata after 60000 ms` | chưa kết nối được broker, hoặc topic chưa tồn tại | kiểm tra DNS/egress 23886; tạo topic |
| `Connection to node -1 could not be established` lặp lại | sai port, firewall, hoặc bootstrap server rỗng | kiểm tra `bootstrap-servers` trong Secret |

---

## 9. Xoay vòng credential và vận hành

1. Aiven Console → service → **Users** → reset password (hoặc tạo user mới, ít quyền hơn `avnadmin`).
2. Cập nhật `KAFKA_PASSWORD` trong `.env` local và trong Secret:

```bash
kubectl -n web-grading create secret generic kafka-aiven-credentials \
  --from-literal=username="$KAFKA_USERNAME" \
  --from-literal=password="$NEW_PASSWORD" \
  --from-literal=bootstrap-servers="$KAFKA_BOOTSTRAP_SERVERS" \
  --from-file=ca.pem="$KAFKA_CA_PATH" \
  --dry-run=client -o yaml | kubectl apply -f -
```

3. `kubectl -n web-grading rollout restart deploy/grading-submission-service deploy/grading-executor-service` — biến môi trường chỉ được đọc lúc container start.
4. Kiểm tra: log không còn `SaslAuthenticationException`, và một event mới đi hết pipeline.

Lưu ý:

- `ca.pem` ít khi đổi; nếu Aiven thay CA, phải cập nhật cả Secret **và** file `docker/kafka-ca.pem` dùng khi chạy local/Docker build.
- Không commit `.env` hay `ca.pem` (đã có trong `.gitignore`: `**/.env`, `**/docker/kafka-ca.pem`).
- Kafbat UI là bề mặt tấn công không cần thiết: `kubectl -n web-grading scale deploy/kafka-ui --replicas=0` khi không dùng.
- Nếu chuyển sang user riêng, nhớ cấp cả quyền **consume group** `executor-group` chứ không chỉ topic.

---

## 10. Câu hỏi thường gặp

**SASL khác SSL ở đâu?**
SSL/TLS mã hoá và xác thực **server**; SASL xác thực **client**. Cần cả hai: thiếu TLS thì lộ dữ liệu, thiếu SASL thì ai cũng đọc/ghi được.

**Vì sao không dùng `PLAIN` cho đơn giản?**
`PLAIN` gửi nguyên password trong một frame. Trong TLS thì không ai đọc được trên đường, nhưng password vẫn nằm trong RAM/log của client và trong mọi bản dump traffic nếu TLS bị hạ. SCRAM tránh được điều đó mà không tốn thêm hạ tầng.

**Vì sao phải là `SASL_SSL` mà không phải `SSL`?**
`SSL` chỉ có TLS, không có SASL ⇒ broker không biết client là ai; phải dùng mTLS (client certificate) mới xác thực được. Aiven cấp user/password, nên chọn `SASL_SSL`.

**Vì sao cấu hình qua `sasl.jaas.config` mà không có `sasl.username`?**
Kafka client không có property username/password riêng; cơ chế xác thực được cấu hình qua JAAS để hỗ trợ nhiều mechanism (SCRAM, GSSAPI, OAUTHBEARER) bằng cùng một chỗ.

**Vì sao `SCRAM-SHA-256` mà không phải 512?**
Cả hai đều an toàn; 256 khớp với mặc định phổ biến và đủ. Đổi sang 512 chỉ cần đổi `sasl.mechanism`, không cần đổi user.

**Password có bị lộ trong `kubectl describe pod` không?**
Không, `describe` chỉ hiện tên biến. Nhưng người có quyền đọc Secret/Pod trong namespace thì đọc được — vì vậy hạn chế `get secrets` và dùng user riêng cho từng service khi cần.

**Tại sao cần `dnsPolicy: None` cho Kafka UI?**
Để phân giải tên broker Aiven bằng DNS công cộng thay vì DNS nội bộ cụm — cách ly sự cố DNS cụm khỏi UI quan sát. Service nghiệp vụ không cần vì chúng dùng DNS mặc định của cụm.

**Muốn xem message đang chạy?**
Bật Kafka UI (hoặc `kcat -C -t wgs-events -o -5`), nhớ rằng message chứa `submissionId`/`traceId` — không chứa code sinh viên.
