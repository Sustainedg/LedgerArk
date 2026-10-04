# Cloudreve v4 网盘 API 集成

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
| 40044 | 文件不存在 |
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
| `uri` | string | `cloudreve://my/` | 目录 URI |
| `page` | int | 1 | 页码 |
| `page_size` | int | 20 | 每页条数 |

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

### 6.1 当前实现（已完成）

| 能力 | 实现状态 | 代码位置 |
|------|---------|---------|
| 配置管理 | ✅ 已完成 | `config.py` / `config.yaml` |
| 连接测试 | ✅ 已完成 | `storage_providers.py: test_connection()` |
| 设置页 UI | ✅ 已完成 | `frontend/js/views/settings/storage.js` |
| 登录认证 | ✅ 已完成 | `storage_providers.py: _login()` |
| 文件上传 | ❌ 待实现 | `storage_providers.py: get_upload_instruction()` |
| 下载链接 | ❌ 待实现 | `storage_providers.py: get_preview_url()` |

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

### 6.3 上传流程（待实现）

```
后端签发上传指令
        ↓
前端直传 Cloudreve：PUT /api/v4/file/content?uri={uri}
        ↓
前端带回 file_key（= uri）到后端 bind 接口
        ↓
后端登记附件元数据
```

> 红线 1：文件流不经过 LedgerArk 后端中转，前端直传 Cloudreve。

### 6.4 下载流程（待实现）

```
GET /api/attachments/{id}/view
        ↓
后端按 attachment.provider 实例化 CloudreveProvider
        ↓
POST /api/v4/file/url  {"uris": [file_key]}
        ↓
302 重定向到 Cloudreve 返回的下载 URL
```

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