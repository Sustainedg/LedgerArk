# 数据层 · db

> 向下对接具体数据库，向上提供**一套与数据库无关**的执行接口。
> 仓储层只认这里的方法名，永远不知道底下是 SQLite 还是 PostgreSQL。

---

## 职责边界

**做**
- 按连接串识别并构造方言执行后端（Backend）
- 管理 Engine、会话工厂、事务上下文、健康检查
- 定义 ORM 模型与公共列（主键、时间戳、命名约定）

**不做**
- 建表与 schema 迁移（→ `migrations.py` / [`backend/alembic/README.md`](../../alembic/README.md)）
- 业务规则判断（→ `domain/`）
- 具体资源的查询组合（→ `repositories/`）

---

## 文件清单

| 文件 | 关键符号 | 职责 |
| --- | --- | --- |
| `dialects.py` | `DatabaseBackend`、`SqliteBackend`、`PostgresBackend`、`DialectCapabilities`、`build_backend()`、`resolve_backend()` | 方言差异收敛点 |
| `engine.py` | `Database`、`db`（全局单例）、`collapse_duplicate_settings()`、`_safe_url()`、`safe_url`、`sqlite_file_of()`、`probe_target()` | Engine / 会话 / 事务 / 健康检查 / **试连目标库**（建表与迁移已移交 `migrations.py`） |
| `migrations.py` | `upgrade_to_head()`、`current_revision(engine)`、`MigrationError` | **Alembic 版本控制的唯一入口**（启动时自动升库 + 老库盖章）。`current_revision()` 读当前库记录的版本号、**没有版本表返回 `None`** —— 判「是不是老库、要不要盖章」的第一步 |
| `models.py` | **38 张业务表** + 7 张关联表（合计 `Base.metadata` 45 张）。🚨 两把尺子都钉在 `check_doc_counts.py` 上：业务表 = `^    __tablename__` 的命中数（38，含**没有外键**的 `operation_logs`），关联表 = 模块级 `Table(...)` 的调用数（7，**它们不写 `__tablename__`** ⇒ 不会被算进业务表） | ORM 模型 |
| `base.py` | `Base`、`TimestampMixin`、`StrId()`、`new_id()`、`base36(value)`、`NAMING_CONVENTION` | 声明基类与公共列。`new_id()` 内部把毫秒时间戳编成 **base36 取末三位**当可读前缀（`_B36` = 0-9a-z），让 id 自带时间信息 —— `base36` 只服务于这一处 |
| `__init__.py` | — | 层说明 |

> 🚨 **本层不再负责建表与 schema 迁移**。历史上这里有三张手工登记表
> （`LIGHT_COLUMNS` / `LIGHT_WIDTHS` / `LIGHT_INDEXES`）与 `sync_schema()`，
> 已在引入 Alembic 时删除 —— 它们无法表达删列 / 改列名，也没有版本号。
> 改字段的流程见 `backend/alembic/README.md`。

### 数据表

| 表 | 模型 | 说明 |
| --- | --- | --- |
| `users` | `User` | 多用户账号：`username`（唯一）、`password_hash`、`display_name`、`is_admin`，以及**个人 API Token 四列** —— `api_token_hash`（**鉴权唯一依据**：库里只存 `sha256(token)`）、`api_token_prefix`（UI 识别用前缀）、`api_token_updated_at`、`api_token_encrypted`（**Fernet 可逆密文**，只为「设置 · 用户」回看 / 复制明文；`NULL` = 无 token 或无密文）。⚠️ 本次「可回看」改动**之前**生成的旧 token 没有密文，不可回看、只能重置；认证仍走哈希，密文损坏 / 密钥轮换时按「不可读」处理而非 500。**多用户隔离的根** —— per-user 表都挂 `user_id` 外键指向它 |
| `ledgers` | `Ledger` | **账本 = 数据隔离的边界单位**，一套独立的科目树 / 流水 / 凭证 / 设置。`kind`（**`personal` / `team` / `enterprise`**）、`owner_user_id`、`org_id`、`base_currency`、`icon`、`is_archived`。⚠️ **`org_id` 的现状**：`routers/ledgers.py::create_ledger` 只放行 `personal` / `enterprise`，`team` 因组织创建入口未落地而**直接 400**；`enterprise` 也暂以个人身份持有（**`org_id = NULL`**）。**全库没有任何 `org_id` 校验**——`models.py` 里「team / enterprise ⇒ org_id 必填」是组织管理落地后的设计意图，不是现行为。⚠️ **主键 `id` 前缀 `led_`**。它与其他所有表是**反的关系** —— 别表按 `ledger_id` 挂它，是它定义了隔离边界。设计见 [多账本与企业级用户体系设计.md](../../../docs/核心/多账本与企业级用户体系设计.md) |
| `ledger_members` | `LedgerMember` | 账本成员授权行（把账本分享给别人）：`ledger_id` + `user_id` + `role`（**`owner` / `admin` / `write` / `read`** 从高到低）。⚠️ **跨边界的表** —— 按 `ledger_id` 或 `user_id` 单独过滤都会漏掉「别人分享给我的」那半条数据，故两个仓储都不自动 scope |
| `organizations` | `Organization` | 企业组织（**为多租户预留**）。第一期**没有路由读它**，personal 账本的 `org_id` 恒为 NULL |
| `org_members` | `OrgMember` | 组织成员与组织角色（同上，预留） |
| `settings` | `Setting` | **per-user 设置行**（按 `user_id` 定位，无则建默认行）：基准币种、结算汇率来源、**持仓成本结转方法**（`cost_method`，默认 `wavg`）、侧栏折叠（`sidebar_collapsed`）|。**0031/0032/0034/0038 迁移后本表只剩 8 列**：20 个模块键由 0031 搬去 `ledger_settings.module_settings`（见下行；0034 又把 nav 3 键、0038 把**外观 8 键** —— 主题 / 强调色 / 壁纸×4 / 涨跌色 / 收支色（`gain_color` / `income_expense_color` 也随迁）—— 搬去账本级），另两个**从未被读写的残留列**已删除 —— `accounting_standard`（准则镜像，权威在 `Ledger`）与 `ledger_id`（批量加列的残留；删它让 `routers/ledgers.py` 的 `LEDGER_CASCADE_SKIP` 豁免名单得以清空）。`Setting` 因此**不再混** `UserLedgerScopeMixin`，只保留 `user_id` 一个作用域维度
| `ledger_settings` | 账本级设置（每账本恰好一行，`ledger_id` 唯一索引）：**`module_overrides`**（per-ledger 模块开关）+ **`module_settings`**（per-ledger 模块设置，48 个键：0031 从用户级 `settings` 搬来 20 键（投资范围 / 报表面板 / 衣柜照片规格 / 提醒与推送）+ nav 3 键（0034 搬来）+ 外观 8 键（0038 搬来：主题 / 强调色 / 壁纸×4 / 涨跌色 / 收支色 —— 用户需求「外观只作用于当前账本」）+ AI 助手 17 键（直加，不经迁移））。两者都曾错放在用户级 `settings` 上 —— 一个用户全部账本共享一份，A 账本改设置会串到 B 账本（0028 修开关、0031 修设置、0038 修外观）。与 `settings` 的分工见 `LedgerSetting` 模型注释；模块设置的读写入口是 `services/module_settings.py` |
| `currencies` | `Currency` | 标的注册表（表名仍叫 `currencies`，语义已升级）：`code`（**标的代码**，`String(24)`，允许 `SH.600519` 这类带点号 / 后缀的写法，与 `schemas.contracts.CurrencyCode` 的 24 必须一致）、`rate_micro`（基准价，货币=汇率/证券=最新单价，缩放 1e6）、`kind`（标的类别：`currency`（现金）或 **`instrument_kinds` 表里的一个代码**，不再是写死的枚举） |
| `instrument_kinds` | `InstrumentKind` | **「标的类型」目录**（设置页可增删改）：`code` 是**人类可读主键**（`bond`/`fund`/`stock`/`future`…，不走 `StrId` —— 它要落到 `currencies.kind` 与 `transactions.kind` 上，随机串两处都读不懂）、`name`、`unit`（**数量单位**：股 / 份 / 张 / 手，只用在措辞上 —— 凭证摘要「买入 1000 股 贵州茅台」；空串 = 不提单位。**放在目录里而不是写死在代码里**：类型是用户可增删改的，写死一份映射会让新建类型永远没有单位）、`sort`。现金 `currency` **不在这张表里**（结构性常量）。改 `code` 等于让引用它的标的失去类型，故 PATCH 不收 `code` |
| `account_groups` | `AccountGroup` | 账户分组 |
| `accounts` | `Account` | 科目（「分类 = 账户」大一统模型）：`nature`（财务元类别）、`type`（业务子类型）、`is_system`（系统科目标记）、`parent_id`（邻接表父指针，NULL=根节点）、`sort`（同级排序）、`meta_data`（JSON 扩展元数据）、`initial_balance_minor`、账单周期起止日、归档标记 |
| `tags` | `Tag` | 标签 |
| `parties` | `Party` | 交易对象 |
| `transactions` | `Transaction` | 流水：原币金额、转入金额（`to_amount_minor`）、币种、结算汇率（`rate_micro`）、本位币金额（`base_amount_minor`）、类型（支出/收入/转账/换汇/买入/卖出）、`qty_minor`（证券数量，缩放 1e8）、`price_micro`（成交单价，缩放 1e6）、`instrument`（**标的代码**，买卖专用，其余类型恒为空串）、`kind`（**标的类型的冗余快照**：现金类变动恒为 `currency`，买卖记下当时那只标的的类型 —— 之所以冗余而非回查 `currencies.kind`，是因为标的类型日后可改，流水要留住「当时那一笔是什么类型」）、关联账户；`deleted_at` 非空 = **已进回收站**（软删除，默认不参与任何查询）；`reconciled_at` 非空 = **该笔已与账单逐笔核对过**（纯对账元数据，不参与任何金额计算） |
| `reconciliations` | `Reconciliation` | 对账记录：系统账面 vs 实际、差异、状态 |
| `installments` | `Installment` | 分期计划：总额、期数、间隔、还款进度。`kind` 分派 `payment`（分期付款）/ `depreciation`（折旧摊销） |
| `recurring_plans` | `RecurringPlan` | 定期交易计划（设计稿已随 2026-10-05 `docs/` 重组移除，现行说明见 [定期交易模块.md](../../../docs/模块/定期交易模块.md)）。已全量落地：仓储 `RecurringPlanRepository`、服务 `modules/recurring/services/plans.py`、路由 `routers/recurring.py`（5 路径 / 8 操作）、后台调度器 `modules/recurring/services/scheduler.py`。字段：`tx_type`（expense/income/transfer）、`amount_minor`（**每期固定金额，没有「总额」概念**，故不复用 `installments`）、`interval`（多出 `weekly` / `yearly`）、`next_date`、`periods`（**0 = 无限期**）、`executed_count`、`status`（active/paused/done） |
| `journal_entries` | `JournalEntry` | 会计凭证头：日期、来源类型、来源 ID、描述 |
| `journal_lines` | `JournalLine` | 凭证分录行：科目、借贷方向、原币金额、本位币金额（带符号）、汇率、分类 |
| `voucher_lines` | 借贷记账凭证的分录行（企业模块）：`type="voucher"` 流水的子表，N 借 M 贷。凭证头是流水（`account_id`/`to_account_id` 恒空），分录仍由 `rebuild_journal` 全量派生 —— 直接写 `journal_*` 会被下一次重建静默抹掉。`user_id`/`ledger_id` 两列必须随凭证头显式写（`JournalLine` 栽过同一个坑）|
| `invoices` | `Invoice` | 发票管理（企业模块）：销项 / 进项 / 费用小票的独立业务登记。`kind` 区分类型（sales/purchase/expense），金额三段式（`amount_minor` + `tax_amount_minor` = `total_amount_minor`），`tax_rate_micro` 税率（×1e6），状态机 draft→verified→void，软删除（`deleted_at`）。不直接写流水 / 分录 —— 原始凭证的数字化归档，可关联流水（`transaction_id`）|
| `fx_rates` | `FxRate` | 每日中间价：标的、日期、价格（`rate_micro`），唯一约束 `(currency, date)`。**货币存汇率、证券存单价，同表同语义**（`1 单位 → 本位币`），见 `currencies` 行的 `kind` |
| `period_closings` | `PeriodClosing` | 已结账的会计期间（`period` = `YYYY-MM`，唯一）+ 备注。**这张表是唯一的封存真相**：写在里面就意味着该期间锁定 + 生成结转凭证；删掉即反结账（分录全量重建，结转凭证自然消失） |
| `recompute_checkpoints` | `RecomputeCheckpoint` | 增量重算的**边界快照**（可再生的派生缓存，不是第二真相源）：主键 `(user_id, ledger_id, period)` + `alg_version`（算法版本）/ `fingerprint`（口径指纹：基准币种 / 成本结转方法 / 科目集合 / 汇率数据）/ `watermark`（截至该期期末的已结账期间集合，JSON 数组）/ `payload`（累计状态 JSON：`lots` / `pendingPnl` / `balances`，金额一律最小单位整数）。删光它系统仍能用全量重算算出正确结果、只是慢；`ledger_id` 外键 `ondelete="CASCADE"`（删账本连带清快照）|
| `income_shares` | `IncomeShare` | 收入分摊计划（「一次性收款、按期摊销确认收入」，见 [收入分摊模块.md](../../../docs/模块/收入分摊模块.md)）。仓储 `IncomeShareRepository`、服务 `modules/income_share/services/`、路由 `routers/income_share.py`（4 路径 / 7 操作）、后台调度器 `modules/income_share/services/scheduler.py`。字段：三个科目各存一个 id（`account_id` 收款 / `liability_account_id` 合同负债 / `income_account_id` 收入，**都是用户既有账户，不另开科目**）、`periods`、`start_date`（**第 1 期**）、`received_at`（**收款日，与首期分摊日刻意分开**）、`receipt_tx_id`、`status`（active/done/terminated，**没有 paused**）。⚠️**不存「已执行期数」** |
| `todos` | `Todo` | 待办任务（**手动与规则派生同表**，`source` 区分 `manual` / `rule`）：`title`、`priority`（1 紧急 / 2 普通 / 3 低）、`note`、`due_date`（手动可设；派生任务里时间类有值、阈值与频次类为 NULL）、**`due_time`**（到期当天的时刻，`Time` 精确到分钟、可空 —— 不填按当天 09:00 兜底，**与 `due_date` 合起来才是到期判定的唯一依据**，口径在 `modules/todo/services/notify.py::effective_remind_at`；只填 `due_date` 不填 `due_time` 是常态，前端就是个纯日期控件）、**`reminded_at`**（已提醒时刻 = 到期通知的**幂等标记**，⚠️ 不靠「notifications 表里有没有同标题记录」判重 —— 改标题会重复提醒、同名任务会漏发）、`source_rule_id` + **`dedup_key`**（去重键，规则引擎每天扫一次，靠它挡住重复派生 —— 生效口径在 `TodoRepository.existing_dedup_keys(skip_predicate)`，`skip_predicate` 由 services 层从 `domain/task.py::should_skip_dedup` 传入）、`ref_type` + `ref_id`（**多态关联，跳转目标**，不建外键）、`status`（`open`/`done`/`cancelled`）+ `completed_at`。**无 `deleted_at`**（物理删除）。模块说明见 [待办提醒模块.md](../../../docs/模块/待办提醒模块.md) §3.1 |
| `todo_rules` | `TodoRule` | 待办派生规则：`name`、**`condition_type`**（`threshold` / `frequency` / `schedule` 三选一，判别符）、`params`（各类型专属参数 JSON，经 `schemas` 的三个 `*ParamsSchema` 校验后 snake_case 存库）、`template`（派生任务模板 JSON：`title` 占位符模板 + `priority`；⚠️ **模板文本在 `template` 列里，不是独立一列**）、`enabled`、`last_evaluated_at`（每次扫描后刷新） |
| `notifications` | `Notification` | 站内信：`todo_id`（外键 → `todos.id`，**`ondelete="CASCADE"`** —— 任务删了通知跟着走）、`title` / `body`、`is_read` + `read_at`。第一期只有站内信一种通道，**刻意不加 `channel` 列**；后置邮件 / Web Push 时再加 |
| `attachments` | `Attachment` | 附件**元数据**（16 列 —— 除主键与 `user_id` / `ledger_id` 两个边界字段、`created_at` / `updated_at` 时间戳外，业务列见下，🚨 **不存文件内容** —— 附件字节走存储引擎，本表只存元数据；上传经后端中转按 `storage.engine` 分派，见 `services/attachments.py`）：`file_key`（**后端生成** —— `StorageProvider.store()` 的返回值：`local` 是 `att_` 随机名、WebDAV 是相对路径）、`provider`（记录**这一条当初**用了哪个存储引擎 —— 与 `config.yaml` 的 `storage.engine`（决定**新上传**走哪个）可以不同，**这是切了存储商后老附件仍能打开的关键**）、`file_name` / `mime_type` / `size_bytes`（元数据三元组）、`ref_type` + `ref_id`（**多态关联**，不建外键，存在性校验由服务层按 `ref_type` 分派）、`deleted_at`（**软删除**；网盘物理文件的清理第一期不实现）、`tenant_id`（预留企业多租户，**第一期恒为 NULL 且不建外键** —— `tenant` 表还不存在，建了会让个人版 `create_all` 失败） |
| `wardrobe_types` | `WardrobeType` | **衣柜类型目录**（T恤 / 衬衫 / 运动鞋 / 项链…，**用户可自建**，与 `asset_categories` / `instrument_kinds` 同一个思路）：`name`、`slot`（`top` 上装 / `bottom` 下装 / `coat` 外套 / `shoes` 鞋子 / `accessory` 配饰 —— 同用户同槽位内重名 400）、`sort`。**硬删**（在用 ⇒ 400，不留悬空 `type_id`）。🚨 **与账本完全脱钩** —— 删账本也不删它 |
| `wardrobe_items` | `WardrobeItem` | 衣物（**相册卡片**：一张照片 = 一件衣物，2026-10-10 相册化重构）：`slot`（四槽位，**契约层 `Literal` 拒野值 ⇒ 422**；服装拆成上装 + 下装两个槽位）、`type_id`（**单值外键 → `wardrobe_types`**，可空 —— 允许先传照片后补类型）、`name`（可空）、`material`（材质）、`storage_location`（存储位置）、`status`（`in_use` 在穿 / `idle` 闲置 / `retired` 已淘汰）、`note`；`deleted_at`（**软删除**）。季节多选走 `wardrobe_item_seasons`。照片走 `attachments`（`ref_type='wardrobe'`）。🚨 **不是资产**：不参与余额 / 净资产 / 试算平衡（入手价字段已随重构移除） |
| `wardrobe_outfits` | `WardrobeOutfit` | **搭配**（上装 + 下装 + 鞋子 + 外套 固定四位置 + 可选配饰 0~N + 适用季节 0~N）：`name`、`top_item_id` / `bottom_item_id` / `shoes_item_id` / `coat_item_id`（各一个外键 → `wardrobe_items`，可空 —— 允许先建半套；槽位一致性由服务层校验，`coat_item_id` 随迁移 0016 加入）、配饰走 `wardrobe_outfit_accessories` 关联表（每件必须 slot=accessory）、季节走 `wardrobe_outfit_seasons` 关联表（2026-10-11 晚随迁移 0018 加入，固定四值枚举非外键）、`note`；`deleted_at`（**软删除**）。删衣物时服务层显式把四个位置置 NULL 并删掉配饰关联行（SQLite 默认不开外键级联，不可依赖） |
| `asset_categories` | `AssetCategory` | 资产分类（房产 / 汽车 / 数码…，**用户可自建**，故是真表而非枚举）：`name`（同用户下唯一，重名 400）、`icon`、`color`、`sort`。**与 `instrument_kinds` 同一个思路** —— 把「可增删的目录」从代码里的 `Literal` 挪进表里 |
| `asset_items` | `AssetItem` | 家当登记：`name`、**`category_id`（单值外键 → `asset_categories`，一件资产只属于一个分类）**、`status`（`in_use` 在用 / `idle` 闲置 / **`disposed` 已处置** —— 与衣柜的 `retired` 刻意不同：衣柜是「淘汰」，资产是「卖掉/报废」）、`acquired_at`、`price_minor`（**购入价，最小单位整数 —— 只记录，不生成任何流水**）、`location`、`identifier`、`note`；`deleted_at`（**软删除**）。🚨 **与账本完全脱钩、不是账务资产**：不参与余额 / 净资产 / 试算平衡。照片走 `attachments`（`ref_type='assets'`）|
| `asset_albums` | `AssetAlbum` | 资产下的**自定义附件类型**（合同 / 发票 / 保单…，每件资产各建一套，故同名只在**同一资产内**冲突）：`asset_id`、`name`、`icon`、`sort`。⚠️ `asset_id` **不建外键**（资产是软删的，建约束会在删资产时撞 FK） |
| `asset_tx_links` | `AssetTxLink` | 资产 ↔ 流水的**手动关联**：`asset_id` + `tx_id` + `note` + `excluded`，**只有两个 id，不存任何流水字段**（金额实时读，改流水关联不会过期）。🚨 这是模块**唯一**读 `transactions` 的地方（**只读**，从不写账本表）；`uq_asset_tx_links(user_id, asset_id, tx_id)` 保证不重复关联。`excluded=True` 是**墓碑行**（用户手动解除过），规则应用时见到它就跳过 —— 见 `asset_link_rules` |
| `asset_link_rules` | `AssetLinkRule` | **流水关联规则**：`asset_id` + `tag_ids`（JSON 数组，须**全部包含**）+ `category` + `keyword` + `enabled`。条件命中的流水会**自动关联**到这件资产。**只增不减**（靠 `asset_tx_links.excluded` 记住用户解除过哪些）；至少要有一个条件，否则会把全部流水关联进来（服务层 400） |
| `operation_logs` | `OperationLog` | **操作日志（审计）**：谁在什么时候动了哪一条数据。由 `services/audit.py::AuditMiddleware` 在每次**成功的写请求**之后自动落一条（读请求、4xx/5xx 不留痕 —— 回滚掉的请求记账等于**假证据**）。13 列：`user_id` / `ledger_id`（**都是软引用，刻意不建外键**）、`action`（12 种动作）、`target_type`（35 种资源）、`target_id`、`summary`（中文摘要）、`method` / `path` / `status`（原样记下 HTTP 三要素）、`ip`、`affected`、`created_at`。🚨 **两个「刻意不」**：① **不建外键** —— `routers/ledgers.py::_ledger_scoped_tables()` 从 `Base.metadata` 动态推「账本数据表」，挂 `ledgers` 外键会让**那条记录「账本被删」的日志随账本一起被级联删掉**；挂 `users` 外键同理会在删用户时抹掉审计痕迹。② **不吃 `TimestampMixin`** —— 日志行**不可变**，`updated_at` 在这里只会制造「这条日志被改过吗」的假问题。三条索引（`(ledger_id, created_at)` / `(user_id, created_at)` / `(target_type, target_id)`）分别服务「本账本按时间翻页（**日志页用的就是它**）」「跨账本按人查」「追一条记录的历史」。表结构见迁移 `0019_operation_logs`；设计与取舍见 [操作日志.md](../../../docs/核心/操作日志.md) |
| `transaction_tags` / `party_tags` / `installment_tags` / `recurring_tags` / `wardrobe_item_seasons` / `wardrobe_outfit_accessories` / `wardrobe_outfit_seasons` | `Table` | 多值关系关联表（**不使用 JSON 数组**）。`recurring_tags` 随定期交易模块一同落地，由 `RecurringPlanRepository`（继承 `TaggedRepository`）维护；`wardrobe_item_seasons` 是衣物 ↔ 季节（`spring` / `summer` / `autumn` / `winter`，**固定四值枚举非外键**，取代旧的 `wardrobe_item_tags` + `wardrobe_tags` 两张表 —— 2026-10-10 相册化重构，旧表已随迁移 0014 删除）；`wardrobe_outfit_accessories` 是搭配 ↔ 配饰（0~N，`sort` 记挂入顺序，迁移 0015）。⚠️ **资产管理不走关联表** —— `asset_items.category_id` 是单值外键（一件资产只属于一个分类） |

---

## 方言层：差异只有两类

新增一款数据库（如 MySQL）只需继承 `DatabaseBackend` 实现抽象方法，再在 `build_backend()`
里加一个分支、把新类登记进 `resolve_backend()` 的探测元组，
**业务层代码一行都不用改**（没有单独的注册表，这两个函数就是注册点）。

| # | 差异点 | 抽象方法 / 属性 |
| --- | --- | --- |
| 1 | 引擎参数（连接池、线程检查） | `create_engine()` |
| 2 | 连接期设置（PRAGMA / search_path） | `on_connect()` |

> 差异点 3 / 4 曾登记为「Upsert 语句构造」与「批量写入分片」，但仓储层**没有批量写入
> 调用点**（基类的两个批量写入方法已随死代码清理移除），
> 语句构造与分片逻辑也就一起删了。`DialectCapabilities` 里的 `supports_upsert` /
> `max_bind_params` 作为**预留能力位**保留 —— 将来要加批量写入，从这里重新开始。

`DialectCapabilities` 描述当前库的能力，供上层做降级决策（能力位**共 6 个字段**，与 `dialects.py` 一一对应）：

| 字段 | SQLite | PostgreSQL | 用途 |
| --- | --- | --- | --- |
| `supports_json` | ✅ | ✅ | JSON 列读写（两边都给 `True`） |
| `supports_returning` | ✅（≥3.35） | ✅ | `INSERT … RETURNING` |
| `supports_upsert` | ✅ | ✅ | **预留能力位**：`ON CONFLICT` 语句构造 |
| `supports_schema` | ❌ | ✅ | 是否支持 `search_path` / 多 schema |
| `supports_alter_column_type` | ❌ | ✅ | 就地 `ALTER COLUMN … TYPE …`（放宽列宽的唯一通道，见下表第 3 行） |
| `max_bind_params` | 999（保守取值） | 32000 | **预留能力位**：单条 INSERT 的绑定参数上限，批量写入分片用 |

SQLite 连接期设置：`PRAGMA foreign_keys=ON`、`PRAGMA busy_timeout=30000`、WAL。

---

## 对外接口

```python
from app.db.engine import db

db.engine            # 原生 Engine
db.session()         # 新建会话（调用方负责关闭）
db.transaction()     # with 上下文：正常提交 / 异常回滚
db.health()          # 连通性 + 表清单
db.describe()        # 连接串（已脱敏）+ 方言能力
```

> 建表 / 升级结构**不在这个门面里** —— 由 `migrations.upgrade_to_head(db)`
> 负责（`main.py` 的 lifespan 在启动时调用）。用 Alembic 的理由、以及
> 「老库没有 `alembic_version` 时会自动 stamp 基线版本」的行为，
> 见 `app/db/migrations.py` 的模块文档。

> ⚠️ **请求级会话的提交时机不在 `dependency()` 里**：FastAPI 的 yield 依赖在响应
> 发出之后才收尾，`dependency()` 里的 `commit()` 因此晚了一步。真正的提交由
> `core/session_commit.SessionCommitMiddleware` 在响应体发出之前完成（详见
> `core/README.md`）。改这里时别把两处提交逻辑拆开。

### 试连「另一个」库：`probe_target()`

设置页要能在**不切换**的前提下回答「切过去到底连不连得上」。这件事不能复用 `db` 现成的引擎 ——
它连的是当前库，而这里要连的是另一个库。所以 `probe_target(url, driver=..., db_config=...)`
自己短命地起一个引擎：

| 约束 | 做法 | 为什么 |
| --- | --- | --- |
| 不能卡住请求 | `connect_args={"connect_timeout": 5}` | 一个连不上的 PG 会拖到 OS 默认超时（几十秒），页面一直转圈 |
| 不能留连接 | `poolclass=NullPool` + `engine.dispose()` | 一次探测在池里留一条到别的库的长连接，既浪费又会掩盖「目标库后来挂了」 |
| 不能改数据 | 只 `SELECT 1` + `SHOW server_version` | 探测不该建表、不该灌种子 |
| 不能抛异常 | 失败也返回 `{ok: False, error: ...}` | 抛出去就变成 500，前端只剩「加载失败」，用户看不到「其实是 PG 连不上」 |

SQLite 单独处理：它没有「连不上」这一说（路径不存在时首次启动会自动新建并灌示例数据），
所以只检查**父目录是否存在 / 可写**并回带 `exists` / `sizeBytes` ——
探测阶段**不允许**顺手 `touch` 出一个空库文件。

配套的 `sqlite_file_of(url)` 从连接串里取库文件路径，`safe_url`（`_safe_url` 的公开别名）
负责脱敏：设置页要展示目标连接串，必须隐掉密码。

---

## 依赖关系

- **依赖**：`core`（取配置）
- **被依赖**：`repositories`、`main.py`、少数路由（`meta` 直接读 `db` 做健康检查）
- **不要**：`domain` / `schemas` / `services` 都不应直接 import `db` 的模型去写业务逻辑，
  取数一律走仓储层

---

## 硬约束（改模型前必读）

1. **主键一律字符串**：需要生成 ID 的表用 `StrId(prefix)`（内部调 `new_id()`），
   不依赖自增序列。这样 SQLite / PostgreSQL 行为完全一致，导入导出也能保留原始 ID。
   `Currency.code`、`InstrumentKind.code`、`PeriodClosing.period`
   是**业务主键**，本身就有自然含义，不走 `StrId`（`Setting.id` 曾如此，多用户化后改为自增、改按 `user_id` 定位）。

2. **金额一律整数最小单位**：字段名以 `_minor` 结尾，值 = 元 × 100。
   汇率以 `_micro` 结尾，值 = 汇率 × 1e6。
   原因：**SQLite 没有原生 DECIMAL**，用浮点会引入误差；整数在两种库上都精确。

3. **多值关系用关联表**，不存 JSON 数组，保证两种库下都能高效筛选。

4. **主键无特殊需求时用 `String(32)`**，与 `new_id()` 生成的 ID 长度匹配。

5. **模型命名约定统一**（`NAMING_CONVENTION`），保证跨库生成的约束名一致 —— 这是 Alembic  autogenerate 能稳定比对的前提。

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 加一张表 | `models.py` 定义模型 → 仓储层加 Repository → **写 Alembic 迁移**（`alembic revision --autogenerate`）。**新表不用删库**：启动时 `upgrade_to_head()` 会建缺失的表。新表还需要在 `models.py` 的 `Base.metadata` 上确认它进了 37 张表清单（`check_doc_counts.py` 会核）。先例：`instrument_kinds`（标的类型目录）；它配套的 `currencies.kind` / `transactions.kind` 是两个**列**，走「给已有表加字段」那条 |
| 给已有表加字段 | `models.py` 加列 → **写 Alembic 迁移**。`ADD COLUMN` 不带默认值 ⇒ 老库补出来是 `NULL`，**有语义默认值的新列必须在迁移里配回填**（先例：`instrument_kinds.unit`，由 `seed.seed_instrument_kinds` 只认 `NULL` 回填 —— 认空串会把用户手动清掉的单位又塞回去）。删列 / 改列名同样交给 Alembic（`op.drop_column` / `op.alter_column`），别再手工重建库 |
| **放宽已有列的宽度** | `models.py` 改列宽 → 写迁移 `op.alter_column(..., type_=...)`。⚠️ **只有 PostgreSQL 会真的执行**（SQLite 不支持 `ALTER COLUMN TYPE`，它也不强制 VARCHAR 长度，所以无需迁移）—— 能力位是 `DialectCapabilities.supports_alter_column_type`，迁移脚本里按它分支。不改的话，老 SQLite 库「看起来没事」，一迁到 PostgreSQL 就 `value too long for type character varying(8)` |
| 支持新数据库 | `dialects.py` 新增 Backend 子类 + `build_backend()` 加分支 + 登记进 `resolve_backend()` 的探测元组（完整四处联动见 `docs/架构/后端架构.md` 场景 E） |
| 打开 SQL 日志 | `config.yaml` 里 `database.echo: true`，或 `LEDGER_DB_ECHO=1` |
