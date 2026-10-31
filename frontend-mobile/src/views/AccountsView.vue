<!-- AI生成 — 账户列表：双层顶栏 + 分组折叠 + 编辑模式 + 金额隐藏 + 分组颜色 -->
<script setup>
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { showSuccessToast, showFailToast, showConfirmDialog } from 'vant'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { api } from '@/api'
import { fmtBase, isDisplayableAccount } from '@/utils/format'
import { haptic } from '@/utils/haptic'
import LedgerSwitcher from '@/components/LedgerSwitcher.vue'
import GroupEditDialog from '@/components/GroupEditDialog.vue'
import AccountAddDialog from '@/components/AccountAddDialog.vue'

const router = useRouter()
const app = useAppStore()
const auth = useAuthStore()

const showSwitcher = ref(false)
const hideAmounts = ref(false)
const editMode = ref(false)
const showGroupEdit = ref(false)
const showAccountAdd = ref(false)
const editingGroup = ref(null)
const showMoveSheet = ref(false)
const movingAccountId = ref('')

// 默认全部折叠：只记「已展开」的分组，空集合 = 全部收起（新建的分组也自动收起）
const expandedGroups = ref(new Set())

const ledgerName = computed(() => {
  const l = app.ledgers.find(x => x.id === auth.defaultLedgerId)
  return l?.name || '账本'
})

const displayAccounts = computed(() =>
  (app.db?.accounts || []).filter(isDisplayableAccount)
)

const grouped = computed(() => {
  const map = {}
  const ungrouped = []
  for (const a of displayAccounts.value) {
    if (a.groupId) {
      if (!map[a.groupId]) map[a.groupId] = []
      map[a.groupId].push(a)
    } else {
      ungrouped.push(a)
    }
  }
  return { map, ungrouped }
})

const netWorthText = computed(() =>
  hideAmounts.value ? '****' : fmtBase(app.netWorth, app.baseCurrency, app.currencies)
)
const totalAssetsText = computed(() =>
  hideAmounts.value ? '****' : fmtBase(app.totalAssets, app.baseCurrency, app.currencies)
)
const totalLiabText = computed(() =>
  hideAmounts.value ? '****' : fmtBase(app.totalLiabilities, app.baseCurrency, app.currencies)
)

function amountText(val) {
  return hideAmounts.value ? '****' : fmtBase(val, app.baseCurrency, app.currencies)
}

function groupTotal(accounts) {
  if (!accounts || !accounts.length) return 0
  return accounts.reduce((sum, a) => sum + (Number(a.balance) || 0), 0)
}

/** 所有分组的金额文本，用于计算统一宽度 */
const allGroupAmounts = computed(() => {
  const list = []
  for (const g of app.groups) {
    list.push(amountText(groupTotal(grouped.value.map[g.id])))
  }
  if (grouped.value.ungrouped.length) {
    list.push(amountText(groupTotal(grouped.value.ungrouped)))
  }
  return list
})

/** 最长金额的字符数，用于统一分组金额背景宽度（最少 10 字符）。
 *  用 em 而非 ch：比例字体下 ch 只量 "0" 的宽度，
 *  ¥/逗号/小数点宽度不同，ch 不够准。em × 0.62 近似单字符宽。
 *  额外 +5em 给眼睛图标 + 间距（约 5 个字符距离 + 图标本身）。 */
const maxAmountWidth = computed(() => {
  const maxLen = Math.max(...allGroupAmounts.value.map(s => String(s).length), 10)
  return (maxLen * 0.62 + 5).toFixed(2)
})

function toggleGroup(id) {
  const s = new Set(expandedGroups.value)
  if (s.has(id)) s.delete(id)
  else s.add(id)
  expandedGroups.value = s
  haptic() // 展开 / 收起给一次短触感；iOS 无振动能力时静默降级
}

function goAccount(id) {
  if (editMode.value) return
  router.push({ name: 'accountDetail', params: { id } })
}

function goGroupTransactions(groupId) {
  router.push({ name: 'groupTransactions', params: { id: groupId } })
}

function accIcon(type) {
  return { wallet: '💰', cash: '💵', debit: '💳', credit: '💳', invest: '📈', loan: '📋' }[type] || '📒'
}

// ---- 编辑模式 ----
function enterEdit() { editMode.value = true }
async function exitEdit() {
  editMode.value = false
  await app.loadState()
}

// ---- 分组 CRUD ----
function openGroupEdit(group) {
  editingGroup.value = group || null
  showGroupEdit.value = true
}

async function saveGroup({ id, name, color }) {
  try {
    if (id) {
      await api.updateGroup(id, { name, color })
      showSuccessToast('已保存')
    } else {
      await api.createGroup({ name, color })
      showSuccessToast('已创建分组')
    }
    await app.loadState()
  } catch (err) { showFailToast(err?.message || '操作失败') }
}

async function deleteGroup(id) {
  showConfirmDialog({ title: '删除分组', message: '确认删除此分组？账户将变为未分组。' })
    .then(async () => {
      try {
        await api.deleteGroup(id)
        showSuccessToast('已删除')
        await app.loadState()
      } catch (err) { showFailToast(err?.message || '删除失败') }
    })
    .catch(() => {})
}

// ---- 账户删除 ----
function deleteAccount(id, name) {
  showConfirmDialog({ title: '删除账户', message: `确认删除「${name}」？关联流水将保留但解除关联。` })
    .then(async () => {
      try {
        await api.deleteAccount(id)
        showSuccessToast('已删除')
        await app.loadState()
      } catch (err) { showFailToast(err?.message || '删除失败') }
    })
    .catch(() => {})
}

// ---- 移动账户到分组 ----
function openMoveSheet(accountId) {
  movingAccountId.value = accountId
  showMoveSheet.value = true
}

async function moveAccount(groupId) {
  showMoveSheet.value = false
  const id = movingAccountId.value
  if (!id) return
  try {
    await api.updateAccount(id, { groupId: groupId || null })
    showSuccessToast('已移动')
    await app.loadState()
  } catch (err) { showFailToast(err?.message || '移动失败') }
}

// ---- 添加账户 ----
async function saveAccount(body) {
  try {
    await api.createAccount(body)
    showSuccessToast('已创建账户')
    await app.loadState()
  } catch (err) { showFailToast(err?.message || '创建失败') }
}
</script>

<template>
  <div class="page">
    <!-- 企业账本不支持（通常已被 App.vue 自动切换到个人账本，此处仅兜底） -->
    <template v-if="app.ledgerKind === 'enterprise' || app.ledgerKind === 'team'">
      <header class="topbar"><h1 class="tb-title">账户</h1></header>
      <van-empty description="移动端暂不支持企业账本，请在桌面端使用">
        <van-button round type="primary" size="small" @click="location.href = '/'">
          切换到桌面版
        </van-button>
      </van-empty>
    </template>

    <template v-else>
    <!-- 双层顶栏 -->
    <header class="topbar topbar-double">
      <!-- 第一行：logo + 工具按钮 -->
      <div class="tb-row-1">
        <div class="tb-logo"></div>
        <div class="tb-spacer"></div>
        <template v-if="editMode">
          <van-button type="primary" size="small" @click="exitEdit">完成</van-button>
        </template>
        <template v-else>
          <div class="tb-actions">
            <van-icon :name="hideAmounts ? 'closed-eye' : 'eye-o'" :size="20" @click="hideAmounts = !hideAmounts" />
            <van-icon name="edit" :size="20" @click="enterEdit" />
            <van-icon name="cluster-o" :size="20" @click="openGroupEdit(null)" />
            <van-icon name="add-o" :size="20" @click="showAccountAdd = true" />
          </div>
        </template>
      </div>
      <!-- 第二行：账本切换 + 标题 -->
      <div class="tb-row-2">
        <button class="tb-ledger" @click="showSwitcher = true">
          <van-icon name="bars" :size="16" />
          <span>{{ ledgerName }}</span>
        </button>
        <h1 class="tb-title">账户</h1>
      </div>
    </header>

    <!-- 净资产卡片 -->
    <div class="net-worth-card">
      <span class="nw-label">净资产</span>
      <span class="nw-value">{{ netWorthText }}</span>
      <div class="nw-sub">
        <span class="nw-sub-item">资产 {{ totalAssetsText }}</span>
        <span class="nw-sub-item">负债 {{ totalLiabText }}</span>
      </div>
    </div>

    <!-- 全部交易按钮 -->
    <van-button plain block class="all-tx-btn" @click="router.push({ name: 'allTransactions' })">
      全部交易
    </van-button>

    <!-- 分组列表 -->
    <van-cell-group v-for="g in app.groups" :key="g.id" inset style="margin-bottom: 12px;">
      <!-- 分组头 -->
      <van-cell class="group-head" @click="editMode ? openGroupEdit(g) : toggleGroup(g.id)">
        <template #title>
          <span v-if="editMode" class="del-circle" @click.stop="deleteGroup(g.id)"></span>
          <!-- 折叠/展开图标：两种状态都有（收起→右箭头，展开→下箭头） -->
          <van-icon :name="expandedGroups.has(g.id) ? 'arrow-down' : 'arrow'" />
          <span style="margin-left: 8px; font-weight: 600;">{{ g.name }}</span>
        </template>
        <template #value>
          <!-- 分组颜色作为金额背景 + 眼睛图标（点击进分组流水） -->
          <span class="group-total"
            :style="{
              background: g.color || 'var(--panel-2)',
              color: g.color ? '#fff' : (groupTotal(grouped.map[g.id]) < 0 ? 'var(--exp)' : 'var(--text)'),
              fontWeight: 600,
              minWidth: maxAmountWidth + 'em',
            }">
            <span class="gt-amount">{{ amountText(groupTotal(grouped.map[g.id])) }}</span>
            <van-icon v-if="!editMode" name="eye-o" :size="16" class="gt-eye"
              :color="g.color ? '#fff' : 'var(--muted)'"
              @click.stop="goGroupTransactions(g.id)" />
          </span>
        </template>
      </van-cell>
      <!-- 分组内账户 -->
      <template v-if="expandedGroups.has(g.id)">
        <van-cell v-for="a in (grouped.map[g.id] || [])" :key="a.id"
          @click="goAccount(a.id)" clickable>
          <template #title>
            <span v-if="editMode" class="del-circle" @click.stop="deleteAccount(a.id, a.name)"></span>
            <van-icon v-if="editMode" name="exchange" :size="16"
              style="margin-right: 4px;" @click.stop="openMoveSheet(a.id)" />
            <span style="margin-right: 8px;">{{ accIcon(a.type) }}</span>
            <span>{{ a.code ? a.code + ' ' : '' }}{{ a.name }}</span>
          </template>
          <template #value>
            <span :style="{ color: a.balance < 0 ? 'var(--exp)' : '', fontWeight: 600 }">
              {{ amountText(a.balance) }}
            </span>
          </template>
        </van-cell>
      </template>
    </van-cell-group>

    <!-- 未分组 -->
    <van-cell-group v-if="grouped.ungrouped.length" inset>
      <van-cell class="group-head" @click="toggleGroup('_ungrouped')">
        <template #title>
          <van-icon :name="expandedGroups.has('_ungrouped') ? 'arrow-down' : 'arrow'" />
          <span style="margin-left: 8px; font-weight: 600;">未分组</span>
        </template>
        <template #value>
          <span class="group-total group-total-default"
            :style="{
              color: groupTotal(grouped.ungrouped) < 0 ? 'var(--exp)' : 'var(--text)',
              fontWeight: 600,
              minWidth: maxAmountWidth + 'em',
            }">
            <span class="gt-amount">{{ amountText(groupTotal(grouped.ungrouped)) }}</span>
            <van-icon v-if="!editMode" name="eye-o" :size="16" class="gt-eye"
              color="var(--muted)"
              @click.stop="goGroupTransactions('_ungrouped')" />
          </span>
        </template>
      </van-cell>
      <template v-if="expandedGroups.has('_ungrouped')">
        <van-cell v-for="a in grouped.ungrouped" :key="a.id"
          @click="goAccount(a.id)" clickable>
          <template #title>
            <span v-if="editMode" class="del-circle" @click.stop="deleteAccount(a.id, a.name)"></span>
            <van-icon v-if="editMode" name="exchange" :size="16"
              style="margin-right: 4px;" @click.stop="openMoveSheet(a.id)" />
            <span style="margin-right: 8px;">{{ accIcon(a.type) }}</span>
            <span>{{ a.code ? a.code + ' ' : '' }}{{ a.name }}</span>
          </template>
          <template #value>
            <span :style="{ color: a.balance < 0 ? 'var(--exp)' : '', fontWeight: 600 }">
              {{ amountText(a.balance) }}
            </span>
          </template>
        </van-cell>
      </template>
    </van-cell-group>

    <!-- 弹窗 -->
    <LedgerSwitcher v-model:show="showSwitcher" />
    <GroupEditDialog v-model:show="showGroupEdit" :group="editingGroup"
      @save="saveGroup" @delete="deleteGroup" />
    <AccountAddDialog v-model:show="showAccountAdd" @save="saveAccount" />

    <!-- 移动账户到分组 -->
    <van-action-sheet :show="showMoveSheet" title="移动到分组" @close="showMoveSheet = false">
      <div style="padding: 8px 0 calc(8px + var(--safe-bottom));">
        <van-cell @click="moveAccount('')" clickable><template #title>未分组</template></van-cell>
        <van-cell v-for="g in app.groups" :key="g.id" @click="moveAccount(g.id)" clickable>
          <template #title>{{ g.name }}</template>
        </van-cell>
      </div>
    </van-action-sheet>
    </template>
  </div>
</template>

<style scoped>
.page { background: var(--bg); }

/* 双层顶栏 */
.topbar-double {
  flex-direction: column;
  padding: calc(10px + var(--safe-top)) 16px 10px;
  gap: 8px;
}
.tb-row-1 {
  display: flex;
  align-items: center;
  width: 100%;
}
.tb-row-2 {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
}
.tb-spacer { flex: 1; }

.tb-logo {
  width: 32px; height: 32px;
  border-radius: 10px;
  background: linear-gradient(135deg, var(--accent), #7c3aed);
  box-shadow: 0 6px 16px -8px var(--accent), inset 0 1px 0 rgba(255, 255, 255, .3);
  position: relative;
  flex-shrink: 0;
}
.tb-logo::before {
  content: "";
  position: absolute;
  inset: 4px;
  background: url("data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Cpath d='M20 68 L50 56 L80 68 L80 74 L20 74 Z' fill='%23fff' fill-opacity='.92'/%3E%3Cpath d='M50 56 L50 74' stroke='%23fff' stroke-opacity='.3' stroke-width='1.2'/%3E%3Cpath d='M20 68 L50 60 L50 74 L20 74 Z' fill='%23000' fill-opacity='.06'/%3E%3Cpath d='M80 68 L50 60 L50 74 L80 74 Z' fill='%23000' fill-opacity='.06'/%3E%3Cg stroke='%23fff' stroke-opacity='.35' stroke-width='1' stroke-linecap='round'%3E%3Cline x1='27' y1='66' x2='45' y2='63'/%3E%3Cline x1='27' y1='69' x2='45' y2='66'/%3E%3Cline x1='55' y1='63' x2='73' y2='66'/%3E%3Cline x1='55' y1='66' x2='73' y2='69'/%3E%3C/g%3E%3Ccircle cx='50' cy='36' r='13' fill='%23ffd97e'/%3E%3Ccircle cx='50' cy='36' r='13' fill='none' stroke='%23fff' stroke-opacity='.5' stroke-width='.6'/%3E%3Ctext x='50' y='36' text-anchor='middle' dominant-baseline='central' font-family='sans-serif' font-size='13' font-weight='700' fill='%237e51e8'%3E%C2%A5%3C/text%3E%3Cellipse cx='46' cy='32' rx='4' ry='2.5' fill='%23fff' fill-opacity='.35'/%3E%3C/svg%3E") center/contain no-repeat;
}
.tb-logo::after {
  content: "";
  position: absolute;
  inset: 1px;
  border-radius: 9px;
  background: radial-gradient(circle at 30% 20%, rgba(255, 255, 255, .4), transparent 60%);
  pointer-events: none;
}
.tb-ledger {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--text);
  flex-shrink: 0;
  background: none;
  border: none;
  cursor: pointer;
}
.tb-ledger span {
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 14px;
  color: var(--muted);
}
.tb-title {
  font-size: 17px;
  font-weight: 600;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tb-actions {
  display: flex;
  gap: 14px;
  align-items: center;
  flex-shrink: 0;
}

/* 净资产卡片 · 资产/负债行：间距跟随 --nw-scale，字号跟随 --nw-font-scale */
.nw-sub {
  display: flex;
  gap: calc(16px * var(--nw-scale, .7));
  margin-top: calc(6px * var(--nw-scale, .7));
  font-size: calc(12px * var(--nw-font-scale, .8));
  opacity: .8;
}
.nw-sub-item { white-space: nowrap; }
.all-tx-btn {
  margin: 0 16px 16px;
  width: calc(100% - 32px);
  border-radius: var(--radius);
}

/* 分组总金额：背景色 = 分组颜色，统一宽度，金额居中，眼睛图标靠右 */
.group-total {
  padding: 1px 14px;
  border-radius: 8px;
  font-size: calc(14px * .8); /* 分组金额汇总字体较原 14px 缩小 20% */
  display: inline-flex;
  align-items: center;
  justify-content: center;
  text-align: center;
  box-sizing: border-box;
  position: relative;
}
.gt-amount {
  flex: 1;
  text-align: center;
}
.gt-eye {
  flex-shrink: 0;
  margin-left: 8px;
  cursor: pointer;
}
.group-total-default {
  background: var(--panel-2);
}

/* 分组头按压反馈：没有振动能力（如 iOS Safari）时也留一点「触感」 */
.group-head { transition: background-color .12s ease; }
.group-head:active { background: var(--accent-soft); }

/* 删除图标：红色小圆圈 + 白色横线 */
.del-circle {
  display: inline-block;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: var(--exp);
  position: relative;
  cursor: pointer;
  flex-shrink: 0;
  margin-right: 6px;
  vertical-align: middle;
}
.del-circle::after {
  content: '';
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  width: 8px;
  height: 2px;
  background: #fff;
  border-radius: 1px;
}
</style>