"""清理 settings 上的两个残留列（2026-10-21）

清理对象：``accounting_standard``（准则镜像列）与 ``ledger_id``（批量加列的残留）。

**修的问题**：``settings.accounting_standard`` 是 `a3e21b5` 批量加列时顺带加的
**镜像列** —— 会计准则本是**账本的固有属性**（权威 = ``Ledger.accounting_standard``，
建账本时选定、之后不可变更），而这份镜像：

* **从未被业务读取**：财务报表走 ``Ledger.accounting_standard``
  （``routers/financial_statements.py::_require_enterprise_ledger``）、
  企业科目表播种走 ``Ledger.accounting_standard``（``modules/enterprise/services/seed.py``）；
* 却出现在 ``SettingsPatch`` 契约与 ``settings_out`` 出参里 ⇒ 让人以为
  「准则可以按用户/随时切换」，而改它**一点效果都没有**（典型的静默无效字段）。

**改造**：回填后 DROP。

**回填语义**：把每个用户 ``settings.accounting_standard`` 的值，写给他名下
**尚未显式设置过准则的账本**（`small_business` / `non_profit` 才算「设置过」；
`general` 是缺省值，不能当成「用户选过 general」——否则会把企业账本已有的
``small_business`` 覆盖回 ``general``，那是一次真实的口径丢失）。

只认非缺省值，是因为这条镜像列的语义本就是「用户想用哪套准则」；
在它存在的期间，用户只能经 ``PATCH /api/settings`` 改它（建账本那条路径
写的是 ``Ledger``），所以「非 general 的值」= 用户的真实意图。

⚠️ **只回填「还是缺省 general」的账本**：账本上已经有明确准则的，以账本为准
（账本是不可变更的权威，迁移不该反过来覆盖它）。

Revision ID: 0032
Revises: 0031
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0032"
down_revision: Union[str, Sequence[str], None] = "0031"
branch_labels = None
depends_on = None

#: DROP 的目标列。
COLUMN = "accounting_standard"

#: 第二个 DROP 目标：**残留的账本作用域列**。见 ``Setting`` 的类注释 ——
#: 本表 ``ledger_scoped = False``，这一列从未被读写；但它的存在让
#: `routers/ledgers.py` 的级联删除推导把它当成「账本数据」，于是删任意一本账
#: 都会连用户的主题 / 壁纸一起删（接口 200、页面无提示），逼得那边维护一份
#: ``LEDGER_CASCADE_SKIP = {"settings"}`` 的手写豁免。删列 ⇒ 豁免名单可退休。
RESIDUAL_COLUMN = "ledger_id"


def _settings_columns(conn) -> set[str]:
    return {c["name"] for c in sa.inspect(conn).get_columns("settings")}


def upgrade() -> None:
    conn = op.get_bind()
    if COLUMN in _settings_columns(conn):
        # 回填：用户设置里的**非缺省**准则 → 他名下还是 general 的账本。
        # 逐行 UPDATE（SQLite / PG 都吃），不做跨表 JOIN UPDATE（方言差异大）。
        rows = conn.execute(sa.text(
            "SELECT user_id, accounting_standard FROM settings"
            " WHERE accounting_standard IS NOT NULL"
            "   AND accounting_standard <> 'general'"
            "   AND user_id IS NOT NULL"
        )).fetchall()
        for uid, standard in rows:
            conn.execute(sa.text(
                "UPDATE ledgers SET accounting_standard = :std,"
                " updated_at = CURRENT_TIMESTAMP"
                " WHERE owner_user_id = :uid"
                "   AND (accounting_standard IS NULL OR accounting_standard = 'general')"
            ), {"std": standard, "uid": str(uid)})

        with op.batch_alter_table("settings") as batch:
            batch.drop_column(COLUMN)

    # 残留的 ledger_id：本表从不需要它（作用域只有 user_id）。
    # 🚨 **必须先显式 drop_index**：SQLite 上 batch 模式靠「建新表 → 拷数据 → 换名」
    # 实现删列，而换名后会**按当前 ORM 元数据回放索引** —— 元数据里那个列已经没了，
    # 于是它会尝试 `CREATE INDEX ix_settings_ledger_id ON settings (ledger_id)`
    # 并撞 `no such column: ledger_id`（实测）。先删索引，回放时就没有它了。
    # 这也是仓库既有迁移的写法（见 0002_asset_albums.py）。
    if RESIDUAL_COLUMN in _settings_columns(conn):
        _indexes = {i["name"] for i in sa.inspect(conn).get_indexes("settings")}
        if "ix_settings_ledger_id" in _indexes:
            op.drop_index("ix_settings_ledger_id", table_name="settings")
        with op.batch_alter_table("settings") as batch:
            batch.drop_column(RESIDUAL_COLUMN)


def downgrade() -> None:
    """逆操作：加回列，并从**该用户第一本账本**（按 id 定序）取回准则。

    多账本各有各的准则时降级**有损**（用户级单行装不下 N 份）—— 取第一本是
    明确取舍，与 0028 / 0031 的降级口径一致。
    """
    conn = op.get_bind()
    if COLUMN not in _settings_columns(conn):
        with op.batch_alter_table("settings") as batch:
            batch.add_column(sa.Column(COLUMN, sa.String(16), nullable=True))

    # 逆操作把残留列也加回来（保持 downgrade 与 upgrade 形状对称；
    # 它是 NULL 空列，加回来不影响任何行为）。
    # ⚠️ 这里**用裸 SQL**，不走 `batch_alter_table`：batch 模式在 SQLite 上是
    # 「建新表 → 拷数据 → 换名」，而它按**当前元数据**回放索引 —— 元数据里
    # 已经没有这个列了，于是会先生成一条指向不存在列的 `CREATE INDEX`
    # （实测 `no such column: ledger_id`）。裸 `ALTER TABLE ADD COLUMN` 是
    # SQLite 原生支持的，且不带外键也不会破坏既有行。
    if RESIDUAL_COLUMN not in _settings_columns(conn):
        conn.execute(sa.text(
            f"ALTER TABLE settings ADD COLUMN {RESIDUAL_COLUMN} VARCHAR(32)"
        ))
        _indexes = {i["name"] for i in sa.inspect(conn).get_indexes("settings")}
        if "ix_settings_ledger_id" not in _indexes:
            op.create_index(
                "ix_settings_ledger_id", "settings", [RESIDUAL_COLUMN], unique=False
            )

    conn.execute(sa.text(
        "UPDATE settings SET accounting_standard = ("
        "  SELECT l.accounting_standard FROM ledgers l"
        "  WHERE l.owner_user_id = settings.user_id"
        "  ORDER BY l.id LIMIT 1)"
        " WHERE EXISTS ("
        "  SELECT 1 FROM ledgers l WHERE l.owner_user_id = settings.user_id)"
    ))