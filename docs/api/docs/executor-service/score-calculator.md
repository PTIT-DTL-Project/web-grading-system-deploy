# ScoreCalculator — executor-service

Nơi lưu: `docs/api/docs/executor-service/score-calculator.md`

Mục đích: giải thích công thức tính điểm theo trọng số của một plan, quy ước với bước
`SKIPPED`, và cách điểm plan được result-service tổng hợp lại.

---

## 1. Tổng quan

`ScoreCalculator` là utility `final` với constructor private — không phải bean, không có
trạng thái. Nó nhận danh sách điểm từng bước và trả về điểm của plan theo thang `maxScore`.

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.scoring` |
| Loại | `public final class` + static method |
| Ai gọi | `GradingOrchestrator` sau khi chạy hết các bước của một plan |

## 2. Kiểu dữ liệu vào/ra

### 2.1 `record StepScore(boolean passed, boolean skipped, int weight)`

| Trường | Ý nghĩa |
|---|---|
| `passed` | Bước đạt mọi assertion |
| `skipped` | Bước bị bỏ qua do bước `required` trước đó thất bại |
| `weight` | Trọng số của bước trong plan (mặc định 1) |

### 2.2 `score(List<StepScore> steps, BigDecimal maxScore)`

Trả về `BigDecimal` scale 2, làm tròn `HALF_UP`.

## 3. Công thức

```text
totalWeight  = Σ weight (mọi bước, kể cả SKIPPED)
passedWeight = Σ weight của bước (không skipped) và passed

score = maxScore × passedWeight / totalWeight      (totalWeight > 0)
score = 0.00                                        (totalWeight == 0)
```

Điểm quan trọng: **bước `SKIPPED` vẫn nằm ở mẫu số nhưng không cộng vào tử số**, nên nó
kéo điểm xuống đúng như một bước không đạt. Quy ước này thay đổi so với bản cũ (loại
`SKIPPED` khỏi cả hai vế) theo yêu cầu nghiệp vụ: điểm bài nộp phải phản ánh việc có bước
không được chấm.

Ví dụ: 3 bước weight 1, 1, 2; bước 1 pass, bước 2 fail, bước 3 skipped; maxScore = 10.

```text
totalWeight  = 4
passedWeight = 1
score = 10 × 1 / 4 = 2.50
```

## 4. Trường hợp biên

| Tình huống | Kết quả |
|---|---|
| Không có bước nào (`totalWeight == 0`) | `0.00` |
| Tất cả bước `SKIPPED` | `0.00` |
| `maxScore` null | Ném `NullPointerException` tại `maxScore.multiply` — caller phải truyền thang điểm |
| Điểm lẻ | Làm tròn 2 chữ số `HALF_UP` |

Lỗi hạ tầng (compose không lên, timeout) không đi qua công thức này: orchestrator ép điểm
plan về 0 khi job `FAILED`.

## 5. Quan hệ với result-service

Công thức này phải khớp cách result-service tổng hợp `planSubtotals()`: kết quả plan gửi
sang result-service đã là điểm cuối của plan, result-service chỉ nhân trọng số plan và
cộng lại. Vì vậy đổi công thức ở đây bắt buộc rà lại `ResultService` bên result-service.

---

## Chi tiết từng hàm

### `ScoreCalculator()` — private

Chặn khởi tạo: lớp tiện ích toàn `static`, không giữ trạng thái.

### `BigDecimal score(List<StepScore> steps, BigDecimal maxScore)`

| Khía cạnh | Nội dung |
|---|---|
| Input | danh sách kết quả bước; `maxScore` (10 với HTTP plan, `MAX_SCORE` với plan khác) |
| Output | `BigDecimal` scale 2, `HALF_UP` |
| Lỗi | `steps`/`maxScore` null → NPE (caller luôn truyền list, không null) |

1. Duyệt `steps`: `totalWeight += weight` cho **mọi** bước, kể cả `SKIPPED`.
2. Chỉ cộng `passedWeight` khi `!skipped && passed`.
3. `totalWeight == 0` → `0.00` (plan không có bước; tránh chia 0).
4. `maxScore × passedWeight ÷ totalWeight`, scale 2, `HALF_UP`.

Hệ quả nghiệp vụ: bước `SKIPPED` (bị lan truyền sau bước `required` fail) giữ trọng số ở
mẫu số nhưng đóng góp 0 — điểm bị kéo xuống, khớp cách result-service cộng điểm plan.
Đổi từ "loại cả hai vế" ngày 2026-11-06 theo yêu cầu sản phẩm.

### `record StepScore(boolean passed, boolean skipped, int weight)`

| Thành phần | Ý nghĩa |
|---|---|
| `passed` | Bước đạt assertion (bỏ qua nếu `skipped`) |
| `skipped` | Bước bị bỏ do lan truyền `required` fail |
| `weight` | Trọng số cấu hình, orchestrator mặc định 1 khi null |

Accessor `passed()`, `skipped()`, `weight()` do record sinh; không có setter nên không thể
sửa sau khi đưa vào danh sách tính điểm.

## Walkthrough từng câu lệnh theo source

### `score(steps, maxScore)`

| Câu lệnh theo source | Ý nghĩa thực thi |
|---|---|
| `int totalWeight = 0`, `passedWeight = 0` | Khởi tạo tổng trọng số và trọng số đạt dưới dạng số nguyên; phép cộng không có kiểm tra overflow. |
| `for (StepScore step : steps)` | Duyệt toàn bộ danh sách theo thứ tự; list null làm phát sinh NPE vì method không guard. |
| `totalWeight += step.weight()` | Cộng mọi weight, không loại `skipped`; do đó skipped tiếp tục đóng góp mẫu số. |
| `if (!step.skipped() && step.passed())` | Chỉ bước vừa không skipped vừa pass được cộng vào tử; nếu skipped true thì short-circuit, không cần đọc nhánh passed. |
| `passedWeight += step.weight()` | Ghi nhận trọng số đạt, không cộng số bước đơn thuần. |
| `if (totalWeight == 0)` | Tránh chia cho 0; cũng xảy ra khi list rỗng hoặc tổng weight triệt tiêu do giá trị âm được truyền vào (không có validation ở utility). |
| `BigDecimal.ZERO.setScale(2)` | Trả zero có scale đúng 2 (`0.00`), không phụ thuộc `maxScore`. |
| `maxScore.multiply(BigDecimal.valueOf(passedWeight))` | Tạo tử số bằng maximum score × tổng weight đạt; maxScore null gây NPE tại đây khi totalWeight khác 0. |
| `.divide(BigDecimal.valueOf(totalWeight), 2, HALF_UP)` | Chia theo tổng weight, làm tròn hai chữ số HALF_UP và trả điểm. |

### `StepScore` và constructor

`record StepScore(passed, skipped, weight)` lưu ba giá trị primitive bất biến, không có guard về weight âm/zero. Accessors là `passed()`, `skipped()`, `weight()`. Constructor private rỗng của `ScoreCalculator` chỉ ngăn tạo instance; class không có state.
