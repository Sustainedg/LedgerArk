# Alembic · 数据库版本控制

LedgerArk 的数据库结构由 **Alembic** 管理。后端启动时会**自动**把库升到最新版本，
使用者不需要执行任何命令。

---

## 日常开发：加一个字段

1. 改 `backend/app/db/models.py`（模型是唯一的真相源）。
2. 在 `backend/` 下生成迁移：

   ```bash
   alembic revision --autogenerate -m "给 transactions 加 remark 字段"
   ```

3. **打开生成的文件看一眼。** autogenerate 不会替你判断数据迁移，
   改列类型 / 改可空 / 加唯一约束这三类通常需要手写 `op.execute()`。
4. 直接重启后端即可 —— lifespan 会自动执行迁移。

> ⚠️ `alembic.ini` 里的 `sqlalchemy.url` **故意留空**。连接串由
> `app/core/config.py::Settings.build_db_url()` 提供，所以命令行迁移和后端
> 连的**一定是同一个库**。临时库用 `-x url=...`：
> `alembic upgrade head -x url=sqlite+pysqlite:///E:/tmp/x.db`

---

## 常用命令

在 `backend/` 下执行（`alembic` 也可用 `python -m alembic`）：

| 命令 | 用途 |
| --- | --- |
| `alembic current` | 现在的库处于哪个版本 |
| `alembic history --verbose` | 版本谱系 |
| `alembic upgrade head` | 升到最新（启动时自动做） |
| `alembic downgrade -1` | 回退一版 |
| `alembic upgrade head --sql` | 只生成 SQL 不执行（离线模式） |
| `alembic stamp head` | 只改版本号、不动表结构（危险，见下） |

---

## 三条必须知道的规矩

### 1. SQLite 的 ALTER 靠 `render_as_batch`

SQLite 不支持 `ALTER TABLE ... DROP COLUMN` / `RENAME COLUMN`，
所以 `alembic/env.py` 里开了 `render_as_batch=True`。
Alembic 会自动把这些操作翻译成「建新表 → 拷数据 → 换名」。

**不要因为「生成的脚本里有奇怪的一串」而手动改回去** —— 那是正常的批处理展开。
代价是**改列类型时会整表重建**（数据量大时是一次明显的长事务）。

### 2. 别让 autogenerate 建议 `DROP TABLE alembic_version`

`env.py` 的 `include_object` 已经把它排除了。你在别处看到这条建议，
说明它在某个环境里没生效，要去查而不是照做 ——
删掉版本表意味着**迁移历史归零**，之后每次启动都会从 base 重跑。

### 3. 老库是怎么被接管的

引入 Alembic 之前，本项目靠 `create_all()` + `sync_schema()` 养schema，
所以**已有的库早就和模型一致，但从来没有 `alembic_version` 表**。

`db/migrations.py` 的判据：

| 库的状态 | 动作 |
| --- | --- |
| 有 `alembic_version` | 正常 `upgrade` |
| 没有，但有 `users` 表 | 老库：**先 stamp 到 head，再 upgrade**（stamp 只写版本号，不动表） |
| 也没有 | 全新库：`upgrade`，由 baseline 建表 |

判据用 `users` 这张业务表而不是「表数 > 0」，是因为 `alembic_version`
自己也算一张表。

---

## 版本号的约定

* **baseline 固定叫 `0001`**（`alembic/versions/0001_baseline.py`）。
  它是人工基线、不是「某次模型差异的产物」，用可读的编号比哈希哈希更清楚。
  🚨 一旦有别的迁移引用了它，就**不能再改**（改了等于改历史）。
* 后续迁移沿用**四位顺序号**（`0002` / `0003` … 现在到 `0022_transaction_time.py`），
  文件名形如 `<rev>_<slug>.py`（`alembic.ini` 里用的是默认 `file_template`）。
  ⚠️ **不是** Alembic 默认的 12 位十六进制 id —— 本项目从 baseline 起一直手写顺序号，
  新增迁移请接着最后一个号往下排，别让两种风格混在 `versions/` 里。

---

## 首版baseline 是怎么生成的

用 `backend/alembic_baseline.py`（一次性脚本，已跑完，**不要重跑**）
而不是 `alembic revision --autogenerate`。

原因：后者会先「把目标库 stamp 成当前 head」，对一个空库就是建出一张
**没有版本行的 `alembic_version` 表**，随后 autogenerate 拿它当基线比对 ——
结果是 0 张表要建，生成一份 `upgrade()` 只有 `pass` 的**空迁移**，
而且命令**成功返回、不报错**。所以那个脚本直接调 Alembic 的编程接口，
对着一个全新的空库求差集。

如果你看到 `versions/` 下有多个文件、或者某个迁移的 `upgrade()` 是空的，
基本就是这个坑。

---

## 打包 / 部署注意

`backend/alembic/` 与 `backend/alembic.ini` **必须跟着代码一起发布**。
缺了会在启动时抛 `MigrationError`（提示里会写明缺哪个文件），
而 Alembic **不会**被装成自动生成的脚手架 —— 别指望 `alembic init` 能补回来。