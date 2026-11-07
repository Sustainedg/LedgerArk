# NIH-262 / LA-UI-03 证据包

- 项目：LedgerArk（`projectId 2a2bd23a-aa9b-4f98-9d73-cd987d9313c5`）
- 基线：`b7a76ef`（NIH-260 令牌统一落库后的版本）
- 范围：桌面登录 / 工作台 / 流水明细；移动登录 / 账户 / 全部交易
- 截图环境：Playwright + Chromium 131 headless，`/api/**` 由 mock 拦截（`serviceWorkers: 'block'`，避免 PWA 缓存绕过）
- 视口：360×900、768×900、1280×900（桌面）；360/768/1280 与 390×844（移动）
- 主题：浅色

## 目录

- `before/`：基线 `b7a76ef` 的三处页面 × 三档视口（18 张）
- `after/`：本任务实现后的截图（53 张）
  - `desktop-{login,dashboard,tx}-*`：正常态
  - `*-empty-* / *-error-* / *-partial-* / *-loading-*`：空 / 错误 / 部分失败 / 加载
  - `desktop-tx-filter-open-*`：筛选栏展开（360/768/1280）
  - `kx-*`：键盘焦点与弹窗关闭后的焦点回归
- `verify-browser.txt`：真实浏览器断言日志（溢出、标题截断、Tab 顺序、focus-visible、弹窗语义/ESC、触控目标）

## 复现命令

桌面静态服务（仓库根）：

```bash
python3 -m http.server 8099 --bind 127.0.0.1 --directory frontend
```

移动构建（产物只写 /tmp，不碰仓库 dist）：

```bash
cd frontend-mobile
ESBUILD_BINARY_PATH=/tmp/esbuild-ui03 npm run build -- --outDir /tmp/ledgerark-ui03-dist --emptyOutDir
python3 -m http.server 4173 --bind 127.0.0.1 --directory /tmp/ui03-mobile   # m -> dist
```

截图与断言脚本（/tmp，Mock API 在脚本内）：

```bash
node /tmp/ui03-browser/shot.js          # after 截图
node /tmp/ui03-browser/shot-before.js   # before 截图（静态服务指向 /tmp/ui03-before/frontend）
node /tmp/ui03-browser/verify.js        # 键盘/溢出/触控断言
```

## 状态检查表

| 页面 | loading | empty | error | disabled/无权限 | partial |
| --- | --- | --- | --- | --- | --- |
| 桌面登录 | 提交中按钮 spinner + `aria-busy`（代码路径，无独立截图） | 不适用（表单页） | 表单内 `#auth-error role=alert`（截图 `desktop-login-error-*`） | 提交中禁用输入与按钮 | 不适用 |
| 桌面工作台 | 首屏由 registry 加载占位（`desktop-tx-loading-1280` 同类） | `desktop-dashboard-empty-*` | `desktop-dashboard-error-*` | 无账户即空态引导 | `desktop-dashboard-partial-*` |
| 桌面流水 | 首屏 registry 占位；重试/刷新骨架（`desktop-tx-loading-1280`） | `desktop-tx-filtered-empty-*`（有筛选→清除筛选） | 刷新失败保留旧数据 + `state-partial` + 重试（`desktop-tx-partial-error-1280`） | 无 | 同上 partial |
| 移动登录 | 按钮「登录中…」+ `aria-busy` | 不适用 | `mobile-login-error-360` + `kx-mobile-login-validation` | 提交中禁用输入 | 不适用 |
| 移动账户 | `mc-state-loading` 骨架 | `mobile-accounts-empty-*` | `mobile-accounts-error-*` | 企业账本 → `StatePanel kind=disabled`（代码路径） | 不适用 |
| 移动全部交易 | `mobile-tx-loading-390` | `mobile-tx-empty-*` / 搜索无结果 `mobile-tx-search-empty-390` | `mobile-tx-error-*` | 无 | 无（单请求页） |

## 键盘路径（实测）

- 桌面登录：Tab 顺序 `用户名 → 密码 → 显示密码 → 登录 → 主题切换`，焦点环 `2px solid` 可见；Tablist 支持 `←/→/Home/End`，`aria-selected` 同步。
- 桌面登录错误：提交后 `#auth-error`（`role=alert`、`aria-live=assertive`）显示「用户名或密码不正确」。
- 桌面流水：`筛选` 按钮 `aria-expanded/aria-controls` 同步，展开后 Tab 进入导出格式 → 导出 → 导入 → 类型筛选；键盘焦点环 2px。
- 桌面弹窗（编辑流水）：`role=dialog`、`aria-modal=true`、`aria-labelledby` 生效；`Esc` 关闭后焦点回到触发按钮 `[data-act=edit-tx]`。
- 移动登录：空表单提交后焦点自动落到 `#auth-username`，`aria-invalid=true`，`#auth-error` 为 `role=alert`。
- 移动搜索：`#tx-search` 有 `label[for]`、外层 `role=search`；键盘聚焦时容器显示强调色描边 + `--ring`。
- 移动账户顶栏：4 个图标按钮均有 `aria-label`，尺寸 ≥40×40；状态面板按钮 44px 高。

## 已知限制

1. 后端未在本次环境启动（系统 Python 无 FastAPI 依赖），截图与断言使用与后端响应同形状的 Mock；未跑 `frontend/tests/e2e_test.py` 的真实后端路径。
2. 桌面首屏 loading 由 `registry` 的通用「加载中…」占位承担（不在本任务写集）；视图内骨架用于刷新/重试路径。
3. 移动端在「后端整体不可用」时，根组件 `App.vue` 仍会额外弹一次 Vant Toast（`App.vue` 不在本任务写集），与页面内联错误态短暂重复；Toast 2 秒后消失，已截图记录。
4. 深色主题本次只调整了 `--muted` 值（静态对比度：浅色 5.02:1、深色 6.96/5.71:1），未单独截图；深色可在设置页切换后复核。
5. 完成定义要求 Atlas 边界复核 + QA 独立复核；本证据包不构成自审通过。
