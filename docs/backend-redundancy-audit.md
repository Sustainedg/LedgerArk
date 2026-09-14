# 后端代码冗余检查报告

> 检查对象：`backend/`（54 个 py 文件 / 10,532 行，不含 `__pycache__`）
> 检查方式：AST 扫描「零引用符号」+ 模块级常量引用统计 + 逐文件通读 + 重复块文本比对
> 基线提交：`6c87e71`
>
> 本文件是一份**整改清单**，不是架构文档；处理完可以删除，或按需登记进 `docs/README.md`。
>
> ## ✅ 状态：A / B / C / D 四类已全部处理完毕（2026-09-14）
>
> 清单已清空，各层 README 已同步。接口面仍为 **53 路径 / 76 操作**，
> 冒烟测试（临时配置库 + 独立端口）**388 项全通过**。处理记录见文末。

---

## 结论速览

**分层本身是干净的**：依赖方向单向、`domain/` 无 IO、`repositories/` 不反向依赖 `services/`、
接口计数（53 路径 / 76 操作）与文档一致。问题集中在四类：

| 类别 | 规模 | 风险 |
| --- | --- | --- |
| A 纯死代码（零引用） | 28 个函数/方法 **约 170 行** + 3 个常量 + 2 个 property + 重复 import | 零风险，可直接删 |
| B 同一件事的多份实现 | 10 组，最严重的一组散布在 **4 个模块 8 处** | 中——改一处漏一处会静默算错 |
| C 与冗余伴生的口径分叉 / 小 bug | 5 处 | 高——其中 1 处是真实数值错误 |
| D 文档承诺了代码里没有的东西 | 9 条 | 中——后来者会被文档误导 |

---

## A. 纯死代码（生产代码 / 测试 / 文档 / 前端全都没有引用）

判定口径：符号名在 `backend/`（排除自身定义）与 `docs/`、`frontend/`、`tests/` 中**引用数为 0**。
被装饰器注册的路由函数与 Pydantic validator 已排除（它们靠装饰器生效，不算死代码）。

### A1 领域层 `app/domain/`（11 个，约 64 行）

| 位置 | 符号 | 说明 |
| --- | --- | --- |
| `analytics.py:356` | `top_categories_by_month` | 16 行，堆叠图辅助，前端没在用 |
| `balances.py:91` | `compute_balances` | 9 行，`compute_balances_minor` 的 Decimal 版本，全项目无调用 |
| `catalog.py:228/232/239` | `is_liability_nature`、`account_type_label`、`category_label` | 15 行；标签翻译已由 `GET /api/meta` 下发预设、前端自己查表 |
| `closing.py:74/103/108` | `is_valid_period`、`periods_of`、`current_period` | 11 行；期间合法性实际由 `schemas.contracts.PeriodCode` 正则 + `parse_period` 兜住 |
| `cycles.py:48` | `add_months` | 4 行 |
| `money.py:67/75` | `minor_to_float`、`fmt_amount` | 9 行；格式化已全部下沉到前端展示层 |

### A2 仓储层 `app/repositories/`（11 个，约 92 行）

| 位置 | 符号 | 说明 |
| --- | --- | --- |
| `base.py:54/141/172/189` | `pk_column`、`create_or_update`、`bulk_upsert`、`bulk_insert` | 28 行。`bulk_upsert`/`bulk_insert` 无调用方，**导致 `db/dialects.py` 的 `upsert()` / `simple_insert()`（约 45 行）也整条链路挂空** |
| `repos.py:87` | `SettingRepository.to_dict` | 13 行，是 `serializers.settings_out` 的旧副本（少一个字段），已被后者取代 |
| `repos.py:133` | `AccountGroupRepository.reorder` | 5 行 |
| `repos.py:147` | `AccountRepository.find_by_name` | 2 行 |
| `repos.py:158` | `AccountRepository.usage_counts` | 12 行。**注意**：它被 `repositories/README.md` 当作「已补软删除条件的 6 处裸 SQL」之一来表扬，但方法本身没人调用；线上真正计数的是路由里另一份实现（见 C1） |
| `repos.py:358/367` | `next_period_index`、`date_bounds` | 15 行，同样被 README 列为「已补 `deleted_at`」的裸 SQL 点 |
| `repos.py:486` | `InstallmentRepository.paid_amount_minor` | 9 行，第 6 处「已补软删除」的裸 SQL，也无调用方 |
| `repos.py:517` | `JournalRepository.delete_by_source` | 13 行。分录走全量重建（`clear_lines()`），级联删除的设计已被取代 |

### A3 服务层 `app/services/`（3 个，约 9 行）

| 位置 | 符号 | 说明 |
| --- | --- | --- |
| `serializers.py:34` | `_iso` | 4 行；`transaction_out` 用 `_day`、其余用 `_ts`，没人用 `_iso` |
| `serializers.py:210` | `money_map` | 3 行，但被 `services/README.md` 的文件清单列出 |
| `state.py:50` | `currency_symbols` | 2 行 |

### A4 数据层 / 内核层（3 个函数 + 3 个常量 + 2 个 property）

| 位置 | 符号 | 说明 |
| --- | --- | --- |
| `db/base.py:74` | `StrId()` | **模型里一个都没用**：13 张表全部手写 `mapped_column(String(32), primary_key=True, default=lambda: new_id(...))`。而 `db/README.md` 硬约束第 1 条写的是「全部用 `StrId(prefix)`」——两边必须有一边改 |
| `db/base.py:50` | `Base.to_dict` | 7 行，无调用方 |
| `db/dialects.py:74` | `DatabaseBackend.on_session` | 抽象钩子，从未被调用；`db/README.md` 把它列为「差异点 2」的一半 |
| `db/models.py:402` | `ALL_TABLES` | 常量，全项目零引用 |
| `domain/catalog.py:224/214` | `ASSET_NATURES`、`SYSTEM_ACCOUNT_IDS` | `SYSTEM_ACCOUNT_IDS` 被 `domain/README.md` 列出，但没人调用 |
| `db/engine.py:107` | `Database.drop_all` | 被 `db/README.md` 列为对外接口，实际零调用 |
| `core/config.py:230/234` | `Settings.sqlite_wal`、`Settings.sqlite_path` | 被 `core/README.md` 列为关键属性，实际零调用——**方言层绕过它直接读 `db_config["sqlite"]["wal"]`**，同一份配置有两条读取路径 |

---

## B. 重复实现（真正的「冗余」）

### B1 🔴 账户余额计算：**4 个模块 8 处**（最该收口的一处）

`compute_balances_minor(...)` 与 `journal.system_balances_minor(...)` 的组合被抄了 8 遍：

| # | 位置 | 形态 |
| --- | --- | --- |
| 1 | `services/state.py:62-64` `_balances()` | 全量 + 补系统科目，返回 `(accounts, balances)` |
| 2 | `services/state.py:185-186` `build_recon_board.balance_at()` | 截至某日 |
| 3 | `services/ledger.py:1364-1375` `_balance_of()` | 单账户，且「余额为 0 就当成系统科重复算一遍」 |
| 4 | `services/closing.py:75-81` `_net_worth_at()` | 截至某日 + 净资产 |
| 5 | `routers/accounts.py:24-29` `_with_balances()` | 与 #1 逻辑等价（只差返回形状） |
| 6 | `routers/accounts.py:55-58` `get_account()` | 单账户 + 条件补系统科目 |
| 7 | `routers/accounts.py:90-94` `_balance_as_of()` | 与 #2 逻辑等价 |
| 8 | `routers/settings_stats.py:88-94` `net_worth()` | 全量 + 汇率 + 净资产 |

危害不只是行数：**#3 与 #6 对系统科目的处理方式不同**（一个是「算出来是 0 才回退分录口径」，
一个是「`is_system` 才补」），而 #5/#1 是无条件补。这是「同一件事三种写法」，
将来改动 `system_balances_minor` 的语义时极易只改其中一两处。

> 建议：在 `services/state.py`（或新的 `services/balances.py`）收一个
> `account_balances(repos, *, up_to=None, with_system=True)` 出口，其余 7 处一律调它。

### B2 🔴 `_parse_date` 抄了 3 份，且第 3 份语义不同

| 文件 | 行为 |
| --- | --- |
| `routers/transactions.py:23-29` | 非法格式 → 抛 `RepositoryError`（400） |
| `routers/settings_stats.py:143-149` | **与前一份逐字节相同** |
| `routers/journal.py:22-28` | 非法格式 → **静默返回 `None`**（不报错，等于「不过滤」） |

前两份是复制粘贴，第三份是「同名不同义」。放在 `core/deps.py` 或 `schemas` 收一个
实现，并明确要不要抛错。

### B3 分期明细整形：逐字复制的两份

- `services/ledger.py:891-901` `installment_with_summary()`
- `services/state.py:527-539` `build_installment_detail()`

除「取对象那行」和「末尾 `decimal_payload`（state 版靠 `@json_safe` 装饰器）」外，
函数体**完全一致**（已做文本 diff 确认）。同一份数据被两个接口用两段代码整形：
`GET /api/installments`（列表）走 ledger 版，`GET /api/installments/{id}`（详情）走 state 版。
让后者调前者即可。

### B4 `ledger.py` 里两个日期强转函数

`_to_date()`（1315 行，严格，非法即抛）与 `_as_date()`（1335 行，宽松，非法返 `None`）
实现高度重叠，只是一个 `try/except` 的差别。`import_state` 用宽松版、`complete_reconciliation` 用严格版。
可以合并为一个带 `strict=` 参数的函数。

### B5 `routers/taxonomy.py`：4 套手写 CRUD，而文档说是「工厂函数生成」

`groups` / `tags` / `parties` / `currencies` 四组 × (list / create / patch / delete)
= 16 个函数，形状逐字相同，只有「仓储名 + 契约名 + serializer 名 + 是否带 usageCount」四个变量不同。
而文件开头注释写的是「这四类资源的 CRUD 形状完全一致，**因此共用一组工厂函数生成路由**」，
`routers/README.md` 也照抄了这句话——**代码里没有工厂函数**。要么补工厂，要么改文档。

### B6 月份算术有 4 份实现

| 位置 | 用途 |
| --- | --- |
| `domain/cycles.py:42-51` `make_date` / `add_months` | 月份越界归一 + 月末兜底（最完整的一份） |
| `domain/analytics.py:36` `shift_month` | 只到「月」粒度，日号固定为 1 |
| `domain/installments.py:34-42` `_add_months_clamped` | 又是「按月推进 + 月末兜底」，与 `cycles.make_date` 重复 |
| `domain/closing.py:87-95` `period_bounds` | 用 `date(y, m+1, 1) - 1天` 手算月末 |

四处都在做「把 `(年, 月偏移, 日)` 变成合法 `date`」。`installments.py` 那份应当直接用
`cycles.make_date`（两者对月末的处理是同一种策略）。

### B7 交易类型常量定义了两遍

- `domain/balances.py:28-31`：`EXPENSE` / `INCOME` / `TRANSFER` / `EXCHANGE`
- `domain/closing.py:55-57`：`EXPENSE` / `INCOME` / `EXCHANGE`（重复 3 个）

`closing.py` 的注释理由是「这里不 import 以避免同层循环引用」，但 `balances.py`
**并没有 import `closing.py`**，这个循环不存在。`fx_pnl.py` 就已经正常
`from ..domain.balances import EXCHANGE` 了。删掉 `closing.py` 里的副本即可。

### B8 驱动白名单校验重复两遍

`services/database.py` 的 `switch_driver()`（176-180 行）与 `probe()`（213-217 行）
各写了一遍「`driver not in known` → 抛 `RepositoryError`」，连报错文案都一样。
抽成一个 `_resolve_driver(driver) -> dict` 即可。

### B9 `_mask()` 只是 `safe_url()` 的转发

`services/database.py:122-123`：`def _mask(url): return safe_url(url)`，两处调用。
而 `db/engine.py:180` 专门把 `_safe_url` 以 `safe_url` 的名字公开出来，注释写着
「设置页要展示…也必须脱敏，但不该去碰另一个模块的下划线名字」。多一层转发没有带来任何隔离。

### B10 `installments.py` 用魔数 `100` 绕过 `from_minor`

`domain/installments.py:51/82`：`to_decimal(installment.total_amount_minor) / 100`。
项目里金额换算的唯一出口是 `money.MONEY_SCALE` / `from_minor()`（`money.py` 文档明确要求）。
这里硬写 `100` 意味着**将来改 `MONEY_SCALE` 时这一处不会跟着变**。

---

## C. 与冗余伴生的口径分叉 / 真实缺陷

这几条不是「多写了代码」而是「多写的代码和另一份说得不一样」，顺带在这次检查中确认。

### C1 🔴 「账户流水条数」两个实现，口径不同，且在用错的那个

| 实现 | 是否过滤软删除 | 是否被调用 |
| --- | --- | --- |
| `AccountRepository.usage_counts()` | ✅ `deleted_at IS NULL` | ❌ 死代码 |
| `routers/accounts.py:32-37` `_transaction_count()` | ❌ **不过滤** | ✅ `GET /api/accounts/{id}` 在用 |

即：**账户详情接口的 `transactionCount` 把回收站里的流水也算进去了**，
而其它所有计数（侧栏角标、`counts.transactions`、标签/对象 usageCount）都是排除回收站的。
路由层这份裸 SQL 同样不吃 `BaseRepository.scope()` 钩子，正是文档里反复警告的坑。

> 建议：删掉路由里的 `_transaction_count`，改用 `repos.accounts.usage_counts()`（顺便让它不再死）。

### C2 🔴 `journal.entries()` 的汇率用了 `from_minor`，应为 `from_micro`

`services/journal.py:183`：`"rate": from_minor(rate_micro)`。
分录行的 `rate_micro` 是 ×1e6 缩放，`from_minor` 是 ÷100，**结果差 1e4 倍**
（例：7.18 会显示成 71800.0）。应为 `from_micro(rate_micro)`。
只影响 `GET /api/journal/entries` 的展示字段，不影响任何金额演算。

### C3 `import_state` 用 `__import__` 取 `new_id`

`services/ledger.py:1265`：
`"id": recon.get("id") or __import__("app.db.base", fromlist=["new_id"]).new_id("r_")`

同一文件第 20 行已经 `from ..db.base import new_id`，第 1235 行就在正常用
`new_id("t_")`。这里改成 `new_id("r_")` 即可。

### C4 `_or_account_refs()` 局部重复 import，而模块级 `or_` 完全没用

`services/ledger.py:18` 模块级 `from sqlalchemy import or_` —— **全文件唯一的 `or_` 使用点
在 1379 行，那里又 `from sqlalchemy import or_` 了一遍**。
即模块级那行 import 是纯冗余，函数内那两行 import 也没必要。

### C5 `services/state.py` 两个未使用的 import

第 20 行 `schedule`（来自 `domain.installments`）、第 21 行 `round2`（来自 `domain.money`），
在文件正文中都没有使用点。

---

## D. 文档与代码不一致（「文档里的幽灵 API」）

死代码的另一半问题是**文档还在推荐它们**。以下每条都是本次核实过的：

| 文档 | 说法 | 实际 |
| --- | --- | --- |
| `db/README.md` 硬约束 1 | 「主键一律字符串：全部用 `StrId(prefix)`」 | 没有任何模型用 `StrId`，全部内联 `new_id` |
| `db/README.md` 对外接口 | 列了 `db.drop_all()` | 无调用方 |
| `db/README.md` 差异表 | 「差异点 2：`on_connect()`、`on_session()`」 | `on_session` 从未被调用 |
| `db/README.md` 差异表 | 「差异点 3：Upsert 语句构造 / 差异点 4：批量分片」 | 入口 `bulk_upsert`/`bulk_insert` 无调用方 → **四类差异实际只有两类在跑** |
| `db/README.md` 能力表 | PostgreSQL `max_bind_params = 30000` | 代码是 `32000` |
| `core/README.md` | 列 `sqlite_wal` / `sqlite_path` 为关键属性 | 零调用方，方言层直接读原始 dict |
| `repositories/README.md` | 基类能力含 `create_or_update` / `bulk_upsert` / `bulk_insert` | 全部无调用方 |
| `repositories/README.md` | 「6 处裸 SQL 已补 `deleted_at`」，含 `AccountRepository.usage_counts`、`next_period_index`、`date_bounds`、`paid_amount_minor` | 这 4 个方法**本身都是死代码**；真正在跑的那份计数反而漏了过滤（见 C1） |
| `repositories/README.md` | 描述 `JournalRepository.by_source()` / `delete_by_source()` | 两者均无调用方 |
| `routers/README.md` + `taxonomy.py` docstring | 「四套 CRUD 由一组工厂函数生成」 | 16 个函数全是手写（见 B5） |
| `domain/README.md` | 列出 `compute_balances`、`is_liability_nature`、`account_type_label`、`category_label`、`fmt_amount`、`minor_to_float`、`SYSTEM_ACCOUNT_IDS` | 全部零引用 |
| `services/README.md` | 列出 `serializers.money_map` | 零引用 |

> 注意：`services/serializers.py:_num` 的 docstring 写「金额保留两位、汇率保留六位」，
> 实现只是 `float(value)` —— 精度由上游 `from_minor`/`from_micro` 保证，注释属于陈述失真。

---

## 建议的处理顺序

**第 1 步（零风险，建议先做）**
删 A 类死代码，同时按 D 表把文档里对应的「幽灵 API」删掉或标注为预留。
其中 `StrId` 需要先决定方向：**保留 `StrId` 并让 13 张表改用它**，还是**删掉 `StrId` 并改文档**——
两条路都好，但不能维持现状。

**第 2 步（改结构，不动行为）**
B1（余额收口）→ B2（`_parse_date` 归一）→ B3（分期整形归一）→ B7（常量归一）→ B6（月份算术归一）。
这几条改完，`services/` 与 `routers/` 的重复面基本消失。B5 可选。

**第 3 步（有行为变化，必须跑冒烟）**
C1（`transactionCount` 开始排除回收站）、C2（汇率显示修正）、C3/C4/C5（无行为影响）。

**验证方式**
```bash
# 接口面（应与文档一致：53 / 76）
LEDGER_DB_URL="sqlite+pysqlite:////tmp/audit/ledger.db" \
  python -c "from app.main import app; s=app.openapi()['paths']; print(len(s), sum(len([m for m in v if m in ('get','post','put','patch','delete')]) for v in s.values()))"

# 死代码复扫（把符号名丢进本仓库根目录跑同一段 AST 脚本即可）
```
⚠️ `batch-purge` / `purge` 相关的不动；冒烟测试按 `tests/README.md` 用临时库 + 独立端口跑。

---

## 附：被引用的检查方法

| 检查 | 方法 |
| --- | --- |
| 零引用函数/方法/类 | `ast` 遍历全部 `FunctionDef`/`ClassDef`，对每个名字在 `backend/**/*.py` + `docs/` + `frontend/` 做全词匹配，命中数为 0 即候选；再用装饰器列表剔除路由与 validator |
| 零引用模块级常量 | 同上，只扫 `tree.body` 里的全大写赋值目标 |
| 未使用 import | 收集 `Import`/`ImportFrom` 名字，与 `ast.Name`/`ast.Attribute` 使用集合求差 |
| 重复实现 | 逐文件通读 + 对 `_parse_date`、`installment_with_summary` 等做 `difflib` 文本比对 |
| 重复调用点 | 「同一个函数被在哪些模块里、以同一种组合方式被调用」的 grep 归并（余额计算 8 处即由此得出） |

---

## 处理记录（2026-09-14）

### A 死代码 —— 已删

删除 28 个零引用函数/方法（约 170 行）、3 个常量、2 个 property、1 处重复 import。
连带清掉的整条链路：`BaseRepository.bulk_upsert/bulk_insert` →
`db/dialects.py` 的 `upsert()` / `simple_insert()` / `_insert_factory()`（约 45 行），
以及 `db.drop_all()`、`Settings.sqlite_wal/sqlite_path`、`JournalRepository.by_source/delete_by_source`、
`TransactionRepository.next_period_index/date_bounds/live_filters`、
`InstallmentRepository.paid_amount_minor` 等。

`StrId` 的方向**选了「保留并让模型改用它」**：`db/models.py` 里 10 张「生成 ID」的表
（`g_ a_ t_ p_ t_ r_ inst_ j_ l_ fx_`）已改为 `id: Mapped[str] = StrId("xx_")`。
`Setting.id`（单例固定 1）、`Currency.code`、`PeriodClosing.period` 是业务主键，保持原样。

### B 重复实现 —— 已收口

| 项 | 处理 |
| --- | --- |
| B1 余额 8 处 | 新建 `services/balances.py`（`account_balances` / `balance_of` / `net_worth` / `net_worth_detail`），`state` / `ledger` / `closing` / `routers.accounts` / `routers.settings_stats` 全部改调它；系统科目的处理从此只有一种写法 |
| B2 `_parse_date` ×3 | 收敛到 `core.deps.parse_date`，**非法格式一律 400**（原 `routers/journal.py` 那份静默返回 `None` = 假装没筛选，属于行为修正） |
| B3 分期整形 ×2 | 下沉为 `serializers.installment_detail_out`，列表与详情接口共用同一形状 |
| B4 `_to_date`/`_as_date` | 合并为 `_to_date(value, *, strict=True)`；`strict=False` 只服务 `import_state` 的脏日期 |
| B5 taxonomy | 确认手写优于工厂（工厂闭包会让端点签名退化成 `**kwargs`，OpenAPI 与校验失真），**改文档而不是补工厂** |
| B6 月份算术 ×4 | `installments._add_months_clamped` / `analytics.shift_month` / `closing.period_bounds` 统一走 `cycles.make_date` |
| B7 交易类型常量 | `domain/closing.py` 的副本删除，改为从 `domain/balances` import（原注释担心的同层循环引用并不存在） |
| B8 驱动白名单 ×2 | 抽成 `services/database._resolve_driver()` |
| B9 `_mask` | 删掉转发层，调用点直接用 `safe_url()` |
| B10 魔数 `100` | `installments.py` 改用 `from_minor()` |

### C 缺陷 —— 已修

- **C1** `GET /api/accounts/{id}` 的 `transactionCount`：删掉漏 `deleted_at` 的手写 SQL，
  改用 `AccountRepository.usage_counts()`。同时把它从「只统计转出腿」补成
  **转出 + 转入**（与原路由口径一致），现在回收站里的流水不再被算进去。
- **C2** `GET /api/journal/entries` 的 `rate`：`from_minor` → `from_micro`（原来差 1e4 倍）。
- **C3** `import_state` 的 `__import__("app.db.base", ...)` → 直接用模块级 `new_id("r_")`。
- **C4** `ledger._or_account_refs` 内的重复 import 删除，改用模块级 `or_` / `Transaction`。
- **C5** 全项目未使用 import 复扫：除 `from __future__` 外为 0。

### D 文档幽灵 API —— 已同步

`db` / `core` / `repositories` / `domain` / `services` / `routers` 六个 README 已按事实更新：
删掉已移除的 API、`max_bind_params` 30000 → 32000、方言差异「四类」→ 实际在跑的两类
（另两类降为预留能力位并说明原因）、裸 SQL 清单 6 处 → 3 处并补上路由层踩过的同一个坑、
taxonomy 的「工厂函数」说法改为手写并说明为什么。

### 验证

```bash
# 接口面（应仍为 53 / 76）
LEDGER_DB_URL="sqlite+pysqlite:////tmp/audit/ledger.db" \
  python -c "from app.main import app; s=app.openapi()['paths']; print(len(s), sum(len([m for m in v if m in ('get','post','put','patch','delete')]) for v in s.values()))"

# 冒烟（临时配置库 + 独立端口）
LEDGER_CONFIG_PATH=/tmp/ledger_smoke/config.yaml python run.py --port 8897
python tests/smoke_test.py http://127.0.0.1:8897   # 通过 388 项 / 失败 0 项
```

### 过程中踩到的两个坑（值得记住）

1. **批量删死代码的脚本不要复用旧行号**：同一文件被多次写入时，第二次若拿第一次解析的
   行号去删，会删错位置。本次把 `serializers.decimal_payload` 的 Decimal 分支误删了
   （表现为 `/api/fx-pnl` 的金额全变成字符串 `100.00`），是冒烟测试抓出来的。
   教训：**改完必须跑冒烟**，光靠「编译通过 + 接口面不变」发现不了这类静默退化。
2. **删调用方会让它的依赖也变成死代码**：`next_period_index` / `date_bounds` 删掉后，
   只为它们存在的 `TransactionRepository.live_filters()` 也一起没了。删完要复扫。

---

## 复审计（分层文档审计，2026-09-14）

按 skill `layer-doc-audit` 跑完「文档→代码」四路 + 「代码→文档」一路，结论：
**接口面与计数全部对得上，文档有 6 处真缺口，另发现 4 项上一轮遗漏的死代码。**

### 已修正的文档缺口

| 文档 | 补了什么 |
| --- | --- |
| `core/README.md` | 新增 `deps.py::parse_date` —— 日期解析唯一出口（10 处调用），并写明 `ledger._to_date(strict=False)` 是唯一例外 |
| `domain/README.md` | 补 `cycles.make_date`（月份算术唯一出口，被 `installments` / `closing` 调用）+ `days_in_month` / `clamp_day`；补 `analytics.shift_month` / `base_amount` / `month_key` / `month_label`；新增「`make_date`：月份算术的唯一出口」小节 |
| `repositories/README.md` | 补 `SettingRepository.get_singleton`（16 处调用）、`CurrencyRepository.ensure` / `codes_in_use`、`AccountRepository.unassign_group`、`TagRepository.name_exists`、`TransactionRepository.build_filters` / `query`；**职责边界里删掉已不存在的「批量 upsert / insert」** |
| `db/README.md` | 标题「差异只有四类」→「两类」（表格本就只有 2 行，标题是漏改的） |
| `docs/README.md` | 登记 3 份此前未入索引的文档；`#/tx` 参数列表补齐 `partyId` / `currency` / `category` |

### 复审计新发现的死代码（**已删除**）

上一轮 A 类清单里 `is_valid_period` 被登记为「已删除」，实际代码还在 —— 文档先改、代码漏删。
本次补删：删除前逐个确认全仓零调用点，删除后用 `grep -w` 复核归零。

| 符号 | 删除前引用次数 | 状态 |
| --- | --- | --- |
| `domain/closing.py::is_valid_period` | 1（仅定义） | ✅ 已删 |
| `domain/balances.py::compute_balances` | 1（仅定义，十进制版，无人调用） | ✅ 已删 |
| `repositories.Repositories.commit` / `rollback` | 各 1（仅定义；业务代码都用 `session.commit()`） | ✅ 已删 |
| `InstallmentRepository.active` | 1（仅定义） | ✅ 已删 |
| `services/closing.py` 的 `from ..domain.balances import ...` | 死 import（`_net_worth_at` 已改走 `balances_service`） | ✅ 已删（附带） |

> `db/base.py::base36` 引用 2 次（定义 + 同文件 `new_id` 内自用），属内部辅助，**不是**死代码，保留。
>
> **删后复核**：`Iterable` / `Sequence` / `Decimal` / `from_minor` 在 `balances.py` 仍被
> `compute_balances_minor` / `compute_net_worth` 使用，未产生新的未用 import；
> 层 README 均未提及这些符号，无需同步。
> 冒烟 **388 项全过**，接口面仍 **53 路径 / 76 操作**。

### 计数复核（全部对得上）

| 项 | 文档声称 | 实测 |
| --- | --- | --- |
| 接口路径 / 操作 | 53 / 76 | 53 / 76 ✅ |
| 文档有、代码无（幽灵接口） | 0 | 0 ✅ |
| 表数量 | 13 + 3 关联 | 16 ✅ |
| 具体仓储 | 12 | 12 ✅ |
| 裸 SQL 处数 | 3 | 3 ✅ |
| 冒烟断言 | 374 / 388（视跑法） | 与 `tests/README.md` 一致 ✅ |
