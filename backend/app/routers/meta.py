"""元数据接口：静态目录常量与运行时能力描述。

前端据此渲染下拉框、主题选择器、壁纸选择器等，不再硬编码这些枚举。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from fastapi import APIRouter, Depends, Query

from ..core.modules_runtime import module_runtime
from ..db.engine import db
from ..core.deps import get_repos
from ..domain import catalog
from ..domain.cost_basis import DEFAULT_METHOD, METHODS
from ..modules.investment.domain.returns import DEFAULT_RETURN_METHOD, RETURN_METHODS
from ..domain.cycles import cycle_of
from ..domain.hierarchy import category_presets
from ..modules.personal.domain import catalog as personal_catalog
from ..domain.plans import INTERVAL_LABELS, REPAY_METHODS
from ..repositories.repos import Repositories
from ..services import fx as fx_service
from ..services.state import STATE_VERSION

router = APIRouter(prefix="/api", tags=["meta"])


@router.get("/meta", summary="静态目录与预设")
def read_meta(repos: Repositories = Depends(get_repos)) -> dict:
    """静态目录 + **由科目树反合成的分类下拉** + **可自定义的标的类型目录**。

    ``categories`` 不再下发常量表 —— 分类已经是可以增删、可以嵌套的账户了，
    继续下发写死的两层预设会立刻变成第二个真相源（新建的分类不出现、
    删掉的分类还在下拉里招手）。形状沿用 ``{v, lbl, ic}`` 旧契约，
    额外附 ``depth`` / ``disabled``；老前端忽略它们也能跑，只是不缩进。

    ``instrumentKinds`` / ``securityKinds`` 也不再有常量来源：类型的唯一真相源是
    ``instrument_kinds`` 表（设置页可增删改），这里每次请求现读。
    """
    kinds = repos.instrument_kinds.list()
    return {
        "version": STATE_VERSION,
        #: 功能模块开关。前端据此决定：菜单里渲不渲染「投资」、
        #: 路由表里认不认 ``#/investment``、设置页出不出现「投资」标签。
        #: 这是前端**唯一**的开关真相源 —— 前端不要自己去读配置或猜。
        #:
        #: ⚠️ 取的是**运行期**状态（`core/modules_runtime.py`），不是配置文件里写的值。
        #: 曾经这里读的是配置快照，于是设置页点了「停用」之后接口真的 404 了、
        #: 菜单却还在（重取的 meta 里仍是 true）—— 一次 e2e 才把它抓出来。
        #: 判据必须是「此刻到底挂没挂」，配置只是「下次启动该怎样」。
        #: 两者不一致时（手改了 config.yaml 没重启），设置页的「模块管理」标签
        #: 会把差值显示出来，靠的是 `/api/modules` 快照里的 `pending`。
        "modules": module_runtime.snapshot(),
        "accountTypes": personal_catalog.ACCOUNT_TYPES,
        #: 五大会计要素（资产 / 负债 / 权益 / 收入 / 支出）：「新增科目」弹窗
        #: 第一问的性质选择器读它。科目的第一层类型是**这几个**，不是
        #: 「储蓄卡 / 现金」—— 后者是第三层的业务子类型，只对资金叶子有意义。
        "natures": catalog.NATURES,
        "transactionTypes": personal_catalog.TRANSACTION_TYPES,
        #: 任意标的类型的下拉选项（**含现金**）：给「新增标的」表单用 ——
        #: 它既能建货币标的也能建证券标的，所以必须带 currency 这一项。
        "instrumentKinds": catalog.kind_options(kinds),
        #: 买入 / 卖出表单那个「类型」下拉的选项：**只列可交易标的**（不含现金）。
        #: 与 ``instrumentKinds`` 同源，前端不再自己按 ``kind !== 'currency'``
        #: 过滤 —— 那种平行实现，加一种标的类型就会漏一处。
        "securityKinds": catalog.security_kind_options(kinds),
        "categories": category_presets(repos.accounts.list()),
        "tagColors": personal_catalog.TAG_COLORS,
        "accentPresets": personal_catalog.ACCENT_PRESETS,
        "wallpaperPresets": personal_catalog.WALLPAPER_PRESETS,
        "installmentIntervals": personal_catalog.INSTALLMENT_INTERVALS,
        "intervalLabels": INTERVAL_LABELS,
        #: 分期还款方式目录（均摊 / 等额本息 / 等额本金 / 先息后本），
        #: 表单下拉与视图标签的唯一真相源在 ``domain.plans.REPAY_METHODS``。
        "repayMethods": [{"v": key, "lbl": lbl} for key, lbl in REPAY_METHODS.items()],
        "reconciliationStatuses": personal_catalog.RECON_STATUSES,
        #: 持仓成本结转方法（注册表在 ``domain.cost_basis.METHODS``）——
        #: 前端设置页照它渲染下拉，因此新增一种方法只需改领域层一处
        "costMethods": [
            {"v": key, "lbl": meta["lbl"], "desc": meta["desc"]}
            for key, meta in METHODS.items()
        ],
        "defaultCostMethod": DEFAULT_METHOD,
        "returnMethods": [
            {"v": key, "lbl": meta["lbl"], "desc": meta["desc"]}
            for key, meta in RETURN_METHODS.items()
        ],
        "defaultReturnMethod": DEFAULT_RETURN_METHOD,
        "currencies": [
            {"code": c.code, "name": c.name, "symbol": c.symbol, "kind": c.kind}
            for c in repos.currencies.list()
        ],
    }


@router.get("/health", summary="健康检查（含数据库方言信息）")
def health() -> dict:
    info = db.health()
    return {
        "status": "ok" if info.get("ok") else "degraded",
        **info,
    }


@router.get("/meta/cycle-preview", summary="账单周期预览（用于账户表单即时反馈）")
def cycle_preview(
    start_day: int = Query(1, alias="startDay", ge=1, le=28),
    end_day: int = Query(31, alias="endDay", ge=1, le=31),
    on: str | None = Query(None, description="参考日期 YYYY-MM-DD，默认今天"),
) -> dict:
    """不落库的周期推算，供表单边改边看。"""

    class _Probe:
        cycle_start_day = start_day
        cycle_end_day = end_day

    ref = dt.date.fromisoformat(on) if on else dt.date.today()
    cycle = cycle_of(_Probe(), ref)
    return {
        "on": ref.isoformat(),
        "cycle": cycle.to_dict(),
        "label": cycle.label,
    }


@router.get("/meta/fx-preview", summary="兑币折算预览（用于兑币表单即时反馈）")
def fx_preview(
    from_currency: str = Query(..., alias="fromCurrency", min_length=1, max_length=8,
                               description="转出币种"),
    to_currency: str = Query(..., alias="toCurrency", min_length=1, max_length=8,
                             description="转入币种"),
    amount: Decimal | None = Query(None, ge=0, description="转出金额，可选"),
    to_amount: Decimal | None = Query(None, ge=0, alias="toAmount",
                                      description="转入金额，可选；缺省按中间价推算"),
    on: str | None = Query(None, description="参考日期 YYYY-MM-DD，默认今天"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    """不落库的折算推算，供「记一笔 · 兑币」边填边看。

    与落库口径完全一致：同一个 ``base_rate_micro`` 取汇率、同一个 ``base_minor``
    算本位币金额、同一个点差公式算汇兑损益，因此表单上显示的数字就是最终写入的数字。
    """
    ref = dt.date.fromisoformat(on) if on else dt.date.today()
    return fx_service.preview_exchange(
        repos, from_currency, to_currency,
        on_date=ref, amount=amount, to_amount=to_amount,
    )


# 注：`GET /api/db/info` 已迁到 `routers/database.py` —— 它现在返回的是
# 「数据库设定总览」（含待生效驱动、可切换项），和 /api/db/driver、/api/db/test
# 同属一族，放在一起才不会一半在 meta、一半在别处。
