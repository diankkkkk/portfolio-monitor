import { useState } from 'react'
import { keepPreviousData, useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import type {
  ScorecardRow,
  KpiRow,
  CovenantRow,
  CovenantSummary,
  FundPerformance,
  Commentary,
  Prediction,
  GovernedAccountsResult,
  PersonaComparison,
  PersonaId,
  PolicyState,
  PersonaEntitlement,
  DataFreshness,
  ExposureSummary,
  BorrowerExposure,
  SponsorExposure,
  BorrowerDetail,
  ReconBreak,
  MatchReviewRow,
  ExposureReport,
  ReproduceResult,
  PortfolioMetrics,
  GovernanceCatalog,
  CompanyProfile,
} from '@/types'

const STALE_TIME = 60_000

function logQueryFailure(url: string, payload: unknown, status: number) {
  console.error('[ironshore-ui] query failed', { url, status, payload })
}

function logQuerySuccess(url: string, payload: unknown) {
  const summary = Array.isArray(payload)
    ? { kind: 'array', length: payload.length }
    : { kind: typeof payload }
  console.info('[ironshore-ui] query ok', { url, ...summary })
}

async function fetchJson<T>(url: string): Promise<T> {
  const res = await fetch(url)
  const contentType = res.headers.get('content-type') ?? ''
  const isJson = contentType.includes('application/json')
  const payload = isJson ? await res.json() : await res.text()
  if (!res.ok) {
    logQueryFailure(url, payload, res.status)
    const message = typeof payload === 'object' && payload?.detail
      ? payload.detail
      : `API error: ${res.status}`
    throw new Error(message)
  }
  logQuerySuccess(url, payload)
  return payload as T
}

export function useScorecard(quarter?: string) {
  const params = quarter ? `?quarter=${encodeURIComponent(quarter)}` : ''
  return useQuery<ScorecardRow[]>({
    queryKey: ['scorecard', quarter],
    queryFn: () => fetchJson(`/api/portfolio/scorecard${params}`),
    staleTime: STALE_TIME,
  })
}

/** Portfolio KPIs from the governed metric views (portfolio_metrics, fund_metrics). */
export function usePortfolioMetrics(quarter?: string) {
  const params = quarter ? `?quarter=${encodeURIComponent(quarter)}` : ''
  return useQuery<PortfolioMetrics>({
    queryKey: ['portfolio-metrics', quarter],
    queryFn: () => fetchJson(`/api/portfolio/portfolio-metrics${params}`),
    staleTime: STALE_TIME,
  })
}

/**
 * Quarter shown on a page: the user's pick, otherwise the latest quarter in the gold tables.
 * Empty until the latest quarter is known; the endpoints treat an empty quarter as "latest".
 */
export function useSelectedQuarter(): [string, (quarter: string) => void] {
  const { data: freshness } = useDataFreshness()
  const [picked, setPicked] = useState<string | null>(null)
  return [picked ?? freshness?.latest_quarter ?? '', setPicked]
}

/** Company profiles (business, sponsor, legal entity, deal terms) keyed by the caller on company_id. */
export function useCompanyProfiles() {
  return useQuery<CompanyProfile[]>({
    queryKey: ['company-profiles'],
    queryFn: () => fetchJson('/api/portfolio/companies'),
    staleTime: STALE_TIME * 5,
  })
}

export function useKpis(quarter?: string) {
  const params = quarter ? `?quarter=${encodeURIComponent(quarter)}` : ''
  return useQuery<KpiRow[]>({
    queryKey: ['kpis', quarter],
    queryFn: () => fetchJson(`/api/portfolio/kpis${params}`),
    staleTime: STALE_TIME,
  })
}

export function useKpiTrends(companyId?: string) {
  const params = companyId ? `?company_id=${encodeURIComponent(companyId)}` : ''
  return useQuery<KpiRow[]>({
    queryKey: ['kpi-trends', companyId],
    queryFn: () => fetchJson(`/api/portfolio/kpi-trends${params}`),
    staleTime: STALE_TIME,
  })
}

export function useCovenants(quarter?: string) {
  const params = quarter ? `?quarter=${encodeURIComponent(quarter)}` : ''
  return useQuery<CovenantRow[]>({
    queryKey: ['covenants', quarter],
    queryFn: () => fetchJson(`/api/portfolio/covenants${params}`),
    staleTime: STALE_TIME,
  })
}

export function useCovenantSummary(quarter?: string) {
  const params = quarter ? `?quarter=${encodeURIComponent(quarter)}` : ''
  return useQuery<CovenantSummary>({
    queryKey: ['covenant-summary', quarter],
    queryFn: () => fetchJson(`/api/portfolio/covenant-summary${params}`),
    staleTime: STALE_TIME,
  })
}

export function useCovenantHistory(companyId: string) {
  return useQuery<CovenantRow[]>({
    queryKey: ['covenant-history', companyId],
    queryFn: () => fetchJson(`/api/portfolio/covenant-history?company_id=${encodeURIComponent(companyId)}`),
    staleTime: STALE_TIME,
    enabled: !!companyId,
  })
}

export function useFundPerformance() {
  return useQuery<FundPerformance[]>({
    queryKey: ['fund-performance'],
    queryFn: () => fetchJson('/api/portfolio/fund-performance'),
    staleTime: STALE_TIME,
  })
}

export function useCommentary(quarter?: string) {
  const params = quarter ? `?quarter=${encodeURIComponent(quarter)}` : ''
  return useQuery<Commentary[]>({
    queryKey: ['commentary', quarter],
    queryFn: () => fetchJson(`/api/portfolio/commentary${params}`),
    staleTime: STALE_TIME,
  })
}

export function usePredictions(quarter?: string) {
  const params = quarter ? `?quarter=${encodeURIComponent(quarter)}` : ''
  return useQuery<Prediction[]>({
    queryKey: ['predictions', quarter],
    queryFn: () => fetchJson(`/api/portfolio/predictions${params}`),
    staleTime: STALE_TIME,
  })
}

export function useDataFreshness() {
  return useQuery<DataFreshness>({
    queryKey: ['data-freshness'],
    queryFn: () => fetchJson('/api/portfolio/data-freshness'),
    staleTime: STALE_TIME * 5,
  })
}

export function useGovernedAccounts(persona: PersonaId) {
  return useQuery<GovernedAccountsResult>({
    queryKey: ['governed-accounts', persona],
    queryFn: () => fetchJson(`/api/governance/client-accounts?persona=${persona}`),
    staleTime: STALE_TIME,
  })
}

export function usePersonaCounts() {
  return useQuery<PersonaComparison>({
    queryKey: ['governed-accounts', 'compare'],
    queryFn: () => fetchJson('/api/governance/compare'),
    staleTime: STALE_TIME,
  })
}

export function useEntitlements() {
  return useQuery<PersonaEntitlement[]>({
    queryKey: ['persona-entitlements'],
    queryFn: () => fetchJson('/api/governance/entitlements'),
    staleTime: STALE_TIME * 5,
  })
}

/** Demo assets with domain, product, owner, source and lifecycle status from their Unity Catalog tags. */
export function useGovernanceCatalog() {
  return useQuery<GovernanceCatalog>({
    queryKey: ['governance-catalog'],
    queryFn: () => fetchJson('/api/governance/catalog'),
    staleTime: STALE_TIME,
  })
}

export function usePolicyState() {
  return useQuery<PolicyState>({
    queryKey: ['governance-policies'],
    queryFn: () => fetchJson('/api/governance/policies'),
    staleTime: STALE_TIME,
  })
}

export function useSetPolicies() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (action: 'apply' | 'remove') => {
      const res = await fetch(`/api/governance/policies/${action}`, { method: 'POST' })
      const body = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(body.detail || body.error || `Failed to ${action} the column masks and row filter (HTTP ${res.status})`)
      return body as PolicyState
    },
    onSuccess: (state) => {
      queryClient.setQueryData(['governance-policies'], state)
      queryClient.invalidateQueries({ queryKey: ['governed-accounts'] })
    },
  })
}

// ── Total credit exposure ───────────────────────────────────
const asOfQs = (asOf?: string) => (asOf ? `?as_of=${encodeURIComponent(asOf)}` : '')

export function useExposureSummary(asOf?: string) {
  return useQuery<ExposureSummary>({ queryKey: ['exposure-summary', asOf], queryFn: () => fetchJson(`/api/exposure/summary${asOfQs(asOf)}`), staleTime: STALE_TIME, placeholderData: keepPreviousData })
}
export function useBorrowerExposure(asOf?: string) {
  return useQuery<BorrowerExposure[]>({ queryKey: ['exposure-borrowers', asOf], queryFn: () => fetchJson(`/api/exposure/borrowers${asOfQs(asOf)}`), staleTime: STALE_TIME })
}
export function useSponsorExposure(asOf?: string) {
  return useQuery<SponsorExposure[]>({ queryKey: ['exposure-sponsors', asOf], queryFn: () => fetchJson(`/api/exposure/sponsors${asOfQs(asOf)}`), staleTime: STALE_TIME })
}
export function useBorrowerDetail(entityId: string | null, asOf?: string) {
  return useQuery<BorrowerDetail>({
    queryKey: ['exposure-borrower', entityId, asOf],
    queryFn: () => fetchJson(`/api/exposure/borrowers/${encodeURIComponent(entityId ?? '')}${asOfQs(asOf)}`),
    enabled: !!entityId,
    staleTime: STALE_TIME,
  })
}
export function useReconBreaks(asOf?: string) {
  return useQuery<ReconBreak[]>({ queryKey: ['exposure-breaks', asOf], queryFn: () => fetchJson(`/api/exposure/recon-breaks${asOfQs(asOf)}`), staleTime: STALE_TIME })
}
export function useMatchReview() {
  return useQuery<MatchReviewRow[]>({ queryKey: ['exposure-match-review'], queryFn: () => fetchJson('/api/exposure/match-review'), staleTime: STALE_TIME })
}
export function useExposureReports() {
  return useQuery<ExposureReport[]>({ queryKey: ['exposure-reports'], queryFn: () => fetchJson('/api/exposure/reports'), staleTime: STALE_TIME })
}
export function useReproduceReport(reportId: string | null) {
  return useQuery<ReproduceResult>({
    queryKey: ['exposure-reproduce', reportId],
    queryFn: () => fetchJson(`/api/exposure/reports/${encodeURIComponent(reportId ?? '')}/reproduce`),
    enabled: !!reportId,
    staleTime: STALE_TIME,
  })
}
export function useAsKnown(asOf: string | undefined, knownAt: string | null) {
  return useQuery<ReproduceResult>({
    queryKey: ['exposure-as-known', asOf, knownAt],
    queryFn: () => fetchJson(`/api/exposure/as-known?as_of=${encodeURIComponent(asOf ?? '')}&known_at=${encodeURIComponent(knownAt ?? '')}`),
    enabled: !!asOf && !!knownAt,
    staleTime: STALE_TIME,
  })
}
