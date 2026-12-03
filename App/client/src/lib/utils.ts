import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

const toNumber = (value: unknown): number | null => {
  if (value == null || value === '') return null
  const n = Number(value)
  return Number.isFinite(n) ? n : null
}

export function formatCurrency(value: unknown, compact = false): string {
  const n = toNumber(value)
  if (n === null) return 'n/a'
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    notation: compact ? 'compact' : 'standard',
    maximumFractionDigits: compact ? 1 : 0,
  }).format(n)
}

export function formatRatio(value: unknown): string {
  const n = toNumber(value)
  return n === null ? 'n/a' : `${n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}x`
}

export function formatPct(value: unknown, digits = 1): string {
  const n = toNumber(value)
  return n === null ? 'n/a' : `${(n * 100).toFixed(digits)}%`
}

/** Format a value that is already in USD millions, for example 68.3 as "$68.3M". */
export function formatUsdMillions(value: unknown): string {
  const n = toNumber(value)
  return n === null ? 'n/a' : formatCurrency(n * 1_000_000, true)
}

export interface StatusStyle {
  text: string
  bg: string
  border: string
  dot: string
  color: string
}

const RED = ['red', 'breach', 'breached', 'high', 'critical', 'fail', 'failed', 'action required']
const AMBER = ['yellow', 'amber', 'warning', 'watch', 'medium', 'at risk', 'at_risk', 'caution']
const GREEN = ['green', 'compliant', 'pass', 'passed', 'low', 'healthy', 'on track', 'ok']

export function statusStyle(status: unknown): StatusStyle {
  const s = String(status ?? '').toLowerCase()
  if (RED.includes(s)) return { text: 'text-red-400', bg: 'bg-red-400/10', border: 'border-red-400/20', dot: 'bg-red-400', color: 'var(--is-red)' }
  if (AMBER.includes(s)) return { text: 'text-amber-400', bg: 'bg-amber-400/10', border: 'border-amber-400/20', dot: 'bg-amber-400', color: 'var(--is-amber-solid)' }
  if (GREEN.includes(s)) return { text: 'text-emerald-400', bg: 'bg-emerald-400/10', border: 'border-emerald-400/20', dot: 'bg-emerald-400', color: 'var(--is-green-solid)' }
  return { text: 'text-slate-400', bg: 'bg-slate-400/10', border: 'border-slate-400/20', dot: 'bg-slate-400', color: 'var(--is-muted)' }
}

/** Extract a "normalized headroom of 0.12x" style figure from covenant notes. */
export function parseNormalizedHeadroom(notes: string | null | undefined): number | null {
  if (!notes) return null
  const match =
    notes.match(/normalized\s+headroom\s*(?:of|is|:|=)?\s*([+-]?\d+(?:\.\d+)?)\s*x/i) ??
    notes.match(/(?:normalized|adjusted)[\s\S]{0,200}?headroom\s*(?:of|is|:|=)?\s*([+-]?\d+(?:\.\d+)?)\s*x/i)
  return match ? toNumber(match[1]) : null
}

/** How a document field was produced: read from the PDF by the pipeline (ai_extract), or generated with the document. */
export function extractionLabel(method: unknown, confidence: unknown): { text: string; title: string } {
  const n = toNumber(confidence)
  const pct = n === null ? 'n/a' : `${(n * 100).toFixed(0)}%`
  return method === 'ai_extract'
    ? { text: `AI extracted ${pct}`, title: 'Read from the PDF by the pipeline with ai_parse_document and ai_extract. The percentage is the lowest field confidence the model reported.' }
    : { text: `fixture ${pct}`, title: 'A prepared fixture field generated with the document. No OCR or model produced it.' }
}
