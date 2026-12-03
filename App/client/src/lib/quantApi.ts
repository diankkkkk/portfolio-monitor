import { useQuery } from '@tanstack/react-query'

/** Query keys, exported so the job runner can invalidate them after a successful run. */
export const STRESS_QUERY_KEY = 'quant-stress'
export const MODEL_CARD_QUERY_KEY = 'quant-model-card'

const STALE_TIME = 60_000

/** Quarter fields may arrive as an array, as delimited text, or as a plain count. */
export type QuarterList = string | string[] | number | null

export interface ModelCard {
  model_name: string | null
  model_version: string | number | null
  algorithm: string | null
  mlflow_run_id: string | null
  mlflow_experiment_id: string | null
  trained_at: string | null
  label_definition: string | null
  validation_method: string | null
  training_quarters: string | null
  out_of_sample_quarters: string | null
  test_quarters: string | null
  flag_threshold: number | null
  baseline_rule: string | null
  labelled_rows: number | null
  labelled_positives: number | null
  n_features: number | null
  test_rows: number | null
  test_positives: number | null
  test_onsets: number | null
  test_onsets_flagged: number | null
  /** How concentrated the positive labels are: distinct borrowers, and how many come from the single largest. */
  positive_borrowers?: number | null
  positives_from_largest_borrower?: number | null
  test_quarter_count?: number | null
  test_positive_borrowers?: number | null
  test_positives_from_largest_borrower?: number | null
  test_auc: number | null
  test_average_precision: number | null
  test_precision: number | null
  test_recall: number | null
  baseline_precision: number | null
  baseline_recall: number | null
}

export interface FeatureRow {
  model_version: string | number | null
  feature: string
  coefficient: number | null
  mean_abs_contribution: number | null
  importance_rank: number | null
}

export interface ModelCardResponse {
  metrics: ModelCard | null
  features: FeatureRow[]
}

export interface StressScenario {
  scenario: string
  scenario_label: string
  ebitda_shock_pct: number | null
}

export interface StressSummary {
  quarter: string
  scenario: string
  scenario_label: string | null
  ebitda_shock_pct: number | null
  total_companies: number | null
  red_count: number | null
  yellow_count: number | null
  green_count: number | null
  avg_risk_score: number | null
  highest_risk_company: string | null
  highest_risk_score: number | null
  hhi_index: number | null
  hhi_basis: string | null
  portfolio_median_leverage: number | null
  stress_new_breaches: number | null
  stress_breach_companies: string | null
  stress_tests_failing_base: number | null
  stress_tests_failing_stressed: number | null
  stress_companies_with_new_failures: number | null
  prev_quarter: string | null
  qoq_band_changes: number | null
}

export interface StressRow {
  company_id: string
  company_name: string
  sector: string | null
  leverage: number | null
  stressed_leverage: number | null
  interest_coverage: number | null
  stressed_interest_coverage: number | null
  dscr: number | null
  stressed_dscr: number | null
  covenant_tests: number | null
  tests_failing_base: number | null
  tests_failing_stressed: number | null
  new_failures: number | null
  new_failing_covenants: string | string[] | null
}

export interface StressResponse {
  quarter: string
  scenario: string
  scenarios: StressScenario[]
  summary: StressSummary | null
  companies: StressRow[]
}

export const DEFAULT_SCENARIO = 'EBITDA_DOWN_10'

/** Used only when the stress response carries no scenario list. */
export const FALLBACK_SCENARIOS: StressScenario[] = [
  { scenario: 'EBITDA_DOWN_5', scenario_label: 'EBITDA down 5%', ebitda_shock_pct: null },
  { scenario: 'EBITDA_DOWN_10', scenario_label: 'EBITDA down 10%', ebitda_shock_pct: null },
  { scenario: 'EBITDA_DOWN_20', scenario_label: 'EBITDA down 20%', ebitda_shock_pct: null },
]

/** Reads the FastAPI `detail` field, which is a string or a list of validation errors. */
export function errorDetail(payload: unknown, fallback: string): string {
  if (payload && typeof payload === 'object') {
    const { detail, error } = payload as { detail?: unknown; error?: unknown }
    if (typeof detail === 'string' && detail) return detail
    if (Array.isArray(detail)) {
      const messages = detail.map((d) => (d && typeof d === 'object' ? (d as { msg?: unknown }).msg : d)).filter(Boolean)
      if (messages.length > 0) return messages.join('; ')
    }
    if (typeof error === 'string' && error) return error
  }
  return fallback
}

async function fetchJson<T>(url: string): Promise<T> {
  const res = await fetch(url)
  const isJson = (res.headers.get('content-type') ?? '').includes('application/json')
  const payload: unknown = isJson ? await res.json() : await res.text()
  if (!res.ok) throw new Error(errorDetail(payload, `API error: ${res.status}`))
  return payload as T
}

export function useModelCard() {
  return useQuery<ModelCardResponse>({
    queryKey: [MODEL_CARD_QUERY_KEY],
    queryFn: () => fetchJson('/api/quant/model-card'),
    staleTime: STALE_TIME,
  })
}

export function useStress(quarter: string, scenario: string) {
  return useQuery<StressResponse>({
    queryKey: [STRESS_QUERY_KEY, quarter, scenario],
    queryFn: () =>
      fetchJson(`/api/quant/stress?quarter=${encodeURIComponent(quarter)}&scenario=${encodeURIComponent(scenario)}`),
    staleTime: STALE_TIME,
    // Keep the previous scenario's results on screen while the next one loads, but never across quarters.
    placeholderData: (previous, previousQuery) => (previousQuery?.queryKey[1] === quarter ? previous : undefined),
  })
}
