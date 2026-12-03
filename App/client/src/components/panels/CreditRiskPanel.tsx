import { useState, useRef, useEffect, useCallback } from 'react'
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Cell,
} from 'recharts'
import { Play, Loader2, CheckCircle2, XCircle, AlertOctagon, AlertTriangle, ShieldCheck, Zap } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { usePredictions, useScorecard, useSelectedQuarter } from '@/hooks/useDataQuery'
import QuarterSelector from '@/components/shared/QuarterSelector'
import KpiCard from '@/components/shared/KpiCard'
import ChartTooltip from '@/components/shared/ChartTooltip'
import { ResourceRow } from '@/components/shared/ResourceBadge'
import ModelDetails from '@/components/panels/ModelDetails'
import { runtimeConfig } from '@/lib/databricksLinks'
import { MODEL_CARD_QUERY_KEY, STRESS_QUERY_KEY, errorDetail } from '@/lib/quantApi'
import { statusStyle } from '@/lib/utils'

type RunState = 'idle' | 'submitting' | 'polling' | 'success' | 'failed'

/** Consecutive failed run-status reads before polling stops. */
const MAX_STATUS_FAILURES = 3

function JobRunner({ jobType, label, description, quarter }: { jobType: 'batch-scoring' | 'quant-analytics'; label: string; description: string; quarter: string }) {
  const queryClient = useQueryClient()
  const [runState, setRunState] = useState<RunState>('idle')
  const [statusMsg, setStatusMsg] = useState('')
  const [errorMsg, setErrorMsg] = useState('')
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)

  const clearPoll = useCallback(() => {
    if (pollRef.current) {
      clearInterval(pollRef.current)
      pollRef.current = null
    }
  }, [])

  useEffect(() => () => clearPoll(), [clearPoll])

  const handleRun = async () => {
    setRunState('submitting')
    setErrorMsg('')
    setStatusMsg('Submitting...')

    try {
      const resp = await fetch(`/api/jobs/${jobType}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ quarter }),
      })
      const data = await resp.json().catch(() => null)
      if (!resp.ok || !data?.run_id) {
        setErrorMsg(errorDetail(data, `Job request failed (${resp.status})`))
        setRunState('failed')
        return
      }

      const runId = data.run_id as number
      setRunState('polling')
      setStatusMsg('Job queued...')

      let statusFailures = 0
      const statusReadFailed = () => {
        statusFailures += 1
        if (statusFailures < MAX_STATUS_FAILURES) return
        clearPoll()
        setRunState('failed')
        setErrorMsg('Could not read the run status')
      }

      pollRef.current = setInterval(async () => {
        try {
          const statusResp = await fetch(`/api/jobs/run-status/${runId}`)
          if (!statusResp.ok) {
            statusReadFailed()
            return
          }
          const status = await statusResp.json()
          statusFailures = 0

          if (status.life_cycle_state === 'RUNNING') setStatusMsg('Running...')
          else if (status.life_cycle_state === 'PENDING') setStatusMsg('Starting serverless compute')
          else setStatusMsg(status.life_cycle_state ?? 'Unknown')

          if (status.life_cycle_state === 'TERMINATED') {
            clearPoll()
            if (status.result_state === 'SUCCESS') {
              setRunState('success')
              setStatusMsg('Complete')
              for (const key of ['predictions', STRESS_QUERY_KEY, MODEL_CARD_QUERY_KEY]) {
                queryClient.invalidateQueries({ queryKey: [key] })
              }
            } else {
              setRunState('failed')
              setErrorMsg(status.state_message || `Job ${status.result_state}`)
            }
          } else if (['INTERNAL_ERROR', 'SKIPPED'].includes(status.life_cycle_state)) {
            clearPoll()
            setRunState('failed')
            setErrorMsg(status.state_message || `Job ${status.life_cycle_state}`)
          }
        } catch { /* keep polling */ }
      }, 5000)
    } catch (err: any) {
      setErrorMsg(err.message || 'Network error')
      setRunState('failed')
    }
  }

  return (
    <div className="glass-card p-5">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-white">{label}</h3>
          <p className="text-xs text-slate-400 mt-1">{description}</p>
          <p className="text-[10px] text-slate-500 mt-0.5">Quarter: {quarter}</p>
        </div>
        <button
          onClick={handleRun}
          disabled={!quarter || runState === 'submitting' || runState === 'polling'}
          className="flex items-center gap-2 rounded-md bg-accent-400 px-4 py-2 text-sm font-semibold text-white hover:bg-accent-500 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
        >
          {runState === 'submitting' || runState === 'polling' ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Play className="h-4 w-4" />
          )}
          {runState === 'polling' ? 'Running...' : 'Run'}
        </button>
      </div>

      {runState !== 'idle' && (
        <div className="mt-3 flex items-center gap-2 text-sm">
          {runState === 'polling' && <Loader2 className="h-4 w-4 animate-spin text-accent-400" />}
          {runState === 'success' && <CheckCircle2 className="h-4 w-4 text-emerald-400" />}
          {runState === 'failed' && <XCircle className="h-4 w-4 text-red-400" />}
          <span className={
            runState === 'success' ? 'text-emerald-400' :
            runState === 'failed' ? 'text-red-400' : 'text-slate-300'
          }>
            {errorMsg || statusMsg}
          </span>
        </div>
      )}
    </div>
  )
}

type EndpointStatus = { ready?: string | null; deployment?: string; message?: string; warming?: boolean }

function useEndpointWarmup(enabled: boolean) {
  const [status, setStatus] = useState<EndpointStatus | null>(null)
  useEffect(() => {
    if (!enabled) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const poll = async () => {
      try {
        const res = await fetch('/api/scoring/status')
        const next: EndpointStatus = await res.json()
        if (cancelled) return
        setStatus(next)
        if (!res.ok || next.ready == null) {
          timer = setTimeout(poll, 30_000) // status unavailable; back off, scoring still works
          return
        }
        const scaledToZero = /zero/i.test(next.message ?? '') && !/scaling from zero/i.test(next.message ?? '')
        if (scaledToZero && !next.warming) await fetch('/api/scoring/warmup', { method: 'POST' })
        const warm = next.ready === 'READY' && !/zero/i.test(next.message ?? '') && !next.warming
        if (!warm) timer = setTimeout(poll, 10_000)
      } catch {
        if (!cancelled) timer = setTimeout(poll, 15_000)
      }
    }
    poll()
    return () => { cancelled = true; if (timer) clearTimeout(timer) }
  }, [enabled])
  const warm = status?.ready === 'READY' && !/zero/i.test(status?.message ?? '') && !status?.warming
  return { status, warm }
}

function LiveScorer({ companies, quarter }: { companies: { id: string; name: string }[]; quarter: string }) {
  const [selectedId, setSelectedId] = useState('')
  const [result, setResult] = useState<{ risk_probability?: number; risk_band?: string; latency?: number } | null>(null)
  const [scoring, setScoring] = useState(false)
  const [error, setError] = useState('')
  const configured = Boolean(runtimeConfig.capabilities?.live_model_serving && runtimeConfig.model_serving_endpoint)
  const { status: endpointStatus, warm } = useEndpointWarmup(configured)

  const handleScore = async () => {
    if (!selectedId) return
    setScoring(true)
    setError('')
    setResult(null)
    const startTime = performance.now()
    try {
      const resp = await fetch('/api/scoring/credit-risk', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ company_id: selectedId, quarter }),
      })
      const data = await resp.json().catch(() => ({ detail: `Scoring failed (${resp.status})` }))
      const endTime = performance.now()
      if (!resp.ok || data.error) {
        const detail = Array.isArray(data.detail) ? data.detail.map((d: { msg?: string }) => d.msg).join('; ') : data.detail
        setError(String(data.error ?? detail ?? `Scoring failed (${resp.status})`))
      } else {
        // Measure actual browser-to-API round-trip time.
        setResult({ ...data, latency: Math.round(endTime - startTime) })
      }
    } catch (err: any) {
      setError(err.message || 'Network error')
    } finally {
      setScoring(false)
    }
  }

  return (
    <div className="glass-card p-5">
      <div className="flex items-center gap-2 mb-3">
        <Zap className="h-4 w-4 text-accent-400" />
        <h3 className="text-sm font-semibold text-white">On-demand scoring</h3>
        <span className="text-[10px] text-slate-500">{runtimeConfig.model_serving_endpoint ?? 'Serving endpoint not configured'}</span>
        {configured && (
          <span className={`ml-auto flex items-center gap-1.5 text-[10px] ${warm ? 'text-emerald-400' : 'text-amber-400'}`}>
            {warm ? <CheckCircle2 className="h-3 w-3" /> : <Loader2 className="h-3 w-3 animate-spin" />}
            {warm ? 'Endpoint ready'
              : !endpointStatus ? 'Checking endpoint'
              : endpointStatus.ready == null ? 'Endpoint status unavailable'
              : 'Endpoint scaling up from zero (about 1 to 3 minutes)'}
          </span>
        )}
      </div>
      <p className="mb-3 text-xs text-slate-400">The feature row is read from the governed feature table (<span className="font-mono">portfolio_monitor.ml_credit_risk_features</span>) and scored by Model Serving.</p>
      <div className="flex flex-col md:flex-row items-start md:items-center gap-3">
        <select
          value={selectedId}
          onChange={(e) => { setSelectedId(e.target.value); setResult(null) }}
          className="flex-1 rounded-lg border border-white/10 bg-surface-2 px-3 py-2 text-xs text-slate-200 outline-none focus:border-accent-400/50 min-w-[200px]"
        >
          <option value="">Select a company...</option>
          {companies.map((c) => (
            <option key={c.id} value={c.id}>{c.name} ({c.id})</option>
          ))}
        </select>
        <button
          onClick={handleScore}
          disabled={!quarter || !selectedId || scoring || !configured}
          className="flex items-center gap-2 rounded-md bg-accent-400 px-4 py-2 text-sm font-semibold text-white hover:bg-accent-500 disabled:opacity-50 disabled:cursor-not-allowed transition-colors whitespace-nowrap"
        >
          {scoring ? <Loader2 className="h-4 w-4 animate-spin" /> : <Zap className="h-4 w-4" />}
          {scoring && !warm ? 'Waking endpoint…' : 'Score'}
        </button>
      </div>
      {result && (
        <div className="mt-4 flex flex-col gap-3 rounded-lg border border-white/5 bg-white/[0.02] p-4">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex gap-6">
              <div>
                <p className="text-[10px] uppercase tracking-wider text-slate-400">Demo Risk Score</p>
                <p className="text-xl font-bold text-white">{(Number(result.risk_probability ?? 0) * 100).toFixed(1)}%</p>
              </div>
              {result.risk_band && (
                <div>
                  <p className="text-[10px] uppercase tracking-wider text-slate-400">Risk Band</p>
                  <span className={`mt-1 inline-block status-pill ${statusStyle(result.risk_band).text} ${statusStyle(result.risk_band).bg} ${statusStyle(result.risk_band).border}`}>
                    {result.risk_band}
                  </span>
                </div>
              )}
            </div>
            
            <div className="flex flex-col items-end border-l border-white/10 pl-4">
              <div className="flex items-center gap-2 text-xs text-slate-300">
                <span className="text-slate-500">Request round-trip:</span>
                <span className="font-mono text-accent-400">{result.latency}ms</span>
              </div>
              <div className="flex items-center gap-2 text-xs text-slate-300 mt-1">
                <span className="text-slate-500">Input selection:</span>
                <span className="font-mono text-emerald-400">Company + reporting quarter</span>
              </div>
            </div>
          </div>
          
          <div className="rounded border border-emerald-500/20 bg-emerald-500/5 px-3 py-2 text-xs text-emerald-200/70">
            The feature row for this company and quarter was read from the governed feature table and scored by Model Serving. This is a demonstration score on synthetic data: not a probability of default and not calibrated.
          </div>
        </div>
      )}
      {error && <p className="mt-2 text-xs text-red-400">{error}</p>}
    </div>
  )
}

export default function CreditRiskPanel() {
  const [selectedQuarter, setSelectedQuarter] = useSelectedQuarter()
  const { data: predictions, isLoading, error: predictionError } = usePredictions(selectedQuarter)
  const { data: scorecard } = useScorecard(selectedQuarter)

  const companyList = (scorecard ?? []).map((r) => ({ id: r.company_id, name: r.company_name }))

  if (isLoading) {
    return (
      <div className="space-y-6 animate-fade-in">
        {/* Resource row + quarter selector skeleton */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5">
            {[1, 2, 3].map((i) => (
              <div key={i} className="h-5 w-24 animate-pulse rounded-full bg-white/5" />
            ))}
          </div>
          <div className="h-8 w-28 animate-pulse rounded-lg bg-white/5" />
        </div>

        {/* Live scorer skeleton */}
        <div className="glass-card p-5">
          <div className="flex items-center gap-2 mb-3">
            <div className="h-4 w-4 animate-pulse rounded bg-white/5" />
            <div className="h-4 w-32 animate-pulse rounded bg-white/[0.08]" />
          </div>
          <div className="flex items-center gap-3">
            <div className="flex-1 h-9 animate-pulse rounded-lg bg-white/5" />
            <div className="h-9 w-20 animate-pulse rounded-md bg-white/[0.08]" />
          </div>
        </div>

        {/* Job runners skeleton */}
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {[1, 2].map((i) => (
            <div key={i} className="glass-card p-5">
              <div className="flex items-center justify-between">
                <div>
                  <div className="h-4 w-40 animate-pulse rounded bg-white/[0.08] mb-2" />
                  <div className="h-3 w-24 animate-pulse rounded bg-white/5" />
                </div>
                <div className="h-9 w-16 animate-pulse rounded-md bg-white/[0.08]" />
              </div>
            </div>
          ))}
        </div>

        {/* KPI cards skeleton */}
        <div className="grid grid-cols-3 gap-4">
          {[1, 2, 3].map((i) => (
            <div key={i} className="glass-card p-4">
              <div className="h-3 w-20 animate-pulse rounded bg-white/5 mb-2" />
              <div className="h-6 w-10 animate-pulse rounded bg-white/[0.08] mb-1.5" />
              <div className="h-2.5 w-16 animate-pulse rounded bg-white/5" />
            </div>
          ))}
        </div>

        {/* Chart skeleton */}
        <div className="glass-card p-5">
          <div className="h-4 w-56 animate-pulse rounded bg-white/[0.08] mb-4" />
          <div className="h-[320px] animate-pulse rounded-lg bg-white/[0.02] flex items-center justify-center">
            <div className="h-8 w-8 animate-spin rounded-full border-2 border-accent-400/20 border-t-accent-400/60" />
          </div>
        </div>

        {/* Table skeleton */}
        <div className="glass-card overflow-hidden">
          <div className="border-b border-white/5 px-5 py-3">
            <div className="h-4 w-44 animate-pulse rounded bg-white/[0.08]" />
          </div>
          <div className="px-3 py-2">
            <div className="flex gap-3 py-2.5 border-b border-white/5">
              {[120, 60, 50, 60].map((w, i) => (
                <div key={i} className="h-3 animate-pulse rounded bg-white/5" style={{ width: w }} />
              ))}
            </div>
            {Array.from({ length: 6 }).map((_, row) => (
              <div key={row} className="flex items-center gap-3 py-3 border-b border-white/[0.03]">
                <div className="flex-1">
                  <div className="h-3 w-28 animate-pulse rounded bg-white/[0.08] mb-1" />
                  <div className="h-2 w-16 animate-pulse rounded bg-white/5" />
                </div>
                <div className="h-3 w-14 animate-pulse rounded bg-white/5" />
                <div className="h-5 w-14 animate-pulse rounded-full bg-white/5" />
                <div className="h-3 w-20 animate-pulse rounded bg-white/5" />
              </div>
            ))}
          </div>
        </div>
      </div>
    )
  }

  const rows = predictions ?? []
  const redCount = rows.filter((r) => r.risk_band === 'Red').length
  const yellowCount = rows.filter((r) => r.risk_band === 'Yellow').length
  const greenCount = rows.filter((r) => r.risk_band === 'Green').length

  const chartData = rows.map((r) => ({
    name: r.company_name ?? r.company_id,
    probability: Number(r.risk_probability),
    fill: r.risk_band === 'Red' ? 'var(--is-red)' : r.risk_band === 'Yellow' ? 'var(--is-amber-solid)' : 'var(--is-green-solid)',
  })).sort((a, b) => b.probability - a.probability)

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex items-center justify-between">
        <ResourceRow types={['model-serving', 'batch-scoring', 'quant-analytics']} />
        <QuarterSelector value={selectedQuarter} onChange={setSelectedQuarter} />
      </div>

      <p className="text-sm text-slate-400">Demonstration scores on synthetic data from the covenant pressure model, which scores whether a borrower will have a covenant in breach or within 10 percent of its limit next quarter. A score is not a probability of default and is not calibrated. Quarters with a known outcome are in sample; the latest quarter is out of sample.</p>
      {predictionError && <p role="alert" className="rounded border border-red-400/20 bg-red-400/10 p-3 text-sm text-red-300">{predictionError instanceof Error ? predictionError.message : String(predictionError)}</p>}
      {/* Live Scorer + Job Runners */}
      <LiveScorer companies={companyList} quarter={selectedQuarter} />

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <JobRunner jobType="batch-scoring" label="Batch scoring" description="Scores every borrower for the quarter with the champion covenant pressure model and writes the scores to portfolio_monitor.ml_credit_risk_predictions." quarter={selectedQuarter} />
        <JobRunner jobType="quant-analytics" label="Stress analytics" description="Re-tests each covenant under a uniform EBITDA haircut of 5, 10 and 20 percent and writes the results to portfolio_monitor.ml_stress_test_results. The Covenants page shows them." quarter={selectedQuarter} />
      </div>

      {/* Prediction Summary */}
      <div className="grid grid-cols-3 gap-4">
        <KpiCard title="High Risk (Red)" value={String(redCount)} trend={redCount > 0 ? 'down' : 'up'} icon={<AlertOctagon className="h-5 w-5" />} />
        <KpiCard title="Watch (Yellow)" value={String(yellowCount)} icon={<AlertTriangle className="h-5 w-5" />} />
        <KpiCard title="Low Risk (Green)" value={String(greenCount)} trend="up" icon={<ShieldCheck className="h-5 w-5" />} />
      </div>

      {/* Score by company, beside the model card */}
      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-3">
      {chartData.length > 0 && (
        <div className="glass-card p-5 lg:col-span-2">
          <h3 className="mb-4 text-sm font-semibold text-white">Demo Risk Score by Company</h3>
          <ResponsiveContainer width="100%" height={Math.max(320, chartData.length * 32)}>
            <BarChart data={chartData} layout="vertical" margin={{ left: 140, right: 20 }}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis type="number" domain={[0, 1]} tickFormatter={(v) => `${(v * 100).toFixed(0)}%`} />
              <YAxis type="category" dataKey="name" width={135} tick={{ fontSize: 10 }} />
              <Tooltip
                content={({ active, payload, label }) => (
                  <ChartTooltip active={active} payload={payload as any} label={label} formatter={(v) => `${(v * 100).toFixed(1)}%`} />
                )}
              />
              <Bar dataKey="probability" name="Demo Risk Score" radius={[0, 4, 4, 0]}>
                {chartData.map((d, i) => (
                  <Cell key={i} fill={d.fill} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
      <ModelDetails />
      </div>

      {rows.length === 0 && (
        <div className="glass-card p-8 text-center">
          <AlertTriangle className="mx-auto h-8 w-8 text-amber-400/60" />
          <p className="mt-3 text-sm font-medium text-white">No predictions for {selectedQuarter}</p>
          <p className="mt-1 text-xs text-slate-400">Run batch scoring above to score this quarter.</p>
        </div>
      )}

      {/* Predictions Table */}
      <div className="glass-card overflow-hidden">
        <div className="border-b border-white/5 px-5 py-3">
          <h3 className="text-sm font-semibold text-white">Model Scores: {selectedQuarter}</h3>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-white/5 text-xs uppercase tracking-wider text-slate-400">
                <th className="px-5 py-3 font-medium">Company</th>
                <th className="px-5 py-3 font-medium text-right">Demo Score</th>
                <th className="px-5 py-3 font-medium text-center">Risk Band</th>
                <th className="px-5 py-3 font-medium text-center" title="In sample: the quarter had a known outcome and was available to training. Out of sample: it was not.">Sample</th>
                <th className="px-5 py-3 font-medium text-right">Scored</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => {
                const s = statusStyle(r.risk_band)
                return (
                  <tr key={i} className="border-b border-white/[0.03] hover:bg-white/[0.02]">
                    <td className="px-5 py-3">
                      <div className="font-medium text-white">{r.company_name}</div>
                      <div className="text-[10px] text-slate-500">{r.company_id}</div>
                    </td>
                    <td className="px-5 py-3 text-right font-mono text-slate-300">
                      {(Number(r.risk_probability) * 100).toFixed(1)}%
                    </td>
                    <td className="px-5 py-3 text-center">
                      <span className={`status-pill ${s.text} ${s.bg} ${s.border}`}>{r.risk_band}</span>
                    </td>
                    <td className="px-5 py-3 text-center text-xs text-slate-400">
                      {r.in_training_sample == null ? 'n/a' : r.in_training_sample ? 'In sample' : 'Out of sample'}
                    </td>
                    <td className="px-5 py-3 text-right text-xs text-slate-400">{r.prediction_date ? new Date(r.prediction_date).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' }) : 'n/a'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
