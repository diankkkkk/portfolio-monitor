import { useEffect, useMemo, useState } from 'react'
import {
  FileText,
  Search,
  Filter,
  Download,
  FolderOpen,
  ExternalLink,
  ChevronDown,
  ChevronRight,
  Loader2,
  ShieldCheck,
  ShieldAlert,
  MessageSquareText,
  BookOpen,
} from 'lucide-react'
import { cn, extractionLabel } from '@/lib/utils'
import { useQuery } from '@tanstack/react-query'
import { databricksLinks as links } from '@/lib/databricksLinks'
import { getDocuments, getDocumentExtractions, getDocumentFileUrl } from '@/lib/api'
import { ResourceRow } from '@/components/shared/ResourceBadge'
import QuarterSelector from '@/components/shared/QuarterSelector'
import { useCovenants, useSelectedQuarter } from '@/hooks/useDataQuery'
import { useAppState } from '@/context/AppStateContext'

/* Types */

interface DocumentInfo {
  company_id: string
  company_name: string
  sector: string
  fund_name: string
  quarter: string
  doc_type: string
  file_name: string
  file_size_bytes: number
  ingestion_timestamp: string
  classification_result: string
  extraction_status: string
  /** Lowest confidence of the rows that cite the document (model-reported for ai_extract, prepared otherwise); null when none. */
  extraction_confidence: number | null
  /** ai_extract = read from the PDF by the pipeline; fixture = generated with the document */
  extraction_method?: string
  confidence_tier: string | null
  processing_stage: string
  kpis_extracted?: number
}

// Each document type returns a different shape, so rows are read as generic records
type ExtractionRow = Record<string, unknown>

/* Helpers */

const flagRank = (f?: 'Breach' | 'Watch') => (f === 'Breach' ? 0 : f === 'Watch' ? 1 : 2)

const DOC_TYPE_ORDER = [
  'Financial Statement',
  'Compliance Certificate',
  'Management Letter',
  'Credit Agreement',
]

/** Folder of each document type inside the quarterly_packages volume. */
const DOC_TYPE_FOLDERS: Record<string, string> = {
  'Financial Statement': 'financial_statements',
  'Compliance Certificate': 'compliance_certificates',
  'Management Letter': 'management_letters',
  'Credit Agreement': 'credit_agreements',
}

const DOC_TYPE_ICONS: Record<string, typeof FileText> = {
  'Financial Statement': FileText,
  'Compliance Certificate': ShieldCheck,
  'Management Letter': MessageSquareText,
  'Credit Agreement': BookOpen,
}

const DOC_TYPE_COLORS: Record<string, string> = {
  'Financial Statement': 'text-blue-400',
  'Compliance Certificate': 'text-emerald-400',
  'Management Letter': 'text-amber-400',
  'Credit Agreement': 'text-purple-400',
}

function formatBytes(bytes: number) {
  if (bytes === 0) return '0 Bytes'
  const k = 1024
  const sizes = ['Bytes', 'KB', 'MB', 'GB']
  const i = Math.floor(Math.log(bytes) / Math.log(k))
  return `${parseFloat((bytes / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`
}

function fmtDollarM(v: unknown): string {
  const n = Number(v)
  if (v == null || isNaN(n)) return 'n/a'
  return `$${n.toFixed(1)}M`
}

function fmtPct(v: unknown): string {
  const n = Number(v)
  if (v == null || isNaN(n)) return 'n/a'
  return `${(n * 100).toFixed(1)}%`
}

/** The prepared confidence is a fixture field generated with the documents: no OCR or model produced it. */
const FIXTURE_NOTE = 'A prepared fixture field generated with the document. No OCR or model produced it.'

function fmtFixtureConfidence(v: unknown): string {
  const n = Number(v)
  return v == null || isNaN(n) ? 'n/a' : `${(n * 100).toFixed(0)}%`
}

function fmtX(v: unknown): string {
  const n = Number(v)
  if (v == null || isNaN(n)) return 'n/a'
  return `${n.toFixed(2)}x`
}

/* Financial Extraction Card */

function FinancialExtractions({ row }: { row: ExtractionRow }) {
  const page = Number(row.page ?? 1)

  const fields = [
    { label: 'Revenue (LTM)', value: fmtDollarM(row.revenue_ltm) },
    { label: 'Revenue (Qtr)', value: fmtDollarM(row.revenue_qtr) },
    { label: 'Revenue Growth QoQ', value: fmtPct(row.revenue_growth_qoq) },
    { label: 'EBITDA (LTM)', value: fmtDollarM(row.ebitda_ltm) },
    { label: 'EBITDA Margin', value: fmtPct(row.ebitda_margin) },
    { label: 'Total Debt', value: fmtDollarM(row.total_debt) },
    { label: 'Net Debt', value: fmtDollarM(row.net_debt) },
    { label: 'Cash', value: fmtDollarM(row.cash) },
    { label: 'Leverage (Debt/EBITDA)', value: fmtX(row.total_debt_ebitda) },
    { label: 'Net Leverage', value: fmtX(row.net_debt_ebitda) },
    { label: 'Interest Coverage', value: fmtX(row.interest_coverage) },
    { label: 'DSCR', value: fmtX(row.dscr) },
    { label: 'Operating Cash Flow', value: fmtDollarM(row.operating_cash_flow) },
    { label: 'Free Cash Flow', value: fmtDollarM(row.free_cash_flow) },
    { label: 'CapEx', value: fmtDollarM(row.capex) },
    { label: 'Top Customer Concentration', value: fmtPct(row.top_customer_concentration_pct) },
  ]

  // Risk flags
  const flags: string[] = []
  if (row.high_leverage_flag) flags.push('High Leverage')
  if (row.low_coverage_flag) flags.push('Low Coverage')
  if (row.low_dscr_flag) flags.push('Low DSCR')
  if (row.concentration_risk_flag) flags.push('Concentration Risk')
  if (row.margin_decline_flag) flags.push('Margin Decline')

  return (
    <div className="space-y-3">
      {/* Source and prepared confidence */}
      <div className="flex items-center justify-between rounded-lg border border-white/5 bg-black/20 p-3">
        <span className="text-xs font-medium text-white" title={FIXTURE_NOTE}>
          Fixture confidence {fmtFixtureConfidence(row.confidence)}
        </span>
        <span className="text-[10px] text-polo-400">Source: p. {page}</span>
      </div>

      {/* Risk flags */}
      {flags.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {flags.map((f) => (
            <span key={f} className="rounded-full border border-red-500/20 bg-red-500/10 px-2 py-0.5 text-[10px] font-medium text-red-400">
              {f}
            </span>
          ))}
        </div>
      )}

      {/* Fields */}
      <div className="space-y-2">
        {fields.map(({ label, value }) => (
          <div key={label} className="group flex items-center justify-between rounded-lg border border-white/5 bg-black/20 px-3 py-2 transition-all hover:border-signal-500/30">
            <span className="text-xs text-polo-300">{label}</span>
            <span className="text-sm font-semibold text-white">{value}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

/* Covenant Extraction Card */

function CovenantExtractions({ rows }: { rows: ExtractionRow[] }) {
  return (
    <div className="space-y-3">
      {rows.map((row, i) => {
        const status = String(row.compliance_status ?? 'Pass')
        const severity = String(row.severity ?? '')
        const isBreach = status === 'Breach'

        return (
          <div
            key={i}
            className={cn(
              'rounded-lg border p-3 transition-all',
              isBreach
                ? 'border-red-500/30 bg-red-500/5'
                : severity === 'WATCH'
                ? 'border-amber-500/30 bg-amber-500/5'
                : 'border-white/5 bg-black/20'
            )}
          >
            <div className="mb-2 flex items-start justify-between">
              <span className="text-xs font-semibold text-white">{String(row.covenant_name)}</span>
              <div className="flex items-center gap-1.5">
                {isBreach ? (
                  <ShieldAlert className="h-3.5 w-3.5 text-red-400" />
                ) : (
                  <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                )}
                <span className={cn('text-[10px] font-bold', isBreach ? 'text-red-400' : 'text-emerald-400')}>
                  {status}
                </span>
              </div>
            </div>

            <div className="grid grid-cols-3 gap-2 text-center">
              <div>
                <div className="text-[10px] text-polo-400">Threshold</div>
                <div className="text-sm font-bold text-white">{fmtX(row.threshold)}</div>
              </div>
              <div>
                <div className="text-[10px] text-polo-400">Tested</div>
                <div className={cn('text-sm font-bold', isBreach ? 'text-red-400' : 'text-white')}>
                  {fmtX(row.tested_value)}
                </div>
              </div>
              <div>
                <div className="text-[10px] text-polo-400">Headroom</div>
                <div className={cn('text-sm font-bold', Number(row.headroom) < 0 ? 'text-red-400' : 'text-emerald-400')}>
                  {fmtX(row.headroom)}
                </div>
              </div>
            </div>

            {/* Severity + cure right badges */}
            <div className="mt-2 flex flex-wrap gap-1.5">
              {Boolean(severity && severity !== 'OK') && (
                <span className={cn(
                  'rounded-full px-2 py-0.5 text-[10px] font-medium',
                  severity === 'CRITICAL' ? 'border border-red-500/20 bg-red-500/10 text-red-400' :
                  severity === 'WARNING' ? 'border border-amber-500/20 bg-amber-500/10 text-amber-400' :
                  'border border-blue-500/20 bg-blue-500/10 text-blue-400'
                )}>
                  {severity}
                </span>
              )}
              {Boolean(row.cure_right_available) && (
                <span className="rounded-full border border-blue-500/20 bg-blue-500/10 px-2 py-0.5 text-[10px] font-medium text-blue-400">
                  Cure: {String(row.cure_right_reference)}
                </span>
              )}
              <span className="rounded-full border border-white/10 bg-white/5 px-2 py-0.5 text-[10px] text-polo-400">
                <span title={extractionLabel(row.extraction_method, row.confidence).title}>{extractionLabel(row.extraction_method, row.confidence).text}</span>
                {row.page != null && <> · p.{String(row.page)}</>}
              </span>
            </div>

            {/* Notes */}
            {Boolean(row.notes) && (
              <p className="mt-2 text-[11px] italic leading-relaxed text-polo-300">
                {String(row.notes)}
              </p>
            )}
          </div>
        )
      })}
    </div>
  )
}

/* Commentary Extraction Card */

function CommentaryExtractions({ rows }: { rows: ExtractionRow[] }) {
  const sentimentColor: Record<string, string> = {
    Positive: 'text-emerald-400 border-emerald-500/20 bg-emerald-500/10',
    Neutral: 'text-blue-400 border-blue-500/20 bg-blue-500/10',
    Negative: 'text-red-400 border-red-500/20 bg-red-500/10',
    Concerning: 'text-amber-400 border-amber-500/20 bg-amber-500/10',
  }

  return (
    <div className="space-y-3">
      {rows.map((row, i) => {
        const sentiment = String(row.sentiment ?? 'Neutral')
        return (
          <div key={i} className="rounded-lg border border-white/5 bg-black/20 p-3 transition-all hover:border-signal-500/30">
            <div className="mb-2 flex items-start justify-between">
              <div className="flex items-center gap-2">
                <MessageSquareText className="h-3.5 w-3.5 text-amber-400" />
                <span className="text-xs font-semibold text-white">{String(row.theme)}</span>
              </div>
              <span className={cn('rounded-full border px-2 py-0.5 text-[10px] font-medium', sentimentColor[sentiment] ?? sentimentColor.Neutral)}>
                {sentiment}
              </span>
            </div>

            {Boolean(row.source_text_excerpt) && (
              <p className="mb-2 text-[11px] italic leading-relaxed text-polo-300">
                "{String(row.source_text_excerpt)}"
              </p>
            )}

            <div className="flex items-center justify-between">
              <span className="text-[10px] text-polo-400">
                {String(row.theme_category ?? '')}
              </span>
              <span className="text-[10px] text-polo-400">
                <span title={FIXTURE_NOTE}>fixture {fmtFixtureConfidence(row.confidence)}</span> · p.{String(row.page)}
              </span>
            </div>
          </div>
        )
      })}
    </div>
  )
}

/* Main Component */

export default function DocumentViewerPanel() {
  const { documentHint, consumeDocumentHint } = useAppState()
  const [selectedQuarter, setSelectedQuarter] = useSelectedQuarter()
  const [selectedDoc, setSelectedDoc] = useState<string | null>(null)
  const [activeTab, setActiveTab] = useState<'extractions' | 'metadata'>('extractions')
  const [collapsedGroups, setCollapsedGroups] = useState<Set<string>>(new Set())

  // Consume a navigation hint from another tab (for example Covenants, View Source)
  useEffect(() => {
    if (documentHint) {
      setSelectedQuarter(documentHint.quarter)
      setSelectedDoc(documentHint.fileName)
      consumeDocumentHint()
    }
  }, [documentHint, consumeDocumentHint])

  const [filterText, setFilterText] = useState('')

  const { data: documents = [], isLoading: docsLoading, error: docsError } = useQuery<DocumentInfo[]>({
    queryKey: ['documents', selectedQuarter],
    queryFn: () => getDocuments(selectedQuarter),
    staleTime: 60_000,
  })

  // Borrowers with a breached or watch test this quarter: their documents are listed first and flagged.
  const { data: covenantRows = [] } = useCovenants(selectedQuarter)
  const flag = useMemo(() => {
    const m = new Map<string, 'Breach' | 'Watch'>()
    for (const r of covenantRows) {
      if (r.status === 'Breach') m.set(r.company_id, 'Breach')
      else if (r.status === 'Pass' && r.severity === 'WATCH' && !m.has(r.company_id)) m.set(r.company_id, 'Watch')
    }
    return m
  }, [covenantRows])

  const filteredDocuments = useMemo(() => {
    const term = filterText.trim().toLowerCase()
    if (!term) return documents
    return documents.filter((doc) =>
      [doc.file_name, doc.company_name, doc.doc_type, doc.sector, doc.fund_name]
        .filter(Boolean)
        .some((value) => value.toLowerCase().includes(term))
    )
  }, [documents, filterText])

  // Group documents by doc_type
  const groupedDocuments = useMemo(() => {
    const groups: Record<string, DocumentInfo[]> = {}
    for (const dt of DOC_TYPE_ORDER) groups[dt] = []
    for (const doc of filteredDocuments) {
      const key = doc.doc_type
      if (!groups[key]) groups[key] = []
      groups[key].push(doc)
    }
    for (const k of Object.keys(groups)) groups[k].sort((a, b) => flagRank(flag.get(a.company_id)) - flagRank(flag.get(b.company_id)) || a.company_name.localeCompare(b.company_name))
    return groups
  }, [filteredDocuments, flag])

  const effectiveSelectedDoc = useMemo(() => {
    if (selectedDoc && filteredDocuments.some((doc) => doc.file_name === selectedDoc)) {
      return selectedDoc
    }
    // Open on the first borrower in breach (its compliance certificate), else the first document listed.
    const certs = groupedDocuments['Compliance Certificate'] ?? []
    const first = certs.find((d) => flag.get(d.company_id) === 'Breach')
      ?? DOC_TYPE_ORDER.map((dt) => groupedDocuments[dt]?.[0]).find(Boolean)
    return first?.file_name ?? filteredDocuments[0]?.file_name ?? null
  }, [filteredDocuments, groupedDocuments, flag, selectedDoc])

  const selectedDocInfo = filteredDocuments.find((d) => d.file_name === effectiveSelectedDoc)

  const { data: extractions = [], isLoading: extractionsLoading, error: extractionsError } = useQuery<ExtractionRow[]>({
    queryKey: ['document-extractions', effectiveSelectedDoc],
    queryFn: () => getDocumentExtractions(effectiveSelectedDoc ?? ''),
    staleTime: 60_000,
    enabled: !!effectiveSelectedDoc,
  })

  // Determine extraction type from the first row
  const extractionType = extractions.length > 0 ? String(extractions[0].extraction_type ?? '') : ''

  const toggleGroup = (dt: string) => {
    setCollapsedGroups((prev) => {
      const next = new Set(prev)
      if (next.has(dt)) next.delete(dt)
      else next.add(dt)
      return next
    })
  }

  return (
    <div className="flex h-full flex-col gap-4 animate-in fade-in duration-500">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold tracking-tight text-white">Documents</h2>
          <p className="mt-1 text-sm text-polo-400">
            Quarterly lender packages: financial statements, compliance certificates and management letters, with the fields read from each.
            {flag.size > 0 && <> Borrowers with a breached or watch covenant this quarter are listed first in each group.</>}
          </p>
        </div>
        <div className="flex items-center gap-3">
          <ResourceRow types={['volume', 'pipeline', 'sql']} />
          <QuarterSelector value={selectedQuarter} onChange={setSelectedQuarter} />
        </div>
      </div>

      <div className="grid flex-1 grid-cols-12 gap-4 min-h-0 overflow-hidden">
        {/* Left: Volume Browser with doc-type groups */}
        <div className="col-span-3 flex min-h-0 flex-col rounded-xl border border-white/10 bg-surface-1">
          <div className="flex shrink-0 items-center justify-between border-b border-white/5 p-4">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
              <FolderOpen className="h-4 w-4 text-signal-400" />
              Documents in the volume
            </h3>
            <span className="rounded border border-white/10 bg-white/5 px-1.5 py-0.5 text-[10px] text-polo-400">
              {filteredDocuments.length} docs
            </span>
          </div>
          <div className="p-2 flex-1 overflow-y-auto">
            <div className="mb-2 px-2">
              <div className="relative">
                <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-polo-400" />
                <input
                  type="text"
                  value={filterText}
                  onChange={(e) => setFilterText(e.target.value)}
                  placeholder="Filter documents..."
                  className="w-full rounded-md border border-white/10 bg-black/20 py-1.5 pl-8 pr-3 text-xs text-white placeholder:text-polo-500 focus:border-signal-500/50 focus:outline-none"
                />
              </div>
            </div>

            {docsLoading ? (
              <div className="flex items-center gap-2 px-4 py-4 text-xs text-polo-400">
                <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading documents...
              </div>
            ) : docsError ? (
              <div className="px-4 py-4 text-xs text-red-400">Failed to load documents</div>
            ) : filteredDocuments.length === 0 ? (
              <div className="px-4 py-4 text-xs text-polo-400">No documents found</div>
            ) : (
              <div className="mt-1 space-y-1">
                {DOC_TYPE_ORDER.map((dt) => {
                  const docs = groupedDocuments[dt]
                  if (!docs || docs.length === 0) return null
                  const collapsed = collapsedGroups.has(dt)
                  const Icon = DOC_TYPE_ICONS[dt] ?? FileText
                  const color = DOC_TYPE_COLORS[dt] ?? 'text-polo-400'

                  return (
                    <div key={dt}>
                      <button
                        onClick={() => toggleGroup(dt)}
                        className="flex w-full items-center gap-1.5 rounded-md px-2 py-1.5 text-xs font-medium text-white hover:bg-white/5"
                      >
                        {collapsed ? (
                          <ChevronRight className="h-3 w-3 text-polo-400" />
                        ) : (
                          <ChevronDown className="h-3 w-3 text-polo-400" />
                        )}
                        <Icon className={cn('h-3.5 w-3.5', color)} />
                        <span>{dt}s</span>
                        <span className="ml-auto rounded-full bg-white/10 px-1.5 py-0.5 text-[10px] text-polo-400">
                          {docs.length}
                        </span>
                      </button>

                      {!collapsed && (
                        <div className="space-y-0.5 pl-6">
                          {docs.map((doc) => (
                            <div
                              key={doc.file_name}
                              onClick={() => setSelectedDoc(doc.file_name)}
                              className={cn(
                                'cursor-pointer rounded-md border px-2 py-1.5 text-xs transition-colors',
                                effectiveSelectedDoc === doc.file_name
                                  ? 'border-signal-500/20 bg-signal-500/10 text-signal-400'
                                  : 'border-transparent text-polo-300 hover:bg-white/5 hover:text-white'
                              )}
                            >
                              <div className="flex items-center gap-2">
                                <FileText className="h-3 w-3 shrink-0" />
                                <span className="truncate">{doc.company_name}</span>
                                {flag.get(doc.company_id) && (
                                  <span className={cn('ml-auto shrink-0 rounded px-1 text-[9px] font-semibold', flag.get(doc.company_id) === 'Breach' ? 'bg-red-500/15 text-red-400' : 'bg-amber-400/15 text-amber-500')}>
                                    {flag.get(doc.company_id)}
                                  </span>
                                )}
                              </div>
                              <div className="mt-0.5 flex items-center gap-2 pl-5 text-[10px] text-polo-500">
                                <span>{doc.quarter}</span>
                                <span>·</span>
                                <span title={extractionLabel(doc.extraction_method, doc.extraction_confidence).title}>{extractionLabel(doc.extraction_method, doc.extraction_confidence).text}</span>
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        </div>

        {/* Center: PDF Viewer */}
        <div className="col-span-6 flex min-h-0 flex-col rounded-xl border border-white/10 bg-surface-1">
          <div className="flex shrink-0 items-center justify-between border-b border-white/5 p-4">
            <div>
              <h3 className="text-sm font-semibold text-white">Source Document</h3>
              <p className="mt-1 text-xs text-polo-400">
                {selectedDocInfo
                  ? `${selectedDocInfo.company_name} · ${selectedDocInfo.doc_type} · ${selectedDocInfo.quarter}`
                  : 'Select a document'}
              </p>
            </div>
            {selectedDocInfo && (
              <a
                href={`${getDocumentFileUrl(selectedDocInfo.file_name, selectedDocInfo.quarter)}&download=true`}
                title="Download the PDF"
                className="rounded-lg p-2 text-polo-400 hover:bg-white/5 hover:text-white"
              >
                <Download className="h-4 w-4" />
              </a>
            )}
          </div>

          <div className="flex min-h-0 flex-1 flex-col overflow-hidden p-4">
            {!selectedDocInfo ? (
              <div className="flex h-full items-center justify-center text-sm text-polo-400">No document selected</div>
            ) : (
              <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-xl border border-white/10 bg-slate-950 shadow-2xl">
                <div className="flex shrink-0 items-center justify-between border-b border-white/10 px-4 py-3 text-xs text-slate-300">
                  <div>
                    <p className="font-semibold text-white">{selectedDocInfo.file_name}</p>
                    <p className="mt-1 text-polo-400">{selectedDocInfo.company_name} · {selectedDocInfo.doc_type}</p>
                  </div>
                  <a
                    href={getDocumentFileUrl(selectedDocInfo.file_name, selectedDocInfo.quarter)}
                    target="_blank"
                    rel="noreferrer"
                    className="flex items-center gap-1 text-signal-400 hover:underline"
                  >
                    Open file <ExternalLink className="h-3 w-3" />
                  </a>
                </div>
                <iframe
                  key={`${selectedDocInfo.quarter}-${selectedDocInfo.file_name}`}
                  src={getDocumentFileUrl(selectedDocInfo.file_name, selectedDocInfo.quarter)}
                  title={selectedDocInfo.file_name}
                  className="min-h-0 flex-1 w-full bg-white"
                />
                <div className="border-t border-white/10 px-4 py-2 text-[11px] text-polo-400">
                  If the PDF does not load, use the <a href={getDocumentFileUrl(selectedDocInfo.file_name, selectedDocInfo.quarter)} target="_blank" rel="noreferrer" className="text-signal-400 hover:underline">direct file link</a> or open the <a href={links.volumeRoot} target="_blank" rel="noreferrer" className="text-signal-400 hover:underline">volume in Catalog Explorer</a>.
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Right: Document Fields / Metadata */}
        <div className="col-span-3 flex min-h-0 flex-col rounded-xl border border-white/10 bg-surface-1">
          <div className="flex shrink-0 items-center gap-1 border-b border-white/5 p-2">
            <button
              onClick={() => setActiveTab('extractions')}
              className={cn(
                'flex-1 rounded-md px-3 py-1.5 text-xs font-medium transition-colors',
                activeTab === 'extractions' ? 'bg-white/10 text-white' : 'text-polo-400 hover:text-white'
              )}
            >
              Document Fields
            </button>
            <button
              onClick={() => setActiveTab('metadata')}
              className={cn(
                'flex-1 rounded-md px-3 py-1.5 text-xs font-medium transition-colors',
                activeTab === 'metadata' ? 'bg-white/10 text-white' : 'text-polo-400 hover:text-white'
              )}
            >
              Metadata
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-4">
            {activeTab === 'extractions' ? (
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wider text-polo-300">
                    {extractionType === 'financial' ? 'Financial KPIs' :
                     extractionType === 'covenant' ? 'Covenant Tests' :
                     extractionType === 'commentary' ? 'Commentary themes' :
                     'Fields'}
                  </span>
                  <span className="rounded border border-signal-500/20 bg-signal-500/10 px-2 py-0.5 text-[10px] text-signal-400">
                    {selectedDocInfo?.extraction_method === 'ai_extract' ? 'AI extracted' : 'Prepared fields'}
                  </span>
                </div>

                {extractionsLoading ? (
                  <div className="flex items-center gap-2 text-xs text-polo-400">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading fields
                  </div>
                ) : extractionsError ? (
                  <div className="rounded-lg border border-red-500/20 bg-red-500/10 p-3 text-xs text-red-300">
                    The fields for this document could not be loaded.
                  </div>
                ) : extractions.length === 0 ? (
                  <div className="rounded-lg border border-white/5 bg-black/20 p-3 text-xs text-polo-400">
                    {selectedDocInfo?.doc_type === 'Credit Agreement'
                      ? 'Credit agreements are reference documents. Covenant tests are shown on each compliance certificate.'
                      : 'No prepared fields cite this document.'}
                  </div>
                ) : extractionType === 'financial' ? (
                  <FinancialExtractions row={extractions[0]} />
                ) : extractionType === 'covenant' ? (
                  <CovenantExtractions rows={extractions} />
                ) : extractionType === 'commentary' ? (
                  <CommentaryExtractions rows={extractions} />
                ) : (
                  <div className="rounded-lg border border-white/5 bg-black/20 p-3 text-xs text-polo-400">
                    No field view for this document type.
                  </div>
                )}
              </div>
            ) : selectedDocInfo ? (
              <div className="space-y-4">
                <div className="space-y-1">
                  <span className="text-[10px] font-semibold uppercase tracking-wider text-polo-400">UC Volume Path</span>
                  <a href={links.volumeRoot} target="_blank" rel="noreferrer" title="Open the volume in Catalog Explorer"
                    className="block break-all rounded border border-white/5 bg-black/20 p-2 font-mono text-xs text-white hover:border-signal-500/30">
                    {[links.volumePath, DOC_TYPE_FOLDERS[selectedDocInfo.doc_type], selectedDocInfo.file_name].filter(Boolean).join('/')}
                  </a>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1">
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-polo-400">File Size</span>
                    <p className="text-xs text-white">{formatBytes(selectedDocInfo.file_size_bytes)}</p>
                  </div>
                  <div className="space-y-1">
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-polo-400">Received</span>
                    <p className="text-xs text-white">{new Date(selectedDocInfo.ingestion_timestamp).toLocaleDateString()}</p>
                  </div>
                  <div className="space-y-1">
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-polo-400">Document Type</span>
                    <p className="text-xs text-white">{selectedDocInfo.doc_type}</p>
                  </div>
                  <div className="space-y-1">
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-polo-400">Pipeline</span>
                    <a href={links.pipeline} target="_blank" rel="noreferrer" className="flex items-center gap-1 text-xs text-signal-400 hover:underline">
                      Lakeflow pipeline <ExternalLink className="h-3 w-3" />
                    </a>
                  </div>
                </div>
                <div className="space-y-2 rounded-lg border border-white/5 bg-black/20 p-3">
                  {selectedDocInfo.extraction_method === 'ai_extract' ? (
                    <>
                      <p className="text-[10px] font-semibold uppercase tracking-wider text-polo-400">AI extracted fields</p>
                      <p className="text-[11px] leading-relaxed text-polo-400">
                        Read from this PDF by the pipeline with ai_parse_document and ai_extract. The pipeline reruns each covenant test from the extracted threshold and ratio. The document confidence is the lowest field confidence the model reported.
                      </p>
                    </>
                  ) : (
                    <>
                      <p className="text-[10px] font-semibold uppercase tracking-wider text-polo-400">Prepared fixture fields</p>
                      <p className="text-[11px] leading-relaxed text-polo-400">
                        Generated with the documents so the figures tie out to the PDFs. No OCR or model produced them. The document confidence is the lowest of its field values.
                      </p>
                    </>
                  )}
                  <div className="grid grid-cols-2 gap-3 pt-1">
                    <div className="space-y-1">
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-polo-400">Confidence</span>
                      <p className="text-xs text-white">{fmtFixtureConfidence(selectedDocInfo.extraction_confidence)}</p>
                    </div>
                    <div className="space-y-1">
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-polo-400">Review Stage</span>
                      <p className="text-xs text-white">{selectedDocInfo.processing_stage}</p>
                    </div>
                    <div className="space-y-1">
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-polo-400">Fields</span>
                      <p className="text-xs text-white">{selectedDocInfo.kpis_extracted ?? 'n/a'}</p>
                    </div>
                  </div>
                </div>
              </div>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  )
}
