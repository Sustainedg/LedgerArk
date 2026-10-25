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
* 后续迁移沿用**四位顺序号**（`0002` / `0003` … 现在到 `0037_api_token_encrypted.py`），
  文件名形如 `<rev>_<slug>.py`（`alembic.ini` 里用的是默认 `file_template`）。
  ⚠️ **不是** Alembic 默认的 12 位十六进制 id —— 本项目从 baseline 起一直手写顺序号，
  新增迁移请接着最后一个号往下排，别让两种风格混在 `versions/` 里。
* **当前共 37 个迁移**（2026-10-25 实测：`ls backend/alembic/versions/*.py | wc -l` = 37，
  最新一个就是 `0037_api_token_encrypted.py`）。

### 迁移清单

`0001` – `0022`（文件名即主题，按顺序排列）：

```
0001_baseline.py                    0012_installment_calibration.py
0002_asset_albums.py                0013_income_share.py
0003_asset_custom_fields.py         0014_wardrobe_album.py
0004_asset_tx_links.py              0015_wardrobe_outfit_accessories.py
0005_asset_link_rules.py            0016_wardrobe_outfit_coat.py
0006_rule_conditions.py             0017_wardrobe_photo_settings.py
0007_asset_cover.py                 0018_wardrobe_outfit_seasons.py
0008_todo_due_time_and_bark.py      0019_operation_logs.py
0009_attachment_sha256.py           0020_bark_notify_options.py
0010_installment_repay_method.py    0021_income_expense_color.py
0011_installment_day_count_basis.py 0022_transaction_time.py
```

`0023` 起（这一段的主题取自各迁移自己的文档字符串）：

| 迁移 | 主题 |
| --- | --- |
| `0023_accounting_standard.py` | `settings` 加 `accounting_standard`（会计准则：general / small_business / non_profit） |
| `0024_ledger_accounting_standard.py` | `ledgers` 加 `accounting_standard`（创建时选定、不可变更）。🚨 **本文件 docstring 声称「同时移除上一轮加在 `settings` 上的同名列」，但 `upgrade()` 里没有这一步** —— 那条声明挂了 28 天，`settings.accounting_standard` 一直存在到 **0032** 才真正删掉。这是「文档声明了、代码没做」的典型：迁移的 docstring 也要当断言看 |
| `0025_module_overrides.py` | `settings` 加 `module_overrides`（JSON，per-ledger 模块开关的**第一版**，存错了表，见 0028） |
| `0026_user_module_permissions.py` | `users` 加 `module_permissions`（JSON，管理员对每个用户的功能模块授权） |
| `0027_voucher_lines.py` | 新增 `voucher_lines` 表（企业账本借贷记账凭证的 N 借 M 贷行） |
| `0028_ledger_module_overrides.py` | 新增 `ledger_settings` 表，把 per-ledger 模块开关从用户级 `settings` 搬过来（修跨账本串台），再 DROP 旧列 |
| `0029_transaction_transfer_type.py` | `transactions` 加 `transfer_type`（internal / loan / repay / advance / reimburse / collect / prepay，NOT NULL 默认 `internal`） |
| `0030_reports_rename.py` | 报表中心化：`ai_panel` → `reports` 改名 + 去 AI 化，`settings` 上 AI 时代的 13 列收敛到 2 列（`reports_name` / `reports_panels`） |
| `0031_ledger_module_settings.py` | **模块设置搬到账本级**：`ledger_settings` 加 `module_settings`（JSON，20 个键），把 20 列从**用户级** `settings` 回填进**每个用户拥有的每一本账本**后 DROP。与 0028 同源 —— 一个用户的多本账共享同一份模块配置必然串台（「在 A 账本设的投资范围跑到 B 账本去」，且不报错） |
| `0032_drop_settings_accounting_standard.py` | **清理 `settings` 的两个残留列**：`accounting_standard`（准则镜像，`upgrade()` 把**非缺省**值回填给还是 `general` 的账本）与 `ledger_id`（`a3e21b5` 批量加列的残留，从未被读写）。删 `ledger_id` 让 `routers/ledgers.py` 的 `LEDGER_CASCADE_SKIP` 豁免名单得以清空 —— 不再是「记得维护名单」，而是名单不需要存在 |
| `0033_nav_groups.py` | 侧栏导航分组：`ledger_settings` 加 `nav_groups`（JSON，自定义菜单分组） |
| `0034_nav_to_ledger_settings.py` | 导航顺序从用户级 `settings` 搬到账本级 `ledger_settings`（`navOrder` / `sidebarCollapsed` 等） |
| `0035_theme_auto.py` | 主题自动切换：`ledger_settings` 加 `theme_auto` 相关字段 |
| `0036_user_api_token.py` | `users` 加 `api_token_hash` / `api_token_encrypted`（个人 API Token：SHA-256 哈希鉴权 + Fernet 可逆密文供明文找回） |
| `0037_api_token_encrypted.py` | API Token 密文列改用 Fernet 加密（`api_token_encrypted` 存可逆密文，`GET` 能再给出明文） |

> 📌 `0028` / `0029` 这两条**老库升级路径**有专项测试：`backend/tests/migration_0028_test.py`
> 与 `migration_0029_test.py`（smoke / multi_ledger / enterprise 全是**全新库**，
> 迁移链从头跑到 head，这两条的回填 / ADD COLUMN 分支天然空转，只有专项测试走得到）。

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