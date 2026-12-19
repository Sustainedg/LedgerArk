/* AI 助手动物形象生成器 · 20 只 SVG 小动物
 *
 * 设计约定：
 *   - 每只动物都是 200×200 的扁平 SVG，靠 CSS 做呼吸、眨眼、耳朵摆动；
 *   - 颜色写在调色板里，不依赖外部图片/字体/网络；
 *   - 每个实例生成唯一渐变 id，避免同页多个 SVG 互相串色；
 *   - 只用 <g class="m-eye / m-ear / m-tail"> 暴露动画钩子。
 *
 * 用法：
 *   const svg = window.Mascots.render('cat')   // 返回字符串
 *   window.Mascots.list                        // ['cat', 'shiba', ...]
 */
(function () {
  'use strict';

  let uid = 0;

  const PALETTE = {
    cat:      { label: '橘猫', fur: '#f2a257', fur2: '#ffd59b', light: '#fff2df', dark: '#5a3521', inner: '#ffb3c1', eye: '#3b2417' },
    shiba:    { label: '柴犬', fur: '#e8914f', fur2: '#f7c184', light: '#fff5e3', dark: '#4a2a16', inner: '#f4cda9', eye: '#3a2414' },
    panda:    { label: '熊猫', fur: '#fdfdfb', fur2: '#ffffff', light: '#f5f3ee', dark: '#2c2c2c', inner: '#ffb3c1', eye: '#222222' },
    bunny:    { label: '白兔', fur: '#fdf8f9', fur2: '#ffffff', light: '#fff3f6', dark: '#5a4149', inner: '#ffb7cb', eye: '#4a2f3a' },
    penguin:  { label: '企鹅', fur: '#2b3a4a', fur2: '#43586c', light: '#f6fbff', dark: '#16212c', inner: '#ffb3c1', eye: '#101820' },
    fox:      { label: '狐狸', fur: '#ef8b4d', fur2: '#ffb473', light: '#fff1e4', dark: '#3d2418', inner: '#3a241b', eye: '#2f1b12' },
    owl:      { label: '猫头鹰', fur: '#9b6b3f', fur2: '#c58b52', light: '#f3d9b4', dark: '#3a2717', inner: '#e8b676', eye: '#2a1a0e' },
    otter:    { label: '水獭', fur: '#a9744f', fur2: '#c9956d', light: '#f6e3cf', dark: '#4b3020', inner: '#ffb3c1', eye: '#332116' },
    hamster:  { label: '仓鼠', fur: '#f3c96b', fur2: '#ffe29a', light: '#fff6dd', dark: '#5c431c', inner: '#ffd0c6', eye: '#44301a' },
    koala:    { label: '考拉', fur: '#a9b3b3', fur2: '#c9d2d1', light: '#eef2f1', dark: '#3e4545', inner: '#e3e8e7', eye: '#333b3b' },
    seal:     { label: '海豹', fur: '#cddbe6', fur2: '#e6f0f7', light: '#f8fcff', dark: '#41525f', inner: '#ffb3c1', eye: '#2f3e49' },
    hedgehog: { label: '刺猬', fur: '#e9c9a2', fur2: '#f7dfc0', light: '#fff4e4', dark: '#5a4128', inner: '#7a5538', eye: '#3a2a18' },
    dino:     { label: '小恐龙', fur: '#86c96b', fur2: '#b3e39a', light: '#e9f7d2', dark: '#2f4d2a', inner: '#5a9b4a', eye: '#264021' },
    duck:     { label: '鸭鸭', fur: '#ffd35c', fur2: '#ffe89a', light: '#fff6cf', dark: '#6b4a12', inner: '#ff9f43', eye: '#4a3410' },
    deer:     { label: '小鹿', fur: '#c99a6b', fur2: '#e4bd91', light: '#f9eddc', dark: '#4a3320', inner: '#f3cdb4', eye: '#3a2717' },
    whale:    { label: '小鲸鱼', fur: '#6f9fe8', fur2: '#9cc2ff', light: '#e3efff', dark: '#203a66', inner: '#ffb3c1', eye: '#1d3157' },
    corgi:    { label: '柯基', fur: '#f0a05a', fur2: '#ffc183', light: '#fff6e9', dark: '#4a2c17', inner: '#ffb3c1', eye: '#3a2413' },
    alpaca:   { label: '羊驼', fur: '#f3ede4', fur2: '#fffdf8', light: '#fffaf2', dark: '#5a5044', inner: '#f6cfd6', eye: '#453b31' },
    ferret:   { label: '雪貂', fur: '#c9a27a', fur2: '#e3c39d', light: '#fbf0df', dark: '#3c2c1d', inner: '#5a4229', eye: '#2f2316' },
    octopus:  { label: '章鱼', fur: '#ff6b6b', fur2: '#ff9a8f', light: '#ffe3e0', dark: '#5a1c1c', inner: '#ffd1cc', eye: '#3a1414' }
  };

  const shadow = () => '<ellipse class="m-shadow" cx="100" cy="186" rx="46" ry="9" fill="rgba(30,20,10,.13)"/>';

  const eyes = (color, cy, dx, rx, ry) => {
    cy = cy || 103; dx = dx || 22; rx = rx || 9; ry = ry || 12;
    return `
      <g class="m-eye m-eye-l">
        <ellipse cx="${100 - dx}" cy="${cy}" rx="${rx}" ry="${ry}" fill="${color}"/>
        <circle cx="${100 - dx - 3}" cy="${cy - 4}" r="3.1" fill="#fff" opacity=".95"/>
      </g>
      <g class="m-eye m-eye-r">
        <ellipse cx="${100 + dx}" cy="${cy}" rx="${rx}" ry="${ry}" fill="${color}"/>
        <circle cx="${100 + dx - 3}" cy="${cy - 4}" r="3.1" fill="#fff" opacity=".95"/>
      </g>`;
  };

  const blush = (color, cy) => `
    <ellipse class="m-blush" cx="61" cy="${cy || 118}" rx="10" ry="6" fill="${color || '#ff9fb2'}" opacity=".5"/>
    <ellipse class="m-blush" cx="139" cy="${cy || 118}" rx="10" ry="6" fill="${color || '#ff9fb2'}" opacity=".5"/>`;

  const smile = (color, y) => `
    <path class="m-mouth" d="M92 ${y || 123} q8 9 16 0" fill="none"
      stroke="${color || '#5a3521'}" stroke-width="3" stroke-linecap="round"/>`;

  const catSmile = (color, y) => `
    <path class="m-mouth" d="M100 ${y || 119} q-7 8 -13 2 M100 ${y || 119} q7 8 13 2"
      fill="none" stroke="${color || '#5a3521'}" stroke-width="3" stroke-linecap="round"/>`;

  const whiskers = (color) => `
    <g stroke="${color}" stroke-width="2" stroke-linecap="round" opacity=".45" fill="none">
      <path d="M46 114 q-14 2 -22 8"/><path d="M46 122 q-12 5 -20 14"/>
      <path d="M154 114 q14 2 22 8"/><path d="M154 122 q12 5 20 14"/>
    </g>`;

  const body = (g, light, dark) => `
    <ellipse cx="100" cy="171" rx="43" ry="37" fill="${g}"/>
    <ellipse cx="100" cy="177" rx="25" ry="24" fill="${light}"/>
    ${dark ? `<ellipse cx="100" cy="180" rx="13" ry="9" fill="${dark}" opacity=".08"/>` : ''}
    <ellipse cx="70" cy="190" rx="13" ry="8" fill="${g}"/>
    <ellipse cx="130" cy="190" rx="13" ry="8" fill="${g}"/>`;

  const builders = {
    cat(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        <path class="m-tail" d="M147 170 q41 -5 31 -48 q-5 -19 -22 -10" fill="none"
          stroke="${p.fur}" stroke-width="14" stroke-linecap="round"/>
        <path d="M171 111 q14 4 8 18" fill="none" stroke="${p.light}" stroke-width="9" stroke-linecap="round" opacity=".8"/>
        ${body(g, p.light, p.dark)}
        <path class="m-ear m-ear-l" d="M58 76 L48 27 L91 52 Z" fill="${g}" stroke="${p.fur}" stroke-width="2" stroke-linejoin="round"/>
        <path d="M62 68 L56 40 L82 54 Z" fill="${p.inner}"/>
        <path class="m-ear m-ear-r" d="M142 76 L152 27 L109 52 Z" fill="${g}" stroke="${p.fur}" stroke-width="2" stroke-linejoin="round"/>
        <path d="M138 68 L144 40 L118 54 Z" fill="${p.inner}"/>
        <ellipse cx="100" cy="103" rx="58" ry="50" fill="${g}"/>
        <path d="M100 55 v13 M84 60 l-5 12 M116 60 l5 12" stroke="${p.fur}" stroke-width="6" stroke-linecap="round" opacity=".65"/>
        ${eyes(p.eye)}
        ${blush()}
        <path d="M97 115 h6 l-3 4 z" fill="${p.inner}"/>
        ${catSmile(p.dark)}
        ${whiskers(p.dark)}
        <path d="M83 155 q17 8 34 0" fill="none" stroke="${p.fur}" stroke-width="4" stroke-linecap="round" opacity=".5"/>`;
    },

    shiba(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        <path class="m-tail" d="M149 168 q37 -2 27 -35 q-6 -20 -24 -12 q-12 6 -2 18 q7 8 15 2"
          fill="none" stroke="${p.fur}" stroke-width="15" stroke-linecap="round"/>
        ${body(g, p.light, p.dark)}
        <path class="m-ear m-ear-l" d="M57 72 L53 24 L88 52 Z" fill="${g}"/>
        <path d="M61 62 L58 37 L80 51 Z" fill="${p.inner}"/>
        <path class="m-ear m-ear-r" d="M143 72 L147 24 L112 52 Z" fill="${g}"/>
        <path d="M139 62 L142 37 L120 51 Z" fill="${p.inner}"/>
        <ellipse cx="100" cy="103" rx="57" ry="50" fill="${g}"/>
        <ellipse cx="100" cy="121" rx="34" ry="26" fill="${p.light}"/>
        <circle cx="70" cy="82" r="4" fill="${p.dark}" opacity=".45"/>
        <circle cx="130" cy="82" r="4" fill="${p.dark}" opacity=".45"/>
        ${eyes(p.eye)}
        ${blush('#ff9fb2', 116)}
        <ellipse cx="100" cy="112" rx="6" ry="4" fill="${p.dark}"/>
        <path d="M100 116 v5" stroke="${p.dark}" stroke-width="2.5" stroke-linecap="round"/>
        ${catSmile(p.dark, 121)}
        <path d="M94 128 q6 14 12 0" fill="${p.inner}" stroke="${p.dark}" stroke-width="2" stroke-linejoin="round"/>`;
    },

    panda(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        ${body(g, p.light, p.dark)}
        <ellipse cx="100" cy="171" rx="43" ry="37" fill="${g}"/>
        <ellipse cx="63" cy="156" rx="15" ry="26" fill="${p.dark}" opacity=".9"/>
        <ellipse cx="137" cy="156" rx="15" ry="26" fill="${p.dark}" opacity=".9"/>
        <ellipse cx="100" cy="178" rx="25" ry="23" fill="${p.light}"/>
        <circle class="m-ear m-ear-l" cx="58" cy="57" r="21" fill="${p.dark}"/>
        <circle class="m-ear m-ear-r" cx="142" cy="57" r="21" fill="${p.dark}"/>
        <ellipse cx="100" cy="103" rx="58" ry="50" fill="${g}"/>
        <ellipse cx="76" cy="101" rx="16" ry="20" fill="${p.dark}" transform="rotate(-14 76 101)"/>
        <ellipse cx="124" cy="101" rx="16" ry="20" fill="${p.dark}" transform="rotate(14 124 101)"/>
        <g class="m-eye m-eye-l"><circle cx="77" cy="101" r="6.4" fill="#fff"/><circle cx="77" cy="101" r="3.4" fill="${p.eye}"/></g>
        <g class="m-eye m-eye-r"><circle cx="123" cy="101" r="6.4" fill="#fff"/><circle cx="123" cy="101" r="3.4" fill="${p.eye}"/></g>
        ${blush('#ff9fb2', 119)}
        <ellipse cx="100" cy="113" rx="6" ry="4" fill="${p.dark}"/>
        ${catSmile(p.dark, 120)}
        <path d="M129 126 q18 -14 31 -7 q-6 15 -31 7 z" fill="#6aa35d"/>
        <path d="M132 124 q13 -3 23 -1" stroke="#3f6f3a" stroke-width="2" fill="none"/>`;
    },

    bunny(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        ${body(g, p.light, p.dark)}
        <ellipse class="m-ear m-ear-l" cx="70" cy="45" rx="16" ry="42" fill="${g}" transform="rotate(-12 70 45)"/>
        <ellipse cx="70" cy="47" rx="8" ry="30" fill="${p.inner}" transform="rotate(-12 70 47)"/>
        <ellipse class="m-ear m-ear-r" cx="130" cy="45" rx="16" ry="42" fill="${g}" transform="rotate(12 130 45)"/>
        <ellipse cx="130" cy="47" rx="8" ry="30" fill="${p.inner}" transform="rotate(12 130 47)"/>
        <ellipse cx="100" cy="106" rx="55" ry="48" fill="${g}"/>
        ${eyes(p.eye, 104, 21, 9, 12)}
        ${blush('#ffa8bf', 118)}
        <ellipse cx="100" cy="116" rx="5" ry="3.6" fill="${p.inner}"/>
        ${catSmile(p.dark, 122)}
        <rect x="95.5" y="125" width="5" height="9" rx="2" fill="#fff" stroke="${p.dark}" stroke-width="1.6"/>
        <rect x="101" y="125" width="5" height="9" rx="2" fill="#fff" stroke="${p.dark}" stroke-width="1.6"/>`;
    },

    penguin(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        <ellipse cx="100" cy="170" rx="45" ry="38" fill="${p.fur}"/>
        <ellipse cx="100" cy="176" rx="30" ry="26" fill="${p.light}"/>
        <ellipse class="m-tail" cx="62" cy="174" rx="14" ry="8" fill="${p.fur}" transform="rotate(-24 62 174)"/>
        <ellipse class="m-tail" cx="138" cy="174" rx="14" ry="8" fill="${p.fur}" transform="rotate(24 138 174)"/>
        <ellipse class="m-ear m-ear-l" cx="65" cy="112" rx="10" ry="24" fill="${p.fur}" transform="rotate(18 65 112)"/>
        <ellipse class="m-ear m-ear-r" cx="135" cy="112" rx="10" ry="24" fill="${p.fur}" transform="rotate(-18 135 112)"/>
        <ellipse cx="100" cy="101" rx="55" ry="50" fill="${g}"/>
        <ellipse cx="100" cy="109" rx="38" ry="35" fill="${p.light}"/>
        ${eyes(p.eye, 98, 20)}
        ${blush('#ff9fb2', 114)}
        <path d="M92 116 l8 -6 l8 6 l-8 9 z" fill="${p.inner}" stroke="#d9791f" stroke-width="2" stroke-linejoin="round"/>
        <path d="M100 124 q4 6 9 3" fill="none" stroke="${p.dark}" stroke-width="2" stroke-linecap="round" opacity=".5"/>`;
    },

    fox(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        <path class="m-tail" d="M149 169 q42 -10 30 -52 q-6 -20 -24 -9 q-13 8 -1 18 q11 9 20 0" fill="none"
          stroke="${p.fur}" stroke-width="17" stroke-linecap="round"/>
        <path d="M174 113 q11 2 7 15" fill="none" stroke="${p.light}" stroke-width="11" stroke-linecap="round"/>
        ${body(g, p.light, p.dark)}
        <path class="m-ear m-ear-l" d="M58 76 L46 22 L92 50 Z" fill="${g}"/>
        <path d="M52 30 L60 52 L80 51 Z" fill="${p.inner}"/>
        <path class="m-ear m-ear-r" d="M142 76 L154 22 L108 50 Z" fill="${g}"/>
        <path d="M148 30 L140 52 L120 51 Z" fill="${p.inner}"/>
        <ellipse cx="100" cy="102" rx="57" ry="49" fill="${g}"/>
        <path d="M66 111 q-18 4 -22 24 q14 3 24 -4 z" fill="${p.light}" opacity=".9"/>
        <path d="M134 111 q18 4 22 24 q-14 3 -24 -4 z" fill="${p.light}" opacity=".9"/>
        <ellipse cx="100" cy="124" rx="31" ry="23" fill="${p.light}"/>
        ${eyes(p.eye, 101)}
        ${blush('#ff9fb2', 116)}
        <ellipse cx="100" cy="116" rx="5.5" ry="4" fill="${p.dark}"/>
        ${catSmile(p.dark, 122)}
        ${whiskers(p.dark)}`;
    },

    owl(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        <ellipse cx="100" cy="170" rx="46" ry="38" fill="${g}"/>
        <ellipse cx="100" cy="177" rx="28" ry="24" fill="${p.light}" opacity=".9"/>
        <path class="m-ear m-ear-l" d="M66 68 L52 32 L86 50 Z" fill="${p.fur}" stroke="${p.fur}" stroke-width="2" stroke-linejoin="round"/>
        <path class="m-ear m-ear-r" d="M134 68 L148 32 L114 50 Z" fill="${p.fur}" stroke="${p.fur}" stroke-width="2" stroke-linejoin="round"/>
        <ellipse cx="100" cy="102" rx="58" ry="50" fill="${g}"/>
        <circle cx="76" cy="100" r="27" fill="${p.light}"/>
        <circle cx="124" cy="100" r="27" fill="${p.light}"/>
        ${eyes(p.eye, 101, 22, 10, 13)}
        <ellipse cx="62" cy="120" rx="10" ry="7" fill="${p.inner}" opacity=".7"/>
        <ellipse cx="138" cy="120" rx="10" ry="7" fill="${p.inner}" opacity=".7"/>
        <path d="M92 113 l8 -6 l8 6 l-8 10 z" fill="#e2a33c" stroke="#b97c20" stroke-width="2" stroke-linejoin="round"/>
        <path d="M68 150 q-12 -18 -3 -32 q10 10 10 26" fill="${p.fur}" opacity=".75"/>
        <path d="M132 150 q12 -18 3 -32 q-10 10 -10 26" fill="${p.fur}" opacity=".75"/>`;
    },

    otter(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        ${body(g, p.light, p.dark)}
        <circle class="m-ear m-ear-l" cx="64" cy="67" r="11" fill="${g}"/>
        <circle class="m-ear m-ear-r" cx="136" cy="67" r="11" fill="${g}"/>
        <ellipse cx="100" cy="104" rx="56" ry="48" fill="${g}"/>
        <ellipse cx="100" cy="125" rx="33" ry="24" fill="${p.light}"/>
        ${eyes(p.eye, 102)}
        ${blush('#ff9fb2', 117)}
        <ellipse cx="100" cy="117" rx="6" ry="4" fill="${p.dark}"/>
        ${catSmile(p.dark, 123)}
        ${whiskers(p.dark)}
        <ellipse cx="88" cy="160" rx="20" ry="14" fill="#d9a06a" stroke="#b47b45" stroke-width="2"/>
        <path d="M74 158 q14 -10 28 0 M74 164 q14 10 28 0" fill="none" stroke="#b47b45" stroke-width="2"/>
        <ellipse cx="98" cy="158" rx="11" ry="8" fill="${p.light}"/>
        <ellipse cx="80" cy="172" rx="10" ry="7" fill="${p.fur2}"/>
        <ellipse cx="118" cy="172" rx="10" ry="7" fill="${p.fur2}"/>`;
    },

    hamster(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        ${body(g, p.light, p.dark)}
        <circle class="m-ear m-ear-l" cx="63" cy="66" r="12" fill="${g}"/>
        <circle class="m-ear m-ear-r" cx="137" cy="66" r="12" fill="${g}"/>
        <ellipse cx="100" cy="106" rx="57" ry="49" fill="${g}"/>
        <ellipse cx="70" cy="120" rx="22" ry="17" fill="${p.light}"/>
        <ellipse cx="130" cy="120" rx="22" ry="17" fill="${p.light}"/>
        ${eyes(p.eye, 101, 20, 8, 11)}
        ${blush('#ffb0a0', 126)}
        <ellipse cx="100" cy="116" rx="5" ry="3.6" fill="${p.dark}"/>
        ${catSmile(p.dark, 121)}
        <rect x="95.5" y="124" width="5" height="8" rx="2" fill="#fff" stroke="${p.dark}" stroke-width="1.5"/>
        <rect x="101" y="124" width="5" height="8" rx="2" fill="#fff" stroke="${p.dark}" stroke-width="1.5"/>
        <ellipse cx="112" cy="166" rx="12" ry="8" fill="#7a5538" transform="rotate(-18 112 166)"/>
        <path d="M105 168 q7 -8 14 0" fill="none" stroke="#4f3420" stroke-width="2"/>`;
    },

    koala(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        ${body(g, p.light, p.dark)}
        <circle class="m-ear m-ear-l" cx="55" cy="75" r="29" fill="${g}"/>
        <circle cx="55" cy="75" r="17" fill="${p.light}"/>
        <circle class="m-ear m-ear-r" cx="145" cy="75" r="29" fill="${g}"/>
        <circle cx="145" cy="75" r="17" fill="${p.light}"/>
        <ellipse cx="100" cy="106" rx="54" ry="49" fill="${g}"/>
        ${eyes(p.eye, 104, 21, 8, 11)}
        ${blush('#ffb0c0', 120)}
        <ellipse cx="100" cy="114" rx="10" ry="12" fill="${p.dark}"/>
        <path d="M100 126 q-6 8 -12 2 M100 126 q6 8 12 2" fill="none" stroke="${p.dark}" stroke-width="2.6" stroke-linecap="round"/>`;
    },

    seal(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        <ellipse cx="100" cy="166" rx="50" ry="43" fill="${g}"/>
        <ellipse cx="100" cy="176" rx="31" ry="27" fill="${p.light}"/>
        <ellipse class="m-tail" cx="148" cy="174" rx="16" ry="9" fill="${p.fur2}" transform="rotate(18 148 174)"/>
        <ellipse class="m-tail" cx="52" cy="174" rx="16" ry="9" fill="${p.fur2}" transform="rotate(-18 52 174)"/>
        <ellipse cx="100" cy="103" rx="54" ry="49" fill="${g}"/>
        <ellipse cx="100" cy="123" rx="34" ry="23" fill="${p.light}"/>
        ${eyes(p.eye, 101)}
        ${blush('#ff9fb2', 116)}
        <ellipse cx="100" cy="115" rx="6" ry="4" fill="${p.dark}"/>
        ${catSmile(p.dark, 121)}
        ${whiskers(p.dark)}
        <path d="M113 158 q12 -6 20 0 q-4 9 -20 0 z" fill="#7fd8e8" stroke="#4ba7b9" stroke-width="2"/>
        <circle cx="128" cy="156" r="2" fill="#2f7f8c"/>`;
    },

    hedgehog(p) {
      const g = `url(#g-${p.id})`;
      const spikes = Array.from({ length: 11 }, (_, i) => {
        const a = -78 + i * 15.6;
        return `<path d="M100 66 L${100 + 60 * Math.cos((a - 90) * Math.PI / 180)} ${66 + 60 * Math.sin((a - 90) * Math.PI / 180)} L${100 + 48 * Math.cos((a - 84) * Math.PI / 180)} ${66 + 48 * Math.sin((a - 84) * Math.PI / 180)} Z" fill="${p.inner}"/>`;
      }).join('');
      return `
        ${shadow()}
        ${body(g, p.light, p.dark)}
        <g class="m-tail">${spikes}</g>
        <circle cx="58" cy="92" r="15" fill="${p.inner}"/>
        <circle cx="142" cy="92" r="15" fill="${p.inner}"/>
        <ellipse cx="100" cy="111" rx="50" ry="43" fill="${g}"/>
        ${eyes(p.eye, 108, 19, 8, 11)}
        ${blush('#ffb0a0', 126)}
        <path d="M94 120 q6 5 12 0 l-6 7 z" fill="${p.dark}"/>
        ${smile(p.dark, 129)}
        <path d="M131 146 q16 -12 28 -4 q-4 14 -28 4 z" fill="#6aa35d"/>
        <path d="M135 145 q12 -3 20 -1" stroke="#3f6f3a" stroke-width="2" fill="none"/>`;
    },

    dino(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        <path class="m-tail" d="M148 170 q36 -4 30 -30 q-4 -12 -16 -6" fill="none" stroke="${p.fur}" stroke-width="16" stroke-linecap="round"/>
        ${body(g, p.light, p.dark)}
        <path class="m-ear m-ear-l" d="M76 62 L70 34 L92 52 Z" fill="${p.inner}"/>
        <path class="m-ear m-ear-r" d="M124 62 L130 34 L108 52 Z" fill="${p.inner}"/>
        <ellipse cx="100" cy="105" rx="56" ry="48" fill="${g}"/>
        <ellipse cx="100" cy="126" rx="35" ry="21" fill="${p.light}"/>
        <ellipse cx="74" cy="124" rx="4" ry="3" fill="${p.dark}"/>
        <ellipse cx="126" cy="124" rx="4" ry="3" fill="${p.dark}"/>
        ${eyes(p.eye, 101, 21, 8, 11)}
        ${blush('#ffb0a0', 116)}
        <path d="M88 118 q12 10 24 0" fill="none" stroke="${p.dark}" stroke-width="3" stroke-linecap="round"/>
        <path d="M60 150 q-14 4 -12 12 q10 2 16 -6" fill="${p.fur}" stroke="${p.dark}" stroke-width="2"/>
        <path d="M140 150 q14 4 12 12 q-10 2 -16 -6" fill="${p.fur}" stroke="${p.dark}" stroke-width="2"/>`;
    },

    duck(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        <ellipse cx="100" cy="170" rx="45" ry="37" fill="${g}"/>
        <ellipse cx="100" cy="178" rx="28" ry="23" fill="${p.light}"/>
        <ellipse class="m-ear m-ear-l" cx="60" cy="178" rx="20" ry="10" fill="${p.fur2}" transform="rotate(-20 60 178)"/>
        <ellipse class="m-ear m-ear-r" cx="140" cy="178" rx="20" ry="10" fill="${p.fur2}" transform="rotate(20 140 178)"/>
        <ellipse cx="100" cy="103" rx="55" ry="49" fill="${g}"/>
        <path d="M95 54 q6 -18 18 -10 q-4 10 -8 12" fill="${p.fur}" stroke="${p.fur}" stroke-width="2"/>
        ${eyes(p.eye, 100, 21)}
        ${blush('#ff9f7a', 116)}
        <path d="M84 118 q16 -8 32 0 q-4 14 -16 14 q-12 0 -16 -14 z" fill="${p.inner}" stroke="#e58428" stroke-width="2"/>
        <path d="M88 122 q12 5 24 0" fill="none" stroke="#c96c1b" stroke-width="2"/>
        <path d="M120 156 q16 6 18 -10 q-12 -6 -20 2" fill="${p.fur2}" opacity=".8"/>`;
    },

    deer(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        ${body(g, p.light, p.dark)}
        <path class="m-ear m-ear-l" d="M64 58 q-16 -30 -28 -18 q-4 14 10 24" fill="none" stroke="#8a5f3c" stroke-width="7" stroke-linecap="round"/>
        <path d="M50 34 q-10 -8 -16 -2 M46 42 q-12 0 -16 6" fill="none" stroke="#8a5f3c" stroke-width="5" stroke-linecap="round"/>
        <path class="m-ear m-ear-r" d="M136 58 q16 -30 28 -18 q4 14 -10 24" fill="none" stroke="#8a5f3c" stroke-width="7" stroke-linecap="round"/>
        <path d="M150 34 q10 -8 16 -2 M154 42 q12 0 16 6" fill="none" stroke="#8a5f3c" stroke-width="5" stroke-linecap="round"/>
        <ellipse class="m-ear m-ear-l" cx="62" cy="85" rx="14" ry="8" fill="${p.fur}" transform="rotate(-28 62 85)"/>
        <ellipse class="m-ear m-ear-r" cx="138" cy="85" rx="14" ry="8" fill="${p.fur}" transform="rotate(28 138 85)"/>
        <ellipse cx="100" cy="108" rx="50" ry="47" fill="${g}"/>
        <ellipse cx="100" cy="127" rx="29" ry="21" fill="${p.light}"/>
        <circle cx="84" cy="76" r="2.4" fill="${p.light}" opacity=".9"/>
        <circle cx="116" cy="80" r="2.2" fill="${p.light}" opacity=".9"/>
        <circle cx="100" cy="72" r="2" fill="${p.light}" opacity=".9"/>
        ${eyes(p.eye, 105, 20, 8, 11)}
        ${blush('#ffb0b0', 121)}
        <ellipse cx="100" cy="119" rx="5" ry="3.6" fill="${p.dark}"/>
        ${catSmile(p.dark, 125)}`;
    },

    whale(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        <ellipse cx="100" cy="158" rx="62" ry="48" fill="${g}"/>
        <path d="M38 160 q-22 4 -28 20 q22 4 34 -10" fill="${p.fur2}"/>
        <ellipse cx="100" cy="168" rx="42" ry="30" fill="${p.light}" opacity=".9"/>
        <ellipse class="m-tail" cx="156" cy="124" rx="18" ry="10" fill="${p.fur2}" transform="rotate(-28 156 124)"/>
        <path d="M100 112 q2 -22 0 -34" stroke="${p.fur}" stroke-width="6" stroke-linecap="round" fill="none"/>
        <path class="m-spout" d="M100 74 q-12 -14 -18 -28 M100 74 q0 -20 2 -30 M100 74 q12 -14 18 -28" fill="none" stroke="#7fd8e8" stroke-width="4" stroke-linecap="round" opacity=".8"/>
        ${eyes(p.eye, 133, 23, 7, 9)}
        ${blush('#ff9fb2', 149)}
        <path d="M92 150 q8 8 16 0" fill="none" stroke="${p.dark}" stroke-width="3" stroke-linecap="round"/>
        <path d="M130 105 q8 -10 16 -4 q-4 10 -16 4 z" fill="#ffd479"/>
        <path d="M58 196 q8 6 16 0 M126 196 q8 6 16 0" fill="none" stroke="${p.fur2}" stroke-width="4" stroke-linecap="round" opacity=".7"/>`;
    },

    corgi(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        <path class="m-tail" d="M148 168 q28 -6 22 -24 q-2 -8 -12 -4" fill="none" stroke="${p.fur}" stroke-width="13" stroke-linecap="round"/>
        ${body(g, p.light, p.dark)}
        <path class="m-ear m-ear-l" d="M58 70 L50 20 L90 48 Z" fill="${g}"/>
        <path d="M62 60 L57 34 L82 50 Z" fill="${p.inner}"/>
        <path class="m-ear m-ear-r" d="M142 70 L150 20 L110 48 Z" fill="${g}"/>
        <path d="M138 60 L143 34 L118 50 Z" fill="${p.inner}"/>
        <ellipse cx="100" cy="103" rx="56" ry="49" fill="${g}"/>
        <path d="M100 58 q-12 22 0 44 q12 -22 0 -44" fill="${p.light}"/>
        <ellipse cx="100" cy="124" rx="33" ry="23" fill="${p.light}"/>
        ${eyes(p.eye, 100)}
        ${blush('#ff9f8a', 116)}
        <ellipse cx="100" cy="114" rx="6" ry="4" fill="${p.dark}"/>
        ${catSmile(p.dark, 120)}
        <path d="M94 127 q6 18 14 2" fill="${p.inner}" stroke="#d4695a" stroke-width="2"/>
        <path d="M72 150 q-10 8 0 14 M128 150 q10 8 0 14" fill="none" stroke="${p.light}" stroke-width="4" stroke-linecap="round" opacity=".8"/>`;
    },

    alpaca(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        <ellipse cx="100" cy="170" rx="45" ry="39" fill="${g}"/>
        <ellipse cx="100" cy="178" rx="29" ry="25" fill="${p.light}"/>
        <ellipse cx="100" cy="136" rx="23" ry="34" fill="${g}"/>
        <path d="M74 58 q-6 -24 8 -30 q6 14 2 30" fill="${p.fur2}"/>
        <path d="M126 58 q6 -24 -8 -30 q-6 14 -2 30" fill="${p.fur2}"/>
        <circle cx="100" cy="98" r="56" fill="${g}"/>
        <circle cx="66" cy="70" r="20" fill="${g}"/>
        <circle cx="134" cy="70" r="20" fill="${g}"/>
        <circle cx="100" cy="58" r="22" fill="${g}"/>
        <circle cx="79" cy="64" r="16" fill="${p.fur2}" opacity=".65"/>
        <circle cx="121" cy="64" r="16" fill="${p.fur2}" opacity=".65"/>
        <path d="M78 74 q10 -14 22 -2 q10 -14 22 0 q-10 16 -22 8 q-10 8 -22 -6" fill="${p.fur2}"/>
        ${eyes(p.eye, 102, 21, 8, 11)}
        ${blush('#f6b5bf', 118)}
        <ellipse cx="100" cy="116" rx="5" ry="3.6" fill="${p.dark}"/>
        ${catSmile(p.dark, 122)}
        <path d="M84 154 q16 8 32 0" fill="none" stroke="${p.fur2}" stroke-width="5" stroke-linecap="round" opacity=".8"/>`;
    },

    ferret(p) {
      const g = `url(#g-${p.id})`;
      return `
        ${shadow()}
        <path class="m-tail" d="M149 168 q40 -4 32 -35 q-6 -16 -20 -8" fill="none" stroke="${p.fur}" stroke-width="15" stroke-linecap="round"/>
        ${body(g, p.light, p.dark)}
        <circle class="m-ear m-ear-l" cx="66" cy="68" r="13" fill="${g}"/>
        <circle class="m-ear m-ear-r" cx="134" cy="68" r="13" fill="${g}"/>
        <ellipse cx="100" cy="104" rx="55" ry="48" fill="${g}"/>
        <path d="M58 96 q10 -15 27 -10 q-6 15 -27 10 z" fill="${p.inner}"/>
        <path d="M142 96 q-10 -15 -27 -10 q6 15 27 10 z" fill="${p.inner}"/>
        <ellipse cx="100" cy="124" rx="33" ry="23" fill="${p.light}"/>
        <rect class="m-visor" x="62" y="91" width="76" height="20" rx="10" fill="#0c1a12" stroke="#7dff8f" stroke-width="2"/>
        <path d="M70 101 h22 M108 101 h22" stroke="#7dff8f" stroke-width="3" stroke-linecap="round" opacity=".9"/>
        <circle cx="80" cy="101" r="2.5" fill="#e9ffe9"/>
        <circle cx="120" cy="101" r="2.5" fill="#e9ffe9"/>
        <ellipse cx="100" cy="120" rx="6" ry="4" fill="${p.dark}"/>
        ${catSmile(p.dark, 126)}
        ${whiskers(p.dark)}`;
    },

    octopus(p) {
      const g = `url(#g-${p.id})`;
      const legs = [58, 72, 86, 100, 114, 128, 142].map((x, i) => {
        const bend = i % 2 ? 10 : -10;
        return `<path class="m-tentacle" d="M${x} 154 q${bend} 20 ${bend * 1.6} 32 q12 4 16 -6 q-4 -18 -6 -28" fill="${p.fur}" opacity="${0.78 + i * 0.02}"/>`;
      }).join('');
      return `
        ${shadow()}
        ${legs}
        <ellipse cx="100" cy="107" rx="57" ry="51" fill="${g}"/>
        ${eyes(p.eye, 103, 21, 9, 12)}
        ${blush('#ff9fb2', 120)}
        <path d="M92 124 q8 9 16 0" fill="none" stroke="${p.dark}" stroke-width="3" stroke-linecap="round"/>
        <circle cx="66" cy="72" r="4" fill="#ffd479"/>
        <circle cx="134" cy="78" r="3" fill="#7fd8e8"/>
        <circle cx="118" cy="64" r="2.5" fill="#ffd479"/>
        <path d="M72 158 q6 10 14 4 M128 158 q-6 10 -14 4" fill="none" stroke="${p.fur2}" stroke-width="4" stroke-linecap="round"/>`;
    }
  };

  window.Mascots = {
    render(species) {
      const key = builders[species] ? species : 'cat';
      const base = PALETTE[key];
      const p = Object.assign({}, base, { id: ++uid, species: key });
      const defs = `
        <defs>
          <radialGradient id="g-${p.id}" cx="34%" cy="24%" r="82%">
            <stop offset="0" stop-color="${p.fur2}"/>
            <stop offset="1" stop-color="${p.fur}"/>
          </radialGradient>
        </defs>`;
      return `<svg class="mascot" viewBox="0 0 200 200" xmlns="http://www.w3.org/2000/svg"
        role="img" aria-label="可爱的${p.label}助手" focusable="false">
        ${defs}${builders[key](p)}
      </svg>`;
    },
    list: Object.keys(PALETTE),
    palette: PALETTE
  };
})();