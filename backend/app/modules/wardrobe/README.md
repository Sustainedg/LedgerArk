# 电子衣柜模块 · modules/wardrobe

衣物（衣服 / 裤子 / 鞋子）的归档与季节标签管理：**唯一一个与账务口径完全无关**的功能模块。

它是 `modules/personal` / `modules/investment` / … 的**兄弟**，不是谁的子包 ——
功能模块之间**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross` 契约，
见 [模块化架构.md](../../../../docs/架构/模块化架构.md) §6.2）。
本模块的 import 只有一行方向：`modules/wardrobe/ → app.{core,db,domain,repositories,schemas,services}`。

---

## 职责边界

**做**

- 衣物的 CRUD 与筛选（类别 / 状态 / 标签 / 关键词）
- 按类别（衣服 / 裤子 / 鞋子）与状态（在穿 / 闲置 / 已淘汰）归档
- 季节标签：首次打开自动播种 夏装 / 秋装 / 冬装，可自建 / 改名 / 改色 / 删除
- 衣柜概览统计（总数 / 按类别 / 按状态 / 入手价合计）

**不做**

- ❌ **不读写任何账本表** —— 本目录下一行 SQL 都不碰 `accounts` / `transactions` /
  `journal_*`。衣物不是资产、`price_minor` 只是「入手价」这个衣柜属性，
  **不生成流水、不进余额 / 净资产 / 试算平衡**。想记成一笔支出，用户自己去流水页记。
- ❌ **不引用核心 `tags` 表** —— 衣柜标签住在自己的 `wardrobe_tags` 里。
  复用核心 `tags` 表就等于把衣柜并进了记账的标签体系（`/api/tags` 会多出「秋装」）。
- ❌ **不自带 `routers/`** —— 接口写在核心 `app/routers/wardrobe.py`
  （模块不自带 routers 是本项目的约定）。**本模块没有 `routers` 目录。**
- ❌ **不自己实现照片上传** —— 走既有的通用附件接口（`refType="wardrobe"`），
  后端按 `storage.engine` 落到云存储默认路径下的「电子衣柜」目录。

## 文件

| 文件 | 行数 | 内容 |
| --- | --- | --- |
| `domain/catalog.py` | 61 | 类别 / 状态白名单与中文名、默认季节标签常量 —— **业务枚举只活在这里** |
| `services/items.py` | 205 | 衣物 CRUD + 筛选 + 统计 + 聚合读模型 `build_snapshot()` |
| `services/tags.py` | 99 | 默认标签幂等播种 + 标签 CRUD（含重名校验、删标签先解关联） |
| `services/__init__.py` | 1 | 空 |
| `domain/__init__.py` | 1 | 空 |

## 为什么枚举不放在核心层

核心层对 `Transaction.type` / `Account.type` **不做枚举强校验**，业务类型一律硬编码在模块里
（见 [模块化架构.md](../../../../docs/架构/模块化架构.md) §四）。衣柜沿用同一条：
`clothes/pants/shoes`、`in_use/idle/retired` 只出现在 `domain/catalog.py`
与 `schemas/contracts.py` 的 `Literal` 里 —— 两处**必须逐字一致**（前者是服务层的第二道防线）。

## 与账本脱钩是怎么保证的（三重）

1. **模型层**：`wardrobe_items` / `wardrobe_tags` 不引用 `accounts` / `transactions` /
   `journal_*`，一条外键都没有（见 `db/models.py` 的「电子衣柜」段注释）。
2. **服务层**：`services/items.py` 的文件头写明不 import 任何账本模块；
   `create_item` 只写 `wardrobe_items`，**不建流水、不碰分录**。
3. **测试层**：`backend/tests/smoke_test.py` §19b 有两条专门的断言 ——
   写一轮衣柜之后，`/api/transactions` 的 `total` 与 `/api/accounts` 的条数
   **必须一字不变**。这条断言是对着「有人图省事把入手价顺手记成一笔支出」这个
   最容易被引入的回归写的（而且它不报错，只是数字悄悄不对）。

## 测试覆盖

`backend/tests/smoke_test.py` §19b（电子衣柜）：默认标签播种 + 幂等、衣物 CRUD、
金额口径（元 → 最小单位）、PATCH 清空入手价、四路筛选、契约层 422、标签重名 400、
删标签 `detached` 计数与解关联、软删除后 404、概览统计，外加上面那两条脱钩断言。

## 相关文档

| 文档 | 讲什么 |
| --- | --- |
| [../../../../docs/模块/电子衣柜模块.md](../../../../docs/模块/电子衣柜模块.md) | 本模块的完整说明（定位 / 数据模型 / 接口 / 前端 / 实测基线） |
| [../../../../docs/架构/模块化架构.md](../../../../docs/架构/模块化架构.md) | 两条 import-linter 契约、模块停用四道闸 |
| [../../repositories/README.md](../../repositories/README.md) | `WardrobeItemRepository` / `WardrobeTagRepository` |
| [../../routers/README.md](../../routers/README.md) | `/api/wardrobe` 的接口表 |
