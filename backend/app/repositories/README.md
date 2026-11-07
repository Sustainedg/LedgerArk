# 仓储层 · repositories

> 全项目**唯一的数据库读写入口**。上层只调这里的方法，不写 SQL、不碰 Session 细节、
> 不感知底层是哪款数据库。

---

## 职责边界

**做**
- 单表 CRUD、条件查询、计数
- 把"对象不存在"翻译成 `NotFound`（带 404 语义）
- 覆写写入钩子维护关联表（标签等）

**不做**
- 业务规则校验（→ `services/ledger.py`）
- 金额换算（→ `domain/money.py`）
- 出参整形（→ `services/serializers.py`）

---

## 文件清单

| 文件 | 关键符号 | 职责 |
| --- | --- | --- |
| `base.py` | `RepositoryError`、`NotFound`、`BaseRepository`、**`SoftDeleteRepository`** | 通用仓储基类与异常体系；`SoftDeleteRepository` 是**软删除子基类**（`scope()` 追加 `deleted_at IS NULL` + 作用域感知的 `get()`，见下文「软删除」） |
| `repos.py` | **34 个具体仓储**（+ `TaggedRepository` 中间基类）+ `Repositories` 聚合门面 | 各资源的仓储实现 |
| `__init__.py` | — | 层说明 |

### 异常体系

| 异常 | `status_code` | 场景 |
| --- | --- | --- |
| `RepositoryError` | 400（默认） | 业务性拒绝，如删除被引用的资源 |
| `NotFound` | 404 | `get_or_404()` 未命中 |

两者都被 `main.py` 的 `repository_error_handler` 统一翻译成 JSON 响应，
所以**服务层可以直接抛，不需要在路由里 try/except**。

### 仓储清单

| 类 | 对应表 | 备注 |
| --- | --- | --- |
| `SettingRepository` | `settings` | 单行表读写：`get_singleton()`（**唯一读取姿势**，无则建默认行，全项目 **26 处调用**；2026-10-21 从 39 降下来 —— 模块读取点改走 `module_settings.view(repos)`）。🚨 **没有请求人（系统路径）时取账本 owner 那一行**（`_ledger_owner_id()`）：设置是用户级的，而 job 里「这行属于谁」唯一答得出来的就是账本 owner。少这一步会掉到 `Setting.id == 1` —— 库里的第一行，多用户下是**别人的**基准币种 / 成本结转方法，于是定时任务算出来的本位币金额与你手记的悄悄不一致（不报错） |
| `CurrencyRepository` | `currencies` | `ensure(code)`（存在即取、不存在即建，导入/初始化专用）、**`codes_in_use()`**（删除前的唯一判据：账户一侧**排除 `meta_data.holding` 持仓科目**，流水一侧 `currency` + `instrument` 都要数、**且不滤回收站里的软删流水** —— 口径与 `seed.retire_orphan_holdings` 同源） |
| `InstrumentKindRepository` | `instrument_kinds` | 标的类型目录（`code` 是自然主键）：`exists(code)`、`usage_counts()`（每个类型被多少只标的引用 ⇒ 有引用就拒绝删） |
| `AccountGroupRepository` | `account_groups` | |
| `AccountRepository` | `accounts` | 含按类型/归档筛选、`usage_counts()`（每个账户的流水条数，转出 **+ 转入**，已进回收站的流水不计）、`unassign_group()`（删分组时把组内账户的 `group_id` 置空） |
| `TagRepository` | `tags` | 含使用次数统计、`name_exists(name, exclude_id=)`（唯一性校验，判断在服务层抛 `RepositoryError`） |
| `PartyRepository` | `parties` | 继承 `TaggedRepository` |
| `TransactionRepository` | `transactions` | 含筛选 + 分页 + 区间汇总 + 关键字搜索 + 按账户 / 按 ID / 按分期取（`by_account()`、`by_ids()`、`by_installment()`）；`build_filters(…)`（把接口筛选参数翻译成 SQL 条件，**列表与详情共用**；含 **`user_id=` 记账人筛选**，取值见下文「按记账人筛选的取值域」）、**`actor_counts(filters=…)`**（按**记账人**分组计数 —— 「记账人」下拉的取值域；调用方传的 `filters` 必须**不含**记账人那一条）、`query(filters=/limit=/offset=)`（流水页与回收站页的分页查询）；**软删除 / 回收站**：`soft_delete()`、`restore()`、`purge()`、`purge_trash()`、`trashed()`、`trashed_count()`、`scope(include_deleted=)`（默认过滤掉 `deleted_at` 非空的行）、`rule_condition_filters()`（把关联规则的 `condition` JSON 翻译成流水筛选条件，供资产管理模块的规则引擎复用） |
| `ReconciliationRepository` | `reconciliations` | |
| `InstallmentRepository` | `installments` | 继承 `TaggedRepository` |
| `RecurringPlanRepository` | `recurring_plans` | 定期交易计划。本类只加了 **`due_plans(ref_date=None)`**（返回 `status == "active"` 且 `next_date <= ref_date` 的计划，供调度器 `modules/recurring/services/scheduler.py::_execute_due_plans` 取到期项）；读列表 / 取详情 / 增删改全走基类 `list()` / `get_or_404()` / `create` / `update` / `delete`。⚠️「前推 `next_date` + `executed_count` +1」**不在仓储层** —— 那是 `modules/recurring/services/plans.py::execute_recurring_period`（与只推日期、不建流水的 `skip_recurring_period`）干的，推算真身是纯函数 `domain/plans.py::calculate_next_date`。本类**没有** `active()` / `due()` / `advance()` |
| `JournalRepository` | `journal_entries` | 会计凭证：`clear_lines()`（清空重建 —— **作用域双空时抛错**，见下文「双空 ⇒ 拒绝」，绝不删全表）；**读分录**：`lines_by_account()`（按科目，供汇兑损益；带 `exclude_source_type=` 以便排除结转凭证）、**`count_entries()`**（按条件数分录条数，`services/journal.py` 组装分录页时算总条数）、`lines_with_account()`（全账，供试算平衡 / 科目余额）、`entries_with_lines()`（凭证 + 分录行，供凭证明细；排序 = 「日期 → 单据创建时间 → 单据 id」倒序，行内「借在前贷在后」）、`ordered_heads()`（全表 `(id, date, source_type)` 同序升序，供凭证号编号 —— **必须扫全表**，否则同一张凭证在不同筛选区间会拿到两个号）。🚨 两种顺序都靠 `_SOURCE_CREATED_AT`（join 回 `transactions.created_at`）而不是凭证 id：分录是**全量重建**的，凭证 id 是那时现生成的随机串，拿它排序会让同一天几张凭证每写一次就互换号、列表重新洗牌 |
| `VoucherLineRepository` | `voucher_lines` | 借贷记账凭证的分录行（**企业模块**，`type="voucher"` 流水的子表）：`lines_for()`（单张凭证的全部行）、`lines_for_many()`（一批流水 → `{id: [行]}`，列表页挂 `lines` 子表时一次取全防 N+1）、`replace_for()`（**整批替换** —— 凭证编辑的唯一出口，删除旧行后按行序重插，分散增删会让「编辑凭证」变成三次写、半途失败留残行）|
| `InvoiceRepository` | `invoices` | 发票管理（**企业模块**，软删除）：销项 / 进项 / 费用小票的 CRUD。继承 `SoftDeleteRepository`，`soft_delete()` 置 `deleted_at`；列表默认按开票日期降序 |
| `LedgerSettingRepository` | `ledger_settings` | 账本级设置（每账本一行）：`for_current()`（get-or-create，**写路径专用**）/ `peek_current()`（只读不建行，`compute_module_states` 用 —— 纯读建行会重演 settings 的 47 行垃圾事故）|
| `PeriodClosingRepository` | `period_closings` | 已结账期间：`periods()`（排序后的期间列表）、`is_closed()`、`by_period()`、`delete(row)`。**没有软删除** —— 反结账就是把这行删掉。复合主键 `(period, ledger_id)` 是并发重复结账的最后一道唯一性防线，服务层把 `IntegrityError` 归一为 `409 period_already_closed` |
| `FxRateRepository` | `fx_rates` | 每日中间价：`for_currency()`、`latest()`、`upsert_rate()` |
| `IncomeShareRepository`   | `income_shares`    | 收入分摊计划。只加了一个**`active_plans()`**（返回 `status == "active"` 的计划，供调度器取到期项）；读列表 / 取详情 / 增删改全走基类。⚠️**刻意没有** `execute_period()` / `terminate()` 这类方法 —— 它们要写流水并重建分录，属于编排，住在 `modules/income_share/services/plans.py`；仓储层一旦能写流水，「凭证永远等于流水」这条不变式就多了一条旁路。**也没有**存「已执行期数」的列（那个数从 `transactions.income_share_id` + `period_index` 反查，见 `shared.executed_indexes`） |
| `TodoRepository` | `todos` | 待办任务（手动 + 规则派生同表）：继承基类的 `create` / `list` / `update` / `delete` / `get_or_404`，另加 **`existing_dedup_keys(skip_predicate)`**（返回满足 `skip_predicate(status)` 的既有 `dedup_key` 集合，**规则引擎去重的唯一生效来源**；`skip_predicate` 由 services 层从 `modules/todo/domain/task.py::should_skip_dedup` 传入，判据唯一来源在 domain 层） |
| `NotificationRepository` | `notifications` | 站内信：`unread_count()`（未读数，侧栏红点用）。⚠️ 与 `Todo` 是 `ondelete="CASCADE"` 外键，任务删了通知跟着走 |
| `TodoRuleRepository` | `todo_rules` | 待办规则：`enabled_rules()`（`enabled=True`，按创建时间排序 —— 扫描时的遍历顺序） |
| `AttachmentRepository` | `attachments` | 附件元数据：`scope()` **默认追加 `deleted_at IS NULL`**（软删除，与 `TransactionRepository` 同一模式）+ `list_by_ref(ref_type, ref_id)`（按业务实体查，自动叠加软删除与 `user_id` 作用域）。⚠️ `(ref_type, ref_id)` 是**多态关联、不建外键**，这里不做存在性校验 —— 那是服务层按 `ref_type` 分派到对应仓储的事。**内容去重与相册**：`find_by_sha256()`（按内容哈希查旧文件，秒传 / 复用判定用）、`get_in_ref()`（取单条并校验归属）、`album_counts()`（按相册聚合计数）、`detach_album()`（删相册前把组内附件的 `album_id` 批量置回 NULL） |
| `WardrobeItemRepository` | `wardrobe_items` | 衣物（相册卡片）：**继承 `SoftDeleteRepository`** —— 软删除与作用域隔离由那个子基类**统一**提供（`scope()` 追加 `deleted_at IS NULL`、`get()` 带作用域校验），**本类不再覆写 `get()` / `scope()`**（早期每个软删仓储各抄一份，漏一处就绕开隔离）。另加 `by_ids()`、`seasons_for(ids)`（批量读季节多选，避免序列化 N+1）、`type_usage_counts()`（每个类型挂了多少件，经 `self.scope()` 数 —— 类型列表的 `usageCount` 与删类型前的引用校验都吃它）、`detach_from_outfits(item_id)`（删衣物时把搭配四个位置（含外套）置 NULL，SQLite 不开外键级联必须显式清理）| 
| `WardrobeTypeRepository` | `wardrobe_types` | 衣柜类型目录（**硬删**，在用 ⇒ 400 由服务层判）：`by_ids()`（批量取，经 `list()` 走 `scope()` —— 衣物挂类型时挡越权 id）、`name_exists(name, slot, exclude_id=)`（**同槽位**重名判据，服务层抛 `RepositoryError` ⇒ 400）| 
| `WardrobeOutfitRepository` | `wardrobe_outfits` | 搭配（四位置含外套 + 配饰 0~N）：**继承 `SoftDeleteRepository`**，同 `WardrobeItemRepository` —— 软删除 + 作用域由子基类统一提供，本类不覆写 `get()` / `scope()`；另加 `by_ids()`、`accessory_ids(outfit_ids)`（批量读配饰，按 `sort` 升序）、`set_accessories(outfit_id, ids)`（整体替换，先清后插，重复 id 去重） | 
| `LedgerRepository` | `ledgers` | 账本（**多账本体系的隔离边界载体**）。⚠️ **本类与本层其余所有仓储都不同**：`user_scoped = False` 且 `ledger_scoped = False` —— 账本表**就是**隔离边界本身，不能按 `ledger_id` / `user_id` 过滤自己，查询一律由调用方**手动传 `filters`**。**`lock_for_closing(ledger_id)`** 是结账 / 反结账唯一的并发串行化出口：PostgreSQL 用 `SELECT … FOR UPDATE`，SQLite 用同值 `UPDATE` 取得写锁；顺序判定必须在锁内重新读取已结账集合。「我能打开哪些账本」的查询在 `routers/ledgers.py::list_ledgers` 里用手写 `select` 表达（拥有 ∪ 被分享，两段结果按 id 去重） |
| `LedgerMemberRepository` | `ledger_members` | 账本成员（把账本分享给别人的授权行，`user_id` + `ledger_id` + `role`）。同样 `user_scoped = False` / `ledger_scoped = False` —— 它是**跨越边界的表**，按任一边过滤都会漏掉「别人分享给我的」那半条数据。**`role_of(ledger_id, user_id)`** 是当前用户账本角色的唯一读出口（owner 短路，不回退到系统管理员 `is_admin`） |
| `OperationLogRepository` | `operation_logs` | **操作日志（审计）**。🚨 **本层唯一一个「查询钩子不直接复用 `scope()`」的仓储**，理由写在类文档里并逐条对照：接口有三种观察范围（`mine` 只看人 / `ledger` 本账本 / `all` 跨账本仅管理员。**🚨 日志页只用缺省的 `ledger`** —— 页面只认当前账本，另两档留给 `?scope=` 直连排查），而 `scope()` 的优先级是 `ledger_id > user_id`、一条查询只能落在一个维度上 —— 于是 `mine` 会被强行收窄到当前账本、`all` 会被收窄成单账本，正是这两个档位**想要**的东西的反面。所以 `query()` 自己组装条件（`viewer_user_id` / `viewer_ledger_id` 由路由层从**令牌**取，不是查询串）。三个公开方法：`query()`（分页 + 命中数）、`group_counts(column, …)`（操作人 / 动作 / 资源三个下拉共用一份实现 —— 范围条件抄三遍迟早只改一份）、`count_in_scope(since=)`（`since` 非空时数「今日」那一格）。⚠️ **不覆写 `get()`**：基类 `get()` 走 `session.get()`、不叠加 `scope()`，但本仓储**没有任何调用方**按 id 直查（路由只有列表与概览两个只读端点）；出现第三个端点时要重新评估 | 
| `AssetItemRepository` | `asset_items` | 家当登记（**资产管理模块**，与账本完全脱钩）：**继承 `SoftDeleteRepository`** —— 软删（`scope()` 追加 `deleted_at IS NULL`）与作用域感知的 `get()` 都由子基类统一提供，**本类不再覆写 `scope()` / `get()`**；分类走 `category_id` **单值外键**（一件资产只属于一个分类）⇒ **不涉及关联表**，与衣柜的 `wardrobe_item_seasons` 多值季节是两种形状；`category_counts()` 按分类聚合条目数（设置页分类列表的计数列），另有 `trashed()` / `trashed_count()` / `restore()` / `purge()` 四个回收站方法。⚠️ 资产**不产生流水**、不参与余额 / 净资产 / 试算平衡 |
| `AssetCategoryRepository` | `asset_categories` | 资产分类（**可自定义**，设置页可增删改，故不是枚举而是真表）：`name_exists(name, exclude_id=)`（重名判据，服务层抛 `RepositoryError` ⇒ 400）—— 与 `WardrobeTypeRepository.name_exists(name, slot, exclude_id=)`（同槽位判重）同一形状 | 
| `AssetAlbumRepository` | `asset_albums` | 资产附件分组（**资产管理模块**）：作用域是「当前用户 + 某一件资产」，同名冲突只在**同一资产内**判定（「自住房」和「车」都可以有「合同」）。**硬删**，删前由服务层把附件 `album_id` 置空回落未分类 |
| `AssetTxLinkRepository` | `asset_tx_links` | 资产 ↔ 流水关联（**资产管理模块**）：表里**只有两个 id**，不存流水字段。`list_by_assets()` 一次查询返回 `{asset_id: [...]}`（列表页用，避免 N+1）；`exclude_for_asset()` 带上 `asset_id` 一起过滤，防止端点动到别的资产的关联。🔄 解除关联是**打 `excluded` 标记（软删，2026-10-09 起，原硬删版 `delete_for_asset()` 已移除）**而不是删行：关联规则会自动补关联，墓碑行同时挡住「规则把用户解除过的流水加回来」与唯一索引重复插入。配套：`tx_ids_for_asset()`（该资产已有记录的全部流水 id，**含墓碑行**，规则应用时判「这笔要不要插」）、`revive_for_asset()`（用户重新手动关联同一笔时把墓碑行复活） |
| `AssetLinkRuleRepository` | `asset_link_rules` | 流水关联规则（**资产管理模块**）：作用域是「当前用户 + 某一件资产」，`list_by_asset()` 一次取全（启用的与停用的都要——界面要能看见并改回来） |
| `RecomputeCheckpointRepository` | `recompute_checkpoints` | 增量重算的**边界快照**读写（可再生的派生缓存，不是第二真相源）：`get_period(period)`、**`latest_at_or_before(period)`**（取期间 ≤ `period` 的最近一条，供「从某期之后恢复」）。快照三层校验 `alg_version` / `fingerprint` / `watermark` 任一不符即作废；查询失败**不致命**，由服务层回退更早快照、再不行整体重算 |
| `Repositories` | — | **聚合门面**，按属性暴露上述仓储，共享同一个 Session；构造时收 `user_id`（多用户隔离），透传给每个子仓储 |

> 数 `get_singleton()` 的调用点时注意：`grep -rn "get_singleton()" app/ | wc -l` 会把
> **本文档自身那几处字面出现**、以及**注释 / docstring 里的提及**一起算进去。
> 真实调用点是 **26 处**（剥掉注释与字符串后逐行数；`check_doc_counts.py` 的
> `truth_get_singleton` 就是这个口径）。分布：
> `app/services/` **17**（`seed` 4 / `fx` 3 / `ledger_maintenance` 2 / `recompute` 2 /
> `balances` 1 / `closing` 1 / `ledger` 1 / `module_settings` 1 / `taxonomy` 1 /
> `transactions` 1；2026-10-27 外观 8 键搬账本级后，`reset_to_demo` 的读取合并进 view、
> 只留写侧那一次；`recompute` 的两处读的是结账水位与基准币种口径）、
> `app/modules/enterprise/services/` **3**（`seed` 1 / `vouchers` 2）、
> `app/modules/personal/services/` **3**（`seed` 2 / `state` 1）、
> `app/modules/income_share/services/` **1**（`shared` 1）、
> `app/modules/todo/services/` **1**（`notify` 1）、
> `app/routers/` **1**（`taxonomy`；`settings_stats` 与 `state` 现改走模块设置外观）。
> 逐项相加 = 17 + 3 + 3 + 1 + 1 + 1 = **26**。
>
> 📌 **2026-10-21 从 39 降到 26**，降的全是**真改进**不是漏数：模块设置
> （投资范围 / 报表面板 / 衣柜规格 / 提醒与推送）搬到账本级后，读取点改走
> ``services/module_settings.view(repos)`` —— 它**先按账本定行**，只在访问非模块
> 字段时才回落 ``get_singleton()``。于是 `routers/reports`（7）、`routers/settings_stats`
> （2）、`services/state`（1）、`modules/wardrobe/services/settings`（2）、
> `modules/investment/services/state`（2）这些**纯模块读取点**不再调它。
> ⚠️ 换句话说：这个数**变小是预期的**；若某天它又涨回去，先问「是不是又有人
> 拿用户级设置行去读账本级配置了」。
>
> 这个数字栽过两次，而且**错法一模一样**：先挂在 16，然后挂在 20 ——
> 20 那一版的明细写「`services` 17 + `routers` 2 + `modules/personal/services/seed` 1」，
> 恰好漏掉 `modules/personal/services/state.py` 那一处，总数、明细与它推荐的复核命令
> 三者互不闭合。**改这里的计数请重新 `grep` 一遍，别按旧值加增量。**
>
> ⚠️ **2026-10-04 复核时**这个数是 **35**，明细也不同（`routers` 从 2 涨到 12、
> 当时还叫 `ai_panel` 的报表模块一个就占 10 处；`services` 17 处但构成变了；
> 新增 `modules/todo` 那一处）。此后电子衣柜的 `services/settings.py`（+2）等
> 新增调用点把它推到 **37**（那个值也已成旧值），再经报表中心去 AI 化
> （`ai_panel` → `reports`）与 per-ledger 改造（`module_states` 的两处迁往
> `ledger_settings.peek_current()`）增减，落到今天的 **26**。
> 判据不变：**总数对、明细错**是更隐蔽的一种漂移 ——
> 只核对总数的检查照样绿，所以明细必须与总数一起改。

> `lines_by_account()` / `lines_with_account()` 返回的 `base_amount_minor` 带符号（**借正贷负**）。
> 要变成「科目余额」还得乘上 `domain.double_entry.balance_direction(nature)` —— 仓储层不替你做这个判断。

`TaggedRepository` 是中间基类，为一组仓储统一提供标签关联的维护逻辑
（写关联表、按标签筛选）。

---

## 基类能力速查

```python
class BaseRepository(Generic[ModelT]):
    model: type[ModelT]            # 子类必须声明
    default_order: str | None      # 默认排序列
    default_order_desc: bool = False
    pk_field: str = "id"           # 主键字段名
```

| 分组 | 方法 |
| --- | --- |
| 查询 | `get` · `get_or_404` · `exists` · `list`(filters/order_by/limit/offset/**include_deleted**) · `count`(同参) · `find_one` |
| 写入 | `create` · `update` · `delete` · `delete_where` · `clear` |
| 钩子 | `before_create` · `before_update` · `after_write` · **`scope(include_deleted=)`**（默认为空；子类覆写它以注入"永远成立"的过滤条件——软删除就挂在这里） |

**安全约束**：`delete_where()` 不传条件会直接抛 `RepositoryError`，防误删全表。

> 🧩 **软删除的复用点是 `base.py::SoftDeleteRepository`**（不是每个子类各写一份）：
> 它在 `scope()` 里追加 `deleted_at IS NULL`，并覆写**作用域感知的 `get()`**
> （`BaseRepository.get()` 走 `session.get()` 主键直查、**不叠加 `scope()`**，
> 于是软删除失效 + 越权读取两个问题会一起出现；`get_or_404()` / `update()` /
> `delete()` 都建立在 `get()` 上，覆写这一处三个下游一起被纠正）。
> 当前继承它的是 `WardrobeItemRepository` / `WardrobeOutfitRepository` /
> `AssetItemRepository` 三个；**新加软删除仓储请继承它，不要照抄 `get()` / `scope()`**。
> 例外是 `TransactionRepository`（继承 `TaggedRepository`，要维护标签关联表）与
> `AttachmentRepository` —— 这两个仍各自实现了 `scope()`，理由见各自的类文档。

### 软删除：为什么过滤挂在 `scope()` 而不是每个调用点

流水不做物理删除。删除 = 置 `transactions.deleted_at`（见 `db/README.md`），
`TransactionRepository.scope()` 在**未显式传 `include_deleted=True`** 时返回
`[Transaction.deleted_at.is_(None)]`，`list()` / `count()` 自动带上它。

这样做不是为了优雅，而是为了**不漏**：过滤条件挂在基类上，上层十几个读取点
（`state` / `journaling` / `fx_pnl` / `ledger` / `routers`）都不需要各自记得加条件，
新增读取路径时也自动生效。反过来，任何一处漏过滤都不会报错，只会让已删除的流水
悄悄重新参与余额与统计。

两条纪律：

1. **要特意读已删除的行，只有两个正当入口**：`trashed()` / `trashed_count()`
   （回收站列表），以及显式 `include_deleted=True`（删账户 / 往来方 / 分期时解除悬空引用）。
2. **本文件里手写的 `select()` 不吃这个钩子**，必须自己补 `deleted_at IS NULL`：
   `TagRepository.usage_counts()`、`PartyRepository.usage_counts()`、
   `AccountRepository.usage_counts()`（转出腿与转入腿各统计一次后相加，
   即「与该账户有关的流水条数」）、`AccountRepository.posting_counts()`
   （在前者之上再补**分类腿** `transactions.category`）共 4 处。**新增裸 SQL 时务必自查**。
   ⚠️ 分类腿是最容易漏的一腿：收支科目从来不是任何一笔流水的 `account_id`，
   漏了它「餐饮」会被判成没被用过，于是允许往它下面挂子科目 —— 挂完之后
   它名下几十笔流水就从**叶子口径**里凭空消失了（`ledger._guard_no_postings`
   与前端「新增科目」弹窗的父科目下拉都读这个数）。
   （`InstrumentKindRepository.usage_counts()` 也是手写聚合，但它数的是 `currencies` ——
   那张表没有软删除，所以不需要补条件。）
   ⚠️ 同样的问题也出现在**路由层**：`routers/accounts.py` 曾经手写过一份
   `transactionCount` 计数并漏掉这个条件，回收站里的流水会被算进账户详情 ——
   已改为调用 `AccountRepository.usage_counts()`。

### user_id 隔离：与软删除同一套 scope 机制

多用户落地后，`Repositories(session, user_id=...)` 把 `user_id` 透传给每个仓储，
各仓储在 `scope()` 里**默认叠加 `user_id` 过滤**（与软删除的 `deleted_at IS NULL`
挂在同一个钩子上）。调用方不用记得传过滤 —— `core/deps.get_repos` 从 JWT 解出
`user_id` 后自动注入。

三条必须记住的约束：

1. **只有两张业务表全局共享、不加 `user_id`**：`fx_rates`（汇率/价格是市场公知）与
   `instrument_kinds`（标的类型是结构性常量）；`users` 本身是隔离的「根」。
   其余业务表一律按 `user_id` 隔离（多数 `nullable=True` 兼容老库；`currencies`
   与 `period_closings` 把 `user_id` 并入复合主键）。
2. **手写 SQL 必须自查**：和软删除一样，本文件里手写的 `select()` / `delete()`
   不吃 `scope()` 钩子，要自己补 `user_id` 条件（`JournalRepository` 的清空类方法
   已按 `user_id` 过滤，新增裸 SQL 时务必带上）。
3. **故意绕过仓储层的是 `routers/auth.py` 与 `routers/users.py`**：两者都直接
   `session.execute()` / `session.get()` 查 `users` 表本身 —— 账号在 `user_id` 隔离
   之「上」，不该、也无法套仓储层的 user scope（见 `routers/README.md` 的 auth / users 组）。

### 账本隔离：`ledger_id` 优先于 `user_id`，以及「跨账本扫描」怎么办

多账本落地后，`scope()` 的优先级是 **`ledger_id` > `user_id`**：

* 账本数据表（默认 `ledger_scoped=True`）在有 `ledger_id` 时按账本过滤；
  `ledger_id` 为空（老库未迁移）时**回退到 `user_id`**，保证改造向前兼容；
* 用户级表（`settings` 一类）显式声明 `ledger_scoped = False`；
* 全局表（`fx_rates` / `instrument_kinds`）两者皆 `False`，不加过滤。

🚨 **`scope_token` 必须与 `scope()` 逐字同源**（都在 `BaseRepository` 里，
账本优先、回退用户）。它决定**播种实体 id 的后缀**（`<base>__<token>`，
见 `domain.catalog.scoped_id`）—— 两处一分叉，「按 A 账本造出来的 id」就会被
「按 B 账本过滤的查询」找不到，症状是**「新增成功了但列表里没有」**（不报错）。

#### `Repositories.for_ledger(ledger_id, *, user_id=None)`

调度器（后台 job）是**跨账本**跑的：它必须用一个**无作用域**的 `Repositories(session)`
扫出所有账本里到期的实体，但**执行时每一个实体都得投回它自己所属的账本**：

```python
scan = Repositories(session)                       # 只用来扫
for plan in scan.recurring.due_plans(today):
    execute_recurring_period(scan.for_ledger(plan.ledger_id), plan.id)
```

不投的后果**全都不报错**：写出的行 `ledger_id = NULL`，被 `scope()` 永久挡在
列表外（**用户看不见**）；`rebuild_journal` 退化成「全库重算」并在裸 `gl_equity`
上撞外键。三条语义（三条都是刻意设计，改之前先读 docstring）：

| 入参 | 结果 | 为什么 |
| --- | --- | --- |
| `ledger_id` 为空 | 原样返回（**同一个对象**） | 老库尚未账本化的行没有「自己的账本」；请求路径下的调用方本来就绑着账本，不该被抹成无作用域 |
| 已绑在**同一个**账本上、且没显式传 `user_id` | 原样返回 | 只有一个合理答案（沿用现状）；另造一个 `user_id=None` 的实例等于把请求人身份悄悄丢了 |
| 其余 | 新的 `Repositories`（**共用同一个 session**，所以仍在调用方那个事务里） | job 靠「一个事务包住一批、每个实体一个保存点」保证单点失败不留残账 |

`user_id` 默认空表示**这个动作没有请求人**（系统定时生成）⇒ 写下去的流水
`user_id` 为空 ⇒ 前端「记账人」显示「系统」。要留名的调用方显式传
（站内信就应当落到收件人名下）。

回归：`backend/tests/scheduler_test.py`（§1 语义 / §8 两本账本互不串味 / §9 保存点）。

#### 「按记账人筛选」的取值域：`actor_counts()` 与 `SYSTEM_ACTOR_ID`

`transactions.user_id` 就是**记账人**。按它筛选要给前端一个**下拉**，而下拉需要
两样东西：能筛的值、以及每个值有多少条 —— 都由这里出：

| 名字 | 作用 | 关键约束 |
| --- | --- | --- |
| `SYSTEM_ACTOR_ID`（`__system__`） | 「**没有记账人**」那一桶的**筛选值** | 那桶的 `user_id` 是 `NULL`，而空串在查询参数里表示「不筛选」⇒ 必须有第三个值。真实 id 恒为 `u_` 前缀，撞不上 |
| `build_filters(user_id=…)` | 把筛选值翻成 SQL 条件 | `None` = **不加条件**（不筛选）；`SYSTEM_ACTOR_ID` = `IS NULL` 条件。**这两个混起来的表现是「筛了等于没筛」，且不报错** |
| `actor_counts(filters=…)` | `[(user_id \| None, 条数), …]`，多的在前 | 在 `scope()` 之上叠加传进来的 `filters`，口径与列表**逐字一致** |

两条容易写错的：

1. **调用方传进来的 `filters` 必须去掉「按记账人」那一条**（
   `modules/personal/services/state.py::build_transaction_page` 为此刻意建了两份
   filters）。带着它去统计，选中一个人之后下拉里就只剩他自己 —— 用户看到的是
   「一选人就少了一半选项」。
2. **不能把取值域限制成「当前成员」**。记账人**可能已经被移出账本**（成员关系比
   流水短命），拿成员表当取值域就会出现「列表里看得见这个人记的账、下拉里却
   找不到他」。名字由 `services/serializers.user_labels` 查，与列表行同源。

回归：`backend/tests/audit_test.py` §4c（两人共享账本 → 各筛各的 → 移出成员后
仍能筛出他 → CSV 里名字还在）、`backend/tests/scheduler_test.py` §2（「系统」
那一桶能筛，且按请求人自己筛**筛不出** job 生成的那笔）。

#### 🚨 双空 ⇒ 拒绝，绝不「删全表」
`JournalRepository.clear_lines()`（`rebuild_journal` 的第一步）在
`ledger_id` 与 `user_id` **同时为空**时**抛 `RepositoryError`**，不执行任何删除。

这条分支以前是 `delete(JournalLine)` + `delete(JournalEntry)` **无 `WHERE`** ——
删掉的是**所有用户所有账本**的凭证。它唯一的触发条件就是「无作用域」，
而 `rebuild_journal` 是「清空后全量重插」：真跑起来的结果是重建到一半在别处失败、
整笔回滚（数据侥幸没坏）—— 换句话说，**那份数据的完整性是靠一个崩溃在兜底**。
2026-10-15 在临时实例上实测确认了这条链路（定期交易 job 用裸
`Repositories(session)` 执行 ⇒ 走到这里），随后加了这道闸。

同一条纪律也适用于**用户级 vs 账本级**：`clear_lines()` 按 `user_id` 删是**错的**
（会把同一用户的**另一本**账本的凭证删掉再按本账本重插，那本账的余额静默归零），
所以判据必须与 `scope()` 一样账本优先。回归在 `scheduler_test.py` §6。

---

## 依赖关系

- **依赖**：`db`（模型与 Engine）、`core`（通过 `db` 间接）
- **被依赖**：`services`、`routers`（路由里只用于 `Depends(get_repos)` 和少量直查）
- **依赖方向不变式**：仓储层**不能** import `services` 或 `routers`

---

## 使用方式

```python
# 路由层：拿聚合门面
def list_accounts(repos: Repositories = Depends(get_repos)):
    rows = repos.accounts.list(order_by=[Account.sort.asc()])

# 服务层：同样通过门面访问，共享同一个 Session（因此同一事务内可见未提交写入）
def create_account(repos: Repositories, payload: dict) -> dict:
    row = repos.accounts.create({...})
    repos.session.flush()
```

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 给某资源加专用查询 | 对应 Repository 加方法，**不要**在路由里拼 SQL |
| 新表接入 | `repos.py` 加子类 → 挂到 `Repositories` 聚合上门面属性 |
| 写入时要维护关联表 | 覆写 `after_write()`（参考 `TaggedRepository`） |
| 需要"字段唯一"校验 | 在仓储加 `find_one()` 查询，在**服务层**做判断并抛 `RepositoryError` |
