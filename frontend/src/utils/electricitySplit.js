/**
 * 合租电费分摊计算。
 *
 * 读数均为结算期间内的用电量（度），不是电表累计读数。
 * A NAS 和 B 磁带库各按 30W 固定负荷、每天 24 小时折算。
 */

export const FIXED_LOAD_WATTS = 30
export const NETWORK_LOAD_WATTS = 15
export const UPS_SELF_LOAD_WATTS = 90

const HOURS_PER_DAY = 24
const EPSILON = 1e-9

export class SplitValidationError extends Error {
  constructor(message) {
    super(message)
    this.name = 'SplitValidationError'
  }
}

function isBlank(value) {
  return value === null || value === undefined ||
    (typeof value === 'string' && value.trim() === '')
}

function parseDateMs(value, label) {
  if (isBlank(value)) {
    throw new SplitValidationError(`请选择${label}`)
  }
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    throw new SplitValidationError(`${label}格式无效`)
  }

  const [year, month, day] = value.split('-').map(Number)
  const ms = Date.UTC(year, month - 1, day)
  const parsed = new Date(ms)
  if (
    parsed.getUTCFullYear() !== year ||
    parsed.getUTCMonth() !== month - 1 ||
    parsed.getUTCDate() !== day
  ) {
    throw new SplitValidationError(`${label}格式无效`)
  }
  return ms
}

/** 返回含首尾日期的天数。 */
export function getPeriodDays(startDate, endDate) {
  const start = parseDateMs(startDate, '结算开始日期')
  const end = parseDateMs(endDate, '结算结束日期')
  if (end < start) {
    throw new SplitValidationError('结束日期不能早于开始日期')
  }
  return Math.round((end - start) / 86400000) + 1
}

function parseReading(value, label) {
  if (isBlank(value)) {
    throw new SplitValidationError(`请填写${label}`)
  }
  const number = Number(value)
  if (!Number.isFinite(number)) {
    throw new SplitValidationError(`${label}必须是数字`)
  }
  if (number < 0) {
    throw new SplitValidationError(`${label}不能为负数`)
  }
  return number
}

function parsePrice(value) {
  if (isBlank(value)) {
    throw new SplitValidationError('尚未读取到电价')
  }
  const number = Number(value)
  if (!Number.isFinite(number) || number <= 0) {
    throw new SplitValidationError('电价必须大于 0')
  }
  return number
}

export function calculateSplit({
  startDate,
  endDate,
  total,
  aBedroom,
  aAircon,
  bServer,
  bPdu,
  bAircon,
  ups,
  price
}) {
  const days = getPeriodDays(startDate, endDate)

  const totalKwh = parseReading(total, '全屋总表')
  const aBedroomKwh = parseReading(aBedroom, 'A 卧室')
  const aAirconKwh = parseReading(aAircon, 'A 空调')
  const bServerKwh = parseReading(bServer, 'B 服务器')
  const bPduKwh = parseReading(bPdu, 'B 前PDU')
  const bAirconKwh = parseReading(bAircon, 'B 卧室空调')
  const unitPrice = parsePrice(price)

  const upsProvided = !isBlank(ups)
  const upsKwh = upsProvided ? parseReading(ups, 'UPS 总表') : null

  const fixedLoadKwh = FIXED_LOAD_WATTS * HOURS_PER_DAY * days / 1000
  const aPersonalKwh = aBedroomKwh + aAirconKwh + fixedLoadKwh
  const bPersonalKwh = bServerKwh + bPduKwh + bAirconKwh + fixedLoadKwh
  let commonKwh = totalKwh - aPersonalKwh - bPersonalKwh

  if (commonKwh < -EPSILON) {
    throw new SplitValidationError(
      `公摊电量为负数（${commonKwh.toFixed(2)} 度），请检查全屋总表或个人读数`
    )
  }
  if (commonKwh < 0) commonKwh = 0

  const aShareKwh = aPersonalKwh + commonKwh / 2
  const bShareKwh = bPersonalKwh + commonKwh / 2
  const totalCost = totalKwh * unitPrice
  const aCost = aShareKwh * unitPrice
  const bCost = bShareKwh * unitPrice

  const expectedUpsKwh = fixedLoadKwh * 2 +
    (NETWORK_LOAD_WATTS + UPS_SELF_LOAD_WATTS) * HOURS_PER_DAY * days / 1000 +
    bServerKwh + bPduKwh

  return {
    days,
    totalKwh,
    aBedroomKwh,
    aAirconKwh,
    bServerKwh,
    bPduKwh,
    bAirconKwh,
    price: unitPrice,
    fixedLoadKwh,
    aNasKwh: fixedLoadKwh,
    bTapeKwh: fixedLoadKwh,
    aPersonalKwh,
    bPersonalKwh,
    commonKwh,
    aShareKwh,
    bShareKwh,
    totalCost,
    aCost,
    bCost,
    aTransferToB: aCost,
    ups: {
      provided: upsProvided,
      enteredKwh: upsKwh,
      expectedKwh: expectedUpsKwh,
      differenceKwh: upsProvided ? upsKwh - expectedUpsKwh : null
    }
  }
}
