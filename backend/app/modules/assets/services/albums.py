"""资产**附件分组**的服务层：自定义「合同 / 发票 / 保单 / 产权证」这类类型。

⚠️ 三条边界（与本模块其余部分同源）：

① **不读写任何账本表** —— 分组、附件都挂在自己的链路上，与 ``accounts`` /
   ``transactions`` / ``journal_*`` 无关。凭证是凭证，账是账。
② **不自己实现附件上传** —— 分组只往 ``attachments.album_id`` 写一个字符串，
   文件流仍然走核心附件机制（``services/attachments.py``）。
③ **附件文件流绝不经过本模块** —— 连 ``Attachment`` 的 import 都不在这里，
   只用 ``repos.attachments.detach_album()`` 做「删分组时让附件回落」这一步。

与 ``services/categories.py`` 的关键差别：

* 分类是**全局目录**，同名冲突是「同一用户下」；分组是**每件资产各建一套**，
  同名只在**同一资产内**冲突 —— 「自住房」有「合同」，「车」也有「合同」，
  两套互不干扰。
* 删分类会**拒绝**（仍被资产引用，摘掉就成孤儿）；删分组是**回落**（附件变成
  「未分类」），因为用户删的只是「这个分组」，不是「这些凭证文件」。
"""
from __future__ import annotations

from typing import Any

from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S

#: 新建分组的默认图标
DEFAULT_ALBUM_ICON = "📁"
#: 单件资产最多几个分组 —— 防「一个资产建 200 个分组」把弹窗撑爆
MAX_ALBUMS_PER_ASSET = 30


def _get_asset(repos: Repositories, asset_id: str):
    """取资产（已软删的取不到 ⇒ 404）。分组必须挂在一件真实存在的资产上。"""
    if not asset_id:
        raise RepositoryError("缺少资产 id")
    return repos.asset_items.get_or_404(asset_id, "资产")


def resolve_album(repos: Repositories, album_id: str | None, asset_id: str) -> str | None:
    """校验分组属于当前作用域**且属于这件资产**，返回规范化的 id（空 ⇒ None）。

    这条校验是「越权挂载」的唯一防线：核心附件层不认识 ``asset_albums``，
    ``upload_and_bind`` 会把传进来的 ``album_id`` 原样存下（见那里的注释）。
    所以**凡是写附件分组的地方都必须过这里**，不能因为「只是标签」就放过。
    """
    if not album_id:
        return None
    found = repos.asset_albums.by_ids([album_id])
    if not found:
        raise RepositoryError("附件分组不存在")
    album = found[0]
    if album.asset_id != asset_id:
        raise RepositoryError("附件分组不属于该资产")
    return album.id


def list_albums(repos: Repositories, asset_id: str) -> list[dict]:
    """某件资产的全部分组（按 ``sort`` 排），各带 ``attachmentCount``。

    ⚠️ **空分组也返回**（``attachmentCount=0``）：用户可以先建一个「发票」类型
    占着位，之后慢慢往里传。按「只用有附件的分组」过滤会让「我建好了类型却不见了」，
    那比多列一行空分组糟糕得多。
    """
    _get_asset(repos, asset_id)
    albums = repos.asset_albums.list_by_asset(asset_id)
    counts = repos.attachments.album_counts([a.id for a in albums])
    return [S.asset_album_out(a, att_count=counts.get(a.id, 0)) for a in albums]


def _validate_name(
    repos: Repositories, name: str, asset_id: str, exclude_id: str | None = None
) -> str:
    clean = (name or "").strip()
    if not clean:
        raise RepositoryError("分组名不能为空")
    if repos.asset_albums.name_exists(clean, asset_id, exclude_id=exclude_id):
        raise RepositoryError(f"该资产下已有「{clean}」分组")
    return clean


def create_album(repos: Repositories, asset_id: str, data: dict) -> dict:
    """新建一个分组。同一资产下同名直接 400 —— 「合同 / 合同（2）」不如直接改前者。"""
    _get_asset(repos, asset_id)
    if len(repos.asset_albums.list_by_asset(asset_id)) >= MAX_ALBUMS_PER_ASSET:
        raise RepositoryError(f"一件资产最多建 {MAX_ALBUMS_PER_ASSET} 个附件分组")
    name = _validate_name(repos, data.get("name") or "", asset_id)
    album = repos.asset_albums.create({
        "asset_id": asset_id,
        "name": name,
        "icon": (data.get("icon") or "").strip() or DEFAULT_ALBUM_ICON,
        "sort": int(data.get("sort") or 0),
    })
    return S.asset_album_out(album, att_count=0)


def update_album(repos: Repositories, album_id: str, data: dict) -> dict:
    """改名 / 改图标 / 改排序。改名同样要过同资产内的重名校验。"""
    album = repos.asset_albums.get_or_404(album_id, "附件分组")
    payload: dict[str, Any] = {}
    if "name" in data:
        payload["name"] = _validate_name(
            repos, data.get("name") or "", album.asset_id, exclude_id=album_id
        )
    if "icon" in data:
        payload["icon"] = (data.get("icon") or "").strip() or DEFAULT_ALBUM_ICON
    if data.get("sort") is not None:
        payload["sort"] = int(data["sort"])
    if payload:
        repos.asset_albums.update(album, payload)
    count = repos.attachments.album_counts([album_id]).get(album_id, 0)
    return S.asset_album_out(album, att_count=count)


def delete_album(repos: Repositories, album_id: str) -> dict:
    """删除分组，**其下附件回落为「未分类」而不是跟着删**。

    这是与删分类最重要的取舍差别：删分类必须拒绝（摘掉分类会让资产变孤儿），
    而删分组是安全的降级 —— 文件都还在，只是回到「未分类」那堆里。
    用户删一个分组，动机通常是「这个分类建错了」，绝不是「这些凭证我不要了」。

    前端删除确认文案必须写明这一点，否则用户以为连文件一起没了。
    """
    repos.asset_albums.get_or_404(album_id, "附件分组")
    moved = repos.attachments.detach_album(album_id)
    repos.asset_albums.delete(album_id)
    return {"id": album_id, "deleted": True, "detachedAttachments": moved}


def move_attachment(repos: Repositories, asset_id: str, attachment_id: str, album_id: str | None) -> dict:
    """把某个附件移到别的分组（``album_id`` 传空 / null = 移到「未分类」）。

    🚨 **这个端点刻意开在资产模块而不是核心附件层**：核心层不认识 ``asset_albums``，
    所以它没法校验「这个分组属于这件资产」。在这里校验才有意义：

    * 附件必须**确实挂在这件资产上**（``get_in_ref`` 的三重约束，同时挡住越权与错挂）
    * 目标分组必须属于**这件资产**（``resolve_album``）

    少了任一条，用户就能把别人的附件挂到自己的分组下、或把附件甩到别人的分组里。
    """
    _get_asset(repos, asset_id)
    row = repos.attachments.get_in_ref("asset", asset_id, attachment_id)
    if row is None:
        raise RepositoryError("附件不存在或不属于该资产")
    target = resolve_album(repos, album_id, asset_id)
    repos.attachments.update(row, {"album_id": target})
    return {"id": attachment_id, "albumId": target}


def create_albums_bulk(repos: Repositories, asset_id: str, rows: list[dict]) -> list[dict]:
    """随资产一起建一组分组（``AssetItemIn.albums``），返回带 ``tmpKey`` 的列表。

    为什么要有这个批量入口：「新建一件带分组的资产」必须是**一次请求** ——
    前端不能先建空资产拿到 id 再回来补分组（那会让用户看见一件没名字的资产，
    或者干脆先建了再删）。所以创建资产的请求里直接带上分组。

    ``tmpKey`` 原样回传：前端用它去 ``/api/attachments/rebind`` 的 ``albumMap``
    把上传时挂的临时键换成真实分组 id（详见 ``services/attachments.py`` 里
    ``rebind_attachments`` 的注释）。

    同名在**同一批里**也要拒（下面用 seen 兜住）—— 否则「合同 / 合同」会留下
    一个用户根本没法在弹窗里删干净的重影。
    """
    if not rows:
        return []
    if len(rows) > MAX_ALBUMS_PER_ASSET:
        raise RepositoryError(f"一件资产最多建 {MAX_ALBUMS_PER_ASSET} 个附件分组")
    out: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        name = (row.get("name") or "").strip()
        if not name:
            raise RepositoryError("分组名不能为空")
        if name in seen:
            raise RepositoryError(f"分组名「{name}」重复")
        seen.add(name)
        album = repos.asset_albums.create({
            "asset_id": asset_id,
            "name": name,
            "icon": (row.get("icon") or "").strip() or DEFAULT_ALBUM_ICON,
            "sort": int(row.get("sort") or 0),
        })
        item = S.asset_album_out(album, att_count=0)
        tmp = (row.get("tmp_key") or row.get("tmpKey") or "").strip()
        if tmp:
            item["tmpKey"] = tmp
        out.append(item)
    return out