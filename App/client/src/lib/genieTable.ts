/**
 * Turns a Genie One result table (markdown, already parsed to rows of cell text) into a chart spec.
 *
 * Genie One's public API returns results as markdown tables only, never charts, so the chat draws them.
 * Rules, kept deliberately simple and predictable:
 *  - x axis: the first date / quarter / year column, else the first text column (a category).
 *  - series: every other column whose cells are all numbers (ids and year-like columns excluded).
 *  - line chart over time, bar chart over categories.
 *  - no chart when there are fewer than 2 rows, no numeric column, more than 30 categories, or an x value repeats
 *    (long-format results would draw a misleading line); the table is shown instead.
 */

export interface ChartSeries { key: string; label: string; max: number }

export interface ChartSpec {
  kind: 'line' | 'bar'
  xKey: string
  xLabel: string
  series: ChartSeries[]
  /** Series shown at first: those on the same scale as the first one (within 25x). */
  initial: string[]
  data: Record<string, string | number | null>[]
}

const DATE = /^\d{4}-\d{2}(-\d{2})?([ T].*)?$/
const QUARTER = /^(Q[1-4][ -]?\d{4}|\d{4}[ -]?Q[1-4])$/i
const MONTH = /^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[ -]\d{4}$/i
const YEAR = /^(19|20)\d{2}$/
const ID_NAME = /(^|_)(id|code|cusip|isin|lei|figi|ticker|sedol)$/i
const MAX_SERIES = 8
const MAX_BARS = 30
const SAME_SCALE = 25

/** "1,234.5", "$12.3m", "12.5%", "4.75x", "−4.4" → number; anything else → null. */
export function toNumber(text: string): number | null {
  const t = text.trim().replace(/\u2212/g, '-').replace(/^\((.*)\)$/, '-$1')
  if (!t) return null
  const cleaned = t.replace(/^[$€£]/, '').replace(/^-[$€£]/, '-').replace(/,/g, '').replace(/\s*(%|x|bps|bp|[kmb]n?|usd)$/i, '')
  if (!/^-?\d+(\.\d+)?(e-?\d+)?$/i.test(cleaned)) return null
  const n = Number(cleaned)
  return Number.isFinite(n) ? n : null
}

const isTemporal = (v: string) => DATE.test(v) || QUARTER.test(v) || MONTH.test(v)

function quarterKey(v: string): string {
  const m = v.match(/(\d{4})/)
  const q = v.match(/Q([1-4])/i)
  return m && q ? `${m[1]}-${q[1]}` : v
}

export function buildChart(headers: string[], rows: string[][], label: (h: string) => string = (h) => h): ChartSpec | null {
  if (rows.length < 2 || headers.length < 2) return null
  const cells = (c: number) => rows.map((r) => (r[c] ?? '').trim())
  const columns = headers.map((h, c) => {
    const values = cells(c)
    const filled = values.filter(Boolean)
    const temporal = filled.length === values.length && filled.every(isTemporal)
    const years = filled.length === values.length && filled.every((v) => YEAR.test(v))
    const numbers = values.map(toNumber)
    const numeric = !years && !ID_NAME.test(h) && numbers.every((n) => n !== null)
    return { h, c, values, temporal: temporal || years, numeric, numbers }
  })

  const x = columns.find((col) => col.temporal) ?? columns.find((col) => !col.numeric && !col.temporal)
  if (!x) return null
  if (new Set(x.values).size !== x.values.length || x.values.some((v) => !v)) return null

  const series = columns
    .filter((col) => col !== x && col.numeric)
    .slice(0, MAX_SERIES)
    .map((col) => ({ col, max: Math.max(...col.numbers.map((n) => Math.abs(n as number))) }))
  if (series.length === 0) return null
  if (!x.temporal && rows.length > MAX_BARS) return null

  const order = rows.map((_, i) => i)
  if (x.temporal) {
    const key = (v: string) => (QUARTER.test(v) ? quarterKey(v) : v)
    order.sort((a, b) => key(x.values[a]).localeCompare(key(x.values[b])))
  }
  const data = order.map((i) => {
    const point: Record<string, string | number | null> = { [x.h]: x.values[i] }
    for (const { col } of series) point[col.h] = col.numbers[i]
    return point
  })

  const base = series[0].max || 1
  const initial = series
    .filter(({ max }) => {
      const m = max || 1
      return Math.max(m, base) / Math.min(m, base) <= SAME_SCALE
    })
    .map(({ col }) => col.h)

  return {
    kind: x.temporal ? 'line' : 'bar',
    xKey: x.h,
    xLabel: label(x.h),
    series: series.map(({ col, max }) => ({ key: col.h, label: label(col.h), max })),
    initial,
    data,
  }
}
