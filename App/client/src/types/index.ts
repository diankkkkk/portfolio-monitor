export type ViewId = 'dashboard' | 'exposure' | 'covenants' | 'credit-risk' | 'vendor-feeds' | 'security-master' | 'documents' | 'agent' | 'agent-architecture' | 'platform'

export interface ScorecardRow {
  company_id: string
  company_name: string
  sector: string
  fund_name: string
  quarter: string
  risk_score: number
  overall_status: string
  covenant_status: string
  revenue_ltm: number
  ebitda_ltm: number
  ebitda_margin: number
  leverage: number
  interest_coverage: number
  dscr: number
  min_covenant_headroom: number
  mgmt_sentiment: string
  confidence_tier: string
  /** Result of each covenant test for the quarter: Breach, Watch (under 10 percent headroom) or Pass. */
  leverage_test?: CovenantTestResult | null
  coverage_test?: CovenantTestResult | null
  dscr_test?: CovenantTestResult | null
}

export type CovenantTestResult = 'Breach' | 'Watch' | 'Pass'

/** Portfolio KPIs from the governed metric views portfolio_metrics and fund_metrics. Amounts are USD millions. */
export interface PortfolioMetrics {
  quarter: string
  companies?: number
  revenue_ltm_usd_m?: number
  ebitda_ltm_usd_m?: number
  total_debt_usd_m?: number
  portfolio_leverage?: number
  portfolio_interest_coverage?: number
  companies_action_required?: number
  /** Status Watch: no breached test and at least one passing test under 10 percent headroom. */
  companies_watch_no_breach?: number
  companies_on_track?: number
  fund_as_of_date?: string
  fund_funds?: number
  total_nav_usd_m?: number
  pe_market_value_usd_m?: number
  pe_cost_basis_usd_m?: number
  pe_moic?: number
}

export interface KpiRow {
  company_id: string
  company_name?: string
  quarter: string
  revenue: number
  ebitda: number
  leverage: number
  dscr: number
  interest_coverage: number
  ebitda_margin: number
  free_cash_flow?: number
  top_customer_concentration_pct?: number
  ebitda_vs_underwriting_pct?: number
  status?: string
}

export interface DataFreshness {
  latest_quarter: string | null
  company_count: number
}

export interface CovenantRow {
  company_id: string
  company_name: string
  quarter: string
  covenant_name: string
  covenant_type: string
  covenant_direction: string
  threshold: number
  actual_value: number
  headroom: number
  headroom_pct: number
  status: string
  severity: string
  headroom_category: string
  cure_right_available: boolean
  source_document?: string
  extraction_confidence?: number
  /** ai_extract = read from the PDF by the pipeline; fixture = generated with the document */
  extraction_method?: string
  cure_right_reference?: string
  notes?: string
  headroom_qoq?: number
}

export interface CovenantSummary {
  quarter: string
  covenant_tests?: number
  breached_tests?: number
  critical_breaches?: number
  watch_tests?: number
  passing_tests?: number
  companies_tested?: number
  companies_in_breach?: number
  /** Companies whose status is Watch (no breach, a passing test under 10 percent headroom). */
  companies_on_watch?: number
  breached_company_ids?: string[]
}

export interface FundPerformance {
  fund_id: string
  fund_name?: string
  /** As-of date of the State Street ABOR snapshot. */
  quarter: string
  /** Net asset value in USD. */
  nav: number
  moic: number
  num_positions?: number
  num_pe_holdings?: number
  pe_market_value?: number
  pe_cost_basis?: number
}

export interface Commentary {
  company_id: string
  company_name?: string
  quarter: string
  theme: string
  sentiment: string
  summary: string
  theme_category?: string
  sentiment_score?: number
}

export interface Prediction {
  company_id: string
  company_name: string
  quarter: string
  risk_probability: number
  risk_band: string
  risk_rank: number
  prediction_date: string
  sector: string
  fund_name: string
  model_version?: number
  /** True when the quarter had a known outcome and so was available to training. */
  in_training_sample?: boolean
}

export type PersonaId = 'app' | 'me'

export interface GovernedClientAccount {
  client_id: string
  client_name: string
  client_type: string
  advisor_id: string
  advisor_name: string
  strategy: string
  status: string
  ssn: string | null
  tax_id: string | null
  aum: number | null
  commitment_amount: number | null
}

export interface GovernedAccountsResult {
  persona: PersonaId
  sql: string
  principal: string | null
  visible_rows: number
  rows: GovernedClientAccount[]
  error?: string
}

export interface PersonaCount {
  principal: string | null
  visible_rows: number | null
  spotlight: { client_name: string; ssn: string | null; tax_id: string | null; aum: number | null } | null
  error?: string
}

export interface PersonaComparison {
  client_id: string
  identities: Partial<Record<PersonaId, PersonaCount>>
}

export interface PersonaEntitlement {
  principal: string
  persona: string
  role_title: string
  id_access: 'full' | 'last4' | 'none'
  name_access: 'clear' | 'pseudonym'
  financial_access: 'exact' | 'banded'
  /** Comma-separated advisor ids; null = all clients. */
  advisor_scope: string | null
}

export interface PolicyState {
  known: boolean
  active: string[]
  expected: string[]
  error?: string
}

/** One demo asset with the labels its Unity Catalog tags give it. A null label means the tag is not set. */
export interface CatalogAsset {
  object: 'table' | 'volume' | 'function'
  schema_name: string
  name: string
  /** MANAGED, MATERIALIZED_VIEW, STREAMING_TABLE, METRIC_VIEW, VIEW, VOLUME, FUNCTION or MODEL. */
  kind: string
  comment: string | null
  domain: string | null
  product: string | null
  owner: string | null
  source: string | null
  /** Value of system.certification_status; null = uncertified. */
  status: 'certified' | 'deprecated' | null
}

export interface CatalogColumnTag {
  schema_name: string
  table_name: string
  column_name: string
  tag_name: string
  tag_value: string
}

/** The tag an ABAC policy matches and what the policy does to a column or row that carries it. */
export interface PolicyRule {
  policy: string
  tag_name: string
  tag_value: string
  kind: 'Column mask' | 'Row filter'
  effect: string
}

export interface GovernanceCatalog {
  catalog: string
  /** Page label -> Unity Catalog tag key. */
  tag_keys: Record<'domain' | 'product' | 'owner' | 'source' | 'status', string>
  assets: CatalogAsset[]
  column_tags: CatalogColumnTag[]
  policy_rules: PolicyRule[]
}

/** gold.portfolio_companies: what the business does, who controls it, deal terms and latest headcount. */
export interface CompanyProfile {
  company_id: string
  company_name: string
  description: string | null
  sector: string | null
  sub_sector: string | null
  country: string | null
  legal_name: string | null
  lei: string | null
  sponsor_name: string | null
  fund_name: string | null
  entry_date: string | null
  entry_ev: number | null
  equity_invested: number | null
  deal_source: string | null
  deal_team_lead: string | null
  years_held: number | null
  latest_headcount: number | null
}

export interface ToolEvent {
  id?: string
  tool: string
  status: 'calling' | 'done' | 'failed'
  args?: Record<string, unknown>
  result_preview?: string
}

export interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
  /** A question in a reopened conversation whose text Genie One did not return to the app. */
  unavailable?: boolean
  /** Stand-in for an answer Genie One had not finished when the conversation was read back. */
  unfinished?: boolean
  toolEvents?: ToolEvent[]
}

// ── Total credit exposure ───────────────────────────────────
export interface ExposureLimit { scope: string; rule_id: string; description: string; limit_usd_m: number; warning_pct: number }
export interface ExposureSummary {
  as_of_date: string
  as_of_dates: string[]
  funded: number
  undrawn: number
  public: number
  private: number
  borrowers: number
  borrowers_in_both_books: number
  recon_breaks: number
  recon_break_usd_m: number
  recon_breaks_open: number
  limits: Record<string, ExposureLimit>
  match_reviews_total: number
  match_reviews_open: number
}
export interface BorrowerExposure {
  entity_id: string
  borrower_name: string
  legal_name: string
  entity_type: string
  sector: string
  sponsor_name: string | null
  public_usd_m: number | null
  private_usd_m: number | null
  funded_usd_m: number
  undrawn_usd_m: number
  positions: number
  recon_issues: number
  recon_open: number
  limit_usd_m: number
  warning_pct: number
}
export interface SponsorExposure {
  sponsor_name: string
  funded_usd_m: number
  undrawn_usd_m: number
  public_usd_m: number | null
  private_usd_m: number | null
  borrowers: number
  borrower_names: string
  limit_usd_m: number
  warning_pct: number
}
export interface ExposurePosition {
  book: string
  account_name: string
  instrument_type: string
  seniority: string
  coupon_desc: string
  maturity_date: string
  ref: string
  match_method: string
  match_confidence: number
  funded_exposure_usd_m: number
  undrawn_usd_m: number
  ibor_funded_usd_m: number | null
  admin_funded_usd_m: number | null
  recon_status: string
  recon_break_usd_m: number
  admin_delivered_at: string | null
  admin_restated: boolean
}
export interface EntityResolutionRow {
  source_system: string
  source_name: string
  source_lei: string | null
  source_cusip6: string | null
  match_method: string
  match_confidence: number
  match_evidence: string | null
  similar_not_linked: string | null
  review_status?: string | null
  reviewer?: string | null
  decided_at?: string | null
}
export interface MatchReviewRow extends EntityResolutionRow {
  source_ref: string
  entity_id: string
  resolved_legal_name: string | null
  review_status: string
  review_reason: string
  decision_id: string | null
  decision_note: string | null
}
export interface BorrowerDetail {
  as_of_date: string
  entity: { entity_id: string; legal_name: string; short_name: string; entity_type: string; lei: string; cusip6: string | null; sector: string; pm_company_id: string | null } | null
  positions: ExposurePosition[]
  resolution: EntityResolutionRow[]
  sponsor_history: { sponsor_name: string; valid_from: string; valid_to: string | null; ownership_pct: number }[]
  amendments: { amendment_name: string; executed_date: string; effective_for_periods_from: string; covenant_name: string; old_threshold: number; new_threshold: number; summary: string }[]
}
export interface ReconBreak {
  facility_id: string
  borrower_name: string
  sponsor_name: string | null
  account_name: string
  instrument_type: string
  ibor_funded_usd_m: number | null
  admin_funded_usd_m: number
  recon_break_usd_m: number
  recon_status: string
  admin_delivered_at: string
  break_id: string | null
  opened_at: string
  assigned_to: string | null
  review_status: string
  resolved_at: string | null
  resolution_note: string | null
  age_days: number
}
export interface ExposureReport {
  report_id: string
  report_name: string
  audience: string
  as_of_date: string
  published_at: string
  published_by: string
  public_mv_usd_m: number
  private_funded_usd_m: number
  private_undrawn_usd_m: number
  total_funded_usd_m: number
  stale_facilities: number
}
export interface ExposureTotals { total_funded_usd_m: number; private_funded_usd_m: number; public_mv_usd_m: number; private_undrawn_usd_m: number; stale_facilities: number }
export interface ExposureChange {
  facility_id: string
  borrower_name: string
  instrument_type: string
  account_name: string
  then_funded_usd_m: number | null
  now_funded_usd_m: number
  change_usd_m: number
  then_business_date: string | null
  now_business_date: string
  then_delivered_at: string | null
  now_delivered_at: string
  now_version: number
  reason: string
  restatement_reason: string | null
}
export interface ReproduceResult {
  as_of_date: string
  known_at: string
  now: string
  sql: string
  then: ExposureTotals
  current: ExposureTotals
  changes: ExposureChange[]
  report?: ExposureReport
  matches_published?: boolean
}
