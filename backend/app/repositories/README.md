# 仓储层 · repositories

> 全项目**唯一的数据库读写入口**。上层只调这里的方法，不写 SQL、不碰 Session 细节、
> 不感知底层是哪款数据库。

---

## 职责边界

**做**
- 单表 CRUD、条件查询、计数、批量 upsert / insert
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
| `repos.py` | 11 个具体仓储（+ `TaggedRepository` 中间基类）+ `Repositories` 聚合门面 | 各资源的仓储实现 |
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
| `SettingRepository` | `settings` | 单行表读写 |
| `CurrencyRepository` | `currencies` | 含"被引用则不可删"判断 |
| `AccountGroupRepository` | `account_groups` | |
| `AccountRepository` | `accounts` | 含按类型/归档筛选、`physical()`（排除系统科目）、`system()` |
| `TagRepository` | `tags` | 含使用次数统计 |
| `PartyRepository` | `parties` | 继承 `TaggedRepository` |
| `TransactionRepository` | `transactions` | 含筛选 + 分页 + 区间汇总 + 关键字搜索；**软删除 / 回收站**：`soft_delete()`、`restore()`、`purge()`、`purge_trash()`、`trashed()`、`trashed_count()`、`scope(include_deleted=)`（默认过滤掉 `deleted_at` 非空的行） |
| `ReconciliationRepository` | `reconciliations` | |
| `InstallmentRepository` | `installments` | 继承 `TaggedRepository` |
| `JournalRepository` | `journal_entries` | 会计凭证：`clear_lines()`（清空重建）、`by_source()`、`delete_by_source()`；**读分录**：`lines_by_account()`（按科目，供汇兑损益）、`lines_with_account()`（全账，供试算平衡 / 科目余额）、`entries_with_lines()`（凭证 + 分录行，供凭证明细） |
| `FxRateRepository` | `fx_rates` | 每日中间价：`for_currency()`、`latest()`、`upsert_rate()` |
| `Repositories` | — | **聚合门面**，按属性暴露上述仓储，共享同一个 Session |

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
| 查询 | `get` · `get_or_404` · `exists` · `list`(filters/order_by/limit/offset) · `count` · `find_one` |
| 写入 | `create` · `update` · `create_or_update` · `delete` · `delete_where` · `clear` |
| 批量 | `bulk_upsert`（走方言层 upsert）· `bulk_insert` |
| 钩子 | `before_create` · `before_update` · `after_write` |

**安全约束**：`delete_where()` 不传条件会直接抛 `RepositoryError`，防误删全表。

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
