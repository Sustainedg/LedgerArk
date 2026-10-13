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
import hashlib
import logging
from typing import Iterator

from sqlalchemy import select

from ..core.config import Settings, settings, write_storage
from ..db.engine import db
from ..db.models import Attachment
from ..repositories.repos import Repositories
from . import attachment_cache
from .serializers import attachment_out
from .storage_providers import (
    StorageProvider,
    WebDAVProvider,
    available_engines,
    get_storage_provider,
    safe_folder,
)

log = logging.getLogger("ledger.attachments")


# ------------------------------------------------------------------
# 预览缓存（2026-10-12 P0，见 docs/评估/图片缓存与本地同步方案评估.md §六）
# ------------------------------------------------------------------
#: 附件预览 / 静态托管的缓存策略。
#:
#: 为什么敢发一年长缓存：附件内容**不可变** —— ``file_key`` 随机生成
#: （``att_xxx_原名``）、上传后没有任何接口能改写它指向的字节
#: （软删除也不删物理文件）、内容去重复用的是同一个 ``file_key``。
#: 一条附件的字节终身不变，``immutable`` 让浏览器连刷新验证都省掉。
#:
#: 为什么是 ``private`` 而不是 ``public``：``/attachments-static`` 虽在鉴权
#: 白名单里（无 user_id 概念，靠路径穿越校验兜底），但文件本身是用户的
#: 私密凭证，中间任何共享缓存都不该存它。
ATTACHMENT_CACHE_CONTROL = "private, max-age=31536000, immutable"


def attachment_etag(row: Attachment) -> str | None:
    """由内容摘要生成强 ETag；sha256 缺失（存量未回填）时返回 ``None``。

    返回 ``None`` 时**不发 ETag**，只发 :data:`ATTACHMENT_CACHE_CONTROL` ——
    没有 ETag 浏览器照样能按 max-age 缓存，只是刷新时无条件重新下载。
    """
    if not row.sha256:
        return None
    return f'"sha256-{row.sha256}"'


def etag_matches(if_none_match: str | None, etag: str) -> bool:
    """按 RFC 9110 §13.1.2 判断 ``If-None-Match`` 是否命中。

    处理三种形态：``*``（服务器上有该资源的任意表示即命中）、单个 ETag、
    逗号分隔的 ETag 列表；``W/`` 弱标记忽略 —— 我们发的是强 ETag，
    弱标记只可能是别的实现塞进来的。
    """
    if not if_none_match:
        return False
    if if_none_match.strip() == "*":
        return True
    for candidate in if_none_match.split(","):
        candidate = candidate.strip()
        if candidate.startswith("W/"):
            candidate = candidate[2:]
        if candidate == etag:
            return True
    return False


def attachment_view_info(repos: Repositories, attachment_id: str) -> dict:
    """一次查出 ``/view`` 需要的全部信息：预览 URL + 缓存头两件套。

    返回 ``{"preview_url": str | None, "etag": str | None,
    "cache_control": str}``。``preview_url`` 为 ``None`` 表示该附件要走
    流式代理（如 WebDAV），与 :func:`get_preview_url` 的判据一致。

    单独抽一个函数而不是让路由层连调两个服务函数：304 判定需要
    **先知道** ETag 再决定走哪条路径，而 ``get_preview_url`` 只回 URL。
    两次查询合成一次，路由层拿到的是齐套的决策信息。
    """
    row = repos.attachments.get_or_404(attachment_id, "附件")
    provider = _provider_for(row.provider)
    return {
        "preview_url": provider.get_preview_url(row.file_key),
        "etag": attachment_etag(row),
        "cache_control": ATTACHMENT_CACHE_CONTROL,
    }


def etag_for_file_key(file_key: str) -> str | None:
    """按 ``file_key`` 查附件的内容 ETag（``/attachments-static`` 用）。

    与 :func:`attachment_etag` 同一条口径，保证同一附件经 ``/view``
    （webdav 流式代理）与经 ``/attachments-static``（local 302 的落点）
    拿到**同一个 ETag** —— 内容一致，验证标识就该一致。

    🚨 这里走**裸 SQL** 而不走 ``repos``：``/attachments-static`` 是
    无用户上下文的公开静态路由（``auth_guard_test.py`` 的
    ``PREFIX_NO_AUTH``），``AttachmentRepository`` 的 user_id / ledger_id
    作用域在它身上没有意义。按物理文件查摘要也**不吃软删除过滤** ——
    软删的物理文件仍在盘上，缓存头照样该发。
    """
    with db.session() as session:
        row = session.execute(
            select(Attachment.sha256).where(Attachment.file_key == file_key).limit(1)
        ).first()
    sha = row[0] if row else None
    if not sha:
        return None
    return f'"sha256-{sha}"'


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
            "provider": "webdav",     # 上传时用的存储商（缺省取当前配置）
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
        # 同 upload_and_bind：可选分组，当纯数据存，不校验归属（核心层不认识 asset_albums）
        "album_id": payload.get("album_id") or None,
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

    **读穿透磁盘缓存（2026-10-12 P1）**：先查 ``attachment_cache`` ——
    命中直接吐本地盘字节（慢挂载 11.4s → 18ms，实测），未命中回源并
    **边回传边落盘**，下一次即命中。建不了缓存目录 / 写不进去只记
    warning，预览照常回源 —— 缓存是优化，不是正确性依赖。
    local 引擎走 302 到 ``/attachments-static``（文件本就在本地盘），
    永远进不到本函数，因此这里不需要按引擎分辨。

    ``content_type`` 取自附件落库时的 ``mime_type``，缺省 ``application/octet-stream``。
    """
    row = repos.attachments.get_or_404(attachment_id, "附件")
    content_type = row.mime_type or "application/octet-stream"
    cached = attachment_cache.lookup(row.file_key)
    if cached is not None:
        log.info("附件缓存命中 | id=%s file_key=%s", row.id, row.file_key)
        return attachment_cache.read_chunks(cached), content_type
    provider = _provider_for(row.provider)
    iterator = attachment_cache.populate(row.file_key, provider.stream(row.file_key))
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


def storage_stats(repos: Repositories) -> dict:
    """附件存储占用统计（设置页「附件占用」卡片）。

    作用域与列表接口一致（ledger_id 优先、回退 user_id）——
    设置页同一屏上的「当前数据量」也是同作用域，两边的口径对得上。

    数字分两套口径，别混：

    - **逻辑占用**（``totalBytes``）：未删除附件记录的 ``size_bytes`` 合计 ——
      「用户眼里这些附件有多大」。
    - **物理占用**（``physicalBytes``）：按 ``file_key`` 去重后的合计 ——
      「存储里真的躺了多少字节」。内容去重（2026-10-10）之后，同一物理文件
      可以被多条记录引用，逻辑 ≥ 物理，差值就是 ``savedBytes``（去重省下的）。

    全部行拉到内存里算 —— 个人记账附件量级小（几十到几千条），
    一条 SELECT 换来的简单性远比流式聚合值钱。软删除只置 ``deleted_at``
    不删物理文件，所以统计只看未删除记录：回收站的附件单独给个条数
    （``trashedCount``），其物理文件仍在、但不计入占用 —— 那是将来清理
    任务的事，本卡片不替它背数字。
    """
    rows = repos.attachments.list(include_deleted=True)
    active = [r for r in rows if r.deleted_at is None]
    # 同一 file_key 取最大 size（理论上同 key 的记录大小一致，取 max 是防脏数据的兜底）
    by_key: dict[str, int] = {}
    for r in active:
        size = r.size_bytes or 0
        if r.file_key not in by_key or size > by_key[r.file_key]:
            by_key[r.file_key] = size
    total = sum(r.size_bytes or 0 for r in active)
    physical = sum(by_key.values())
    return {
        "count": len(active),
        "trashedCount": len(rows) - len(active),
        "totalBytes": total,
        "physicalBytes": physical,
        "savedBytes": max(total - physical, 0),
        "dedupHits": len(active) - len(by_key),
    }


# ------------------------------------------------------------------
# 软删除
# ------------------------------------------------------------------
def delete_attachment(repos: Repositories, attachment_id: str) -> dict:
    """软删除附件（置 ``deleted_at``，不物理删除）。

    ⚠️ 本方法只登记删除标记，**不通知外部网盘删除文件**。外部文件的清理
    需走专门的清理任务（按 ``deleted_at`` 扫描，调用 Provider 的删除接口），
    避免误删后无法恢复。第一期不实现清理任务。

    **读缓存传播（2026-10-12 P1）**：本地缓存副本跟着软删除一起扫掉 ——
    一次 stat + unlink 的顺手操作。但内容去重（2026-10-10）让多条记录
    可共享一个 ``file_key``，所以**只有没有其它存活引用时才真扫**：
    另一条记录还指着同一份字节，缓存要继续活着，否则下次预览又得回源
    网盘重拉一遍。
    """
    row = repos.attachments.get_or_404(attachment_id, "附件")
    repos.attachments.update(row, {"deleted_at": dt.datetime.now()})
    # 作用域内（同用户 + 未删除）再没有同 file_key 的行 ⇒ 这份字节没人引了
    siblings = repos.attachments.list(
        filters=[Attachment.file_key == row.file_key], limit=1,
    )
    if not siblings:
        attachment_cache.discard(row.file_key)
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
    album_id: str | None = None,
) -> dict:
    """接收文件流，按 ``storage.engine`` 落地并登记元数据（方案 A 统一中转）。

    与 ``bind_attachment`` 的区别：``bind_attachment`` 是前端直传网盘成功后
    仅登记元数据（不接触文件流）；本方法**接收文件流**，由后端调
    ``Provider.store()`` 落地（本地写盘 / WebDAV PUT），再登记元数据。

    - ``content``：原始文件字节流
    - ``file_name``：原始文件名（落 ``Attachment.file_name``，仅展示用）
    - ``mime_type``：MIME 类型
    - ``ref_type`` / ``ref_id``：多态关联，如 ``("transaction", "t_xxx")``
    - ``album_id``：**可选**附件分组（只有资产模块用：合同 / 发票 / 保单各归一档）。
      🚨 这里**当纯数据存下、不校验它属于谁** —— 本模块是核心层，
      ``setup.cfg`` 的 ``core-no-modules`` 禁止 ``app.services`` import
      ``app.modules``，它根本不认识 ``asset_albums`` 这张表。
      代价是「挂别人的分组 id 也拦不住」，但那个 id 对读取端毫无意义
      （分组按 ``asset_id`` 列出，匹配不上就是未分类），所以不构成越权。
      真正的归属校验在**资产侧**：分组只有通过资产自己的端点才能增删改。
    - 返回：序列化后的附件元数据（含 ``id`` / ``fileKey`` / ``provider`` 等）

    **按 ``ref_type`` 自动归集子目录**：待办附件（``ref_type="todo"``）会落到
    存储根目录下的 ``待办/`` 文件夹（本地引擎 = ``data/attachments/待办/``）。
    映射表是 :data:`~app.services.storage_providers.REF_TYPE_FOLDERS`，
    前端**不能**自己传目录名 —— 那是路径穿越的入口。

    **内容去重（2026-10-10）**：先算 ``sha256`` 摘要，同作用域（账本/用户）内
    已有相同摘要的附件（含已软删的 —— 物理文件都还在）时**跳过落盘**，
    新记录直接指向已有 ``file_key``：多条附件记录 ↔ 一个物理文件。
    复用对象的 ``provider`` 也一并继承 —— 新记录必须与物理文件实际所在的
    存储引擎一致，否则预览按 ``Attachment.provider`` 回溯时会指错地方。
    设计详见 ``docs/核心/WebDAV协议集成与附件内容去重.md`` §去重。
    """
    if not ref_id:
        raise ValueError("ref_id 不能为空")

    # ── 内容去重：先算摘要，同作用域内已有相同内容则复用物理文件 ──
    # 流式场景下这也是零拷贝的：content 本来就在内存里，hash 是顺路的事。
    digest = hashlib.sha256(content).hexdigest()
    existing = repos.attachments.find_by_sha256(digest)
    # 退役引擎（如 cloudreve）的旧附件不参与复用：它指着的物理文件本就
    # 无法经正常链路预览，再让新记录也指向它只会把问题扩散。
    if existing is not None:
        try:
            _provider_for(existing.provider)
        except ValueError:
            log.warning(
                "去重命中已退役引擎的附件，不复用 | hit_id=%s provider=%s",
                existing.id, existing.provider,
            )
            existing = None

    if existing is not None:
        engine = existing.provider
        file_key = existing.file_key
        log.info(
            "附件去重命中 | sha256=%s reuse_file_key=%s provider=%s size=%s",
            digest, file_key, engine, len(content),
        )
    else:
        engine = settings.storage_engine
        provider = get_storage_provider(engine)
        file_key = provider.store(
            content, file_name, mime_type, folder=safe_folder(ref_type),
        )

    # ── 读缓存预热（2026-10-12 P1）：content 已在内存，顺手写一份本地副本 ──
    # 「上传完立刻预览」第一下就走本地盘，不必等第一次回源。只给需要流式
    # 代理的引擎写：local 的文件本就在 storage_local_dir（同机磁盘），
    # 再缓存一份纯属重复占地。
    if engine != "local":
        attachment_cache.store_bytes(file_key, content)

    data = {
        "file_key": file_key,
        "provider": engine,
        "file_name": file_name or "untitled",
        "mime_type": mime_type or "application/octet-stream",
        "size_bytes": len(content),
        "sha256": digest,
        "ref_type": ref_type,
        "ref_id": ref_id,
        "album_id": album_id or None,
    }
    row = repos.attachments.create(data)
    log.info(
        "附件已上传并绑定 | id=%s provider=%s ref=%s/%s size=%s album=%s dedup=%s",
        row.id, row.provider, row.ref_type, row.ref_id, row.size_bytes, row.album_id or "-",
        "hit" if existing is not None else "miss",
    )
    return attachment_out(row)


def rebind_attachments(
    repos: Repositories,
    ref_type: str,
    from_ref_id: str,
    to_ref_id: str,
    *,
    album_map: dict[str, str] | None = None,
    album_assign: dict[str, str | None] | None = None,
) -> dict:
    """批量改绑：把 ``ref_id=from_ref_id`` 的附件全部改绑到 ``to_ref_id``。

    用于「选文件时立即上传到临时 ref_id，保存流水后再改绑到真实 tx.id」的流程。
    新建流水时还没有 tx.id，附件先上传到 ``temp_xxx``，流水保存后调本方法归位。

    ``album_map`` 与 ``album_assign`` 一起解决**「新建资产时分组还没有真实 id」**：

    * ``album_map`` —— ``{前端临时分组键: 真实分组 id}``。上传时分组只能用临时键
      （``t1`` / ``t2``…）当 ``album_id``，因为分组必须属于某个资产而资产保存前还没有 id。
      资产存好后用它把临时键换成真实分组 id。
    * ``album_assign`` —— ``{附件 id: 分组 id 或 null}``，**优先级高于** ``album_map``。
      🚨 为什么必须有它：用户在弹窗里**拖动附件换组**（新建态还没法打 API，改动只在前端内存里），
      这时数据库里的 ``album_id`` 仍是上传时的值。只靠 ``album_map`` 的话，
      那张被拖动的附件会按**旧值**映射回去 —— 用户的拖拽被静默丢弃。
      所以前端必须把「每个附件最终该归哪个分组」一并交上来，这是唯一真相源。

    同样当纯数据处理，不校验目标分组存在 —— 那是资产侧的事。
    """
    rows = repos.attachments.list_by_ref(ref_type, from_ref_id)
    mapping = album_map or {}
    assign = album_assign or {}
    for row in rows:
        payload: dict[str, object] = {"ref_id": to_ref_id}
        if row.id in assign:
            # 前端给了明确归属（可能与库里现值不同，也可能显式为 null = 移回未分类）
            payload["album_id"] = assign[row.id] or None
        elif row.album_id and row.album_id in mapping:
            payload["album_id"] = mapping[row.album_id]
        repos.attachments.update(row, payload)
    log.info(
        "附件改绑 | ref=%s/%s → %s count=%s album_map=%s album_assign=%s",
        ref_type, from_ref_id, to_ref_id, len(rows), len(mapping), len(assign),
    )
    return {"rebound": len(rows)}

# ==================================================================
# 存储配置管理（设置页「存储与数据」标签）
# ==================================================================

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
            "engine": "webdav",        # None = 不改
            "webdav_base_url": "https://...",  # None = 不改；"" = 清空
            "webdav_username": "user",          # None = 不改；"" = 清空
            "webdav_password": "xxxx",          # None = 不改；"" = 清空
            "webdav_base_path": "附件",          # None = 不改；"" = 清空
        }

    与 ``switch_driver`` 同一模式：只写配置文件，**当前进程不跟着换**
    （``settings`` 是启动时载入的内存快照）。返回的快照里 ``restartRequired``
    会告诉前端「改了、还没重启」。
    """
    engine = payload.get("engine")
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
            webdav_base_url=webdav_base_url,
            webdav_username=webdav_username,
            webdav_password=webdav_password,
            webdav_base_path=webdav_base_path,
        )
    except Exception as exc:                       # noqa: BLE001
        raise ValueError(f"写入配置文件失败：{type(exc).__name__}: {exc}") from exc

    log.info(
        "存储配置已保存 | engine=%s wd(base_url=%s username=%s password=%s base_path=%s)",
        engine, webdav_base_url is not None, webdav_username is not None,
        webdav_password is not None, webdav_base_path is not None,
    )
    return _storage_snapshot()


def test_storage_connection(payload: dict) -> dict:
    """测试云存储连接（不写配置、不传文件）。

    按 ``engine``（省略时取当前配置的引擎）实例化对应 Provider 做连通性检查。
    目前只有 ``webdav`` 可测（PROPFIND 探测）；``local`` 无对端可连，直接回
    「无需测试」而不是伪装成一次成功。

    前端把表单里填的 ``webdavBaseUrl`` / ``webdavUsername`` / ``webdavPassword``
    带过来，省略的字段回退到**磁盘配置**的值 —— 这样「已保存配置的回显测试」
    与「未保存的草稿测试」走同一条路径。

    ⚠️ 回退必须读磁盘（``Settings.load``）而非 ``settings`` 内存快照：
    保存配置只写了 config.yaml，``settings`` 是启动时载入的内存快照、不会跟着更新。
    如果回退到 ``settings``，刚保存了新密码就点测试连接，拿到的还是旧密码（空串），
    必然认证失败。
    """
    live = Settings.load(settings.config_path)
    engine = (payload.get("engine") or live.storage_engine).strip().lower()

    if engine == "local":
        return {
            "ok": True,
            "message": "本地存储无需连接测试（文件直接落在后端数据目录）",
            "error": None,
        }

    if engine != "webdav":
        return {
            "ok": False,
            "error": f"暂不支持测试该存储引擎：{engine}"
                     f"（当前仅 {'、'.join(available_engines())} 可测）",
            "message": None,
        }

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