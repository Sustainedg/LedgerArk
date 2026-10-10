"""收入分摊模块的服务层。

三个文件，职责不重叠：

* :mod:`.shared` —— **真相源 = 流水**。读与写共用的判据与写流水的唯一出口。
  「哪几期已执行」「合同负债还剩多少」「凭证编号是多少」都只在这里算一次。
* :mod:`.state` —— 只读：概览 / 列表 / 详情 / 期数列表。
* :mod:`.plans` —— 只写：建计划 / 改计划 / 执行一期 / 提前终止 / 删除。

「读」「写」分文件而不是混在一个，是因为这个模块最容易出的错就是
**同一口径在两处各算一遍**（列表说已执行 3 期、详情说 2 期）。分开之后，
共用的一切都必须 import ``shared``，没有第三个地方可以藏一份实现。
"""
from __future__ import annotations

from .plans import (
    create_plan,
    delete_plan,
    execute_due,
    execute_period,
    terminate_plan,
    update_plan,
)
from .state import build_list, get_detail

__all__ = [
    "build_list",
    "get_detail",
    "create_plan",
    "update_plan",
    "execute_period",
    "execute_due",
    "terminate_plan",
    "delete_plan",
]
