/* =========================================================
 * LedgerArk
 * 功能：账户(分组)/多币种/交易对象/标签/对账/分期付款/统计
 * 数据：localStorage 持久化
 * ======================================================= */
'use strict';

/* ---------- 常量 ---------- */
const STORE_KEY = 'pbw_v1';
const STORAGE_AVAILABLE = (() => { try { localStorage.setItem('__t','1'); localStorage.removeItem('__t'); return true; } catch { return false; }})();

const ACCOUNT_TYPES = [
  {v:'cash',     lbl:'现金',      clr:'#7e8cff', liab:false},
  {v:'debit',    lbl:'储蓄卡',    clr:'#3a8fe0', liab:false},
  {v:'wallet',   lbl:'电子钱包',  clr:'#1bb99a', liab:false},
  {v:'credit',   lbl:'信用卡',    clr:'#e04a4a', liab:true},
  {v:'loan',     lbl:'贷款/花呗', clr:'#a259e6', liab:true},
  {v:'invest',   lbl:'投资账户',  clr:'#d98520', liab:false},
  {v:'other',    lbl:'其他',      clr:'#737b95', liab:false},
];

const CAT_PRESETS = {
  expense:[
    {v:'food',     lbl:'餐饮',   ic:'🍽'},
    {v:'trans',    lbl:'交通',   ic:'🚇'},
    {v:'shop',     lbl:'购物',   ic:'🛍'},
    {v:'house',    lbl:'居住',   ic:'🏠'},
    {v:'tel',      lbl:'通讯',   ic:'📱'},
    {v:'med',      lbl:'医疗',   ic:'💊'},
    {v:'fun',      lbl:'娱乐',   ic:'🎬'},
    {v:'learn',    lbl:'学习',   ic:'📚'},
    {v:'social',   lbl:'人情',   ic:'🎁'},
    {v:'travel',   lbl:'旅行',   ic:'✈'},
    {v:'beauty',   lbl:'美容',   ic:'💄'},
    {v:'pet',      lbl:'宠物',   ic:'🐾'},
    {v:'kid',      lbl:'育儿',   ic:'🧸'},
    {v:'fee',      lbl:'手续费', ic:'💱'},
    {v:'tax',      lbl:'税费',   ic:'🧾'},
    {v:'other',    lbl:'其他',   ic:'•••'},
  ],
  income:[
    {v:'salary',   lbl:'工资',   ic:'💼'},
    {v:'bonus',    lbl:'奖金',   ic:'🎉'},
    {v:'parttime', lbl:'兼职',   ic:'🧰'},
    {v:'invest',   lbl:'理财收益', ic:'📈'},
    {v:'refund',   lbl:'退款',   ic:'↩'},
    {v:'gift',     lbl:'礼金',   ic:'🧧'},
    {v:'other',    lbl:'其他',   ic:'•••'},
  ]
};

const TAG_COLORS = ['#4f6ef7','#22a06b','#e04a4a','#d98520','#a259e6','#1b9ddb','#7e8cff','#ec4899','#0ea5e9','#f59e0b','#10b981','#ef4444','#6366f1','#14b8a6'];

/* ---------- 主题色 + 壁纸预设 ---------- */
const ACCENT_PRESETS = [
  {id:'indigo', name:'靛蓝', c1:'#4f6ef7', c2:'#7e51e8'},
  {id:'forest', name:'森林', c1:'#16a34a', c2:'#0d9488'},
  {id:'sunset', name:'日落', c1:'#f97316', c2:'#ec4899'},
  {id:'rose',   name:'玫瑰', c1:'#ec4899', c2:'#a855f7'},
  {id:'ink',    name:'墨青', c1:'#334155', c2:'#1f2937'},
];

const WALLPAPER_PRESETS = [
  {id:'none',   name:'无（纯色）', css:''},
  {id:'aurora', name:'极光', css:'linear-gradient(135deg,#667eea 0%,#764ba2 50%,#f093fb 100%)'},
  {id:'sunset', name:'日落', css:'linear-gradient(135deg,#fa709a 0%,#fee140 100%)'},
  {id:'ocean',  name:'海洋', css:'linear-gradient(135deg,#2193b0 0%,#6dd5ed 100%)'},
  {id:'forest', name:'森林', css:'linear-gradient(135deg,#0ba360 0%,#3cba92 100%)'},
  {id:'ember',  name:'余烬', css:'linear-gradient(135deg,#ff6e7f 0%,#bfe9ff 100%)'},
  {id:'mesh',   name:'光斑', css:'radial-gradient(at 0% 0%, #818cf8 0px, transparent 50%), radial-gradient(at 50% 0%, #f472b6 0px, transparent 50%), radial-gradient(at 100% 0%, #34d399 0px, transparent 50%), linear-gradient(180deg,#eef2ff 0%,#fdf2f8 100%)'},
  {id:'dots',   name:'波点', css:'radial-gradient(circle, #cbd5e1 1.2px, transparent 1.5px)', size:'24px 24px', bg:'#f8fafc'},
  {id:'grid',   name:'网格', css:'linear-gradient(rgba(99,102,241,.08) 1px, transparent 1px),linear-gradient(90deg,rgba(99,102,241,.08) 1px, transparent 1px)', size:'32px 32px', bg:'#f8fafc'},
];

/* ---------- 工具 ---------- */
const $ = (s,r=document)=>r.querySelector(s);
const $$ = (s,r=document)=>Array.from(r.querySelectorAll(s));
const num = x => Number(x)||0;
const round2 = x => Math.round(x*100)/100;
const uid = (p='x')=> p + Math.random().toString(36).slice(2,8) + Date.now().toString(36).slice(-3);
const escapeHtml = s => String(s??'').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const debounce = (fn,ms=250)=>{let t;return(...a)=>{clearTimeout(t);t=setTimeout(()=>fn(...a),ms)}};
const fmtDate = d => {
  const x = new Date(d);
  if(isNaN(x)) return d;
  return `${x.getFullYear()}-${String(x.getMonth()+1).padStart(2,'0')}-${String(x.getDate()).padStart(2,'0')}`;
};
const fmtMD = d => {
  const x = new Date(d);
  if(isNaN(x)) return d;
  return `${x.getMonth()+1}月${x.getDate()}日`;
};
const todayStr = () => fmtDate(new Date());

/* 图片压缩：缩放到最大宽度 maxW，质量 q，输出 base64 dataURL */
function compressImage(file, maxW=1600, q=0.85){
  return new Promise((resolve, reject)=>{
    const fr = new FileReader();
    fr.onload = () => {
      const img = new Image();
      img.onload = () => {
        let {width:w, height:h} = img;
        if(w > maxW){
          h = h * (maxW / w);
          w = maxW;
        }
        const c = document.createElement('canvas');
        c.width = w; c.height = h;
        const ctx = c.getContext('2d');
        ctx.drawImage(img, 0, 0, w, h);
        try{
          const dataUrl = c.toDataURL('image/jpeg', q);
          // 5MB 上限（base64 后约 6.7MB 字符串），超过则降质重试
          if(dataUrl.length > 5*1024*1024 && q > 0.5){
            return resolve(compressImage(file, maxW*0.85, q-0.15));
          }
          resolve(dataUrl);
        }catch(err){ reject(err); }
      };
      img.onerror = ()=> reject(new Error('图片加载失败'));
      img.src = fr.result;
    };
    fr.onerror = ()=> reject(new Error('文件读取失败'));
    fr.readAsDataURL(file);
  });
}

function addPeriods(dateStr, periods, mode){
  const d = new Date(dateStr);
  if(mode==='biweekly'){
    d.setDate(d.getDate() + 14*periods);
  } else if(mode==='quarterly'){
    d.setMonth(d.getMonth() + 3*periods);
  } else {
    d.setMonth(d.getMonth() + periods);
  }
  return fmtDate(d);
}
function diffMonths(a,b){
  const A=new Date(a), B=new Date(b);
  return (B.getFullYear()-A.getFullYear())*12 + (B.getMonth()-A.getMonth());
}

/* ---------- 状态 ---------- */
let DB = null;

function defaultDB(){
  const accIds = {
    cash:'a_cash', wallet1:'a_alipay', wallet2:'a_wechat', debit1:'a_cmb',
    credit1:'a_cmbcc', usd:'a_usd', hkd:'a_hkd', invest1:'a_yuerj', loan1:'a_huabei'
  };
  return {
    version:1,
    settings:{
      baseCurrency:'CNY',
      theme:'light',
      accent:'indigo',
      wallpaper:{ id:'none', custom:null, opacity:0.78, blur:16 }
    },
    currencies:[
      {code:'CNY', name:'人民币', symbol:'¥', rate:1},
      {code:'USD', name:'美元', symbol:'$', rate:7.18},
      {code:'HKD', name:'港币', symbol:'HK$', rate:0.92},
      {code:'EUR', name:'欧元', symbol:'€', rate:7.78},
      {code:'JPY', name:'日元', symbol:'¥', rate:0.048},
      {code:'GBP', name:'英镑', symbol:'£', rate:9.12},
      {code:'SGD', name:'新加坡元', symbol:'S$', rate:5.32},
      {code:'AUD', name:'澳元', symbol:'A$', rate:4.65},
    ],
    groups:[
      {id:'g_daily',   name:'日常消费',  color:'#4f6ef7', sort:1},
      {id:'g_savings', name:'储蓄理财',  color:'#22a06b', sort:2},
      {id:'g_credit',  name:'信用负债',  color:'#e04a4a', sort:3},
      {id:'g_foreign', name:'外币账户',  color:'#d98520', sort:4},
    ],
    accounts:[
      // cycleStartDay: 账单周期开始日（1-28 安全值），cycleEndDay: 结束日；
      // 若 endDay < startDay 表示跨月（如信用卡 5 号账单：5 → 下月 4 号）
      // 默认 1 / 31（月底）= 自然月；用 28 兜底避免 2 月越界
      {id:accIds.cash,    name:'现金钱包',     type:'cash',   currency:'CNY', groupId:'g_daily',   initialBalance:1200,    icon:'💵', note:'日常现金', archived:false, cycleStartDay:1,  cycleEndDay:31},
      {id:accIds.wallet1, name:'支付宝余额',   type:'wallet', currency:'CNY', groupId:'g_daily',   initialBalance:2150.50, icon:'🅰',  note:'',        archived:false, cycleStartDay:1,  cycleEndDay:31},
      {id:accIds.wallet2, name:'微信零钱',     type:'wallet', currency:'CNY', groupId:'g_daily',   initialBalance:680.30,  icon:'💬', note:'',        archived:false, cycleStartDay:1,  cycleEndDay:31},
      {id:accIds.debit1,  name:'招行储蓄卡',   type:'debit',  currency:'CNY', groupId:'g_savings', initialBalance:42800.50,icon:'🏦', note:'主工资卡',  archived:false, cycleStartDay:1,  cycleEndDay:31},
      {id:accIds.invest1, name:'余额宝',       type:'invest', currency:'CNY', groupId:'g_savings', initialBalance:15800,   icon:'📈', note:'',        archived:false, cycleStartDay:1,  cycleEndDay:31},
      {id:accIds.credit1, name:'招行信用卡',   type:'credit', currency:'CNY', groupId:'g_credit',  initialBalance:3820,    icon:'💳', note:'尾号 6688', archived:false, cycleStartDay:5,  cycleEndDay:4},
      {id:accIds.loan1,   name:'花呗',         type:'loan',   currency:'CNY', groupId:'g_credit',  initialBalance:1260,    icon:'🌸', note:'出账 1 号 / 还款 9 号', archived:false, cycleStartDay:1,  cycleEndDay:9},
      {id:accIds.usd,     name:'美元活期',     type:'debit',  currency:'USD', groupId:'g_foreign', initialBalance:3200,    icon:'🇺🇸', note:'US Bank',   archived:false, cycleStartDay:1,  cycleEndDay:31},
      {id:accIds.hkd,     name:'港币账户',     type:'debit',  currency:'HKD', groupId:'g_foreign', initialBalance:12000,   icon:'🇭🇰', note:'',         archived:false, cycleStartDay:1,  cycleEndDay:31},
    ],
    tags:[
      {id:'t_req',   name:'必要开支',  color:'#22a06b'},
      {id:'t_cut',   name:'可削减',    color:'#d98520'},
      {id:'t_busi',  name:'公务/报销', color:'#1b9ddb'},
      {id:'t_fam',   name:'家庭',      color:'#a259e6'},
      {id:'t_heal',  name:'健康',      color:'#10b981'},
      {id:'t_study', name:'学习',      color:'#6366f1'},
      {id:'t_trav',  name:'旅行',      color:'#0ea5e9'},
      {id:'t_big',   name:'大额',      color:'#e04a4a'},
      {id:'t_adj',   name:'对账调整',  color:'#737b95'},
      {id:'t_inst',  name:'分期',      color:'#7e8cff'},
    ],
    parties:[
      {id:'p_starbucks', name:'星巴克',     kind:'商户', tagIds:[]},
      {id:'p_meituan',   name:'美团外卖',   kind:'商户', tagIds:['t_cut']},
      {id:'p_hema',      name:'盒马鲜生',   kind:'商户', tagIds:['t_req']},
      {id:'p_didi',      name:'滴滴出行',   kind:'商户', tagIds:[]},
      {id:'p_jd',        name:'京东',       kind:'商户', tagIds:['t_big']},
      {id:'p_apple',     name:'苹果中国',   kind:'商户', tagIds:['t_big','t_inst']},
      {id:'p_lockfit',   name:'乐刻运动',   kind:'商户', tagIds:['t_heal','t_inst']},
      {id:'p_sinopec',   name:'中石化加油', kind:'商户', tagIds:['t_req']},
      {id:'p_landlord',  name:'房东王先生', kind:'个人', tagIds:['t_req']},
      {id:'p_lina',      name:'同事李娜',   kind:'个人', tagIds:[]},
      {id:'p_mom',       name:'妈妈',       kind:'个人', tagIds:['t_fam']},
      {id:'p_company',   name:'工资入账',   kind:'公司', tagIds:[]},
      {id:'p_cmb',       name:'招商银行',   kind:'公司', tagIds:[]},
    ],
    categories: CAT_PRESETS,
    transactions:[],
    reconciliations:[],
    installments:[],
  };
}

function load(){
  if(!STORAGE_AVAILABLE) { DB = defaultDB(); return; }
  try{
    const raw = localStorage.getItem(STORE_KEY);
    if(raw){
      DB = JSON.parse(raw);
      // ensure fields
      const d = defaultDB();
      DB.settings = Object.assign({},d.settings,DB.settings||{});
      ['currencies','groups','accounts','tags','parties','transactions','reconciliations','installments'].forEach(k=>{
        if(!Array.isArray(DB[k])) DB[k]=d[k];
      });
      if(!DB.categories) DB.categories = d.categories;
    } else DB = defaultDB();
  }catch{ DB = defaultDB(); }
  // 兼容旧数据：补齐账户账单周期字段（默认 1/31 自然月）
  DB.accounts.forEach(a=>{
    if(typeof a.cycleStartDay !== 'number') a.cycleStartDay = 1;
    if(typeof a.cycleEndDay   !== 'number') a.cycleEndDay   = 31;
    a.cycleStartDay = Math.min(28, Math.max(1, a.cycleStartDay|0));
    a.cycleEndDay   = Math.min(31, Math.max(1, a.cycleEndDay|0));
  });
  // 兼容主题/壁纸设置
  if(!DB.settings.accent) DB.settings.accent = 'indigo';
  if(!DB.settings.wallpaper || typeof DB.settings.wallpaper !== 'object'){
    DB.settings.wallpaper = { id:'none', custom:null, opacity:0.78, blur:16 };
  }
  if(DB.transactions.length===0) DB.transactions = seedTransactions(DB);
  if(DB.installments.length===0) DB.installments = seedInstallments(DB);
  if(DB.reconciliations.length===0) DB.reconciliations = seedReconciliations(DB);
}

function save(){
  if(!STORAGE_AVAILABLE) return;
  try{ localStorage.setItem(STORE_KEY, JSON.stringify(DB)); }catch{}
}

/* ---------- 示例数据 ---------- */
function seedTransactions(db){
  const A = id => db.accounts.find(a=>a.id===id)?.id;
  const list = [
    // 七月
    {date:'2026-07-02', type:'expense', accountId:A('a_cmbcc'),  amount:89.50,  currency:'CNY', category:'food',  partyId:'p_starbucks', tagIds:['t_cut'], note:'冰美式 + 早餐'},
    {date:'2026-07-03', type:'expense', accountId:A('a_alipay'), amount:62,     currency:'CNY', category:'trans', partyId:'p_didi',      tagIds:[], note:'打车回家'},
    {date:'2026-07-05', type:'expense', accountId:A('a_wechat'), amount:34.80,  currency:'CNY', category:'food',  partyId:'p_meituan',   tagIds:['t_cut'], note:'午餐'},
    {date:'2026-07-06', type:'income',  accountId:A('a_cmb'),    amount:18500,  currency:'CNY', category:'salary',partyId:'p_company',   tagIds:[], note:'6月工资'},
    {date:'2026-07-08', type:'expense', accountId:A('a_alipay'), amount:1280,   currency:'CNY', category:'shop',  partyId:'p_hema',      tagIds:['t_req'], note:'周末采购'},
    {date:'2026-07-10', type:'expense', accountId:A('a_cmb'),    amount:3500,   currency:'CNY', category:'house', partyId:'p_landlord',  tagIds:['t_req'], note:'7月房租'},
    {date:'2026-07-12', type:'transfer',accountId:A('a_cmb'), toAccountId:A('a_cmbcc'), amount:2000, currency:'CNY', category:'other', partyId:null, tagIds:[], note:'还信用卡'},
    {date:'2026-07-15', type:'expense', accountId:A('a_cmbcc'),  amount:266.66, currency:'CNY', category:'other', partyId:'p_apple',    tagIds:['t_inst','t_big'], note:'iPhone 分期 第7期', installmentId:'inst_iphone'},
    {date:'2026-07-18', type:'expense', accountId:A('a_alipay'), amount:120,    currency:'CNY', category:'fun',  partyId:null,         tagIds:[], note:'电影'},
    {date:'2026-07-22', type:'expense', accountId:A('a_sinopec')||A('a_cmb'), amount:380, currency:'CNY', category:'trans', partyId:'p_sinopec', tagIds:['t_req'], note:'加油'},
    {date:'2026-07-25', type:'expense', accountId:A('a_wechat'), amount:88,     currency:'CNY', category:'learn', partyId:null,         tagIds:['t_study'], note:'电子书'},
    {date:'2026-07-28', type:'expense', accountId:A('a_alipay'), amount:599.83, currency:'CNY', category:'other', partyId:'p_lockfit',  tagIds:['t_heal','t_inst'], note:'健身分期 第3期', installmentId:'inst_lockfit'},
    // 八月
    {date:'2026-08-02', type:'expense', accountId:A('a_alipay'), amount:218,    currency:'CNY', category:'shop',  partyId:'p_hema',     tagIds:['t_req'], note:'日用品'},
    {date:'2026-08-05', type:'income',  accountId:A('a_cmb'),    amount:18500,  currency:'CNY', category:'salary',partyId:'p_company',  tagIds:[], note:'7月工资'},
    {date:'2026-08-06', type:'expense', accountId:A('a_cmbcc'),  amount:520,    currency:'CNY', category:'food',  partyId:'p_meituan',  tagIds:['t_cut'], note:'招待朋友'},
    {date:'2026-08-08', type:'transfer',accountId:A('a_alipay'), toAccountId:A('a_yuerj'), amount:5000, currency:'CNY', category:'other', partyId:null, tagIds:[], note:'转余额宝'},
    {date:'2026-08-10', type:'expense', accountId:A('a_cmb'),    amount:3500,   currency:'CNY', category:'house', partyId:'p_landlord', tagIds:['t_req'], note:'8月房租'},
    {date:'2026-08-11', type:'expense', accountId:A('a_alipay'), amount:380,    currency:'CNY', category:'social',partyId:'p_mom',      tagIds:['t_fam'], note:'家用'},
    {date:'2026-08-13', type:'expense', accountId:A('a_cmbcc'),  amount:266.66, currency:'CNY', category:'other', partyId:'p_apple',    tagIds:['t_inst','t_big'], note:'iPhone 分期 第8期', installmentId:'inst_iphone'},
    {date:'2026-08-15', type:'expense', accountId:A('a_wechat'), amount:1083.33,currency:'CNY', category:'other', partyId:'p_jd',       tagIds:['t_big','t_inst'], note:'笔记本分期 第5期', installmentId:'inst_jd'},
    {date:'2026-08-20', type:'income',  accountId:A('a_yuerj'),  amount:86.50,  currency:'CNY', category:'invest',partyId:null,        tagIds:[], note:'余额宝收益'},
    {date:'2026-08-22', type:'expense', accountId:A('a_cmb'),    amount:199,    currency:'CNY', category:'tel',   partyId:null,        tagIds:['t_req'], note:'话费'},
    {date:'2026-08-28', type:'expense', accountId:A('a_alipay'), amount:599.83, currency:'CNY', category:'other', partyId:'p_lockfit',  tagIds:['t_heal','t_inst'], note:'健身分期 第4期', installmentId:'inst_lockfit'},
    {date:'2026-08-30', type:'expense', accountId:A('a_cmb'),    amount:980,    currency:'CNY', category:'shop',  partyId:'p_jd',       tagIds:['t_big'], note:'家电'},
    // 九月
    {date:'2026-09-01', type:'expense', accountId:A('a_cmbcc'),  amount:266.66, currency:'CNY', category:'other', partyId:'p_apple',    tagIds:['t_inst','t_big'], note:'iPhone 分期 第9期', installmentId:'inst_iphone'},
    {date:'2026-09-03', type:'expense', accountId:A('a_alipay'), amount:78,     currency:'CNY', category:'food',  partyId:'p_meituan',  tagIds:['t_cut'], note:'午餐'},
    {date:'2026-09-05', type:'income',  accountId:A('a_cmb'),    amount:18650,  currency:'CNY', category:'salary',partyId:'p_company',  tagIds:[], note:'8月工资 + 津贴'},
    {date:'2026-09-07', type:'expense', accountId:A('a_cmbcc'),  amount:45,     currency:'CNY', category:'food',  partyId:'p_starbucks',tagIds:['t_cut'], note:'咖啡'},
    {date:'2026-09-08', type:'transfer',accountId:A('a_cmb'), toAccountId:A('a_huabei'), amount:1200, currency:'CNY', category:'other', partyId:null, tagIds:[], note:'还花呗'},
    {date:'2026-09-09', type:'expense', accountId:A('a_alipay'), amount:1680,   currency:'CNY', category:'shop',  partyId:'p_hema',     tagIds:['t_req'], note:'中秋礼品'},
    {date:'2026-09-10', type:'expense', accountId:A('a_cmb'),    amount:3500,   currency:'CNY', category:'house', partyId:'p_landlord', tagIds:['t_req'], note:'9月房租'},
    {date:'2026-09-11', type:'expense', accountId:A('a_cmbcc'),  amount:312,    currency:'CNY', category:'fun',   partyId:null,        tagIds:[], note:'演唱会门票'},
    {date:'2026-09-12', type:'expense', accountId:A('a_wechat'), amount:1083.33,currency:'CNY', category:'other', partyId:'p_jd',       tagIds:['t_big','t_inst'], note:'笔记本分期 第6期', installmentId:'inst_jd'},
    {date:'2026-09-13', type:'expense', accountId:A('a_alipay'), amount:42,     currency:'CNY', category:'food',  partyId:'p_meituan',  tagIds:[], note:'早餐'},
    {date:'2026-09-13', type:'expense', accountId:A('a_cmb'),    amount:186,    currency:'CNY', category:'shop',  partyId:null,        tagIds:[], note:'书籍'},
    // 外币示例
    {date:'2026-09-05', type:'income',  accountId:A('a_usd'),    amount:1200,   currency:'USD', category:'other', partyId:null,        tagIds:[], note:'美金入账'},
    {date:'2026-09-09', type:'expense', accountId:A('a_usd'),    amount:158.40, currency:'USD', category:'shop',  partyId:null,        tagIds:[], note:'Amazon 购物'},
    {date:'2026-09-11', type:'expense', accountId:A('a_hkd'),    amount:680,    currency:'HKD', category:'food',  partyId:null,        tagIds:[], note:'香港堂食'},
  ];
  return list.map(t => Object.assign({id:uid('t_')}, t));
}

function seedInstallments(db){
  return [
    {id:'inst_iphone',   name:'iPhone 16 Pro',  partyId:'p_apple',   accountId:'a_cmbcc', totalAmount:7999,  currency:'CNY', periods:12, paidPeriods:3, startDate:'2026-01-15', interval:'monthly', feeRate:0,    category:'other', tagIds:['t_inst','t_big'], note:'苹果官网 24期免息 - 已记录9个月', status:'active'},
    {id:'inst_lockfit',  name:'乐刻运动年卡',   partyId:'p_lockfit', accountId:'a_alipay',totalAmount:3599,  currency:'CNY', periods:6,  paidPeriods:2, startDate:'2026-05-28', interval:'monthly', feeRate:0,    category:'other', tagIds:['t_inst','t_heal'], note:'', status:'active'},
    {id:'inst_jd',       name:'联想笔记本电脑', partyId:'p_jd',      accountId:'a_cmbcc', totalAmount:12999, currency:'CNY', periods:12, paidPeriods:5, startDate:'2026-04-12', interval:'monthly', feeRate:0,    category:'other', tagIds:['t_inst','t_big'], note:'京东白条12期', status:'active'},
  ];
}

function seedReconciliations(db){
  return [
    {id:uid('r_'), accountId:'a_cmb', date:'2026-08-31', statementBalance:52120.50, systemBalance:52120.50, diff:0, status:'balanced', note:'招商银行8月账单', createdAt:'2026-09-01T09:00:00'},
    {id:uid('r_'), accountId:'a_alipay', date:'2026-09-05', statementBalance:1842.50, systemBalance:1805.00, diff:37.50, status:'diff', note:'支付宝余额对账：差37.5元，疑为转账在途', createdAt:'2026-09-06T11:00:00'},
  ];
}

/* ---------- 数据访问 ---------- */
const accById = id => DB.accounts.find(a=>a.id===id);
const tagById = id => DB.tags.find(t=>t.id===id);
const partyById = id => DB.parties.find(p=>p.id===id);
const groupById = id => DB.groups.find(g=>g.id===id);
const curByCode = c => DB.currencies.find(x=>x.code===c) || {code:c,symbol:c,rate:1,name:c};
const isLiability = acc => { const t=ACCOUNT_TYPES.find(x=>x.v===acc.type); return !!(t && t.liab); };

/* ---------- 账户账单周期 ----------
 * 账户字段 cycleStartDay (1-28) 与 cycleEndDay (1-31)。
 * - S ≤ E（不跨月）：当月 S 号 → 当月 E 号
 * - S > E（跨月）：当月 S 号 → 下月 E 号；如 9 月 10 日属于 [8/5, 9/4]，
 *   9 月 5 日属于 [9/5, 10/4]。
 * 31 号会兜底为当月最后一天。
 */
function clampDay(y, m, d){
  const last = new Date(y, m+1, 0).getDate();
  return Math.min(d, last);
}
function accCycleOf(acc, refDate){
  const S = num(acc.cycleStartDay)||1;
  const E = num(acc.cycleEndDay)||31;
  const d = new Date(refDate);
  const y = d.getFullYear(), m = d.getMonth(), day = d.getDate();
  if(S <= E){
    if(day < S){
      // 还没到这个月周期（例如 S=15, ref=14 → 归属上月 15~15）
      return {
        start: fmtDate(new Date(y, m-1, clampDay(y, m-1, S))),
        end:   fmtDate(new Date(y, m-1, clampDay(y, m-1, E))),
        startDay: S, endDay: E, crossesMonth:false,
      };
    }
    const sy = y, sm = m;
    const ey = y, em = m;
    return {
      start: fmtDate(new Date(sy, sm, clampDay(sy, sm, S))),
      end:   fmtDate(new Date(ey, em, clampDay(ey, em, E))),
      startDay: S, endDay: E, crossesMonth:false,
    };
  }
  // 跨月
  if(day >= S){
    return {
      start: fmtDate(new Date(y, m, S)),
      end:   fmtDate(new Date(y, m+1, clampDay(y, m+1, E))),
      startDay: S, endDay: E, crossesMonth:true,
    };
  } else {
    return {
      start: fmtDate(new Date(y, m-1, S)),
      end:   fmtDate(new Date(y, m, clampDay(y, m, E))),
      startDay: S, endDay: E, crossesMonth:true,
    };
  }
}
function accCycleRangeLabel(acc){
  const S = num(acc.cycleStartDay)||1;
  const E = num(acc.cycleEndDay)||31;
  if(S <= E) return `每月 ${S} 日 → ${E === 31 ? '月底' : E + '日'}`;
  return `每月 ${S} 日 → 次月 ${E} 日`;
}
function accLastCycle(acc, refDate){
  // 上一周期：把 refDate 提前到「上一个周期结束日」再求周期
  const cur = accCycleOf(acc, refDate);
  const endDt = new Date(cur.end);
  endDt.setDate(endDt.getDate() - 1); // 退一天
  return accCycleOf(acc, endDt);
}
function accNextCycle(acc, refDate){
  const cur = accCycleOf(acc, refDate);
  const startDt = new Date(cur.start);
  startDt.setDate(startDt.getDate() + 1);
  return accCycleOf(acc, startDt);
}

function accBalance(accId, upToDate){
  const acc = accById(accId); if(!acc) return 0;
  const s = isLiability(acc) ? -1 : 1;
  let bal = num(acc.initialBalance);
  for(const t of DB.transactions){
    if(upToDate && t.date > upToDate) continue;
    if(t.accountId===accId){
      if(t.type==='expense')  bal -= s*num(t.amount);
      else if(t.type==='income')  bal += s*num(t.amount);
      else if(t.type==='transfer')bal -= s*num(t.amount);
    }
    if(t.type==='transfer' && t.toAccountId===accId){
      bal += s*num(t.amount);
    }
  }
  return round2(bal);
}

function netWorth(){
  let assets=0, liab=0;
  DB.accounts.forEach(a=>{
    const b = toBase(accountBalance(a.id), a.currency);
    if(isLiability(a)) liab += b; else assets += b;
  });
  return {assets:round2(assets), liab:round2(liab), net:round2(assets-liab)};
}

function toBase(amt, code){
  const c = curByCode(code);
  return num(amt) * num(c.rate);
}
function fmtMoney(amt, code, showSign){
  const c = curByCode(code);
  const sign = amt<0? '-' : (showSign && amt>0? '+' : '');
  const v = Math.abs(amt).toLocaleString('zh-CN',{minimumFractionDigits:2, maximumFractionDigits:2});
  return `${sign}${c.symbol}${v}`;
}
function fmtBase(amt, opts={}){
  return fmtMoney(amt, DB.settings.baseCurrency, opts.sign);
}
function fmtSigned(amt, code){
  const c = curByCode(code);
  const sign = amt>0? '+' : (amt<0? '-' : '');
  return `${sign}${c.symbol}${Math.abs(amt).toLocaleString('zh-CN',{minimumFractionDigits:2, maximumFractionDigits:2})}`;
}

/* ---------- 渲染核心 ---------- */
let currentView = 'dashboard';

const VIEWS = [
  {v:'dashboard', lbl:'总览', svg:'<path d="M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z"/>'},
  {v:'accounts',  lbl:'账户', svg:'<path d="M20 4H4c-1.11 0-2 .89-2 2v12c0 1.1.89 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.11-.9-2-2-2zm0 14H4v-6h16v6zm0-10H4V6h16v2z"/>'},
  {v:'tx',        lbl:'流水', svg:'<path d="M3 6h18v2H3zm0 5h18v2H3zm0 5h18v2H3z"/>'},
  {v:'recon',     lbl:'对账', svg:'<path d="M19 3H5c-1.11 0-2 .89-2 2v14c0 1.1.89 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.11-.9-2-2-2zm-9 14l-5-5 1.41-1.41L10 14.17l7.59-7.59L19 8l-9 9z"/>'},
  {v:'installments',lbl:'分期',svg:'<path d="M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zM12 20c-4.42 0-8-3.58-8-8s3.58-8 8-8 8 3.58 8 8-3.58 8-8 8zm.5-13H11v6l5.25 3.15.75-1.23-4.5-2.67z"/>'},
  {v:'stats',     lbl:'统计', svg:'<path d="M3.5 18.49l6-6.01 4 4L22 6.92l-1.41-1.41-7.09 7.97-4-4L2 16.99z"/>'},
  {v:'settings',  lbl:'设置', svg:'<path d="M19.43 12.98c.04-.32.07-.65.07-.98 0-.33-.03-.66-.07-.98l2.11-1.65c.19-.15.24-.42.12-.64l-2-3.46c-.12-.22-.39-.3-.61-.22l-2.49 1c-.52-.4-1.08-.73-1.69-.98l-.38-2.65C14.46 2.18 14.25 2 14 2h-4c-.25 0-.46.18-.49.42l-.38 2.65c-.61.25-1.17.59-1.69.98l-2.49-1c-.23-.09-.49 0-.61.22l-2 3.46c-.13.22-.07.49.12.64l2.11 1.65c-.04.32-.07.65-.07.98 0 .33.03.66.07.98l-2.11 1.65c-.19.15-.24.42-.12.64l2 3.46c.12.22.39.3.61.22l2.49-1c.52.4 1.08.73 1.69.98l.38 2.65c.03.24.24.42.49.42h4c.25 0 .46-.18.49-.42l.38-2.65c.61-.25 1.17-.59 1.69-.98l2.49 1c.23.09.49 0 .61-.22l2-3.46c.12-.22.07-.49-.12-.64l-2.11-1.65zM12 15.5c-1.93 0-3.5-1.57-3.5-3.5s1.57-3.5 3.5-3.5 3.5 1.57 3.5 3.5-1.57 3.5-3.5 3.5z"/>'},
];

function renderShell(){
  // sidebar nav
  const nav = $('#nav');
  nav.innerHTML = VIEWS.map(v=>{
    const badge = navBadge(v.v);
    return `<button data-nav="${v.v}" class="${v.v===currentView?'active':''}">
      <svg viewBox="0 0 24 24" fill="currentColor">${v.svg}</svg>
      <span>${v.lbl}</span>
      ${badge?`<span class="badge">${badge}</span>`:''}
    </button>`;
  }).join('');

  // topbar
  $('#page-title').textContent = VIEWS.find(v=>v.v===currentView)?.lbl || '';
  $('#crumb').textContent = '工作台 / ' + (VIEWS.find(v=>v.v===currentView)?.lbl||'');
  const sel = $('#base-cur');
  sel.innerHTML = DB.currencies.map(c=>`<option value="${c.code}" ${c.code===DB.settings.baseCurrency?'selected':''}>${c.symbol} ${c.code} · ${c.name}</option>`).join('');

  // sidebar foot
  $('#foot-accounts').textContent = `账户 ${DB.accounts.length}`;
  $('#foot-tx').textContent = `流水 ${DB.transactions.length}`;
}

function navBadge(v){
  if(v==='recon'){
    const diffs = DB.reconciliations.filter(r=>r.status==='diff').length;
    return diffs? diffs: '';
  }
  if(v==='installments'){
    const active = DB.installments.filter(i=>i.status==='active').length;
    return active? active: '';
  }
  return '';
}

function render(){
  renderShell();
  const v = $('#view');
  v.innerHTML = '';
  (RENDERERS[currentView] || (()=>v.innerHTML='<div class="empty">未实现</div>'))(v);
}

/* ---------- Toast / Modal ---------- */
function toast(msg, type='info'){
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = msg;
  $('#toast').appendChild(el);
  setTimeout(()=>{el.style.opacity='0';el.style.transition='opacity .3s';setTimeout(()=>el.remove(),300)},2200);
}

function openModal({title, body, footer, large=false, onMount}){
  const root = $('#modal-root');
  root.innerHTML = `
    <div class="modal-bg">
      <div class="modal ${large?'large':''}" data-modal>
        <div class="modal-h">
          <h3>${escapeHtml(title)}</h3>
          <button class="iconbtn close" data-close><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6L6 18M6 6l12 12"/></svg></button>
        </div>
        <div class="modal-b">${body}</div>
        ${footer?`<div class="modal-f">${footer}</div>`:''}
      </div>
    </div>`;
  const bg = root.querySelector('.modal-bg');
  // 修复：只有「直接点击」背景层才关闭；按钮上的 data-close 仍按设计关闭；
  // 点击 modal 内部任何区域（包括输入框）都不会触发关闭。
  bg.addEventListener('mousedown', e=>{
    // 仅记录按下时起点
    bg._downOnBg = (e.target === bg);
  });
  bg.addEventListener('click', e=>{
    if(e.target === bg) { closeModal(); return; }
    if(e.target.closest('[data-close]') && bg._downOnBg === false) closeModal();
  });
  if(onMount) onMount(bg);
}
function closeModal(){ $('#modal-root').innerHTML=''; }

/* ---------- 表单片段 ---------- */
function colorRow(name, value, onPick){
  return `<div class="swatch-row" data-color="${name}">
    ${TAG_COLORS.map(c=>`<button type="button" style="background:${c};${c===value?'outline:2px solid var(--text);outline-offset:1px':''}" data-c="${c}"></button>`).join('')}
  </div>`;
}
function bindColorRow(scope, name, defaultColor){
  const wrap = scope.querySelector(`[data-color="${name}"]`);
  let val = defaultColor;
  wrap.addEventListener('click', e=>{
    const b = e.target.closest('[data-c]'); if(!b) return;
    wrap.querySelectorAll('[data-c]').forEach(x=>x.style.outline='');
    b.style.outline='2px solid var(--text)'; b.style.outlineOffset='1px';
    val = b.dataset.c;
    wrap.dataset.value = val;
  });
  wrap.dataset.value = defaultColor;
  return ()=> wrap.dataset.value || defaultColor;
}

function optAccounts(selectedId, opts={}){
  const groups = DB.groups.slice().sort((a,b)=>a.sort-b.sort);
  const used = new Set();
  let html = `<option value="">— 选择账户 —</option>`;
  groups.forEach(g=>{
    const accs = DB.accounts.filter(a=>a.groupId===g.id && !a.archived);
    if(!accs.length) return;
    html += `<optgroup label="${escapeHtml(g.name)}">`;
    accs.forEach(a=>{
      if(opts.skipLiab && isLiability(a)) return;
      html += `<option value="${a.id}" ${a.id===selectedId?'selected':''}>${a.icon||''} ${escapeHtml(a.name)} (${curByCode(a.currency).symbol})</option>`;
      used.add(a.id);
    });
    html += `</optgroup>`;
  });
  const others = DB.accounts.filter(a=>!used.has(a.id) && !a.archived);
  if(others.length){
    html += `<optgroup label="未分组">`;
    others.forEach(a=>{
      html += `<option value="${a.id}" ${a.id===selectedId?'selected':''}>${a.icon||''} ${escapeHtml(a.name)} (${curByCode(a.currency).symbol})</option>`;
    });
    html += `</optgroup>`;
  }
  return html;
}
function optCurrencies(selected){
  return DB.currencies.map(c=>`<option value="${c.code}" ${c.code===selected?'selected':''}>${c.symbol} ${c.code} · ${c.name}</option>`).join('');
}
function optAccountTypes(selected){
  return ACCOUNT_TYPES.map(t=>`<option value="${t.v}" ${t.v===selected?'selected':''}>${t.lbl}</option>`).join('');
}
function optCategories(selected, kind){
  const arr = CAT_PRESETS[kind] || [];
  return arr.map(c=>`<option value="${c.v}" ${c.v===selected?'selected':''}>${c.ic} ${c.lbl}</option>`).join('');
}
function optTags(selected){
  return DB.tags.map(t=>`<option value="${t.id}" ${selected&&selected.includes(t.id)?'selected':''}>${t.name}</option>`).join('');
}
function optParties(selected){
  return DB.parties.map(p=>`<option value="${p.id}" ${p.id===selected?'selected':''}>${escapeHtml(p.name)} · ${p.kind}</option>`).join('');
}
function optGroups(selected){
  return DB.groups.map(g=>`<option value="${g.id}" ${g.id===selected?'selected':''}>${escapeHtml(g.name)}</option>`).join('');
}
function optIntervals(selected){
  return `
    <option value="monthly"  ${selected==='monthly'?'selected':''}>每月</option>
    <option value="biweekly" ${selected==='biweekly'?'selected':''}>每两周</option>
    <option value="quarterly"${selected==='quarterly'?'selected':''}>每季度</option>
  `;
}

/* ============================================================
 * 视图：总览 Dashboard
 * ============================================================ */
function renderDashboard(view){
  const base = DB.settings.baseCurrency;
  const sym = curByCode(base).symbol;
  const nw = netWorth();

  // 本月
  const today = new Date();
  const ym = today.toISOString().slice(0,7);
  const monthTx = DB.transactions.filter(t => t.date.slice(0,7)===ym && t.type!=='transfer');
  const inc = monthTx.filter(t=>t.type==='income').reduce((a,t)=>a+toBase(t.amount,t.currency),0);
  const exp = monthTx.filter(t=>t.type==='expense').reduce((a,t)=>a+toBase(t.amount,t.currency),0);

  // 待办统计
  const diffRecon = DB.reconciliations.filter(r=>r.status==='diff').length;
  const instActive = DB.installments.filter(i=>i.status==='active').length;

  // 小台铁律 5：今日要处理置顶
  const todayStrVal = fmtDate(today);
  const todoItems = [];
  // 1) 逾期 / 即将到期的对账：本账户本期未对账
  DB.accounts.filter(a=>!a.archived).forEach(a=>{
    const cur = accCycleOf(a, today);
    const last = DB.reconciliations.filter(r=>r.accountId===a.id).sort((x,y)=>y.date.localeCompare(x.date))[0];
    const inThisCycle = last && last.date >= cur.start && last.date <= cur.end;
    if(!inThisCycle){
      const overdue = today > cur.end;
      todoItems.push({priority: overdue?1:2, account:a, cycle:cur, overdue});
    }
  });
  // 2) 分期到期
  DB.installments.filter(i=>i.status==='active').forEach(i=>{
    const sched = instSchedule(i);
    const next = sched.find(r=>!r.paid);
    if(next){
      const dd = new Date(next.dueDate);
      const diffDays = Math.round((dd - today)/86400000);
      if(diffDays <= 7){
        todoItems.push({priority: diffDays<0?1:2, inst:i, dueDate:next.dueDate, days:diffDays, amount:next.total, period:next.index});
      }
    }
  });
  todoItems.sort((a,b)=>a.priority-b.priority);
  const todoHtml = todoItems.length ? `
    <div class="card" style="margin-bottom:14px;border-left:3px solid var(--warn)">
      <div class="card-h">
        <h3>今天要处理（${todoItems.length}）</h3>
        <button class="btn sm right" data-act="export-json">导出 JSON 备份</button>
      </div>
      <div class="col" style="gap:8px">
        ${todoItems.slice(0,6).map(it=>{
          if(it.account) return `<div class="row" style="gap:10px;align-items:center;justify-content:space-between">
            <div>
              <span class="badge ${it.overdue?'warn':'info'}" style="margin-right:6px">${it.overdue?'逾期':'本期'}</span>
              <strong>${escapeHtml(it.account.name)}</strong>
              <span class="muted small">本期 ${fmtMD(it.cycle.start)} ~ ${fmtMD(it.cycle.end)} · ${accCycleRangeLabel(it.account)}</span>
            </div>
            <button class="btn sm primary" data-act="recon" data-id="${it.account.id}">立即对账</button>
          </div>`;
          if(it.inst) return `<div class="row" style="gap:10px;align-items:center;justify-content:space-between">
            <div>
              <span class="badge ${it.days<0?'warn':'info'}" style="margin-right:6px">${it.days<0?`已逾期 ${-it.days} 天`:it.days===0?'今日到期':`${it.days} 天后到期`}</span>
              <strong>${escapeHtml(it.inst.name)}</strong>
              <span class="muted small">第 ${it.period}/${it.inst.periods} 期 · ${fmtMoney(it.amount, it.inst.currency)} · 到期 ${fmtDate(it.dueDate)}</span>
            </div>
            <button class="btn sm primary" data-act="inst-pay" data-id="${it.inst.id}" data-period="${it.period}">记一笔</button>
          </div>`;
          return '';
        }).join('')}
      </div>
    </div>
  ` : '';

  // 小台铁律 2：数据积累 30 条以上提示备份
  const txCount = DB.transactions.length;
  const backupTip = txCount >= 30 ? `
    <div class="card" style="margin-bottom:14px;display:flex;align-items:center;gap:10px;background:var(--warn-soft);border-color:transparent">
      <span style="font-size:18px">⚠️</span>
      <div style="flex:1">
        <strong>数据已积累 ${txCount} 条，建议定期导出备份</strong>
        <div class="muted small">所有数据保存在浏览器本地，清缓存或换浏览器前请先导出 JSON。</div>
      </div>
      <button class="btn sm" data-act="export-json">立即导出</button>
      <label class="btn sm" style="cursor:pointer"><input type="file" accept=".json" data-act="import-json" style="display:none">导入</label>
    </div>
  ` : '';

  view.innerHTML = `
    <div class="grid grid-4" style="margin-bottom:18px">
      <div class="kpi net">
        <div class="label"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2L2 7l10 5 10-5-10-5z"/><path d="M2 17l10 5 10-5M2 12l10 5 10-5"/></svg>净资产</div>
        <div class="v">${fmtBase(nw.net,{sign:nw.net<0})}</div>
        <div class="sub">资产 ${fmtBase(nw.assets)} − 负债 ${fmtBase(nw.liab)}</div>
      </div>
      <div class="kpi">
        <div class="label"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 18V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2z"/></svg>账户数</div>
        <div class="v">${DB.accounts.filter(a=>!a.archived).length}</div>
        <div class="sub">分组 ${DB.groups.length} · ${DB.currencies.length} 种币种</div>
      </div>
      <div class="kpi inc">
        <div class="label">本月收入</div>
        <div class="v">${fmtBase(inc,{sign:true})}</div>
        <div class="sub">${monthTx.filter(t=>t.type==='income').length} 笔</div>
      </div>
      <div class="kpi exp">
        <div class="label">本月支出</div>
        <div class="v">${fmtBase(exp,{sign:true})}</div>
        <div class="sub">${monthTx.filter(t=>t.type==='expense').length} 笔 · 结余 ${fmtBase(inc-exp)}</div>
      </div>
    </div>

    <div class="grid grid-2" style="margin-bottom:18px">
      <div class="card">
        <div class="card-h">
          <h3>近 6 个月收支</h3>
          <span class="muted small right">单位 ${sym}</span>
        </div>
        ${renderMonthlyBars()}
      </div>
      <div class="card">
        <div class="card-h">
          <h3>本月支出构成</h3>
          <span class="muted small right">Top ${Math.min(6, groupBy(monthTx.filter(t=>t.type==='expense'),'category').length)}</span>
        </div>
        ${renderCategoryDonut(monthTx.filter(t=>t.type==='expense'), 'expense')}
      </div>
    </div>

    <div class="grid grid-2" style="margin-bottom:18px">
      <div class="card">
        <div class="card-h">
          <h3>账户结构（按分组）</h3>
          <button class="btn sm" data-nav="accounts">查看详情 →</button>
        </div>
        ${renderGroupSummary()}
      </div>
      <div class="card">
        <div class="card-h">
          <h3>待办与提醒</h3>
        </div>
        <div class="col" style="gap:10px">
          ${diffRecon? `<div class="badge warn" style="font-size:12px;padding:6px 10px"><span>⚠</span> 有 ${diffRecon} 笔对账存在差异 <button class="btn sm" style="margin-left:8px" data-nav="recon">去处理</button></div>` : '<div class="badge success" style="font-size:12px;padding:6px 10px">✓ 所有账户对账无差异</div>'}
          ${instActive? `<div class="badge info" style="font-size:12px;padding:6px 10px"><span>⏰</span> ${instActive} 个分期付款进行中 <button class="btn sm" style="margin-left:8px" data-nav="installments">查看分期</button></div>`:''}
          <div class="badge" style="font-size:12px;padding:6px 10px">💱 当前基准币种：<strong style="margin-left:4px">${base}</strong> · 折算率 1 ${base} = 1 ${curByCode(base).symbol}</div>
          <div class="badge" style="font-size:12px;padding:6px 10px">📦 数据保存在本地浏览器（localStorage），建议定期导出 JSON 备份</div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-h">
        <h3>最近 10 笔交易</h3>
        <button class="btn sm right" data-nav="tx">查看全部流水 →</button>
      </div>
      ${renderRecentTx()}
    </div>
  `;
}

function renderMonthlyBars(){
  const base = DB.settings.baseCurrency;
  const months = [];
  const today = new Date();
  for(let i=5;i>=0;i--){
    const d = new Date(today.getFullYear(), today.getMonth()-i, 1);
    months.push({y:d.getFullYear(), m:d.getMonth(), label:`${d.getMonth()+1}月`, inc:0, exp:0});
  }
  DB.transactions.forEach(t=>{
    if(t.type==='transfer') return;
    const dt = new Date(t.date);
    const idx = months.findIndex(x=>x.y===dt.getFullYear() && x.m===dt.getMonth());
    if(idx<0) return;
    const v = toBase(t.amount, t.currency);
    if(t.type==='income') months[idx].inc += v;
    else months[idx].exp += v;
  });
  const max = Math.max(1, ...months.flatMap(m=>[m.inc, m.exp]));
  const W=520, H=180, padL=36, padR=8, padT=10, padB=28;
  const innerW = W-padL-padR, innerH = H-padT-padB;
  const bw = innerW / months.length;
  const xFor = i => padL + i*bw + 4;
  const yFor = v => padT + innerH - (v/max)*innerH;
  let bars = '';
  months.forEach((m,i)=>{
    const xc = xFor(i);
    const bw2 = bw - 8;
    bars += `<rect x="${xc}" y="${yFor(m.inc)}" width="${bw2/2-1}" height="${Math.max(2, innerH - (yFor(m.inc)-padT))}" fill="var(--inc)" rx="2"/>`;
    bars += `<rect x="${xc+bw2/2+1}" y="${yFor(m.exp)}" width="${bw2/2-1}" height="${Math.max(2, innerH - (yFor(m.exp)-padT))}" fill="var(--exp)" rx="2"/>`;
    bars += `<text x="${xc+bw2/2}" y="${H-10}" text-anchor="middle" font-size="11" fill="var(--muted)">${m.label}</text>`;
  });
  // y axis
  let yax = '';
  for(let i=0;i<=4;i++){
    const v = max*i/4;
    const y = yFor(v);
    yax += `<line x1="${padL}" y1="${y}" x2="${W-padR}" y2="${y}" stroke="var(--border)" stroke-dasharray="2 4"/>`;
    yax += `<text x="${padL-4}" y="${y+3}" text-anchor="end" font-size="10" fill="var(--muted)">${Math.round(v)}</text>`;
  }
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:200px">
    ${yax}${bars}
    <g transform="translate(${padL},${padT-2})">
      <rect width="9" height="9" fill="var(--inc)" rx="2"/><text x="14" y="8" font-size="11" fill="var(--text-2)">收入</text>
      <rect x="50" width="9" height="9" fill="var(--exp)" rx="2"/><text x="64" y="8" font-size="11" fill="var(--text-2)">支出</text>
    </g>
  </svg>`;
}

function renderCategoryDonut(rows, kind){
  const base = DB.settings.baseCurrency;
  const groups = groupBy(rows, 'category');
  const total = rows.reduce((a,t)=>a+toBase(t.amount,t.currency),0);
  if(total<=0) return '<div class="empty">本月暂无支出</div>';
  const entries = Object.entries(groups)
    .map(([k,v])=>({k, v:v.reduce((a,t)=>a+toBase(t.amount,t.currency),0)}))
    .sort((a,b)=>b.v-a.v);
  const top = entries.slice(0,6);
  const palette = ['#4f6ef7','#22a06b','#e04a4a','#d98520','#a259e6','#1b9ddb'];
  const W=170, H=170, cx=W/2, cy=H/2, r=58, ir=42;
  const sumTop = top.reduce((a,b)=>a+b.v,0);
  const rest = total - sumTop;
  const all = [...top, ...(rest>0? [{k:'其他', v:rest}]:[])];
  let cur = -Math.PI/2;
  let paths = '';
  all.forEach((seg,i)=>{
    const frac = seg.v/total;
    const a0 = cur;
    const a1 = cur + frac*Math.PI*2;
    const large = a1-a0 > Math.PI ? 1 : 0;
    const x0 = cx + r*Math.cos(a0), y0 = cy + r*Math.sin(a0);
    const x1 = cx + r*Math.cos(a1), y1 = cy + r*Math.sin(a1);
    const xi0 = cx + ir*Math.cos(a1), yi0 = cy + ir*Math.sin(a1);
    const xi1 = cx + ir*Math.cos(a0), yi1 = cy + ir*Math.sin(a0);
    paths += `<path d="M${x0} ${y0} A${r} ${r} 0 ${large} 1 ${x1} ${y1} L${xi0} ${yi0} A${ir} ${ir} 0 ${large} 0 ${xi1} ${yi1} Z" fill="${palette[i%palette.length]}"/>`;
    cur = a1;
  });
  // center text
  const center = `<text x="${cx}" y="${cy-3}" text-anchor="middle" font-size="11" fill="var(--muted)">支出合计</text><text x="${cx}" y="${cy+15}" text-anchor="middle" font-size="15" font-weight="700" fill="var(--text)">${curByCode(base).symbol}${Math.round(total).toLocaleString()}</text>`;
  const legend = top.map((e,i)=>{
    const cat = (CAT_PRESETS[kind]||[]).find(c=>c.v===e.k);
    const pct = (e.v/total*100).toFixed(1);
    return `<div class="row"><span class="sw" style="background:${palette[i%palette.length]}"></span><span>${cat?cat.ic+' '+cat.lbl : e.k}</span><span class="v">${curByCode(base).symbol}${Math.round(e.v).toLocaleString()} · ${pct}%</span></div>`;
  }).join('');
  return `<div style="display:flex;gap:14px;align-items:center;flex-wrap:wrap">
    <svg viewBox="0 0 ${W} ${H}" style="width:170px;height:170px;flex:0 0 170px">${paths}${center}</svg>
    <div class="donut-legend" style="flex:1;min-width:180px">${legend}</div>
  </div>`;
}

function renderGroupSummary(){
  const base = DB.settings.baseCurrency;
  const groups = DB.groups.slice().sort((a,b)=>a.sort-b.sort);
  const ungrouped = DB.accounts.filter(a=>!a.groupId);
  const blocks = groups.map(g=>{
    const accs = DB.accounts.filter(a=>a.groupId===g.id && !a.archived);
    if(!accs.length) return '';
    const sum = accs.reduce((a,x)=>a+toBase(accountBalance(x.id),x.currency),0);
    return `<div class="hbar-row">
      <div class="lbl"><span style="display:inline-block;width:6px;height:12px;border-radius:3px;background:${g.color};margin-right:6px"></span>${escapeHtml(g.name)} <span class="muted small">(${accs.length})</span></div>
      <div class="bar-track"><div class="bar" style="width:0%"></div></div>
      <div class="amt">${fmtBase(sum,{sign:sum<0})}</div>
    </div>`;
  }).join('');
  const nw = netWorth();
  const maxAbs = Math.max(1, ...groups.flatMap(g=>{
    const accs = DB.accounts.filter(a=>a.groupId===g.id && !a.archived);
    return [Math.abs(accs.reduce((a,x)=>a+toBase(accountBalance(x.id),x.currency),0))];
  }));
  // apply widths via CSS after render — let's just use data-width and set inline
  const root = `<div class="col" style="gap:6px">${blocks}</div>
    <div class="sep"></div>
    <div class="hbar-row"><div class="lbl"><strong>净资产</strong></div><div class="bar-track"><div class="bar" style="background:linear-gradient(90deg,#4f6ef7,#7e51e8);width:100%"></div></div><div class="amt"><strong>${fmtBase(nw.net)}</strong></div></div>`;
  // set widths
  setTimeout(()=>{
    const rows = document.querySelectorAll('#view .hbar-row');
    rows.forEach(r=>{
      const amtEl = r.querySelector('.amt');
      if(!amtEl) return;
      const numTxt = amtEl.textContent.replace(/[^\d.-]/g,'');
      const v = Math.abs(num(numTxt));
      const bar = r.querySelector('.bar');
      if(bar) bar.style.width = (v / maxAbs * 100).toFixed(1) + '%';
    });
  },0);
  return root;
}

function renderRecentTx(){
  const rows = DB.transactions.slice().sort((a,b)=>b.date.localeCompare(a.date) || b.id.localeCompare(a.id)).slice(0,10);
  if(!rows.length) return '<div class="empty">暂无交易</div>';
  return `<div class="list-card">${rows.map(t=>txRow(t)).join('')}</div>`;
}

function txRow(t){
  const acc = accById(t.accountId);
  const to = accById(t.toAccountId);
  const party = partyById(t.partyId);
  const tags = (t.tagIds||[]).map(id=>tagById(id)).filter(Boolean);
  let sign = '', amt = num(t.amount);
  if(t.type==='expense') sign='-';
  else if(t.type==='income') sign='+';
  const catLabel = ((CAT_PRESETS[t.type==='expense'?'expense':'income'])||[]).find(c=>c.v===t.category)?.lbl || t.category;
  const cur = curByCode(t.currency);
  const isForeign = t.currency !== DB.settings.baseCurrency;
  return `<div class="row2">
    <div style="width:60px">
      <div class="muted small">${fmtMD(t.date)}</div>
    </div>
    <div class="meta">
      <div><span class="badge ${t.type==='expense'?'exp':t.type==='income'?'inc':'info'}">${t.type==='expense'?'支出':t.type==='income'?'收入':'转账'}</span>
        <strong style="margin-left:4px">${escapeHtml(catLabel||'未分类')}</strong>
        ${party? ` <span class="muted small">· ${escapeHtml(party.name)}</span>` : ''}
        ${t.installmentId? `<span class="badge accent" style="margin-left:4px">分期</span>`:''}
      </div>
      <div class="muted small" style="margin-top:3px">
        ${acc? `<span class="chip"><span class="dot" style="background:${accIconColor(acc)}"></span>${escapeHtml(acc.name)}</span>`:''}
        ${to? ` → <span class="chip"><span class="dot" style="background:${accIconColor(to)}"></span>${escapeHtml(to.name)}</span>`:''}
        ${tags.map(tg=>`<span class="chip" style="border-color:transparent;background:${tg.color}1a;color:${tg.color}">${escapeHtml(tg.name)}</span>`).join('')}
        ${t.note? `<span style="margin-left:4px">${escapeHtml(t.note)}</span>`:''}
      </div>
    </div>
    <div class="amt ${t.type==='expense'?'exp':t.type==='income'?'inc':''}" style="text-align:right;min-width:130px">
      ${sign}${fmtMoney(amt, t.currency)} ${cur.code}
      ${isForeign? `<div class="muted small">≈ ${fmtBase(toBase(amt, t.currency))}</div>`:''}
    </div>
    <div style="display:flex;gap:4px">
      <button class="iconbtn" data-act="edit-tx" data-id="${t.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
      <button class="iconbtn" data-act="del-tx" data-id="${t.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
    </div>
  </div>`;
}

function accIconColor(a){
  const t = ACCOUNT_TYPES.find(x=>x.v===a.type);
  return t?t.clr:'#737b95';
}

function groupBy(arr, key){
  const o = {};
  arr.forEach(x=>{ o[x[key]] = (o[x[key]]||[]).concat(x); });
  return o;
}

/* ============================================================
 * 视图：账户 Accounts
 * ============================================================ */
function renderAccounts(view){
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div>
        <div class="muted small">为账户分组便于横向比较，支持资产/负债账户，对账、编辑、归档都在此完成。</div>
      </div>
      <div class="row" style="gap:8px">
        <button class="btn" data-act="manage-groups"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7h18M3 12h18M3 17h18"/></svg>管理分组</button>
        <button class="btn" data-act="manage-currencies"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 1v22M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>汇率设置</button>
        <button class="btn primary" data-act="new-account"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 5v14M5 12h14"/></svg>新增账户</button>
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div class="card-h"><h3>汇率（兑基准币种 ${DB.settings.baseCurrency}）</h3><span class="muted small right">在「设置」中可批量调整</span></div>
      <div class="scroll-x" style="padding-bottom:4px">
        ${DB.currencies.map(c=>`
          <div class="badge" style="font-size:12.5px;padding:6px 10px;background:var(--panel-2)">
            <strong>${c.symbol} ${c.code}</strong>
            <span class="muted">× ${num(c.rate).toFixed(4)}</span>
            ${c.code===DB.settings.baseCurrency?'<span class="badge accent" style="margin-left:6px">基准</span>':''}
          </div>
        `).join('')}
      </div>
    </div>

    <div id="acc-list"></div>
  `;
  renderAccountList();
}

function renderAccountList(){
  const wrap = $('#acc-list');
  if(!wrap) return;
  const groups = DB.groups.slice().sort((a,b)=>a.sort-b.sort);
  let html = '';
  for(const g of groups){
    const accs = DB.accounts.filter(a=>a.groupId===g.id && !a.archived);
    if(!accs.length) continue;
    const sum = accs.reduce((a,x)=>a+toBase(accountBalance(x.id),x.currency),0);
    const hasLiab = accs.some(isLiability);
    html += `<div class="group-detail" open>
      <summary>
        <span class="bar" style="background:${g.color}"></span>
        <strong>${escapeHtml(g.name)}</strong>
        <span class="muted small">${accs.length} 个账户${hasLiab?' · 含负债':''}</span>
        <span class="right" style="font-variant-numeric:tabular-nums"><strong>${fmtBase(sum,{sign:sum<0})}</strong></span>
      </summary>
      <div class="grid grid-3" style="padding:8px 0 16px">${accs.map(accCardHTML).join('')}</div>
    </div>`;
  }
  // 未分组
  const ungrouped = DB.accounts.filter(a=>!a.groupId && !a.archived);
  if(ungrouped.length){
    const sum = ungrouped.reduce((a,x)=>a+toBase(accountBalance(x.id),x.currency),0);
    html += `<div class="group-detail" open>
      <summary>
        <span class="bar" style="background:#737b95"></span>
        <strong>未分组</strong>
        <span class="muted small">${ungrouped.length} 个账户</span>
        <span class="right"><strong>${fmtBase(sum)}</strong></span>
      </summary>
      <div class="grid grid-3" style="padding:8px 0 16px">${ungrouped.map(accCardHTML).join('')}</div>
    </div>`;
  }
  // 已归档
  const archived = DB.accounts.filter(a=>a.archived);
  if(archived.length){
    html += `<details>
      <summary class="muted small" style="padding:6px 0">已归档账户（${archived.length}）</summary>
      <div class="grid grid-3">${archived.map(accCardHTML).join('')}</div>
    </details>`;
  }
  if(!html) html = `<div class="empty">还没有任何账户，<a data-act="new-account" style="cursor:pointer">立即新增</a></div>`;
  wrap.innerHTML = html;
}

function accCardHTML(a){
  const bal = accountBalance(a.id);
  const t = ACCOUNT_TYPES.find(x=>x.v===a.type);
  const isFore = a.currency !== DB.settings.baseCurrency;
  const baseBal = toBase(bal, a.currency);
  const lastRecon = DB.reconciliations.filter(r=>r.accountId===a.id).sort((a,b)=>b.date.localeCompare(a.date))[0];
  const cur = accCycleOf(a, new Date());
  const cycleLabel = accCycleRangeLabel(a);
  return `<div class="acc-card">
    <div class="head">
      <div class="acc-ico" style="background:${t?t.clr:'#737b95'}">${a.icon||t.lbl[0]}</div>
      <div style="min-width:0;flex:1">
        <div class="name">${escapeHtml(a.name)}</div>
        <div class="sub">${t?t.lbl:a.type} · ${a.currency}${a.note? ' · '+escapeHtml(a.note) : ''}</div>
        <div class="muted small" style="margin-top:3px;display:flex;align-items:center;gap:6px;flex-wrap:wrap">
          <span class="badge" style="font-size:10.5px;padding:1px 7px">${cycleLabel}</span>
          <span>本期 ${fmtMD(cur.start)} ~ ${fmtMD(cur.end)}</span>
        </div>
      </div>
      <div style="display:flex;gap:4px">
        <button class="iconbtn" data-act="edit-account" data-id="${a.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
        <button class="iconbtn" data-act="archive-account" data-id="${a.id}" title="${a.archived?'取消归档':'归档'}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 8v13H3V8M1 3h22v5H1zM10 12h4"/></svg></button>
        <button class="iconbtn" data-act="del-account" data-id="${a.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
      </div>
    </div>
    <div class="between" style="align-items:flex-end">
      <div>
        <div class="muted small">余额${isFore? `（${a.currency}）`:''}</div>
        <div class="bal ${isLiability(a)?'liab':''} ${bal<0?'neg':''}">${fmtMoney(bal, a.currency)}</div>
        ${isFore? `<div class="meta">≈ ${fmtBase(baseBal)}</div>`:''}
      </div>
      <div style="text-align:right">
        <div class="muted small">${lastRecon? '上次对账 '+fmtMD(lastRecon.date) : '尚未对账'}</div>
        ${lastRecon && lastRecon.status==='diff'? `<span class="badge warn" style="margin-top:4px">差异 ${fmtSigned(lastRecon.diff, a.currency)}</span>`:''}
      </div>
    </div>
    <div class="actions">
      <button class="btn sm" data-act="quick-tx" data-id="${a.id}">记一笔</button>
      <button class="btn sm" data-act="recon" data-id="${a.id}">对账</button>
      <button class="btn sm" data-act="acc-detail" data-id="${a.id}">明细</button>
    </div>
  </div>`;
}

/* ============================================================
 * 视图：流水 Transactions
 * ============================================================ */
const TX_FILTER = {type:'', accountId:'', tagIds:[], partyId:'', currency:'', category:'', q:'', from:'', to:'', page:0};

function renderTx(view){
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">所有交易按时间倒序，支持按账户 / 类型 / 标签 / 交易对象 / 币种 / 日期范围筛选。</div>
      <button class="btn primary" data-act="new-tx">记一笔</button>
    </div>
    <div class="filter-bar">
      <div class="field compact">
        <label>类型</label>
        <select class="select" id="flt-type">
          <option value="">全部</option>
          <option value="expense">支出</option>
          <option value="income">收入</option>
          <option value="transfer">转账</option>
        </select>
      </div>
      <div class="field compact">
        <label>账户</label>
        <select class="select" id="flt-acc"><option value="">全部</option>${optAccounts('')}</select>
      </div>
      <div class="field compact">
        <label>币种</label>
        <select class="select" id="flt-cur"><option value="">全部</option>${DB.currencies.map(c=>`<option value="${c.code}">${c.symbol} ${c.code}</option>`).join('')}</select>
      </div>
      <div class="field compact">
        <label>交易对象</label>
        <select class="select" id="flt-party"><option value="">全部</option>${optParties('')}</select>
      </div>
      <div class="field compact">
        <label>分类</label>
        <select class="select" id="flt-cat">
          <option value="">全部</option>
          ${CAT_PRESETS.expense.map(c=>`<option value="${c.v}">${c.ic} ${c.lbl}</option>`).join('')}
          ${CAT_PRESETS.income.map(c=>`<option value="${c.v}">${c.ic} ${c.lbl}（收入）</option>`).join('')}
        </select>
      </div>
      <div class="field compact">
        <label>开始</label>
        <input class="input" id="flt-from" type="date">
      </div>
      <div class="field compact">
        <label>结束</label>
        <input class="input" id="flt-to" type="date">
      </div>
      <div class="field" style="flex:1;min-width:140px">
        <label>关键词</label>
        <input class="input" id="flt-q" placeholder="备注 / 标签 / 交易对象">
      </div>
      <button class="btn" id="flt-reset">重置</button>
    </div>

    <div id="tx-summary"></div>

    <div id="tx-list" class="card" style="padding:0"></div>
  `;
  // restore filter values
  $('#flt-type').value = TX_FILTER.type;
  $('#flt-acc').value = TX_FILTER.accountId;
  $('#flt-cur').value = TX_FILTER.currency;
  $('#flt-party').value = TX_FILTER.partyId;
  $('#flt-cat').value = TX_FILTER.category;
  $('#flt-from').value = TX_FILTER.from;
  $('#flt-to').value = TX_FILTER.to;
  $('#flt-q').value = TX_FILTER.q;

  ['flt-type','flt-acc','flt-cur','flt-party','flt-cat','flt-from','flt-to','flt-q'].forEach(id=>{
    $('#'+id).addEventListener('input', debounce(()=>{
      TX_FILTER.type = $('#flt-type').value;
      TX_FILTER.accountId = $('#flt-acc').value;
      TX_FILTER.currency = $('#flt-cur').value;
      TX_FILTER.partyId = $('#flt-party').value;
      TX_FILTER.category = $('#flt-cat').value;
      TX_FILTER.from = $('#flt-from').value;
      TX_FILTER.to = $('#flt-to').value;
      TX_FILTER.q = $('#flt-q').value.trim().toLowerCase();
      TX_FILTER.page = 0;
      renderTxList();
    }, 200));
  });
  $('#flt-reset').addEventListener('click', ()=>{
    Object.assign(TX_FILTER, {type:'',accountId:'',tagIds:[],partyId:'',currency:'',category:'',q:'',from:'',to:'',page:0});
    renderTx(); // re-mount to reset all selects
  });
  renderTxList();
}

function renderTxList(){
  let rows = DB.transactions.slice().sort((a,b)=>b.date.localeCompare(a.date) || b.id.localeCompare(a.id));
  const f = TX_FILTER;
  if(f.type) rows = rows.filter(t=>t.type===f.type);
  if(f.accountId) rows = rows.filter(t=>t.accountId===f.accountId || t.toAccountId===f.accountId);
  if(f.currency) rows = rows.filter(t=>t.currency===f.currency);
  if(f.partyId) rows = rows.filter(t=>t.partyId===f.partyId);
  if(f.category) rows = rows.filter(t=>t.category===f.category);
  if(f.from) rows = rows.filter(t=>t.date>=f.from);
  if(f.to) rows = rows.filter(t=>t.date<=f.to);
  if(f.q){
    rows = rows.filter(t=>{
      if((t.note||'').toLowerCase().includes(f.q)) return true;
      if(partyById(t.partyId)?.name.toLowerCase().includes(f.q)) return true;
      if((t.tagIds||[]).some(id=>tagById(id)?.name.toLowerCase().includes(f.q))) return true;
      if(accById(t.accountId)?.name.toLowerCase().includes(f.q)) return true;
      if(accById(t.toAccountId)?.name.toLowerCase().includes(f.q)) return true;
      return false;
    });
  }

  // summary
  const sumInc = rows.filter(t=>t.type==='income').reduce((a,t)=>a+toBase(t.amount,t.currency),0);
  const sumExp = rows.filter(t=>t.type==='expense').reduce((a,t)=>a+toBase(t.amount,t.currency),0);
  $('#tx-summary').innerHTML = `<div class="grid grid-3" style="margin-bottom:10px">
    <div class="kpi"><div class="label">筛选结果</div><div class="v">${rows.length}</div><div class="sub">笔交易</div></div>
    <div class="kpi inc"><div class="label">收入合计</div><div class="v">${fmtBase(sumInc)}</div><div class="sub">按基准币种折算</div></div>
    <div class="kpi exp"><div class="label">支出合计</div><div class="v">${fmtBase(sumExp)}</div><div class="sub">按基准币种折算</div></div>
  </div>`;

  // pagination 50 per page
  const PAGE = 50;
  const total = rows.length;
  const pages = Math.max(1, Math.ceil(total/PAGE));
  if(TX_FILTER.page >= pages) TX_FILTER.page = pages-1;
  const slice = rows.slice(TX_FILTER.page*PAGE, TX_FILTER.page*PAGE+PAGE);

  const list = $('#tx-list');
  if(!slice.length){
    list.innerHTML = '<div class="empty" style="border:0;background:transparent">没有匹配的交易</div>';
    return;
  }
  let h = '<div>';
  slice.forEach(t=> h += txRow(t));
  h += '</div>';
  if(pages>1){
    h += `<div class="between" style="padding:10px;border-top:1px solid var(--border)">
      <span class="muted small">第 ${TX_FILTER.page+1} / ${pages} 页 · 共 ${total} 笔</span>
      <div class="row" style="gap:6px">
        <button class="btn sm" id="tx-prev" ${TX_FILTER.page===0?'disabled':''}>上一页</button>
        <button class="btn sm" id="tx-next" ${TX_FILTER.page>=pages-1?'disabled':''}>下一页</button>
      </div>
    </div>`;
  }
  list.innerHTML = h;
  if(pages>1){
    $('#tx-prev').onclick = ()=>{ TX_FILTER.page--; renderTxList(); };
    $('#tx-next').onclick = ()=>{ TX_FILTER.page++; renderTxList(); };
  }
}

/* ============================================================
 * 视图：对账 Reconciliation
 * ============================================================ */
function renderRecon(view){
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">定期对账可发现漏记、错记或在途交易。对账时记录对账单余额，与系统账面比较，处理差异。</div>
      <button class="btn primary" data-act="new-recon">新建对账</button>
    </div>

    <div class="grid grid-2" style="margin-bottom:14px">
      <div class="card">
        <div class="card-h"><h3>账户对账状态</h3></div>
        ${renderReconStatus()}
      </div>
      <div class="card">
        <div class="card-h"><h3>对账小贴士</h3></div>
        <div class="col" style="gap:8px;color:var(--text-2)">
          <div>1. <strong>对账日</strong> 通常选择月末或账单日；输入银行/支付平台给出的对账单余额。</div>
          <div>2. 提交对账后，系统自动计算<strong>账面余额</strong>并比对差异。</div>
          <div>3. 存在差异时，可生成<strong>对账调整</strong>流水（带「对账调整」标签），或在备注中写明原因待查。</div>
          <div>4. 信用卡/花呗的<strong>负债账户</strong>同样支持对账，系统按欠款额计算。</div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-h"><h3>对账记录</h3><span class="muted small right">共 ${DB.reconciliations.length} 条</span></div>
      ${renderReconTable()}
    </div>
  `;
}

function renderReconStatus(){
  const accs = DB.accounts.filter(a=>!a.archived);
  if(!accs.length) return '<div class="empty">暂无账户</div>';
  const rows = accs.map(a=>{
    const last = DB.reconciliations.filter(r=>r.accountId===a.id).sort((x,y)=>y.date.localeCompare(x.date))[0];
    const cur = accCycleOf(a, new Date());
    const cycleLabel = accCycleRangeLabel(a);
    // 判断上次对账是否在本期内
    let inThisCycle = false;
    if(last) inThisCycle = last.date >= cur.start && last.date <= cur.end;
    return `<div class="row2">
      <div style="width:40px;font-size:18px">${a.icon||'💼'}</div>
      <div class="meta">
        <div><strong>${escapeHtml(a.name)}</strong> <span class="muted small">${a.currency}</span></div>
        <div class="muted small">账面 ${fmtMoney(accountBalance(a.id), a.currency)} · 周期：${cycleLabel}</div>
        <div class="muted small">本期 ${fmtMD(cur.start)} ~ ${fmtMD(cur.end)}${inThisCycle? ' <span class="badge success" style="font-size:10px;padding:1px 6px">已对账</span>': last? ' <span class="badge warn" style="font-size:10px;padding:1px 6px">未在本期</span>' : ''}</div>
      </div>
      <div style="min-width:140px;text-align:right">
        ${last? `<div class="muted small">${fmtMD(last.date)}</div>
          ${last.status==='balanced'? '<span class="badge success">已平账</span>' : last.status==='adjusted'? '<span class="badge info">已调整</span>' : '<span class="badge warn">差异 '+fmtSigned(last.diff,a.currency)+'</span>'}` :
          '<span class="badge">未对账</span>'}
      </div>
      <button class="btn sm" data-act="recon" data-id="${a.id}">对账</button>
    </div>`;
  }).join('');
  return `<div class="list-card">${rows}</div>`;
}

function renderReconTable(){
  const rows = DB.reconciliations.slice().sort((a,b)=>b.date.localeCompare(a.date));
  if(!rows.length) return '<div class="empty">还没有对账记录</div>';
  return `<div class="table-wrap"><table class="table">
    <thead><tr><th>对账日</th><th>账户</th><th>所属周期</th><th>账面余额</th><th>对账单余额</th><th>差异</th><th>状态</th><th>备注</th><th></th></tr></thead>
    <tbody>${rows.map(r=>{
      const acc = accById(r.accountId);
      const status = r.status==='balanced'? '<span class="badge success">已平账</span>' : r.status==='adjusted'? '<span class="badge info">已调整</span>' : '<span class="badge warn">待处理</span>';
      const cyc = acc ? accCycleOf(acc, r.date) : null;
      return `<tr>
        <td>${fmtDate(r.date)}</td>
        <td>${acc? escapeHtml(acc.icon||'')+' '+escapeHtml(acc.name): '—'}</td>
        <td class="muted small">${cyc? fmtMD(cyc.start)+' ~ '+fmtMD(cyc.end) : '—'}</td>
        <td>${fmtMoney(r.systemBalance, acc?acc.currency:'CNY')}</td>
        <td>${fmtMoney(r.statementBalance, acc?acc.currency:'CNY')}</td>
        <td class="${r.diff<0?'exp':'inc'}"><strong>${fmtSigned(r.diff, acc?acc.currency:'CNY')}</strong></td>
        <td>${status}</td>
        <td class="muted small">${escapeHtml(r.note||'')}</td>
        <td>
          <div class="row" style="gap:4px">
            ${r.status==='diff'? `<button class="btn sm primary" data-act="recon-adjust" data-id="${r.id}">调整</button>`:''}
            <button class="iconbtn" data-act="del-recon" data-id="${r.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
          </div>
        </td>
      </tr>`;
    }).join('')}</tbody>
  </table></div>`;
}

/* ============================================================
 * 视图：分期付款 Installments
 * ============================================================ */
function renderInstallments(view){
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">记录分期付款计划（房贷、车贷、信用卡分期、白条、花呗等），系统自动按周期生成待还清单并标记进度。</div>
      <button class="btn primary" data-act="new-inst">新增分期</button>
    </div>
    <div class="grid grid-2" id="inst-list"></div>
  `;
  renderInstList();
}

function renderInstList(){
  const wrap = $('#inst-list'); if(!wrap) return;
  if(!DB.installments.length){ wrap.innerHTML = '<div class="empty">还没有分期付款计划，<a data-act="new-inst" style="cursor:pointer">立即新增</a></div>'; return; }
  wrap.innerHTML = DB.installments.map(instCardHTML).join('');
}

function instSchedule(inst){
  const n = inst.periods;
  const principal = round2(inst.totalAmount/n);
  const feeTotal = round2(inst.totalAmount * (inst.feeRate||0));
  const feePer = round2(feeTotal/n);
  const rows=[];
  for(let i=1;i<=n;i++){
    const isLast = i===n;
    const p = isLast ? round2(inst.totalAmount - principal*(n-1)) : principal;
    const f = isLast ? round2(feeTotal - feePer*(n-1)) : feePer;
    const due = addPeriods(inst.startDate, i, inst.interval);
    rows.push({index:i, principal:p, fee:f, total:round2(p+f), dueDate:due, paid:i<=inst.paidPeriods});
  }
  return rows;
}

function instCardHTML(inst){
  const acc = accById(inst.accountId);
  const party = partyById(inst.partyId);
  const sched = instSchedule(inst);
  const paid = inst.paidPeriods;
  const pct = Math.round(paid/inst.periods*100);
  const paidSum = sched.filter(r=>r.paid).reduce((a,r)=>a+r.total,0);
  const remainSum = round2(inst.totalAmount + (inst.totalAmount*(inst.feeRate||0)) - paidSum);
  const next = sched.find(r=>!r.paid);
  return `<div class="card">
    <div class="between" style="margin-bottom:8px">
      <div>
        <div style="font-weight:700;font-size:15px">${escapeHtml(inst.name)}</div>
        <div class="muted small">${party? escapeHtml(party.name)+' · ':''}${acc? escapeHtml(acc.name)+' · ':''}${curByCode(inst.currency).code} · ${inst.interval==='monthly'?'按月':inst.interval==='biweekly'?'按双周':'按季'}${inst.feeRate? ' · 手续费率 '+(inst.feeRate*100).toFixed(2)+'%':''}</div>
      </div>
      <div class="row" style="gap:4px">
        ${inst.status==='active'? '<span class="badge info">进行中</span>' : '<span class="badge success">已结清</span>'}
        <button class="iconbtn" data-act="edit-inst" data-id="${inst.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
        <button class="iconbtn" data-act="del-inst" data-id="${inst.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
      </div>
    </div>

    <div class="grid grid-3" style="margin:8px 0 12px">
      <div><div class="muted small">总额</div><div style="font-weight:700;font-size:18px">${fmtMoney(inst.totalAmount, inst.currency)}</div></div>
      <div><div class="muted small">已付 / 期数</div><div style="font-weight:700;font-size:18px">${paid} / ${inst.periods}</div></div>
      <div><div class="muted small">剩余应还</div><div style="font-weight:700;font-size:18px">${fmtMoney(remainSum, inst.currency)}</div></div>
    </div>

    <div class="progress"><span style="width:${pct}%"></span></div>
    <div class="between" style="margin-top:6px"><span class="muted small">进度 ${pct}%</span><span class="muted small">每期约 ${fmtMoney(sched[0]?.total||0, inst.currency)}</span></div>

    <div class="sep"></div>

    <div class="schedule">
      ${sched.slice(Math.max(0,paid-1), paid+4).map(r=>`
        <div class="row ${r.paid?'paid':''}">
          <div class="idx">${r.index}</div>
          <div>
            <div style="font-weight:600">${fmtMoney(r.total, inst.currency)}</div>
            <div class="due">本金 ${fmtMoney(r.principal, inst.currency)}${r.fee?` · 费 ${fmtMoney(r.fee, inst.currency)}`:''}</div>
          </div>
          <div class="due">到期 ${fmtDate(r.dueDate)}</div>
          <div>${r.paid? '<span class="badge success">已付</span>' : '<span class="badge warn">待付</span>'}</div>
          <div>
            ${!r.paid && inst.status==='active'? `<button class="btn sm primary" data-act="inst-pay" data-id="${inst.id}" data-period="${r.index}">记一笔</button>` : ''}
          </div>
        </div>
      `).join('')}
      ${sched.length > paid+4? `<div class="muted small" style="text-align:center;padding:6px">… 还有 ${sched.length - (paid+4)} 期</div>`:''}
    </div>

    <div class="row" style="gap:6px;margin-top:12px;flex-wrap:wrap">
      ${inst.status==='active'? `<button class="btn success sm" data-act="inst-settle" data-id="${inst.id}">提前结清</button>`:''}
      <button class="btn sm" data-act="inst-toggle" data-id="${inst.id}">${inst.status==='active'?'标记结清':'重新激活'}</button>
    </div>
  </div>`;
}

/* ============================================================
 * 视图：统计 Statistics
 * ============================================================ */
const STAT_FILTER = {period:'month', custom:false, from:'', to:''};

function renderStats(view){
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">按周期聚合数据，查看收支趋势、分类、标签、交易对象、币种和账户结构。</div>
      <div class="seg" id="stat-period">
        <button data-p="month">本月</button>
        <button data-p="3m" class="active">近 3 月</button>
        <button data-p="year">本年</button>
        <button data-p="all">全部</button>
      </div>
    </div>

    <div class="grid grid-4" id="stat-kpi" style="margin-bottom:14px"></div>

    <div class="grid grid-2" style="margin-bottom:14px">
      <div class="card">
        <div class="card-h"><h3>收支趋势（按月）</h3></div>
        <div id="stat-trend"></div>
      </div>
      <div class="card">
        <div class="card-h"><h3>支出分类</h3></div>
        <div id="stat-cat"></div>
      </div>
    </div>

    <div class="grid grid-2" style="margin-bottom:14px">
      <div class="card">
        <div class="card-h"><h3>标签消费排行</h3></div>
        <div id="stat-tags"></div>
      </div>
      <div class="card">
        <div class="card-h"><h3>交易对象排行</h3></div>
        <div id="stat-parties"></div>
      </div>
    </div>

    <div class="grid grid-2">
      <div class="card">
        <div class="card-h"><h3>账户结构（折算 ${DB.settings.baseCurrency}）</h3></div>
        <div id="stat-accs"></div>
      </div>
      <div class="card">
        <div class="card-h"><h3>币种分布</h3></div>
        <div id="stat-curs"></div>
      </div>
    </div>
  `;
  // bind period seg
  $$('#stat-period button').forEach(b=> b.addEventListener('click', ()=>{
    STAT_FILTER.period = b.dataset.p;
    $$('#stat-period button').forEach(x=>x.classList.toggle('active', x===b));
    renderStatBody();
  }));
  $$('#stat-period button').forEach(b=> b.classList.toggle('active', b.dataset.p===STAT_FILTER.period));
  renderStatBody();
}

function statRange(){
  const today = new Date();
  if(STAT_FILTER.period==='month'){
    const start = new Date(today.getFullYear(), today.getMonth(), 1);
    return [fmtDate(start), fmtDate(today)];
  }
  if(STAT_FILTER.period==='3m'){
    const start = new Date(today.getFullYear(), today.getMonth()-2, 1);
    return [fmtDate(start), fmtDate(today)];
  }
  if(STAT_FILTER.period==='year'){
    return [`${today.getFullYear()}-01-01`, fmtDate(today)];
  }
  return ['',''];
}

function renderStatBody(){
  const [from, to] = statRange();
  const rows = DB.transactions.filter(t=>{
    if(t.type==='transfer') return false;
    if(from && t.date<from) return false;
    if(to && t.date>to) return false;
    return true;
  });
  const inc = rows.filter(t=>t.type==='income').reduce((a,t)=>a+toBase(t.amount,t.currency),0);
  const exp = rows.filter(t=>t.type==='expense').reduce((a,t)=>a+toBase(t.amount,t.currency),0);
  $('#stat-kpi').innerHTML = `
    <div class="kpi inc"><div class="label">收入</div><div class="v">${fmtBase(inc)}</div><div class="sub">${rows.filter(t=>t.type==='income').length} 笔</div></div>
    <div class="kpi exp"><div class="label">支出</div><div class="v">${fmtBase(exp)}</div><div class="sub">${rows.filter(t=>t.type==='expense').length} 笔</div></div>
    <div class="kpi net"><div class="label">结余</div><div class="v">${fmtBase(inc-exp)}</div><div class="sub">${(inc-exp>0?'储蓄':'超支')}</div></div>
    <div class="kpi"><div class="label">日均支出</div><div class="v">${fmtBase(exp/Math.max(1, ((to?new Date(to):new Date()) - (from?new Date(from):new Date(DB.transactions[0]?.date||'2026-01-01')))/86400000 + 1))}</div><div class="sub">按区间</div></div>
  `;
  // trend
  $('#stat-trend').innerHTML = renderTrendChart(rows);
  // category
  $('#stat-cat').innerHTML = renderCategoryDonut(rows.filter(t=>t.type==='expense'),'expense');
  // tags
  $('#stat-tags').innerHTML = renderHBars(rows.filter(t=>t.type==='expense'), t=> (t.tagIds||[]).map(id=>tagById(id)).filter(Boolean), '标签');
  // parties
  $('#stat-parties').innerHTML = renderHBars(rows.filter(t=>t.type==='expense'), t=> [partyById(t.partyId)].filter(Boolean), '交易对象');
  // accounts
  $('#stat-accs').innerHTML = renderAccountStructure();
  // currencies
  $('#stat-curs').innerHTML = renderCurrencyDistribution();
}

function renderTrendChart(rows){
  const base = DB.settings.baseCurrency;
  // group by month
  const months = {};
  rows.forEach(t=>{
    const ym = t.date.slice(0,7);
    months[ym] = months[ym] || {inc:0, exp:0};
    months[ym][t.type==='income'?'inc':'exp'] += toBase(t.amount,t.currency);
  });
  const list = Object.entries(months).sort();
  if(!list.length) return '<div class="empty">区间内没有数据</div>';
  const max = Math.max(1, ...list.flatMap(([k,v])=>[v.inc, v.exp]));
  const W=520, H=200, padL=40, padR=8, padT=10, padB=30;
  const innerW = W-padL-padR, innerH = H-padT-padB;
  const bw = innerW/list.length;
  const yFor = v => padT + innerH - (v/max)*innerH;
  let html = '';
  list.forEach(([ym,v],i)=>{
    const xc = padL + i*bw;
    const bw2 = bw - 6;
    html += `<rect x="${xc+2}" y="${yFor(v.inc)}" width="${bw2/2-1}" height="${Math.max(2, innerH-(yFor(v.inc)-padT))}" fill="var(--inc)" rx="2"/>`;
    html += `<rect x="${xc+bw2/2+1}" y="${yFor(v.exp)}" width="${bw2/2-1}" height="${Math.max(2, innerH-(yFor(v.exp)-padT))}" fill="var(--exp)" rx="2"/>`;
    html += `<text x="${xc+bw2/2}" y="${H-12}" text-anchor="middle" font-size="10" fill="var(--muted)">${ym.slice(5)}月</text>`;
  });
  let yax = '';
  for(let i=0;i<=4;i++){
    const v = max*i/4;
    const y = yFor(v);
    yax += `<line x1="${padL}" y1="${y}" x2="${W-padR}" y2="${y}" stroke="var(--border)" stroke-dasharray="2 4"/>`;
    yax += `<text x="${padL-4}" y="${y+3}" text-anchor="end" font-size="10" fill="var(--muted)">${Math.round(v)}</text>`;
  }
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:210px">${yax}${html}</svg>`;
}

function renderHBars(rows, getItems, kind){
  if(!rows.length) return `<div class="empty">没有${kind}数据</div>`;
  const base = DB.settings.baseCurrency;
  const totals = {};
  rows.forEach(t=>{
    getItems(t).forEach(item=>{
      const k = item.id;
      totals[k] = totals[k] || {name:item.name, color:item.color||'#4f6ef7', v:0};
      totals[k].v += toBase(t.amount,t.currency);
    });
  });
  const arr = Object.values(totals).filter(x=>x.v>0).sort((a,b)=>b.v-a.v).slice(0,10);
  if(!arr.length) return `<div class="empty">没有${kind}数据</div>`;
  const max = arr[0].v;
  const html = arr.map(x=>{
    const pct = (x.v/max*100).toFixed(1);
    return `<div class="hbar-row">
      <div class="lbl"><span class="dot" style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${x.color};margin-right:6px"></span>${escapeHtml(x.name)}</div>
      <div class="bar-track"><div class="bar" style="width:${pct}%;background:${x.color}"></div></div>
      <div class="amt">${fmtBase(x.v)}</div>
    </div>`;
  }).join('');
  return html;
}

function renderAccountStructure(){
  const base = DB.settings.baseCurrency;
  const groups = DB.groups.slice().sort((a,b)=>a.sort-b.sort);
  const html = [];
  groups.forEach(g=>{
    const accs = DB.accounts.filter(a=>a.groupId===g.id && !a.archived);
    if(!accs.length) return;
    const sum = accs.reduce((a,x)=>a+toBase(accountBalance(x.id),x.currency),0);
    html.push(`<div class="hbar-row">
      <div class="lbl"><span style="display:inline-block;width:6px;height:12px;border-radius:3px;background:${g.color};margin-right:6px"></span>${escapeHtml(g.name)}</div>
      <div class="bar-track"><div class="bar" style="width:0%;background:${g.color}"></div></div>
      <div class="amt">${fmtBase(sum,{sign:sum<0})}</div>
    </div>`);
  });
  const nw = netWorth();
  html.push(`<div class="sep"></div>
    <div class="hbar-row"><div class="lbl"><strong>净资产</strong></div><div class="bar-track"><div class="bar" style="background:linear-gradient(90deg,#4f6ef7,#7e51e8);width:100%"></div></div><div class="amt"><strong>${fmtBase(nw.net)}</strong></div></div>`);
  // apply widths
  setTimeout(()=>{
    const accs = DB.accounts.filter(a=>!a.archived);
    const max = Math.max(1, ...groups.map(g=> Math.abs(accs.filter(a=>a.groupId===g.id).reduce((a,x)=>a+toBase(accountBalance(x.id),x.currency),0))));
    $$('#stat-accs .hbar-row').forEach((r,i)=>{
      if(i>=groups.length) return;
      const g = groups[i];
      const sum = accs.filter(a=>a.groupId===g.id).reduce((a,x)=>a+toBase(accountBalance(x.id),x.currency),0);
      const bar = r.querySelector('.bar');
      if(bar) bar.style.width = (Math.abs(sum)/max*100).toFixed(1) + '%';
    });
  },0);
  return html.join('') || '<div class="empty">暂无账户</div>';
}

function renderCurrencyDistribution(){
  const base = DB.settings.baseCurrency;
  const map = {};
  DB.accounts.filter(a=>!a.archived).forEach(a=>{
    map[a.currency] = (map[a.currency]||0) + Math.abs(toBase(accountBalance(a.id), a.currency));
  });
  const arr = Object.entries(map).sort((a,b)=>b[1]-a[1]);
  if(!arr.length) return '<div class="empty">暂无账户</div>';
  const max = arr[0][1];
  return arr.map(([c,v])=>{
    const pct = (v/max*100).toFixed(1);
    const cur = curByCode(c);
    return `<div class="hbar-row">
      <div class="lbl">${cur.symbol} ${c} · ${escapeHtml(cur.name)}</div>
      <div class="bar-track"><div class="bar" style="width:${pct}%"></div></div>
      <div class="amt">${fmtBase(v)}</div>
    </div>`;
  }).join('');
}

/* ============================================================
 * 视图：设置 Settings
 * ============================================================ */
function renderSettings(view){
  const wp = DB.settings.wallpaper || {id:'none'};
  const accent = DB.settings.accent || 'indigo';
  view.innerHTML = `
    <div class="grid grid-2">
      <div class="card">
        <div class="card-h"><h3>外观</h3><span class="muted small">主题色 + 壁纸 + 模式</span></div>

        <div class="field">
          <label>主题色（强调色）</label>
          <div class="accent-grid" id="accent-grid">
            ${ACCENT_PRESETS.map(p=>`
              <button type="button" data-act="set-accent" data-v="${p.id}" class="${p.id===accent?'active':''}" title="${p.name}">
                <span class="swatch" style="background:linear-gradient(135deg,${p.c1} 0%,${p.c2} 100%)"></span>
              </button>
            `).join('')}
          </div>
        </div>

        <div class="sep"></div>

        <div class="field">
          <label>明暗模式</label>
          <div class="row" style="gap:8px">
            <button class="btn ${DB.settings.theme==='light'?'primary':''}" data-act="set-theme" data-v="light">☀ 浅色</button>
            <button class="btn ${DB.settings.theme==='dark'?'primary':''}" data-act="set-theme" data-v="dark">🌙 深色</button>
          </div>
        </div>

        <div class="sep"></div>

        <div class="field">
          <label>背景壁纸</label>
          <div class="wp-grid" id="wp-grid">
            ${WALLPAPER_PRESETS.map(p=>`
              <button type="button" data-act="set-wallpaper" data-v="${p.id}" class="${p.id===wp.id&&!wp.custom?'active':''}" title="${p.name}">
                <span class="wp-thumb" style="${p.id==='none'?'background:var(--panel-3)':p.id==='dots'||p.id==='grid'?`background-color:${p.bg};background-image:${p.css};background-size:${p.size}`:`background:${p.css}`}"></span>
                <span class="wp-name">${p.name}</span>
              </button>
            `).join('')}
            ${wp.custom? `
              <button type="button" data-act="set-wallpaper" data-v="custom" class="active" title="自定义">
                <span class="wp-thumb" style="background:url(${wp.custom}) center/cover"></span>
                <span class="wp-name">自定义</span>
              </button>
            `:`
              <label style="cursor:pointer;border-radius:12px;border:2px dashed var(--border-strong);display:grid;place-items:center;aspect-ratio:4/3;color:var(--muted);font-size:11px">
                <input type="file" accept="image/*" data-act="upload-wallpaper" style="display:none">
                + 上传图片
              </label>
            `}
          </div>
          <div class="row" style="margin-top:10px;gap:14px;align-items:center">
            <div class="field" style="flex:1">
              <label>卡片透明度（${(wp.opacity??0.78).toFixed(2)}）</label>
              <input type="range" min="0.4" max="0.95" step="0.01" id="wp-opacity" value="${wp.opacity??0.78}">
            </div>
            <div class="field" style="flex:1">
              <label>背景模糊（${wp.blur??16}px）</label>
              <input type="range" min="0" max="28" step="1" id="wp-blur" value="${wp.blur??16}">
            </div>
          </div>
          ${wp.custom||wp.id!=='none'? `<div class="row" style="margin-top:8px;gap:8px">
            <button class="btn sm" data-act="wp-reset">恢复默认（无壁纸）</button>
            ${wp.custom? '<button class="btn sm danger" data-act="wp-remove-custom">删除自定义图片</button>':''}
          </div>`:''}
        </div>
      </div>

      <div class="card">
        <div class="card-h"><h3>基准币种</h3></div>
        <div class="field">
          <label>所有净资产与统计图表都将按该币种折算显示</label>
          <select class="select" id="set-base">${optCurrencies(DB.settings.baseCurrency)}</select>
        </div>
        <div class="sep"></div>
        <div class="field">
          <label>数据管理</label>
          <div class="col" style="gap:8px">
            <button class="btn" data-act="export-json">导出 JSON 备份</button>
            <label class="btn" style="cursor:pointer"><input type="file" accept=".json" data-act="import-json" style="display:none">导入 JSON 备份</label>
            <button class="btn warn" data-act="reset-demo">重置为示例数据</button>
            <button class="btn danger" data-act="clear-all">清空所有数据</button>
          </div>
        </div>
      </div>
    </div>

      <div class="card">
        <div class="card-h"><h3>汇率管理</h3><button class="btn sm" data-act="add-cur">+ 添加币种</button></div>
        <div class="muted small" style="margin-bottom:8px">所有汇率相对基准币种（${DB.settings.baseCurrency}）。基准币种汇率固定为 1。</div>
        <div class="table-wrap"><table class="table" id="cur-table">
          <thead><tr><th>代码</th><th>名称</th><th>符号</th><th>汇率 (→${DB.settings.baseCurrency})</th><th></th></tr></thead>
          <tbody>${DB.currencies.map(c=>`<tr>
            <td><strong>${c.code}</strong></td>
            <td>${escapeHtml(c.name)}</td>
            <td>${c.symbol}</td>
            <td><input class="input num" type="number" step="0.0001" data-cur-rate="${c.code}" value="${c.rate}" ${c.code===DB.settings.baseCurrency?'disabled':''}></td>
            <td>${c.code===DB.settings.baseCurrency? '<span class="badge accent">基准</span>' : `<button class="iconbtn" data-act="del-cur" data-code="${c.code}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>`}</td>
          </tr>`).join('')}</tbody>
        </table></div>
      </div>
    </div>

    <div class="grid grid-2" style="margin-top:14px">
      <div class="card">
        <div class="card-h"><h3>标签管理</h3><button class="btn sm" data-act="add-tag">+ 添加标签</button></div>
        <div class="muted small" style="margin-bottom:8px">标签用于对交易进行多维度标记，方便统计与筛选。</div>
        <div class="table-wrap"><table class="table">
          <thead><tr><th>颜色</th><th>名称</th><th>使用次数</th><th></th></tr></thead>
          <tbody>${DB.tags.map(t=>{
            const cnt = DB.transactions.filter(tx=>(tx.tagIds||[]).includes(t.id)).length;
            return `<tr><td><span style="display:inline-block;width:18px;height:18px;border-radius:5px;background:${t.color}"></span></td><td>${escapeHtml(t.name)}</td><td>${cnt}</td><td><button class="iconbtn" data-act="edit-tag" data-id="${t.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button> <button class="iconbtn" data-act="del-tag" data-id="${t.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button></td></tr>`;
          }).join('')}</tbody>
        </table></div>
      </div>

      <div class="card">
        <div class="card-h"><h3>交易对象管理</h3><button class="btn sm" data-act="add-party">+ 添加交易对象</button></div>
        <div class="muted small" style="margin-bottom:8px">交易对象即每笔交易的对手方：商户、个人、公司等。</div>
        <div class="table-wrap"><table class="table">
          <thead><tr><th>名称</th><th>类型</th><th>使用次数</th><th></th></tr></thead>
          <tbody>${DB.parties.map(p=>{
            const cnt = DB.transactions.filter(tx=>tx.partyId===p.id).length;
            return `<tr><td>${escapeHtml(p.name)}</td><td><span class="badge">${escapeHtml(p.kind)}</span></td><td>${cnt}</td><td><button class="iconbtn" data-act="edit-party" data-id="${p.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button> <button class="iconbtn" data-act="del-party" data-id="${p.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button></td></tr>`;
          }).join('')}</tbody>
        </table></div>
      </div>
    </div>

    <div class="card" style="margin-top:14px">
      <div class="card-h"><h3>账户分组管理</h3><button class="btn sm" data-act="add-group">+ 添加分组</button></div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>顺序</th><th>颜色</th><th>名称</th><th>账户数</th><th></th></tr></thead>
        <tbody>${DB.groups.slice().sort((a,b)=>a.sort-b.sort).map(g=>{
          const cnt = DB.accounts.filter(a=>a.groupId===g.id).length;
          return `<tr>
            <td><input class="input num" type="number" data-grp-sort="${g.id}" value="${g.sort}" style="width:60px"></td>
            <td><input type="color" value="${g.color}" data-grp-color="${g.id}" style="width:34px;height:24px;border:0;background:transparent"></td>
            <td>${escapeHtml(g.name)}</td>
            <td>${cnt}</td>
            <td><button class="iconbtn" data-act="edit-group" data-id="${g.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button> <button class="iconbtn" data-act="del-group" data-id="${g.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button></td>
          </tr>`;
        }).join('')}</tbody>
      </table></div>
    </div>
  `;
  // events
  $('#set-base').addEventListener('change', e=>{
    DB.settings.baseCurrency = e.target.value;
    save(); render();
    toast('基准币种已更新','success');
  });
  // 导入 JSON 由全局 change 处理（data-act="import-json"）
  // 壁纸上传由全局 change 处理（data-act="upload-wallpaper"）
  // 壁纸透明度 / 模糊度滑块
  const opaInp = $('#wp-opacity');
  if(opaInp){
    opaInp.addEventListener('input', e=>{
      DB.settings.wallpaper.opacity = num(e.target.value);
      applyWallpaper();
    });
    opaInp.addEventListener('change', ()=> save());
  }
  const blurInp = $('#wp-blur');
  if(blurInp){
    blurInp.addEventListener('input', e=>{
      DB.settings.wallpaper.blur = num(e.target.value);
      applyWallpaper();
    });
    blurInp.addEventListener('change', ()=> save());
  }
  // rate edit
  $$('#cur-table [data-cur-rate]').forEach(inp=>{
    inp.addEventListener('change', e=>{
      const c = DB.currencies.find(x=>x.code===e.target.dataset.curRate);
      c.rate = num(e.target.value);
      if(c.rate<=0) c.rate = 1;
      save(); render();
    });
  });
  // group inline edits
  $$('[data-grp-sort]').forEach(inp=>{
    inp.addEventListener('change', e=>{
      const g = groupById(e.target.dataset.grpSort);
      g.sort = num(e.target.value)||1;
      save(); render();
    });
  });
  $$('[data-grp-color]').forEach(inp=>{
    inp.addEventListener('change', e=>{
      const g = groupById(e.target.dataset.grpColor);
      g.color = e.target.value;
      save(); render();
    });
  });
}

/* ============================================================
 * 模态表单
 * ============================================================ */
function openTxForm(id, preset={}){
  const t = id ? DB.transactions.find(x=>x.id===id) : null;
  const data = t ? {...t} : {
    type:preset.type || 'expense',
    accountId:preset.accountId || '',
    toAccountId:'',
    amount:0,
    currency:'CNY',
    category:'',
    partyId:'',
    tagIds:[],
    date:todayStr(),
    note:'',
  };
  openModal({
    title: t? '编辑交易' : '新增交易',
    large:true,
    body: `
      <div class="type-tabs" id="tx-type">
        <button data-v="expense" class="${data.type==='expense'?'active exp':''}">支出</button>
        <button data-v="income" class="${data.type==='income'?'active inc':''}">收入</button>
        <button data-v="transfer" class="${data.type==='transfer'?'active transfer':''}">转账</button>
      </div>
      <div class="sep"></div>
      <div class="grid grid-2">
        <div class="field"><label>日期</label><input class="input" type="date" id="tx-date" value="${data.date}"></div>
        <div class="field"><label>金额</label><input class="input num" type="number" step="0.01" id="tx-amount" value="${data.amount}"></div>
        <div class="field"><label>${data.type==='transfer'?'转出账户':'账户'}</label><select class="select" id="tx-acc">${optAccounts(data.accountId)}</select></div>
        ${data.type==='transfer'? `<div class="field"><label>转入账户</label><select class="select" id="tx-to">${optAccounts(data.toAccountId)}</select></div>` : ''}
        <div class="field"><label>币种</label><select class="select" id="tx-cur">${optCurrencies(data.currency)}</select></div>
        ${data.type==='transfer'? '' : `<div class="field"><label>分类</label><select class="select" id="tx-cat">${optCategories(data.category, data.type)}</select></div>`}
        <div class="field"><label>交易对象</label><select class="select" id="tx-party"><option value="">— 无 —</option>${optParties(data.partyId)}</select></div>
        ${data.type==='transfer'? '' : `<div class="field" style="grid-column:1/-1"><label>标签（可多选）</label><div class="pill-row" id="tx-tags">${DB.tags.map(t=>`<span class="pill ${data.tagIds.includes(t.id)?'active':''}" data-tag="${t.id}" style="--sw:${t.color}"><span class="swatch" style="background:${t.color}"></span>${escapeHtml(t.name)}</span>`).join('')}</div></div>`}
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="tx-note" value="${escapeHtml(data.note||'')}" placeholder="例如：午餐、加油"></div>
      </div>
    `,
    footer: `
      ${t? '<button class="btn danger" data-act="delete-current-tx" data-id="'+t.id+'">删除</button>' : ''}
      <span style="flex:1"></span>
      <button class="btn" data-close>取消</button>
      <button class="btn primary" id="tx-save">保存</button>
    `,
    onMount(modal){
      const typeBtns = modal.querySelectorAll('#tx-type button');
      const accSel = modal.querySelector('#tx-acc');
      const toSel = modal.querySelector('#tx-to');
      const curSel = modal.querySelector('#tx-cur');
      const catSel = modal.querySelector('#tx-cat');
      typeBtns.forEach(b=>b.addEventListener('click', ()=>{
        const v = b.dataset.v;
        typeBtns.forEach(x=>{ x.className = ''; });
        b.className = 'active ' + (v==='expense'?'exp':v==='income'?'inc':'transfer');
        modal.dataset.type = v;
        openTxForm_refresh(modal, v);
      }));
      modal.dataset.type = data.type;
      // when account changes, default currency to account's currency
      accSel.addEventListener('change', ()=>{
        const a = accById(accSel.value);
        if(a) curSel.value = a.currency;
      });
      if(toSel) toSel.addEventListener('change', ()=>{
        const a = accById(toSel.value);
        if(a) curSel.value = a.currency;
      });
      // tag toggle
      const tagWrap = modal.querySelector('#tx-tags');
      if(tagWrap) tagWrap.addEventListener('click', e=>{
        const p = e.target.closest('.pill'); if(!p) return;
        p.classList.toggle('active');
      });
      $('#tx-save').addEventListener('click', ()=>{
        const saveBtn = $('#tx-save');
        const v = {
          type: modal.dataset.type,
          accountId: $('#tx-acc').value,
          toAccountId: toSel ? $('#tx-to').value : '',
          amount: num($('#tx-amount').value),
          currency: $('#tx-cur').value,
          date: $('#tx-date').value || todayStr(),
          category: catSel ? $('#tx-cat').value : 'other',
          partyId: $('#tx-party').value || null,
          tagIds: tagWrap ? Array.from(tagWrap.querySelectorAll('.pill.active')).map(x=>x.dataset.tag) : [],
          note: $('#tx-note').value,
        };
        if(!v.accountId) return toast('请选择账户','error');
        if(v.amount<=0) return toast('请输入金额','error');
        if(v.type==='transfer' && !v.toAccountId) return toast('请选择转入账户','error');
        if(v.type==='transfer' && v.toAccountId===v.accountId) return toast('转入账户不能与转出账户相同','error');
        if(t){
          Object.assign(t, v);
        } else {
          DB.transactions.push(Object.assign({id:uid('t_')}, v));
        }
        save(); closeModal(); render();
        toast(t?'已更新':'已保存','success');
      });
      const delBtn = modal.querySelector('[data-act="delete-current-tx"]');
      if(delBtn) delBtn.addEventListener('click', ()=>{
        if(!confirm('确定删除该交易？')) return;
        DB.transactions = DB.transactions.filter(x=>x.id!==t.id);
        save(); closeModal(); render();
        toast('已删除','success');
      });
    }
  });
}
function openTxForm_refresh(modal, type){
  // simple re-render the body
  const data = {
    type,
    accountId: $('#tx-acc').value,
    toAccountId: $('#tx-to')?$('#tx-to').value:'',
    amount: num($('#tx-amount').value),
    currency: $('#tx-cur').value,
    date: $('#tx-date').value,
    category: $('#tx-cat')?$('#tx-cat').value:'',
    partyId: $('#tx-party').value,
    tagIds: Array.from(modal.querySelectorAll('#tx-tags .pill.active')).map(x=>x.dataset.tag),
    note: $('#tx-note').value,
  };
  closeModal();
  openTxForm(null, data);
}

function openAccountForm(id){
  const a = id ? accById(id) : null;
  const data = a ? {...a} : {name:'', type:'debit', currency:'CNY', groupId:DB.groups[0]?.id||'', initialBalance:0, icon:'', note:'', archived:false, cycleStartDay:1, cycleEndDay:31};
  // 兜底旧数据缺字段
  data.cycleStartDay = data.cycleStartDay || 1;
  data.cycleEndDay   = data.cycleEndDay   || 31;
  openModal({
    title: a? '编辑账户' : '新增账户',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>账户名</label><input class="input" id="ac-name" value="${escapeHtml(data.name)}"></div>
        <div class="field"><label>类型</label><select class="select" id="ac-type">${optAccountTypes(data.type)}</select></div>
        <div class="field"><label>币种</label><select class="select" id="ac-cur">${optCurrencies(data.currency)}</select></div>
        <div class="field"><label>所属分组</label><select class="select" id="ac-grp"><option value="">— 未分组 —</option>${optGroups(data.groupId)}</select></div>
        <div class="field"><label>${isLiability(data)?'初始欠款':'初始余额'}</label><input class="input num" type="number" step="0.01" id="ac-init" value="${data.initialBalance}"></div>
        <div class="field"><label>图标（emoji 或文字）</label><input class="input" id="ac-icon" value="${escapeHtml(data.icon||'')}" maxlength="2"></div>
        <div class="field" style="grid-column:1/-1">
          <label>账单周期</label>
          <div class="row" style="gap:8px;flex-wrap:wrap;align-items:center">
            <span class="muted small">从每月</span>
            <input class="input num" type="number" min="1" max="28" id="ac-cycle-s" value="${data.cycleStartDay}" style="width:80px">
            <span class="muted small">日到</span>
            <input class="input num" type="number" min="1" max="31" id="ac-cycle-e" value="${data.cycleEndDay}" style="width:80px">
            <span class="muted small">日（含）。结束日 < 开始日 表示跨月（如信用卡 5 号 → 次月 4 号）</span>
          </div>
          <div id="ac-cycle-preview" class="muted small" style="margin-top:4px"></div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="ac-note" value="${escapeHtml(data.note||'')}"></div>
        <div class="field" style="grid-column:1/-1"><label class="row" style="gap:6px;cursor:pointer"><span class="switch"><input type="checkbox" id="ac-arch" ${data.archived?'checked':''}><span></span></span> 归档（不计入总览，但仍保留历史）</label></div>
      </div>
    `,
    footer: `
      <span style="flex:1"></span>
      <button class="btn" data-close>取消</button>
      <button class="btn primary" id="ac-save">保存</button>
    `,
    onMount(){
      // 周期预览
      const refreshCyclePreview = ()=>{
        const s = num($('#ac-cycle-s').value);
        const e = num($('#ac-cycle-e').value);
        const fakeAcc = {cycleStartDay:s, cycleEndDay:e};
        const label = accCycleRangeLabel(fakeAcc);
        $('#ac-cycle-preview').textContent = `当前周期：${label} · 今日所在周期：${accCycleOf(fakeAcc, new Date()).start} → ${accCycleOf(fakeAcc, new Date()).end}`;
      };
      $('#ac-cycle-s').addEventListener('input', refreshCyclePreview);
      $('#ac-cycle-e').addEventListener('input', refreshCyclePreview);
      refreshCyclePreview();

      $('#ac-save').addEventListener('click', ()=>{
        const v = {
          name: $('#ac-name').value.trim(),
          type: $('#ac-type').value,
          currency: $('#ac-cur').value,
          groupId: $('#ac-grp').value,
          initialBalance: num($('#ac-init').value),
          icon: $('#ac-icon').value.trim(),
          note: $('#ac-note').value,
          archived: $('#ac-arch').checked,
          cycleStartDay: Math.min(28, Math.max(1, num($('#ac-cycle-s').value) || 1)),
          cycleEndDay:   Math.min(31, Math.max(1, num($('#ac-cycle-e').value) || 31)),
        };
        if(!v.name) return toast('请填写账户名','error');
        if(a) Object.assign(a, v); else DB.accounts.push(Object.assign({id:uid('a_')}, v));
        save(); closeModal(); render();
        toast(a?'已更新':'已新增','success');
      });
    }
  });
}

function openGroupForm(id){
  const g = id ? groupById(id) : null;
  const data = g ? {...g} : {name:'', color:'#4f6ef7', sort:(DB.groups.length||0)+1};
  openModal({
    title: g? '编辑分组' : '新增分组',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label><input class="input" id="gp-name" value="${escapeHtml(data.name)}"></div>
        <div class="field"><label>排序</label><input class="input num" type="number" id="gp-sort" value="${data.sort}"></div>
        <div class="field" style="grid-column:1/-1"><label>颜色</label>${colorRow('gp-color', data.color)}</div>
      </div>
    `,
    footer:`<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="gp-save">保存</button>`,
    onMount(modal){
      const getColor = bindColorRow(modal, 'gp-color', data.color);
      $('#gp-save').addEventListener('click', ()=>{
        const v = {name:$('#gp-name').value.trim(), sort:num($('#gp-sort').value)||1, color:getColor()};
        if(!v.name) return toast('请填写名称','error');
        if(g) Object.assign(g, v); else DB.groups.push(Object.assign({id:uid('g_')}, v));
        save(); closeModal(); render();
        toast(g?'已更新':'已新增','success');
      });
    }
  });
}

function openTagForm(id){
  const t = id ? tagById(id) : null;
  const data = t ? {...t} : {name:'', color: TAG_COLORS[Math.floor(Math.random()*TAG_COLORS.length)]};
  openModal({
    title: t? '编辑标签' : '新增标签',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label><input class="input" id="tg-name" value="${escapeHtml(data.name)}"></div>
        <div class="field" style="grid-column:1/-1"><label>颜色</label>${colorRow('tg-color', data.color)}</div>
      </div>
    `,
    footer:`<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="tg-save">保存</button>`,
    onMount(modal){
      const getColor = bindColorRow(modal, 'tg-color', data.color);
      $('#tg-save').addEventListener('click', ()=>{
        const v = {name:$('#tg-name').value.trim(), color:getColor()};
        if(!v.name) return toast('请填写标签名','error');
        if(t) Object.assign(t, v); else DB.tags.push(Object.assign({id:uid('t_')}, v));
        save(); closeModal(); render();
        toast(t?'已更新':'已新增','success');
      });
    }
  });
}

function openPartyForm(id){
  const p = id ? partyById(id) : null;
  const data = p ? {...p} : {name:'', kind:'商户'};
  openModal({
    title: p? '编辑交易对象' : '新增交易对象',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label><input class="input" id="pa-name" value="${escapeHtml(data.name)}"></div>
        <div class="field"><label>类型</label><select class="select" id="pa-kind">
          <option ${data.kind==='商户'?'selected':''}>商户</option>
          <option ${data.kind==='个人'?'selected':''}>个人</option>
          <option ${data.kind==='公司'?'selected':''}>公司</option>
          <option ${data.kind==='平台'?'selected':''}>平台</option>
        </select></div>
      </div>
    `,
    footer:`<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="pa-save">保存</button>`,
    onMount(){
      $('#pa-save').addEventListener('click', ()=>{
        const v = {name:$('#pa-name').value.trim(), kind:$('#pa-kind').value};
        if(!v.name) return toast('请填写名称','error');
        if(p) Object.assign(p, v); else DB.parties.push(Object.assign({id:uid('p_')}, v));
        save(); closeModal(); render();
        toast(p?'已更新':'已新增','success');
      });
    }
  });
}

function openReconForm(presetAccId){
  // 默认选中「上一期」的对账日（按账户周期退一格）
  const presetAcc = presetAccId ? accById(presetAccId) : null;
  const defaultCycle = presetAcc ? accLastCycle(presetAcc, new Date()) : null;
  const data = {
    accountId: presetAccId || (DB.accounts[0]?.id || ''),
    date: defaultCycle ? defaultCycle.end : todayStr(),
    statementBalance: 0,
    note: ''
  };
  openModal({
    title: '新建对账',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>账户</label><select class="select" id="rc-acc">${optAccounts(data.accountId)}</select></div>
        <div class="field"><label>对账日</label><input class="input" type="date" id="rc-date" value="${data.date}"></div>
        <div class="field" style="grid-column:1/-1"><label>对账单余额</label><input class="input num" type="number" step="0.01" id="rc-stmt" value="${data.statementBalance}"></div>
        <div class="field" style="grid-column:1/-1"><label>备注（可选）</label><input class="input" id="rc-note" placeholder="例如：8月银行账单"></div>
        <div class="muted small" id="rc-info" style="grid-column:1/-1"></div>
      </div>
    `,
    footer:`<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="rc-save">保存对账</button>`,
    onMount(modal){
      const refresh = ()=>{
        const acc = accById($('#rc-acc').value);
        if(!acc){ $('#rc-info').textContent=''; return; }
        const date = $('#rc-date').value;
        const sys = accountBalance(acc.id, date);
        const cur = accCycleOf(acc, date);
        const last = accLastCycle(acc, date);
        const next = accNextCycle(acc, date);
        $('#rc-info').innerHTML = `
          <div>账户周期：<strong>${accCycleRangeLabel(acc)}</strong></div>
          <div>对账日（${date}）所在周期：<strong>${fmtMD(cur.start)} ~ ${fmtMD(cur.end)}</strong></div>
          <div>上一期：${fmtMD(last.start)} ~ ${fmtMD(last.end)}　·　下一期：${fmtMD(next.start)} ~ ${fmtMD(next.end)}</div>
          <div style="margin-top:4px">系统账面余额：<strong>${fmtMoney(sys, acc.currency)}</strong>${isLiability(acc)?'（欠款额）':''}</div>
        `;
      };
      $('#rc-acc').addEventListener('change', ()=>{
        // 切换账户时，把日期建议为该账户当前周期的结束日
        const acc = accById($('#rc-acc').value);
        if(acc){
          const cur = accCycleOf(acc, new Date());
          $('#rc-date').value = cur.end;
        }
        refresh();
      });
      $('#rc-date').addEventListener('change', refresh);
      refresh();
      $('#rc-save').addEventListener('click', ()=>{
        const acc = accById($('#rc-acc').value);
        if(!acc) return toast('请选择账户','error');
        const date = $('#rc-date').value || todayStr();
        const stmt = num($('#rc-stmt').value);
        const sys = accountBalance(acc.id, date);
        const diff = round2(stmt - sys);
        const status = diff===0 ? 'balanced' : 'diff';
        DB.reconciliations.push(Object.assign({
          id:uid('r_'), accountId:acc.id, date, statementBalance:stmt, systemBalance:sys, diff, status, note:$('#rc-note').value, createdAt:new Date().toISOString()
        }));
        save(); closeModal(); render();
        toast(diff===0? '对账完成，账面无差异' : `对账完成，差异 ${fmtSigned(diff, acc.currency)}`, diff===0? 'success' : 'warn');
      });
    }
  });
}

function openInstForm(id){
  const inst = id ? DB.installments.find(x=>x.id===id) : null;
  const data = inst ? {...inst} : {
    name:'', partyId:'', accountId:'', totalAmount:0, currency:'CNY',
    periods:12, paidPeriods:0, startDate:todayStr(), interval:'monthly',
    feeRate:0, category:'other', tagIds:[], note:'', status:'active'
  };
  openModal({
    title: inst? '编辑分期' : '新增分期付款',
    large:true,
    body: `
      <div class="grid grid-2">
        <div class="field"><label>计划名称</label><input class="input" id="in-name" value="${escapeHtml(data.name)}" placeholder="如：iPhone 分期"></div>
        <div class="field"><label>交易对象</label><select class="select" id="in-party"><option value="">— 无 —</option>${optParties(data.partyId)}</select></div>
        <div class="field"><label>扣款账户</label><select class="select" id="in-acc">${optAccounts(data.accountId)}</select></div>
        <div class="field"><label>币种</label><select class="select" id="in-cur">${optCurrencies(data.currency)}</select></div>
        <div class="field"><label>总金额</label><input class="input num" type="number" step="0.01" id="in-total" value="${data.totalAmount}"></div>
        <div class="field"><label>手续费率</label><input class="input num" type="number" step="0.0001" id="in-fee" value="${data.feeRate||0}"></div>
        <div class="field"><label>期数</label><input class="input num" type="number" id="in-periods" value="${data.periods}"></div>
        <div class="field"><label>已还期数</label><input class="input num" type="number" id="in-paid" value="${data.paidPeriods}"></div>
        <div class="field"><label>起始日期</label><input class="input" type="date" id="in-start" value="${data.startDate}"></div>
        <div class="field"><label>周期</label><select class="select" id="in-intv">${optIntervals(data.interval)}</select></div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="in-note" value="${escapeHtml(data.note||'')}"></div>
      </div>
    `,
    footer:`<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="in-save">保存</button>`,
    onMount(){
      $('#in-acc').addEventListener('change', ()=>{
        const a = accById($('#in-acc').value); if(a) $('#in-cur').value = a.currency;
      });
      $('#in-save').addEventListener('click', ()=>{
        const v = {
          name: $('#in-name').value.trim(),
          partyId: $('#in-party').value || null,
          accountId: $('#in-acc').value,
          currency: $('#in-cur').value,
          totalAmount: num($('#in-total').value),
          feeRate: num($('#in-fee').value),
          periods: num($('#in-periods').value),
          paidPeriods: num($('#in-paid').value),
          startDate: $('#in-start').value || todayStr(),
          interval: $('#in-intv').value,
          note: $('#in-note').value,
          status: data.status,
          category: 'other',
          tagIds: data.tagIds || [],
        };
        if(!v.name) return toast('请填写计划名称','error');
        if(!v.accountId) return toast('请选择扣款账户','error');
        if(v.totalAmount<=0) return toast('请输入总金额','error');
        if(v.periods<=0) return toast('请输入正确的期数','error');
        if(v.paidPeriods>v.periods) return toast('已还期数不能大于总期数','error');
        if(inst) Object.assign(inst, v); else DB.installments.push(Object.assign({id:uid('inst_')}, v));
        save(); closeModal(); render();
        toast(inst?'已更新':'已新增','success');
      });
    }
  });
}

/* ============================================================
 * Action 派发
 * ============================================================ */
const RENDERERS = {
  dashboard: renderDashboard,
  accounts: renderAccounts,
  tx: renderTx,
  recon: renderRecon,
  installments: renderInstallments,
  stats: renderStats,
  settings: renderSettings,
};

document.addEventListener('click', e=>{
  const nav = e.target.closest('[data-nav]');
  if(nav){ currentView = nav.dataset.nav; render(); return; }
  const act = e.target.closest('[data-act]');
  if(!act) return;
  const a = act.dataset.act, id = act.dataset.id;
  if(a==='new-account') return openAccountForm();
  if(a==='edit-account') return openAccountForm(id);
  if(a==='del-account'){
    if(!confirm('确定删除该账户？关联交易将一并被解除关联。')) return;
    DB.accounts = DB.accounts.filter(x=>x.id!==id);
    DB.transactions.forEach(t=>{ if(t.accountId===id) t.accountId=null; if(t.toAccountId===id) t.toAccountId=null; });
    save(); render(); toast('已删除','success');
    return;
  }
  if(a==='archive-account'){
    const acc = accById(id); if(!acc) return;
    acc.archived = !acc.archived;
    save(); render(); toast(acc.archived?'已归档':'已取消归档','success');
    return;
  }
  if(a==='acc-detail'){ currentView='tx'; TX_FILTER.accountId=id; render(); return; }
  if(a==='quick-tx'){ openTxForm(null,{accountId:id}); return; }
  if(a==='manage-groups'){ currentView='settings'; render(); toast('在「设置」中管理账户分组','info'); return; }
  if(a==='manage-currencies'){ currentView='settings'; render(); setTimeout(()=>$('#cur-table').scrollIntoView({behavior:'smooth', block:'center'}),50); return; }
  if(a==='new-tx') return openTxForm();
  if(a==='edit-tx') return openTxForm(id);
  if(a==='del-tx'){
    if(!confirm('确定删除该交易？')) return;
    DB.transactions = DB.transactions.filter(x=>x.id!==id);
    save(); render(); toast('已删除','success');
    return;
  }
  if(a==='new-recon') return openReconForm();
  if(a==='recon') return openReconForm(id);
  if(a==='recon-adjust'){
    const r = DB.reconciliations.find(x=>x.id===id); if(!r) return;
    const acc = accById(r.accountId);
    if(!acc) return;
    const isLiab = isLiability(acc);
    const amount = Math.abs(r.diff);
    if(amount===0){ toast('无差异，无需调整','info'); return; }
    const type = (r.diff>0) ? (isLiab ? 'expense' : 'income') : (isLiab ? 'income' : 'expense');
    DB.transactions.push({
      id:uid('t_'), type, accountId:acc.id, toAccountId:null,
      amount, currency:acc.currency, date:r.date, category:'other',
      partyId:null, tagIds:DB.tags.find(t=>t.id==='t_adj')?['t_adj']:[],
      note:`对账调整（依据 ${fmtDate(r.date)} 对账，差异 ${fmtSigned(r.diff, acc.currency)}）`
    });
    r.status = 'adjusted';
    save(); render(); toast('已生成对账调整流水','success');
    return;
  }
  if(a==='del-recon'){
    if(!confirm('确定删除该对账记录？')) return;
    DB.reconciliations = DB.reconciliations.filter(x=>x.id!==id);
    save(); render(); toast('已删除','success');
    return;
  }
  if(a==='new-inst') return openInstForm();
  if(a==='edit-inst') return openInstForm(id);
  if(a==='del-inst'){
    if(!confirm('确定删除该分期付款计划？已记的流水不会被自动删除。')) return;
    DB.installments = DB.installments.filter(x=>x.id!==id);
    save(); render(); toast('已删除','success');
    return;
  }
  if(a==='inst-pay'){
    const inst = DB.installments.find(x=>x.id===id);
    if(!inst) return;
    const period = num(act.dataset.period);
    const sched = instSchedule(inst);
    const row = sched.find(r=>r.index===period);
    if(!row) return;
    const acc = accById(inst.accountId);
    if(!acc) return;
    const cat = (CAT_PRESETS.expense.find(c=>c.v===(inst.category||'other')) || {lbl:'分期付款'}).lbl;
    DB.transactions.push({
      id:uid('t_'), type:'expense', accountId:inst.accountId, toAccountId:null,
      amount:row.total, currency:inst.currency, date:todayStr(),
      category: inst.category || 'other',
      partyId:inst.partyId, tagIds:[...(inst.tagIds||[]), ...(DB.tags.find(t=>t.id==='t_inst')?['t_inst']:[])],
      note:`${inst.name} 第 ${row.index}/${inst.periods} 期${row.fee?`（含手续费 ${fmtMoney(row.fee,inst.currency)}）`:''}`,
      installmentId:inst.id, periodIndex:row.index,
    });
    if(inst.paidPeriods < row.index) inst.paidPeriods = row.index;
    if(inst.paidPeriods >= inst.periods) inst.status = 'done';
    save(); render(); toast(`第 ${row.index} 期已记账`,'success');
    return;
  }
  if(a==='inst-settle'){
    const inst = DB.installments.find(x=>x.id===id); if(!inst) return;
    const acc = accById(inst.accountId); if(!acc) return;
    const sched = instSchedule(inst);
    const unpaid = sched.filter(r=>!r.paid);
    if(!unpaid.length){ toast('已全部结清','info'); return; }
    const total = round2(unpaid.reduce((a,r)=>a+r.total,0));
    if(!confirm(`确认提前结清？剩余 ${unpaid.length} 期共 ${fmtMoney(total, inst.currency)}。`)) return;
    DB.transactions.push({
      id:uid('t_'), type:'expense', accountId:inst.accountId, toAccountId:null,
      amount:total, currency:inst.currency, date:todayStr(),
      category: inst.category || 'other',
      partyId:inst.partyId, tagIds: inst.tagIds||[],
      note:`${inst.name} 提前结清（共 ${unpaid.length} 期）`, installmentId:inst.id,
    });
    inst.paidPeriods = inst.periods;
    inst.status = 'done';
    save(); render(); toast('已结清','success');
    return;
  }
  if(a==='inst-toggle'){
    const inst = DB.installments.find(x=>x.id===id); if(!inst) return;
    inst.status = inst.status==='active' ? 'done' : 'active';
    save(); render(); toast('已更新','success');
    return;
  }
  if(a==='add-group') return openGroupForm();
  if(a==='edit-group') return openGroupForm(id);
  if(a==='del-group'){
    if(!confirm('确定删除该分组？组内账户将变为未分组。')) return;
    DB.accounts.forEach(a=>{ if(a.groupId===id) a.groupId=''; });
    DB.groups = DB.groups.filter(g=>g.id!==id);
    save(); render(); toast('已删除','success');
    return;
  }
  if(a==='add-tag') return openTagForm();
  if(a==='edit-tag') return openTagForm(id);
  if(a==='del-tag'){
    if(!confirm('确定删除该标签？')) return;
    DB.tags = DB.tags.filter(t=>t.id!==id);
    DB.transactions.forEach(t=>{ if(t.tagIds) t.tagIds = t.tagIds.filter(x=>x!==id); });
    save(); render(); toast('已删除','success');
    return;
  }
  if(a==='add-party') return openPartyForm();
  if(a==='edit-party') return openPartyForm(id);
  if(a==='del-party'){
    if(!confirm('确定删除该交易对象？')) return;
    DB.parties = DB.parties.filter(p=>p.id!==id);
    DB.transactions.forEach(t=>{ if(t.partyId===id) t.partyId=null; });
    save(); render(); toast('已删除','success');
    return;
  }
  if(a==='add-cur'){
    const code = prompt('币种代码（如 USD）：');
    if(!code) return;
    const cc = code.toUpperCase();
    if(DB.currencies.find(x=>x.code===cc)) return toast('已存在','warn');
    DB.currencies.push({code:cc, name:cc, symbol:cc, rate:1});
    save(); render(); toast('已添加','success');
    return;
  }
  if(a==='del-cur'){
    const code = act.dataset.code;
    if(code===DB.settings.baseCurrency) return toast('不能删除基准币种','warn');
    const used = DB.accounts.some(a=>a.currency===code) || DB.transactions.some(t=>t.currency===code);
    if(used) return toast('仍有账户/流水使用该币种，无法删除','error');
    if(!confirm(`删除币种 ${code}？`)) return;
    DB.currencies = DB.currencies.filter(c=>c.code!==code);
    save(); render(); toast('已删除','success');
    return;
  }
  if(a==='export-json'){
    const blob = new Blob([JSON.stringify(DB, null, 2)], {type:'application/json'});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `ledger-backup-${todayStr()}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
    toast('已导出','success');
    return;
  }
  if(a==='reset-demo'){
    if(!confirm('将清空当前数据并恢复为示例数据，确定？')) return;
    DB = defaultDB();
    DB.transactions = seedTransactions(DB);
    DB.installments = seedInstallments(DB);
    DB.reconciliations = seedReconciliations(DB);
    save(); render(); toast('已恢复示例数据','success');
    return;
  }
  if(a==='clear-all'){
    if(!confirm('将清空所有数据（账户/流水/分期/对账/标签等），仅保留币种表与分组。确定？')) return;
    if(!confirm('再次确认：此操作不可撤销！')) return;
    const cur = DB.currencies.slice();
    const grp = DB.groups.slice();
    DB = defaultDB();
    DB.currencies = cur; DB.groups = grp;
    DB.transactions = []; DB.installments = []; DB.reconciliations = [];
    save(); render(); toast('已清空','success');
    return;
  }
  if(a==='set-theme'){
    DB.settings.theme = act.dataset.v;
    save(); applyTheme(); toast('主题已切换','success');
    return;
  }
  if(a==='set-accent'){
    DB.settings.accent = act.dataset.v;
    save(); applyAccent();
    // 不需要 re-render，但刷新设置视图让 active 状态对
    render();
    toast('主题色已更新','success');
    return;
  }
  if(a==='set-wallpaper'){
    if(act.dataset.v === 'custom') return; // 自定义项固定 active
    DB.settings.wallpaper.id = act.dataset.v;
    DB.settings.wallpaper.custom = null;
    save(); applyWallpaper(); render();
    return;
  }
  if(a==='wp-reset'){
    DB.settings.wallpaper.id = 'none';
    DB.settings.wallpaper.custom = null;
    save(); applyWallpaper(); render();
    toast('已恢复默认背景','success');
    return;
  }
  if(a==='wp-remove-custom'){
    DB.settings.wallpaper.custom = null;
    DB.settings.wallpaper.id = 'none';
    save(); applyWallpaper(); render();
    toast('已删除自定义壁纸','success');
    return;
  }
});

/* ---------- topbar / sidebar events ---------- */
document.addEventListener('DOMContentLoaded', ()=>{
  $('#base-cur').addEventListener('change', e=>{
    DB.settings.baseCurrency = e.target.value;
    // ensure base currency exists
    if(!DB.currencies.find(c=>c.code===DB.settings.baseCurrency)){
      DB.currencies.unshift({code:DB.settings.baseCurrency,name:DB.settings.baseCurrency,symbol:DB.settings.baseCurrency,rate:1});
    }
    save(); render();
  });
  $('#btn-theme').addEventListener('click', ()=>{
    DB.settings.theme = DB.settings.theme==='dark' ? 'light' : 'dark';
    save(); applyTheme();
  });
  $('#btn-quick-add').addEventListener('click', ()=> openTxForm());

  // 全局文件导入（仪表盘 / 设置的 JSON 导入都走这里）
  document.addEventListener('change', e=>{
    const t = e.target;
    if(!(t instanceof HTMLInputElement)) return;
    if(t.type !== 'file') return;
    if(!t.dataset.act) return;
    if(t.dataset.act === 'import-json'){
      const f = t.files[0]; if(!f) return;
      const r = new FileReader();
      r.onload = () => {
        try{
          const obj = JSON.parse(r.result);
          if(!obj || !Array.isArray(obj.accounts)) throw new Error('JSON 缺少 accounts 字段');
          if(!confirm('将覆盖当前所有数据，确定导入？')){ t.value=''; return; }
          DB = obj;
          // 兼容旧备份缺失字段
          if(!DB.settings) DB.settings = {baseCurrency:'CNY', theme:'light', accent:'indigo', wallpaper:{id:'none',custom:null,opacity:0.78,blur:16}};
          if(!DB.settings.accent) DB.settings.accent = 'indigo';
          if(!DB.settings.wallpaper) DB.settings.wallpaper = {id:'none',custom:null,opacity:0.78,blur:16};
          DB.accounts.forEach(a=>{
            if(typeof a.cycleStartDay !== 'number') a.cycleStartDay = 1;
            if(typeof a.cycleEndDay   !== 'number') a.cycleEndDay   = 31;
          });
          save(); applyTheme(); applyAccent(); applyWallpaper(); render();
          toast('导入成功','success');
        }catch(err){
          toast('导入失败：'+err.message,'error');
        }finally{ t.value=''; }
      };
      r.readAsText(f);
      return;
    }
    if(t.dataset.act === 'upload-wallpaper'){
      const f = t.files[0]; if(!f) return;
      if(!f.type.startsWith('image/')){ toast('请选择图片文件','error'); t.value=''; return; }
      compressImage(f, 1600, 0.85).then(dataUrl=>{
        DB.settings.wallpaper.custom = dataUrl;
        DB.settings.wallpaper.id = 'custom';
        save(); applyWallpaper(); render();
        toast('自定义壁纸已设置','success');
      }).catch(err=>{
        toast('图片处理失败：'+err.message,'error');
      }).finally(()=>{ t.value=''; });
      return;
    }
  });
});

function applyTheme(){
  document.documentElement.setAttribute('data-theme', DB.settings.theme||'light');
}
function applyAccent(){
  document.documentElement.setAttribute('data-accent', DB.settings.accent||'indigo');
  // 同步 meta theme-color
  const m = document.querySelector('meta[name="theme-color"]');
  if(m){
    const p = ACCENT_PRESETS.find(x=>x.id===(DB.settings.accent||'indigo')) || ACCENT_PRESETS[0];
    m.setAttribute('content', p.c1);
  }
}
function applyWallpaper(){
  const wp = DB.settings.wallpaper || {id:'none'};
  let css = 'none';
  const preset = WALLPAPER_PRESETS.find(x=>x.id===wp.id);
  // 自定义图片优先
  if(wp.custom){
    css = `url(${wp.custom})`;
    document.body.style.backgroundSize = 'cover';
  } else if(preset && preset.css){
    css = preset.css;
    document.body.style.backgroundSize = preset.size || 'cover';
  } else {
    document.body.style.backgroundSize = '';
  }
  const isNone = !wp.custom && (!wp.id || wp.id === 'none');
  document.body.setAttribute('data-wallpaper', isNone ? 'none' : (wp.id || 'custom'));
  if(isNone){
    document.documentElement.style.setProperty('--bg-image', 'none');
    document.documentElement.style.setProperty('--glass-bg', 'var(--panel)');
    document.documentElement.style.setProperty('--glass-blur', '0px');
    document.body.style.backgroundImage = '';
  } else {
    const opacity = Math.max(0.4, Math.min(0.95, num(wp.opacity)||0.78));
    const blur    = Math.max(0, Math.min(28, num(wp.blur)||16));
    // 把 css 写入 body 自身的 background-image，避免被 :root 的 !important 覆盖（部分浏览器）
    document.body.style.backgroundImage = css;
    document.documentElement.style.setProperty('--bg-image', css);
    document.documentElement.style.setProperty('--glass-bg', `rgba(255,255,255,${opacity})`);
    document.documentElement.style.setProperty('--glass-blur', blur+'px');
  }
}

/* ---------- 初始化 ---------- */
function init(){
  load();
  applyTheme();
  applyAccent();
  applyWallpaper();
  render();
}
init();