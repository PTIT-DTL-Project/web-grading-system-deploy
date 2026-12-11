# AssertionEngine — executor-service

Nơi lưu: `docs/api/docs/executor-service/assertion-engine.md`

Mục đích: giải thích toàn bộ engine so khớp assertion cho bước HTTP: 13 loại assertion,
ngữ nghĩa `json_path`, so sánh số/chuỗi, `any_of` lồng nhau, và cách lỗi được báo.

---

## 1. Tổng quan

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.scoring` |
| Annotation | `@Component` |
| Ai gọi | `HttpStepExecutor` sau mỗi request |
| Output | `List<AssertionDetail>` — mỗi phần tử là một kết quả có `kind/expected/actual/passed/message` |

Dùng Gson để so JSON và Jayway JsonPath (cấu hình `SUPPRESS_EXCEPTIONS`) để đọc field.

## 2. `AssertionDetail`

| Trường | Ý nghĩa |
|---|---|
| `kind` | Loại assertion (`status`, `contains`, `json_path`, …) |
| `expected` | Giá trị kỳ vọng (có thể là path, pattern, số, object JSON) |
| `actual` | Giá trị thực tế |
| `passed` | Kết quả |
| `message` | Thông điệp người đọc được |

## 3. `evaluateHttp(actualStatus, actualBody, config, vars)`

1. `config == null` → danh sách rỗng.
2. Nếu có `expected_status` → thêm một detail `status` (so sánh trực tiếp).
3. Nếu không có `assertions[]` (hoặc không phải array) → trả những gì đã có.
4. Lặp `assertions[]`: đọc `kind`, gọi hàm tương ứng; `kind` lạ → detail `passed = false`
   với `UNKNOWN_ASSERTION_KIND_PREFIX + kind`.

## 4. Bảng assertion

| `kind` | Field cấu hình | Logic |
|---|---|---|
| `status` | `equals` (int) | `actualStatus == expected` |
| `contains` | `text` | `actualBody.contains(text)`; body null → fail |
| `json_path` | `path`, `exists` (mặc định true) | Đọc path; `exists` tính là "khác null và list không rỗng"; so với `exists` |
| `body_equals` | `json` | Parse cả hai bằng Gson, `JsonElement.equals` |
| `body_structure` | `json` | `GsonStructureComparator.sameStructure` — chỉ so cấu trúc/kiểu, bỏ giá trị |
| `field_equals` | `path`, `equals` (string, có thể chứa biến) | Đọc path rồi `fieldEquals` |
| `array_length` | `path`, `equals` (int) | `arrayLength(result)` so với expected |
| `contains_item` | `path`, `equals` (string) | List chứa item (so `String.valueOf`) |
| `json_path_equals` | `path`, `equals` (string, có biến) | Như `field_equals` nhưng kind riêng |
| `greater_than` | `path`, `value` | `actual > value` theo `BigDecimal`; actual không phải Number → fail |
| `less_than` | `path`, `value` | Tương tự, `<` |
| `matches_regex` | `path`, `pattern` | `String.matches(pattern)` trên `String.valueOf(result)` |
| `any_of` | `assertions[]` | Đúng nếu **ít nhất một** assertion con đúng |

## 5. Ngữ nghĩa quan trọng

### 5.1 `json_path` với `exists`

- `exists` không khai → mặc định `true`.
- Giá trị đọc được: `result != null` và (nếu là `List`) không rỗng.
- Kết quả `passed = (exists == shouldExist)` — nên `exists: false` dùng để kiểm tra field
  **không** xuất hiện.
- Ngoại lệ khi đọc path: `passed = !shouldExist`; message `JSON_PATH_CORRECTLY_NOT_FOUND`
  nếu đúng kỳ vọng không tồn tại, ngược lại message lỗi.

### 5.2 `fieldEquals` — số vs chuỗi

```text
actual == null            → false (field thiếu hoặc null đều fail)
actual là Number          → expected parse BigDecimal, so compareTo (1.0 == 1)
actual kiểu khác          → expected.equals(String.valueOf(actual)) ("00123" ≠ "123")
```

Ghi chú: review 2026-09-20, Pullfrog PR #16.

### 5.3 Biến trong expected

`field_equals` và `json_path_equals` chạy `vars.substitute(expectedRaw)` — cho phép kỳ vọng
tham chiếu biến đã extract (ví dụ `${submission_id}`). Các kind khác không thay biến.

### 5.4 `any_of`

- `assertions` rỗng/không phải array → fail với `no sub-assertions configured`.
- Duyệt con, trả ngay khi một con đúng (`ANY_OF_MATCHED`).
- `status` con trong `any_of` được gọi với `actualStatus = 0` (comment trong code: status
  không có ngữ cảnh thực trong any_of) — nên tránh đặt `status` trong `any_of`.
- Không hỗ trợ `any_of` lồng `any_of` (nhánh default coi là kind lạ → fail).

### 5.5 Regex

`String.matches` khớp **toàn bộ** chuỗi, không phải tìm chuỗi con. Muốn tìm con phải dùng
`.*pattern.*`.

## 6. Trường hợp biên

| Tình huống | Kết quả |
|---|---|
| Body không phải JSON, assertion `json_path` | JsonPath ném lỗi (bị suppress → null) → `exists=false` |
| `greater_than` với expected không parse số | Exception → fail với message lỗi path |
| `array_length` trên scalar | `arrayLength` trả 1 |
| `contains_item` trên scalar | So `String.valueOf` scalar với expected |
| `body_equals` với body null | Parse `null` literal → so với expected |
| `config.assertions` có phần tử null | `assertion.path(...)` NPE → lan ra ngoài (không bọc) |

## 7. Liên kết

- `HttpStepExecutor` gọi `evaluateHttp`, gộp detail vào `GradingStepResult`.
- `EvidenceRedactor` che `expected/actual` trước khi lưu/gửi.
- `VariableContext.substitute` cấp biến cho `field_equals`/`json_path_equals`.

---

## Chi tiết từng hàm

### `List<AssertionDetail> evaluateHttp(int actualStatus, String actualBody, JsonNode config, VariableContext vars)`

| Khía cạnh | Nội dung |
|---|---|
| Input | status thực, body thực (có thể null), config bước, context biến |
| Output | danh sách `AssertionDetail` theo thứ tự: `expected_status` trước, rồi `assertions[]` |
| Config null | trả list rỗng (coi như không có assertion) |

1. Nếu `config.expected_status` có giá trị → tạo detail `status` so bằng; message
   `STATUS_MATCHED` hoặc `Expected status X but got Y`.
2. Không có `assertions` hoặc không phải array → trả list hiện tại (chỉ có status).
3. Với từng phần tử `assertions[]`: đọc `kind`, `switch` sang hàm kiểm tương ứng; `kind` lạ →
   detail `passed = false` với `UNKNOWN_ASSERTION_KIND_PREFIX + kind` (không ném).

### Dedupe verdict trùng lặp (2026-12-11)

Config bước HTTP có thể chứa **cả** `expected_status` **lẫn** một mục `{"kind":"status","equals":N}`
trong `assertions[]` (hai ô nhập liệu độc lập ở editor — các step của assignment CRUD đã bị
author kiểu này). Trước fix, mỗi bước sinh verdict status **2 lần**: bảng «Chi tiết kiểm tra»
lặp dòng, dòng Lỗi/summaryLog lặp chữ («status: expected 401, got 200» ×2) — dễ bị tưởng
như lỗi retry/re-grade.

`evaluateHttp` kết thúc bằng `dropDuplicateVerdicts`: bỏ verdict sau đó trùng hoàn toàn
(kind, expected, actual, passed, message). Verdict **khác nhau** (ví dụ `expected_status: 200`
+ array `status = 201`) đều được giữ. Chỉ áp dụng cho HTTP path; bảng chi tiết vẫn giữ đủ
mỗi check một dòng sau khi dedupe (dedupe xảy ra trước khi lưu, nên cả hai nguồn hiển thị đều sạch).

`evaluateHttp` **không** tự quyết định bước pass/fail — `HttpStepExecutor` kiểm
`allMatch(passed)`; nhờ vậy bước có 0 assertion vẫn `PASSED` khi request chạy được.

### `checkStatus(assertion, actualStatus)`

Đọc `equals` (int), so bằng với status thực; detail `kind = status`, expected/actual là số.

### `checkContains(assertion, actualBody)`

Đọc `text`, kiểm `actualBody != null && actualBody.contains(text)` — so chuỗi con thô,
không parse JSON, phân biệt hoa thường. Body null → fail.

### `checkJsonPath(assertion, actualBody)`

1. `path`; `shouldExist = !has(exists) || exists == true` (mặc định true).
2. `JsonPath.parse(actualBody != null ? body : "{}").read(path)`.
3. `exists = result != null && (!(result instanceof List) || list không rỗng)` — mảng rỗng bị
   coi là không tồn tại.
4. `passed = exists == shouldExist`; detail `expected = path`, `actual = result`.
5. Ngoại lệ JsonPath: `passed = !shouldExist` (path hỏng + kỳ vọng không tồn tại → pass),
   message `JSON_PATH_CORRECTLY_NOT_FOUND` hoặc lỗi.

### `checkBodyEquals(assertion, actualBody)`

So **cấu trúc JSON đầy đủ** bằng Gson: parse `assertion.json` và body (body null →
`null` JSON), so `JsonElement.equals` (thứ tự key không quan trọng với object nhưng mảng
phải cùng thứ tự). Parse lỗi → detail fail, message `BODY_EQUALS_PARSE_ERROR_PREFIX`.

### `checkBodyStructure(assertion, actualBody)`

Parse hai phía rồi `GsonStructureComparator.sameStructure(expected, actual)` — chỉ so hình
dạng (kiểu node, tập key, độ dài mảng), bỏ qua giá trị. Dùng khi chỉ cần "đúng schema".

### `checkFieldEquals(assertion, actualBody, vars)`

1. `path`, `expected = vars.substitute(assertion.equals)` (biến được thay trong giá trị kỳ
   vọng).
2. Đọc field; so qua `fieldEquals` (null → fail; Number → `BigDecimal.compareTo`, nên
   `1.0 == 1`; còn lại so chuỗi chính xác nên `"00123" != "123"`).
3. Ngoại lệ JsonPath → fail với `JSON_PATH_ERROR_PREFIX`.

### `checkArrayLength(assertion, actualBody)`

Đọc mảng tại `path`, tính độ dài qua `arrayLength`, so bằng với `equals` (int). Không phải
mảng: `arrayLength` trả 1 cho scalar, 0 cho null.

### `checkContainsItem(assertion, actualBody)`

Đọc mảng tại `path`, `containsItem` so `String.valueOf(item)` với `equals` — so chuỗi, nên
`{"id":1}` cần `equals` đúng dạng chuỗi. Scalar được coi là list 1 phần tử.

### `checkJsonPathEquals(assertion, actualBody, vars)`

Như `checkFieldEquals` nhưng `kind = json_path_equals`; dùng khi giảng viên muốn nêu rõ
đang so JsonPath (khác biệt chủ yếu ở nhãn hiển thị).

### `checkGreaterThan(assertion, actualBody)` / `checkLessThan(...)`

1. `expected = new BigDecimal(assertion.value)` — không substitute biến (khác
   `field_equals`).
2. Giá trị tại `path` không phải `Number` → fail với message "value is not a number".
3. So `BigDecimal.compareTo` với `> 0` (hoặc `< 0`). `expected` không parse được → nhánh
   catch, fail với `JSON_PATH_ERROR_PREFIX`.

### `checkMatchesRegex(assertion, actualBody)`

Đọc `pattern`, lấy chuỗi tại `path` (`null` → `""`), `actualStr.matches(pattern)` —
**khớp toàn chuỗi**, không phải `find()`; muốn khớp một phần phải viết `.*pattern.*`.

### `checkAnyOf(assertion, actualBody, vars)`

1. `assertions` con rỗng/không phải array → fail "no sub-assertions configured".
2. Duyệt từng sub, `switch` như `evaluateHttp`; `status` con dùng `actualStatus = 0` vì
   không có status thật trong ngữ cảnh này (ghi rõ trong chú thích mã).
3. Sub đầu tiên pass → trả `passed = true`, message `ANY_OF_MATCHED` (không chạy tiếp).
4. Không sub nào pass → fail "none of the sub-assertions passed".
5. `any_of` **không** lồng `any_of` (không có case) — sub `any_of` rơi vào default → fail.

### `private int arrayLength(Object result)`

`null` → 0; `List` → `size()`; `Object[]` → `length`; còn lại → 1.

### `private boolean containsItem(Object result, String expected)`

`null` → false; `List` → duyệt, so `expected.equals(String.valueOf(item))`; scalar → so
chuỗi trực tiếp.

### `private boolean fieldEquals(String expected, Object actual)`

| Kiểu actual | Cách so |
|---|---|
| null | luôn `false` (field thiếu hoặc JSON null không bao giờ khớp) |
| `Number` | `new BigDecimal(expected).compareTo(new BigDecimal(actual)) == 0`; parse lỗi → `false` |
| khác | `expected.equals(String.valueOf(actual))` |

Chủ ý: `1.0` khớp `1` (số), nhưng `"00123"` không khớp `"123"` (chuỗi). Review 2026-09-20,
Pullfrog PR #16.

### `private static String safeMessage(Exception e)`

`getMessage()` nếu có, ngược lại `toString()`. Tránh NPE khi dựng message lỗi từ exception
không có message.

## Walkthrough từng câu lệnh theo source

### Khởi tạo engine và model `AssertionDetail`

| Câu lệnh/annotation | Tác dụng |
|---|---|
| `@Component` | Đăng ký `AssertionEngine` làm Spring bean. |
| `new Gson()` | Tạo serializer/parser Gson dùng chung cho các check JSON của instance. |
| `Configuration.builder().options(SUPPRESS_EXCEPTIONS).build()` | Tạo cấu hình JsonPath; một số lỗi lookup được biểu diễn thành null/empty thay vì ném, còn lỗi thực sự phát sinh vẫn được catch ở từng hàm. |
| `@Data`, `@Builder`, `@NoArgsConstructor`, `@AllArgsConstructor` trên `AssertionDetail` | Lombok sinh accessors, builder và constructors; field `passed` là boolean. Không có logic nghiệp vụ ẩn trong DTO. |

### `evaluateHttp(...)`

| Source statement | Ý nghĩa/nhánh |
|---|---|
| `new ArrayList<>()` | Tạo danh sách rỗng có thứ tự để gom kết quả. |
| `if (config == null) return results` | Config null không tạo assertion nào và không lỗi. |
| `hasNonNull(EXPECTED_STATUS)` | Chỉ tạo assertion status tổng hợp nếu field tồn tại và khác JSON null. |
| `.asInt()` | Đọc status mong đợi thành integer theo Jackson; không có validation riêng tại đây. |
| `actualStatus == expected` | So sánh số nguyên trực tiếp. |
| `AssertionDetail.builder()...build()` | Tạo detail status, message chọn nhánh pass/fail bằng ternary; detail được add trước các assertion trong mảng. |
| `!hasNonNull(ASSERTIONS) || !isArray()` | Nếu thiếu/null hoặc không phải array, trả kết quả status đã có; `||` short-circuit tránh dereference nhánh sau khi field không tồn tại. |
| `for (... : config.get(ASSERTIONS))` | Duyệt theo thứ tự cấu hình; phần tử null hoặc shape sai không được validate trước và có thể làm phát sinh lỗi khi đọc `path`. |
| `assertion.path(KIND).asString()` | Đọc kind; thiếu/sai kiểu cho kết quả string theo Jackson, sau đó switch default xử lý unknown kind. |
| `switch(kind)` | Gọi đúng helper tương ứng; `any_of` được dispatch riêng, còn loại không biết tạo detail fail thay vì throw. |
| `results.add(detail)` | Giữ từng kết quả theo thứ tự config, không dừng khi một assertion fail. |
| `return results` | Trả toàn bộ details; class này không tổng hợp pass/fail toàn bước. |

### `checkStatus` và `checkContains`

| Method/câu lệnh | Ý nghĩa |
|---|---|
| `checkStatus`: `.path(EQUALS).asInt()` | Đọc expected status; nếu field thiếu, Jackson trả mặc định số 0. |
| `actualStatus == expected` | So trực tiếp, không kiểm tra status có nằm 100–599. |
| Builder `.kind/.expected/.actual/.passed/.message` | Tạo kết quả chứa hai số và message pass/fail. |
| `checkContains`: `.path(TEXT).asString()` | Đọc chuỗi con cần tìm; không parse body thành JSON. |
| `actualBody != null && actualBody.contains(text)` | Null body fail; còn lại kiểm substring phân biệt hoa thường; `&&` tránh gọi `contains` trên null. |
| Builder result | Lưu toàn bộ body vào `actual`, expected text, trạng thái và message có prefix/suffix tương ứng. |

### `checkJsonPath`

| Câu lệnh | Ý nghĩa/nhánh |
|---|---|
| Đọc `path` qua `.path(...).asString()` | Lấy biểu thức JsonPath cần truy vấn. |
| `!has(EXISTS) || get(EXISTS).asBoolean(true)` | Không khai exists thì mặc định kỳ vọng tồn tại; nếu có thì lấy boolean, default true. |
| `actualBody == null ? "{}" : actualBody` | Body null được thay bằng JSON object rỗng cho riêng helper này. |
| `JsonPath.using(jsonPathConfig).parse(...).read(path)` | Đọc giá trị theo path với SUPPRESS_EXCEPTIONS. |
| `result != null && (!(result instanceof List) || !list.isEmpty())` | Xem null/mảng rỗng là không tồn tại; scalar/object và list không rỗng là tồn tại. |
| `exists == shouldExist` | Assertion pass khi thực tế trùng kỳ vọng tồn tại/không tồn tại. |
| `catch (Exception e)` | Nếu lookup/parse thực sự ném, actual được ghi null; pass chỉ khi config kỳ vọng path không tồn tại. |
| Ternary message trong catch | Pass dùng `JSON_PATH_CORRECTLY_NOT_FOUND`; fail mới ghép exception message vào lỗi. |

### `checkBodyEquals` và `checkBodyStructure`

| Câu lệnh | Ý nghĩa |
|---|---|
| `assertion.path(JSON).toString()` | Lấy JSON subtree cấu hình thành chuỗi JSON làm expected; thiếu field thành biểu diễn node missing theo Jackson. |
| `actualBody == null ? NULL_JSON : actualBody` | Body null được parse thành literal JSON null, khác với `{}` ở `checkJsonPath`. |
| `gson.fromJson(..., JsonElement.class)` | Parse actual và expected; lỗi parse được xử lý trong catch. |
| `expectedEl.equals(actualEl)` ở `checkBodyEquals` | So sánh giá trị/cấu trúc JSON đầy đủ bằng semantics Gson. |
| `GsonStructureComparator.sameStructure(expectedEl, actualEl)` ở `checkBodyStructure` | Dùng helper riêng để so shape mà không đòi giá trị bằng nhau. |
| Builder success | Ghi expected/actual đã parse và message theo boolean pass. |
| `catch (Exception e)` | Trả detail fail với parse-error prefix; source không gán expected/actual trong nhánh này. |

### `checkFieldEquals` và `checkJsonPathEquals`

| Câu lệnh | Ý nghĩa |
|---|---|
| Đọc `path`, `equals` thành string | Lấy locator và expected thô; không ép expected sang số tại đây. |
| `vars != null ? vars.substitute(expectedRaw) : expectedRaw` | Thay biến chỉ khi có `VariableContext`; null context giữ nguyên chuỗi. |
| Parse body null thành `{}` trong `checkFieldEquals`, nhưng thành `NULL_JSON` trong `checkJsonPathEquals` | Khác biệt literal đúng theo source; không đồng nhất hai helper. |
| `.read(path)` | Đọc actual; nếu JsonPath ném, chuyển sang catch. |
| `fieldEquals(expected, actual)` | So sánh null fail, số bằng BigDecimal, kiểu khác bằng chuỗi chính xác. |
| Builder result | Hai hàm giữ expected đã substitute, actual vừa đọc, nhãn kind khác nhau và thông điệp tương ứng. |
| `catch (Exception e)` | Trả fail và gắn lỗi path; field-equals có expected, json-path-equals cũng có expected, actual null. |

### `checkArrayLength` và `checkContainsItem`

| Câu lệnh | Ý nghĩa |
|---|---|
| Đọc path, expected từ `EQUALS` | `array_length` ép expected thành int; `contains_item` đọc expected thành string. |
| Parse body null thành `NULL_JSON`, rồi `.read(path)` | Truy vấn body; lỗi lookup/parse vào catch. |
| `arrayLength(result)` | Null → 0, List → size, Object[] → length, scalar/object khác → 1. |
| `containsItem(result, expected)` | List so từng item bằng `String.valueOf`; scalar so trực tiếp bằng string; null fail. |
| Builder result | Lưu độ dài hoặc raw result tương ứng và thông điệp theo match. |
| `catch (Exception e)` | Tạo detail fail, actual null và message JSON_PATH_ERROR; với array length vẫn giữ expected int, contains-item giữ expected string. |

### `checkGreaterThan` và `checkLessThan`

| Câu lệnh | Ý nghĩa/nhánh |
|---|---|
| Đọc `PATH` và `VALUE` dạng string | Lấy biểu thức truy vấn và ngưỡng; value không được substitute biến. |
| Parse null body thành `NULL_JSON`, rồi đọc JsonPath | Trích actual trước khi so ngưỡng. |
| `new BigDecimal(expectedRaw)` | Parse ngưỡng trước kiểm tra actual type; expected sai định dạng rơi vào catch chung. |
| `if (!(actual instanceof Number))` | String số cũng bị từ chối; chỉ node chuyển thành `Number` mới qua nhánh tiếp. |
| `new BigDecimal(actual.toString())` | Chuyển actual Number sang decimal để so không dùng phép so double trực tiếp. |
| `compareTo(expectedNum) > 0` / `< 0` | Greater-than và less-than là bất đẳng thức nghiêm, bằng nhau đều fail. |
| Builder thành công/so sánh | Lưu expected raw, actual decimal; message chọn theo boolean. |
| Catch | Parse ngưỡng, JsonPath hoặc chuyển số có lỗi đều thành detail fail với actual null và JSON_PATH_ERROR_PREFIX. |

### `checkMatchesRegex`

1. Đọc path và pattern dưới dạng string.
2. Parse body null thành `NULL_JSON`, sau đó đọc path.
3. Actual null được thay bằng chuỗi rỗng; giá trị khác dùng `String.valueOf`.
4. `actualStr.matches(pattern)` áp dụng regex trên toàn bộ chuỗi. Pattern lỗi hoặc lỗi JsonPath đi vào catch và trả detail fail, actual null.
5. Builder lưu pattern làm expected, chuỗi thực tế làm actual, và message theo kết quả.

### `checkAnyOf`

| Câu lệnh | Ý nghĩa/nhánh |
|---|---|
| `assertion.path(ASSERTIONS)` | Lấy danh sách assertion con; `path` trả missing node thay vì null thông thường, nhưng guard null vẫn có trong source. |
| `!isArray() || isEmpty()` | Thiếu/sai kiểu/rỗng tạo detail fail `no sub-assertions configured`. |
| Vòng `for (sub : subAssertions)` | Duyệt từng sub theo thứ tự cấu hình. |
| `sub.path(KIND).asString()` và `switch(subKind)` | Dispatch các loại hỗ trợ; không có case ANY_OF nên lồng nhau rơi về unknown-kind fail. |
| Case `STATUS -> checkStatus(sub, 0)` | Dùng status giả 0 vì method không nhận actual HTTP status; comment source cảnh báo status không có ngữ cảnh trong `any_of`. |
| `if (subDetail.isPassed())` | Dừng ngay ở sub đầu tiên pass và tạo detail ANY_OF pass; không trả detail con ra ngoài. |
| Hết vòng lặp | Nếu không sub nào pass thì trả detail ANY_OF fail với message none passed. |

### Helper `arrayLength`, `containsItem`, `fieldEquals`, `safeMessage`

| Câu lệnh | Tác dụng |
|---|---|
| `arrayLength`: `result == null` | Trả 0 cho giá trị thiếu/null. |
| `result instanceof List<?> list` | Trả số phần tử của List. |
| `result instanceof Object[]` | Trả độ dài mảng object Java; primitive array không match nhánh này và sẽ về scalar length 1. |
| `return 1` | Mọi scalar hoặc object không thuộc hai kiểu trên được tính như một giá trị. |
| `containsItem`: null guard | Null không chứa item và trả false. |
| Vòng qua List | So expected với `String.valueOf(item)`; gặp phần tử đầu tiên trùng thì return true, hết list mới false. |
| Nhánh non-List | So chuỗi expected với `String.valueOf(result)` một lần. |
| `fieldEquals`: `actual == null` | Field thiếu và JSON null luôn fail, không so với chuỗi "null". |
| `actual instanceof Number actualNum` | Chọn nhánh numeric, parse expected và actual bằng BigDecimal, `compareTo == 0` bỏ khác biệt scale như 1.0/1. |
| `catch (NumberFormatException)` | Expected số sai định dạng trả false thay vì làm assertion engine throw. |
| Nhánh còn lại | `expected.equals(String.valueOf(actual))` so chuỗi chính xác, phân biệt dạng biểu diễn. |
| `safeMessage(Exception e)` | Trả `getMessage()` nếu khác null, nếu không trả `toString()`; method hiện được khai báo nhưng không có call site trong class này. |