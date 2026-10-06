# WebDAV 协议集成

> 本文档记录 LedgerArk 附件存储系统对接 WebDAV 协议的全部设计与实现，
> 供后续维护参考。与 Cloudreve 同属 ``StorageProvider`` 抽象的第二期实现。
>
> RFC 4918：https://datatracker.ietf.org/doc/html/rfc4918

## 1. 概述

### 1.1 为什么加 WebDAV

Cloudreve 对接完成后，附件存储已是 vendor-agnostic 架构（红线 3）。
WebDAV 是基于 HTTP 的**标准协议**，Nextcloud / ownCloud / 坚果云 / 群猴云 /
任何支持 WebDAV 的网盘均可对接，覆盖面比 Cloudreve 更广。加 WebDAV 让用户
不绑死任一网盘产品，符合「表结构与具体存储商解耦」的设计目标。

### 1.2 WebDAV 协议要点

WebDAV 在 HTTP 基础上扩展了一组方法操作文件 / 目录：

| 方法 | 用途 | LedgerArk 使用 |
|------|------|----------------|
| `PUT {url}/{path}` | 上传 / 覆盖文件（body = 裸二进制） | ✅ `store()` / `upload_file()` |
| `GET {url}/{path}` | 下载文件 | ✅ `stream()` / `stream_by_uri()` |
| `DELETE {url}/{path}` | 删除文件 | ✅ `delete_files()` |
| `MKCOL {url}/{path}/` | 创建目录 | ✅ `create_directory()` |
| `PROPFIND {url}` | 列目录 / 探测（Depth: 0/1） | ✅ `list_files()` / `test_connection()` |
| `MOVE {url}` | 重命名（Destination 头） | ✅ `rename_file()` |

认证用 **HTTP Basic Auth**（`username` + `password`），由设置页配置，
存 `config.yaml` 的 `storage.webdav` 子段。

### 1.3 与 Cloudreve 的关键差异

| 维度 | Cloudreve | WebDAV |
|------|-----------|--------|
| 认证 | Bearer Token（邮箱+密码登录换 token） | HTTP Basic Auth（用户名+密码） |
| 上传 | 单请求 PUT / 会话式分片（>32MiB） | 单请求 PUT（无分片） |
| 预览链接 | 临时签名链接，可 302 给浏览器 | **需凭据才能访问，不能 302** |
| 预览方式 | `GET /{id}/view` 302 重定向 | `GET /{id}/view` **后端流式代理** |
| file_key | Cloudreve URI `cloudreve://my/...` | 相对路径 `附件/att_xxx.pdf` |

**预览方式的差异是核心架构决策**：WebDAV 文件 URL 需凭据，直接 302 给浏览器
会弹认证框或 401。故 `WebDAVProvider.get_preview_url()` 返回 `None`，路由层
检测到 `None` 后改走 `stream()` 流式代理 —— 后端用凭据拉取文件流再返回给浏览器，
不暴露凭据，与方案 A 统一中转一致。

## 2. 配置

### 2.1 config.yaml 的 webdav 子段

```yaml
storage:
  engine: webdav          # 切到 webdav
  webdav:
    base_url: https://dav.example.com/remote.php/dav/files/user
    username: myuser
    password: mypassword
    base_path: 附件/账本   # 默认存储路径，空串 = 根目录
```

- `base_url`：WebDAV 端点，填到**用户根目录**。Nextcloud 形如
  `https://host/remote.php/dav/files/用户名`，坚果云形如
  `https://dav.jianguoyun.com/dav/`。
- `base_path`：上传附件时默认进入的子目录（相对路径）。空串 = 根目录。
  ⚠️ 上传附件（`store()`）**不会**自动创建该目录 —— 若目录不存在，PUT 会失败。
  可在「云盘管理」页用「新建文件夹」手动创建（走 MKCOL，见 §5），或预先在服务器上建好。
- `username` / `password`：Basic Auth 凭据。密码是敏感值，设置页脱敏回显。

### 2.2 与 Cloudreve 配置并存

`storage.cloudreve` 和 `storage.webdav` 两子段同时存在于 config.yaml，
切换 `engine` 决定新上传走哪个。已落库的附件按 `Attachment.provider` 字段
回溯到当时的 Provider，切了引擎后老附件仍能正确预览（红线 3）。

## 3. 实现

### 3.1 WebDAVProvider（`backend/app/services/storage_providers.py`）

```
class WebDAVProvider(StorageProvider):
    name = "webdav"

    def store(content, filename, content_type) -> str
        # PUT {base_url}/{base_path}/{att_id}_{safe_name}，返回相对路径

    def get_preview_url(file_key) -> None
        # 返回 None → 路由层走 stream() 流式代理

    def stream(file_key) -> Iterator[bytes]
        # GET {base_url}/{file_key} stream=True，返回 iter_content(8192)

    def test_connection() -> dict
        # PROPFIND base_url (Depth: 0)，207/200 = 正常，401 = 凭据错
```

> 以上是**附件存储后端**所需的 4 个方法。云盘管理页额外用到 `list_files` /
> `upload_file` / `delete_files` / `rename_file` / `create_directory` /
> `stream_by_uri`，见 §5。

### 3.2 file_key 设计

`file_key` 存**相对路径**（如 `附件/账本/att_xxx_发票.pdf`），不含 base_url。

- base_url 改了（换 WebDAV 服务器）→ 老附件通过新 base_url + 旧 file_key 仍可访问
- base_path 改了 → 不影响老附件（file_key 是上传时的绝对相对路径）
- 与 Cloudreve 的 `cloudreve://my/...` URI 风格对应，WebDAV 用相对路径

### 3.3 流式代理（`backend/app/routers/attachments.py`）

`GET /api/attachments/{id}/view` 端点改造为两条路径：

```python
url = attachments_service.get_preview_url(repos, attachment_id)
if url is not None:
    return RedirectResponse(url=url, status_code=302)      # local / cloudreve
iterator, content_type = attachments_service.stream_attachment(repos, attachment_id)
return StreamingResponse(iterator, media_type=content_type)  # webdav
```

`StorageProvider` 基类新增 `stream()` 方法（默认 `raise NotImplementedError`），
`get_preview_url()` 返回类型改为 `str | None`。LocalProvider / CloudreveProvider
走 302，不实现 `stream()`；WebDAVProvider 走流式代理，`get_preview_url()` 返回 `None`。

### 3.4 配置回写（`backend/app/core/config.py`）

`_rewrite_storage` 抽出 `_rewrite_subsection` 辅助函数，cloudreve / webdav
两子段共用同一套定位 + 改写逻辑。`write_storage` 加 4 个 webdav 参数：
`webdav_base_url` / `webdav_username` / `webdav_password` / `webdav_base_path`，
与 cloudreve 参数同一 `None` = 不改 / 空串 = 清空 语义。

## 4. 前端

### 4.1 设置页（`frontend/js/views/settings/storage.js`）

云存储卡片改造：

- **引擎选择**：从 toggle 按钮改为 `<select>` 下拉（local / cloudreve / webdav）
- **配置表单**：Cloudreve 和 WebDAV 两组配置用 `<details>` 折叠，当前引擎的默认展开
- **按钮**：测试连接 / 保存配置（去掉切换按钮，改用 select + 保存）

### 4.2 actions.js

- `storage-test`：按 select 的引擎测对应表单（cloudreve 走 baseUrl/email/password，
  webdav 走 webdavBaseUrl/webdavUsername/webdavPassword）
- `storage-save`：同时保存引擎 + 两组配置（cloudreve + webdav），密码脱敏回显
- `storage-toggle`：已删除（改用 select）

## 5. 云盘管理页（PROPFIND / MOVE / MKCOL / DELETE）

WebDAV 与 Cloudreve 一样支持云盘管理页（列目录 / 上传 / 查看 / 重命名 / 删除 / 建文件夹），
前端 `clouddrive.js` 按 `engine` 分派，后端路由层用 `get_storage_provider()` 实例化后透传 URI。

### 5.1 URI 伪协议

WebDAV 用 `webdav://` 伪协议标识目录 / 文件（与 Cloudreve 的 `cloudreve://my/` 对应）：

| URI | 含义 |
|-----|------|
| `webdav://` | 根目录（base_url 本身） |
| `webdav://附件/` | 附件目录 |
| `webdav://附件/发票.pdf` | 文件 |

后端 `_uri_to_rel_path` / `_rel_path_to_uri` 在伪协议与相对路径间转换，
`_join_url` 再拼成完整 WebDAV URL。

### 5.2 PROPFIND 列目录

`PROPFIND {url} Depth:1` 请求返回 `207 Multi-Status` XML：

```xml
<D:multistatus xmlns:D="DAV:">
  <D:response>
    <D:href>/dav/附件/发票.pdf</D:href>
    <D:propstat>
      <D:prop>
        <D:resourcetype/>                    <!-- 空表示文件 -->
        <D:getcontentlength>12345</D:getcontentlength>
        <D:getlastmodified>Tue, 07 Oct 2025 12:00:00 GMT</D:getlastmodified>
      </D:prop>
    </D:propstat>
  </D:response>
  ...
</D:multistatus>
```

`_parse_propfind` 用 `xml.etree.ElementTree` 解析，跳过与请求目录自身相同的条目
（PROPFIND Depth:1 会把目录自己也列出来），返回与 Cloudreve 同构的
`{"objects": [{"name", "uri", "is_dir", "size", "updated_at"}, ...]}`。

### 5.3 MOVE 重命名的中文路径编码

`Destination` 头指向新路径的完整 URL。HTTP 头用 latin-1 编码，中文路径
（如 `阿里云盘Open`）无法编码，会抛 `'latin-1' codec can't encode`。

`_encode_url_path` 对 URL 的 path 部分做 percent-encoding（`quote(path, safe='/')`），
只编码非 ASCII 字符，保留 `/` 分隔符。requests 对请求行 URL 会自动编码，
但 headers 不会，故 Destination 头需手动调此方法。

### 5.4 文件查看（流式代理）

WebDAV 文件 URL 需凭据，不能像 Cloudreve 那样 `window.open` 临时签名链接。
查看流程：

1. 前端调 `driveDownloadUrl([uri])`，后端返回 `[{"url": null, "stream": true, "uri": ...}]`
2. 前端检测到 `stream: true`，改调 `driveStreamView(uri)`
3. `driveStreamView` 用 `fetch` 拿 blob + `URL.createObjectURL` + `window.open`
4. 后端 `GET /api/attachments/drive/stream?uri=...` 调 `stream_by_uri()` 流式返回

### 5.5 前端改动

- `isCloudreveEnabled()` → `isCloudStorageEnabled()`：cloudreve 或 webdav 都返回 true
- `driveBase()`：按引擎返回根 URI 前缀（`cloudreve://my/` / `webdav://`）
- `uriToPath` / `pathToUri` / `breadcrumbHTML`：用 `driveBase()` 替代硬编码前缀
- `renderClouddrive`：移除 webdav 的「不支持」提示，正常渲染云盘管理 UI
- `loadClouddrive`：初始 uri 按引擎取配置的 base_path
- `drive-view` 动作：检测 `stream: true` 走 `driveStreamView`，否则 `window.open`

### 5.6 后端路由分派

云盘管理端点（`/drive/files`、`/drive/upload`、`/drive/rename`、`/drive/mkdir`、
`/drive/download-url`、`/drive/stream`）统一用 `get_storage_provider()` 实例化，
按当前 `storage.engine` 分派到 CloudreveProvider 或 WebDAVProvider。
两者实现同一套 `list_files` / `upload_file` / `delete_files` / `rename_file` /
`create_directory` 接口，路由层透传 URI 即可。

`_default_drive_uri()` 辅助函数按引擎返回默认目录 URI（省略 uri 参数时的 fallback）。

## 6. 已知限制

1. **无分片上传**：WebDAV PUT 是单请求，大文件受服务器 `client_max_body_size` 限制。
   个人记账附件场景文件小，可接受。若需支持大文件，后续可加分片（WebDAV 无标准分片协议，
   需走 LOCK + PUT 多版本或依赖服务器扩展）。
2. **流式代理占后端带宽**：预览/下载走后端中转，与方案 A 一致。个人记账场景可接受。
3. **文件查看用 blob**：`driveStreamView` 把整个文件读进内存转 blob URL，大文件有内存压力。
   云盘管理页查看的文件一般较小（PDF / 图片），可接受。大文件可右键另存。
4. **密码明文存 config.yaml**：与 Cloudreve 同。密码加密存储是独立需求（见
   `project-config-yaml-password-encryption.md`），不在本次范围。

## 7. 关联文档

- [`docs/核心/记一笔附件功能设计.md`](../核心/记一笔附件功能设计.md) — 附件机制整体设计（方案 A 统一后端中转）
- [`docs/核心/Cloudreve网盘API集成.md`](../核心/Cloudreve网盘API集成.md) — Cloudreve v4 API 集成（第一期）
- [`docs/集成/Cloudreve_v4_API_聚合文档.md`](Cloudreve_v4_API_聚合文档.md) — Cloudreve v4 API 参考