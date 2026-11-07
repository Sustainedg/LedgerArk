"""元数据接口：静态目录常量与运行时能力描述。

前端据此渲染下拉框、主题选择器、壁纸选择器等，不再硬编码这些枚举。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response

from ..core.changelog import changelog
from ..core.config import settings
from ..core.deps import get_current_user
from ..core.modules_runtime import module_runtime
from ..services.module_states import compute_module_states, effective_module_states
from ..db.engine import db
from ..core.deps import get_repos
from ..domain import catalog
from ..domain.cost_basis import DEFAULT_METHOD, METHODS
from ..domain.double_entry import SHARE_SUMMARY_VERBS
from ..modules.investment.domain.returns import DEFAULT_RETURN_METHOD, RETURN_METHODS
from ..domain.cycles import cycle_of
from ..domain.hierarchy import category_presets
from ..modules.personal.domain import catalog as personal_catalog
from ..domain.plans import (
    BASIS_MONTHLY,
    DAY_COUNT_BASES,
    EQUAL_PAYMENT,
    EQUAL_PRINCIPAL,
    INTEREST_FIRST,
    INTERVAL_LABELS,
    REPAY_METHODS,
    summary,
)
from ..domain.money import to_micro, to_minor
from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from ..services import fx as fx_service
from ..services import architecture_docs
from ..services.architecture_docs import MESSAGE_UNAVAILABLE
from ..services.architecture_render import RenderError, render_document
from ..services.state import STATE_VERSION, json_safe
from ..schemas.contracts import (
    ArchitectureDocumentDetail,
    ArchitectureDocumentList,
    ArchitectureOutlineItem,
)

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
    # 科目表 / 类型目录按**账本类型**分派：企业账本下发企业侧目录
    # （含 voucher 借贷凭证类型、库存现金 / 银行存款账户类型），
    # 个人账本维持原样。读不到账本（异常上下文）回退 personal —— 与
    # ``services.module_states`` 同一回退姿态。
    ledger = repos.ledgers.get(repos.ledger_id) if repos.ledger_id else None
    ledger_kind = getattr(ledger, "kind", None) or "personal"
    if ledger_kind in ("enterprise", "team"):
        from ..modules.enterprise.domain import catalog as enterprise_catalog
        account_types = enterprise_catalog.ACCOUNT_TYPES
        transaction_types = enterprise_catalog.TRANSACTION_TYPES
    else:
        account_types = personal_catalog.ACCOUNT_TYPES
        transaction_types = personal_catalog.TRANSACTION_TYPES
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
        "modules": effective_module_states(repos),
        #: 当前账本类型（personal / enterprise / team）：前端据此分派
        #: 「记一笔」表单形态（业务化表单 vs 借贷凭证表单）。
        "ledgerKind": ledger_kind,
        "accountTypes": account_types,
        #: 五大会计要素（资产 / 负债 / 权益 / 收入 / 支出）：「新增科目」弹窗
        #: 第一问的性质选择器读它。科目的第一层类型是**这几个**，不是
        #: 「储蓄卡 / 现金」—— 后者是第三层的业务子类型，只对资金叶子有意义。
        "natures": catalog.NATURES,
        "transactionTypes": transaction_types,
        #: 转账往来类型目录（内转 / 借款 / 还款 / 垫付 / 报销 / 收款 / 预付）。
        #: **只给个人账本下发**：企业 / 团队账本的「记一笔」是借贷凭证表单，
        #: 没有转账页签，也就没有这层语义（本功能明确只做个人侧）。
        #: 前端拿不到这个键时下拉渲染为空 —— 天然不越界，无需前端再判账本类型。
        "transferTypes": (
            personal_catalog.TRANSFER_TYPES if ledger_kind == "personal" else []
        ),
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
        #: 分期计息基准（按月 / 360 天 / 365 天）。**等额本息不支持**——
        #: 它的月供是合同约定固定额，换基准日只会让「合同额」与「按基准日
        #: 算出来的息」互相矛盾，所以表单里对等额本息置灰并说明原因。
        "dayCountBases": [{"v": key, "lbl": lbl} for key, lbl in DAY_COUNT_BASES.items()],
        #: 哪些还款方式支持按日计息基准（前端据此置灰下拉）
        "dayCountMethods": [EQUAL_PRINCIPAL, INTEREST_FIRST],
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
        #: 收入分摊三型的中文名（收款挂账 / 摊销确认收入 / 提前终止退款）。
        #: 凭证摘要（后端）与流水页徽标（前端）共用同一套措辞 ——
        #: 原先前端硬编码一份，已经与后端漂移（"摊销确认" vs "摊销确认收入"）。
        "shareTypeLabels": SHARE_SUMMARY_VERBS,
    }


@router.get("/health", summary="健康检查（含数据库方言信息）")
def health() -> dict:
    info = db.health()
    return {
        "status": "ok" if info.get("ok") else "degraded",
        **info,
    }


@router.get("/meta/version-history", summary="版本历史（设置页「系统信息 → 版本历史」）")
def version_history() -> dict:
    """逐版本的变更记录，由新到旧。

    数据源是 ``core/changelog.py`` 的静态表 —— **与版本号同处一个目录**，
    这样「当前版本」与「最新一条记录」不会各自漂移（详见该模块开头的说明）。

    ⚠️ 刻意**不**做「从 git 历史自动生成」：部署环境可能没有 ``.git``，
    而提交信息写的是给贡献者看的工程黑话，这一页的读者是用户。
    """
    return changelog()


@router.get("/meta/architecture", summary="系统架构文档清单（设置 → 系统信息 → 系统架构）")
def architecture_documents(
    response: Response,
    _user=Depends(get_current_user),
) -> ArchitectureDocumentList:
    """固定五份文档的清单与逐份状态。

    正文不在这里下发；前端按标签再取 ``/api/meta/architecture/{docId}``。
    只读、登录可读、不缓存（AC-4：改 docs/架构 后刷新即新）。
    """
    response.headers["Cache-Control"] = "no-store"
    return ArchitectureDocumentList(
        schema_version=1,
        documents=architecture_docs.list_documents(settings.architecture_docs_dir),
    )


@router.get(
    "/meta/architecture/{docId}",
    summary="系统架构单份正文（服务端渲染并消毒）",
)
def architecture_document(
    response: Response,
    doc_id: str = Path(..., alias="docId"),
    _user=Depends(get_current_user),
) -> ArchitectureDocumentDetail:
    """按清单 id 读取并渲染一份文档。

    未知 id → 404（稳定英文码）；文件缺失 / 超限 / 读取或渲染失败仍 200，
    以 ``status`` 表达降级，页面只降这一份、不白屏。
    """
    response.headers["Cache-Control"] = "no-store"
    spec = architecture_docs.get_spec(doc_id)
    if spec is None:
        raise HTTPException(status_code=404, detail="architecture_doc_not_found")

    read = architecture_docs.read_document(settings.architecture_docs_dir, spec)
    status = read.status
    message = read.message
    html: str | None = None
    outline: list[ArchitectureOutlineItem] = []

    if status == "available" and read.source is not None:
        try:
            rendered = render_document(spec.kind, read.source, spec.id)
        except RenderError:
            # 单份渲染失败只降级该份；绝不回退到原文或跳过消毒。
            status = "unavailable"
            message = MESSAGE_UNAVAILABLE
        else:
            html = rendered.html
            outline = [
                ArchitectureOutlineItem(level=i.level, text=i.text, anchor=i.anchor)
                for i in rendered.outline
            ]

    return ArchitectureDocumentDetail(
        id=spec.id,
        title=spec.title,
        kind=spec.kind,
        status=status,
        html=html,
        outline=outline,
        message=message,
    )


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


@router.get("/meta/plan-preview", summary="分期还款计划试算（不落库）")
@json_safe
def plan_preview(
    total_amount: Decimal = Query(Decimal("0"), alias="totalAmount", ge=0),
    periods: int = Query(12, ge=1, le=600),
    fee_rate: Decimal = Query(Decimal("0"), ge=0, alias="feeRate",
                              description="小数形式：0.01 表示 1%"),
    interval: str = Query("monthly"),
    repay_method: str = Query("flat", alias="repayMethod"),
    day_count_basis: str = Query(BASIS_MONTHLY, alias="dayCountBasis"),
    start_date: dt.date | None = Query(None, alias="startDate"),
) -> dict:
    """按还款方式试算排期，**不落库**，供分期表单边填边看。

    🚨 试算必须调 ``domain.plans`` 这一个算法实现，不能在前端另写一份：
    复制一份公式就会出现「表单预览与保存后的计划对不上」，而用户没有任何办法
    判断哪一份是对的 —— 这正是本次功能返工的根因（利率单位在前端被当成百分数
    填写、后端按小数解释，相差 100 倍，试算若各算各的就永远查不出来）。

    ``feeRate`` 的单位与 ``InstallmentIn.fee_rate`` 一致（**小数**：0.01 = 1%）；
    表单负责把「用户填的百分数」换算成小数再传进来。
    """
    if interval not in {"monthly", "biweekly", "quarterly"}:
        raise RepositoryError(f"未知分期间隔：{interval}", 400)
    if repay_method not in REPAY_METHODS:
        raise RepositoryError(f"未知还款方式：{repay_method}", 400)
    if day_count_basis not in DAY_COUNT_BASES:
        raise RepositoryError(f"未知计息基准：{day_count_basis}", 400)

    #: 用 ``SimpleNamespace`` 而不是「class 体里赋同名字段」：类体不参与闭包，
    #: ``class P: periods = periods`` 会直接 NameError（同名的 cycle-preview
    #: 探针之所以写成 `_Probe` + 独立属性名，就是踩过这个坑）。
    probe = SimpleNamespace(
        periods=periods,
        total_amount_minor=to_minor(total_amount),
        fee_rate_micro=to_micro(fee_rate),
        paid_periods=0,
        start_date=start_date or dt.date.today(),
        interval=interval,
        repay_method=repay_method,
        day_count_basis=day_count_basis,
    )

    info = summary(probe)
    rows = info.pop("rows")
    return {
        "rows": [
            {**row, "dueDate": row["dueDate"].isoformat()} for row in rows
        ],
        "summary": {k: v for k, v in info.items()},
    }


# 注：`GET /api/db/info` 已迁到 `routers/database.py` —— 它现在返回的是
# 「数据库设定总览」（含待生效驱动、可切换项），和 /api/db/driver、/api/db/test
# 同属一族，放在一起才不会一半在 meta、一半在别处。
