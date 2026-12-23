<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import http from '../api/index'
import { calculateSplit, getPeriodDays } from '../utils/electricitySplit'

function toDateInput(date) {
  return [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, '0'),
    String(date.getDate()).padStart(2, '0')
  ].join('-')
}

function previousMonthRange() {
  const now = new Date()
  return {
    start: toDateInput(new Date(now.getFullYear(), now.getMonth() - 1, 1)),
    end: toDateInput(new Date(now.getFullYear(), now.getMonth(), 0))
  }
}

function isBlank(value) {
  return value === '' || value === null || value === undefined
}

function fmt(value) {
  const text = Number(value).toFixed(2)
  return text === '-0.00' ? '0.00' : text
}

function fmtSigned(value) {
  const number = Number(value)
  return `${number > 0 ? '+' : ''}${fmt(number)}`
}

const initialRange = previousMonthRange()
const startDate = ref(initialRange.start)
const endDate = ref(initialRange.end)
const price = ref(null)
const priceLoading = ref(true)
const priceError = ref('')

const monitorTotal = reactive({
  loading: false,
  loaded: false,
  error: '',
  records: 0,
  usage: null
})
const totalFromMonitor = ref(false)
let totalRequestId = 0
let totalEditVersion = 0

const form = reactive({
  total: '',
  aBedroom: '',
  aAircon: '0',
  bServer: '',
  bPdu: '',
  bAircon: '0',
  ups: ''
})

const periodDays = computed(() => {
  if (!startDate.value || !endDate.value) return null
  try {
    return getPeriodDays(startDate.value, endDate.value)
  } catch {
    return null
  }
})

const missingReadings = computed(() => {
  const missing = []
  if (isBlank(form.total)) missing.push('全屋总表')
  if (isBlank(form.aBedroom)) missing.push('A 卧室')
  if (isBlank(form.aAircon)) missing.push('A 空调')
  if (isBlank(form.bServer)) missing.push('B 服务器')
  if (isBlank(form.bPdu)) missing.push('B 前PDU电表')
  if (isBlank(form.bAircon)) missing.push('B 卧室空调')
  return missing
})

const calculation = computed(() => {
  if (!startDate.value || !endDate.value) {
    return { status: 'waiting', message: '请选择完整的结算期间' }
  }
  try {
    getPeriodDays(startDate.value, endDate.value)
  } catch (error) {
    return { status: 'error', message: error.message }
  }
  if (price.value === null) {
    if (priceLoading.value) {
      return { status: 'waiting', message: '正在读取当前电价…' }
    }
    return {
      status: 'error',
      message: '无法读取当前电价，金额无法计算。请检查后端连接后重试。'
    }
  }
  if (missingReadings.value.length) {
    return {
      status: 'waiting',
      message: `还需填写：${missingReadings.value.join('、')}`
    }
  }

  try {
    return {
      status: 'ok',
      data: calculateSplit({
        startDate: startDate.value,
        endDate: endDate.value,
        total: form.total,
        aBedroom: form.aBedroom,
        aAircon: form.aAircon,
        bServer: form.bServer,
        bPdu: form.bPdu,
        bAircon: form.bAircon,
        ups: form.ups,
        price: price.value
      })
    }
  } catch (error) {
    return { status: 'error', message: error.message }
  }
})

function onTotalInput() {
  totalFromMonitor.value = false
  totalEditVersion += 1
}

async function loadPrice() {
  priceLoading.value = true
  priceError.value = ''
  try {
    const res = await http.get('/meters')
    const meter = (res.data || []).find((item) => item.kind === 'elec')
    const value = Number(meter?.price)
    if (!meter || !Number.isFinite(value) || value <= 0) {
      throw new Error('未找到有效的电费单价')
    }
    price.value = value
  } catch (error) {
    price.value = null
    priceError.value = error?.message || '未找到有效的电费单价'
  } finally {
    priceLoading.value = false
  }
}

async function loadMonitorTotal() {
  const requestId = ++totalRequestId
  const start = startDate.value
  const end = endDate.value
  monitorTotal.error = ''

  if (!start || !end) {
    monitorTotal.loading = false
    monitorTotal.loaded = false
    monitorTotal.records = 0
    monitorTotal.usage = null
    return
  }
  try {
    getPeriodDays(start, end)
  } catch {
    monitorTotal.loading = false
    monitorTotal.loaded = false
    monitorTotal.records = 0
    monitorTotal.usage = null
    return
  }

  const editVersion = totalEditVersion
  monitorTotal.loading = true
  try {
    const res = await http.get('/usage/range', {
      params: { start, end, kind: 'elec' }
    })
    if (requestId !== totalRequestId) return

    const data = res.data || {}
    const records = Number(data.records) || 0
    const usage = records > 0 ? Number(data.usage) : null
    monitorTotal.records = records
    monitorTotal.usage = Number.isFinite(usage) ? usage : null
    monitorTotal.loaded = true

    if (Number.isFinite(usage) && editVersion === totalEditVersion) {
      form.total = usage.toFixed(2)
      totalFromMonitor.value = true
    }
  } catch (error) {
    if (requestId !== totalRequestId) return
    monitorTotal.records = 0
    monitorTotal.usage = null
    monitorTotal.loaded = true
    monitorTotal.error = error?.message || '读取监控数据失败'
  } finally {
    if (requestId === totalRequestId) {
      monitorTotal.loading = false
    }
  }
}

watch([startDate, endDate], () => {
  totalEditVersion += 1
  form.total = ''
  totalFromMonitor.value = false
  monitorTotal.loaded = false
  monitorTotal.records = 0
  monitorTotal.usage = null
  loadMonitorTotal()
})

onMounted(() => {
  loadPrice()
  loadMonitorTotal()
})
</script>

<template>
  <div class="split-page">
    <section class="panel overview">
      <div class="overview-head">
        <div>
          <h2>合租电费分摊</h2>
          <p>按总表和个人读数自动分摊，结果随填写内容实时更新。</p>
        </div>
        <div class="price-badge" :class="{ bad: price === null && !priceLoading }">
          <span v-if="priceLoading">读取电价中…</span>
          <span v-else-if="price !== null">
            当前电价 <strong>{{ fmt(price) }}</strong> 元/度
          </span>
          <template v-else>
            <span :title="priceError">电价读取失败</span>
            <button type="button" class="link-btn" @click="loadPrice">重试</button>
          </template>
        </div>
      </div>

      <div class="period-row">
        <span class="period-label">结算期间</span>
        <div class="date-range">
          <input v-model="startDate" type="date" aria-label="结算开始日期" />
          <span class="range-sep">至</span>
          <input v-model="endDate" type="date" aria-label="结算结束日期" />
        </div>
        <span v-if="periodDays" class="days-badge">共 <strong>{{ periodDays }}</strong> 天</span>
        <span v-else class="days-badge bad">日期范围无效</span>
      </div>

      <p class="hint">
        所有读数都填所选结算期间内的用电量（度），不是电表上的累计读数。
        默认是上一个完整自然月，也可以改成过渡期或其他起止日期。
      </p>
      <p v-if="priceError" class="price-error">
        {{ priceError }}。请确认后端已启动，然后点击“重试”。
      </p>
    </section>

    <div class="split-grid">
      <section class="panel input-panel">
        <div class="panel-title">
          <h3>抄表数据</h3>
          <span class="panel-note">只填必要读数</span>
        </div>

        <label class="field field-full" for="split-total">
          <span class="field-label">全屋总表 <em>必填</em></span>
          <span class="input-with-unit">
            <input
              id="split-total"
              v-model="form.total"
              type="number"
              min="0"
              step="0.01"
              inputmode="decimal"
              placeholder="0.00"
              @input="onTotalInput"
            />
            <span>度</span>
          </span>
          <small>所选期间内的全屋总用电量，自动读取监控记录，可手动修改</small>
        </label>
        <div class="monitor-row">
          <span v-if="monitorTotal.loading" class="monitor-status">正在读取监控数据…</span>
          <span v-else-if="monitorTotal.error" class="monitor-status error-text">
            监控读取失败：{{ monitorTotal.error }}，可手动填写
          </span>
          <span v-else-if="monitorTotal.loaded && monitorTotal.records > 0" class="monitor-status">
            监控已记录 {{ fmt(monitorTotal.usage) }} 度
            <template v-if="totalFromMonitor">（已自动填入）</template>
            <template v-else>（当前为手动填写）</template>
          </span>
          <span v-else-if="monitorTotal.loaded" class="monitor-status">
            该期间监控暂无记录，可手动填写
          </span>
          <span v-else class="monitor-status">选择日期后读取监控</span>
          <button
            v-if="startDate && endDate"
            type="button"
            class="link-btn"
            @click="loadMonitorTotal"
          >重新读取</button>
        </div>

        <div class="group-title">A（你）的用电</div>
        <div class="field-grid">
          <label class="field" for="split-a-bedroom">
            <span class="field-label">A 卧室 <em>必填</em></span>
            <span class="input-with-unit">
              <input
                id="split-a-bedroom"
                v-model="form.aBedroom"
                type="number"
                min="0"
                step="0.01"
                inputmode="decimal"
                placeholder="0.00"
              />
              <span>度</span>
            </span>
            <small>卧室电表读数</small>
          </label>
          <label class="field" for="split-a-aircon">
            <span class="field-label">A 空调</span>
            <span class="input-with-unit">
              <input
                id="split-a-aircon"
                v-model="form.aAircon"
                type="number"
                min="0"
                step="0.01"
                inputmode="decimal"
                placeholder="0.00"
              />
              <span>度</span>
            </span>
            <small>未使用保持 0</small>
          </label>
        </div>

        <div class="group-title">B（室友）的用电</div>
        <div class="field-grid">
          <label class="field" for="split-b-server">
            <span class="field-label">B 服务器 <em>必填</em></span>
            <span class="input-with-unit">
              <input
                id="split-b-server"
                v-model="form.bServer"
                type="number"
                min="0"
                step="0.01"
                inputmode="decimal"
                placeholder="0.00"
              />
              <span>度</span>
            </span>
            <small>服务器独立电表读数</small>
          </label>
          <label class="field" for="split-b-pdu">
            <span class="field-label">B 前PDU电表 <em>必填</em></span>
            <span class="input-with-unit">
              <input
                id="split-b-pdu"
                v-model="form.bPdu"
                type="number"
                min="0"
                step="0.01"
                inputmode="decimal"
                placeholder="0.00"
              />
              <span>度</span>
            </span>
            <small>含打印机、B 的笔记本电脑和屏幕，计入 B 个人</small>
          </label>
          <label class="field" for="split-b-aircon">
            <span class="field-label">B 卧室空调</span>
            <span class="input-with-unit">
              <input
                id="split-b-aircon"
                v-model="form.bAircon"
                type="number"
                min="0"
                step="0.01"
                inputmode="decimal"
                placeholder="0.00"
              />
              <span>度</span>
            </span>
            <small>非夏季未使用保持 0</small>
          </label>
        </div>

        <div class="ups-field">
          <label for="split-ups">
            <span class="field-label">UPS 总表 <em class="optional">选填</em></span>
            <span class="input-with-unit">
              <input
                id="split-ups"
                v-model="form.ups"
                type="number"
                min="0"
                step="0.01"
                inputmode="decimal"
                placeholder="选填，仅作校验"
              />
              <span>度</span>
            </span>
          </label>
          <small>
            只做校验，不参与分摊；也不要把它加到 B 的个人用电里。
          </small>
        </div>

        <div class="auto-note">
          <span class="auto-icon">＋</span>
          <div>
            <strong>自动计入，无需填写</strong>
            <p>A NAS 和 B 磁带库各按 30W × 24h × 结算天数 ÷ 1000 折算。</p>
          </div>
        </div>
      </section>

      <section class="panel result-panel">
        <div class="panel-title">
          <h3>自动结算</h3>
          <span v-if="calculation.status === 'ok'" class="panel-note">已按前PDU口径计算</span>
        </div>

        <div v-if="calculation.status === 'waiting'" class="state-box waiting-box">
          <div class="state-icon">🧮</div>
          <p>{{ calculation.message }}</p>
          <small>填完必要读数后会自动更新，不需要点击计算按钮。</small>
        </div>

        <div v-else-if="calculation.status === 'error'" class="state-box error-box">
          <div class="state-icon">!</div>
          <p>{{ calculation.message }}</p>
          <small>请修正读数或日期后再查看结果。</small>
        </div>

        <template v-else>
          <div class="result-cards">
            <div class="result-card">
              <span>本期总电费</span>
              <strong>¥{{ fmt(calculation.data.totalCost) }}</strong>
            </div>
            <div class="result-card">
              <span>公摊电量</span>
              <strong>{{ fmt(calculation.data.commonKwh) }} 度</strong>
            </div>
            <div class="result-card highlight">
              <span>A 转给 B</span>
              <strong>¥{{ fmt(calculation.data.aTransferToB) }}</strong>
            </div>
          </div>

          <div class="result-table-wrap">
            <table class="result-table">
              <thead>
                <tr>
                  <th>项目</th>
                  <th>A（你）</th>
                  <th>B（室友）</th>
                  <th>合计</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <th scope="row">个人用电</th>
                  <td>{{ fmt(calculation.data.aPersonalKwh) }} 度</td>
                  <td>{{ fmt(calculation.data.bPersonalKwh) }} 度</td>
                  <td>{{ fmt(calculation.data.aPersonalKwh + calculation.data.bPersonalKwh) }} 度</td>
                </tr>
                <tr>
                  <th scope="row">公摊分摊（各 50%）</th>
                  <td>{{ fmt(calculation.data.commonKwh / 2) }} 度</td>
                  <td>{{ fmt(calculation.data.commonKwh / 2) }} 度</td>
                  <td>{{ fmt(calculation.data.commonKwh) }} 度</td>
                </tr>
                <tr class="total-row">
                  <th scope="row">应承担电量</th>
                  <td>{{ fmt(calculation.data.aShareKwh) }} 度</td>
                  <td>{{ fmt(calculation.data.bShareKwh) }} 度</td>
                  <td>{{ fmt(calculation.data.totalKwh) }} 度</td>
                </tr>
                <tr>
                  <th scope="row">应承担电费</th>
                  <td>{{ fmt(calculation.data.aCost) }} 元</td>
                  <td>{{ fmt(calculation.data.bCost) }} 元</td>
                  <td>{{ fmt(calculation.data.totalCost) }} 元</td>
                </tr>
              </tbody>
            </table>
          </div>

          <div class="payment-box">
            <div class="payment-title">付款怎么算</div>
            <p>
              B 是付款人，向电费账户承担整笔账单 <strong>¥{{ fmt(calculation.data.totalCost) }}</strong>；
              A 在账单确认后把自己的应承担部分转给 B：
              <strong class="transfer-amount">¥{{ fmt(calculation.data.aTransferToB) }}</strong>。
            </p>
          </div>

          <details class="steps">
            <summary>查看计算过程</summary>
            <ul>
              <li>
                每项 30W 固定负荷 = 30 × 24 × {{ calculation.data.days }} ÷ 1000
                = {{ fmt(calculation.data.fixedLoadKwh) }} 度
              </li>
              <li>
                A 个人 = A 卧室 {{ fmt(calculation.data.aBedroomKwh) }}
                + A 空调 {{ fmt(calculation.data.aAirconKwh) }}
                + A NAS {{ fmt(calculation.data.aNasKwh) }}
                = {{ fmt(calculation.data.aPersonalKwh) }} 度
              </li>
              <li>
                B 个人 = B 服务器 {{ fmt(calculation.data.bServerKwh) }}
                + B 前PDU {{ fmt(calculation.data.bPduKwh) }}
                + B 卧室空调 {{ fmt(calculation.data.bAirconKwh) }}
                + B 磁带库 {{ fmt(calculation.data.bTapeKwh) }}
                = {{ fmt(calculation.data.bPersonalKwh) }} 度
              </li>
              <li>
                公摊 = 全屋总表 {{ fmt(calculation.data.totalKwh) }}
                − A 个人 − B 个人
                = {{ fmt(calculation.data.commonKwh) }} 度
              </li>
              <li>
                A 应承担 = {{ fmt(calculation.data.aPersonalKwh) }}
                + {{ fmt(calculation.data.commonKwh) }} ÷ 2
                = {{ fmt(calculation.data.aShareKwh) }} 度
              </li>
              <li>
                B 应承担 = {{ fmt(calculation.data.bPersonalKwh) }}
                + {{ fmt(calculation.data.commonKwh) }} ÷ 2
                = {{ fmt(calculation.data.bShareKwh) }} 度
              </li>
              <li>
                总电费 = {{ fmt(calculation.data.totalKwh) }}
                × {{ fmt(calculation.data.price) }}
                = ¥{{ fmt(calculation.data.totalCost) }}
              </li>
              <li>
                A 转给 B = {{ fmt(calculation.data.aShareKwh) }}
                × {{ fmt(calculation.data.price) }}
                = ¥{{ fmt(calculation.data.aTransferToB) }}
              </li>
            </ul>
          </details>

          <div v-if="calculation.data.ups.provided" class="ups-check">
            <div class="ups-check-head">
              <strong>UPS 总表校验</strong>
              <span>仅校验，不参与分摊</span>
            </div>
            <p>
              填写值 {{ fmt(calculation.data.ups.enteredKwh) }} 度，
              估算值 {{ fmt(calculation.data.ups.expectedKwh) }} 度，
              差值 {{ fmtSigned(calculation.data.ups.differenceKwh) }} 度。
            </p>
            <small>
              估算包含 A NAS、B 服务器、B 前PDU、B 磁带库、
              网络设备 15W 和 UPS 自身 90W。
            </small>
          </div>

          <p class="rounding-note">
            金额按分四舍五入，电量和电费的加总可能出现 0.01 元尾差。
            页面不处理电费账户余额、预存和历史结清。
          </p>
        </template>
      </section>
    </div>
  </div>
</template>

<style scoped>
.split-page { display: flex; flex-direction: column; gap: 16px; }
.panel { background: #fff; border-radius: 10px; padding: 20px; box-shadow: 0 1px 4px rgba(0,0,0,.06); }
.overview { padding-bottom: 18px; }
.overview-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; }
.overview-head h2 { font-size: 20px; margin-bottom: 6px; }
.overview-head p { font-size: 13px; color: #909399; }
.price-badge { flex-shrink: 0; display: inline-flex; align-items: center; gap: 8px; min-height: 34px; padding: 7px 12px; border-radius: 8px; color: #409eff; background: #ecf5ff; font-size: 13px; }
.price-badge strong { font-size: 15px; }
.price-badge.bad { color: #f56c6c; background: #fef0f0; }
.link-btn { border: none; background: transparent; color: #409eff; cursor: pointer; font-size: 13px; padding: 0; text-decoration: underline; }
.period-row { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 18px; }
.period-label { font-size: 13px; color: #606266; }
.date-range { display: inline-flex; align-items: center; gap: 8px; }
.date-range input { border: 1px solid #dcdfe6; border-radius: 6px; padding: 6px 8px; font-size: 13px; color: #303133; background: #fff; font-family: inherit; }
.range-sep { color: #909399; font-size: 13px; }
.days-badge { font-size: 13px; color: #606266; padding: 6px 10px; border-radius: 6px; background: #f4f4f5; }
.days-badge strong { color: #303133; }
.days-badge.bad { color: #f56c6c; background: #fef0f0; }
.hint { margin-top: 12px; font-size: 12px; color: #909399; line-height: 1.7; }
.price-error { margin-top: 8px; font-size: 12px; color: #f56c6c; }
.split-grid { display: grid; grid-template-columns: minmax(0, .95fr) minmax(0, 1.05fr); gap: 16px; align-items: start; }
.panel-title { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.panel-title h3 { font-size: 16px; }
.panel-note { font-size: 12px; color: #909399; }
.field { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.field-full { margin-bottom: 4px; }
.field-label { display: flex; align-items: center; gap: 6px; font-size: 13px; color: #303133; font-weight: 500; }
.field-label em { font-style: normal; font-size: 11px; font-weight: 400; color: #e6a23c; }
.field-label em.optional { color: #909399; }
.input-with-unit { display: flex; align-items: center; border: 1px solid #dcdfe6; border-radius: 6px; background: #fff; overflow: hidden; }
.input-with-unit:focus-within { border-color: #409eff; box-shadow: 0 0 0 2px rgba(64,158,255,.1); }
.input-with-unit input { width: 100%; min-width: 0; border: none; outline: none; padding: 8px 10px; font-size: 14px; color: #303133; background: transparent; font-family: inherit; }
.input-with-unit > span { flex-shrink: 0; padding-right: 10px; font-size: 12px; color: #909399; }
.field small, .ups-field small { font-size: 11px; color: #909399; line-height: 1.5; }
.monitor-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: -2px 0 6px; min-height: 18px; }
.monitor-status { font-size: 11px; color: #409eff; line-height: 1.5; }
.monitor-status.error-text { color: #f56c6c; }
.monitor-row .link-btn { font-size: 11px; }
.group-title { margin: 18px 0 10px; padding-left: 8px; border-left: 3px solid #409eff; font-size: 13px; font-weight: 600; color: #303133; }
.field-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.ups-field { margin-top: 16px; padding-top: 14px; border-top: 1px dashed #e4e7ed; display: flex; flex-direction: column; gap: 6px; }
.ups-field label { display: flex; flex-direction: column; gap: 6px; }
.auto-note { display: flex; align-items: flex-start; gap: 10px; margin-top: 18px; padding: 12px; border-radius: 8px; background: #f4f9ff; color: #606266; }
.auto-icon { color: #409eff; font-size: 18px; line-height: 1.2; }
.auto-note strong { display: block; font-size: 12px; color: #303133; margin-bottom: 4px; }
.auto-note p { font-size: 12px; line-height: 1.5; }
.state-box { min-height: 240px; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; gap: 8px; padding: 20px; border-radius: 8px; }
.waiting-box { background: #f8fafc; }
.error-box { background: #fef0f0; color: #f56c6c; }
.state-icon { width: 38px; height: 38px; border-radius: 50%; background: #ecf5ff; color: #409eff; display: flex; align-items: center; justify-content: center; font-size: 20px; }
.error-box .state-icon { background: #fde2e2; color: #f56c6c; }
.state-box p { font-size: 13px; line-height: 1.6; }
.state-box small { color: #909399; font-size: 12px; line-height: 1.5; }
.result-cards { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin-bottom: 16px; }
.result-card { padding: 12px; border-radius: 8px; background: #f8fafc; }
.result-card span { display: block; color: #909399; font-size: 12px; margin-bottom: 6px; }
.result-card strong { font-size: 18px; color: #303133; white-space: nowrap; }
.result-card.highlight { background: #ecf5ff; }
.result-card.highlight strong { color: #409eff; }
.result-table-wrap { overflow-x: auto; }
.result-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.result-table th, .result-table td { padding: 9px 8px; border-bottom: 1px solid #ebeef5; text-align: right; white-space: nowrap; }
.result-table thead th { color: #909399; font-weight: 500; background: #fafafa; }
.result-table th:first-child { text-align: left; }
.result-table tbody th { font-weight: 400; color: #606266; }
.result-table .total-row th, .result-table .total-row td { font-weight: 700; color: #303133; background: #f5f7fa; }
.payment-box { margin-top: 16px; padding: 14px; border-radius: 8px; background: #fff8e6; border: 1px solid #f5dab1; }
.payment-title { font-size: 13px; font-weight: 700; color: #b88230; margin-bottom: 6px; }
.payment-box p { font-size: 13px; color: #606266; line-height: 1.7; }
.payment-box strong { color: #303133; }
.transfer-amount { color: #e6a23c !important; font-size: 15px; }
.steps { margin-top: 14px; padding: 10px 12px; border-radius: 8px; background: #f8fafc; font-size: 12px; }
.steps summary { cursor: pointer; color: #606266; font-weight: 600; }
.steps ul { margin: 10px 0 0 18px; color: #606266; line-height: 1.8; }
.steps li { padding-left: 2px; }
.ups-check { margin-top: 14px; padding: 12px; border-radius: 8px; background: #f0f9eb; border: 1px solid #d7efc4; }
.ups-check-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 6px; }
.ups-check-head strong { font-size: 13px; color: #529b2e; }
.ups-check-head span { font-size: 11px; color: #67c23a; }
.ups-check p { font-size: 12px; color: #606266; line-height: 1.6; }
.ups-check small { display: block; margin-top: 4px; font-size: 11px; color: #909399; line-height: 1.5; }
.rounding-note { margin-top: 14px; font-size: 11px; color: #909399; line-height: 1.6; }
@media (max-width: 900px) {
  .split-grid { grid-template-columns: 1fr; }
}
@media (max-width: 600px) {
  .overview-head { flex-direction: column; }
  .field-grid { grid-template-columns: 1fr; }
  .result-cards { grid-template-columns: 1fr; }
  .date-range { width: 100%; }
  .date-range input { flex: 1; min-width: 0; }
}
</style>
