# EvidenceRedactor — executor-service

Nơi lưu: `docs/api/docs/executor-service/evidence-redactor.md`

Mục đích: giải thích bộ che dữ liệu nhạy cảm duy nhất cho mọi bằng chứng chấm điểm gửi
tới sinh viên: che theo key JSON, đi xuống chuỗi JSON lồng nhau, quét token dạng văn bản,
và nguyên tắc fail-closed.

---

## 1. Tổng quan

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.scoring` |
| Loại | `public final class`, constructor private, toàn bộ static |
| Ai gọi | `HttpStepExecutor` (request/response/vars), đường ghi `GradingStepResult` |
| Nguyên tắc | Một hàm `redact`, áp ở mọi đầu ra; lỗi nội bộ → `"***"` |

## 2. `redact(String input)`

| Input | Output |
|---|---|
| `null` | `null` |
| Chuỗi blank | nguyên bản (không biến thành mask) |
| Nội dung thật | áp dụng key mask + regex đã biết; lỗi thoát khỏi helper → `"***"` (`Throwable`), nhưng đây là redaction best-effort chứ không phát hiện secret tùy ý |

Việc giữ nguyên blank/null quan trọng vì hàm được gọi trên mọi phía `extract[]`, kể cả phía
không tồn tại; biến field rỗng thành `***` sẽ gây hiểu nhầm.

## 3. `redactJsonAware(input)`

1. `MAPPER.readTree(input)` — nếu parse được:
   - `maskNode(tree, dirty)` che theo cấu trúc.
   - Nếu `dirty[0]` thì serialize lại; **nếu không có gì bị che thì trả nguyên chuỗi gốc**
     (byte-identical passthrough — không đổi format/thứ tự key của JSON sạch).
2. Nếu không parse được (văn bản thường): `sweep(input)`.
3. Luôn chạy `sweep` trên kết quả cuối để bắt token nằm trong chuỗi.

## 4. Che theo key — `maskNode`

Với `ObjectNode`: duyệt snapshot `new ArrayList<>(obj.properties())` (Jackson 3 ném lỗi nếu
`set()` trong lúc duyệt view sống), mỗi key lowercase:

- Thuộc `SECRET_KEYS` → thay value bằng `"***"`, đánh dấu dirty.
- Ngược lại: thử `maskNestedString(value)`; nếu không phải chuỗi JSON thì đệ quy tiếp.

`SECRET_KEYS` (khớp chính xác, không so chuỗi con): `password`, `passwd`, `pwd`,
`authorization`, `secret`, `token`, `api_key`, `apikey`, `api-key`, `access_token`,
`accesstoken`, `access-token`, `client_secret`, `clientsecret`, `auth_token`, `authtoken`,
`auth-token`, `refresh_token`, `refreshtoken`, `id_token`, `idtoken`, `private_key`,
`privatekey`.

Vì sao khớp chính xác: so chuỗi con sẽ che nhầm field hợp lệ như `tokens` (số token dùng
trong bài). Các dạng tự do (`Bearer ...`, `token=...`, JDBC URL) do `sweep` xử lý.

Với `ArrayNode`: phần tử object/array đệ quy; phần tử vô hướng thử `maskNestedString`,
nếu là chuỗi JSON thì thay bằng bản đã che.

## 5. `maskNestedString` — chuỗi JSON lồng

Ví dụ: `verdict` bên trong mảng assertion là một chuỗi chứa JSON đã escape; regex sweep
không nhìn xuyên qua escape. Hàm này:

1. Chỉ xử lý `isTextual()`; trim phải bắt đầu `{` hoặc `[`.
2. Parse lại; phải là object/array.
3. Che đệ quy; nếu không có gì đổi → trả `null` (giữ nguyên byte gốc).
4. Có đổi → serialize lại thành chuỗi.

## 6. `sweep` — quét văn bản

Ba pattern, thay theo thứ tự:

| Pattern | Ví dụ | Kết quả |
|---|---|---|
| `\b(Bearer\|Basic)\s+[A-Za-z0-9\-._~+/=]+` | `Bearer eyJhbGci...` | `Bearer ***` |
| `(?i)(password\|passwd\|secret\|token)\s*[:=]\s*[^\s&]+` | `token=abc&x=1` | `token=***&x=1` |
| `(://[^:/\s]+:)[^/\s]*(@)` | `jdbc:mysql://u:p@ss@host/db` | `jdbc:mysql://u:***@host/db` |

Ghi chú trong code: `[^\s&]+` (không phải `\S+`) để một secret query param không "ăn"
các param vô tội phía sau. Pattern JDBC khớp tới `@` **cuối cùng** trước `/`, nên mật khẩu
chứa `@` vẫn được che; mật khẩu chứa `/` nằm ngoài khả năng (đã ghi trong tài liệu phase).

## 7. Không giới hạn độ sâu

Cố ý: độ sâu bám theo input hữu hạn; lỗi đệ quy không bị helper nuốt sẽ đi tới catch-all
`Throwable` trong `redact` và trả `"***"`. Tuy vậy parse lỗi ở top-level rẽ sang `sweep`, còn
lỗi parse/serialize trong `maskNestedString` được nuốt để giữ chuỗi rồi chạy sweep; vì vậy
redactor chỉ che các key/pattern đã biết, không phải bộ phát hiện mọi secret tùy ý.

## 8. Trường hợp biên

| Tình huống | Hành vi |
|---|---|
| JSON sạch | Trả nguyên chuỗi gốc (không reformat) |
| Key `Token` viết hoa | Lowercase trước khi so → bị che |
| Field tên `tokens` | Không bị che (khớp chính xác) |
| Chuỗi JSON lồng không parse được | Giữ nguyên, sweep vẫn chạy |
| Lỗi thoát khỏi helper trong quá trình | `"***"`; parse lỗi/non-JSON có fallback `sweep`, serialization lỗi ở chuỗi lồng trả null để caller giữ nguyên rồi sweep |

Xem thêm: `http-log-service.md` (che log HTTP), `http-step-executor.md` (nơi gọi).

---

## Chi tiết từng hàm

### `static String redact(String input)`

| Khía cạnh | Nội dung |
|---|---|
| Input | chuỗi bằng chứng bất kỳ (body, verdict, biến đã trích) |
| Output | chuỗi đã che |
| Fail-closed | mọi `Throwable` → `"***"` |

1. `null`/blank → trả nguyên (không biến field rỗng thành mask — hàm được gọi cho cả phía
   không có dữ liệu).
2. `redactJsonAware(input)`; lỗi bất kỳ → `"***"` to, không rò rỉ, không im lặng.

### `private static String redactJsonAware(String input)`

1. `MAPPER.readTree(input)`; không parse được (không phải JSON) → `sweep(input)`.
2. Parse được → `maskNode(tree, dirty)` (đệ quy che key nhạy cảm + chuỗi lồng là JSON).
3. `dirty` → serialize lại; **không dirty** → trả `input` nguyên byte (passthrough khi sạch).
4. Cuối cùng luôn `sweep` để bắt token dạng free-text.

### `private static void maskNode(JsonNode node, boolean[] dirty)`

Với `ObjectNode`: snapshot `properties()` trước khi `set` (Jackson 3 ném nếu sửa lúc đang
duyệt). Mỗi entry:

| Trường hợp | Hành vi |
|---|---|
| key lowercase thuộc `SECRET_KEYS` | thay bằng `"***"`, `dirty = true` |
| value là textual và là JSON | `maskNestedString`; khác null → thay, `dirty = true` |
| còn lại | đệ quy `maskNode(value)` |

Với `ArrayNode`: duyệt index; object/array → đệ quy; textual là JSON → `maskNestedString`
và `set(i, ...)`.

`SECRET_KEYS` so **khớp chính xác** sau lowercase (không so chuỗi con) để không che oan
field như `tokens`; các dạng free-text (`Bearer …`, `key=value`, JDBC) do `sweep` lo.

### `private static String maskNestedString(JsonNode node)`

Chỉ xử lý textual bắt đầu bằng `{` hoặc `[`; parse lại; nếu `maskNode` làm thay đổi → trả
chuỗi JSON mới, ngược lại `null` (caller giữ nguyên byte gốc). Cần thiết vì verdict body bị
escape nằm trong chuỗi nên regex không nhìn xuyên qua được.

### `private static String sweep(String text)`

Ba lớp thay thế tuần tự; output pattern trước là input cho pattern sau:

1. `BEARER_BASIC` → `$1 ***`.
2. `KEY_VALUE` → `$1=***`; dù matcher case-insensitive, group `$1` giữ chữ hoa/thường ban đầu. Value dừng trước whitespace hoặc `&`.
3. `JDBC_CREDENTIALS` → giữ prefix username, thay password bằng `***`, giữ `@` cuối trước slash. Password chứa `/` không được pattern này che đầy đủ.

## Walkthrough từng câu lệnh theo source

### Static state và `redact(input)`

| Câu lệnh | Tác dụng |
|---|---|
| Private constructor | Chặn khởi tạo; API chỉ static. |
| `SECRET_KEYS = Set.of(...)` | Tập key nhạy cảm khớp chính xác sau lowercase; không bao gồm mọi tên key có ý nghĩa secret. |
| Khởi tạo ba Pattern | Compile regex một lần lúc class load, không compile lại mỗi call. |
| `MAPPER = new ObjectMapper()` | Dùng mapper riêng mặc định, không inject cấu hình ứng dụng. |
| `input == null || input.isBlank()` | Trả nguyên null/blank trước try; blank không đổi thành mask. |
| `return redactJsonAware(input)` trong try | Chuyển qua JSON-aware flow. |
| `catch (Throwable)` | Bất kỳ throwable truyền tới đây → chuỗi `***`; không bắt lỗi đã bị helper con nuốt. |

### `redactJsonAware(input)` và `maskNode(node, dirty)`

| Câu lệnh/nhánh | Tác dụng |
|---|---|
| `MAPPER.readTree(input)` | Parse root JSON. |
| Parse catch `Exception` | Không coi mọi chuỗi là JSON; parse failure chuyển thẳng `sweep(input)`, không chạy key-based recursion. |
| `dirty = new boolean[1]` | Mutable holder để recursion báo có thay đổi cấu trúc hay không. |
| `maskNode(tree, dirty)` | Duyệt root; chỉ object/array được xử lý theo key/cấu trúc, scalar root chờ regex sweep. |
| `dirty[0] ? writeValueAsString(tree) : input` | Chỉ serialize khi có mask cấu trúc; JSON sạch được trả nguyên byte/format trước sweep. |
| `return sweep(out)` | Luôn áp dụng text-pattern redaction sau key-based redaction, kể cả JSON clean hoặc parse fallback. |
| `node instanceof ObjectNode` | Snapshot `new ArrayList<>(obj.properties())` trước khi mutate để tránh sửa live view Jackson 3. |
| `entry.getKey().toLowerCase(Locale.ROOT)` | Chuẩn hóa key không phụ thuộc default locale. |
| Key nằm trong `SECRET_KEYS` | Thay nguyên node value bằng text node `***`, set dirty true; không đi sâu vào value đã bị thay. |
| Key không nhạy cảm | Thử `maskNestedString(value)` trước; nếu null thì gọi `maskNode(value, dirty)` đệ quy. |
| `node instanceof ArrayNode` | Duyệt index; object/array đệ quy; scalar thử nested JSON string và set phần tử chỉ khi helper trả replacement. |
| Các node khác | Không có nhánh mutation cấu trúc. |

### `maskNestedString(node)`

Chỉ nhận TextualNode. Lấy string bằng `asString()`, trim để kiểm tra prefix `{` hoặc `[`,
rồi parse toàn bộ giá trị. Parse lỗi hoặc root không phải object/array → null (giữ string gốc).
Nếu recursive mask không đặt dirty → null. Nếu dirty, serialize inner tree và trả chuỗi; lỗi
serialize bị catch riêng và trả null, sau đó caller vẫn đi tới sweep của outer output.

### `sweep(text)`

Gọi `matcher(text).replaceAll(...)` theo đúng thứ tự `BEARER_BASIC` → `KEY_VALUE` →
`JDBC_CREDENTIALS`; không parse URL hoặc key/value thành cấu trúc. Một pattern có thể thay
text đã được pattern trước sửa.
