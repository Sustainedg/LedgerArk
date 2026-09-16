/* ============================================================
 * 图标光栅化：把 icons/*.svg 渲染成 PWA 需要的各个尺寸 PNG。
 * ------------------------------------------------------------
 * 为什么不用 Pillow / sharp / ImageMagick：本项目前端是「零构建、零依赖」的，
 * 为了四张图标引入一个图像库不划算。系统里已经有 Chrome，它的排版引擎本来
 * 就是这些 SVG 的最终渲染器（含中文字体回退），直接让它按视口大小光栅化，
 * 得到的就是浏览器里真正会长成的样子。
 *
 * 用法（Windows / macOS / Linux 都一样，零 npm 依赖，只要 Node ≥ 22）：
 *     node frontend/icons/render-icons.cjs
 *
 * 依赖：
 *   - Node ≥ 22（用到全局 WebSocket）
 *   - 本机已装 Chrome；路径不匹配时用 CHROME_PATH 覆盖
 * ============================================================ */
'use strict';
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');
const os = require('os');

const ICONS_DIR = __dirname;

const DEFAULT_CHROME = {
  win32: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  darwin: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
}[process.platform] || 'google-chrome';

const CHROME = process.env.CHROME_PATH || DEFAULT_CHROME;

/* 每一条 = 「哪个 SVG × 多大」。清单里的 sizes 声明必须与这里的 size 一致，
   否则装到桌面上的图标会糊（Chrome 会挑最接近的尺寸再放大）。 */
const TARGETS = [
  { svg: 'icon.svg', out: 'icon-192.png', size: 192 },
  { svg: 'icon.svg', out: 'icon-512.png', size: 512 },
  { svg: 'icon-maskable.svg', out: 'icon-maskable-512.png', size: 512 },
  { svg: 'icon-maskable.svg', out: 'apple-touch-icon.png', size: 180 },
];

const PORT = Number(process.env.CDP_PORT || 9333);
const PROFILE = fs.mkdtempSync(path.join(os.tmpdir(), 'ledgerark-icons-'));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function fileUrl(name) {
  return 'file:///' + path.join(ICONS_DIR, name).replace(/\\/g, '/');
}

async function main() {
  if (!fs.existsSync(CHROME)) throw new Error(`找不到 Chrome：${CHROME}（可用 CHROME_PATH 指定）`);

  const chrome = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--hide-scrollbars',
    /* ⚠️ 这两个是真的不能省：`--window-size` 不给，Chrome 152 的
       `/json/list` 里就只有 background_page / browser_ui，永远等不到 page target
       （写成「Chrome 未就绪」会让人以为是资源问题，其实是参数问题）。
       实际输出尺寸由下面的 Emulation.setDeviceMetricsOverride 决定。 */
    '--window-size=800,800',
    '--no-sandbox', '--disable-dev-shm-usage',
    `--remote-debugging-port=${PORT}`,
    `--user-data-dir=${PROFILE}`,
    'about:blank',
  ], { stdio: 'ignore' });

  let version = null;
  for (let i = 0; i < 60 && !version; i++) {
    try { version = await (await fetch(`http://127.0.0.1:${PORT}/json/version`)).json(); }
    catch { await sleep(500); }
  }
  if (!version) throw new Error('Chrome 未启动（CDP 端口没起来）');
  console.log('chrome:', version.Browser);

  /* ⚠️ `/json/version` 就绪 ≠ `/json/list` 里已经有 page target ——
     立刻取会偶发拿到空列表，报「Cannot read properties of undefined」。
     轮询到出现为止。 */
  let target = null;
  for (let i = 0; i < 40 && !target; i++) {
    const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
    target = list.find((t) => t.type === 'page');
    if (!target) await sleep(250);
  }
  if (!target) throw new Error('Chrome 没有可用的 page target');

  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });

  let seq = 0;
  const pending = new Map();
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
    }
  };
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++seq;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });

  await send('Page.enable');

  /* 关键：把渲染器的默认底色设成全透明。
     不然 SVG 的透明像素会被截成白底 —— 「any」图标贴到深色任务栏上
     就是一块白方块。（不要用 `--default-background-color`：
     实测该开关会让 Chrome 152 的 headless 建不出 page target。） */
  await send('Emulation.setDefaultBackgroundColorOverride',
             { color: { r: 0, g: 0, b: 0, a: 0 } });

  for (const t of TARGETS) {
    /* 视口 = 目标尺寸：SVG 只带 viewBox、没有 width/height，
       在顶层文档里会铺满视口，于是「视口多大，图标就多大」。 */
    await send('Emulation.setDeviceMetricsOverride', {
      width: t.size, height: t.size, deviceScaleFactor: 1, mobile: false,
    });
    await send('Page.navigate', { url: fileUrl(t.svg) });
    await sleep(700);                       // 顶层 SVG 的字体（中文）要等一拍

    /* 必须确认「渲染出来的真的是那张 SVG」。
       顶层 SVG 只要有一个字符不合 XML 规范（最容易踩的：注释里出现连续两个减号，
       连 CSS 变量名都会带进来），Chrome 不抛错、直接把整页换成解析错误提示，
       截图拿到的就是那张错误页 —— 光看输出文件是分辨不出来的。 */
    const root = await send('Runtime.evaluate', {
      expression: 'document.documentElement.tagName', returnByValue: true,
    });
    const tag = (root.result || {}).value;
    if (tag !== 'svg') {
      throw new Error(`${t.svg} 没能作为 SVG 渲染（根元素是 <${tag}>）—— 多半是 XML 写坏了`);
    }

    const { data } = await send('Page.captureScreenshot', { format: 'png' });
    const out = path.join(ICONS_DIR, t.out);
    fs.writeFileSync(out, Buffer.from(data, 'base64'));
    console.log(`  ${t.out.padEnd(24)} ${t.size}×${t.size}  ←  ${t.svg}`);
  }

  ws.close();
  chrome.kill();
  /* Windows 上 Chrome 退出后 profile 里的文件还可能被占用一会儿，
     直接 rmSync 会 EBUSY 抛错 —— 那只是临时目录没清掉，不该让脚本以失败收场。 */
  await sleep(1200);
  try { fs.rmSync(PROFILE, { recursive: true, force: true }); }
  catch (e) { console.log(`（临时 profile 未清理干净，可忽略：${e.code}）`); }
  console.log('图标已生成，落盘在 frontend/icons/');
}

main().catch((e) => { console.error('ERROR', e.message || e); process.exit(1); });
