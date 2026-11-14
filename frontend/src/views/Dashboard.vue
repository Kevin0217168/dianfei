<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import http from '../api/index'
import SummaryCards from '../components/SummaryCards.vue'
import UsageChart from '../components/UsageChart.vue'
import UsageTable from '../components/UsageTable.vue'

const meters = ref([])          // 后端 /meters 返回的计量表(电/水)
const kind = ref('elec')        // 当前查看:elec | water
const summary = ref(null)
const period = ref('daily') // hourly | daily | monthly
const collecting = ref(false)
const refreshTick = ref(0)
const noticeText = ref('')
const noticeOk = ref(true)

const currentMeter = computed(
  () => meters.value.find((m) => m.kind === kind.value) || {}
)
const periodTitle = computed(() => `${currentMeter.value.quantity || '用量'}趋势`)

const PERIOD_LABELS = { hourly: '每小时', daily: '每日', monthly: '每月' }
// 水表一天只采一次,后端不会返回 hourly
const periodOptions = computed(() =>
  (currentMeter.value.periods || ['hourly', 'daily', 'monthly']).map((p) => ({
    key: p,
    label: PERIOD_LABELS[p] || p
  }))
)

function todayStr() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
function currentMonthStr() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}
const day = ref(todayStr()) // 每小时视图查看的历史日期

function onDayChange(e) {
  day.value = e.target.value || todayStr()
}
const month = ref(currentMonthStr())

function onMonthChange(e) {
  month.value = e.target.value || currentMonthStr()
}

async function loadMeters() {
  const res = await http.get('/meters')
  const list = (res.data || []).filter((m) => m.enabled)
  meters.value = list
  if (list.length && !list.some((m) => m.kind === kind.value)) {
    kind.value = list[0].kind
  }
}

async function loadSummary() {
  if (!kind.value) return
  const res = await http.get(`/summary?kind=${kind.value}`)
  summary.value = res.data
}

async function refreshNow() {
  if (collecting.value) return
  collecting.value = true
  noticeText.value = ''
  try {
    await http.post(`/collect?kind=${kind.value}`)
    await loadSummary()
    refreshTick.value++ // 通知图表/表格重新拉取
    noticeText.value = '✅ 采集成功, 数据已更新'
    noticeOk.value = true
  } catch (e) {
    noticeText.value = '❌ 采集失败: ' + e.message
    noticeOk.value = false
  } finally {
    collecting.value = false
    window.setTimeout(() => { noticeText.value = '' }, noticeOk.value ? 5000 : 8000)
  }
}

onMounted(async () => {
  try {
    await loadMeters()
    await loadSummary()
  } catch (e) {
    console.error(e)
  }
})

// 切换电/水:清空旧数据并重新拉取
watch(kind, () => {
  // 新计量表不支持当前粒度时回退到它的首个选项(如水表没有"每小时")
  if (!periodOptions.value.some((p) => p.key === period.value)) {
    period.value = periodOptions.value[0]?.key || 'daily'
  }
  summary.value = null
  loadSummary().catch((e) => console.error(e))
})
</script>

<template>
  <div>
    <div class="toolbar">
      <div class="seg meter-seg">
        <button
          v-for="m in meters"
          :key="m.kind"
          :class="{ active: kind === m.kind }"
          @click="kind = m.kind"
        >{{ m.title }}</button>
      </div>
      <button class="refresh-btn" :disabled="collecting" @click="refreshNow">
        <span v-if="collecting">⏳ 采集中…</span>
        <span v-else>⚡ 立即刷新</span>
      </button>
      <span v-if="noticeText" class="notice" :class="{ err: !noticeOk }">{{ noticeText }}</span>
    </div>

    <SummaryCards :summary="summary" />

    <div class="panel">
      <div class="panel-head">
        <h3>{{ periodTitle }}</h3>
        <div class="seg">
          <button
            v-for="opt in periodOptions"
            :key="opt.key"
            :class="{ active: period === opt.key }"
            @click="period = opt.key"
          >{{ opt.label }}</button>
        </div>
      </div>
      <div v-if="period === 'hourly'" class="day-picker">
        <label for="history-day">查看日期</label>
        <input id="history-day" type="date" :value="day" :max="todayStr()" @change="onDayChange" />
        <button class="today-btn" @click="day = todayStr()">今天</button>
      </div>
      <div v-if="period === 'daily'" class="day-picker">
        <label for="history-month">查看月份</label>
        <input id="history-month" type="month" :value="month" :max="currentMonthStr()" @change="onMonthChange" />
        <button class="today-btn" @click="month = currentMonthStr()">本月</button>
      </div>
      <UsageChart
        :period="period"
        :kind="kind"
        :meter="currentMeter"
        :refresh-tick="refreshTick"
        :day="day"
        :month="month"
      />
      <UsageTable
        :period="period"
        :kind="kind"
        :meter="currentMeter"
        :refresh-tick="refreshTick"
        :day="day"
        :month="month"
      />
    </div>
  </div>
</template>

<style scoped>
.panel { background: #fff; border-radius: 10px; padding: 20px; box-shadow: 0 1px 4px rgba(0,0,0,.06); }
.panel-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.panel-head h3 { font-size: 16px; }
.seg { display: inline-flex; background: #f0f2f5; border-radius: 8px; padding: 3px; }
.seg button { border: none; background: transparent; padding: 6px 14px; cursor: pointer; font-size: 13px; color: #606266; border-radius: 6px; }
.seg button.active { background: #fff; color: #409eff; box-shadow: 0 1px 3px rgba(0,0,0,.1); }
.meter-seg button.active { color: #409eff; font-weight: 600; }
.day-picker { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; font-size: 13px; color: #606266; }
.day-picker input[type="date"], .day-picker input[type="month"] { padding: 5px 8px; border: 1px solid #dcdfe6; border-radius: 6px; font-size: 13px; color: #303133; background: #fff; }
.today-btn { border: none; background: #f0f2f5; color: #606266; padding: 6px 14px; border-radius: 6px; cursor: pointer; font-size: 13px; }
.today-btn:hover { background: #e4e7ed; }
.toolbar { display: flex; align-items: center; gap: 14px; margin-bottom: 16px; }
.refresh-btn { background: linear-gradient(135deg, #67c23a, #529b2e); color: #fff; border: none; padding: 9px 22px; border-radius: 8px; font-size: 14px; cursor: pointer; box-shadow: 0 2px 6px rgba(103,194,58,.3); }
.refresh-btn:disabled { opacity: .6; cursor: not-allowed; }
.notice { font-size: 13px; color: #67c23a; }
.notice.err { color: #f56c6c; }
</style>

