<script setup>
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'
import * as echarts from 'echarts'
import http from '../api/index'

const props = defineProps({
  period: { type: String, default: 'daily' },
  kind: { type: String, default: 'elec' },        // elec | water
  meter: { type: Object, default: () => ({}) },   // { quantity, unit, title }
  refreshTick: { type: Number, default: 0 },
  day: { type: String, default: '' }, // 每小时视图查看的历史日期(YYYY-MM-DD), 空则取今天
  month: { type: String, default: '' }
})

const chartEl = ref(null)
let chart = null

function nowParam() {
  const d = new Date()
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return { day: `${y}-${m}-${day}`, month: `${y}-${m}` }
}

function buildSeries(data) {
  const labels = data.map((it) => it.hour ?? it.day ?? it.month)
  const usage = data.map((it) => Number(it.usage) || 0)
  const cost = data.map((it) => Number(it.cost) || 0)
  return { labels, usage, cost }
}

async function load() {
  let url = ''
  const day = props.day || nowParam().day
  if (props.period === 'hourly') url = `/usage/hourly?day=${day}&kind=${props.kind}`
  else if (props.period === 'daily') url = `/usage/daily?month=${props.month || nowParam().month}&kind=${props.kind}`
  else url = `/usage/monthly?kind=${props.kind}`

  try {
    const res = await http.get(url)
    const { labels, usage, cost } = buildSeries(res.data || [])
    render(labels, usage, cost)
  } catch (e) {
    console.error(e)
    render([], [], [])
  }
}

function render(labels, usage, cost) {
  if (!chart) return
  const quantity = props.meter?.quantity || '用量'
  const unit = props.meter?.unit || ''
  const title = props.meter?.title || '费用'
  chart.setOption({
    tooltip: { trigger: 'axis' },
    legend: { data: [`${quantity}(${unit})`, `${title}(元)`] },
    grid: { left: 50, right: 60, top: 40, bottom: 30 },
    xAxis: { type: 'category', data: labels, axisLabel: { rotate: labels.length > 20 ? 45 : 0 } },
    yAxis: [
      { type: 'value', name: unit },
      { type: 'value', name: '元' }
    ],
    series: [
      { name: `${quantity}(${unit})`, type: 'bar', data: usage, itemStyle: { color: '#409eff' } },
      { name: `${title}(元)`, type: 'line', yAxisIndex: 1, data: cost, itemStyle: { color: '#f56c6c' } }
    ]
  }, true)
}

onMounted(() => {
  chart = echarts.init(chartEl.value)
  load()
  window.addEventListener('resize', resize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', resize)
  chart?.dispose()
})

function resize() { chart?.resize() }

watch(() => props.period, load)
watch(() => props.day, load)
watch(() => props.month, load)
watch(() => props.kind, load)
watch(() => props.refreshTick, load)

</script>

<template>
  <div ref="chartEl" style="width: 100%; height: 360px;"></div>
</template>
