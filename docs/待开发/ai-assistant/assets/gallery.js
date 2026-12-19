/* LedgerArk · AI 记账搭子 20 款选型画廊
 *
 * 职责：读 window.AI_DEMOS / window.AI_FILTERS，渲染筛选条与卡片，
 * 处理筛选、搜索、随机跳转，以及卡片预览 iframe 的懒加载。
 */
(function () {
  'use strict';

  const demos = window.AI_DEMOS || [];
  const filters = window.AI_FILTERS || [];

  const grid = document.getElementById('grid');
  const filterBox = document.getElementById('filters');
  const searchInput = document.getElementById('search');
  const countEl = document.getElementById('count');
  const emptyEl = document.getElementById('empty');
  const randomBtn = document.getElementById('random');

  const state = { group: 'all', keyword: '' };

  /* ---------- 筛选条 ---------- */
  function renderFilters() {
    filterBox.innerHTML = filters.map(f => `
      <button class="filter-chip${f.key === state.group ? ' active' : ''}" type="button"
              data-group="${f.key}" aria-pressed="${f.key === state.group}">
        ${f.label}<small>${f.count}</small>
      </button>`).join('');
  }

  /* ---------- 卡片 ---------- */
  function cardHtml(d) {
    const tags = (d.tags || []).map(t => `<span>${t}</span>`).join('');
    return `
      <article class="demo-card" data-group="${d.group}"
               data-key="${(d.name + d.sub + d.tags.join('') + d.desc).toLowerCase()}">
        <a class="card-preview" href="${d.file}" target="_blank" rel="noopener"
           style="--c1:${d.swatch[0]}; --c2:${d.swatch[1]}"
           aria-label="打开 ${d.name} demo（新窗口）">
          <div class="mini-phone">
            <iframe data-src="${d.file}?preview=1" title="${d.name} 预览" loading="lazy" tabindex="-1"></iframe>
          </div>
          <span class="card-open"><span>进入体验 →</span></span>
        </a>
        <div class="card-body">
          <div class="card-title-row">
            <span class="card-num">${d.id}</span>
            <h3 class="card-title">${d.name}</h3>
            ${d.rec ? '<span class="rec-badge">推荐</span>' : ''}
          </div>
          <p class="card-sub">${d.sub}</p>
          <p class="card-desc">${d.desc}</p>
          <div class="card-tags">${tags}</div>
          <div class="card-meta">
            <span>布局 <b>${{ hero: '舞台', chat: '对话', dashboard: '数据台', cards: '便当盒', pet: '宠物主场' }[d.layout]}</b></span>
            <span>示例支出 <b>¥${d.spent}</b></span>
            <span>${d.emoji}</span>
          </div>
        </div>
      </article>`;
  }

  function renderCards() {
    const kw = state.keyword.trim().toLowerCase();
    const list = demos.filter(d => {
      const groupOk = state.group === 'all' || d.group === state.group;
      const keyOk = !kw || d.key.indexOf(kw) > -1;
      return groupOk && keyOk;
    });

    grid.innerHTML = list.map(cardHtml).join('');
    emptyEl.hidden = list.length > 0;
    countEl.textContent = '共 ' + list.length + ' 款' + (state.group === 'all' ? '' : ' · 已筛选');
    observePreviews();
  }

  /* ---------- 预览懒加载 ---------- */
  let observer = null;
  function observePreviews() {
    if (!('IntersectionObserver' in window)) {
      grid.querySelectorAll('iframe[data-src]').forEach(f => {
        f.src = f.dataset.src;
        f.removeAttribute('data-src');
      });
      return;
    }
    if (!observer) {
      observer = new IntersectionObserver(entries => {
        entries.forEach(entry => {
          if (!entry.isIntersecting) return;
          const frame = entry.target;
          if (frame.dataset.src) {
            frame.src = frame.dataset.src;
            frame.removeAttribute('data-src');
          }
          observer.unobserve(frame);
        });
      }, { rootMargin: '600px 0px' });
    }
    grid.querySelectorAll('iframe[data-src]').forEach(f => observer.observe(f));
  }

  /* ---------- 交互 ---------- */
  filterBox.addEventListener('click', e => {
    const btn = e.target.closest('[data-group]');
    if (!btn) return;
    state.group = btn.dataset.group;
    renderFilters();
    renderCards();
  });

  searchInput.addEventListener('input', () => {
    state.keyword = searchInput.value;
    renderCards();
  });

  randomBtn.addEventListener('click', () => {
    const d = demos[Math.floor(Math.random() * demos.length)];
    if (!d) return;
    window.open(d.file, '_blank', 'noopener');
  });

  renderFilters();
  renderCards();
})();