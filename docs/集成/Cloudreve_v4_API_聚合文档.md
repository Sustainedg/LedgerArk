# Cloudreve v4 API 聚合文档

> 📌 **外部协议档案 —— 本项目从未接入 Cloudreve**（曾写过适配器，
> **已于 2026-10-08 整体删除**；存储引擎只剩 `local` / `webdav`）。
> 本文与本项目代码**没有对应关系**，纯留档：记的是 Cloudreve 官方 API 的形状，
> 供将来若要接入时查协议用。**别把这里的接口当成本项目的接口。**
>
> ⚠️ 文中链接是 **Apifox 站点内的相对路径**（如 `](/list-files-300233178e0)`），
> 在本仓库里点开必然 404 —— 要跳转请回 Apifox 站点。

> 来源：[Apifox 公开文档站 · Cloudreve API Docs](https://cloudrevev4.apifox.cn/)。
> 按站点 sitemap 全量抓取 137 个页面并结构化解码，**无抽样、无省略接口**。
> 覆盖 **93 个接口** · **44 个数据模型** · **25 个分组目录**。
>
> ⚠️ 上游是社区整理的二手文档，**Cloudreve 官方源码与 docs.cloudreve.org 才是事实来源**；
> 本文只做结构化归档与检索，遇到冲突请以官方为准。

## 速览

| 项 | 值 |
| --- | --- |
| 接口总数 | 93 |
| 数据模型总数 | 44 |
| 分组目录数 | 25 |
| 方法分布 | `GET` 33、`POST` 27、`DELETE` 14、`PUT` 12、`PATCH` 7 |

**认证约定**

| 标签 | 含义 |
| --- | --- |
| `Auth: None` | 无需认证 |
| `Auth: JWT Required` | 必须携带 `Authorization: Bearer <token>` |
| `Auth: JWT Optional` | 带不带都接受（分享链接等匿名可访问场景） |

另有 `Pro` 标签，表示该接口仅在 Cloudreve Pro 版本可用。

**统一响应包装**

绝大多数接口返回 `{"code": 0, "data": … }`：`code == 0` 成功，非 `0` 为业务错误，
`code == 202` 表示需要验证码等交互式挑战。完整定义见模型 [`Response`](#response)。

**两个私有格式**

- `cloudreve://` 开头的路径是 Cloudreve 的私有 URI（文件定位），承担路径 + 查询条件两个职责。
- `permission` / `capability` 字段是位集（Boolset）编码的字符串，不是普通布尔。

**关于本文档的可信度**

- 上游部分接口（如 `GET /file`）的响应 schema 声明为空壳，只有 JSON 样例。
  这类响应的字段表已标注「由响应样例反推」，属于**推断**而非声明，请以官方源码为准。
- 长文本样例（base64 图片等）已截断，标注了原始长度。

## 目录

- [速览](#速览)
- [接口一览](#接口一览)
- [数据模型一览](#数据模型一览)
- [接口详情](#接口详情)
  - [Site](#site)
  - [Session](#session)
  - [User](#user)
  - [Callback](#callback)
  - [Workflow](#workflow)
  - [File](#file)
  - [Share](#share)
  - [VAS](#vas)
  - [Group](#group)
  - [WebDAV](#webdav)
- [数据模型详情](#数据模型详情)

## 接口一览

| # | 分组 | 方法 | 路径 | 名称 | 认证 |
| --- | --- | --- | --- | --- | --- |
| 1 | Site | `GET` | `/site/ping` | [Ping](#ping) | 无需认证 |
| 2 | Site | `GET` | `/site/captcha` | [Get CAPTCHA](#get-captcha) | 无需认证 |
| 3 | Site | `GET` | `/site/config/{section}` | [Get site settings](#get-site-settings) | 认证可选 |
| 4 | Site | `POST` | `/site/abuse` | [Report abuse](#report-abuse) | 认证可选、Pro |
| 5 | Session / Token | `POST` | `/session/token` | [Password sign-in](#password-sign-in) | 无需认证 |
| 6 | Session / Token | `POST` | `/session/token/2fa` | [Finish sign-in with 2FA](#finish-sign-in-with-2fa) | 无需认证 |
| 7 | Session / Token | `POST` | `/session/token/refresh` | [Refresh Token](#refresh-token) | 无需认证 |
| 8 | Session / Token | `DELETE` | `/session/token` | [Sign out](#sign-out) | 无需认证 |
| 9 | Session / OpenID | `PUT` | `/session/openid` | [Prepare OpenID sign-in](#prepare-openid-sign-in) | 认证可选、Pro |
| 10 | Session / OpenID | `POST` | `/session/openid` | [Finish OpenID sign-in](#finish-openid-sign-in) | 无需认证、Pro |
| 11 | Session / OpenID | `DELETE` | `/session/openid/{provider_id}` | [Unlink OpenID](#unlink-openid) | 需要认证（Bearer Token）、Pro |
| 12 | Session / Passkey | `PUT` | `/session/authn` | [Prepare Passkey sign-in](#prepare-passkey-sign-in) | 无需认证 |
| 13 | Session / Passkey | `POST` | `/session/authn` | [Finish Passkey sign-in](#finish-passkey-sign-in) | 无需认证 |
| 14 | Session / OAuth | `GET` | `/session/oauth/app/{app_id}` | [Get OAuth app info](#get-oauth-app-info) | 认证可选 |
| 15 | Session / OAuth | `POST` | `/session/oauth/token` | [Exchange token](#exchange-token) | 无需认证 |
| 16 | Session / OAuth | `DELETE` | `/session/oauth/grant/{app_id}` | [Revoke authorization](#revoke-authorization) | 需要认证（Bearer Token） |
| 17 | Session / OAuth | `GET` | `/session/oauth/userinfo` | [User info](#user-info) | 需要认证（Bearer Token） |
| 18 | Session | `GET` | `/session/prepare` | [Prepare login](#prepare-login) | 无需认证 |
| 19 | User / Passkey | `PUT` | `/user/authn` | [Prepare passkey registration](#prepare-passkey-registration) | 需要认证（Bearer Token） |
| 20 | User / Passkey | `POST` | `/user/authn` | [Finish passkey registration](#finish-passkey-registration) | 需要认证（Bearer Token） |
| 21 | User / Passkey | `DELETE` | `/user/authn` | [Delete passkey](#delete-passkey) | 需要认证（Bearer Token） |
| 22 | User / Setting | `GET` | `/user/setting/policies` | [List available storage policies](#list-available-storage-policies) | 需要认证（Bearer Token）、Pro |
| 23 | User / Setting | `GET` | `/user/setting/nodes` | [List available nodes](#list-available-nodes) | 需要认证（Bearer Token）、Pro |
| 24 | User / Setting | `GET` | `/user/setting` | [Get preferences](#get-preferences) | 需要认证（Bearer Token） |
| 25 | User / Setting | `GET` | `/user/setting/2fa` | [Prepare enabling 2FA](#prepare-enabling-2fa) | 需要认证（Bearer Token） |
| 26 | User / Setting | `PATCH` | `/user/setting` | [Update preference setting](#update-preference-setting) | 需要认证（Bearer Token） |
| 27 | User / Setting | `PUT` | `/user/setting/avatar` | [Update profile pricture](#update-profile-pricture) | 需要认证（Bearer Token） |
| 28 | User | `POST` | `/user` | [Sign up](#sign-up) | 无需认证 |
| 29 | User | `POST` | `/user/reset` | [Send reset password email](#send-reset-password-email) | 无需认证 |
| 30 | User | `PATCH` | `/user/reset/{user_id}` | [Reset password via temp link](#reset-password-via-temp-link) | 无需认证 |
| 31 | User | `GET` | `/user/avatar/{user_id}` | [Get profile picture](#get-profile-picture) | 无需认证 |
| 32 | User | `GET` | `/user/info/{user_id}` | [Get user](#get-user) | 认证可选 |
| 33 | User | `GET` | `/user/shares/{user-id}` | [List user's share links](#list-users-share-links) | 无需认证 |
| 34 | User | `GET` | `/user/capacity` | [Get storage capacity](#get-storage-capacity) | 需要认证（Bearer Token） |
| 35 | User | `GET` | `/user/search` | [Search user](#search-user) | 需要认证（Bearer Token） |
| 36 | User | `GET` | `/user/creditChanges` | [List credit changes](#list-credit-changes) | 需要认证（Bearer Token）、Pro |
| 37 | User | `GET` | `/user/payments` | [List payments](#list-payments) | 需要认证（Bearer Token）、Pro |
| 38 | Callback | `POST` | `/callback/obs/{session_id}/{key}` | [Complete OBS upload](#complete-obs-upload) | 无需认证 |
| 39 | Callback | `POST` | `/callback/onedrive/{session_id}/{key}` | [Complete OneDrive upload](#complete-onedrive-upload) | 无需认证 |
| 40 | Callback | `GET` | `/callback/cos/{session_id}/{key}` | [Complete COS upload](#complete-cos-upload) | 无需认证 |
| 41 | Callback | `GET` | `/callback/s3/{session_id}/{key}` | [Complete S3 upload](#complete-s3-upload) | 无需认证 |
| 42 | Workflow / Remote Download | `POST` | `/workflow/download` | [Create remote download](#create-remote-download) | 需要认证（Bearer Token） |
| 43 | Workflow / Remote Download | `PATCH` | `/workflow/download/{task_id}` | [Select files to download](#select-files-to-download) | 需要认证（Bearer Token） |
| 44 | Workflow / Remote Download | `DELETE` | `/workflow/download/{task_id}` | [Cancel task](#cancel-task) | 需要认证（Bearer Token） |
| 45 | Workflow | `GET` | `/workflow` | [List tasks](#list-tasks) | 需要认证（Bearer Token） |
| 46 | Workflow | `GET` | `/workflow/progress/{id}` | [Get task progress](#get-task-progress) | 需要认证（Bearer Token） |
| 47 | Workflow | `POST` | `/workflow/archive` | [Create archive](#create-archive) | 需要认证（Bearer Token） |
| 48 | Workflow | `POST` | `/workflow/extract` | [Extract archive](#extract-archive) | 需要认证（Bearer Token） |
| 49 | Workflow | `POST` | `/workflow/reloacte` | [Relocate storage policy](#relocate-storage-policy) | Pro、需要认证（Bearer Token） |
| 50 | Workflow | `POST` | `/workflow/import` | [Import external files](#import-external-files) | 需要认证（Bearer Token） |
| 51 | File / Permission | `POST` | `/file/permission` | [Set permission](#set-permission) | 需要认证（Bearer Token）、Pro |
| 52 | File / Permission | `DELETE` | `/file/permission` | [Delete permission setting](#delete-permission-setting) | 需要认证（Bearer Token）、Pro |
| 53 | File / Upload | `PUT` | `/file/upload` | [Create upload session](#create-upload-session) | 认证可选 |
| 54 | File / Upload | `POST` | `/file/upload/{sessionId}/{index}` | [Upload file chunk](#upload-file-chunk) | 认证可选 |
| 55 | File / Upload | `DELETE` | `/file/upload` | [Delete upload session](#delete-upload-session) | 认证可选 |
| 56 | File / Pin | `PUT` | `/file/pin` | [Pin to sidebar](#pin-to-sidebar) | 需要认证（Bearer Token） |
| 57 | File / Pin | `DELETE` | `/file/pin` | [Delete a pin](#delete-a-pin) | 需要认证（Bearer Token） |
| 58 | File / Version | `POST` | `/file/version/current` | [Set file version](#set-file-version) | 认证可选 |
| 59 | File / Version | `DELETE` | `/file/version` | [Delete file version](#delete-file-version) | 认证可选 |
| 60 | File / Direct Link | `PUT` | `/file/source` | [Create direct links](#create-direct-links) | 需要认证（Bearer Token） |
| 61 | File / Direct Link | `DELETE` | `/file/source{id}` | [Delete direct link](#delete-direct-link) |  |
| 62 | File | `GET` | `/file` | [List files](#list-files) | 认证可选 |
| 63 | File | `GET` | `/file/activities` | [List file activities](#list-file-activities) | 认证可选、Pro |
| 64 | File | `GET` | `/file/info` | [Get file info](#get-file-info) | 认证可选 |
| 65 | File | `GET` | `/file/thumb` | [Get thumbnail URL](#get-thumbnail-url) | 认证可选 |
| 66 | File | `GET` | `/file/archive` | [Get archive file list](#get-archive-file-list) | 认证可选 |
| 67 | File | `GET` | `/file/events` | [Events stream](#events-stream) | 需要认证（Bearer Token） |
| 68 | File | `PUT` | `/file/content` | [Update file content](#update-file-content) | 认证可选 |
| 69 | File | `PUT` | `/file/viewerSession` | [Create viewer session](#create-viewer-session) | 认证可选 |
| 70 | File | `POST` | `/file/create` | [Create file](#create-file) | 认证可选 |
| 71 | File | `POST` | `/file/rename` | [Rename file](#rename-file) | 认证可选 |
| 72 | File | `POST` | `/file/move` | [Move or copy files](#move-or-copy-files) | 认证可选 |
| 73 | File | `POST` | `/file/url` | [Create download URL](#create-download-url) | 认证可选 |
| 74 | File | `POST` | `/file/restore` | [Restore from trash bin](#restore-from-trash-bin) | 需要认证（Bearer Token） |
| 75 | File | `DELETE` | `/file` | [Delete file](#delete-file) | 认证可选 |
| 76 | File | `DELETE` | `/file/lock` | [Force unlock](#force-unlock) | 无需认证 |
| 77 | File | `PATCH` | `/file/metadata` | [Patch metadata](#patch-metadata) | 认证可选 |
| 78 | File | `PATCH` | `/file/policy` | [Mount storage policy](#mount-storage-policy) | 需要认证（Bearer Token） |
| 79 | File | `PATCH` | `/file/view` | [Update view setting](#update-view-setting) | 需要认证（Bearer Token） |
| 80 | Share | `PUT` | `/share` | [Create share link](#create-share-link) | 需要认证（Bearer Token） |
| 81 | Share | `POST` | `/share/{id}` | [Edit share link](#edit-share-link) | 需要认证（Bearer Token） |
| 82 | Share | `GET` | `/share/info/{id}` | [Get share link info](#get-share-link-info) | 认证可选 |
| 83 | Share | `GET` | `/share` | [List my share links](#list-my-share-links) | 需要认证（Bearer Token） |
| 84 | Share | `DELETE` | `/share/{id}` | [Delete share link](#delete-share-link) |  |
| 85 | VAS / Payment | `PUT` | `/vas/payment` | [Create a payment](#create-a-payment) | 认证可选、Pro |
| 86 | VAS / Payment | `GET` | `/vas/payment/status/{id}/{trade_no}` | [Get payment status](#get-payment-status) | 认证可选、Pro |
| 87 | VAS / GiftCode | `GET` | `/vas/giftcode/{code}` | [Check gift code](#check-gift-code) | 需要认证（Bearer Token）、Pro |
| 88 | VAS / GiftCode | `POST` | `/vas/giftcode/{code}/redeem` | [Redeem gift code](#redeem-gift-code) | 需要认证（Bearer Token）、Pro |
| 89 | Group | `GET` | `/group/list` | [List groups](#list-groups) | 需要认证（Bearer Token）、Pro |
| 90 | WebDAV | `GET` | `/devices/dav` | [List accounts](#list-accounts) | 需要认证（Bearer Token） |
| 91 | WebDAV | `PUT` | `/devices/dav` | [Create account](#create-account) | 需要认证（Bearer Token） |
| 92 | WebDAV | `PATCH` | `/devices/dav/{id}` | [Update account](#update-account) | 需要认证（Bearer Token） |
| 93 | WebDAV | `DELETE` | `/devices/dav/{id}` | [Delete account](#delete-account) | 需要认证（Bearer Token） |

## 数据模型一览

| # | 模型 | 概要 |
| --- | --- | --- |
| 1 | [Activity](#activity) | _（5 个字段）_ |
| 2 | [ArchivedFile](#archivedfile) | _（4 个字段）_ |
| 3 | [ArchiveWorkflowService](#archiveworkflowservice) | _（6 个字段）_ |
| 4 | [CaptchaFields](#captchafields) | _（2 个字段）_ |
| 5 | [CreateDavAccountService](#createdavaccountservice) | _（5 个字段）_ |
| 6 | [CustomHTML](#customhtml) | _（3 个字段）_ |
| 7 | [CustomNavItem](#customnavitem) | _（3 个字段）_ |
| 8 | [CustomProps](#customprops) | _（8 个字段）_ |
| 9 | [DavAccount](#davaccount) | _（6 个字段）_ |
| 10 | [Entity](#entity) | _（7 个字段）_ |
| 11 | [ExchangeToken](#exchangetoken) | Response content. In some error type, e.g. lock conflicting errors, this field wil present details o… |
| 12 | [ExplorerView](#explorerview) | _（7 个字段）_ |
| 13 | [ExtendedInfo](#extendedinfo) | _（7 个字段）_ |
| 14 | [FileActivitiesResponse](#fileactivitiesresponse) | _（2 个字段）_ |
| 15 | [FileResponse](#fileresponse) | _（15 个字段）_ |
| 16 | [FileViewer](#fileviewer) | _（1 个字段）_ |
| 17 | [FolderSummary](#foldersummary) | _（5 个字段）_ |
| 18 | [Group](#group) | _（5 个字段）_ |
| 19 | [GroupSKU](#groupsku) | _（7 个字段）_ |
| 20 | [ListResponse](#listresponse) | _（10 个字段）_ |
| 21 | [ListShareResponse](#listshareresponse) | _（2 个字段）_ |
| 22 | [ListViewColumn](#listviewcolumn) | _（3 个字段）_ |
| 23 | [LogEntry](#logentry) | _（9 个字段）_ |
| 24 | [LoginResponse](#loginresponse) | _（2 个字段）_ |
| 25 | [NavigatorProps](#navigatorprops) | _（4 个字段）_ |
| 26 | [Node](#node) | _（4 个字段）_ |
| 27 | [PaginationResults](#paginationresults) | _（5 个字段）_ |
| 28 | [Passkey](#passkey) | _（4 个字段）_ |
| 29 | [Payment](#payment) | _（13 个字段）_ |
| 30 | [PaymentProvider](#paymentprovider) | _（3 个字段）_ |
| 31 | [PaymentSetting](#paymentsetting) | _（4 个字段）_ |
| 32 | [PermissionSetting](#permissionsetting) | Permission setting for different groups/users. Encoded as [boolset](https://docs.cloudreve.org/api/b… |
| 33 | [PinFileService](#pinfileservice) | _（2 个字段）_ |
| 34 | [Progress](#progress) | _（3 个字段）_ |
| 35 | [Response](#response) | _（6 个字段）_ |
| 36 | [Share](#share) | If share link is not accessible to current user (`unlocked` is `false`), several fields wil be redac… |
| 37 | [ShareCreateService](#sharecreateservice) | _（8 个字段）_ |
| 38 | [SiteConfig](#siteconfig) | _（54 个字段）_ |
| 39 | [StoragePolicy](#storagepolicy) | _（12 个字段）_ |
| 40 | [StorageProduct](#storageproduct) | _（7 个字段）_ |
| 41 | [TaskListResponse](#tasklistresponse) | _（2 个字段）_ |
| 42 | [TaskResponse](#taskresponse) | _（12 个字段）_ |
| 43 | [Token](#token) | _（4 个字段）_ |
| 44 | [User](#user) | _（13 个字段）_ |

## 接口详情

### Site

#### Ping

```http
GET /site/ping
```

- **分组**：Site
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/ping-289465470e0>
- **文档更新**：2026-01-31

> Get the version of the instance.

**响应**

<details><summary><code>200</code> OK · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | string | 是 | The version of the Cloudreve instance. For pro edition, a `-pro` suffix will be added.；示例：`4.0.0-alpha.1-pro` |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "data": "4.0.0-alpha.1-pro",
    "code": 0,
    "msg": ""
}
```

</details>


#### Get CAPTCHA

```http
GET /site/captcha
```

- **分组**：Site
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/get-captcha-289470260e0>
- **文档更新**：2026-01-31

> Request a CAPTCHA image and a ticket.

**响应**

<details><summary><code>200</code> OK · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 | The version of the Cloudreve instance. For pro edition, a `-pro` suffix will be added. |
| `data.image` | string | 是 | Base64 encoded CAPTCHA image. |
| `data.ticket` | string | 是 | Ticket of this CAPTCHA, need to be included in following request that requires CAPTCHA verification. |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "image": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAPAAAAA8CAIAAA…<base64 图片 16494 字符，已省略>",
        "ticket": "HymrzJDtehnoon7ZZVau"
    },
    "msg": ""
}
```

</details>


#### Get site settings

```http
GET /site/config/{section}
```

- **分组**：Site
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/get-site-settings-289489676e0>
- **文档更新**：2026-01-31

> Get global site settings paritioned by sections. Only settings in your requested section will be included in your response.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `section` | string | 是 |  | `basic` | Setting section name. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "instance_id": "ac748bd0-7a04-48e7-a12b-8b3b9184b908",
        "title": "Cloudreve",
        "themes": "{\"#3f51b5\":{\"light\":{\"palette\":{\"primary\":{\"main\":\"#3f51b5\"},\"secondary\":{\"main\":\"#f50057\"}}},\"dark\":{\"palette\":{\"primar…（666 字符，已截断）",
        "default_theme": "#1976d2",
        "site_notice": "This is a test site",
        "user": {
            "id": "6JIo",
            "email": "johnny.z@cloudreve.org",
            "nickname": "Johnny Zhang",
            "status": "active",
            "avatar": "file",
            "created_at": "2023-08-06T19:21:59+08:00",
            "credit": 2000,
            "group": {
                "id": "1AI8",
                "name": "User",
                "permission": "/GY=",
                "direct_link_batch_size": 10,
                "trash_retention": 14400
            },
            "pined": [
                {
                    "uri": "cloudreve://my/videos"
                }
            ]
        },
        "logo": "/static/img/logo.svg",
        "logo_light": "/static/img/logo_light.svg",
        "shop_nav_enabled": true,
        "captcha_ReCaptchaKey": "6Lel1OgUAAAAABCVuOIduv0dKsrAZnsQeemPZayd",
        "captcha_type": "turnstile",
        "turnstile_site_id": "0x4AAAAAAA9Te1sevTpZkzvy",
        "app_promotion": true
    },
    "msg": ""
}
```

</details>


#### Report abuse

```http
POST /site/abuse
```

- **分组**：Site
- **标签**：认证可选、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/report-abuse-334845667e0>
- **文档更新**：2026-01-31

> Report abuse on share links or users.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `file_uri` | string \| null |  | If reporting target is a share link, this should be the [URI](https://docs.cloudreve.org/api/file-uri) of the folder in which user submitted the report.；示例：`cloudreve://EBuq:745@share` |
| `category` | number | 是 | Category of the report.；枚举：`0` = Copyright infringement, `1` = Harmful content, `2` = Spam, `3` = Other |
| `description` | string \| null |  | Additional descriptions.；默认/约束：长度 ≤ 512 |
| `share_id` | string \| null |  | ID of the reporting share link. Must be omitted if `user_id` is set.；示例：`EBuq` |
| `user_id` | string \| null |  | ID of the reporting user. Must be omitted if `share_id` is set.；示例：`lpua` |

<details><summary>请求示例 · Report a share link</summary>

```json
{
    "file_uri": "cloudreve://EBuq:745@share",
    "share_id": "EBuq",
    "category": 0,
    "description": ""
}
```

</details>

<details><summary>请求示例 · Report a user</summary>

```json
{
    "user_id": "lpua",
    "category": 0,
    "description": "This user sucks."
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "file_uri": "cloudreve://EBuq:745@share",
    "share_id": "EBuq",
    "category": 0,
    "description": ""
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


### Session

#### Password sign-in

```http
POST /session/token
```

- **分组**：Session / Token
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/password-sign-in-289490586e0>
- **文档更新**：2026-01-31

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `email` | string | 是 | Email of the desired user.；示例：`user@cloudreve.org` |
| `password` | string | 是 | Password of the desired user.；示例：`P@ssw0rd` |

<details><summary>请求示例 · Example</summary>

```json
{
    "captcha": "z3ds",
    "ticket": "4qXv7KmbYajJ0yFDKcmJ",
    "email": "user@cloudreve.org",
    "password": "P@ssw0rd"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "user": {
            "id": "lpua",
            "email": "admin@cloudreve.org",
            "nickname": "Aaron Liu2",
            "status": "active",
            "avatar": "file",
            "created_at": "2023-08-06T19:21:59+08:00",
            "credit": 23000,
            "group": {
                "id": "z4u4",
                "name": "管理员",
                "permission": "/f8B",
                "direct_link_batch_size": 999,
                "trash_retention": 604800
            },
            "pined": [
                {
                    "uri": "cloudreve://my/1"
                },
                {
                    "uri": "cloudreve://my/1/2"
                },
                {
                    "uri": "cloudreve://my/1/2/3/soft-delete"
                },
                "…（共 5 项）"
            ],
            "language": "en-US"
        },
        "token": {
            "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoiYWNjZXNzIiwic3ViIjoibHB1YSIsImV4cCI6MTc0NTY1NTU3OCwibmJmIjoxNzQ…（175 字符，已截断）",
            "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsInN1YiI6ImxwdWEiLCJleHAiOjE3NjEyMDM5NzgsIm5iZiI6MTc…（256 字符，已截断）",
            "access_expires": "2025-04-26T16:19:38.833494+08:00",
            "refresh_expires": "2025-10-23T15:19:38.833495+08:00"
        }
    },
    "msg": ""
}
```

</details>

<details><summary><code>200</code> 2FA required · json</summary>

> If 2FA is required, the 2FA session ID will be returned. You can use this ID to [Finish Login with 2FA](/finish-sign-in-with-2fa-289502780e0).

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "data": "1728791b-4e6a-4ac5-adf5-fa717a6b0919",
    "code": 203,
    "msg": ""
}
```

</details>


#### Finish sign-in with 2FA

```http
POST /session/token/2fa
```

- **分组**：Session / Token
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/finish-sign-in-with-2fa-289502780e0>
- **文档更新**：2026-01-31

> After [Password Login](/password-sign-in-289490586e0), if 2FA is required, this API is used to finish 2FA challenge and obtain a pair of token.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `opt` | string | 是 | One time passcode.；示例：`112233` |
| `session_id` | string | 是 | 2FA login session ID. |

<details><summary>请求示例 · Example</summary>

```json
{
    "opt": "112233",
    "session_id": "1ffd059c-17ea-40a8-8aef-70fd0307db82"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "user": {
            "id": "lpua",
            "email": "admin@cloudreve.org",
            "nickname": "Aaron Liu2",
            "status": "active",
            "avatar": "file",
            "created_at": "2023-08-06T19:21:59+08:00",
            "credit": 23000,
            "group": {
                "id": "z4u4",
                "name": "管理员",
                "permission": "/f8B",
                "direct_link_batch_size": 999,
                "trash_retention": 604800
            },
            "pined": [
                {
                    "uri": "cloudreve://my/1"
                },
                {
                    "uri": "cloudreve://my/1/2"
                },
                {
                    "uri": "cloudreve://my/1/2/3/soft-delete"
                },
                "…（共 5 项）"
            ],
            "language": "en-US"
        },
        "token": {
            "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoiYWNjZXNzIiwic3ViIjoibHB1YSIsImV4cCI6MTc0NTY1NTU3OCwibmJmIjoxNzQ…（175 字符，已截断）",
            "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsInN1YiI6ImxwdWEiLCJleHAiOjE3NjEyMDM5NzgsIm5iZiI6MTc…（256 字符，已截断）",
            "access_expires": "2025-04-26T16:19:38.833494+08:00",
            "refresh_expires": "2025-10-23T15:19:38.833495+08:00"
        }
    },
    "msg": ""
}
```

</details>


#### Refresh Token

```http
POST /session/token/refresh
```

- **分组**：Session / Token
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/refresh-token-289504601e0>
- **文档更新**：2026-01-31

> Refresh access token with a valid refresh token.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `refresh_token` | string | 是 | Refresh token.；示例：`eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsInN1YiI6ImxwdWEiLCJleHAiOjE3NjEyMDM5NzgsIm5iZiI6MTc0NTY1MTk3OCwic3RhdGVfaGFzaCI6Ikk1OCtSbmsrTHVpTkxBbjBqek9KNG45OUorV3hqL0pzbjJoRVYrUXBhelE9In0.Q2s75zxPVA3bzZyIIBau3TBvqSxIdzbiEmK1zCd-_zk` |

<details><summary>请求示例 · Example</summary>

```json
{
    "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsInN1YiI6ImxwdWEiLCJleHAiOjE3NjEyMDM5NzgsIm5iZiI6MTc…（256 字符，已截断）"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "data": {
        "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoiYWNjZXNzIiwic3ViIjoibHB1YSIsImV4cCI6MTc0NTY1NDMwOCwibmJmIjoxNzQ…（175 字符，已截断）",
        "access_expires": "2025-04-26T15:58:28.456762+08:00",
        "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsInN1YiI6ImxwdWEiLCJleHAiOjE3NjEyMDI3MDgsIm5iZiI6MTc…（256 字符，已截断）",
        "refresh_expires": "2025-10-23T14:58:28.456762+08:00"
    },
    "code": 0,
    "msg": ""
}
```

</details>


#### Sign out

```http
DELETE /session/token
```

- **分组**：Session / Token
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/sign-out-300210073e0>
- **文档更新**：2026-01-31

> Sign out current session and revoke the refresh token. All refresh tokens issued from the root token will be revoked. For SSO sign in sessions, this method also give the redirect URL from SSO side to sign out its session.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `refresh_token` | string | 是 | Refresh token.；示例：`eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsInN1YiI6ImxwdWEiLCJleHAiOjE3NjEyMDM5NzgsIm5iZiI6MTc0NTY1MTk3OCwic3RhdGVfaGFzaCI6Ikk1OCtSbmsrTHVpTkxBbjBqek9KNG45OUorV3hqL0pzbjJoRVYrUXBhelE9In0.Q2s75zxPVA3bzZyIIBau3TBvqSxIdzbiEmK1zCd-_zk` |

<details><summary>请求示例 · Example</summary>

```json
{
    "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsInN1YiI6ImxwdWEiLCJleHAiOjE3NjEyMDM5NzgsIm5iZiI6MTc…（256 字符，已截断）"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | string \| null | 是 | Can be a string value or null. If it's string, the value is the redirect URL to sign out 3rd SSO session. Client side should redirect user to this URL. |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "data": "https://kqyhaj.logto.app/oidc/session/end",
    "code": 0,
    "msg": ""
}
```

</details>


#### Prepare OpenID sign-in

```http
PUT /session/openid
```

- **分组**：Session / OpenID
- **标签**：认证可选、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/prepare-openid-sign-in-289505034e0>
- **文档更新**：2026-01-31

> Preapre a social connector sign in, can be used to sign in Cloudreve account, or link existing account with a social connector account.
> * For signing in with social connector, authorization is not required.
> * For account linking, authorization is required for a valid logged-in user.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `hint` | string \| null |  | Email of preferred 3rd party account. Only Logto supports it. |
| `linking` | boolean \| null |  | Whether this sign in is for linking existing account in Cloudreve. If `true`, a valid session is required. |
| `provider` | integer |  | OpenID provider type ID.；枚举：`0`, `1`, `2` |

<details><summary>请求示例 · Example</summary>

```json
{
    "hint": "user@example.com",
    "linking": true,
    "provider": 0
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | string | 是 | Redirect URL for the 3rd party sign in. |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": "https://kqyhaj.logto.app/oidc/auth?client_id=negu9t0i5imx005vfd9hs&code_challenge=tWQ6Q2M4Ejkt9gwURhyBVxrtT7gfnbxe59ia-J…（324 字符，已截断）",
    "msg": ""
}
```

</details>


#### Finish OpenID sign-in

```http
POST /session/openid
```

- **分组**：Session / OpenID
- **标签**：无需认证、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/finish-openid-sign-in-289511003e0>
- **文档更新**：2026-01-31

> After user sign in via the URL obtained from [Prepare OpenID Sign-in](/prepare-openid-sign-in-289505034e0), request this to notify Cloudreve the result.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | string | 是 | OAuth `code`, can be found in the redirected URL query string after user sign in complete.；示例：`uGPCFrT0hZYy4PfLloRyHhvejdkma95l` |
| `session_id` | string | 是 | Sign in session ID, can be found in the redirected URL query string `state`.；示例：`1728791b-4e6a-4ac5-adf5-fa717a6b0919` |
| `provider_id` | integer | 是 | OpenID provider type ID.；示例：`0` |

<details><summary>请求示例 · Example</summary>

```json
{
    "code": "uGPCFrT0hZYy4PfLloRyHhvejdkma95l",
    "session_id": "1728791b-4e6a-4ac5-adf5-fa717a6b0919",
    "provider_id": 0
}
```

</details>

**响应**

<details><summary><code>200</code> Success - Sign in account · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "data": {
        "user": {
            "id": "6JIo",
            "email": "Cassidy.Hagenes@gmail.com",
            "nickname": "Johnny Zhang",
            "created_at": "2023-08-06T19:21:59+08:00",
            "anonymous": true,
            "group": {
                "id": "1AI8",
                "name": "Admin",
                "permission": "/f8B",
                "direct_link_batch_size": 10,
                "trash_retention": 864000
            },
            "status": "active",
            "avatar": "file",
            "preferred_theme": "#131313",
            "credit": 98,
            "language": "en-US"
        },
        "token": {
            "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoiYWNjZXNzIiwic3ViIjoibHB1YSIsImV4cCI6MTc0NTY1NDMwOCwibmJmIjoxNzQ…（175 字符，已截断）",
            "access_expires": "2025-04-26T15:58:28.456762+08:00",
            "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsInN1YiI6ImxwdWEiLCJleHAiOjE3NjEyMDI3MDgsIm5iZiI6MTc…（256 字符，已截断）",
            "refresh_expires": "2025-10-23T14:58:28.456762+08:00"
        }
    },
    "code": 0,
    "msg": ""
}
```

</details>

<details><summary><code>200</code> Success - Link existing account · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Unlink OpenID

```http
DELETE /session/openid/{provider_id}
```

- **分组**：Session / OpenID
- **标签**：需要认证（Bearer Token）、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/unlink-openid-289512330e0>
- **文档更新**：2026-01-31

> Unlink an OpenID account from a Cloudreve account.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `provider_id` | integer | 是 |  | `0` |  |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Prepare Passkey sign-in

```http
PUT /session/authn
```

- **分组**：Session / Passkey
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/prepare-passkey-sign-in-289514622e0>
- **文档更新**：2026-01-31

> Prepare a Passkey login session.

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 | Response content |
| `data.session_id` | string | 是 | ID of the login session. |
| `data.options` | object | 是 | A `CredentialAssertion` object that can be used by browser to initiate a authentification. |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "data": {
        "options": {
            "publicKey": {
                "challenge": "FVcvX-tYVZYL24gsHj7mryaljQjcNeT8oVIK-vmLJZI",
                "timeout": 300000,
                "rpId": "127.0.0.1"
            }
        },
        "session_id": "47c10dd3-7e10-4950-95d5-483dbc9508e6"
    },
    "code": 0,
    "msg": ""
}
```

</details>


#### Finish Passkey sign-in

```http
POST /session/authn
```

- **分组**：Session / Passkey
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/finish-passkey-sign-in-289514893e0>
- **文档更新**：2026-01-31

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `response` | string | 是 | JSON encoded `AuthenticatorAttestationResponse` with additional fields, see example for details. |
| `session_id` | string | 是 | Passkey login session ID.；示例：`47c10dd3-7e10-4950-95d5-483dbc9508e6` |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "session_id": "1d3fedd6-5542-4345-803c-0e7e757fd7b7",
    "response": "{\"id\":\"hA0kDB_WS1GKXC9-O9Y5yQ\",\"type\":\"public-key\",\"rawId\":\"hA0kDB_WS1GKXC9-O9Y5yQ\",\"response\":{\"attestationObject\":\"\",\"…（524 字符，已截断）"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "session_id": "1d3fedd6-5542-4345-803c-0e7e757fd7b7",
    "response": "{\"id\":\"hA0kDB_WS1GKXC9-O9Y5yQ\",\"type\":\"public-key\",\"rawId\":\"hA0kDB_WS1GKXC9-O9Y5yQ\",\"response\":{\"attestationObject\":\"\",\"…（524 字符，已截断）"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "data": {
        "user": {
            "id": "6JIo",
            "email": "Josh_Fay@yahoo.com",
            "nickname": "Johnny Zhang",
            "created_at": "2023-08-06T19:21:59+08:00",
            "anonymous": false,
            "group": {
                "id": "1AI8",
                "name": "Admin",
                "permission": "/f8B",
                "direct_link_batch_size": 10,
                "trash_retention": 864000
            },
            "status": "manual_banned",
            "avatar": "file",
            "preferred_theme": "#131313",
            "credit": 9,
            "language": "en-US"
        },
        "token": {
            "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoiYWNjZXNzIiwic3ViIjoibHB1YSIsImV4cCI6MTc0NTY1NDMwOCwibmJmIjoxNzQ…（175 字符，已截断）",
            "access_expires": "2025-04-26T15:58:28.456762+08:00",
            "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsInN1YiI6ImxwdWEiLCJleHAiOjE3NjEyMDI3MDgsIm5iZiI6MTc…（256 字符，已截断）",
            "refresh_expires": "2025-10-23T14:58:28.456762+08:00"
        }
    },
    "code": 0,
    "msg": ""
}
```

</details>


#### Get OAuth app info

```http
GET /session/oauth/app/{app_id}
```

- **分组**：Session / OAuth
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/get-oauth-app-info-413493808e0>
- **文档更新**：2026-01-31

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `app_id` | string | 是 |  | `393a1839-f52e-498e-9972-e77cc2241eee` | ID of the OAuth client app. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `data.id` | string | 是 | ID of the OAuth client app.；示例：`393a1839-f52e-498e-9972-e77cc2241eee` |
| `data.name` | string | 是 | Display name of the OAuth client app, can be i18next keys.；示例：`application:oauth.desktop` |
| `data.icon` | string \| null |  | URL of the icon image.；示例：`/static/img/cloudreve.svg` |
| `data.consented_scopes` | array \| null |  | List of scopes current user already granted to this app. Only presented when requested as a authenticated user. |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "id": "393a1839-f52e-498e-9972-e77cc2241eee",
        "name": "application:oauth.desktop",
        "icon": "/static/img/cloudreve.svg",
        "consented_scopes": [
            "profile",
            "email",
            "openid",
            "…（共 8 项）"
        ]
    },
    "msg": ""
}
```

</details>


#### Exchange token

```http
POST /session/oauth/token
```

- **分组**：Session / OAuth
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/exchange-token-413494630e0>
- **文档更新**：2026-01-31

> Exchange a token pair with OAuth `code`.

**请求体** · `application/x-www-form-urlencoded`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `client_id` | string | 是 | ID of the OAuth client app. |
| `client_secret` | string | 是 | Client secret of the OAuth client app. |
| `grant_type` | string | 是 | Must be `authorization_code`.；示例：`authorization_code` |
| `code` | string | 是 | The value of `code` parameter in the redirect URL. |
| `code_verifier` | string \| null |  | The same `code_verifier` used to obtain the authorization code. Required if PKCE was used in the authorization code grant request. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `access_token` | string | 是 | Short lived access token, can be directly used to authenticate for all API calls.；示例：`eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoiYWNjZXNzIiwic3ViIjoibHB1YSIsImV4cCI6MTc0NTY1NDMwOCwibmJmIjoxNzQ1NjUwNzA4fQ.n2z8AY-A9GC-CymOsLSA8ruV3vYgNJd27MXRcm4bVu8` |
| `token_type` | string | 是 | Fixed value `Bearer`.；示例：`Bearer` |
| `expires_in` | integer | 是 | Seconds until the `access_token` expires.；示例：`3600` |
| `refresh_token_expires_in` | integer \| null |  | Seconds until the `refresh_token` expires.；示例：`7776000` |
| `refresh_token` | string \| null |  | Refresh token can be used to get new pair of `access_token` and `refresh_token`. This is only presented if `offline_access` scope is grantged.；示例：`eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsInN1YiI6ImxwdWEiLCJleHAiOjE3NjEyMDI3MDgsIm5iZiI6MTc0NTY1MDcwOCwic3RhdGVfaGFzaCI6Ikk1OCtSbmsrTHVpTkxBbjBqek9KNG45OUorV3hqL0pzbjJoRVYrUXBhelE9In0.KoechX6_A2NeVcfFAlHkRLk572hjPKepP0XWfbvBxZY` |
| `scope` | string | 是 | List of granted scopes, joined with blank spaces.；示例：`openid offline_access File.Read` |

```json
{
    "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoiYWNjZXNzIiwic3ViIjoibHB1YSIsImV4cCI6MTc0NTY1NDMwOCwibmJmIjoxNzQ…（175 字符，已截断）",
    "token_type": "Bearer",
    "expires_in": 3600,
    "refresh_token_expires_in": 7776000,
    "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsInN1YiI6ImxwdWEiLCJleHAiOjE3NjEyMDI3MDgsIm5iZiI6MTc…（256 字符，已截断）",
    "scope": "openid offline_access File.Read"
}
```

</details>


#### Revoke authorization

```http
DELETE /session/oauth/grant/{app_id}
```

- **分组**：Session / OAuth
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/revoke-authorization-413498891e0>
- **文档更新**：2026-01-31

> Revoked a granted OAuth authorization of the given app.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `app_id` | string | 是 |  | `393a1839-f52e-498e-9972-e77cc2241eee` | ID of the OAuth client app. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | string \| integer \| boolean \| array \| object \| number \| null | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "data": null,
    "code": 0
}
```

</details>


#### User info

```http
GET /session/oauth/userinfo
```

- **分组**：Session / OAuth
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/user-info-413499229e0>
- **文档更新**：2026-01-31

> OpenID compatiable userinfo endpoint. `open_id` scope is required.

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `sub` | string | 是 | ID of the user.；示例：`lpua` |
| `name` | string \| null |  | Display name of the user.；示例：`Aaron` |
| `preferred_username` | string \| null |  | Same as `name`.；示例：`Aaron` |
| `picture` | string \| null |  | URL of the profile picture.；示例：`https://demo.cloudreve.org/api/v4/user/avatar/lpra` |
| `updated_at` | integer \| null |  | Timestamp when the user is last updated. |
| `email` | string \| null |  | Emial of the user.；示例：`admin@cloudreve.org` |
| `email_verified` | boolean \| null |  | Do not use. This is always `true`. |

```json
{
    "sub": "lpua",
    "name": "Aaron",
    "preferred_username": "Aaron",
    "picture": "https://demo.cloudreve.org/api/v4/user/avatar/lpra",
    "updated_at": 0,
    "email": "admin@cloudreve.org",
    "email_verified": true
}
```

</details>


#### Prepare login

```http
GET /session/prepare
```

- **分组**：Session
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/prepare-login-289512825e0>
- **文档更新**：2026-01-31

> Query if a given is existed, and all possible login method for it. This method is not required to perform a sign in, it just provide more context for frontent UI.

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `email` | string | 是 |  | `example@cloudreve.org` | Account email. |

**请求体** · `none`

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 | Response content |
| `data.webauthn_enabled` | boolean |  | Whether this account can be logged in with Passkeys. |
| `data.sso_enabled` | boolean |  | Whether this account can be logged in with Logto. |
| `data.password_enabled` | boolean | 是 | Whether this account can be logged in with password. |
| `data.qq_enabled` | boolean |  | Whether this account can be logged in with Tencent QQ. |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "data": {
        "webauthn_enabled": true,
        "sso_enabled": false,
        "password_enabled": true,
        "qq_enabled": true
    },
    "code": 0,
    "msg": ""
}
```

</details>


### User

#### Prepare passkey registration

```http
PUT /user/authn
```

- **分组**：User / Passkey
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/prepare-passkey-registration-308300603e0>
- **文档更新**：2026-01-31

> Prepare to register a new passkey.

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `data.publicKey` | object | 是 | A [PublicKeyCredentialCreationOptions](https://www.w3.org/TR/webauthn/#dictionary-makecredentialoptions) object that can be used to invoke passkey registration from browser. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "publicKey": {
            "rp": {
                "name": "Cloudreve",
                "id": "localhost"
            },
            "user": {
                "name": "luke@skywalker.com",
                "displayName": "Luke Skywalker",
                "id": "Ym5Vbg"
            },
            "challenge": "TSMn9HYi5vCJasIbJYRwEgf4nHVzHU_ldZUzeySb5Uk",
            "pubKeyCredParams": [
                {
                    "type": "public-key",
                    "alg": -7
                },
                {
                    "type": "public-key",
                    "alg": -35
                },
                {
                    "type": "public-key",
                    "alg": -36
                },
                "…（共 10 项）"
            ],
            "timeout": 300000,
            "excludeCredentials": [
                {
                    "type": "public-key",
                    "id": "-l161nXQn7juNPvQ8dlkbQ"
                }
            ],
            "authenticatorSelection": {
                "requireResidentKey": true,
                "userVerification": "preferred"
            }
        }
    },
    "msg": ""
}
```

</details>


#### Finish passkey registration

```http
POST /user/authn
```

- **分组**：User / Passkey
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/finish-passkey-registration-308306602e0>
- **文档更新**：2026-01-31

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `response` | string | 是 | JSON encoded CredentialCreationResponse with additional fields, see example for details. |
| `u` | string | 是 | Name of the passkey. Available placeholders:<br>- `{os}`: OS name parsed from `ua`;<br>- `{browser}`: Browser name parsed from `ua`; |
| `ua` | string | 是 | Client user agent. |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "response": "{\"id\":\"7urNE_WTQSGqA06D0w-1Xw\",\"type\":\"public-key\",\"rawId\":\"7urNE_WTQSGqA06D0w-1Xw\",\"response\":{\"attestationObject\":\"o2N…（561 字符，已截断）",
    "name": "{browser} on {os}",
    "ua": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "response": "{\"id\":\"7urNE_WTQSGqA06D0w-1Xw\",\"type\":\"public-key\",\"rawId\":\"7urNE_WTQSGqA06D0w-1Xw\",\"response\":{\"attestationObject\":\"o2N…（561 字符，已截断）",
    "name": "{browser} on {os}",
    "ua": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "id": "7urNE/WTQSGqA06D0w+1Xw==",
        "name": "Chrome on Mac OS X",
        "created_at": "2025-06-13T10:43:09.929001+08:00"
    },
    "msg": ""
}
```

</details>


#### Delete passkey

```http
DELETE /user/authn
```

- **分组**：User / Passkey
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/delete-passkey-308310960e0>
- **文档更新**：2026-01-31

> Delete a registered passkey by ID.

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `id` | string |  |  | `7urNE/WTQSGqA06D0w+1Xw==` | ID |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### List available storage policies

```http
GET /user/setting/policies
```

- **分组**：User / Setting
- **标签**：需要认证（Bearer Token）、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/list-available-storage-policies-308312707e0>
- **文档更新**：2026-01-31

> List available storage policies for authenticated user.

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | array \| null | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": [
        {
            "id": "B1Fy",
            "name": "Minio",
            "type": "s3",
            "max_size": 0
        },
        {
            "id": "mqHp",
            "name": "Cloudflare R2",
            "type": "s3",
            "max_size": 0
        },
        {
            "id": "0dsD",
            "name": "Google Cloud Storage",
            "type": "s3",
            "max_size": 0
        },
        "…（共 4 项）"
    ],
    "msg": ""
}
```

</details>


#### List available nodes

```http
GET /user/setting/nodes
```

- **分组**：User / Setting
- **标签**：需要认证（Bearer Token）、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/list-available-nodes-308315715e0>
- **文档更新**：2026-01-31

> List available nodes assigned to authenticated user.

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | array \| null | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": [
        {
            "id": "m9uO",
            "name": "remote",
            "type": "slave",
            "capabilities": "Hg=="
        },
        {
            "id": "xmhb",
            "name": "Master",
            "type": "master",
            "capabilities": "Hg=="
        },
        {
            "id": "OJSr",
            "name": "slave-nginxs",
            "type": "slave",
            "capabilities": "AA=="
        },
        "…（共 4 项）"
    ],
    "msg": ""
}
```

</details>


#### Get preferences

```http
GET /user/setting
```

- **分组**：User / Setting
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/get-preferences-308319497e0>
- **文档更新**：2026-01-31

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object \| null | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "open_id": [
            {
                "provider": 0,
                "linked_at": "2025-04-10T20:04:19+08:00"
            }
        ],
        "version_retention_enabled": true,
        "version_retention_max": 5,
        "passwordless": false,
        "two_fa_enabled": false,
        "passkeys": [
            {
                "id": "oQK4yEBXSeONnJJLN+GMkA==",
                "name": "Chrome on Mac OS X",
                "used_at": "2025-05-23T16:43:29+08:00",
                "created_at": "2025-05-23T16:43:10+08:00"
            }
        ],
        "login_activity": [
            {
                "created_at": "2025-06-12T09:24:19+08:00",
                "ip": "::1",
                "browser": "Safari",
                "device": "Mac",
                "os": "Mac OS X",
                "login_with": "",
                "open_id_provider": 0,
                "success": true,
                "webdav": false
            },
            {
                "created_at": "2025-04-01T16:46:16+08:00",
                "ip": "::1",
                "browser": "Chrome",
                "device": "Mac",
                "os": "Mac OS X",
                "login_with": "",
                "open_id_provider": 0,
                "success": false,
                "webdav": false
            }
        ],
        "storage_packs": [
            {
                "name": "Unlimited Storage",
                "active_since": "2025-03-20T17:52:20+08:00",
                "expire_at": "2026-03-20T17:52:20+08:00",
                "size": 214748364800
            }
        ],
        "credit": 24600,
        "disable_view_sync": false
    },
    "msg": ""
}
```

</details>


#### Prepare enabling 2FA

```http
GET /user/setting/2fa
```

- **分组**：User / Setting
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/prepare-enabling-2fa-308379967e0>
- **文档更新**：2026-01-31

> Before enabling 2FA, use this method to get a TOTP secret for generating QR Code.

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | string | 是 | TOTP secret. |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": "CU7426PR4ZPLFLBNHC6IEGOODB3KT5WD",
    "msg": ""
}
```

</details>


#### Update preference setting

```http
PATCH /user/setting
```

- **分组**：User / Setting
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/update-preference-setting-308365129e0>
- **文档更新**：2026-01-31

> Only non-null fields in request body will be updated.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `nick` | string \| null |  | Display name.；默认/约束：长度 ≥ 1 长度 ≤ 255；示例：`Aaron Liu` |
| `group_expires` | boolean \| null |  | Set this to `true` to manually cancel membership before expiration. Only appliable to Pro edition. |
| `language` | string \| null |  | Preferred UI and Email language.；示例：`zh-CN` |
| `preferred_theme` | string \| null |  | Set preferred theme color. Available options can be get from [Get site settings](./get-site-settings-289489676e0).；示例：`#1976d2` |
| `version_retention_enabled` | boolean \| null |  | Whether file version retention is enabled. |
| `version_retention_ext` | array \| null |  | List of file extensions enabling file version retention. For null or empty list, all extensions are enabled. |
| `version_retention_max` | integer \| null |  | Max preserved version. For value `0`, all version will be preserved. |
| `current_password` | string \| null |  | Current user password, required for updating password. |
| `new_password` | string \| null |  | New password. If set, `current_password` is required.；默认/约束：长度 ≥ 6 长度 ≤ 128 |
| `two_fa_enabled` | boolean \| null |  | Whether 2FA is enabled. |
| `two_fa_code` | string \| null |  | Required if `two_fa_enabled` is not `null`.<br>If `two_fa_enabled` is `true`, this is the 6-digts code for the [new 2FA secret](./prepare-enabling-2fa-308379967e0).<br>If two_fa_enabled` is `false`, this is the 6-digts code for current enabled secret. |
| `disable_view_sync` | boolean \| null |  | Whether explorer view setting sync is disabled. |
| `share_links_in_profile` | string \| null |  | 枚举：`[Empty string]`, `all_share`, `hide_share` |

<details><summary>请求示例 · Example</summary>

```json
{
    "nick": "Aaron Liu",
    "group_expires": true,
    "language": "zh-CN",
    "preferred_theme": "#1976d2",
    "version_retention_enabled": true,
    "version_retention_ext": [
        "string"
    ],
    "version_retention_max": 0,
    "current_password": "string",
    "new_password": "string",
    "two_fa_enabled": true,
    "two_fa_code": "string",
    "disable_view_sync": true,
    "share_links_in_profile": "[Empty string]"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Update profile pricture

```http
PUT /user/setting/avatar
```

- **分组**：User / Setting
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/update-profile-pricture-308364709e0>
- **文档更新**：2026-01-31

> Behaviour of this method depends on the request body:
> 
> * If requerst body is empty, the user profile pciture will set to using Gravatar.
> * If request body is not empty, and `Content-Length` > `0`, the body will be parsed as image file, and used as the new profile picture.

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Sign up

```http
POST /user
```

- **分组**：User
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/sign-up-289517607e0>
- **文档更新**：2026-01-31

> Create a new account from given email and password.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `email` | string | 是 | Account email.；示例：`example@cloudreve.org` |
| `password` | string | 是 | Account password.；默认/约束：长度 ≥ 6 长度 ≤ 64；示例：`P@ssw0rd` |
| `language` | string |  | Primary UI and Email language code, should be a registered language in [i18n.ts](https://github.com/cloudreve/frontend/blob/master/src/i18n.ts#L44).；示例：`en-US` |

<details><summary>请求示例 · Example</summary>

```json
{
    "email": "example@cloudreve.org",
    "password": "P@ssw0rd",
    "language": "en-US",
    "captcha": "z3ds",
    "ticket": "4qXv7KmbYajJ0yFDKcmJ"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "data": {
        "id": "6JIo",
        "email": "Grover30@hotmail.com",
        "nickname": "Johnny Zhang",
        "created_at": "2023-08-06T19:21:59+08:00",
        "anonymous": null,
        "group": {
            "id": "1AI8",
            "name": "Admin",
            "permission": "/f8B",
            "direct_link_batch_size": 10,
            "trash_retention": 864000
        },
        "status": "inactive",
        "avatar": "file",
        "preferred_theme": "#131313",
        "credit": 8,
        "language": "en-US"
    },
    "code": 0,
    "msg": ""
}
```

</details>

<details><summary><code>200</code> Email activation required · json</summary>

> This response is returned if email activication is required to finish sign in.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 203,
    "msg": ""
}
```

</details>


#### Send reset password email

```http
POST /user/reset
```

- **分组**：User
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/send-reset-password-email-289518969e0>
- **文档更新**：2026-01-31

> Send a email for an existing account to reset the password.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `email` | string | 是 | Account ematil.；示例：`example@cloudreve.org` |

<details><summary>请求示例 · Example</summary>

```json
{
    "captcha": "z3ds",
    "ticket": "4qXv7KmbYajJ0yFDKcmJ",
    "email": "example@cloudreve.org"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Reset password via temp link

```http
PATCH /user/reset/{user_id}
```

- **分组**：User
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/reset-password-via-temp-link-289518847e0>
- **文档更新**：2026-01-31

> Reset account password using the `secret` included in the temp URl from the Email sent by [Send reset password email](/send-reset-password-email-289518969e0).

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `user_id` | string | 是 |  | `lpua` |  |

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `password` | string | 是 | New password.；默认/约束：长度 ≥ 6 长度 ≤ 64；示例：`P@ssw0rd` |
| `secret` | string | 是 | Value can be retrieved from the temp url in the email.；示例：`XR3EdrZXoi5jDAXJUt9yLn85WWMYmmhK` |

<details><summary>请求示例 · Example</summary>

```json
{
    "password": "P@ssw0rd",
    "secret": "XR3EdrZXoi5jDAXJUt9yLn85WWMYmmhK"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "data": {
        "id": "6JIo",
        "email": "Randall63@gmail.com",
        "nickname": "Johnny Zhang",
        "created_at": "2023-08-06T19:21:59+08:00",
        "anonymous": null,
        "group": {
            "id": "1AI8",
            "name": "Admin",
            "permission": "/f8B",
            "direct_link_batch_size": 10,
            "trash_retention": 864000
        },
        "status": "manual_banned",
        "avatar": "file",
        "preferred_theme": "#131313",
        "credit": 69,
        "language": "en-US"
    },
    "code": 0,
    "msg": ""
}
```

</details>


#### Get profile picture

```http
GET /user/avatar/{user_id}
```

- **分组**：User
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/get-profile-picture-289548561e0>
- **文档更新**：2026-01-31

> Get given user's profile pciture, can be used as `src` for `img` tag directly, since it outputs the raw picture instead of standard Cloudreve's JSON response structure.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `user_id` | string | 是 |  | `lpua` | ID of the user. |

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `nocache` | boolean |  |  | `true` | Force `Cache-Control` header to be `nocache` to disable cache. |

**响应**

<details><summary><code>200</code> User have uploaded profile picture · binary</summary>

> The response body is the content of the image file.

</details>

<details><summary><code>301</code> Found · noContent</summary>

</details>

<details><summary><code>404</code> No profile picture · noContent</summary>

> No profile picute is set, should fallback to default placeholder.

</details>


#### Get user

```http
GET /user/info/{user_id}
```

- **分组**：User
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/get-user-289548981e0>
- **文档更新**：2026-01-31

> Get user by ID. Authorization is optional, but `email` field will be redacted for anonymous request.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `user_id` | string | 是 |  | `Nru9` | User ID. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "data": {
        "id": "6JIo",
        "email": "Estevan92@gmail.com",
        "nickname": "Johnny Zhang",
        "created_at": "2023-08-06T19:21:59+08:00",
        "group": {
            "id": "1AI8",
            "name": "Admin"
        }
    },
    "code": 0,
    "msg": ""
}
```

</details>


#### List user's share links

```http
GET /user/shares/{user-id}
```

- **分组**：User
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/list-users-share-links-289873723e0>
- **文档更新**：2026-01-31

> List public share links created by the given user.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `user-id` | string | 是 |  | `lpua` | ID of the user. |

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `page_size` | integer | 是 | ≥ 10 ≤ 100 | `10` | Page size. |
| `order_by` | string |  | `id` |  | Field name for ordering. |
| `order_direction` | string |  | `asc` | `asc` |  |
| `next_page_token` | string |  |  |  | Token for requesting next page. Empty value means requesting the first page. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "shares": [
            {
                "id": "VoMFL",
                "name": "BrNJdjbgi1mvqBf7zycSCskw6ky8nle0",
                "visited": 1,
                "unlocked": true,
                "source_type": 1,
                "owner": {
                    "id": "lpua",
                    "email": "admin@cloudreve.org",
                    "nickname": "Aaron Liu2",
                    "avatar": "file",
                    "created_at": "2023-08-06T19:21:59+08:00"
                },
                "created_at": "2025-04-27T16:12:13+08:00",
                "expired": false,
                "url": "http://localhost:5173/s/VoMFL/2rje2bdj",
                "permission_setting": {
                    "same_group": null,
                    "everyone": "AQ==",
                    "other": null,
                    "anonymous": "AQ==",
                    "group_explicit": {},
                    "user_explicit": {}
                },
                "is_private": true,
                "password": "2rje2bdj"
            },
            {
                "id": "KDVIn",
                "name": "使用协议.txt",
                "visited": 6,
                "downloaded": 2,
                "price": 1000,
                "unlocked": true,
                "source_type": 0,
                "owner": {
                    "id": "lpua",
                    "email": "admin@cloudreve.org",
                    "nickname": "Aaron Liu2",
                    "avatar": "file",
                    "created_at": "2023-08-06T19:21:59+08:00"
                },
                "created_at": "2025-04-22T17:12:52+08:00",
                "expired": false,
                "url": "http://localhost:5173/s/KDVIn",
                "permission_setting": {
                    "same_group": null,
                    "everyone": "AQ==",
                    "other": null,
                    "anonymous": "AQ==",
                    "group_explicit": {},
                    "user_explicit": {}
                }
            }
        ],
        "pagination": {
            "page": 0,
            "page_size": 50,
            "is_cursor": true,
            "next_token": "eyJpZCI6Im1LTmxTRCJ9"
        }
    },
    "msg": ""
}
```

</details>


#### Get storage capacity

```http
GET /user/capacity
```

- **分组**：User
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/get-storage-capacity-307902845e0>
- **文档更新**：2026-01-31

> Get storage capacity summary for authenticated user.

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object \| null | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "total": 3702272294912,
        "used": 7946323095,
        "storage_pack_total": 1503249039360
    },
    "msg": ""
}
```

</details>


#### Search user

```http
GET /user/search
```

- **分组**：User
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/search-user-307905893e0>
- **文档更新**：2026-01-31

> Search other users by display name of email.

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `keyword` | string | 是 | 长度 ≥ 2 | `Aaron` | Search keyword, can be part of display name or email. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | array \| null | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": [
        {
            "id": "lpua",
            "email": "admin@cloudreve.org",
            "nickname": "Aaron Liu",
            "avatar": "file",
            "created_at": "2023-08-06T19:21:59+08:00",
            "group": {
                "id": "z4u4",
                "name": "管理员"
            }
        },
        {
            "id": "gymfz",
            "email": "a1e4b09e-8332-44a2-8c2e-de95b1ead741@openid.unmanaged",
            "nickname": "Aaron Liu",
            "created_at": "2025-02-08T13:57:26+08:00",
            "group": {
                "id": "1AI8",
                "name": "User"
            }
        }
    ],
    "msg": ""
}
```

</details>


#### List credit changes

```http
GET /user/creditChanges
```

- **分组**：User
- **标签**：需要认证（Bearer Token）、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/list-credit-changes-308382673e0>
- **文档更新**：2026-01-31

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `page_size` | number | 是 | ≥ 10 | `50` | Page size. |
| `order_direction` | string |  | `asc` | `asc` |  |
| `next_page_token` | string |  |  |  | Token for requesting next page. Empty value means requesting the first page. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `data.pagination` | object | 是 |  |
| `data.pagination.page` | integer | 是 | Current page starting from `0`, only applied to offset pagination.；示例：`1` |
| `data.pagination.page_size` | integer | 是 | Maximum items included in one page.；示例：`50` |
| `data.pagination.next_token` | string | 是 | Token used to request the next page in cursor pagination.；示例：`eyJpZCI6Inh4cUR1QSJ9` |
| `data.pagination.is_cursor` | boolean |  | Whether the response is using cursor pagination. |
| `data.changes` | array&lt;object&gt; | 是 |  |
| `data.changes[*].changed_at` | string | 是 | Datetime when the event occurs.；示例：`2025-05-08T18:28:46+08:00` |
| `data.changes[*].diff` | integer | 是 | Credit changed.；示例：`-800` |
| `data.changes[*].reason` | string | 是 | Reason of the change.；示例：`share_purchased` |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "pagination": {
            "page": 0,
            "page_size": 10,
            "next_token": "eyJpZCI6InFLT3doNyJ9",
            "is_cursor": true
        },
        "changes": [
            {
                "changed_at": "2025-05-08T18:28:46+08:00",
                "diff": 800,
                "reason": "share_purchased"
            },
            {
                "changed_at": "2025-04-27T09:55:43+08:00",
                "diff": 800,
                "reason": "share_purchased"
            },
            {
                "changed_at": "2025-03-20T17:52:20+08:00",
                "diff": -300,
                "reason": "pay"
            },
            "…（共 4 项）"
        ]
    },
    "msg": ""
}
```

</details>


#### List payments

```http
GET /user/payments
```

- **分组**：User
- **标签**：需要认证（Bearer Token）、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/list-payments-308383051e0>
- **文档更新**：2026-01-31

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `page_size` | number | 是 | ≥ 10 | `50` | Page size. |
| `order_direction` | string |  | `asc` | `asc` |  |
| `next_page_token` | string |  |  |  | Token for requesting next page. Empty value means requesting the first page. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object \| null | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "pagination": {
            "page": 0,
            "page_size": 10,
            "is_cursor": true
        },
        "payments": [
            {
                "id": "3YwCL",
                "trade_no": "20250323225706001174243874",
                "name": "Points",
                "status": "created",
                "qyt": 1000,
                "price_unit": 1,
                "price_id": "CNY",
                "price_mark": "¥",
                "price_one_unit": 100,
                "created_at": "2025-03-23T22:57:07+08:00",
                "updated_at": "2025-03-23T22:57:07+08:00",
                "product_type": 4
            },
            {
                "id": "op5Fn",
                "trade_no": "20250311111124004538711012",
                "name": "Points",
                "status": "fulfilled",
                "qyt": 100,
                "price_unit": 1,
                "price_id": "CNY",
                "price_mark": "¥",
                "price_one_unit": 100,
                "created_at": "2025-03-11T11:11:25+08:00",
                "updated_at": "2025-03-11T11:14:05+08:00",
                "product_type": 4
            },
            {
                "id": "12pHb",
                "trade_no": "20241206103237001943356169",
                "name": "Basic Storage",
                "status": "created",
                "qyt": 1,
                "price_unit": 500,
                "price_id": "CNY",
                "price_mark": "¥",
                "price_one_unit": 100,
                "created_at": "2024-12-06T10:32:39+08:00",
                "updated_at": "2024-12-06T10:32:39+08:00",
                "product_type": 3
            }
        ]
    },
    "msg": ""
}
```

</details>


### Callback

#### Complete OBS upload

```http
POST /callback/obs/{session_id}/{key}
```

- **分组**：Callback
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/complete-obs-upload-295177687e0>
- **文档更新**：2026-01-31

> Notify Cloudreve that a file is uploaded into Huawei OBS.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `session_id` | string | 是 |  | `28563a9-d4f5-4e83-ad1d-dff877762d89` | ID of the upload session. |
| `key` | string | 是 |  | `EuVaIPr3hhlQPK6vYJ2lv9wQaMP05H22` | Key of the complete upload URL. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Complete OneDrive upload

```http
POST /callback/onedrive/{session_id}/{key}
```

- **分组**：Callback
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/complete-onedrive-upload-295173813e0>
- **文档更新**：2026-01-31

> Notify Cloudreve that a file is uploaded into OneDrive.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `session_id` | string | 是 |  | `28563a9-d4f5-4e83-ad1d-dff877762d89` | ID of the upload session. |
| `key` | string | 是 |  | `EuVaIPr3hhlQPK6vYJ2lv9wQaMP05H22` | Key of the complete upload URL. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Complete COS upload

```http
GET /callback/cos/{session_id}/{key}
```

- **分组**：Callback
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/complete-cos-upload-295177009e0>
- **文档更新**：2026-01-31

> Notify Cloudreve that a file is uploaded into Tencent COS.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `session_id` | string | 是 |  | `28563a9-d4f5-4e83-ad1d-dff877762d89` | ID of the upload session. |
| `key` | string | 是 |  | `EuVaIPr3hhlQPK6vYJ2lv9wQaMP05H22` | Key of the complete upload URL. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Complete S3 upload

```http
GET /callback/s3/{session_id}/{key}
```

- **分组**：Callback
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/complete-s3-upload-295177181e0>
- **文档更新**：2026-01-31

> Notify Cloudreve that a file is uploaded into S3.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `session_id` | string | 是 |  | `28563a9-d4f5-4e83-ad1d-dff877762d89` | ID of the upload session. |
| `key` | string | 是 |  | `EuVaIPr3hhlQPK6vYJ2lv9wQaMP05H22` | Key of the complete upload URL. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


### Workflow

#### Create remote download

```http
POST /workflow/download
```

- **分组**：Workflow / Remote Download
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/create-remote-download-298183492e0>
- **文档更新**：2026-01-31

> Create a remote download task.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `dst` | string | 是 | URI of the destination folder. |
| `src_file` | string |  | URI of the source torrent file. If this field is empty, `src` is required. |
| `src` | array&lt;string&gt; |  | List of URL to be download. Can be HTTP or magnet link, depending on the configured downloader. If this field is empty, `src_file` is required. |
| `preferred_node_id` | string |  | ID of preferred node to process |

<details><summary>请求示例 · Download from existing torrent file</summary>

```json
{
    "src_file": "cloudreve://my/big-buck-bunny_202112_archive.torrent",
    "dst": "cloudreve://my",
    "preferred_node_id": "m9uO"
}
```

</details>

<details><summary>请求示例 · Download from URL</summary>

```json
{
    "dst": "cloudreve://my",
    "src": [
        "https://github.com/cloudreve/Cloudreve/releases/download/4.0.0-beta.11/cloudreve_4.0.0-beta.11_darwin_amd64.tar.gz",
        "https://github.com/cloudreve/Cloudreve/releases/download/4.0.0-beta.11/cloudreve_4.0.0-beta.11_darwin_arm64.tar.gz"
    ],
    "preferred_node_id": "m9uO"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "src_file": "cloudreve://my/big-buck-bunny_202112_archive.torrent",
    "dst": "cloudreve://my",
    "preferred_node_id": "m9uO"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | array&lt;object&gt; | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |

```json
{
    "code": 0,
    "data": [
        {
            "created_at": "2025-05-20T13:27:36.003255+08:00",
            "updated_at": "2025-05-20T13:27:36.003255+08:00",
            "id": "agr0hj",
            "status": "queued",
            "type": "remote_download",
            "summary": {
                "props": {
                    "download": null,
                    "dst": "cloudreve://my",
                    "failed": 0,
                    "src": "",
                    "src_str": "https://github.com/cloudreve/Cloudreve/releases/download/4.0.0-beta.11/cloudreve_4.0.0-beta.11_darwin_amd64.tar.gz"
                }
            }
        }
    ],
    "msg": ""
}
```

</details>


#### Select files to download

```http
PATCH /workflow/download/{task_id}
```

- **分组**：Workflow / Remote Download
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/select-files-to-download-298203346e0>
- **文档更新**：2026-01-31

> Select/Unselect specific files in a bittorrent download task. This method only works for ongoing remote download tasks. For files not included in the request, their download behaviour is unchanged.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `task_id` | string | 是 |  | `jAMaCN` | ID of the remote download tasks. |

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `files` | array&lt;object&gt; | 是 | List of files to change. |
| `files[*].index` | integer | 是 | Index of the file in file list of the task props. |
| `files[*].download` | boolean |  | Whether to download this file. |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "files": [
        {
            "index": 7,
            "download": false
        },
        {
            "index": 8,
            "download": false
        }
    ]
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "files": [
        {
            "index": 7,
            "download": false
        },
        {
            "index": 8,
            "download": false
        }
    ]
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Cancel task

```http
DELETE /workflow/download/{task_id}
```

- **分组**：Workflow / Remote Download
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/cancel-task-298207383e0>
- **文档更新**：2026-01-31

> Cancel given remote download task. This method only applies to ongoing remote downlaod tasks.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `task_id` | string | 是 |  | `jAMaCN` | ID of the remote download tasks. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### List tasks

```http
GET /workflow
```

- **分组**：Workflow
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/list-tasks-295188637e0>
- **文档更新**：2026-01-31

> List all background tasks triggered by current authenticated user.

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `page_size` | integer | 是 | ≥ 10 ≤ 100 | `20` |  |
| `category` | string | 是 |  | `general` | Select which category of tasks to list. |
| `next_page_token` | string |  |  |  | Token for requesting next page. Empty value means requesting the first page. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "tasks": [
            {
                "created_at": "2025-04-26T09:57:59+08:00",
                "updated_at": "2025-04-26T09:58:30+08:00",
                "id": "W6AmTK",
                "status": "completed",
                "type": "relocate",
                "summary": {
                    "phase": "finish",
                    "props": {
                        "dst_policy_id": "VecA",
                        "failed": 0,
                        "src_multiple": [
                            "cloudreve://my/1/cloudreve_4.0.0-beta.6_darwin_arm64.tar.gz"
                        ]
                    }
                },
                "duration": 19806,
                "resume_time": 1745632709
            },
            {
                "created_at": "2025-03-16T21:17:50+08:00",
                "updated_at": "2025-03-16T21:18:18+08:00",
                "id": "WqV7iK",
                "status": "completed",
                "type": "create_archive",
                "node": {
                    "id": "xmhb",
                    "name": "Master",
                    "type": "master",
                    "capabilities": "Hg=="
                },
                "summary": {
                    "phase": "upload_archive",
                    "props": {
                        "dst": "cloudreve://my/1/archive2.zip",
                        "failed": 1,
                        "src_multiple": [
                            "cloudreve://my/1/ad"
                        ]
                    }
                },
                "duration": 65,
                "resume_time": 1742131087
            },
            {
                "created_at": "2025-03-16T20:06:18+08:00",
                "updated_at": "2025-03-16T20:06:19+08:00",
                "id": "5EgBfy",
                "status": "error",
                "type": "extract_archive",
                "node": {
                    "id": "xmhb",
                    "name": "Master",
                    "type": "master",
                    "capabilities": "Hg=="
                },
                "summary": {
                    "props": {
                        "dst": "cloudreve://my/0/1/2/3/4/5/6/7/8/9/Q3%E5%A4%B4%E8%84%91%E9%A3%8E%E6%9A%B4",
                        "src": "cloudreve://my/0/1/2/3/4/5/6/7/8/9/Q3%E5%A4%B4%E8%84%91%E9%A3%8E%E6%9A%B4/archive2.zip"
                    }
                },
                "error": "file size 22693848 exceeds the limit 10485760 (non-retryable error)",
                "duration": 13
            }
        ],
        "pagination": {
            "page": 0,
            "page_size": 25,
            "is_cursor": true
        }
    },
    "msg": ""
}
```

```json
{
    "code": 0,
    "data": {
        "tasks": [
            {
                "created_at": "2025-05-15T10:15:09+08:00",
                "updated_at": "2025-05-15T10:17:11+08:00",
                "id": "WmN7cK",
                "status": "completed",
                "type": "remote_download",
                "node": {
                    "id": "xmhb",
                    "name": "Master",
                    "type": "master",
                    "capabilities": "Hg=="
                },
                "summary": {
                    "phase": "seeding",
                    "props": {
                        "download": {
                            "name": "big-buck-bunny-4k-60fps",
                            "state": "completed",
                            "total": 1318600621,
                            "downloaded": 1318600621,
                            "download_speed": 0,
                            "uploaded": 0,
                            "upload_speed": 0,
                            "hash": "6120ed078e587fb0ffd42e6dafee2c1a767a4a3d",
                            "files": [
                                {
                                    "index": 1,
                                    "name": "big-buck-bunny-4k-60fps/BigBuckBunny4k60fps.ia.mp4",
                                    "size": 645345252,
                                    "progress": 1,
                                    "selected": true
                                },
                                {
                                    "index": 2,
                                    "name": "big-buck-bunny-4k-60fps/BigBuckBunny4k60fps.mp4",
                                    "size": 673223862,
                                    "progress": 1,
                                    "selected": true
                                },
                                {
                                    "index": 3,
                                    "name": "big-buck-bunny-4k-60fps/__ia_thumb.jpg",
                                    "size": 10111,
                                    "progress": 1,
                                    "selected": true
                                },
                                "…（共 5 项）"
                            ],
                            "pieces": "f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/…（212 字符，已截断）",
                            "num_pieces": 1258
                        },
                        "dst": "cloudreve://my/Inspirations",
                        "failed": 0,
                        "src": "cloudreve://my/Inspirations/big-buck-bunny-4k-60fps_archive.torrent",
                        "src_str": ""
                    }
                },
                "duration": 2012,
                "resume_time": 1747275371
            },
            {
                "created_at": "2025-05-13T14:30:40+08:00",
                "updated_at": "2025-05-13T14:32:12+08:00",
                "id": "jA6XFN",
                "status": "completed",
                "type": "remote_download",
                "node": {
                    "id": "xmhb",
                    "name": "Master",
                    "type": "master",
                    "capabilities": "Hg=="
                },
                "summary": {
                    "phase": "seeding",
                    "props": {
                        "download": {
                            "name": "test_folder",
                            "state": "completed",
                            "total": 19296724,
                            "downloaded": 19296724,
                            "download_speed": 0,
                            "uploaded": 0,
                            "upload_speed": 0,
                            "hash": "d984f67af9917b214cd8b6048ab5624c7df6a07a",
                            "files": [
                                {
                                    "index": 1,
                                    "name": "test_folder/images/LOC_Main_Reading_Room_Highsmith.jpg",
                                    "size": 17614527,
                                    "progress": 1,
                                    "selected": true
                                },
                                {
                                    "index": 2,
                                    "name": "test_folder/images/melk-abbey-library.jpg",
                                    "size": 1682177,
                                    "progress": 1,
                                    "selected": true
                                },
                                {
                                    "index": 3,
                                    "name": "test_folder/README",
                                    "size": 20,
                                    "progress": 1,
                                    "selected": true
                                }
                            ],
                            "pieces": "f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f38=",
                            "num_pieces": 589
                        },
                        "dst": "cloudreve://my/Inspirations",
                        "failed": 0,
                        "src": "cloudreve://my/Inspirations/test_folder-d984f67af9917b214cd8b6048ab5624c7df6a07a%20(2).torrent",
                        "src_str": ""
                    }
                },
                "duration": 9476,
                "resume_time": 1747117872
            },
            {
                "created_at": "2025-04-27T10:07:49+08:00",
                "updated_at": "2025-04-27T10:11:20+08:00",
                "id": "yAdZI3",
                "status": "completed",
                "type": "remote_download",
                "node": {
                    "id": "xmhb",
                    "name": "Master",
                    "type": "master",
                    "capabilities": "Hg=="
                },
                "summary": {
                    "phase": "seeding",
                    "props": {
                        "download": {
                            "name": "[Flugel] Futoku No Guild",
                            "state": "seeding",
                            "total": 483393536,
                            "downloaded": 483393536,
                            "download_speed": 0,
                            "uploaded": 0,
                            "upload_speed": 0,
                            "hash": "7c005f3554b6ac34784b9d6df16a9b3b48785d56",
                            "files": [
                                {
                                    "index": 1,
                                    "name": "[Flugel] Futoku No Guild/Futoku no Guild - 01.mkv",
                                    "size": 482972293,
                                    "progress": 1,
                                    "selected": true
                                },
                                {
                                    "index": 2,
                                    "name": "[Flugel] Futoku No Guild/Futoku no Guild - 02.mkv",
                                    "size": 479667444,
                                    "progress": 0.02711077260436295,
                                    "selected": false
                                },
                                {
                                    "index": 3,
                                    "name": "[Flugel] Futoku No Guild/Futoku no Guild - 03.mkv",
                                    "size": 457062521,
                                    "progress": 0.018353305323846495,
                                    "selected": false
                                },
                                "…（共 12 项）"
                            ],
                            "pieces": "f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/f39/fwAAAAAAAAAAfwAAAAAEIABAAAQAAAAQAAAAAAAAAAAA…（856 字符，已截断）",
                            "num_pieces": 5131
                        },
                        "dst": "cloudreve://my/Inspirations",
                        "failed": 0,
                        "src": "",
                        "src_str": "magnet:?xt=urn:btih:7c005f3554b6ac34784b9d6df16a9b3b48785d56&dn=%5BTinosoft%5D%20Futoku%20no%20Guild%20%5BBD%201080p%20H…（399 字符，已截断）"
                    }
                },
                "duration": 53757,
                "resume_time": 1745719775
            }
        ],
        "pagination": {
            "page": 0,
            "page_size": 25,
            "is_cursor": true
        }
    },
    "msg": ""
}
```

```json
{
    "code": 0,
    "data": {
        "tasks": [
            {
                "created_at": "2025-05-20T14:37:42+08:00",
                "updated_at": "2025-05-20T14:38:48+08:00",
                "id": "jAMaCN",
                "status": "suspending",
                "type": "remote_download",
                "node": {
                    "id": "xmhb",
                    "name": "Master",
                    "type": "master",
                    "capabilities": "Hg=="
                },
                "summary": {
                    "phase": "monitor",
                    "props": {
                        "download": {
                            "name": "[Flugel] Futoku No Guild",
                            "state": "downloading",
                            "total": 5379978733,
                            "downloaded": 5767168,
                            "download_speed": 220626,
                            "uploaded": 0,
                            "upload_speed": 0,
                            "hash": "7c005f3554b6ac34784b9d6df16a9b3b48785d56",
                            "files": [
                                {
                                    "index": 1,
                                    "name": "[Flugel] Futoku No Guild/Futoku no Guild - 01.mkv",
                                    "size": 482972293,
                                    "progress": 0,
                                    "selected": true
                                },
                                {
                                    "index": 2,
                                    "name": "[Flugel] Futoku No Guild/Futoku no Guild - 02.mkv",
                                    "size": 479667444,
                                    "progress": 0,
                                    "selected": true
                                },
                                {
                                    "index": 3,
                                    "name": "[Flugel] Futoku No Guild/Futoku no Guild - 03.mkv",
                                    "size": 457062521,
                                    "progress": 0,
                                    "selected": true
                                },
                                "…（共 12 项）"
                            ],
                            "pieces": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA…（856 字符，已截断）",
                            "num_pieces": 5131
                        },
                        "dst": "cloudreve://my",
                        "failed": 0,
                        "src": "",
                        "src_str": "magnet:?xt=urn:btih:7c005f3554b6ac34784b9d6df16a9b3b48785d56&dn=%5BTinosoft%5D%20Futoku%20no%20Guild%20%5BBD%201080p%20H…（399 字符，已截断）"
                    }
                },
                "duration": 38,
                "resume_time": 1747723128
            }
        ],
        "pagination": {
            "page": 0,
            "page_size": 32765,
            "is_cursor": true
        }
    },
    "msg": ""
}
```

</details>


#### Get task progress

```http
GET /workflow/progress/{id}
```

- **分组**：Workflow
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/get-task-progress-295218550e0>
- **文档更新**：2026-01-31

> Get realtime progress of the given task. Note that not all phases and all task types support getting progress. Empty response will be returned if there's no available progress info.
> 
> The response is a map between progress type and the actual progress. Common progress types are:
> 
> 
> | Progress Type | Description |
> | --- | --- |
> | `upload_single_<index>` | Uploaded/Total bytes of a single uplaod thread. |
> |`upload_count`|Count of processed/total files.|
> |`upload`| Uploaded/Total bytes of all files to be processed in this step.|
> |`imported`| Imported/Total files.|
> |`indexed`| Used in importing file tasks, indicating indexed files.|
> 
> Only tasks owned by current authenticated user is available. For admin users, all tasks are available in this method.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `id` | string | 是 |  | `mA7mF4` | ID of the task. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 | Task progress information with phase details |
| `data.phases` | array&lt;object&gt; |  |  |
| `data.phases[*].name` | string |  |  |
| `data.phases[*].progress` | number |  |  |
| `data.phases[*].total` | number |  |  |
| `data.phases[*].status` | string |  |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |

```json
{
    "data": {
        "upload_count": {
            "total": 34,
            "current": 25
        },
        "upload": {
            "total": 12836332,
            "current": 16889
        }
    },
    "code": 0,
    "msg": ""
}
```

</details>

<details><summary><code>200</code> No available progress · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 | Task progress information with phase details |
| `data.phases` | array&lt;object&gt; |  |  |
| `data.phases[*].name` | string |  |  |
| `data.phases[*].progress` | number |  |  |
| `data.phases[*].total` | number |  |  |
| `data.phases[*].status` | string |  |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Create archive

```http
POST /workflow/archive
```

- **分组**：Workflow
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/create-archive-298111102e0>
- **文档更新**：2026-01-31

> Create a tasks to create a new archive file from existing files.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `src` | array&lt;string&gt; | 是 | Source file URIs. |
| `dst` | string | 是 | URI of destination archive file.；示例：`cloudreve://my/dst` |
| `preferred_node_id` | string |  | Select preferred node to handle this task. Only available in pro edition. Option of nodes can be get from [List available nodes](./list-available-nodes-308315715e0).；示例：`aO9z` |
| `password` | string \| null |  | Optional paassword for `zip` or `7z` archive files. |
| `file_mask` | array \| null |  | List of files to select. If presented, only files in this list, or contains any of it as prefix will be extracted. |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "src": [
        "cloudreve://my/1/marker-shadow%20(2).png",
        "cloudreve://my/1/cloudreve_4.0.0-beta.7_windows_amd64.zip"
    ],
    "dst": "cloudreve://my/1/archive.zip",
    "preferred_node_id": "m9uO"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "src": [
        "cloudreve://my/1/marker-shadow%20(2).png",
        "cloudreve://my/1/cloudreve_4.0.0-beta.7_windows_amd64.zip"
    ],
    "dst": "cloudreve://my/1/archive.zip",
    "preferred_node_id": "m9uO"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "created_at": "2025-05-20T12:37:54.772918+08:00",
        "updated_at": "2025-05-20T12:37:54.772919+08:00",
        "id": "qlboH4",
        "status": "queued",
        "type": "create_archive",
        "summary": {
            "props": {
                "dst": "cloudreve://my/1/archive.zip",
                "failed": 0,
                "src_multiple": [
                    "cloudreve://my/1/marker-shadow%20(2).png",
                    "cloudreve://my/1/cloudreve_4.0.0-beta.7_windows_amd64.zip"
                ]
            }
        }
    },
    "msg": ""
}
```

</details>


#### Extract archive

```http
POST /workflow/extract
```

- **分组**：Workflow
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/extract-archive-298113451e0>
- **文档更新**：2026-01-31

> Create a task to extract all files in a given archive file.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `src` | array&lt;string&gt; | 是 | Source file URIs. Exact 1 item is expected. |
| `dst` | string |  | URI of destination folder to store output files.；示例：`cloudreve://my/dst` |
| `preferred_node_id` | string |  | Select preferred node to handle this task. Only available in pro edition. Option of nodes can be get from [List available nodes](./list-available-nodes-308315715e0).；示例：`aO9z` |
| `encoding` | string |  | Encoding charset of the source archive file. By default it's `utf8`.；示例：`gb18030` |
| `password` | string \| null |  | Optional paassword for `zip` or `7z` archive files. |
| `file_mask` | array \| null |  | List of files to select. If presented, only files in this list, or contains any of it as prefix will be extracted. |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "src": [
        "cloudreve://my/1/cloudreve_4.0.0-beta.7_windows_amd64.zip"
    ],
    "dst": "cloudreve://my/1",
    "preferred_node_id": "xmhb"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "src": [
        "cloudreve://my/1/cloudreve_4.0.0-beta.7_windows_amd64.zip"
    ],
    "dst": "cloudreve://my/1",
    "preferred_node_id": "xmhb"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "created_at": "2025-05-20T12:43:28.791573+08:00",
        "updated_at": "2025-05-20T12:43:28.791574+08:00",
        "id": "wzBlcG",
        "status": "queued",
        "type": "extract_archive",
        "summary": {
            "props": {
                "dst": "cloudreve://my/1",
                "src": "cloudreve://my/1/cloudreve_4.0.0-beta.7_windows_amd64.zip"
            }
        }
    },
    "msg": ""
}
```

</details>


#### Relocate storage policy

```http
POST /workflow/reloacte
```

- **分组**：Workflow
- **标签**：Pro、需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/relocate-storage-policy-298116563e0>
- **文档更新**：2026-01-31

> Create a task to relocate storage policy for given files.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `src` | array&lt;string&gt; | 是 | URI of files or folders to be relocated. |
| `dst_policy_id` | string | 是 |  |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "src": [
        "cloudreve://my/1/test_folder",
        "cloudreve://my/1/cloudreve.exe"
    ],
    "dst_policy_id": "J7uV"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "src": [
        "cloudreve://my/1/test_folder",
        "cloudreve://my/1/cloudreve.exe"
    ],
    "dst_policy_id": "J7uV"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "created_at": "2025-05-20T13:03:32.006656+08:00",
        "updated_at": "2025-05-20T13:03:32.006657+08:00",
        "id": "pE6BU2",
        "status": "queued",
        "type": "relocate",
        "summary": {
            "props": {
                "dst_policy_id": "J7uV",
                "failed": 0,
                "src_multiple": [
                    "cloudreve://my/1/test_folder",
                    "cloudreve://my/1/cloudreve.exe"
                ]
            }
        }
    },
    "msg": ""
}
```

</details>


#### Import external files

```http
POST /workflow/import
```

- **分组**：Workflow
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/import-external-files-298117803e0>
- **文档更新**：2026-01-31

> Create a task to import external physical files to given path of a given user. **This method is restricted to users with admin permission only.**

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `src` | string | 是 | Path of the folder to be imported in external storage provider. |
| `dst` | string | 是 | Path of the folder to store imported files in user's `my` filesystem.；示例：`/imported` |
| `extract_media_meta` | boolean |  | Whether to extract media metadata right after a file is imported. |
| `user_id` | string | 是 | ID of the user that files are imported to. |
| `recursive` | boolean |  | Whether to recursively import child folders. |
| `policy_id` | integer | 是 | ID of the storage policy which have to be imported files. |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "src": "/path/to/existing",
    "dst": "/",
    "extract_media_meta": false,
    "user_id": "lpua",
    "recursive": true,
    "policy_id": 1
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "src": "/path/to/existing",
    "dst": "/",
    "extract_media_meta": false,
    "user_id": "lpua",
    "recursive": true,
    "policy_id": 1
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "created_at": "2025-05-20T13:07:23.952911+08:00",
        "updated_at": "2025-05-20T13:07:23.952911+08:00",
        "id": "D8wbcA",
        "status": "queued",
        "type": "import",
        "summary": {
            "props": {
                "dst": "cloudreve://lpua@my/%2F",
                "dst_policy_id": "J7uV",
                "failed": 0,
                "src_str": "/not/exist"
            }
        }
    },
    "msg": ""
}
```

</details>


### File

#### Set permission

```http
POST /file/permission
```

- **分组**：File / Permission
- **标签**：需要认证（Bearer Token）、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/set-permission-306544347e0>
- **文档更新**：2026-01-31

> Set file permissions. Only owner of the file or administrators can perform this action.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uris` | array&lt;string&gt; | 是 | List of [URI](https://docs.cloudreve.org/api/file-uri) of the target files. |
| `setting` | object | 是 | Permission setting for different groups/users. Encoded as [boolset](https://docs.cloudreve.org/api/boolset). |
| `setting.user_explicit` | object&lt;string, string&gt; |  | Map of explicit permission setting from user ID to boolset. |
| `setting.group_explicit` | object&lt;string, string&gt; |  | Map of explicit permission setting from group ID to boolset. |
| `setting.same_group` | string |  | Permission for users under the same group as the file owner. |
| `setting.other` | string |  | Permission for users under the different groups as the file owner. |
| `setting.anonymous` | string |  | Permission for anonymous users.；示例：`AQ==` |
| `setting.everyone` | string |  | Permission for everyone else.；示例：`AQ==` |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "uris": [
        "cloudreve://my/newfile.docx",
        "cloudreve://my/main.c"
    ],
    "setting": {
        "user_explicit": {
            "bnUn": "Dw=="
        },
        "same_group": "Dw==",
        "anonymous": "Aw==",
        "everyone": "Cw=="
    }
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uris": [
        "cloudreve://my/newfile.docx",
        "cloudreve://my/main.c"
    ],
    "setting": {
        "user_explicit": {
            "bnUn": "Dw=="
        },
        "same_group": "Dw==",
        "anonymous": "Aw==",
        "everyone": "Cw=="
    }
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `aggregated_error` | object \| null |  | Map of multiple error in batch request. The key is the failed resource ID, it could be a file URI or a resource ID, the value is a `Response`. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Delete permission setting

```http
DELETE /file/permission
```

- **分组**：File / Permission
- **标签**：需要认证（Bearer Token）、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/delete-permission-setting-306554896e0>
- **文档更新**：2026-01-31

> Clear existing permission setting of target files, whose permission settings will be inherited from parent after this action. Only owner of the file or administrators can perform this action.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uris` | array&lt;string&gt; | 是 | List of [URI](https://docs.cloudreve.org/api/file-uri) of the target files. |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "uris": [
        "cloudreve://my/main.c"
    ]
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uris": [
        "cloudreve://my/main.c"
    ]
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `aggregated_error` | object \| null |  | Map of multiple error in batch request. The key is the failed resource ID, it could be a file URI or a resource ID, the value is a `Response`. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Create upload session

```http
PUT /file/upload
```

- **分组**：File / Upload
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/create-upload-session-306671611e0>
- **文档更新**：2026-01-31

> Create a upload session, which is required before uploading files. After upload session created, client should start uploading using the information included in the upload session. The implementation of upload differs from different storage policy type, you can find Cloudreve's implentation in [uploader](https://github.com/cloudreve/frontend/tree/master/src/component/Uploader/core/uploader).
> 
> A general file uploading includes 3 steps: Create upload session, upload chunks, finish upload request. For small files, please consider using [Update file content](./update-file-content-306591838e0).
> 
> ### 1. Create upload session
> 
> Use current method to create an upload session.
> 
> ### 2. Upload chunks
> 
> * For local storage policy, or any other storage policy with `storage_policy`.`relay` set to `true`, use [Upload file chunk](./upload-file-chunk-306698012e0);
> * For remote storage policy, send chunks to the URL defined in `upload_urls`, there should be only one element in `upload_urls`. The request is similar to [Upload file chunk](./upload-file-chunk-306698012e0), except:
>     * Chunk index is passed through query `chunk`, e.g. `http://slavecloudreve.com:5213/api/v4/slave/upload/f1dd2c8c-0c51-475b-a086-b338ae1d8109?chunk=2`
>     * `Authorization` shoud be the value of `credential` in upload session, e.g. `Bearer Cr sBnnQ3rZ-UBr7d8ohKpUFtsQc8OMLuWwn1VhuJtdc5k=:1749623351`
> * For any other storage policies, please refer to:
>     * S3: [UploadPart](https://docs.aws.amazon.com/AmazonS3/latest/API/API_UploadPart.html)
>     * OSS: [UploadPart](https://www.alibabacloud.com/help/en/oss/developer-reference/uploadpart)
>     * COS: [UploadPart](https://www.tencentcloud.com/document/product/436/7750)
>     * OBS: [Uploading Parts](https://support.huaweicloud.com/intl/en-us/api-obs/obs_04_0099.html)
>     * OneDrive: [Upload bytes to the upload session](https://learn.microsoft.com/en-us/onedrive/developer/rest-api/api/driveitem_createuploadsession?view=odsp-graph-online#upload-bytes-to-the-upload-session)
>     * Qiniu: [分块上传数据](https://developer.qiniu.com/kodo/6366/upload-part)
>     * Upyun: [大文件上传](https://help.upyun.com/knowledge-base/form_api/#e5a4a7e69687e4bbb6e4b88ae4bca0)
> 
> ### 3. Finish upload
> 
> * For local/remote/upyun storage policy, or any other storage policy with `storage_policy`.`relay` set to `true`, you don't need to finish upload, it's automatically finished after last chunk uploaded.
> * OneDrive: [Complete OneDrive upload](/complete-onedrive-upload-295173813e0)
> * S3: [CompleteMultipartUpload](https://docs.aws.amazon.com/AmazonS3/latest/API/API_CompleteMultipartUpload.html), then send [Complete S3 upload](/complete-s3-upload-295177181e0)
> * COS: [Complete Multipart Upload](https://www.tencentcloud.com/ind/document/product/436/7742), then send [Complete COS upload](/complete-cos-upload-295177009e0)
> * OBS: [Completing a Multipart Upload](https://support.huaweicloud.com/intl/en-us/api-obs/obs_04_0102.html), then send [Complete OBS upload](/complete-obs-upload-295177687e0)
> * Qiniu: [完成文件上传](https://developer.qiniu.com/kodo/6368/complete-multipart-upload)

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the target file.；示例：`cloudreve://my/Inspirations/archive%20(3).zip` |
| `size` | integer | 是 | Size of the file. |
| `last_modified` | integer \| null |  | Optional Unix milliseconds timestamp of when the file is last modified.；示例：`1749524701494` |
| `mime_type` | string \| null |  | Optional mime type of the file. If not set, will try to guess from file extension name.；示例：`application/zip` |
| `policy_id` | string \| null |  | ID of the storage policy to use. Leave empty to automatically select one. |
| `metadata` | object \| null |  | Optional key-value of file metadata. |
| `entity_type` | string \| null |  | Optional blob type.<br>By default (omit this field), request will fail if file name conflict with exsting file.<br>If set to `version`, exsiting file will be overwritten.<br>If set to `live_photo`, the file specified in `uri` must be an existing file.；枚举：`live_photo`, `version` |
| `encryption_supported` | array \| null |  | List of supported encryption ciper of the client. |
| `previous` | string \| null |  | Entity ID of the last known previous version of the file. Only used for updating existing files. Optional ETag check to avoid conflicting version.；示例：`c54F3srt` |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "uri": "cloudreve://my/Inspirations/archive%20(3).zip",
    "size": 65328441,
    "policy_id": "J7uV",
    "last_modified": 1749524701494,
    "mime_type": "application/zip",
    "encryption_supported": [
        "aes-256-ctr"
    ]
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uri": "cloudreve://my/Inspirations/archive%20(3).zip",
    "size": 65328441,
    "policy_id": "J7uV",
    "last_modified": 1749524701494,
    "mime_type": "application/zip",
    "encryption_supported": [
        "aes-256-ctr"
    ]
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object \| null |  | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "session_id": "9897ebae-7b73-4169-aabc-6396f470e4bb",
        "upload_id": "",
        "chunk_size": 26214400,
        "expires": 1749620196,
        "storage_policy": {
            "id": "J7uV",
            "name": "Default storage policy",
            "type": "local",
            "max_size": 0
        },
        "uri": "cloudreve://my/Inspirations/archive%20(3).zip",
        "callback_secret": "0SivUl28p44BADmQDkTJrJOo7iozN74W"
    },
    "msg": ""
}
```

</details>


#### Upload file chunk

```http
POST /file/upload/{sessionId}/{index}
```

- **分组**：File / Upload
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/upload-file-chunk-306698012e0>
- **文档更新**：2026-01-31

> Upload one chunk to Cloudreve. This method only applies to local storage policy, or storage policies with upload relay enabled.
> 
> * If mulitpart upload is disabled, all file data should be send in one request with `index` set to `0`;
> * Chunks must be uploaded in order, starting from index `0`;
> * `Content-Length` header is required.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `sessionId` | string | 是 |  | `9897ebae-7b73-4169-aabc-6396f470e4bb` | ID of the upload session, can be get from [Create upload session](./create-upload-session-306671611e0) |
| `index` | integer | 是 | ≥ 0 | `1` | Index of the chunk, starting from `0`. |

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `Content-Length` | integer | 是 |  | `553456` | Size of current chunk. Must match with the `chunk_size` in the upload session, except the last chunk. |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**请求体** · `application/octet-stream`

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Delete upload session

```http
DELETE /file/upload
```

- **分组**：File / Upload
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/delete-upload-session-306756902e0>
- **文档更新**：2026-01-31

> Delete an upload session. Client should send this request if:
> 
> * User canceled an upload after uplaod session created.
> * Non-retryable error occurs.
> * Client need to delete the upload session, but it's undetermined if the session is already deleted.

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | ID of the upload session.；示例：`9897ebae-7b73-4169-aabc-6396f470e4bb` |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the target placeholder file, it should have been created during creating upload session.；示例：`cloudreve://my/Inspirations/file.zip` |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "id": "9897ebae-7b73-4169-aabc-6396f470e4bb",
    "uri": "cloudreve://my/Inspirations/file.zip"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "id": "9897ebae-7b73-4169-aabc-6396f470e4bb",
    "uri": "cloudreve://my/Inspirations/file.zip"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Pin to sidebar

```http
PUT /file/pin
```

- **分组**：File / Pin
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/pin-to-sidebar-306763270e0>
- **文档更新**：2026-01-31

> Pin a [URI](https://docs.cloudreve.org/api/file-uri) to user's sidebar.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the target folder or search view.；示例：`cloudreve://my/Inspirations?name=jpg&case_folding=` |
| `name` | string \| null |  | Option display name of the sidebar item. Default name will be used if this value is null.；示例：`My images` |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "uri": "cloudreve://my/Inspirations?name=jpg&case_folding=",
    "name": "My images"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uri": "cloudreve://my/Inspirations?name=jpg&case_folding=",
    "name": "My images"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Delete a pin

```http
DELETE /file/pin
```

- **分组**：File / Pin
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/delete-a-pin-306763333e0>
- **文档更新**：2026-01-31

> Remove a pinned URI from user's sidebar.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the target folder or search view.；示例：`cloudreve://my/Inspirations?name=jpg&case_folding=` |
| `name` | string \| null |  | Option display name of the sidebar item. Default name will be used if this value is null.；示例：`My images` |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "uri": "cloudreve://my/Inspirations?name=jpg&case_folding=",
    "name": "My images"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uri": "cloudreve://my/Inspirations?name=jpg&case_folding=",
    "name": "My images"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Set file version

```http
POST /file/version/current
```

- **分组**：File / Version
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/set-file-version-306782378e0>
- **文档更新**：2026-01-31

> Set the current version of the file.

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the target file.；示例：`cloudreve://my/copy.md` |
| `version` | string | 是 | ID of the version to set as "current version". The version blob must be linked to current file. List of available versions can be retrieved via [Get file info](./get-file-info-306769225e0)；示例：`9ewQi2` |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "uri": "cloudreve://my/copy.md",
    "version": "9ewQi2"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uri": "cloudreve://my/copy.md",
    "version": "9ewQi2"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Delete file version

```http
DELETE /file/version
```

- **分组**：File / Version
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/delete-file-version-306786278e0>
- **文档更新**：2026-01-31

> Delete a version from a file's version history.

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `uri` | string |  |  | `cloudreve://my/copy.md` | [URI](https://docs.cloudreve.org/api/file-uri) of the target file. |
| `version` | string |  |  | `9ewQi2` | ID of the version to set as "current version". The version blob must be linked to current file. List of available versions can be retrieved via [Get file info](./get-file-info-306769225e0).<br>The version cannot be the currrent version of the file. |

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Create direct links

```http
PUT /file/source
```

- **分组**：File / Direct Link
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/create-direct-links-306837572e0>
- **文档更新**：2026-01-31

> Create a direct link that can be used to access the file's content directly. Only file owners or administrators can create direct links.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uris` | array&lt;string&gt; | 是 | List of [URI](https://docs.cloudreve.org/api/file-uri) of the target files. |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "uris": [
        "cloudreve://my/Inspirations/cloudreve_4.0.0-beta.7_windows_amd64.zip",
        "cloudreve://my/Inspirations/archive.zip"
    ]
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uris": [
        "cloudreve://my/Inspirations/cloudreve_4.0.0-beta.7_windows_amd64.zip",
        "cloudreve://my/Inspirations/archive.zip"
    ]
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | array \| null | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `aggregated_error` | object \| null |  | Map of multiple error in batch request. The key is the failed resource ID, it could be a file URI or a resource ID, the value is a `Response`. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": [
        {
            "link": "http://localhost:5173/f/b8JH4/cloudreve_4.0.0-beta.7_windows_amd64.zip",
            "file_url": "cloudreve://my/Inspirations/cloudreve_4.0.0-beta.7_windows_amd64.zip"
        },
        {
            "link": "http://localhost:5173/f/8Qeue/archive.zip",
            "file_url": "cloudreve://my/Inspirations/archive.zip"
        }
    ],
    "msg": ""
}
```

```json
{
    "code": 40081,
    "data": [
        {
            "link": "http://localhost:5173/f/b8JH4/cloudreve_4.0.0-beta.7_windows_amd64.zip",
            "file_url": "cloudreve://my/Inspirations/cloudreve_4.0.0-beta.7_windows_amd64.zip"
        }
    ],
    "aggregated_error": {
        "cloudreve://my/Inspirations/archive.zip": {
            "code": 40016,
            "msg": "Path not exist",
            "error": "ent: file not found",
            "correlation_id": "21e6adf9-8c4b-4d0e-8200-7ebfb235a07f"
        }
    },
    "msg": "failed to get target file: failed to walk into \"archive.zip\": Path not exist: ent: file not found",
    "error": "aggregate error: one or more operation failed",
    "correlation_id": "21e6adf9-8c4b-4d0e-8200-7ebfb235a07f"
}
```

</details>


#### Delete direct link

```http
DELETE /file/source{id}
```

- **分组**：File / Direct Link
- **标签**：
- **源文档**：<https://cloudrevev4.apifox.cn/delete-direct-link-314622469e0>
- **文档更新**：2026-01-31

> Only file owner can delete direct links.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `id` | string | 是 |  | `xMxIa` | ID of the delete link. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### List files

```http
GET /file
```

- **分组**：File
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/list-files-300233178e0>
- **文档更新**：2026-01-31

> List files under given [URI](https://docs.cloudreve.org/api/file-uri), can also be used to search files if the URI contains search conditions.

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `uri` | string | 是 |  | `cloudreve://my/Luke's%20AMA?name=.docx&case_folding=&size_gte=1048576&size_lte=1047527424` | [URI](https://docs.cloudreve.org/api/file-uri) of the folder to list.<br>You can specify [Query - Search Conditions](https://docs.cloudreve.org/api/file-uri#query) in the URI to search files. |
| `page` | integer | 是 | ≥ 0 | `0` | Desired page, only used in offset pagination. |
| `page_size` | integer | 是 |  | `50` | Page size. Cannot exceed navigator's max supported size defined in `max_page_size` form list response. |
| `order_by` | string |  | `created_at` | `created_at` | All possible values are defined in `order_by_options` from list response. |
| `order_direction` | string |  | `asc` | `asc` | All possible values are defined in `order_direction_options` from list response. |
| `next_page_token` | string |  |  | `4\|eyJpZCI6InJwR3pZMUY1In0=` | Token for requesting next page. Empty value means requesting the first page. Only used in cursor pagination. |

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "files": [
            {
                "type": 1,
                "id": "N93dL8ig",
                "name": "Takeout",
                "permission": null,
                "created_at": "2025-02-13T20:14:15+08:00",
                "updated_at": "2025-02-13T20:17:36+08:00",
                "size": 0,
                "metadata": {},
                "path": "cloudreve://my/Luke's%20AMA/Takeout",
                "capability": "39/9",
                "owned": true,
                "primary_entity": "zOie"
            },
            {
                "type": 1,
                "id": "8zXA03uL",
                "name": "新建文件夹",
                "permission": null,
                "created_at": "2025-02-20T15:16:28+08:00",
                "updated_at": "2025-02-20T15:16:28+08:00",
                "size": 0,
                "metadata": {
                    "tag:asd": ""
                },
                "path": "cloudreve://my/Luke's%20AMA/%E6%96%B0%E5%BB%BA%E6%96%87%E4%BB%B6%E5%A4%B9",
                "capability": "39/9",
                "owned": true,
                "primary_entity": "zOie"
            },
            {
                "type": 0,
                "id": "8zXBp3UL",
                "name": "sample.psd",
                "permission": null,
                "created_at": "2025-05-22T14:34:24+08:00",
                "updated_at": "2025-05-22T14:34:24+08:00",
                "size": 3285099,
                "metadata": {
                    "thumb:disabled": ""
                },
                "path": "cloudreve://my/Luke's%20AMA/%E5%B0%8F%E7%88%B1%E8%B1%86.psd",
                "capability": "39/9",
                "owned": true,
                "primary_entity": "jYOAc8"
            }
        ],
        "parent": {
            "type": 1,
            "id": "0OmpAGUn",
            "name": "Luke's AMA",
            "permission": null,
            "created_at": "2024-01-27T10:58:20+08:00",
            "updated_at": "2025-05-23T15:09:15+08:00",
            "size": 0,
            "metadata": null,
            "path": "cloudreve://my/Luke's%20AMA",
            "capability": "39/9",
            "owned": true,
            "primary_entity": "zOie"
        },
        "pagination": {
            "page": 0,
            "page_size": 100,
            "is_cursor": true
        },
        "props": {
            "capability": "39/9",
            "max_page_size": 2000,
            "order_by_options": [
                "name",
                "size",
                "updated_at",
                "…（共 4 项）"
            ],
            "order_direction_options": [
                "asc",
                "desc"
            ]
        },
        "context_hint": "5c6ea8a1-86e0-4967-8d40-598c6eb78bff",
        "mixed_type": false,
        "storage_policy": {
            "id": "Emta",
            "name": "minio",
            "type": "s3",
            "max_size": 0
        }
    },
    "msg": ""
}
```

</details>


#### List file activities

```http
GET /file/activities
```

- **分组**：File
- **标签**：认证可选、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/list-file-activities-300250878e0>
- **文档更新**：2026-01-31

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `uri` | string | 是 |  | `cloudreve://my/Luke's%20AMA` | [URI](https://docs.cloudreve.org/api/file-uri) of the file. |
| `page_size` | integer | 是 | ≥ 10 | `50` | Page size. |
| `order_direction` | string |  | `asc` | `asc` | Order direction. |
| `next_page_token` | string |  |  | `eyJpZCI6IjFibFdJTyJ9` | Token for requesting next page. Empty value means requesting the first page. |
| `filter` | string |  |  |  | Filter name. Use empty value to list all activities. |

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "activities": [
            {
                "id": "VrAoFX",
                "content": {
                    "category": 8,
                    "original_name": "202206供水检测报告s.docx",
                    "new_name": "202206供水s检测报告s.docx",
                    "from": "cloudreve://ALNU6@share/202206%E4%BE%9B%E6%B0%B4%E6%A3%80%E6%B5%8B%E6%8A%A5%E5%91%8As.docx"
                },
                "created_at": "2024-05-29T14:03:49+08:00",
                "user": {
                    "id": "bnUn",
                    "email": "luke@skywalker.com",
                    "nickname": "Luke Skywalker",
                    "avatar": "file",
                    "created_at": "2023-08-06T19:21:59+08:00"
                }
            },
            {
                "id": "3JYYTr",
                "content": {
                    "category": 11,
                    "from": "cloudreve://ALNU6@share/202206%E4%BE%9B%E6%B0%B4%E6%A3%80%E6%B5%8B%E6%8A%A5%E5%91%8As.docx"
                },
                "created_at": "2024-05-29T14:03:44+08:00",
                "user": {
                    "id": "bnUn",
                    "email": "luke@skywalker.com",
                    "nickname": "Luke Skywalker",
                    "avatar": "file",
                    "created_at": "2023-08-06T19:21:59+08:00"
                }
            }
        ],
        "pagination": {
            "page": 0,
            "page_size": 20,
            "next_token": "eyJpZCI6IjFibFdJTyJ9",
            "is_cursor": true
        }
    },
    "msg": ""
}
```

</details>


#### Get file info

```http
GET /file/info
```

- **分组**：File
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/get-file-info-306769225e0>
- **文档更新**：2026-01-31

> Get info of a given file by [URI](https://docs.cloudreve.org/api/file-uri) of file ID. Additional info is available if requested.

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `uri` | string |  |  | `cloudreve://my/file.txt` | [URI](https://docs.cloudreve.org/api/file-uri) of the target file. If it's empty, `id` is required. |
| `id` | string |  |  | `98XDX8Sr` | ID of the file. If it's empty, `uri` is required. Getting file info by ID is only available to the owner of the file or administrators. |
| `extended` | boolean |  |  |  | Whether to get additional info about this file. |
| `folder_summary` | boolean |  |  |  | For folders, whether to calculate the size of this folder. The result might be cached. |

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**请求体** · `none`

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "type": 0,
        "id": "98XDX8Sr",
        "name": "melk-abbey-library.jpg",
        "permission": null,
        "created_at": "2025-05-13T14:31:52+08:00",
        "updated_at": "2025-05-13T14:31:55+08:00",
        "size": 1682177,
        "metadata": {
            "exif:camera_make": "NIKON",
            "exif:camera_model": "E5700",
            "exif:des": "",
            "exif:exposure_bias": "0.000000",
            "exif:exposure_time": "1/7",
            "exif:f": "2.800000",
            "exif:flash": "0",
            "exif:focal_length": "35",
            "exif:iso": "100",
            "exif:orientation": "1",
            "exif:software": "E5700v1.1",
            "exif:taken_at": "2003-09-22T14:13:44Z",
            "exif:x": "2560",
            "exif:y": "1920"
        },
        "path": "cloudreve://my/Inspirations/test_folder/images/melk-abbey-library.jpg",
        "capability": "39/9AQ==",
        "owned": true,
        "primary_entity": "mxB6SM",
        "extended_info": {
            "storage_policy": {
                "id": "eVtl",
                "name": "OneDrive",
                "type": "onedrive",
                "max_size": 0
            },
            "storage_policy_inherited": false,
            "storage_used": 1682177,
            "entities": [
                {
                    "id": "mxB6SM",
                    "size": 1682177,
                    "type": 0,
                    "created_at": "2025-05-13T14:31:52+08:00",
                    "storage_policy": {
                        "id": "eVtl",
                        "name": "OneDrive",
                        "type": "onedrive",
                        "max_size": 0
                    },
                    "created_by": {
                        "id": "bnUn",
                        "nickname": "Luke Skywalker",
                        "avatar": "file",
                        "created_at": "2023-08-06T19:21:59+08:00"
                    }
                }
            ],
            "direct_links": [
                {
                    "id": "xMxIa",
                    "url": "http://localhost:5173/f/xMxIa/melk-abbey-library.jpg",
                    "downloaded": 0,
                    "created_at": "2025-06-26T17:55:30+08:00"
                }
            ]
        }
    },
    "msg": ""
}
```

```json
{
    "code": 0,
    "data": {
        "type": 1,
        "id": "98XDe8sr",
        "name": "Inspirations",
        "permission": null,
        "created_at": "2025-04-25T14:36:48+08:00",
        "updated_at": "2025-06-10T14:37:37+08:00",
        "size": 0,
        "metadata": {},
        "path": "cloudreve://my/Inspirations",
        "capability": "39/9AQ==",
        "owned": true,
        "primary_entity": "zOie",
        "folder_summary": {
            "size": 3231226838,
            "files": 18,
            "folders": 10,
            "completed": true,
            "calculated_at": "2025-06-10T15:07:46.796462+08:00"
        },
        "extended_info": {
            "storage_policy": {
                "id": "XDcb",
                "name": "Upyun",
                "type": "upyun",
                "max_size": 0
            },
            "storage_policy_inherited": false,
            "storage_used": 0,
            "shares": [
                {
                    "id": "LJ6cM",
                    "name": "Inspirations",
                    "visited": 2,
                    "unlocked": true,
                    "source_type": 1,
                    "owner": {
                        "id": "bnUn",
                        "email": "luke@skywalker.com",
                        "nickname": "Luke Skywalker",
                        "avatar": "file",
                        "created_at": "2023-08-06T19:21:59+08:00",
                        "group": {
                            "id": "z4u4",
                            "name": "管理员"
                        }
                    },
                    "created_at": "2025-04-25T14:36:52+08:00",
                    "expired": false,
                    "url": "http://localhost:5173/s/LJ6cM",
                    "permission_setting": {
                        "same_group": null,
                        "everyone": "AQ==",
                        "other": null,
                        "anonymous": "AQ==",
                        "group_explicit": {},
                        "user_explicit": {}
                    }
                },
                {
                    "id": "6eEhd",
                    "name": "Inspirations",
                    "visited": 4,
                    "price": 500,
                    "unlocked": true,
                    "source_type": 1,
                    "owner": {
                        "id": "bnUn",
                        "email": "luke@skywalker.com",
                        "nickname": "Luke Skywalker",
                        "avatar": "file",
                        "created_at": "2023-08-06T19:21:59+08:00",
                        "group": {
                            "id": "z4u4",
                            "name": "管理员"
                        }
                    },
                    "created_at": "2025-05-27T13:08:39+08:00",
                    "expired": false,
                    "url": "http://localhost:5173/s/6eEhd",
                    "permission_setting": {
                        "same_group": null,
                        "everyone": "AQ==",
                        "other": null,
                        "anonymous": "AQ==",
                        "group_explicit": {},
                        "user_explicit": {}
                    },
                    "share_view": true
                }
            ]
        }
    },
    "msg": ""
}
```

</details>


#### Get thumbnail URL

```http
GET /file/thumb
```

- **分组**：File
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/get-thumbnail-url-306622263e0>
- **文档更新**：2026-01-31

> Get the thumbnail URL of the given file.
> 
> ### How to decode obfuscated thumbnail URL?
> 
> If `obfuscated` is set to `true` in the response, you need addition step to recover the original image URL.
>    Here's implementation for the decode functioin in multiple languages
>    
>    
> <AccordionGroup>
>  
> <Accordion title="JavaScript">
> ```js
> export const decodeTimeFlowString = (str: string) => {
>   let timeNow = Math.floor(new Date().getTime() / 1000);
>   try {
>     return decodeTimeFlowStringTime(str, timeNow);
>   } catch (e) {}
>   try {
>     return decodeTimeFlowStringTime(str, timeNow - 1000);
>   } catch (e) {}
>   try {
>     return decodeTimeFlowStringTime(str, timeNow + 1000);
>   } catch (e) {}
> 
>   return "";
> };
>     
> const decodeTimeFlowStringTime = (str: string, timeNow: number) => {
>   timeNow = Math.floor(timeNow / 1000);
>   const timeNowBackup = timeNow;
>   const timeDigits: number[] = [];
>   if (str.length === 0) {
>     return "";
>   }
>   while (timeNow > 0) {
>     timeDigits.push(timeNow % 10);
>     timeNow = Math.floor(timeNow / 10);
>   }
> 
>     const res = Array.from(str);
>   let secret = Array.from(str);
>   let add = false;
>   if (secret.length % 2 === 0) {
>     add = true;
>   }
>   let timeDigitIndex = (secret.length - 1) % timeDigits.length;
>   const l = secret.length;
>   for (let pos = 0; pos < l; pos++) {
>     let newIndex = res.length - 1 - pos;
>     if (add) {
>       newIndex = newIndex + timeDigits[timeDigitIndex] * timeDigitIndex;
>     } else {
>       newIndex = 2 * timeDigitIndex * timeDigits[timeDigitIndex] - newIndex;
>     }
> 
>     if (newIndex < 0) {
>       newIndex = newIndex * -1;
>     }
> 
>     newIndex = newIndex % secret.length;
> 
>     res[res.length - 1 - pos] = secret[newIndex];
>     const a = secret[res.length - 1 - pos];
>     const b = secret[newIndex];
>     secret[newIndex] = a;
>     secret[res.length - 1 - pos] = b;
> 
>     secret = secret.slice(0, secret.length - 1);
> 
>     add = !add;
>     // Add timeDigitIndex by 1, but does not exceed total digits in timeNow
>     timeDigitIndex--;
>     if (timeDigitIndex < 0) {
>       timeDigitIndex = timeDigits.length - 1;
>     }
>   }
>   const resStr = res.join("");
>   const resSep = resStr.split("|");
>   if (resSep.length < 1 || resSep[0] != timeNowBackup.toString()) {
>     throw new Error("Invalid time flow string");
>   }
> 
>   return resStr.slice(resSep[0].length + 1);
> };
> ```
> </Accordion>
> <Accordion title="Golang">
> ```go
> package main
> 
> import (
> 	"errors"
> 	"strconv"
> 	"strings"
> )
> 
> func DecodeTimeFlowStringTime(str string, timeNowMillis int64) (string, error) {
> 	if len(str) == 0 {
> 		return "", nil
> 	}
> 
> 	timeNow := timeNowMillis / 1000
> 	timeNowBackup := timeNow
> 
> 	var timeDigits []int
> 	if timeNow == 0 {
> 		timeDigits = append(timeDigits, 0)
> 	} else {
> 		tempTime := timeNow
> 		for tempTime > 0 {
> 			timeDigits = append(timeDigits, int(tempTime%10))
> 			tempTime /= 10
> 		}
> 	}
> 
> 	res := []rune(str)
> 	secret := []rune(str)
> 
> 	add := len(secret)%2 == 0
> 
> 	timeDigitIndex := (len(secret) - 1) % len(timeDigits)
> 
> 	l := len(secret)
> 	for pos := 0; pos < l; pos++ {
> 		targetIndex := l - 1 - pos
> 
> 		newIndex := targetIndex
> 		if add {
> 			newIndex += timeDigits[timeDigitIndex] * timeDigitIndex
> 		} else {
> 			newIndex = 2*timeDigitIndex*timeDigits[timeDigitIndex] - newIndex
> 		}
> 
> 		if newIndex < 0 {
> 			newIndex *= -1
> 		}
> 
> 		newIndex %= len(secret)
> 
> 		res[targetIndex] = secret[newIndex]
> 
> 		lastIndexInSecret := len(secret) - 1
> 		secret[newIndex], secret[lastIndexInSecret] = secret[lastIndexInSecret], secret[newIndex]
> 		secret = secret[:lastIndexInSecret]
> 
> 		add = !add
> 
> 		timeDigitIndex--
> 		if timeDigitIndex < 0 {
> 			timeDigitIndex = len(timeDigits) - 1
> 		}
> 	}
> 
> 	resStr := string(res)
> 	resSep := strings.SplitN(resStr, "|", 2)
> 
> 	if len(resSep) < 2 || resSep[0] != strconv.FormatInt(timeNowBackup, 10) {
> 		return "", errors.New("Invalid time flow string")
> 	}
> 
> 	return resSep[1], nil
> }
> ```
> </Accordion>    
> <Accordion title="Java">
> ```java
> import java.util.ArrayList;
> import java.util.Collections;
> import java.util.List;
> import java.util.stream.Collectors;
> 
> public class TimeFlowDecoder {
> 
>     public static String decodeTimeFlowStringTime(String str, long timeNowMillis) throws Exception {
>         if (str == null || str.isEmpty()) {
>             return "";
>         }
> 
>         long timeNow = timeNowMillis / 1000;
>         long timeNowBackup = timeNow;
> 
>         List<Integer> timeDigits = new ArrayList<>();
>         if (timeNow == 0) {
>             timeDigits.add(0);
>         } else {
>             long tempTime = timeNow;
>             while (tempTime > 0) {
>                 timeDigits.add((int) (tempTime % 10));
>                 tempTime /= 10;
>             }
>         }
>         
>         List<Character> res = new ArrayList<>();
>         for (char c : str.toCharArray()) {
>             res.add(c);
>         }
> 
>         List<Character> secret = new ArrayList<>(res);
> 
>         boolean add = secret.size() % 2 == 0;
> 
>         int timeDigitIndex = (secret.size() - 1) % timeDigits.size();
>         
>         int l = secret.size();
>         for (int pos = 0; pos < l; pos++) {
>             int targetIndex = l - 1 - pos;
> 
>             long newIndexLong = targetIndex;
> 
>             if (add) {
>                 newIndexLong += (long) timeDigits.get(timeDigitIndex) * timeDigitIndex;
>             } else {
>                 newIndexLong = 2L * timeDigitIndex * timeDigits.get(timeDigitIndex) - newIndexLong;
>             }
> 
>             if (newIndexLong < 0) {
>                 newIndexLong *= -1;
>             }
> 
>             int newIndex = (int) (newIndexLong % secret.size());
> 
>             res.set(targetIndex, secret.get(newIndex));
> 
>             Collections.swap(secret, newIndex, secret.size() - 1);
>             secret.remove(secret.size() - 1);
> 
>             add = !add;
> 
>             timeDigitIndex--;
>             if (timeDigitIndex < 0) {
>                 timeDigitIndex = timeDigits.size() - 1;
>             }
>         }
> 
>         String resStr = res.stream()
>                            .map(String::valueOf)
>                            .collect(Collectors.joining());
> 
>         String[] resSep = resStr.split("\\|", 2);
> 
>         if (resSep.length < 2 || !resSep[0].equals(String.valueOf(timeNowBackup))) {
>             throw new Exception("Invalid time flow string");
>         }
> 
>         return resSep[1];
>     }
> }
> ```
> </Accordion>
> <Accordion title="Python">
> ```python
> import math
> 
> def decode_time_flow_string_time(s: str, time_now_ms: int) -> str:
>     if not s:
>         return ""
> 
>     time_now_s = math.floor(time_now_ms / 1000)
>     time_now_backup = time_now_s
> 
>     time_digits = []
>     if time_now_s == 0:
>         time_digits.append(0)
>     else:
>         temp_time = time_now_s
>         while temp_time > 0:
>             time_digits.append(temp_time % 10)
>             temp_time = math.floor(temp_time / 10)
>     
>     res = list(s)
>     secret = list(s)
>     
>     add = len(secret) % 2 == 0
>     
>     time_digit_index = (len(secret) - 1) % len(time_digits)
>     
>     original_len = len(secret)
>     for pos in range(original_len):
>         target_index = original_len - 1 - pos
>         
>         new_index = target_index
>         
>         if add:
>             new_index += time_digits[time_digit_index] * time_digit_index
>         else:
>             new_index = 2 * time_digit_index * time_digits[time_digit_index] - new_index
>             
>         if new_index < 0:
>             new_index *= -1
>             
>         new_index %= len(secret)
>         
>         res[target_index] = secret[new_index]
>         
>         # Swap with the last element and pop to remove efficiently
>         last_index = len(secret) - 1
>         secret[new_index], secret[last_index] = secret[last_index], secret[new_index]
>         secret.pop()
>         
>         add = not add
>         
>         time_digit_index -= 1
>         if time_digit_index < 0:
>             time_digit_index = len(time_digits) - 1
>             
>     res_str = "".join(res)
>     
>     parts = res_str.split("|", 1)
>     if len(parts) < 2 or parts[0] != str(time_now_backup):
>         raise ValueError("Invalid time flow string")
>         
>     return parts[1]
> ```
> </Accordion>
>     </AccordionGroup>

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `uri` | string |  |  | `cloudreve://my/pic.png` | [URI](https://docs.cloudreve.org/api/file-uri) of the target file. |

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Context-Hint` | string |  |  | `b832b998-7ece-4ffd-ba6b-afb64530ca70` | Optional context hint to speed up DB queries. You can get its value from the response of listing files. It is recommended to set this header if you need to perform action on files that are just listed by [List files](/list-files-300233178e0) API. |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**请求体** · `none`

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `data.url` | string | 是 | URL of the thumbnail image. Possibly be obfuscated if `obfuscated` is `true`. Please refer to the top of this document for how to decode it.；示例：`http://localhost:5173/api/v4/file/content/8BxU0/0/%5BSakurato%5D%20Sousou%20no%20Frieren%20%5B03%5D%5BAVC-8bit%201080p%20AAC%5D%5BCHS%5D.mp4.jpg?sign=9AGk__dPoeoKlvKaoN0kdg-3ptC9Mp66lY3AgN-vHws%3D%3A1749530110` |
| `data.obfuscated` | boolean \| null |  | Whether the `url` is obfuscated. |
| `data.expires` | string | 是 | Expire date of the thumbnail image.；示例：`2025-06-10T12:35:10.014076+08:00` |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "url": "http://localhost:5173/api/v4/file/content/rd7cK/0/The%20Man.mp3.jpg?sign=es-PXHqamu0zpF5FtSGKwl6uQANJ7hdURC_hv1ndaSs%3D%…（132 字符，已截断）",
        "expires": "2025-06-10T12:35:10.014076+08:00",
        "obfuscated": true
    },
    "msg": ""
}
```

```json
{
    "code": 0,
    "data": {
        "url": "/3ppoD:|h0a5V1e1E1sacovtn71:Cle2/i44ttD5T7?//p1/t/1fpl3/toht0nl9iJmc0/a/9Sn03g73Cj1goj61-sc41=QBE27ygbvl0wUsABeN2l4Hku.N…（139 字符，已截断）",
        "expires": "2025-06-10T12:35:10.00705+08:00",
        "obfuscated": true
    },
    "msg": ""
}
```

</details>


#### Get archive file list

```http
GET /file/archive
```

- **分组**：File
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/get-archive-file-list-344346494e0>
- **文档更新**：2026-01-31

> Get the content of archive files. Only supports `7z` or `zip` file.

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `uri` | string | 是 |  | `cloudreve://my/pdfjs-4.10.38-dist.zip` | [URI](https://docs.cloudreve.org/api/file-uri) of the archive file. |
| `entity` | string \| null |  |  | `zoIE` | Optional file version ID. |
| `text_encoding` | string |  |  | `gbk` | Choose file name encoding for zip files. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `data.files` | array&lt;object&gt; | 是 |  |
| `data.files[*].name` | string | 是 | Path of the file in the archive.；示例：`web/cmaps/Adobe-CNS1-UCS2.bcmap` |
| `data.files[*].size` | integer | 是 | Size of the file uncompressed.；示例：`41193` |
| `data.files[*].updated_at` | string | 是 | Datetime when the file is modified.；示例：`2024-12-31T16:26:12Z` |
| `data.files[*].is_directory` | boolean \| null |  | Whether this is a directory instead of a file. |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "files": [
            {
                "name": "LICENSE",
                "size": 10174,
                "updated_at": "2024-12-31T16:26:12Z",
                "is_directory": false
            },
            {
                "name": "build",
                "size": 0,
                "updated_at": "2024-12-31T16:26:12Z",
                "is_directory": true
            },
            {
                "name": "web",
                "size": 0,
                "updated_at": "2024-12-31T16:26:12Z",
                "is_directory": true
            },
            "…（共 6 项）"
        ]
    },
    "msg": ""
}
```

</details>


#### Events stream

```http
GET /file/events
```

- **分组**：File
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/events-stream-413501323e0>
- **文档更新**：2026-01-31

> This is a SSE (Server-side events) endpoint to get notified when file modification happens.

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `uri` | string |  |  | `cloudreve://my` | URI of the folder to watch. |

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Client-Id` | string |  |  | `a220d681-6146-4c46-baed-c934e9deb8bc` | Unique ID of the client. Can be used to resume subscription or omit self-generated events. |

**响应**

<details><summary><code>200</code> Success · eventStream</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | array&lt;object&gt; | 是 |  |
| `data[*].type` | string | 是 | Type of the file event.；枚举：`create`, `modify`, `rename`, `delete` |
| `data[*].file_id` | string | 是 | Global unique file ID. |
| `data[*].from` | string | 是 | Path of the file.；示例：`/folder/myfile.txt` |
| `data[*].to` | string \| null |  | New path of the file after rename.；示例：`/newfolder/myfile.txt` |
| `event` | string | 是 | 枚举：`subscribed` = New subscription created., `resumed` = Resumed from old subscription., `reconnect-required` = Client needs to re-connect., `keep-alive` = Noop message to keep the connection alive., `event` = Filesystem chaneg events. |

```json
data: 
event: resumed

data: [{"type":"modify","file_id":"lpR3d","from":"/folder/myfile.txt","to":""}]
event: event

...

data: 
event: reconnect-required
```

</details>


#### Update file content

```http
PUT /file/content
```

- **分组**：File
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/update-file-content-306591838e0>
- **文档更新**：2026-01-31

> Update the content of given file, if it does not exit, a new file will be created with given content.

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `uri` | string | 是 |  | `cloudreve://my/newfile.txt` | [URI](https://docs.cloudreve.org/api/file-uri) of the target file. |
| `previous` | string |  |  | `bOn4j` | Previous version ID that the client side is aware of.<br>Similar to `If-Match` in HTTP reuqest, if this field is set:<br>- If the file version matches, update will be performed;<br>- If latest file version does not match this value, conflict error will be raised.<br> |

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `Content-Length` | integer | 是 |  | `2164321` | Length of the request body. |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**请求体** · `application/octet-stream`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the target file. |
| `previous` | string \| null |  | Previous version ID that the client side is aware of.<br>Similar to `If-Match` in HTTP reuqest, if this field is set:<br>- If the file version matches, update will be performed;<br>- If latest file version does not match this value, conflict error will be raised.；示例：`e01Je5` |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "type": 0,
        "id": "6ZeV3dUg",
        "name": "1234.md",
        "permission": null,
        "created_at": "2024-06-01T09:56:08+08:00",
        "updated_at": "2025-06-10T11:21:45+08:00",
        "size": 1775,
        "metadata": null,
        "path": "cloudreve://my/1234.md",
        "capability": "39/9AQ==",
        "owned": true,
        "primary_entity": "JBxJf5"
    },
    "msg": ""
}
```

</details>


#### Create viewer session

```http
PUT /file/viewerSession
```

- **分组**：File
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/create-viewer-session-306794559e0>
- **文档更新**：2026-01-31

> Create a temporary WOPI session for 3rd party file apps or WOPI clients to download or edit files.

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the target file.；示例：`cloudreve://JbVTn@share/1.docx` |
| `version` | string \| null |  | Desired version ID to open. Empty value indicating the current version.；示例：`zOe1D` |
| `viewer_id` | string | 是 | ID of the file apps. List of available file apps can be get from `file_viewers` in [Get site settings](./get-site-settings-289489676e0) under `explorer` section.；示例：`af01b85b-f57d-46d2-8ad6-1d9b96548e78` |
| `preferred_action` | string | 是 | Preferred action for this session.；枚举：`edit`, `view` |
| `parent_uri` | string \| null |  | [URI](https://docs.cloudreve.org/api/file-uri) of the parent folder where the file is located.<br>Usualy it can be calculated from `uri` field. But for single-file symbolic links, `uri` can be a different folder or filesystem from where the symbolic link is located.；示例：`cloudreve://my/Inspirations` |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "uri": "cloudreve://JbVTn@share/1.docx",
    "viewer_id": "af01b85b-f57d-46d2-8ad6-1d9b96548e78",
    "preferred_action": "edit",
    "parent_uri": "cloudreve://my/Inspirations"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uri": "cloudreve://JbVTn@share/1.docx",
    "viewer_id": "af01b85b-f57d-46d2-8ad6-1d9b96548e78",
    "preferred_action": "edit",
    "parent_uri": "cloudreve://my/Inspirations"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object |  | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `data.session` | object | 是 |  |
| `data.session.id` | string | 是 | ID of the viewer session.；示例：`7f50a377-e55b-41f3-a64e-3624e9cd120d` |
| `data.session.access_token` | string | 是 | [AccessToken](https://learn.microsoft.com/en-us/microsoft-365/cloud-storage-partner-program/rest/concepts#access-token) that can be used to get/update the file via WOPI protocol. |
| `data.session.expires` | integer | 是 | Unix timestamp when the session is expired.；示例：`1749576616773` |
| `data.wopi_src` | string \| null |  | [WOPISrc](https://learn.microsoft.com/en-us/microsoft-365/cloud-storage-partner-program/rest/concepts#wopisrc) of the target WOPI viewer. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "session": {
            "id": "7f50a377-e55b-41f3-a64e-3624e9cd120d",
            "access_token": "7f50a377-e55b-41f3-a64e-3624e9cd120d.y0SWlTrJFWd2dcPg7fcyx2tSovFpsq45U2iHGfjeyYq23Zkq5KOnyLgcwPkwZEy27gKLQW4b9Lv713Objot…（165 字符，已截断）",
            "expires": 1749576616773
        },
        "wopi_src": "http://localhost:9980/browser/594b605/cool.html?WOPISrc=http%3A%2F%2Fhost.docker.internal%3A5212%2Fapi%2Fv4%2Ffile%2Fwop…（141 字符，已截断）"
    },
    "msg": ""
}
```

</details>


#### Create file

```http
POST /file/create
```

- **分组**：File
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/create-file-300253321e0>
- **文档更新**：2026-01-31

> Create a new file with given URI and props. If ancestor folders does not existed for given `uri`, they will be created automatically.

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the file to be created.；示例：`cloudreve://my/Inspirations/new.txt` |
| `type` | string | 是 | Type of the new file.；枚举：`file`, `folder` |
| `metadata` | object \| null |  | Key-value map of metadata for the new file. |
| `err_on_conflict` | string |  | Define the behavior when there's conflict (object already existed) for given `uri`:<br>* If `true`, an error will be returned;<br>* If `false`, no mutation is performed, the existing file in `uri` will be returned. |

<details><summary>请求示例 · Create new empty file</summary>

```json
{
    "type": "file",
    "uri": "cloudreve://my/Inspirations/new.txt",
    "err_on_conflict": true
}
```

</details>

<details><summary>请求示例 · Save share link to a shortcut</summary>

```json
{
    "type": "folder",
    "uri": "cloudreve://my/Inspirations/Q3",
    "metadata": {
        "sys:shared_redirect": "cloudreve://EBuq:745@share",
        "sys:shared_owner": "lpua"
    },
    "err_on_conflict": true
}
```

</details>

<details><summary>请求示例 · Create a new folder</summary>

```json
{
    "type": "folder",
    "uri": "cloudreve://EBuq:745@share/New%20folder",
    "err_on_conflict": true
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "type": "file",
    "uri": "cloudreve://my/Inspirations/new.txt",
    "err_on_conflict": true
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "type": 1,
        "id": "d08Wy1Hx",
        "name": "Q3",
        "permission": null,
        "created_at": "2025-05-24T14:24:27+08:00",
        "updated_at": "2025-05-24T14:24:27+08:00",
        "size": 0,
        "metadata": null,
        "path": "cloudreve://my/Inspirations/Q3",
        "capability": "39/9",
        "owned": true,
        "primary_entity": "zOie"
    },
    "msg": ""
}
```

</details>


#### Rename file

```http
POST /file/rename
```

- **分组**：File
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/rename-file-300254639e0>
- **文档更新**：2026-01-31

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | URI of the original file.；示例：`cloudreve://my/old.txt` |
| `new_name` | string | 是 | New name of the file.；示例：`new.txt` |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "uri": "cloudreve://my/Inspirations/old.txt",
    "new_name": "new.txt"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uri": "cloudreve://my/Inspirations/old.txt",
    "new_name": "new.txt"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "type": 0,
        "id": "rpGq9ds5",
        "name": "new.txt",
        "permission": null,
        "created_at": "2025-05-24T14:17:08+08:00",
        "updated_at": "2025-05-24T14:29:13+08:00",
        "size": 0,
        "metadata": null,
        "path": "cloudreve://my/Inspirations/new.txt",
        "capability": "39/9",
        "owned": true,
        "primary_entity": "zOie"
    },
    "msg": ""
}
```

</details>


#### Move or copy files

```http
POST /file/move
```

- **分组**：File
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/move-or-copy-files-306530101e0>
- **文档更新**：2026-01-31

> Move or copy files to given destination.

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uris` | array&lt;string&gt; | 是 | List of [URI](https://docs.cloudreve.org/api/file-uri) of the files to be moved or copied. |
| `dst` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of thr destination folder.；示例：`cloudreve://my/alit` |
| `copy` | boolean \| null |  | Whether this is a copy operation. If set to `false` or `null`, move operation is performed. |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "uris": [
        "cloudreve://my/SIX%20-%20SIX.mp3",
        "cloudreve://my/Background.mp3"
    ],
    "dst": "cloudreve://my/alit"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uris": [
        "cloudreve://my/SIX%20-%20SIX.mp3",
        "cloudreve://my/Background.mp3"
    ],
    "dst": "cloudreve://my/alit"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `aggregated_error` | object \| null |  | Map of multiple error in batch request. The key is the failed resource ID, it could be a file URI or a resource ID, the value is a `Response`. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Create download URL

```http
POST /file/url
```

- **分组**：File
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/create-download-url-306560314e0>
- **文档更新**：2026-01-31

> Create a temporary anonymous URLs to download file content.

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Context-Hint` | string |  |  | `b832b998-7ece-4ffd-ba6b-afb64530ca70` | Optional context hint to speed up DB queries. You can get its value from the response of listing files. It is recommended to set this header if you need to perform action on files that are just listed by [List files](/list-files-300233178e0) API. |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uris` | array&lt;string&gt; | 是 | List of [URI](https://docs.cloudreve.org/api/file-uri) of the target files. |
| `download` | boolean \| null |  | Whether the desired URL is for downloading files.<br>For supported storage policy, browser will download file instead of previewing it directly if this field is set to  `true`. |
| `redirect` | boolean \| null |  | Only works if only 1 items presented in `uris`.<br>If set to `true`, the HTTP response will use 302 status code to redirect to target URL instead of returning result in JSON response. |
| `entity` | string \| null |  | Only works if only 1 items presented in `uris` and `archive` is `false`. Specify preferred ID of the file blob.<br>By default, latest version blob will be selected.；示例：`aO8j` |
| `use_primary_site_url` | boolean \| null |  | By default, the host domain of file URL will try to accommodate the actual `Host` that the client site requesting the API (If the `Host` is presented in primary/secondary site URL setting in dashboard). If you wish to force using primary site URL, please set this to `true`. |
| `skip_error` | boolean \| null |  | Whether to skip errors and return partial successful file URLs. If set to `false` or omited, the whole request will fail if errors occurs for any items in `uris`. |
| `archive` | boolean \| null |  | Whether to use server-side batch download.<br>If set to `true`, only one URl will be returned for multiple target files. This URL will trigger server-side archving for target files, resulting in one `.zip` file containing all target files. |
| `no_cache` | boolean \| null |  | Whether to disable blob URL cache. |

<details><summary>请求示例 · Server-side batch download</summary>

```json
{
    "uris": [
        "cloudreve://my/The%20Man.mp3",
        "cloudreve://my/Taylor%20Swift%20-%20Untouchable%20(Taylor%E2%80%99s%20Version).mp3",
        "cloudreve://my/%E9%81%A0%E9%87%8E%E3%81%B2%E3%81%8B%E3%82%8B%20-%20LOVE%202000.mp3",
        "…（共 4 项）"
    ],
    "archive": true
}
```

</details>

<details><summary>请求示例 · Get download URL for multiple files</summary>

```json
{
    "uris": [
        "cloudreve://my/The%20Man.mp3",
        "cloudreve://my/Taylor%20Swift%20-%20Untouchable%20(Taylor%E2%80%99s%20Version).mp3",
        "cloudreve://my/%E9%81%A0%E9%87%8E%E3%81%B2%E3%81%8B%E3%82%8B%20-%20LOVE%202000.mp3",
        "…（共 4 项）"
    ],
    "skip_error": true,
    "download": true
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uris": [
        "cloudreve://my/The%20Man.mp3",
        "cloudreve://my/Taylor%20Swift%20-%20Untouchable%20(Taylor%E2%80%99s%20Version).mp3",
        "cloudreve://my/%E9%81%A0%E9%87%8E%E3%81%B2%E3%81%8B%E3%82%8B%20-%20LOVE%202000.mp3",
        "…（共 4 项）"
    ],
    "archive": true
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `data.urls` | array&lt;object&gt; | 是 | List of file URL. |
| `data.urls[*].url` | string | 是 | URL to get the file, without authorization header required. |
| `data.urls[*].stream_saver_display_name` | string \| null |  | In some cases, browser/client should process the download with preferred download name. This field will be set to the preferred file name.；示例：`MyFile.mp3` |
| `data.expires` | string | 是 | The earliest expire time among the returned `urls`.；示例：`2025-06-10T12:06:55.011624+08:00` |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `aggregated_error` | object \| null |  | Map of multiple error in batch request. The key is the failed resource ID, it could be a file URI or a resource ID, the value is a `Response`. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "urls": [
            {
                "url": "http://localhost:5173/api/v4/file/archive/56bb8329-3afa-4137-9ebb-2a07b6ea19b9/archive.zip?sign=1CgU15Is0ezKeTVKE_OAu2tJ…（155 字符，已截断）"
            }
        ],
        "expires": "2025-06-10T11:15:01.186053+08:00"
    },
    "msg": ""
}
```

```json
{
    "code": 0,
    "data": {
        "urls": [
            {
                "url": "http://localhost:5173/api/v4/file/content/DprI3/0/The%20Man.mp3?download=true&sign=btoUMo1Z3K-i-zvUZ_YfCOr92up-tJXBrtJ4F…（142 字符，已截断）"
            },
            {
                "url": "http://localhost:5173/api/v4/file/content/Qynu9/0/Taylor%20Swift%20-%20Untouchable%20%28Taylor%E2%80%99s%20Version%29.mp…（200 字符，已截断）"
            },
            {
                "url": "http://localhost:5173/api/v4/file/content/8zJJC0/0/%E9%81%A0%E9%87%8E%E3%81%B2%E3%81%8B%E3%82%8B%20-%20LOVE%202000.mp3?d…（197 字符，已截断）"
            },
            "…（共 4 项）"
        ],
        "expires": "2025-06-10T12:06:55.011624+08:00"
    },
    "msg": ""
}
```

</details>


#### Restore from trash bin

```http
POST /file/restore
```

- **分组**：File
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/restore-from-trash-bin-306640902e0>
- **文档更新**：2026-01-31

> Restore deleted files in trash bin to its original location.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uris` | array&lt;string&gt; | 是 | List of [URI](https://docs.cloudreve.org/api/file-uri) of the target files. Filesystem must be `trash`. |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "uris": [
        "cloudreve://trash/ab470e1a-31dc-4794-b749-1a453d7837b2",
        "cloudreve://trash/46ef00c1-d489-43df-a717-8e21d1f52894"
    ]
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uris": [
        "cloudreve://trash/ab470e1a-31dc-4794-b749-1a453d7837b2",
        "cloudreve://trash/46ef00c1-d489-43df-a717-8e21d1f52894"
    ]
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `aggregated_error` | object \| null |  | Map of multiple error in batch request. The key is the failed resource ID, it could be a file URI or a resource ID, the value is a `Response`. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Delete file

```http
DELETE /file
```

- **分组**：File
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/delete-file-306637209e0>
- **文档更新**：2026-01-31

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uris` | array&lt;string&gt; | 是 | List of [URI](https://docs.cloudreve.org/api/file-uri) of the target files. |
| `unlink` | boolean \| null |  | Whether to keep physical files while recycling file blobs. This option only works if the user group have "Advanced delete option` enabed. |
| `skip_soft_delete` | boolean \| null |  | Whether to skip trash bin, directly delete those files. This option only works file file owner or administrators. |

<details><summary>请求示例 · Delete without trash bin</summary>

```json
{
    "uris": [
        "cloudreve://my/newfile.docx",
        "cloudreve://my/%E6%96%B0%E6%96%87%E4%BB%B6.txt",
        "cloudreve://my/%E7%BF%BB%E8%AF%91%E4%BD%9C%E4%B8%9A1.docx"
    ],
    "unlink": false,
    "skip_soft_delete": true
}
```

</details>

<details><summary>请求示例 · Move files to trash bin</summary>

```json
{
    "uris": [
        "cloudreve://my/newfile.docx",
        "cloudreve://my/%E6%96%B0%E6%96%87%E4%BB%B6.txt",
        "cloudreve://my/%E7%BF%BB%E8%AF%91%E4%BD%9C%E4%B8%9A1.docx"
    ],
    "unlink": false,
    "skip_soft_delete": false
}
```

</details>

<details><summary>请求示例 · Delete files in trash bin</summary>

```json
{
    "uris": [
        "cloudreve://trash/2e24002d-bbae-4345-8b92-844cc1f5e2a2"
    ],
    "unlink": false,
    "skip_soft_delete": true
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uris": [
        "cloudreve://my/newfile.docx",
        "cloudreve://my/%E6%96%B0%E6%96%87%E4%BB%B6.txt",
        "cloudreve://my/%E7%BF%BB%E8%AF%91%E4%BD%9C%E4%B8%9A1.docx"
    ],
    "unlink": false,
    "skip_soft_delete": true
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `aggregated_error` | object \| null |  | Map of multiple error in batch request. The key is the failed resource ID, it could be a file URI or a resource ID, the value is a `Response`. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Force unlock

```http
DELETE /file/lock
```

- **分组**：File
- **标签**：无需认证
- **源文档**：<https://cloudrevev4.apifox.cn/force-unlock-306639058e0>
- **文档更新**：2026-01-31

> If a file is locked by other user/application, file mutation might fail with errors like below:
> 
> ```json
> {
>     "code": 40073,
>     "data": [
>         {
>             "path": "cloudreve://my/newdfox.docx",
>             "token": "cool-lock0a4b4f68",
>             "owner": {
>                 "owner": "bnUn",
>                 "application": {
>                     "type": "viewer",
>                     "viewer_id": "af01b85b-f57d-46d2-8ad6-1d9b96548e78"
>                 }
>             },
>             "type": 0
>         }
>     ],
>     "msg": "Lock conflict",
>     "error": "conflict with locked resource: \"cloudreve://my/newdfox.docx\"",
>     "correlation_id": "64210cda-5bd1-4fe1-9102-77b86f768395"
> }
> ```
> The lock token `cool-lock0a4b4f68` in above example is only visable to file owners. This method can be used to force unlock files if the file owners wish to do so.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `tokens` | array&lt;string&gt; | 是 | List of lock tokens, can be retrieved in lock conflict error response. |

<details><summary>请求示例 · Example</summary>

```json
{
    "tokens": [
        "string"
    ]
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `aggregated_error` | object \| null |  | Map of multiple error in batch request. The key is the failed resource ID, it could be a file URI or a resource ID, the value is a `Response`. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Patch metadata

```http
PATCH /file/metadata
```

- **分组**：File
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/patch-metadata-306643896e0>
- **文档更新**：2026-01-31

> Modify [metadata](https://docs.cloudreve.org/api/metadata) of the given file.

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uris` | array&lt;string&gt; | 是 | List of [URI](https://docs.cloudreve.org/api/file-uri) of the target files. |
| `patches` | array&lt;object&gt; | 是 | List of metadata patches. |
| `patches[*].key` | string | 是 | Metadata key. For patch operation, only a set of selected key prefixs are allowed:<br>`sys:*`,`dav:*`, `customize:*`, `tag:*`.；示例：`customize:icon_color` |
| `patches[*].value` | string \| null |  | Value of the metadata. |
| `patches[*].remove` | boolean \| null |  | If set to `true`, metadata with given key will be removed. |

<details><summary>请求示例 · Set folder icon color</summary>

```json
{
    "uris": [
        "cloudreve://my/test_folder",
        "cloudreve://my/alit",
        "cloudreve://my/Inspirations"
    ],
    "patches": [
        {
            "key": "customize:icon_color",
            "value": "#d50000",
            "remove": false
        }
    ]
}
```

</details>

<details><summary>请求示例 · Remove folder color customization</summary>

```json
{
    "uris": [
        "cloudreve://my/Inspirations",
        "cloudreve://my/alit",
        "cloudreve://my/test_folder"
    ],
    "patches": [
        {
            "key": "customize:icon_color",
            "remove": true
        }
    ]
}
```

</details>

<details><summary>请求示例 · Set tags</summary>

```json
{
    "uris": [
        "cloudreve://my/test_folder",
        "cloudreve://my/alit",
        "cloudreve://my/Inspirations"
    ],
    "patches": [
        {
            "key": "tag:In Progress",
            "value": "#009688",
            "remove": false
        }
    ]
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uris": [
        "cloudreve://my/test_folder",
        "cloudreve://my/alit",
        "cloudreve://my/Inspirations"
    ],
    "patches": [
        {
            "key": "customize:icon_color",
            "value": "#d50000",
            "remove": false
        }
    ]
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `aggregated_error` | object \| null |  | Map of multiple error in batch request. The key is the failed resource ID, it could be a file URI or a resource ID, the value is a `Response`. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Mount storage policy

```http
PATCH /file/policy
```

- **分组**：File
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/mount-storage-policy-300251520e0>
- **文档更新**：2026-01-31

> This method mounts a folder to a given storage policy. All new files in this folder will prefer to use the mounted storage policy. This setting can be inherited by descendant folders if they're never mounted.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the folder.；示例：`cloudreve://my/Inspirations` |
| `policy_id` | string | 是 | ID of the storage policy. List of available storage policies can be get from [List available storage policies<br>](./list-available-storage-policies-308312707e0)；示例：`mqHp` |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "uri": "cloudreve://my/Inspirations",
    "policy_id": "mqHp"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uri": "cloudreve://my/Inspirations",
    "policy_id": "mqHp"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


#### Update view setting

```http
PATCH /file/view
```

- **分组**：File
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/update-view-setting-306842109e0>
- **文档更新**：2026-01-31

> Update view settings for given folder. Only owner of the folder can update view settings.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the target folder. |
| `view` | — |  | View settings. Set value to null to clear existing view settings for target folder. |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "uri": "cloudreve://my/Inspirations",
    "view": {
        "page_size": 50,
        "order": "updated_at",
        "order_direction": "desc",
        "view": "list",
        "thumbnail": true,
        "columns": [
            {
                "type": 0
            },
            {
                "type": 2
            },
            {
                "type": 8
            },
            "…（共 4 项）"
        ],
        "gallery_width": 50
    }
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "uri": "cloudreve://my/Inspirations",
    "view": {
        "page_size": 50,
        "order": "updated_at",
        "order_direction": "desc",
        "view": "list",
        "thumbnail": true,
        "columns": [
            {
                "type": 0
            },
            {
                "type": 2
            },
            {
                "type": 8
            },
            "…（共 4 项）"
        ],
        "gallery_width": 50
    }
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": "anim adipisicing ullamco dolore et"
}
```

</details>


### Share

#### Create share link

```http
PUT /share
```

- **分组**：Share
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/create-share-link-306853462e0>
- **文档更新**：2026-01-31

> Create a share link to given file. Only file owner or administrator can create share links.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `permissions` | object | 是 | Required in Pro edition. Permission setting of the share link. |
| `permissions.user_explicit` | object&lt;string, string&gt; |  | Map of explicit permission setting from user ID to boolset. |
| `permissions.group_explicit` | object&lt;string, string&gt; |  | Map of explicit permission setting from group ID to boolset. |
| `permissions.same_group` | string |  | Permission for users under the same group as the file owner. |
| `permissions.other` | string |  | Permission for users under the different groups as the file owner. |
| `permissions.anonymous` | string |  | Permission for anonymous users.；示例：`AQ==` |
| `permissions.everyone` | string |  | Permission for everyone else.；示例：`AQ==` |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the shared file or folder. |
| `is_private` | boolean \| null |  | Whether this share link is protected with addition password and hidden in user's profile. |
| `share_view` | boolean \| null |  | Whether view settings within the shared folder is exposed to other user. If `uri` points to a file, this field is appliable. |
| `expire` | integer \| null |  | Number of seconds after which the link will be expired. Empty value means permanent link.；示例：`864000` |
| `price` | integer \| null |  | Only in Pro edition. Set the price (in points) to pay for this link.；示例：`20` |
| `password` | string \| null |  | Set custom share link password if `is_private` is `true`.；默认/约束：长度 ≤ 32；示例：`123123` |
| `show_readme` | boolean \| null |  | Whether client UI should automatically render and shoe `README.md` file. Only for share folder. |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "permissions": {
        "anonymous": "BQ==",
        "everyone": "AQ=="
    },
    "uri": "cloudreve://my/Inspirations",
    "is_private": true,
    "share_view": true,
    "expire": 604800,
    "price": 20
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "permissions": {
        "anonymous": "BQ==",
        "everyone": "AQ=="
    },
    "uri": "cloudreve://my/Inspirations",
    "is_private": true,
    "share_view": true,
    "expire": 604800,
    "price": 20
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | string \| null | 是 | URL of the share link. The formt is `{siteURL}/s/{Share ID}/{Password}`. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": "http://localhost:5173/s/g2guA/gcqzfaze",
    "msg": ""
}
```

```json
{
    "code": 0,
    "data": "http://localhost:5173/s/g2guA",
    "msg": ""
}
```

</details>


#### Edit share link

```http
POST /share/{id}
```

- **分组**：Share
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/edit-share-link-306856561e0>
- **文档更新**：2026-01-31

> Create a share link to given file. Only file owner or administrator can create share links.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `id` | string | 是 |  | `LJ6cM` | ID of the share link. |

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `permissions` | object | 是 | Required in Pro edition. Permission setting of the share link. |
| `permissions.user_explicit` | object&lt;string, string&gt; |  | Map of explicit permission setting from user ID to boolset. |
| `permissions.group_explicit` | object&lt;string, string&gt; |  | Map of explicit permission setting from group ID to boolset. |
| `permissions.same_group` | string |  | Permission for users under the same group as the file owner. |
| `permissions.other` | string |  | Permission for users under the different groups as the file owner. |
| `permissions.anonymous` | string |  | Permission for anonymous users.；示例：`AQ==` |
| `permissions.everyone` | string |  | Permission for everyone else.；示例：`AQ==` |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the shared file or folder. |
| `share_view` | boolean \| null |  | Whether view settings within the shared folder is exposed to other user. If `uri` points to a file, this field is appliable. |
| `expire` | integer \| null |  | Number of seconds after which the link will be expired. Empty value means permanent link.；示例：`864000` |
| `price` | integer \| null |  | Only in Pro edition. Set the price (in points) to pay for this link.；示例：`20` |
| `show_readme` | boolean \| null |  | Whether client UI should automatically render and shoe `README.md` file. Only for share folder. |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "permissions": {
        "anonymous": "BQ==",
        "everyone": "AQ=="
    },
    "uri": "cloudreve://my/Inspirations",
    "share_view": true,
    "expire": 604800,
    "price": 20
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "permissions": {
        "anonymous": "BQ==",
        "everyone": "AQ=="
    },
    "uri": "cloudreve://my/Inspirations",
    "share_view": true,
    "expire": 604800,
    "price": 20
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | string \| null | 是 | URL of the share link. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": "http://localhost:5173/s/g2guA/gcqzfaze",
    "msg": ""
}
```

</details>


#### Get share link info

```http
GET /share/info/{id}
```

- **分组**：Share
- **标签**：认证可选
- **源文档**：<https://cloudrevev4.apifox.cn/get-share-link-info-306869986e0>
- **文档更新**：2026-01-31

> Get share link info from ID.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `id` | string | 是 |  | `g2guA` | ID of the share link. Can be parsed from `Username` part of the [URI](https://docs.cloudreve.org/api/file-uri) of the shared file or the short link created in [Create share link](./create-share-link-306853462e0) |

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `password` | string |  |  | `gcqzfaze` | Password of the share link for private share.  Can be parsed from `Password` part of the [URI](https://docs.cloudreve.org/api/file-uri) of the shared file or the short link created in [Create share link](./create-share-link-306853462e0) |
| `count_views` | boolean |  |  | `true` | If set to `true`, the visited counter of the share link will be increased. |
| `owner_extended` | boolean |  |  | `true` | If set to `true` and the requestor is the owner of the share, additional fields like `source_uri` will be available in the response. |

**Header 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `X-Cr-Purchase-Ticket` | string |  |  | `1f63aa26-edc0-40ce-950a-cb4d4323158e` | Can be used to authenticate to paid share links with a anonymous identity. The ticket value can be obtained after an anonymous user purchase a paid share link. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | — | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "id": "g2guA",
        "name": "Inspirations",
        "visited": 0,
        "price": 20,
        "expires": "2025-06-17T16:16:39+08:00",
        "unlocked": true,
        "source_type": 1,
        "owner": {
            "id": "bnUn",
            "email": "luke@skywalker.com",
            "nickname": "Luke Skywalker",
            "avatar": "file",
            "created_at": "2023-08-06T19:21:59+08:00"
        },
        "created_at": "2025-06-10T16:16:39+08:00",
        "expired": false,
        "url": "http://localhost:5173/s/g2guA/gcqzfaze",
        "permission_setting": {
            "same_group": null,
            "everyone": "AQ==",
            "other": null,
            "anonymous": "BQ==",
            "group_explicit": {},
            "user_explicit": {}
        },
        "is_private": true,
        "password": "gcqzfaze",
        "share_view": true,
        "source_uri": "cloudreve://bnUn@my/Inspirations"
    },
    "msg": ""
}
```

</details>


#### List my share links

```http
GET /share
```

- **分组**：Share
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/list-my-share-links-307857044e0>
- **文档更新**：2026-01-31

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `page_size` | integer | 是 | ≥ 10 ≤ 100 | `10` | Page size. |
| `order_by` | string |  |  |  | Field name for ordering. |
| `order_direction` | string |  |  | `asc` |  |
| `next_page_token` | string |  |  |  | Token for requesting next page. Empty value means requesting the first page. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "shares": [
            {
                "id": "g2guA",
                "name": "Inspirations",
                "visited": 0,
                "price": 20,
                "expires": "2025-06-17T16:16:39+08:00",
                "unlocked": true,
                "source_type": 1,
                "owner": {
                    "id": "bnUn",
                    "email": "luke@skywalker.com",
                    "nickname": "Luke Skywalker",
                    "avatar": "file",
                    "created_at": "2023-08-06T19:21:59+08:00"
                },
                "created_at": "2025-06-10T16:16:39+08:00",
                "expired": false,
                "url": "http://localhost:5173/s/g2guA/gcqzfaze",
                "permission_setting": {
                    "same_group": null,
                    "everyone": "AQ==",
                    "other": null,
                    "anonymous": "BQ==",
                    "group_explicit": {},
                    "user_explicit": {}
                },
                "is_private": true,
                "password": "gcqzfaze",
                "share_view": true
            },
            {
                "id": "8X9FD",
                "name": "新文件2.txt",
                "visited": 17,
                "downloaded": 2,
                "unlocked": true,
                "source_type": 0,
                "owner": {
                    "id": "bnUn",
                    "email": "luke@skywalker.com",
                    "nickname": "Luke Skywalker",
                    "avatar": "file",
                    "created_at": "2023-08-06T19:21:59+08:00"
                },
                "created_at": "2025-06-05T10:27:18+08:00",
                "expired": false,
                "url": "http://localhost:5173/s/8X9FD",
                "permission_setting": {
                    "same_group": null,
                    "everyone": "AQ==",
                    "other": null,
                    "anonymous": "AQ==",
                    "group_explicit": {},
                    "user_explicit": {}
                }
            }
        ],
        "pagination": {
            "page": 0,
            "page_size": 50,
            "is_cursor": true
        }
    },
    "msg": ""
}
```

</details>


#### Delete share link

```http
DELETE /share/{id}
```

- **分组**：Share
- **标签**：
- **源文档**：<https://cloudrevev4.apifox.cn/delete-share-link-307859874e0>
- **文档更新**：2026-01-31

> Only the ower of the share link of administrators can delete it.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `id` | string | 是 |  | `LJ6cM` | ID of the share link. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


### VAS

#### Create a payment

```http
PUT /vas/payment
```

- **分组**：VAS / Payment
- **标签**：认证可选、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/create-a-payment-307864413e0>
- **文档更新**：2026-01-31

> Create a payment for given product.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `product` | object | 是 | Target product. |
| `product.type` | integer | 是 | Type of the product.；枚举：`1`, `2`, `3`, `4` |
| `product.share_link_id` | string \| null |  | ID of the paid share link. Only required if `type` is `3`.；示例：`LJ6cM` |
| `product.sku_id` | string \| null |  | SKU ID for user group or storage packs. Only required if `type` is `2` or `3`.；示例：`8ff2cceb-b4e6-4fa8-a934-04900a2e8699` |
| `quantity` | integer | 是 | Quantity of the product. For points product, this is the count of purchasing points.；默认/约束：≥ 1 |
| `provider_id` | string \| null |  | ID of the payment provider. Empty value means paying using points.<br>List of available payment providers can be get from `payment` in the response of [Get site settings](./get-site-settings-289489676e0) under `vas` section.；示例：`a840b559-001c-484f-bf4c-6c1f51edf041` |
| `email` | string |  | Email of the payment owner to send receipt. Only required when `Authorization` header is missing. |
| `language` | string |  | Language code of the receipt email. Only appliable when `Authorization` header is missing.；示例：`en-US` |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "product": {
        "type": 3,
        "sku_id": "ea602ab6-bd1e-40c3-b674-bef18fda7fa9"
    },
    "quantity": 1,
    "email": "",
    "provider_id": "8ff2cceb-b4e6-4fa8-a934-04900a2e8699",
    "language": "zh-CN"
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "product": {
        "type": 3,
        "sku_id": "ea602ab6-bd1e-40c3-b674-bef18fda7fa9"
    },
    "quantity": 1,
    "email": "",
    "provider_id": "8ff2cceb-b4e6-4fa8-a934-04900a2e8699",
    "language": "zh-CN"
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `data.payment` | object | 是 | Details of the payment. |
| `data.payment.id` | string | 是 | ID of the payment.；示例：`z3ES6` |
| `data.payment.trade_no` | string | 是 | Trade number of the payment.；示例：`20250612135734002717035291` |
| `data.payment.name` | string | 是 | Title of the payment.；示例：`10 GB Storage Pack` |
| `data.payment.status` | string | 是 | Status of the payment.；枚举：`created`, `paid`, `fulfilled`, `fulfill_failed`, `canceled`；示例：`created` |
| `data.payment.qyt` | integer | 是 | Quantity of desired product.；示例：`5` |
| `data.payment.price_unit` | integer \| null |  | Price for one product, in the minimum currency unit, or in points.；示例：`50000` |
| `data.payment.price_id` | string |  | ISO [currency code](https://docs.cloudreve.org/en/payment/official#currency-symbol). Empty value means paying by points.；示例：`CNY` |
| `data.payment.price_mark` | string \| null |  | [Currency symbol](https://docs.cloudreve.org/en/payment/official#currency-symbol). Empty value means paying by points.；示例：`$` |
| `data.payment.price_one_unit` | integer | 是 | Minimum [currency unit](https://docs.cloudreve.org/en/payment/official#currency-unit). Empty value means paying by points. |
| `data.payment.created_at` | string | 是 | Datetime when the payment is created.；示例：`2025-06-12T13:57:35+08:00` |
| `data.payment.updated_at` | string | 是 | Datetime when the payment is updated.；示例：`2025-06-12T13:57:35+08:00` |
| `data.payment.product_type` | integer | 是 | Type of the product.；枚举：`1`, `2`, `3`, `4` |
| `data.payment.ticket` | string \| null |  | The access ticket for paid share. Only presented when an anonymous user purshaed a paid share link. It can be used in `X-Cr-Purchase-Ticket` to proof purchasing and access file related APIs.；示例：`d6695b49-1eca-4975-813f-0dafd90c1705` |
| `data.request` | object | 是 | Additional info to initiate a payment. |
| `data.request.payment_needed` | boolean \| null |  | Whether following payment is needed. For payments using points, this is `false`. |
| `data.request.url` | string \| null |  | URL to the payment page. |
| `data.request.qr_code_preferred` | boolean |  | If `true`, a QR Code is preferred to be shown to users. The content of the QR Code is `url`. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "payment": {
            "id": "1XbTb",
            "trade_no": "20250612141601003370839825",
            "name": "123",
            "status": "created",
            "qyt": 4,
            "price_unit": 100,
            "price_id": "CNY",
            "price_mark": "¥",
            "price_one_unit": 100,
            "created_at": "2025-06-12T14:16:02.794208+08:00",
            "updated_at": "2025-06-12T14:16:02.794208+08:00",
            "product_type": 3
        },
        "request": {
            "payment_needed": true,
            "url": "https://checkout.stripe.com/c/pay/cs_test_a1FJraiSgMa6w5V3BZ39lxvgTRjhoV6KEI6jfE9Ws9GuNpI6qVjfnkuyZV#fidkdWxOYHwnPyd1blp…（359 字符，已截断）",
            "qr_code_preferred": false
        }
    },
    "msg": ""
}
```

```json
{
    "code": 0,
    "data": {
        "payment": {
            "id": "BZySn",
            "trade_no": "20250612141628004288434913",
            "name": "123",
            "status": "created",
            "qyt": 3,
            "price_unit": 100,
            "created_at": "2025-06-12T14:16:28.043417+08:00",
            "updated_at": "2025-06-12T14:16:28.043417+08:00",
            "product_type": 3
        },
        "request": {
            "payment_needed": false,
            "qr_code_preferred": false
        }
    },
    "msg": ""
}
```

</details>


#### Get payment status

```http
GET /vas/payment/status/{id}/{trade_no}
```

- **分组**：VAS / Payment
- **标签**：认证可选、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/get-payment-status-307895484e0>
- **文档更新**：2026-01-31

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `id` | string | 是 |  | `1XbTb` | ID of the payment. |
| `trade_no` | string | 是 |  | `20250612141601003370839825` | Trade number of the payment. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "id": "1XbTb",
        "trade_no": "20250612141601003370839825",
        "name": "123",
        "status": "created",
        "qyt": 4,
        "price_unit": 100,
        "price_id": "CNY",
        "price_mark": "¥",
        "price_one_unit": 100,
        "created_at": "2025-06-12T14:16:03+08:00",
        "updated_at": "2025-06-12T14:16:03+08:00",
        "product_type": 3
    },
    "msg": ""
}
```

</details>


#### Check gift code

```http
GET /vas/giftcode/{code}
```

- **分组**：VAS / GiftCode
- **标签**：需要认证（Bearer Token）、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/check-gift-code-307898851e0>
- **文档更新**：2026-01-31

> Get details of given gift code, but it does not process redemption.

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `code` | string | 是 |  | `d6695b49-1eca-4975-813f-0dafd90c1705` | Gift code. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `data.name` | string | 是 | Name of the product.；示例：`Points` |
| `data.qyt` | number | 是 | Quantity of the product included in the gift code.；默认/约束：≥ 1；示例：`100` |
| `data.duration` | integer \| null |  | Duration of the group or storage pack product in one `qyt`.；示例：`864000` |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "name": "Points",
        "qyt": 1
    },
    "msg": ""
}
```

</details>


#### Redeem gift code

```http
POST /vas/giftcode/{code}/redeem
```

- **分组**：VAS / GiftCode
- **标签**：需要认证（Bearer Token）、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/redeem-gift-code-307899774e0>
- **文档更新**：2026-01-31

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `code` | string | 是 |  | `d6695b49-1eca-4975-813f-0dafd90c1705` | Gift code. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


### Group

#### List groups

```http
GET /group/list
```

- **分组**：Group
- **标签**：需要认证（Bearer Token）、Pro
- **源文档**：<https://cloudrevev4.apifox.cn/list-groups-308383497e0>
- **文档更新**：2026-01-31

> List all user groups.

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | array \| null | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": [
        {
            "id": "z4u4",
            "name": "Admin"
        },
        {
            "id": "1AI8",
            "name": "User"
        }
    ],
    "msg": ""
}
```

</details>


### WebDAV

#### List accounts

```http
GET /devices/dav
```

- **分组**：WebDAV
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/list-accounts-308386165e0>
- **文档更新**：2026-01-31

> List all WebDAV accounts under authenticated user.

**Query 参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `page_size` | integer | 是 | ≥ 10 ≤ 100 | `50` | Page size. |
| `next_page_token` | string |  |  |  | Token for requesting next page. Empty value means requesting the first page. |

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | array \| null | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "data": {
        "accounts": [
            {
                "id": "4ycW",
                "created_at": "2025-06-13T13:37:27+08:00",
                "name": "my files",
                "uri": "cloudreve://my",
                "password": "f6zxgh7j4yo3vuvtdpcxd6na89efvmpo",
                "options": ""
            },
            {
                "id": "WNuO",
                "created_at": "2023-12-04T18:51:42+08:00",
                "name": "test",
                "uri": "cloudreve://Y8bCn@share",
                "password": "ery99robfkr7oxhwqp6hbshpus782l5k",
                "options": "AA=="
            }
        ],
        "pagination": {
            "page": 0,
            "page_size": 50,
            "is_cursor": true
        }
    },
    "msg": ""
}
```

</details>


#### Create account

```http
PUT /devices/dav
```

- **分组**：WebDAV
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/create-account-308388845e0>
- **文档更新**：2026-01-31

> Create a new WebDAV account.

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the relative root folder. |
| `name` | string | 是 | Annotation of the account.；默认/约束：长度 ≥ 1 长度 ≤ 255 |
| `readonly` | boolean \| null |  | Whether this account is readonly. |
| `proxy` | boolean \| null |  | Whether reverse proxy is enabled for this account. |
| `disable_sys_files` | boolean \| null |  | Whehter system file with leading `.` should be blocked from being uploaded. |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "name": "new account",
    "uri": "cloudreve://my/0",
    "proxy": true,
    "readonly": true
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "name": "new account",
    "uri": "cloudreve://my/0",
    "proxy": true,
    "readonly": true
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "id": "YnCp",
        "created_at": "2025-06-13T13:43:14.421686+08:00",
        "name": "new account",
        "uri": "cloudreve://my/0",
        "password": "kkf138mdipcwghkodndepu6sjasn9q0j",
        "options": "Aw=="
    },
    "msg": ""
}
```

</details>


#### Update account

```http
PATCH /devices/dav/{id}
```

- **分组**：WebDAV
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/update-account-308389580e0>
- **文档更新**：2026-01-31

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `id` | string | 是 |  | `YnCp` | ID of the existing WebDAV account. |

**请求体** · `application/json`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the relative root folder. |
| `name` | string | 是 | Annotation of the account.；默认/约束：长度 ≥ 1 长度 ≤ 255 |
| `readonly` | boolean \| null |  | Whether this account is readonly. |
| `proxy` | boolean \| null |  | Whether reverse proxy is enabled for this account. |
| `disable_sys_files` | boolean \| null |  | Whehter system file with leading `.` should be blocked from being uploaded. |

<details><summary>请求示例 · Example 1</summary>

```json
{
    "name": "new account",
    "uri": "cloudreve://my/002i8OT6osgrXrQEqPp1mMqB9UfxjB0q",
    "proxy": true,
    "readonly": true
}
```

</details>

<details><summary>默认请求体示例</summary>

```json
{
    "name": "new account",
    "uri": "cloudreve://my/002i8OT6osgrXrQEqPp1mMqB9UfxjB0q",
    "proxy": true,
    "readonly": true
}
```

</details>

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | object | 是 |  |
| `code` | integer |  | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

> ⚠️ 表中 `object` 且无说明的字段，是上游文档**未声明 schema** 的空壳。
> 下方 JSON 样例可参考，但真实字段请以 Cloudreve 源码为准。

```json
{
    "code": 0,
    "data": {
        "id": "YnCp",
        "created_at": "2025-06-13T13:43:14+08:00",
        "name": "new account",
        "uri": "cloudreve://my/002i8OT6osgrXrQEqPp1mMqB9UfxjB0q",
        "password": "kkf138mdipcwghkodndepu6sjasn9q0j",
        "options": "Aw=="
    },
    "msg": ""
}
```

</details>


#### Delete account

```http
DELETE /devices/dav/{id}
```

- **分组**：WebDAV
- **标签**：需要认证（Bearer Token）
- **源文档**：<https://cloudrevev4.apifox.cn/delete-account-308390000e0>
- **文档更新**：2026-01-31

**路径参数**

| 名称 | 类型 | 必填 | 默认/约束 | 示例 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `id` | string | 是 |  | `YnCp` | ID of the existing WebDAV account. |

**请求体** · `none`

**响应**

<details><summary><code>200</code> Success · json</summary>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

```json
{
    "code": 0,
    "msg": ""
}
```

</details>


## 数据模型详情

### Activity

- **模型 ID**：`170779161`
- **源文档**：<https://cloudrevev4.apifox.cn/activity-170779161d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | ID of the activity.；示例：`gAynS6` |
| `content` | object | 是 | Content and additional props of the activity. |
| `content.category` | integer | 是 | Category of this log. Definition can be found in [`explorer.ts`](https://github.com/cloudreve/frontend/blob/master/src/api/explorer.ts#L20).；示例：`21` |
| `content.exts` | object |  | Extra key-value props. |
| `content.original_name` | string \| null |  | Original name of the file in renaming operation.；示例：`file.txt` |
| `content.new_name` | string \| null |  | New name of the file in renaming operation.；示例：`file_new.txt` |
| `content.from` | string \| null |  | URI of the source file.；示例：`cloudreve://my/text.docx` |
| `content.to` | string \| null |  | URI of the destination file.；示例：`cloudreve://s4Fd5@share/text.docx` |
| `content.entity_create_time` | string \| null |  | Entity creation datetime.；示例：`2025-05-23T11:15:44+08:00` |
| `content.storage_policy_id` | string \| null |  | ID of the correlated storage policy.；示例：`zDF3` |
| `content.storage_policy` | string \| null |  | Name of the correlated storage policy.；示例：`Default storage policy` |
| `created_at` | string | 是 | Datetime when the activity is triggered.；示例：`2024-05-29T14:12:47+08:00` |
| `user` | object |  |  |
| `user.id` | string |  | ID of the user.；示例：`6JIo` |
| `user.email` | string \| null |  | Email of the user. For anonymous session, it is empty. |
| `user.nickname` | string \| null |  | Display name of the user.；示例：`Johnny Zhang` |
| `user.created_at` | string |  | Time at which the user is created. For anonymous session, this value is invalid.；示例：`2023-08-06T19:21:59+08:00` |
| `user.group` | object | 是 |  |
| `user.group.id` | string | 是 | ID of the group.；示例：`1AI8` |
| `user.group.name` | string | 是 | Name of the group.；示例：`Admin` |
| `user.avatar` | string \| null |  | Source type of the profile picture. Empty value indicates no profile picture.；枚举：`file`, `gravatar`；示例：`file` |
| `user.share_links_in_profile` | string \| null |  | What type of share link is visable in user's profile.；枚举：`[Empty string]`, `all_share`, `hide_share` |
| `version_id` | string \| null |  | ID of the version blob correlated to this activity (if any).；示例：`zBmHe` |

引用到的模型：[`Group`](#group)、[`LogEntry`](#logentry)、[`User`](#user)


### ArchivedFile

- **模型 ID**：`198129178`
- **源文档**：<https://cloudrevev4.apifox.cn/archivedfile-198129178d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `name` | string | 是 | Path of the file in the archive.；示例：`web/cmaps/Adobe-CNS1-UCS2.bcmap` |
| `size` | integer | 是 | Size of the file uncompressed.；示例：`41193` |
| `updated_at` | string | 是 | Datetime when the file is modified.；示例：`2024-12-31T16:26:12Z` |
| `is_directory` | boolean \| null |  | Whether this is a directory instead of a file. |


### ArchiveWorkflowService

- **模型 ID**：`169468638`
- **源文档**：<https://cloudrevev4.apifox.cn/archiveworkflowservice-169468638d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `src` | array&lt;string&gt; | 是 | Source file URIs. |
| `dst` | string | 是 | URI of destination folder to store output files.；示例：`cloudreve://my/dst` |
| `preferred_node_id` | string |  | Select preferred node to handle this task. Only available in pro edition. Option of nodes can be get from [List available nodes](./list-available-nodes-308315715e0).；示例：`aO9z` |
| `encoding` | string |  | Encoding charset of the source archive file. By default it's `utf8`.；示例：`gb18030` |
| `password` | string \| null |  | Optional paassword for `zip` or `7z` archive files. |
| `file_mask` | array \| null |  | List of files to select. If presented, only files in this list, or contains any of it as prefix will be extracted. |


### CaptchaFields

- **模型 ID**：`163780045`
- **源文档**：<https://cloudrevev4.apifox.cn/captchafields-163780045d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `captcha` | string \| null |  | User input value of the graphical CAPTCHA. Required if graphic CAPTCHA enabled for current action.；示例：`z3ds` |
| `ticket` | string \| null |  | Ticket/Token of the CAPTCHA. Required if CAPTCHA is enabled for current action. Can be obtained from [Get CAPTCHA](apifox://link/endpoint/289470260).；示例：`4qXv7KmbYajJ0yFDKcmJ` |


### CreateDavAccountService

- **模型 ID**：`175832323`
- **源文档**：<https://cloudrevev4.apifox.cn/createdavaccountservice-175832323d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the relative root folder. |
| `name` | string | 是 | Annotation of the account.；默认/约束：长度 ≥ 1 长度 ≤ 255 |
| `readonly` | boolean \| null |  | Whether this account is readonly. |
| `proxy` | boolean \| null |  | Whether reverse proxy is enabled for this account. |
| `disable_sys_files` | boolean \| null |  | Whehter system file with leading `.` should be blocked from being uploaded. |


### CustomHTML

- **模型 ID**：`184470579`
- **源文档**：<https://cloudrevev4.apifox.cn/customhtml-184470579d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `headless_footer` | string \| null |  | Custom HTML to inject at the footer of landing page. |
| `headless_bottom` | string \| null |  | Custom HTML to inject at the bottom of landing page, stil within the white border. |
| `sidebar_bottom` | string \| null |  | Custom HTML to inject at the footer of the sidebar navigation. |


### CustomNavItem

- **模型 ID**：`184470339`
- **源文档**：<https://cloudrevev4.apifox.cn/customnavitem-184470339d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `icon` | string | 是 | Iconify icon name.；示例：`fluent:comment-multiple-24-regular` |
| `name` | string | 是 | Display name.；示例：`Get help` |
| `url` | string | 是 | URL to reidrect to after user clicked this item. |


### CustomProps

- **模型 ID**：`184464294`
- **源文档**：<https://cloudrevev4.apifox.cn/customprops-184464294d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | ID of the custom props. You can get the corresponding metadata key by appending `props:` prefix.；示例：`department` |
| `name` | string | 是 | Display name of the propertity.；示例：`Department` |
| `type` | string | 是 | Type of the input component.；枚举：`text`, `number`, `boolean`, `select`, `multi_select`, `link`, `rating`；示例：`rating` |
| `max` | string \| null |  | Maximum length for text fields, maximum value for number/rating field. |
| `min` | string \| null |  | Minimum length for text fields, minimum value for number field. |
| `default` | string \| null |  | Default value in string. |
| `options` | array \| null |  | Options for selection component. |
| `icon` | string |  | Optional icon name from Iconify.；示例：`fluent:organization-24-filled` |


### DavAccount

- **模型 ID**：`175830557`
- **源文档**：<https://cloudrevev4.apifox.cn/davaccount-175830557d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | ID of the WebDAV account.；示例：`WNuO` |
| `created_at` | string | 是 | Datetime when the account is created.；示例：`2023-12-04T18:51:42+08:00` |
| `name` | string | 是 | Annotation of this account.；示例：`My account` |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the root folder.；示例：`cloudreve://my` |
| `password` | string | 是 | Generated password of this account.；示例：`f6zxgh7j4yo3vuvtdpcxd6na89efvmpo` |
| `options` | string | 是 | [Boolset](https://docs.cloudreve.org/api/boolset) encoded account options. |


### Entity

- **模型 ID**：`170756144`
- **源文档**：<https://cloudrevev4.apifox.cn/entity-170756144d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | ID of the blob.；示例：`OlNQfZ` |
| `size` | integer | 是 | Size of the blob.；示例：`323595` |
| `type` | integer | 是 | Type of the blob.；枚举：`0` = Version, `1` = Thumbnail, `2` = LivePhoto |
| `created_at` | string | 是 | Datetime when the blob is created.；示例：`2025-05-24T02:31:17+08:00` |
| `storage_policy` | — |  |  |
| `created_by` | object | 是 |  |
| `created_by.id` | string |  | ID of the user.；示例：`6JIo` |
| `created_by.email` | string \| null |  | Email of the user. For anonymous session, it is empty. |
| `created_by.nickname` | string \| null |  | Display name of the user.；示例：`Johnny Zhang` |
| `created_by.created_at` | string |  | Time at which the user is created. For anonymous session, this value is invalid.；示例：`2023-08-06T19:21:59+08:00` |
| `created_by.group` | object | 是 |  |
| `created_by.group.id` | string | 是 | ID of the group.；示例：`1AI8` |
| `created_by.group.name` | string | 是 | Name of the group.；示例：`Admin` |
| `created_by.avatar` | string \| null |  | Source type of the profile picture. Empty value indicates no profile picture.；枚举：`file`, `gravatar`；示例：`file` |
| `created_by.disable_view_sync` | string \| null |  | Whether syncing view setting to server is enabled. |
| `created_by.share_links_in_profile` | string \| null |  | What type of share link is visable in user's profile.；枚举：`[Empty string]`, `all_share`, `hide_share` |
| `encrypted_with` | string \| null |  | If this blob is encrypted, this will be the cipher name.；示例：`aes-256-ctr` |

引用到的模型：[`Group`](#group)、[`StoragePolicy`](#storagepolicy)、[`User`](#user)


### ExchangeToken

- **模型 ID**：`243888619`
- **源文档**：<https://cloudrevev4.apifox.cn/exchangetoken-243888619d0>

> Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `access_token` | string | 是 | Short lived access token, can be directly used to authenticate for all API calls.；示例：`eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoiYWNjZXNzIiwic3ViIjoibHB1YSIsImV4cCI6MTc0NTY1NDMwOCwibmJmIjoxNzQ1NjUwNzA4fQ.n2z8AY-A9GC-CymOsLSA8ruV3vYgNJd27MXRcm4bVu8` |
| `token_type` | string | 是 | Fixed value `Bearer`.；示例：`Bearer` |
| `expires_in` | integer | 是 | Seconds until the `access_token` expires.；示例：`3600` |
| `refresh_token_expires_in` | integer \| null |  | Seconds until the `refresh_token` expires.；示例：`7776000` |
| `refresh_token` | string \| null |  | Refresh token can be used to get new pair of `access_token` and `refresh_token`. This is only presented if `offline_access` scope is grantged.；示例：`eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsInN1YiI6ImxwdWEiLCJleHAiOjE3NjEyMDI3MDgsIm5iZiI6MTc0NTY1MDcwOCwic3RhdGVfaGFzaCI6Ikk1OCtSbmsrTHVpTkxBbjBqek9KNG45OUorV3hqL0pzbjJoRVYrUXBhelE9In0.KoechX6_A2NeVcfFAlHkRLk572hjPKepP0XWfbvBxZY` |
| `scope` | string | 是 | List of granted scopes, joined with blank spaces.；示例：`openid offline_access File.Read` |


### ExplorerView

- **模型 ID**：`174729066`
- **源文档**：<https://cloudrevev4.apifox.cn/explorerview-174729066d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `page_size` | integer | 是 | The number of items to display per page.；默认/约束：≥ 50 |
| `order` | string |  | The field to order the results by.；默认/约束：长度 ≤ 255 |
| `order_direction` | string |  | The direction to order the results.；枚举：`asc`, `desc` |
| `view` | string |  | The view mode for the explorer.；枚举：`list`, `grid`, `gallery` |
| `thumbnail` | boolean |  | Whether to display thumbnails in grid view. |
| `gallery_width` | integer |  | The width of a single item in gallery view.；默认/约束：≥ 50 ≤ 500 |
| `columns` | array&lt;object&gt; |  | The columns to display in the list view. |
| `columns[*].type` | integer | 是 | Column type ID, predefined in [Column.tsx](https://github.com/cloudreve/frontend/blob/master/src/component/FileManager/Explorer/ListView/Column.tsx).；默认/约束：≥ 0 |
| `columns[*].width` | integer \| null |  | Width of the column in px. Default width will be used for null value. |
| `columns[*].props` | object \| null |  |  |

引用到的模型：[`ListViewColumn`](#listviewcolumn)


### ExtendedInfo

- **模型 ID**：`170757286`
- **源文档**：<https://cloudrevev4.apifox.cn/extendedinfo-170757286d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `storage_policy` | — |  | Preferred storage policy of this file or folder. Note that it might not be the one used by this file's blobs. |
| `storage_policy_inherited` | boolean | 是 | Only applies to folders. Indicating whether this storage policy setting is inherited from parent folders. |
| `storage_used` | integer | 是 | Storage used by this file, equals to sum of size for all referred blobs.；示例：`331469` |
| `shares` | array \| null |  | List of share links for this file. |
| `entities` | array \| null |  |  |
| `permissions` | — |  | Permission setting for this file. |
| `direct_links` | array \| null |  | List of redirected direct links. Only visable to file owners or administrators. |

引用到的模型：[`Entity`](#entity)、[`Group`](#group)、[`PermissionSetting`](#permissionsetting)、[`Share`](#share)、[`StoragePolicy`](#storagepolicy)、[`User`](#user)


### FileActivitiesResponse

- **模型 ID**：`170781519`
- **源文档**：<https://cloudrevev4.apifox.cn/fileactivitiesresponse-170781519d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `activities` | array&lt;object&gt; | 是 |  |
| `activities[*].id` | string | 是 | ID of the activity.；示例：`gAynS6` |
| `activities[*].content` | object | 是 | Content and additional props of the activity. |
| `activities[*].content.category` | integer | 是 | Category of this log. Definition can be found in [`explorer.ts`](https://github.com/cloudreve/frontend/blob/master/src/api/explorer.ts#L20).；示例：`21` |
| `activities[*].content.exts` | object |  | Extra key-value props. |
| `activities[*].content.original_name` | string \| null |  | Original name of the file in renaming operation.；示例：`file.txt` |
| `activities[*].content.new_name` | string \| null |  | New name of the file in renaming operation.；示例：`file_new.txt` |
| `activities[*].content.from` | string \| null |  | URI of the source file.；示例：`cloudreve://my/text.docx` |
| `activities[*].content.to` | string \| null |  | URI of the destination file.；示例：`cloudreve://s4Fd5@share/text.docx` |
| `activities[*].content.entity_create_time` | string \| null |  | Entity creation datetime.；示例：`2025-05-23T11:15:44+08:00` |
| `activities[*].content.storage_policy_id` | string \| null |  | ID of the correlated storage policy.；示例：`zDF3` |
| `activities[*].content.storage_policy` | string \| null |  | Name of the correlated storage policy.；示例：`Default storage policy` |
| `activities[*].created_at` | string | 是 | Datetime when the activity is triggered.；示例：`2024-05-29T14:12:47+08:00` |
| `activities[*].user` | object |  |  |
| `activities[*].user.id` | string |  | ID of the user.；示例：`6JIo` |
| `activities[*].user.email` | string \| null |  | Email of the user. For anonymous session, it is empty. |
| `activities[*].user.nickname` | string \| null |  | Display name of the user.；示例：`Johnny Zhang` |
| `activities[*].user.created_at` | string |  | Time at which the user is created. For anonymous session, this value is invalid.；示例：`2023-08-06T19:21:59+08:00` |
| `activities[*].user.group` | object | 是 |  |
| `activities[*].user.group.id` | string | 是 | ID of the group.；示例：`1AI8` |
| `activities[*].user.group.name` | string | 是 | Name of the group.；示例：`Admin` |
| `activities[*].user.avatar` | string \| null |  | Source type of the profile picture. Empty value indicates no profile picture.；枚举：`file`, `gravatar`；示例：`file` |
| `activities[*].user.share_links_in_profile` | string \| null |  | What type of share link is visable in user's profile.；枚举：`[Empty string]`, `all_share`, `hide_share` |
| `activities[*].version_id` | string \| null |  | ID of the version blob correlated to this activity (if any).；示例：`zBmHe` |
| `pagination` | object | 是 |  |
| `pagination.page` | integer | 是 | Current page starting from `0`, only applied to offset pagination.；示例：`1` |
| `pagination.page_size` | integer | 是 | Maximum items included in one page.；示例：`50` |
| `pagination.next_token` | string | 是 | Token used to request the next page in cursor pagination.；示例：`eyJpZCI6Inh4cUR1QSJ9` |
| `pagination.is_cursor` | boolean |  | Whether the response is using cursor pagination. |

引用到的模型：[`Activity`](#activity)、[`Group`](#group)、[`LogEntry`](#logentry)、[`PaginationResults`](#paginationresults)、[`User`](#user)


### FileResponse

- **模型 ID**：`170759284`
- **源文档**：<https://cloudrevev4.apifox.cn/fileresponse-170759284d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | integer | 是 | Type of this file.；枚举：`0` = File, `1` = Folder |
| `id` | string | 是 | ID of this file. |
| `name` | string | 是 | Name of this file.<br>It might not be expected display name. For files under trash bin, this field is a non-readable UUID. The expected display name should be retrieved from `metadata` with name `sys:restore_uri`, which can be parsed as a [URI](https://docs.cloudreve.org/api/file-uri).；示例：`btn_google_signin_dark_normal_web@2x.png` |
| `permission` | string \| null |  | [Boolset](https://docs.cloudreve.org/api/boolset) encoded permissions granted by current authenticated user. For `null`, all permissions are granted.<br>Permission definition can be found at [File Permissions](https://docs.cloudreve.org/api/boolset#file-permission) |
| `created_at` | string | 是 | Datetime when the file is created.；示例：`2025-05-24T10:55:22+08:00` |
| `updated_at` | string | 是 | Datetime when the file is last updated.；示例：`2025-05-24T10:55:22+08:00` |
| `size` | integer | 是 | Size of the file, also the size of current primary version blob.；示例：`7536` |
| `metadata` | object&lt;string, string&gt; | 是 | Key-value  map of all metadata.<br>Some special metadata might affect the file's behavior, please refer to [Metadata](https://docs.cloudreve.org/en/api/metadata) for details. |
| `path` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of this file.；示例：`cloudreve://my/%E9%97%A8%E7%A5%A8/btn_google_signin_dark_normal_web%402x.png` |
| `shared` | boolean |  | Whether this file has share links. |
| `capability` | string \| null |  | [Boolset](https://docs.cloudreve.org/api/boolset) encoded set of capabilities supported.；示例：`39/9` |
| `owned` | boolean | 是 | Whether this file is owned by current authenticated user. |
| `primary_entity` | string \| null |  | ID of the primary version blob. |
| `extended_info` | — |  | Extended info for this file, by default it's not presented. |
| `folder_summary` | — |  | Statistics of this folder, by default it's not presented. |

引用到的模型：[`Entity`](#entity)、[`ExtendedInfo`](#extendedinfo)、[`FolderSummary`](#foldersummary)、[`Group`](#group)、[`PermissionSetting`](#permissionsetting)、[`Share`](#share)、[`StoragePolicy`](#storagepolicy)、[`User`](#user)


### FileViewer

- **模型 ID**：`163777762`
- **源文档**：<https://cloudrevev4.apifox.cn/fileviewer-163777762d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `viewers` | array&lt;object&gt; | 是 |  |
| `viewers[*].id` | string | 是 | ID of the file app. |
| `viewers[*].type` | string | 是 | Type of the file app. |
| `viewers[*].display_name` | string | 是 | Display name of the app, can be i18next key.；枚举：`builtin`, `wopi`, `custom`；示例：`builtin` |
| `viewers[*].exts` | array&lt;string&gt; | 是 | Supported extensions. |
| `viewers[*].icon` | string | 是 | Icon URL. |
| `viewers[*].max_size` | integer | 是 | Max supported size in bytes of the source file. |
| `viewers[*].url` | string \| null | 是 | URL of embed iframe apps. |


### FolderSummary

- **模型 ID**：`170757619`
- **源文档**：<https://cloudrevev4.apifox.cn/foldersummary-170757619d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `size` | integer | 是 | Total size of this folder.；示例：`8001` |
| `files` | integer | 是 | Count of files under this folder (recursive).；示例：`3` |
| `folders` | integer | 是 | Count of folders under this folder (recursive).；示例：`1` |
| `completed` | boolean | 是 | Whether the size calculation is completed. If there're too many children under this folder, it may exceed the limit, in this case only subset of files are counted. |
| `calculated_at` | string | 是 | When the summary is calculated. It may be a cached result.；示例：`2025-05-24T11:02:43.086056909+08:00` |


### Group

- **模型 ID**：`163771787`
- **源文档**：<https://cloudrevev4.apifox.cn/group-163771787d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | ID of the group.；示例：`1AI8` |
| `name` | string | 是 | Name of the group.；示例：`Admin` |
| `permission` | string | 是 | Permission boolset of the group. Refer to [Boolset](https://docs.cloudreve.org/api/boolset) for how to read it.；示例：`/f8B` |
| `direct_link_batch_size` | integer | 是 | The maximum number of files allowed for users to obtain direct links in a single batch, fill in 0 means no batch generation of direct links is allowed.；示例：`10` |
| `trash_retention` | integer | 是 | The retention time in seconds of files in the trash bin, files will be permanently deleted after the expiration time. Changing this setting will not affect files already in the trash bin.；示例：`864000` |


### GroupSKU

- **模型 ID**：`163778983`
- **源文档**：<https://cloudrevev4.apifox.cn/groupsku-163778983d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | UUID of the membership SKU. |
| `name` | string | 是 | Name of the membership SKU. |
| `time` | integer | 是 | Valid duration of the membership SKU. |
| `price` | integer | 是 | Price in minimum currency unit. |
| `chip` | string \| null |  | Chip text. |
| `points` | integer \| null |  | Price in points. Empty value indicate paying with points is disabled. |
| `des` | array&lt;string&gt; | 是 | Description texts. |


### ListResponse

- **模型 ID**：`170769476`
- **源文档**：<https://cloudrevev4.apifox.cn/listresponse-170769476d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `files` | array&lt;object&gt; | 是 | List of files. |
| `files[*].type` | integer | 是 | Type of this file.；枚举：`0` = File, `1` = Folder |
| `files[*].id` | string | 是 | ID of this file. |
| `files[*].name` | string | 是 | Name of this file.<br>It might not be expected display name. For files under trash bin, this field is a non-readable UUID. The expected display name should be retrieved from `metadata` with name `sys:restore_uri`, which can be parsed as a [URI](https://docs.cloudreve.org/api/file-uri).；示例：`btn_google_signin_dark_normal_web@2x.png` |
| `files[*].permission` | string \| null |  | [Boolset](https://docs.cloudreve.org/api/boolset) encoded permissions granted by current authenticated user. For `null`, all permissions are granted.<br>Permission definition can be found at [File Permissions](https://docs.cloudreve.org/api/boolset#file-permission) |
| `files[*].created_at` | string | 是 | Datetime when the file is created.；示例：`2025-05-24T10:55:22+08:00` |
| `files[*].updated_at` | string | 是 | Datetime when the file is last updated.；示例：`2025-05-24T10:55:22+08:00` |
| `files[*].size` | integer | 是 | Size of the file, also the size of current primary version blob.；示例：`7536` |
| `files[*].metadata` | object&lt;string, string&gt; | 是 | Key-value  map of all metadata.<br>Some special metadata might affect the file's behavior, please refer to [Metadata](https://docs.cloudreve.org/en/api/metadata) for details. |
| `files[*].path` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of this file.；示例：`cloudreve://my/%E9%97%A8%E7%A5%A8/btn_google_signin_dark_normal_web%402x.png` |
| `files[*].shared` | boolean |  | Whether this file has share links. |
| `files[*].capability` | string \| null |  | [Boolset](https://docs.cloudreve.org/api/boolset) encoded set of capabilities supported.；示例：`39/9` |
| `files[*].owned` | boolean | 是 | Whether this file is owned by current authenticated user. |
| `files[*].primary_entity` | string \| null |  | ID of the primary version blob. |
| `files[*].extended_info` | — |  | Extended info for this file, by default it's not presented. |
| `files[*].folder_summary` | — |  | Statistics of this folder, by default it's not presented. |
| `parent` | object | 是 | Parent folder of current location. |
| `parent.type` | integer | 是 | Type of this file.；枚举：`0` = File, `1` = Folder |
| `parent.id` | string | 是 | ID of this file. |
| `parent.name` | string | 是 | Name of this file.<br>It might not be expected display name. For files under trash bin, this field is a non-readable UUID. The expected display name should be retrieved from `metadata` with name `sys:restore_uri`, which can be parsed as a [URI](https://docs.cloudreve.org/api/file-uri).；示例：`btn_google_signin_dark_normal_web@2x.png` |
| `parent.permission` | string \| null |  | [Boolset](https://docs.cloudreve.org/api/boolset) encoded permissions granted by current authenticated user. For `null`, all permissions are granted.<br>Permission definition can be found at [File Permissions](https://docs.cloudreve.org/api/boolset#file-permission) |
| `parent.created_at` | string | 是 | Datetime when the file is created.；示例：`2025-05-24T10:55:22+08:00` |
| `parent.updated_at` | string | 是 | Datetime when the file is last updated.；示例：`2025-05-24T10:55:22+08:00` |
| `parent.size` | integer | 是 | Size of the file, also the size of current primary version blob.；示例：`7536` |
| `parent.metadata` | object&lt;string, string&gt; | 是 | Key-value  map of all metadata.<br>Some special metadata might affect the file's behavior, please refer to [Metadata](https://docs.cloudreve.org/en/api/metadata) for details. |
| `parent.path` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of this file.；示例：`cloudreve://my/%E9%97%A8%E7%A5%A8/btn_google_signin_dark_normal_web%402x.png` |
| `parent.shared` | boolean |  | Whether this file has share links. |
| `parent.capability` | string \| null |  | [Boolset](https://docs.cloudreve.org/api/boolset) encoded set of capabilities supported.；示例：`39/9` |
| `parent.owned` | boolean | 是 | Whether this file is owned by current authenticated user. |
| `parent.primary_entity` | string \| null |  | ID of the primary version blob. |
| `parent.extended_info` | — |  | Extended info for this file, by default it's not presented. |
| `parent.folder_summary` | — |  | Statistics of this folder, by default it's not presented. |
| `pagination` | object | 是 | Pagination props. |
| `pagination.page` | integer | 是 | Current page starting from `0`, only applied to offset pagination.；示例：`1` |
| `pagination.page_size` | integer | 是 | Maximum items included in one page.；示例：`50` |
| `pagination.total_items` | integer |  | Total count of items, only applied to offset pagination.；示例：`5664` |
| `pagination.next_token` | string | 是 | Token used to request the next page in cursor pagination.；示例：`eyJpZCI6Inh4cUR1QSJ9` |
| `pagination.is_cursor` | boolean |  | Whether the response is using cursor pagination. |
| `props` | object | 是 | Navigator props. |
| `props.capability` | string | 是 | [Boolset](https://docs.cloudreve.org/api/boolset) encoded set of capabilities supported in this filesystem.<br>Capability definition can be found at [File System Capabilities](https://docs.cloudreve.org/api/boolset#file-system-capability)；示例：`39/9` |
| `props.max_page_size` | integer | 是 | Max supported page size.；示例：`2000` |
| `props.order_by_options` | array&lt;string&gt; | 是 | List of supported `order by` fields. |
| `props.order_direction_options` | array&lt;string&gt; | 是 | List of supported order direction. |
| `context_hint` | string | 是 | ContextHint is used to speed up following operations under this listed directory. It persists some intermedia state so that the following request don't need to query database again.<br>One typical case is loading thumbnails under the listed folder, carry context hint in `X-Cr-Context-Hint` header in the thumbnail request can speed up backend database operations.；示例：`4008c479-0e1b-409b-950d-e12fd8003fb0` |
| `recursion_limit_reached` | boolean \| null |  | Only applies to search list, indicating whether the recursion limit has been reached. Client side should suggest user narrow down search root folder in this case. |
| `mixed_type` | boolean | 是 | If it's `false`, folders is alway placed in front of the file list. If it's `true`, folders might be mixed with files in the list. Cloudreve will try its best not to mix file types, but in search result list, this value is `false`. |
| `single_file_view` | boolean \| null |  | Indicating the frontend UI should use "Single share file" UI, since there's only one file in single file share link. |
| `storage_policy` | object |  | Storage policy that should be used to upload new files to this folder. |
| `storage_policy.id` | string | 是 | ID of the storage policy.；示例：`96u1` |
| `storage_policy.name` | string | 是 | Display name of the storage policy.；示例：`Default storage policy` |
| `storage_policy.allowed_suffix` | array \| null |  | List of file extensions allowed in this storage policy. Empty list means no limit on allowed extensions. |
| `storage_policy.denied_suffix` | array \| null |  | List of file extensions denied in this storage policy. Empty list means no limit on denied extensions. |
| `storage_policy.type` | string | 是 | Storage provider type.；枚举：`local`, `qiniu`, `upyun`, `oss`, `cos`, `s3`, `onedrive`, `remote`, `obs`, `load_balance`, `ks3`；示例：`local` |
| `storage_policy.allowed_name_regexp` | string \| null |  | If not empty, file name must match this regex. |
| `storage_policy.denied_name_regexp` | string \| null |  | If not empty, file name must NOT match this regex. |
| `storage_policy.max_size` | number | 是 | Max allowed size of a single file. `0` means no limit. |
| `storage_policy.relay` | boolean \| null |  | Indicates whether upload needs to be proxyed by Cloudreve. If `true`, the client should treat it as a `local` storage policy to process uploading. |
| `storage_policy.weight` | number \| null |  | Load balance weight of this storage policy. Only presented if this storage policy is child of a load balance storage policy. |
| `storage_policy.children` | array \| null |  | Child storage policies, only presented if policy type equals `load_balance`. |
| `storage_policy.chunk_concurrency` | integer \| null |  | Number of threads to use for concurrent chunk uploading. |
| `view` | object |  | View setting stored in the server for current folder.<br>It could be null, indicating local preference is preferred. |
| `view.page_size` | integer | 是 | The number of items to display per page.；默认/约束：≥ 50 |
| `view.order` | string |  | The field to order the results by.；默认/约束：长度 ≤ 255 |
| `view.order_direction` | string |  | The direction to order the results.；枚举：`asc`, `desc` |
| `view.view` | string |  | The view mode for the explorer.；枚举：`list`, `grid`, `gallery` |
| `view.thumbnail` | boolean |  | Whether to display thumbnails in grid view. |
| `view.gallery_width` | integer |  | The width of a single item in gallery view.；默认/约束：≥ 50 ≤ 500 |
| `view.columns` | array&lt;object&gt; |  | The columns to display in the list view. |
| `view.columns[*].type` | integer | 是 | Column type ID, predefined in [Column.tsx](https://github.com/cloudreve/frontend/blob/master/src/component/FileManager/Explorer/ListView/Column.tsx).；默认/约束：≥ 0 |
| `view.columns[*].width` | integer \| null |  | Width of the column in px. Default width will be used for null value. |
| `view.columns[*].props` | object \| null |  |  |

引用到的模型：[`Entity`](#entity)、[`ExplorerView`](#explorerview)、[`ExtendedInfo`](#extendedinfo)、[`FileResponse`](#fileresponse)、[`FolderSummary`](#foldersummary)、[`Group`](#group)、[`ListViewColumn`](#listviewcolumn)、[`NavigatorProps`](#navigatorprops)、[`PaginationResults`](#paginationresults)、[`PermissionSetting`](#permissionsetting)、[`Share`](#share)、[`StoragePolicy`](#storagepolicy)、[`User`](#user)


### ListShareResponse

- **模型 ID**：`164061725`
- **源文档**：<https://cloudrevev4.apifox.cn/listshareresponse-164061725d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `shares` | array&lt;object&gt; | 是 | List of share links. |
| `shares[*].id` | string | 是 | ID of the share link.；示例：`VoMFL` |
| `shares[*].name` | string |  | Name of the shared file/folder.；示例：`Shared folder` |
| `shares[*].visited` | integer | 是 | Count of views to this share link.；示例：`776` |
| `shares[*].downloaded` | integer |  | Count of downloads to this share link. Only appliable to share links with a file(not folder) as source type.；示例：`0` |
| `shares[*].price` | integer |  | Price of this share link, in points.；示例：`999` |
| `shares[*].unlocked` | boolean | 是 | Whether this share link is accessible to current user. |
| `shares[*].source_type` | integer |  | Type of the shared source file.；枚举：`0`, `1`；默认/约束：`1` |
| `shares[*].owner` | object |  |  |
| `shares[*].owner.id` | string | 是 | ID of the user.；示例：`6JIo` |
| `shares[*].owner.email` | string \| null |  | Email of the user. For anonymous session, it is empty. |
| `shares[*].owner.nickname` | string \| null | 是 | Display name of the user.；示例：`Johnny Zhang` |
| `shares[*].owner.created_at` | string | 是 | Time at which the user is created. For anonymous session, this value is invalid.；示例：`2023-08-06T19:21:59+08:00` |
| `shares[*].owner.group` | object | 是 |  |
| `shares[*].owner.group.id` | string | 是 | ID of the group.；示例：`1AI8` |
| `shares[*].owner.group.name` | string | 是 | Name of the group.；示例：`Admin` |
| `shares[*].owner.group.permission` | string | 是 | Permission boolset of the group. Refer to [Boolset](https://docs.cloudreve.org/api/boolset) for how to read it.；示例：`/f8B` |
| `shares[*].owner.group.direct_link_batch_size` | integer | 是 | The maximum number of files allowed for users to obtain direct links in a single batch, fill in 0 means no batch generation of direct links is allowed.；示例：`10` |
| `shares[*].owner.group.trash_retention` | integer | 是 | The retention time in seconds of files in the trash bin, files will be permanently deleted after the expiration time. Changing this setting will not affect files already in the trash bin.；示例：`864000` |
| `shares[*].owner.disable_view_sync` | string \| null |  | Whether syncing view setting to server is enabled. |
| `shares[*].owner.share_links_in_profile` | string \| null |  | What type of share link is visable in user's profile.；枚举：`[Empty string]`, `all_share`, `hide_share` |
| `shares[*].created_at` | string |  | Create time. |
| `shares[*].expired` | boolean |  | Whether this link is already expired. |
| `shares[*].url` | string |  | URL of the share link.；示例：`http://cloudreve.org/s/VoMFL/2rje2bdj` |
| `shares[*].permission_setting` | object |  | Only visable to owner. Permission setting for this share link. |
| `shares[*].permission_setting.same_group` | null | 是 |  |
| `shares[*].permission_setting.everyone` | string | 是 |  |
| `shares[*].permission_setting.other` | null | 是 |  |
| `shares[*].permission_setting.anonymous` | string | 是 |  |
| `shares[*].permission_setting.group_explicit` | object | 是 |  |
| `shares[*].permission_setting.user_explicit` | object | 是 |  |
| `shares[*].is_private` | boolean \| null |  | Only visable to owner. Whether this link is private (with password). |
| `shares[*].password` | string |  | Only visable to owner. Password of this share.；示例：`2rje2bdj` |
| `shares[*].source_uri` | string |  | Only visable to owner, the [`File URI`](https://docs.cloudreve.org/api/file-uri) of the source file in owner's `my` filesystem.；示例：`cloudreve://lpua@my/BrNJdjbgi1mvqBf7zycSCskw6ky8nle0` |
| `shares[*].share_view` | boolean \| null |  | Only visable to owner, whether the explorer view setting is shared with others. |
| `shares[*].show_readme` | boolean \| null |  | Whether client UI should automatically render and shoe `README.md` file. Only for share folder. |
| `shares[*].password_protected` | boolean \| null |  | Whether this share link is private (password protected). |
| `pagination` | object | 是 |  |
| `pagination.page_size` | integer | 是 | Maximum items included in one page.；示例：`50` |
| `pagination.next_token` | string | 是 | Token used to request the next page in cursor pagination.；示例：`eyJpZCI6Inh4cUR1QSJ9` |
| `pagination.is_cursor` | boolean |  | Whether the response is using cursor pagination. |

引用到的模型：[`Group`](#group)、[`PaginationResults`](#paginationresults)、[`Share`](#share)、[`User`](#user)


### ListViewColumn

- **模型 ID**：`174730654`
- **源文档**：<https://cloudrevev4.apifox.cn/listviewcolumn-174730654d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | integer | 是 | Column type ID, predefined in [Column.tsx](https://github.com/cloudreve/frontend/blob/master/src/component/FileManager/Explorer/ListView/Column.tsx).；默认/约束：≥ 0 |
| `width` | integer \| null |  | Width of the column in px. Default width will be used for null value. |
| `props` | object \| null |  |  |


### LogEntry

- **模型 ID**：`170778460`
- **源文档**：<https://cloudrevev4.apifox.cn/logentry-170778460d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `category` | integer | 是 | Category of this log. Definition can be found in [`explorer.ts`](https://github.com/cloudreve/frontend/blob/master/src/api/explorer.ts#L20).；示例：`21` |
| `exts` | object |  | Extra key-value props. |
| `original_name` | string \| null |  | Original name of the file in renaming operation.；示例：`file.txt` |
| `new_name` | string \| null |  | New name of the file in renaming operation.；示例：`file_new.txt` |
| `from` | string \| null |  | URI of the source file.；示例：`cloudreve://my/text.docx` |
| `to` | string \| null |  | URI of the destination file.；示例：`cloudreve://s4Fd5@share/text.docx` |
| `entity_create_time` | string \| null |  | Entity creation datetime.；示例：`2025-05-23T11:15:44+08:00` |
| `storage_policy_id` | string \| null |  | ID of the correlated storage policy.；示例：`zDF3` |
| `storage_policy` | string \| null |  | Name of the correlated storage policy.；示例：`Default storage policy` |


### LoginResponse

- **模型 ID**：`163781886`
- **源文档**：<https://cloudrevev4.apifox.cn/loginresponse-163781886d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `user` | object | 是 |  |
| `user.id` | string | 是 | ID of the user.；示例：`6JIo` |
| `user.email` | string \| null |  | Email of the user. For anonymous session, it is empty. |
| `user.nickname` | string \| null | 是 | Display name of the user.；示例：`Johnny Zhang` |
| `user.created_at` | string | 是 | Time at which the user is created. For anonymous session, this value is invalid.；示例：`2023-08-06T19:21:59+08:00` |
| `user.anonymous` | boolean \| null | 是 | Indicating whether the session is anonymous. |
| `user.group` | object | 是 |  |
| `user.group.id` | string | 是 | ID of the group.；示例：`1AI8` |
| `user.group.name` | string | 是 | Name of the group.；示例：`Admin` |
| `user.group.permission` | string | 是 | Permission boolset of the group. Refer to [Boolset](https://docs.cloudreve.org/api/boolset) for how to read it.；示例：`/f8B` |
| `user.group.direct_link_batch_size` | integer | 是 | The maximum number of files allowed for users to obtain direct links in a single batch, fill in 0 means no batch generation of direct links is allowed.；示例：`10` |
| `user.group.trash_retention` | integer | 是 | The retention time in seconds of files in the trash bin, files will be permanently deleted after the expiration time. Changing this setting will not affect files already in the trash bin.；示例：`864000` |
| `user.status` | string \| null |  | 枚举：`active`, `inactive`, `manual_banned`, `sys_banned` |
| `user.avatar` | string \| null | 是 | Source type of the profile picture. Empty value indicates no profile picture.；枚举：`file`, `gravatar`；示例：`file` |
| `user.preferred_theme` | string \| null | 是 | Primary color of preferred theme.；示例：`#131313` |
| `user.credit` | integer \| null | 是 | Credit balance. |
| `user.language` | string | 是 | Primary language.；示例：`en-US` |
| `user.disable_view_sync` | string \| null |  | Whether syncing view setting to server is enabled. |
| `user.share_links_in_profile` | string \| null |  | What type of share link is visable in user's profile.；枚举：`[Empty string]`, `all_share`, `hide_share` |
| `token` | object | 是 |  |
| `token.access_token` | string | 是 | Access token that can be used to request API on user's behalf.；示例：`eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoiYWNjZXNzIiwic3ViIjoibHB1YSIsImV4cCI6MTc0NTY1NDMwOCwibmJmIjoxNzQ1NjUwNzA4fQ.n2z8AY-A9GC-CymOsLSA8ruV3vYgNJd27MXRcm4bVu8` |
| `token.access_expires` | string | 是 | Expiration date of the access token.；示例：`2025-04-26T15:58:28.456762+08:00` |
| `token.refresh_token` | string | 是 | Refresh token that can be used to refresh a new pair of access token and refresh token.；示例：`eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsInN1YiI6ImxwdWEiLCJleHAiOjE3NjEyMDI3MDgsIm5iZiI6MTc0NTY1MDcwOCwic3RhdGVfaGFzaCI6Ikk1OCtSbmsrTHVpTkxBbjBqek9KNG45OUorV3hqL0pzbjJoRVYrUXBhelE9In0.KoechX6_A2NeVcfFAlHkRLk572hjPKepP0XWfbvBxZY` |
| `token.refresh_expires` | string | 是 | Expiration date of the refresh token.；示例：`2025-10-23T14:58:28.456762+08:00` |

引用到的模型：[`Group`](#group)、[`Token`](#token)、[`User`](#user)


### NavigatorProps

- **模型 ID**：`170765481`
- **源文档**：<https://cloudrevev4.apifox.cn/navigatorprops-170765481d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `capability` | string | 是 | [Boolset](https://docs.cloudreve.org/api/boolset) encoded set of capabilities supported in this filesystem.<br>Capability definition can be found at [File System Capabilities](https://docs.cloudreve.org/api/boolset#file-system-capability)；示例：`39/9` |
| `max_page_size` | integer | 是 | Max supported page size.；示例：`2000` |
| `order_by_options` | array&lt;string&gt; | 是 | List of supported `order by` fields. |
| `order_direction_options` | array&lt;string&gt; | 是 | List of supported order direction. |


### Node

- **模型 ID**：`167749404`
- **源文档**：<https://cloudrevev4.apifox.cn/node-167749404d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | ID of the node.；示例：`xmhb` |
| `name` | string | 是 | Name of the node.；示例：`Master` |
| `type` | string | 是 | Type of the node.；枚举：`master`, `slave` |
| `capabilities` | string | 是 | [Boolset](https://docs.cloudreve.org/en/api/boolset) encoded node capabilities. |


### PaginationResults

- **模型 ID**：`164060880`
- **源文档**：<https://cloudrevev4.apifox.cn/paginationresults-164060880d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `page` | integer | 是 | Current page starting from `0`, only applied to offset pagination.；示例：`1` |
| `page_size` | integer | 是 | Maximum items included in one page.；示例：`50` |
| `total_items` | integer |  | Total count of items, only applied to offset pagination.；示例：`5664` |
| `next_token` | string | 是 | Token used to request the next page in cursor pagination.；示例：`eyJpZCI6Inh4cUR1QSJ9` |
| `is_cursor` | boolean |  | Whether the response is using cursor pagination. |


### Passkey

- **模型 ID**：`175785018`
- **源文档**：<https://cloudrevev4.apifox.cn/passkey-175785018d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | ID of the passkey.；示例：`7urNE/WTQSGqA06D0w+1Xw==` |
| `name` | string | 是 | Name of the passkey platform.；示例：`Chrome on Mac OS X` |
| `used_at` | string \| null |  | Datetime when the passkey is lastly used.；示例：`2025-06-13T10:43:09.929001+08:00` |
| `created_at` | string | 是 | Datetime when the passkey is created.；示例：`2025-06-13T10:43:09.929001+08:00` |


### Payment

- **模型 ID**：`175538967`
- **源文档**：<https://cloudrevev4.apifox.cn/payment-175538967d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | ID of the payment.；示例：`z3ES6` |
| `trade_no` | string | 是 | Trade number of the payment.；示例：`20250612135734002717035291` |
| `name` | string | 是 | Title of the payment.；示例：`10 GB Storage Pack` |
| `status` | string | 是 | Status of the payment.；枚举：`created`, `paid`, `fulfilled`, `fulfill_failed`, `canceled`；示例：`created` |
| `qyt` | integer | 是 | Quantity of desired product.；示例：`5` |
| `price_unit` | integer \| null |  | Price for one product, in the minimum currency unit, or in points.；示例：`50000` |
| `price_id` | string |  | ISO [currency code](https://docs.cloudreve.org/en/payment/official#currency-symbol). Empty value means paying by points.；示例：`CNY` |
| `price_mark` | string \| null |  | [Currency symbol](https://docs.cloudreve.org/en/payment/official#currency-symbol). Empty value means paying by points.；示例：`$` |
| `price_one_unit` | integer | 是 | Minimum [currency unit](https://docs.cloudreve.org/en/payment/official#currency-unit). Empty value means paying by points. |
| `created_at` | string | 是 | Datetime when the payment is created.；示例：`2025-06-12T13:57:35+08:00` |
| `updated_at` | string | 是 | Datetime when the payment is updated.；示例：`2025-06-12T13:57:35+08:00` |
| `product_type` | integer | 是 | Type of the product.；枚举：`1`, `2`, `3`, `4` |
| `ticket` | string \| null |  | The access ticket for paid share. Only presented when an anonymous user purshaed a paid share link. It can be used in `X-Cr-Purchase-Ticket` to proof purchasing and access file related APIs.；示例：`d6695b49-1eca-4975-813f-0dafd90c1705` |


### PaymentProvider

- **模型 ID**：`163778132`
- **源文档**：<https://cloudrevev4.apifox.cn/paymentprovider-163778132d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | UUID of the payment provider.；示例：`8ff2cceb-b4e6-4fa8-a934-04900a2e8699` |
| `type` | string |  | Type of the payment provider.；枚举：`stripe`, `alipay`, `weixin`, `points`, `custom`；示例：`stripe` |
| `name` | string | 是 | Display name of the payment method. |


### PaymentSetting

- **模型 ID**：`163778277`
- **源文档**：<https://cloudrevev4.apifox.cn/paymentsetting-163778277d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `currency_code` | string | 是 | Currency code.；示例：`USD` |
| `currency_mark` | string | 是 | Currency symbol.；示例：`$` |
| `currency_unit` | integer | 是 | Minimum currency unit (e.g., 100 for dollars/cents)；示例：`100` |
| `providers` | array&lt;object&gt; | 是 | List of available payment method. |
| `providers[*].id` | string | 是 | UUID of the payment provider.；示例：`8ff2cceb-b4e6-4fa8-a934-04900a2e8699` |
| `providers[*].type` | string |  | Type of the payment provider.；枚举：`stripe`, `alipay`, `weixin`, `points`, `custom`；示例：`stripe` |
| `providers[*].name` | string | 是 | Display name of the payment method. |

引用到的模型：[`PaymentProvider`](#paymentprovider)


### PermissionSetting

- **模型 ID**：`164028472`
- **源文档**：<https://cloudrevev4.apifox.cn/permissionsetting-164028472d0>

> Permission setting for different groups/users. Encoded as [boolset](https://docs.cloudreve.org/api/boolset).

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `user_explicit` | object&lt;string, string&gt; |  | Map of explicit permission setting from user ID to boolset. |
| `group_explicit` | object&lt;string, string&gt; |  | Map of explicit permission setting from group ID to boolset. |
| `same_group` | string |  | Permission for users under the same group as the file owner. |
| `other` | string |  | Permission for users under the different groups as the file owner. |
| `anonymous` | string |  | Permission for anonymous users.；示例：`AQ==` |
| `everyone` | string |  | Permission for everyone else.；示例：`AQ==` |


### PinFileService

- **模型 ID**：`174870255`
- **源文档**：<https://cloudrevev4.apifox.cn/pinfileservice-174870255d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the target folder or search view.；示例：`cloudreve://my/Inspirations?name=jpg&case_folding=` |
| `name` | string \| null |  | Option display name of the sidebar item. Default name will be used if this value is null.；示例：`My images` |


### Progress

- **模型 ID**：`167763884`
- **源文档**：<https://cloudrevev4.apifox.cn/progress-167763884d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `total` | integer | 是 | Total items to process. Could be file size in bytes, or item counts depending on the progress type. |
| `current` | integer | 是 | Currently procressed items. Could be file size in bytes, or item counts depending on the progress type. |
| `identifier` | string |  | Identifier of this progress (if applied). For batched file tasks, this could be used to differentiate different files processed in parallel. |


### Response

- **模型 ID**：`163769517`
- **源文档**：<https://cloudrevev4.apifox.cn/response-163769517d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `data` | string \| integer \| boolean \| array \| object \| number \| null | 是 | Response content. In some error type, e.g. lock conflicting errors, this field wil present details of the error, e.g. who is locking the current file. |
| `code` | integer | 是 | Response code.<br>`0` - Success.；默认/约束：`0`；示例：`0` |
| `msg` | string |  | Human readable error message (if any). |
| `error` | string \| null |  | Internal error message, only visable in debug mode. |
| `aggregated_error` | object \| null |  | Map of multiple error in batch request. The key is the failed resource ID, it could be a file URI or a resource ID, the value is a `Response`. |
| `correlation_id` | string \| null |  | Correlation ID of the request. Only presented on failed reqeust.；示例：`b4351ecc-ee1a-4455-bc94-2c3dbcc58538` |

引用到的模型：[`Response`](#response)


### Share

- **模型 ID**：`164060027`
- **源文档**：<https://cloudrevev4.apifox.cn/share-164060027d0>

> If share link is not accessible to current user (`unlocked` is `false`), several fields wil be redacted.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | ID of the share link.；示例：`VoMFL` |
| `name` | string |  | Name of the shared file/folder.；示例：`Shared folder` |
| `visited` | integer | 是 | Count of views to this share link.；示例：`776` |
| `downloaded` | integer |  | Count of downloads to this share link. Only appliable to share links with a file(not folder) as source type.；示例：`0` |
| `price` | integer |  | Price of this share link, in points.；示例：`999` |
| `unlocked` | boolean | 是 | Whether this share link is accessible to current user. |
| `source_type` | integer |  | Type of the shared source file.；枚举：`0`, `1`；默认/约束：`1` |
| `owner` | object |  |  |
| `owner.id` | string | 是 | ID of the user.；示例：`6JIo` |
| `owner.email` | string \| null |  | Email of the user. For anonymous session, it is empty. |
| `owner.nickname` | string \| null | 是 | Display name of the user.；示例：`Johnny Zhang` |
| `owner.created_at` | string | 是 | Time at which the user is created. For anonymous session, this value is invalid.；示例：`2023-08-06T19:21:59+08:00` |
| `owner.group` | object | 是 |  |
| `owner.group.id` | string | 是 | ID of the group.；示例：`1AI8` |
| `owner.group.name` | string | 是 | Name of the group.；示例：`Admin` |
| `owner.group.permission` | string | 是 | Permission boolset of the group. Refer to [Boolset](https://docs.cloudreve.org/api/boolset) for how to read it.；示例：`/f8B` |
| `owner.group.direct_link_batch_size` | integer | 是 | The maximum number of files allowed for users to obtain direct links in a single batch, fill in 0 means no batch generation of direct links is allowed.；示例：`10` |
| `owner.group.trash_retention` | integer | 是 | The retention time in seconds of files in the trash bin, files will be permanently deleted after the expiration time. Changing this setting will not affect files already in the trash bin.；示例：`864000` |
| `owner.disable_view_sync` | string \| null |  | Whether syncing view setting to server is enabled. |
| `owner.share_links_in_profile` | string \| null |  | What type of share link is visable in user's profile.；枚举：`[Empty string]`, `all_share`, `hide_share` |
| `created_at` | string |  | Create time. |
| `expired` | boolean |  | Whether this link is already expired. |
| `url` | string |  | URL of the share link.；示例：`http://cloudreve.org/s/VoMFL/2rje2bdj` |
| `permission_setting` | object |  | Only visable to owner. Permission setting for this share link. |
| `permission_setting.same_group` | null | 是 |  |
| `permission_setting.everyone` | string | 是 |  |
| `permission_setting.other` | null | 是 |  |
| `permission_setting.anonymous` | string | 是 |  |
| `permission_setting.group_explicit` | object | 是 |  |
| `permission_setting.user_explicit` | object | 是 |  |
| `is_private` | boolean \| null |  | Only visable to owner. Whether this link is private (with password). |
| `password` | string |  | Only visable to owner. Password of this share.；示例：`2rje2bdj` |
| `source_uri` | string |  | Only visable to owner, the [`File URI`](https://docs.cloudreve.org/api/file-uri) of the source file in owner's `my` filesystem.；示例：`cloudreve://lpua@my/BrNJdjbgi1mvqBf7zycSCskw6ky8nle0` |
| `share_view` | boolean \| null |  | Only visable to owner, whether the explorer view setting is shared with others. |
| `show_readme` | boolean \| null |  | Whether client UI should automatically render and shoe `README.md` file. Only for share folder. |
| `password_protected` | boolean \| null |  | Whether this share link is private (password protected). |

引用到的模型：[`Group`](#group)、[`User`](#user)


### ShareCreateService

- **模型 ID**：`174927288`
- **源文档**：<https://cloudrevev4.apifox.cn/sharecreateservice-174927288d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `permissions` | object | 是 | Required in Pro edition. Permission setting of the share link. |
| `permissions.user_explicit` | object&lt;string, string&gt; |  | Map of explicit permission setting from user ID to boolset. |
| `permissions.group_explicit` | object&lt;string, string&gt; |  | Map of explicit permission setting from group ID to boolset. |
| `permissions.same_group` | string |  | Permission for users under the same group as the file owner. |
| `permissions.other` | string |  | Permission for users under the different groups as the file owner. |
| `permissions.anonymous` | string |  | Permission for anonymous users.；示例：`AQ==` |
| `permissions.everyone` | string |  | Permission for everyone else.；示例：`AQ==` |
| `uri` | string | 是 | [URI](https://docs.cloudreve.org/api/file-uri) of the shared file or folder. |
| `is_private` | boolean \| null |  | Whether this share link is protected with addition password and hidden in user's profile. |
| `share_view` | boolean \| null |  | Whether view settings within the shared folder is exposed to other user. If `uri` points to a file, this field is appliable. |
| `expire` | integer \| null |  | Number of seconds after which the link will be expired. Empty value means permanent link.；示例：`864000` |
| `price` | integer \| null |  | Only in Pro edition. Set the price (in points) to pay for this link.；示例：`20` |
| `password` | string \| null |  | Set custom share link password if `is_private` is `true`.；默认/约束：长度 ≤ 32；示例：`123123` |
| `show_readme` | boolean \| null |  | Whether client UI should automatically render and shoe `README.md` file. Only for share folder. |

引用到的模型：[`PermissionSetting`](#permissionsetting)


### SiteConfig

- **模型 ID**：`163771160`
- **源文档**：<https://cloudrevev4.apifox.cn/siteconfig-163771160d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `instance_id` | string \| null |  | Unique UUID of the Cloudreve instance. |
| `title` | string \| null |  | Name of the site. |
| `login_captcha` | boolean \| null |  | Whether CPATCHA is required for sign in request. |
| `reg_captcha` | boolean \| null |  | Whether CPATCHA is required for sign up request. |
| `forget_captcha` | boolean \| null |  | Whether CPATCHA is required for resettinig password request. |
| `abuse_report_captcha` | boolean \| null |  | Whether CPATCHA is required for submiting abuse report. Only available in Pro. |
| `themes` | string \| null |  | JSON encoded theme options.；示例：`{"#3f51b5":{"light":{"palette":{"primary":{"main":"#3f51b5"},"secondary":{"main":"#f50057"}}},"dark":{"palette":{"primary":{"main":"#9fa8da"},"secondary":{"main":"#ff4081"}}}},"#722946":{"light":{"palette":{"primary":{"main":"#722946"},"secondary":{"main":"#f50057"}}},"dark":{"palette":{"primary":{"main":"#e17fa5"},"secondary":{"main":"#f50057"}}}},"#1976d2":{"light":{"palette":{"primary":{"main":"#1976d2","light":"#42a5f5","dark":"#1565c0"},"secondary":{"main":"#9c27b0","light":"#ba68c8","dark":"#7b1fa2"}}},"dark":{"palette":{"primary":{"main":"#90caf9","light":"#e3f2fd","dark":"#42a5f5"},"secondary":{"main":"#ce93d8","light":"#f3e5f5","dark":"#ab47bc"}}}}}` |
| `default_theme` | string \| null |  | Primary color of the global default theme. |
| `authn` | boolean \| null |  | Whether Passkey is enabled. |
| `user` | — |  | Current logined user. |
| `captcha_ReCaptchaKey` | string \| null |  | Site key of Google reCaptcha (if configured). |
| `captcha_cap_instance_url` | string | 是 | Instance URL for Cap V2. |
| `captcha_cap_site_key` | string | 是 | Site key for Cap V2. |
| `site_notice` | string \| null |  | Global site announcement (if configured). |
| `captcha_type` | string \| null |  | Provider type of the captcha.；枚举：`normal`, `recaptcha`, `turnstile` |
| `turnstile_site_id` | string \| null |  | Cloudflare Turnstile Site ID (if configured). |
| `register_enabled` | boolean \| null |  | Whether this site allowing new user sign up. |
| `qq_enabled` | boolean \| null |  | Whether sign in via Tencent QQ is enabled. |
| `sso_enabled` | boolean \| null |  | Whether sign in via Logto is enabled. |
| `sso_display_name` | string \| null |  | Display name of the Logto sign method, may be i18next key.；示例：`vas.sso` |
| `sso_icon` | string \| null |  | Iconify icon name or image URL of custom icon for Logto. |
| `oidc_enabled` | boolean \| null |  | Whether sign in via OIDC is enabled. |
| `oidc_display_name` | string \| null |  | Display name of the OIDC sign method, may be i18next key. |
| `oidc_icon` | string \| null |  | Iconify icon name or image URL of custom icon for OIDC. |
| `logo` | string \| null |  | URL of the logo image for light mode.；示例：`/static/img/logo.svg` |
| `logo_light` | string \| null |  | URL of the logo image for dark mode.；示例：`/static/img/logo_light.svg` |
| `tos_url` | string \| null |  | URL of the document for term of serivce. |
| `privacy_policy_url` | string \| null |  | URL of the document for privacy policy. |
| `icons` | string \| null |  | JSON encoded file icons map.；示例：`[{"exts":["mp3","flac","ape","wav","acc","ogg","m4a"],"icon":"audio","color":"#651fff"},{"exts":["mp4","flv","avi","wmv","mkv","rm","rmvb","mov","ogv","m3u8"],"icon":"video","color":"#d50000"},{"exts":["bmp","iff","png","gif","jpg","jpeg","psd","svg","webp","heif","heic","tiff","avif"],"icon":"image","color":"#d32f2f"},{"exts":["3fr","ari","arw","bay","braw","crw","cr2","cr3","cap","dcs","dcr","dng","drf","eip","erf","fff","gpr","iiq","k25","kdc","mdc","mef","mos","mrw","nef","nrw","obm","orf","pef","ptx","pxn","r3d","raf","raw","rwl","rw2","rwz","sr2","srf","srw","tif","x3f"],"icon":"raw","color":"#d32f2f"},{"exts":["pdf"],"color":"#f44336","icon":"pdf"},{"exts":["doc","docx"],"color":"#538ce5","icon":"word"},{"exts":["ppt","pptx"],"color":"#EF633F","icon":"ppt"},{"exts":["xls","xlsx","csv"],"color":"#4caf50","icon":"excel"},{"exts":["txt","html"],"color":"#607d8b","icon":"text"},{"exts":["torrent"],"color":"#5c6bc0","icon":"torrent"},{"exts":["zip","gz","xz","tar","rar","7z","bz2","z"],"color":"#f9a825","icon":"zip"},{"exts":["exe","msi"],"color":"#1a237e","icon":"exe"},{"exts":["apk"],"color":"#8bc34a","icon":"android"},{"exts":["go"],"color":"#16b3da","icon":"go"},{"exts":["py"],"color":"#3776ab","icon":"python"},{"exts":["c"],"color":"#a4c639","icon":"c"},{"exts":["cpp"],"color":"#f34b7d","icon":"cpp"},{"exts":["js","jsx"],"color":"#f4d003","icon":"js"},{"exts":["epub"],"color":"#81b315","icon":"book"},{"exts":["rs"],"color":"#000","color_dark":"#fff","icon":"rust"},{"exts":["drawio"],"color":"#F08705","icon":"flowchart"},{"exts":["dwb"],"color":"#F08705","icon":"whiteboard"},{"exts":["md"],"color":"#383838","color_dark":"#cbcbcb","icon":"markdown"},{"exts":["so"],"img":"https://cdn.sstatic.net/Img/teams/teams-illo-free-sidebar-promo.svg"},{"img":"https://dscache.tencent-cloud.cn/upload//%E5%AE%98%E7%BD%91%E4%BE%A7%E8%BE%B9_%E9%99%90%E6%97%B6%E7%A7%92%E6%9D%80-de2107c547c0ee4e372a829c800caaa540abcda8.png","exts":["123"]},{"img":"https://www.nekodrive.net/images/client_icons/filetypes_icons/asp.svg","exts":["asp"]},{"img":"https://cdn.sstatic.net/Img/teams/teams-promo.svg?v=e507948b81bf","exts":["aspx"]}]` |
| `emoji_preset` | string \| null |  | JSON encoded emoji preset for customizing file icons.；示例：`{"😀":["😀"]}` |
| `point_enabled` | boolean \| null |  | Whether credit(points) feature is enabled. |
| `share_point_gain_rate` | number \| null |  | Percentage of share owner's commission rate.；默认/约束：≥ 1 ≤ 100；示例：`80` |
| `map_provider` | string \| null |  | Map provider.；枚举：`google`, `openstreetmap`, `mapbox` |
| `google_map_tile_type` | string \| null |  | Google map tile type.；枚举：`terrain`, `satellite`, `normal` |
| `file_viewers` | array \| null |  | List of file app groups. |
| `max_batch_size` | number \| null |  | The maximum number of files in a batch operation. |
| `app_promotion` | boolean \| null |  | Whether to show promotion page for iOS app. |
| `app_feedback` | string \| null |  | Feedback URL for mobile APP. |
| `app_forum` | string \| null |  | Forum URL for mobile APP. |
| `desktop_app_promotion` | boolean \| null |  | Whether to show promotion page for desktop app. |
| `payment` | — |  | Payment settings. |
| `anonymous_purchase` | boolean \| null |  | Whether to allow non-logged-in users to purchase share links directly. |
| `point_price` | number \| null |  | Price for recharging credit points with money (in minimum currency unit). Fill 0 to disable credit recharge.；示例：`10` |
| `shop_nav_enabled` | boolean \| null |  | Whether to display 'Shop' items in the sidebar navigation. |
| `storage_products` | array \| null |  | Available storage product SKUs. |
| `group_skus` | array \| null |  | Available membership SKUs. |
| `thumbnail_width` | number \| null |  | Max width of file thumbnails. |
| `thumbnail_height` | number \| null |  | Max height of file thumbnails. |
| `custom_props` | array \| null |  | Available custom file propertity options. |
| `show_encryption_status` | boolean \| null |  | Show file encryption status in file details panel. |
| `custom_nav_items` | array \| null |  |  |
| `custom_html` | — |  | Custom HTML contents injected at predefined locations. |
| `mapbox_ak` | string \| null |  | Access token for Mapbox to display embeded maps. |
| `thumb_exts` | array \| null |  | List of file extensions supported for thumbnails. |

引用到的模型：[`CustomHTML`](#customhtml)、[`CustomNavItem`](#customnavitem)、[`CustomProps`](#customprops)、[`FileViewer`](#fileviewer)、[`Group`](#group)、[`GroupSKU`](#groupsku)、[`PaymentProvider`](#paymentprovider)、[`PaymentSetting`](#paymentsetting)、[`StorageProduct`](#storageproduct)、[`User`](#user)


### StoragePolicy

- **模型 ID**：`170754188`
- **源文档**：<https://cloudrevev4.apifox.cn/storagepolicy-170754188d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | ID of the storage policy.；示例：`96u1` |
| `name` | string | 是 | Display name of the storage policy.；示例：`Default storage policy` |
| `allowed_suffix` | array \| null |  | List of file extensions allowed in this storage policy. Empty list means no limit on allowed extensions. |
| `denied_suffix` | array \| null |  | List of file extensions denied in this storage policy. Empty list means no limit on denied extensions. |
| `type` | string | 是 | Storage provider type.；枚举：`local`, `qiniu`, `upyun`, `oss`, `cos`, `s3`, `onedrive`, `remote`, `obs`, `load_balance`, `ks3`；示例：`local` |
| `allowed_name_regexp` | string \| null |  | If not empty, file name must match this regex. |
| `denied_name_regexp` | string \| null |  | If not empty, file name must NOT match this regex. |
| `max_size` | number | 是 | Max allowed size of a single file. `0` means no limit. |
| `relay` | boolean \| null |  | Indicates whether upload needs to be proxyed by Cloudreve. If `true`, the client should treat it as a `local` storage policy to process uploading. |
| `weight` | number \| null |  | Load balance weight of this storage policy. Only presented if this storage policy is child of a load balance storage policy. |
| `children` | array \| null |  | Child storage policies, only presented if policy type equals `load_balance`. |
| `chunk_concurrency` | integer \| null |  | Number of threads to use for concurrent chunk uploading. |

引用到的模型：[`StoragePolicy`](#storagepolicy)


### StorageProduct

- **模型 ID**：`163778411`
- **源文档**：<https://cloudrevev4.apifox.cn/storageproduct-163778411d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | UUID of the storage SKU.；示例：`ea602ab6-bd1e-40c3-b674-bef18fda7fa9` |
| `name` | string | 是 | Display name of the storage SKU.；示例：`Prenimum Storage` |
| `size` | integer | 是 | Contained storage in bytes. |
| `time` | integer | 是 | Valid duration in seconds.；示例：`2592000` |
| `price` | integer | 是 | Price in minimum currency unit.；示例：`1000` |
| `chip` | string \| null |  | Chip text.；示例：`Recomended` |
| `points` | integer \| null |  | Price in points. Empty value indicate paying with points is disabled.；示例：`10000` |


### TaskListResponse

- **模型 ID**：`167747546`
- **源文档**：<https://cloudrevev4.apifox.cn/tasklistresponse-167747546d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `pagination` | object | 是 |  |
| `pagination.page_size` | integer | 是 | Maximum items included in one page.；示例：`50` |
| `pagination.next_token` | string | 是 | Token used to request the next page in cursor pagination.；示例：`eyJpZCI6Inh4cUR1QSJ9` |
| `pagination.is_cursor` | boolean |  | Whether the response is using cursor pagination. |
| `tasks` | array&lt;object&gt; | 是 |  |
| `tasks[*].created_at` | string | 是 | 示例：`2025-04-22T17:13:06+08:00` |
| `tasks[*].updated_at` | string | 是 | 示例：`2025-04-22T17:13:06+08:00` |
| `tasks[*].id` | string | 是 | ID of the tasks.；示例：`LO5GtW` |
| `tasks[*].status` | string | 是 | Status of the task；枚举：`queued`, `processing`, `suspending`, `error`, `canceled`, `completed`；示例：`completed` |
| `tasks[*].type` | string | 是 | 枚举：`media_meta`, `entity_recycle_routine`, `explicit_entity_recycle`, `upload_sentinel_check`, `create_archive`, `extract_archive`, `relocate`, `remote_download`, `import`；示例：`extract_archive` |
| `tasks[*].summary` | object \| null |  |  |
| `tasks[*].duration` | integer \| null |  | Tasl executed duration in milliseconds.；示例：`1908` |
| `tasks[*].resume_time` | integer \| null |  | Time stamp of the next expected resume time for suspended task.；示例：`1745313204` |
| `tasks[*].error` | string \| null |  | Error message (if any). |
| `tasks[*].error_history` | array \| null |  | List of error messages in previous retries (if any). |
| `tasks[*].retry_count` | integer \| null |  | Retry count. |
| `tasks[*].node` | object | 是 | Node of which this tasks is distributed onto. |
| `tasks[*].node.id` | string | 是 | ID of the node.；示例：`xmhb` |
| `tasks[*].node.name` | string | 是 | Name of the node.；示例：`Master` |
| `tasks[*].node.type` | string | 是 | Type of the node.；枚举：`master`, `slave` |
| `tasks[*].node.capabilities` | string | 是 | [Boolset](https://docs.cloudreve.org/en/api/boolset) encoded node capabilities. |

引用到的模型：[`Node`](#node)、[`PaginationResults`](#paginationresults)、[`TaskResponse`](#taskresponse)


### TaskResponse

- **模型 ID**：`167753596`
- **源文档**：<https://cloudrevev4.apifox.cn/taskresponse-167753596d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `created_at` | string | 是 | 示例：`2025-04-22T17:13:06+08:00` |
| `updated_at` | string | 是 | 示例：`2025-04-22T17:13:06+08:00` |
| `id` | string | 是 | ID of the tasks.；示例：`LO5GtW` |
| `status` | string | 是 | Status of the task；枚举：`queued`, `processing`, `suspending`, `error`, `canceled`, `completed`；示例：`completed` |
| `type` | string | 是 | 枚举：`media_meta`, `entity_recycle_routine`, `explicit_entity_recycle`, `upload_sentinel_check`, `create_archive`, `extract_archive`, `relocate`, `remote_download`, `import`；示例：`extract_archive` |
| `summary` | object \| null |  |  |
| `duration` | integer \| null |  | Tasl executed duration in milliseconds.；示例：`1908` |
| `resume_time` | integer \| null |  | Time stamp of the next expected resume time for suspended task.；示例：`1745313204` |
| `error` | string \| null |  | Error message (if any). |
| `error_history` | array \| null |  | List of error messages in previous retries (if any). |
| `retry_count` | integer \| null |  | Retry count. |
| `node` | object | 是 | Node of which this tasks is distributed onto. |
| `node.id` | string | 是 | ID of the node.；示例：`xmhb` |
| `node.name` | string | 是 | Name of the node.；示例：`Master` |
| `node.type` | string | 是 | Type of the node.；枚举：`master`, `slave` |
| `node.capabilities` | string | 是 | [Boolset](https://docs.cloudreve.org/en/api/boolset) encoded node capabilities. |

引用到的模型：[`Node`](#node)


### Token

- **模型 ID**：`163781380`
- **源文档**：<https://cloudrevev4.apifox.cn/token-163781380d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `access_token` | string | 是 | Access token that can be used to request API on user's behalf.；示例：`eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoiYWNjZXNzIiwic3ViIjoibHB1YSIsImV4cCI6MTc0NTY1NDMwOCwibmJmIjoxNzQ1NjUwNzA4fQ.n2z8AY-A9GC-CymOsLSA8ruV3vYgNJd27MXRcm4bVu8` |
| `access_expires` | string | 是 | Expiration date of the access token.；示例：`2025-04-26T15:58:28.456762+08:00` |
| `refresh_token` | string | 是 | Refresh token that can be used to refresh a new pair of access token and refresh token.；示例：`eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0b2tlbl90eXBlIjoicmVmcmVzaCIsInN1YiI6ImxwdWEiLCJleHAiOjE3NjEyMDI3MDgsIm5iZiI6MTc0NTY1MDcwOCwic3RhdGVfaGFzaCI6Ikk1OCtSbmsrTHVpTkxBbjBqek9KNG45OUorV3hqL0pzbjJoRVYrUXBhelE9In0.KoechX6_A2NeVcfFAlHkRLk572hjPKepP0XWfbvBxZY` |
| `refresh_expires` | string | 是 | Expiration date of the refresh token.；示例：`2025-10-23T14:58:28.456762+08:00` |


### User

- **模型 ID**：`163771507`
- **源文档**：<https://cloudrevev4.apifox.cn/user-163771507d0>

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | ID of the user.；示例：`6JIo` |
| `email` | string \| null |  | Email of the user. For anonymous session, it is empty. |
| `nickname` | string \| null | 是 | Display name of the user.；示例：`Johnny Zhang` |
| `created_at` | string | 是 | Time at which the user is created. For anonymous session, this value is invalid.；示例：`2023-08-06T19:21:59+08:00` |
| `anonymous` | boolean \| null | 是 | Indicating whether the session is anonymous. |
| `group` | object | 是 |  |
| `group.id` | string | 是 | ID of the group.；示例：`1AI8` |
| `group.name` | string | 是 | Name of the group.；示例：`Admin` |
| `group.permission` | string | 是 | Permission boolset of the group. Refer to [Boolset](https://docs.cloudreve.org/api/boolset) for how to read it.；示例：`/f8B` |
| `group.direct_link_batch_size` | integer | 是 | The maximum number of files allowed for users to obtain direct links in a single batch, fill in 0 means no batch generation of direct links is allowed.；示例：`10` |
| `group.trash_retention` | integer | 是 | The retention time in seconds of files in the trash bin, files will be permanently deleted after the expiration time. Changing this setting will not affect files already in the trash bin.；示例：`864000` |
| `status` | string \| null |  | 枚举：`active`, `inactive`, `manual_banned`, `sys_banned` |
| `avatar` | string \| null | 是 | Source type of the profile picture. Empty value indicates no profile picture.；枚举：`file`, `gravatar`；示例：`file` |
| `preferred_theme` | string \| null | 是 | Primary color of preferred theme.；示例：`#131313` |
| `credit` | integer \| null | 是 | Credit balance. |
| `language` | string | 是 | Primary language.；示例：`en-US` |
| `disable_view_sync` | string \| null |  | Whether syncing view setting to server is enabled. |
| `share_links_in_profile` | string \| null |  | What type of share link is visable in user's profile.；枚举：`[Empty string]`, `all_share`, `hide_share` |

引用到的模型：[`Group`](#group)

