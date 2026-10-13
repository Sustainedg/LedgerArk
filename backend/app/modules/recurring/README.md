# 定期交易模块 · modules/recurring

把「定期交易计划」从个人记账里拆出来的**可关停模块**：排期引擎 +
后台调度器 + 计划 CRUD（新增 / 修改 / 暂停 / 恢复 / 跳过 / 删除）。

它是 `modules/personal` / `modules/investment` / `modules/installment` /
`modules/depreciation` 的**兄弟**，不是谁的子包 ——
功能模块之间**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross` 契约，
见 [模块化架构.md](../../../../docs/架构/模块化架构.md) §6.2）。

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
| `services/plans.py` | 计划 CRUD + 三个动作：`execute_recurring_period`（记一期）/ `toggle_recurring_status`（暂停⇄恢复）/ `skip_recurring_period`（跳过本期） |
| `services/scheduler.py` | 后台调度：`register_jobs()` —— 往 **`core.scheduler` 全局调度器**注册 `recurring_execute`（每天 01:00） |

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

⚠️ **本模块没有自己的 scheduler 实例。** 全站只有一个
`core/scheduler.py` 的 `BackgroundScheduler` 单例，由 `main.py` 的 `lifespan` 调
`start_scheduler()` / `shutdown_scheduler()` 起停；本模块在 lifespan 阶段调
`register_jobs()` 往里注册**一个** job（`recurring_execute`，每天 01:00）。
`modules/todo` 也注册在同一个调度器上（三个 job）—— 所以「加一个带定时任务的功能模块」
不需要改组装根，也不需要第二个线程。

- **模块关停**：job 函数体第一件事检查 `settings.module_enabled("recurring")`，
  为假直接 return（不报错、不生成流水），**但调度器线程不停** —— 重新启用后立即恢复执行
- 🚨 **别在 `start_scheduler()` 里按模块开关挑 job** —— 那会让「关停 → 启用」必须重启后端，
  破坏设置页「模块管理」热切换的承诺。判据是 job 内部，线程是全局的。

> ⚠️ 调度器在**独立线程**里跑，不共享请求级会话。每期执行自己开一个
> `db.transaction()` 上下文，独立提交。失败的计划记日志、不阻断后续计划。

## 两条容易踩的坑

**① `next_date` 的推算必须用 `domain/plans.py::calculate_next_date`**（调用侧自己装 `ScheduleContext` 传进去；核心层**没有**统一的装配函数 —— 2026-10-13 清掉了一个零调用的 `services.plans.schedule_context_of`），
不要自己写日期算术 —— 月末 / 跨年 / 闰年的边界都收在那里。

**② 调度器执行时计划可能已被删除或暂停**：扫描到的快照与
执行之间有窗口，执行前必须重新 `get` 一次并检查 `status`，否则会
给一个已删计划生成流水（外键悬空）。

## 测试覆盖

`backend/tests/smoke_test.py` 定期交易段：创建 / 列表 / 修改 / 暂停 /
恢复 / 跳过 / 删除 / 到期执行/ `periods=0` 无限期 /
`periods` 用完后 `status=done`。