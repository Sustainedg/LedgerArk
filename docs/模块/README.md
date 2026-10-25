# 功能模块文档

`backend/app/modules/` 下每个独立模块的**完整说明**：目录结构、逐文件职责与关键符号、
**代码是怎么实现的**、接口、关键设计决策、实测基线。

---

## 目录怎么分的

`docs/` 下按「写了有没有用」分三类放，本目录是其中一类：

| 目录 | 放什么 | 判据 |
| --- | --- | --- |
| [`../架构/`](../架构/) + [`../核心/`](../核心/) | **已实施**的架构 / 模型说明（横向：讲分层、讲模型） | 文档里每条机制代码里找得到 |
| **本目录 `模块/`** | **已实施**的功能模块说明（纵向：**一个模块一份**） | 同上，但按模块切分 |
| **（暂无）** `../待开发/` | **未实施**的设计稿 / 规划稿 | **照着文档去找代码会扑空**。当前 0 篇、目录已空（git 不跟踪空目录） |

本目录与 `../架构/` `../核心/` 的分工：**横向 vs 纵向**。
`模块化架构.md` 讲「为什么这样分层」（拆分判据、契约设计）；本目录讲「每个模块长什么样」。

---

## 模块清单

共 **13 个**功能模块：**2 个常驻** + **10 个可关停** + **1 个系统级**（`financial_statements`，标 `system: true`，始终启用、不可禁用）。

模块按账本类型分三类（由 `core/config.py::MODULES` 的标记决定）：

| 分类 | 标记 | 个人账本 | 企业账本 |
| --- | --- | --- | --- |
| **通用** | （默认） | ✅ 可开可关 | ✅ 可开可关 |
| **个人专属** | `personal_only` | ✅ 可开可关 | ❌ 始终关 |
| **企业专属** | `enterprise_only` | ❌ 始终关 | ✅ 可开可关 |
| **系统级** | `system` | 🔒 始终开 | 🔒 始终开 |

| 模块 id | 名称 | 分类 | 后端 | 文档 |
| --- | --- | --- | --- | --- |
| `personal` | 个人记账 | **常驻** | 10 py / 2449 行 | [个人记账模块.md](个人记账模块.md) |
| `investment` | 证券投资 | 通用 | 6 py / 1799 行 | [投资模块.md](投资模块.md) |
| `installment` | 分期交易 | 通用 | 4 py / 489 行 | [分期模块.md](分期模块.md) |
| `depreciation` | 资产折旧 | 通用 | 4 py / 106 行 | [折旧模块.md](折旧模块.md) |
| `recurring` | 定期交易 | 通用 | 5 py / 208 行 | [定期交易模块.md](定期交易模块.md) |
| `income_share` | 收入分摊 | **企业专属** | 8 py / 1112 行 | [收入分摊模块.md](收入分摊模块.md) |
| `reports` | 报表中心 | 通用 | 5 py / 152 行（去 AI 化后） | [报表中心模块.md](报表中心模块.md) |
| `todo` | 待办提醒 | 通用 | 9 py / 1162 行 | [待办提醒模块.md](待办提醒模块.md) |
| `wardrobe` | 电子衣柜 | **个人专属** | 10 py / 951 行 | [电子衣柜模块.md](电子衣柜模块.md) |
| `assets` | 资产管理 | 通用 | 9 py / 1268 行 | [资产管理模块.md](资产管理模块.md) |
| `financial_statements` | 财务报表 | **系统级 + 企业专属** | 5 py / 420 行 | [财务报表模块.md](财务报表模块.md) |
| `enterprise` | 企业记账 | **常驻**（企业账本语境） | 6 py / 640 行 | [企业记账模块.md](企业记账模块.md) |
| `ai_assistant` | AI 助手 | 通用 | 13 py / 2825 行 | [../../backend/app/modules/ai_assistant/README.md](../../backend/app/modules/ai_assistant/README.md) |

> 📌 `enterprise` 与 `personal` 同为常驻但**不是同一层意义的常驻**：它不在
> `core/config.py::MODULES` 的可关停清单里（没有开关卡片），路由常驻注册、
> 由服务层在**请求期**按账本类型把关（个人账本记凭证 → 400，不是 404）。
> 它承载企业账本的科目表种子与借贷记账凭证 —— 企业的「记一笔」。

> 📌 上表「名称」列 = 侧栏菜单名，逐字取自 `backend/app/core/config.py::MODULES` 的 `label`
> （`frontend/js/core/catalog.js::VIEWS` 的 `lbl` 与它一致）；模块 id 与入口地址也以那份表为准。
> **行序 = `MODULES` 的声明顺序**。设置页「模块管理」的卡片序号要**按账本类型过滤后另行推导** ——
> `routers/modules.py::list_modules` 对 `personal_only` / `enterprise_only` 的模块直接
> `continue` 摘掉整张卡片（不是禁用），所以序号随账本变。**个人账本**的卡片序 =
> `investment` 1 / `installment` 2 / `depreciation` 3 / `recurring` 4 / `reports` 5 /
> `todo` 6 / `wardrobe` 7 / `assets` 8（`income_share` 与 `financial_statements` 都是企业专属，
> 个人账本里不出现）；下方各模块文档里写的「第 N 张卡」都按各自账本类型推导。

**合计 81 个 py / 10756 行**（`wc -l` 口径，含各层 `__init__.py`；81 = 十二个模块各自 4~10 个之和，不含 `modules/__init__.py`。📌 2026-10-20 实测重算：上一版 84 / 11186 与 `personal` 行的 9 py / 2158 行均已漂移 —— 「负债管理页」给 `personal` 新增 `domain/liabilities.py`，`reports` 去 AI 化、`todo` / `recurring` / `income_share` 各自增删后一并重算）。

> ⚠️ 代码量在模块间**极不均衡**，这是设计结果不是失衡：
> `installment` / `depreciation` 只剩各自的专属写操作，共用部分已下沉核心层；
> `investment` 承载了唯一的范围解析与收益率算法；
> `todo` 是**接口面最宽的可关停模块之一**（14 路径 / 19 操作；路径数仅次于 `assets` 的 15 条，
> 操作数排在 `assets` 26 / `wardrobe` 18 之下的**第二**），
> 也是**唯一有完整状态机**的模块 —— 其余十一个的状态变更都是「切个 flag」。

拆分判据只有一条：**这个模块离开个人记账，还有没有意义？** —— 详见
[../架构/模块化架构.md](../架构/模块化架构.md)。

---

## 十二个模块之间的关系

```text
                    ┌─────────────────────────────┐
                    │  核心六层（core/db/domain/  │
                    │  repositories/schemas/      │
                    │  services）                 │
                    └──────────────┬──────────────┘
                                   ↑ 单向依赖（十二个模块都只依赖核心层）
   ┌──────────┬───────────┬─────────┴───┬───────────┬──────────────┬──────────┬──────────┐
   │          │           │             │           │              │          │          │
┌────────┐ ┌──────────┐ ┌────────┐ ┌──────────┐ ┌──────────┐ ┌────────┐ ┌──────────┐ ┌──────────┐
│personal│ │investment│ │install.│ │ deprec.  │ │recurring │ │  todo  │ │ reports │ │ wardrobe │
│ (常驻) │ │          │ │        │ │          │ │          │ │        │ │          │ │ (脱钩)   │
└────────┘ └──────────┘ └───┬────┘ └────┬─────┘ └──────────┘ └────────┘ └──────────┘ └──────────┘
                            └────┬─────┘
                                 │ 共用（installments 表 / kind 列）
                     ┌───────────┴──────────────┐
                     │  下沉到核心 services/plans.py │
                     │  + domain/plans.py         │
                     └───────────────────────────┘

   ┌──────────┐ ┌──────────┐ ┌──────────────┐ ┌──────────┐
   │  assets  │ │ income_  │ │  financial_  │ │enterprise│
   │ (只读)   │ │  share   │ │  statements  │ │ (常驻)   │
   └──────────┘ └──────────┘ └──────────────┘ └──────────┘
```

> 图分两排只是为了排版：**十二个模块彼此并列**，都是核心层的下游，互相之间没有依赖边
> （`modules-no-cross` 契约强制）。

> `todo` 与 `recurring` 共用 `core/scheduler.py` 的**全局调度器单例**（各注册自己的 job），
> 不各自起线程 —— 所以它们在图上是**并列的兄弟**，没有依赖边。
> `todo` 读分期 / 定期的到期数据时是**经核心层仓储**查出来再注入 domain 层的，
> 不是直接 import 那两个模块 —— 这就是 `modules-no-cross` 契约在起作用。
> `wardrobe` 是**纯脱钩**模块：只用自己的表，不读流水、不写科目。
> `income_share` 是**写账**模块：它写 `transactions`（收款 / 摊销 / 退款三类流水）并触发分录重建，但**只依赖核心层**（`domain` / `repositories` / `services`），与其它模块仍是并列兄弟 —— 它与「定期交易」的区别是它需要三种**复合分录**，而不是只有收支 / 转账两种。
> `assets` **2026-10-09 起放宽成「只读」** —— 它会 `repos.transactions.by_ids`
> 读流水（资产 ↔ 流水的关联与自动关联规则），但**从不写** `transactions` / `accounts`，
> 登记资产依然不生成任何流水（详见 [资产管理模块.md](资产管理模块.md) §四之二）。

**三条硬约束**（前两条由 `backend/setup.cfg` 的 import-linter 机器强制）：

| 约束 | 保障方式 |
| --- | --- |
| 核心六层不得依赖模块层 | `core-no-modules` 契约（**6 条 `ignore_imports` 豁免**） |
| 模块之间两两不许横穿 | `modules-no-cross`（`independence`）契约 |
| 模块不自带 `routers/` | 约定（路由是唯一同时看得见两个模块的地方） |

**关停一个模块要四道闸同时落**：运行期路由表 / 侧栏菜单 / 路由 guard 回退 / 设置页标签。
少一道就是「关了菜单还在」或「点进去 404 却没有提示」。

---

## 接口口径对照

⚠️ 计数一律按「**`MODULES` 里 11 个模块全开**」的默认态（即 10 个可关停 + 1 个系统级；`check_doc_counts.py` 的断言就是这样）：

| 模块 | 路径 | 操作 | 前缀 |
| --- | --- | --- | --- |
| investment | 2 | 2 | `/api/investment` |
| installment | 7 | 12 | `/api/installments` |
| depreciation | 4 | 7 | `/api/depreciations` |
| recurring | 5 | 8 | `/api/recurring` |
| income_share | 4 | 7 | `/api/income-share` |
| reports | 6 | 8 | `/api/reports` |
| todo | 14 | 19 | `/api/todo` |
| wardrobe | 9 | 18 | `/api/wardrobe` |
| assets | 15 | 26 | `/api/assets` |
| financial_statements | 2 | 2 | `/api/financial_statements` |
| enterprise（vouchers） | 2 | 3 | `/api/vouchers` |
| ai_assistant | 5 | 7 | `/api/ai-assistant` |
| **十二模块合计** | **75** | **119** | — |

**全站 172 路径 / 250 操作**（2026-10-25 实测；与 [`backend/app/routers/README.md`](../../backend/app/routers/README.md) 的「最近复核」行一致）。

`personal` **不在这个表里** —— 它的接口**分散在多个核心路由**（`settings_stats` /
`transactions` / `accounts` / `reconciliations`），不是一个独立前缀，
所以「按前缀统计」这个口径对它不适用。`enterprise` 的读取同理复用
`/api/transactions?type=voucher`（凭证头就是一条流水），表里只列它自己的写前缀。

---

## 验证

```bash
cd backend
pip install import-linter && lint-imports        # 期望 "Contracts: 2 kept, 0 broken"
python tests/check_doc_counts.py                 # 文档声明 vs 代码事实
python tests/smoke_test.py                       # 临时库 + 独立端口
```

> ⚠️ 文档里写死的数字**不是自述，是被断言的对象**。改了模块结构要跑
> `check_doc_counts.py`，它会把两端对上，并禁止旧值回流。

---

## 相关文档

| 文档 | 讲什么 |
| --- | --- |
| [../架构/模块化架构.md](../架构/模块化架构.md) | **为什么**这样分层：拆分判据、两条契约、暂缓项 |
| [../架构/后端架构.md](../架构/后端架构.md) | 核心六层职责、一次请求的调用链、八条强约束 |
| [电子衣柜模块.md](电子衣柜模块.md) | 电子衣柜模块（**与账本数据三重脱钩**：不读流水、不写科目、类型目录（`wardrobe_types`）不进 `/api/tags`） |
| [资产管理模块.md](资产管理模块.md) | 资产管理模块（**从不写账本**：只记购入价、自定义分类目录、附件存 `/资产管理`；2026-10-09 起允许**只读**流水做关联） |
| [待办提醒模块.md](待办提醒模块.md) | 待办与提醒模块（**唯一有完整状态机的模块**；含 11 条实测出的已知问题，其中 ② ③ ⑥ ⑨ 已修复） |
| [../架构/前端架构.md](../架构/前端架构.md) | 前端分层、视图注册表、动作注册表、状态收口 |
| [../README.md](../README.md) | 文档总索引 |
