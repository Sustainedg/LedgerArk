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

`backend/tests/financial_statements_test.py`（**2026-10-20 补**，TestClient + 临时库、不起服务，
共 **46 项**）—— 此前这里是**全仓唯一零覆盖模块**：所有测试脚本里 0 处请求
`/api/financial_statements/*`（`check_doc_counts.py` 只按前缀核了「2 路径 / 2 操作」这个
**数量**，报表口径一个字都没核过）。它钉住四件事：

1. **资产负债表恒等式**：企业账本下 `资产 = 负债 + 所有者权益`（`balanced` 为真、`diff` 为 0、
   两边合计逐分相等、每个小节合计 = 行之和），且 `asOf` 真的把区间外的凭证截掉；
2. **利润表口径**：`收入 − 费用 = 本期净利润`，并与 `/api/journal/trial-balance` 的**叶子科目**
   合计同口径 —— 这一条正是与 `enterprise_test.py` 那条**成本**口径试算平衡断言的接口；
3. **准则 → 标签分派**（`general` 出「权益合计 / 收入 / 支出」，`small_business` 出
   「所有者权益合计 / 营业收入 / 营业成本及费用」；换准则只改措辞、不改数字）；
4. **非企业账本的真实行为**：个人账本调这两个接口一律 **404** +
   `{"detail": "财务报表仅适用于企业 / 团队账本"}`（**不是**空表、**不是** 400），
   切回企业账本立刻恢复 200。

⚠️ **测试顺带钉住一条实测口径**：利润表只按**叶子科目**成表（见上面「四条编表口径」第 1 条），
所以把费用直接记在**父科目**（如「管理费用」—— 它下面挂着工资 / 房租 / 办公费）上时，那笔钱
**不会出现在利润表里**，却照样出现在试算平衡表与科目余额里（测试里是 2000 元这处差）。
要改成「父科目自身的余额也计入」，先想清楚它与 `hierarchy.leaf_ids` 那套
「父科目余额 = 子树之和」的关系 —— 叶子与父一起加会把金额翻倍。