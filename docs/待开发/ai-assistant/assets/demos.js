/* 20 款 demo 的索引数据（画廊与详情页共用同一份口径） */
window.AI_DEMOS = [
  {
    id: '01', slug: 'cream-cat', name: '奶油橘猫', fullName: '奶油橘猫', sub: '早安，今天也要好好记账',
    animal: 'cat', emoji: '🐱', theme: 'cream-cat', layout: 'hero', group: 'cream',
    tags: ['奶油系', '暖橘', '呼吸感'], file: 'demo-01-cream-cat.html',
    desc: '奶油白墙面、橘猫爪印和一杯热拿铁的颜色，是 LedgerArk 最熟悉的暖。',
    spent: 86, budget: 200, swatch: ['#f59e4b', '#ffd9a8'], rec: true
  },
  {
    id: '02', slug: 'pixel-shiba', name: '像素柴柴', fullName: '像素柴柴', sub: '记账像打通关',
    animal: 'shiba', emoji: '🐶', theme: 'pixel-shiba', layout: 'chat', group: 'retro',
    tags: ['像素', '8-bit', '掌机'], file: 'demo-02-pixel-shiba.html',
    desc: '4px 硬边、点阵网格和 Game Boy 配色，把每一笔支出写成通关记录。',
    spent: 128, budget: 300, swatch: ['#e2703a', '#2b2416']
  },
  {
    id: '03', slug: 'ink-panda', name: '水墨熊猫', fullName: '水墨熊猫', sub: '竹影里的小楷账本',
    animal: 'panda', emoji: '🐼', theme: 'ink-panda', layout: 'hero', group: 'nature',
    tags: ['国风', '宣纸', '竹影'], file: 'demo-03-ink-panda.html',
    desc: '宣纸纹理、竹青与水墨，熊猫用一笔小楷把账目写得安安静静。',
    spent: 76, budget: 200, swatch: ['#4b6b50', '#e5eee3']
  },
  {
    id: '04', slug: 'sakura-bunny', name: '樱花兔兔', fullName: '樱花兔兔', sub: '糖纸里的预算',
    animal: 'bunny', emoji: '🐰', theme: 'sakura-bunny', layout: 'pet', group: 'cream',
    tags: ['樱花', '糖果', '粉色'], file: 'demo-04-sakura-bunny.html',
    desc: '樱花粉、糖果光泽和一只会蹭脸的兔兔，适合把预算藏进胡萝卜里。',
    spent: 52, budget: 150, swatch: ['#ff7fa3', '#ffd9e6']
  },
  {
    id: '05', slug: 'aurora-penguin', name: '极光企鹅', fullName: '极光企鹅', sub: '冰川上的玻璃卡片',
    animal: 'penguin', emoji: '🐧', theme: 'aurora-penguin', layout: 'dashboard', group: 'glass',
    tags: ['玻璃拟态', '极光', '深色'], file: 'demo-05-aurora-penguin.html',
    desc: '极光蓝绿与半透明玻璃，企鹅在冰川数据面板上慢慢呼吸。',
    spent: 168, budget: 300, swatch: ['#6ee7f5', '#0a2238'], rec: true
  },
  {
    id: '06', slug: 'neon-fox', name: '霓虹狐狸', fullName: '霓虹狐狸', sub: '午夜账房营业中',
    animal: 'fox', emoji: '🦊', theme: 'neon-fox', layout: 'chat', group: 'dark',
    tags: ['霓虹', '赛博', '午夜'], file: 'demo-06-neon-fox.html',
    desc: '洋红与青绿的赛博夜店色，狐狸专治深夜冲动消费。',
    spent: 240, budget: 400, swatch: ['#ff4d9d', '#12081f']
  },
  {
    id: '07', slug: 'amber-owl', name: '夜读猫头鹰', fullName: '夜读猫头鹰', sub: '琥珀灯下的账本',
    animal: 'owl', emoji: '🦉', theme: 'amber-owl', layout: 'dashboard', group: 'dark',
    tags: ['书房', '琥珀', '衬线'], file: 'demo-07-amber-owl.html',
    desc: '深棕书房、琥珀台灯和细衬线数字，猫头鹰替你看住每一笔夜账。',
    spent: 96, budget: 200, swatch: ['#e8b05c', '#1d1712']
  },
  {
    id: '08', slug: 'sea-otter', name: '海盐水獭', fullName: '海盐水獭', sub: '抱着一枚贝壳算钱',
    animal: 'otter', emoji: '🦦', theme: 'sea-otter', layout: 'hero', group: 'nature',
    tags: ['海盐', '薄荷', '气泡'], file: 'demo-08-sea-otter.html',
    desc: '薄荷海盐与上升气泡，水獭抱着贝壳，把今天的开销数得清清楚楚。',
    spent: 64, budget: 180, swatch: ['#2fb7a8', '#d9f7f2']
  },
  {
    id: '09', slug: 'lemon-hamster', name: '柠檬仓鼠', fullName: '柠檬仓鼠', sub: '把零钱塞满脸颊',
    animal: 'hamster', emoji: '🐹', theme: 'lemon-hamster', layout: 'cards', group: 'pop',
    tags: ['柠檬', '汽水', '便当盒'], file: 'demo-09-lemon-hamster.html',
    desc: '柠檬汽水色与便当盒拼贴，仓鼠把每一枚硬币都塞进腮帮子。',
    spent: 45, budget: 150, swatch: ['#f5c518', '#ff8a5c']
  },
  {
    id: '10', slug: 'morandi-koala', name: '莫兰迪考拉', fullName: '莫兰迪考拉', sub: '让记账慢下来',
    animal: 'koala', emoji: '🐨', theme: 'morandi-koala', layout: 'hero', group: 'nature',
    tags: ['莫兰迪', '灰粉', '治愈'], file: 'demo-10-morandi-koala.html',
    desc: '低饱和灰绿与灰粉，考拉动作很慢，但每一笔账都不会漏。',
    spent: 112, budget: 250, swatch: ['#8a9a8d', '#e9e6e1']
  },
  {
    id: '11', slug: 'deep-seal', name: '深海海豹', fullName: '深海海豹', sub: '在光柱里数气泡',
    animal: 'seal', emoji: '🦭', theme: 'deep-seal', layout: 'dashboard', group: 'glass',
    tags: ['深海', '蓝调', '玻璃'], file: 'demo-11-deep-seal.html',
    desc: '深海光柱、青蓝玻璃与一只安静的海豹，适合夜里慢慢看报表。',
    spent: 188, budget: 350, swatch: ['#48d6c4', '#061b2e']
  },
  {
    id: '12', slug: 'moss-hedgehog', name: '苔藓刺猬', fullName: '苔藓刺猬', sub: '账本藏在树洞里',
    animal: 'hedgehog', emoji: '🦔', theme: 'moss-hedgehog', layout: 'cards', group: 'nature',
    tags: ['苔藓', '森林', '落叶'], file: 'demo-12-moss-hedgehog.html',
    desc: '苔藓绿、落叶棕和一颗小苹果，刺猬把账本藏进森林树洞。',
    spent: 58, budget: 200, swatch: ['#5c8a4e', '#e4ead9']
  },
  {
    id: '13', slug: 'retro-dino', name: '复古恐龙', fullName: '复古恐龙', sub: '记账像打怪升级',
    animal: 'dino', emoji: '🦖', theme: 'retro-dino', layout: 'chat', group: 'retro',
    tags: ['绿屏', '掌机', '扫描线'], file: 'demo-13-retro-dino.html',
    desc: '绿屏掌机、扫描线和像素恐龙，每记一笔都像打败一只小怪兽。',
    spent: 99, budget: 200, swatch: ['#9ee37d', '#1c2b1f']
  },
  {
    id: '14', slug: 'butter-duck', name: '布丁鸭鸭', fullName: '布丁鸭鸭', sub: '记账也要软乎乎',
    animal: 'duck', emoji: '🦆', theme: 'butter-duck', layout: 'pet', group: 'cream',
    tags: ['粘土', '布丁', '黄油'], file: 'demo-14-butter-duck.html',
    desc: 'QQ 弹弹的粘土质感与黄油色，鸭鸭把预算做成一块晃悠悠的布丁。',
    spent: 36, budget: 150, swatch: ['#ffb93e', '#fff4dc']
  },
  {
    id: '15', slug: 'mist-deer', name: '晨雾小鹿', fullName: '晨雾小鹿', sub: '从森林里探头',
    animal: 'deer', emoji: '🦌', theme: 'mist-deer', layout: 'hero', group: 'nature',
    tags: ['晨雾', '森系', '编辑感'], file: 'demo-15-mist-deer.html',
    desc: '晨雾、苔绿与细衬线排版，小鹿从雾里探出头，提醒你今天的花销。',
    spent: 72, budget: 200, swatch: ['#6b7f5e', '#e5eae0']
  },
  {
    id: '16', slug: 'star-whale', name: '星海鲸鱼', fullName: '星海鲸鱼', sub: '把支出变成星尘',
    animal: 'whale', emoji: '🐋', theme: 'star-whale', layout: 'dashboard', group: 'glass',
    tags: ['星空', '鲸鱼', '梦境'], file: 'demo-16-star-whale.html',
    desc: '深蓝星海与一头会喷星星的鲸鱼，每一笔支出都变成背上的星尘。',
    spent: 156, budget: 300, swatch: ['#7aa8ff', '#071331'], rec: true
  },
  {
    id: '17', slug: 'sunny-corgi', name: '元气柯基', fullName: '元气柯基', sub: '短腿也能跑赢预算',
    animal: 'corgi', emoji: '🐕', theme: 'sunny-corgi', layout: 'cards', group: 'pop',
    tags: ['橘子', '元气', '短腿'], file: 'demo-17-sunny-corgi.html',
    desc: '橘子汽水色、圆角便当盒和一只吐舌头的柯基，点一下就想记账。',
    spent: 120, budget: 260, swatch: ['#ff7a3d', '#ffe0c4']
  },
  {
    id: '18', slug: 'cloud-alpaca', name: '云端羊驼', fullName: '云端羊驼', sub: '把预算吹成棉花糖',
    animal: 'alpaca', emoji: '🦙', theme: 'cloud-alpaca', layout: 'hero', group: 'cream',
    tags: ['云朵', '棉花糖', '奶油紫'], file: 'demo-18-cloud-alpaca.html',
    desc: '蓬松云朵、奶油紫与薄荷绿，羊驼把冷冰冰的数字吹成棉花糖。',
    spent: 88, budget: 220, swatch: ['#a99bdf', '#f3f1fb']
  },
  {
    id: '19', slug: 'cyber-ferret', name: '赛博雪貂', fullName: '赛博雪貂', sub: '记账即执行命令',
    animal: 'ferret', emoji: '🦡', theme: 'cyber-ferret', layout: 'chat', group: 'dark',
    tags: ['终端', '赛博', '绿光'], file: 'demo-19-cyber-ferret.html',
    desc: '绿光终端、扫描线和一只戴夜视镜的雪貂特工，记账像在执行秘密任务。',
    spent: 66, budget: 200, swatch: ['#7dff8f', '#050806']
  },
  {
    id: '20', slug: 'pop-octopus', name: '波普章鱼', fullName: '波普章鱼', sub: '八只手一起记账',
    animal: 'octopus', emoji: '🐙', theme: 'pop-octopus', layout: 'cards', group: 'pop',
    tags: ['波普', '撞色', '半调'], file: 'demo-20-pop-octopus.html',
    desc: '红黄蓝撞色、半调网点和粗黑描边，章鱼八只手帮你把账记满。',
    spent: 210, budget: 400, swatch: ['#ff5d5d', '#ffd479']
  }
];

window.AI_FILTERS = [
  { key: 'all', label: '全部', count: 20 },
  { key: 'cream', label: '奶油暖色', count: 4 },
  { key: 'dark', label: '暗色霓虹', count: 3 },
  { key: 'retro', label: '像素复古', count: 2 },
  { key: 'glass', label: '玻璃渐变', count: 3 },
  { key: 'nature', label: '自然治愈', count: 5 },
  { key: 'pop', label: '活泼波普', count: 3 }
];