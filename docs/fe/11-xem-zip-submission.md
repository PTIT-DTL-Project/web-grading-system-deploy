# 11 — Xem nội dung ZIP bài nộp (`SubmissionZipViewer`)

> Đọc kèm: [04-tang-api.md](04-tang-api.md) §10.8 (endpoint submissions),
> [07-feature-bai-tap.md](07-feature-bai-tap.md) §6 (nút mở từ danh sách bài nộp).

Một component duy nhất, 392 dòng, dùng cho **cả** giảng viên và sinh viên:

| Route | Role |
|-------|------|
| `/classes/:classId/assignments/:assignmentId/submissions/:submissionId/viewer` | `LECTURER` |
| `/student/submissions/:submissionId/viewer` | `STUDENT` |

Ba tham số path của route giảng viên chỉ để giữ ngữ cảnh điều hướng — component **không** đọc
`classId`/`assignmentId`, chỉ dùng `submissionId` từ `useParams`.

---

## 1. Kiến trúc

```
GET /submissions/{id}/tree   ──► cây thư mục (1 request, cả zip)
        │
        ├── Tree bên trái (desktop) / Drawer (mobile)  ── chọn file
        │
        └── GET /submissions/{id}/file?path=…  ──► Monaco editor (read-only)

GET /submissions/{id}/download ──► presigned URL ──► window.location.assign (tải cả zip)
```

Không tải cả ZIP về trình duyệt để đọc: backend đã parse và trả cây + nội dung từng entry.

---

## 2. State

| State | Kiểu | Ý nghĩa |
|-------|------|---------|
| `tree` | `SubmissionZipTreeResponse \| null` | cây gốc |
| `treeOpen` | boolean | Drawer cây trên mobile |
| `treeError` | `string \| null` | lỗi tải cây |
| `loading` | boolean | đang tải cây (toàn trang) |
| `fileContent` | `SubmissionZipFileResponse \| null` | file đang xem |
| `fileLoading` | boolean | đang tải file |
| `fileError` | `string \| null` | lỗi tải file |
| `selectedKey` | string | path đang chọn (để `Tree.selectedKeys`) |
| `expandedKeys` | `React.Key[]` | node đang mở |
| `editorRef` | `useRef<editor.IStandaloneCodeEditor>` | giữ instance Monaco (hiện không dùng ngoài `onMount`) |

`screens = Grid.useBreakpoint()` quyết định layout: `screens.md` (≥ 768px) → sidebar; nhỏ hơn → Drawer.

---

## 3. Hàm thuần (module scope)

### 3.1 `displayName(node)`

```ts
if (node.name) return node.name
const path = node.path.replace(/\/+$/, '')
return path.slice(path.lastIndexOf('/') + 1) || path
```

Backend cũ trả `name` rỗng cho entry thư mục (`"src/"`); fallback lấy segment cuối để cây vẫn có nhãn.

### 3.2 `toTreeData(node, expanded)`

Map `ZipTreeNode` → `DataNode` của antd: `key = node.path` (**path là khoá duy nhất**), `title`,
icon (`FileOutlined` / `FolderOpenOutlined` nếu đang mở / `FolderOutlined`), đệ quy `children`.

### 3.3 `viewerRootNodes(root)` — bỏ một lớp thư mục bao

```ts
const children = root.children ?? []
if (children.length === 1 && children[0].type === 'folder') return children[0].children ?? []
return children
```

ZIP thường có đúng một thư mục gốc (`book-app-login-v1/`). Không bỏ lớp này thì mọi file nằm sâu 2 lần
click và người dùng tưởng ZIP trống. Chỉ bỏ **một** lớp, và chỉ khi đó là thư mục duy nhất.

### 3.4 `findNode(nodes, path)`

DFS theo `path`. Dùng trong `handleSelect` để chắc chắn path là **file** (antd `Tree` có thể chọn node
thư mục).

### 3.5 `mimeToLanguage(mime)`

Map 24 mime → language id của Monaco. Không khớp → `'plaintext'` (không phải `undefined`, để Monaco
không tự đoán sai).

| Mime | Language |
|------|----------|
| `text/x-java` | `java` |
| `text/x-python` | `python` |
| `text/javascript` / `text/typescript` | `javascript` / `typescript` |
| `application/json` / `application/xml` | `json` / `xml` |
| `text/markdown`, `text/html`, `text/css`, `text/yaml`, `text/toml`, `text/ini` | trùng tên |
| `text/x-sql`, `text/x-shellscript`, `text/x-batch`, `text/x-dockerfile` | `sql`, `shell`, `batch`, `dockerfile` |
| `text/x-c`, `text/x-cpp`, `text/x-c++` | `c`, `cpp`, `cpp` |
| `text/x-kotlin`, `text/x-go`, `text/x-rust` | `kotlin`, `go`, `rust` |

---

## 4. `loadTree()`

```ts
const loadTree = useCallback(async () => {
  if (!submissionId) return
  setLoading(true); setTreeError(null)
  try {
    const data = await getSubmissionTree(submissionId)
    setTree(data)
    setExpandedKeys(viewerRootNodes(data.root).filter(n => n.type === 'folder').map(n => n.path))
  } catch (err) { setTreeError(...); console.error(...) }
  finally { setLoading(false) }
}, [submissionId, t])

useEffect(() => { loadTree() }, [loadTree])
```

| Chi tiết | Lý do |
|----------|-------|
| Mặc định mở hết thư mục cấp 1 | người dùng thấy ngay cấu trúc project thay vì cây đóng |
| Không dùng `AbortController` | `loadTree` chạy 1 lần/route; đổi `submissionId` sẽ unmount/mount lại component |
| Phụ thuộc `t` | đổi ngôn ngữ sẽ tạo callback mới → tải lại cây (chấp nhận được, 1 request) |
| Lỗi | `treeError` lấy `err.message`; nếu không phải `Error` thì dùng chuỗi i18n mặc định |

---

## 5. `handleSelect(path)` — tải nội dung file

```ts
const node = findNode(tree?.root.children, path)
if (!node || node.type !== 'file') return
setSelectedKey(path); setFileContent(null); setFileError(null); setFileLoading(true)
getSubmissionFile(submissionId, path)
  .then(setFileContent)
  .catch(err => setFileError(err.message ?? t('submission.loadError')))
  .finally(() => setFileLoading(false))
```

| Chi tiết | Lý do |
|----------|-------|
| `setFileContent(null)` trước khi gọi | tránh hiện nội dung file cũ dưới tiêu đề file mới |
| Không cache | mỗi lần chọn là một request; file lớn không bị giữ trong RAM |

⚠️ **Không có chống race**: bấm nhanh file A rồi B, nếu response A về sau B thì editor hiện A trong khi
tiêu đề/path là B (`fileContent` và `selectedKey` lệch nhau). Xảy ra thật khi file lớn (A) và file nhỏ
(B). Cách sửa: giữ `requestIdRef` hoặc `AbortController` và bỏ qua response của request cũ. Hiện chưa có —
hành vi cần biết khi debug “xem sai file”.

---

## 6. Tải xuống

### 6.1 `handleDownloadZip()`

```ts
const data = await getSubmissionDownloadUrl(submissionId)
window.location.assign(data.downloadUrl)
```

`downloadUrl` là presigned URL của storage (hết hạn sau `expiresInMinutes`), **không** phải endpoint của
gateway — nên trình duyệt tải trực tiếp, không cần header auth (và không được gắn header auth: chữ ký S3
sẽ hỏng).

Lỗi bị nuốt bằng `console.error` — không có `message.error`, người dùng chỉ thấy “không có gì xảy ra”.
Đây là điểm có thể cải thiện (một dòng `message.error`).

### 6.2 `handleDownloadFile()`

```ts
const blob = new Blob([fileContent.content], { type: fileContent.mime || 'text/plain' })
const url = URL.createObjectURL(blob)
// <a download=basename> click → remove → revokeObjectURL
```

Chỉ dùng nội dung **đã tải về** (không gọi thêm API). Nút bị `disabled` khi `isBinary` hoặc `content`
rỗng — tải file nhị phân qua đường text sẽ hỏng dữ liệu.

---

## 7. Render

### 7.1 Trạng thái toàn trang

| Điều kiện | UI |
|-----------|-----|
| `loading` | `Spin` giữa khung 48px padding |
| `!tree \|\| !tree.root` | `Alert error` (message i18n, description `treeError`) + nút “Quay lại” (`window.history.back()`) |

### 7.2 Layout

```
<div flex, minHeight 420, border, radius 8>
  <aside 280px  display: screens.md ? block : none>  Tree
  <section flex:1 minWidth:0>
      header: [nút menu nếu mobile] tiêu đề + path file | nút tải zip, tải file, quay lại
      body:   error | loading | fileContent | “chọn file để xem”
  <Drawer placement=left width=min(320px,85vw)>  Tree (mobile)
</div>
```

| Chi tiết | Lý do |
|----------|-------|
| `minWidth: 0` ở `section` | flex item mặc định `min-width:auto` → Monaco đẩy cả trang rộng ra |
| `width: 280, flex: '0 0 280px'` | sidebar không co khi cửa sổ hẹp |
| Drawer thay sidebar dưới `md` | 280px + editor không đủ chỗ trên điện thoại |
| Chọn file trong Drawer → `setTreeOpen(false)` | mobile: đóng drawer để thấy nội dung ngay |

### 7.3 Monaco

```tsx
<Editor height="100%" language={mimeToLanguage(fileContent.mime)} value={fileContent.content || ''}
        theme="vs-light" options={{ readOnly: true, minimap: { enabled: true }, wordWrap: 'on',
        fontSize: 14, lineNumbers: 'on', scrollBeyondLastLine: false, automaticLayout: true }} />
```

`automaticLayout: true` bắt buộc vì editor nằm trong flex co giãn; thiếu nó Monaco giữ width cũ khi
resize/collapse sidebar.

### 7.4 File lớn / nhị phân

| Cờ từ backend | UI |
|---------------|-----|
| `truncated` | `Alert warning` “File quá lớn, chỉ hiện `<size>KB` đầu” (`size = MAX_PREVIEW_BYTES / 1024 = 2048`) |
| `isBinary` | `Alert info` “File nhị phân, không thể xem trước” + `description = message`; nút tải file disabled |
| bình thường | dòng meta: `mime \| <size> bytes` rồi editor |

`MAX_PREVIEW_BYTES = 2 * 1024 * 1024` phải khớp giới hạn của submission-service; nếu backend đổi, dòng
“2 MB” trong thông báo sẽ sai.

---

## 8. API và type

| Hàm | Endpoint | Response |
|-----|----------|----------|
| `getSubmissionTree(id)` | `GET /api/v1/submissions/{id}/tree` | `{ submissionId, root: ZipTreeNode }` |
| `getSubmissionFile(id, path)` | `GET /api/v1/submissions/{id}/file?path=…` | `{ submissionId, path, size, mime, isBinary, content, truncated, message }` |
| `getSubmissionDownloadUrl(id)` | `GET /api/v1/submissions/{id}/download` | `{ submissionId, downloadUrl, expiresInMinutes }` |

`ZipTreeNode`: `{ name, type: 'folder' \| 'file', path, size?, mime?, children? }`.

Phân quyền do backend quyết định: giảng viên chỉ xem bài nộp thuộc bài tập của mình, sinh viên chỉ xem
bài của chính mình. Component không kiểm tra — sai quyền sẽ nhận 403 và hiện `Alert`.

---

## 9. Cạm bẫy

| Cạm bẫy | Chi tiết |
|---------|----------|
| `key` của Tree phải là `path` | `selectedKey` và `handleSelect` đều dựa trên path; đổi sang id sẽ vỡ |
| Chọn node thư mục | `findNode` + `type !== 'file'` chặn, nếu không sẽ gọi API với path thư mục |
| Race khi bấm nhanh 2 file | có thể hiện nội dung file trước (xem §5) |
| `disabled` nút tải file | dựa trên `isBinary \|\| !content`; đừng bỏ điều kiện binary |
| `window.location.assign` | rời SPA; không dùng `navigate` cho URL ngoài |
| Sidebar 280px không `flex-shrink` | nếu thiếu, sidebar bị ép còn vài px trên màn hình hẹp |
| `MAX_PREVIEW_BYTES` lệch backend | thông báo “2 MB” sai |
| Export | file có cả `export function SubmissionZipViewer` và `export default SubmissionZipViewer` |
