# 数据层 · db

> 向下对接具体数据库，向上提供**一套与数据库无关**的执行接口。
> 仓储层只认这里的方法名，永远不知道底下是 SQLite 还是 PostgreSQL。

---

## 职责边界

**做**
- 按连接串识别并构造方言执行后端（Backend）
- 管理 Engine、会话工厂、事务上下文、建表、健康检查
- 定义 ORM 模型与公共列（主键、时间戳、命名约定）

**不做**
- 业务规则判断（→ `domain/`）
- 具体资源的查询组合（→ `repositories/`）

---

## 文件清单

| 文件 | 关键符号 | 职责 |
| --- | --- | --- |
| `dialects.py` | `DatabaseBackend`、`SqliteBackend`、`PostgresBackend`、`DialectCapabilities`、`build_backend()`、`resolve_backend()` | 方言差异收敛点 |
| `engine.py` | `Database`、`db`（全局单例）、`LIGHT_COLUMNS`、`LIGHT_INDEXES`、`_safe_url()` | Engine / 会话 / 事务 / 建表 / 轻量迁移 / 健康检查 |
| `models.py` | 12 张表 + 3 张关联表 | ORM 模型 |
| `base.py` | `Base`、`TimestampMixin`、`StrId()`、`new_id()`、`NAMING_CONVENTION` | 声明基类与公共列 |
| `__init__.py` | — | 层说明 |

### 数据表

| 表 | 模型 | 说明 |
| --- | --- | --- |
| `settings` | `Setting` | 单行表（`id` 固定为 1）：基准币种、结算汇率来源、主题、强调色、壁纸 |
| `currencies` | `Currency` | 币种与汇率（`rate_micro`，缩放 1e6） |
| `account_groups` | `AccountGroup` | 账户分组 |
| `accounts` | `Account` | 账户：类型、科目性质（`nature`）、系统科目标记（`is_system`）、初始余额、账单周期起止日、归档标记 |
| `tags` | `Tag` | 标签 |
| `parties` | `Party` | 交易对象 |
| `transactions` | `Transaction` | 流水：原币金额、转入金额（`to_amount_minor`）、币种、结算汇率（`rate_micro`）、本位币金额（`base_amount_minor`）、类型（支出/收入/转账/换汇）、关联账户；`deleted_at` 非空 = **已进回收站**（软删除，默认不参与任何查询） |
| `reconciliations` | `Reconciliation` | 对账记录：系统账面 vs 实际、差异、状态 |
| `installments` | `Installment` | 分期计划：总额、期数、间隔、还款进度 |
| `journal_entries` | `JournalEntry` | 会计凭证头：日期、来源类型、来源 ID、描述 |
| `journal_lines` | `JournalLine` | 凭证分录行：科目、借贷方向、原币金额、本位币金额（带符号）、汇率、分类 |
| `fx_rates` | `FxRate` | 每日汇率中间价：币种、日期、汇率（`rate_micro`），唯一约束 `(currency, date)` |
| `transaction_tags` / `party_tags` / `installment_tags` | `Table` | 多值关系关联表（**不使用 JSON 数组**） |

---

## 方言层：差异只有四类

新增一款数据库（如 MySQL）只需继承 `DatabaseBackend` 实现抽象方法、注册进 `BACKENDS`，
**业务层代码一行都不用改**。

| # | 差异点 | 抽象方法 / 属性 |
| --- | --- | --- |
| 1 | 引擎参数（连接池、线程检查） | `create_engine()` |
| 2 | 连接期设置（PRAGMA / search_path） | `on_connect()`、`on_session()` |
| 3 | Upsert 语句构造 | `upsert()`、`_insert_factory()` |
| 4 | 批量写入分片大小 | `capabilities.max_bind_params` |

`DialectCapabilities` 描述当前库的能力，供上层做降级决策：

| 字段 | SQLite | PostgreSQL |
| --- | --- | --- |
| `supports_upsert` | ✅ | ✅ |
| `supports_returning` | ✅（≥3.35） | ✅ |
| `supports_schema` | ❌ | ✅ |
| `max_bind_params` | 999（保守取值） | 30000 |

SQLite 连接期设置：`PRAGMA foreign_keys=ON`、`PRAGMA busy_timeout=30000`、WAL。

---

## 对外接口

```python
from app.db.engine import db

db.engine            # 原生 Engine
db.session()         # 新建会话（调用方负责关闭）
db.transaction()     # with 上下文：正常提交 / 异常回滚
db.dependency()      # FastAPI Depends 用生成器
db.create_all()      # 建表（只建缺失的表，不改已存在的表）
db.sync_schema()     # 轻量迁移：按 LIGHT_COLUMNS / LIGHT_INDEXES 给老库补列与索引（幂等）
db.drop_all()        # 删表
db.health()          # 连通性 + 表清单
db.describe()        # 连接串（已脱敏）+ 方言能力
```

---

## 依赖关系

- **依赖**：`core`（取配置）
- **被依赖**：`repositories`、`main.py`、少数路由（`meta` 直接读 `db` 做健康检查）
- **不要**：`domain` / `schemas` / `services` 都不应直接 import `db` 的模型去写业务逻辑，
  取数一律走仓储层

---

## 硬约束（改模型前必读）

1. **主键一律字符串**：全部用 `StrId(prefix)`（内部调 `new_id()`），不依赖自增序列。
   这样 SQLite / PostgreSQL 行为完全一致，导入导出也能保留原始 ID。

2. **金额一律整数最小单位**：字段名以 `_minor` 结尾，值 = 元 × 100。
   汇率以 `_micro` 结尾，值 = 汇率 × 1e6。
   原因：**SQLite 没有原生 DECIMAL**，用浮点会引入误差；整数在两种库上都精确。

3. **多值关系用关联表**，不存 JSON 数组，保证两种库下都能高效筛选。

4. **主键无特殊需求时用 `String(32)`**，与 `new_id()` 生成的 ID 长度匹配。

5. **模型命名约定统一**（`NAMING_CONVENTION`），保证跨库生成的约束名一致，便于将来接 Alembic。

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 加一张表 | `models.py` 定义模型 → 仓储层加 Repository。**新表不用删库**：启动时 `create_all()` 会建缺失的表 |
| 给已有表加字段 | `models.py` 加列 → **同时登记到 `engine.py` 的 `LIGHT_COLUMNS`**（启动时自动 `ALTER TABLE ADD COLUMN`，老库才不会被新列打成 `no such column`）。`LIGHT_INDEXES` 同理。删列 / 改类型仍需手工或重建库 |
| 支持新数据库 | `dialects.py` 新增 Backend 子类 + 注册 `BACKENDS` |
| 打开 SQL 日志 | `config.yaml` 里 `database.echo: true`，或 `LEDGER_DB_ECHO=1` |
