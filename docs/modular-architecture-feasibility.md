# 架构构想可行性评估报告：三层模块化拆分

## 一、构想概述

核心目标是将当前单体架构拆分为**三层分离**的模块化架构：

1. **底层基础层（核心账务引擎）**：标的商品模型、分类即账户、复式记账、先进先出法/移动加权平均法
2. **个人记账模块**：在底层之上构建的个人消费记账功能（分期、对账、账单周期、统计分析等）
3. **未来扩展层**：企业记账、ERP系统等，同样基于底层基础层构建，与个人记账互不干扰

设计意图：让个人记账系统不影响到企业级功能模块，为后续支持企业记账、ERP系统以及可能的其他方向做铺垫。

## 二、可行性判断：可行，且当前架构已具备良好的拆分基础

### 2.1 已有的有利条件

项目在架构上已经做了大量正确的决策，这些决策恰好是模块化拆分的前提：

**1. 领域层已是纯函数、零IO**

`domain/` 下所有模块不 import `db`，汇率/成本等需要 IO 的数据由服务层注入。这意味着核心账务规则（`double_entry`、`cost_basis`、`balances`、`hierarchy`、`money`）天然就是一个**可独立复用的计算内核**。

**2. 分录全量重建机制**

任何写操作后调用 `rebuild_journal()`，清空并全量重建所有分录。这意味着底层账务引擎不需要知道"谁在调用它"，只要给它数据，它就能算出正确的分录——这正是企业记账和个人记账可以共用同一引擎的关键。

**3. 科目树（邻接表）的通用性**

五个根科目（资产/负债/权益/收入/支出）是会计恒等式的结构化表达，个人和企业都适用。`nature`（财务元类别）与 `type`（业务子类型）的正交设计，允许不同场景定义不同的 `type` 集合而不改动底层结构。

**4. 标的商品模型的通用性**

`Currency` 表已升级为"标的注册表"，`kind` 字段支持 currency/stock/fund/bond/future。这个模型对企业记账（存货、固定资产）同样适用，只需扩展 `kind` 和对应的成本结转方法。

**5. 成本结转方法注册表**

`METHODS = {"wavg": ..., "fifo": ...}` 是注册表模式，新增方法只需写一个分支并登记。企业记账需要的"个别计价法"、"月末一次加权平均"等可以按同一模式扩展。

### 2.2 需要解决的关键耦合点

虽然基础良好，但当前代码中存在以下耦合，需要逐步拆解：

| 耦合点 | 位置 | 问题描述 | 拆分难度 |
|--------|------|----------|----------|
| **catalog.py 硬编码个人分类树** | `CATEGORY_TREE`、`DEFAULT_ACCOUNTS` | 支出分类（餐饮/交通/购物...）和默认账户（现金钱包/支付宝...）是个人记账专属数据，混在了底层常量里 | 低 — 移到个人记账模块的种子数据 |
| **seed.py 混合播种** | `services/seed.py` | 系统科目（root_asset等）和个人示例数据（iPhone分期/健身分期）在同一个播种流程里 | 低 — 拆成核心播种 + 模块播种 |
| **Transaction.type 个人化** | `models.py` | 交易类型 `expense/income/transfer/exchange/buy/sell` 覆盖了个人场景，企业可能需要 `purchase/sale/payroll/depreciation` 等 | 中 — 需要设计类型扩展机制 |
| **Account.type 个人化** | `catalog.py` | `cash/debit/credit/loan/invest/wallet/other` 是个人账户类型，企业需要 `ar/ap/inventory/fixed_asset` 等 | 中 — 同上 |
| **installments/reconciliation 个人化** | `domain/` | 分期付款和账单周期对账是个人消费场景特有功能 | 低 — 本身已是独立模块 |
| **analytics 个人化** | `domain/analytics.py` | 统计聚合（月度趋势/分类构成/账户结构）偏向个人消费分析 | 中 — 企业需要不同的分析维度 |
| **ledger.py 巨型服务** | `services/ledger.py` (82KB) | 所有写操作混在一起，个人和企业记账的业务规则会互相污染 | 高 — 需要按模块拆分服务层 |

## 三、推荐的目标架构

```
backend/
  app/
    core/                          # ← 底层基础层（核心账务引擎）
      domain/
        money.py                   # 金额/汇率/数量精确换算
        balances.py                # 余额与净资产计算
        hierarchy.py               # 科目树工具
        double_entry.py            # 复式记账分录生成
        cost_basis.py              # 持仓成本结转（FIFO/WAvg）
        closing.py                 # 月末结账
        cycles.py                  # 会计期间工具
      db/
        models.py                  # 核心ORM模型（精简版）
        engine.py
        dialects.py
      repositories/
        base.py
        core_repos.py              # 核心仓储（账户/交易/凭证/汇率）
      schemas/
        core_contracts.py          # 核心数据契约

    modules/                       # ← 功能模块层
      personal/                    # 个人记账模块
        domain/
          catalog.py               # 个人分类树种子、个人账户类型
          installments.py          # 分期付款
          reconciliation.py        # 账单周期对账
          analytics.py             # 个人消费统计
        services/
          ledger.py                # 个人记账写操作
          state.py                 # 个人记账状态快照
          seed.py                  # 个人示例数据播种
        routers/
          accounts.py
          transactions.py
          installments.py
          ...
        schemas/
          personal_contracts.py

      enterprise/                  # ← 未来：企业记账模块
        domain/
          catalog.py               # 企业科目体系（ERP标准科目）
          inventory.py             # 存货核算
          depreciation.py          # 固定资产折旧
          payroll.py               # 工资核算
        services/
          ...
        routers/
          ...

    shared/                        # ← 跨模块共享
      catalog.py                   # 通用常量（根科目、系统科目、标的类型注册）
      fx.py                        # 汇率服务（个人和企业都需要）
      serializers.py               # 通用序列化器
```

### 3.1 核心层边界定义

核心层只保留"任何记账场景都需要的"东西：

- **科目树结构**：五个根科目（资产/负债/权益/收入/支出）、邻接表树工具、叶子口径
- **复式记账**：分录生成、借贷平衡校验、期初建账、月末结转
- **成本结转**：FIFO/WAvg 方法注册表、持仓账本回放
- **金额精度**：minor/micro/qty_minor 三档缩放体系
- **标的注册表**：Currency 表结构（kind 字段）、InstrumentKind 目录
- **会计期间**：期间划分、结账/反结账、期间锁定

任何带"消费"、"分期"、"账单"字样的功能都属于个人模块。

### 3.2 个人记账模块边界

- **个人分类树种子**：餐饮/交通/购物/居住等支出分类，工资/奖金等收入分类
- **个人账户类型**：cash/debit/credit/loan/invest/wallet/other
- **个人交易类型**：expense/income/buy/sell（transfer/exchange 属于核心层）
- **分期付款**：installments 域模块、分期计划推算
- **账单周期对账**：cycles 域模块、reconciliation 域模块
- **个人统计分析**：月度趋势/分类构成/账户结构/币种分布
- **个人示例数据播种**：默认账户/标签/分组/示例流水

## 四、拆分路径（渐进式，不破坏现有功能）

### Phase 1：识别与隔离（低风险，高收益）

**目标**：将个人记账专属数据从核心层物理分离，不改变任何运行时行为。

**步骤**：

1. **将 `catalog.py` 拆分为核心常量 + 个人常量**
   - 核心层保留：`ROOT_ACCOUNTS`、`CURRENCY_KIND`、`HOLDING_FLAG`、`INVEST_PNL_ACCOUNT`、`DEFAULT_INSTRUMENT_KINDS`、`TAG_COLORS`、`ACCENT_PRESETS`、`INSTALLMENT_INTERVALS`、`RECON_STATUSES`、`WALLPAPER_PRESETS`
   - 个人模块迁出：`CATEGORY_TREE`、`DEFAULT_ACCOUNTS`、`DEFAULT_GROUPS`、`DEFAULT_TAGS`、`DEFAULT_PARTIES`、`ACCOUNT_TYPES`（个人化的 `cash/wallet/credit` 等）、`TRANSACTION_TYPES`（个人化的 `expense/income` 等）

2. **将 `seed.py` 拆分为核心播种 + 个人播种**
   - 核心播种：系统科目（root_asset等）、gl_fx/gl_equity/gl_closing、默认币种、标的类型目录
   - 个人播种：分类树、默认账户、默认标签、默认分组、示例流水

3. **将 `installments.py`、`reconciliation.py`、`cycles.py` 标记为个人模块**
   - 这三个模块已经是独立的，只需物理移动 + 调整 import 路径

**验证标准**：拆分后所有现有测试通过，前端行为不变。

### Phase 2：服务层拆分（中等风险）

**目标**：将 `ledger.py` 和 `state.py` 按模块职责拆分。

**步骤**：

1. **将 `ledger.py` 按职责拆分**
   - 核心写操作（账户CRUD、交易CRUD、凭证重建）留在核心层
   - 个人特有写操作（分期付款管理、对账标记）迁到个人模块

2. **将 `analytics.py` 迁到个人模块**
   - 企业的统计分析维度完全不同（应收账款账龄、存货周转率等）

3. **将 `state.py` 拆分**
   - 核心状态（试算平衡、科目余额）留在核心层
   - 个人仪表盘（消费趋势、分类构成）迁到个人模块

**验证标准**：拆分后所有现有测试通过，API 响应结构不变。

### Phase 3：简化扩展点（砍掉过度设计）

**目标**：用最简单的方式让核心层保持业务无关性，不引入注册表、装饰器、策略模式或事件总线等间接层。

**核心原则**：模块主动调用核心原语（`modules → core`），而不是核心层回调模块。依赖方向天然正确，不需要任何机制来"反转"依赖。

**步骤**：

1. **类型系统：字符串 + 本地校验，不要动态注册表**
   - 核心层 `Transaction.type` 和 `Account.type` 在数据库里就是普通的 `String` 字段，核心层不做任何特定类型的枚举强校验
   - 个人模块在自己的 `domain/catalog.py` 里硬编码业务类型枚举
   - 防线前置：在前端请求到达后端的接口层（routers）或服务层（services/ledger.py）时，用 Pydantic 或简单 if 语句拦截非法类型
   - 核心层保持了绝对的业务无关性，且没有写一行多余的注册表代码

   ```python
   # modules/personal/domain/catalog.py
   PERSONAL_TX_TYPES = {"expense", "income", "buy", "sell", "transfer"}

   # modules/personal/services/ledger.py
   if tx.type not in PERSONAL_TX_TYPES:
       raise ValueError("不支持的个人交易类型")
   ```

2. **分录生成器：乐高积木模式，不要策略模式**
   - 核心层 `double_entry.py` 退化为纯粹的"财务算盘"——只提供最基础的原语（如 `create_line(account, amount)` 和 `assert_balanced(lines)`），不关心这笔钱是买菜还是发工资
   - 个人模块负责编排：在 `modules/personal/services/ledger.py` 里用直白的 if-else 配合核心层原语生成分录
   - `assert_balanced` 作为核心层硬锁，仍然牢牢守住"借贷必须平衡"这条财务底线
   - 全量重建的入口也由模块层驱动：个人模块的 `rebuild_journal` 调用 `prepare_personal_journal`，企业模块的调用 `prepare_enterprise_journal`

   ```python
   # core/domain/double_entry.py — 只提供积木
   def create_line(account_id, direction, currency, amount_minor, ...):
       """构造一条分录行。"""
       return {...}

   def assert_balanced(lines):
       """借贷必须平衡，否则抛错。核心层硬锁。"""
       debit_sum = sum(l["base_amount_minor"] for l in lines if l["direction"] == "debit")
       credit_sum = sum(l["base_amount_minor"] for l in lines if l["direction"] == "credit")
       if debit_sum != credit_sum:
           raise ValueError(f"借贷不平：借 {debit_sum} ≠ 贷 {credit_sum}")

   # modules/personal/services/ledger.py — 模块负责编排
   from core.domain.double_entry import create_line, assert_balanced

   def prepare_personal_journal(tx):
       lines = []
       if tx.type == "expense":
           lines.append(create_line(tx.account_id, "debit", tx.currency, tx.amount_minor, ...))
           lines.append(create_line(tx.category, "credit", tx.currency, tx.amount_minor, ...))
       elif tx.type == "buy":
           # 买入的特殊逻辑直接写在这里
           pass
       assert_balanced(lines)  # 核心层硬锁兜底
       return lines
   ```

3. **依赖关系：单向硬编码依赖，不要事件总线或 DI 容器**
   - 依赖方向就是 `modules/ → shared/ → core/`，直接 import，不需要任何间接层
   - 不引入事件总线（Event Bus）或依赖注入（DI）容器
   - 模块之间不通信——个人模块和企业模块各自独立，互不感知
   - 如果未来确实需要跨模块协作，再按需引入，不预先设计

**验证标准**：个人模块的分录生成逻辑与现有行为完全一致；核心层只提供 `create_line` + `assert_balanced` 等原语，不包含任何业务类型判断。

### Phase 3 补充：依赖方向防护

**目标**：在 Phase 2 服务层拆分完成后，通过工具链强制约束依赖方向，防止核心层被模块层反向污染。

**实现方式**：

1. **flake8 自定义规则 + CI/CD 门禁**
   - 依赖方向只能是 `modules/ → shared/ → core/`，反向依赖一律报错
   - 在 `core/` 中扫出任何指向 `modules/` 的 import，直接在 CI/CD 阶段拦截
   - 可通过 `flake8-import-order` 或自定义 `flake8` 插件实现，也可用 `import-linter` 等专门工具

2. **典型配置示例（import-linter）**
   ```ini
   [importlinter]
   root_package = app

   [importlinter:contract:layering]
   name = Layered architecture
   type = layers
   layers =
       app.modules
       app.shared
       app.core
   ```
   任何违反 `modules → shared → core` 方向的 import 都会在 CI 中报错。

3. **适用时机**
   - Phase 2 拆分完成后立即引入，因为此时 `core/`、`shared/`、`modules/` 的物理边界已确立
   - Phase 1 不需要，因为此时文件还在原位，依赖关系尚未隔离

## 五、风险评估

| 风险 | 等级 | 说明 | 缓解措施 |
|------|------|------|----------|
| **分录编排逻辑分散到各模块** | 中 | 分录生成从核心层下放到模块层后，如果个人和企业模块有相似的"买入"逻辑，可能产生重复代码 | 等真正出现重复时再提取共享函数到 `shared/`，不预先抽象；核心层 `assert_balanced` 硬锁确保无论怎么编排都不会破坏借贷平衡 |
| **科目树被多模块污染** | 中 | 个人和企业的科目如果混在同一棵树里，会导致统计和结账混乱 | 每个模块维护自己的科目子树，根科目共享但子树隔离 |
| **成本结转方法扩展失控** | 中 | 企业可能需要个别计价法、计划成本法等，与现有的 FIFO/WAvg 逻辑差异大 | 保持注册表模式，新方法必须实现统一接口（`sell_costs` + `positions`） |
| **拆分过程中破坏现有功能** | 中 | 物理移动文件和调整 import 路径容易引入隐蔽 bug | 渐进式拆分，每一步都跑全量测试 |
| **核心层被模块层反向污染** | 中 | 拆分后核心层代码无意中 import 了 modules/ 下的内容，破坏分层约束 | Phase 2 后引入 import-linter / flake8 自定义规则，CI/CD 阶段强制拦截 `core/ → modules/` 的反向依赖 |
| **过度设计** | 低 | 在没有企业模块的情况下过早抽象，增加复杂度 | Phase 3 已简化为"字符串+本地校验"和"乐高积木"模式，不引入注册表/装饰器/事件总线等任何间接层 |

## 六、结论与建议

**构想完全可行**，而且当前架构的 DDD 分层、领域层零 IO、分录全量重建等设计决策，已经为模块化拆分打下了坚实的基础。

**关键建议**：

1. **先做物理隔离（Phase 1），再做简化扩展（Phase 3）**。不要在没有企业模块需求的情况下过早抽象——那只会增加复杂度而不产生价值。

2. **核心层的边界要严格**。核心层只保留"任何记账场景都需要的"东西：科目树结构、复式记账原语、成本结转、金额精度。任何带"消费"、"分期"、"账单"字样的功能都属于个人模块。

3. **类型系统用"字符串 + 本地校验"，不要动态注册表**。核心层 `Transaction.type` / `Account.type` 就是普通 String 字段，不做枚举强校验。各模块在自己的 `domain/catalog.py` 里硬编码业务类型枚举，在 routers/services 层用 Pydantic 或 if 语句拦截非法类型。核心层保持绝对业务无关性，零多余代码。

4. **分录生成用"乐高积木"模式，不要策略模式或注册表**。核心层 `double_entry.py` 只提供原语（`create_line` + `assert_balanced`），不识别业务类型。模块层在自己的 services 里用直白 if-else 编排分录，最后调用 `assert_balanced` 硬锁兜底。依赖方向天然正确（模块 → 核心），不需要任何间接层来反转依赖。

5. **依赖关系用单向硬编码 import，不要事件总线或 DI 容器**。`modules/ → shared/ → core/` 直接 import，模块之间不通信。如果未来确实需要跨模块协作，再按需引入。

6. **`assert_balanced` 是核心层最关键的守门人**。无论哪个模块编排的分录，最终都必须通过 `assert_balanced` 的借贷平衡校验。这个约束不能放松。

7. **前端也需要对应拆分**。当前 `app.js`（236KB）把所有 UI 逻辑混在一起，未来需要按模块拆分前端代码。但这可以后做——先拆后端，前端通过 API 适配层保持兼容。

8. **Phase 2 完成后立即引入依赖方向检查工具**。用 `import-linter` 或 `flake8` 自定义规则强制约束 `modules/ → shared/ → core/` 的依赖方向，在 CI/CD 阶段拦截任何 `core/ → modules/` 的反向 import。物理边界一旦确立就必须用工具锁死，否则随着代码增长迟早会被突破。

## 七、核心层与个人模块的归属清单

### 7.1 核心层（`core/`）

| 模块 | 当前路径 | 核心层职责 | 备注 |
|------|----------|------------|------|
| `money.py` | `domain/money.py` | 金额/汇率/数量精确换算 | 无需改动 |
| `balances.py` | `domain/balances.py` | 余额与净资产计算 | 需移除个人化的 `ACCOUNT_TYPES` 引用 |
| `hierarchy.py` | `domain/hierarchy.py` | 科目树工具 | 无需改动 |
| `double_entry.py` | `domain/double_entry.py` | 复式记账原语提供者 | Phase 3 退化为"财务算盘"：只提供 `create_line` + `assert_balanced` 等原语，业务编排下放到模块层 |
| `cost_basis.py` | `domain/cost_basis.py` | 持仓成本结转 | 无需改动 |
| `closing.py` | `domain/closing.py` | 月末结账 | 无需改动 |
| `cycles.py` | `domain/cycles.py` | 会计期间工具 | 通用日期工具，核心层保留 |

### 7.2 个人记账模块（`modules/personal/`）

| 模块 | 当前路径 | 迁移目标 | 备注 |
|------|----------|----------|------|
| `installments.py` | `domain/installments.py` | `modules/personal/domain/` | 个人消费场景特有 |
| `reconciliation.py` | `domain/reconciliation.py` | `modules/personal/domain/` | 个人账单对账 |
| `analytics.py` | `domain/analytics.py` | `modules/personal/domain/` | 个人消费统计 |
| `catalog.py`（个人部分） | `domain/catalog.py` | `modules/personal/domain/catalog.py` | 分类树种子、个人账户/交易类型 |
| `seed.py`（个人部分） | `services/seed.py` | `modules/personal/services/seed.py` | 示例数据播种 |
| `ledger.py`（个人部分） | `services/ledger.py` | `modules/personal/services/ledger.py` | 分期/对账等个人写操作 |
| `state.py`（个人部分） | `services/state.py` | `modules/personal/services/state.py` | 个人仪表盘 |

### 7.3 共享层（`shared/`）

| 模块 | 当前路径 | 共享层职责 | 备注 |
|------|----------|------------|------|
| `fx.py` | `services/fx.py` | 汇率中间价与结算汇率解析 | 个人和企业都需要 |
| `fx_pnl.py` | `services/fx_pnl.py` | 已实现汇兑损益读取 | 个人和企业都需要 |
| `serializers.py` | `services/serializers.py` | ORM → JSON 序列化 | 通用序列化器 |
| `journaling.py` | `services/journaling.py` | 分录重建编排 | 核心操作，但被所有模块共享 |
| `journal.py` | `services/journal.py` | 分录读取口径 | 同上 |
| `positions.py` | `services/positions.py` | 持仓读模型 | 投资场景通用 |
| `database.py` | `services/database.py` | 数据库管理 | 基础设施 |