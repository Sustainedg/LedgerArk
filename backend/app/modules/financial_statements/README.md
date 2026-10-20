# 财务报表模块 · modules/financial_statements

**只读**模块：资产负债表与利润表。**系统级**模块（`core/config.py::MODULES` 里标
`system: true`，**不可禁用**）、**仅企业 / 团队账本**（个人账本 404）。

判据同出 [模块化架构.md](../../../../docs/架构/模块化架构.md)：「这个模块离开企业记账
还有没有意义？」—— 企业账要出资产负债表与利润表。它与 `modules/investment` **平级**，
与 `modules/personal` / `modules/enterprise` 一样是并列的兄弟模块，不是谁的子包
（功能模块之间**不许互相 `import`**，见 §6.2）。完整说明见
[docs/模块/财务报表模块.md](../../../../docs/模块/财务报表模块.md)。

**核心原则：只读不写、只调不算。**

## 文件

| 文件 | 行数 | 内容 |
| --- | --- | --- |
| `__init__.py` | 16 | 模块定位与依赖方向声明 |
| `domain/statements.py` | 317 | **纯函数**（零 IO）：`build_balance_sheet` / `build_income_statement` —— 把科目余额分组到报表行 |
| `domain/__init__.py` | 2 | 再导出 |
| `services/reports.py` | 83 | **编排层**：`balance_sheet` / `income_statement` —— 调核心出口取数，交给 domain 分组 |
| `services/__init__.py` | 2 | 再导出 |

合计 **420 行**（`wc -l` 口径）。不自带 `routers/`：路由写在核心
`app/routers/financial_statements.py`，由 `main.py` 统一挂载。

## 接口

| 端点 | 说明 |
| --- | --- |
| `GET /api/financial_statements/balance-sheet` | 资产负债表（`as_of` 截至日期、`standard` 准则） |
| `GET /api/financial_statements/income-statement` | 利润表（区间筛选 `period`） |

共 **2 条路径 / 2 个操作**。**只读**，余额与估值一律回核心
`services/balances.py`（唯一出口）取 —— 本模块**不重新实现**任何余额计算、
汇率折算或成本结转（抄一份必然和仪表盘 / 试算平衡表对不上）。

会计准则取 `Ledger.accounting_standard`（创建账本时选定，不可变更）：
`general` / `small_business` / `non_profit`，差异只体现在**报表标签与披露口径**，
科目骨架本身通用（`enterprise/domain/catalog.py::CATEGORY_TREES`）。

## 四条编表口径

`domain/statements.py` 抬头逐条写明了，改这里之前先读：

1. **只按叶子科目**：父科目余额 = 子树之和，全加会翻倍（`hierarchy.leaf_ids`）
2. **资产按市值**：持仓科目（金融投资）用 `net_worth_value`（数量 × 单价），
   其余用余额按汇率折算 —— 设计文档称这是与试算平衡表的**唯一差别**
   （试算平衡表按成本，资产负债表按市值）
3. **备抵科目是减项**：累计折旧 / 累计摊销的余额方向与正常资产相反，
   资产侧显示为负数（原值 − 备抵 = 净值）
4. **未实现损益是插项**：资产按市值后，`资产 = 负债 + 权益` 里的权益要补一行
   「未实现损益」才能配平（= 资产市值 − 资产成本，即持仓的浮动盈亏）

## 测试

⚠️ **已知缺口：本模块零直接覆盖。** `backend/tests/` 与 `frontend/tests/` 下没有任何
脚本请求 `/api/financial_statements/*`（`check_doc_counts.py` 只按前缀核了
「2 路径 / 2 操作」这个**数量**，没有核过报表口径）。相关的间接覆盖是
`backend/tests/enterprise_test.py` 用 `/api/journal/trial-balance` 钉试算平衡 ——
那是**成本**口径，与本模块的**市值**口径不是同一件事。补一条「资产 = 负债 + 权益」
的恒等式断言比事后排查报表配平问题省得多。