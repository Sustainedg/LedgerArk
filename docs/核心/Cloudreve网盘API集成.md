# Cloudreve v4 网盘 API 集成

> 🚨 **历史存档 —— 本项目的 Cloudreve 适配器已于 2026-10-08 整体删除。**
> 存储引擎现在只剩 `local` 与 `webdav`（见
> [`WebDAV协议集成与附件内容去重.md`](WebDAV协议集成与附件内容去重.md)）。
> 留这份文档是为了**将来若重新接入时有据可依**；**代码里已无对应实现**，
> 照着它改代码前先看 `backend/app/services/storage_providers.py` 里还剩什么。
> 下文一律按「**当时的方案**」理解：其中的 `CloudreveProvider`、分片上传、
> 上传会话锁、S3 收尾三件套**均已随代码删掉**，端点路径与字段名也可能与现状不同。

> 本文档记录 LedgerArk 附件存储系统对接 Cloudreve v4 的全部 API 用法，
> 供后续实现上传/下载/预览功能时参考。
>
> API 官方文档：https://cloudrevev4.apifox.cn/
> 源码仓库：https://github.com/cloudreve/Cloudreve （master 分支即 v4）

## 1. 概述

### 1.1 API 前缀

所有 v4 API 均以 `/api/v4` 为前缀：

```
{base_url}/api/v4/{endpoint}
```

`base_url` 是 Cloudreve 站点地址（如 `https://cloud.example.com`），不含 `/api/v4` 后缀。

### 1.2 认证模型

Cloudreve v4 采用 **Bearer Token** 认证（非 API Key）：

1. 用邮箱 + 密码登录，获取 `access_token` + `refresh_token`
2. 后续请求携带 `Authorization: Bearer {access_token}`
3. token 过期后用 `refresh_token` 刷新

### 1.3 响应格式

所有 API 响应均为 HTTP 200 + JSON，业务错误通过 `code` 字段区分：

```json
{
  "code": 0,           // 0 = 成功，非 0 = 业务错误
  "msg": "...",        // 错误消息（code != 0 时有值）
  "data": { ... },     // 业务数据（code == 0 时有值）
  "error": "..."       // 底层错误详情（仅 debug 模式）
}
```

判定逻辑：`code == 0` 为成功，否则取 `msg` 作为错误消息。

### 1.4 常用错误码

| 错误码 | 含义 |
|--------|------|
| 0 | 成功 |
| 40001 | 参数错误 |
| 40017 | 用户被封禁 |
| 40018 | 用户未激活 |
| 40020 | 凭证无效 |
| 40021 | 用户不存在 |
| 40022 | 二步验证码错误 |
| 40026 | 验证码错误 |
| 40027 | 验证码需刷新 |
| 40004 | 对象已存在（上传会话未带 `entity_type=version`） |
| 40044 | 文件不存在 |
| 40073 | 锁冲突（文件被未完成的上传会话占用） |
| 40080 | 密码或邮箱不正确 |
| 401 | 未登录 |
| 403 | 未授权 |

---

## 2. 站点端点（无需认证）

### 2.1 Ping — 测试站点可达性

```
GET /api/v4/site/ping
```

**用途**：验证 `base_url` 是否指向一个运行中的 Cloudreve v4 实例。

**响应**：
```json
{
  "code": 0,
  "data": "4.x.x"    // Cloudreve 版本号
}
```

### 2.2 获取验证码

```
GET /api/v4/site/captcha
```

**用途**：当站点启用了登录验证码时，先获取验证码图片和 `ticket`。

**响应**：
```json
{
  "code": 0,
  "data": {
    "ticket": "...",       // 验证码 ticket，登录时带回
    "content": "base64...", // 验证码图片（base64 编码）
    "type": "normal"        // 验证码类型
  }
}
```

### 2.3 获取站点配置

```
GET /api/v4/site/config/{section}
```

**用途**：读取站点全局设置（如是否启用注册、验证码等）。

---

## 3. 认证端点

### 3.1 登录 — 获取 Token

```
POST /api/v4/session/token
Content-Type: application/json
```

**请求体**：
```json
{
  "email": "user@example.com",
  "password": "明文密码",
  "captcha": "",      // 验证码输入值（未启用验证码时传空串）
  "ticket": ""        // 验证码 ticket（未启用验证码时传空串）
}
```

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `email` | string | 是 | 登录邮箱，需符合 email 格式 |
| `password` | string | 是 | 明文密码，长度 4~128 |
| `captcha` | string | 否 | 验证码输入值，未启用验证码时传空串 |
| `ticket` | string | 否 | 验证码 ticket，未启用验证码时传空串 |

**成功响应**：
```json
{
  "code": 0,
  "data": {
    "user": {
      "id": "...",
      "email": "user@example.com",
      "nick": "用户昵称",
      "status": "active",
      "group": { ... }
    },
    "token": {
      "access_token": "eyJhbGci...",
      "refresh_token": "eyJhbGci...",
      "expires_in": 3600
    }
  }
}
```

**失败响应**（密码错误）：
```json
{
  "code": 40080,
  "msg": "Incorrect password or email address"
}
```

**失败响应**（需要验证码）：
```json
{
  "code": 40026,
  "msg": "CAPTCHA not match."
}
```

**二步验证（2FA）**：如果用户启用了 2FA，返回：
```json
{
  "code": 203,
  "data": "2fa-session-id-uuid"
}
```
此时需调用 `POST /api/v4/session/token/2fa` 完成 2FA 验证。

### 3.2 二步验证

```
POST /api/v4/session/token/2fa
Content-Type: application/json
```

**请求体**：
```json
{
  "otp": "123456",           // 6 位 TOTP 验证码
  "session_id": "uuid..."    // 3.1 返回的 2FA session ID
}
```

### 3.3 刷新 Token

```
POST /api/v4/session/token/refresh
Content-Type: application/json
```

**请求体**：
```json
{
  "refresh_token": "eyJhbGci..."
}
```

**响应**：
```json
{
  "code": 0,
  "data": {
    "access_token": "新 access_token",
    "refresh_token": "新 refresh_token",
    "expires_in": 3600
  }
}
```

### 3.4 登出

```
POST /api/v4/session/token/refresh
Content-Type: application/json
Authorization: Bearer {access_token}
```

**请求体**：
```json
{
  "refresh_token": "eyJhbGci..."
}
```

> 注意：登出使用与刷新相同的端点，但会吊销 root token。

---

## 4. 文件操作端点（需认证）

所有文件操作端点需携带 `Authorization: Bearer {access_token}` 请求头。

### 4.1 列出文件 / 目录

```
GET /api/v4/file?uri={uri}&page={page}&page_size={page_size}
Authorization: Bearer {access_token}
```

| 参数 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `uri` | string | `cloudreve://my/` | 目录 URI（可在 URI 上挂搜索条件） |
| `page` | int | `0` | 页码，**从 0 起**（文档：`page ≥ 0`）。**仅在 offset 分页下生效** |
| `page_size` | int | `50` | 每页条数，不超过响应 `props.max_page_size`（实测 2000） |
| `order_by` | string | `created_at` | 取值见响应 `props.order_by_options` |
| `order_direction` | string | `asc` | 取值见响应 `props.order_direction_options` |
| `next_page_token` | string | — | **游标分页**用；空值 = 第一页 |

> ⚠️ **分页是游标制**：响应 `data.pagination.is_cursor = true` 时 `page` 会被服务器
> **忽略**（回显恒为 `0`），翻页必须用 `next_page_token`。所以参数里唯一不会错的
> 页码取值是 **0** —— 传 `1` 在 offset 模式下会**跳过第一页**（列表看起来「文件不见了」）。
> 响应里没有 `next_token` 就表示只有一页、已列全。
>
> ⚠️ **列表对象的字段名是 `data.files`，不是 `objects`**（v4 改过名）。
> 直接读 `objects` 会永远拿到空数组 —— 排查时会误判成「文件被删光了」。

**响应**：
```json
{
  "code": 0,
  "data": {
    "objects": [
      {
        "id": "...",
        "name": "文件名.pdf",
        "type": "file",       // "file" 或 "directory"
        "size": 12345,
        "uri": "cloudreve://my/文件名.pdf",
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z"
      }
    ],
    "total": 100,
    "page": 1,
    "page_size": 20
  }
}
```

> 注意：v4 返回 `objects` 字段，可适配为 `files`。

### 4.2 上传文件 — 更新文件内容

```
PUT /api/v4/file/content?uri={target_uri}
Authorization: Bearer {access_token}
Content-Type: {mime_type}

{原始二进制文件流}
```

| 参数 | 说明 |
|------|------|
| `uri` | 目标文件完整 URI，如 `cloudreve://my/发票.pdf` |
| 请求体 | 原始二进制文件流（非 multipart/form-data） |
| Content-Type | 文件实际 MIME 类型，默认 `application/octet-stream` |

**响应**：
```json
{
  "code": 0,
  "data": {
    "id": "...",
    "name": "发票.pdf",
    "size": 12345,
    "uri": "cloudreve://my/发票.pdf"
  }
}
```

> 成功 HTTP 状态码为 200 或 201。

### 4.3 创建下载链接

```
POST /api/v4/file/url
Authorization: Bearer {access_token}
Content-Type: application/json
```

**请求体**：
```json
{
  "uris": ["cloudreve://my/文件名.pdf"]
}
```

> `uris` 是数组，支持批量获取下载链接。

**响应**：
```json
{
  "code": 0,
  "data": [
    {
      "url": "https://cloud.example.com/api/v4/file/content/xxx/speed/文件名.pdf",
      "name": "文件名.pdf",
      "size": 12345
    }
  ]
}
```

### 4.4 删除文件

```
DELETE /api/v4/file
Authorization: Bearer {access_token}
Content-Type: application/json
```

**请求体**：
```json
{
  "uris": ["cloudreve://my/文件名.pdf"]
}
```

> `uris` 是数组，支持批量删除。

### 4.5 创建文件夹

```
POST /api/v4/file/create
Authorization: Bearer {access_token}
Content-Type: application/json
```

**请求体**：
```json
{
  "type": "directory",
  "uri": "cloudreve://my/新文件夹/"
}
```

### 4.6 获取文件内容

```
GET /api/v4/file/content/{id}/{speed}/{name}
Authorization: Bearer {access_token}
```

> 直接返回文件二进制流。`id` / `speed` / `name` 从 4.3 的下载 URL 中获取。

### 4.7 分片上传（大文件）

> 引入原因：4.2 的单请求 `PUT /api/v4/file/content` 必须把**整个请求体**送过
> Cloudreve 及其前置反代。用户实际部署里反代 `client_max_body_size 50m`，
> 于是 **52428800 字节（50 MiB）恰好通过，+1 字节即 HTTP 413**，且 413 是反代
> 吐的 HTML 错误页（不是 Cloudreve 的 JSON），后端盲解析 JSON 会得到
> `JSONDecodeError: Expecting value: line 1 column 1 (char 0)`。
> 分片上传把每片单独发请求，天然绕开单请求体积上限。

#### 4.7.1 创建上传会话

```
PUT /api/v4/file/upload
Authorization: Bearer {access_token}
Content-Type: application/json
```

**请求体**：
```json
{
  "uri": "cloudreve://my/附件/大文件.zip",
  "size": 62914560,
  "last_modified": 1759710000000,
  "mime_type": "application/zip",
  "entity_type": "version"
}
```

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `uri` | string | 是 | 目标**完整路径**（含文件名） |
| `size` | int | 是 | 总字节数 |
| `last_modified` | int | 是 | 毫秒时间戳 |
| `mime_type` | string | 否 | 文件 MIME，默认 `application/octet-stream` |
| `entity_type` | string | 否 | 目标**重名**时传 `"version"` 表示覆盖，见下 |

**响应 `data`**：
```json
{
  "session_id": "...",
  "uri": "cloudreve://my/附件/大文件.zip",
  "chunk_size": 26214400,
  "upload_urls": ["https://<对象存储>/...&partNumber=1&uploadId=...", "..."],
  "completeURL": "https://<对象存储>/...&uploadId=...",
  "callback_secret": "...",
  "storage_policy": { "type": "s3", "id": "..." },
  "encrypt_metadata": false
}
```

**重名语义不一致（坑）**：`PUT /api/v4/file/content`（4.2）目标重名时**直接覆盖成功**，
而本接口不带 `entity_type` 会被拒成 `code=40004 Object existed`。两条路症状表现为
「同一个文件，小于阈值能传、大于阈值报错」。修法是捕获 40004 后带
`"entity_type": "version"` 重试一次。

#### 4.7.2 上传分片（本机 / 中继策略）

```
POST /api/v4/file/upload/{session_id}/{index}
Authorization: Bearer {access_token}
Content-Type: application/octet-stream
Content-Length: {分片字节数}

{分片裸二进制}
```

- body 是**裸二进制**（非 multipart），且**必须显式带 `Content-Length`**。
- **必须从 index 0 顺序上传**。
- 分片边界必须与 `chunk_size` 严格对齐：第 *i* 片 = `[i*chunk_size, (i+1)*chunk_size)`。
- 本机策略在**最后一片上传完时自动完成**，无需额外收尾调用。

#### 4.7.3 上传分片（S3 兼容策略：s3 / ks3 / oss / cos / obs）

分片**不经过 Cloudreve**，而是直发预签名 URL 到对象存储：

```
① PUT {upload_urls[index]}
   Content-Type: application/octet-stream
   → 从响应头取 ETag

② POST {completeURL}
   Content-Type: application/octet-stream
   <CompleteMultipartUpload>
     <Part><PartNumber>1</PartNumber><ETag>"..."</ETag></Part>
     ...
   </CompleteMultipartUpload>

③ GET /api/v4/callback/{policyType}/{session_id}/{callback_secret}
   Authorization: Bearer {access_token}
```

三个容易踩的点：

1. **预签名 URL 把 `content-length` 签进了签名**，片长必须与 Cloudreve 算的一致，
   否则对象存储直接回 `SignatureDoesNotMatch`。
2. **`CompleteMultipartUpload` 失败时 S3 也可能回 HTTP 200**，错误藏在响应体的
   `<Error>` 里 —— 只看状态码会把失败当成功，必须额外检查 `<Error>`。
3. **第 ③ 步不能省**。不回调 Cloudreve，对象就是对象存储里的**孤儿**：分片合并成功、
   空间也占了，但文件永远不会出现在目录列表里。

> 本用户实际策略为 Cloudflare R2（`type: s3`），走的就是 4.7.3 这条路。
> 因为预签名 URL 直指对象存储，**完全不经过 Cloudreve 及前置反代**——这正是分片
> 方案能绕开 50 MiB 上限的根本原因。

#### 4.7.4 清理会话与锁

| 端点 | 用途 |
|------|------|
| `DELETE /api/v4/file/upload` | 删除上传会话（**同时释放它持有的锁**）。body `{"id": session_id, "uri": uri}` |
| `DELETE /api/v4/file/lock` | 按 token 强制解锁。body `{"tokens": [...]}` |

> 注：没有「列举当前所有锁」的端点（`GET /file/lock` 返回 404），解锁只能靠 40073 回显的 token。

**40073 的完整响应形状**（实测）——`data` 是**列表**，每项一个锁：

```json
{
  "code": 40073,
  "msg": "Lock conflict",
  "data": [
    {"path": "cloudreve://my/ledgerark/x.bin",
     "token": "e59637c3-8e45-4f01-b9d7-61a281e2bc8d",
     "owner": {"owner": "E2Hx", "application": {"type": "upload"}},
     "type": 0}
  ]
}
```

**三条必须记住的语义**（都实测过）：

1. **未完成的上传会话会持有文件锁**，把目标路径占住：
   - 目标已是完整文件 + 被锁 → 回 `40004 Object existed`；
   - 再开会话（**即使带 `entity_type=version`**）→ 回 **`40073 Lock conflict`**。
     实测 `version` **绕不过**锁，只能靠 token 强解。
   - 被锁的路径**连小文件上传**（`PUT /file/content`）都会被拒 —— 症状是
     「大文件传挂之后，同一个文件连小文件也传不上」。
2. **上传失败必须删会话**。会话不删，锁不会自己立刻消失（实测数分钟后仍报 40073），
   该路径在此期间完全不可用。所以分片流程要用 `try/except` 包住，
   失败先把 `session_id` 删掉再抛错。
3. **半途上传会在目录列表里留下 `size = 0` 的占位条目**，其
   `metadata["sys:upload_session_id"]` 就是会话 id。肉眼看到 0 字节的同名文件，
   基本就是上次传挂的残骸。单测 / 冒烟测试留下的残骸必须
   「先删会话解锁 → 再删文件」的顺序清理，否则文件删不掉。

**自愈配方**（`storage_providers.py` 的 `_create_upload_session` 用的就是这个）：
开会被 40073 拒绝 → 从响应取 `token` 列表 → `DELETE /file/lock` → 重开一次会话。
用户不必去 Cloudreve 网页端手工清理。

#### 4.7.5 服务端加密

会话里 `encrypt_metadata: true` 表示该策略启用了服务端加密，客户端**必须先自行加密
数据**再上传。后端未实现客户端加密时**必须拒绝**（而不是硬传）——硬传会写进一个
**打不开的文件**。降级做法：提示用户改用小于阈值的文件，或在 Cloudreve 里关掉该策略的加密。

---

## 5. URI 规范

Cloudreve v4 使用 URI 标识文件和目录：

| URI | 含义 |
|-----|------|
| `cloudreve://my/` | 当前用户的根目录 |
| `cloudreve://my/发票/` | 根目录下的「发票」文件夹 |
| `cloudreve://my/发票/2026-01.pdf` | 具体文件 |

- 目录 URI 以 `/` 结尾
- 文件 URI 不以 `/` 结尾
- 所有路径相对于用户根目录 `cloudreve://my/`

---

## 6. LedgerArk 集成方案

### 6.1 当时的实现（🚨 **已随适配器整体删除，下表全部失效**）

> ⚠️ 下表里每一个「✅ 已完成」都是**2026-10-08 之前**的状态。
> 今天 `storage_providers.py` 里 `_login` / `_upload_chunked` / `CHUNK_THRESHOLD` /
> `CloudreveProvider` **一个都不存在**（`grep -c` 实测为 0），设置页也没有 cloudreve 分支。
> 保留这张表只为说明当时做到哪一步。

| 能力 | 实现状态 | 代码位置 |
|------|---------|---------|
| 配置管理 | ✅ 已完成 | `config.py` / `config.yaml` |
| 连接测试 | ✅ 已完成 | `storage_providers.py: test_connection()` |
| 设置页 UI | ✅ 已完成 | `frontend/js/views/settings/storage.js` |
| 登录认证 | ✅ 已完成 | `storage_providers.py: _login()` |
| 文件上传（小文件） | ✅ 已完成（单请求 `PUT /file/content`） | `storage_providers.py: upload_file()` |
| 文件上传（大文件） | ✅ 已完成（会话式分片，见 4.7） | `storage_providers.py: _upload_chunked()` |
| 下载链接 | ✅ 已完成（`POST /file/url`） | `storage_providers.py: get_download_url()` |
| 列目录 / 删除 / 重命名 / 建目录 | ✅ 已完成 | `storage_providers.py` 同名方法 |

> 上传路径分界：`CHUNK_THRESHOLD = 32 MiB`（`CloudreveProvider` 的类常量）。
> 阈值以下走 4.2，以上走 4.7。之所以选 32 MiB 而不是 50 MiB，是把反代上限
> 留出余量——分片只有在「单请求体积」这个维度上绕开了反代，留余量能避免
> 边界抖动（50 MiB 恰好通过、+1 字节即 413）。

### 6.2 认证流程

```
用户填写 email + password
        ↓
POST /api/v4/session/token  {email, password, captcha: "", ticket: ""}
        ↓
code == 0 → 获取 access_token
code == 40026 → 需要验证码（先 GET /api/v4/site/captcha）
code == 40080 → 密码或邮箱错误
code == 203 → 需要 2FA（POST /api/v4/session/token/2fa）
```

### 6.3 上传流程（当时已实现，方案 A：后端中转；🚨 **现已删除**）

评审未采纳「前端直传」（原始红线 1），而是选**统一后端中转**——理由见
[`记一笔附件功能设计.md`](记一笔附件功能设计.md) 第 2 节：`access_token` 不下发浏览器、
本地/Cloudreve 前端逻辑统一、文件流经后端在个人记账附件场景开销可忽略。

```
前端 POST /api/attachments/upload（multipart/form-data）
        ↓
后端 attachments.py：seek 到末尾取 size，再 seek 回 0（不整读进内存）
        ↓
CloudreveProvider.upload_file(uri, stream, content_type, size=size)
        ├─ size ≤ 32 MiB → PUT /api/v4/file/content（4.2）
        └─ size > 32 MiB → _upload_chunked（4.7）
                ├─ PUT /api/v4/file/upload 开会话（重名则带 entity_type=version 重试）
                ├─ policy.type ∈ {s3,ks3,oss,cos,obs} → 4.7.3 预签名直传 + 回调
                └─ 其它（本机/中继）→ 4.7.2 分片 POST 给 Cloudreve
        ↓
后端落库附件元数据并返回
```

> ⚠️ 路由函数是**同步 `def`** 而非 `async def`：`async def` 里做同步 I/O
> （读流、`requests`）会阻塞事件循环；同步 `def` 由 FastAPI 丢进线程池。

### 6.4 下载流程（当时已实现；🚨 **现已删除** —— 现在 WebDAV 走流式代理，不 302）

```
GET /api/attachments/{id}/view
        ↓
后端按 attachment.provider 实例化 CloudreveProvider
        ↓
POST /api/v4/file/url  {"uris": [file_key]}
        ↓
302 重定向到 Cloudreve 返回的下载 URL
```

> 本地存储不走这条：`LocalProvider.get_preview_url()` 返回同源
> `/attachments-static/{file_key}`，由 `main.py` 挂载的静态路由直接托管。

### 6.5 配置项

`config.yaml` 中的存储配置：

```yaml
storage:
  engine: cloudreve          # 或 local
  cloudreve:
    base_url: "https://cloud.example.com"  # Cloudreve 站点地址
    email: "user@example.com"              # 登录邮箱
    password: "yourpassword"               # 登录密码
```

### 6.6 base_url 规范化

用户输入的 `base_url` 会被 `_normalize_base_url()` 处理：

- 去除尾部斜杠
- 自动补 `https://` 前缀（如未指定协议）
- 去除多余的 `/api/v4` 或 `/api` 后缀（避免重复拼接）

---

## 7. 参考实现

Fino 项目（`/Users/lujiahui/Documents/python/Fino`）中有完整的 Cloudreve v4 集成实现，
可作为参考：

| 功能 | Fino 代码位置 |
|------|-------------|
| 登录认证 | `app/blueprints/cloudreve.py` 第 354-389 行 |
| 文件上传 | `app/blueprints/cloudreve.py` 第 482-526 行 |
| 下载链接 | `app/blueprints/cloudreve.py` 第 443-479 行 |
| 列文件 | `app/blueprints/cloudreve.py` 第 400-441 行 |
| 删除文件 | `app/blueprints/cloudreve.py` 第 528-560 行 |
| 创建文件夹 | `app/blueprints/cloudreve.py` 第 562-590 行 |
| 请求封装 | `app/blueprints/cloudreve.py` 第 168-198 行 |
| URL 规范化 | `app/blueprints/cloudreve.py` 第 38-48 行 |

### 7.1 Fino 的请求封装模式

```python
def _cloudreve_request(method, base_url, path, token=None, **kwargs):
    url = base_url.rstrip("/") + "/" + path.lstrip("/")
    headers = kwargs.pop("headers", {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    kwargs.setdefault("timeout", 10)
    resp = requests.request(method, url, headers=headers, **kwargs)
    return resp
```

### 7.2 Fino 的验证码错误处理

```python
code = result.get("code", 0)
if code != 0:
    if code in (40026, 40027):
        return api_error("需要验证码，请先获取并填写验证码", 400)
    return api_error(result.get("msg", "登录失败"), 400)
```

---

## 8. 已知限制

1. **Token 缓存**：当前每次调用都重新登录，未缓存 token。高频操作时应实现 token 缓存 + 自动刷新。
2. **验证码**：当前传空 `captcha` / `ticket`，如果站点启用了登录验证码会失败（返回 40026）。后续需支持验证码获取 + 输入流程。
3. **2FA**：当前未实现二步验证流程。如果用户启用了 2FA，登录会返回 code=203，需要额外处理。
4. **Refresh Token**：当前未使用 refresh_token。token 过期后会直接失败，需重新登录。后续应实现自动刷新。
5. **自签名证书**：当前未支持跳过 SSL 验证。Fino 通过 `verify_ssl: false` 配置支持，后续可参考。