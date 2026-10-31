# AI生成
"""Account 增加 code（科目编码）列 + 回填已有企业账本科目编码（2026-10-31）

企业版科目重构：为每个科目赋予标准编码（如 1001 库存现金、1002 银行存款），
凭证录入时按编码+名称展示和选择。

* ``accounts.code`` VARCHAR(32) NOT NULL DEFAULT ''，加索引。
* 个人账本科目 code 恒为空串（向后兼容，不影响）。
* 企业账本播种时由 catalog 的 CHART_TEMPLATE 写入标准编码。
* 同一账本内 code 唯一（服务层校验），空串不参与唯一性约束。
* **回填**：已有企业/团队账本的种子科目 id 按 ``CODE_MAP`` 补编码，
  新建账本由播种逻辑直接写入。

Revision ID: 0039
Revises: 0038
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0039"
down_revision: Union[str, Sequence[str], None] = "0038"
branch_labels = None
depends_on = None

#: 种子科目基础 id → 标准编码。与 ``domain/catalog.ROOT_ACCOUNTS`` /
#: ``SYSTEM_ACCOUNTS`` / ``modules/enterprise/domain.catalog.CHART_TEMPLATE``
#: 中的 code 字段同源。迁移是历史快照，**刻意不 import 应用层**。
CODE_MAP: dict[str, str] = {
    # 根科目
    "root_asset": "1000", "root_liability": "2000", "root_equity": "4000",
    "root_income": "6000", "root_expense": "5000",
    # 系统科目
    "gl_fx": "6701", "gl_equity": "4002", "gl_closing": "4003",
    # 企业科目
    "e1_cash": "1001", "e1_bank": "1002", "e1_wallet": "1012",
    "e1_ar": "1122", "e1_inventory": "1405", "e1_prepaid": "1123",
    "e1_fixed": "1601", "e1_fixed_contra": "1602",
    "e1_intangible": "1701", "e1_intangible_contra": "1702",
    "e1_ap": "2202", "e1_tax_payable": "2221", "e1_payroll_payable": "2211",
    "e1_contract_liab": "2203", "e1_loan": "2001",
    "e1_paid_in": "4001",
    "e1_rev_main": "6001", "e1_rev_other": "6051", "e1_rev_invest": "6111",
    "e1_cogs": "6401", "e1_tax_surcharge": "6403",
    "e1_selling_exp": "6601", "e1_admin_exp": "6602",
    "e1_admin_salary": "660201", "e1_admin_rent": "660202", "e1_admin_office": "660203",
    "e1_finance_exp": "6603", "e1_dep_exp": "6604", "e1_amort_exp": "6605",
    "e1_nonop_exp": "6711",
}


def upgrade() -> None:
    conn = op.get_bind()

    # 1. 加列
    with op.batch_alter_table("accounts") as batch:
        batch.add_column(
            sa.Column("code", sa.String(32), nullable=False, server_default="")
        )
    op.create_index("ix_accounts_code", "accounts", ["code"])

    # 2. 回填：已有企业/团队账本的种子科目按 CODE_MAP 补编码。
    #    判据：account id 的基础部分（split('__')[0]）在 CODE_MAP 中。
    #    个人账本的科目 id 不在 CODE_MAP 里，自然跳过。
    rows = conn.execute(sa.text(
        "SELECT id FROM accounts WHERE code = '' OR code IS NULL"
    )).fetchall()
    updated = 0
    for (acc_id,) in rows:
        base = acc_id.split("__")[0] if "__" in acc_id else acc_id
        code = CODE_MAP.get(base)
        if code:
            conn.execute(sa.text(
                "UPDATE accounts SET code = :code WHERE id = :id"
            ), {"code": code, "id": acc_id})
            updated += 1
    if updated:
        conn.execute(sa.text("COMMIT"))
        print(f"[0039] Backfilled {updated} account codes.")


def downgrade() -> None:
    op.drop_index("ix_accounts_code", table_name="accounts")
    with op.batch_alter_table("accounts") as batch:
        batch.drop_column("code")
