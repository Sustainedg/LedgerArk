# 折旧模块 · modules/depreciation

把「折旧摊销计划」从个人记账里拆出来的**可关停模块**：计提一期、切换
进行中 / 已提完。

它是 `modules/personal` / `modules/investment` 的**兄弟**，不是谁的子包 ——
功能模块之间**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross` 契约，
见 [模块化架构.md](../../../../docs/架构/模块化架构.md) §6.2）。

---

## 职责边界

**做**
- 折旧专属的两个动作：`accrue_depreciation_period` / `toggle_depreciation_status`
- 计提时把分录的**贷方腿**指向备抵科目（`contra_account_id`）

**不做**
- ❌ **不实现排期算法** —— 均摊与尾期兜底在 `domain/plans.py`
- ❌ **不实现计划的创建 / 修改 / 删除** —— 与分期共用，在 `services/plans.py`
- ❌ **不读 `modules/installment`** —— 计提和记一期只差记账腿，但两边零 import 边

## 文件

| 文件 | 内容 |
| --- | --- |
| `services/plans.py` | 两个专属写操作。落库走核心层共用函数 |

`domain/` 目前是空的（只有 `__init__.py`）。

## 与分期的关系

计划只有一张 `installments` 表，`kind` 列区分 `payment` / `depreciation`：

| | 分期付款 | 折旧摊销 |
| --- | --- | --- |
| `account_id` | 必须是**资金账户** | 必须是**非资金资产科目**（`prepaid` / `fixed` / `intangible`） |
| `contra_account_id` | 不允许指定 | 必须指定且是**备抵科目**（`meta_data.contra=True`） |
| `fee_rate` | 任意 | 必须为 0 |
| `party_id` | 任意 | 必须为空 |
| 记账腿 | `account_id` → 支出 | `contra_account_id` → 支出（金额摊到费用，贷方进备抵） |
| 进待办？ | 是（`due_soon`） | **否** —— 折旧没有到期 / 逾期的概念 |

上表的**校验**都在核心 `services/plans.py::prepare_plan` 的 `kind` 分支里，
只有「怎么记账」这一步分在两边的 `services/plans.py`。

✅ **`kind` 校验现已对称**（2026-09-30 修）：两个模块各 2~3 个写操作**统一**调核心
`services/plans.py::require_plan_kind(repos, id, expected, action)`，两侧都不再各写一遍判断。
修之前的分叉状态值得记一笔 —— `accrue_depreciation_period` / `toggle_depreciation_status`
**两处都有**校验，而分期侧 `pay` / `settle` / `toggle` **三处全漏**：
拿折旧计划 id 去调 `POST /api/installments/{id}/pay` 能**成功**记一笔「分期付款」
（不报错、试算也平）。**这就是「同一份判断写两遍必然分叉」的活标本** —— 所以修法不是
「给分期侧补上三行」，而是把判断**收口成核心层的一个出口**。

同类的第二处不对称是**列表**：`GET /api/depreciations` 按 `kind` 过滤，
而 `GET /api/installments` 原本**不过滤** ⇒ 折旧计划会混进「分期」列表，被
`views/installments.js` 原样渲染在分期页上（配着「已付 / 期数 / 手续费率」的措辞）。
两处过滤都属**路由层**分派逻辑（路由是唯一能同时看见两个模块的地方），现已对称。

## 两条容易踩的坑

与分期同源，都是多用户化（`scoped_id` 加后缀）的漏网之鱼：

**① 系统标签 `t_dep` 的 id 必须加域**（库里是 `t_dep__<scope>`），
否则「计提一期自动补『折旧』标签」永远不执行。出口：
`services/plans.py::system_tag_ids(repos, plan, "t_dep")`。

**② 计划的 `category` 兜底要用 `default_category`**，不能用非空短码 ——
理由与修法见 [分期模块 README](../installment/README.md)。

## 测试覆盖

`backend/tests/smoke_test.py` §10b（折旧计划，18 条断言）：创建 / 列表按 `kind` 过滤 /
计提一期 / 补 `t_dep` 标签 / 按状态筛 / 切换状态，**5 条跨端点**的
`require_plan_kind` 断言（分期 ↔ 折旧互相调不对口的写接口都必须 400：折旧侧
`accrue` / `toggle`，分期侧 `pay` / `settle` / `toggle`）+
「分期列表只含分期计划（与折旧列表不重叠）」1 条 + `state.counts` 侧栏角标 3 条。
