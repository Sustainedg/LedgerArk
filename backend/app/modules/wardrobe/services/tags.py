"""衣柜标签的服务层：默认季节标签播种 + 标签 CRUD。

⚠️ 这里管的是 ``wardrobe_tags``（衣柜自己的季节 / 场合分类），
**不是**核心 ``tags`` 表（记账流水 / 交易对象用的标签）。两张表互不引用 ——
这就是用户那句「模块的数据不要和账户数据混在一起」在标签上的落点。
"""
from __future__ import annotations

from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S
from ..domain import catalog as C

#: 新建标签的默认色（沿用核心 ``Tag`` 的中性灰）
DEFAULT_TAG_COLOR = "#737b95"


def ensure_default_tags(repos: Repositories) -> None:
    """给当前用户补齐默认季节标签（秋装 / 冬装 / 夏装）。**幂等。**

    两条刻意的选择：

    ① 放在**读取路径**上（每次列标签时调一次），而不是注册时播种 ——
       注册播种只覆盖「从今往后注册的用户」，老用户与导入进来的库里没有这一行，
       而他们同样该看到季节标签。
    ② 判据是「**这张表还是空的**」而不是「缺哪个补哪个」——
       用户可以删掉某个默认标签（比如「我这儿不分季节」），
       按名字逐个补会把用户**主动删掉**的标签一次次重建回来。
       「空表才播种」尊重用户删掉的意图，同时保证新用户开箱可用。
    """
    if repos.wardrobe_tags.count() > 0:
        return
    for item in C.DEFAULT_TAGS:
        repos.wardrobe_tags.create(dict(item))


def list_tags(repos: Repositories) -> list[dict]:
    """衣柜标签列表（带 ``usageCount``：被多少件衣物引用）。"""
    ensure_default_tags(repos)
    usage = repos.wardrobe_items.tag_counts()
    return [
        S.wardrobe_tag_out(tag, usage=usage.get(tag.id, 0))
        for tag in repos.wardrobe_tags.list()
    ]


def create_tag(repos: Repositories, data: dict) -> dict:
    """新建衣柜标签。同名直接 400 —— 标签靠名字辨认，两份「秋装」只会让人选错。"""
    name = (data.get("name") or "").strip()
    if not name:
        raise RepositoryError("标签名不能为空")
    if repos.wardrobe_tags.name_exists(name):
        raise RepositoryError(f"衣柜标签「{name}」已存在")
    tag = repos.wardrobe_tags.create({
        "name": name,
        "color": data.get("color") or DEFAULT_TAG_COLOR,
        "sort": int(data.get("sort") or 0),
    })
    return S.wardrobe_tag_out(tag, usage=0)


def update_tag(repos: Repositories, tag_id: str, data: dict) -> dict:
    """改名 / 改色 / 改排序。改名同样要做重名校验。"""
    tag = repos.wardrobe_tags.get_or_404(tag_id, "衣柜标签")
    payload: dict = {}
    if "name" in data:
        name = (data.get("name") or "").strip()
        if not name:
            raise RepositoryError("标签名不能为空")
        if repos.wardrobe_tags.name_exists(name, exclude_id=tag_id):
            raise RepositoryError(f"衣柜标签「{name}」已存在")
        payload["name"] = name
    if data.get("color"):
        payload["color"] = data["color"]
    if data.get("sort") is not None:
        payload["sort"] = int(data["sort"])
    if payload:
        repos.wardrobe_tags.update(tag, payload)
    usage = repos.wardrobe_items.tag_counts().get(tag.id, 0)
    return S.wardrobe_tag_out(tag, usage=usage)


def delete_tag(repos: Repositories, tag_id: str) -> dict:
    """删除衣柜标签：先把它从所有衣物上摘掉，再删标签行。

    为什么不学核心 ``Tag`` 那样「有引用就拒绝删除」：季节标签是**分类维度**，
    用户把「秋装」整个删掉时，意图是「这批衣物不再按季节归类」，
    而不是「先逐件去把这个标签去掉」。所以这里直接**解除关联后删除**，
    并把摘掉的条数回给前端（``detached``），让这次批量影响看得见。

    为什么要显式摘关联：关联表在 SQLite 下**没有外键级联**（默认不开
    ``PRAGMA foreign_keys``），不显式清理就会留下指向已删标签的悬空行 ——
    表现为「某件衣物的标签 id 在标签列表里找不到」。与事务回收站
    ``TransactionRepository.purge`` 是同一条纪律。
    """
    tag = repos.wardrobe_tags.get_or_404(tag_id, "衣柜标签")
    detached = repos.wardrobe_items.detach_tag(tag_id)
    repos.wardrobe_tags.delete(tag)
    return {"id": tag_id, "deleted": True, "detached": detached}
