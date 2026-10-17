# 分期模块 · modules/installment

把「分期付款计划」从个人记账里拆出来的**可关停模块**：记一期、提前结清、
切换进行中 / 已结清。

它是 `modules/personal` / `modules/investment` 的**兄弟**，不是谁的子包 ——
功能模块之间**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross` 契约，
见 [模块化架构.md](../../../../docs/架构/模块化架构.md) §6.2）。

---

## 职责边界

**做**
- 分期专属的三个动作：`pay_installment_period` / `settle_installment` /
  `toggle_installment_status`
- 把「计划 + 排期 + 汇总」交给核心层整形后返回

**不做**
- ❌ **不实现排期算法** —— 均摊与尾期兜底在 `domain/plans.py`
- ❌ **不实现计划的创建 / 修改 / 删除** —— 与折旧共用，在 `services/plans.py`
- ❌ **不读 `modules/personal`** —— 它连一条指向个人模块的 import 边都没有

## 文件

| 文件 | 内容 |
| --- | --- |
| `services/plans.py` | 三个专属写操作。全部经核心层共用函数落库，不自己拼分录 |

`domain/` 目前是空的（只有 `__init__.py`）—— 本模块没有自己的纯算法，
算式全在核心 `domain/plans.py`。

## 与折旧的共用部分住在核心层

分期与折旧**共用同一批函数**（计划只有一张 `installments` 表，靠 `kind` 列分派），
而对搬的话必然有一家要 `import` 另一家 ⇒ `modules-no-cross` 当场红。
所以：

| 函数 | 位置 | 为什么 |
| --- | --- | --- |
| `prepare_plan` / `create_installment` / `update_installment` / `delete_installment` | `app/services/plans.py` | 两家都要 |
| `installment_with_summary` / `build_installment_detail` | `app/services/plans.py` | **两个模块的列表与详情接口都在调**，放任一模块都会让另一模块被迫横穿 |
| `schedule` / `summary` / `INTERVAL_LABELS` | `app/domain/plans.py` | 纯算式，无仓储 |
| `kind_of` / `due_soon` | `app/services/plans.py` | 判定「这是哪种计划」的唯一出口 |
| `require_plan_kind` | `app/services/plans.py` | **本模块三个写操作 + 折旧两个**都调它守住自己的那一半 `kind` |

⇒ 顺序必须是「**先下沉共用、再各搬专属**」。这就是这两个模块此前一直是空包的原因。

## 两条容易踩的坑

**① `kind` 守卫必须调核心出口，别在两边各写一遍。** 两种计划共用 `installments`
一张表 ⇒ 每个「只服务其中一种」的写接口都要守住自己那一半。这条判断原先两边**各写了一遍**
（折旧侧 2 处有、分期侧 3 处全漏）⇒ 用折旧计划 id 调 `POST /api/installments/{id}/pay`
会**成功**并记出一笔「分期付款」。现已统一为
`services/plans.py::require_plan_kind(repos, id, expected, action)`。
**列表**同理：`GET /api/installments` 必须按 `kind` 过滤，否则折旧计划会被前端
`views/installments.js` 原样渲染到「分期」页上 —— 过滤属**路由层**分派逻辑。

**② 系统标签的 id 必须加域。** 库里存的是 `t_inst__<scope>`。拿裸 `"t_inst"` 去
`tags.exists()` 是**恒假**的，于是「记一期自动补『分期』标签」那段代码永远不执行 ——
不报错，只是记出来的流水在列表里认不出属于哪个计划。判重同理：`plan.tags` 里躺着的
就是加域 id，拿裸 id 去比**恒不相等**，会把标签重复追加。唯一出口是
`services/plans.py::system_tag_ids`。

**③ 计划的 `category` 兜底要用 `default_category`。** 计划不选分类时若存下一个
**非空但无效**的短码，记账那一步 `inst.category or default_category(...)` 会认为
「分类已给」而放弃兜底 ⇒ 流水挂着一个指向虚空的分类，试算照样平。
`InstallmentIn.category` 的默认值因此是**空串**。

## 测试覆盖

`backend/tests/smoke_test.py` §10（分期计划）31 条 + §10b（折旧计划）18 条，
**共 49 条断言**（2026-10-17 实测，口径 = 两段区间里的 `check(...)` 静态调用点）——
含上面三条坑的回归锁，以及 **5 条跨端点**的 `require_plan_kind` 断言（分期 ↔ 折旧互调
不对口的写接口都必须 400：折旧侧 `accrue` / `toggle` 各 1 条，分期侧 `pay` / `settle` /
`toggle` 各 1 条）+「分期列表只含分期计划」1 条。
前端交互在 `frontend/tests/e2e_test.py` 里测（侧栏入口 / 关停后回退）。
