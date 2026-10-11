"""电子衣柜 · 照片归一化服务：读附件 → 抠图+统一尺寸 → 重存 → 更新元数据。

为什么是**独立端点**而不是塞进通用附件上传：``POST /api/attachments/upload``
是核心层（``services/attachments.py``），``core-no-modules`` 契约禁止它认识
``app.modules`` —— 「衣柜照片要抠图」这种模块语义进不去核心。所以上传仍走
通用接口，本模块提供 ``POST /api/wardrobe/attachments/{id}/normalize`` 在
上传成功后紧接着调用一次：读回、处理、把附件的 ``file_key`` 换成处理后
的新文件。

🚨 **原图不删**：附件只改指向（``file_key`` → 处理后的新文件），旧物理文件
留在存储里（与软删除同一哲学 —— 不做物理清理）。重复上传同一张原图时，
去重命中的记录各自 normalize，互不影响。

🚨 只处理 ``ref_type="wardrobe"`` 的附件：别的模块（流水 / 待办）的照片
不该被衣柜的规格化规则碰到。
"""
from __future__ import annotations

import hashlib
import logging

from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S
from ....services.storage_providers import get_storage_provider, safe_folder
from . import images, settings as settings_service

log = logging.getLogger("ledger.wardrobe.photos")


def normalize_attachment(repos: Repositories, attachment_id: str) -> dict:
    """把一张衣柜照片规格化成「正方形白底 + 统一边长」，返回更新后的附件元数据。"""
    row = repos.attachments.get_or_404(attachment_id, "附件")
    if row.ref_type != "wardrobe":
        raise RepositoryError("只能处理电子衣柜的照片")

    provider = get_storage_provider(row.provider)   # 按附件当初的引擎回溯（红线 3）
    raw = b"".join(provider.stream(row.file_key))

    conf = settings_service.get_settings(repos)
    out = images.normalize_image(
        raw, size=conf["photoSize"], matting=conf["photoMatting"]
    )

    # 处理后的文件按原始名落「电子衣柜」目录（file_name 只做展示，保持可读）
    stem = (row.file_name or "photo").rsplit(".", 1)[0] or "photo"
    file_key = provider.store(
        out, f"{stem}_{conf['photoSize']}.jpg", "image/jpeg",
        folder=safe_folder("wardrobe"),
    )
    repos.attachments.update(row, {
        "file_key": file_key,
        "size_bytes": len(out),
        "sha256": hashlib.sha256(out).hexdigest(),
        "mime_type": "image/jpeg",
    })
    log.info(
        "衣柜照片已规格化 | id=%s size=%s matting=%s bytes=%s",
        attachment_id, conf["photoSize"], conf["photoMatting"], len(out),
    )
    return S.attachment_out(row)
