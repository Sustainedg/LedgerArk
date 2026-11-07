# AI生成
"""「系统架构」文档源：固定清单 + 同源读取 + 逐份状态。

唯一真相源是仓库根的 ``docs/架构/`` —— 每次请求现读，不做任何正文缓存。
本模块只负责「能读 / 读不到 / 太大 / 不是普通文件」，不解析、不渲染、不发 HTTP。

清单是**唯一真相源**：前端标签、测试断言、部署 COPY 名单都从这里派生；
请求只接受清单内的 ``doc_id``，绝不把客户端传入的字符串拼进路径。
"""
from __future__ import annotations

import datetime as dt
import stat
from dataclasses import dataclass
from pathlib import Path

from ..schemas.contracts import (
    ArchitectureDocKind,
    ArchitectureDocStatus,
    ArchitectureDocument,
)

#: 单份文档上限（2 MiB）。当前五份最大约 120 KB；超限按 ``too_large`` 降级，
#: 不读入内存后截断（截断会冒充全文，违反 AC-5）。
MAX_DOCUMENT_BYTES = 2 * 1024 * 1024

#: 面向用户的稳定短句，不含绝对路径 / 异常类名。
MESSAGE_MISSING = "该文档暂不可用"
MESSAGE_UNAVAILABLE = "该文档暂不可用"
MESSAGE_TOO_LARGE = "文档过大，暂不可展示"


@dataclass(frozen=True, slots=True)
class ArchitectureDocumentSpec:
    """清单条目。``filename`` 是相对 ``docs/架构/`` 的文件名，不带任何路径分隔。"""

    id: str
    filename: str
    title: str
    kind: ArchitectureDocKind


#: 固定清单：id / 文件名 / 标题 / 种类，**顺序即页面标签顺序**。
#: 加一份文档 = 只改这一处 + 测试 + 部署 COPY 名单，不在前端再加数组。
ARCHITECTURE_DOCUMENTS: tuple[ArchitectureDocumentSpec, ...] = (
    ArchitectureDocumentSpec("overview", "前后端架构图.html", "可视化架构图", "html"),
    ArchitectureDocumentSpec("frontend", "前端架构.md", "前端架构", "markdown"),
    ArchitectureDocumentSpec("backend", "后端架构.md", "后端架构", "markdown"),
    ArchitectureDocumentSpec("modules", "模块化架构.md", "模块化架构", "markdown"),
    ArchitectureDocumentSpec("checklist", "新增模块清单.md", "新增模块清单", "markdown"),
)

#: id → 条目，只建一次。请求里不允许出现第二份映射。
_BY_ID: dict[str, ArchitectureDocumentSpec] = {item.id: item for item in ARCHITECTURE_DOCUMENTS}


@dataclass(frozen=True, slots=True)
class DocumentRead:
    """一次读取的结果（不含文件路径）。``source`` 只在 available 时有值。"""

    spec: ArchitectureDocumentSpec
    status: ArchitectureDocStatus
    source: str | None = None
    updated_at: dt.datetime | None = None
    size: int | None = None
    message: str | None = None


def get_spec(doc_id: str) -> ArchitectureDocumentSpec | None:
    """按清单 id 查条目；未知 id 返回 ``None``（路由据此 404）。"""
    return _BY_ID.get(doc_id)


def _utc_iso(ts: float) -> dt.datetime:
    return dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc)


def _inspect(root: Path, spec: ArchitectureDocumentSpec) -> tuple[ArchitectureDocStatus, object | None, str | None]:
    """只看元数据判断状态，不读正文。

    返回 ``(status, stat_result | None, message)``。路径安全规则：
    - 文件名来自服务端清单，不含分隔符；
    - 拼接后 resolve，必须仍在根目录下；
    - 符号链接 / 目录 / 设备文件一律 ``unavailable``；
    - 超过上限 ``too_large``。
    """
    try:
        root_resolved = root.resolve()
        candidate = root / spec.filename
        # 先拒绝符号链接：即使它指向根目录内部，也避免「源文件被替换成链接」的歧义。
        lst = candidate.lstat()
        if stat.S_ISLNK(lst.st_mode):
            return "unavailable", None, MESSAGE_UNAVAILABLE
        resolved = candidate.resolve()
        if resolved != root_resolved and root_resolved not in resolved.parents:
            return "unavailable", None, MESSAGE_UNAVAILABLE
        st = candidate.stat()
    except FileNotFoundError:
        return "missing", None, MESSAGE_MISSING
    except (OSError, RuntimeError):
        return "unavailable", None, MESSAGE_UNAVAILABLE

    if not stat.S_ISREG(st.st_mode):
        return "unavailable", None, MESSAGE_UNAVAILABLE
    if st.st_size > MAX_DOCUMENT_BYTES:
        return "too_large", st, MESSAGE_TOO_LARGE
    return "available", st, None


def list_documents(root: Path) -> list[ArchitectureDocument]:
    """清单 + 逐份状态；**永远返回固定 5 项**，缺文件不删项。"""
    documents: list[ArchitectureDocument] = []
    for spec in ARCHITECTURE_DOCUMENTS:
        status, st, message = _inspect(root, spec)
        documents.append(
            ArchitectureDocument(
                id=spec.id,
                title=spec.title,
                kind=spec.kind,
                status=status,
                updated_at=_utc_iso(st.st_mtime) if st is not None else None,
                size=st.st_size if st is not None else None,
                message=message,
            )
        )
    return documents


def read_document(root: Path, spec: ArchitectureDocumentSpec) -> DocumentRead:
    """读取一份文档正文。失败只表达为状态，不抛异常到整页。"""
    status, st, message = _inspect(root, spec)
    if status != "available" or st is None:
        return DocumentRead(spec=spec, status=status, message=message)

    try:
        raw = (root / spec.filename).read_bytes()
    except (OSError, RuntimeError):
        return DocumentRead(spec=spec, status="unavailable", message=MESSAGE_UNAVAILABLE)

    # 从 stat 到 read 之间文件可能被换掉；以实际读到的字节再校验一次上限。
    if len(raw) > MAX_DOCUMENT_BYTES:
        return DocumentRead(spec=spec, status="too_large", message=MESSAGE_TOO_LARGE)
    try:
        source = raw.decode("utf-8")
    except UnicodeDecodeError:
        return DocumentRead(spec=spec, status="unavailable", message=MESSAGE_UNAVAILABLE)

    return DocumentRead(
        spec=spec,
        status="available",
        source=source,
        updated_at=_utc_iso(st.st_mtime),
        size=st.st_size,
        message=None,
    )
