# 服务层 · services

> **业务编排层**：把「仓储（取数/落库）」「领域（算）」和「序列化（出参）」串成一次完整用例。
> 路由层只负责收参数、调这里、包响应——所有业务规则都在这一层或更下层。

---

## 职责边界

**做**
- 校验业务规则（金额为正、转账两账户不能相同、换汇必须跨币种、基准币种不可删、重复标签被拒……）
- 把十进制金额/汇率转成整数最小单位后落库
- 解析结算汇率（显式传入 > 中间价 > `currencies.rate_micro` 建档价）并计算本位币金额
- 处理跨资源副作用（删账户时解除流水关联、删分组时清空组内账户……）
- **任何会改动某一天账务的写操作，先过 `closing.assert_period_open()`** 拒绝已结账期间
- 删除一律是**软删除**：置 `deleted_at` 进回收站（`delete_transaction` 单笔与
  `batch_delete_transactions` 批量**同口径**）；批量按 `ids` 或 `filter` 二选一
  （`filter` 优先），单次上限 `MAX_BATCH = 5000`
- 任何写操作后全量重建会计分录（`_rebuild_journal`）
- **卖出前校验持仓充足**：`ledger._assert_position_enough()` 取交易法余额（排除正在编辑的那笔），
  数量不够直接 400。缺了它就能超卖，持仓科目余额变成负数，后续成本结转全跟着错
- **买卖的「另一条腿」由标的代码解析**：`ledger._resolve_instrument_account()` 按标的取 / 建
  那个**持仓科目**（`meta_data.holding`）。用户侧只选「资金账户 + 标的类型 + 标的」，
  没有「证券账户」这个概念；手工建出来的同币种老账户会被它**认领并补标记**
- **「名称跟随标的」有两个触发点，缺一不可**：交易时由 `_resolve_instrument_account`
  顺手对齐；**改名时**由 `ledger._sync_holding_name()`（挂在 `update_currency` 上）主动推。
  凭证摘要是「买入 1000 股 贵州茅台」这种把名称嵌进字符串的文本，少了改名那个触发点，
  「只改名、不再交易」的标的历史凭证会一直挂着旧名
- 组织读接口的聚合结果（快照 / 总览 / 统计）
- 把 ORM 对象交给 `serializers` 转成前端既有结构

**不做**
- 定义 HTTP 路由与状态码（→ `routers`）
- 直接写 SQL（→ `repositories`）
- 纯算法（→ `domain`）

---

## 文件清单

| 文件 | 分工 | 关键符号 |
| --- | --- | --- |
| `architecture_docs.py` | **「系统架构」文档源（新，155 行）** | 不可变 `ARCHITECTURE_DOCUMENTS`（固定 5 项 / 顺序固定）、`get_spec` / `list_documents` / `read_document`；路径收敛、符号链接与非普通文件拒绝、单文件 2 MiB 上限、UTF-8 校验、逐份 `available / missing / unavailable / too_large`。**每次请求现读**，不缓存正文 |
| `architecture_render.py` | **「系统架构」渲染注册表（新，268 行）** | `DocumentRenderer` 协议 + `MarkdownRenderer` / `HtmlDiagramRenderer`；`markdown-it-py` 解析、`nh3` 白名单消毒、标题锚点与 outline、链接分类改写（页内 / 外链 / 仓库相对路径降级）、架构图 CSP meta 注入与 CSS 外部资源清理 |
| `ledger.py` | **写**：账户 / 钱包 / 设置（2026-10-27 瘦身：目录与流水两族拆出后 962 行） | **`create_wallet`**（一个真实世界账户 = 母账户 + 每个币种一个叶子）、**`wallet_out`**、**`sync_wallet_currencies`**、**`delete_wallet`**、`create/update/delete_account`、`toggle_account_archive`、**`update_settings`**（模块键按归属分流到账本级）；**兼容 re-export**：taxonomy / transactions 拆出后的公共名从这里照样可 import（与 ledger_maintenance 拆分同一模式，新代码请直接 import 对应模块）。纯校验助手 `_require` / `_to_date` / `_clamp` / `_symbol` / `_balance_of` / `_rebuild_journal` 仍住这里 |
| **`taxonomy.py`** | **目录类 CRUD（2026-10-27 自 ledger.py 拆出，282 行）** | 五族目录写操作：`*_group`（分组）、`*_tag`（标签）、`*_party`（交易对象）、`*_currency`（币种与标的；改汇率重建分录）、**`*_instrument_kind`**（标的类型目录 CRUD；有标的在用则拒绝删；改 `unit` 会重建分录）；私有校验 **`_assert_known_kind`**（类型必须落在 `instrument_kinds` 目录里，否则 400）、**`_security_kinds`**（balances.security_kinds 的延迟转发）、**`_sync_holding_name`**（改标的名称推给持仓科目） |
| **`transactions.py`** | **交易流水写入口（2026-10-27 自 ledger.py 拆出，648 行）** | `create/update/delete_transaction`（含 `exchange` 换汇 / `buy` / `sell`；买卖只收「资金账户 + `instrument`」）、`batch_delete_transactions` / `restore_transactions` / `purge_transactions`（回收站）、**`_prepare_transaction`**（200 行换算内核：金额 / 汇率 / 数量转最小单位 + 类型校验）、**`register_instrument`**（手输的标的首建即建档，与流水同一事务）、**`resolve_instrument`** / **`_resolve_instrument_account`**（按标的取 / 建持仓科目）、**`_assert_position_enough`**（防超卖）、`default_category`（收支分类兜底） |
| **`ledger_maintenance.py`** | **账本级维护（整本账，不是一笔账）** | **`reset_to_demo`**（重置为示例账本）、**`clear_all`**（清空全部数据，保留参考数据）、**`purge_ledger`**（清除账本数据）、**`_wipe_ledger`**（清空动作的唯一底层实现，`keep_reference` 区分「留参考数据」与「全清」）、**`export_state`**（`with_holdings=True`，与 `backup.py` 的 zip 导出是两条路径）、**`import_state`**（旧版单 JSON 导入）。⚠️ **方向单向**：本模块 → `ledger.py`（取 `_require` / `_to_date` / `_clamp` / `_resolve_instrument_account` / `default_category` / `update_settings` 等底层件），`ledger.py` **不**反向依赖它 —— 所以调用方（`routers/state.py` / `routers/database.py` / `backup.py`）要**直接 import 本模块**，别指望 `services.ledger` 转出这几个名字。2026-10-20 从 `ledger.py` 拆出（当时它 2144 行、混装 8 类职责）。🚨 它与 `backup.py` 的载荷缺口是**一对**，见下一段 |
| **`module_settings.py`** | **模块设置的唯一入口**（账本级，2026-10-21 起） | **`MODULE_SETTINGS_OWNERS`**（模块 → 它占的键：investment 3 / wardrobe 3 / reports 2 / todo 12 / nav 3 / appearance 8 / ai_assistant 17，共 48）、**`CORE_SETTINGS_COLUMNS`**（仍住用户级 `settings` 的 **8** 列 —— 0032 清掉 `accounting_standard` 镜像与 `ledger_id` 残留、0034 把 nav 3 键搬去账本级、0038 再把外观 8 键搬去账本级（用户需求「外观只作用于当前账本」））、`owner_of(key)`、`columns_of(module)`、**`view(repos)`**（读取用的**只读外观**：模块键取本账的 `ledger_settings.module_settings`、其余透明转给用户级 settings 行 —— 所以读取点只把 `get_singleton()` 换成 `view(repos)`，**属性名一字不改**）、**`patch(repos, values)`**（写入：合并进**当前账本**那一行）、`read` / `read_key` / `blob` / `snapshot`。🚨 **20 个模块键 + 外观 8 键已搬离用户级 `settings`**（0031 / 0038 迁移），因为一个用户的多本账共享同一份必然串台（在 A 账本设的投资范围 / 深色主题跑到 B 账本去，且**不报错**）。护栏 `backend/tests/module_settings_test.py`（**14 项**）钉住：settings 上**不许**再出现任何模块键、`settings` 的列**恰好等于**核心 8 列、登记表与 0031 迁移的 `MOVED_COLUMNS` 逐字一致、键数逐模块冻结（加键必须显式登记） |
| `state.py` | **读**：状态快照与聚合 | `build_state(repos, *, with_holdings=False)`（下发 `rates` 权威汇率表；`accounts` 键默认**排除持仓科目**，其余键一律按全量账户算；另下发 **`members`** 本账本成员名单 —— 给前端翻译流水上的 `userId`（记账人）用，但它**只是兜底**：姓名的权威来源是流水出参里**逐行下发的 `actor`**（见 `serializers.py::user_labels`），成员一被移出账本这张表就翻不出来了）、**`members_of(repos)`**（成员名单的唯一出口：owner **一定在内** —— `routers/ledgers.py::_resolve_role` 对 owner 是短路判定，不能假设 `ledger_members` 那一行存在，否则「账本创建者」会在名单里凭空消失；`ledger_id` 为空时回退「只有我自己」；查不到 `users` 行的成员**过滤掉**，交给前端降级显示原始 id）、`build_trash_page`（唯一允许读已删除流水的路径）、`rate_map`（优先中间价）、`_balances`、`_is_funding`、`_is_category`、**`_attach_fx`**（流水出参的**统一漏斗**：挂 `fxAmount` + 逐行挂 `actor`；**传了 `repos` 才查姓名**，且**按批查一次**而不是逐行查 —— 同一批流水的记账人通常只有一两个人）、`json_safe`、`STATE_VERSION` |
| `serializers.py` | 出参整形 | `account_out`（含 `nature`/`isSystem`/`parentId`/`depth`/`hasChildren`/`metaData`）、`transaction_out`（含 `toAmount`/`rate`/`baseAmount`/**`fundAccountId`**/**`instrument`**/**`kind`**（标的类型冗余快照，徽标用）/`reconciledAt`/**`recurringId`**（定期计划的归属，与 `installmentId` / `incomeShareId` 三条并列 —— 少了它，想回答「这笔是不是定期生成的」只能靠金额和备注猜）/**`userId`** + **`actor`**（**记账人**：`userId` 是 id、`actor` 是**姓名**（`{username, displayName}`）。`transactions.user_id` 一直有值（`before_create` 从令牌填），但此前**只有一个 id 出口** —— 而 id 要靠**当前账本成员表**翻译，成员却是**会被移出账本**的（成员关系比流水短命）⇒ 被移除的人只剩裸 id `u_xxx`（实测复现过）。所以**读接口**（列表 / 详情 / 回收站 / `/api/state` / JSON 导出）逐行下发 `actor`，**写接口不查名字、恒为 `None`**（写的人就是请求者，成员表里翻得到）；前端 `ui/tx-common.js::txActorName` 是**姓名优先、成员表兜底**。`/api/transactions` 与 `/api/state` 都走这个序列化器，所以列表页与详情页看到的是同一个人）、**`user_labels(session, ids)`**（**「用户名 id → 姓名」的唯一出口** —— 原先 `audit.py` 藏着一份私有的同名实现、`state.py::members_of` 另有一处直接 select `User`，各写一份的结果就是「日志里叫得出名字、流水里只剩裸 id」；`audit.py` 现只保留 `_user_labels` 别名，调用点一处没改）、**`actor_of(labels, user_id)`**（从上面那张表里取一行的唯一出口：`user_id` 为空 ⇒ `None`（**不是空字典**），这个「空记账人」判据只写这一处）、**`actor_label(actor, user_id)`**（记账人的**一行文本**（CSV 的 `actorName` 列）：姓名 → 原始 id（**已被删号**的人）→「系统」；**降级而不是留空** —— CSV 里空单元格分不清「没有记账人」与「这一列没导出来」）、**`actor_options(session, counts)`**（**「记账人」下拉取值域的唯一出口**：把 `actor_counts()` 的 `[(user_id\|None, 条数)]` 翻成 `[{userId, username, displayName, count}]`，其中 `None` 那一组翻成 `SYSTEM_ACTOR_ID` + 「系统」；前端把 `userId` **原样回传**，所以它不需要知道哨兵长什么样）、**`fund_account_id`**（买卖流水的资金腿 —— 渲染层不该去猜数量腿在 src 还是 dst）、`trash_transaction_out`、`installment_out`、`reconciliation_out`、`period_closing_out`、`group_out`、`tag_out`、`party_out`、`currency_out`（含 `kind`）、**`instrument_kind_out`**（标的类型目录项，含 `usageCount`）、**`tree_of`**（一次性算出全表 `{id: (depth, hasChildren)}`，供前端渲染科目树 / 缩进下拉）、`settings_out`（含 `settlementRateSource`）、`recurring_out`（定期计划的出参）、**`todo_out` / `todo_rule_out` / `notification_out`**（待办提醒三件，字段与 `db.models.Todo` / `TodoRule` / `Notification` 一一对应）、`attachment_out`（附件元数据，含 `provider` —— 前端靠它回溯当初的存储商）、`decimal_payload`、**`wardrobe_type_out` / `wardrobe_item_out`**（电子衣柜两件：`usage` 非空时附 `usageCount`；⚠️ **照片不进这个结构** —— 图片走附件接口按 `refType=wardrobe` 单独取，这样一件衣物可挂多张图，列表接口也不必为每件衣物再查一次附件表）、**`asset_category_out` / `asset_item_out`**（资产管理两件，与衣柜**同构**；⚠️ `priceMinor` 只是「当初花了多少钱」这个**资产属性**，不进任何账务口径 —— 不是科目余额、不参与净资产、不出现在任何报表里；附件同样走 `refType=asset` 单独取；`asset_album_out` / `asset_link_rule_out`（资产相册与关联规则的出参整形，与衣柜同构）；`asset_deleted_at`（回收站列表用的删除时间，**由 `modules/assets/services/items.py` 调**填进 `deletedAt`，不与 `asset_item_out` 合体——回收站是另一种视角）、**`wardrobe_outfit_out`**（搭配的出参整形，四个位置与配饰位解析成衣物卡片摘要；由 `modules/wardrobe/services/outfits.py` 调）、**`income_share_out`**（分摊计划的出参；**跨模块调用**：`services/backup.py` 备份时要用，`modules/income_share` 的服务层也调）、**`operation_log_out`**（操作日志一行的出参：`actionLabel` / `targetLabel` **两个中文名由后端给** —— 词表是 `domain/audit.py` 的，抄到前端就是第二份，迟早出现「后端新加了一种动作、界面上显示成裸英文」；前端照 `actionLabel` 渲染、拿原值 `action` 去筛选）|
| `seed.py` | 首次启动引导 + **幂等修补** | `seed_reference_data`（**核心层播种总入口**）、**`seed_user_data(session, user_id)`**（**per-user 播种总入口**：注册新用户时由 `auth.register` 调，建齐该用户的设置 / 币种 / 科目 / 示例账本；放这里而非 `main.py` 是为避免 `routers.auth → main` 循环导入）、**`seed_root_accounts`**（补齐 5 个根科目（`ROOT_ACCOUNTS`），并回填老库缺失的 `meta_data.root` 标记）、`_ensure_system_accounts`（补齐 `SYSTEM_ACCOUNTS` 里的 **3 个系统科目** —— 汇兑损益 `gl_fx` / 期初权益 `gl_equity` / 结转损益 `gl_closing`；一律带 `is_system=True`、币种取设置里的基准币，**余额只由分录产生**，用户不能直接写）、**`seed_instrument_kinds`**（播种标的类型目录 + **认领**老库里 `wealth` 这类历史遗留类型代码，只补目录、不删数据）、`retire_legacy_accounts`、**`adopt_holding_accounts`**（把老库 / 导入里手工建的证券账户认领成持仓科目：补 `meta_data.holding` + 挂到 `ROOT_ASSET`）、**`adopt_orphan_accounts`**（把游离根收编回所属树 —— 老版「新增账户」不上报 `parent_id`，每个资金账户都成了与 `root_asset` 平级的新根）、**`backfill_trade_instruments`**（老买卖流水补 `instrument`，从持仓腿账户的币种反推）、**`retire_orphan_holdings`**（回收没有流水支撑的持仓科目 —— 改了流水的标的代码之后，旧代码的科目会变成删不掉标的的空壳；详见下文「幂等修补」）、**`upgrade_accounts_to_wallets`**（老账户升层成「母账户 + 币种」两层，不动一行流水）、**`migrate_to_ledgers`**（**多账本迁移，幂等**，`main.py` 启动时调一次：给每个 `default_ledger_id IS NULL` 的用户建一个 `personal` 账本 + 写 `owner` 成员行 + 回填 **28 张** per-user 数据表的 `ledger_id`（只写 `IS NULL` 的行）+ 设 `user.default_ledger_id`；表清单由 `_ledger_backfill_tables()` **从 `Base.metadata` 现推**（有 `user_id` + `ledger_id` 两列、且 `user_id` 真指向 `users` 的表，排除 `ledger_members` 自身），加新表不必回来补一行；跑第二遍什么都不做） |
| `fx.py` | 汇率中间价、结算汇率解析、兑币折算预览 | `mid_rate_micro`、`base_rate_micro`、`resolve_settlement_rate`、**`mid_rate_map`（⚠️ 已降级为 `balances.valuation_price_map` 的内部实现 —— 它不认识「证券没有行情」，直接拿它估值会让证券掉到 1:1 兜底，别绕过唯一出口）**、`rate_for`（回调工厂，供 `double_entry` 注入）、`cross_rate_micro`、`preview_exchange`（返回 `toBaseAmount`/`fxGain`）、`MID_SOURCE` |
| `journaling.py` | 会计分录重建编排 | `rebuild_journal`（清空重建**全部**凭证：逐笔交易 + 期初建账；向 `build_journal` 注入 `rate_for`、**`sell_costs`**（按 `settings.cost_method` 现算）与 **`kind_units`**（标的类型目录的 `unit`，只给自动摘要用），向 `closing_entries` 注入同一份成本映射 —— 两边必须同源，否则试算平衡与结账单对不上；**末尾顺带跑 `seed.retire_orphan_holdings`**：此刻「哪只标的还有仓位」是最新事实，正好回收孤儿持仓科目） |
| `recompute.py` | **增量重算编排**（写操作改动账务后计算派生结果的重建范围） | `rebuild_journal` 的统一调用口：判定 `RecomputeScope`（局部 / 全账 + 原因码）→ 取边界快照 → **只删受影响区间**的派生行 → 逐期前推 → 四条缝不变量校验 → 生成 `RecomputeReport` 信封；失败时把 `failedAt`（期间 + 原因码 + 缝号）挂进出参。范围判定真身是纯函数 `domain/recompute.py::resolve_scope`，快照推进是 `domain/checkpoint.py`，仓储是 `repositories.recompute`。🚨 **全仓唯一的「清空 + 重建」入口**（`recompute_guard_test.py` 钉住），各写路径只负责把范围喂进来，不得各自再写一份 |
| `fx_pnl.py` | **已实现汇兑损益的唯一读取方**（`journal_lines` 里 `gl_fx` 分录的聚合） | `totals`（区间收益/损失）、`by_source`（`{交易id: 损益}`，正=收益）、`for_transactions`、`detail`（逐笔明细，含 `fxAmount`）。三处判据**统一为只取 `exchange` 来源**的交易 —— 否则 `totals` 会把买卖差额也算进来，而 `detail` 只列兑币，两边对不上 |
| `balances.py` | **算余额与估值的唯一出口**（收口了曾散在 4 个模块 8 处的重复实现） | `account_balances`（真实账户交易法 + 系统科目分录法，支持 `up_to`）、`balance_of`（单账户）、**`net_worth_series(repos, *, months=6, ref_date=None)`**（**逐月净资产时序**（存量，本位币），`net_worth` 的时间序列版本；每个月按 `up_to=月末` 重算一次，账户/流水/取价只读一次 —— 供报表中心的 `net_worth_trend` data_source 调，**别自己按月重算 `net_worth`**），`net_worth` / `net_worth_detail`（净资产，跳过系统科目）、**`security_kinds`**（「哪些类型算可交易标的」= `instrument_kinds` 表里的全部代码 —— 取代了写死的 frozenset）、**`security_codes`**（哪些标的是证券 —— 判定「余额是数量还是金额」的唯一判据，由 `security_kinds` 推出，收口了曾散在 7 处的同一判断）、**`account_value` / `account_values`**（账户展示口径：证券按「数量 × 单价」折算成金额、货币保持原币）、**`exclude_holdings`**（把持仓科目从「账户」口径里摘掉 —— 账户列表 / 账户下拉 / 侧栏计数都读它）、**`unpriced_security_codes`**（没手工配过价的证券标的，供前端提示）、**`valuation_price_map`**（**估值单价的唯一出口**：`fx_rates` 日价 → `currencies.rate_micro` 建档价 → **证券的持仓成本均价** → 1:1 兜底；「账户页 / 净资产 / 持仓页」三处口径都读它）、**`cost_price_map`**（标的代码 → 持仓成本均价，走 `domain.cost_basis`，与持仓页「持仓均价」同源）、**`cost_method`**（读 `settings.cost_method` 并归一化 —— 此前只定义在 `positions.py`，估值也要用，故上移到这里，`positions.cost_method` 保留为转发别名） |
| **`positions.py`** | **持仓读模型 —— 持仓科目唯一的展示出口**（`/api/positions` 与统计聚合里投资损益的数据源） | `positions`（按标的聚合：数量 / 累计成本 / 现价 / 市值 / 未实现与已实现损益 / 超卖 / `priced`（该标的是否手工配过价 —— 否 = 市值按**成本价**兜底，界面提示「按成本价估算」））、`cost_method`（转发 `balances.cost_method`）、`sell_costs`（喂给 `double_entry` 与 `closing`）、`realized_pnl`（区间已实现损益，返回 `(gain, loss)` 两个正数）。**市价一列走 `balances.valuation_price_map`**，不自己取价。**「孤儿过滤」也在这里**：`positions()` 只保留**名下有流水**的持仓科目 —— 把某笔买入的 `instrument` 改成另一个代码后，原标的会整行消失（不留 `qty=0` 的「已清仓」幽灵），而真·清仓（`qty=0` 但有已实现损益）因为仍有买卖流水所以保留。**判据是「有没有流水」，不是「数量是不是 0」** |
| `journal.py` | **分录的读取口径**（全账：科目余额、试算平衡、凭证明细） | `account_balances_minor`（由分录反推、已按余额方向摆正）、`nontransaction_balances_minor`（只要**不参与交易法**的科目：`is_system`，或 `nature ∈ JOURNAL_ONLY_NATURES` 的收入 / 支出 / 权益 / 汇兑科目）、`trial_balance`、`entries`、**`voucher_numbers`**（凭证号：按会计期间分组、期内「日期 → **单据创建时间** → 单据 id」升序编号，形如 `记-202608-0001`；前缀按来源分「字」，期初建账不带期间段。**派生不落库** —— 分录全量重建，而排序键取自**单据**（不是每次重建都换的凭证 id）所以是确定的）、**`_trade_leg_labels`**（买卖凭证两条腿的科目名：「资金账户·腿类型」，如 `现金钱包·股票` / `现金钱包·现金`；判据是「这张凭证里有没有持仓科目」，不是交易类型） |
| `closing.py` | **月末结账**：结账计划读出口、结账 / 反结账、期间锁定守卫、账本级整本覆盖守卫 | `closed_periods`、**`assert_period_open`**（期间封存的唯一入口）、**`assert_ledger_open`**（整本账导入 / 重置 / 清空前拒绝已结账账本）、`list_closings`、`preview`、`close`、`reopen`、`_snapshot`（整形成结账单）。结账 / 反结账在账本锁内完成角色与双向顺序判定，并用 `previewToken` 拒绝陈旧确认；金额只走 `_schedule` / `_snapshot`，反结账通过 `scope_from_periods` 重算 |
| `database.py` | **数据库设定**（设置页「系统设置」标签）：读总览、切驱动、试连目标库 |
| `system_update.py` | **系统更新的编排**（设置页「系统信息」卡片的检测 / 安装 / 回滚） | `check_status()`（开发模式短路不查 GitHub；托管模式查最新 Release + 本地无旧版本时补网络回滚目标）、`install(confirm, username)`（确认 → 备份数据库 → 下载/校验/解压/切指针 → 排重启）、`rollback(confirm, version, username)`（本地优先、缺失则网络）、`_backup_database()`。**机制在 `core/selfupdate*.py`，本模块只编排**（校验与判断不写进 router，见 coding-standards §1.1） | `snapshot`（`running`/`configured`/`restartRequired`/`envLock`/`options[]`）、`switch_driver`、`probe`、`DRIVERS`、`_fresh`（每次调用重读配置文件，不缓存）、`_module_available`（psycopg 是否装了）。⚠️ **切驱动需重启** |
| `modules.py` | **模块管理**（设置页「模块管理」标签）：模块开关读 / 写 + 通知运行期即时生效 | `snapshot(settings, runtime)` → `{configPath, configWritable, envLockHint, count, enabledCount, modules[]}`，每张卡片 `{id, label, summary, entry, impact, running, configured, pending, envLock(Locked), locked, lockHint}`（`pending` = 运行期与配置文件不一致）、`set_enabled(settings, runtime, name, enabled)`（**先 `core.config.write_module` 落盘、后 `runtime.set_enabled` 生效**，顺序反了会出现「重启后自己回来了」；已达成目标态则 `changed:false` 不写盘）、`META_BY_ID`、`_fresh`（每次重读配置文件，读坏退回内存快照）、`_resolve`（未知模块 400）。⚠️ 与 `database.py` 相反：**本进程立刻生效、不必重启**（执行者是 `core/modules_runtime.py`） |
| **`asset_mix.py`** | **资产构成的共享判定**（个人模块与投资模块共用一份） | `asset_type_of(row, kind_label)`（一行资产属于哪一类 —— **现金优先于一切**：货币就是「价格为 1 的标的」；「基准币」是折本位时的角色，不是资产类型，所以本位币那行仍归「现金」）、`build_asset_groups(...)`（明细行按资产类型归组 + 小计与占比）。**为什么在核心层**：投资模块不允许 import `modules/personal`（两个功能模块互不依赖，见 `setup.cfg`），留在 personal 里等于逼投资模块抄一份，**抄完两边必然分叉** —— 症状是「账户详情说股票占 60%、投资分析说 55%，两边都不报错」。`modules/personal/services/state.py` 保留**同名转发**，调用点一处没改 |
| `plans.py` | **按期间循环记账的服务层内核**（分期 / 折旧共用） | `kind_of`（返回计划种类 `payment` / `depreciation`，老库默认 `payment`）、`due_soon`（临期 / 逾期提醒项；**折旧计划不进待办** —— 它没有到期 / 逾期概念）、**计划 CRUD 与整形**：`prepare_plan`（按 `kind` 分派两种校验）/ `create_installment` / `update_installment` / `delete_installment`、**定期计划同构的一族**（与上面分期那套**刻意对称**，加一种计划时照着补齐）：`prepare_recurring_plan`（定期版的 `prepare_plan`）/ `create_recurring` / `update_recurring` / `delete_recurring` / `recurring_with_summary` / `build_recurring_detail` / `recurring_detail_out`、`recurring_schedule(plan, max_preview=12)`（**预览未来若干期的执行日期**；`periods=0` 的无限期计划只给前 `max_preview` 期，避免无限循环）、`installment_with_summary` / `build_installment_detail` / `installment_detail_out`、`system_tag_ids`（**系统标签加域的唯一出口** —— 裸 `t_inst` 在多用户库里恒查不到）、`require_plan_kind`（**计划种类守卫的唯一出口**：两侧专属写操作都调它，断言「这份计划的 `kind` 与当前接口匹配」——两边各写一遍就会分叉，实测折旧侧有、分期侧漏）、`rebuild_journal` / `symbol_of`（给模块层用的公开转发，转发而非第二份实现）。**为什么在核心层**：① `due_soon` 是 personal 的待办要调；② 计划 CRUD 是 `modules/installment` 与 `modules/depreciation` **共用**，而对搬必有一家要 import 另一家 ⇒ `modules-no-cross` 当场红（见 `setup.cfg`）；`plan_rows`（列表页读模型，行内带 `kind_of` 分派后的展示字段）、`sync_paid_periods`（记一期 / 删一期后按流水回写 `paid_periods`）、`period_observations`（计划校准用：按流水统计每期实付） |
| **`backup.py`** | **备份与恢复（zip 压缩包格式）** | `export_state_zip` / `import_state_zip`（**整份账本的导出 / 导入入口**，`routers/state.py` 的 `/api/state/export` 与 `/api/state/import` 都调它）、`BACKUP_FORMAT`（`ledger-zip`）/ `BACKUP_VERSION`（3）/ `JOURNAL_SNAPSHOT_THRESHOLD`（**500**：流水条数达到它才额外带分录快照）/ `LLM_CREDENTIAL_KEYS`（导出时剔除的凭据类键，**现为 `()`** —— AI 时代的 6 个 LLM 凭据键已随 2026-10-20「报表中心」化改造删除；这层「备份不带凭据」的机制保留，将来再有凭据字段时在这里登记）。⚠️ 包内**分文件**组织：`config.json`（设置 / 币种 / 标的类型 / 标签 / 对象 / 已结期间 / 汇率）+ `accounts.json`（科目 / 分组 / 分期 / 定期计划）+ `transactions.jsonl`（**流水用 JSON Lines**，逐行读写，大文件不吃内存）+ `reconciliations.json`（对账记录）+ `journal_snapshot.jsonl`（分录快照，**可选**）。导入时按后缀 / 魔数自动区分 zip 与旧版单 JSON 备份。（原「备份恢复压缩包重构设计」设计稿已随落地移除，此处以代码与本表为准。）<br>🚨 **已知缺口（未修）**：载荷**不含** `todos` / `todo_rules` / `notifications` / `attachments` —— 导出「整份账本」会丢待办与规则。它与 [`ledger_maintenance.py::_wipe_ledger()`](ledger_maintenance.py)（那边也没清这几张表）是**一对**，**必须一起修**：只让 wipe 去清而这里不导出，会让「导入备份」变成「静默删掉待办且不可恢复」。 |
| **`attachments.py`** | **附件核心业务**（对象存储的红线收口层） | `get_upload_token`（签发「上传说明书」：URL / method / headers / formFields / fileKey，**不碰文件流**）、`bind_attachment`（登记元数据）、**`upload_and_bind`**（**后端中转上传 + 登记一步完成**，供 `POST /api/attachments/upload`；拿到它返回的元数据就不用再调 `bind_attachment`）、**`rebind_attachments`**（**批量改绑**，供 `POST /api/attachments/rebind`；新建流水时附件先挂在临时 `temp_xxx` 下，流水保存后归位到真实的 `tx.id`）、`get_preview_url`（按**附件当初落库时的** `provider` 实例化 StorageProvider ⇒ 切了存储商老附件仍能预览；⚠️ WebDAV 返回 `None` —— 外部 URL 需凭据、不能直接 302 给浏览器，改走下面的流式代理）、**`stream_attachment`**（返回 `(字节块迭代器, content_type)` 的**流式代理**，`routers/attachments.py` 的下载端点调它；**凭据不出后端**）、`list_by_ref`（按业务实体列）、`delete_attachment`（**软删除**，不删网盘物理文件）、`save_storage_config`（写 `config.yaml`，**当前进程不换**）、`test_storage_connection`（不写配置、不传文件）、`storage_stats`（设置页存储总览：各引擎占用与附件计数）、`_mask_secret` / `_storage_snapshot`。**预览缓存（2026-10-12 P0）**：`ATTACHMENT_CACHE_CONTROL`（`private, max-age=31536000, immutable` —— 附件字节终身不可变的依据见常量注释）、`attachment_etag`（sha256 → 强 ETag，无摘要回 `None`）、`attachment_view_info`（一次查出预览 URL + ETag + 缓存头，供 `/view` 做 304 决策）、`etag_matches`（RFC 9110 §13.1.2：`*` / 单值 / `W/` 弱标记 / 逗号列表）、`etag_for_file_key`（**裸 SQL** 按 `file_key` 查摘要 —— `/attachments-static` 是无用户上下文的公开路由，仓储的 user_id 作用域在它身上没有意义）。三条红线见文件头 docstring |
| **`attachment_cache.py`** | **附件本地读缓存**（`/view` 回源穿透落盘，2026-10-13 P1） | `cache_dir` / `cache_path_for`（**`sha256(file_key)` 扁平化** + 清洗扩展名 —— 避开中文 / 斜杠 / 超长 key 在文件系统里的编码与长度问题）、`lookup`（命中顺手刷 mtime，LRU 近似）、`read_chunks`（按块读给 `StreamingResponse`）、**`populate`**（**tee**：边 yield 给浏览器边写 `.part.<pid>.<tid>`，上游正常结束后 `os.replace` 原子换名；上游炸 / 客户端断连 / 写盘失败 ⇒ 半成品当场扫掉、异常原样上抛）、`store_bytes`（**上传预热**：`content` 已在内存、零额外 IO；已有副本不重写）、`discard`（删除传播，由 `attachments.delete_attachment` 在**无其它存活引用**时调）、`sweep_stale_parts`（启动清扫过期 `.part`）。配置在 `core/config.py` 的 `storage.cache_dir` / `storage.cache_max_bytes`（**按 `BACKEND_DIR` 解析**，同 `database.sqlite.path` 规矩）。**缓存永不挡路**：建目录 / 写盘失败只记 warning，预览照常回源；`local` 引擎不参与（文件本就在同机磁盘） |
| **`storage_providers.py`** | **对象存储适配器抽象层**（vendor-agnostic） | `StorageProvider`（抽象基类）/ `LocalProvider`（本地磁盘）/ `WebDAVProvider`（标准 WebDAV，PUT/PROPFIND/MOVE/MKCOL/DELETE + Basic Auth）、`get_storage_provider(...)`（**唯一的 Provider 实例化出口**）、`available_engines()`。📌 **2026-10-08 移除 Cloudreve**，引擎只剩 `local` / `webdav`。<br>🚨 **`requests` 直连出网**（模块级函数、无 Ses |sion；`WebDAVProvider` 走这条）：① 每次调用新建 TCP 连接，列表翻页会慢；② **默认采信 `HTTP_PROXY`** ⇒ 局域网内的 WebDAV（如 `192.168.x.x`）会被代理掉，这是 WebDAV 侧**已知待收口**的一项（这条路径上没有任何「按 host 绕过代理」的判据）。<br>⚠️ `WebDAVProvider` 有两处**刻意的红线放宽**：`routers/attachments.py` 的 `/drive/*`（云盘管理页）文件流**确实经后端中转**，`/{id}/view` 预览也改走 `stream()` —— WebDAV 文件 URL 需 Basic Auth 凭据，浏览器拿不到也不该拿，由后端持有凭据代取（云盘页走 `stream_by_uri`，附件预览走 `stream`）。<br>⚠️ `_RETIRED_ENGINES` 是**已下线引擎**的专门文案表：老库里可能还躺着 `provider='cloudreve'` 的附件行（`attachments` 表不绑存储商，见红线 3），点开时的观感是「附件坏了」，而真实原因是「那个适配器被移除了」—— 说清这一点用户才知道该去把文件捞回来，而不是反复重试。 |
| **`bark.py`** | **Bark 推送（iOS 系统级通知通道）**：待办到期 / 规则派生时，站内信之外同步推一条到手机 | `send_from_settings`（**业务侧唯一入口**：读用户 `Setting` 决定推不推，异常全部吞掉只记 warning —— 推失败**不能**影响站内信落库，更不能让接口 500）、`send`（裸推送：`POST {server}/{key}`，**单设备走 `device_key`、多设备走 `device_keys` 数组**）、`build_content`（请求体组装：标题 / 正文 / 分组 / 铃声 / 图标 / 级别）。**多设备 Key 与端到端加密那一族**（2026-10-16 补齐，本行此前只登记了 4 个符号）：`parse_keys`（多 Key 三种分隔符归一、只取整条地址的尾段、去重保序）、`normalize_server`、`is_configured(server, key)`、`normalize_level` / `LEVELS`（级别**大小写敏感**，写错只会被 Bark 静默忽略）、`normalize_algo` / `ALGORITHMS`（AES128 / 192 / 256）、`normalize_mode` / `IV_LENGTHS`（CBC / ECB / GCM）、`key_length` / `algo_label`、`random_iv`、`encrypt_text`（**端到端加密**：密钥按 base64 解 + PKCS7 填充，口径与 Bark 官方文档逐字一致 —— 见 `tests/bark_test.py` 的已知答案向量）。与站内信的分工：站内信受 `todo_notify_in_app`、永远有记录；Bark 受 `notify_bark_enabled`，是「离开应用的提醒」。`DEFAULT_BARK_SERVER` = `https://api.day.app`，自建服务器只换 host |
| **`audit.py`** | **操作日志（审计）**：记录（中间件，自动） + 查询（日志页，只读） | **`AuditMiddleware`**（一个 ASGI 中间件，包 `send` 拿最终状态码：`http.response.body` 且 `more_body` 为假时，若 `status < 400` 才落一条 —— **业务会话此时已提交/回滚完毕**）、**`record(user_id=, ledger_id=, method=, path=, status=, ip=)`**（**任何异常一律吞掉**：用户的操作已经成功，不该因为审计写不进去而看到 500；代价是极端情况会漏记，这个方向的失效可接受）、`_bearer_user_id(scope)`（**刻意不 import `core.deps`** —— 那是给依赖注入用的、每个函数都要 `Request`，而中间件层只有裸 scope；判据本身很短，密码学都在 `core.security.decode_token` 这个唯一出口）、`_client_ip(scope)`、`_active_ledger_id(session, user_id)`、`list_logs(...)`、`overview(...)`、`_user_labels(session, ids)`（**已上收**：现在只是 `serializers.user_labels` 的别名 —— 操作日志与流水要显示同一个人的同一个名字，各留一份实现必然分叉）、**`normalize_scope(value, *, is_admin)`**（非管理员传 `all` **静默降级**成 `ledger` 而不是 403 —— 下拉本来就不给他渲染这一档，手改地址栏也只是回到他能看的那一档）、`SCOPES`（`ledger` / `mine` / `all`，**顺序即界面顺序**）、`DEFAULT_SCOPE`。🚨 **为什么记录走中间件而不是每个路由调一次**：全库两百多个操作、写操作近百，漏一个是**静默**的（日志页少一类动作而没有任何东西变红），且把审计责任摊给每个新写的接口；仓储层钩子更糟 —— `services/journaling` 每次写流水都整本重建分录，一笔支出会在日志里长出几十条 `journal_line`，日志被噪音淹没等同于没有。代价是它只知道「谁、什么时候、打了哪个接口」，不知道改成了什么值 —— 那是有意取舍（日志答「谁动过这笔账」，不做数据版本快照）。| 
| `__init__.py` | — | 层说明 |

> **已迁移到 `modules/personal/services/` 的文件**：
> - `ledger.py` 的个人写操作部分 → `modules/personal/services/ledger.py`（对账记录 + 对账调整）。
>   ⚠️ 其中**分期 / 折旧**那部分 2026-09-30 **又搬了一次**：共用的计划 CRUD 回到核心
>   `services/plans.py`，专属的记一期 / 计提移进 `modules/{installment,depreciation}/services/plans.py`。
>   本文件**从来没有** `pay_installment_period` / `settle_installment` / `toggle_installment_status` /
>   `installment_with_summary` / `*_installment` / `*_reconciliation`，上面那张表一度把它们列成
>   本文件的 API，照着引用会直接 `AttributeError`。
> - `state.py` 的个人读操作部分 → `modules/personal/services/state.py`（**具体是**：
>   `build_recon_board`、`build_account_overview`、`build_asset_groups`、`asset_type_of`、
>   `build_dashboard`、`build_stats`、`build_transaction_page` —— 上面那张表一度把它们列成
>   核心 `state.py` 的关键符号，照着引用会直接 `AttributeError`）。
>   另注：`build_installment_detail` / `installment_detail_out` 也曾在这里，2026-09-30 迁到
>   **核心 `services/plans.py`**（两家模块共用）；`resolve_period` 在 `domain/cycles.py`，
>   **两个 `state.py` 里都没有**。
> - `seed.py` 的个人播种部分 → `modules/personal/services/seed.py`（示例流水、分期计划、对账记录、个人目录播种）
>
> 核心层 `services/` 保留通用写操作（账户/流水/币种 CRUD、分录重建、持仓读模型、汇率、结账等），
> 个人模块 `modules/personal/services/` 承载个人消费场景特有的逻辑。两者依赖方向严格单向：
> `modules/personal/services/ → core/services/`，反向依赖由 import-linter 锁死。
>
> **反向的一条（2026-09-16）**：`asset_mix.py` 是**从个人模块上移到核心层**的。
> `build_asset_groups` / `asset_type_of` 原先长在 `modules/personal/services/state.py`，
> 投资模块的「投资分析」要回答同样的问题却**不允许** import 个人模块，于是判定上移、
> personal 侧留同名转发 —— 与 `positions.cost_method` → `balances.cost_method` 同一个套路。

---

## 八个值得记住的设计点

### 1. 写走 ledger、读走 state

| | 入口 | 典型调用 |
| --- | --- | --- |
| 写 | `services/ledger.py` | `POST /api/accounts` → `ledger.create_account()` |
| 读 | `services/state.py` | `GET /api/state` → `state.build_state()` |

`state.py` 里的 `@json_safe` 装饰器负责在出口把 `Decimal` 等类型转成 JSON 可序列化值，
并对返回值做缓存友好的处理。

### 2. 出参不走 Pydantic，走 serializers

入参用 Pydantic（`schemas/`），**出参用 `serializers.py` 显式构造字典**。
原因：需要精确控制 JSON 形状——字段名、金额的十进制表示、`YYYY-MM-DD` 日期格式，
都要与迁移前 `app.js` 里的对象字面量**完全一致**，前端渲染代码才能原样保留。

### 3. seed 与旧前端一一对应

`seed.py` 对应迁移前的 `app.js` 的 `defaultDB` / `seedTransactions` /
`seedInstallments` / `seedReconciliations`，保证老用户升级后看到的示例数据不变。

**七处例外：下面几处不是「仅对空库生效」，而是每次启动都跑的幂等修补**，
专门消化改造前就存在的老库（真实库上前三条都命中过）：

* `retire_legacy_accounts()` —— 归档 `gl_income` / `gl_expense`。它们不再参与任何分录，
  留着会在账户页「系统科目」分组里变成点不开也删不掉的历史残留。
  **只归档不删除**：万一哪个库还有指向它们的分录行，删了会把试算平衡打歪。
* `seed_root_accounts()` 里的**根科目标记回填** —— 老库的五个根先于 `meta_data.root`
  存在，创建分支会 `continue` 跳过它们；结果它们既没有标记、又没有子节点，
  按「叶子」判据被 `state._is_funding()` 当成真实账户，侧栏凭空多出「资产 / 负债」两条。
* `adopt_holding_accounts()` —— 「去除证券账户」之前，用户是**手工建**一个币种等于标的代码的
  账户来装持仓。现在那条腿由后端按标的自动维护，判据是 `meta_data.holding`：
  不认领的话，这些老账户既不在持仓页出现（没有标记），也会继续挂在账户页上
  （标记是**创建时**打的，老行必然没有）。
* `backfill_trade_instruments()` —— 老买卖流水没有 `instrument`。缺了它，
  「编辑卖出」会因为解析不出标而 400、导出再导入会**静默丢掉整笔买卖**。
  回填值从持仓腿账户的币种反推（旧模型下它存的就是标的代码）。
* `adopt_orphan_accounts()` —— 把游离的科目收回到它所属那棵树的根下。
  老版本的「新增账户」表单不上报 `parent_id`，于是每个资金账户都是一棵**与
  `root_asset` 平级的新根**：不在任何汇总之下，却照样按叶子口径参与净资产，
  「资产根的余额 = 各资产之和」这条恒等式因此静默失效。只写 `parent_id`，无损且幂等。
  （现在的写入路径已经不放任游离根了：`ledger.create_account` 在没有显式父指针时
  直接挂到 `root_id_for(nature)`，这一条只负责存量。）
* `upgrade_accounts_to_wallets()` —— 把历史「一个币种一行、直接挂在树上」的资金
  账户升级成**两层钱包**：给每个叶子级的资金账户建一个同名母账户，把旧行挂过去并
  改名为「原名 · 币种名」，**一行流水都不动**（母账户期初恒为 0）。
  这是「给一张卡加第二个币种」的前提 —— 少了这层壳，加币种就等于把已有流水的
  科目改成父节点，会被 `_guard_no_postings` 拦死。幂等（判据是旧行的父亲已经不是
  原来那位），挂点两处：`main._bootstrap`（排在示例账本播种之后，新库同样铺两层）
  与 `ledger_maintenance.reset_to_demo()`（否则重置出来的账本比首次启动那份矮一层）。
* `retire_orphan_holdings()` —— 回收**没有流水支撑的持仓科目**（硬删）。
  持仓科目是后端按标的代码自动建的影子行，用户根本看不见它；一旦流水的标的被改成
  另一个代码（「600519 录错了」），旧代码的科目就变成既不显示、也没余额、却仍带着
  `currency = 600519` 的空壳 —— 于是 `delete_currency` 拒绝删除该标的，用户看到的却是
  「我查过流水了，一条都没有」。它是**上一轮的反向定理**：`positions` 的孤儿过滤让
  它在持仓页消失，这一条让它在删除判据里也不算数（`codes_in_use` 同源口径）。
  挂点两处：`journaling.rebuild_journal` 末尾（每次写完分录顺手收）+ `delete_currency`
  检查之前（休眠老库不用等重启）。
  判据四条同时成立才删：是持仓科目、**期初余额为 0**、没有任何流水把它当买卖腿
  （**连回收站里的都算** —— 恢复了它又是活引用）、没有任何分录行 / 子科目指向它。

> 教训：任何「靠创建时打的标记来识别」的行，都必须配一条**回填**路径，
> 否则它只对新建库成立，老库一升级就漏。「去除证券账户」这条改造让这条通则
> 一口气用上了两次（持仓科目认领 + 标的回填）。

### 4. 汇兑损益：分录是唯一真相，但要有人去读

`gl_fx` 分录由 `domain/double_entry.py` 生成、随 `_rebuild_journal()` 全量重算；
**`fx_pnl.py` 是它唯一的读取方**——在它出现之前，`gl_fx` 分录「只写不读」，
余额口径（`domain/balances.compute_balances_minor`）又是直接按 `transactions` 加减的，
于是 `gl_fx` 余额恒为 0、汇兑损益从未进过任何统计，净资产的变动对不上账。

现在四处都汇到同一个数：`fx_pnl.by_source()` 供 `state.py` 给流水挂 `fxAmount`，
`fx_pnl.totals()/detail()` 供统计聚合与 `/api/fx-pnl`，`domain/analytics.summarize()`
接收 `fx_gain/fx_loss` 并并入收入/支出。

> 口径一致性的红线：**净算、分录、统计、前端必须共用 `fx.rate_for()` / `rate_map()`**
> （即 `fx_rates` 日表中间价）。唯一出口内部允许「无日价 → 回退 `currencies.rate_micro`
> 建档价」——这是设计不是缺陷；真正的红线是**别在别处自己读建档价**，也别拿一个必然
> 没有日价的日期（如 `OPENING_DATE`）去查中间价：那次回退是**静默**的，一退就变成
> 「净资产算一个数、汇兑损益算另一个数」（此坑已踩过）。

### 5. 两条余额口径：交易法与分录法，以及它们**必然**的差异

| 口径 | 实现 | 覆盖谁 |
| --- | --- | --- |
| **交易法** | `domain/balances.compute_balances_minor` | 真实账户（逐笔遍历 `transactions`） |
| **分录法** | `services/journal.account_balances_minor` | 全账（读 `journal_lines`，含系统科目） |

为什么必须两条：系统科目在任何交易里都不是账户方，交易法眼里它们不存在（余额恒为 0）。
所以 **`services/balances.account_balances()`** 是唯一出口：先用交易法算真实账户，
再 **`balances.update(journal.nontransaction_balances_minor(repos))`** 把系统科目补上。
`state` / `ledger` / `closing` / `routers.accounts` / `routers.settings_stats` 一律调它 ——
这段逻辑曾在这 4 个模块里被抄了 8 遍，对系统科目还有 3 种不同写法，现在只有一份。

> **「哪些账户算账户」也是唯一出口**：`balances.exclude_holdings()`。持仓科目（按标的自动
> 维护的那些）不进账户列表、不进账户下拉、不进侧栏计数 —— 它们只在持仓页出现。
> 注意它只过滤**展示口径**：净资产 / 估值 / 科目树 / 分类仍按**全量**账户算，
> 漏了持仓净资产就会凭空少一块，而且不报错。

**它们在本位币账户上必须分毫不差**（smoke §7e 逐户断言）；但**外币账户上会差出一块
未实现汇兑重估**，这是设计如此、不是 bug：

- 分录的本位币金额按**交易日**汇率冻结（写库那一刻就定了，历史不可变）；
- 净资产把外币余额按**当前**中间价重估。

差额 = 未实现汇兑损益，只影响净资产，不进收支（用户口径：只算已实现）。
看到「试算平衡表里外币账户合计 ≠ 净资产」时，先想这条，别急着改代码。

**第三条差异已在成本口径下收敛**（此前是「持仓科目两条口径压根不是一个维度」的缺口）：

- 交易法存的是**数量**（`qty_minor` ×1e8：买入加数量、卖出减数量）；
- 分录法存的是**成本**（买入按实付金额入账、卖出按 `cost_basis` 结转的成本出账）。

两者依然不是一个维度，但**已实现投资损益有了自己的落点**（`inc_invest`），
不再滞留在持仓科目的分录法余额里，试算平衡因此保持借贷相等。
账户页看到的市值走估值路径（`balances.account_values`），与分录法余额的差就是**未实现浮盈**，
与上面外币那一段是同一类差异。持仓页（`services/positions.py`）把「成本」与「市值」**并列展示**，
差额就是未实现损益 —— 少了它，用户会看到「持仓页 1500、试算平衡表 500」而没有任何解释。

估值换算的纪律：**「取价」只走 `services/balances.valuation_price_map()`，
「数量 → 金额」只走 `services/balances.account_values()`**。
这两件事曾以 `from_qty_minor(...) * from_micro(rates.get(code, 1_000_000))` 的形式散在
`state.py` / `settings_stats.py` / `routers/accounts.py` 共 5 处，其中「标的没配价就按 1 估值」
是静默错误 —— 不报错，只是市值凭空少一大截（1000 股算成 1000 元）。

现在的取价链是：**`fx_rates` 日价 → `currencies.rate_micro` 建档价 → 证券的「持仓成本均价」
→ 1:1 兜底**。也就是「**数据库里没有价格，市场价默认就是成本价**」：市值 = 持仓成本、
未实现损益为 0，而不是跌到单价 1。同时 `unpriced_security_codes()` 仍把这类标的列出来，
前端据此提示「按成本价估算」，让用户知道该去补一个真实行情。
**货币不走成本价兜底**（它自己就是价），`fx.mid_rate_map()` 已降级为内部实现。

### 6. 月末结账：封存期间 + 结转损益，且**必须可逆**

结账做两件事，缺一件都不算结账：

1. **封存期间** —— 该月的流水不能再新增 / 修改 / 删除 / 恢复。守卫是
   `closing.assert_period_open(repos, *dates)`，它是**唯一入口**。所有会改动某一天账务的
   写路径都得调它：新增 / 修改 / 删除 / 批量删除 / 恢复流水、批量导入、借贷凭证、
   对账生成调整流水、分期 / 折旧 / 定期 / 收入分摊的生成与撤销。批量导入必须先整批预检，
   任一行命中已结账期间即整批拒绝；整本账导入 / 重置 / 清空则走
   `closing.assert_ledger_open(repos)`，存在任何已结账期间都返回 `409 ledger_has_closed_periods`。
   **漏掉任一处，用户就能改到已封存的月份，结账单与分录静默分叉**。
2. **结转损益** —— 把**全部损益类科目**（收入 / 支出两棵科目树的每个叶子 + `gl_fx`
   + `inc_invest`）的余额结到 `gl_closing`，使损益类科目在期末归零。
   （`gl_income` / `gl_expense` 已退役，不再是结转对象。）
   已实现投资损益按符号拆进 income / expense 桶后再结转，结账后 `inc_invest` 归零 ——
   漏掉它会在结账后留下一个冲不平的尾巴。

关键设计：**结转凭证不单独维护，而是分录全量重建的派生物**。
`domain/closing.py` 读「哪些期间已结账」，据此在重建时追加 / 不追加结转凭证；
于是 **反结账不需要任何补偿动作** —— 删掉一行 `period_closings`，重建后结转凭证自然消失。
`reopen` 仍必须走 `scope_from_periods` 重算后续期间，并只允许按逆序撤销最后一个已结账的
可见期间；结账 / 反结账角色判据唯一出口是 `domain/ledger_roles.can_manage_closing`。

两个必须记住的口径细节：

- **汇兑损益不能被结转吃掉**。`gl_fx` 的余额会被结转到 `gl_closing`，所以
  `services/fx_pnl.py` 读 `gl_fx` 时必须 `exclude_source_type=CLOSING`，
  否则结账后「已实现汇兑损益」会突然归零。smoke §12b 有专门断言。
- **结账单是分录口径，统计聚合（`/api/stats`）是重估口径**。结账卡片里的金额按**交易日**汇率冻结，
  统计聚合的外币按**当前**中间价重估 —— 本位币永远相等，外币会差一个未实现重估。
  与上面第 5 条是同一件事的两种说法。

### 7. 换库：**只写配置文件，当前进程绝不热切**

`services/database.py` 把三个概念分得很开，别把它们混成一个 `driver`：

| 概念 | 含义 | 来源 |
| --- | --- | --- |
| `running` | **本进程**实际连着的库 | `db.backend.name`，进程启动时定死 |
| `configured` | **下次启动**会用哪个驱动 | 环境变量 > 配置文件 > 默认值 |
| `restartRequired` | `configured != running` | 它就是前端弹「需要重启」的唯一根据 |

`switch_driver()` 只做一件事：**改配置文件里 `database.driver` 那一行**（保留全部注释、
原子写 + 回读校验）。当前进程的连接池、引擎、方言后端**一律不动** —— 这是有意的：
运行中把引擎换掉，已经开着的会话会连到一个被 dispose 的池上，出错姿势千奇百怪。
所以「要重启」不是偷懒，是设计。

三条容易踩的边界：

- **幂等**：目标驱动 == 配置文件里已有的值 → `changed=false`，**不重复写盘**
  （否则每次点一下都把文件 mtime 刷新，用户以为出了事）。
- **环境变量接管时拒绝**：`LEDGER_DB_URL` / `LEDGER_DB_DRIVER` 会覆盖配置文件，
  此时再改文件毫无意义，`switch_driver` 直接抛错，前端据此禁用切换并说明原因。
  （`LEDGER_CONFIG_PATH` 不算接管：它只是换个文件位置，改的还是「被指定的那个文件」。）
- **探测走 NullPool**：`probe()` 试连的是**另一个**库，必须短超时（默认 5s）、
  现起现收、不建表、不把连接留在池里。探测失败要返回 `ok:false` 而不是抛异常 ——
  否则前端页面只能显示「加载失败」，用户看不到「其实是 PG 连不上」这个关键信息。

`purge_ledger()`（清库）与 `clear_all()`（清空）是一对容易混的兄弟，**都不可撤销**：

| | `clear_all` | `purge_ledger` |
| --- | --- | --- |
| 账户 / 流水 / 分期 / 对账 / 结账 | 清 | 清 |
| 币种 / 分组 / 标签 / 对象 | **保留**（含用户自定义） | **清**，只留默认目录 |
| 汇率中间价 `fx_rates` | 保留 | 清 |
| 主题 / 壁纸 / 基准币种 | 保留 | 保留 |

> 🚨 **两者都要「清完立刻重建骨架」**：五个根科目 + 收支分类树（以及系统科目）是
> **结构性目录**，不是用户数据 —— 少了它们，运行中的应用下一次「新增账户」就会撞上
> `父科目不存在：root_asset`（父指针要落回根科目，而根科目已经没了）。所以
> `clear_all` 与 `purge` 都是清完之后当场 `seed_reference_data()` + 分类树重建，
> **不能等下次启动补**（清完之后进程还在跑，用户不会为了这个去重启）。

`purge` 顺手清 `fx_rates` 是有意的：它是净资产重估的唯一真相源，留着旧汇率却没有任何流水，
统计聚合会凭空多出一段无主的历史汇兑损益。清完必须立刻 `seed_reference_data()` 重建默认目录与
系统科目 —— 分录要有对手方科目，否则下一次写流水就因为找不到 `gl_equity` 而炸。

### 7b. 模块开关：**写配置文件 + 运行期立刻生效**（与换库正好相反）

`services/modules.py` 是设置页「模块管理」标签背后的全部逻辑。它和 §7 的换库**是一对反例**，
放在一起记最不容易写混：

| | 换数据库驱动（`database.py`） | 模块开关（`modules.py`） |
| --- | --- | --- |
| 写了什么 | 改 `config.yaml` 的 `database.driver` | 改 `config.yaml` 的 `modules.<name>` |
| 当前进程 | **一律不动**，重启才生效 | **立刻**在运行期挂载 / 卸载路由 |
| 为什么不能照抄 | 运行中换引擎会让已开会话连到被 dispose 的池上 | 路由表是纯内存结构，摘装都安全 |

`set_enabled()` 的**顺序不能反**：先 `core.config.write_module()` 落盘、成功后再
`module_runtime.set_enabled()` 生效。反过来的话，配置写失败时进程已经关掉了模块 ——
用户看到「关了」，重启却「自己回来了」，而且没有任何报错。

`snapshot()` 每张卡片给四个字段，`pending` 是关键：它表示**运行期与配置文件不一致**
（手改了 `config.yaml` 却没重启）。热切换成功时它必为假 —— e2e / 冒烟都拿它当
「真的生效了、也没留下要重启的尾巴」的判据。

> 与 §7 一样**幂等**：值没变不重复写盘。
> 与 §7 一样受**环境变量接管**约束：`LEDGER_MODULES_<NAME>=false` 优先级高于配置文件，
> 此时 `envLock` 为真、界面按「环境变量接管中」禁用开关（`module_env_lock()`）。

### 8. 对账拆成两件东西：**逐笔核对标记** 与 **对账记录**

「对账」在这套系统里是两个层次，别把它们混成一个概念：

| | 落在哪 | 语义 | 谁写 |
| --- | --- | --- | --- |
| **逐笔核对标记** | `transactions.reconciled_at` | 「这一笔已经跟银行 / 平台账单对过了」 | `complete_reconciliation` |
| **对账记录** | `reconciliations` 一行 | 「本期账单余额 vs 系统账面，差异多少」 | `complete_reconciliation` / `create_reconciliation` |

由此派生四条规则：

1. **`complete_reconciliation` 把两者一次做完**，因为界面上它们本来就是同一个动作
   （用户在账户对账页勾完流水点「完成对账」）。它接受 `transactionIds` 的**全量**集合，
   而不是增量 —— 勾选状态就是核对结果的唯一真相，本期内未勾选的会被标回未核对，
   所以重复提交是**幂等**的。
2. **同账户同周期只维护一条对账记录**（`date ∈ [cycleStart, cycleEnd]` 的那条就地更新）。
   否则每点一次「完成对账」都新增一行，`alerts.diffReconciliations` 会越数越多。
3. **`reconciled_at` 是纯元数据，刻意不调 `closing.assert_period_open()`** ——
   它不参与任何金额演算、不触发 `_rebuild_journal()`。事后给已封存月份补核对是正常需求，
   拦它只会让人没法补账。（会改账务的 `adjust_reconciliation` 仍然照常被期间守卫拦着。）
4. **重新对账会覆盖旧的 `adjusted` 状态**：差异重新说话了，留一个「已调整」而账又对不上
   比让它回到 `diff` 更误导。

> 读侧归 `state.build_recon_board()`：周期 + 收支汇总 + 期初 / 期末余额 + 逐笔清单
> + 本期对账记录，一次给全。收支口径见 `domain/README.md` 的「账单周期对账」。

---

## 依赖关系

- **依赖**：`repositories`、`domain`、`db`（仅取模型类与 `new_id`）、`core`（间接）
- **被依赖**：`routers`、`main.py`（`lifespan()` 里的 `_bootstrap(session)` 调本层的 `seed_reference_data`）
- **不变式**：服务层**不能** import `routers`；也不能直接 `session.execute()` 写 SQL
- **分录重建**：所有写操作（交易/账户/币种/设置变更）后调用 `_rebuild_journal()`，
  它委托 `journaling.rebuild_journal()` 全量清空并重新演算分录（含汇兑损益）
  - 🚨 **无作用域 ⇒ 拒绝重建**：`rebuild_journal(repos)` 的 `repos` 必须绑着
    `ledger_id`（请求路径天然满足：`core/deps.get_repos` 从
    `User.default_ledger_id` 注入）。`ledger_id` 与 `user_id` **同时为空**时
    `JournalRepository.clear_lines()` 直接抛 `RepositoryError` —— 它会读**所有账本**的
    科目与流水（`scope_token` 退化成 `None` ⇒ 造出裸 `gl_equity` ⇒ 外键失败），
    而清空那一步原先会删**整张** journal 表。跨账本的调度器用
    `Repositories.for_ledger(实体.ledger_id)` 逐个投作用域，
    见 [repositories/README.md](../repositories/README.md)。

---

## 一次写操作的典型流程

```python
# 路由
def create_transaction(payload: TransactionIn, repos = Depends(get_repos)):
    return ledger.create_transaction(repos, payload.model_dump())

# 服务：校验 → 换算 → 落库 → 重建分录 → 整形输出
def create_transaction(repos, payload):
    data = _prepare_transaction(repos, payload, partial=False)   # 校验 + 金额换算 + 汇率解析
    row = repos.transactions.create(data)                        # 走仓储
    _rebuild_journal(repos)                                      # 全量重建会计分录
    return S.transaction_out(row)                                # 统一出参
```

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 加一条业务校验 | 对应 `_prepare_*()` 私有函数，抛 `RepositoryError("…")` |
| 加一个写接口 | `ledger.py` 加函数 → `routers/` 加路由 → 契约层加 `*In` 模型 |
| 加一个删除入口 | **必须复用 `repos.transactions.soft_delete()`**，与现有单笔 / 批量删除同口径（都进回收站）。写成硬删 `delete()` 会产生"删了就找不回"的暗坑——同一件事两个入口两种语义，用户换个入口删就丢了 |
| 改某个接口的返回字段 | `serializers.py`（改完前端字段名要同步，见前端 `js/`） |
| 加一个只读聚合 | `modules/personal/domain/analytics.py` 算 → `state.py` 或 `modules/personal/services/state.py` 组织 → 路由暴露 |
| 改投资损益口径 | `domain/cost_basis.py`（结转成本）+ `domain/double_entry.py`（入账科目）+ `domain/closing.py`（结转）；**别动 `fx_pnl.py` 的 `gl_fx` 过滤** |
| 加一种**标的类型** | **不用改服务层**：走 `*_instrument_kind` 写进目录表即可。唯一要记住的是「哪些类型算标的」只认 `balances.security_kinds()` 这一处 —— 别在别处再写一个 `kind in (...)` 集合 |
| 改**取价 / 估值单价**口径 | `balances.valuation_price_map()`（唯一出口：日价 → 建档价 → 证券成本价 → 1:1）。别在路由或 `state` 里自己 `rates.get(code, 1_000_000)` —— 那正是「账户页 1500、净资产 800」的来源 |
| 改**标的代码**的合法字符 / 长度 | 三处一起改：`schemas/contracts.CurrencyCode`（校验）、`db/models.py` 的列宽（`String(24)`）、一条 `op.alter_column` 迁移（给老库对齐列宽，否则 PostgreSQL 会 overflow） |
| 改初始/示例数据 | `seed.py`（注意：仅对空库生效） |
