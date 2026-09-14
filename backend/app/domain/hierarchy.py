"""科目树（邻接表）的纯函数工具。

为什么独立成模块
----------------
``Account.parent_id`` 只是表上的一个指针，任何"这棵树长什么样"的知识都不该
散落到各个服务里重复推导 —— 那样做的结果是：净资产在一处按叶子聚合、统计在
另一处把所有节点加起来，两边都不报错，只是数字对不上。

这里只放**零 IO** 的树算法（连 db 模块都不许 import），服务层拿到账户列表后
调用即可，不需要递归 CTE，也就不需要为 SQLite / PostgreSQL 写两份 SQL。

两条铁律（本项目「分类 = 账户」模型的地基）
------------------------------------------
1. **父子同类别**：一棵树内所有节点的 ``nature`` 必须一致（餐饮不能长在资产树上）。
   推理很简单 —— 净资产的判据就是 ``nature``，若子树里混了别的类，
   "这个父科目到底是资产还是支出"就没有答案了。
2. **只有叶子能装钱**：流水一律挂在叶子上，父科目只是虚拟聚合文件夹，
   余额 = 子树之和（:func:`rollup_balances`）。因此**任何汇总都必须按叶子口径**
   （:func:`leaf_ids`），否则一条四层链会把同一笔钱数四遍。
"""
from __future__ import annotations

from typing import Callable, Iterable, Mapping, Sequence

#: ---------------- 基础索引 ----------------

def index_by_id(accounts: Iterable) -> dict[str, object]:
    """``{id: account}``。"""
    return {a.id: a for a in accounts}


def children_map(accounts: Iterable) -> dict[str | None, list]:
    """``{parent_id: [子节点...]}``，同层按 ``(sort, name)`` 升序。

    返回值里 ``None`` 键装的即全部根节点。缺失父指针（父已被删）的孤儿节点
    也归并到 ``None``，避免它们悄悄从树上消失。
    """
    index = index_by_id(accounts)
    out: dict[str | None, list] = {}
    for acc in accounts:
        parent = getattr(acc, "parent_id", None)
        if parent is not None and parent not in index:
            parent = None                     # 父不存在 -> 视作根，别让它从树里漏掉
        out.setdefault(parent, []).append(acc)
    for bucket in out.values():
        bucket.sort(key=lambda a: (int(getattr(a, "sort", 0) or 0), a.name))
    return out


def parent_map(accounts: Iterable) -> dict[str, str | None]:
    """``{id: parent_id}``（父不存在的记为 ``None``）。"""
    index = index_by_id(accounts)
    return {
        a.id: (a.parent_id if a.parent_id in index else None)
        for a in accounts
    }


# ---------------- 结构查询 ----------------

def depth_map(accounts: Sequence) -> dict[str, int]:
    """``{id: 层级}``，根为 0。

    环会被自动截断（走到重复节点就停），因此**不用来代替** :func:`detect_cycle` ——
    它的职责是"算出个数"，环的拦截请看 :func:`cycle_error`。
    """
    parents = parent_map(accounts)
    depths: dict[str, int] = {}
    for acc in accounts:
        if acc.id in depths:
            continue
        chain: list[str] = []
        cursor: str | None = acc.id
        while cursor is not None and cursor not in depths:
            if cursor in chain:                    # 成环：停在这里，深度按已走的长度算
                break
            chain.append(cursor)
            cursor = parents.get(cursor)
        base = depths.get(cursor, 0) if cursor is not None else 0
        for offset, node in enumerate(reversed(chain)):
            depths[node] = base + offset + 1
    return depths


def ancestors_of(account_id: str, parents: Mapping[str, str | None],
                 *, include_self: bool = False) -> list[str]:
    """自底向上的祖先链（不含自身，除非 ``include_self``）。已做环截断。"""
    chain: list[str] = [account_id] if include_self else []
    seen = {account_id}
    cursor = parents.get(account_id)
    while cursor is not None and cursor not in seen:
        chain.append(cursor)
        seen.add(cursor)
        cursor = parents.get(cursor)
    return chain


def descendants_of(root_id: str, children: Mapping[str | None, Sequence]) -> list[str]:
    """宽度优先展开全部后代（不含自身）。成环时靠 ``seen`` 兜住不死循环。"""
    out: list[str] = []
    seen = {root_id}
    queue = [root_id]
    while queue:
        current = queue.pop(0)
        for child in children.get(current, ()):
            if child.id in seen:
                continue
            seen.add(child.id)
            out.append(child.id)
            queue.append(child.id)
    return out


def is_leaf(account_id: str, children: Mapping[str | None, Sequence]) -> bool:
    """是否叶子节点（无任何子节点）。"""
    return not children.get(account_id)


def leaf_ids(accounts: Sequence) -> set[str]:
    """全部叶子节点的 id —— **所有汇总口径的取数集合**。"""
    children = children_map(accounts)
    return {a.id for a in accounts if is_leaf(a.id, children)}


def roots_of(accounts: Sequence) -> list:
    """根节点列表，按 ``(sort, name)`` 升序。"""
    return children_map(accounts).get(None, [])


# ---------------- 余额上卷 ----------------

def rollup_balances(accounts: Sequence, balances_minor: Mapping[str, int]) -> dict[str, int]:
    """把每个科目的余额换成「自身 + 全部后代」的合计。

    输入里非叶子节点自身通常就是 0（禁止直接记账），所以这步等价于"父 = 子树之和"。
    按层级从深到浅累加，浅一层处理时子节点的总额已经算完，一趟搞定。

    :return: 与原 ``balances_minor`` 同形状的 dict，键为全部科目 id
    """
    own = {a.id: int(balances_minor.get(a.id, 0)) for a in accounts}
    parents = parent_map(accounts)
    order = sorted(accounts, key=lambda a: depth_map(accounts).get(a.id, 0), reverse=True)
    for acc in order:
        parent = parents.get(acc.id)
        if parent is not None and parent != acc.id:
            own[parent] = own.get(parent, 0) + own[acc.id]
    return own


def subtree_ids(root_id: str, children: Mapping[str | None, Sequence]) -> list[str]:
    """``root_id`` 自身 + 全部后代的 id 列表。"""
    return [root_id, *descendants_of(root_id, children)]


# ---------------- 合法性校验 ----------------

def cycle_error(account_id: str, new_parent_id: str | None,
                children: Mapping[str | None, Sequence]) -> str | None:
    """把 ``account_id`` 挂到 ``new_parent_id`` 下是否会成环。

    返回人类可读的错误原因，合法则返回 ``None``。
    ``new_parent_id`` 是自己、或是自己的后代 —— 两种情况都会让这棵树再也走不到根。
    """
    if not new_parent_id:
        return None
    if new_parent_id == account_id:
        return "科目不能把自己设为父级"
    if new_parent_id in descendants_of(account_id, children):
        return "不能把科目挂到自己的子科目下（会形成环）"
    return None


def subtree_natures(subtree_root_id: str, accounts: Mapping[str, object],
                    children: Mapping[str | None, Sequence]) -> set[str]:
    """一棵子树里出现过的全部 ``nature``。用于挂载前判断会不会串类。"""
    index = accounts if isinstance(accounts, Mapping) else index_by_id(accounts.values())
    return {
        index[nid].nature
        for nid in subtree_ids(subtree_root_id, children)
        if nid in index
    }


def same_class_error(child_nature: str | None, parent_nature: str | None) -> str | None:
    """父子不同类时给出原因，同类返回 ``None``。"""
    if child_nature and parent_nature and child_nature != parent_nature:
        return f"父子类别必须一致：父为 {parent_nature}，子为 {child_nature}"
    return None


def can_delete(account_id: str, children: Mapping[str | None, Sequence]) -> tuple[bool, int]:
    """能否删除：有子节点就不许删（避免整棵子树被静默带走）。

    :return: ``(可否删除, 子节点数量)``
    """
    count = len(children.get(account_id, ()))
    return (count == 0), count


# ---------------- 排序与遍历 ----------------

def _walk(node_id: str | None, children: Mapping[str | None, Sequence],
          depth: int, out: list) -> None:
    for child in children.get(node_id, ()):
        out.append((child, depth))
        _walk(child.id, children, depth + 1, out)


def category_presets(accounts: Sequence) -> dict[str, list[dict]]:
    """把科目树反合成前端记账表单要的分类下拉数据。

    形状沿用历史契约（``{"v", "lbl", "ic"}``），前端因此**不需要任何改动**；
    新增的 ``depth`` / ``parent`` / ``disabled`` 三个键是可选的渐进增强 ——
    老前端忽略它们也能跑，只是分类全挤在一层。

    * ``depth`` —— 缩进层级（0 = 顶层），让「餐饮 → 工作餐」看得出父子关系；
    * ``disabled`` —— **父科目不可选**。它们只是聚合文件夹，挂流水上去会破坏
      「父 = 子树之和」这条上卷恒等式（净资产与统计因此会错，还不报错）；
    * 根科目本身（``root_income`` / ``root_expense``）**不出现在下拉里** ——
      它们只是容器，选了也没有信息量。
    """
    children = children_map(accounts)
    presets: dict[str, list[dict]] = {"income": [], "expense": []}
    for nature in ("income", "expense"):
        for root in [a for a in accounts if not a.parent_id and a.nature == nature]:
            rows: list[tuple[object, int]] = []
            _walk(root.id, children, 0, rows)
            for node, depth in rows:
                presets[nature].append({
                    "v": node.id,
                    "lbl": node.name,
                    "ic": node.icon or "•••",
                    "depth": depth,
                    "parent": node.parent_id,
                    "disabled": not is_leaf(node.id, children),
                })
    return presets

def flatten(accounts: Sequence, *,
            sort_key: Callable | None = None) -> list[tuple[object, int]]:
    """深度优先摊平成 ``[(account, depth), ...]``，供下拉框 / 树界面直接渲染。

    同层默认按 ``(sort, name)`` 升序，可用 ``sort_key`` 覆盖。
    """
    children = children_map(accounts)
    key = sort_key or (lambda a: (int(getattr(a, "sort", 0) or 0), a.name))
    out: list[tuple[object, int]] = []

    def walk(parent: str | None, depth: int) -> None:
        bucket = sorted(children.get(parent, []), key=key)
        for node in bucket:
            out.append((node, depth))
            walk(node.id, depth + 1)

    walk(None, 0)
    return out
