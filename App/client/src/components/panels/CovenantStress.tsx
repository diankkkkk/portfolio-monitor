import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import ChartTooltip from '@/components/shared/ChartTooltip'
import ResourceBadge from '@/components/shared/ResourceBadge'
import { DEFAULT_SCENARIO, FALLBACK_SCENARIOS, useStress } from '@/lib/quantApi'

const NA = 'n/a'
const NEW_FAILURE_COLOR = 'var(--is-red)'
const NO_NEW_FAILURE_COLOR = 'var(--is-muted)' // neutral grey: says nothing about tests that already fail today

const num = (v: unknown): number | null => {
  if (v == null || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}
const count = (v: unknown): string => num(v)?.toLocaleString('en-US') ?? NA
const ratio = (v: unknown): string => (num(v) === null ? NA : `${(num(v) ?? 0).toFixed(2)}x`)

/**
 * Covenant re-test under an EBITDA haircut, for the Covenants page.
 * Results are computed by the stress analytics job for every quarter and scenario; this only reads them.
 */
export default function CovenantStress({ quarter }: { quarter: string }) {
  const [scenario, setScenario] = useState(DEFAULT_SCENARIO)
  const { data, isLoading, isPlaceholderData, error } = useStress(quarter, scenario)
  const summary = data?.summary ?? null
  const options = data?.scenarios?.length ? data.scenarios : FALLBACK_SCENARIOS
  // Label of the results on screen, which lag the dropdown while the next scenario loads.
  const label = summary?.scenario_label
    || [...options, ...FALLBACK_SCENARIOS].find((o) => o.scenario === (data?.scenario ?? scenario))?.scenario_label
    || scenario
  const companies = data?.companies ?? []
  const chart = companies
    .filter((c) => num(c.leverage) !== null && num(c.stressed_leverage) !== null)
    // Not named `fill`: Recharts paints every bar of a row with a `fill` found in the data, including the "today" bar.
    .map((c) => ({
      name: c.company_name, current: num(c.leverage) ?? 0, stressed: num(c.stressed_leverage) ?? 0,
      stressedColor: (num(c.new_failures) ?? 0) > 0 ? NEW_FAILURE_COLOR : NO_NEW_FAILURE_COLOR,
    }))
    .sort((a, b) => b.stressed - a.stressed)
  const newlyFailing = companies.filter((c) => (num(c.new_failures) ?? 0) > 0)
  const newFailures = num(summary?.stress_new_breaches) ?? 0
  const message = error instanceof Error
    ? `Scenario results could not be loaded: ${error.message}`
    : isLoading ? 'Loading scenario results' : 'No scenario results for this quarter. Run the stress analytics job on the Credit Risk page.'

  return (
    <div className="glass-card p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-white">Scenario: covenant re-test under an EBITDA haircut{quarter && `, ${quarter}`}</h3>
          <p className="mt-1 text-xs text-slate-400">Every covenant is tested again with EBITDA cut by the same percentage for every borrower. Debt, interest and debt service are held fixed.</p>
        </div>
        <div className="flex items-center gap-3">
          <ResourceBadge type="quant-analytics" />
          <label className="flex items-center gap-2 text-xs text-slate-400">
            Scenario
            <select value={scenario} onChange={(e) => setScenario(e.target.value)}
              className="rounded border border-white/10 bg-surface-0 px-2 py-1 text-xs text-slate-300 outline-none focus:border-accent-400">
              {options.map((o) => <option key={o.scenario} value={o.scenario}>{o.scenario_label}</option>)}
            </select>
          </label>
        </div>
      </div>

      {!summary || chart.length === 0 ? (
        <p role={error ? 'alert' : undefined} className={`py-10 text-center text-sm ${error ? 'text-red-300' : 'text-slate-400'}`}>{message}</p>
      ) : (
        <div className={isPlaceholderData ? 'opacity-60 transition-opacity' : 'transition-opacity'}>
          <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3">
            <Stat label="Tests newly failing" value={count(summary.stress_new_breaches)} tone={newFailures > 0 ? 'red' : undefined}
              sub={`${label}: pass today, fail under the scenario`} />
            <Stat label="Companies affected" value={`${count(summary.stress_companies_with_new_failures)} of ${count(summary.total_companies)}`}
              sub="with at least one newly failing test" />
            <Stat label="Tests failing" value={`${count(summary.stress_tests_failing_base)} → ${count(summary.stress_tests_failing_stressed)}`}
              sub="today, then under the scenario" />
          </div>

          {newlyFailing.length > 0 && (
            <ul className="mt-4 space-y-1 rounded-lg border border-red-500/10 bg-red-500/5 px-4 py-2.5 text-[11px] text-slate-300">
              {newlyFailing.map((c) => (
                <li key={c.company_id}>
                  <span className="font-medium text-white">{c.company_name}</span>: {Array.isArray(c.new_failing_covenants) ? c.new_failing_covenants.join(', ') : c.new_failing_covenants ?? NA}
                  <span className="text-slate-500"> ({count(c.tests_failing_base)} of {count(c.covenant_tests)} tests failing today, {count(c.tests_failing_stressed)} under the scenario)</span>
                </li>
              ))}
            </ul>
          )}

          <p className="mb-2 mt-5 text-xs font-medium text-white">Leverage today and under {label}</p>
          <ResponsiveContainer width="100%" height={Math.max(280, chart.length * 30)}>
            <BarChart data={chart} layout="vertical" margin={{ left: 140, right: 20 }}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis type="number" tickFormatter={(v) => ratio(v)} />
              <YAxis type="category" dataKey="name" width={135} tick={{ fontSize: 10 }} />
              <Tooltip content={({ active, payload, label: name }) => (
                <ChartTooltip active={active} payload={payload as any} label={name} formatter={(v) => ratio(v)} />
              )} />
              <Legend />
              <Bar dataKey="current" name="Leverage today" fill="var(--is-series-2)" radius={[0, 4, 4, 0]} />
              <Bar dataKey="stressed" name={`Leverage under ${label}`} fill={NO_NEW_FAILURE_COLOR} radius={[0, 4, 4, 0]}>
                {chart.map((d, i) => <Cell key={i} fill={d.stressedColor} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <p className="mt-2 text-[11px] text-slate-400">
            <span className="mr-1.5 inline-block h-2 w-2 rounded-full" style={{ backgroundColor: NEW_FAILURE_COLOR }} />
            Red bar: the company has a covenant test that passes today and fails under the scenario.
          </p>
        </div>
      )}
    </div>
  )
}

function Stat({ label, value, sub, tone }: { label: string; value: string; sub: string; tone?: 'red' }) {
  return (
    <div className="rounded-lg border border-white/5 bg-white/[0.02] p-4">
      <p className="text-[10px] font-medium uppercase tracking-wider text-slate-500">{label}</p>
      <p className={`mt-1.5 text-2xl font-bold ${tone === 'red' ? 'text-red-400' : 'text-white'}`}>{value}</p>
      <p className="mt-1 text-[11px] text-slate-400">{sub}</p>
    </div>
  )
}
