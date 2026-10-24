/* ============================================================
 * 极简 Markdown 渲染（备注用）
 * ------------------------------------------------------------
 * 为什么自己写而不是引 marked / markdown-it：
 *   · 前端零构建（原生 ESM，index.html 直接引文件），没有打包器能装 npm 包；
 *   · 只需要「备注」这一个小场景 —— 标题 / 粗斜体 / 列表 / 引用 / 代码 / 链接，
 *     引一个 30KB 的库换这点语法不划算。
 *
 * 🚨 **安全红线：先转义、后渲染。**
 *   不转义直接拼 HTML 就是存储型 XSS —— 备注是用户输入且可能来自导入的备份。
 *   这里的顺序是「escapeHtml → 再做行内替换」，而替换产生的标签是自己写的字面量，
 *   所以用户文本里的 `<script>` 永远只是文本。
 *   链接的 href 还额外过一道 :func:`safeUrl`（挡掉 `javascript:` 这类协议）。
 *
 * 用它渲染的地方见 `views/todo.js`（卡片）与 `forms/todo.js`（编辑预览）。
 * ============================================================ */
import { escapeHtml } from './dom.js';

/** 只放行 http(s) / mailto / tel / 站内相对路径 —— 其余（含 `javascript:`）返回空。 */
function safeUrl(raw) {
  const url = String(raw || '').trim();
  if (!url) return '';
  if (/^(https?:|mailto:|tel:)/i.test(url)) return escapeHtml(url);
  if (/^[/#]/.test(url)) return escapeHtml(url);
  return '';
}

/** 行内元素：**粗** / *斜* / ~~删~~ / `代码` / [链接](url) / ![图](url)。 */
function renderInline(text) {
  let s = escapeHtml(text);

  // 行内代码先抽出来，免得里面的 * _ 被后续规则改写
  const codes = [];
  s = s.replace(/`([^`]+)`/g, (_, code) => {
    codes.push(code);
    return `\u0000${codes.length - 1}\u0000`;
  });

  s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (m, alt, url) => {
    const u = safeUrl(url);
    return u ? `<img class="md-img" src="${u}" alt="${alt}">` : m;
  });
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, label, url) => {
    const u = safeUrl(url);
    return u ? `<a href="${u}" target="_blank" rel="noopener noreferrer">${label}</a>` : m;
  });

  s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/__([^_]+)__/g, '<strong>$1</strong>');
  s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>');
  s = s.replace(/(^|[^_\w])_([^_\n]+)_/g, '$1<em>$2</em>');
  s = s.replace(/~~([^~]+)~~/g, '<del>$1</del>');

  s = s.replace(/\u0000(\d+)\u0000/g, (_, n) => `<code>${codes[Number(n)]}</code>`);
  return s;
}

/**
 * 把备注文本渲染成 HTML 片段。
 *
 * 支持的块级语法：`#` 标题、``` 代码块、`>` 引用、`-` / `1.` 列表、`---` 分隔线、GFM 表格。
 * 单换行按「同一段里的换行」处理（拼 `<br>`）—— 备注大多是随手敲的几行，
 * 让每个换行都成独立段落会拉到很稀疏。
 */
export function renderMarkdown(src) {
  const text = String(src ?? '').replace(/\r\n?/g, '\n');
  if (!text.trim()) return '';
  const lines = text.split('\n');

  let html = '';
  let i = 0;
  let listType = null;   // 当前打开的列表标签：'ul' | 'ol'
  const closeList = () => { if (listType) { html += `</${listType}>`; listType = null; } };
  const openList = (type) => {
    if (listType !== type) { closeList(); html += `<${type}>`; listType = type; }
  };

  while (i < lines.length) {
    const line = lines[i];

    // ``` 代码块（吃掉到闭合围栏为止）
    const fence = /^\s*```/.exec(line);
    if (fence) {
      closeList();
      const buf = [];
      i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) { buf.push(lines[i]); i++; }
      i++;   // 跳过闭合围栏
      html += `<pre class="md-pre"><code>${escapeHtml(buf.join('\n'))}</code></pre>`;
      continue;
    }

    // # 标题
    const heading = /^(#{1,6})\s+(.*)$/.exec(line);
    if (heading) {
      closeList();
      const lvl = heading[1].length;
      html += `<div class="md-h${lvl}">${renderInline(heading[2])}</div>`;
      i++;
      continue;
    }

    // --- 分隔线
    if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      closeList();
      html += '<hr class="md-hr">';
      i++;
      continue;
    }

    // GFM 表格：表头行（含 |）+ 紧跟的分隔行（只含 | - : 和空白，至少一个 -）
    //   | 列1 | 列2 |     ← 表头
    //   |----|----|       ← 分隔（: 对齐）
    //   | a  | b  |       ← 数据行
    if (line.includes('|') && i + 1 < lines.length) {
      const sep = lines[i + 1];
      if (/^\s*\|?[\s:|-]*\|?\s*$/.test(sep) && sep.includes('-') && sep.includes('|')) {
        closeList();
        const parseRow = (r) => r.replace(/^\s*\|/, '').replace(/\|\s*$/, '').split('|').map(c => c.trim());
        const header = parseRow(line);
        const aligns = parseRow(sep).map(c => {
          if (/^:.*:$/.test(c)) return 'center';
          if (/:$/.test(c)) return 'right';
          if (/^:/.test(c)) return 'left';
          return '';
        });
        i += 2;
        let t = '<table class="md-table"><thead><tr>';
        header.forEach((c, ci) => {
          t += '<th' + (aligns[ci] ? ' style="text-align:' + aligns[ci] + '"' : '') + '>' + renderInline(c) + '</th>';
        });
        t += '</tr></thead><tbody>';
        while (i < lines.length && lines[i].includes('|') && !/^\s*$/.test(lines[i])) {
          const row = parseRow(lines[i]);
          t += '<tr>';
          row.forEach((c, ci) => {
            t += '<td' + (aligns[ci] ? ' style="text-align:' + aligns[ci] + '"' : '') + '>' + renderInline(c) + '</td>';
          });
          t += '</tr>';
          i++;
        }
        t += '</tbody></table>';
        html += t;
        continue;
      }
    }

    // > 引用（连续的几行合成一个 blockquote）
    if (/^\s*>\s?/.test(line)) {
      closeList();
      const buf = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
        buf.push(lines[i].replace(/^\s*>\s?/, ''));
        i++;
      }
      html += `<blockquote class="md-quote">${renderInline(buf.join('\n')).replace(/\n/g, '<br>')}</blockquote>`;
      continue;
    }

    // - / * / + 无序列表
    const ul = /^\s*[-*+]\s+(.*)$/.exec(line);
    if (ul) {
      openList('ul');
      html += `<li>${renderInline(ul[1])}</li>`;
      i++;
      continue;
    }

    // 1. 有序列表
    const ol = /^\s*\d+\.\s+(.*)$/.exec(line);
    if (ol) {
      openList('ol');
      html += `<li>${renderInline(ol[1])}</li>`;
      i++;
      continue;
    }

    // 空行
    if (/^\s*$/.test(line)) { closeList(); i++; continue; }

    // 普通段落：连续的文本行合成一段，行内换行拼 <br>
    closeList();
    const para = [];
    while (i < lines.length && !/^\s*$/.test(lines[i])) {
      const cur = lines[i];
      if (/^\s*(```|#{1,6}\s|>\s?|[-*+]\s|\d+\.\s|(-{3,}|\*{3,}|_{3,})\s*$)/.test(cur)) break;
      /* 表格起始：当前行含 | 且下一行是分隔行 → 别让段落把表头吃掉 */
      if (cur.includes('|') && i + 1 < lines.length) {
        const _sep = lines[i + 1];
        if (/^\s*\|?[\s:|-]*\|?\s*$/.test(_sep) && _sep.includes('-') && _sep.includes('|')) break;
      }
      para.push(renderInline(cur));
      i++;
    }
    html += `<div class="md-p">${para.join('<br>')}</div>`;
  }

  closeList();
  return html;
}
