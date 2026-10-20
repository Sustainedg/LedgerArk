# 电子衣柜模块 · modules/wardrobe

**衣橱式**衣物归档 + 搭配管理：**唯一一个与账务口径完全无关**的功能模块。
2026-10-10 相册化重构（2026-10-11 网格陈列法追加外套槽位）：一张照片 = 一件衣物，
槽位五分（上装 / 下装 / 外套 / 鞋子 / 配饰），类型挂槽位下（用户自建，在**衣柜专属设置页**维护），
搭配 = 上装 + 下装 + 鞋子 + 外套 固定四位置 + 可选配饰（0~N）+ 适用季节（0~N，
挂 `wardrobe_outfit_seasons` 关联表）。陈列框格子顺序是用户偏好
（账本级 `ledger_settings.module_settings` 的 `wardrobe_outfit_order`，编辑器拖拽互换），列表只渲染有货格子。
2026-10-11 追加：「相册」更名「衣橱」；上传照片自动**轻量抠图 + 统一为正方形白底**
（规格在 `settings` 表，迁移 0017）。

它是 `modules/personal` / `modules/investment` / … 的**兄弟**，不是谁的子包 ——
功能模块之间**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross` 契约，
见 [模块化架构.md](../../../../docs/架构/模块化架构.md) §6.2）。
本模块的 import 只有一行方向：`modules/wardrobe/ → app.{core,db,domain,repositories,schemas,services}`。

---

## 职责边界

**做**

- 衣物（衣橱卡片）的 CRUD 与五路筛选（槽位 / 类型 / 季节 / 状态 / 关键词）
- 类型目录（T恤 / 衬衫 / 运动鞋 / 项链…）的 CRUD：挂在槽位下，同用户同槽位重名 400
- 搭配（四位置 + 配饰 0~N）的 CRUD：槽位一致性校验（鞋子上外套位 ⇒ 400）、删衣物自动摘位（含配饰关联行）
- 衣柜概览统计（总数 / 按槽位 / 按状态）
- 衣柜专属设置（`GET/PUT /api/wardrobe/settings`：照片统一规格）—— 只属于衣柜，不在全局设置中心
- 照片规格化（`POST /api/wardrobe/attachments/{id}/normalize`）：按当前设置抠图 + 统一尺寸，改附件指向

**不做**

- ❌ **不读写任何账本表** —— 本目录下一行 SQL 都不碰 `accounts` / `transactions` /
  `journal_*`。衣物不是资产，**不生成流水、不进余额 / 净资产 / 试算平衡**。
  想记成一笔买衣服的支出，用户自己去流水页记。
- ❌ **不引用核心 `tags` 表** —— 类型住在自己的 `wardrobe_types` 里。
  复用核心 `tags` 表就等于把衣柜并进了记账的标签体系。
- ❌ **不自带 `routers/`** —— 接口写在核心 `app/routers/wardrobe.py`
  （模块不自带 routers 是本项目的约定）。**本模块没有 `routers` 目录。**
- ❌ **不自己实现照片上传** —— 走既有的通用附件接口（`refType="wardrobe"`），
  后端按 `storage.engine` 落到云存储的「电子衣柜」目录。

---

## 文件清单

```text
modules/wardrobe/                  # 10 个 py / 951 行
├── __init__.py                    #  25 行 · 模块定位与依赖方向声明
├── README.md                      #      · 层内 README（本文件）
├── domain/                        #  纯常量层，零 IO
│   ├── __init__.py                #   1 行 · 空
│   └── catalog.py                 # 102 行 · 槽位 / 季节 / 状态白名单 + 大组映射
└── services/                      #  编排层：校验 → 落库 → 序列化
    ├── __init__.py                #   1 行 · 空
    ├── items.py                   # 265 行 · 衣物 CRUD + 五路筛选 + 统计 + 聚合读模型
    ├── types.py                   #  97 行 · 类型目录 CRUD（重名 / 在用校验）
    ├── outfits.py                 # 191 行 · 搭配 CRUD + 四位置槽位一致性校验 + 配饰同步
    ├── settings.py                #  66 行 · 衣柜专属设置（照片统一规格）读写
    ├── photos.py                  #  61 行 · 照片归一化编排：读附件 → 处理 → 重存 → 改指向
    └── images.py                  # 142 行 · 纯函数：Pillow 边缘泛洪抠图 + 正方形白底规格化
```

> ⚠️ **本模块没有 `routers/` 目录** —— 接口写在核心 `app/routers/wardrobe.py`
>（233 行，9 路径 / 18 操作）。

| 层 | 文件 | 关键符号 |
| --- | --- | --- |
| domain | `catalog.py` | `WARDROBE_SLOTS`（`top`/`bottom`/`coat`/`shoes`/`accessory` 五槽位）、`SLOT_GROUPS` / `GROUP_LABELS`（服装 = 上装 + 下装 + **外套**）、`WARDROBE_SEASONS`（春夏秋冬）、`WARDROBE_STATUSES`、`is_valid_slot()` / `is_valid_season()` / `is_valid_status()` / `label_for_*()` |
| services | `items.py` | `list_items` / `get_item` / `create_item` / `update_item` / `delete_item`（含 `detach_from_outfits`）/ `stats` / `build_snapshot`；内部 `_normalize` / `_check_type` / `_decorate` |
| services | `types.py` | `list_types`（带 `usageCount`）/ `create_type` / `update_type`（改槽位在用 400）/ `delete_type`（在用 400，**硬删**） |
| services | `outfits.py` | `list_outfits`（四个位置与配饰都解析成卡片摘要）/ `create_outfit` / `update_outfit` / `delete_outfit`；内部 `_validate_positions`（槽位一致性）、`_validate_accessories`（配饰必须 slot=accessory；PATCH 未提交=保持 / 空列表=清空） |
| services | `settings.py` | `get_settings` / `update_settings`（白名单只放行 `wardrobe_photo_size` / `wardrobe_photo_matting` / `wardrobe_outfit_order` 三个键，经 `services/module_settings.py` 读写**账本级**存储） |
| services | `photos.py` | `normalize_attachment`：读附件流 → `images.normalize_image` → 重存「电子衣柜」目录 → 附件 `file_key` 改指向（原图不删）；非 `refType=wardrobe` ⇒ 400 |
| services | `images.py` | `normalize_image` / `_cutout`（**纯函数**）：边缘泛洪抠图（掩膜在 256px 缩小图上算）+ `ImageOps.contain` 正方形白底 JPEG |

## 数据模型（核心层 `db/models.py`）

六张表 = **3 张映射表 + 3 张关联表**：`wardrobe_types`（类型目录）、`wardrobe_items`（衣物卡片）、
`wardrobe_outfits`（搭配）；关联表 `wardrobe_item_seasons`（衣物 ↔ 季节多选）、
`wardrobe_outfit_accessories`（搭配 ↔ 配饰，`sort` 记挂入顺序）、
`wardrobe_outfit_seasons`（搭配 ↔ 适用季节，迁移 0018 加入）。后三张都是 `Table(...)`
而非 ORM 类，季节一律是**固定四值枚举、非外键**。
列级说明见 [`app/db/README.md`](../../db/README.md)。

🚨 **与账本脱钩的三重保证**（不变）：模型层零账本外键、服务层零账本 SQL、
冒烟 §19b 断言写一轮衣柜后 `/api/transactions` 与 `/api/accounts` 计数一字不变。

## 已知取舍

- **季节是固定四值枚举**（关联表 + `Literal`），不是目录 —— 开一张季节表是过度设计。
- **类型在用不能删、不能换槽位** —— 宁可让用户先改衣物，不留悬空 `type_id`。
- **衣物可以没名字、没类型、没照片之外的一切** —— 衣橱卡片允许「先拍照后补字段」。
- **删衣物把搭配里的位置置 NULL、配饰关联行一并删**（返回 `outfitsDetached`）—— 搭配本身保留，
  不做级联删除。
- **抠图是轻量方案（Pillow 边缘泛洪）不是 AI 抠图** —— 纯色背景效果好，复杂背景自动放弃保主体；
  任何抠图失败都退回原图继续统一尺寸，**绝不挡上传**。
- **规格化只改附件指向不删原图** —— 与软删除同一哲学，物理清理是将来清理任务的事。

模块说明（接口面 / 前端 / 关停四道闸 / 实测基线）：
[docs/模块/电子衣柜模块.md](../../../../docs/模块/电子衣柜模块.md)。
