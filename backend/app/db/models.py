# AI生成
"""ORM 模型定义。

约定
----
* **主键**：全部使用字符串 ID（由 ``new_id()`` 生成），不依赖各数据库自增序列，
  从而保证 SQLite / PostgreSQL 行为完全一致，也便于导入导出时保留原始 ID。
* **金额**：所有金额字段一律存为 ``BigInteger``，单位为「最小单位」（minor unit，
  即 ×100 后的值，例：89.50 元 -> 8950）。这是为了保证跨数据库的精确性——
  SQLite 没有原生 DECIMAL，直接用浮点会引入误差；整数存储在任何数据库上都精确。
  字段名统一以 ``_minor`` 结尾作为提醒。
* **汇率**：存为 ``BigInteger``，缩放 ``1e6``（字段名以 ``_micro`` 结尾）。
* **标签关联**：使用关联表而非 JSON 数组，保证两种数据库下都能高效筛选。
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Table,
    Text,
    Time,
    UniqueConstraint,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, StrId, TimestampMixin, UserLedgerScopeMixin, new_id

# ------------------------------------------------------------------
# 关联表
# ------------------------------------------------------------------
transaction_tags = Table(
    "transaction_tags",
    Base.metadata,
    Column(
        "transaction_id",
        String(32),
        ForeignKey("transactions.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tag_id",
        String(32),
        ForeignKey("tags.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

party_tags = Table(
    "party_tags",
    Base.metadata,
    Column(
        "party_id",
        String(32),
        ForeignKey("parties.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tag_id",
        String(32),
        ForeignKey("tags.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

installment_tags = Table(
    "installment_tags",
    Base.metadata,
    Column(
        "installment_id",
        String(32),
        ForeignKey("installments.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tag_id",
        String(32),
        ForeignKey("tags.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

recurring_tags = Table(
    "recurring_tags",
    Base.metadata,
    Column(
        "recurring_id",
        String(32),
        ForeignKey("recurring_plans.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tag_id",
        String(32),
        ForeignKey("tags.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

#: 电子衣柜：衣物 ↔ 季节（春 / 夏 / 秋 / 冬，多选）。
#:
#: 🚨 多值关系用关联表，**不存 JSON 数组**（核心层硬约束）。``season`` 不是外键
#: 而是固定四值枚举（白名单在 ``modules/wardrobe/domain/catalog.py``）——
#: 季节是常量不是目录，开一张 ``wardrobe_seasons`` 表反而是过度设计。
wardrobe_item_seasons = Table(
    "wardrobe_item_seasons",
    Base.metadata,
    Column(
        "wardrobe_id",
        String(32),
        ForeignKey("wardrobe_items.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("season", String(8), primary_key=True),
)


#: 搭配 ↔ 配饰（一套搭配挂 0~N 件配饰，一件配饰也能进多套搭配）。
#:
#: 三个固定位置（上衣 / 下衣 / 鞋子）是 ``wardrobe_outfits`` 上的三列单值外键，
#: 配饰不占位、数量不定，所以走关联表 —— 与 ``wardrobe_item_seasons`` 同一形状。
#: ``sort`` 记录挂入顺序（前端右侧配饰列按它排）。
#:
#: ⚠️ 两个 FK 都标了 ``ondelete="CASCADE"`` 但 **SQLite 默认不开外键**，
#: 级联不可依赖 —— 删衣物 / 删搭配时服务层必须显式清理（与三件套位置
#: ``detach_from_outfits`` 同一条纪律）。
wardrobe_outfit_accessories = Table(
    "wardrobe_outfit_accessories",
    Base.metadata,
    Column(
        "outfit_id",
        String(32),
        ForeignKey("wardrobe_outfits.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "wardrobe_id",
        String(32),
        ForeignKey("wardrobe_items.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("sort", Integer, nullable=False, default=0),
)


#: 搭配 ↔ 季节（一套搭配适用 0~N 个季节；2026-10-11 晚追加）。
#:
#: 与 ``wardrobe_item_seasons`` 同一形状：季节是固定四值枚举（spring / summer /
#: autumn / winter，白名单在 ``modules/wardrobe/domain/catalog.py``），**非外键**。
#: 空 = 未设定季节（搭配卡片就不显示季节徽章）。
wardrobe_outfit_seasons = Table(
    "wardrobe_outfit_seasons",
    Base.metadata,
    Column(
        "outfit_id",
        String(32),
        ForeignKey("wardrobe_outfits.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("season", String(8), primary_key=True),
)


# ------------------------------------------------------------------
# 用户
# ------------------------------------------------------------------
class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[str] = StrId("u_")
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    avatar_url: Mapped[str | None] = mapped_column(String(256), nullable=True, default=None)
    #: 当前激活账本（前端切换账本时更新）。可空：首次登录后由后端填默认账本。
    #: **不建外键**：ledgers 表的 owner_user_id 指回本表，建 FK 会成循环引用。
    default_ledger_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    #: 用户主模式：personal（默认）/ enterprise。影响首屏与权限链路。
    #: 个人模式用户也能被拉进组织账本，mode 只决定默认姿态。
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="personal")
    #: per-user 功能模块权限（企业级精细化授权）。
    #:
    #: ``None`` = 从未配置 ⇒ 全部模块可访问（个人模式默认，向后兼容）；
    #: ``{}`` = 不限制 ⇒ 全部可访问；
    #: ``{module_id: bool}`` = 明确授权 / 拒绝某些模块，未列出的默认可访问。
    #:
    #: 与 ``ledger_settings.module_overrides``（账本级）正交：最终可见性 = 账本级 AND 用户级。
    #: 由系统管理员在「用户管理 → 编辑」里配置；个人模式用户通常留 NULL（简单权限）。
    module_permissions: Mapped[dict | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    #: 个人 API Token 的 SHA-256 哈希（不可逆）。``None`` = 未设置。
    #: 明文形如 ``lat_<32位随机>``；**鉴权只看本列**，与 ``api_token_encrypted`` 无关。
    api_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    #: 明文 token 的前 8 位，用于在 UI 上识别「这是哪个 token」而不暴露完整值。
    api_token_prefix: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: API Token 最后一次生成 / 重置的时间。
    api_token_updated_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, nullable=True, default=None
    )
    #: 明文 token 的 **Fernet 可逆密文**（`core.security.encrypt_api_token`），
    #: `String(512)` 可空；`None` = 未设置 token。用于生成后**再次查看 / 复制**
    #: 明文（旧 token 忘记保存的兜底）。密钥由 `auth_secret` 派生、不硬编码。
    #: 与 `api_token_hash` 并存：哈希仍是鉴权唯一依据，本列只为展示，密文损坏 /
    #: 密钥轮换后解密失败时对外表现为 `readable=false`（不 500）。
    api_token_encrypted: Mapped[str | None] = mapped_column(
        String(512), nullable=True, default=None
    )


# ------------------------------------------------------------------
# 账本（Ledger）—— 数据隔离的新边界
# ------------------------------------------------------------------
class Ledger(TimestampMixin, Base):
    """账本：数据隔离的边界单位，包含一套独立的科目树 / 流水 / 凭证 / 设置。

    设计文档：``docs/多账本与企业级用户体系设计.md`` §四。
    kind 语义约束（服务层校验）：
      * personal  —— org_id 为 NULL，owner 全权，可跨组织分享
      * team      —— org_id 必填，仅组织内成员可被分享
      * enterprise —— org_id 必填，受组织角色约束
    """

    __tablename__ = "ledgers"

    id: Mapped[str] = StrId("led_")
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    #: personal / team / enterprise
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="personal", index=True)
    owner_user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: 个人账本为 NULL；团队 / 企业账本必须属于某个组织
    org_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True
    )
    base_currency: Mapped[str] = mapped_column(String(24), nullable=False, default="CNY")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    icon: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: 会计准则（创建时选定，**不可变更**）：``general`` = 企业会计准则（默认），
    #: ``small_business`` = 小企业会计准则，``non_profit`` = 事业单位会计准则。
    #: 仅企业 / 团队账本有意义；个人账本恒为 ``general``（不使用）。
    #: 放在 Ledger 而非 Setting —— 准则是账本的固有属性，不是可随意切换的偏好。
    accounting_standard: Mapped[str] = mapped_column(
        String(16), nullable=False, default="general"
    )


class LedgerMember(TimestampMixin, Base):
    """账本成员：记录用户在某账本中的角色。

    owner 一定是 LedgerMember 且 role=owner。每个账本有且仅有一个 owner。
    role: owner / admin / write / read（权限矩阵见设计文档 §五）。
    """

    __tablename__ = "ledger_members"

    id: Mapped[str] = StrId("lm_")
    ledger_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("ledgers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: owner / admin / write / read
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="read")
    invited_by: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    joined_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, default=dt.datetime.now)

    __table_args__ = (
        Index("ix_ledger_member_unique", "ledger_id", "user_id", unique=True),
    )


# ------------------------------------------------------------------
# 组织（Organization）—— ERP 铺路
# ------------------------------------------------------------------
class Organization(TimestampMixin, Base):
    """组织：用户的逻辑集合，ERP 的载体，非数据隔离边界。

    个人模式用户可以不属于任何组织。组织级角色（OrgMember.role）与
    账本级角色（LedgerMember.role）正交。
    """

    __tablename__ = "organizations"

    id: Mapped[str] = StrId("org_")
    name: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: team / enterprise
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="team")
    owner_user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    base_currency: Mapped[str] = mapped_column(String(24), nullable=False, default="CNY")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class OrgMember(TimestampMixin, Base):
    """组织成员：记录用户在某组织中的角色。

    role: owner / admin / member（组织级角色，与账本角色正交）。
    """

    __tablename__ = "org_members"

    id: Mapped[str] = StrId("om_")
    org_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: owner / admin / member
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="member")
    joined_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, default=dt.datetime.now)

    __table_args__ = (
        Index("ix_org_member_unique", "org_id", "user_id", unique=True),
    )


# ------------------------------------------------------------------
# 设置（单行表）
# ------------------------------------------------------------------
class Setting(TimestampMixin, Base):
    """用户级单行设置（「这个人的界面」：主题 / 壁纸 / 基准币 / 菜单顺序…）。

    🚨 **刻意不混 ``UserLedgerScopeMixin``**（2026-10-21，0032 迁移之后）：
    那张 mixin 会带来 ``user_id`` **加** ``ledger_id`` 两列，而本表只需要
    ``user_id`` —— ``ledger_id`` 是 `a3e21b5` 批量加列时顺带加的**残留列**：

    * 本表 ``SettingRepository.ledger_scoped = False``，那个列**从未被读写**；
    * 但它的存在**制造了一个真实风险**：删账本时按「有 ``ledger_id`` 外键 ⇒ 是账本数据」
      推导的级联删除会**连用户的主题 / 壁纸一起删掉**（接口 200、页面无提示），
      于是 ``routers/ledgers.py`` 不得不维护一份 ``LEDGER_CASCADE_SKIP = {"settings"}``
      的手写豁免名单来兜它。**去掉这个列，那道护栏就不再需要** —— 结构性消除，
      比「记得维护名单」可靠。

    需要账本级设置请用 :class:`LedgerSetting`（每账本一行）。
    """
    __tablename__ = "settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    #: 本表的**唯一**作用域维度：设置属于「这个人」，不随账本切换而变。
    user_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("users.id"), nullable=True, index=True
    )
    base_currency: Mapped[str] = mapped_column(String(24), nullable=False, default="CNY")
    #: 结算汇率来源：mid（中间价），预留后续扩展（如 bank 牌价 / manual）
    settlement_rate_source: Mapped[str] = mapped_column(String(16), nullable=False, default="mid")
    #: 持仓成本结转方法（``domain.cost_basis.METHODS`` 的键）。
    #: 默认移动加权平均；改它必须重建分录，否则历史卖出的结转成本还停在旧方法上。
    cost_method: Mapped[str] = mapped_column(String(16), nullable=False, default="wavg")
    #: 🚨 **外观 8 键不在本表**（0038 迁移起）：主题 / 强调色 / 壁纸×4 /
    #: 涨跌色 / 收支色是「这本账的观感」（用户需求：外观设置只作用于当前账本），
    #: 住在 :attr:`LedgerSetting.module_settings` 的 ``appearance`` 名下。
    #: 读取走 ``services/module_settings.view(repos)``，属性名与旧列逐字相同；
    #: 缺省值由读取点兜底表达（``theme or "auto"`` / ``accent or "indigo"`` …），
    #: 与其它模块键同一口径。
    #: 🚨 **会计准则不在这里**（0032 迁移起）：它是**账本的固有属性**，
    #: 权威只有一处 —— :attr:`Ledger.accounting_standard`（创建时选定，不可变更）。
    #: 本表曾有一份同名镜像列，是 a3e21b5 批量加列时顺带加的：
    #: 它**从未被业务读取**（报表走 ledger、种子走 ledger），却会让人误以为
    #: 「准则可以按用户切换」。0032 迁移把它的值回填给尚未设置过的账本后 DROP
    #: （downgrade 会加回来）。

    #: 左侧菜单栏是否折叠（true = 只显示图标，false = 展开）。可空：老库 ADD COLUMN 后为 NULL，
    #: 读取与序列化两处都用 ``bool(...)`` 兜底成 False。
    #:
    #: 🚨 **nav_order / nav_hidden / nav_groups 不在这里**（0034 迁移起）：它们是
    #: **账本级**配置（每本账有自己的菜单分组与顺序），住在 ``LedgerSetting.module_settings``。
    #: ``sidebar_collapsed`` 留在用户级 —— 它是「这个人的界面偏好」，切账本不变。
    sidebar_collapsed: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)

    #: 🚨 **模块设置也不在这里**（0031 迁移起）：20 个模块键
    #: （investment 3 / wardrobe 3 / reports 2 / todo+Bark 12）已搬到
    #: :class:`LedgerSetting` 的 ``module_settings`` JSON —— 它们本就是**账本级**
    #: 配置（投资范围引用本账的分组 id、报表面板看本账的数据、推送开关是本账待办的
    #: 投递偏好），住在用户级单行表上必然串台（在 A 账本设的范围跑到 B 账本去）。
    #: 读取走 ``services/module_settings.view(repos)``，属性名与旧列逐字相同。
    #: 0031 迁移把老库这些列回填进 ``ledger_settings`` 后 DROP（downgrade 会加回来）。
    #:
    #: 🚨 **模块开关不在这里**（0028 迁移起）：per-ledger 模块开关存
    #: :class:`LedgerSetting`（每账本一行）。本表曾是它错误的家 ——
    #: Setting 是**用户级单行表**（见 ``SettingRepository`` 那条 🚨 注释），
    #: 挂在这里的「账本级」开关会让「企业账本里关模块、个人账本跟着消失」。
    #: 0028 迁移把老库 ``settings.module_overrides`` 回填进 ``ledger_settings``
    #: 后 DROP 该列（downgrade 会加回来）。

    @classmethod
    def defaults(cls) -> dict:
        return {
            "base_currency": "CNY",
            "settlement_rate_source": "mid",
            "cost_method": "wavg",
            "sidebar_collapsed": False,
            # ⚠️ 模块设置键（投资 / 衣柜 / 报表 / 提醒与推送 / 外观）**不在本表** ——
            #    0031 / 0038 迁移起它们住在 ``LedgerSetting.module_settings``（账本级），
            #    缺省值由各读取点的兜底表达（如 ``reports_name or "分析报表"``）。
        }


class LedgerSetting(TimestampMixin, UserLedgerScopeMixin, Base):
    """账本级设置（每个账本**恰好一行**，唯一索引钉死）。

    与 :class:`Setting` 的分工：那张表是**用户级单行**（主题 / 壁纸 / AI 凭据 ——
    「这个人的界面」，不随账本切换而变）；本表存**随账本走**的配置。目前只有
    ``module_overrides``（per-ledger 模块开关）—— 它曾经错误地住在
    ``Setting.module_overrides`` 上，导致一个用户的全部账本共享同一份开关
    （企业账本里关模块、个人账本跟着消失），0028 迁移起搬到这里。

    同理，2026-10-21 起**模块设置**（投资范围 / 报表面板 / 衣柜照片规格 / 提醒与
    推送配置，共 20 个键）也从 ``Setting`` 搬进本表的 :attr:`module_settings`
    —— 它们同样是「随账本走」的配置，住在用户级表上就是上面那个错的重演。

    为什么单独建表而不是给 ``settings`` 加行：那张表 ``ledger_scoped = False``
    且靠 ``get_singleton()`` 读 —— 按账本塞多行会重演 2026-10-08 那次
    「查不到 → 建行 → 47 行垃圾」的事故（见 ``SettingRepository`` 的 🚨 注释）。
    """
    __tablename__ = "ledger_settings"

    id: Mapped[str] = StrId("ls_")
    #: 所属账本 —— 一本账一行（unique），删账本级联删除（模块开关没有独立寿命）
    ledger_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    #: **per-ledger 模块开关覆盖**：``{module_id: bool}``。
    #: 三态语义：
    #:   ``None`` —— 本账本从未配置 ⇒ 回退全局配置（``config.yaml`` 的 modules 段）；
    #:   ``{}``   —— 明确「不覆盖任何模块」⇒ 全部用全局配置；
    #:   ``{investment: false}`` —— 本账本里投资模块关，其余用全局配置。
    #:
    #: **系统级模块**（``MODULES`` 里 ``system: True``）不受此字段影响 ——
    #: 始终启用，覆盖里写了也会被忽略。
    module_overrides: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)

    #: **per-ledger 模块设置**：``{module_id: {列名: 值}}``（2026-10-21）。
    #:
    #: 原本住在**用户级** ``settings`` 单行表上的模块配置陆续搬到这里 ——
    #: 理由与 :attr:`module_overrides` 完全同源（就是本类上面那段 0028 的故事）：
    #: 模块设置是**这本账**的配置 —— 投资范围引用的是**本账**的账户分组 id、
    #: 报表面板看的是**本账**的数据、衣柜照片规格属于**本账**的衣柜。
    #: 住在用户级表上，一个用户的多本账共享同一份：症状是「在 A 账本设的投资
    #: 范围跑到 B 账本去」，而且**不报错**。
    #: 2026-10-27（0038 迁移）外观 8 键（主题 / 强调色 / 壁纸×4 / 涨跌色 /
    #: 收支色）以同一理由搬来 —— 外观是「这本账的观感」（用户需求：外观设置
    #: 只作用于当前账本），企业账本深色、个人账本亮色，切账本整套跟着切。
    #:
    #: 键一律用**原列名**（``investment_group_ids`` / ``reports_panels`` /
    #: ``notify_bark_key`` …），这样读取点把一个对象换成
    #: ``services/module_settings.view(repos)`` 就够，一行都不用改（见该模块）。
    #:
    #: 三态语义沿用：**键不存在** = 从未配置（读出来是 ``None``，与
    #: ``ALTER TABLE ADD COLUMN`` 之后的 NULL 等价）；键存在 = 用户显式设过。
    #: ``investment_group_ids`` 尤其依赖这一点（``None`` = 引导态 / ``[]`` = 明确空范围）。
    module_settings: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)

    __table_args__ = (
        Index("ix_ledger_settings_ledger_unique", "ledger_id", unique=True),
    )


# ------------------------------------------------------------------
# 币种
# ------------------------------------------------------------------
class Currency(Base):
    """标的注册表（表单仍叫 ``currencies``，语义已升级为「标的 / instrument」）。

    一个标的就是「账户能持有的那种东西」：货币只是 ``kind="currency"`` 的特例，
    股票 / 基金 / 理财是 ``kind`` 取 ``stock`` / ``fund`` / ``wealth`` 的标的。
    ``rate_micro`` 在货币里是汇率（1 外币 = N 本位币），在证券里**就是单价**
    （1 股 / 份 = N 元）——两者在数据结构上本就是同一个东西，见
    ``docs/核心/标的与持仓模型.md``。
    """
    __tablename__ = "currencies"

    #: 标的代码。列宽 **必须与 ``schemas/contracts.py`` 的 ``CurrencyCode``
    #: （max_length=24）保持一致** —— 曾经是 8，于是 ``SH.600519`` 这类
    #: 「交易所前缀 + 点号 + 数字」的代码存不进去。SQLite 不强制 VARCHAR 长度
    #: （所以老库不用迁），PostgreSQL 会直接报 overflow，
    #: 靠 Alembic 迁移里的 ``op.alter_column`` 补齐（见 alembic/versions/）。
    code: Mapped[str] = mapped_column(String(24), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"), nullable=False, index=True)
    ledger_id: Mapped[str] = mapped_column(String(32), ForeignKey("ledgers.id", ondelete="CASCADE"), nullable=False, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(32), nullable=False)
    symbol: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    #: 基准价（货币 = 汇率 / 证券 = 最新单价），缩放 1e6
    rate_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1_000_000)
    #: 标的类型：``currency``（现金）或 ``instrument_kinds`` 表里的一个代码
    #: （股票 / 基金 / 债券 / 期货 …，用户可在设置页增删改）。
    #: 写死过一版 frozenset，加了期货就漏一处 —— 现在类型的唯一真相源是那张表。
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="currency")


# ------------------------------------------------------------------
# 标的类型（可自定义目录）
# ------------------------------------------------------------------
class InstrumentKind(Base):
    """「标的类型」目录 —— 买入 / 卖出表单里那个「类型」下拉的选项来源。

    主键是**人类可读的短代码**（``bond`` / ``fund`` / ``stock`` / ``future``），
    不是 ``new_id()`` 生成的随机串：它要落到 ``currencies.kind`` 与
    ``transactions.kind`` 上，用随机串两处都读不懂。

    改 ``name`` 只影响展示（不会动任何已有数据）；**改 ``code`` 会让引用它的
    标的失去类型**，所以 PATCH 不收 ``code`` —— 与 ``CurrencyPatch`` 同一约定。

    ``currency``（现金）**不在这张表里**：资金账户认币种、汇率中间价、
    收入 / 支出这类现金类流水都挂在它上面，它是结构性常量
    （``catalog.CURRENCY_KIND``），不是用户可配置项。
    """

    __tablename__ = "instrument_kinds"

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(24), nullable=False)
    #: **数量单位**（股 / 份 / 张 / 手…），只影响措辞：凭证摘要「买入 1000 股 贵州茅台」、
    #: 分录副行「1000 股 · 均价 1500」。空串 = 不提单位。之所以放在类型上而不是写死在
    #: 代码里：类型是用户可增删改的目录，写死一份映射会让新建类型永远没有单位。
    unit: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    #: 下拉框里的呈现顺序
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


# ------------------------------------------------------------------
# 账户分组
# ------------------------------------------------------------------
class AccountGroup(Base, UserLedgerScopeMixin):
    __tablename__ = "account_groups"

    id: Mapped[str] = StrId("g_")
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    color: Mapped[str] = mapped_column(String(16), nullable=False, default="#4f6ef7")
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    accounts: Mapped[list["Account"]] = relationship(back_populates="group")


# ------------------------------------------------------------------
# 账户
# ------------------------------------------------------------------
class Account(TimestampMixin, UserLedgerScopeMixin, Base):
    """科目（「分类 = 账户」大一统模型：`Transaction.category` 存的即是本表主键）。

    三个**互相正交**的维度，谁也别越界替谁做决定：

    1. ``nature`` —— **财务元类别**，管数学。取值锁死五大会计要素
       ``asset | liability | equity | income | expense``（外加只留给系统科目
       ``gl_fx`` 的 ``fx``）。**净资产只看这一个字段**，判据就写在
       ``domain/balances`` 里一处，与账户叫什么、是信用卡还是房贷无关。
    2. ``type`` —— **业务子类型**，管分支。只对叶子资金账户有意义
       （``cash`` / ``debit`` / ``credit`` / ``loan`` / ``invest`` / ``wallet`` /
       ``other``），驱动图标默认值、账单周期字段是否显示等服务层行为。
       收支科目一律 ``none``。**它绝不再参与负债判定** —— 那是维度 1 的活。
    3. ``meta_data`` —— **扩展元数据**，管特异性数据与展现。JSON 列，
       后端原样存取。避免为「只有信用卡才有的账单日」「只有基金才有的净值」
       给全表开一堆可空列。

    树结构
    ------
    ``parent_id`` 自引用实现**邻接表**（Adjacency List）：无论三层还是十层，
    都在同一张表里深度嵌套。约定两条铁律（校验在服务层，见
    ``domain/hierarchy``）：

    * **父科目只是一个虚拟聚合文件夹，自身不装钱** —— 流水一律挂在叶子上，
      父科目的余额永远是子树之和（``domain/hierarchy.rollup_balances``）；
    * **同一棵树内 ``nature`` 必须一致** —— 餐饮不能长在资产树上。

    由此推出一条容易被漏掉、漏了还不报错的口径：
    **凡是「汇总」的场合（净资产 / 统计分组 / 试算平衡）都必须按叶子口径聚合**，
    否则「资产 → 流动资产 → 银行卡 → 招行」这条链会把同一笔钱数四遍。
    """

    __tablename__ = "accounts"

    id: Mapped[str] = StrId("a_")
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    #: 科目编码（企业账本用，如 1001 / 1002 / 1122）。个人账本恒为空串。
    #: 企业账本里同一账本内编码唯一，用于凭证录入时的科目检索与展示。
    code: Mapped[str] = mapped_column(String(32), nullable=False, default="", index=True)
    #: 【维度一】财务元类别：决定数学口径（净资产怎么算），见类文档
    nature: Mapped[str] = mapped_column(String(16), nullable=False, default="asset", index=True)
    #: 【维度二】业务子类型：服务层分支用，不参与负债判定；收支科目为 "none"
    type: Mapped[str] = mapped_column(String(16), nullable=False, default="debit")
    #: 【维度三】扩展元数据：JSON，UI 展现与各子类型专属字段
    meta_data: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=dict)
    #: 系统自动科目（汇兑损益 / 期初权益 / 结转损益），不面向用户列表
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: 邻接表的父指针，NULL = 根节点
    #:
    #: ⚠️ ``index=True`` 是**必需**的，不是优化：按父查子是渲染科目树最频繁的
    #: 查询（折叠树 / 下拉都要先按 parent_id 分组）。这条索引以前只存在于
    #: 手写迁移表 ``LIGHT_INDEXES`` 里，新库走 ``create_all()`` 从来没建过 ——
    #: 即「老库有、新库没有」的不一致。改用 Alembic 后模型就是唯一真相源，
    #: 不在模型里声明就会在 baseline 里漏掉。
    parent_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    #: 同级排序（同 parent_id 内升序，缺省按 name 兜底）
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(24), nullable=False, default="CNY")
    group_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("account_groups.id", ondelete="SET NULL"), nullable=True
    )
    initial_balance_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    icon: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: 账单周期起始日 1-28（28 兜底避免 2 月越界）
    cycle_start_day: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    #: 账单周期结束日 1-31；小于起始日表示跨月
    cycle_end_day: Mapped[int] = mapped_column(Integer, nullable=False, default=31)

    group: Mapped["AccountGroup | None"] = relationship(back_populates="accounts")


# ------------------------------------------------------------------
# 标签
# ------------------------------------------------------------------
class Tag(Base, UserLedgerScopeMixin):
    __tablename__ = "tags"

    id: Mapped[str] = StrId("t_")
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    color: Mapped[str] = mapped_column(String(16), nullable=False, default="#737b95")


# ------------------------------------------------------------------
# 交易对象
# ------------------------------------------------------------------
class Party(Base, UserLedgerScopeMixin):
    __tablename__ = "parties"

    id: Mapped[str] = StrId("p_")
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="商户")

    tags: Mapped[list[Tag]] = relationship(secondary=party_tags, lazy="selectin")


# ------------------------------------------------------------------
# 交易流水
# ------------------------------------------------------------------
class Transaction(TimestampMixin, UserLedgerScopeMixin, Base):
    __tablename__ = "transactions"

    id: Mapped[str] = StrId("t_")
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    #: 可选的**当天时刻**（``HH:MM``）。与 ``date`` 拆成两列而不是合成 DateTime：
    #: 流水按日期分组 / 筛选 / 结账全用 ``date``，时刻只是「同一笔账更精确发生在
    #: 几点」的补充信息，留空 = 不记时刻。与 Todo.due_time 同一形状。
    time: Mapped[dt.time | None] = mapped_column(Time, nullable=True)
    #: expense | income | transfer | exchange | buy | sell
    type: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    to_account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    #: 原币金额（最小单位）
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 转入金额（最小单位），换汇 / 跨币种转账时用于记录目标币种金额
    to_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(24), nullable=False, default="CNY")
    #: 结算汇率（原币 → 本位币，微单位 ×1e6）
    rate_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1_000_000)
    #: 本位币金额（最小单位），落库时按结算汇率折算
    base_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 证券数量（份 / 股），缩放 1e8；货币流水恒为 0
    qty_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 成交单价（元 / 份，本位币），缩放 1e6；货币流水恒为 0
    price_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: **标的类型**（「统一标的」的必然结果：一笔流水就是「动了某个类型的标的」）。
    #: 现金类变动（收入 / 支出 / 转账 / 兑换）恒为 ``currency``（界面显示「现金」）；
    #: 买入 / 卖出则记下那只标的的类型（股票 / 基金 / 债券 / 期货 …）。
    #: 之所以冗余在流水上而不是每次回查 ``currencies.kind``：标的的类型可以被改，
    #: 而流水应当记住**当时那一笔是什么类型**，否则改一次标的类型就会把历史流水的
    #: 归类一起改写（导出 / 统计都会跟着变）。
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="currency")
    #: **标的代码**（buy / sell 专用，其余类型恒为空串）。
    #: 买入 / 卖出只记「买了哪个标的」，不记「哪个证券账户」——
    #: 承载数量与成本的那个持仓科目由后端按本字段自动维护
    #: （``services.ledger._resolve_instrument_account``），
    #: 因此改标的类型 / 改名都不会让流水指向一个用户看不见、也改不动的账户。
    instrument: Mapped[str] = mapped_column(String(24), nullable=False, default="")
    # 🚨 分类列必须与 ``Account.id`` 等宽（32）。「分类 = 账户」之后这里存的就是
    # 账户主键，而播种时会把主键加域成 ``<base>__<scope>``（``exp_food_lunch`` →
    # 27 字符）。停在 24 的后果不是截断而是**直接 422**：`exp_food_lunch__l_xxxxxxxxx`
    # 长 29 > 24，于是「记一笔带分类的支出」被契约层挡下，示例账本自己都走不通。
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="other")
    party_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("parties.id", ondelete="SET NULL"), nullable=True
    )
    #: 转账的**往来类型**（仅 ``type="transfer"`` 有意义，其余类型恒 ``internal``）：
    #: internal 内转 | loan 借款 | repay 还款 | advance 垫付 |
    #: reimburse 报销 | collect 收款 | prepay 预付。
    #:
    #: 内转之外的取值都表示这笔钱往来于「我」与 ``party_id`` 指向的**交易对象**
    #: 之间 —— 方向由用户摆的账户决定（借入 = 转出腿放在应付类科目上），
    #: 交易对象的应收 / 应付余额由后续专门的往来管理模块按「类型 + 对象 + 账户」
    #: 聚合出来，这里只负责把口径记全。默认 ``internal``：老库升级时存量行
    #: 一律落在「内转」上，与升级前行为完全一致（该列对非转账流水无意义，
    #: 也归一到 ``internal``，序列化时统一下发，前端只在转账页签读它）。
    transfer_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="internal"
    )
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    installment_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("installments.id", ondelete="SET NULL"), nullable=True
    )
    recurring_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("recurring_plans.id", ondelete="SET NULL"), nullable=True
    )
    #: 收入分摊计划（仅 ``share_receipt`` / ``share_release`` / ``share_refund``
    #: 三类流水非空）。存在理由与 ``recurring_id`` / ``installment_id`` 同源：
    #: 「这一期摊销执行了没有」只能靠流水的 ``period_index`` 反查，
    #: 前提是能一眼认出「这几笔流水属于同一个分摊计划」。
    #: ``ondelete=SET NULL``：计划被删除后流水**保留**（账已经发生了），
    #: 只是失去归属 —— 与 ``installment_id`` 同样的取舍。
    income_share_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("income_shares.id", ondelete="SET NULL"), nullable=True
    )
    period_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: 分期记账的**腿**：principal 本金腿 | fee 利息腿 | NULL（非分期流水）。
    #: 存在的唯一理由是「按实际已还金额重算后续期」需要还原某期的真实本金与
    #: 利息：分期记账会把一期拆成两条流水，光看金额或分类都认不出哪条是利息
    #: （分类可被用户改、金额会因银行口径差几分钱），所以在源头打标，
    #: 服务层才能 ``group by period_index`` 后准确聚合，而不是去猜。
    installment_leg: Mapped[str | None] = mapped_column(String(8), nullable=True)
    #: 软删除时间戳（NULL = 正常；非 NULL = 已进回收站，所有读取路径都必须过滤掉）
    deleted_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )
    #: 逐笔核对时间戳（NULL = 未核对）。**纯对账元数据，不参与任何金额计算**：
    #: 它只回答「这一笔已经和银行 / 平台账单逐笔核对过」，因此不需要
    #: ``assert_period_open``，也不会触发分录重建。
    reconciled_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)

    tags: Mapped[list[Tag]] = relationship(secondary=transaction_tags, lazy="selectin")

    __table_args__ = (
        Index("ix_transactions_account_date", "account_id", "date"),
        Index("ix_transactions_installment", "installment_id"),
        Index("ix_transactions_recurring", "recurring_id"),
        Index("ix_transactions_income_share", "income_share_id"),
    )


class VoucherLine(UserLedgerScopeMixin, Base):
    """借贷记账凭证的**分录行**（``type="voucher"`` 流水的子表）。

    企业账本的「记一笔」是借贷记账凭证：记账人直接指定 N 借 M 贷，
    不经过「消费 / 收入」那种业务化封装。承载方式沿用收入分摊的先例 ——
    **流水是唯一真相源**：凭证头 = 一条 ``type="voucher"`` 的 ``transactions``
    行（``amount_minor`` 记借贷合计、``account_id``/``to_account_id`` 恒空），
    各借贷腿存在本表；会计分录（``journal_*``）仍由 ``rebuild_journal``
    全量派生，凭证行只是它的**输入**之一。

    为什么不直接写 ``journal_entries``：分录是**派生物**，任何改变流水 /
    账户 / 币种 / 结账的写操作都会全量重建它 —— 直接写会被下一次重建
    静默抹掉。凭证行是业务数据，必须与流水同寿命。
    """
    __tablename__ = "voucher_lines"

    id: Mapped[str] = StrId("vl_")
    #: 所属流水（``type="voucher"``）。流水软删进回收站 ⇒ 凭证行**保留**
    #: （账已发生），只是随流水被列表过滤掉；硬删时级联。
    transaction_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("transactions.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    #: 行序（1 起，同凭证内稳定）
    line_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    #: 会计科目
    account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    #: debit | credit
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    #: 摘要（行级，会计凭证每行有自己的说明）
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: 原币金额（最小单位）与币种
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(24), nullable=False, default="CNY")
    #: 结算汇率（原币 → 本位币，微单位）
    rate_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1_000_000)
    #: 本位币金额（最小单位，恒正 —— 方向由 ``direction`` 表达）
    base_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


# ------------------------------------------------------------------
# 对账记录
# ------------------------------------------------------------------
class Reconciliation(TimestampMixin, UserLedgerScopeMixin, Base):
    __tablename__ = "reconciliations"

    id: Mapped[str] = StrId("r_")
    account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=True
    )
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    statement_balance_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    system_balance_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    diff_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: balanced | diff | adjusted
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="balanced")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


# ------------------------------------------------------------------
# 分期付款计划
# ------------------------------------------------------------------
class Installment(TimestampMixin, UserLedgerScopeMixin, Base):
    __tablename__ = "installments"

    id: Mapped[str] = StrId("inst_")
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    party_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("parties.id", ondelete="SET NULL"), nullable=True
    )
    account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    total_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(24), nullable=False, default="CNY")
    periods: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    paid_periods: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    start_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    #: monthly | biweekly | quarterly
    interval: Mapped[str] = mapped_column(String(12), nullable=False, default="monthly")
    #: 手续费率，缩放 1e6
    #: flat（均摊）语义下是「全程总费率」；贷款类还款方式下是「年利率」。
    fee_rate_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 还款方式：flat 均摊 | equal_payment 等额本息 | equal_principal 等额本金
    #: | interest_first 先息后本。老库默认 flat，行为与升级前完全一致。
    repay_method: Mapped[str] = mapped_column(String(16), nullable=False, default="flat")
    #: 利息记账分类（科目 id）。为空时利息并入 ``category`` 记在同一笔流水；
    #: 非空且当期有利息时，利息拆成独立流水挂这个分类（如「房贷利息」）。
    interest_category: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    #: 计息基准：monthly（年利率 ÷ 期数，默认）| 360 | 365（按日计息）。
    #: 不同银行的报价口径确实不同（360 天 / 365 天 / 折月），把它做成**计划级
    #: 属性**而不是逐期修正：基准日改的是**利率本身**，影响每一期；反之用户
    #: 改某一期实际还款额只改「剩余本金」，只影响后续期（见 services/plans.py
    #: 的 plan_rows）。两者混在一起会让「已记账期」与「计划期」互相污染。
    #: 等额本息强制 monthly —— 它的月供是合同约定固定额，与基准日无关。
    day_count_basis: Mapped[str] = mapped_column(String(8), nullable=False, default="monthly")
    # 🚨 分类列必须与 ``Account.id`` 等宽（32）。「分类 = 账户」之后这里存的就是
    # 账户主键，而播种时会把主键加域成 ``<base>__<scope>``（``exp_food_lunch`` →
    # 27 字符）。停在 24 的后果不是截断而是**直接 422**：`exp_food_lunch__l_xxxxxxxxx`
    # 长 29 > 24，于是「记一笔带分类的支出」被契约层挡下，示例账本自己都走不通。
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="other")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: active | done
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active")
    #: payment（分期付款） | depreciation（折旧摊销）
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="payment")
    #: 折旧对应的备抵科目 id（仅 kind=depreciation 时使用）
    contra_account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )

    # ── 口径校准与单期覆盖（2026-10-10）──────────────────────────────
    # 银行的报价口径（360/365 天、促销利率、月供取整到元）与合同条款之间的差异
    # **无法靠改合同字段表达**：改 fee_rate_micro 等于「换了一份合同」，
    # 于是「合同写的是多少」被永久抹掉，再也无法回答「程序和合同差在哪」。
    #
    # 所以把「用合同值推算，还是用实测值推算」单独存一份**可撤销**的推算参数：
    # 合同条款保持不可被记账污染，而这三列随时可清空、一键还原成合同口径。
    # 全为 NULL = 未校准 ⇒ 排期纯按合同推算（与升级前逐字等价，老库无此三列）。
    #
    #: 校准后的**有效年利率**（×1e6）。贷款类还款方式用它替代合同利率推算未还期；
    #: NULL = 沿用合同的 ``fee_rate_micro``。
    calib_rate_micro: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    #: 每期**固定**费用（分）：与余额无关的一次性项（每期服务费、首期手续费…）。
    #: 拟合残差呈同号时才启用，见 ``domain/plans.py::fit_schedule``。
    calib_fixed_fee_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    #: 校准后的**每期应还额**（分）。只有等额本息需要：它的月供是独立于利率的
    #: 第二个未知量，只解利率的话本金腿会整体错位而总额看着「差不多」。
    calib_payment_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    #: 均摊类的**每期手续费**（分）。均摊的手续费按总额比例、与余额无关，
    #: 所以它压根不参与「按剩余本金重算」，只能整期取值 —— 与前两列不是一回事。
    calib_per_fee_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    #: 单期**手填覆盖**：``{"3": {"principalMinor": 100000, "feeMinor": 1234}}``。
    #: 键是期号（字符串，因为 JSON 对象的键只能是字符串），值里的 ``None`` 表示
    #: 「这一腿沿用推算值」，所以可以只覆盖本金或只覆盖利息。
    #:
    #: 🚨 刻意**不开新表**：覆盖值没有独立于计划的生命周期、也从不单独查询 ——
    #: 它就是计划的一个稀疏值对象（与 ``todo_rules.params`` / ``accounts.meta_data``
    #: 同一类东西）。开一张表会把「数据表 28 / 仓储 24」等一串文档计数断言
    #: 全部带偏（``tests/check_doc_counts.py`` 有 299 项），代价远大于收益。
    period_overrides: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=dict)

    tags: Mapped[list[Tag]] = relationship(secondary=installment_tags, lazy="selectin")


class RecurringPlan(TimestampMixin, UserLedgerScopeMixin, Base):
    """定期交易计划。

    **不复用 ``installments``**：那张表的 ``total_amount_minor`` / ``periods`` /
    ``paid_periods`` 语义是「总额均摊进度」，定期交易没有总额、每期金额固定；
    复用会让 ``kind`` 承担过多语义分派。

    设计文档：``docs/模块/定期交易模块.md``
    """

    __tablename__ = "recurring_plans"

    id: Mapped[str] = StrId("rec_")
    name: Mapped[str] = mapped_column(String(64), nullable=False)

    # ── 交易类型与记账腿 ──
    #: expense | income | transfer
    tx_type: Mapped[str] = mapped_column(String(12), nullable=False, default="expense")
    #: 支出 / 收入的对方账户；转账的转出账户
    account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    #: 转账的转入账户（仅 ``tx_type == "transfer"`` 时有意义）
    to_account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )

    # ── 金额 ──
    #: 每期固定金额（最小单位）。**没有「总额」概念**，每期金额就是执行金额。
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(24), nullable=False, default="CNY")

    # ── 排期 ──
    #: monthly | biweekly | quarterly | weekly | yearly
    #: （weekly / yearly 由 Phase 1 在 ``domain/plans.py`` 新增）
    interval: Mapped[str] = mapped_column(String(12), nullable=False, default="monthly")
    start_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    #: 下次执行日 —— 排期引擎（``domain.plans.calculate_next_date``）推算，调度器据此判到期
    next_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    #: 总期数；**0 = 无限期**，直到用户手动停用
    periods: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    executed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: 上次执行日（NULL = 从未执行过）
    last_executed_at: Mapped[dt.date | None] = mapped_column(Date, nullable=True)

    # ── 记账属性 ──
    #: 🚨 与 ``Transaction.category`` / ``Installment.category`` 同列，**必须等宽 32**：
    #: 「分类 = 账户」之后这里存的是账户主键，播种时会加域成 ``<base>__<scope>``。
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="other")
    party_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("parties.id", ondelete="SET NULL"), nullable=True
    )
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")

    # ── 状态 ──
    #: active（到期自动执行）| paused（不自动执行，可手动触发）| done（已完成）
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active")

    tags: Mapped[list[Tag]] = relationship(secondary=recurring_tags, lazy="selectin")


# ------------------------------------------------------------------
# 收入分摊计划（一次性收款、按期摊销确认收入）
# ------------------------------------------------------------------
class IncomeShare(TimestampMixin, UserLedgerScopeMixin, Base):
    """收入分摊计划（一次性收款 → 按月摊销确认为收入）。

    业务形态：客户一次性付清一年期服务费（1200元 / 12 期），收款时**不确认收入**，
    先挂成合同负债；此后每期把等额部分从合同负债转入收入科目::

        收款日   借银行存款 1200 / 贷合同负债 1200
        第 i 期借 合同负债 100  / 贷主营业务收入 100

    为什么**不复用** ``installments`` / ``recurring_plans``
    ---------------------------------------------------
    那两张表一张是「总额含手续费、每期金额要按还款方式算」（分期），
    一张是「没有总额、每期固定金额」（定期交易）。收入分摊是第三种形态：
    **总额一次确定 + 每期等额结转 + 走合同负债过渡**，三者的算式与状态机都不同。
    复用任一张都意味着给 ``kind`` / ``tx_type`` 再加一个分支，然后在那个分支里
    有一半字段用不上 —— 这是本项目反复吃亏的那种「看起来省了一行」的复用。

    「哪几期已执行」**刻意不落库**
    --------------------------
    它由 ``transactions`` 里本计划的 ``share_release`` 流水的 ``period_index``
    反查得出（与分期 / 定期交易同一套做法）。落一个 ``executed_count`` 当真相源，
    就等于让「流水说执行了 5 期、计划说执行了 4 期」这种不一致有了发生的地方；
    而它唯一的用途（汇总已确认收入）本来就能从流水算出来。
    """

    __tablename__ = "income_shares"

    id: Mapped[str] = StrId("is_")
    #: 客户名称 / 业务摘要（凭证摘要优先用它，见 domain.double_entry.entry_summary）
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    party_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("parties.id", ondelete="SET NULL"), nullable=True
    )

    # ── 金额与币种 ──
    #: 一次性收取的总额（最小单位）。各期之和**严格等于**它，
    #: 末期一次性吃掉除不尽的余数（见 domain/amortization.py）。
    total_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(24), nullable=False, default="CNY")

    # ── 三个科目（分录的两条腿 + 过渡科目）──
    #: 收款账户（借方腿）。必须是**资产类叶子**科目。
    account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    #: 合同负债科目（收款时贷方、每期摊销时借方）。必须是**负债类叶子**。
    liability_account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    #: 目标收入科目（每期摊销的贷方腿）。必须是**收入类叶子**。
    income_account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )

    # ── 排期 ──
    #: monthly | biweekly | quarterly（日期推进复用 domain/plans 的排期引擎）
    interval: Mapped[str] = mapped_column(String(12), nullable=False, default="monthly")
    #: **第 1 期**的分摊日（= 用户填的「开始分摊日期」）。
    #: 收款日是另一天（:attr:`received_at`），两者刻意分开：合同可以写
    #: 「1 月 1 日起租、1 月 5 日付款」，把两者合成一个字段就没法表达。
    start_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    periods: Mapped[int] = mapped_column(Integer, nullable=False, default=12)

    # ── 收款 ──
    #: 收款日（创建计划当天）。计划一建就生成收款凭证，所以它是**已发生的事实**，
    #: 不是「计划中的日期」—— 用户若填了历史日期，往前补记时要用它。
    received_at: Mapped[dt.date] = mapped_column(Date, nullable=False)
    #: 收款流水 id。**冗余**存一份：详情页要直接显示「收款凭证编号」，
    #: 而凭证号要在分录里按 ``source_id`` 反查 —— 存下这个 id 就一次命中。
    receipt_tx_id: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # ── 状态 ──
    #: active（分摊中）| done（已摊完）| terminated（提前终止，剩余期次作废）
    #: ⚠️ 没有 paused：业务上「暂停摊销」要么改成终止（清掉剩余负债）、
    #: 要么把 ``start_date`` 往后挪，都不是「下个月继续」这种中性状态。
    #: 硬塞一个 paused 只会让「暂停期间该不该计收入」变成一个没人回答的问题。
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    #: 终止时间（仅 status=terminated 时有值）
    terminated_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


# ------------------------------------------------------------------
# 会计分录（复式记账框架）
# ------------------------------------------------------------------
class JournalEntry(TimestampMixin, UserLedgerScopeMixin, Base):
    """一笔业务对应的凭证头（借贷平衡的根）。"""

    __tablename__ = "journal_entries"

    id: Mapped[str] = StrId("j_")
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    #: 业务单据来源类型：transaction | initial | reconcile
    source_type: Mapped[str] = mapped_column(String(16), nullable=False, default="transaction")
    #: 业务单据 id（如 transactions.id），用于级联删除
    source_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")

    lines: Mapped[list["JournalLine"]] = relationship(
        back_populates="entry", cascade="all, delete-orphan", lazy="selectin"
    )


class JournalLine(Base, UserLedgerScopeMixin):
    """凭证分录行：一行 = 借或贷一个科目，携带原币与折本位币两个金额维度。"""

    __tablename__ = "journal_lines"

    id: Mapped[str] = StrId("l_")
    entry_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("journal_entries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: 会计科目
    account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    #: debit | credit
    direction: Mapped[str] = mapped_column(String(8), nullable=False, default="debit")
    #: 原币（该行的记账币种）
    currency: Mapped[str] = mapped_column(String(24), nullable=False, default="CNY")
    #: 原币金额（最小单位，恒为正数，方向由 direction 表达）
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 折本位币金额（最小单位，带符号：借为正、贷为负，凭证内求和应≈0）
    base_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 该行使用的汇率（微单位 ×1e6）
    rate_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1_000_000)
    #: 分类（费用 / 收入明细，透传 transaction.category）
    #: 宽度同 ``Transaction.category``（= ``Account.id`` 宽度），理由见那里。
    category: Mapped[str] = mapped_column(String(32), nullable=True)

    entry: Mapped["JournalEntry"] = relationship(back_populates="lines")

    __table_args__ = (Index("ix_journal_lines_entry", "entry_id"),)


# ------------------------------------------------------------------
# 月末结账
# ------------------------------------------------------------------
class PeriodClosing(TimestampMixin, Base):
    """已结账的会计期间（``YYYY-MM``）。

    结账做两件事，缺一不可：

    1. **封存期间**：该期间内的流水不能再新增 / 修改 / 删除 / 恢复
       （守卫在 ``services/closing.assert_period_open``）；
    2. **结转损益**：把收入汇总 / 费用汇总 / 汇兑损益的余额结转到
       ``gl_closing``（结转损益）权益科目。

    第 2 条**不在本表里存金额**：分录是 ``transactions`` 的全量派生物
    （``journaling.rebuild_journal``），结转金额由 ``domain/closing`` 按同一批
    数据重新算出。存一份快照就会变成第二个真相源，反结账 / 改账后必然分叉。
    本行因此只记录「这个期间被结过账」这个事实与备注。
    """

    __tablename__ = "period_closings"

    #: 会计期间，``YYYY-MM``（自然月）。主键即期间，天然去重
    period: Mapped[str] = mapped_column(String(7), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"), nullable=False, index=True)
    ledger_id: Mapped[str] = mapped_column(String(32), ForeignKey("ledgers.id", ondelete="CASCADE"), nullable=False, primary_key=True, index=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


# ------------------------------------------------------------------
# 增量重算的边界快照
# ------------------------------------------------------------------
class RecomputeCheckpoint(TimestampMixin, Base):
    """增量重算的**边界快照**（可再生的派生缓存，不是第二真相源）。

    一行 = 某个账本某个期间**期末**的累计状态，供重算自该期间之后恢复时使用
    （见 ``docs/架构/system-architecture.md`` §5.1 / §11.1）。没有它，「从 6 月开始重算」
    在数学上不成立 —— 中间期间的结果依赖它之前全部期间的累计量。

    为什么它不会变成第二个真相源（与 ``PeriodClosing`` 同一哲学）：

    * **可丢弃**：删光全部快照，系统仍能用 ``GLOBAL`` 算出完全正确的结果，只是慢；
    * **可验证**：``fingerprint`` + ``alg_version`` + ``watermark`` 三者不匹配即作废；
    * **只加速不权威**：读取路径的最终金额只来自 ``journal_*``，快照只在重算内部使用。

    ``payload`` / ``watermark`` 是 JSON 文本，金额一律**最小单位整数**
    （``_minor`` 口径），不得出现浮点。
    """

    __tablename__ = "recompute_checkpoints"

    id: Mapped[str] = mapped_column(String(32), nullable=False, default=lambda: new_id("ck_"))
    #: 行级隔离；与 ``ledger_id`` / ``period`` 一起构成主键（天然去重）
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id"), primary_key=True, nullable=False, index=True
    )
    #: 账本级隔离（删账本时连带清掉快照）
    ledger_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("ledgers.id", ondelete="CASCADE"),
        primary_key=True, nullable=False, index=True,
    )
    #: 边界期间（该期**期末**），``YYYY-MM``
    period: Mapped[str] = mapped_column(String(7), primary_key=True)
    #: 重算算法版本；纯函数逻辑变更即全部失效
    alg_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    #: 口径指纹（sha256 hex）：基准币种 / 成本结转方法 / 科目集合 / 汇率数据
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: 截至该期期末的已结账期间集合（JSON 数组）
    watermark: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    #: 累计状态（JSON 对象）：``lots`` / ``pendingPnl`` / ``balances``
    payload: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


# ------------------------------------------------------------------
# 每日汇率中间价
# ------------------------------------------------------------------
class FxRate(Base):
    """每日汇率中间价（1 单位外币 = rate 单位本位币，微单位 ×1e6）。

    作为「结算汇率」默认数据源；后续可通过接口批量导入每日中间价。
    ``currency`` 在「统一标的」之后同样是**标的代码**：证券的日价也落这张表，
    所以列宽跟 ``Currency.code`` 一样是 24（见那边的说明）。
    """

    __tablename__ = "fx_rates"

    id: Mapped[str] = StrId("fx_")
    currency: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    rate_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1_000_000)

    __table_args__ = (Index("uq_fx_rates_currency_date", "currency", "date", unique=True),)

# ------------------------------------------------------------------
# 待办任务与通知（todo 模块）
# ------------------------------------------------------------------
class Todo(TimestampMixin, UserLedgerScopeMixin, Base):
    """待办任务。手动创建与规则派生统一存储，source 字段区分来源。

    模块说明：``docs/模块/待办提醒模块.md`` §3.1
    """

    __tablename__ = "todos"

    id: Mapped[str] = StrId("todo_")

    # ── 内容 ──
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    #: 1=紧急 2=普通 3=低
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: 到期日（手动任务可设；派生任务由规则决定，时间类有值，阈值/频次类为 NULL）
    due_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    #: 到期时刻（**当天几点**，精确到分钟）。可空 —— 用户不填就是「当天 09:00」，
    #: 由服务层兜底（见 ``modules/todo/services/notify.py::effective_remind_at``）。
    #: 与 ``due_date`` 拆成两列而不是合成一个 DateTime，是因为「今天该做、但不必掐点」
    #: 是常态：只填日期时前端就是一个纯日期控件，不该被逼着选一个时间。
    due_time: Mapped[dt.time | None] = mapped_column(Time, nullable=True)
    #: 已提醒时刻 —— 到期通知的**幂等标记**。发过通知就写上，重扫时据此跳过。
    #: ⚠️ 不要用「notifications 表里有没有同标题记录」来判重（那是 2026-10-07
    #: 修复前的做法）：用户改标题后同一条任务会被重复提醒，而两个不同任务
    #: 共用标题又会被误判成「已提醒」而漏发。
    reminded_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)

    # ── 来源 ──
    #: manual=手动创建 | rule=规则派生
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="manual")
    #: 派生任务的来源规则 ID（source="manual" 时为 NULL）
    source_rule_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    #: 派生任务的去重键（source="manual" 时为 NULL）
    dedup_key: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)

    # ── 关联实体（「立即处理」按钮跳转目标）──
    #: account | category | installment | recurring | closing | none
    ref_type: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    ref_id: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # ── 状态 ──
    #: open=待处理 | done=已完成 | cancelled=已取消
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open")
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class Notification(TimestampMixin, UserLedgerScopeMixin, Base):
    """站内信通知。任务创建 / 到期时产生，用户在通知列表查看。

    第一期只有站内信一种通道，不引入 channel 字段。
    后置邮件 / Web Push 时再加 channel 列做区分。
    """

    __tablename__ = "notifications"

    id: Mapped[str] = StrId("ntf_")

    #: 关联任务
    todo_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("todos.id", ondelete="CASCADE"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")

    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    read_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)

class TodoRule(TimestampMixin, UserLedgerScopeMixin, Base):
    """用户自定义的派生规则——条件满足时自动生成 todo 任务。

    三类条件（threshold / frequency / schedule）由 ``condition_type`` 判别，
    各类专属参数存 ``params`` JSON。派生任务模板存 ``template`` JSON。
    """

    __tablename__ = "todo_rules"

    id: Mapped[str] = StrId("tr_")
    name: Mapped[str] = mapped_column(String(64), nullable=False)

    # ── 条件 ──
    #: threshold | frequency | schedule（判别符，决定 params 的结构）
    condition_type: Mapped[str] = mapped_column(String(12), nullable=False)
    #: 各类型的专属参数（JSON，结构见 docs/模块/待办提醒模块.md §5）
    params: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    # ── 派生任务模板 ──
    #: title 模板（含占位符）+ 优先级。action 跳转目标由 condition_type 自动推导
    template: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    # ── 状态 ──
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: 上次评估时间（调度器每次扫描后刷新，用于节流）
    last_evaluated_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)

# ------------------------------------------------------------------
# 附件（系统基础设施 · 对象存储）
# ------------------------------------------------------------------
class Attachment(TimestampMixin, Base):
    """附件元数据登记。

    红线 1：文件流**绝不**经过 FastAPI 后端中转。流程是
    「后端签发上传指令 → 前端直传网盘 → 后端登记元数据」，
    本表只存元数据，不存文件内容。

    红线 2：附件机制属于系统基础设施，下沉到核心层
    （``app/services/attachments.py``），不写进 ``app/modules/``。

    红线 3：表结构 Vendor-agnostic —— ``provider`` 记录实际存储引擎
    （``webdav`` / ``local`` / ``s3`` / ``minio`` …），``file_key`` 是
    外部网盘返回的唯一文件 ID 或 Object Key。切换存储商只需换一个
    ``StorageProvider`` 实现，本表结构不动。

    多态关联
    --------
    ``ref_type`` + ``ref_id`` 实现多态关联：一笔流水、一个待办、一张
    单据都可以挂附件。不建外键约束 —— 多态关联无法用单一外键表达，
    存在性校验由服务层按 ``ref_type`` 分派到对应仓储完成。
    """

    __tablename__ = "attachments"

    id: Mapped[str] = StrId("att_")
    user_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("users.id"), nullable=True, index=True
    )
    ledger_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("ledgers.id", ondelete="CASCADE"), nullable=True, index=True
    )
    #: 预留企业级多租户隔离字段。第一期个人记账不启用（恒为 NULL），
    #: 企业版启用后按它过滤。**不建外键**：tenant 表尚未存在，建了反而
    #: 让个人版的建表迁移失败。
    tenant_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)

    # ── 外部存储定位 ──
    #: 外部网盘返回的唯一文件 ID 或 Object Key。由前端直传成功后带回，
    #: 后端不参与生成 —— 这样换存储商时历史附件的 key 仍有效（只要迁移过去）。
    file_key: Mapped[str] = mapped_column(String(255), nullable=False)
    #: 记录存储引擎（``webdav`` / ``local`` / ``s3`` / ``minio``）。
    #: 与 ``core/config.py::Settings.storage_engine`` 的关系：配置项决定**新上传**
    #: 走哪个 provider，本字段记录**这一条**当初用了哪个 —— 两者可以不同
    #: （切了存储商之后老附件仍指向原来的 provider）。
    provider: Mapped[str] = mapped_column(String(32), nullable=False)

    # ── 文件元数据 ──
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False, default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: 内容摘要（SHA-256 hex，64 字符）—— **附件去重**的判据。上传时由
    #: ``upload_and_bind`` 计算；命中同用户已有摘要时**跳过落盘**、新记录
    #: 直接指向已有 ``file_key``（多对一：多条附件记录共享一个物理文件）。
    #: 可空：2026-10-10 之前落库的存量附件没有摘要，由回填脚本补齐
    #: （``backend/backfill_attachment_sha256.py``）；NULL 行不参与去重。
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # ── 多态关联 ──
    #: 关联的业务实体类型：``transaction`` / ``todo`` / ``installment`` …
    ref_type: Mapped[str] = mapped_column(String(32), nullable=False, default="transaction")
    #: 关联的业务实体 ID。不建外键（多态关联无法用单一外键表达）。
    ref_id: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 🚨 **可选**的附件分组：NULL = 未分类。本字段**只有资产模块在用**
    #: （合同 / 发票 / 保单各归一档，见 ``asset_albums`` 表），其余 ref_type
    #: （流水 / 待办 / 衣柜…）恒为 NULL。
    #:
    #: 之所以敢让核心表挂一个模块语义的字段：``album_id`` 在这里**只是纯数据**。
    #: 核心附件层不认识 ``asset_albums``、也不校验它（``setup.cfg`` 的
    #: ``core-no-modules`` 禁止 ``app.services`` import ``app.modules``）。
    #: 于是「挂了别人的 album_id」最多是个无效标签 —— 读取时按「同一 ``ref_id``
    #: 下、且属于该资产的分组」匹配，匹配不上的自动当未分类，不会泄露任何东西。
    #: 这比在核心层加一次跨模块校验便宜得多，代价只是「分组归属由资产侧保证」。
    #:
    #: 建了索引：删分组要把该组附件整体回落成未分类（``album_id=NULL``），
    #: 那是一条 ``WHERE album_id=...`` 的批量 UPDATE，走不上 ``ix_attachments_ref``。
    album_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)

    # ── 软删除 ──
    #: NULL = 正常；非 NULL = 已删除。``AttachmentRepository.scope()`` 默认过滤。
    deleted_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )

    __table_args__ = (
        #: 按「业务实体 + 是否删除」查附件是最频繁的查询
        Index("ix_attachments_ref", "ref_type", "ref_id"),
        #: 上传去重查询（``find_by_sha256``）：同用户下按摘要找已有文件。
        #: 刻意**非唯一** —— 并发上传同一文件时唯一索引会被 NULL user_id
        #: （老数据）绕过，形同虚设；竞态的最坏结果只是少省一份空间，
        #: 与去重之前的行为一致，不值得为此引入约束冲突的分支处理。
        Index("ix_attachments_user_sha256", "user_id", "sha256"),
    )


# ------------------------------------------------------------------
# 电子衣柜（wardrobe 模块）
# ------------------------------------------------------------------
#: 🚨 **这一组表刻意与账本数据完全脱钩**：
#: 不引用 ``accounts`` / ``transactions`` / ``journal_*`` 中的任何一张表，
#: 也没有任何外键指回它们。衣柜的衣物、标签、穿着记录与「钱怎么记的」
#: 是两套独立事实 —— 用户把衣柜模块整个关掉、或干脆不用它，
#: 账本的口径（余额 / 净资产 / 试算平衡）一分钱都不会变。
#:
#: 它保留 ``user_id`` / ``ledger_id`` 两列**只为复用 ``BaseRepository.scope()``
#: 那套行级隔离**（多用户下各看各的衣柜），并不代表衣柜挂在某个账本的账务口径下。
#: ``ledger_id`` 允许为 NULL（老库 / 未迁移用户），此时回退按 ``user_id`` 隔离。
class WardrobeType(TimestampMixin, UserLedgerScopeMixin, Base):
    """衣柜类型目录（T恤 / 衬衫 / 运动鞋 / 项链 …，**用户可自建**）。

    类型挂在**槽位**（``slot``）下：上装下的 T恤 / 衬衫、鞋子下的运动鞋 / 皮鞋、
    配饰下的项链 / 手表……同一用户、同一槽位内重名 400（类型靠名字辨认）。

    **硬删**（与核心 ``Tag`` 一致）：类型不是可恢复实体，删前由服务层校验
    「有没有衣物在用」，在用 ⇒ 400，不会留下悬空 ``type_id``。
    """

    __tablename__ = "wardrobe_types"

    id: Mapped[str] = StrId("wty_")
    name: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 槽位：top=上装 | bottom=下装 | shoes=鞋子 | accessory=配饰（白名单在模块 domain 层）
    slot: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    #: 排序权重（小的在前）
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        Index("ix_wardrobe_types_user_slot", "user_id", "slot"),
    )


class WardrobeItem(TimestampMixin, UserLedgerScopeMixin, Base):
    """一件衣物 = 相册里的一张照片卡片。

    「电子衣柜是相册」：用户在某个槽位（上装 / 下装 / 鞋子 / 配饰）上传一张照片、
    填几个字段，就得到一张卡片 —— **照片跟着卡片走**（走既有附件机制，
    ``ref_type="wardrobe"``），字段（类型 / 材质 / 季节 / 存储位置 / 备注）跟着
    照片走、存在本表。

    类型用 ``type_id`` 单值外键指回 ``wardrobe_types``；季节是**多选**，
    走 ``wardrobe_item_seasons`` 关联表。
    """

    __tablename__ = "wardrobe_items"

    id: Mapped[str] = StrId("wr_")

    # ── 归类 ──
    #: top=上装 | bottom=下装 | shoes=鞋子 | accessory=配饰（白名单在模块 domain 层）。
    #: 服装 = 上装 + 下装 两个槽位；鞋子 / 配饰各自一个槽位。
    slot: Mapped[str] = mapped_column(String(16), nullable=False, default="top", index=True)
    #: 类型（T恤 / 衬衫 / 运动鞋 …）—— ``wardrobe_types.id``。可空：
    #: 类型目录是用户自建的，允许先传照片后补类型。
    type_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("wardrobe_types.id", ondelete="SET NULL"), nullable=True, index=True,
    )

    # ── 字段（跟随照片） ──
    #: 名称（可空 —— 相册卡片可以只有照片 + 类型）
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    #: 材质（纯棉 / 羊毛 / 头层牛皮 …，纯文本）
    material: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: 存储位置（哪个衣柜 / 哪个抽屉 / 哪个防尘袋，纯文本）
    storage_location: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    #: in_use=在穿 | idle=闲置 | retired=已淘汰
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="in_use", index=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")

    # ── 软删除 ──
    #: NULL = 正常；非 NULL = 已删除。``WardrobeItemRepository.scope()`` 默认过滤。
    deleted_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )

    __table_args__ = (
        Index("ix_wardrobe_items_user_slot", "user_id", "slot"),
    )


class WardrobeOutfit(TimestampMixin, UserLedgerScopeMixin, Base):
    """一套搭配 = 上衣 + 下衣 + 鞋子 + 外套 的**固定四位置**。

    四个位置各存一个 ``wardrobe_items.id``（可空 —— 允许先建半套再补）。
    删衣物时服务层会把它在各套搭配里的位置摘掉（置 NULL），不会留下
    指向已删衣物的悬空引用。
    """

    __tablename__ = "wardrobe_outfits"

    id: Mapped[str] = StrId("wo_")

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    #: 上衣（必须是 slot=top 的衣物，服务层校验）
    top_item_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("wardrobe_items.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    #: 下衣（必须是 slot=bottom）
    bottom_item_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("wardrobe_items.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    #: 鞋子（必须是 slot=shoes）
    shoes_item_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("wardrobe_items.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    #: 外套（必须是 slot=coat；2026-10-11 网格陈列法：搭配页右侧一格）
    coat_item_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("wardrobe_items.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")

    #: NULL = 正常；非 NULL = 已删除（与衣物同一模式）。
    deleted_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )


# ------------------------------------------------------------------
# 资产管理（assets 模块）
# ------------------------------------------------------------------
#: 🚨 **这一组表与电子衣柜同款：刻意与账本数据完全脱钩**。
#: 不引用 ``accounts`` / ``transactions`` / ``journal_*`` 中的任何一张表，
#: 也没有任何外键指回它们。汽车 / 房子 / 数码这些「家当」的登记与
#: 「钱怎么记的」是两套独立事实 —— 用户把资产管理模块整个关掉、或干脆不用它，
#: 账本的口径（余额 / 净资产 / 试算平衡）一分钱都不会变。
#:
#: 它保留 ``user_id`` / ``ledger_id`` 两列**只为复用 ``BaseRepository.scope()``
#: 那套行级隔离**（多用户下各看各的资产清单），并不代表资产挂在某个账本的账务口径下。
#: ``ledger_id`` 允许为 NULL（老库 / 未迁移用户），此时回退按 ``user_id`` 隔离。
class AssetCategory(TimestampMixin, UserLedgerScopeMixin, Base):
    """资产分类目录（房产 / 汽车 / 数码 / 家电 …；**用户可自建**）。

    与投资模块的 ``instrument_kinds`` 同一条设计（「类型目录化」）：分类不是写死的
    枚举，而是一张用户可增删改的表 —— 每个人的「家当」类别千差万别，
    写死六类迟早不够用。默认分类只是**首次打开时的种子**（见
    ``modules/assets/domain/catalog.py::DEFAULT_CATEGORIES`` 与
    ``services/categories.py::ensure_default_categories``，幂等）。

    ⚠️ 分类 vs 衣柜标签的关键差别：**一件资产必须属于且仅属于一个分类**
    （``AssetItem.category_id`` 是必填引用列）⇒ 删除仍被引用的分类会**拒绝（400）**，
    而不是像衣柜标签那样「先解关联再删」—— 解关联会让那件资产变成无分类的孤儿。
    """

    __tablename__ = "asset_categories"

    id: Mapped[str] = StrId("ac_")
    #: 分类名（房产 / 汽车 / 数码…）—— **同一用户下同名 400**（分类靠名字辨认）
    name: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 展示用图标（一个 emoji，如 🏠 🚗 💻），前端渲染成小徽章
    icon: Mapped[str] = mapped_column(String(8), nullable=False, default="📦")
    #: 展示用颜色（十六进制，默认中性灰，避免与账务涨跌红绿混淆）
    color: Mapped[str] = mapped_column(String(16), nullable=False, default="#737b95")
    #: 排序权重（小的在前）；默认分类按语义顺序给值
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class AssetItem(TimestampMixin, UserLedgerScopeMixin, Base):
    """一件资产（汽车 / 房子 / 家电 / 数码 / 收藏品 …）。

    🚨 ``price_minor`` 是**购入价**这个资产属性，**不生成任何流水、不进余额 /
    净资产 / 试算平衡** —— 想把它记成一笔支出，用户自己去流水页记，两件事刻意不联动。
    本模块**不做估值 / 折旧**：只记「当初花了多少钱」，当前值多少不在本表口径内。

    附件（照片 / 发票 / 产权证 …）不走本表：走**既有附件机制**
    （``ref_type="asset"``），由 ``services/attachments.py`` 按 ``storage.engine``
    落到云存储默认路径下的 ``资产管理/`` 子目录
    （映射见 ``services/storage_providers.REF_TYPE_FOLDERS``）。
    """

    __tablename__ = "asset_items"

    id: Mapped[str] = StrId("as_")

    # ── 基本属性 ──
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    #: 所属分类（``asset_categories.id``）。**必填** —— 这也是删分类要拒绝的原因。
    #:
    #: 🚨 **刻意不建数据库外键**，与 ``Transaction.category``（存 ``Account.id``）、
    #: ``Todo.ref_id``、``Attachment.ref_id`` 是同一条惯例：引用「用户可编辑的目录实体」
    #: 时用**普通字符串列 + 服务层校验**，而不是 DB 外键。原因是本表**软删除** ——
    #: 删掉一件资产的分类之后，那件资产的**软删行仍在物理表里**并指着旧分类 id；
    #: 一旦加了 ``ForeignKey(ondelete="RESTRICT")``，删分类就会撞 ``FOREIGN KEY
    #: constraint failed``（**实测踩过**：软删一件资产后再删它的分类 ⇒ 500）。
    #: 完整性由服务层两头兜住：写入时 ``_resolve_category_id`` 收敛到当前作用域，
    #: 删除时 ``delete_category`` 在仍有**未删除**资产时拒绝（400）。
    category_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    #: in_use=在用 | idle=闲置 | disposed=已处置（卖出 / 报废 / 送人）
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="in_use", index=True)
    #: 购入日期（可空）
    acquired_at: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    #: 购入价（最小单位整数）。**纯资产属性，不生成任何流水、不进账本口径**。
    price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 存放位置（如「家里」「车库」「老家」），自由文本
    location: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    #: 唯一标识（车牌号 / 序列号 / 产权证号），自由文本
    identifier: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: 🚨 **自定义字段**：``{"品牌": "索尼", "保险到期日": "2027-01-01"}``。
    #:
    #: **为什么是 JSON 列而不是「字段定义表 + 值表」两段式**：用户要的是
    #: 「随便自定义」，那就**不该有字段定义这一步** —— 一旦有了目录，字段就变成
    #: 「要先建好才能填」，自由度立刻被砍一半、还得额外做一套目录管理 UI。
    #: 字段名直接由用户当场起，key 就是字段名本身。
    #:
    #: **这么选的代价（明说，别当没有）**：按某个自定义字段筛选 / 排序 / 聚合做不了
    #: —— JSON 里的 key 没有索引。所以真要「按品牌筛资产」时得改成值表
    #: （``asset_field_values``）+ 一次迁移。当前没有这个需求，于是选简单的那条。
    #:
    #: **取值**：读写都过 ``serializers._fields``（损坏的 JSON 当空 dict，
    #: 不让一行脏数据把整个列表页打挂）；**写入**：服务层 ``_normalize_fields``
    #: 会去掉空值与超长项，避免前端传进来一堆空键把这一列撑成垃圾。
    custom_fields: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: **封面**：`attachments.id`（`ref_type="asset"` 且属于本资产的那一条）。
    #:
    #: 为什么是资产上的一列、而不是附件上的 `is_cover` 布尔：封面是**每件资产唯一**
    #: 的一个位置，放在资产这一侧天然只有一行，「两行同时是封面」这种脏状态
    #: 在结构上就不可能出现（布尔列版本得靠服务层每次写入前清掉旧的，多做一步且会漏）。
    #:
    #: ⚠️ 与 `category_id` 同款：**不建外键**（附件是软删除的，加约束会撞
    #: `FOREIGN KEY constraint failed`）。完整性由服务层兜：写入时校验那条附件
    #: 确实属于本资产（`_resolve_cover_id`）。
    #:
    #: ⚠️ 附件被删时**不做清理**，任它悬空：删除走的是核心层
    #: `services/attachments.py`，而核心层不许 import 模块层。读出来的悬挂引用
    #: 是安全的 —— 列表卡片拿不到那条附件时回退成「第一张图」，界面不会破
    #: （见 `docs/模块/资产管理模块.md` 的「封面」一节）。
    cover_attachment_id: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # ── 软删除 ──
    #: NULL = 正常；非 NULL = 已删除。``AssetItemRepository.scope()`` 默认过滤。
    deleted_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )

    __table_args__ = (
        Index("ix_asset_items_user_category", "user_id", "category_id"),
    )


class AssetTxLink(Base, UserLedgerScopeMixin):
    """资产 ↔ 流水 的**手动关联**（哪几笔流水是这件资产来的）。

    🚨🚨 **本表是「资产与账本彻底脱钩」这条纪律的一个例外，且是有意的** ——
    它只存**两个 id**，不存任何流水字段（金额 / 分类 / 备注一律不复制过来）。

    为什么打破这条纪律：模块原本的硬边界是「一行 SQL 都不碰 ``transactions``」，
    出发点是**数据隔离**（用户原话「这个模块的数据不要和账户数据混在一起」）。
    但「买房那笔支出」和「这套房子」在现实中就是一件事，**不让用户把它们连起来，
    资产页就只是一张办证照片的相册**。所以这里开一个**只读关联**：用户手工指定
    「哪几笔流水属于这件资产」，资产侧只写本表，读流水走
    ``repos.transactions.by_ids``。

    这条纪律**剩下的部分一条没破**：

    * 资产侧**从不写** ``transactions`` / ``journal_*`` —— 关联是「贴标签」，不是记账
    * **不生成任何流水**：登记资产依然不产生任何账务动作（``price_minor`` 口径不变）
    * 流水被删（软删）后，关联行**留着**：链接指向一个查不到的 id，前端显示「流水已删除」，
      而不是把用户的关联记录一起吞掉

    ⚠️ ``asset_id`` / ``tx_id`` **都不建外键**，与 ``asset_items.category_id`` 同款理由：
    两边都是**软删除**的，加了 ``ondelete`` 约束会在对方被删时撞
    ``FOREIGN KEY constraint failed``（该模块实测踩过）。完整性由服务层校验。
    """

    __tablename__ = "asset_tx_links"

    id: Mapped[str] = StrId("atl_")
    #: 关联到哪一件资产
    asset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 关联到哪一笔流水
    tx_id: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 关联时的备注（可选，如「首付款」「第 3 期」）
    note: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    #: 🚨 **用户手动解除过的标记**（软删，默认 ``False``）。
    #:
    #: 「关联规则」（``AssetLinkRule``）会**自动**把符合条件的流水加进来，于是
    #: 就撞上一个必须回答的问题：用户手动解除了一笔、而规则明明匹配它，
    #: 下次规则一跑又回来了 —— 「解除」按钮就变成了摆设。
    #: 所以解除**不删行**，只把这里置真：规则只增不改，见到墓碑行就跳过。
    #: 用户重新手动关联同一笔时，服务层把墓碑**复活**（置回 ``False``）。
    #: （server_default 与项目其余布尔列不同，是**有意**的：这一列要加在
    #: 一张已有数据的表上，SQLite 的 `ALTER TABLE ADD COLUMN` 对 NOT NULL 列
    #: 要求带默认值，否则迁移直接失败。`false()` 在 SQLite 渲染成 `0`、
    #: 在 PostgreSQL 渲染成 `false`，两边都对。）
    excluded: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("ix_asset_tx_links_asset_id", "asset_id"),
        # 同一对**不允许重复关联**：唯一索引是最强的防线，比服务层先查后插可靠 ——
        # 并发双击「关联」时后者会撞 IntegrityError，而不是插出两条重复行。
        # 有了 ``excluded`` 这列之后它更关键：墓碑行占位，规则才不会重复插入。
        UniqueConstraint("user_id", "asset_id", "tx_id", name="uq_asset_tx_links"),
    )


class AssetLinkRule(TimestampMixin, UserLedgerScopeMixin, Base):
    """**流水关联规则**：条件命中的流水自动关联到这件资产。

    为什么要有这一层
    ----------------
    「哪几笔流水是这件资产来的」只有用户知道（见 ``AssetTxLink`` 的注释），所以
    第一条路一定是**手动勾选**。但同一件资产的流水往往**同质**：车险那几笔都带
    「保险」标签、都是「交通」分类、备注里都写着「车」；手动勾了三次之后，
    第四次用户就不想再勾了 —— 于是资产页的流水列表永远缺着最近那几笔。
    规则就是把「我已经勾过的那一类」写成条件，之后**自动续上**。

    条件语义（2026-10-09 起）
    ------------------------
    ``conditions`` 是一串**条件行**，每行 = 「主体 · 操作符 · 值」：

    · 主体 ``field``：``tag`` 标签 / ``title`` 标题 / ``category`` 分类 / ``party`` 交易对象
    · 操作符 ``op``：``contains`` 包含 / ``eq`` 等于 / ``ne`` 不等于 / ``not_contains`` 不包含
    · 值 ``value``：一行一个值（要「同时含 A 和 B」就写两行 —— 行内多值会让 AND/OR 失去意义）

    ``logic`` 决定行与行之间：``all`` 全部满足（AND）/ ``any`` 满足一条（OR）。
    这比原来「三个固定条件、硬编码 AND」表达力大得多，也让「不等于」这类排除条件
    第一次能写出来。

    🚨 **至少要有一个条件**（服务层校验，400）：一条什么条件都没有的规则会把
    **全部流水**关联进来 —— 那不是「规则」，是事故。

    ⚠️ 旧的三个列（``tag_ids`` / ``category`` / ``keyword``）**保留不删**，它们是
    历史规则的实际存放处，也是一条兼容路径：``conditions`` 为空 ⇒ 读的时候由
    ``serializers.asset_link_rule_out`` 把它们翻译成条件行、匹配的时候走
    ``rules.match_tx_ids`` 的老分支。**刻意不迁移数据** —— 旧规则（尤其 ``keyword``
    那种跨五个字段的模糊口径）在用户主动保存之前，行为一个字都不变。

    ⚠️ ``asset_id`` 不建外键，与 ``AssetTxLink`` 同款理由（软删除 + 级联约束会撞
    ``FOREIGN KEY constraint failed``）。
    """

    __tablename__ = "asset_link_rules"

    id: Mapped[str] = StrId("alr_")
    #: 归属资产（``asset_items.id``）。规则不能脱离资产独立存在。
    asset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 条件行（JSON 数组文本：``[{"field","op","value"}]``；空 = 这条规则还是旧格式）
    conditions: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    #: 条件行之间的逻辑：``all``（同时满足） / ``any``（满足一条）
    logic: Mapped[str] = mapped_column(String(8), nullable=False, default="all")
    #: 【旧格式 · 只读兼容】条件一：流水必须**包含**这些标签 id（JSON 数组文本，空 = 不限）
    tag_ids: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    #: 【旧格式 · 只读兼容】条件二：流水分类 = 这个科目 id（空 = 不限）
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    #: 【旧格式 · 只读兼容】条件三：关键词（匹配备注 / 分类名 / 交易对象 / 账户名 / 标签名）
    keyword: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    #: 关掉但保留条件（比删掉再重输省事）
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    #: 排序权重（小的在前）
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        Index("ix_asset_link_rules_asset_id", "asset_id"),
    )


class AssetAlbum(TimestampMixin, UserLedgerScopeMixin, Base):
    """资产下的**自定义附件类型**（合同 / 发票 / 保单 / 产权证 …；用户可自建）。

    两层结构：::

        资产（大类，如「房产」）
          └─ 附件类型（小类，如「合同」）   ← 本表
               └─ 文件（正本 + 补充协议两份）

    为什么要有这一层：登记一件资产时最有价值的信息是那些凭证，而凭证**天然分类**
    ——「一套房子有合同、有发票、有产权证、有保修单」，每类还不止一份。
    早先把附件平铺在一面墙上，三份保单和三十张照片长得一样，扫一眼看不出
    「这套房到底有哪些材料、齐不齐」。平铺还逼着前端加一个「类型」下拉去归类，
    那是假整齐：用户的真实需求只是「都传上去，按类型分开放」。

    与 ``AssetCategory`` 的关键差别：分类是**全局目录**（所有房产 / 汽车 / 数码
    共用一套「房产 / 汽车 / 数码」），而附件类型是**每件资产各建一套** ——
    「自住房」和「出租房」要的合同不一样，「这辆车」和「那辆车」要的保单也不一样。
    同名不冲突，因为作用域是 ``asset_id``。

    🚨 **刻意不建数据库外键到 ``attachments.album_id``**，与 ``AssetItem.category_id``
    是同一条惯例（见那里的踩坑史）：删一个分组时，那个分组的附件**回落到未分类**
    而不是级联删掉，附件行会继续存在一段时间，DB 外键会让这种「历史行仍指着
    旧 id」的状态直接写不进去。完整性由服务层兜：写入 / 改挂时校验分组属于当前资产，
    删除时由服务层把附件批量置空。

    删除是**硬删**（同 ``AssetCategory``）：分组本身不是可恢复实体，留一行隐形记录
    只会让分组列表多出一个已删项。
    """

    __tablename__ = "asset_albums"

    id: Mapped[str] = StrId("alb_")
    #: 归属资产（``asset_items.id``）。**必填** —— 分组不能脱离资产独立存在。
    #: 同样不建外键（软删的资产行仍在表里并指着它，见类注释）。
    asset_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    #: 类型名（合同 / 发票 / 保单…）—— **同一资产下同名 400**
    name: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 展示用图标（一个 emoji，如 📄 🧾 📋），前端渲染成分组头的小徽章
    icon: Mapped[str] = mapped_column(String(8), nullable=False, default="📁")
    #: 排序权重（小的在前）
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


# ------------------------------------------------------------------
# 操作日志（审计）
# ------------------------------------------------------------------
class OperationLog(Base):
    """操作日志：**谁**在**哪本账本**上、对**什么**做了**什么**。

    由来（这是本表存在的唯一理由）
    ------------------------------
    ``transactions.user_id`` 从多账本改造起就是「审计字段」（见
    ``docs/核心/多账本与企业级用户体系设计.md`` §6.1：*记录"谁记的这笔账"，
    被分享账本里能区分不同成员的操作*），但它**只在流水上有、且只有创建人**：
    改一笔、删一笔、改一个科目、换一次设置，全都不留痕 ——
    唯一的时间证据是 ``updated_at`` 里那个时间戳，而它答不出「是谁」。
    本表把「动过账本数据的每一次写操作」统一留痕，补的正是这块。

    记录方式与范围
    --------------
    写入**不由业务代码调用**，而是由 ``services/audit.py::AuditMiddleware`` 在
    **响应体发出之前、业务会话提交之后**统一落库（判据见那个模块的文档）。
    这样做的取舍写在 ``docs/核心/操作日志.md``：不侵入任何一个路由，
    因此也不会有「新加的写接口忘了埋点」这种静默漏记。

    🚨 **两列都刻意不建数据库外键**（与 ``AssetItem.category_id`` /
    ``AssetAlbum.asset_id`` 同一条惯例，理由不同）：
    日志是**审计证据**，它必须比被它记录的东西活得更久。
      * ``ledger_id`` 建 FK ⇒ ``routers/ledgers.py::_ledger_scoped_tables()``
        会把它现推成「账本数据表」，删账本时连同日志一起删掉
        （那份清单是 ``Base.metadata`` 的投影，不写死表名）；
      * ``user_id`` 建 FK ⇒ 删用户时日志会被级联清掉。
    两者都会让「谁删掉了这本账本」这句最该留下的话正好消失。
    代价是这两列可能指向一个已经不存在的账本 / 用户 —— 展示层按
    「查不到就显示原始 id」降级，那是**如实呈现**，不是缺陷。
    """

    __tablename__ = "operation_logs"

    id: Mapped[str] = StrId("op_")
    #: 操作人（``users.id`` 的快照）。无令牌的写请求（如注册）为 NULL。
    user_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    #: 操作**发生时**该用户的激活账本（``User.default_ledger_id`` 的快照，
    #: 不是回查 —— 用户后来换了账本不该改写历史记录）。
    ledger_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    #: 动作动词，取值域见 ``domain.audit.ACTIONS``（create / update / delete /
    #: restore / purge / clear / import / export / execute / skip / archive / other）
    action: Mapped[str] = mapped_column(String(16), nullable=False, default="other", index=True)
    #: 资源类型，取值域见 ``domain.audit.TARGET_TYPES``（transaction / account / ledger …）
    target_type: Mapped[str] = mapped_column(String(24), nullable=False, default="other", index=True)
    #: 目标主键（路径里那段 id）。批量操作 / 集合级操作（导入、清空、结账）为 NULL。
    target_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: 人话摘要（「删除流水 · 午餐」这类）。**由后端生成并落库**，前端不拼 ——
    #: 与 ``Transaction.note`` 同一条理由：摘要的措辞会随版本演进，
    #: 落库才能保证「今天看到的日志」与「三个月前那一条」口径一致。
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: 业务详情（``支出 · ¥35.50 · 交通 · 现金 · 午餐`` / ``改了：主题、强调色``）。
    #: ``summary`` = 基础摘要 + `` · `` + detail 的拼接，但 detail **单独存一列**：
    #: 展示层按结构化字段渲染，不靠拆 ``summary`` —— 账户名可以合法地含 ``·``
    #: （币种子账户名如 ``余额宝 · 人民币``），按分隔符拆会把名字拆断。
    #: 老行（0041 迁移前）没有这列的值，出参兜底空串。
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    method: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    #: 请求路径（不含查询串）。**只留路径不留参数** —— 查询串里可能有筛选条件，
    #: 对「谁改了什么」没有价值，却是最容易顺手夹带用户数据的地方。
    path: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    #: HTTP 响应码。**只记成功（<400）** —— 失败的写请求在业务侧已整笔回滚，
    #: 记进来会与「他到底改没改成」混淆（见 ``services/audit.py`` 的范围说明）。
    status: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: 批量操作影响的条数（单条 / 未知为 0）。目前留 0，供后续按响应体回填。
    affected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: 发生时间。日志行**不可变**，所以不挂 ``TimestampMixin``（那个会带一个
    #: 永远等于 created_at 的 updated_at，反而让人以为日志能被改）。
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, default=dt.datetime.now, index=True
    )

    __table_args__ = (
        Index("ix_operation_logs_ledger_created", "ledger_id", "created_at"),
        Index("ix_operation_logs_user_created", "user_id", "created_at"),
        Index("ix_operation_logs_target", "target_type", "target_id"),
    )


# ------------------------------------------------------------------
# 发票管理（企业账本专属）
# ------------------------------------------------------------------
class Invoice(TimestampMixin, UserLedgerScopeMixin, Base):
    """发票（企业账本专属模块 ``modules/enterprise`` 的业务数据）。

    三种发票类型：
      * ``sales``   —— 销项发票（我方开给客户的增值税发票）
      * ``purchase`` —— 进项发票（供应商开给我方的增值税发票）
      * ``expense`` —— 费用小票（日常消费 / 出差等报销凭证）

    与借贷凭证（``VoucherLine``）不同，发票是**独立的业务登记**，
    不直接写流水 / 分录 —— 它是原始凭证的数字化归档，可关联到已记账的
    流水（``transaction_id``），也可以独立存在（先录发票、后据以记账）。

    金额结构：
      * ``amount_minor``      —— 不含税金额（最小单位）
      * ``tax_amount_minor``  —— 税额（最小单位）
      * ``total_amount_minor`` —— 价税合计（最小单位 = amount + tax）
      * ``tax_rate_micro``    —— 税率（×1e6，如 13% = 130000）

    状态机：``draft``（草稿）→ ``verified``（已验证/已入账）→ ``void``（作废）。
    """
    __tablename__ = "invoices"

    id: Mapped[str] = StrId("inv_")
    #: sales | purchase | expense
    kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    #: 发票号码（增值税发票的号码，费用小票可留空）
    invoice_number: Mapped[str] = mapped_column(String(64), nullable=False, default="", index=True)
    #: 发票代码（增值税发票的代码，费用小票可留空）
    invoice_code: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: 开票日期 / 发生日期
    issue_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    #: 交易对象（购方 / 销方 / 收款方）。可空 —— 费用小票不一定有交易对象。
    party_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("parties.id", ondelete="SET NULL"), nullable=True
    )
    #: 不含税金额（最小单位）
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 税额（最小单位）
    tax_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 价税合计（最小单位 = amount + tax）
    total_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 税率（×1e6，如 13% = 130000；费用小票通常为 0）
    tax_rate_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 币种
    currency: Mapped[str] = mapped_column(String(24), nullable=False, default="CNY")
    #: 关联科目（可选 —— 发票对应的费用科目 / 收入科目）
    account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    #: 关联流水（可选 —— 发票已据以记账时指向那条流水）
    transaction_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    #: 发票分类 / 用途说明（如「差旅费」「办公用品」「咨询服务」）
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: draft | verified | void
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft", index=True)
    #: 备注
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: 附件 ID（发票图片 / PDF 的附件引用，可空）
    attachment_id: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=None
    )
    #: 软删除时间戳（NULL = 正常）
    deleted_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )

    __table_args__ = (
        Index("ix_invoices_kind_date", "kind", "issue_date"),
        Index("ix_invoices_status", "status"),
        Index("ix_invoices_party", "party_id"),
    )
