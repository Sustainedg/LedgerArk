"""序列化层：ORM 对象 -> 前端既有数据结构（camelCase）。

之所以不直接用 Pydantic 的 ``model_dump``，是因为需要精确控制 JSON 形状：
字段名、金额的十进制表示、日期的 ``YYYY-MM-DD`` 格式，都要与迁移前
``app.js`` 里的对象字面量完全一致，这样前端渲染代码可以原样保留。
"""
from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from typing import Any, Mapping, Sequence

from pydantic.alias_generators import to_camel
from sqlalchemy import select
from sqlalchemy.orm import Session

#: 「没有记账人」那套词汇（筛选哨兵 + 人看的标签）定义在仓储层 —— 因为
#: ``build_filters`` 要用哨兵、这里要用标签，而**层序只允许 services → repositories**
#: 这一个方向。两半必须同处一地，分成两处迟早对不上。
from ..repositories import repos
from ..db.models import (
    Account,
    AccountGroup,
    AssetAlbum,
    AssetLinkRule,
    AssetCategory,
    AssetItem,
    Attachment,
    Currency,
    Installment,
    Notification,
    Party,
    PeriodClosing,
    Reconciliation,
    RecurringPlan,
    Setting,
    Tag,
    Todo,
    TodoRule,
    Transaction,
    User,
    WardrobeItem,
    WardrobeOutfit,
    WardrobeType,
)
from . import module_settings
from ..domain import balances as balances_domain
from ..domain.audit import ACTION_LABELS, TARGET_LABELS
from ..domain.cost_basis import DEFAULT_METHOD as DEFAULT_COST_METHOD
from ..domain.money import from_micro, from_minor, from_qty_minor
from .bark import DEFAULT_BARK_SERVER


def _num(value: Decimal | int | float | None) -> float:
    """统一转成 JSON 数字。金额保留两位、汇率保留六位，避免浮点长尾。"""
    if value is None:
        return 0.0
    return float(value)


def _day(value: dt.date | None) -> str | None:
    return value.strftime("%Y-%m-%d") if value else None


def _ts(value: dt.datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") if value else None


def _time(value: dt.time | None) -> str | None:
    """``HH:MM``（不带秒）—— 与 ``<input type="time">`` 的 value 格式一致。"""
    return value.strftime("%H:%M") if value else None


# ------------------------------------------------------------------
# 币种 / 设置
# ------------------------------------------------------------------
def currency_out(row: Currency) -> dict:
    return {
        "code": row.code,
        "name": row.name,
        "symbol": row.symbol,
        "rate": _num(from_micro(row.rate_micro)),
        "kind": row.kind,
    }


def fx_rate_out(row) -> dict:
    """汇率中间价的一行（``id`` / ``currency`` / ``date`` / ``rate``）。

    被 ``routers/fx_rates.py`` 与 ``services/backup.py`` 共用 ——
    原先两边各自手写一份，字段与 ``from_micro`` 调用完全一致。
    """
    return {
        "id": row.id,
        "currency": row.currency,
        "date": row.date.isoformat() if row.date else None,
        "rate": float(from_micro(row.rate_micro)),
    }


def instrument_kind_out(row) -> dict:
    """「标的类型」目录的一行（``code`` / ``name`` / ``unit`` / ``sort``）。

    ``code`` 是给 ``Currency.kind`` 与 ``Transaction.kind`` 用的值，
    ``name`` 是界面上显示的中文名，``unit`` 是这类标的的数量单位（股 / 份 / 张 / 手，
    只影响凭证摘要与分录副行的措辞），``sort`` 决定下拉顺序。**不下发 usageCount** ——
    那是设置页列表要的展示数据，由路由层按需拼（与标签 / 交易对象同一写法）。
    """
    return {
        "code": row.code,
        "name": row.name,
        "unit": getattr(row, "unit", "") or "",
        "sort": int(row.sort or 0),
    }


def _mask_secret(value: str | None) -> str:
    """掩码敏感凭据：只保留前 4 + 后 4 位，中间用 * 填充。

    None / 空串 → ''。短于 12 位 → 全 *（不泄露长度信息）。
    """
    if not value:
        return ""
    s = str(value)
    if len(s) < 12:
        return "*" * len(s)
    return s[:4] + "*" * (len(s) - 8) + s[-4:]


def settings_out(row) -> dict:
    """设置出参（**核心字段 + 账本级模块字段**合成一份）。

    2026-10-21 起 ``row`` 一律是 ``services/module_settings.ModuleSettingsView``
    （账本外观）：核心字段（主题 / 壁纸 / 基准币 / 菜单顺序…）由它透明转给用户级
    设置行；**模块字段一律取自账本级 ``ledger_settings.module_settings``**
    （``reports_panels`` / ``investment_group_ids`` / ``notify_bark_*`` …）——
    别再往用户级那张表找它们。

    ⇒ 因此**本函数体一字未改**：外观的属性名与原 ``Setting`` 行**逐字相同**。
    这正是 ``module_settings.py`` 那个设计的目的 —— 搬迁不碰读取点。

    ⚠️ 不要再按 ``Setting`` 直接取模块字段：那些列已从该表删除，会 AttributeError；
    也不要以为「换个账本设置会跟着变」是 bug —— 那正是这次搬迁要的效果。
    """
    out = {
        "baseCurrency": row.base_currency,
        "theme": row.theme,
        "accent": row.accent,
        "settlementRateSource": row.settlement_rate_source,
        # 老库升级后这一列可能是 NULL（ALTER TABLE ADD COLUMN 不回填），
        # 兜底成默认值，免得前端下拉框显示空白
        "costMethod": row.cost_method or DEFAULT_COST_METHOD,
        "returnMethod": row.return_method or "cumulative",
        # 投资范围（modules/investment）。**None 与 [] 在这里必须原样区分**：
        # 前端靠 None 走引导态（「你还没选分组」），靠 [] 显示空范围。
        # 把它俩一起兜底成 [] 是最好犯的一处错 —— 存量用户升级后会看到一片空白
        # 且没有任何指引，只会以为模块坏了。
        "investmentGroupIds": row.investment_group_ids,
        # 老库 ADD COLUMN 后这一列是 NULL，兜底成 False（与 Setting 的缺省一致）
        "investmentIncludeUngrouped": bool(row.investment_include_ungrouped),
        "wallpaper": {
            "id": row.wallpaper_id,
            "custom": row.wallpaper_custom,
            "opacity": row.wallpaper_opacity,
            "blur": row.wallpaper_blur,
        },
        "gainColor": row.gain_color or "green",
        # 老库 ADD COLUMN 后这一列是 NULL，兜底成默认（绿收入 / 红支出）。
        # 与 gainColor 一样**只下发、不在前端派生**：两套颜色各自读各自的字段。
        "incomeExpenseColor": row.income_expense_color or "green",
        # 🚨 **不下发 `accountingStandard`**（0032 迁移起）：会计准则的权威是
        # `Ledger.accounting_standard`（见 `/api/ledgers` 出参的 `accountingStandard`），
        # 前端「财务报表」页读的也是那一份。本表曾有一份同名镜像列，已随迁移删除 ——
        # 在这里再下发一次，只会让「同一件事两个出口」复活。
        # 左侧菜单自定义顺序。**None 与 [] 都原样下发**：None = 从未排过（前端按声明顺序），
        # [] = 用户显式清过（同样落回默认顺序）—— 两者前端行为一致，但别在后端把 None 改成 []，
        # 那会抹掉「从来没排过」这个事实，以后想区分「默认 vs 用户排过」就没有依据了。
        "navOrder": row.nav_order,
        "sidebarCollapsed": bool(row.sidebar_collapsed) if row.sidebar_collapsed is not None else False,
        # 左侧菜单用户主动隐藏的视图 id 列表。None = 从未配置（全部可见），
        # [] = 明确什么都不隐藏，[...] = 列表中的视图不渲染。前端兜底成 []。
        "navHidden": row.nav_hidden or [],
        # 左侧菜单分组定义。None = 从未配置（无分组）；[] = 显式清空；
        # [...] = 有分组。前端兜底成 []。结构见 models.py 的 nav_groups 注释。
        "navGroups": row.nav_groups or [],
        # —— 报表中心（reports，2026-10-20 由 ai_panel 更名；LLM 凭据已随
        #     去 AI 化删除，面板数据全部收在 reportsPanels 一条里）——
        # reportsName = 默认面板名称（模块叫「报表中心」，默认面板叫「分析报表」），
        # 前端在面板数据未加载时用它做侧栏兜底标签。
        "reportsName": row.reports_name or "分析报表",
        "reportsPanels": row.reports_panels,
        "todoNotifyInApp": row.todo_notify_in_app is not False,
        # —— Bark 推送（设置页「通知设置」卡片）——
        # server / key 原样下发：设置页要回填，方便用户核对自己填的是不是那一串。
        "notifyBarkEnabled": row.notify_bark_enabled is True,
        "notifyBarkServer": row.notify_bark_server or DEFAULT_BARK_SERVER,
        # key 是**多设备**字段（一行一个），原样下发让用户能核对 / 增删。
        "notifyBarkKey": row.notify_bark_key,
        "notifyBarkGroup": row.notify_bark_group,
        "notifyBarkSound": row.notify_bark_sound,
        "notifyBarkIcon": row.notify_bark_icon,
        "notifyBarkLevel": row.notify_bark_level,
        # 加密段。**密钥原样下发，不做掩码**（与上面 LLM 凭据同一口径）：
        # 掩码就得让前端「留空 = 不改」去猜用户是想保留还是想清空，猜错一次
        # 就是静默把密钥抹掉 —— 而症状要到下一条推送「解密失败」时才出现。
        "notifyBarkCrypto": row.notify_bark_crypto is True,
        "notifyBarkCryptoKey": row.notify_bark_crypto_key,
        "notifyBarkCryptoAlgo": row.notify_bark_crypto_algo,
        "notifyBarkCryptoMode": row.notify_bark_crypto_mode,
        # —— AI 助手（modules/ai_assistant，账本级配置）——
        # 只有**需要特殊处理**的键在这里手写；其余全部由
        # _emit_ai_keys() 按归属登记表**通用下发**（见那边的说明）。
        # · API Key 掩码下发：只回填是否已配置 + 前后各几位，不回填完整 key，
        #   避免在浏览器 DevTools / 网络面板里暴露凭据。
        "aiApiKey": _mask_secret(row.ai_api_key),
        "aiApiKeyConfigured": bool(row.ai_api_key),
        # · ACP 接入凭据（ai_acp_token）按**同一口径**掩码下发：它是连 ACP
        #   服务端的凭据，明文出现在浏览器网络面板里就等于把连接权限交出去。
        #   （正因如此它也在 _AI_SPECIAL 里被排除出通用下发，否则会明文回填。）
        "aiAcpToken": _mask_secret(row.ai_acp_token),
        # 「当前所选框架配好了没」：与 POST /chat 的守卫**同一判据**（llm.is_configured
        # → frameworks.is_configured，按框架各判各的）。前端用它决定要不要渲染 AI
        # 悬浮球 —— 没配框架时球整个不出现（2026-10-27 用户需求），而不是点了才
        # 报「尚未配置」。🚨 判据必须与 chat 入口同源：前端自己拿 aiApiKeyConfigured
        # 判的话，echo / ACP 框架会被错判成「未配置」（它们不看 api_key）。
        "aiConfigured": _ai_configured(row),
    }
    _emit_ai_keys(out, row)
    return out


def _ai_configured(row) -> bool:
    """当前账本的 AI 助手是否**配好了**（能不能真的跑起来）。

    判据收口在 modules/ai_assistant 的 llm.is_configured —— 与 POST
    /api/ai-assistant/chat、POST /test 的守卫**同一条路**（按当前所选框架
    各判各的：openai 看 api_key、ACP 看 WebSocket 端点、echo 恒真）。

    两个刻意决定：

    * **函数体内延迟导入**（与 executor 工具派发器同一姿势）：serializers 属
      services 层，import 期引用 app.modules 会撞 core-no-modules 契约；
      豁免已显式登记在 setup.cfg。调用期导入不构成层级依赖。
    * **出错一律按「未配置」下发**：frameworks.is_configured 内部已吞掉判据
      自身的异常，这里再兜一层 —— GET /api/state 是首屏请求，不该被 AI
      配置读取打爆；「球暂时不出现」远好于「整屏 500」。
    """
    repos = getattr(row, "_repos", None)
    if repos is None:
        return False
    try:
        from ..modules.ai_assistant.services import llm  # 调用期导入（见 docstring）

        return bool(llm.is_configured(repos))
    except Exception:  # noqa: BLE001 —— 出参兜底：宁可报「未配置」也不挡首屏
        return False


#: AI 设置里**不下发**给前端的键（会话历史体积大，页面用不到）。
_AI_NOT_SENT: frozenset[str] = frozenset({"ai_conversations"})
#: AI 设置里**需要特殊处理**、不走通用下发的键（掩码 / 派生标志）。
#: ⚠️ 新增凭据键时必须同时在这里登记、并在 settings_out 手工掩码下发 ——
#: 通用下发是原样 ``getattr``，漏登记的后果是凭据**明文**进接口，且不报错。
_AI_SPECIAL: frozenset[str] = frozenset({"ai_api_key", "ai_acp_token"})


def _emit_ai_keys(out: dict, row) -> None:
    """把 ``ai_assistant`` 名下的键**通用下发**（snake_case → camelCase）。

    为什么不逐个手写（早先就是这么写的）：AI 框架会越加越多，每个框架又带自己的
    配置键，逐个写在 ``settings_out`` 里的后果是 —— **加了框架、值也存进去了，
    但页面回填空白**，而接口不报任何错。现在是「登记表即下发清单」：
    新增一个 AI 键只要登记进 ``module_settings.MODULE_SETTINGS_OWNERS["ai_assistant"]``，
    本函数自动带上，两个例外集显式声明在上方。
    """
    for key in module_settings.columns_of("ai_assistant"):
        if key in _AI_NOT_SENT or key in _AI_SPECIAL:
            continue
        out[to_camel(key)] = getattr(row, key)


# ------------------------------------------------------------------
# 分组 / 账户 / 标签 / 对象
# ------------------------------------------------------------------
def group_out(row: AccountGroup) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "color": row.color,
        "sort": row.sort,
    }


def tree_of(accounts: Sequence) -> dict[str, tuple[int, bool]]:
    """一次性算出全表的 ``{id: (depth, hasChildren)}``。

    前端渲染折叠树 / 缩进下拉需要这两个值，但它们是**跨行推导**出来的，
    逐行算会退化成 O(n²)。这里先整体算好，再由调用方传给 :func:`account_out`。
    """
    from ..domain.hierarchy import children_map, depth_map

    children = children_map(accounts)
    depths = depth_map(accounts)
    return {
        a.id: (depths.get(a.id, 0), bool(children.get(a.id)))
        for a in accounts
    }


def account_out(row: Account, *, balance: Decimal | None = None,
                tree: Mapping[str, tuple[int, bool]] | None = None,
                usage: Mapping[str, int] | None = None) -> dict:
    """科目 / 账户出口。

    ``parentId`` / ``sort`` / ``metaData`` 是科目树新带的三个键。
    ``depth`` / ``hasChildren`` 需要全表信息，由 :func:`tree_of` 算好后传入；
    不传就省略这两个键（前端据此退化成不缩进的平铺列表，不会崩）。
    ``usageCount`` 同理：由 :meth:`AccountRepository.posting_counts` 一次算好后
    传入，不传就省略（只是前端没法提前把「已有流水、不能再挂子科目」的父科目置灰）。
    """
    data = {
        "id": row.id,
        "name": row.name,
        "code": row.code or "",
        "type": row.type,
        "nature": row.nature,
        "currency": row.currency,
        "groupId": row.group_id,
        "initialBalance": _num(from_minor(row.initial_balance_minor)),
        "icon": row.icon,
        "note": row.note,
        "archived": bool(row.archived),
        #: 系统自动科目（汇兑损益 / 期初权益 / 结转损益）：
        #: 只参与分录演算，不面向用户选择，前端据此把它挡在账户下拉之外
        "isSystem": bool(row.is_system),
        #: 科目树：父指针 + 同级排序 + 扩展元数据
        "parentId": row.parent_id,
        "sort": int(row.sort or 0),
        "metaData": row.meta_data if row.meta_data is not None else {},
        "cycleStartDay": row.cycle_start_day,
        "cycleEndDay": row.cycle_end_day,
    }
    if tree and row.id in tree:
        data["depth"], data["hasChildren"] = tree[row.id]
    if usage is not None:
        data["usageCount"] = int(usage.get(row.id, 0))
    if balance is not None:
        data["balance"] = _num(balance)
    return data


def tag_out(row: Tag) -> dict:
    return {"id": row.id, "name": row.name, "color": row.color}


def party_out(row: Party) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "kind": row.kind,
        "tagIds": [t.id for t in row.tags],
    }


# ------------------------------------------------------------------
# 「用户名 id → 姓名」的唯一出口
# ------------------------------------------------------------------
def user_labels(session: Session, user_ids: Sequence[str | None]) -> dict[str, dict]:
    """``{user_id: {"username": …, "displayName": …}}``；查不到的 id 不进结果。

    **这是「用户名 id → 姓名」的唯一出口。** 之所以要收成一个出口：操作日志页与
    流水页要显示的是**同一个人的同一个名字**，各写一份的结果就是「日志里叫得出
    名字、流水里只剩裸 id」（这条链上真的发生过 —— 见 :func:`transaction_out`
    里 ``userId`` / ``actor`` 那一对字段的注释）。

    ⚠️ ``users`` 是**用户级**表，不参与账本作用域过滤；这里按 id 精确取，
    调用方要保证「展示这个名字」本身就是被允许的（本账本流水 / 本账本的日志）。

    :param user_ids: 允许含 ``None``（系统生成的流水没有记账人），会被过滤掉。
    """
    ids = sorted({u for u in user_ids if u})
    if not ids:
        return {}
    rows = session.execute(
        select(User.id, User.username, User.display_name).where(User.id.in_(ids))
    ).all()
    return {
        r[0]: {"username": r[1] or "", "displayName": r[2] or r[1] or r[0]}
        for r in rows
    }


def actor_of(labels: Mapping[str, dict], user_id: str | None) -> dict | None:
    """从 :func:`user_labels` 的结果里取一行的**唯一出口**。

    ``user_id`` 为空 ⇒ ``None``。这个「空记账人 ⇒ 不是空字典而是 ``None``」的判据
    只写在这里一处：前端据此区分「系统生成的」与「查不到名字的」两种情况。
    """
    return labels.get(user_id) if user_id else None


def actor_label(actor: Mapping[str, dict] | None, user_id: str | None) -> str:
    """记账人的**一行文本**（CSV 导出用）：姓名 → 原始 id → 「系统」。

    一条「降级而不是留空」的规矩，与前端 ``ui/tx-common.js::txActorName`` +
    ``txActorLabel`` 的级联同源：

    · 有 ``actor`` ⇒ 用姓名（``user_labels`` 保证 ``displayName`` 非空）；
    · 没有 ``actor`` 但这个流水的 ``user_id`` **有值** ⇒ 用**原始 id** ——
      这种情况是「记账人已经被删号」（``users`` 表里查不到了），
      显示 ``u_xxx`` 至少说明「是人记的，只是这个人没了」；
    · ``user_id`` 也是空 ⇒ :data:`~app.repositories.repos.SYSTEM_ACTOR_LABEL`
      （定时任务 / 折旧 / 分摊生成的流水）。

    🚨 留空是不行的：CSV 里空单元格分不清「没有记账人」与「这一列没导出来」，
    而这两种情况的处置完全不同（前者要核对，后者要重导）。
    """
    if actor:
        return actor.get("displayName") or actor.get("username") or (user_id or "")
    return user_id or repos.SYSTEM_ACTOR_LABEL


def actor_options(session: Session, counts: Sequence[tuple[str | None, int]]) -> list[dict]:
    """把 ``[(user_id | None, 条数), …]`` 翻成「记账人」下拉的**选项**。

    取值域的**唯一出口**（数据来自
    ``repositories.repos.TransactionRepository.actor_counts``）。两条规矩：

    · ``user_id`` 为空的那一组翻成 :data:`~app.repositories.repos.SYSTEM_ACTOR_ID`
      —— 前端的选项值**原样回传**给 ``?userId=``，所以前端不需要知道这个哨兵
      长什么样，也不需要自己拼一个「系统」选项；
    · 查不到名字的 id（记账人**已被删号**）降级成**原始 id**，而不是丢掉这一项
      —— 丢掉的后果是「列表里明明有这个人记的账，下拉里却没有他」。
    """
    labels = user_labels(session, [uid for uid, _ in counts])
    options: list[dict] = []
    for uid, count in counts:
        if not uid:
            options.append({
                "userId": repos.SYSTEM_ACTOR_ID,
                "username": "",
                "displayName": repos.SYSTEM_ACTOR_LABEL,
                "count": count,
            })
            continue
        info = labels.get(uid) or {}
        options.append({
            "userId": uid,
            "username": info.get("username") or "",
            "displayName": info.get("displayName") or uid,
            "count": count,
        })
    return options


# ------------------------------------------------------------------
# 交易流水
# ------------------------------------------------------------------
def fund_account_id(row: Transaction) -> str | None:
    """买卖流水的**资金腿**账户 id —— **实现在** :func:`domain.balances.fund_account_id`。

    实现搬到领域层，是因为投资模块的「持仓归属」要用**同一条**判据
    （``modules/investment/domain/scope.py`` 由流水派生「这只票算不算在投资范围里」），
    而模块层的领域层只允许依赖 ``app.domain``。
    这里保留同名转发，调用点一处都不改 —— 唯一出口仍然只有这一个名字。
    """
    return balances_domain.fund_account_id(row)


def transaction_out(row: Transaction, *, actor: dict | None = None) -> dict:
    """流水出参。

    :param actor: 记账人的**显示名**（``{username, displayName}``，见
        :func:`user_labels`）。**只有读接口会传**：写接口（新建 / 修改）返回的
        这一行不查名字、恒为 ``None`` —— 写动作的操作者就是请求者本人，前端拿
        当前账本成员表就能翻出来，没必要为它多开一次 ``users`` 查询。
    """
    return {
        "id": row.id,
        "date": _day(row.date),
        "time": _time(getattr(row, "time", None)),
        "type": row.type,
        #: **记账人**（写入这一行时登录的那个用户）。
        #: 它从多账本改造起就在库里（``docs/核心/多账本与企业级用户体系设计.md`` §6.1
        #: 把它定义为审计字段），但此前**没有任何出口** —— 出参不带、界面不显示，
        #: 于是「谁记的这笔账」在库里躺着却没人看得到。这里开始下发。
        #: 🚨 它是**用户名 id 不是姓名**：落库的是 id、展示时才查名字 ——
        #: 用户名可以改，而流水该记住的是「当时是谁」。
        "userId": getattr(row, "user_id", None),
        #: 记账人的**姓名**，由**读接口**逐行下发（见 :func:`user_labels`）。
        #: 🚨 为什么不能只给 ``userId`` 让前端自己翻：``userId`` 要靠**当前账本的
        #: 成员表**（``/api/state`` 的 ``members``）翻译，而**成员是可以被移出账本的**
        #: —— 日志 / 流水比成员关系活得久。只给 id 时，被移除的成员在流水里会渲染成
        #: 裸 id ``u_xxx``（实测复现过）。取值口径见 ``ui/tx-common.js::txActorName``：
        #: **后端姓名优先，成员表只作兜底**。
        "actor": actor,
        "accountId": row.account_id,
        "toAccountId": row.to_account_id,
        #: 买卖流水的资金腿；其余类型为 None
        "fundAccountId": fund_account_id(row),
        "amount": _num(from_minor(row.amount_minor)),
        "toAmount": _num(from_minor(row.to_amount_minor)),
        "currency": row.currency,
        "rate": _num(from_micro(row.rate_micro)),
        "baseAmount": _num(from_minor(row.base_amount_minor)),
        "qty": _num(from_qty_minor(row.qty_minor)),
        "price": _num(from_micro(row.price_micro)),
        #: 买卖流水的**标的代码**：用户在前端看到与选择的都是它。
        #: 承载数量与成本的那个持仓科目是后端自动维护的，不出现在前端任何列表里。
        "instrument": row.instrument or "",
        #: 这一笔动的**标的类型**（现金类变动恒为 currency）。
        #: 老库刚补列时可能是 NULL（``ALTER TABLE ADD COLUMN`` 不回填），
        #: 兜底成现金 —— 与 ``backfill_trade_instruments`` 的回填判据一致。
        "kind": row.kind or "currency",
        "category": row.category,
        "partyId": row.party_id,
        #: 转账的往来类型（internal / loan / repay / advance / reimburse /
        #: collect / prepay）。非转账流水恒为 internal（服务层归一后落库），
        #: 兜底 ``or "internal"`` 是给「迁移刚跑完、列默认值还没回填」的
        #: 短暂窗口与任何直接建行的旁路（备份导入 / 回放）兜的 ——
        #: 前端只认目录里的七个值，未知值会渲染成裸代码。
        "transferType": getattr(row, "transfer_type", None) or "internal",
        "tagIds": [t.id for t in row.tags],
        "note": row.note,
        "installmentId": row.installment_id,
        "periodIndex": row.period_index,
        #: 定期交易计划的归属（``recurring_plans`` 的 job 生成的流水非空）。
        #: 与 ``installmentId`` / ``incomeShareId`` 是同一条「这笔流水属于哪个计划」
        #: 的归属字段，**三条缺一不可**：少了这一条，任何想回答「这笔是不是定期
        #: 生成的」的调用方（导出文件的使用者、未来的前端徽标）都只能靠金额和
        #: 备注去猜。它此前恰恰是唯一缺失的那一条 —— 两个兄弟字段都在，它不在。
        "recurringId": getattr(row, "recurring_id", None),
        #: 收入分摊计划的归属（``share_*`` 三类流水非空，其余为 None）。
        #: 与 ``installmentId`` / ``recurringId`` 同理：它是「这笔流水属于哪个
        #: 计划」的唯一判据，而「已执行到第几期」要靠它 + ``periodIndex`` 反查。
        "incomeShareId": getattr(row, "income_share_id", None),
        #: 分期记账的**腿标识**：``principal`` / ``fee`` / None（非分期流水）。
        #: 有利息的一期会被拆成两条腿，这一列让「这笔还款里多少是本金」是
        #: **查出来的**而不是靠金额或分类猜 —— 口径校准（``domain.plans.fit_schedule``）
        #: 与「按实际已还金额重算后续期」全都从它还原，缺了它这两件事都做不了。
        "installmentLeg": getattr(row, "installment_leg", None),
        # 逐笔核对标记：NULL = 未核对。对账页据此回显勾选状态，
        # 流水页也据此打「已核对」徽标 —— 所以放在通用出参里而不是单开一个函数。
        "reconciledAt": _ts(row.reconciled_at),
    }


def trash_transaction_out(row: Transaction, *, actor: dict | None = None) -> dict:
    """回收站里的流水：在常规字段之外多带一个删除时间。

    单独一个函数而不是给 ``transaction_out`` 加参数，是为了让「回收站」这个
    概念不渗进正常流水的出参 —— 正常流水永远不该带 ``deletedAt``，
    否则前端很难判断一个字段到底是「有值」还是「已删除」。

    :param actor: 同 :func:`transaction_out` —— 回收站也是**读**接口，
        所以同样下发记账人姓名（恢复前先确认「这笔是谁删的账」是有用的）。
    """
    return {**transaction_out(row, actor=actor), "deletedAt": _ts(row.deleted_at)}


# ------------------------------------------------------------------
# 对账 / 分期
# ------------------------------------------------------------------
def reconciliation_out(row: Reconciliation) -> dict:
    return {
        "id": row.id,
        "accountId": row.account_id,
        "date": _day(row.date),
        "statementBalance": _num(from_minor(row.statement_balance_minor)),
        "systemBalance": _num(from_minor(row.system_balance_minor)),
        "diff": _num(from_minor(row.diff_minor)),
        "status": row.status,
        "note": row.note,
        "createdAt": _ts(row.created_at),
    }


def installment_out(row: Installment) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "partyId": row.party_id,
        "accountId": row.account_id,
        "totalAmount": _num(from_minor(row.total_amount_minor)),
        "currency": row.currency,
        "periods": row.periods,
        "paidPeriods": row.paid_periods,
        "startDate": _day(row.start_date),
        "interval": row.interval,
        "feeRate": _num(from_micro(row.fee_rate_micro)),
        "repayMethod": getattr(row, "repay_method", None) or "flat",
        "interestCategory": getattr(row, "interest_category", None) or "",
        "dayCountBasis": getattr(row, "day_count_basis", None) or "monthly",
        "category": row.category,
        "tagIds": [t.id for t in row.tags],
        "note": row.note,
        "status": row.status,
        "kind": row.kind or "payment",
        "contraAccountId": row.contra_account_id,
        # ── 口径校准与单期覆盖（2026-10-10）──
        # 只**读不改**：`prepare_plan` 不收这几个字段，写接口一律走
        # 「单期覆盖」与「校准」那两个专用端点。这样合同条款（上一行的
        # totalAmount / feeRate / periods…）与实测推算参数在接口层就是分开的，
        # 前端也能一眼看出「这个计划现在是按合同算的，还是按实测校准过的」。
        "calibrated": (
            getattr(row, "calib_rate_micro", None) is not None
            or getattr(row, "calib_payment_minor", None) is not None
            or getattr(row, "calib_per_fee_minor", None) is not None
        ),
        "calibRate": _num(from_micro(row.calib_rate_micro))
                     if getattr(row, "calib_rate_micro", None) is not None else None,
        "calibPayment": _num(from_minor(row.calib_payment_minor))
                        if getattr(row, "calib_payment_minor", None) is not None else None,
        "calibPerFee": _num(from_minor(row.calib_per_fee_minor))
                       if getattr(row, "calib_per_fee_minor", None) is not None else None,
        "calibFixedFee": _num(from_minor(row.calib_fixed_fee_minor))
                         if getattr(row, "calib_fixed_fee_minor", None) is not None else None,
        "periodOverrides": sorted(
            (int(k) for k in (getattr(row, "period_overrides", None) or {})
             if str(k).lstrip("-").isdigit())
        ),
    }


def recurring_out(row: RecurringPlan) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "txType": row.tx_type,
        "accountId": row.account_id,
        "toAccountId": row.to_account_id,
        "amount": _num(from_minor(row.amount_minor)),
        "currency": row.currency,
        "interval": row.interval,
        "startDate": _day(row.start_date),
        "nextDate": _day(row.next_date),
        "periods": row.periods,
        "executedCount": row.executed_count,
        "lastExecutedAt": _day(row.last_executed_at) if row.last_executed_at else None,
        "category": row.category,
        "partyId": row.party_id,
        "note": row.note,
        "status": row.status,
        "tagIds": [t.id for t in row.tags],
    }



def income_share_out(row) -> dict:
    """收入分摊计划的**备份用**精简视图。

    刻意只带「合同本身」那几个字段，**不带** ``periodRows`` / 凭证号 / 进度：
    那些都是从流水派生的，而流水有自己的一份（``transactions.jsonl``）。
    备份里再存一份，就是给「计划说摊了 5 期、流水只有 4 条」留了个发生的地方，
    而导入时也没有理由优先信它。
    """
    return {
        "id": row.id,
        "name": row.name,
        "partyId": row.party_id,
        "totalAmount": _num(from_minor(row.total_amount_minor)),
        "currency": row.currency,
        "accountId": row.account_id,
        "liabilityAccountId": row.liability_account_id,
        "incomeAccountId": row.income_account_id,
        "interval": row.interval,
        "startDate": _day(row.start_date),
        "periods": row.periods,
        "receivedAt": _day(row.received_at),
        "status": row.status,
        "terminatedAt": _ts(row.terminated_at),
        "note": row.note or "",
    }


def period_closing_out(row: PeriodClosing) -> dict:
    """已结账期间的原始记录。金额不在这里 —— 结转额由分录派生的计划算出
    （见 ``services/closing``），本函数只负责字段名与时间格式。"""
    return {
        "period": row.period,
        "note": row.note,
        "closedAt": _ts(row.created_at),
    }


# ------------------------------------------------------------------
# 操作日志（审计）
# ------------------------------------------------------------------
def operation_log_out(row) -> dict:
    """一条操作日志的出参。

    ``actionLabel`` / ``targetLabel`` 两个中文名**由后端给**，前端不拿
    ``action`` 去自己的字典里查 —— 词表是 ``domain/audit.py`` 的，抄到前端就是
    第二份，迟早出现「后端新加了一种动作、界面上显示成裸英文」。
    前端只需要照 ``actionLabel`` 渲染，筛选用 ``action`` 原值。
    """
    return {
        "id": row.id,
        "userId": row.user_id,
        "ledgerId": row.ledger_id,
        "action": row.action,
        "actionLabel": ACTION_LABELS.get(row.action, ACTION_LABELS["other"]),
        "targetType": row.target_type,
        "targetLabel": TARGET_LABELS.get(row.target_type, TARGET_LABELS["other"]),
        "targetId": row.target_id,
        "summary": row.summary,
        "detail": getattr(row, "detail", "") or "",
        "method": row.method,
        "path": row.path,
        "status": row.status,
        "ip": row.ip,
        "createdAt": _ts(row.created_at),
    }


# ------------------------------------------------------------------
# 聚合辅助
# ------------------------------------------------------------------
def decimal_payload(value):
    """递归把结构里的 Decimal 转成 float，便于直接进 JSON 响应。"""
    if isinstance(value, Decimal):
        return _num(value)
    if isinstance(value, dict):
        return {k: decimal_payload(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [decimal_payload(v) for v in value]
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


# ------------------------------------------------------------------
# 待办任务 / 通知（todo 模块）
# ------------------------------------------------------------------
def todo_out(row: Todo) -> dict:
    return {
        "id": row.id,
        "title": row.title,
        "priority": row.priority,
        "note": row.note,
        "dueDate": _day(row.due_date),
        "dueTime": _time(row.due_time),
        "remindedAt": _ts(row.reminded_at),
        "source": row.source,
        "sourceRuleId": row.source_rule_id,
        "refType": row.ref_type,
        "refId": row.ref_id,
        "status": row.status,
        "completedAt": _ts(row.completed_at),
        "createdAt": _ts(row.created_at),
        "updatedAt": _ts(row.updated_at),
    }


def notification_out(row: Notification) -> dict:
    return {
        "id": row.id,
        "todoId": row.todo_id,
        "title": row.title,
        "body": row.body,
        "isRead": row.is_read,
        "readAt": _ts(row.read_at),
        "createdAt": _ts(row.created_at),
    }


def todo_rule_out(row: TodoRule) -> dict:
    params_camel = {to_camel(k): v for k, v in row.params.items()}
    return {
        "id": row.id,
        "name": row.name,
        "conditionType": row.condition_type,
        "params": params_camel,
        "template": row.template,
        "enabled": row.enabled,
        "lastEvaluatedAt": _ts(row.last_evaluated_at),
        "createdAt": _ts(row.created_at),
        "updatedAt": _ts(row.updated_at),
    }


def attachment_out(row: Attachment) -> dict:
    """附件元数据序列化（camelCase）。

    不下发 ``deletedAt``：软删除的附件不会出现在列表里（``scope()`` 已过滤），
    下发它只会让前端困惑「为什么有个删除时间但还能看到」。
    """
    return {
        "id": row.id,
        "fileKey": row.file_key,
        "provider": row.provider,
        "fileName": row.file_name,
        "mimeType": row.mime_type,
        "sizeBytes": row.size_bytes,
        # 内容摘要（可空：存量数据未回填时为 null）。下发它主要为排障与
        # 将来前端「秒传」预留判据，普通展示不用。
        "sha256": row.sha256,
        "refType": row.ref_type,
        "refId": row.ref_id,
        # 🚨 只有资产模块认这个字段（合同 / 发票 / 保单分组），其余 ref_type 恒为 None。
        #    下发它是为了让前端能自己判断「这个附件有没有归类」，不必再发一次分组表
        #    去对账；**不认得的 id 前端要当未分类处理**，别当成脏数据报警。
        "albumId": row.album_id,
        "createdAt": _ts(row.created_at),
        "updatedAt": _ts(row.updated_at),
    }


# ------------------------------------------------------------------
# 电子衣柜（wardrobe 模块）—— 相册模型
# ------------------------------------------------------------------
def wardrobe_type_out(row: WardrobeType, *, usage: int | None = None) -> dict:
    """衣柜类型序列化。``usage`` 非空时附 ``usageCount``（该类型下有几件衣物）。"""
    data = {
        "id": row.id,
        "name": row.name,
        "slot": row.slot,
        "sort": int(row.sort or 0),
        "createdAt": _ts(row.created_at),
        "updatedAt": _ts(row.updated_at),
    }
    if usage is not None:
        data["usageCount"] = usage
    return data


def wardrobe_item_out(
    row: WardrobeItem,
    *,
    type_name: str | None = None,
    seasons: list[str] | None = None,
) -> dict:
    """衣物（相册卡片）序列化（camelCase）。

    照片**不进这个结构** —— 图片走附件接口按 ``ref_type="wardrobe"``
    单独取（``GET /api/attachments?refType=wardrobe&refId=...``），
    这样列表接口不必为每件衣物再查一次附件表。

    ``typeName`` 由服务层用类型字典回填（一次快照只查一次类型表）；
    ``seasons`` 由服务层一次性查出全量季节行后按衣物分发（避免 N+1）。
    """
    return {
        "id": row.id,
        "slot": row.slot,
        "typeId": row.type_id,
        "typeName": type_name or "",
        "name": row.name,
        "material": row.material,
        "seasons": list(seasons or []),
        "storageLocation": row.storage_location,
        "status": row.status,
        "note": row.note,
        "createdAt": _ts(row.created_at),
        "updatedAt": _ts(row.updated_at),
    }


def wardrobe_outfit_out(
    row: WardrobeOutfit,
    items_by_id: dict[str, dict] | None = None,
    accessories_by_outfit: dict[str, list[str]] | None = None,
    seasons_by_outfit: dict[str, list[str]] | None = None,
) -> dict:
    """搭配序列化。``items_by_id`` 是服务层用 ``wardrobe_item_out`` 预先拼好的
    「衣物 id → 卡片摘要」字典；缺失（已删 / 不在本作用域）的位置给 ``None``。

    ``accessories_by_outfit`` 是服务层批量读好的 ``{outfit_id: [配饰 id]}``
    （按挂入顺序）；同样经 ``items_by_id`` 收敛 —— 查不到的 id（已删 /
    越权）直接丢弃，不出现在输出里。

    ``seasons_by_outfit`` 是服务层批量读好的 ``{outfit_id: [season, ...]}``
    （枚举字符串，读出来即合法）；缺失 = 未设定季节，输出空列表。
    """
    lookup = items_by_id or {}

    def brief(item_id: str | None) -> dict | None:
        return lookup.get(item_id) if item_id else None

    acc_ids = [
        wid for wid in ((accessories_by_outfit or {}).get(row.id) or [])
        if wid and lookup.get(wid)
    ]
    return {
        "id": row.id,
        "name": row.name,
        "topItemId": row.top_item_id,
        "bottomItemId": row.bottom_item_id,
        "shoesItemId": row.shoes_item_id,
        "coatItemId": row.coat_item_id,
        "top": brief(row.top_item_id),
        "bottom": brief(row.bottom_item_id),
        "shoes": brief(row.shoes_item_id),
        "coat": brief(row.coat_item_id),
        "accessoryIds": acc_ids,
        "accessories": [lookup[wid] for wid in acc_ids],
        "seasons": list((seasons_by_outfit or {}).get(row.id) or []),
        "note": row.note,
        "createdAt": _ts(row.created_at),
        "updatedAt": _ts(row.updated_at),
    }


# ------------------------------------------------------------------
# 资产管理（assets 模块）
# ------------------------------------------------------------------
def asset_category_out(row: AssetCategory, *, usage: int | None = None) -> dict:
    """资产分类序列化。``usage`` 非空时附 ``usageCount``（该分类下有几件资产）。"""
    data = {
        "id": row.id,
        "name": row.name,
        "icon": row.icon,
        "color": row.color,
        "sort": int(row.sort or 0),
        "createdAt": _ts(row.created_at),
        "updatedAt": _ts(row.updated_at),
    }
    if usage is not None:
        data["usageCount"] = usage
    return data


def asset_album_out(row: AssetAlbum, *, att_count: int | None = None) -> dict:
    """资产附件分组（合同 / 发票 / 保单…）序列化。``att_count`` 非空时附 ``attachmentCount``。"""
    data = {
        "id": row.id,
        "assetId": row.asset_id,
        "name": row.name,
        "icon": row.icon,
        "sort": int(row.sort or 0),
        "createdAt": _ts(row.created_at),
        "updatedAt": _ts(row.updated_at),
    }
    if att_count is not None:
        data["attachmentCount"] = att_count
    return data


def asset_item_out(row: AssetItem) -> dict:
    """资产序列化（camelCase）。

    ``priceMinor`` 是**最小单位整数**，``price`` 是它换算出的元值（展示用）；
    入参用元、出参会给最小单位，与项目其余资源的金额惯例一致。

    ``priceMinor`` 只是「当初花了多少钱」这个**资产属性**，**不进任何账务口径** ——
    它不是科目余额、不参与净资产、也不出现在任何报表里。

    附件**不进这个结构** —— 图片 / 发票走附件接口按 ``ref_type="asset"``
    单独取（``GET /api/attachments?refType=asset&refId=as_xxx``），
    这样一件资产可以挂多张附件，而列表接口不必为每件资产再查一次附件表。
    """
    price_minor = int(row.price_minor or 0)
    return {
        "id": row.id,
        "name": row.name,
        "categoryId": row.category_id,
        "status": row.status,
        "acquiredAt": _day(row.acquired_at),
        "priceMinor": price_minor,
        "price": _num(from_minor(price_minor)),
        "location": row.location,
        "identifier": row.identifier,
        "note": row.note,
        "customFields": _asset_fields(row.custom_fields),
        # 封面附件 id（可能指向一条**已被删除**的附件 —— 删附件走核心层，
        # 它不认识资产表，所以这里不做清理）。消费方要容错：
        # 取不到那条附件就当没设过封面（列表卡片会回退成「第一张图」）。
        "coverAttachmentId": row.cover_attachment_id,
        "createdAt": _ts(row.created_at),
        "updatedAt": _ts(row.updated_at),
    }


def asset_link_rule_out(row: AssetLinkRule) -> dict:
    """流水关联规则序列化（camelCase）。

    ``conditions`` 是**条件行数组**（库里是 JSON 文本），前端只认这一种形态：
    每行 ``{field, op, value}``，``logic`` 决定行之间是 AND 还是 OR。

    ⚠️ **旧格式在这里被翻译**：``conditions`` 为空但三个旧列有值的老规则，会
    翻译成等价的几行（``tagIds`` → 每标签一行「标签 包含」、``category`` →
    「分类 等于」、``keyword`` → 「标题 包含」），界面因此不必知道库里有两种格式。
    但翻译**有损**（``keyword`` 原本是五字段模糊），所以同时返回 ``legacy: True``，
    界面据此提示「保存后将按列出的条件匹配」—— 用户不点保存，旧规则按老路径跑，
    行为一个字不变（见 ``modules/assets/services/rules.py::match_tx_ids``）。
    """
    conditions = _rule_conditions(row)
    return {
        "id": row.id,
        "assetId": row.asset_id,
        "conditions": conditions,
        "logic": (row.logic or "all") if conditions else "all",
        "legacy": _rule_is_legacy(row),
        "enabled": bool(row.enabled),
        "sort": int(row.sort or 0),
        "createdAt": _ts(row.created_at),
        "updatedAt": _ts(row.updated_at),
    }


def _rule_conditions(row: AssetLinkRule) -> list[dict]:
    """规则的条件行：新格式直接解析，旧格式（三个固定列）翻译成等价的行。"""
    raw = getattr(row, "conditions", "") or ""
    rows: list[dict] = []
    if raw.strip() and raw.strip() != "[]":
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            data = []
        for item in data if isinstance(data, list) else []:
            if not isinstance(item, dict):
                continue
            field = str(item.get("field") or "").strip()
            value = str(item.get("value") or "").strip()
            if not field or not value:
                continue
            rows.append({
                "field": field,
                "op": str(item.get("op") or "contains").strip() or "contains",
                "value": value,
            })
    if rows:
        return rows
    # 旧格式 → 条件行。顺序与界面上原来的三个条件一致（标签 → 分类 → 关键词）。
    for tag_id in _asset_tag_ids(row.tag_ids):
        rows.append({"field": "tag", "op": "contains", "value": tag_id})
    if row.category:
        rows.append({"field": "category", "op": "eq", "value": row.category})
    if row.keyword:
        # ⚠️ 有损：旧 keyword 还匹配备注 / 账户名 / 标签名，这里只能收窄成标题。
        #    所以下面要打 legacy 标记让界面提示用户。
        rows.append({"field": "title", "op": "contains", "value": row.keyword})
    return rows


def _rule_is_legacy(row: AssetLinkRule) -> bool:
    """这条规则是否还是**旧格式**（三个固定列有值、``conditions`` 为空）。

    界面用它显示一句「保存后会按列出的条件匹配」的提示 —— 旧 ``keyword`` 的
    匹配范围比「标题包含」宽，不提示的话用户会以为保存前后行为一样。
    """
    raw = getattr(row, "conditions", "") or ""
    if raw.strip() and raw.strip() != "[]":
        return False
    return bool(_asset_tag_ids(row.tag_ids) or row.category or row.keyword)


def _asset_tag_ids(raw: Any) -> list[str]:
    """规则里的标签 id 列表（库里是 JSON 文本；坏数据一律降级成空列表）。

    与 ``_asset_fields`` 同款取舍：这一列是用户自由输入落下的，脏数据不该让
    整个列表页 500。
    """
    if not raw:
        return []
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [str(x) for x in data if str(x or "").strip()]


def asset_deleted_at(row: AssetItem) -> str | None:
    """回收站里的删除时间（``YYYY-MM-DD HH:MM:SS``）。

    单独一个函数而不是给 ``asset_item_out`` 加参数：正常资产的出参**永远不该**
    带 ``deletedAt``，否则前端很难判断一个字段到底是「有值」还是「已删除」。
    """
    return _ts(row.deleted_at)


def _asset_fields(raw: str | None) -> dict[str, str]:
    """资产自定义字段：JSON 文本 -> ``{字段名: 值}``。

    🚨 **损坏的 JSON 当空 dict，不抛** —— 这列是用户自由输入的容器，出现脏数据
    （手工改过库、旧版本写入的格式、截断）不该让整个资产列表页 500。
    「读不出来就当没有」和 ``_thumbCache`` 读不到缩略图时的取舍是同一条：
    展示层的东西不该挡着用户继续用。
    """
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        # 静默降级：这列是用户自由输入的容器，脏数据不该挡住整个列表页
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if k}


__all__ = [
    "account_out",
    "attachment_out",
    "currency_out",
    "decimal_payload",
    "group_out",

    "installment_out",
    "instrument_kind_out",
    "party_out",
    "period_closing_out",
    "reconciliation_out",
    "settings_out",
    "tag_out",
    "todo_out",
    "todo_rule_out",
    "notification_out",
    "operation_log_out",
    "transaction_out",
    "trash_transaction_out",
    "wardrobe_item_out",
    "wardrobe_type_out",
    "wardrobe_outfit_out",
    "asset_category_out",
    "asset_item_out",
    "asset_link_rule_out",
]
