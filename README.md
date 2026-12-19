<div align="center">

# 🧮 LedgerArk

**多币种 · 复式记账 · 自托管的个人财务系统**

用复式记账做地基，把「钱到底去哪了」这件事算得明明白白。

<br>

| 🐍 后端 | ⚡ 前端 | 🗄️ 数据库 | 🧪 测试 |
| :---: | :---: | :---: | :---: |
| FastAPI + SQLAlchemy 2.0 | 原生 ESM · 零构建 · 144 模块 | SQLite ⇄ PostgreSQL | 后端 1305 + 前端 530 断言 |

<br>

[快速开始](#-快速开始) · [架构一图流](#-架构一图流) · [功能一览](#-功能一览) · [文档](#-文档索引)

</div>

---

## 这是什么

一个自己用的记账本。和 Excel 的区别是它用**复式记账**——每笔钱记两遍（借与贷必然相等），所以账目天然自洽，不会出现「总额对不上但不知道哪里错了」。

账本里不只有现金：股票、基金、债券都按**标的**来管，账户持有的是「标的的数量」，货币只是「价格为 1 的那种标的」。

<details>
<summary><b>为什么值得用复式记账？</b></summary>

因为余额不是存下来的数字，而是**由分录反推**出来的。这意味着：

- 你的账不可能「记了一笔但余额没变」；
- 试算平衡（借方合计 = 贷方合计）是天然的体检工具，一有不平立刻知道；
- 净资产的变化能拆解成 `收入 − 支出 + 汇兑损益`，每一项都对得上。

代价是写操作后要**全量重算**分录。本项目选择了这个代价——正确性优先。

</details>

---

## 🚀 快速开始

```bash
# 1. 安装依赖
cd backend
pip install -r requirements.txt

# 2. 启动（默认读 config.yaml）
python run.py --reload
```

然后打开：

| 地址 | 是什么 |
| --- | --- |
| <http://127.0.0.1:8000/> | 前端页面（后端同源托管） |
| <http://127.0.0.1:8000/docs> | 交互式接口文档（Swagger） |

首次启动会自动跑 Alembic 迁移（建表 / 把老库升到最新版本）、播种基础科目与目录，开箱即用。默认用 SQLite（`data/ledger.db`，已开 WAL），**不需要额外装数据库**。

<details>
<summary><b>换成 PostgreSQL</b></summary>

改 `config/config.yaml` 的 `database.driver: postgresql`，或直接用环境变量接管：

```bash
LEDGER_DB_DRIVER=postgresql LEDGER_DB_URL="postgresql+psycopg://user:pass@127.0.0.1:5432/ledger" python run.py
```

⚠️ 驱动切换后**必须重启后端**才生效；若用环境变量指定了连接串，设置页会禁用切换按钮并说明原因。

</details>

---

## 🐳 Docker 部署（不用装 Python，复制粘贴即可）

> 这一节写给**完全没碰过 Docker**的人。全程只需要 3 条命令，不用装 Python、不用装数据库。
> 已经会用 Python 的话，上面那节「快速开始」更轻量。

### 第 1 步：装 Docker

只需要装一样东西：**Docker Desktop**（Windows / macOS）或 **Docker Engine + compose 插件**（Linux）。
装完打开终端，敲下面这条，**能打印出版本号**就说明好了：

```bash
docker compose version
```

### 第 2 步：一条命令启动

先「cd」进**项目的根目录**（就是能看到「backend」「frontend」「deploy」这几个文件夹的那一层），
然后执行：

```bash
docker compose -f deploy/docker-compose.yml up -d --build
```

第一次会花几分钟（下基础镜像 + 装 Python 依赖）。看到类似
`Container ledgerark  Started` 的字样就成了，命令会立刻返回（`-d` 是后台运行的意思）。

### 第 3 步：打开账本

浏览器访问：

| 地址 | 是什么 |
| --- | --- |
| <http://127.0.0.1:8000/> | 账本界面（第一次会让你**注册**） |
| <http://127.0.0.1:8000/docs> | 接口文档（一般用不到） |

> 💡 **第一个注册的账号会自动成为管理员**，不用单独设。

### 先回答一个高频疑问：先「docker build」再 compose 是不是更方便？

**结论：用 compose 就不用单独 build。** 上面那条命令里的 `--build` 已经把镜像构建好了。

三个命令的分工：

| 命令 | 它干了什么 | 什么时候用 |
| --- | --- | --- |
| `docker build` | **只**生成镜像（一个只读模板），**不**启动、**不**保留数据 | 想手动控制每一步；要把镜像分发出去 |
| `docker run` | 拿镜像起容器，但端口 / 数据卷 / 重启策略都得手写一长串参数 | 一次性临时试用 |
| `docker compose up -d --build` | **构建 + 起容器 + 挂数据卷 + 配端口 + 开机自启**，全部写在一个文件里 | 👈 **日常部署，推荐** |

一句话：`docker build` 是「做菜」，`docker compose` 是「照着菜单端上桌，连碗放哪都记好了」。
**先 build 再用 compose 也完全可以**（compose 会复用已有镜像），只是分两步没必要 ——
所以对你来说，记住上面「第 2 步」那一条命令就够了。

### ⭐ 数据存在哪（**最重要的一节，决定你会不会丢账本**）

删掉容器**不会**丢数据，因为数据放在**数据卷（volume）**里，不是放在容器里。
本项目只有两个卷：

| 卷名（宿主机上的名字） | 容器里的位置 | 装的是什么 | 丢了会怎样 |
| --- | --- | --- | --- |
| `ledgerark-data` | `/app/data` | **账本数据库** + 附件 + 头像 + 备份 | 🔴 **账目全丢** |
| `ledgerark-config` | `/app/config` | `config.yaml`（含登录密钥） | 🟡 账还在，但要重配；密钥变了所有人都得重新登录 |

`ledgerark-data` 这个卷里面长这样（下面是**容器内**的路径）：

```text
/app/data/
├── ledger.db             ← 你的账本（SQLite 数据库），最要命的就是它
├── ledger.db-wal         ← 上面那个库的配套文件，别单独删
├── ledger.db-shm
├── attachments/          ← 你上传的附件
├── avatars/              ← 用户头像
├── attachments-cache/    ← 🔵 纯缓存，删掉只是下次预览变慢，不丢数据
└── backups/              ← 「一键更新」等功能自动留的库快照
```

#### 那这些卷对应到宿主机的哪个文件夹？

- **Linux**：通常在 `/var/lib/docker/volumes/ledgerark-data/_data`
- **Windows / macOS（Docker Desktop）**：卷在 Docker 自己的虚拟机里，**用文件管理器是看不到的**
- 想看准确位置，任何系统都用这条：

```bash
docker volume inspect ledgerark-data --format '{{ .Mountpoint }}'
```

> 📌 卷名之所以固定叫 `ledgerark-data`，是因为 compose 文件里写死了 `name:`（默认会带一层目录名前缀，难记且换目录就变）。固定名字之后，备份和迁移脚本才能写死它。

#### 备份与恢复（两条命令）

```bash
# 备份：把整个数据卷打成一个压缩包放到当前目录
docker run --rm -v ledgerark-data:/data -v "$PWD":/backup alpine \
  tar czf /backup/ledgerark-data-$(date +%Y%m%d).tar.gz -C /data .

# 恢复：先停服务，再解回去，最后重新启动
docker compose -f deploy/docker-compose.yml down
docker run --rm -v ledgerark-data:/data -v "$PWD":/backup alpine \
  tar xzf /backup/ledgerark-data-20261026.tar.gz -C /data
docker compose -f deploy/docker-compose.yml up -d
```

#### 想直接在项目目录里看到账本文件？（改用「绑定挂载」）

默认用的是**命名卷**（名字好记、不用管权限，最不容易出错）。
如果你更习惯在项目目录里直接看到 `data/ledger.db`，可以把 compose 里的 volumes 换成：

```yaml
    volumes:
      - ../data:/app/data        # 路径是相对 deploy/ 目录写的
      - ../config:/app/config
```

⚠️ 换成绑定挂载后**必须处理权限**：容器里以 uid **10001** 运行，宿主机目录要给它写权限，
否则一启动就是 `Permission denied`。**回到项目根目录**执行（不是 deploy/）：

```bash
cd <项目根目录>          # 能看到 data/ config/ 的那一层
sudo chown -R 10001:10001 ./data ./config
```

> 小白建议：**先用默认的命名卷**。等真想手动翻文件了，再换绑定挂载。

### 常用命令（会这 5 条就够）

```bash
# 看有没有在跑：STATUS 显示 healthy 就正常
docker compose -f deploy/docker-compose.yml ps

# 看日志（出问题第一个看这里）
docker compose -f deploy/docker-compose.yml logs -f

# 停掉（数据卷保留，随时能再起来）
docker compose -f deploy/docker-compose.yml down

# 升级到新版本：应用内「设置 → 系统设置 → 系统信息 → 检查更新 / 一键更新」
# （走 GitHub Release，旧版本保留可回滚，见 deploy/README.md「更新机制」）
# 也可以拉代码后重建镜像（含系统包 / Dockerfile 变更时）
git pull
docker compose -f deploy/docker-compose.yml up -d --build

# ⚠️⚠️ 连数据一起删（会清空账本！除非你确认已备份）
docker compose -f deploy/docker-compose.yml down -v
```

### 三个最容易踩的坑

1. **一定要在项目根目录执行命令**。compose 文件里的构建上下文指向仓库根，镜像要同时拿到
   `backend/` 和 `frontend/`。跑到别处执行会报找不到上下文。
2. **不要给它加多副本 / 多进程**。定时任务（定期交易、待办扫描）跑在**进程内**，多开会把
   定期交易**重复记好几遍**。镜像里已经固定单进程，别加 `--workers`。
3. **要挂公网就自己加一层 HTTPS 反代**。容器默认只监听宿主机的 `127.0.0.1`；
   用「http://公网域名」打开时，浏览器的离线缓存（Service Worker）会**一声不响地失效**。
   完整步骤见 [deploy/README.md](deploy/README.md) —— 里面有现成的 nginx 配置。

> 📌 如实说明：本仓库所在的开发环境**没有 docker**，所以镜像**未经真实构建验证**；
> 但等价的宿主机布局已经实测跑通（建库 + 迁移到最新版 + 首页/静态资源 200 + 重启后数据仍在）。
> 构建时若报错，优先检查：基础镜像能否拉取、pip 源是否可达、绑定挂载的目录属主。


---

## 🏗️ 架构一图流

```
┌────────────────────────────────────────────────────────────────┐
│  浏览器                                                          │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │  前端  frontend/      原生 ESM · 零构建 · 144 个模块         │  │
│  │  app → registry/actions → views → forms → ui → core        │  │
│  │  ↓ 只负责画，不负责算                                       │  │
│  └──────────────────────────────────────────────────────────┘  │
└──────────────────────────────┬─────────────────────────────────┘
                               │  HTTP  /api/**   JSON · camelCase
┌──────────────────────────────▼─────────────────────────────────┐
│  后端  backend/     FastAPI                                      │
│  routers → services → domain → repositories → db                 │
│  modules/personal/ → services → domain（个人记账专属功能）        │
│  ︙ 横切：core（配置）· schemas（契约）                           │
│  ↓ 业务规则只在这里，前端一个公式都不写                           │
└──────────────────────────────┬─────────────────────────────────┘
                               │  SQLAlchemy 2.0
┌──────────────────────────────▼─────────────────────────────────┐
│  数据库   SQLite（默认 · WAL）  ⇄  PostgreSQL                     │
└────────────────────────────────────────────────────────────────┘
```

> 📊 想看**带解释的可视化版本**（含名词速查、一次点击的完整旅程、「我该改哪里」速查表）：打开 **[`前后端架构图.html`](docs/架构/前后端架构图.html)** —— 为零基础同学写的，浏览器直接打开即可。

三条贯穿全局的纪律：

| 纪律 | 含义 |
| --- | --- |
| **业务逻辑只在后端** | 前端只渲染 + 必填校验 + 格式化。余额、周期、统计全在后端算好下发。 |
| **单向依赖** | 只能上层调用下层，下层不许反向依赖。成环会导致前端启动白屏。 |
| **唯一出口** | 汇率、余额、取价、日期解析各只有一处实现。散落复制必然口径漂移。 |

---

## ✨ 功能一览

| | 功能 | 说明 |
| :---: | --- | --- |
| 💱 | **多币种记账** | 分录按交易日汇率冻结，净资产按当前价重估，汇兑损益自动计算 |
| 📒 | **复式记账** | 每笔交易派生借贷分录，余额由分录反推；试算平衡随时可查 |
| 🧑💼 | **企业记账（借贷凭证）** | 企业 / 团队账本的「记一笔」：手工借贷凭证（借必等于贷，按本位币校验），凭证头 = 一条 `type=voucher` 流水、行在 `lines` 子表；个人账本记凭证返回 400 |
| 📈 | **统一标的与持仓** | 股票 / 基金 / 债券 / 期货统一管理；成本结转支持加权平均与 FIFO |
| 🧾 | **分期付款** | 分期计划自动生成，按期入账 |
| 📉 | **折旧** | 资产成本分摊：按期计提，净值 = 原值 − 累计折旧 |
| 🔍 | **对账** | 与银行账单逐笔勾对，支持差额调整 |
| 📊 | **统计分析** | 收支趋势、分类占比、净资产曲线由总览 / 投资页承接；后端 `/api/stats` 聚合接口保留（**独立的「统计」页 2026-10-14 整页下线**，老地址 `#/stats` 落到总览） |
| 🔒 | **月末结账** | 封存账期防止回溯修改，损益自动结转 |
| 📊 | **报表中心** | 多面板 BI 报表（2026-10-20 由「分析报表」ai_panel 更名并去 AI 化）：手动创建图表 / 指标 / 表格组件，拖拽缩放排版，Chart.js 渲染，可关停模块 |
| 🧮 | **财务报表** | 资产负债表（资产 = 负债 + 权益）与利润表（收入 − 支出 = 净利润）：只读不写，余额与估值一律回后端取；资产按市值、备抵科目作减项、未实现损益单列。**系统级模块**（不可禁用），**仅企业 / 团队账本可见** |
| 💳 | **负债管理** | 「我欠谁多少钱」：把经过负债科目的往来转账（借款 / 还款 / 垫付 / 报销 / 收款 / 预付）按交易对象归组为 `借入合计 − 已还合计 = 当前欠款`；**仅个人账本渲染**，读核心流水、不是可关停模块 |
| 📑 | **凭证明细 / 试算平衡** | 两个独立只读页面（2026-10-17 从设置页标签提升为左侧一级菜单）：逐张凭证 / 分录明细 + 全账借贷合计与余额试算；回收站从凭证明细页进入（`hidden`，不进菜单） |
| 🔁 | **定期交易** | 按周期自动生成流水（房租 / 通勤 / 工资）：排期引擎 + APScheduler 调度，可关停模块 |
| 💰 | **收入分摊** | 一次性收款按期摊销确认收入：收款挂「合同负债」、每期自动生成摊销凭证（借合同负债 / 贷收入），支持提前终止 + 可选退款，可关停模块 |
| ✅ | **待办与提醒** | 手动任务 + 三类规则自动派生（余额阈值 / 频次越线 / 到期实体）+ 站内信，可关停模块 |
| ☁️ | **存储与附件** | 对象存储适配层（WebDAV / 本地）：附件经后端中转按 `storage.engine` 分派落盘或 PUT 到网盘 + WebDAV 云盘文件浏览器（菜单名现为「附件存储」，路由仍是 `#/clouddrive`） |
| 👔 | **电子衣柜** | 槽位五分（上装 / 下装 / 外套 / 鞋子 / 配饰）+ 自建类型目录 + 四季标签（春 / 夏 / 秋 / 冬）+ 搭配与照片统一规格（相册模型），照片存存储的「电子衣柜」目录；**与账本数据三重脱钩**，可关停模块 |
| 🧰 | **资产管理** | 家当登记（房产 / 汽车 / 数码…）+ 可自定义分类目录与附件相册 + **只读**关联流水与关联规则 + 回收站；附件存存储的「资产管理」目录；**从不写账本**（只记购入价、不做估值折旧），可关停模块 |
| 👥 | **多用户与登录** | JWT 认证 + `user_id` 行级隔离，per-user 播种 |
| 🗂️ | **多账本** | 账本 CRUD / 归档 / 级联删除 + 成员分享，所有 per-ledger 数据按 `ledger_id` 隔离 |
| 🔌 | **MCP 接入** | 让 MCP 客户端用**同一套用户凭证**读账本：端点 `{站点}/api/mcp`（Streamable HTTP，后端自身提供），`Authorization: Bearer` 既接受 `lat_` 个人 API Token 也接受登录 JWT，`X-Ledger-Id` 选账本（缺省默认账本 / 越权 403）；**工具面以 `/api/mcp` 的 `tools/list` 为唯一真相源**。入口：「设置 · 用户」生成 Token → 左侧菜单底部 **「MCP 配置」**（`#/mcp`）按客户端复制片段 —— **DeepSeek Harness / Claude Code / Cursor / VS Code / Codex CLI / Gemini CLI** 直接可用（已实测协议线：现代 `2026-07-28` 与 `2025-11-25`~`2024-11-05` 四个旧版本都能握手），仅支持 stdio 的客户端（如 Claude Desktop）用 `npx mcp-remote` 桥接。详见 [`docs/核心/MCP 接入.md`](<docs/核心/MCP 接入.md>) |
| 🧭 | **版本与迁移** | **Alembic** 版本控制（`backend/alembic/`）+ 系统版本号（设置 → 系统设置，版本真相源 `app/core/version.py`） |
| 🎨 | **主题与外观** | 多套主题、壁纸、玻璃拟态与收支颜色（绿收红支 / 红收绿支），可自定义 |
| 📱 | **装到桌面（PWA）** | standalone 窗口 + 离线可打开外壳；**数据始终实时读后端**（离线只是能开，不能记账） |

侧栏 **18 个固定一级菜单**（总览 / 账户管理 / 证券投资 / 流水明细 / 汇兑损益 / **负债管理** /
分期交易 / **资产折旧 / 定期交易 / 待办提醒 / 收入分摊 / 附件存储 / 电子衣柜 / 资产管理** /
操作日志 / **凭证明细 / 试算平衡 / 财务报表**）
+ **报表中心**（侧栏入口由 `registry.js` 按面板**动态生成**，不在固定菜单里）
+ 底部独立一组「设置」
（菜单名逐字取自 `frontend/js/core/catalog.js` 的 `VIEWS`：`VIEWS` 共 **27 项** = 18 项固定菜单
+ 3 项底部（API 测试 / MCP 配置 / 设置）+ 6 项 `hidden`（对账 / 账户详情 / 版本历史 / 报表中心 / 回收站 / AI 全屏聊天页）；固定菜单还会**按账本类型过滤** —— 负债管理 / 电子衣柜仅个人账本，
收入分摊 / 财务报表仅企业账本，所以个人账本实际渲染 **16 个固定项 + 报表中心 1 项 = 17 项**。
拖动菜单项即可自定义顺序，顺序存在设置里的 `navOrder`；侧栏可折叠，折叠状态存 `sidebarCollapsed`），设置页 **8 个标签**。
> 「证券投资」取代了原来的「持仓」页：按**设置里选中的分组**圈定范围，
> 内含 持仓数据 / 现金 / 投资分析 / 收益率统计 / 年度分析 / 已实现损益 / 待实现损益 七个子标签。
> **可关停模块共 10 个**：「证券投资」「分期交易」「资产折旧」「定期交易」「收入分摊」「报表中心」「待办提醒」「电子衣柜」「资产管理」「AI 助手」都是**可关停模块**（设置页「模块管理」热切换，
> 或改 `config.yaml` 的 `modules:` 段），关停时四道闸同时落。
> 「财务报表」是**系统级模块**（`config.py` 里标 `system: true`）—— **不可禁用**、始终启用，且仅企业 / 团队账本可见。
> **「统计」页已于 2026-10-14 整页下线**（内容与总览 / 投资页重合），老地址 `#/stats` 由 `VIEW_ALIASES` 落到总览。
> 「凭证明细」「试算平衡」2026-10-17 从设置页标签提升为**左侧一级菜单**（老地址 `#/settings/journal` / `#/settings/trash` 会重定向）。
> 投资设置支持**涨跌颜色**切换（红涨/绿涨，适配中外市场惯例）。

---

## 📁 目录结构

```
LedgerArk/
├── backend/                后端服务（FastAPI）
│   ├── app/
│   │   ├── main.py         装配根：Alembic 升库 → 播种 → 挂路由
│   │   ├── routers/        HTTP 边界        → 180 路径 / 261 操作
│   │   ├── services/       业务逻辑（规则只在这）
│   │   ├── domain/         纯函数（不碰数据库，可独立单测）
│   │   ├── repositories/   数据访问 + 软删除过滤
│   │   ├── db/             引擎 · 方言 · ORM 模型（建表与迁移已移交 `migrations.py`）
│   │   ├── core/           配置与依赖注入
│   │   ├── schemas/        接口契约（统一 camelCase）
│   │   └── modules/        功能模块层（13 个模块 = 2 常驻 + 10 可关停 + 1 系统级，见 docs/模块/）
│   │       ├── personal/   个人记账（对账 / 统计 / 分类树）—— **常驻**
│   │       ├── enterprise/ 企业记账（借贷记账凭证 / 企业科目表播种）—— **常驻**（仅企业账本）
│   │       ├── investment/ 投资（可关停）
│   │       ├── installment/  分期（可关停；专属写操作）
│   │       ├── depreciation/ 折旧（可关停；同上）
│   │       ├── recurring/   定期交易（可关停；排期 + 调度器）
│   │       ├── income_share/ 收入分摊（可关停；收款挂合同负债，按期摊销确认收入）
│   │       ├── reports/   报表中心（可关停）
│   │       ├── todo/       待办与提醒（可关停；任务状态机 + 规则引擎 + 站内信）
│   │       ├── wardrobe/   电子衣柜（可关停；衣物 + 季节标签，**与账本脱钩**）
│   │       ├── assets/     资产管理（可关停；家当登记 + 可自定义分类，**与账本脱钩**）
│   │       ├── ai_assistant/ AI 助手（可关停；会话管理 + SSE 流式聊天 + 多框架接入）
│   │       └── financial_statements/ 财务报表（**系统级**：资产负债 + 利润表 + 现金流量表，只读，仅企业账本，不可禁用）
│   ├── alembic.ini         Alembic 配置（`script_location` 指向 alembic/）
│   ├── alembic/            数据库版本控制：env.py · versions/ · README.md（**必须随代码一起发布**）
│   ├── alembic_baseline.py  基线快照（老库盖章用，见 alembic/README.md）
│   ├── requirements.txt
│   ├── setup.cfg           import-linter 依赖契约（`lint-imports` 在此目录跑）
│   ├── run.py              启动脚本
│   └── tests/              接口级冒烟测试（1305 断言）+ 文档计数守卫
├── frontend/               前端（零构建，原生 ESM）
│   ├── index.html
│   ├── manifest.webmanifest  PWA 清单（装到桌面的声明）
│   ├── sw.js                Service Worker：离线外壳缓存策略
│   ├── icons/               图标源 SVG + 光栅化脚本 + 四个尺寸 PNG
│   ├── css/
│   ├── js/                 144 个模块（core / ui / views / forms / actions），按层依赖
│   │   ├── app.js          入口（405 行）
│   │   ├── actions.js      动作表（159 条）· 按域拆在 actions/ 子目录
│   │   └── registry.js     视图注册表
│   └── tests/              渲染冒烟测试（无头浏览器，530 项）
├── frontend-mobile/        移动端（Vue 3 + Vite + Vant，独立全前端，见 frontend-mobile/ai编码规范.md）
│   ├── src/                视图 / 组件 / 路由（页面级组件化）
│   ├── tests/              移动端 e2e
│   └── ai编码规范.md        移动端专属的 AI 编码守则（与 docs/规范/ai编码规范.md 分开）
├── config/                 配置（跑的东西与配的东西分开）
│   ├── config.yaml         本机真实值（可被环境变量覆盖；含凭据，不入库）
│   └── config.example.yaml 模板（入库；新部署复制它）
├── data/                   数据文件（SQLite 账本 + 附件 + 头像 + 附件读缓存，不入库）
│   ├── ledger.db
│   ├── attachments/        本地存储引擎的附件落盘目录
│   ├── attachments-cache/  后端附件读缓存（P1 落盘的运行期目录；纯派生数据，可整个删掉）
│   └── avatars/
├── deploy/                 部署样例（nginx 反代配置 + 上线手册 + Docker，见 deploy/README.md）
│   ├── nginx.conf          裸机形态：HTTPS + HTTP/2 反代
│   ├── Dockerfile          容器镜像（单进程：API + 前端静态资源同源托管）
│   ├── docker-compose.yml  容器编排（两个固定名数据卷 + 健康检查）
│   ├── entrypoint.sh       容器入口：首次启动生成 config.yaml（含随机 JWT 密钥）
│   └── README.md
├── .dockerignore           构建上下文过滤（挡掉 .git / 真实账本 data/ / 测试 / 文档）
├── docs/                   文档中心（索引见 docs/README.md）
│   ├── README.md           总索引
│   ├── 架构/                架构设计 + 可视化架构图 + 系统架构
│   ├── 核心/                领域模型与账务规则
│   ├── 模块/                各功能模块细则
│   ├── 规范/                编码规范 + AI 编码代理守则
│   ├── 需求/                PRD（业务要做什么）
│   ├── 拆解/                交付拆解（怎么落地）
│   └── 评估/                可行性 / 方案评估（带写作日期，不承诺与代码一致）
└── run_server.sh            自重启启动包装脚本（**本地脚本，`.gitignore` 排除、不随仓库分发**）
```

> 根目录只有七个区：**`backend/` 后端 · `frontend/` 桌面前端 · `frontend-mobile/` 移动端 ·
> `data/` 数据 · `config/` 配置 · `deploy/` 部署样例 · `docs/` 文档**。配置独立成目录后，`backend/` 里只剩代码与测试。
> 根目录**只留一份文档**（本文件），其余文档全在 `docs/` 下按层归位。
> （另有 `run_server.sh` 一个本地启动包装脚本，被 `.gitignore` 排除。）
> 📌 **`docs/待开发/`** 放**未实施的设计稿**（当前：`ai-assistant/` —— 移动端 AI 记账搭子
> 20 款界面 demo，纯静态、不接后端）；约定见 [`docs/README.md`](docs/README.md) 的「待开发」一节。

---

## 🛠️ 技术栈

| 层 | 选型 | 备注 |
| --- | --- | --- |
| 后端框架 | FastAPI | 自带 OpenAPI 文档 |
| ORM | SQLAlchemy 2.0 | 声明式模型 |
| 校验 | Pydantic 2.x | `to_camel` 统一字段命名 |
| 数据库 | SQLite / PostgreSQL | 方言门面屏蔽差异，切换只改配置 |
| 前端 | 原生 ES Module | **没有** webpack / Vite，浏览器直接跑 |
| 运行环境 | Python 3.11+（本仓当前实测 3.11.2；3.13 亦可运行） | 依赖见 `backend/requirements.txt` |

前端不引入构建工具是刻意的选择：改完刷新即生效，没有编译等待。唯一副作用是**不能**用 `file://` 直接打开 `index.html`（ESM 会触发 CORS），必须经 HTTP 访问。

---

## 🧪 测试

两端都有自动化冒烟，**改完代码建议都跑一遍**。

```bash
# 后端：自起临时实例（临时库 + 随机端口），跑完自动删掉，碰不到 data/ledger.db
cd backend
python tests/smoke_test.py                               # 预期：通过 1305 项 / 失败 0 项

# 前端：无头 Chrome 真跑一遍界面（同样自起临时后端）
python frontend/tests/e2e_test.py                        # 预期：通过 530 项 / 失败 0 项
```

⚠️ 后端冒烟脚本末尾会 `clear` + `purge`（**不可逆**），所以它**默认自起临时实例**。
只有显式附加（`--base`）时才会去动别人的服务，那时它会先读 `/api/db/info` 验库：
不是临时库就**直接退出、一个断言都不跑**。

> 🚨 **别再用「`cp config.yaml` 到临时目录再起服务」那套老流程 —— 会毁数据。**
> `LEDGER_CONFIG_PATH` 只换**配置文件的位置**，而 `sqlite.path` 仍按 `BACKEND_DIR` 解析
> （拼出来的永远是仓库根的 `data/ledger.db`）。不手工改那一行，你以为在测临时库，
> 实际连的是真实账本，而脚本末尾会真的清库。现在这些都由脚本自己做。
> 完整机制见 [backend/tests/README.md](backend/tests/README.md)。

> **冒烟总数随「起服务的方式」变**：默认自起 = **1305**（2026-10-20 实测）；
> 附加到一个用 `LEDGER_DB_URL` 起的服务时会少 §16「切换驱动真写盘」整段与 §17 的两条
> （`envLock` 接管时配置文件改不动，必须跳过）—— 历史对照是 **1237 / 1221**（差 16），
> **本轮未复核附加模式**，请以自己实际跑出来的数字为准。
> 两种都是「全绿」，数字不同是**跑法**不同，不是回归。

> 🪟 **Windows**：临时目录由脚本自己 `tempfile.mkdtemp()` 创建，**不需要手工指定路径**。
> 早先那条「目录名必须带小写 `tmp`」的要求已废弃 —— 那是脚本自己的保护判据写脆了
> （系统临时目录是 `...\Temp\...`，`temp` 里并没有 `tmp`），详见
> [backend/tests/README.md](backend/tests/README.md)。
> 前端测试不需要额外配置 —— Chrome 自动定位，探测失败时才需要设 `CHROME_PATH`。

**删除路径已覆盖**：§18「批量删除与回收站」跑全链路（软删 → 回收站可见 → 恢复 →
按筛选整批删 → 彻底删 → 清空），§14 另有一条「**清空账本要连回收站一起清**」的回归断言。
此前这里写着「未覆盖」，已收口。

**报表中心取数已覆盖**：§19 逐个跑过 7 个 `metric` 与 12 个 `data_source`，并用两条
「与 KPI 对齐」的恒等式把口径锁死 —— 净资产趋势取的是**存量**（不是月净收支流量）、
资产构成之和等于 KPI 总资产（负债不混入），再加两条「非法入参走 200 + `ok=false`
而不是 500」。同一节还覆盖了 `PUT|DELETE /api/reports/panels/{id}/layout` 的双布局分盘
（手机保存 / 清空都**不碰桌面布局**）。⚠️ 仍未覆盖的只剩**面板 CRUD** ——
`POST /api/reports/panels`、`PUT|DELETE /api/reports/panels/{id}`、
`PUT /api/reports/panels/{id}/time_range`；`/chat` 端点已随 2026-10-20 去 AI 化
**删除**，不再是待覆盖项。

---

## ⚙️ 配置

配置优先级：**环境变量 > `config/config.yaml` > 代码默认值**

| 环境变量 | 作用 |
| --- | --- |
| `LEDGER_DB_URL` | 完整连接串（优先级最高，会接管驱动选择） |
| `LEDGER_DB_DRIVER` | 仅切换驱动（`sqlite` / `postgresql`） |
| `LEDGER_HOST` / `LEDGER_PORT` | 监听地址与端口 |
| `LEDGER_CONFIG_PATH` | 指定另一个配置文件（多套部署各用各的） |
| `LEDGER_DB_ECHO` | 打开 SQLAlchemy 的 SQL 回显（等价于配置文件里的 `database.echo`，排查用） |
| `LEDGER_MODULES_<NAME>` | **逐个模块**覆盖 `config.yaml` 的 `modules:` 段（`<NAME>` 取 `config.py::MODULES` 的 id 大写，如 `LEDGER_MODULES_INVESTMENT=false`）；旧别名 `LEDGER_MODULES_AI_PANEL` 兼容 —— 没写 `LEDGER_MODULES_REPORTS` 时按它取值 |

---

## 📚 文档索引

| 文档 | 内容 |
| --- | --- |
| **[`前后端架构图.html`](docs/架构/前后端架构图.html)** | 可视化架构图，**新手友好版**（含名词速查与「我该改哪里」） |
| **[`docs/README.md`](docs/README.md)** | 文档总索引（doc 分类见下） |
| `docs/架构/后端架构.md` | 后端架构总览 |
| `docs/架构/模块化架构.md` | 三层模块化拆分（核心层 / 个人模块层 / 未来扩展层） |
| `docs/架构/前端架构.md` | 前端分层架构 |
| `docs/架构/system-architecture.md` | **系统架构**：增量重算基线 + 月末结账 §13 + 系统架构查看页 §14 + UI 架构基线 §15 |
| `docs/规范/coding-standards.md` | **编码规范（工程级法则）**：分层、DRY、契约、事务、禁止清单 |
| `docs/规范/ai编码规范.md` | 面向 AI 编码代理的仓库级守则：机器护栏与事故清单 |
| `docs/需求/prd.md` | **PRD（当前生效）**：业务需求口径 |
| `docs/拆解/增量重算任务拆解.md` / `docs/拆解/月末结账任务拆解.md` / `docs/拆解/系统架构查看页任务拆解.md` | **交付拆解**：任务依赖顺序 + 可验证完成标准 |
| `docs/架构/system-architecture.md` §14 / `docs/拆解/系统架构查看页任务拆解.md` | 设置「系统架构」只读页：同源读取 / 安全边界 / API 契约 / 入口路由 / 移动端 / 部署；实现与验收见 NIH-242 |
| `docs/核心/README.md` | 核心层总览：与模块层的边界、判据唯一出口清单 |
| `docs/核心/PWA 与离线策略.md` | **PWA**：应用清单 / Service Worker 缓存纪律 / 图标生成 / 离线边界 |
| `docs/核心/标的与持仓模型.md` | 统一标的 / 持仓模型 |
| `docs/核心/分类与账户统一模型.md` | 分类 = 账户（5 类科目） |
| `docs/核心/多用户.md` | **多用户功能**：JWT 认证 + `user_id` 行级隔离 + per-user 播种 |
| `docs/核心/多账本与企业级用户体系设计.md` | **多账本体系**：账本 / 组织 / 成员模型与 `ledger_id` 隔离边界 |
| `docs/核心/操作日志.md` | **操作日志（审计）**：谁动了哪一条数据 —— 中间件自动留痕、动作 × 资源词汇表、日志表两个「刻意不」、**日志页只看当前账本**、已知边界 |
| `docs/核心/核心账务系统.md` | **核心账务系统**：三套缩放、复式记账引擎、余额与价值的两个口径、成本结转、月末结账 |
| `docs/核心/MCP 接入.md` | **MCP 接入**：端点 `/api/mcp`（Streamable HTTP，后端自身提供）+ 同一套 Bearer 凭证（`lat_` 个人 API Token / 登录 JWT）、`X-Ledger-Id` 账本边界（缺省默认账本 / 越权 403）、**各客户端接入片段**（DeepSeek Harness / Claude Code / Cursor / VS Code / Codex CLI / Gemini CLI / Claude Desktop 桥接 / 通用 `mcp-remote`）、协议兼容面（现代线 + 四个旧版本 + `Accept` 门槛）、经反向代理部署的注意事项、工具面以 `tools/list` 为唯一真相源、撤销 Token 即断开、**写工具只有一个**（`create_transaction`）、MCP 调用**不进操作日志** |
| `docs/核心/记一笔附件功能设计.md` | 附件机制设计（方案 A 后端中转；含已随 Cloudreve 移除的历史设计） |
| `docs/核心/Cloudreve网盘API集成.md` | Cloudreve v4 接口契约（**历史存档**：适配器已于 2026-10-08 移除） |
| `docs/核心/WebDAV协议集成与附件内容去重.md` | **WebDAV 协议适配**（PUT / PROPFIND / MOVE / MKCOL / DELETE、Basic Auth、file_key 相对路径、预览流式代理、云盘管理页）+ **附件内容去重**（SHA-256 内容寻址、存量回填） |
| `docs/评估/前端引入Vue可行性分析.md` | 要不要从原生 ESM 换成 Vue（**可行性评估**；§一现状盘点带写作日期，会随代码变旧） |
| `docs/评估/后端引入全局缓存机制可行性分析.md` | 后端要不要引入全局缓存层（**可行性评估**） |
| `docs/评估/图片缓存与本地同步方案评估.md` | 附件图片三层缓存 + 本地同步（**已分 P0–P2 落地**，本份是当时的设计评估） |
| `docs/评估/AI能力分层重构方案评估.md` | 把 AI 能力下沉到核心层（**方案评估，未实施**） |
| `docs/评估/AI能力下沉核心层可行性分析.md` | 上一条的前置可行性分析（**未实施**） |
| `docs/待开发/ai-assistant/README.md` | **AI 记账搭子 · 移动端主界面 20 款设计稿**（会动的小动物 + 记账/聊天，**未实施**：纯静态 demo，不接后端，用于给 `frontend-mobile/` 选型） |
| `docs/模块/README.md` | 模块层总览：13 个模块清单（2 常驻 + 10 可关停 + 1 系统级）、关系图、三条硬约束、关停四道闸、接口口径对照 |
| `docs/模块/个人记账模块.md` | 个人记账（常驻）：分类树、统计聚合、账单周期对账、读模型 |
| `docs/模块/投资模块.md` | 投资模块：范围解析、资金流分类表、**三种收益率的算法**（三法公式 / xirr 两个防御分支 / TWR）、读模型与前端 |
| `docs/模块/分期模块.md` | 分期模块：三个专属写操作、排期算法与尾期兜底 |
| `docs/模块/折旧模块.md` | 折旧模块：与分期的唯一差别在记账腿（备抵科目） |
| `docs/模块/定期交易模块.md` | 定期交易：排期引擎抽象 + APScheduler 调度 + 状态机 |
| `docs/模块/待办提醒模块.md` | **待办与提醒模块**（`todo`）：任务状态机 + 规则引擎（阈值 / 频次 / 时间）+ 站内信 + Bark 推送 + 调度器三 job（含 **11 条实测出的已知问题**，② ③ ⑥ 已修复） |
| `docs/模块/报表中心模块.md` | **报表中心**（`reports`）：五步数据流、协议 + 注入、Widget 有限枚举 |
| `docs/模块/电子衣柜模块.md` | **电子衣柜模块**（`wardrobe`）：槽位五分（上装 / 下装 / 外套 / 鞋子 / 配饰）+ 自建类型目录 + 四季标签 + 搭配、存储「电子衣柜」目录、**与账本数据三重脱钩** |
| `docs/模块/资产管理模块.md` | **资产管理模块**（`assets`）：家当登记 + 可自定义分类目录、存储「资产管理」目录、**与账本完全脱钩**（只记购入价、不做估值折旧） |
| `docs/模块/收入分摊模块.md` | **收入分摊模块**（`income_share`）：一次性收款按期摊销确认收入 —— 收款挂合同负债、每期自动生成摊销凭证、提前终止 + 可选退款 |
| `docs/模块/财务报表模块.md` | **财务报表模块**（`financial_statements`）：资产负债表 + 利润表 + 现金流量表，只读不写、余额回核心层取；**系统级模块**（不可禁用）、仅企业 / 团队账本可见 |
| `docs/模块/企业记账模块.md` | **企业记账模块**（`enterprise`，常驻）：企业账本的科目表种子与借贷记账凭证（`/api/vouchers`）—— 企业的「记一笔」 |
| `docs/测试修复记录.md` | 测试套件预存问题修复记录（**带日期的过程留档**：smoke 语法错误 / per-ledger 模块开关缺口 / 文档计数守卫 bug 等；数字是当时的快照） |
| `backend/README.md` | 后端运行手册：启动、配置、测试、数据安全 |
| `backend/alembic/README.md` | **数据库版本控制**：迁移怎么写、基线怎么盖、发布要带哪些文件 |
| `backend/tests/README.md` | 测试机制（冒烟 / e2e / 鉴权守卫 / 文档计数守卫）与临时库安全约定 |
| `frontend/README.md` | 前端分层约定、加功能改哪里 |
| `backend/app/README.md` | 组装根 `main.py` 的职责与启动序列 |
| `backend/app/*/README.md` | 核心六层 + 接口层各层职责说明（`core` / `db` / `domain` / `repositories` / `services` / `schemas` / `routers`） |
| `backend/app/modules/*/README.md` | 功能模块层（`personal` / `enterprise` / `investment` / `installment` / `depreciation` / `recurring` / `income_share` / `reports` / `todo` / `wardrobe` / `assets` / `financial_statements` / `ai_assistant`）—— **13 个模块目录各有 1 份层内 README** |
| `deploy/README.md` | 部署到云服务器：nginx（HTTPS + HTTP/2）→ uvicorn 单进程形态、证书、上传大小限制 |

---

## 🤝 开发约定

改动前值得知道的几条（每条背后都是一次真实的线上问题）：

- **金额用最小单位整数存储**（`_minor` ×100、汇率 `_micro` ×1e6），计算全程 `Decimal`，只在出参转浮点。
- **前端可变状态收在 `core/store.js`**，赋值必须走 `setXxx()`——ESM 的 import 绑定是只读的，这是语言强制，不是约定。
- **网址的编码与解码写在同一个对象里**（`VIEW_ROUTES`）。分开放会导致「刷新后筛选静默丢失」：不报错、不白屏，极难排查。
- **列表接口的裸查询参数必须写 `Query(alias="xxxYyy")`**，写成 `account_id` 会被 FastAPI 静默忽略，返回全量且不报错。
- **改行为必须同步文档**。文档会腐烂，写完顺手更新对应 `README.md` 与架构图。

---

<div align="center">

用 ❤️ 和 `Decimal` 做成 —— 因为账目差一分钱也是错。

</div>
