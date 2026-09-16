# 投资模块 · modules/investment

把原来「持仓」那一页升格成**按分组圈定范围**的投资视角：**持仓数据 / 现金 / 投资分析 /
收益率统计 / 已实现损益 / 待实现损益**六个子标签。

它是 `modules/personal` 的**兄弟**，不是它的子包 —— 两个功能模块之间
**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross` 契约，见
[模块化架构.md](../../../docs/说明文档/模块化架构.md) §6.2）。

---

## 职责边界

**做**
- 解析「投资范围」（设置里选的分组 ⇒ 命中的资金账户 ⇒ 派生的持仓）
- 把**既有出口**编排成 6 块读模型（`services/state.py` 的 `build_investment`）
- 资金流分类（投入 / 撤出 / 内部划转）与收益率，并用一条**恒等式**自证

**不做**
- ❌ **不新增任何数量或成本算法** —— 持仓数量 / 市值 / 已实现损益一律回
  `services/positions.py` 与 `domain/balances.py` 取，与账户详情页、试算平衡表同一出口
- ❌ **不写账本** —— 范围只是**视图**：改分组不得改动 `accounts` / `transactions`，
  净资产总额必须一分钱不变（冒烟有断言）
- ❌ **不自带 `routers/`** —— 接口 `GET /api/investment` 写在核心 `app/routers/investment.py`，
  由 `main.py` 挂载（与个人模块同一条约定）

---

## 文件清单

| 文件 | 关键符号 | 职责 |
| --- | --- | --- |
| `domain/scope.py` | **`Scope`**（范围解析结果，`@dataclass`：`configured` / `group_ids` / `account_ids`（= 集合 **S**）/ `holding_codes`（= 集合 **H**）/ `accounts` / `excluded_holdings` / `stale_group_ids` / `out_of_scope_buys`）、**`resolve_scope(*, accounts, groups, setting, transactions, leaves=None)`** | **范围解析**（整个模块唯一的技术难点）。分组 ⇒ 资金账户叶子集 `S`；再由**买入流水的资金腿**派生持仓集合 `H`；输出被排除的持仓**及其原因** |
| `domain/returns.py` | **`classify_flows(transactions, account_ids, holding_ids)`** —— ⚠️ `S` 与 `H` **必须分开传**，合并成一个 `In` 就分不出「范围内的钱买范围内的票」（内部转换）与「范围外的钱买范围内的票」（外部流入），收益率会凭空变高；**`summarize_returns(contributed, withdrawn, v_end, realized, unrealized, income, expense, gl_fx)`**（累计收益率 + 恒等式自校验）、`reconcile` | 资金流分类表（投入 / 撤出 / 内部划转 / 收益 / 费用 / 汇兑）+ 收益率 + `reconcile` 恒等式 |
| `services/state.py` | `build_investment(repos)` | 把上述两块与核心出口拼成 6 块 JSON |

### 为什么持仓归属要「由流水派生」

持仓科目**没有 `group_id`**：`ledger._resolve_instrument_account()` 建它时只写
`parent_id=ROOT_ASSET` + `meta_data.holding`，用户也没有创建 / 编辑 / 删除入口。
而且持仓是「一码一科目」—— 同一只票从招行买一半、从支付宝买一半，账上是**同一条腿**。

所以「只有分组中的账户才纳入」对持仓科目**无法直接执行**。这里的做法是复用既有唯一出口
`domain.balances.fund_account_id`（买入取 `account_id`、卖出取 `to_account_id`），
把「经由本账户买卖过的标的」从单账户泛化成账户集合 `S`。

归属规则固化为 `HOLDING_RULE = "any"`（任一买入腿在 `S` 内 ⇒ 整仓纳入），**不做成设置项**：
`all` 会让「从日常卡顺手补一手」导致整只票从投资页消失（用户会当 bug），
`first` 会让编辑首笔买入改变归属。**绝不按金额切分持仓** —— 成本账本按持仓科目建键、
按全量流水回放，子集回放会把卖出成本算成 0 且不报错。

`any` 的代价是范围外的钱会「搭便车」进来，所以每个持仓同时算
`outOfScopeBuyCount` / `outOfScopeBuyBase` 供界面披露 —— **披露，而不是静默**。

### 恒等式（正确性的总闸）

```
profit == realized + unrealized + income − expense − gl_fx
```

`returns.reconcile` 每次都算，容差 `0.01`。冒烟断言它 `balanced is True`。
**它真的抓到过 bug**：早期实现把「范围外账户买入范围内的票」当成
「不在范围内 ⇒ 直接忽略」，于是那笔钱进得了组合却进不了账，恒等式 gap 立刻变成 1000。

---

## 关停（这是需求，不是彩蛋）

开关：`config.yaml` 的 `modules.investment`（**启动期读取，改了必须重启**），
或用环境变量 `LEDGER_MODULES_INVESTMENT=false` 覆盖（优先级：环境变量 > 文件 > 代码默认）。
缺省 **`True`** —— 老配置文件没有 `modules:` 段时模块照常启用，绝不能让升级把模块弄消失。

四道闸**必须同时落**，缺一道就是「看起来关了、其实还在」的半关停：

| # | 闸 | 位置 |
| --- | --- | --- |
| 1 | 后端**不注册**路由（404，不是 500） | `main.py` 里 `if modules_enabled("investment")` |
| 2 | 侧栏菜单**不渲染** | 前端 `catalog.js` 的 `VIEWS`（`meta.modules.investment` 为假时过滤） |
| 3 | 路由 `guard` + `fallback`（老收藏不白屏） | `registry.js` 的 `VIEW_RENDERERS` |
| 4 | 设置页**不出现**「投资」标签 | `SETTINGS_TABS` |

**关停不删数据、不清配置** —— 重新开启后已选分组原样还在，否则关停就变成惩罚。

### 关停演练（改完这一块请照跑一遍）

```bash
# 同一份临时库，分三次起服务
D="C:/Users/admin/AppData/Local/Temp/inv_switch/ledger.db"   # 换成新目录

# ① 开启态：建分组 → 选进投资范围 → 接口 200
LEDGER_DB_URL="sqlite+pysqlite:///$D" python -u run.py --port 8879
curl -X PATCH localhost:8879/api/settings -H 'Content-Type: application/json' \
     -d '{"investmentGroupIds":["<gid>"]}'
curl -o /dev/null -w '%{http_code}\n' localhost:8879/api/investment     # 200

# ② 关停态：同一份库，只加一个环境变量
LEDGER_DB_URL="sqlite+pysqlite:///$D" LEDGER_MODULES_INVESTMENT=false \
  python -u run.py --port 8880
curl -o /dev/null -w '%{http_code}\n' localhost:8880/api/investment     # 404（不是 500）
curl -s localhost:8880/api/meta | ... modules.investment == false
curl -s localhost:8880/api/settings | ... investmentGroupIds 原样还在

# ③ 再开回来：不传环境变量，接口恢复、配置还在
LEDGER_DB_URL="sqlite+pysqlite:///$D" python -u run.py --port 8881
curl -o /dev/null -w '%{http_code}\n' localhost:8881/api/investment     # 200
```

> ⚠️ 关停态下 `/openapi.json` 少一条路径（58 → 57），所以 `check_doc_counts` 的
> 接口计数**固定按开启态断言**。别为了让它好过而把路由改成恒定注册 ——
> 那是牺牲需求语义换脚本方便。

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 加一个子标签 | 后端 `services/state.py` 加一块；前端 `views/investment/*.js` 加一个文件 + `INVESTMENT_TABS` |
| 改归属规则 | `domain/scope.py` 的 `HOLDING_RULE` —— ⚠️ 见上面「为什么不做成设置项」 |
| 改「什么算投入」 | `domain/returns.py` 的资金流分类表 —— 改完**恒等式断言会立刻告诉你对不对** |
| 加一个可关停模块 | `core/config.py` 的 `_DEFAULTS["modules"]` + `config.yaml` + `main.py` 条件注册 + 前端四道闸 |
