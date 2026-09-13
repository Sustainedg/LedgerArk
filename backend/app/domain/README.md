# 领域层 · domain

> **纯函数业务算法**：不碰数据库、不碰 HTTP、不碰全局状态。
> 输入是普通值/ORM 对象，输出是 `Decimal`、`dict`、`list`。
> 这一层是**可以单独拿去写单元测试**的层——因为它没有任何 IO。

---

## 职责边界

**做**
- 金额与汇率的精确换算、格式化
- 余额、净资产、账户符号规则
- 账单周期推算
- 分期还款计划推算
- 统计聚合（月度趋势、分类占比、排行、结构分布）

**不做**
- 读写数据库（→ `repositories`）
- 编排多个步骤 / 抛业务异常（→ `services`）
- 决定 JSON 长什么样（→ `services/serializers.py`）

---

## 文件清单

| 文件 | 关键符号 | 职责 |
| --- | --- | --- |
| `money.py` | `MONEY_SCALE=100`、`RATE_SCALE=1_000_000`、`to_minor`、`to_micro`、`from_minor`、`from_micro`、`convert`、`round2`、`fmt_amount` | 金额/汇率的唯一换算出入口 |
| `balances.py` | `compute_balances_minor`、`compute_balances`、`compute_net_worth`、`is_liability`、`account_sign` | 余额与净资产的**权威实现** |
| `cycles.py` | `Cycle`、`cycle_of`、`previous_cycle`、`next_cycle`、`cycle_progress`、`cycle_range_label` | 账单周期 |
| `installments.py` | `schedule`、`summary`、`due_soon`、`fee_rate_from_percent`、`INTERVAL_LABELS` | 分期计划 |
| `analytics.py` | `summarize`、`monthly_trend`、`category_breakdown`、`ranked_breakdown`、`group_structure`、`currency_distribution`、`account_structure`、`top_categories_by_month` | 统计聚合 |
| `catalog.py` | `ACCOUNT_TYPES`、`TRANSACTION_TYPES`、`CATEGORY_PRESETS`、`DEFAULT_*`、`LIABILITY_TYPES`、`account_type_label`、`category_label` | 静态枚举与展示预设 |
| `__init__.py` | — | 层说明 |

---

## 几个关键规则

### 金额符号（`balances.py`）

| 交易类型 | 资产类账户 | 负债类账户（乘数 `-1`） |
| --- | --- | --- |
| `expense` 支出 | 减少余额 | **增加欠款** |
| `income` 收入 | 增加余额 | 减少欠款 |
| `transfer` 转出 | 减少余额 | 减少欠款（即还款） |
| `transfer` 转入 | 增加余额 | — |

负债类账户的 `initial_balance` 语义是「初始欠款」。

### 账单周期（`cycles.py`）

账户有 `cycleStartDay`（1–28）与 `cycleEndDay`（1–31）：

- `S <= E`（不跨月）：当月 S 号 → 当月 E 号
- `S > E`（跨月）：当月 S 号 → **次月** E 号
  例：信用卡 `5 → 4`，则 9 月 10 日属于 `[8/5, 9/4]`
- `E = 31` 兜底为该月最后一天（避免 2 月越界）
- 起始日上限 28（`MAX_SAFE_START_DAY`），避免 2 月无 29/30/31

### 分期计划（`installments.py`）

把总额（含手续费）按 `periods` 均摊，**尾期用「总额 − 已分摊」兜底**，
保证各期之和严格等于总额，不会因四舍五入丢分。
间隔支持 `monthly` / `biweekly` / `quarterly`。

### 统计聚合（`analytics.py`）

原先全部在前端算（`renderMonthlyBars` / `renderCategoryDonut` / …），
现已下沉到后端，前端只负责把返回数组画成图。配色常量 `CHART_PALETTE` 也在这里。

---

## 依赖关系

- **依赖**：仅标准库 + `decimal`，以及**同层内部**互相引用
  （`analytics → balances, money`；`balances → catalog, money`；`installments → money`）
- **被依赖**：`services`、少数 `routers`（`meta` 取枚举，`accounts` 取周期）
- **不变式**：**不得出现任何 `from ..db` / `from ..repositories` 导入**。
  一旦领域层开始读库，它就不再可单测了。

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 新增账户类型 / 交易分类 | `catalog.py` 加枚举（会自动通过 `GET /api/meta` 供前端渲染） |
| 改金额精度或缩放 | `money.py` 的 `MONEY_SCALE` / `RATE_SCALE`（改动会波及全库，谨慎） |
| 加一条统计维度 | `analytics.py` 加纯函数 → `services/state.py` 组织成接口返回 |
| 调整余额符号规则 | `balances.py`（这是唯一权威实现，前端不再参与计算） |
