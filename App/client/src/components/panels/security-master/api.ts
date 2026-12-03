import { useQuery } from '@tanstack/react-query'

const STALE = 60_000

async function get<T>(url: string): Promise<T> {
  const res = await fetch(url)
  const payload = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(payload.detail ?? payload.error ?? `Request failed (${res.status})`)
  return payload as T
}

const q = <T,>(key: unknown[], path: string, enabled = true) =>
  // eslint-disable-next-line react-hooks/rules-of-hooks
  useQuery<T>({ queryKey: ['security-master', ...key], queryFn: () => get<T>(`/api/security-master/${path}`), staleTime: STALE, enabled })

/** How a field value was arrived at. */
export type FieldStatus = 'AGREED' | 'RESOLVED' | 'REVIEW' | 'SINGLE_SOURCE' | 'DERIVED' | 'NOT_REPORTED' | 'MISSING'
/** Where a value comes from: real public data, a simulated licensed feed, or a calculation in the master. */
export type SourceType = 'PUBLIC' | 'SIM' | 'DERIVED'
export type RecordStatus = 'Active' | 'Needs review' | 'Incomplete setup'

export const FIELD_STATUS: Record<FieldStatus, { label: string; tone: string; what: string }> = {
  AGREED: { label: 'Sources agree', tone: 'text-emerald-400', what: 'Every source that reports the field gives the same value.' },
  RESOLVED: { label: 'Resolved by rule', tone: 'text-sky-300', what: 'The sources differ and the precedence rule picked the value.' },
  REVIEW: { label: 'Needs review', tone: 'text-amber-300', what: 'The rule picked a value, but a data steward should confirm it.' },
  SINGLE_SOURCE: { label: 'One source', tone: 'text-slate-400', what: 'Only one source reports the field.' },
  DERIVED: { label: 'Derived', tone: 'text-slate-400', what: 'Calculated in the master from other fields.' },
  NOT_REPORTED: { label: 'Not reported', tone: 'text-slate-500', what: 'The source has no value for this security.' },
  MISSING: { label: 'Missing', tone: 'text-red-400', what: 'A value is expected and no source supplies it.' },
}

export const RECORD_TONE: Record<RecordStatus, string> = {
  Active: 'text-emerald-400', 'Needs review': 'text-amber-300', 'Incomplete setup': 'text-red-400',
}

export interface Fund {
  fund_ticker: string
  fund_name: string
  period_date: string
  filing_date: string
  accession: string
  net_assets_usd: number
  positions_priced: number
  benchmark: string | null
}

export interface MasterSummary {
  securities: number
  field_values: number
  populated: number
  gaps: number
  fields_to_review: number
  resolved_by_rule: number
  simulated_values: number
  fields_defined: number
  securities_to_review: number
  incomplete_setup: number
  changes_30d: number
  set_up_30d: number
  /** First day of the 30-day window behind changes_30d and set_up_30d. */
  changes_since: string
  last_build_ts: string
  funds: Fund[]
}

export interface SecurityListRow {
  security_id: string
  display_ticker: string
  title: string | null
  issuer_name: string
  cusip: string | null
  isin: string | null
  figi: string | null
  funds: string
  liq_class: string
  currency: string
  asset_class: string | null
  record_status: RecordStatus
  fields_to_review: number
  first_reported: string
  reference_last_changed: string
  nport_value_usd: number
  index_membership: string | null
  issuer_id: string
}

export interface FieldRow {
  field: string
  field_group: string
  label: string
  logic: string
  simulated: boolean
  tracked: boolean
  value: string | null
  source: string
  source_type: SourceType
  status: FieldStatus
  as_of: string | null
  last_changed: string
  note: string | null
}

export interface SourceValue { field: string; source: string; value: string; precedence: number; source_type: 'REAL' | 'SIMULATED' }

export interface ChangeRow {
  security_id?: string
  display_ticker?: string
  funds?: string
  field?: string
  label: string
  old_value: string | null
  new_value: string | null
  changed_on: string
  source: string
  cause: string
  origin: 'SETUP' | 'FILING' | 'RATING_ACTION' | 'BUILD'
  simulated: boolean
}

export const ORIGIN_LABEL: Record<ChangeRow['origin'], string> = {
  SETUP: 'New security', FILING: 'Filing', RATING_ACTION: 'Rating action', BUILD: 'Master build',
}

export interface SecurityRecord {
  header: SecurityListRow & { fund_name: string }
  fields: FieldRow[]
  sources: SourceValue[]
  history: ChangeRow[]
}

export interface Rule {
  attribute: string
  label: string
  precedence: string
  comparison: string
  rationale: string
  simulated: boolean
  agreed: number
  resolved: number
  review: number
  single_source: number
}

export interface Conflict {
  security_id: string
  display_ticker: string
  issuer_name: string
  funds: string
  attribute: string
  label: string
  simulated: boolean
  golden_value: string
  golden_source: string
  status: 'RESOLVED' | 'REVIEW'
  note: string | null
  source_values: string
  nport_value_usd: number
}

export interface DictionaryRow {
  field: string
  field_group: string
  label: string
  logic: string
  tracked: boolean
  simulated: boolean
  securities: number
  populated: number
  gaps: number
  to_review: number
  sources: string
  last_changed: string | null
}

export interface BenchmarkRow {
  index_name: string
  security_id: string
  issuer_name: string
  cusip: string
  display_ticker: string | null
  index_weight_pct: number
  in_book: boolean
  /** How the constituent was matched to a security in the master; null when the master does not hold it. */
  matched_on: string | null
  fund_ticker: string
  fund_weight_pct: number | null
  active_weight_pct: number
  proxy_period: string
  proxy_source: string
}

export const useMasterSummary = () => q<MasterSummary>(['summary'], 'summary')
export const useMasterSecurities = () => q<SecurityListRow[]>(['securities'], 'securities')
export const useSecurityRecord = (id: string | null) => q<SecurityRecord>(['security', id], `securities/${id}`, !!id)
export const useRules = (enabled: boolean) => q<{ rules: Rule[]; conflicts: Conflict[] }>(['rules'], 'rules', enabled)
export const useDictionary = (enabled: boolean) => q<DictionaryRow[]>(['dictionary'], 'dictionary', enabled)
export const useChanges = (enabled: boolean) => q<ChangeRow[]>(['changes'], 'changes', enabled)
export const useBenchmark = (enabled: boolean) => q<BenchmarkRow[]>(['benchmark'], 'benchmark', enabled)

export type IssuerStatus = 'Active' | 'Needs review' | 'No LEI'
export const ISSUER_TONE: Record<IssuerStatus, string> = { Active: 'text-emerald-400', 'Needs review': 'text-amber-300', 'No LEI': 'text-slate-400' }

export interface IssuerRow {
  issuer_id: string
  lei: string | null
  legal_name: string
  name_source: string
  name_filed: string | null
  names_filed: number
  issuer_category: string
  country: string | null
  registration_status: string | null
  entity_status: string | null
  next_renewal: string | null
  ultimate_parent_lei: string | null
  group_id: string
  group_name: string
  group_issuers: number
  parent_reported: boolean
  issuer_rating: string | null
  issue_rating_range: string | null
  rating_split: boolean
  securities: number
  in_default: number
  funds: string
  market_value_usd: number
  pct_of_book: number
  first_reported: string
  review_items: string | null
  record_status: IssuerStatus
  fields_to_review: number
}

export interface IssuerSummary {
  issuers: number
  with_lei: number
  to_review: number
  lei_not_issued: number
  with_parent: number
  in_shared_group: number
  groups: number
  rating_split: number
  fields_defined: number
  field_values: number
}

export interface IssuerRecord {
  header: IssuerRow
  fields: FieldRow[]
  securities: { security_id: string; display_ticker: string; title: string | null; funds: string; asset_class: string | null; coupon: number | null
                maturity_date: string | null; sp_rating: string | null; record_status: RecordStatus; nport_value_usd: number }[]
  exposure: { fund_ticker: string; fund_name: string; securities: number; market_value_usd: number; pct_nav: number; net_assets_usd: number }[]
  group: { issuer_id: string; legal_name: string; lei: string | null; securities: number; market_value_usd: number; record_status: IssuerStatus }[]
  history: Omit<ChangeRow, 'origin'>[]
}

/** A row of the issuer list: the columns of the record the list needs. */
export type IssuerListRow = Pick<IssuerRow, 'issuer_id' | 'lei' | 'legal_name' | 'name_filed' | 'issuer_category' | 'country' | 'registration_status'
  | 'group_id' | 'group_name' | 'group_issuers' | 'securities' | 'funds' | 'market_value_usd' | 'record_status'>
export const useIssuers = (enabled: boolean) => q<{ summary: IssuerSummary; issuers: IssuerListRow[] }>(['issuers'], 'issuers', enabled)
export const useIssuerRecord = (id: string | null) => q<IssuerRecord>(['issuer', id], `issuers/${id}`, !!id)
export const useIssuerDictionary = (enabled: boolean) => q<DictionaryRow[]>(['issuer-dictionary'], 'issuer-dictionary', enabled)
