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
| `base.py` | `RepositoryError`、`NotFound`、`BaseRepository` | 通用仓储基类与异常体系 |
| `repos.py` | **30 个具体仓储**（+ `TaggedRepository` 中间基类）+ `Repositories` 聚合门面 | 各资源的仓储实现 |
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
| `SettingRepository` | `settings` | 单行表读写：`get_singleton()`（**唯一读取姿势**，无则建默认行，全项目 **39 处调用**） |
| `CurrencyRepository` | `currencies` | `ensure(code)`（存在即取、不存在即建，导入/初始化专用）、**`codes_in_use()`**（删除前的唯一判据：账户一侧**排除 `meta_data.holding` 持仓科目**，流水一侧 `currency` + `instrument` 都要数、**且不滤回收站里的软删流水** —— 口径与 `seed.retire_orphan_holdings` 同源） |
| `InstrumentKindRepository` | `instrument_kinds` | 标的类型目录（`code` 是自然主键）：`exists(code)`、`usage_counts()`（每个类型被多少只标的引用 ⇒ 有引用就拒绝删） |
| `AccountGroupRepository` | `account_groups` | |
| `AccountRepository` | `accounts` | 含按类型/归档筛选、`usage_counts()`（每个账户的流水条数，转出 **+ 转入**，已进回收站的流水不计）、`unassign_group()`（删分组时把组内账户的 `group_id` 置空） |
| `TagRepository` | `tags` | 含使用次数统计、`name_exists(name, exclude_id=)`（唯一性校验，判断在服务层抛 `RepositoryError`） |
| `PartyRepository` | `parties` | 继承 `TaggedRepository` |
| `TransactionRepository` | `transactions` | 含筛选 + 分页 + 区间汇总 + 关键字搜索 + 按账户 / 按 ID / 按分期取（`by_account()`、`by_ids()`、`by_installment()`）；`build_filters(…)`（把接口筛选参数翻译成 SQL 条件，**列表与详情共用**）、`query(filters=/limit=/offset=)`（流水页与回收站页的分页查询）；**软删除 / 回收站**：`soft_delete()`、`restore()`、`purge()`、`purge_trash()`、`trashed()`、`trashed_count()`、`scope(include_deleted=)`（默认过滤掉 `deleted_at` 非空的行）、`rule_condition_filters()`（把关联规则的 `condition` JSON 翻译成流水筛选条件，供资产管理模块的规则引擎复用） |
| `ReconciliationRepository` | `reconciliations` | |
| `InstallmentRepository` | `installments` | 继承 `TaggedRepository` |
| `RecurringPlanRepository` | `recurring_plans` | 定期交易计划。本类只加了 **`due_plans(ref_date=None)`**（返回 `status == "active"` 且 `next_date <= ref_date` 的计划，供调度器 `modules/recurring/services/scheduler.py::_execute_due_plans` 取到期项）；读列表 / 取详情 / 增删改全走基类 `list()` / `get_or_404()` / `create` / `update` / `delete`。⚠️「前推 `next_date` + `executed_count` +1」**不在仓储层** —— 那是 `modules/recurring/services/plans.py::execute_recurring_period`（与只推日期、不建流水的 `skip_recurring_period`）干的，推算真身是纯函数 `domain/plans.py::calculate_next_date`。本类**没有** `active()` / `due()` / `advance()` |
| `JournalRepository` | `journal_entries` | 会计凭证：`clear_lines()`（清空重建）；**读分录**：`lines_by_account()`（按科目，供汇兑损益；带 `exclude_source_type=` 以便排除结转凭证）、**`count_entries()`**（按条件数分录条数，`services/journal.py` 组装分录页时算总条数）、`lines_with_account()`（全账，供试算平衡 / 科目余额）、`entries_with_lines()`（凭证 + 分录行，供凭证明细；排序 = 「日期 → 单据创建时间 → 单据 id」倒序，行内「借在前贷在后」）、`ordered_heads()`（全表 `(id, date, source_type)` 同序升序，供凭证号编号 —— **必须扫全表**，否则同一张凭证在不同筛选区间会拿到两个号）。🚨 两种顺序都靠 `_SOURCE_CREATED_AT`（join 回 `transactions.created_at`）而不是凭证 id：分录是**全量重建**的，凭证 id 是那时现生成的随机串，拿它排序会让同一天几张凭证每写一次就互换号、列表重新洗牌 |
| `PeriodClosingRepository` | `period_closings` | 已结账期间：`periods()`（排序后的期间列表）、`is_closed()`、`by_period()`、`delete(row)`。**没有软删除** —— 反结账就是把这行删掉 |
| `FxRateRepository` | `fx_rates` | 每日中间价：`for_currency()`、`latest()`、`upsert_rate()` |
| `IncomeShareRepository`   | `income_shares`    | 收入分摊计划。只加了一个**`active_plans()`**（返回 `status == "active"` 的计划，供调度器取到期项）；读列表 / 取详情 / 增删改全走基类。⚠️**刻意没有** `execute_period()` / `terminate()` 这类方法 —— 它们要写流水并重建分录，属于编排，住在 `modules/income_share/services/plans.py`；仓储层一旦能写流水，「凭证永远等于流水」这条不变式就多了一条旁路。**也没有**存「已执行期数」的列（那个数从 `transactions.income_share_id` + `period_index` 反查，见 `shared.executed_indexes`） |
| `TodoRepository` | `todos` | 待办任务（手动 + 规则派生同表）：继承基类的 `create` / `list` / `update` / `delete` / `get_or_404`，另加 **`existing_dedup_keys(skip_predicate)`**（返回满足 `skip_predicate(status)` 的既有 `dedup_key` 集合，**规则引擎去重的唯一生效来源**；`skip_predicate` 由 services 层从 `modules/todo/domain/task.py::should_skip_dedup` 传入，判据唯一来源在 domain 层） |
| `NotificationRepository` | `notifications` | 站内信：`unread_count()`（未读数，侧栏红点用）。⚠️ 与 `Todo` 是 `ondelete="CASCADE"` 外键，任务删了通知跟着走 |
| `TodoRuleRepository` | `todo_rules` | 待办规则：`enabled_rules()`（`enabled=True`，按创建时间排序 —— 扫描时的遍历顺序） |
| `AttachmentRepository` | `attachments` | 附件元数据：`scope()` **默认追加 `deleted_at IS NULL`**（软删除，与 `TransactionRepository` 同一模式）+ `list_by_ref(ref_type, ref_id)`（按业务实体查，自动叠加软删除与 `user_id` 作用域）。⚠️ `(ref_type, ref_id)` 是**多态关联、不建外键**，这里不做存在性校验 —— 那是服务层按 `ref_type` 分派到对应仓储的事。**内容去重与相册**：`find_by_sha256()`（按内容哈希查旧文件，秒传 / 复用判定用）、`get_in_ref()`（取单条并校验归属）、`album_counts()`（按相册聚合计数）、`detach_album()`（删相册前把组内附件的 `album_id` 批量置回 NULL） |
| `WardrobeItemRepository` | `wardrobe_items` | 衣物（相册卡片）：**覆写 `get()`** —— 软删除与作用域隔离必须在这一层一起管，否则 `get_or_404()` / `update()` / `delete()` 全走基类 `get()` 会**绕开 `scope()`**，读到已软删的行或别人的行（实测踩过）。另加 `by_ids()`、`seasons_for(ids)`（批量读季节多选，避免序列化 N+1）、`type_usage_counts()`（每个类型挂了多少件，经 `self.scope()` 数 —— 类型列表的 `usageCount` 与删类型前的引用校验都吃它）、`detach_from_outfits(item_id)`（删衣物时把搭配四个位置（含外套）置 NULL，SQLite 不开外键级联必须显式清理）| 
| `WardrobeTypeRepository` | `wardrobe_types` | 衣柜类型目录（**硬删**，在用 ⇒ 400 由服务层判）：`by_ids()`（批量取，经 `list()` 走 `scope()` —— 衣物挂类型时挡越权 id）、`name_exists(name, slot, exclude_id=)`（**同槽位**重名判据，服务层抛 `RepositoryError` ⇒ 400）| 
| `WardrobeOutfitRepository` | `wardrobe_outfits` | 搭配（四位置含外套 + 配饰 0~N）：**覆写 `get()`** —— 理由与 `WardrobeItemRepository` 逐字相同（软删除 + 作用域隔离）；`by_ids()`、`accessory_ids(outfit_ids)`（批量读配饰，按 `sort` 升序）、`set_accessories(outfit_id, ids)`（整体替换，先清后插，重复 id 去重） | 
| `LedgerRepository` | `ledgers` | 账本（**多账本体系的隔离边界载体**）。⚠️ **本类与本层其余所有仓储都不同**：`user_scoped = False` 且 `ledger_scoped = False` —— 账本表**就是**隔离边界本身，不能按 `ledger_id` / `user_id` 过滤自己，查询一律由调用方**手动传 `filters`**。⚠️ **本类刻意没有专用查询方法**（原 `list_for_user(user_id)` / `list_owned(user_id)` 全项目零调用，2026-10-13 随死代码清理移除）：「我能打开哪些账本」的查询在 `routers/ledgers.py::list_ledgers` 里用手写 `select` 表达（拥有 ∪ 被分享，两段结果按 id 去重） |
| `LedgerMemberRepository` | `ledger_members` | 账本成员（把账本分享给别人的授权行，`user_id` + `ledger_id` + `role`）。同样 `user_scoped = False` / `ledger_scoped = False` —— 它是**跨越边界的表**，按任一边过滤都会漏掉「别人分享给我的」那半条数据 | 
| `OperationLogRepository` | `operation_logs` | **操作日志（审计）**。🚨 **本层唯一一个「查询钩子不直接复用 `scope()`」的仓储**，理由写在类文档里并逐条对照：接口有三种观察范围（`mine` 只看人 / `ledger` 本账本 / `all` 跨账本仅管理员。**🚨 日志页只用缺省的 `ledger`** —— 页面只认当前账本，另两档留给 `?scope=` 直连排查），而 `scope()` 的优先级是 `ledger_id > user_id`、一条查询只能落在一个维度上 —— 于是 `mine` 会被强行收窄到当前账本、`all` 会被收窄成单账本，正是这两个档位**想要**的东西的反面。所以 `query()` 自己组装条件（`viewer_user_id` / `viewer_ledger_id` 由路由层从**令牌**取，不是查询串）。三个公开方法：`query()`（分页 + 命中数）、`group_counts(column, …)`（操作人 / 动作 / 资源三个下拉共用一份实现 —— 范围条件抄三遍迟早只改一份）、`count_in_scope(since=)`（`since` 非空时数「今日」那一格）。⚠️ **不覆写 `get()`**：基类 `get()` 走 `session.get()`、不叠加 `scope()`，但本仓储**没有任何调用方**按 id 直查（路由只有列表与概览两个只读端点）；出现第三个端点时要重新评估 | 
| `AssetItemRepository` | `asset_items` | 家当登记（**资产管理模块**，与账本完全脱钩）：**覆写 `scope()`** 追加 `deleted_at IS NULL`（软删除，与 `TransactionRepository` / `WardrobeItemRepository` 同一模式）；分类走 `category_id` **单值外键**（一件资产只属于一个分类）⇒ **不涉及关联表**，与衣柜的 `wardrobe_item_tags` 多值标签是两种形状；`category_counts()` 按分类聚合条目数（设置页分类列表的计数列）。⚠️ 资产**不产生流水**、不参与余额 / 净资产 / 试算平衡 |
| `AssetCategoryRepository` | `asset_categories` | 资产分类（**可自定义**，设置页可增删改，故不是枚举而是真表）：`name_exists(name, exclude_id=)`（重名判据，服务层抛 `RepositoryError` ⇒ 400）—— 与 `WardrobeTypeRepository.name_exists(name, slot, exclude_id=)`（同槽位判重）同一形状 | 
| `AssetAlbumRepository` | `asset_albums` | 资产附件分组（**资产管理模块**）：作用域是「当前用户 + 某一件资产」，同名冲突只在**同一资产内**判定（「自住房」和「车」都可以有「合同」）。**硬删**，删前由服务层把附件 `album_id` 置空回落未分类 |
| `AssetTxLinkRepository` | `asset_tx_links` | 资产 ↔ 流水关联（**资产管理模块**）：表里**只有两个 id**，不存流水字段。`list_by_assets()` 一次查询返回 `{asset_id: [...]}`（列表页用，避免 N+1）；`exclude_for_asset()` 带上 `asset_id` 一起过滤，防止端点动到别的资产的关联。🔄 解除关联是**打 `excluded` 标记（软删，2026-10-09 起，原硬删版 `delete_for_asset()` 已移除）**而不是删行：关联规则会自动补关联，墓碑行同时挡住「规则把用户解除过的流水加回来」与唯一索引重复插入。配套：`tx_ids_for_asset()`（该资产已有记录的全部流水 id，**含墓碑行**，规则应用时判「这笔要不要插」）、`revive_for_asset()`（用户重新手动关联同一笔时把墓碑行复活） |
| `AssetLinkRuleRepository` | `asset_link_rules` | 流水关联规则（**资产管理模块**）：作用域是「当前用户 + 某一件资产」，`list_by_asset()` 一次取全（启用的与停用的都要——界面要能看见并改回来） |
| `Repositories` | — | **聚合门面**，按属性暴露上述仓储，共享同一个 Session；构造时收 `user_id`（多用户隔离），透传给每个子仓储 |

> 数 `get_singleton()` 的调用点时注意：`grep -rn "get_singleton()" app/ | wc -l` 会把
> **本文档自身那几处字面出现**也算进去。真实调用点是 **39 处** ——
> 只数 `.py` 并排除定义行才准：`grep -rn "get_singleton()" app/ --include="*.py" | grep -v "def get_singleton" | wc -l`。分布：
> `app/routers/` 13（`ai_panel` 10 / `taxonomy` 1 / `settings_stats` 2）、
> `app/services/` 17（`ledger` 6 / `seed` 4 / `fx` 3 / `balances` 1 / `closing` 1 /
> `journaling` 1 / `state` 1）、`app/modules/personal/services/` 3（`seed` 2 / **`state` 1**）、
> `app/modules/investment/services/` 2（`state.py` 读设置里的分组范围）、
> **`app/modules/income_share/services/` 1（`shared.py::write_refund` 取本位币 ——
> 退款按本位币退，不按合同原币）**、
> `app/modules/todo/services/` 1（`notify.py` 写通知时取当前用户设置）。
>
> 这个数字栽过两次，而且**错法一模一样**：先挂在 16，然后挂在 20 ——
> 20 那一版的明细写「`services` 17 + `routers` 2 + `modules/personal/services/seed` 1」，
> 恰好漏掉 `modules/personal/services/state.py` 那一处，总数、明细与它推荐的复核命令
> 三者互不闭合。**改这里的计数请重新 `grep` 一遍，别按旧值加增量。**
>
> ⚠️ 2026-10-04 复核：**总数仍是 35，但明细变了** —— `routers` 从 2 涨到 12
> （`ai_panel` 一个模块就占 10 处），`services` 仍是 17 处但构成变了，
> 并新增 `modules/todo` 那一处。**总数对、明细错**是更隐蔽的一种漂移：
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
