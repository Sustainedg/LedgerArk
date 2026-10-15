# vendor/ · 第三方前端依赖（本地托管）

这里的文件**不要手改**，它们是上游库的构建产物。之所以从 CDN 改为本地托管，
原因见 `index.html` 里那段注释（CDN 不进SW 缓存 + 同步阻塞首屏）。

## 文件与版本

| 文件 | 上游 | 版本 | 许可证 |
|---|---|---|---|
| `gridstack.min.css` | gridstack | 11.2.0 | MIT |
| `gridstack-all.js` | gridstack | 11.2.0 | MIT |
| `chart.umd.min.js` | chart.js | 4.4.4 | MIT |

## 再生成方式

升级版本时改下面命令里的版本号，重新下载并覆盖即可（三个文件都要换，
且gridstack 的 css 与 js 必须同版本）：

```bash
cd frontend/vendor
V=11.2.0
curl -sSLO "https://cdn.jsdelivr.net/npm/gridstack@$V/dist/gridstack.min.css"
curl -sSLO "https://cdn.jsdelivr.net/npm/gridstack@$V/dist/gridstack-all.js"
curl -sSLO "https://cdn.jsdelivr.net/npm/chart.js@4.4.4/dist/chart.umd.min.js"
```

换完后建议做两件事：

1. 在 `backend/app/main.py` 的 `IMMUTABLE_DIRS` / `IMMUTABLE_CACHE_CONTROL` 那两行注释里记一笔新版本日期；
2. 改版本**必须**同时把 `index.html` 里 `js/app.js?v=N` 的 `N` 加一
   —— `vendor/` 的 URL 不变，浏览器与 SW 都会按老缓存处理，
   靠 `?v=` 这个缓存闸通知不到它们（见 `index.html` 末尾的说明）。
