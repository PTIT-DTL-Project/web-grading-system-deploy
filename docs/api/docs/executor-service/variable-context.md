# VariableContext — executor-service

Nơi lưu: `docs/api/docs/executor-service/variable-context.md`

Mục đích: giải thích kho biến của một job chấm, cách thay `${...}`, biến động `$UUID`/
`$FAKER_*`, truy cập sâu vào JSON, và các quy ước khi biến thiếu.

---

## 1. Tổng quan

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.scoring` |
| Loại | `public class` (không phải bean) — orchestrator tạo mới cho mỗi job |
| Lưu trữ | `ConcurrentHashMap<String, Object>` |
| Ai dùng | Ba executor DB, `HttpStepExecutor`, `AssertionEngine` |

## 2. API cơ bản

| Method | Ý nghĩa |
|---|---|
| `put(name, value)` | Ghi biến; value là `Object` (String, số, list/map từ JSON) |
| `get(name)` | Đọc thô, `null` nếu chưa có |
| `snapshot()` | `Map.copyOf` — bản chụp để đẩy sang kết quả/log |
| `substitute(template)` | Thay mọi `${...}` |

## 3. `substitute(String template)`

Regex `\$\{([^}]+)}`. Với từng match:

1. `resolveToken(token)`.
2. `null` → log warn `VARIABLE_NOT_FOUND` và thay bằng **chuỗi rỗng** (không giữ nguyên
   `${...}`, không ném lỗi).
3. Có giá trị → `Matcher.quoteReplacement` để `$`/`\` trong giá trị không bị hiểu là group.

`template == null` → trả `null`.

## 4. `resolveToken` — ba nhánh

### 4.1 Biến động (`$`-prefix)

| Token | Giá trị |
|---|---|
| `$UUID` | `UUID.randomUUID()` |
| `$TIMESTAMP` | `System.currentTimeMillis()` |
| `$FAKER_NAME` | Tên ngẫu nhiên từ mảng họ + tên đệm |
| `$FAKER_BOOK_TITLE` | Tựa sách + ` @<4 chữ số>` |
| `$FAKER_WORD` | Một từ trong danh sách |
| `$FAKER_EMAIL` | `<word><0-9999>@<domain>` |
| `$FAKER_*` khác | `faker-<0-99999>` (fallback để không làm hỏng bước) |

Biến động **không bao giờ được lưu** — mỗi lần thay sinh giá trị mới. Vì vậy cùng một
`${$UUID}` xuất hiện hai lần trong một template sẽ ra hai UUID khác nhau; muốn dùng lại thì
phải `extract` vào biến thường.

### 4.2 Truy cập sâu `base[...]`

`bracketIdx = token.indexOf('[')`; nếu > 0: `baseName` trước `[`, `nav` từ `[` trở đi.

- Base không tồn tại → `null` → thay rỗng.
- Nếu base là `String`, dùng nguyên chuỗi làm JSON; nếu là object/list, serialize bằng Gson.
- `JsonPath` với `Option.SUPPRESS_EXCEPTIONS` đọc `nav` (ví dụ `[0].id`).
- Lỗi navigate → warn, `null`.
- Kết quả stringify bằng `String.valueOf`.

Ví dụ: `extract as: "json"` lưu `[{"id":7}]` vào `books`; `${books[0].id}` → `7`.

### 4.3 Biến thường

`String.valueOf(value)`; không có → `null`.

## 5. Faker — vì sao tự cài

Không phụ thuộc thư viện ngoài; mảng dữ liệu cố định + `Random` của instance. Hệ quả: dữ
liệu không đa dạng như Faker thật nhưng đủ để test form/validate, và không thêm dependency
vào image executor.

## 6. Trường hợp biên

| Tình huống | Hành vi |
|---|---|
| `${missing}` | Chuỗi rỗng + warn |
| `${books[9].id}` ngoài phạm vi | JsonPath trả null → rỗng + warn |
| `${arr}` với arr là list | `String.valueOf(list)` → `[a, b]` (không phải JSON chuẩn) |
| Giá trị chứa `$1` | Được quote, không bị hiểu là backreference |
| Dùng chung giữa nhiều thread | `ConcurrentHashMap`, an toàn từng thao tác; không có giao dịch nhiều bước |

## 7. Liên kết

- `StepContext.variableContext` mang nó qua các bước.
- `HttpStepExecutor` ghi biến từ `extract[]`; `AssertionEngine` đọc để so sánh.
- Hằng số tên biến: `Constant.VariableContext` (`DB_PORT`, `DYNAMIC_UUID`, …).

---

## Chi tiết từng hàm

### `void put(String name, Object value)`

Ghi vào `ConcurrentHashMap` (job chấm chạy một luồng nhưng vẫn an toàn nếu tương lai chạy
song song). Không kiểm tra tên: `null` key sẽ NPE — orchestrator chỉ `put` tên lấy từ
`extract[].name` đã validate.

### `Object get(String name)`

Trả giá trị gốc (có thể là `Map`/`List` khi `extract as: json`), không stringify — nhờ vậy
`${books[0].id}` mới hoạt động. Không có → `null`.

### `Map<String,Object> snapshot()`

`Map.copyOf(variables)` — bản sao bất biến tại thời điểm gọi, dùng để lưu vào
`GradingStepResult.extractedVariables`/`extract_result` mà không lộ map sống.

### `String substitute(String template)`

| Khía cạnh | Nội dung |
|---|---|
| Input | chuỗi có `${...}` hoặc null |
| Output | chuỗi đã thay; null → null |

1. `VAR_PATTERN = \$\{([^}]+)\}` — mỗi `${...}` là một match riêng, nên một chuỗi có nhiều
   biến (`${a}-${b}`) được thay lần lượt; token không được lồng `${${a}}`.
2. Mỗi token: `resolveToken`; `null` → log warn `VARIABLE_NOT_FOUND`, thay bằng `""`
   (không làm hỏng URL/body).
3. Thay bằng `Matcher.quoteReplacement` để `$`/`\` trong giá trị không bị hiểu là group.
4. `appendTail` phần còn lại.

### `private String resolveToken(String token)`

1. Token bắt đầu bằng `$` (dynamic prefix) → `resolveDynamic`.
2. Có `[` ở vị trí > 0 → tách `base` + `nav`, lấy biến gốc rồi `navigateJson`; biến gốc
   không có → `null`.
3. Còn lại: tra map, `String.valueOf(value)`; không có → `null`.

### `private String resolveDynamic(String token)`

| Token | Giá trị |
|---|---|
| `$UUID` | `UUID.randomUUID().toString()` |
| `$TIMESTAMP` | `System.currentTimeMillis()` dạng chuỗi |
| `$FAKER_NAME` | tên ngẫu nhiên từ hai mảng họ/tên |
| `$FAKER_BOOK_TITLE` | tiêu đề sách + ` @` + số 1000–9999 |
| `$FAKER_WORD` | một từ trong `WORDS` |
| `$FAKER_EMAIL` | word + số 0–9999 + `@` + domain |
| `$FAKER_*` khác | `fakerFallback` → `"faker-" + random(100000)` |
| `$` khác | `null` → caller thay `""` |

Dynamic không bao giờ được lưu vào map, nên mỗi lần substitute lại sinh giá trị mới.

### `private Object navigateJson(Object base, String nav)`

1. `base` là `String` → dùng trực tiếp làm JSON; ngược lại `new Gson().toJson(base)`.
2. `JsonPath.using(jsonPathConfig).parse(json).read(nav)` với
   `Option.SUPPRESS_EXCEPTIONS`.
3. Ngoại lệ → log warn, trả `null`.

Ví dụ: `extract` lưu `books` dạng JSON string, `${books[0].id}` → `base = "books"`,
`nav = "[0].id"`.

### `private String fakerName()`

`FIRST_NAMES[random] + " " + LAST_NAMES[random]` — 8×8 tổ hợp, không phụ thuộc thư viện
faker ngoài.

### `private String fakerBookTitle()`

`BOOK_TITLES[random] + " @" + (1000 + random(9000))` — thêm hậu tố số để mỗi lần chạy tạo
tiêu đề khác nhau (tránh trùng unique constraint khi test tạo sách).

### `private String fakerWord()`

`WORDS[random]` — một trong 8 từ Hy Lạp.

### `private String fakerEmail()`

`fakerWord() + random(10000) + "@" + DOMAINS[random]` — không trùng tuyệt đối nhưng đủ cho
test.

### `private String fakerFallback(String token)`

`"faker-" + random(100000)` cho `$FAKER_*` chưa hỗ trợ, để plan dùng token lạ vẫn chạy thay
vì thành chuỗi rỗng.

## Walkthrough từng câu lệnh theo source

### Field khởi tạo và `put/get/snapshot`

| Câu lệnh | Ý nghĩa |
|---|---|
| `VAR_PATTERN = Pattern.compile("\\$\\{([^}]+)}")` | Tạo regex tĩnh: token phải có ít nhất một ký tự bên trong `${...}`; capture kết thúc ở dấu `}` đầu tiên, không hỗ trợ nesting. |
| `Configuration.builder().options(SUPPRESS_EXCEPTIONS).build()` | Cấu hình JsonPath dùng chung cho deep navigation; lookup không thành công thường thành null/empty thay vì throw. |
| `new ConcurrentHashMap<>()` | Tạo map cho giá trị của một context/job; map không nhận key hoặc value null. |
| `put(name,value)` → `variables.put` | Ghi/ghi đè atomically theo key; method không validate tên/giá trị trước nên null gây NPE theo hợp đồng ConcurrentHashMap. |
| `get(name)` → `variables.get` | Trả object gốc (không stringify) hoặc null nếu không có key. |
| `snapshot()` → `Map.copyOf(variables)` | Tạo map snapshot bất biến tại thời điểm gọi; không cho phép sửa snapshot; map nguồn không chứa null do ConcurrentHashMap. |

### `substitute(template)`

| Câu lệnh | Ý nghĩa/nhánh |
|---|---|
| `if (template == null) return null` | Giữ null nguyên trạng, không tạo matcher. |
| `VAR_PATTERN.matcher(template)` | Tìm các token `${...}` độc lập trong chuỗi đầu vào. |
| `new StringBuilder()` | Buffer để dựng output mà không sửa template. |
| `while (matcher.find())` | Xử lý từng match từ trái sang phải; token mới được resolve tại từng occurrence nên dynamic token lặp có thể khác nhau. |
| `matcher.group(1)` | Lấy nội dung không gồm `${`/`}`. |
| `resolveToken(token)` | Thử dynamic, deep access, rồi biến thường theo thứ tự trong helper. |
| `resolved == null` | Missing/unknown token được xem là không resolve. |
| `log.warn(VARIABLE_NOT_FOUND, token)` | Log tên token thiếu, không log cả template hay các giá trị biến. |
| `matcher.appendReplacement(sb, "")` | Thay match bằng chuỗi rỗng. |
| `Matcher.quoteReplacement(resolved)` trong nhánh có giá trị | Escape `$` và `\\` để replacement string không bị diễn giải thành group/backreference. |
| `matcher.appendTail(sb)` | Nối phần template sau match cuối cùng. |
| `return sb.toString()` | Trả chuỗi đã thay; text ngoài token được giữ nguyên. |

### `resolveToken(token)` và `resolveDynamic(token)`

| Câu lệnh | Ý nghĩa/nhánh |
|---|---|
| `token.startsWith(DYNAMIC_PREFIX)` | Mọi token bắt đầu `$` đi vào resolver dynamic trước khi tra map, nên không thể đọc biến thường bắt đầu bằng `$`. |
| `resolveDynamic(token)` | Switch các token built-in; UUID tạo `UUID.randomUUID().toString()`, timestamp lấy epoch millis, faker gọi helper ngẫu nhiên. |
| Nhánh `default` trong switch dynamic | Prefix `$FAKER_` gọi fallback; token `$` khác trả null và caller thay rỗng/cảnh báo. |
| `bracketIdx = token.indexOf('[')` | Tìm bắt đầu deep navigation. |
| `if (bracketIdx > 0)` | Chỉ coi là deep access khi có base name trước dấu ngoặc; `[` ở vị trí đầu không vào nhánh này. |
| `substring(0, bracketIdx)` và `substring(bracketIdx)` | Tách base variable và JsonPath navigation suffix. |
| `variables.get(baseName)` | Tìm object base; null trả null ngay, không log ở helper này (log do `substitute`). |
| `navigateJson(base, nav)` | Truy cập sâu; kết quả null trả null, giá trị khác stringify bằng `String.valueOf`. |
| Nhánh thường `variables.get(token)` | Tra biến nguyên tên và stringify object nếu có; không có thì null. |

### `navigateJson(base, nav)`

| Câu lệnh | Ý nghĩa/nhánh |
|---|---|
| `if (base == null) return null` | Guard trước khi serialize/parse. |
| `base instanceof String str ? str : new Gson().toJson(base)` | Chuỗi được giả định đã là JSON text; object/list khác được serialize thành JSON. Chuỗi thường không phải JSON hợp lệ có thể lỗi khi parse. |
| `JsonPath.using(jsonPathConfig).parse(json).read(nav)` | Đọc suffix như `[0].id` từ gốc JSON; SUPPRESS_EXCEPTIONS có thể làm lookup sai trả null. |
| `catch (Exception e)` | Bắt lỗi parse/navigate còn lại, warn path và trả null thay vì ném. |

### Faker helpers

| Helper/câu lệnh | Ý nghĩa |
|---|---|
| `new Random()` theo instance | Sinh ngẫu nhiên giả; không phải bộ Faker external và không deterministic giữa lần gọi. |
| `fakerName()` | Độc lập chọn một phần tử trong FIRST_NAMES và một trong LAST_NAMES rồi nối khoảng trắng. |
| `fakerBookTitle()` | Chọn tiêu đề sách, nối ` @` và số trong khoảng 1000–9999 (`nextInt(9000)` + 1000). |
| `fakerWord()` | Chọn ngẫu nhiên một phần tử trong WORDS. |
| `fakerEmail()` | Gọi `fakerWord`, nối số 0–9999 và chọn domain; không có đảm bảo uniqueness. |
| `fakerFallback(token)` | Tham số token hiện không được dùng trong thân hàm; sinh chuỗi `faker-` + số 0–99999. |
