"""流水关联规则：条件行命中 → 自动关联到某件资产。

为什么需要它
------------
「哪几笔流水是这件资产来的」只有用户知道（见 ``links.py`` 的注释），所以第一条路
一定是手动勾选。但同一件资产的流水往往**同质**：车险那几笔都带「保险」标签、
都是「交通」分类、备注里都写着「车」；手动勾了三次之后，第四次用户就不想再勾了 ——
资产页的流水列表于是永远缺着最近那几笔。规则把「我已经勾过的那一类」写成条件，
之后自动续上。

条件长什么样（2026-10-09 起）
----------------------------
一条规则 = **多行条件** + 一个**组合逻辑**：

    主体（标签 / 标题 / 分类 / 交易对象） · 操作符（包含 / 等于 / 不等于 / 不包含） · 值
    行与行之间：all 同时满足（AND） / any 满足一条（OR）

比原来「标签 + 分类 + 关键词三个固定列、硬编码 AND」表达力大得多：能写「不等于」
这类排除条件、能把「A 或 B」写成一个 OR 组。

⚠️ 旧格式（三个固定列）**保留只读兼容**：``conditions`` 为空的规则走
``build_filters`` 的老路径（``keyword`` 的五字段模糊口径原样保留），
**不迁移数据** —— 用户的旧规则在他主动保存之前，行为一个字都不变。

四条纪律
--------
1. **只增不减**：应用规则只会**添加**关联，从不删除任何一行。用户手动解除过的
   （``asset_tx_links.excluded`` 墓碑行）会被跳过，绝不复活 —— 否则「解除」按钮
   就是摆设。想恢复某一笔，用户自己再去勾一次（``create_links`` 会把墓碑复活）。
2. **不碰账本**：匹配走 ``repos.transactions``（只读），本模块只写自己的两张表。
   登记资产仍然不生成任何流水。
3. **至少要有一个条件**（``_validate`` 里 400）：一条什么条件都没有的规则会把
   **全部流水**关联进来 —— 那不是「规则」，是事故。（``rule_condition_filters``
   还有一道兜底：条件解析出来为空时返回 ``false()``，永远不会退化成「全表」。）
4. **值只有一个**（一行一个值，见 ``parse_conditions``）：行内塞多值会让
   「同时满足 / 满足一条」失去意义 —— 用户没法说清那一行里的「A 或 B」到底要不要
   跟别的条件一起 AND。要「同时含 A 和 B」就写两行。
"""
from __future__ import annotations

import json
from typing import Any

from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S

#: 一个条件值的长度上限（与契约层 ``AssetLinkRuleCondition.value`` 保持一致）
MAX_VALUE = 60
#: 一条规则最多几行条件 —— 够表达精确意图了，再多只会让规则一条都命中不了
MAX_CONDITIONS = 10
#: 旧格式的关键词上限（老列还在，读出参时要用）
MAX_KEYWORD = 60
#: 旧格式的标签上限
MAX_TAGS = 10
#: **单次应用**最多新增多少条关联。防的是「一条极宽的规则 × 上万笔流水」把
#: 一次请求拖成几十秒；到顶就停下并如实告诉前端 ``truncated``，而不是假装跑完了。
MAX_ADD_PER_RUN = 500

#: 条件行里三个可选值域。契约层已经用 ``Literal`` 挡过一道，这里是服务层自己的兜底
#: （库里可能有手写 / 旧版本落下的脏行）。
FIELDS = ("tag", "title", "category", "party")
OPS = ("contains", "eq", "ne", "not_contains")
LOGICS = ("all", "any")


def _asset(repos: Repositories, asset_id: str):
    """取资产并校验作用域（越权即 404）。"""
    if not asset_id:
        raise RepositoryError("缺少资产 id")
    return repos.asset_items.get_or_404(asset_id, "资产")


def parse_conditions(raw: Any) -> list[dict]:
    """把入参 / 库里那一列**规范化成条件行**：数组 / JSON 文本都收，剔脏行、限量。

    ⚠️ 脏行是**丢掉**而不是报错：单行不合法（主体不认识 / 值为空）时，宁可少一个
    条件也不要留一个永远命中不了的行 —— 那种行在界面上看不出来，只会让用户觉得
    「规则明明写着却匹配不上」。整条规则一个条件都不剩时由 ``_validate`` 拦成 400，
    所以「静默丢掉」不会变成「静默命中全表」。
    """
    if isinstance(raw, str):
        try:
            data = json.loads(raw or "[]")
        except ValueError:
            data = []
    else:
        data = raw or []
    if not isinstance(data, (list, tuple)):
        return []
    out: list[dict] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        field = str(item.get("field") or "").strip()
        op = str(item.get("op") or "").strip() or "contains"
        value = str(item.get("value") or "").strip()[:MAX_VALUE]
        if field not in FIELDS or op not in OPS or not value:
            continue
        out.append({"field": field, "op": op, "value": value})
        if len(out) >= MAX_CONDITIONS:
            break
    return out


def _parse_tags(raw: Any) -> list[str]:
    """【旧格式】标签 id 规范化：数组 / JSON 文本都收，去重、限量、剔空。"""
    if isinstance(raw, str):
        try:
            data = json.loads(raw or "[]")
        except ValueError:
            data = [x for x in raw.split(",")]
    else:
        data = raw or []
    if not isinstance(data, (list, tuple)):
        return []
    out = []
    for x in data:
        v = str(x or "").strip()
        if v and v not in out:
            out.append(v)
        if len(out) >= MAX_TAGS:
            break
    return out


def _norm_logic(raw: Any) -> str:
    v = str(raw or "all").strip()
    return v if v in LOGICS else "all"


def _validate(conditions: list[dict]) -> None:
    """**至少一个条件** —— 见模块头注释第 3 条。"""
    if not conditions:
        raise RepositoryError("规则至少要有一个条件")


def _condition_columns(conditions: list[dict], logic: str) -> dict:
    """条件行 → 库里的两个列。

    ⚠️ 写新格式时**顺手清空三个旧列**：不清的话这条规则就有两个「真相」，
    而 ``match_tx_ids`` 以 ``conditions`` 优先 —— 旧列里的残留永远不生效，
    下次有人读库只会以为是数据不一致。
    """
    return {
        "conditions": json.dumps(conditions, ensure_ascii=False),
        "logic": logic,
        "tag_ids": "[]",
        "category": "",
        "keyword": "",
    }


def list_rules(repos: Repositories, asset_id: str) -> list[dict]:
    """列某件资产的规则（启用的与停用的都返回 —— 界面要能看见并改回来）。"""
    _asset(repos, asset_id)
    return [S.asset_link_rule_out(r) for r in repos.asset_link_rules.list_by_asset(asset_id)]


def create_rule(repos: Repositories, asset_id: str, data: dict) -> dict:
    _asset(repos, asset_id)
    conditions = parse_conditions(data.get("conditions"))
    logic = _norm_logic(data.get("logic"))
    _validate(conditions)
    row = repos.asset_link_rules.create({
        "asset_id": asset_id,
        **_condition_columns(conditions, logic),
        "enabled": bool(data.get("enabled", True)),
        "sort": int(data.get("sort") or 0),
    })
    return S.asset_link_rule_out(row)


def _get_rule(repos: Repositories, asset_id: str, rule_id: str):
    """取规则，并校验它**确实挂在这件资产下**。

    ⚠️ 光靠 ``get_or_404`` 不够：它只保证「这条规则属于当前用户 / 账本」，
    传别的资产的规则 id 也能改到别的资产头上。路径里带了 ``item_id``，
    就该用它兜住。
    """
    row = repos.asset_link_rules.get_or_404(rule_id, "关联规则")
    if row.asset_id != asset_id:
        raise RepositoryError("这条规则不属于该资产")
    return row


def update_rule(repos: Repositories, asset_id: str, rule_id: str, data: dict) -> dict:
    """改规则。**PATCH 语义**：没传的字段保持原样（``data`` 已在路由层去过未设置项）。

    ⚠️ 条件只在**传了 ``conditions``（或 ``logic``）时**才动，并且是**整体替换**：
    只改启用状态不该顺手校验条件 —— 一条还没升级的旧规则（``conditions`` 为空、
    三个旧列有值）也要能直接开关。
    """
    _asset(repos, asset_id)
    row = _get_rule(repos, asset_id, rule_id)
    patch: dict = {}
    if "conditions" in data or "logic" in data:
        conditions = (parse_conditions(data.get("conditions"))
                      if "conditions" in data else parse_conditions(row.conditions))
        logic = _norm_logic(data.get("logic", row.logic))
        _validate(conditions)
        patch.update(_condition_columns(conditions, logic))
    if "enabled" in data:
        patch["enabled"] = bool(data["enabled"])
    if "sort" in data:
        patch["sort"] = int(data["sort"] or 0)
    if patch:
        repos.asset_link_rules.update(row, patch)
    return S.asset_link_rule_out(row)


def delete_rule(repos: Repositories, asset_id: str, rule_id: str) -> dict:
    """删规则（**硬删**，同附件分组）。已关联的流水**一个都不动** ——
    规则只管「以后自动补哪些」，不拥有那些关联行。"""
    _asset(repos, asset_id)
    row = _get_rule(repos, asset_id, rule_id)
    repos.asset_link_rules.delete(row)
    return {"assetId": asset_id, "deleted": 1}


def match_tx_ids(repos: Repositories, rule) -> list[str]:
    """一条规则命中的流水 id（只读账本；软删的流水不算）。

    两条路径：

    · ``conditions`` 非空 → 新引擎（``repos.transactions.rule_condition_filters``），
      主体 × 操作符 + ``all`` / ``any`` 组合
    · ``conditions`` 为空 → **旧格式兼容**：三个固定列 AND，其中 ``keyword`` 是
      「备注 / 分类名 / 交易对象 / 账户名 / 标签名」五字段模糊 —— 这个口径只有
      ``build_filters`` 复现得了，也正是它与流水页搜索框同款的地方。
      丢不掉也不该硬翻译：翻译只能收窄（比如只留「标题包含」），那等于悄悄改掉
      用户的规则。所以旧规则就让它按原样跑，用户编辑保存后才升级成新格式。
    """
    conditions = parse_conditions(rule.conditions)
    if conditions:
        filters = repos.transactions.rule_condition_filters(conditions, _norm_logic(rule.logic))
    else:
        tag_ids = _parse_tags(rule.tag_ids)
        if not (tag_ids or rule.category or rule.keyword):
            return []            # 理论进不来（_validate 挡过），兜一道防「命中全表」
        filters = repos.transactions.build_filters(
            tag_ids=tag_ids or None,
            category=rule.category or None,
            keyword=rule.keyword or None,
        )
    rows = repos.transactions.query(filters=filters, limit=MAX_ADD_PER_RUN)
    return [r.id for r in rows]


def apply_rules(repos: Repositories, asset_id: str) -> dict:
    """把启用中的规则应用到这件资产：命中的流水自动关联。**幂等、只增不减**。

    返回 ``{rules, scanned, added, truncated}``：``scanned`` 是「命中过多少笔」
    （含跳过与已关联的），``added`` 是真正新增的。前端拿 ``added`` 提示用户，
    拿 ``truncated`` 说明「还剩没跑完的」。到顶后**停下**而不是继续 —— 下一轮
    再调一次会接着补上（已关联的会被跳过），不需要记住进度。
    """
    _asset(repos, asset_id)
    rules = [r for r in repos.asset_link_rules.list_by_asset(asset_id) if r.enabled]
    if not rules:
        return {"assetId": asset_id, "rules": 0, "scanned": 0, "added": 0, "truncated": False}

    # 已有记录（**含墓碑行**）一次取齐：命中的流水只要在这个集合里就跳过 ——
    # 墓碑也在里面，所以用户手动解除过的不会被规则加回来。
    known = repos.asset_tx_links.tx_ids_for_asset(asset_id)
    added = 0
    scanned = 0
    truncated = False
    for rule in rules:
        matched = match_tx_ids(repos, rule)
        scanned += len(matched)
        for tx_id in matched:
            if tx_id in known:
                continue
            if added >= MAX_ADD_PER_RUN:
                truncated = True
                break
            repos.asset_tx_links.create({"asset_id": asset_id, "tx_id": tx_id, "note": ""})
            known.add(tx_id)
            added += 1
        if truncated:
            break
    return {
        "assetId": asset_id,
        "rules": len(rules),
        "scanned": scanned,
        "added": added,
        "truncated": truncated,
    }


__all__ = [
    "FIELDS",
    "LOGICS",
    "MAX_ADD_PER_RUN",
    "MAX_CONDITIONS",
    "MAX_KEYWORD",
    "MAX_TAGS",
    "MAX_VALUE",
    "OPS",
    "apply_rules",
    "create_rule",
    "delete_rule",
    "list_rules",
    "match_tx_ids",
    "parse_conditions",
    "update_rule",
]
