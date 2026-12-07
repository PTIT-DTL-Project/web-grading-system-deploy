# ArtifactService — executor-service

Nơi lưu: `docs/api/docs/executor-service/artifact-service.md`

Mục đích: giải thích cách tải submission zip từ RustFS, giải nén an toàn (chặn zip-slip),
phục hồi quyền thực thi cho wrapper Maven/Gradle, và vá `distributionUrl` của Maven wrapper.

---

## 1. Tổng quan

| Thuộc tính | Giá trị |
|---|---|
| Package | `...executor_service.service.infra` |
| Annotation | `@Service`, `@RequiredArgsConstructor`, `@Slf4j` |
| Phụ thuộc | `MinioClient`, `RustFsProperties`, `ExecutorProperties` |
| Ai gọi | `GradingOrchestrator` ở giai đoạn `BUILDING` |

## 2. `fetchWorkDir(UUID submissionId, String rustfsPath)`

| Khía cạnh | Nội dung |
|---|---|
| Work dir | `executorProperties.tempDir()/<submissionId>` |
| Output | `Path` thư mục đã giải nén |
| Lỗi | `IllegalStateException(FAILED_FETCH_ARTIFACT + rustfsPath, cause)` khi IO lỗi |

### Luồng

1. `Files.createDirectories(workDir)`.
2. Tải object về `workDir/submission.zip` (`Constant.Artifact.SUBMISSION_ZIP`) qua
   `fetchObject`, ghi đè nếu đã có.
3. `unzip(zipFile, workDir)`.
4. `restoreWrapperPermissions(workDir)`.
5. `patchWrapperDistributionUrl(workDir)`.
6. Log `Submission artifact ready` và trả `workDir`. Thư mục không được xóa trước khi giải nén; file cũ của cùng submission có thể còn lại nếu lần trước để sót file.

## 3. `fetchObject(String rustfsPath)` — `protected`

`minioClient.getObject(bucket = rustFsProperties.bucketName(), object = rustfsPath)`.
Mọi exception bọc thành `IOException(FAILED_DOWNLOAD_OBJECT + path)`.

`protected` để test có thể override, không gọi MinIO thật.

## 4. `unzip(Path zipFile, Path destDir)` — `static`

1. Mở `ZipInputStream`.
2. Với từng entry: `target = destDir.resolve(entry.getName()).normalize()`.
3. Nếu `!target.startsWith(destDir.normalize())` → `IllegalArgumentException(ZIP_ESCAPE_PREFIX
   + name)`. Đây là chốt chặn **zip-slip** (`../` hoặc đường dẫn tuyệt đối).
4. Entry thư mục → `createDirectories`; entry file → tạo thư mục cha rồi `transferTo`.

## 5. `restoreWrapperPermissions(Path workDir)` — `static`

Zip giải nén làm mất mode bit Unix, nên `mvnw`/`gradlew` (755 trong git) thành không thực
thi, và `docker build` chết ở `RUN ./mvnw` với `Permission denied` (exit 126).

Hàm chỉ chmod `rwxr-xr-x` cho hai file `mvnw`, `gradlew` ở gốc workdir nếu là file thường và
chưa executable. Mọi lỗi chỉ log warn — chmod không được làm hỏng bài chấm; `docker build`
mới là cổng kiểm tra thật.

## 6. `patchWrapperDistributionUrl(Path workDir)` — package-private

Bối cảnh: artifact `maven-wrapper-distribution` chỉ chứa script + wrapper jar, **không có
binary Maven**; project trỏ `distributionUrl` vào đó sẽ fail build một cách hệ thống.

| Bước | Chi tiết |
|---|---|
| 1 | Lấy `executorProperties.maven().pinnedDistributionUrl()`; null/blank → `false` |
| 2 | File `.mvn/wrapper/maven-wrapper.properties` phải tồn tại, nếu không → `false` |
| 3 | Đọc dòng; nếu không dòng `distributionUrl=` nào chứa `maven-wrapper-distribution-` → `false` |
| 4 | Ghi lại: dòng `distributionUrl=` thay bằng URL pinned; dòng `distributionSha256Sum=` bị bỏ (checksum ghim URL cũ) |
| 5 | Log info, trả `true` |

Mọi lỗi đọc/ghi chỉ log debug, trả `false` — best-effort, không làm hỏng bài chấm. Chỉ URL
chứa `maven-wrapper-distribution-` bị sửa; URL Maven đầy đủ, Gradle, project không wrapper
đi qua nguyên trạng.

## 7. Trường hợp biên

| Tình huống | Hành vi |
|---|---|
| Zip chứa `../../etc/passwd` | `IllegalArgumentException` → job `FAILED` |
| Zip rỗng | Workdir rỗng, build sẽ fail ở bước sau |
| Object không tồn tại trên RustFS | `IOException` → `IllegalStateException` |
| `mvnw` đã executable | Bỏ qua, không chmod lại |
| Properties có BOM/CRLF | Đọc theo UTF-8, ghi lại theo UTF-8 — có thể đổi CRLF thành LF |

## 8. Liên kết

- `ExecutorProperties.tempDir()`, `.maven().pinnedDistributionUrl()` — cấu hình trong
  `application.yaml`.
- `GradingOrchestrator` dùng `workDir` làm build context cho compose — xem
  `grading-orchestrator.md`.

---

## Chi tiết từng hàm

### `Path fetchWorkDir(UUID submissionId, String rustfsPath)`

| Khía cạnh | Nội dung |
|---|---|
| Input | id submission, object key trong RustFS |
| Output | `tempDir/<submissionId>` đã chứa source đã giải nén |
| Lỗi | `IllegalStateException(FAILED_FETCH_ARTIFACT + rustfsPath)` khi I/O lỗi |

1. `workDir = Path.of(tempDir, submissionId)`; `createDirectories` (idempotent cho lần chấm
   lại).
2. `fetchObject(rustfsPath)` → copy đè `submission.zip`.
3. `unzip(zipFile, workDir)` — chặn zip-slip.
4. `restoreWrapperPermissions(workDir)` — best-effort, không ném.
5. `patchWrapperDistributionUrl(workDir)` — best-effort, trả boolean nhưng caller bỏ qua.
6. Log `Submission artifact ready` rồi trả `workDir`.

Chỉ bắt `IOException`: lỗi MinIO đã được `fetchObject` bọc thành `IOException`, nên lỗi
tải/giải nén I/O thành `IllegalStateException(FAILED_FETCH_ARTIFACT + key)` với cause.
Riêng zip-slip là `IllegalArgumentException` và **không** bị bắt ở đây — nó nổi lên
nguyên vẹn để orchestrator coi là lỗi đầu vào (zip độc hại), không phải lỗi hạ tầng.

### `protected InputStream fetchObject(String rustfsPath)`

`minioClient.getObject(bucketName, object)`; mọi `Exception` của MinIO →
`IOException(FAILED_DOWNLOAD_OBJECT + rustfsPath, cause)`. `protected` để test có thể
override, không gọi MinIO thật.

### `static void unzip(Path zipFile, Path destDir)`

| Khía cạnh | Nội dung |
|---|---|
| Input | file zip, thư mục đích |
| Lỗi | `IllegalArgumentException(ZIP_ESCAPE_PREFIX + entryName)` khi entry thoát thư mục |

1. `ZipInputStream` trên `Files.newInputStream`.
2. Mỗi entry: `target = destDir.resolve(name).normalize()`; `!target.startsWith(destDir.normalize())`
   → ném (chặn `../` và đường dẫn tuyệt đối).
3. Entry thư mục → `createDirectories`; entry file → tạo thư mục cha rồi `transferTo`.
4. `closeEntry` từng entry; đóng stream bằng try-with-resources.

Không giới hạn số entry, kích thước nén hay tổng kích thước giải nén ở đây. Giải nén chạy
trong tiến trình executor-service, không được giới hạn bởi `maxMemoryMb` của app container;
zip bomb có thể làm đầy ephemeral storage của pod executor.

### `static void restoreWrapperPermissions(Path workDir)`

Với `mvnw`, `gradlew` ở gốc workdir: nếu là file thường và chưa executable →
`rwxr-xr-x`. Mọi lỗi (filesystem không POSIX, thiếu quyền) chỉ log warn — không được làm
hỏng việc chấm; `docker build` mới là cổng kiểm tra thật (lỗi 126 "Permission denied").

### `boolean patchWrapperDistributionUrl(Path workDir)`

| Khía cạnh | Nội dung |
|---|---|
| Input | workdir có `.mvn/wrapper/maven-wrapper.properties` |
| Output | `true` nếu file được ghi lại |

1. `pinned = executorProperties.maven().pinnedDistributionUrl()`; null/rỗng → `false`.
2. Không có file properties → `false`.
3. Đọc toàn bộ dòng; nếu **không** dòng nào khớp `isWrapperOnlyDistributionUrl` → `false`
   (URL Maven đầy đủ, Gradle, project không wrapper đều đi qua nguyên trạng).
4. Ghi lại: dòng `distributionUrl=` (không phải comment) → thay bằng `pinned`; dòng
   `distributionSha256Sum=` → **bỏ** (checksum gắn với URL cũ, giữ lại sẽ làm hỏng build);
   còn lại giữ nguyên.
5. Lỗi bất kỳ → log debug, `false` — best-effort.

### `private static boolean isWrapperOnlyDistributionUrl(String line)`

`true` khi dòng (không phải comment) bắt đầu bằng `distributionUrl=` **và** chứa
`maven-wrapper-distribution-`. Chỉ artifact đó mới thiếu binary Maven; lọc chặt để không
ghi đè URL hợp lệ.

## Walkthrough từng câu lệnh theo source

### `fetchWorkDir(submissionId, rustfsPath)` và `fetchObject(rustfsPath)`

| Câu lệnh/nhánh | Tác dụng |
|---|---|
| `Path.of(tempDir, submissionId.toString())` | Dùng một thư mục cố định theo submission UUID; lần chấm lại dùng lại cùng path. |
| `Files.createDirectories(workDir)` | Tạo nếu chưa có; không dọn file cũ trước khi giải nén. |
| `workDir.resolve(SUBMISSION_ZIP)` | Chọn đường dẫn lưu archive là `submission.zip`. |
| `fetchObject(rustfsPath)` | Gọi MinIO bucket từ `RustFsProperties` và object key từ payload. |
| `minioClient.getObject(GetObjectArgs...)` | Trả stream; exception phát sinh lúc lấy stream được catch thành IOException có prefix download. Lỗi đọc stream sau đó được xử lý bởi `Files.copy`. |
| `Files.copy(..., REPLACE_EXISTING)` | Ghi đè archive đã có; đọc toàn bộ body stream vào file. |
| `unzip(zipFile, workDir)` | Giải nén vào thư mục dùng chung; zip-slip `IllegalArgumentException` không bị catch bởi fetchWorkDir vì catch chỉ là IOException. |
| `restoreWrapperPermissions` / `patchWrapperDistributionUrl` | Hai best-effort helper; fetchWorkDir không dùng giá trị boolean của patch. |
| Log rồi return | Chỉ đạt tới đây nếu tải, giải nén và các helper không ném IOException/RuntimeException không bắt được. |
| `catch (IOException e)` | Bọc I/O thành `IllegalStateException(FAILED_FETCH_ARTIFACT + rustfsPath, e)`; không cleanup partial files. |
| `fetchObject`: catch `Exception` | Bọc lỗi MinIO thành `IOException(FAILED_DOWNLOAD_OBJECT + rustfsPath, e)`; phương thức không đóng stream đã trả về — caller dùng try-with-resources. |

### `unzip(zipFile, destDir)`

| Câu lệnh/nhánh | Tác dụng |
|---|---|
| Tạo `Files.newInputStream` rồi `ZipInputStream` | Mở archive; try-with-resources đóng cả hai stream khi thoát. |
| `while ((entry = zis.getNextEntry()) != null)` | Duyệt entry tuần tự, không giới hạn số lượng/kích thước tại đây. |
| `destDir.resolve(entry.getName()).normalize()` | Tạo target và loại thành phần `.`/`..` theo chuẩn hóa lexical. |
| `!target.startsWith(destDir.normalize())` | Từ chối entry thoát khỏi root bằng `IllegalArgumentException(ZIP_ESCAPE_PREFIX + name)`; check là path lexical, không phải realpath. |
| Nếu `entry.isDirectory()` | Tạo thư mục target, không tạo file. |
| Nhánh file: `createDirectories(target.getParent())` | Tạo parent directory trước khi ghi. |
| `Files.newOutputStream(target)` | Mở output mặc định tạo mới hoặc truncate file tồn tại; archive entry trùng có thể ghi đè. |
| `zis.transferTo(out)` | Copy toàn bộ decompressed bytes tới disk; không có byte/ratio quota trong helper. |
| `zis.closeEntry()` | Đóng entry hiện tại trước khi đọc entry tiếp theo. |

### `restoreWrapperPermissions(workDir)`

Lặp hai tên trong `EXECUTABLE_WRAPPERS` (`mvnw`, `gradlew`) ở root. Mỗi file chỉ được
chmod khi `Files.isRegularFile` true và `Files.isExecutable` false; permission là
`rwxr-xr-x`. Mọi `Exception` trong từng file được log warn rồi vòng lặp tiếp tục, nên một
wrapper lỗi không ngăn thử wrapper còn lại.

### `patchWrapperDistributionUrl(workDir)`

| Câu lệnh/nhánh | Tác dụng |
|---|---|
| Lấy `executorProperties.maven()` | Nếu Maven config null thì `pinned=null`; nếu không lấy URL pinned. |
| `pinned == null || pinned.isBlank()` | Trả false trước khi truy cập properties file. |
| Resolve `.mvn/wrapper/maven-wrapper.properties` | Nếu không phải file thường trả false. |
| `Files.readAllLines(..., UTF_8)` | Đọc toàn bộ file thành list dòng. |
| `anyMatch(isWrapperOnlyDistributionUrl)` | Nếu không có URL wrapper-only phù hợp thì return false, không ghi file. |
| Vòng qua từng line, tạo `trimmed` | Comment bắt đầu bằng `#` sau trim không bị sửa. |
| Active line bắt đầu `distributionUrl=` | Thay mọi dòng URL active bằng `distributionUrl=` + pinned, kể cả nếu chỉ một dòng khớp predicate. |
| Active `distributionSha256Sum=` | Bỏ dòng checksum vì gắn với distribution URL cũ; ghi info. |
| Nhánh còn lại | Giữ nguyên dòng đầu vào. |
| `Files.write(props, kept, UTF_8)` | Ghi lại nội dung; việc đổi newline theo môi trường có thể xảy ra. |
| Return true / catch `Exception` | Thành công ghi file trả true; bất cứ lỗi đọc/sửa/ghi nào log debug và trả false (best-effort). |

### `isWrapperOnlyDistributionUrl(line)`

Trim hai đầu, loại dòng comment, yêu cầu key bắt đầu chính xác `distributionUrl=` và substring
`maven-wrapper-distribution-` xuất hiện ở bất kỳ vị trí nào trong dòng. Không parse URL hay
xác minh host/checksum.
