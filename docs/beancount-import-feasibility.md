# Beancount 文件导入可行性分析

## 1. 背景与目标

用户希望支持导入 Beancount（`.bean`）格式的账本文件，以 `ledger.bean` 为参考样本。导入时需要：
- 解析 Beancount 语法，识别其中的账户和交易
- 手动关联 Beancount 账户名与系统已有账户
- 将交易数据转换为系统的 `Transaction` 模型并落库

---

## 2. Beancount 格式分析

### 2.1 语法结构

Beancount 采用"交易 + 分录行"结构，每笔交易格式如下：

```beancount
2024-09-29 * "入金"
    Assets:Investments:华泰证券:现金 49000 CNY
    Equity:Investments:实收资本:沈以纯  -49000 CNY
```

- **第1行**：日期 + `*`（已确认标记）+ 描述（引号包裹）
- **分录行**：缩进，格式为 `账户名 金额 币种`，负数表示贷方
- **元数据**：进一步缩进，`key: value` 形式（如 `code`, `name`, `types`）
- **成本标记**：`{14.22CNY}` 表示持仓成本价
- **汇率标记**：`@@` 表示结算汇率（如 `47880.00 HKD @@ 44857.81 CNY`）
- **自动平衡**：某一行可省略金额，由系统自动推算（如交易损益行）

### 2.2 ledger.bean 中的交易类型

| 交易描述 | Beancount 账户组合 | 对应系统类型 |
|---|---|---|
| 入金/出金 | `Assets:Investments:现金` ↔ `Equity:Investments:实收资本` | `transfer` |
| 开仓（买入） | `Assets:现金`↓ + `Assets:持仓`↑ + `Expenses:手续费` | `buy` |
| 平仓（卖出） | `Assets:现金`↑ + `Assets:持仓`↓ + `Income:交易损益` + `Expenses:手续费` | `sell` |
| 分红 | `Assets:现金`↑ + `Income:分红`↓ | `income` |
| 港股通换汇 | `Assets:现金(CNY)` ↔ `Assets:现金(HKD)` `@@` | `exchange` |

### 2.3 涉及的 Beancount 账户全名

从 `ledger.bean` 中提取的完整账户路径：

```
Assets:Investments:华泰证券:现金
Assets:Investments:华泰证券:持仓:A股
Assets:Investments:华泰证券:持仓:港股
Equity:Investments:实收资本:沈以纯
Expenses:Investments:股票:A股:手续费
Expenses:Investments:股票:港股:手续费
Income:Investments:股票:A股:分红
Income:Investments:股票:A股:交易损益
Income:Investments:股票:港股:分红
Income:Investments:股票:港股:交易损益
```

---

## 3. 与系统数据模型的映射

### 3.1 账户映射

Beancount 的账户是**全路径字符串**（如 `Assets:Investments:华泰证券:现金`），系统使用**树形科目结构**（`Account` + `parent_id`）。映射策略：

| Beancount 账户路径前缀 | 系统科目 nature | 系统 account type | 说明 |
|---|---|---|---|
| `Assets:` | `asset` | `invest` / `cash` | 资产类 |
| `Equity:` | `equity` | `other` | 权益类 |
| `Expenses:` | `expense` | — | 支出类（分类科目） |
| `Income:` | `income` | — | 收入类（分类科目） |

**关键挑战**：Beancount 账户路径的层级深度与系统现有科目树不一定对应。例如 `Assets:Investments:华泰证券:现金` 在系统中可能映射到"华泰证券"投资账户的现金子科目，也可能映射到一个独立的现金账户。因此需要**手动关联**。

### 3.2 交易映射

每笔 Beancount 交易可能包含 2~5 条分录行，而系统的一条 `Transaction` 是"扁平化"的——有 `account_id`（主账户）和 `to_account_id`（对手账户），以及 `amount_minor` / `to_amount_minor`。映射规则：

| Beancount 交易模式 | 系统 Transaction.type | 映射逻辑 |
|---|---|---|
| 2行，一借一贷，无持仓 | `transfer` | 借方→`account_id`，贷方→`to_account_id` |
| 3~4行，含持仓行 `{价格}` | `buy` | 现金扣减行→`account_id`，持仓行→`to_account_id`，手续费→单独处理 |
| 3~4行，含负持仓行 `{}` | `sell` | 现金回收行→`account_id`，持仓减少行→`to_account_id`，损益+手续费→单独处理 |
| 2行，含 `@@` 汇率标记 | `exchange` | CNY侧→`account_id`，HKD侧→`to_account_id`，汇率→`rate_micro` |
| 2行，Income 分红 | `income` | 现金行→`account_id`，收入行→分类 `category` |

**复杂点**：
- 一笔 Beancount 交易可能对应**多条系统 Transaction**（如买入 = 1条 buy 交易 + 1条 expense 手续费交易）
- 港股通换汇 + 买入在同一笔 Beancount 交易中，需要拆分为 `exchange` + `buy` 两条系统交易
- 自动平衡行（省略金额）需要根据借贷平衡原则推算金额

### 3.3 元数据映射

Beancount 分录行的元数据 `code`/`name`/`types` 可直接映射到系统 `Transaction` 的 `instrument`/`kind` 字段：

| Beancount 元数据 | 系统字段 | 说明 |
|---|---|---|
| `code: "SH.603579"` | `instrument` | 标的代码 |
| `name: "荣泰健康"` | 标的名称（需注册） | 通过 `register_instrument` 注册 |
| `types: "A股"` | `kind` | 标的类型，映射到 `stock` |

### 3.4 成本标记与持仓

`{14.22CNY}` 表示买入价格，映射到系统 `Transaction.price_micro`（×1e6）。`{}` 表示平仓时使用 FIFO/WAvg 自动计算成本，系统已内置此能力。

---

## 4. 导入流程设计

### 4.1 整体流程

```
上传 .bean 文件
    ↓
解析 Beancount 语法 → 提取交易列表 + 账户列表
    ↓
展示账户映射界面（Beancount 账户 → 系统账户）
    ↓
用户手动关联每个 Beancount 账户到系统账户
    ↓
根据映射关系，将每笔 Beancount 交易转换为系统 Transaction
    ↓
预览转换结果（用户确认）
    ↓
批量写入数据库
```

### 4.2 解析阶段

使用 Python 的 `beancount` 库（`pip install beancount`）解析 `.bean` 文件：

```python
from beancount import loader

entries, errors, options = loader.load_file("ledger.bean")
```

解析后每条 `Transaction` 对象包含：
- `date`：交易日期
- `payee` / `narration`：描述
- `postings`：分录行列表，每个 posting 有 `account`（全路径）、`units`（金额+币种）、`cost`（成本）、`metadata`

### 4.3 账户映射阶段

从解析结果中提取所有不重复的 Beancount 账户路径，展示给用户进行手动关联：

```json
{
  "bean_accounts": [
    "Assets:Investments:华泰证券:现金",
    "Assets:Investments:华泰证券:持仓:A股",
    "Equity:Investments:实收资本:沈以纯",
    "Expenses:Investments:股票:A股:手续费",
    "Income:Investments:股票:A股:分红",
    "..."
  ],
  "system_accounts": [
    {"id": "a_xxx", "name": "华泰证券", "type": "invest", "nature": "asset"},
    {"id": "a_yyy", "name": "现金", "type": "cash", "nature": "asset"},
    "..."
  ]
}
```

用户为每个 Beancount 账户选择对应的系统账户。对于系统不存在的账户，可选择"创建新账户"。

### 4.4 交易转换阶段

根据账户映射和交易类型识别，将 Beancount 交易转换为系统 `create_transaction` 的入参格式：

```python
# 入金 → transfer
{
    "date": "2024-09-29",
    "type": "transfer",
    "account_id": "a_ht_cash",      # Assets:...:现金 → 华泰证券现金
    "to_account_id": "a_equity",     # Equity:...:实收资本 → 期初权益
    "amount_minor": 4900000,         # 49000 CNY × 100
    "currency": "CNY",
    "note": "入金"
}

# 开仓 → buy + expense(手续费)
{
    "date": "2024-09-30",
    "type": "buy",
    "account_id": "a_ht_cash",      # 现金扣减
    "to_account_id": "a_ht_a_stock", # 持仓:A股
    "amount_minor": 4834800,         # 48348 CNY × 100
    "qty_minor": 340000000000,       # 3400 × 1e8
    "price_micro": 14220000,         # 14.22 × 1e6
    "instrument": "SH.603579",
    "kind": "stock",
    "currency": "CNY",
    "note": "开仓,荣泰健康"
}
# 手续费作为单独的 expense 交易
{
    "date": "2024-09-30",
    "type": "expense",
    "account_id": "a_ht_cash",
    "amount_minor": 1400,             # 14 CNY × 100
    "category": "exp_fee",            # Expenses:...:手续费 → 手续费分类
    "currency": "CNY",
    "note": "手续费,荣泰健康"
}
```

### 4.5 特殊处理：港股通换汇 + 买入

`ledger.bean` 中 2025-02-07 的"开仓,中升控股"交易包含换汇和买入两个语义，需要拆分：

1. **换汇交易**：CNY → HKD，使用 `@@` 结算汇率
2. **买入交易**：用 HKD 买入港股

```python
# 换汇
{
    "type": "exchange",
    "account_id": "a_ht_cash",        # CNY 侧
    "to_account_id": "a_ht_cash_hkd", # HKD 侧（需多币种账户或独立账户）
    "amount_minor": 4485781,           # 44857.81 CNY
    "to_amount_minor": 478800000,      # 47880.00 HKD × 100
    "currency": "CNY",
    "rate_micro": 936667,              # 44857.81/47880.00 ≈ 0.9367
    "note": "港股通换汇"
}
# 买入
{
    "type": "buy",
    "account_id": "a_ht_cash_hkd",
    "to_account_id": "a_ht_hk_stock",
    "amount_minor": 478800000,         # 47880.00 HKD × 100
    "qty_minor": 350000000000,         # 3500 × 1e8
    "price_micro": 13680000,           # 13.68 HKD × 1e6
    "instrument": "HK.00881",
    "kind": "stock",
    "currency": "HKD",
    "note": "开仓,中升控股"
}
```

---

## 5. 可行性评估

### 5.1 可行 — 理由

1. **Beancount 有成熟的 Python 解析库**：`beancount` 包提供完整的语法解析，无需手写 parser
2. **交易类型可自动识别**：通过分析分录行的账户前缀和金额方向，可推断出 `buy`/`sell`/`transfer`/`exchange`/`income` 等类型
3. **数据模型兼容**：系统的 `Transaction` 模型已覆盖投资类交易（buy/sell/exchange），字段映射清晰
4. **手动关联降低歧义**：账户映射由用户手动完成，避免了自动推断的错误风险
5. **已有 JSON 导入导出基础**：`import_state` / `export_state` 提供了批量写入的参考实现

### 5.2 需要注意的难点

| 难点 | 影响 | 应对方案 |
|---|---|---|
| 一笔 Beancount 交易 → 多笔系统交易 | 买入含手续费需拆分为 buy + expense | 在转换层做拆分逻辑，保持原子性 |
| 港股通换汇+买入在同一笔交易 | 需拆分为 exchange + buy | 识别 `@@` 标记，拆分为两笔系统交易 |
| 自动平衡行（省略金额） | 需根据借贷平衡推算 | 解析库已自动计算，直接取值 |
| 多币种现金账户 | `Assets:...:现金` 同时有 CNY 和 HKD 余额 | 需要系统支持多币种子账户，或映射为不同系统账户 |
| 持仓科目映射 | `Assets:...:持仓:A股` 需映射到系统持仓科目 | 系统已有 `_resolve_instrument_account` 机制，可复用 |
| `Equity:Investments:实收资本` | 系统无直接对应的权益子科目 | 映射到 `gl_equity`（期初权益）或创建新科目 |

### 5.3 不适用场景

- **非投资类 Beancount 账本**：如果 Beancount 文件包含大量日常消费记录（如 `Expenses:Food:Lunch`），系统的分类科目体系与 Beancount 的科目路径差异较大，手动映射工作量会显著增加
- **复杂衍生品交易**：期权、期货等结构化交易在 Beancount 中可能有特殊语法，当前系统未覆盖

---

## 6. 实现方案

### 6.1 新增模块位置

```
backend/app/modules/personal/
├── services/
│   ├── beancount_import.py    # 导入服务（解析、映射、转换、写入）
├── routers/
│   ├── beancount_import.py    # 导入 API 路由
├── schemas/
│   ├── beancount_import.py    # Pydantic 请求/响应模型
```

> 放在 `personal` 模块层而非核心层，因为 Beancount 导入是个人记账场景的功能，核心层只提供 `create_line` / `assert_balanced` 原语。

### 6.2 API 设计

```
POST /api/beancount/parse          # 上传 .bean 文件，返回解析结果（交易列表 + 账户列表）
POST /api/beancount/map-accounts   # 提交账户映射关系，返回转换预览
POST /api/beancount/import         # 确认导入，批量写入数据库
```

### 6.3 核心依赖

```
beancount>=2.3    # Beancount 解析库
```

### 6.4 实现步骤

1. **安装依赖**：`pip install beancount`
2. **实现解析器**：使用 `beancount.loader` 解析文件，提取交易和账户
3. **实现账户映射 UI 支持**：返回 Beancount 账户列表 + 系统账户列表
4. **实现交易类型识别**：根据分录行模式自动推断 `buy`/`sell`/`transfer`/`exchange`/`income`
5. **实现转换器**：将 Beancount 交易转换为系统 `create_transaction` 入参
6. **实现批量写入**：复用 `services/ledger.create_transaction` 逐笔写入
7. **前端导入向导**：3步流程（上传→映射→确认）

---

## 7. 结论

**可行。** Beancount 导入在技术上完全可实现，核心路径清晰：

- 解析层：`beancount` Python 库提供成熟解析能力
- 映射层：手动关联消除歧义，用户可控
- 转换层：交易类型可自动识别，字段映射明确
- 写入层：复用现有 `create_transaction` 服务接口

主要工作量在**交易类型识别 + 拆分逻辑**（特别是港股通换汇+买入的拆分）和**前端导入向导 UI**。建议优先支持投资类交易导入（与 `ledger.bean` 一致），后续再扩展日常消费类交易的导入支持。