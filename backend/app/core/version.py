"""系统版本号 —— **全仓库唯一真相源**。

为什么单列一个文件
------------------
版本号过去硬编码在 ``main.py`` 的两处（``FastAPI(version=...)`` 与
``GET /api`` 的返回值），前端则完全没有版本概念。改一次版本要动两个地方，
而漏掉一处不会有任何报错 —— 只会让「文档写的版本」与「接口报的版本」悄悄分叉。
本文件把它收敛成一处常量，``main.py`` 与前端展示都从这里读。

版本号格式
----------
``V<major>.<minor>.<patch>``，本项目从 **V0.01** 起步（开发期，
minor 位两位补零）。语义化版本的三位在开发期的作用有限，
真正有意义的是「用户能不能认出来这是哪个版本」。

发布时改这一行即可；``alembic`` 迁移、数据库结构与版本号**无关**
（结构由 ``alembic_version`` 自己记录），不要因为发版本去动迁移。
"""
from __future__ import annotations

#: 系统版本号（不含前缀「V」）。对外展示时统一走 :func:`version_label`。
#: 2026-10-14：V0.01 → V0.11（一轮面向用户的前端精简，见 ``changelog.RELEASES``）。
#: 2026-10-19：V0.11 → V0.12（per-ledger 模块管理 + 测试套件全面修复，见 ``changelog.RELEASES``）。
VERSION = "0.12"

#: 版本号的展示前缀。刻意留空调用处的拼装空间 —— 界面里通常写「V0.12」。
VERSION_PREFIX = "V"


def version_label() -> str:
    """带前缀的版本号，如 ``V0.11``。设置页与接口都用它，不要自己拼。"""
    return f"{VERSION_PREFIX}{VERSION}"


def version_info() -> dict:
    """系统信息（设置页「系统信息」卡片的数据源）。

    刻意只放**能稳定读到、不需要额外查询**的字段：
    版本号 + 后端框架版本。把运行时长、进程号之类会每次刷新都变的值放进来，
    卡片就会变成「诊断面板」，与设置页的定位不符。
    """
    import fastapi

    import sqlalchemy

    return {
        "version": VERSION,
        "label": version_label(),
        "api": f"{fastapi.__version__}",
        "orm": f"{sqlalchemy.__version__}",
    }