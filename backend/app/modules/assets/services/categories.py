"""资产分类的服务层：默认分类幂等播种 + 分类 CRUD。

⚠️ 这里管的是 ``asset_categories``（本模块自己的分类目录），
**不是**核心科目的「分类」，也与衣柜标签无任何关系。三类数据各自独立。

与衣柜标签的一处关键差别：**删分类不做「先解关联再删」**。
一件资产必须属于且仅属于一个分类（``AssetItem.category_id`` 是必填外键），
解关联会让它变成无分类的孤儿，所以仍被引用时直接拒绝（400）——
同 ``instrument_kinds`` 的取舍（`services/ledger.delete_instrument_kind`）。
"""
from __future__ import annotations

from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S
from ..domain import catalog as C

#: 新建分类的默认色（沿用核心 ``Tag`` 的中性灰）
DEFAULT_CATEGORY_COLOR = "#737b95"
#: 新建分类的默认图标
DEFAULT_CATEGORY_ICON = "📦"


def ensure_default_categories(repos: Repositories) -> None:
    """给当前用户补齐默认资产分类（房产 / 汽车 / 数码 / 家电 / 收藏品 / 其他）。**幂等。**

    两条刻意的选择（与衣柜 ``ensure_default_tags`` 同源）：

    ① 放在**读取路径**上（每次列分类时调一次），而不是注册时播种 ——
       注册播种只覆盖「从今往后注册的用户」，老用户与导入进来的库里没有这一行，
       而他们同样该看到一组可用分类。
    ② 判据是「**这张表还是空的**」而不是「缺哪个补哪个」——
       用户可以删掉某个默认分类（比如「我家没有收藏品」），
       按名字逐个补会把用户**主动删掉**的分类一次次重建回来。
    """
    if repos.asset_categories.count() > 0:
        return
    for item in C.DEFAULT_CATEGORIES:
        repos.asset_categories.create(dict(item))


def list_categories(repos: Repositories) -> list[dict]:
    """资产分类列表（带 ``usageCount``：该分类下有几件资产）。"""
    ensure_default_categories(repos)
    usage = repos.asset_items.category_counts()
    return [
        S.asset_category_out(cat, usage=usage.get(cat.id, 0))
        for cat in repos.asset_categories.list()
    ]


def create_category(repos: Repositories, data: dict) -> dict:
    """新建分类。同名直接 400 —— 分类靠名字辨认，两份「汽车」只会让人选错。"""
    name = (data.get("name") or "").strip()
    if not name:
        raise RepositoryError("分类名不能为空")
    if repos.asset_categories.name_exists(name):
        raise RepositoryError(f"资产分类「{name}」已存在")
    cat = repos.asset_categories.create({
        "name": name,
        "icon": (data.get("icon") or "").strip() or DEFAULT_CATEGORY_ICON,
        "color": data.get("color") or DEFAULT_CATEGORY_COLOR,
        "sort": int(data.get("sort") or 0),
    })
    return S.asset_category_out(cat, usage=0)


def update_category(repos: Repositories, category_id: str, data: dict) -> dict:
    """改名 / 改图标 / 改色 / 改排序。改名同样要做重名校验。"""
    cat = repos.asset_categories.get_or_404(category_id, "资产分类")
    payload: dict = {}
    if "name" in data:
        name = (data.get("name") or "").strip()
        if not name:
            raise RepositoryError("分类名不能为空")
        if repos.asset_categories.name_exists(name, exclude_id=category_id):
            raise RepositoryError(f"资产分类「{name}」已存在")
        payload["name"] = name
    if "icon" in data:
        payload["icon"] = (data.get("icon") or "").strip() or DEFAULT_CATEGORY_ICON
    if data.get("color"):
        payload["color"] = data["color"]
    if data.get("sort") is not None:
        payload["sort"] = int(data["sort"])
    if payload:
        repos.asset_categories.update(cat, payload)
    usage = repos.asset_items.category_counts().get(category_id, 0)
    return S.asset_category_out(cat, usage=usage)


def delete_category(repos: Repositories, category_id: str) -> dict:
    """删除分类：**仍有资产在用则拒绝（400）**。

    为什么不像衣柜标签那样「先解关联再删」：衣柜标签是**多值**的，摘掉一个标签
    那件衣物依然完整；而 ``category_id`` 是**单值必填**外键 —— 解关联就等于把
    那件资产变成没有分类的孤儿，用户看到的是「我的车突然没有分类了」。
    所以这里直接拒绝，并把「有几件在用」写进报错，让用户自己决定先挪走哪几件。
    """
    repos.asset_categories.get_or_404(category_id, "资产分类")
    used = repos.asset_items.category_counts().get(category_id, 0)
    if used:
        raise RepositoryError(f"该分类下还有 {used} 件资产，请先改到其他分类再删除")
    repos.asset_categories.delete(category_id)
    return {"id": category_id, "deleted": True}
