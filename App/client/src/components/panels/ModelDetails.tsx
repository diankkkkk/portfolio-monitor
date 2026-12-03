import { Database } from 'lucide-react'
import type { ReactNode } from 'react'
import { databricksLinks as links, runtimeConfig } from '@/lib/databricksLinks'
import { useModelCard } from '@/lib/quantApi'

const NA = 'n/a'
const TRAINING_TABLE = 'portfolio_monitor.ml_credit_risk_features'
const FEATURES_SHOWN = 8

const num = (v: unknown): number | null => {
  if (v == null || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}
const text = (v: unknown): string => (v == null || v === '' ? NA : String(v))
const fixed = (v: unknown, digits = 2): string => num(v)?.toFixed(digits) ?? NA
const count = (v: unknown): string => num(v)?.toLocaleString('en-US') ?? NA
const signed = (v: unknown): string => (num(v) === null ? NA : `${(num(v) ?? 0) > 0 ? '+' : ''}${fixed(v)}`)

function mlflowRunUrl(experimentId: unknown, runId: unknown): string | null {
  const host = String(runtimeConfig.host ?? '').replace(/\/$/, '')
  if (!host || !experimentId || !runId) return null
  return `${host}/ml/experiments/${encodeURIComponent(String(experimentId))}/runs/${encodeURIComponent(String(runId))}`
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-3 text-slate-400">
      <span className="shrink-0">{label}:</span>
      <span className="min-w-0 break-words text-right text-white [overflow-wrap:anywhere]">{children}</span>
    </div>
  )
}

/** Model card for the covenant pressure model, read from /api/quant/model-card. */
export default function ModelDetails() {
  const { data, isLoading, error } = useModelCard()
  const m = data?.metrics ?? null
  const runUrl = mlflowRunUrl(m?.mlflow_experiment_id, m?.mlflow_run_id)
  const trainedAt = m?.trained_at ? new Date(m.trained_at) : null
  // Show one model version only, in case the endpoint returns rows for several.
  const allFeatures = data?.features ?? []
  const sameVersion = allFeatures.filter((f) => m?.model_version != null && String(f.model_version) === String(m.model_version))
  const features = (sameVersion.length > 0 ? sameVersion : allFeatures)
    .filter((f) => num(f.mean_abs_contribution) !== null)
    .sort((a, b) => (num(b.mean_abs_contribution) ?? 0) - (num(a.mean_abs_contribution) ?? 0))
    .slice(0, FEATURES_SHOWN)
  const maxContribution = Math.max(0, ...features.map((f) => num(f.mean_abs_contribution) ?? 0))

  return (
    <div className="glass-card p-5">
      <div className="mb-4 flex items-center gap-2 border-b border-white/5 pb-3">
        <Database className="h-4 w-4 text-emerald-400" />
        <h3 className="text-sm font-semibold text-white">Model Details</h3>
      </div>

      {error instanceof Error && <p role="alert" className="mb-3 text-xs text-red-300">Model card could not be loaded: {error.message}</p>}
      {isLoading && <p className="mb-3 text-xs text-slate-400">Loading model card</p>}
      {!isLoading && !error && !m && <p className="mb-3 text-xs text-slate-400">No model card recorded yet.</p>}

      {m && (
      <>
      <div className="mb-4 space-y-2 text-xs">
        <Fact label="Model">{text(m?.model_name)}{m?.model_version != null && `, version ${m.model_version}`}</Fact>
        <Fact label="Algorithm">{text(m?.algorithm)}</Fact>
        <Fact label="MLflow run">
          {runUrl
            ? <a href={runUrl} target="_blank" rel="noreferrer" className="font-mono text-accent-400 hover:underline">{String(m?.mlflow_run_id).slice(0, 8)}</a>
            : text(m?.mlflow_run_id)}
        </Fact>
        <Fact label="Trained">{trainedAt && !Number.isNaN(trainedAt.getTime()) ? trainedAt.toLocaleDateString('en-US', { dateStyle: 'medium' }) : text(m?.trained_at)}</Fact>
        <Fact label="Training data">
          <a href={links.table('ml', 'credit_risk_features')} target="_blank" rel="noreferrer" className="font-mono text-accent-400 hover:underline">{TRAINING_TABLE}</a>
        </Fact>
        <Fact label="Label">{text(m?.label_definition)}</Fact>
        <Fact label="Validation">{text(m?.validation_method)}</Fact>
        <Fact label="Labelled rows">
          {count(m?.labelled_rows)} rows, {count(m?.labelled_positives)} positive
          {m?.positive_borrowers != null && `, from ${count(m.positive_borrowers)} borrowers (${count(m.positives_from_largest_borrower)} from one)`}
        </Fact>
        <Fact label="Test window">{text(m?.test_quarters)}{m?.test_quarter_count != null && ` (${count(m.test_quarter_count)} quarters)`}</Fact>
        <Fact label="Test rows">
          {count(m?.test_rows)} rows, {count(m?.test_positives)} positive
          {m?.test_positive_borrowers != null && `, from ${count(m.test_positive_borrowers)} borrowers (${count(m.test_positives_from_largest_borrower)} from one)`}
        </Fact>
        <Fact label="Onsets flagged">{count(m?.test_onsets_flagged)} of {count(m?.test_onsets)}</Fact>
      </div>

      <table className="mb-1 w-full text-left text-xs">
        <caption className="mb-1 text-left text-[11px] text-slate-400">Test window, flag threshold {fixed(m?.flag_threshold)}</caption>
        <thead>
          <tr className="border-b border-white/5 text-[10px] uppercase tracking-wider text-slate-500">
            <th className="py-1 font-medium" />
            <th className="py-1 text-right font-medium">Precision</th>
            <th className="py-1 text-right font-medium">Recall</th>
          </tr>
        </thead>
        <tbody className="text-slate-300">
          <tr className="border-b border-white/[0.03]">
            <td className="py-1">Model</td>
            <td className="py-1 text-right font-mono">{fixed(m?.test_precision)}</td>
            <td className="py-1 text-right font-mono">{fixed(m?.test_recall)}</td>
          </tr>
          <tr>
            <td className="py-1">Baseline rule</td>
            <td className="py-1 text-right font-mono">{fixed(m?.baseline_precision)}</td>
            <td className="py-1 text-right font-mono">{fixed(m?.baseline_recall)}</td>
          </tr>
        </tbody>
      </table>
      <p className="mb-5 text-[11px] text-slate-400">Baseline rule: {text(m?.baseline_rule)}</p>
      </>
      )}

      <h3 className="text-sm font-semibold text-white">What drives the score: standardised coefficients</h3>
      {features.length === 0 ? (
        <p className="mt-2 text-xs text-slate-400">No feature contributions recorded for this model.</p>
      ) : (
        <>
          <p className="mb-3 mt-1 text-[11px] text-slate-400">
            Top {features.length} of {count(m?.n_features ?? (sameVersion.length || allFeatures.length))} features. Bar length is the mean absolute contribution. The number is the coefficient: positive raises the score, negative lowers it.
          </p>
          <ul className="space-y-2">
            {features.map((f) => (
              <li key={f.feature}>
                <div className="flex justify-between gap-2 text-[11px]">
                  <span className="truncate font-mono text-slate-300" title={f.feature}>{f.feature}</span>
                  <span className="font-mono text-white">{signed(f.coefficient)}</span>
                </div>
                <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-white/5">
                  <div
                    className="h-full rounded-full"
                    style={{ width: `${maxContribution > 0 ? ((num(f.mean_abs_contribution) ?? 0) / maxContribution) * 100 : 0}%`, backgroundColor: 'var(--is-series-2)' }}
                  />
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  )
}
