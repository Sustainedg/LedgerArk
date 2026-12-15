# LA-QA-01 · LedgerArk UI 令牌统一独立复核（NIH-260）

| 项 | 内容 |
| --- | --- |
| 复核任务 | NIH-261 / LA-QA-01 |
| 被复核任务 | NIH-260 / LA-UI-02（桌面/移动设计令牌统一，第一阶段） |
| 复核对象 | commit `b7a76ef`（父提交 `2418172`），评审基准 `2418172:docs/架构/前端UI设计系统.md`（v1.1） |
| 复核人 | Vera-QA（独立验收线） |
| 复核日期 | 2026-11-07 |
| 前置 | Atlas 边界复核已接受（interaction `0cccd536-cbdd-4daf-bc5e-842a592d84b9`） |
| **最终结论** | **通过（PASS）**，附 4 项非阻断遗留/建议，见 §5 |

> 说明：工作区中 `docs/规范/coding-standards.md`、`docs/README.md`、`docs/架构/system-architecture.md` 的未提交改动属于并发任务 NIH-285，未计入本单。本复核只针对 `b7a76ef` 与其父提交的差异。

---

## 1. 复核范围与方法

1. **静态差异**：`git diff 2418172 b7a76ef --stat` / 逐个文件 diff；核对写集、旧变量保留、token 名与值。
2. **基准对照**：`docs/架构/前端UI设计系统.md` §三（token 映射）、§五（状态/可访问性）、§七（写集）、§八（验收清单）；`docs/规范/coding-standards.md` §十评审 checklist 第 8 条。
3. **独立运行**（非复用开发截图）：
   - 因共享工作区存在并发任务 NIH-285 的未提交改动，运行验证在 `git worktree add --detach /tmp/qa261/wt b7a76ef` 的**干净工作树**中完成，确保验证的是 `b7a76ef` 本身，而非工作区混合状态。
   - 移动构建：`cd /tmp/qa261/wt/frontend-mobile && ESBUILD_BINARY_PATH=/tmp/esbuild-qa261 npm run build -- --outDir /tmp/qa261/wt-mobile-build --emptyOutDir`
   - 桌面启动：临时配置 + 临时库，`LEDGER_CONFIG_PATH=/tmp/qa261/run2/config.yaml /tmp/arkvenv/bin/python backend/run.py`，监听 `127.0.0.1:37011`；未触碰 `data/ledger.db`。
   - 浏览器实测：Playwright + Chromium 158（`/tmp/nih260-pw2-browsers/chromium-1254`），1280 / 768 / 390 / 360 四档，浅色与深色，读取 `getComputedStyle` 的 token 计算值、`scrollWidth/clientWidth`、页面异常与控制台错误。
4. **回归抽查**：登录页（浅/深）、工作台总览（浅/深）、流水明细 `#/tx`（浅/深），三处均实测无错误、无横向溢出。

---

## 2. 逐项结论

| # | 复核项 | 结论 | 证据 |
| --- | --- | --- | --- |
| 1 | 写集边界 | **PASS** | `b7a76ef` 仅 4 个文件：`frontend/css/style.css`(+88)、`frontend-mobile/src/styles/main.css`(+68/-30)、`frontend-mobile/src/styles/tokens.css`(新建 +103)、`frontend-mobile/src/main.js`(+2)。无 `backend/**`、`frontend/js/views/**`、`frontend-mobile/src/views/**`、`package.json`/lockfile、`dist/**`、API/Schema 改动。见 `git show --stat b7a76ef`。 |
| 2 | 桌面 token 别名层 | **PASS** | `frontend/css/style.css:88-175` 全部位于既有 `:root` 内，只新增 `--c-* / --r-* / --sp-* / --sh-* / --fs-* / --dur-*` 并指向旧变量；旧变量与主题块未删除、未改值。实测浅色 `--c-accent:#4f6ef7`、`--r-md:16px`、`--r-sm:12px`、`--r-xs:8px`、`--c-success:#1f9d63`、`--c-error:#e04a4a`、`--c-warning:#d98520`；深色 `--c-accent:#7b8df8`、`--c-success:#3ed598`、`--c-error:#ff7b7b`、`--c-warning:#ffc266`，与基准一致。 |
| 3 | 移动 token 层 | **PASS** | `frontend-mobile/src/styles/tokens.css` 只定义值/别名，无组件规则；`main.js:8-9` 中 `tokens.css` 先于 `main.css` 引入。实测浅/深计算值与桌面同名 token 一致（accent、success、error、warning、info、r-*、sp-*、sh-*、mono、fs-*、dur-*）。 |
| 4 | 语义色 / 品牌色 | **PASS** | 移动 `--inc:#1f9d63`、`--exp:#e04a4a`、`--warn:#d98520`（`main.css:12-18`），深色 `#3ed598/#ff7b7b/#ffc266`（`main.css:40-44`）与桌面基线一致；品牌 `--c-accent` 仍为 `#4f6ef7`，深色 `#7b8df8` 按 Atlas D3 对齐，未替换模板色。 |
| 5 | 圆角 / 间距 / 阴影 / 字号 / 动效 | **PASS** | 两端同名同值：`--r-md/sm/xs = 16/12/8px`，`--sp-1..8 = 4/8/12/16/20/24/32/40px`，`--sh-1..3` 与桌面浅/深值一致，`--fs-xs..2xl = 11/12/13/14/15/17/20px`，`--dur-fast/base/slow = 120/200/300ms`。移动 `main.css` 的排版替换均为等值替换（body 15px、顶栏 12/16/12px、标题 17px、净资产卡 12/20px 等）。 |
| 6 | 硬编码检查 | **PASS** | 本提交未在组件规则中新增硬编码色值/圆角/阴影；字面值只出现在 token 定义层（`tokens.css` 与 `main.css` 的变量值/深色覆盖），这是 §三 要求的“移动端定义值”单一事实源。既有 `#7c3aed` 渐变、`#fff` 文字为未改动代码。 |
| 7 | 浅/深色与响应式视觉 | **PASS** | 1280、768、390、360 四档实测 `scrollWidth === clientWidth`（0 横向溢出），截图无遮挡、无文字截断。桌面工作台/流水、移动账户页的浅/深截图见 §4。 |
| 8 | 运行与构建 | **PASS** | 移动 `npm run build`：328 modules transformed，`✓ built in 3.06s`，产物仅写 `/tmp`。桌面临时库启动成功（schema 0042，`http://127.0.0.1:37011`）。 |
| 9 | 控制台 / 页面异常 | **PASS** | 独立实测：桌面登录、工作台、流水明细，移动账户页、登录页，浅/深两色，`pageerror` 0 条、`console.error` 0 条。开发方登记的桌面既有 `pattern` 正则错误在本轮未复现（不影响结论）。 |
| 10 | 回归抽查 | **PASS** | 登录页（浅/深）、工作台总览（浅/深）、流水明细 `#/tx`（浅/深）渲染正常，关键颜色/圆角/字号与改动前一致；桌面 diff 只新增变量，无既有规则改动，结构上不可能改变旧视觉。移动端差异仅为任务要求的三处：语义色对齐、深色 accent、净资产数字字体。 |
| 11 | 业务/边界 | **PASS** | 无业务计算、权限、路由、API/Schema、mock 改动；`main.js` 仅增加样式引入。 |

**FAIL 项：0。**

---

## 3. 关键实测数据（独立复跑）

| 视口 | 主题 | scrollWidth / clientWidth | 横向溢出 | pageerror | console.error |
| --- | --- | --- | --- | --- | --- |
| 桌面 1280 | 浅 | 1280 / 1280 | 否 | 0 | 0 |
| 桌面 1280 | 深 | 1280 / 1280 | 否 | 0 | 0 |
| 桌面 768 | 浅 | 768 / 768 | 否 | 0 | — |
| 移动 390 | 浅 | 390 / 390 | 否 | 0 | 0 |
| 移动 390 | 深 | 390 / 390 | 否 | 0 | 0 |
| 移动 360 | 浅 | 360 / 360 | 否 | 0 | — |

Token 计算值（节选，Chromium 158）：

- 桌面浅：`--c-bg:#f4f6fb` `--c-surface:#ffffff` `--c-text:#1b2036` `--c-accent:#4f6ef7` `--c-success:#1f9d63` `--c-error:#e04a4a` `--c-warning:#d98520` `--c-info:#1b9ddb` `--r-md:16px` `--r-sm:12px` `--r-xs:8px`
- 桌面深：`--c-bg:#0c0f17` `--c-surface:#1a1f2c` `--c-text:#e7eaf5` `--c-accent:#7b8df8` `--c-success:#3ed598` `--c-error:#ff7b7b` `--c-warning:#ffc266` `--c-info:#5fc3ff`
- 移动浅：`--c-bg:#f4f6fb` `--c-surface:#ffffff` `--c-accent:#4f6ef7` `--c-success:#1f9d63` `--c-error:#e04a4a` `--c-warning:#d98520` `--c-info:#1b9ddb` `--r-md:16px` `--r-sm:12px` `--r-xs:8px` `--mono:"SF Mono","JetBrains Mono","Roboto Mono",ui-monospace,monospace`
- 移动深：`--c-bg:#0f172a` `--c-surface:#1e293b` `--c-text:#e2e8f0` `--c-accent:#7b8df8` `--c-success:#3ed598` `--c-error:#ff7b7b` `--c-warning:#ffc266` `--c-info:#5fc3ff`

---

## 4. 证据路径

### 4.1 开发方提交的原始截图（Paperclip 附件，NIH-260 评论 `1fda7962-79df-45e0-921f-7812d10acbf9`）

- 桌面 1280 浅：`desktop-1280-light.png` / attachment `e3378c79-2b2f-46d8-839d-33bb592a632a`
- 桌面 1280 深：`desktop-1280-dark.png` / attachment `9c3aabdc-27fa-4e8c-b22f-ffd2dd20c3fe`
- 移动 390 浅：`mobile-390-light.png` / attachment `431e4e63-e06b-432f-9210-4ae1b57b312e`
- 移动 390 深：`mobile-390-dark.png` / attachment `3da02790-42a8-4924-b761-bc733b75ab43`

### 4.2 QA 独立复跑截图（本仓，干净工作树 b7a76ef）

- `docs/评估/证据/NIH-260/desktop-1280-light-qa.png`
- `docs/评估/证据/NIH-260/desktop-1280-dark-qa.png`
- `docs/评估/证据/NIH-260/mobile-390-light-qa.png`
- `docs/评估/证据/NIH-260/mobile-390-dark-qa.png`
- `docs/评估/证据/NIH-260/desktop-tx-1280-light-qa.png`（流水回归）
- `docs/评估/证据/NIH-260/desktop-tx-1280-dark-qa.png`（流水回归）

复跑命令（摘要）：

```bash
# 干净工作树：/tmp/qa261/wt（detached at b7a76ef）
cd /tmp/qa261/wt/frontend-mobile
ESBUILD_BINARY_PATH=/tmp/esbuild-qa261 npm run build -- --outDir /tmp/qa261/wt-mobile-build --emptyOutDir

# 桌面：临时 config + 临时 sqlite，端口 37011
LEDGER_CONFIG_PATH=/tmp/qa261/run2/config.yaml /tmp/arkvenv/bin/python backend/run.py
```

---

## 5. 未覆盖风险与遗留问题（均非本单阻断项）

1. **移动深色「全部交易」plain 按钮对比度不足（既有缺陷，非本提交引入）**
   - 现象：移动 390 深色下按钮白底 `rgb(255,255,255)` + 浅色文字 `rgb(226,232,240)`，对比度约 1.1:1，几乎不可读；浅色正常。
   - 证据：`docs/评估/证据/NIH-260/mobile-390-dark-qa.png`、开发方 `mobile-390-dark.png`。
   - 归属：`frontend-mobile/src/views/AccountsView.vue:245`（`van-button plain`）与 `:440`（`.all-tx-btn`）。Vant 的 plain 背景默认 `--van-white`，文字取 `--van-text-color`；两处在本提交前后完全相同，`b7a76ef` 未改该文件与相关变量。
   - 建议：由 Atlas 另立 UI 缺陷任务，在 `AccountsView.vue` 或全局 Vant 主题中为深色定义 `--van-button-plain-background` / `--van-button-default-color`；不在 NIH-260 写集内，不据此打回。
2. **`--ring` 的“降级”写法不生效（未被消费，暂不影响视觉）**
   - 位置：`frontend/css/style.css:152-153`、`frontend-mobile/src/styles/tokens.css:62-63`。
   - 说明：同名自定义属性后声明会覆盖前声明；不支持 `color-mix()` 的浏览器不会回退到前一条 `--ring`，而是在使用处 invalid-at-computed-value-time。当前全仓无 `var(--ring)` 消费点，故无视觉影响。
   - 建议：后续启用焦点环时改用 `@supports (color: color-mix(...))` 包裹，或直接以 `rgba(79,110,247,.16)` 作为值。
3. **`--c-bg-2` 未列入 §三映射表且两端映射不同**：桌面指向 `--bg-2`，移动指向 `--bg`。当前无消费点，不构成验收失败；建议下一版把该 token 纳入映射表或删除，避免同名不同义。
4. **`--font-sans` 两端字体栈字面不同**：桌面 `--font`（含 Hiragino/Microsoft YaHei），移动为含 Segoe UI/Noto Sans CJK 的栈。语义名与平台回退策略一致，属 §三“保留平台回退”的允许范围；若要求严格同栈，需 Atlas 裁定后单独调整。

---

## 6. 最终结论

**通过（PASS）。** `b7a76ef` 在写集、token 命名与取值、浅/深色视觉、构建与运行、回归抽查、业务边界六个维度均满足 `docs/架构/前端UI设计系统.md` §三/§五/§七/§八 与 `docs/规范/coding-standards.md` §十 checklist 第 8 条；无 FAIL 项。§5 的 4 项均为非阻断遗留/改进建议，其中移动深色 plain 按钮对比度为既有缺陷，建议另立任务处理。

LA-UI-02 是否关闭由 Atlas 决定；本 QA 结论独立保留。
