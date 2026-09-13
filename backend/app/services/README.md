# 服务层 · services

> **业务编排层**：把「仓储（取数/落库）」「领域（算）」和「序列化（出参）」串成一次完整用例。
> 路由层只负责收参数、调这里、包响应——所有业务规则都在这一层或更下层。

---

## 职责边界

**做**
- 校验业务规则（金额为正、转账两账户不能相同、换汇必须跨币种、基准币种不可删、重复标签被拒……）
- 把十进制金额/汇率转成整数最小单位后落库
- 解析结算汇率（显式传入 > 中间价 > Currency.rate）并计算本位币金额
- 处理跨资源副作用（删账户时解除流水关联、删分组时清空组内账户……）
- 任何写操作后全量重建会计分录（`_rebuild_journal`）
- 组织读接口的聚合结果（快照 / 总览 / 统计）
- 把 ORM 对象交给 `serializers` 转成前端既有结构

**不做**
- 定义 HTTP 路由与状态码（→ `routers`）
- 直接写 SQL（→ `repositories`）
- 纯算法（→ `domain`）

---

## 文件清单

| 文件 | 分工 | 关键符号 |
| --- | --- | --- |
| `ledger.py` | **写**：所有变更操作的唯一入口 | `create/update/delete_account`、`*_group`、`*_tag`、`*_party`、`*_currency`、`*_transaction`（含 `exchange` 换汇）、`*_reconciliation`、`adjust_reconciliation`、`pay_installment_period`、`settle_installment`、`toggle_installment_status`、`update_settings`、`reset_to_demo`、`clear_all`、`export_state`、`import_state`、`installment_with_summary`、`_prepare_transaction`、`_rebuild_journal` |
| `state.py` | **读**：状态快照与聚合 | `build_state`、`build_dashboard`、`build_stats`、`build_transaction_page`、`build_installment_detail`、`resolve_period`、`rate_map`（优先中间价）、`currency_symbols`、`STATE_VERSION` |
| `serializers.py` | 出参整形 | `account_out`（含 `nature`）、`transaction_out`（含 `toAmount`/`rate`/`baseAmount`）、`installment_out`、`reconciliation_out`、`group_out`、`tag_out`、`party_out`、`currency_out`、`settings_out`（含 `settlementRateSource`）、`money_map`、`decimal_payload` |
| `seed.py` | 首次启动引导 | `ensure_bootstrapped`、`seed_reference_data`、`seed_demo_ledger`、`_ensure_system_accounts` |
| `fx.py` | 汇率中间价与结算汇率解析 | `mid_rate_micro`、`resolve_settlement_rate`、`mid_rate_map`、`MID_SOURCE` |
| `journaling.py` | 会计分录重建编排 | `rebuild_journal` |
| `__init__.py` | — | 层说明 |

---

## 三个值得记住的设计点

### 1. 写走 ledger、读走 state

| | 入口 | 典型调用 |
| --- | --- | --- |
| 写 | `services/ledger.py` | `POST /api/accounts` → `ledger.create_account()` |
| 读 | `services/state.py` | `GET /api/state` → `state.build_state()` |

`state.py` 里的 `@json_safe` 装饰器负责在出口把 `Decimal` 等类型转成 JSON 可序列化值，
并对返回值做缓存友好的处理。

### 2. 出参不走 Pydantic，走 serializers

入参用 Pydantic（`schemas/`），**出参用 `serializers.py` 显式构造字典**。
原因：需要精确控制 JSON 形状——字段名、金额的十进制表示、`YYYY-MM-DD` 日期格式，
都要与迁移前 `app.js` 里的对象字面量**完全一致**，前端渲染代码才能原样保留。

### 3. seed 与旧前端一一对应

`seed.py` 对应迁移前的 `app.js` 的 `defaultDB` / `seedTransactions` /
`seedInstallments` / `seedReconciliations`，保证老用户升级后看到的示例数据不变。

---

## 依赖关系

- **依赖**：`repositories`、`domain`、`db`（仅取模型类与 `new_id`）、`core`（间接）
- **被依赖**：`routers`、`main.py`（调 `ensure_bootstrapped`）
- **不变式**：服务层**不能** import `routers`；也不能直接 `session.execute()` 写 SQL
- **分录重建**：所有写操作（交易/账户/币种/设置变更）后调用 `_rebuild_journal()`，
  它委托 `journaling.rebuild_journal()` 全量清空并重新演算分录（含汇兑损益）

---

## 一次写操作的典型流程

```python
# 路由
def create_transaction(payload: TransactionIn, repos = Depends(get_repos)):
    return ledger.create_transaction(repos, payload.model_dump())

# 服务：校验 → 换算 → 落库 → 重建分录 → 整形输出
def create_transaction(repos, payload):
    data = _prepare_transaction(repos, payload, partial=False)   # 校验 + 金额换算 + 汇率解析
    row = repos.transactions.create(data)                        # 走仓储
    _rebuild_journal(repos)                                      # 全量重建会计分录
    return S.transaction_out(row)                                # 统一出参
```

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 加一条业务校验 | 对应 `_prepare_*()` 私有函数，抛 `RepositoryError("…")` |
| 加一个写接口 | `ledger.py` 加函数 → `routers/` 加路由 → 契约层加 `*In` 模型 |
| 改某个接口的返回字段 | `serializers.py`（改完前端字段名要同步，见前端 `js/`） |
| 加一个只读聚合 | `domain/analytics.py` 算 → `state.py` 组织 → 路由暴露 |
| 改初始/示例数据 | `seed.py`（注意：仅对空库生效） |
