# PortAllocator — executor-service

Nơi lưu: `docs/api/docs/executor-service/port-allocator.md`

Mục đích: giải thích cách cấp cổng host cho container chấm bài, vì sao có thêm bind probe,
vì sao điểm bắt đầu ngẫu nhiên, và cách tránh trùng cổng app/DB trong cùng pod.

---

## 1. Tổng quan

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.infra` |
| Annotation | `@Component` |
| Dải cổng | `MIN_PORT = 20000` … `MAX_PORT = 30000` |
| Ai gọi | `GradingOrchestrator` (cổng app), `DbSandboxService`/bước DB (cổng DB) |

## 2. Trạng thái nội bộ

- `BitSet used` kích thước 10.001 bit: bit `i` bật nghĩa là cổng `20000 + i` đã cấp.
- `Random random`: chọn điểm bắt đầu tìm cổng trống.
- Mọi method `synchronized` — an toàn khi nhiều thread gọi (dù pool chấm hiện là 1).

## 3. `claim()`

1. Chọn `startIdx = random.nextInt(range)`.
2. `used.nextClearBit(startIdx)`; nếu kết quả ban đầu vượt cuối dải thì quay về `nextClearBit(0)`. Sau khi vòng probe bắt đầu, source không quay về đầu dải khi đi hết cuối dải.
3. Với từng bit trống:
   - Đánh dấu đã dùng **trước** khi thử bind.
   - `isBindable(port)`: mở `ServerSocket` với `setReuseAddress(false)`, bind
     `0.0.0.0:port`, đóng ngay. Bind được → trả cổng; socket đóng sau probe nên không giữ chỗ
     đến lúc Docker publish.
   - Bind lỗi → giữ bit đã bật (không bao giờ cấp lại trong vòng đời JVM) và thử cổng kế.
4. Hết phần dải từ `startIdx` đến cuối → `IllegalStateException` với `NO_FREE_PORTS_PREFIX + "20000-30000"`. Do implementation chỉ wrap trước khi bắt đầu vòng probe, có thể báo hết dù còn cổng trống ở phần thấp hơn start index.

### Vì sao cần bind probe

K8s netns cách ly pod, nên chỉ va chạm trong pod mới đáng lo. Nhưng một container sót lại
từ lần boot compose thất bại vẫn giữ cổng host trong netns của pod; BitSet không biết điều
đó. Probe có thể phát hiện trường hợp này và giảm lỗi `port is already allocated` khi boot
(sự cố 2026-10-29: `Bind for 0.0.0.0:20000 failed`), nhưng do đóng socket ngay sau bind, nó
không loại bỏ race nếu process khác chiếm cổng trước khi Docker publish.

### Vì sao điểm bắt đầu ngẫu nhiên

Trước đây allocator luôn trả 20000 trước, khiến cổng đó thành "cổng nóng" trên mọi pod và
dễ đụng container sót. Random hoá giảm xác suất (review 2026-11-06, sự cố "Target port
20000 is not exposed").

## 4. `claimDbPort()`

Gọi thẳng `claim()` — dùng chung BitSet với cổng app để chắc chắn cổng DB và cổng app
không bao giờ trùng, vì cả hai được publish trong cùng netns pod.

## 5. `release(int port)`

Chỉ clear bit khi `port` nằm trong dải; cổng ngoài dải bị bỏ qua im lặng. Orchestrator gọi
trong `finally` sau khi container dừng.

## 6. Trường hợp biên

| Tình huống | Hành vi |
|---|---|
| Không tìm thấy cổng trong đoạn được quét | `IllegalStateException` — job `FAILED`; do thiếu wrap sau probe failure, có thể còn clear port phía dưới điểm bắt đầu chưa thử |
| Cổng bị chiếm bởi process ngoài JVM | Bit giữ nguyên vĩnh viễn, thử cổng khác |
| `release` cổng chưa cấp | Clear bit (vô hại) |
| Container dừng nhưng chưa nhả cổng kịp | Bit đã clear; lần `claim` sau probe lại và có thể fail tạm thời |

## 7. Liên kết

- `DockerComposePatcher` dùng cổng để ghi đè `ports:` trong compose.
- `DockerComposeRunner.boot` nhận cổng đã cấp.
- Xem thêm: `docker-compose-patcher.md`, `docker-compose-runner.md`.

---

## Chi tiết từng hàm

### `synchronized int claim()`

| Khía cạnh | Nội dung |
|---|---|
| Output | port host trong `[20000, 30000]` đã đánh dấu và bind thử được |
| Lỗi | `IllegalStateException(NO_FREE_PORTS_PREFIX + "20000-30000")` khi cạn |

1. `startIdx = random.nextInt(1001)` — không luôn trả 20000 (tránh hot port, giảm đụng
   container sót).
2. `idx = used.nextClearBit(startIdx)`; chỉ khi lần tìm đầu tiên vượt cuối dải mới quay về
   `nextClearBit(0)`.
3. Lặp khi `idx` còn trong dải:
   - `port = 20000 + idx`; `used.set(idx)` **trước** khi thử bind.
   - `isBindable(port)` → trả port.
   - Không bind được (container sót giữ port) → giữ nguyên bit đã set và lấy clear bit kế tiếp
     từ `idx + 1`; không quay vòng sau khi đã bắt đầu probe.
4. Hết phần dải còn lại → ném; các bit đã thử vẫn set. Nếu điểm bắt đầu ở giữa dải, cổng trống
   phía dưới điểm đó chưa chắc đã được thử ở lần gọi này.

### `private static boolean isBindable(int port)`

`new ServerSocket()`, `setReuseAddress(false)`, `bind(0.0.0.0:port)`; bind được → `true`,
`IOException` → `false`. Socket được đóng ngay sau khi return; probe mô phỏng khả năng bind
trong netns tại thời điểm đó nhưng không reserve port, nên vẫn có race trước khi Docker publish.
Lỗi runtime như `SecurityException` không được helper này chuyển thành `false`.

### `synchronized int claimDbPort()`

Gọi thẳng `claim()` — app và DB dùng chung một `BitSet` nên không thể trùng port. Tách hàm
chỉ để ý định rõ ở nơi gọi.

### `synchronized void release(int port)`

Ngoài dải → bỏ qua; trong dải → `used.clear(port - 20000)`. Chỉ nên gọi cho port do chính
allocator cấp; gọi cho port đang bị tiến trình ngoài giữ sẽ khiến lần `claim` sau thử lại
và thất bại (rồi đánh dấu lại) — không nguy hiểm nhưng tốn một lần bind.
