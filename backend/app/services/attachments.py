# AI生成
"""附件核心业务服务。

红线 1：本模块同时支持两种上传模式：
    - 「前端直传」：``get_upload_token`` 签发指令 → 前端直传网盘 →
      ``bind_attachment`` 登记元数据（不接触文件流）
    - 「后端中转」（方案 A）：``upload_and_bind`` 接收文件流，调
      ``Provider.store()`` 落地后登记元数据
    另有 ``stream_attachment`` 反向流式代理：用凭据拉取 Provider 文件流
    回传浏览器（WebDAV 专用，凭据不外泄）。

红线 2：本模块位于核心层 ``app/services/``，不依赖 ``app/modules/``，
    由 import-linter 的 ``core-no-modules`` 契约守护。

红线 3：``get_preview_url`` 按附件**当初落库时的** ``provider`` 实例化
    StorageProvider，而非当前配置的 ``STORAGE_ENGINE`` —— 这样切了
    存储商之后，老附件仍能正确生成预览链接。
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Iterator

from ..core.config import Settings, settings, write_storage
from ..repositories.repos import Repositories
from .serializers import attachment_out
from .storage_providers import (
    CloudreveProvider,
    StorageProvider,
    WebDAVProvider,
    available_engines,
    get_storage_provider,
    safe_folder,
)

log = logging.getLogger("ledger.attachments")


# ------------------------------------------------------------------
# 上传凭证
# ------------------------------------------------------------------
def get_upload_token(filename: str, content_type: str) -> dict:
    """生成上传凭证（签发直传指令）。

    调用当前 ``STORAGE_ENGINE`` 配置的 Provider，返回给前端的「上传说明书」。
    前端按此说明书直传网盘，**文件流不经过本后端**（红线 1）。

    返回的 dict 在 Provider 原始指令基础上附 ``provider`` 字段，前端直传
    成功后须把它原样带回 ``POST /api/attachments/bind``，以便后端记录这条
    附件当初用了哪个存储商（切了存储商后老附件仍能正确预览，红线 3）。
    """
    provider = get_storage_provider()
    instruction = provider.get_upload_instruction(filename, content_type)
    # 约定字段齐全性兜底：Provider 实现可能只返回部分字段
    instruction.setdefault("method", "POST")
    instruction.setdefault("headers", {})
    instruction.setdefault("form_fields", {})
    # 记录这条上传用了哪个 provider，bind 时落库
    instruction["provider"] = provider.name
    return instruction


# ------------------------------------------------------------------
# 绑定元数据
# ------------------------------------------------------------------
def bind_attachment(repos: Repositories, payload: dict) -> dict:
    """绑定附件元数据。

    前端直传网盘成功后，把 ``file_key`` / 名称 / 大小等带回本接口，
    后端据此在 ``attachments`` 表登记一条元数据。**不接收文件内容**。

    ``payload`` 期望字段（snake_case，由路由层从 Pydantic schema 转来）::

        {
            "file_key": "...",        # 网盘返回的唯一文件 ID / Object Key
            "provider": "cloudreve",  # 上传时用的存储商（缺省取当前配置）
            "file_name": "发票.pdf",
            "mime_type": "application/pdf",
            "size_bytes": 12345,
            "ref_type": "transaction",
            "ref_id": "t_xxx",
        }
    """
    file_key = payload.get("file_key")
    if not file_key:
        raise ValueError("file_key 不能为空")
    ref_id = payload.get("ref_id")
    if not ref_id:
        raise ValueError("ref_id 不能为空")

    # provider 缺省：前端没带回时取当前配置的引擎
    provider = payload.get("provider") or settings.storage_engine

    data = {
        "file_key": file_key,
        "provider": provider,
        "file_name": payload.get("file_name", ""),
        "mime_type": payload.get("mime_type", "application/octet-stream"),
        "size_bytes": int(payload.get("size_bytes", 0)),
        "ref_type": payload.get("ref_type", "transaction"),
        "ref_id": ref_id,
    }
    row = repos.attachments.create(data)
    log.info(
        "附件已绑定 | id=%s provider=%s ref=%s/%s size=%s",
        row.id, row.provider, row.ref_type, row.ref_id, row.size_bytes,
    )
    return attachment_out(row)


# ------------------------------------------------------------------
# 预览链接
# ------------------------------------------------------------------
def get_preview_url(repos: Repositories, attachment_id: str) -> str | None:
    """获取附件预览 / 下载链接，返回 ``None`` 表示需走流式代理。

    **按这条附件当初的 ``provider`` 实例化 StorageProvider**，而非当前
    配置的 ``STORAGE_ENGINE``（红线 3）。切了存储商之后，老附件仍指向
    原来的 provider，能正确生成预览链接。

    返回 ``None``（如 WebDAV）：外部 URL 需凭据，不能直接 302 给浏览器。
    路由层改走 :func:`stream_attachment` 流式代理。
    """
    row = repos.attachments.get_or_404(attachment_id, "附件")
    provider = _provider_for(row.provider)
    return provider.get_preview_url(row.file_key)


def stream_attachment(repos: Repositories, attachment_id: str) -> tuple[Iterator[bytes], str]:
    """流式拉取附件内容，返回 ``(字节块迭代器, content_type)``。

    仅供 :meth:`get_preview_url` 返回 ``None`` 的 Provider（如 WebDAV）使用 ——
    外部 URL 需凭据，后端用凭据拉取文件流再返回给浏览器，不暴露凭据。
    路由层用 ``StreamingResponse`` 包裹迭代器回传。

    ``content_type`` 取自附件落库时的 ``mime_type``，缺省 ``application/octet-stream``。
    """
    row = repos.attachments.get_or_404(attachment_id, "附件")
    provider = _provider_for(row.provider)
    iterator = provider.stream(row.file_key)
    content_type = row.mime_type or "application/octet-stream"
    log.info("流式代理附件 | id=%s provider=%s file_key=%s", row.id, row.provider, row.file_key)
    return iterator, content_type


def _provider_for(engine: str) -> StorageProvider:
    """按指定引擎实例化 Provider（供 get_preview_url 按 attachment.provider 回溯）。"""
    return get_storage_provider(engine)


# ------------------------------------------------------------------
# 查询
# ------------------------------------------------------------------
def list_by_ref(repos: Repositories, ref_type: str, ref_id: str) -> list[dict]:
    """按业务实体列附件（自动叠加软删除与 user_id 作用域）。

    ``ref_type`` / ``ref_id`` 构成多态关联：``("transaction", "t_xxx")``
    指某笔流水的附件，``("todo", "todo_xxx")`` 指某个待办的附件。
    """
    rows = repos.attachments.list_by_ref(ref_type, ref_id)
    return [attachment_out(r) for r in rows]


# ------------------------------------------------------------------
# 软删除
# ------------------------------------------------------------------
def delete_attachment(repos: Repositories, attachment_id: str) -> dict:
    """软删除附件（置 ``deleted_at``，不物理删除）。

    ⚠️ 本方法只登记删除标记，**不通知外部网盘删除文件**。外部文件的清理
    需走专门的清理任务（按 ``deleted_at`` 扫描，调用 Provider 的删除接口），
    避免误删后无法恢复。第一期不实现清理任务。
    """
    row = repos.attachments.get_or_404(attachment_id, "附件")
    repos.attachments.update(row, {"deleted_at": dt.datetime.now()})
    log.info("附件已软删除 | id=%s file_key=%s", row.id, row.file_key)
    return {"id": attachment_id, "deleted": True}


# ------------------------------------------------------------------
# 上传 + 绑定（方案 A：后端中转）
# ------------------------------------------------------------------
def upload_and_bind(
    repos: Repositories,
    content: bytes,
    file_name: str,
    mime_type: str,
    *,
    ref_type: str = "transaction",
    ref_id: str = "",
) -> dict:
    """接收文件流，按 ``storage.engine`` 落地并登记元数据（方案 A 统一中转）。

    与 ``bind_attachment`` 的区别：``bind_attachment`` 是前端直传网盘成功后
    仅登记元数据（不接触文件流）；本方法**接收文件流**，由后端调
    ``Provider.store()`` 落地（本地写盘 / Cloudreve 转发），再登记元数据。

    - ``content``：原始文件字节流
    - ``file_name``：原始文件名（落 ``Attachment.file_name``，仅展示用）
    - ``mime_type``：MIME 类型
    - ``ref_type`` / ``ref_id``：多态关联，如 ``("transaction", "t_xxx")``
    - 返回：序列化后的附件元数据（含 ``id`` / ``fileKey`` / ``provider`` 等）

    **按 ``ref_type`` 自动归集子目录**：待办附件（``ref_type="todo"``）会落到
    存储根目录下的 ``待办/`` 文件夹（本地引擎 = ``data/attachments/待办/``）。
    映射表是 :data:`~app.services.storage_providers.REF_TYPE_FOLDERS`，
    前端**不能**自己传目录名 —— 那是路径穿越的入口。
    """
    if not ref_id:
        raise ValueError("ref_id 不能为空")

    engine = settings.storage_engine
    provider = get_storage_provider(engine)
    file_key = provider.store(
        content, file_name, mime_type, folder=safe_folder(ref_type),
    )

    data = {
        "file_key": file_key,
        "provider": engine,
        "file_name": file_name or "untitled",
        "mime_type": mime_type or "application/octet-stream",
        "size_bytes": len(content),
        "ref_type": ref_type,
        "ref_id": ref_id,
    }
    row = repos.attachments.create(data)
    log.info(
        "附件已上传并绑定 | id=%s provider=%s ref=%s/%s size=%s",
        row.id, row.provider, row.ref_type, row.ref_id, row.size_bytes,
    )
    return attachment_out(row)


def rebind_attachments(
    repos: Repositories, ref_type: str, from_ref_id: str, to_ref_id: str,
) -> dict:
    """批量改绑：把 ``ref_id=from_ref_id`` 的附件全部改绑到 ``to_ref_id``。

    用于「选文件时立即上传到临时 ref_id，保存流水后再改绑到真实 tx.id」的流程。
    新建流水时还没有 tx.id，附件先上传到 ``temp_xxx``，流水保存后调本方法归位。
    """
    rows = repos.attachments.list_by_ref(ref_type, from_ref_id)
    for row in rows:
        repos.attachments.update(row, {"ref_id": to_ref_id})
    log.info(
        "附件改绑 | ref=%s/%s → %s count=%s",
        ref_type, from_ref_id, to_ref_id, len(rows),
    )
    return {"rebound": len(rows)}

# ==================================================================
# 存储配置管理（设置页「存储与数据」标签）
# ==================================================================
# 与 database.switch_driver 同一模式：只改 config.yaml，**当前进程不跟着换**
# （重启后生效）。settings 是启动时载入的内存快照，write_storage 改的是磁盘，
# 两者不一致时前端显示「待重启」。
def _mask_secret(value: str) -> str:
    """脱敏敏感值（密码等）：只回前端「有没有设」与「前几位」，不回完整值。

    设置页要显示「已设置 / 未设置」并让用户判断要不要改，但完整密码
    不该出现在 HTTP 响应里。返回前 4 位 + ``****`` 仅供用户辨认。
    """
    if not value:
        return ""
    if len(value) <= 4:
        return "****"
    return value[:4] + "****"


def _storage_snapshot() -> dict:
    """构建 storage 子快照（与 ``database.snapshot`` 中 ``storage`` 字段同形）。

    读磁盘配置（``Settings.load``）而非内存快照 —— 刚写完配置文件后要
    把磁盘真相回给前端，否则「保存了但显示没变」。
    """
    live = Settings.load(settings.config_path)
    return {
        "engine": live.storage_engine,
        "runningEngine": settings.storage_engine,
        "restartRequired": live.storage_engine != settings.storage_engine,
        "cloudreve": {
            "baseUrl": live.storage_cloudreve_base_url,
            "email": live.storage_cloudreve_email,
            "hasEmail": bool(live.storage_cloudreve_email),
            "password": _mask_secret(live.storage_cloudreve_password),
            "hasPassword": bool(live.storage_cloudreve_password),
            "basePath": live.storage_cloudreve_base_path,
            "baseUri": live.storage_cloudreve_base_uri,
        },
        "webdav": {
            "baseUrl": live.storage_webdav_base_url,
            "username": live.storage_webdav_username,
            "hasUsername": bool(live.storage_webdav_username),
            "password": _mask_secret(live.storage_webdav_password),
            "hasPassword": bool(live.storage_webdav_password),
            "basePath": live.storage_webdav_base_path,
        },
        "availableEngines": list(available_engines()),
    }


def save_storage_config(payload: dict) -> dict:
    """保存云存储配置到 ``config.yaml``（重启后生效），返回更新后的 storage 快照。

    ``payload`` 字段（snake_case，由路由层从 Pydantic schema 转来）::

        {
            "engine": "cloudreve",     # None = 不改
            "base_url": "https://...",  # None = 不改；"" = 清空
            "email": "user@example.com", # None = 不改；"" = 清空
            "password": "xxxx",        # None = 不改；"" = 清空
        }

    与 ``switch_driver`` 同一模式：只写配置文件，**当前进程不跟着换**
    （``settings`` 是启动时载入的内存快照）。返回的快照里 ``restartRequired``
    会告诉前端「改了、还没重启」。
    """
    engine = payload.get("engine")
    base_url = payload.get("base_url")
    email = payload.get("email")
    password = payload.get("password")
    base_path = payload.get("base_path")
    webdav_base_url = payload.get("webdav_base_url")
    webdav_username = payload.get("webdav_username")
    webdav_password = payload.get("webdav_password")
    webdav_base_path = payload.get("webdav_base_path")

    # 校验 engine
    if engine is not None:
        engine = engine.strip().lower()
        known = available_engines()
        if engine not in known:
            raise ValueError(
                f"未知存储引擎：{engine!r}（可选：{'、'.join(known)}）"
            )

    try:
        write_storage(
            engine=engine,
            cloudreve_base_url=base_url,
            cloudreve_email=email,
            cloudreve_password=password,
            cloudreve_base_path=base_path,
            webdav_base_url=webdav_base_url,
            webdav_username=webdav_username,
            webdav_password=webdav_password,
            webdav_base_path=webdav_base_path,
        )
    except Exception as exc:                       # noqa: BLE001
        raise ValueError(f"写入配置文件失败：{type(exc).__name__}: {exc}") from exc

    log.info(
        "存储配置已保存 | engine=%s cr(base_url=%s email=%s password=%s base_path=%s) "
        "wd(base_url=%s username=%s password=%s base_path=%s)",
        engine, base_url is not None, email is not None, password is not None, base_path is not None,
        webdav_base_url is not None, webdav_username is not None, webdav_password is not None,
        webdav_base_path is not None,
    )
    return _storage_snapshot()


def test_storage_connection(payload: dict) -> dict:
    """测试云存储连接（不写配置、不传文件）。

    按 ``engine``（省略时取当前配置的引擎）实例化对应 Provider 做连通性检查：
    - ``cloudreve`` → Cloudreve v4 登录（``POST /api/v4/session/token``）
    - ``webdav``    → WebDAV PROPFIND 探测

    前端把表单里填的字段带过来，省略的字段回退到**磁盘配置**的值 ——
    这样「已保存配置的回显测试」与「未保存的草稿测试」走同一条路径。

    ⚠️ 回退必须读磁盘（``Settings.load``）而非 ``settings`` 内存快照：
    保存配置只写了 config.yaml，``settings`` 是启动时载入的内存快照、不会跟着更新。
    如果回退到 ``settings``，刚保存了新密码就点测试连接，拿到的还是旧密码（空串），
    必然登录失败。
    """
    live = Settings.load(settings.config_path)
    engine = (payload.get("engine") or live.storage_engine).strip().lower()

    if engine == "webdav":
        base_url = payload.get("webdav_base_url")
        username = payload.get("webdav_username")
        password = payload.get("webdav_password")
        if base_url is None:
            base_url = live.storage_webdav_base_url
        if username is None:
            username = live.storage_webdav_username
        if password is None:
            password = live.storage_webdav_password
        provider = WebDAVProvider(base_url=base_url, username=username, password=password)
        return provider.test_connection()

    # 默认走 Cloudreve（向后兼容：老前端不传 engine 时走此分支）
    base_url = payload.get("base_url")
    email = payload.get("email")
    password = payload.get("password")
    if base_url is None:
        base_url = live.storage_cloudreve_base_url
    if email is None:
        email = live.storage_cloudreve_email
    if password is None:
        password = live.storage_cloudreve_password
    provider = CloudreveProvider(base_url=base_url, email=email, password=password)
    return provider.test_connection()