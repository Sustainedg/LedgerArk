# 资产管理模块 · modules/assets

汽车 / 房子 / 数码这类**家当**的登记与归档（分类目录 + 购入价 + 备注），
与 ``modules/wardrobe`` 同款的**脱钩模块**：数据与账本口径完全无关。

它是 ``modules/personal`` / ``modules/investment`` / ``modules/wardrobe`` / … 的**兄弟**，
不是谁的子包 —— 功能模块之间**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross` 契约，
见 [模块化架构.md](../../../../docs/架构/模块化架构.md) §6.2）。
本模块的 import 只有一行方向：`modules/assets/ → app.{core,db,domain,repositories,schemas,services}`。

---

## 职责边界

**做**

- 资产的 CRUD 与筛选（分类 / 状态 / 关键词）
- **可自定义的分类目录**：首次打开自动播种 房产 / 汽车 / 数码 / 家电 / 收藏品 / 其他，可自建 / 改名 / 改图标 / 改色 / 删除
- 按状态（在用 / 闲置 / 已处置）归档
- 购入价与备注（`price_minor` 只是「当初花了多少钱」这个资产属性）
- 资产概览统计（总数 / 按分类 / 按状态 / 购入价合计）

**不做**

- 🚨 **已放宽**：允许**只读** `transactions`，但**从不写**任何账本表 —— 见下面
  「边界为什么放宽了」。**没放宽的部分一条没破**：资产侧从不写 `accounts` /
  `transactions` / `journal_*`，资产不是科目、`price_minor` 不生成流水、
  **不进余额 / 净资产 / 试算平衡**。想把它记成一笔支出，用户自己去流水页记。
- ❌ **不做估值 / 折旧** —— 只记购入价，当前值多少不在本模块口径内。
  （本项目另有折旧模块，但那是**账务口径**的分摊计划，与本模块无关。）
- ❌ **不引用核心科目 / 标签 / `instrument_kinds`** —— 分类住在自己的 `asset_categories` 里。
  复用核心目录就等于把资产并进了记账的分类体系。
- ❌ **不自带 `routers/`** —— 接口写在核心 `app/routers/assets.py`。
- ❌ **不自己实现附件上传** —— **文件流**走既有的通用附件接口（`refType="asset"`），
  后端按 `storage.engine` 落到云存储默认路径下的「资产管理」目录。
  但「附件的**分组**」是本模块自己的概念（`asset_albums`），所以那几个端点归本模块：
  它们只写 `asset_albums` 与 `attachments.album_id` 两个字段，**不碰文件流**。

## 附件的两层结构

```text
资产（房产）
  └─ 附件分组 asset_albums（合同 / 发票 / 保单 / 产权证…，每件资产各建一套）
       └─ 文件 attachments.album_id
```

- **分组是每件资产各建一套**，不是全局目录 —— 「自住房」和「出租房」要的合同不一样，
  「这辆车」和「那辆车」要的保单也不一样。所以同名只在**同一资产内**冲突。
- **删分组是「回落」不是删文件**：该组附件的 `album_id` 置空、回到「未分类」。
  用户删一个分组，动机是「这个分类建错了」，绝不是「这些凭证我不要了」。
- **删资产会硬删它的全部分组**（附件仍然保留）—— 分组是纯数据库实体，
  既没有文件也不承载价值，留着只会成为 `asset_id` 指着已软删资产的孤儿行。
- **分组归属的校验在本模块**，不在核心附件层：`setup.cfg` 的 `core-no-modules`
  禁止 `app.services` import `app.modules`，核心层根本不认识 `asset_albums`，
  所以它把 `album_id` **当纯数据**存下（详见 `services/attachments.py::upload_and_bind`）。
  「挂别人的分组 id 也拦不住」不构成越权：分组按 `asset_id` 列出，对不上就是未分类。
  真正的防线是 `services/albums.py::resolve_album` 与
  `PATCH /items/{item_id}/attachments/{att_id}/album`（路径强制带 `itemId`）。

## 边界为什么放宽了：允许**只读**流水

模块原本的第一条硬边界是「本目录下一行 SQL 都不碰 `transactions`」，
出发点是**数据隔离**（用户原话「这个模块的数据不要和账户数据混在一起」）。

**2026-10-09 起这条放宽成「只读」**，因为用户明确要求「资产能关联流水」。
理由很直接：**「买房那笔支出」和「这套房子」在现实中就是一件事**，
不让用户把它们连起来，资产页就只是一本办证照片的相册。

放宽的边界精确到一条：

| | 允许 | 禁止 |
| --- | --- | --- |
| `asset_tx_links`（本模块的表） | 读写 | — |
| `transactions` / `journal_*` | **只读**（`repos.transactions.by_ids`） | 任何写入 / 更新 / 删除 |

落到实现上：

- 关联表里**只有两个 id**，不存任何流水字段（金额 / 分类 / 备注一律实时读），
  所以流水改了关联不会过期，也不会「把一份账本数据复制进资产模块」
- **登记资产依然不生成任何流水** —— 这条是模块存在的根本理由，没有被碰
- 「解除关联」删的是**关联行**，流水本身一个字都不动（`services/links.py` 里
  刻意不碰 `transactions`）
- 校验必须两头兜：表上没有外键（两边都是软删除），`tx_id` 要收敛到当前作用域，
  否则能把**别人的流水**挂到自己的资产上、再读出别人的金额 —— 实打实的越权

⚠️ 真要写流水时，请重新审视这条边界：那时它就不叫「关联」了，而是把资产
并进了记账体系（`price_minor` 的整个口径也会跟着失效）。

## 自定义字段：一列 JSON，不是字段目录

用户要「随便自定义添加字段」，所以**刻意没有字段定义表** ——
字段名在表单里当场起，`asset_items.custom_fields` 存
`{"品牌": "索尼", "保险到期日": "2027-03-15"}`。

两段式（`asset_fields` 定义表 + `asset_field_values` 值表）会让字段变成
「要先建好才能填」，自由度砍一半，还得额外做一套目录管理 UI。
**代价**：按自定义字段筛选 / 排序做不了（JSON 的 key 没索引）。
将来要「按品牌筛资产」再改值表 + 一次迁移。

🚨 `购入价 / 状态 / 存放位置 / 车牌号` **不走这条路** —— 它们是「常用快捷项」，
值仍然写进结构化列（`price` / `status` / `location` / `identifier`）。
这几个字段**已经有功能在用**（KPI 合计、状态筛选、卡片上的 📍🔖），
退化成自定义字段会让它们一起变空，功能是悄悄丢掉的。

## 文件

| 文件 | 内容 |
| --- | --- |
| `domain/catalog.py` | 状态白名单与中文名、默认分类常量 —— **业务枚举只活在这里** |
| `services/items.py` | 资产 CRUD + 三路筛选 + 统计 + 聚合读模型 `build_snapshot()`（创建时顺带建分组；删资产时连带清分组） |
| `services/categories.py` | 默认分类幂等播种 + 分类 CRUD（含重名校验、**有引用拒绝删**） |
| `services/links.py` | 资产 ↔ 流水关联（**只读**账本；见「边界为什么放宽了」） |
| `services/albums.py` | 附件分组 CRUD + 归属校验 + 附件换组 + 随资产批量建（**删分组是回落**） |
| `services/__init__.py` | 空 |
| `domain/__init__.py` | 空 |

## 为什么「状态」写死而「分类」目录化

- **状态**（在用 / 闲置 / 已处置）是模块定义的固定三态 ⇒ 契约层用 `Literal`，
  野值 **422**（与衣柜 `WardrobeStatus` 同款）。
- **分类**是个人的「家当」类别，千差万别 ⇒ 做成 `asset_categories` 表，
  用户可增删改（同投资模块的 `instrument_kinds`「目录化」）。默认分类只是种子。

## 与账本脱钩是怎么保证的（三重）

1. **模型层**：`asset_items` / `asset_categories` 不引用 `accounts` / `transactions` /
   `journal_*`，一条外键都没有。`AssetItem.category_id` 只指向本模块自己的分类表。
2. **服务层**：`services/items.py` 的文件头写明不 import 任何账本模块；
   `create_item` 只写 `asset_items`，**不建流水、不碰分录**。
3. **测试层**：`backend/tests/smoke_test.py` §19c 有两条专门的断言 ——
   写一轮资产之后，`/api/transactions` 的 `total` 与 `/api/accounts` 的条数
   **必须一字不变**（对着「有人图省事把购入价顺手记成一笔支出」这个回归写的）。

## 测试覆盖

`backend/tests/smoke_test.py` §19c（资产管理）：默认分类播种 + 幂等、分类 CRUD、
分类重名 400、**有引用时删分类 400**、资产 CRUD、金额口径（元 → 最小单位）、
PATCH 清空购入价、分类 / 状态 / 关键词三路筛选、契约层 422、
软删除后 404、概览统计，外加上面那两条脱钩断言。

## 相关文档

| 文档 | 讲什么 |
| --- | --- |
| [../../../../docs/模块/资产管理模块.md](../../../../docs/模块/资产管理模块.md) | 本模块的完整说明（定位 / 数据模型 / 接口 / 前端 / 实测基线） |
| [../../../../docs/架构/模块化架构.md](../../../../docs/架构/模块化架构.md) | 两条 import-linter 契约、模块停用四道闸 |
| [../../repositories/README.md](../../repositories/README.md) | `AssetItemRepository` / `AssetCategoryRepository` |
| [../../routers/README.md](../../routers/README.md) | `/api/assets` 的接口表 |
