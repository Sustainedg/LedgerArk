# 企业记账模块 · modules/enterprise

企业账本（`Ledger.kind == "enterprise"`）专属的两件事：**企业科目表种子**与**借贷记账凭证**。
它是 `modules/personal` 的**对位物** —— 个人侧讲「消费 / 收入」，企业侧讲「借 / 贷」。

与 `modules/personal` 同为**常驻**模块，但它**不在 `core/config.py::MODULES` 里**
（没有开关卡片）：企业科目表是账本骨架的一部分，凭证是核心记账动作，都不该被关停。
路由常驻注册，由服务层在**请求期**按账本类型把关（个人账本记凭证 → **400**，不是 404）。
判据见 [模块化架构.md](../../../../docs/架构/模块化架构.md) §九；完整说明见
[docs/模块/企业记账模块.md](../../../../docs/模块/企业记账模块.md)。

它不是谁的子包 —— 功能模块之间**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross`
契约，见 [模块化架构.md](../../../../docs/架构/模块化架构.md) §6.2）。

---

## 职责边界

**做**
- 企业账本的科目表种子（`CHART_TEMPLATE` **30 个科目** / 三套准则共用一套骨架）
- 借贷记账凭证的写操作：建 / 改 / 删（软删进回收站）

**不做**
- ❌ 不实现分录（`journal_*`）—— 凭证落库后由核心 `rebuild_journal` **全量派生**
  （直接写 journal 会被下一次重建静默抹掉）
- ❌ 不自带读模型 —— 凭证头就是一条 `type="voucher"` 的 `transactions` 行，
  读取复用 `GET /api/transactions?type=voucher`（带出 `lines`），凭证号复用核心
  `services.journal.voucher_numbers`
- ❌ 不自带 `routers/` —— 路由写在核心 `app/routers/vouchers.py`，由 `main.py` 统一挂载

## 文件

| 文件 | 行数 | 内容 |
| --- | --- | --- |
| `__init__.py` | 131 | ⚠️ **历史遗留：与 `domain/catalog.py` 内容重复**（两者内容除注释外一致，且都无外部引用）。**当前真相源是 `domain/catalog.py`**（被 `routers/meta.py` 与 `domain/__init__.py` 引用），此文件待清理 |
| `domain/catalog.py` | 131 | 企业科目表种子与类型目录：`TRANSACTION_TYPES`（5 种，`voucher` 为首）/ `ACCOUNT_TYPES`（6 种资金子类型）/ `CHART_TEMPLATE`（30 科目）/ `CATEGORY_TREES` / `chart_for(standard)` |
| `domain/__init__.py` | 9 | 再导出 `catalog` |
| `services/seed.py` | 66 | `seed_enterprise_reference_data(repos, *, standard=None)` / `seed_enterprise_chart(repos, standard=None)` —— **标准参数是 keyword-only** |
| `services/vouchers.py` | 301 | 凭证写操作与读模型：`create_voucher` / `update_voucher` / `delete_voucher` / `voucher_out` / `voucher_lines_out` / `_validate_lines` / `require_enterprise_ledger` |

合计 **640 行**（131 + 131 + 9 + 2 + 66 + 301，`wc -l` 口径）。

## 接口

| 端点 | 说明 |
| --- | --- |
| `POST /api/vouchers` | 记一张借贷凭证（N 借 M 贷），201 |
| `PATCH /api/vouchers/{tx_id}` | 改凭证（日期 / 备注 / 凭证行整批替换） |
| `DELETE /api/vouchers/{tx_id}` | 软删凭证（进回收站） |

共 **2 条路径 / 3 个操作**（[routers/vouchers.py](../../routers/vouchers.py)）。
**仅企业 / 团队账本可用**，个人账本 400。

## 借贷平衡的三层校验

1. **契约层** `schemas.contracts.VoucherIn`：行数 ≥ 2、借贷两侧都有、行金额 > 0
2. **本模块**（服务层）：借贷合计按**本位币**相等（逐行折算后比对）、
   科目必须存在且属于本账本、期间未结账
3. **核心层** `double_entry.build_journal` 的 voucher 分支：不做金额算术，
   只做**转写**（恒正 → 有符号），平衡由 1 + 2 在落库前保证

⚠️ **为什么平衡校验不在契约层**：跨币种凭证的平衡是「折成**本位币**之后相等」，
而本位币要读账本设置（`base_currency`）与当日中间价 —— 契约层没有 IO，
放那里会逼着它猜一个币种。

## 测试

`backend/tests/enterprise_test.py`（2026-10-20 实测 **51 项 / 0 失败**，可直接
`python tests/enterprise_test.py` 跑）：建凭证 → 全账借贷相等 → 改凭证 → 再平衡 →
软删，含「个人账本 400」与「借贷不平 400」的负例。

`rebuild_journal` / 试算平衡 / 凭证号口径由 `backend/tests/smoke_test.py` 的
核心账务各节覆盖。