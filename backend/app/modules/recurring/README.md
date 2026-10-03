# 定期交易模块 · modules/recurring

把「定期交易计划」从个人记账里拆出来的**可关停模块**：排期引擎 +
后台调度器 + 计划 CRUD（新增 / 修改 / 暂停 / 恢复 / 跳过 / 删除）。

它是 `modules/personal` / `modules/investment` / `modules/installment` /
`modules/depreciation` 的**兄弟**，不是谁的子包 ——
功能模块之间**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross` 契约，
见 [模块化架构.md](../../../../docs/说明文档/架构/模块化架构.md) §6.2）。

---

## 职责边界

**做**
- 定期计划的 CRUD：新建 / 修改 / 删除 / 暂停 / 恢复 / 跳过本期
- 排期引擎：按 `interval`（daily / weekly / monthly / yearly）推算 `next_date`
- 后台调度器：到点自动生成一笔流水，前推 `next_date` + `executed_count` +1

**不做**
- ❌ **不实现流水写入** —— 调度器到点后调核心层 `services/ledger.py` 生成流水
- ❌ **不读 `modules/installment`** —— 定期与分期是两套模型（`recurring_plans` vs `installments`），零 import 边
- ❌ **不自己管事务** —— 调度器每期独立提交，失败不影响下一期

## 文件

| 文件 | 内容 |
| --- | --- |
| `services/plans.py` | 计划 CRUD + 排期引擎（`advance_next_date` / `is_due` / `should_execute`） |
| `services/scheduler.py` | 后台调度器：`start_scheduler()` / `shutdown_scheduler()` / `run_once()`。`run_once()` 扫所有 `status=active` 且 `next_date <= today` 的计划，逐个执行 |

`domain/` 目前是空的（只有 `__init__.py`）。

## 与分期的区别

定期交易与分期付款都是「按周期执行」，但模型完全独立：

| | 分期付款 | 定期交易 |
| --- | --- | --- |
| 表 | `installments` | `recurring_plans` |
| 金额 | 总额 ÷ 期数（每期可不同） | **每期固定**（`amount_minor`，没有「总额」概念） |
| 间隔 | 固定月间隔 | `daily` / `weekly` / `monthly` / `yearly` |
| 期数 | 固定 | `periods=0` 表示**无限期** |
| 执行 | 手动「还一期」 | **后台自动**（调度器到点生成流水） |
| 状态 | active / done | active / paused / done |
| 跳过 | 不支持 | 支持（`skip`：前推日期但不生成流水） |

## 调度器

`scheduler.py` 在 `main.py` 的 `lifespan` 里启动 / 关闭：

- **启动**：`start_scheduler()` 起一个后台线程，按固定间隔扫到期计划
- **关闭**：`shutdown_scheduler()` 停线程、等收尾
- **模块关停**：调度器内部检查 `modules_enabled("recurring")`，关停时跳过执行
  （不报错、不生成流水），但不停止线程本身 —— 重新启用后立即恢复执行
- **`run_once()`**：单次扫描，供测试与手动触发

> ⚠️ 调度器在**独立线程**里跑，不共享请求级会话。每期执行自己开一个
> `db.transaction()` 上下文，独立提交。失败的计划记日志、不阻断后续计划。

## 两条容易踩的坑

**① `next_date` 的推算必须用 `domain/plans.py` 的 `advance_next_date`**，
不要自己写日期算术 —— 月末 / 跨年 / 闰年的边界都收在那里。

**② 调度器执行时计划可能已被删除或暂停**：`run_once()` 扫到的快照与
执行之间有窗口，执行前必须重新 `get` 一次并检查 `status`，否则会
给一个已删计划生成流水（外键悬空）。

## 测试覆盖

`backend/tests/smoke_test.py` 定期交易段：创建 / 列表 / 修改 / 暂停 /
恢复 / 跳过 / 删除 / 到期执行（`run_once` 手动触发）/ `periods=0` 无限期 /
`periods` 用完后 `status=done`。