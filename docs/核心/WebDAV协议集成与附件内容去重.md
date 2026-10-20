# WebDAV 协议集成与附件内容去重

> 📌 **2026-10-10：本文档由原 `docs/集成/WebDAV协议集成.md` 与「附件内容去重」
> 改造整合而成**，原集成文档已删除，本文是它的唯一去处。
> 第一部分是本次新增的去重设计，第二部分原样保留 WebDAV 集成的全部内容
> （章节编号沿用原文档的 §1–§7，内部交叉引用不变）。
>
> 📌 2026-10-08：Cloudreve 适配器已整体移除，WebDAV 是唯一的外部网盘实现
> （引擎只剩 `local` / `webdav`）。
>
> RFC 4918：https://datatracker.ietf.org/doc/html/rfc4918

---

# 第一部分：附件内容去重（2026-10-10）

## 1. 背景与目标

**问题**：附件上传链路（`upload_and_bind`）每次都用 `new_id("att_")` 生成全新
文件名落盘，完全没有内容层面的判断。同一个文件（同一张发票挂到多笔流水、
同一张截图传到多个待办）每传一次就物理存一份，云存储空间被重复内容白白占用。

**目标**：内容相同的附件**只物理存一份**，重复上传直接引用已有文件 ——
存储层零改动，收益全部来自「跳过落盘」。

**收益判断**：记账附件大多是票据、截图，「同一张发票传给多笔账单」是真实存在
的模式，此场景下收益明显；改动成本低（业务层一个查询 + 一个字段）、风险小。

## 2. 方案：内容寻址 + 逻辑引用分离

核心思路一句话：**物理文件按内容只存一份，`attachments` 表的多条记录（逻辑附件）
可以指向同一个 `file_key`**。

```
上传请求
    ↓
sha256(content) 计算摘要（content 本就在内存，hash 是顺路的事，近零成本）
    ↓
find_by_sha256()：同作用域（ledger/user）内查已有摘要（含已软删的行）
    ├─ 命中 → 跳过 Provider.store()，新记录直接指向已有 file_key，
    │          并继承命中行的 provider（物理文件在哪个引擎，记录就写哪个）
    └─ 未命中 → 照旧 store() 落盘
    ↓
INSERT attachments（sha256 一并落库）
```

**为什么按作用域去重，不做全局**：跨用户复用物理文件会让权限隔离与删除语义
纠缠不清（A 的文件物理被 B 引用着，谁也不能动），不值得。去重查询走
`AttachmentRepository.find_by_sha256()`，作用域自动叠加
（`ledger_id` 优先、回退 `user_id`），实现上**想跨都跨不了**。

**多对一不变式的代价**：`file_key → 物理文件` 从一对一变成多对一。
当前软删除（只置 `deleted_at`、从不物理删文件）恰好使这个多对一**无删除竞态** ——
只要物理删除仍走「专门的清理任务」，就必须先按 `file_key` 数未删除的引用行
（引用计数），否则会误删还被引用的文件。**引用计数留给清理任务实现时补**，
本次不做（第一期本来就没有清理任务）。

> 📌 **2026-10-13 补充（P1）**：网盘的物理删除仍未做，但**本地读缓存**的删除传播
> （`services/attachment_cache.py::discard`）已经实现了这条引用计数判据 ——
> `attachments.delete_attachment` 只在「同一 `file_key` 无其它存活引用」时才扫本地副本。
> 也就是说引用计数**已有第一处实现**，将来清理任务直接复用同一判据即可
> （网盘侧要比缓存侧多一步：删除前还得确认 Provider 能删、失败了要记账重试）。
>
> 📌 **2026-10-13 补充（P2）**：浏览器侧那两层（HTTP 缓存 / Service Worker 的
> `ledgerark-images-*`）**刻意不参与引用计数** —— 它们是纯副本，多留一份或早删一份
> 都不影响对错（最坏是下次重新回源）。需要计数判据的只有上面那条**本地读缓存**的删除传播。
> 三层的关系与各自的生效范围见 [PWA 与离线策略.md](PWA%20与离线策略.md) §三。

## 3. 数据模型与迁移

**`attachments` 表新增**（`db/models.py`）：

| 字段 | 类型 | 说明 |
|------|------|------|
| `sha256` | `String(64)` 可空 | SHA-256 hex 摘要。可空：存量行由回填脚本补齐（§6），NULL 行不参与去重 |

**索引**：`ix_attachments_user_sha256 (user_id, sha256)`，去重查询专用。
刻意**非唯一**：并发上传同一文件时，唯一索引会被 `user_id` 为 NULL 的老数据绕过
（SQL/PG 中 NULL 互不相等），形同虚设；竞态的最坏结果只是少省一份空间，
与去重之前的行为一致，不值得为此引入唯一约束的冲突分支处理。

**迁移**：`alembic/versions/0009_attachment_sha256.py`（revises 0008）。
启动时自动执行，无需手工操作。`downgrade` 会删索引 + 删列
（SQLite 走 `render_as_batch` 重建表）。

## 4. 上传链路改动

只改了一处业务代码：`services/attachments.py::upload_and_bind()`。

- `bind_attachment`（前端直传后的元数据登记）**不做去重**：方案 A 之下正常路径
  全走 `upload_and_bind`，`/bind` 只是「分步场景」的兜底端点，且前端不计算
  内容哈希，没有可信的摘要可查。
- 命中复用时**继承命中行的 `provider`**：新记录必须与物理文件实际所在的
  存储引擎一致，否则预览按 `Attachment.provider` 回溯时会指错地方
  （红线 3：记录每条附件当初用的存储商）。
- 序列化器（`serializers.attachment_out`）新增下发 `sha256` 字段，
  排障用，普通展示不用。

## 5. 关键决策与边界

| 决策 | 理由 |
|------|------|
| 软删的行**参与**去重 | 软删只置 `deleted_at`、物理文件还在，新上传完全可以指向它。若排除已删行，「删了再传同一个文件」会白白多存一份 —— 正是本次要省的东西。复用后两条记录各自独立地「存在 / 已删」，互不影响 |
| 已退役引擎（如 `cloudreve`）的行**不参与**复用 | 那些物理文件本就无法经正常链路预览，再让新记录指向它只会把问题扩散（`_RETIRED_ENGINES` 会兜成一句明确提示，但没必要制造新的坏行） |
| SHA-256 不再做 size 校验 | 摘要碰撞在实际中可忽略；`size_bytes` 本来就落库，真要排查时人眼可对 |
| 并发同传同一文件 | 两个请求可能都查不到、各落一份盘 —— 结果与改造前一致，无害。不做加锁/唯一约束兜底（见 §3 的索引决策） |
| `bind_attachment` 不去重 | 见 §4 |

## 6. 存量回填

`backend/backfill_attachment_sha256.py`：遍历 `sha256 IS NULL` 的附件行，
从存储读回文件算摘要、写回。要点：

- **幂等**：已有摘要的行一律跳过，跑多少遍都安全。
- 按 `provider` 分派：`local` 直接读 `storage_local_dir/{file_key}`；
  `webdav` 走 `WebDAVProvider.stream()` 流式累计哈希；退役引擎跳过并警告。
- 读不到文件（被手动清了 / 网盘删了）记失败继续跑，不中断；这些行保持 NULL，
  下次运行再试。
- 用法（在 `backend/` 下）：

  ```bash
  python backfill_attachment_sha256.py --dry-run   # 先看规模，不写库
  python backfill_attachment_sha256.py             # 正式回填
  ```

⚠️ WebDAV 引擎下每个附件都要拉一次远端流，附件多时耗时与流量都不可忽略 ——
建议低峰期跑。

## 7. 已知限制与未来工作

1. **去重范围 = 作用域**：同文件在两个账本/用户下各存一份（设计如此，见 §2）。
2. **物理清理任务**（第一期不做）实现时，必须先按 `file_key` 做引用计数，
   只删「无未删除记录引用」的文件 —— 这是多对一不变式下的硬前提。
3. **前端「秒传」**（先传摘要问后端有没有、命中免传文件体）未做：
   当前方案 A 之下文件流必经后端，省不了传输，只省存储；且后端本就要读
   全量字节，收益为零。将来若恢复前端直传，可基于已下发的 `sha256` 字段扩展。

---

# 第二部分：WebDAV 协议集成（原 `docs/集成/WebDAV协议集成.md` 全文）

> 以下章节编号沿用原文档（§1–§7），内部交叉引用保持原样。
> 「本文档」指原 WebDAV 集成文档（现已并入本文）。

## 1. 概述

### 1.1 为什么用 WebDAV

WebDAV 是基于 HTTP 的**标准协议**，Nextcloud / ownCloud / 坚果云 / 群猴云 /
任何支持 WebDAV 的网盘均可对接 —— 不绑死任一网盘产品，符合
「表结构与具体存储商解耦」（红线 3）的设计目标。
`StorageProvider` 抽象层就是为此存在的：加一家存储商 = 新增一个 Provider 实现
+ 在 `_PROVIDERS` 注册 + 加一段 `storage.<name>` 配置，表结构与业务代码不动。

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

### 1.3 核心架构决策：预览必须走流式代理，不能 302

| 维度 | 本地存储 | WebDAV |
|------|----------|--------|
| 认证 | 无（同源静态文件） | HTTP Basic Auth（用户名+密码） |
| 预览链接 | 同源 URL，可直接 302 | **需凭据才能访问，不能 302 给浏览器** |
| 预览方式 | `GET /{id}/view` 302 重定向 | `GET /{id}/view` **后端流式代理** |
| file_key | `att_xxx` 随机名 | 相对路径 `附件/att_xxx.pdf` |

**302 与流式代理的取舍是本适配器最核心的决策**：WebDAV 文件 URL 需凭据，
直接 302 给浏览器会弹认证框或 401。故 `WebDAVProvider.get_preview_url()` 返回
`None`，路由层检测到 `None` 后改走 `stream()` 流式代理 —— 后端用凭据拉取文件流
再返回给浏览器，不暴露凭据，与方案 A 统一中转一致。
`get_preview_url` 的返回类型因此是 `str | None` 而非 `str`：
**`None` 是「必须走 stream」的信号**，不是「没实现」。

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
  📌 **`store()` 会自己幂等建目录**（`ensure_directory()`：MKCOL 逐级创建，
  已存在返回 405 视为成功；建目录失败只降级成 info 日志，真正的失败由随后的 PUT 抛明确错误）
  —— 所以目录不存在**不会**让 PUT 失败。
  ⚠️ 本节早先写的是「`store()` **不会**自动创建该目录，需在云盘管理页用『新建文件夹』手动建」，
  那句话**已过期**（建目录是 `store()` 的日常步骤，见
  [记一笔附件功能设计.md](记一笔附件功能设计.md) §7 第 11 条）。
- `username` / `password`：Basic Auth 凭据。密码是敏感值，设置页脱敏回显。

### 2.2 切换引擎的语义

`storage.engine` 决定**新上传**走哪个 Provider（`local` 落盘 / `webdav` PUT）。
已落库的附件按 `Attachment.provider` 字段回溯到**当初**的 Provider，
切了引擎后老附件仍能正确预览（红线 3）—— 配置项管未来，这个字段管历史。

> 📌 2026-10-08 之前这里还有 `storage.cloudreve` 子段与 `engine=cloudreve` 选项，
> 均已删除。若老库里还有 `provider='cloudreve'` 的附件行，点开会得到一句明确提示
> （`storage_providers._RETIRED_ENGINES`）而不是笼统的「未知存储引擎」——
> 因为 `attachments` 表不绑存储商，那张表结构一行没动。
> 📌 2026-10-10 起附件去重（第一部分 §5）会**跳过**这类退役引擎的行，不让新上传
> 复用它们指向的文件。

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
- 云盘管理页另有一套 `webdav://` 伪协议 URI（见 §5.1），那是**前端 ↔ 路由层**的
  定位格式；`file_key` 本身是纯相对路径，不带任何协议前缀

### 3.3 流式代理（`backend/app/routers/attachments.py`）

`GET /api/attachments/{id}/view` 端点改造为两条路径：

```python
url = attachments_service.get_preview_url(repos, attachment_id)
if url is not None:
    return RedirectResponse(url=url, status_code=302)         # local
iterator, content_type = attachments_service.stream_attachment(repos, attachment_id)
return StreamingResponse(iterator, media_type=content_type)  # webdav
```

`StorageProvider` 基类新增 `stream()` 方法（默认 `raise NotImplementedError`），
`get_preview_url()` 返回类型改为 `str | None`。**`None` = 必须走 stream**，
不是「没实现」—— LocalProvider 走 302 不实现 `stream()`；
WebDAVProvider 走流式代理，`get_preview_url()` 恒返回 `None`。

### 3.4 配置回写（`backend/app/core/config.py`）

`_rewrite_storage` 抽出 `_rewrite_subsection` 辅助函数负责子段的定位 + 改写
（写成通用的：将来加 `s3` / `minio` 直接复用，不必再抄一遍）。
`write_storage` 的 4 个 webdav 参数 —— `webdav_base_url` / `webdav_username` /
`webdav_password` / `webdav_base_path` —— 统一 `None` = 不改 / 空串 = 清空 语义。
字段**保留 `webdav_` 前缀**是刻意的：字段名一旦发布就是 API 契约（前端 camelCase
对应），不能因为「目前只有一家」就改名。

## 4. 前端

### 4.1 设置页（`frontend/js/views/settings/storage.js`）

存储卡片（代码里标题就是「存储」）：

- **引擎选择**：**两张可点卡片**（local / webdav），底层是 `input[type=radio][name=storage-engine]`，
  选中态由 CSS `:has(input:checked)` 推导（`views/settings/storage.js:146-168`；2026-10-08 `786820d` 由 `<select>` 下拉改）
- **配置表单**：WebDAV 一组配置用 `<details>` 折叠，当前引擎是 webdav 时默认展开
- **按钮**：测试连接 / 保存配置（去掉切换按钮，改用引擎卡片 + 保存）

### 4.2 actions.js

- `storage-test`：把 webdavBaseUrl / webdavUsername / webdavPassword 连同 `engine`
  一并发过去，由**后端**判据决定怎么测（`local` 直接回「无需测试」）——
  别在前端按引擎分支，两边各写一套判据必然漂移
- `storage-save`：保存引擎 + WebDAV 配置，密码脱敏回显
- `storage-toggle`：已删除（改用两张引擎卡片 + `input[type=radio][name=storage-engine]`）

## 5. 云盘管理页（PROPFIND / MOVE / MKCOL / DELETE）

云盘管理页（列目录 / 上传 / 查看 / 重命名 / 删除 / 建文件夹）**只对 `engine=webdav` 有意义**
（`local` 没有远端目录可浏览，前端直接渲染引导页、压根不发这些请求）。
前端 `clouddrive.js` 只判 `webdav`，后端路由层用 `get_storage_provider()` 实例化后透传 URI。

### 5.1 URI 伪协议

WebDAV 用 `webdav://` 伪协议标识目录 / 文件（**仅用于前端 ↔ 路由层**，
与落库的 `file_key` 是两套格式，别混）：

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
（PROPFIND Depth:1 会把目录自己也列出来），返回云盘页约定的
`{"objects": [{"name", "uri", "is_dir", "size", "updated_at"}, ...]}`。

### 5.3 MOVE 重命名的中文路径编码

`Destination` 头指向新路径的完整 URL。HTTP 头用 latin-1 编码，中文路径
（如 `阿里云盘Open`）无法编码，会抛 `'latin-1' codec can't encode`。

`_encode_url_path` 对 URL 的 path 部分做 percent-encoding（`quote(path, safe='/')`），
只编码非 ASCII 字符，保留 `/` 分隔符。requests 对请求行 URL 会自动编码，
但 headers 不会，故 Destination 头需手动调此方法。

### 5.4 文件查看（流式代理）

WebDAV 没有临时签名链接（文件 URL 需凭据），所以查看**必须**走后端流式代理。
查看流程：

1. 前端调 `driveDownloadUrl([uri])`，后端返回 `[{"url": null, "stream": true, "uri": ...}]`
2. 前端检测到 `stream: true`，改调 `driveStreamView(uri)`
3. `driveStreamView` 用 `fetch` 拿 blob + `URL.createObjectURL` + `window.open`
4. 后端 `GET /api/attachments/drive/stream?uri=...` 调 `stream_by_uri()` 流式返回

### 5.5 前端改动

- `isWebdavEnabled()`：唯一判据（`engine === 'webdav'`）。⚠️ 判据要问「这个引擎
  **能不能**有云盘管理页」，不是「它是不是某个特定名字」—— 2026-10-06 就因为
  断言写死引擎名、页面却是对的而误判过一次
- `driveBase()`：根 URI 前缀。**保持成函数而不是常量**：URI 前缀仍随引擎走，
  将来接入别的网盘时改这一处即可，不必改遍所有调用点
- `uriToPath` / `pathToUri` / `breadcrumbHTML`：用 `driveBase()` 替代硬编码前缀
- `renderClouddrive`：非 webdav 引擎渲染引导页（带「前往设置」），不请求后端
- `loadClouddrive`：初始 uri 取配置的 `webdav.basePath`
- `drive-view` 动作：检测 `stream: true` 走 `driveStreamView`，否则 `window.open`

### 5.6 后端路由分派

云盘管理端点（`/drive/files`、`/drive/upload`、`/drive/rename`、`/drive/mkdir`、
`/drive/download-url`、`/drive/stream`）统一用 `get_storage_provider()` 实例化，
由 `WebDAVProvider` 提供 `list_files` / `upload_file` / `delete_files` / `rename_file` /
`create_directory`，路由层透传 URI 即可。

`_default_drive_uri()` 返回配置的默认目录 URI（省略 uri 参数时的 fallback）。
⚠️ 路由层**不**显式挡非 webdav 引擎 —— 那一组端点全部 `except Exception` 并返回
`{ok: false, error}`，而前端在 `local` 下压根不渲染本页，所以这些路径实际走不到。
真要防，`LocalProvider` 缺 `list_files` 会在那层被兜成 `{ok:false}`，不会 500。

## 6. 已知限制

1. **无分片上传**：WebDAV PUT 是单请求，大文件受服务器 `client_max_body_size` 限制。
   个人记账附件场景文件小，可接受。若需支持大文件，后续可加分片（WebDAV 无标准分片协议，
   需走 LOCK + PUT 多版本或依赖服务器扩展）。
2. **流式代理占后端带宽**：预览/下载走后端中转，与方案 A 一致。个人记账场景可接受。
3. **文件查看用 blob**：`driveStreamView` 把整个文件读进内存转 blob URL，大文件有内存压力。
   云盘管理页查看的文件一般较小（PDF / 图片），可接受。大文件可右键另存。
4. **密码明文存 config.yaml**：密码加密存储是独立需求，不在本次范围。
   ⚠️ 原文在这里引了一篇 `project-config-yaml-password-encryption.md` ——
   **那份稿子已经不在库里**（`docs/待开发/` 目录本身已于 2026-10-05 撤掉，见 [../README.md](../README.md)），
   别照着找。
5. **零离线单测**：2026-10-08 移除 Cloudreve 时，`upload_chunked_test.py` 一并删除。
   `_parse_propfind`（207 XML 解析）与 `rename_file`（MOVE 中文路径编码）
   都**只有 e2e 间接覆盖** —— 这两处恰好是「错了也不报错、只表现成列不出目录 /
   重命名报 latin-1 错误」的地方，值得补一个离线单测。

## 7. 关联文档

- [`docs/核心/记一笔附件功能设计.md`](记一笔附件功能设计.md) — 附件机制整体设计（方案 A 统一后端中转）
- [`backend/app/services/storage_providers.py`](../../backend/app/services/storage_providers.py) — `WebDAVProvider` 全部实现
- [`backend/app/services/attachments.py`](../../backend/app/services/attachments.py) — 附件核心服务（含第一部分的上传去重）
- [`backend/backfill_attachment_sha256.py`](../../backend/backfill_attachment_sha256.py) — 存量摘要回填脚本
