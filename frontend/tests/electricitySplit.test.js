import test from 'node:test'
import assert from 'node:assert/strict'

import {
  SplitValidationError,
  calculateSplit,
  getPeriodDays
} from '../src/utils/electricitySplit.js'

function baseInput(overrides = {}) {
  return {
    startDate: '2026-12-01',
    endDate: '2026-12-31',
    total: 300,
    aBedroom: 50,
    aAircon: 10,
    bServer: 80,
    bPdu: 20,
    bAircon: 0,
    ups: '',
    price: 0.56,
    ...overrides
  }
}

function assertClose(actual, expected) {
  assert.ok(
    Math.abs(actual - expected) < 1e-9,
    `expected ${expected}, received ${actual}`
  )
}

test('按含首尾日期计算结算天数', () => {
  assert.equal(getPeriodDays('2026-12-01', '2026-12-31'), 31)
  assert.equal(getPeriodDays('2026-11-01', '2026-11-30'), 30)
  assert.equal(getPeriodDays('2026-02-01', '2026-02-28'), 28)
  assert.equal(getPeriodDays('2028-02-01', '2028-02-29'), 29)
  assert.equal(getPeriodDays('2026-12-23', '2026-12-31'), 9)
})

test('31 天按前 PDU 口径计算并得出 A 转 B 金额', () => {
  const result = calculateSplit(baseInput())

  assertClose(result.fixedLoadKwh, 22.32)
  assertClose(result.aPersonalKwh, 82.32)
  assertClose(result.bPersonalKwh, 122.32)
  assertClose(result.commonKwh, 95.36)
  assertClose(result.aShareKwh, 130)
  assertClose(result.bShareKwh, 170)
  assertClose(result.totalCost, 168)
  assertClose(result.aCost, 72.8)
  assertClose(result.bCost, 95.2)
  assertClose(result.aTransferToB, 72.8)
})

test('B 前 PDU 的用电单独归入 B 个人', () => {
  const low = calculateSplit(baseInput({ bPdu: 20 }))
  const high = calculateSplit(baseInput({ bPdu: 30 }))

  assertClose(high.bPersonalKwh - low.bPersonalKwh, 10)
  assertClose(high.aPersonalKwh, low.aPersonalKwh)
  assertClose(high.aShareKwh - low.aShareKwh, -5)
  assertClose(high.aTransferToB - low.aTransferToB, -2.8)
})

test('非整月期间按实际天数折算固定负荷', () => {
  const result = calculateSplit(baseInput({
    startDate: '2026-12-23',
    endDate: '2026-12-31'
  }))

  assert.equal(result.days, 9)
  assertClose(result.fixedLoadKwh, 6.48)
  assertClose(result.aNasKwh, 6.48)
  assertClose(result.bTapeKwh, 6.48)
})

test('公摊为零时两人只承担个人用电', () => {
  const result = calculateSplit(baseInput({
    total: 82.32 + 122.32
  }))

  assertClose(result.commonKwh, 0)
  assertClose(result.aShareKwh, result.aPersonalKwh)
  assertClose(result.bShareKwh, result.bPersonalKwh)
})

test('读数缺失、为负或不是数字时拒绝计算', () => {
  assert.throws(
    () => calculateSplit(baseInput({ total: '' })),
    SplitValidationError
  )
  assert.throws(
    () => calculateSplit(baseInput({ aBedroom: -1 })),
    /不能为负数/
  )
  assert.throws(
    () => calculateSplit(baseInput({ bPdu: 'abc' })),
    /必须是数字/
  )
  assert.throws(
    () => calculateSplit(baseInput({ bAircon: undefined })),
    /B 卧室空调/
  )
})

test('日期无效或结束早于开始时不计算', () => {
  assert.throws(
    () => getPeriodDays('2026-02-30', '2026-03-01'),
    /格式无效/
  )
  assert.throws(
    () => getPeriodDays('', '2026-03-01'),
    /请选择结算开始日期/
  )
  assert.throws(
    () => getPeriodDays('2026-12-31', '2026-12-01'),
    /不能早于/
  )
})

test('总表小于两项个人读数时明确报公摊为负', () => {
  assert.throws(
    () => calculateSplit(baseInput({ total: 200 })),
    /公摊电量为负数/
  )
})

test('电价无效时拒绝计算', () => {
  assert.throws(
    () => calculateSplit(baseInput({ price: 0 })),
    /电价必须大于 0/
  )
  assert.throws(
    () => calculateSplit(baseInput({ price: '' })),
    /尚未读取到电价/
  )
})

test('UPS 校验使用前 PDU，仅返回估算差值', () => {
  const omitted = calculateSplit(baseInput())
  assert.equal(omitted.ups.provided, false)
  assert.equal(omitted.ups.differenceKwh, null)

  const result = calculateSplit(baseInput({ ups: 220 }))
  assert.equal(result.ups.provided, true)
  assertClose(result.ups.enteredKwh, 220)
  assertClose(result.ups.expectedKwh, 222.76)
  assertClose(result.ups.differenceKwh, -2.76)
  assertClose(result.aShareKwh, 130)
})
