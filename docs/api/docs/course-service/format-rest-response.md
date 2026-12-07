# `FormatRestResponse` — giải thích mã nguồn định dạng response

Tài liệu source-first cho `FormatRestResponse`, `ApiMessage`, `ApiResponse` và `ResultPaginationDTO`. Đây là lớp dùng chung ảnh hưởng JSON mà nhiều controller trả về; nó không phải endpoint riêng.

**Source:**
- `src-services/course-service/src/main/java/vn/edu/ptit/web_grading_system/course_service/util/FormatRestResponse.java`
- `.../util/annotation/ApiMessage.java`
- `.../dto/response/ApiResponse.java`
- `.../dto/response/ResultPaginationDTO.java`

## 1. Vị trí trong luồng HTTP

`FormatRestResponse` implements `ResponseBodyAdvice<Object>` nên chạy sau khi controller đã tạo return value và trước khi Spring serialize response body. Nó thay đổi **body**, không tự đổi HTTP status. Với handler thành công thông thường, body được đặt vào `ApiResponse`; `Page<?>` được đổi thành `ResultPaginationDTO`. Body lỗi có status từ 400 trở lên được giữ nguyên. Các route nội bộ/webhook/health/version/OpenAPI và một số body không JSON được loại trừ.

| Input | Output |
|---|---|
| Body controller, HTTP status, `MethodParameter`, request URI, converter được Spring chọn | Body giữ nguyên hoặc `ApiResponse`/`ResultPaginationDTO` bọc quanh dữ liệu |

## 2. Chú giải `supports(...)` theo từng câu lệnh

Method nhận kiểu converter Spring dự định dùng cho response.

| Câu lệnh | Tác dụng |
|---|---|
| `return converterType != ByteArrayHttpMessageConverter.class;` | Trả `false` duy nhất khi converter được chọn chính xác là `ByteArrayHttpMessageConverter`; Spring khi đó không chạy `beforeBodyWrite` cho byte-array response. Các converter khác được advice hỗ trợ. Check này ngăn bọc `ApiResponse` rồi khiến byte-array converter cast sai kiểu và gây 500. |

## 3. Chú giải `beforeBodyWrite(...)` theo đúng thứ tự chạy

| Câu lệnh trong source | Tác dụng / nhánh |
|---|---|
| `((ServletServerHttpResponse) response).getServletResponse()` | Lấy `HttpServletResponse` để đọc status và set content type. Cách ép kiểu này dựa vào ứng dụng MVC/Servlet hiện tại. |
| `isExcluded(request.getURI().getPath())` | Chỉ dùng path, không dùng query string; nếu true thì `return body` ngay, không tìm annotation và không bọc. |
| `returnType.getMethodAnnotation(ApiMessage.class)` | Đọc message tùy chỉnh trên method controller; annotation thiếu thì dùng mặc định ở bước dựng body. |
| `wrap(body, servletResponse.getStatus(), message != null ? message.value() : "Success")` | Gọi hàm quyết định format. Status lấy từ response thực tế sau controller/advice; message dùng `@ApiMessage` nếu có, nếu không là literal `Success`. |
| `if (wrapped instanceof ApiResponse<?>)` | Chỉ chỉnh Content-Type với kết quả đã bọc API response; body raw như `String`/`Resource` không bị ép thành JSON ở đây. |
| `servletResponse.setContentType(MediaType.APPLICATION_JSON_VALUE)` | Ghi `application/json` trước serialize, tránh Spring chọn nhầm converter dựa vào `Accept: application/octet-stream`. |
| `return wrapped` | Trả body mới cho Spring serialize. Method không thay status code; status do controller/exception handler quyết định. |

## 4. Chú giải `wrap(body, status, message)`

Các nhánh được xét theo đúng thứ tự; nhánh đầu tiên khớp sẽ dừng xử lý.

| Câu lệnh/nhánh | Tác dụng |
|---|---|
| `body instanceof ApiResponse<?> || body instanceof String || body instanceof Resource` | Trả nguyên body để không bọc envelope lồng nhau, không biến response `String` thành object JSON, và không phá file/resource response. Source hiện chỉ kiểm tra các type cụ thể này; không nên suy ra mọi dạng streaming đều tự được nhận diện. |
| `if (status >= 400) return body` | Không bọc body của HTTP error. Các exception handler thường đã trả sẵn `ApiResponse`; nếu body lỗi là type khác thì advice cũng giữ nguyên type đó. |
| `if (body instanceof Page<?> page)` | Nhánh thành công cho Spring Data `Page`: chuyển metadata/content sang DTO pagination thay vì serialize toàn bộ implementation của `Page`. |
| `.meta(Meta.builder().page(page.getNumber()).pageSize(page.getSize()).pages(page.getTotalPages()).total(page.getTotalElements()).build())` | Chép chỉ số trang 0-based, kích thước trang, tổng số trang và tổng số record vào metadata. |
| `.result(page.getContent())` | Đưa danh sách phần tử của trang hiện tại vào trường `result`; không tải thêm trang khác. |
| `return ApiResponse.<Object>builder().status(status).message(message).data(ResultPaginationDTO...).build()` | Bọc pagination trong envelope; `data` chứa `{meta, result}`. |
| Nhánh cuối `ApiResponse.<Object>builder().status(status).message(message).data(body).build()` | Với body thành công không phải Page và không phải raw/excluded type, đặt body gốc vào `data`. `error` không set nên `@JsonInclude(NON_NULL)` làm field `error` vắng trong JSON. |

## 5. Chú giải `isExcluded(path)`

Biểu thức trả về `true` nếu có ít nhất một điều kiện đúng:

| Điều kiện | Lý do/ảnh hưởng |
|---|---|
| `path.contains("/internal/")` | Giữ response nội bộ nguyên dạng. Chỉ path có đoạn `/internal/` khớp; không phải mọi path bắt đầu bằng `/internal`. |
| `path.contains("/webhook")` | Không bọc payload webhook. |
| `path.endsWith("/health") || path.endsWith("/version")` | Giữ response health/version nguyên dạng. |
| `path.startsWith("/v3/api-docs") || path.startsWith("/swagger-ui") || path.equals("/swagger-ui.html")` | Không bọc tài liệu/OpenAPI assets để Swagger UI đọc đúng format. |
| `return body` ở `beforeBodyWrite` | Khi path khớp, giữ body chính xác như controller tạo; các bước còn lại không chạy. |

## 6. DTO envelope và pagination

### 6.1 `ApiMessage`

`@Retention(RUNTIME)` khiến annotation còn đọc được lúc chạy; `@Target(METHOD)` giới hạn annotation ở method. `String value()` là message mà `FormatRestResponse` đặt vào `ApiResponse.message`. Ví dụ `@ApiMessage("Assignment created")`; thiếu annotation thì message là `Success`.

### 6.2 `ApiResponse<T>`

| Field | Wire type | Serialization |
|---|---|---|
| `status` | integer | HTTP status được sao chép vào body, không thay thế status line |
| `message` | string | `@ApiMessage` hoặc `Success`; factory `error` cũng nhận message |
| `data` | generic JSON value | Dữ liệu endpoint hoặc pagination; null bị loại do `@JsonInclude(NON_NULL)` |
| `error` | string | Chỉ được factory `error(...)` gán; null bị loại khỏi JSON |

`ok(data)` gọi `ok(data, null)`; factory này đặt status body `200`, message có thể null và data. `error(status,message,errorDetail)` đặt status/message/error mà không set data. Các factory này không tự tạo HTTP response; controller/handler phải bọc chúng trong `ResponseEntity` nếu cần.

### 6.3 `ResultPaginationDTO.from(Page<T>)`

Method tạo `Meta` từ `getNumber()`, `getSize()`, `getTotalPages()`, `getTotalElements()`, rồi đưa `getContent()` vào `result`. Không sửa `Page` đầu vào.

**Ví dụ body thành công không phân trang:**

```json
{
  "status": 200,
  "message": "Assignment created",
  "data": {
    "id": "16cebadb-2485-4494-be5b-7f6641887559",
    "title": "Bài kiểm tra CRUD"
  }
}
```

**Ví dụ body phân trang:**

```json
{
  "status": 200,
  "message": "Success",
  "data": {
    "meta": { "page": 0, "pageSize": 20, "pages": 1, "total": 1 },
    "result": [
      { "id": "16cebadb-2485-4494-be5b-7f6641887559", "title": "Bài kiểm tra CRUD" }
    ]
  }
}
```

Ví dụ chỉ minh họa shape; field thực tế của phần tử do DTO endpoint quyết định.

## 7. Luồng end-to-end

```text
HTTP request
  → Spring chọn controller + converter
  → handler trả ResponseEntity/body/status
  → supports(converterType)
      ├─ ByteArrayHttpMessageConverter → bỏ qua advice
      └─ converter khác → beforeBodyWrite
           ├─ excluded path → giữ nguyên body
           └─ path thường → wrap(body,status,message)
                ├─ body đã envelope/String/Resource → giữ nguyên
                ├─ status >= 400 → giữ body lỗi nguyên dạng
                ├─ Page → ResultPaginationDTO → ApiResponse
                └─ body thường → ApiResponse(data=body)
  → Spring serialize body; HTTP status vẫn theo response ban đầu
```

## 8. Lưu ý khi đọc tài liệu controller

- Controller có thể khai `ResponseEntity<AssignmentResponse>` nhưng wire response thành công vẫn là `ApiResponse<AssignmentResponse>` do `ResponseBodyAdvice`.
- Controller trả `Page<T>` thường ra envelope với `data.meta` và `data.result`, không phải JSON `Page` mặc định.
- Không áp quy tắc wrap này cho route loại trừ, `String`, `Resource`, body có status lỗi hoặc controller đã trả `ApiResponse`.
- `GlobalExceptionHandler` trả `ApiResponse` và status HTTP riêng; vì body đã là `ApiResponse` hoặc status lỗi, advice không thêm envelope lần nữa.
