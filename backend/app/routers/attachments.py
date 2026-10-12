# AI生成
"""附件接口（对象存储，按 ``storage.engine`` 分派 Local / WebDAV）。

共 17 个端点，分四组（路径均省略 ``/api/attachments`` 前缀）：

**上传 / 绑定 / 预览**（业务附件主链路）

    GET    /upload-token              签发上传说明书（方案 A 下均指向后端中转）
    POST   /bind                      上传成功后登记元数据
    POST   /upload                    后端中转上传（方案 A，按 engine 分派）
    POST   /rebind                    批量改绑附件到新实体
    GET    /{id}/view                 预览/下载（302 重定向或后端流式代理）

**列表 / 删除**

    GET    /                           按业务实体列附件
    GET    /storage-stats              附件存储占用统计（设置页「附件占用」卡片）
    DELETE /{id}                       软删除附件

**配置管理**

    PUT    /storage-config             保存云存储配置（写 config.yaml）
    POST   /storage-test               测试云存储连接（不写配置）

**云盘管理**（WebDAV 专用）

    GET    /drive/files                列目录
    POST   /drive/upload               上传文件到云盘
    POST   /drive/download-url         获取下载链接
    GET    /drive/stream               流式查看（凭据不外泄）
    DELETE /drive/files                删除文件
    POST   /drive/rename               重命名
    POST   /drive/mkdir                创建文件夹

红线 1：``/upload`` 与 ``/drive/upload`` 接收文件流，由后端调
    ``Provider.store()`` 落地（方案 A 统一中转），不向前端暴露 Provider 凭据。
    ``/drive/stream`` 反向流式代理：后端用凭据拉取文件流回传浏览器。
"""
from __future__ import annotations

import os

from fastapi import APIRouter, Body, Depends, File, Query, Request, UploadFile
from fastapi.responses import RedirectResponse, StreamingResponse
from starlette.responses import Response

from ..core.config import settings
from ..core.deps import get_current_user, get_repos
from ..db.models import User
from ..repositories.repos import Repositories
from ..schemas import AttachmentBindIn, StorageConfigIn, StorageTestIn
from ..services import attachments as attachments_service
from ..services.storage_providers import get_storage_provider

router = APIRouter(prefix="/api/attachments", tags=["attachments"])


# ------------------------------------------------------------------
# 上传凭证（签发上传说明书）
# ------------------------------------------------------------------
@router.get("/upload-token", summary="签发上传说明书（方案 A：指向后端上传端点）")
def get_upload_token(
    # ⚠️ query 参数必须显式 alias 成 camelCase：前端发来的 ?contentType=
    # 裸写 content_type 会被静默忽略，前端拿不到正确的上传指令。
    _user: User = Depends(get_current_user),
    filename: str = Query(..., min_length=1, max_length=255, description="文件名"),
    content_type: str = Query(
        None,
        alias="contentType",
        max_length=64,
        description="MIME 类型（可省略，由网盘推断）",
    ),
) -> dict:
    """生成上传凭证。

    返回给前端的「上传说明书」::

        {
            "url": "/api/attachments/upload",  # 方案 A：统一走后端中转
            "method": "POST",
            "headers": {},
            "formFields": {},
            "fileKey": "...",            # 预期 file_key
            "provider": "webdav"        # 存储商（带回 bind）
        }

    ⚠️ 方案 A 之下**所有** Provider 的直传地址都指向本后端的上传端点 ——
    外部网盘需要后端持有的凭据，前端无法直传。本端点因此只服务「拿一份
    说明书」这个旧契约，真正上传走 ``POST /api/attachments/upload``。
    """
    return attachments_service.get_upload_token(filename, content_type or "")


# ------------------------------------------------------------------
# 绑定元数据
# ------------------------------------------------------------------
@router.post("/bind", status_code=201, summary="登记附件元数据")
def bind_attachment(
    payload: AttachmentBindIn,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    """上传完成后登记元数据到数据库。

    **不接收文件内容**，只收元数据：``fileKey`` / 名称 / 大小 / 关联实体。
    正常路径下 ``POST /api/attachments/upload`` 已经登记完毕，本端点用于
    「先拿说明书 → 自行上传 → 再补登记」的分步场景。
    """
    return attachments_service.bind_attachment(repos, payload.model_dump(by_alias=False))


# ------------------------------------------------------------------
# 上传附件（方案 A：后端中转，按 engine 分派落盘 / 转发）
# ------------------------------------------------------------------
@router.post("/upload", status_code=201, summary="上传附件（后端中转，按 engine 分派）")
async def upload_attachment(
    file: UploadFile = File(..., description="附件文件（multipart/form-data）"),
    refType: str = Query("transaction", alias="refType", max_length=32, description="关联实体类型"),
    refId: str = Query(..., alias="refId", min_length=1, max_length=32, description="关联实体 ID"),
    albumId: str | None = Query(
        None, alias="albumId", max_length=32,
        description="可选的附件分组 ID（仅资产模块用：合同 / 发票 / 保单）。"
                    "新建资产时这里传的是前端临时键，资产存好后由 /rebind 的 albumMap 换成真实 ID",
    ),
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    """接收文件流，按 ``storage.engine`` 落地并登记元数据。

    - ``local`` → 写入 ``data/attachments/{file_key}``
    - ``webdav`` → PUT 到 WebDAV 服务器

    返回序列化后的附件元数据（含 ``id`` / ``fileKey`` / ``provider`` 等）。
    前端拿到后直接用于展示，无需再调 ``/bind``。
    """
    content = await file.read()
    file_name = file.filename or "untitled"
    mime_type = file.content_type or "application/octet-stream"
    return attachments_service.upload_and_bind(
        repos, content, file_name, mime_type,
        ref_type=refType, ref_id=refId, album_id=albumId,
    )


# ------------------------------------------------------------------
# 批量改绑（选文件时立即上传到临时 ref_id，保存流水后归位）
# ------------------------------------------------------------------
@router.post("/rebind", summary="批量改绑附件到新实体")
def rebind_attachments(
    payload: dict = Body(...),
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    """把 ``fromRefId`` 的附件全部改绑到 ``toRefId``。

    新建流水时附件先上传到临时 ref_id（``temp_xxx``），流水保存后调本方法
    把附件归位到真实的 ``tx.id``。

    ``albumMap``（可选）把附件分组从**前端临时键**换成**真实分组 id**；
    ``albumAssign``（可选，``{附件id: 分组id或null}``）直接指定每个附件的最终归属，
    **优先级高于 albumMap**。

    两者配合解决「新建资产时分组还没有真实 id」：分组必须挂在某个资产上
    （``asset_albums.asset_id`` 必填），而资产保存前还没有 id，所以弹窗里先用
    ``t1`` / ``t2`` 当 ``album_id`` 上传。用户在弹窗里拖动附件换组时改动只在前端
    内存里（那时资产还不存在，没法打 API），所以 ``albumAssign`` 是那次拖拽
    **唯一**能落库的途径。
    """
    return attachments_service.rebind_attachments(
        repos,
        payload.get("refType", "transaction"),
        payload["fromRefId"],
        payload["toRefId"],
        album_map=payload.get("albumMap") or {},
        album_assign=payload.get("albumAssign") or {},
    )


# ------------------------------------------------------------------
# 预览 / 下载（302 重定向 或 流式代理）
# ------------------------------------------------------------------
@router.get("/{attachment_id}/view", summary="预览/下载附件（302 重定向或后端流式代理）")
def view_attachment(
    attachment_id: str,
    request: Request,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> Response:
    """获取预览地址并跳转，或后端流式代理文件流。

    按这条附件**当初落库时的** ``provider`` 实例化 StorageProvider
    （而非当前配置），切了存储商后老附件仍能正确预览（红线 3）。

    两条路径：

    - **302 重定向**（local）：``get_preview_url`` 返回同源静态文件 URL，
      直接 302 给浏览器。
    - **流式代理**（webdav）：``get_preview_url`` 返回 ``None`` —— WebDAV
      文件 URL 需凭据，不能直接 302（浏览器会 401 或弹认证框）。后端用
      凭据拉取文件流再返回给浏览器，不暴露凭据，与方案 A 统一中转一致。

    **缓存（2026-10-12 P0）**：附件字节不可变（sha256 寻址 + 随机
    ``file_key`` + 只软删不删物理文件），两条路径都发
    ``Cache-Control: private, max-age=31536000, immutable``；有 sha256 的
    附件再附强 ETag，流式代理路径支持 ``If-None-Match`` → 304。

    ⚠️ 304 只在流式代理路径做：local 路径的 302 由浏览器跟随后对
    ``/attachments-static/{file_key}`` 发条件请求，那个 URL 自己答 304
    （见 ``main.py::serve_attachment``）。
    """
    info = attachments_service.attachment_view_info(repos, attachment_id)
    headers = {"Cache-Control": info["cache_control"]}
    if info["etag"]:
        headers["ETag"] = info["etag"]
    if (
        info["preview_url"] is None
        and info["etag"] is not None
        and attachments_service.etag_matches(
            request.headers.get("if-none-match"), info["etag"]
        )
    ):
        # 304 不携带 body；ETag / Cache-Control 必须回（RFC 9110 §15.4.5）
        return Response(status_code=304, headers=headers)
    if info["preview_url"] is not None:
        return RedirectResponse(url=info["preview_url"], status_code=302, headers=headers)
    iterator, content_type = attachments_service.stream_attachment(repos, attachment_id)
    return StreamingResponse(iterator, media_type=content_type, headers=headers)


# ------------------------------------------------------------------
# 列表（按业务实体）
# ------------------------------------------------------------------
@router.get("", summary="按业务实体列附件")
def list_attachments(
    # ⚠️ camelCase alias，与 reconciliations 路由同一写法
    ref_type: str = Query(..., alias="refType", max_length=32, description="业务实体类型"),
    ref_id: str = Query(..., alias="refId", max_length=32, description="业务实体 ID"),
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    """列出某业务实体的全部附件（自动叠加软删除与 user_id 作用域）。"""
    return attachments_service.list_by_ref(repos, ref_type, ref_id)


@router.get("/storage-stats", summary="附件存储占用统计")
def attachment_storage_stats(
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    """设置页「附件占用」卡片的数据源。

    作用域与列表接口一致（当前账本/用户）。返回::

        {
            "count": 12,          # 未删除附件记录数
            "trashedCount": 1,    # 回收站中的附件数（物理文件仍保留）
            "totalBytes": 10240,  # 逻辑占用：未删除附件大小合计
            "physicalBytes": 8192 # 物理占用：按 file_key 去重后
            "savedBytes": 2048,   # 内容去重省下的（total - physical）
            "dedupHits": 3,       # 复用已有文件的附件记录数
        }
    """
    return attachments_service.storage_stats(repos)


# ------------------------------------------------------------------
# 软删除
# ------------------------------------------------------------------
@router.delete("/{attachment_id}", summary="软删除附件")
def delete_attachment(
    attachment_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    """软删除附件（置 ``deleted_at``，不物理删除网盘文件）。

    外部网盘文件的清理需走专门的清理任务（第一期不实现）。
    """
    return attachments_service.delete_attachment(repos, attachment_id)

# ------------------------------------------------------------------
# 存储配置管理（设置页「存储与数据」标签）
# ------------------------------------------------------------------
@router.put("/storage-config", summary="保存云存储配置（写 config.yaml，重启后生效）")
def save_storage_config(payload: StorageConfigIn, _user: User = Depends(get_current_user)) -> dict:
    """保存云存储配置到 ``config.yaml``，**当前进程不跟着换**（重启后生效）。

    与 ``PUT /api/db/driver`` 同一模式：只改配置文件，``settings`` 内存快照
    不会变。返回更新后的 storage 快照（含 ``restartRequired``）。

    ``password`` 是敏感值：传空串 = 清空，省略 = 不动。
    """
    return attachments_service.save_storage_config(payload.model_dump(by_alias=False))


@router.post("/storage-test", summary="测试云存储连接（不写配置）")
def test_storage_connection(payload: StorageTestIn, _user: User = Depends(get_current_user)) -> dict:
    """用表单里的 ``webdavBaseUrl`` / ``webdavUsername`` / ``webdavPassword``
    测试 WebDAV 连通性。

    **不写配置、不传文件**。省略的字段回退到当前配置的值。
    返回 ``{"ok": bool, "message": str | None, "error": str | None}``。
    """
    return attachments_service.test_storage_connection(payload.model_dump(by_alias=False))

# ==================================================================
# 云盘管理（简易文件浏览器，WebDAV 专用）
# ==================================================================
# 与上面的附件接口不同：这里是**管理工具**，文件流经过后端中转。
# 云盘管理页面需要后端持有 WebDAV 凭据（Basic Auth），前端无法直传，
# 故在此场景放宽红线 1。
#
# ⚠️ 这七个端点只对 ``engine=webdav`` 有意义。``local`` 没有「远端目录」
#    可浏览（``get_storage_provider()`` 会实例化 LocalProvider，而它**没有**
#    ``list_files``），前端因此在 ``local`` 下根本不渲染本页（见
#    ``views/clouddrive.js``），后端这几条路径也就不会被走到。
def _default_drive_uri() -> str:
    """按当前引擎返回默认目录 URI（省略 uri 时的 fallback）。

    WebDAV 的伪协议根是 ``webdav://``，再拼配置里的 ``base_path``；
    ``base_path`` 为空即根目录。
    """
    base = settings.storage_webdav_base_path.strip("/").strip()
    return f"webdav://{base}/" if base else "webdav://"


@router.get("/drive/files", summary="列出目录下的文件（WebDAV）")
def drive_list_files(
    _user: User = Depends(get_current_user),
    uri: str | None = Query(None, max_length=512, description="目录 URI（省略=默认存储路径）"),
    page: int = Query(0, ge=0, description="页码（0 起；WebDAV 不支持服务端分页，仅作兼容签名）"),
    page_size: int = Query(50, ge=1, le=200, alias="pageSize", description="每页条数"),
) -> dict:
    """列出目录下的文件和子目录（WebDAV PROPFIND）。"""
    if uri is None:
        uri = _default_drive_uri()
    provider = get_storage_provider()
    try:
        return {"ok": True, "data": provider.list_files(uri, page, page_size)}
    except Exception as exc:                     # noqa: BLE001
        return {"ok": False, "error": str(exc), "data": None}


@router.post("/drive/upload", summary="上传文件到云盘（WebDAV）")
def drive_upload_file(
    _user: User = Depends(get_current_user),
    file: UploadFile = File(..., description="要上传的文件"),
    uri: str | None = Query(None, max_length=512, description="目标目录 URI（省略=默认存储路径）"),
) -> dict:
    """上传文件到指定目录（WebDAV PUT）。

    ⚠️ 刻意是**同步**函数（不是 ``async def``）：整条上传链路无 ``await``，
    写成 ``async def`` 会把事件循环卡住整个上传时长 —— 传一个 500MB 的文件，
    期间云盘页所有请求（列目录、切换视图）全部排队。交线程池则不卡。

    文件流经后端中转（管理工具场景，非附件存储）。
    ``uri`` 是目标**目录** URI，文件名从上传文件名取，自动拼接。

    文件**不读进内存**：只把 ``UploadFile`` 的底层流与字节数交给 Provider，
    由它直接流式 PUT 到 WebDAV。
    """
    if uri is None:
        uri = _default_drive_uri()
    provider = get_storage_provider()
    target_uri = uri.rstrip("/") + "/" + (file.filename or "unnamed")
    stream = file.file
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(0)
    try:
        data = provider.upload_file(
            target_uri, stream, file.content_type or "application/octet-stream", size=size,
        )
        return {"ok": True, "data": data}
    except Exception as exc:                     # noqa: BLE001
        return {"ok": False, "error": str(exc), "data": None}


@router.post("/drive/download-url", summary="获取文件下载链接（WebDAV）")
def drive_download_url(_user: User = Depends(get_current_user), payload: dict = Body(...)) -> dict:
    """获取一个或多个文件的临时下载 / 预览链接。

    请求体：``{"uris": ["webdav://文件.pdf", ...]}``。

    WebDAV 没有临时签名链接，返回 ``{"url": null, "stream": true, "uri": ...}``，
    前端改走 ``GET /api/attachments/drive/stream?uri=...`` 流式代理。
    """
    provider = get_storage_provider()
    uris = payload.get("uris") or []
    if not uris:
        return {"ok": False, "error": "uris 不能为空", "data": None}
    try:
        data = provider.get_download_url(uris)
        return {"ok": True, "data": data}
    except Exception as exc:                     # noqa: BLE001
        return {"ok": False, "error": str(exc), "data": None}


@router.get("/drive/stream", summary="流式查看 / 下载文件（WebDAV）")
def drive_stream_file(
    _user: User = Depends(get_current_user),
    uri: str = Query(..., max_length=512, description="文件 URI"),
) -> Response:
    """流式代理文件内容（WebDAV 文件 URL 需凭据，不能直接 302 给浏览器）。

    后端用凭据拉取文件流再返回浏览器，不暴露凭据。
    """
    provider = get_storage_provider()
    if provider.name != "webdav":
        return {"ok": False, "error": f"/drive/stream 仅支持 WebDAV，当前引擎：{provider.name}"}
    try:
        iterator, content_type = provider.stream_by_uri(uri)
        return StreamingResponse(iterator, media_type=content_type)
    except Exception as exc:                     # noqa: BLE001
        return {"ok": False, "error": str(exc)}


@router.delete("/drive/files", summary="删除文件（WebDAV）")
def drive_delete_files(_user: User = Depends(get_current_user), payload: dict = Body(...)) -> dict:
    """删除一个或多个文件 / 目录。

    请求体：``{"uris": ["webdav://文件.pdf", ...]}``。
    """
    provider = get_storage_provider()
    uris = payload.get("uris") or []
    if not uris:
        return {"ok": False, "error": "uris 不能为空", "data": None}
    try:
        data = provider.delete_files(uris)
        return {"ok": True, "data": data}
    except Exception as exc:                     # noqa: BLE001
        return {"ok": False, "error": str(exc), "data": None}


@router.post("/drive/rename", summary="重命名文件（WebDAV）")
def drive_rename_file(_user: User = Depends(get_current_user), payload: dict = Body(...)) -> dict:
    """重命名文件 / 目录。

    请求体：``{"uri": "...", "newName": "新名.pdf"}``
    """
    provider = get_storage_provider()
    uri = payload.get("uri")
    new_name = payload.get("newName") or payload.get("new_name")
    if not uri or not new_name:
        return {"ok": False, "error": "uri 和 newName 不能为空", "data": None}
    try:
        data = provider.rename_file(uri, new_name)
        return {"ok": True, "data": data}
    except Exception as exc:                     # noqa: BLE001
        return {"ok": False, "error": str(exc), "data": None}


@router.post("/drive/mkdir", summary="创建文件夹（WebDAV）")
def drive_mkdir(_user: User = Depends(get_current_user), payload: dict = Body(...)) -> dict:
    """创建文件夹。

    请求体：``{"uri": "..."}``（URI 以 ``/`` 结尾表示目录）
    """
    provider = get_storage_provider()
    uri = payload.get("uri")
    if not uri:
        return {"ok": False, "error": "uri 不能为空", "data": None}
    if not uri.endswith("/"):
        uri += "/"
    try:
        data = provider.create_directory(uri)
        return {"ok": True, "data": data}
    except Exception as exc:                     # noqa: BLE001
        return {"ok": False, "error": str(exc), "data": None}