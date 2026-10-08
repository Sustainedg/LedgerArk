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

- ❌ **不读写任何账本表** —— 本目录下一行 SQL 都不碰 `accounts` / `transactions` /
  `journal_*`。资产不是科目、`price_minor` 不生成流水、**不进余额 / 净资产 / 试算平衡**。
  想把它记成一笔支出，用户自己去流水页记。
- ❌ **不做估值 / 折旧** —— 只记购入价，当前值多少不在本模块口径内。
  （本项目另有折旧模块，但那是**账务口径**的分摊计划，与本模块无关。）
- ❌ **不引用核心科目 / 标签 / `instrument_kinds`** —— 分类住在自己的 `asset_categories` 里。
  复用核心目录就等于把资产并进了记账的分类体系。
- ❌ **不自带 `routers/`** —— 接口写在核心 `app/routers/assets.py`。
- ❌ **不自己实现附件上传** —— 走既有的通用附件接口（`refType="asset"`），
  后端按 `storage.engine` 落到云存储默认路径下的「资产管理」目录。

## 文件

| 文件 | 内容 |
| --- | --- |
| `domain/catalog.py` | 状态白名单与中文名、默认分类常量 —— **业务枚举只活在这里** |
| `services/items.py` | 资产 CRUD + 三路筛选 + 统计 + 聚合读模型 `build_snapshot()` |
| `services/categories.py` | 默认分类幂等播种 + 分类 CRUD（含重名校验、**有引用拒绝删**） |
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
