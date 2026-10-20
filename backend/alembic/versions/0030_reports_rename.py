"""报表中心化：ai_panel → reports 改名 + 去 AI 化（2026-10-20）

``ai_panel`` 模块更名为 ``reports``（显示名「报表中心」），同时把 AI 对话
链路整体移除（全局悬浮头像 / /chat 端点 / LLM 凭据 / AI 组件池）。
本迁移处理它落在 ``settings`` 表上的全部存储：

**列的变迁（13 列 → 2 列）**

    保留（改名）：
        ai_panel_name            → reports_name
        ai_panel_panels          → reports_panels
    删除（随 AI 链路退役）：
        ai_panel_layout / ai_panel_widgets / ai_panel_widget_pool /
        ai_panel_global_time_range —— 单面板时代字段。多面板重构后
        ``reports_panels`` 才是唯一真相源；老库若还没迁移过（panels 为 NULL
        且这些字段有值），先折算成第一个面板再删。
        ai_panel_llm_provider + 6 个 ai_panel_{openai,local}_{api_key,model,base_url}
        —— LLM 凭据，随 /chat 一起消失，**不保留、不迁移**（软退役：只删列，
        老备份里的这些键导入时会被自动忽略）。

**面板 JSON 的就地清洗**（存量 reports_panels 里的每个面板）：

    · ``widgetPool`` 键删除 —— 组件池只由 AI /chat 填充，手动创建的组件
      直接进布局，不再有「待添加」这层中间态；
    · ``icon: "layers"`` 归一为 ``"dashboard"`` —— 默认图标从「图层」换成
      「仪表盘」，存量面板跟着换（用户自选过的其他图标不动）；
    · 面板**名字不动** —— 模块叫「报表中心」，里面的默认面板仍叫
      「分析报表」（``reports_name`` 列默认值保持「分析报表」）。

**图标键值约定**：前端 ``PANEL_ICONS`` 的键集合不变（layers 仍在可选列表里），
只把**默认值**从 layers 换成 dashboard。

⚠️ SQLite 删列 / 改列名走 batch（重建表），由 env.py 的 render_as_batch 提供。
   PostgreSQL 原生支持。downgrade 只做**结构**还原（列名改回去），已被删除的
   LLM 凭据与 widgetPool 数据**不恢复** —— 那条产品线已整体下线。

Revision ID: 0030
Revises: 0029
"""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: Union[str, Sequence[str], None] = "0029"
branch_labels = None
depends_on = None

#: 老 AI 链路的列，直接删除（不迁移数据）。
_DROPPED_LLM_COLUMNS = (
    "ai_panel_llm_provider",
    "ai_panel_openai_api_key", "ai_panel_openai_model", "ai_panel_openai_base_url",
    "ai_panel_local_api_key", "ai_panel_local_model", "ai_panel_local_base_url",
)
#: 老单面板时代的列，折算进 panels 后删除。
_DROPPED_PANEL_COLUMNS = (
    "ai_panel_layout", "ai_panel_widgets", "ai_panel_widget_pool",
    "ai_panel_global_time_range",
)


def _loads(v):
    """JSON 列的容错读取：字符串就解析，解析失败 / 非 list 一律返回 None。

    老库里这些列可能躺着：合法 JSON 文本、字符串 ``'null'``、空串、损坏值 ——
    迁移要的是「拿到就继续，拿不到就走默认路径」，任何一种都不能炸。
    """
    if isinstance(v, list):
        return v
    if isinstance(v, str) and v.strip():
        try:
            parsed = json.loads(v)
        except (json.JSONDecodeError, ValueError):
            return None
        return parsed if isinstance(parsed, list) else None
    return None


def _derive_mobile_layout(desktop_layout: list) -> list:
    """与 routers/reports.py::_derive_mobile_layout 同一套规则（迁移时老面板可能还没有手机布局）。"""
    if not isinstance(desktop_layout, list):
        return []
    ordered = sorted(
        (n for n in desktop_layout if isinstance(n, dict)),
        key=lambda n: (n.get("y") or 0, n.get("x") or 0),
    )
    return [{**n, "w": 1, "y": i} for i, n in enumerate(ordered)]


def _clean_panels(panels: list) -> list:
    """就地清洗面板列表：去 widgetPool、换默认图标。

    面板**名字不动**：模块叫「报表中心」，但里面的面板（含默认面板）仍叫
    「分析报表」—— 那是面板自己的名字，不随模块更名改写。
    """
    out: list = []
    for p in panels:
        if not isinstance(p, dict):
            continue  # 脏数据：跳过而不是炸掉整次迁移
        p.pop("widgetPool", None)
        if p.get("icon") == "layers":
            p["icon"] = "dashboard"
        if "mobileLayout" not in p:
            p["mobileLayout"] = _derive_mobile_layout(p.get("layout") or [])
        out.append(p)
    return out


def upgrade() -> None:
    bind = op.get_bind()

    # ── 1. 读出存量数据（改名 / 删列之前）──
    inspector = sa.inspect(bind)
    settings_cols = {c["name"] for c in inspector.get_columns("settings")}

    rows: list[dict] = []
    if "ai_panel_panels" in settings_cols:
        # ⚠️ 必须带上主键：第 3 步的 UPDATE 按行回写，没有主键就只能
        # 全表覆盖 —— 多用户行会被「最后一行」污染（迁移测试抓出来的）。
        pk = inspector.get_pk_constraint("settings")["constrained_columns"][0]
        result = bind.execute(sa.text(
            f"SELECT {pk}, ai_panel_name, ai_panel_panels, ai_panel_layout,"
            " ai_panel_widgets, ai_panel_global_time_range FROM settings"
        ))
        for r in result:
            rows.append({
                "pk": r[0],
                "name": r[1],
                "panels": _loads(r[2]),
                "layout": _loads(r[3]),
                "widgets": _loads(r[4]),
                "time_range": r[5],
            })

    # ── 2. 结构变更（batch：SQLite 重建表 / PG 原生）──
    with op.batch_alter_table("settings") as batch:
        batch.alter_column("ai_panel_name", new_column_name="reports_name")
        batch.alter_column("ai_panel_panels", new_column_name="reports_panels")
        for col in _DROPPED_PANEL_COLUMNS + _DROPPED_LLM_COLUMNS:
            if col in settings_cols:
                batch.drop_column(col)

    # ── 3. 数据回填：单面板字段折算 + 面板 JSON 清洗（按主键逐行回写）──
    pk = sa.inspect(bind).get_pk_constraint("settings")["constrained_columns"][0]
    settings_cols_after = {c["name"] for c in sa.inspect(bind).get_columns("settings")}
    if "reports_panels" not in settings_cols_after:
        return

    for row in rows:
        panels = row["panels"]  # 已由 _loads 归一：非空 list 或 None
        if not panels:
            if row["layout"] or row["widgets"]:
                # 老库从未迁移过多面板 ⇒ 单面板字段折算成第一个面板
                panels = [{
                    "id": "default",
                    "name": row["name"] or "分析报表",
                    "icon": "layers",
                    "layout": row["layout"] or [],
                    "widgets": row["widgets"] or [],
                    "globalTimeRange": row["time_range"] or "6m",
                }]
        if not panels:
            continue
        panels = _clean_panels(json.loads(json.dumps(panels)))
        bind.execute(
            sa.text(f"UPDATE settings SET reports_panels = :p WHERE {pk} = :pk"),
            {"p": json.dumps(panels, ensure_ascii=False), "pk": row["pk"]},
        )


def downgrade() -> None:
    """结构还原（列名改回 ai_panel_*，退役列以默认值形态加回）。

    已清洗的面板数据不回退（widgetPool / LLM 凭据不恢复）——
    AI 链路已整体下线，回退它没有意义。
    """
    with op.batch_alter_table("settings") as batch:
        batch.alter_column("reports_name", new_column_name="ai_panel_name")
        batch.alter_column("reports_panels", new_column_name="ai_panel_panels")
        batch.add_column(sa.Column("ai_panel_llm_provider", sa.String(16),
                                   nullable=False, server_default="openai"))
        batch.add_column(sa.Column("ai_panel_layout", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("ai_panel_widgets", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("ai_panel_widget_pool", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("ai_panel_global_time_range", sa.String(8),
                                   nullable=False, server_default="6m"))
        batch.add_column(sa.Column("ai_panel_openai_api_key", sa.String(200), nullable=True))
        batch.add_column(sa.Column("ai_panel_openai_model", sa.String(64), nullable=True))
        batch.add_column(sa.Column("ai_panel_openai_base_url", sa.String(200), nullable=True))
        batch.add_column(sa.Column("ai_panel_local_api_key", sa.String(200), nullable=True))
        batch.add_column(sa.Column("ai_panel_local_model", sa.String(64), nullable=True))
        batch.add_column(sa.Column("ai_panel_local_base_url", sa.String(200), nullable=True))
