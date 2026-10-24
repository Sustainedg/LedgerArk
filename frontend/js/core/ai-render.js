/* ============================================================
 * AI 消息内容渲染器 —— Markdown 基线 + 可扩展组件管线
 * ------------------------------------------------------------
 * 设计目标（2026-10-24 用户要求）：
 *   ① AI 助手回复以 **Markdown** 渲染（标题 / 列表 / 代码块 / 表格 / 引用 / 链接），
 *     不再是 escapeHtml 后的纯文本。
 *   ② 架构上为后期「地图 / 图表 / 表格 / 富交互」等组件留出扩展点 ——
 *     AI 输出形如 ```chart / ```map / ```table 的围栏代码块时，由**已注册的
 *     组件渲染器**接管，而不是当成普通代码块显示。未注册的围栏语言仍走 Markdown
 *     的 <pre><code>。
 *
 * ════════════════════════════════════════════════════════════
 * 架构
 * ════════════════════════════════════════════════════════════
 *
 *   ┌─────────────────────────────────────────────┐
 *   │ renderAiContent(text)                        │  ← 入口（ai-assistant.js 调）
 *   │   1. splitBlocks(text) → [text, fence, …]    │     按 ```lang 围栏切块
 *   │   2. text 块 → renderMarkdown()（core/markdown.js） │
 *   │   3. fence 块：lang 命中注册表 → 组件渲染器     │
 *   │                   未命中 → 回退 Markdown 代码块 │
 *   │   4. 拼接 → HTML 字符串                        │
 *   └─────────────────────────────────────────────┘
 *
 *   组件注册：registerAiBlockRenderer('chart', (src, meta) => html)
 *   渲染后钩子：addAiPostRenderHook(fn)  →  aiPostRender(container)
 *     （给需要 DOM 就位后才能初始化的交互组件用，如 Chart.js / Leaflet）
 *
 * ════════════════════════════════════════════════════════════
 * 如何新增一个组件（示例：图表）
 * ════════════════════════════════════════════════════════════
 *
 *   // 在某个视图模块的顶层（只需 import 一次）：
 *   import { registerAiBlockRenderer, addAiPostRenderHook } from '../core/ai-render.js';
 *
 *   registerAiBlockRenderer('chart', (src) => {
 *     // src 是围栏里的原始文本（通常是 JSON）
 *     const id = 'ai-chart-' + Math.random().toString(36).slice(2);
 *     return '<div class="ai-component ai-chart" id="' + id + '" data-chart="'
 *          + escapeHtml(src) + '"></div>';
 *   });
 *
 *   addAiPostRenderHook((container) => {
 *     container.querySelectorAll('.ai-chart:not([data-init])').forEach(el => {
 *       el.dataset.init = '1';
 *       const spec = JSON.parse(el.dataset.chart);
 *       // 用 vendor/chart.umd.min.js 渲染…
 *     });
 *   });
 *
 *   AI 只要在回复里输出 ```chart\n{ "type": "bar", … }\n``` 即可。
 *
 * 安全：组件渲染器拿到的 src 是**原始文本**（未转义），渲染器自己负责 escapeHtml。
 *       Markdown 文本块走 core/markdown.js，它内部已先转义后替换（见其文件头注释）。
 * ============================================================ */
import { renderMarkdown } from './markdown.js';

/* ---------- 组件注册表 ---------- */
/* key: 语言标签（小写），value: (source, meta) => htmlString | null
 *   返回 null / 空串 → 回退到普通 Markdown 代码块 */
const blockRenderers = new Map();

/** 注册一个围栏代码块组件渲染器。
 *  lang  围栏语言标签（如 'chart'、'map'、'table'），大小写不敏感。
 *  renderer  (source: string, meta: { lang: string }) => string | null
 *  返回一个取消注册的函数（方便测试 / 模块关停时清理）。 */
export function registerAiBlockRenderer(lang, renderer) {
  if (typeof lang !== 'string' || !lang || typeof renderer !== 'function') return () => {};
  const key = lang.toLowerCase();
  blockRenderers.set(key, renderer);
  return () => blockRenderers.delete(key);
}

/** 取消注册。 */
export function unregisterAiBlockRenderer(lang) {
  blockRenderers.delete(String(lang).toLowerCase());
}

/** 当前已注册的语言标签（调试 / 文档用）。 */
export function aiBlockRendererLangs() {
  return Array.from(blockRenderers.keys());
}

/* ---------- 渲染后钩子 ---------- */
/* 给需要「DOM 已就位」才能初始化的交互组件用（Chart.js / Leaflet / 自定义动画）。
 * renderMount 把 innerHTML 写完后会调 aiPostRender(container)，钩子按注册顺序跑。 */
const postRenderHooks = [];

/** 注册一个渲染后钩子。返回取消函数。 */
export function addAiPostRenderHook(fn) {
  if (typeof fn !== 'function') return () => {};
  postRenderHooks.push(fn);
  return () => {
    const i = postRenderHooks.indexOf(fn);
    if (i >= 0) postRenderHooks.splice(i, 1);
  };
}

/** 在消息容器 innerHTML 写完后调用 —— 初始化所有交互组件占位。 */
export function aiPostRender(container) {
  if (!container || !container.querySelectorAll) return;
  for (const fn of postRenderHooks) {
    try { fn(container); } catch (err) { console.error('[ai-render] postRender hook 异常', err); }
  }
}

/* ---------- 核心：renderAiContent ---------- */

/** 把 Markdown HTML 包一层 .ai-md.md-body 作用域（CSS 靠这两个类定位）。 */
function wrapMd(html) {
  return html ? '<div class="ai-md md-body">' + html + '</div>' : '';
}

/**
 * 把 AI 助手的回复内容渲染成 HTML。
 *
 * 流程：按 ```lang 围栏把内容切成「文本块 / 围栏块」交替的段；
 *   · 文本块 → renderMarkdown（标题 / 列表 / 表格 / 引用 / 行内格式）
 *   · 围栏块 lang 命中注册表 → 组件渲染器
 *   · 围栏块 lang 未命中 → 原样塞回 Markdown 文本（renderMarkdown 会画成 <pre><code>）
 *
 * 没有注册任何组件时走**快路径**：整段直接 renderMarkdown，不做切块。
 */
export function renderAiContent(content) {
  const text = String(content == null ? '' : content);
  if (!text.trim()) return '';

  /* 快路径：无组件注册 → 直接 Markdown，省掉切块开销 */
  if (!blockRenderers.size) return wrapMd(renderMarkdown(text));

  const lines = text.replace(/\r\n?/g, '\n').split('\n');
  let out = '';
  let mdBuf = [];           // 攒着连续的「非组件」行，攒够一把再 renderMarkdown

  const flushMd = () => {
    if (mdBuf.length) {
      out += wrapMd(renderMarkdown(mdBuf.join('\n')));
      mdBuf = [];
    }
  };

  let i = 0;
  while (i < lines.length) {
    /* 围栏检测：与 core/markdown.js 同口径（^\s*```），额外抓语言标签 */
    const fence = /^\s*```(\w*)/.exec(lines[i]);
    if (fence) {
      const lang = (fence[1] || '').toLowerCase();
      const buf = [];
      i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) { buf.push(lines[i]); i++; }
      i++;   // 跳过闭合围栏

      const renderer = blockRenderers.get(lang);
      if (renderer) {
        flushMd();
        let rendered = '';
        try { rendered = renderer(buf.join('\n'), { lang }); }
        catch (err) {
          console.error('[ai-render] 组件渲染异常 lang=' + lang, err);
          /* 渲染器炸了 → 回退成普通代码块，别让一条消息整段白屏 */
          mdBuf.push('```' + lang);
          mdBuf.push(...buf);
          mdBuf.push('```');
          continue;
        }
        if (rendered) out += rendered;
      } else {
        /* 未注册的围栏语言 → 原样塞回 Markdown 文本，由 renderMarkdown 画成 <pre> */
        mdBuf.push('```' + lang);
        mdBuf.push(...buf);
        mdBuf.push('```');
      }
    } else {
      mdBuf.push(lines[i]);
      i++;
    }
  }
  flushMd();
  return out;
}
