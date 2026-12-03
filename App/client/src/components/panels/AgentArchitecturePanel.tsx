import {
  AppWindow, ArrowRight, Bot, BrainCircuit, Briefcase, Building2, Cloud, Cpu, Database, EyeOff,
  FileText, FolderOpen, GitMerge, Globe, KeyRound, Landmark, Layers, LayoutDashboard, LineChart,
  Lock, MessageSquare, Network, Server, Share2, ShieldCheck, Sparkles, Table2, Users, Workflow, Zap,
} from 'lucide-react'
import { ResourceRow } from '@/components/shared/ResourceBadge'
import { databricksLinks as links, liveStreamDeployed, runtimeConfig } from '@/lib/databricksLinks'

/*
  Platform board: Systems of record -> Databricks Data Intelligence Platform (Z shape: Ingest
  arm, Applications / Agents and AI / Unified governance, Medallion, Open infrastructure, Serve
  arm) -> Consumers, with Cloud services underneath.
  Tiles carry the demo's real asset names. "live" = the asset exists in this workspace, otherwise
  the tile is target state only (dashed, no link). A live tile with "demo" set is a synthetic feed
  standing in for the named system and carries a visible marker. Numbered tiles are the path one
  Genie One question takes.
*/

interface Tile {
  name: string
  sub?: string
  icon: typeof Bot
  live: boolean
  href?: string
  step?: number
  /** Synthetic demo asset standing in for this system. Shows the "Synthetic feed" marker. */
  demo?: string
}

const caps = () => runtimeConfig.capabilities ?? {}
const catalog = () => runtimeConfig.catalog ?? 'bank_pmt'
const t = (name: string, sub: string, icon: typeof Bot, live: boolean, href?: string, step?: number, demo?: string): Tile =>
  ({ name, sub, icon, live, href, step, demo })

/* ---------- content ---------- */

/* Every live tile here is a synthetic feed named after the system, so each one sets "demo". */
const sources = () => [
  { group: 'Trading', tiles: [t('Charles River OMS', 'IBOR positions · orders · compliance', Zap, true, links.table('bronze', 'charles_river_positions'), undefined, 'bronze_charles_river_positions, bronze_charles_river_orders, bronze_charles_river_compliance')] },
  { group: 'Custody and accounting', tiles: [
    t('State Street', 'Custody · ABOR · daily SFTP', Landmark, true, links.table('bronze', 'state_street_abor'), undefined, 'bronze_state_street_abor'),
    t('SS&C', 'Fund administration', Landmark, false),
  ] },
  { group: 'Market and reference data', tiles: [
    t('Bloomberg', 'Index · BVAL · reference pricing', LineChart, true, links.table('bronze', 'bloomberg_reference'), undefined, 'bronze_bloomberg_reference · BVAL in vf_silver_vendor_prices'),
    t('ICE · pricing vendors', 'EOD and intraday marks', LineChart, true, links.feedTable('gold', 'golden_prices'), undefined, 'simulated vendor marks in vf_silver_vendor_prices, on SEC N-PORT holdings'),
    t("S&P · Moody's · Fitch", 'Ratings', LineChart, true, links.feedTable('gold', 'rating_actions'), undefined, 'vf_gold_rating_actions'),
    t('FactSet', 'Fundamentals · benchmarks', LineChart, false),
  ] },
  { group: 'In-house EDM', tiles: [t('Security master · EDM', 'Golden copy · private issuers', Database, true, links.table('bronze', 'edm_security_master'), undefined, 'bronze_edm_security_master · bronze_edm_private_issuers')] },
  { group: 'Private markets', tiles: [t('Loan tapes · documents', 'Quarterly borrower packages', FileText, true, links.volumeRoot, undefined, 'generated PDFs in the doc_intel_quarterly_packages volume')] },
  { group: 'HR', tiles: [t('Workday', 'HCM · deal team lead', Briefcase, true, links.table('bronze', 'workday_workers'), undefined, 'bronze_workday_workers')] },
  { group: 'Client Services', tiles: [t('CRM DB', 'Client master', Users, false)] },
  { group: 'Current estate', tiles: [t('Legacy data warehouses', 'Delta snapshot · no live connection', Server, true, links.legacyTable('historical_fund_performance'), undefined, 'legacy_historical_fund_performance, a Delta snapshot with no connection behind it')] },
]

const ingest = () => [
  t('Auto Loader', 'Source files to bronze', FolderOpen, true, links.volume('bronze_landing')),
  t('Lakeflow SDP', 'Lakehouse Pipeline · serverless', Workflow, true, links.pipeline),
  t('AUTO CDC', 'EDM security master SCD 2', GitMerge, true, links.table('silver', 'securities_master')),
  t('Lakeflow Connect', 'SaaS and database connectors', Workflow, false),
  t('Lakehouse Federation', 'Current estate in place', Network, Boolean(caps().federation)),
  t('Zerobus Ingest', 'Simulated pricing ticks · feed job', Zap, liveStreamDeployed(), liveStreamDeployed() ? links.liveFeedJob : undefined),
]

const apps = () => [
  t('Portfolio Monitor', 'Databricks App · React', AppWindow, true, links.app(runtimeConfig.app_name ?? 'portfolio-monitor')),
  t('Genie One in the app', 'Ask page and sidebar', MessageSquare, true, undefined, 1),
  t('Order entry app', 'On an operational database', AppWindow, false),
]

const agents = () => [
  t('Genie One', 'Plans, calls tools, cites', BrainCircuit, Boolean(runtimeConfig.genie_one ?? true), links.genie, 3),
  t('Genie space', 'Ironshore Portfolio Analytics', Sparkles, Boolean(caps().genie)),
  t('Credit risk model', 'MLflow · UC registered', Cpu, Boolean(caps().live_model_serving), links.modelServing),
  t('AI Functions', 'ai_parse_document · ai_extract · ai_gen', FileText, Boolean(caps().document_ai), links.aiPipeline),
  t('Unity AI Gateway', 'Model access · logging', ShieldCheck, false),
  t('MCP · agent access', 'Governed tools', Share2, false),
]

const governance = () => [
  t('Unity Catalog', `Catalog ${catalog()}`, ShieldCheck, true, links.workspace + '/explore/data'),
  t('On-behalf-of user', 'Signed-in user token', KeyRound, true, undefined, 2),
  t('Column masks and row filter', 'gold_client_accounts', EyeOff, true, links.goldClientAccounts),
  t('Lineage · audit', 'System tables', Network, true, links.workspace + '/explore/data/system'),
]

const medallion = () => [
  { layer: 'Gold', sub: 'Governed · semantic', tone: 'text-amber-300 border-amber-400/30 bg-amber-400/[0.06]', tiles: [
    t('covenant_metrics', 'Metric view', Table2, true, links.covenantMetrics, 4),
    t('portfolio_health_scorecard', 'KPIs · risk band', LayoutDashboard, true, links.goldScorecard),
    t('position_intelligence', 'IBOR vs ABOR · pricing', LineChart, true, links.table('gold', 'position_intelligence')),
    t('fund_performance', 'NAV · MOIC (State Street)', Landmark, true, links.goldFundPerformance),
  ] },
  { layer: 'ML', sub: 'Features · scores', tone: 'text-fuchsia-300 border-fuchsia-400/30 bg-fuchsia-400/[0.06]', tiles: [
    t('credit_risk_features', 'Feature table', Table2, true, links.table('ml', 'credit_risk_features')),
    t('credit_risk_predictions', 'Batch scores', Cpu, true, links.table('ml', 'credit_risk_predictions')),
    t('quant_analytics_summary', 'Stress · concentration', LineChart, true, links.table('ml', 'quant_analytics_summary')),
  ] },
  { layer: 'Silver', sub: 'Conformed', tone: 'text-slate-300 border-slate-400/30 bg-slate-400/[0.06]', tiles: [
    t('securities_master', 'EDM · SCD 2', GitMerge, true, links.table('silver', 'securities_master')),
    t('positions', 'Charles River IBOR', Briefcase, true, links.table('silver', 'positions')),
    t('fund_accounting', 'State Street ABOR', Landmark, true, links.table('silver', 'fund_accounting')),
    t('private_issuers', 'EDM · Workday lead', Users, true, links.table('silver', 'private_issuers')),
  ] },
  { layer: 'Bronze', sub: 'As delivered', tone: 'text-orange-300 border-orange-400/30 bg-orange-400/[0.06]', tiles: [
    t('charles_river_*', 'OMS positions · orders', Zap, true, links.table('bronze', 'charles_river_positions')),
    t('state_street_abor', 'Custody · ABOR', Landmark, true, links.table('bronze', 'state_street_abor')),
    t('edm_* · workday_*', 'Master · issuers · workers', Database, true, links.table('bronze', 'edm_security_master')),
    t('extracted_*', 'Package financials · covenants', FileText, true, links.table('bronze', 'extracted_covenants')),
  ] },
]

const infra = () => [
  t('Delta Lake', 'Streaming tables · MVs', Layers, true),
  t('UC Volumes', 'doc_intel_quarterly_packages', FolderOpen, true, links.volumeRoot),
  t('Lakebase', 'Simulated vendor ticks', Database, liveStreamDeployed(), liveStreamDeployed() ? links.lakebase : undefined),
  t('Delta Sharing', 'Open protocol', Share2, false),
]

const serve = () => [
  t('Serverless SQL', 'SQL warehouse', Database, Boolean(runtimeConfig.warehouse_id), links.sqlWarehouse, 5),
  t('Model Serving', runtimeConfig.model_serving_endpoint ?? 'Credit risk endpoint', Cpu, Boolean(caps().live_model_serving), links.modelServing),
  t('Databricks Apps', 'User auth · app SP', AppWindow, true, links.workspace + '/apps'),
  t('Lakeflow Jobs', 'Scoring · quant · vendor EOD', Workflow, true, links.batchScoringJob),
  t('Delta Sharing out', 'Admins · clients', Share2, false),
]

const consumers = () => [
  { group: 'Investments', tiles: [
    t('Portfolio managers', 'Portfolio Monitor', Users, true),
    t('Credit analysts', 'Genie One in the app', MessageSquare, true),
  ] },
  { group: 'Operations', tiles: [
    t('Market data team', 'Vendor Data Feed', LineChart, true),
  ] },
  { group: 'Workspace', tiles: [
    t('Workspace Genie One', 'Ask from the workspace', Sparkles, true, links.genie),
    t('AI/BI dashboards', 'Published', LayoutDashboard, Boolean(runtimeConfig.dashboard_id), links.dashboard),
  ] },
  { group: 'BI tools', tiles: [t('Power BI · Tableau', 'Serverless SQL', LineChart, false)] },
]

const cloud = () => [
  /* This demo runs in a shared Databricks demo workspace, so the customer-operated side is target state. */
  { title: 'Customer cloud account · target state', tiles: [
    t('Amazon S3', 'Data at rest · UC storage', Cloud, false),
    t('Identity provider', 'SSO · SCIM', KeyRound, false),
    t('PrivateLink', 'Private connectivity', Lock, false),
  ] },
  { title: 'Databricks operates', tiles: [
    t('Control plane', 'Workspace services · metadata', Server, true),
    t('Serverless compute', 'SQL · pipelines · apps', Cpu, true),
  ] },
]

/* ---------- tiles ---------- */

const tooltip = (tile: Tile) =>
  tile.demo ? `Synthetic feed: ${tile.demo}` : tile.live ? undefined : 'Target state'

function SyntheticBadge() {
  return (
    <span className="inline-block rounded border border-amber-400/30 bg-amber-400/10 px-1 py-px text-[8.5px] font-semibold uppercase leading-tight tracking-wide text-amber-300">
      Synthetic feed
    </span>
  )
}

function StepBadge({ n }: { n: number }) {
  return (
    <span className="flex h-4 w-4 flex-shrink-0 items-center justify-center rounded-full bg-accent-400 text-[9px] font-bold text-white shadow-[0_0_0_3px_var(--is-primary-soft)]">
      {n}
    </span>
  )
}

function TileCard({ tile, compact = false }: { tile: Tile; compact?: boolean }) {
  const Icon = tile.icon
  const href = tile.live ? tile.href : undefined // target-state tiles have nothing to open
  const cls = [
    'group relative flex min-w-0 items-start gap-2 rounded-lg border text-left transition-colors',
    compact ? 'px-2 py-1.5' : 'px-2.5 py-2',
    tile.step ? 'border-accent-400/70 bg-accent-400/[0.08]'
      : tile.live ? 'border-white/10 bg-surface-1/70' : 'border-dashed border-white/15 bg-transparent opacity-70',
    href ? 'hover:border-accent-400/60 hover:bg-white/[0.05]' : '',
  ].join(' ')
  const body = (
    <>
      <Icon className={`mt-0.5 h-3.5 w-3.5 flex-shrink-0 ${tile.live ? 'text-accent-300' : 'text-slate-500'}`} />
      <span className="min-w-0 flex-1">
        <span className={`block break-words text-[11px] font-semibold leading-tight ${tile.live ? 'text-white' : 'text-slate-400'}`}>{tile.name.replace(/_/g, '_\u200b')}</span>
        {tile.sub && <span className="mt-0.5 block text-[10px] leading-tight text-slate-400">{tile.sub}</span>}
        {tile.demo && <span className="mt-1 block"><SyntheticBadge /></span>}
      </span>
      {tile.step ? <StepBadge n={tile.step} /> : null}
    </>
  )
  return href ? (
    <a href={href} target="_blank" rel="noopener noreferrer" title={tooltip(tile)} className={cls}>{body}</a>
  ) : (
    <div title={tooltip(tile)} className={cls}>{body}</div>
  )
}

/* ---------- board regions ---------- */

function Rail({ title, icon: Icon, tone, groups }: {
  title: string; icon: typeof Bot; tone: string; groups: { group: string; tiles: Tile[] }[]
}) {
  return (
    <div className={`flex flex-col gap-2 rounded-xl border p-2 ${tone}`}>
      <div className="flex items-center justify-center gap-2 rounded-lg bg-white/5 py-2 text-[11px] font-extrabold uppercase tracking-[0.08em]">
        <Icon className="h-3.5 w-3.5" /> {title}
      </div>
      <div className="grid flex-1 grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3 2xl:flex 2xl:flex-col 2xl:justify-around">
        {groups.map((g) => (
          <div key={g.group} className="space-y-1">
            <div className="px-0.5 text-[9px] font-bold uppercase tracking-wider opacity-80">{g.group}</div>
            {g.tiles.map((tile) => <TileCard key={tile.name} tile={tile} compact />)}
          </div>
        ))}
      </div>
    </div>
  )
}

function Band({ title, icon: Icon, tone, tiles, cols }: {
  title: string; icon: typeof Bot; tone: string; tiles: Tile[]; cols: string
}) {
  return (
    <div className={`flex flex-col gap-2 rounded-lg border p-2.5 lg:flex-row lg:items-center ${tone}`}>
      <div className="flex w-32 flex-shrink-0 items-center gap-1.5 text-[13px] font-bold">
        <Icon className="h-3.5 w-3.5" /> {title}
      </div>
      <div className={`grid flex-1 gap-1.5 ${cols}`}>
        {tiles.map((tile) => <TileCard key={tile.name} tile={tile} />)}
      </div>
    </div>
  )
}

function Arm({ title, icon: Icon, tone, tiles }: { title: string; icon: typeof Bot; tone: string; tiles: Tile[] }) {
  return (
    <div className={`flex flex-col gap-1.5 rounded-lg border p-2.5 ${tone}`}>
      <div className="flex items-center gap-1.5 text-[13px] font-bold">
        <Icon className="h-3.5 w-3.5" /> {title}
      </div>
      <div className="flex flex-1 flex-col justify-around gap-1.5">
        {tiles.map((tile) => <TileCard key={tile.name} tile={tile} compact />)}
      </div>
    </div>
  )
}

function Flow() {
  return (
    <div className="hidden items-center justify-center 2xl:flex">
      <ArrowRight className="h-5 w-5 text-slate-500" />
    </div>
  )
}

function PathKey() {
  const steps = ['Analyst asks Genie One in the app', 'Runs as the signed-in user', 'Genie One plans and calls tools', 'Reads the governed metric view', 'SQL runs on serverless', 'Cited answer back in the app']
  return (
    <div className="rounded-lg border border-accent-400/30 bg-accent-400/[0.05] p-2.5">
      <div className="text-[11px] font-bold uppercase tracking-wider text-accent-300">Genie One path</div>
      <ol className="mt-2 space-y-1.5">
        {steps.map((s, i) => (
          <li key={s} className="flex items-start gap-2 text-[10.5px] leading-tight text-slate-300">
            <StepBadge n={i + 1} /> {s}
          </li>
        ))}
      </ol>
      <div className="mt-3 space-y-1 border-t border-white/10 pt-2 text-[10px] text-slate-400">
        <div className="flex items-center gap-1.5"><span className="h-3 w-5 rounded-sm border border-slate-400 bg-surface-1" /> Live in this workspace</div>
        <div className="flex items-center gap-1.5"><span className="h-3 w-5 rounded-sm border border-dashed border-slate-400 opacity-70" /> Target state</div>
        <div className="flex items-start gap-1.5"><span className="flex-shrink-0"><SyntheticBadge /></span> Demo data standing in for that system</div>
      </div>
    </div>
  )
}

function PlatformBoard() {
  return (
    <div className="glass-card p-4">
      <div className="grid grid-cols-1 gap-3 2xl:grid-cols-[13.5rem_1.25rem_minmax(0,1fr)_1.25rem_12rem]">
        <Rail title="Systems of record" icon={Database} tone="border-emerald-400/25 bg-emerald-400/[0.04] text-emerald-300" groups={sources()} />
        <Flow />

        {/* Databricks Data Intelligence Platform (Z shape) */}
        <div className="flex min-w-0 flex-col gap-2">
          <div className="flex items-center justify-center gap-3 rounded-lg bg-accent-400 px-4 py-2 text-white">
            <Layers className="h-5 w-5" />
            <span className="text-base font-extrabold uppercase tracking-wider">Databricks Data Intelligence Platform</span>
            <span className="hidden text-[11px] font-medium opacity-90 md:inline">Ironshore demo workspace · AWS</span>
          </div>

          <div className="grid grid-cols-1 gap-2 rounded-xl border-2 border-accent-400/70 bg-accent-400/[0.03] p-2 xl:grid-cols-[11.5rem_minmax(0,1fr)_11.5rem]">
            <div className="xl:row-span-1">
              <Arm title="Ingest" icon={Workflow} tone="border-teal-400/25 bg-teal-400/[0.05] text-teal-300" tiles={ingest()} />
            </div>
            <div className="flex flex-col gap-2 xl:col-span-2 [&>*]:xl:flex-1">
              <Band title="Applications" icon={AppWindow} tone="border-rose-400/25 bg-rose-400/[0.05] text-rose-300" tiles={apps()} cols="grid-cols-2 lg:grid-cols-3" />
              <Band title="Agents and AI" icon={BrainCircuit} tone="border-fuchsia-400/30 bg-fuchsia-400/[0.06] text-fuchsia-300" tiles={agents()} cols="grid-cols-2 lg:grid-cols-4" />
              <Band title="Unified governance" icon={ShieldCheck} tone="border-emerald-400/25 bg-emerald-400/[0.05] text-emerald-300" tiles={governance()} cols="grid-cols-2 lg:grid-cols-4" />
            </div>

            <div className="hidden xl:block"><PathKey /></div>

            <div className="flex min-w-0 flex-col gap-2">
              <div className="flex flex-col gap-1.5 rounded-lg border border-slate-400/20 bg-slate-400/[0.04] p-2.5">
                <div className="flex items-center gap-1.5 text-[13px] font-bold text-slate-200">
                  <Layers className="h-3.5 w-3.5" /> Medallion
                  <span className="text-[10px] font-medium text-slate-400">{catalog()}.portfolio_monitor · layer prefix in the table name · built from synthetic feeds</span>
                </div>
                {medallion().map((row) => (
                  <div key={row.layer} className={`flex flex-col gap-1.5 rounded-md border p-1.5 lg:flex-row lg:items-center ${row.tone}`}>
                    <div className="w-20 flex-shrink-0 leading-tight">
                      <div className="text-xs font-bold">{row.layer}</div>
                      <div className="text-[9.5px] text-slate-400">{row.sub}</div>
                    </div>
                    <div className="grid flex-1 grid-cols-2 gap-1.5 lg:grid-cols-4">
                      {row.tiles.map((tile) => <TileCard key={tile.name} tile={tile} compact />)}
                    </div>
                  </div>
                ))}
              </div>
              <Band title="Open infrastructure" icon={Globe} tone="border-violet-400/25 bg-violet-400/[0.05] text-violet-300" tiles={infra()} cols="grid-cols-2 lg:grid-cols-4" />
            </div>

            <Arm title="Serve" icon={Server} tone="border-rose-400/25 bg-rose-400/[0.05] text-rose-300" tiles={serve()} />

            <div className="xl:hidden"><PathKey /></div>
          </div>
        </div>

        <Flow />
        <Rail title="Consumers" icon={Users} tone="border-sky-400/25 bg-sky-400/[0.04] text-sky-300" groups={consumers()} />

        {/* Cloud services */}
        <div className="flex flex-col gap-3 rounded-xl border border-amber-400/25 bg-amber-400/[0.04] p-3 text-amber-300 lg:flex-row 2xl:col-start-3">
          <div className="w-36 flex-shrink-0">
            <div className="flex items-center gap-1.5 text-[13px] font-bold"><Cloud className="h-3.5 w-3.5" /> Cloud services</div>
            <div className="mt-1 text-[10px] leading-snug text-slate-400">Target state: data at rest in the customer’s own S3 buckets. Serverless compute processes it in the Databricks-operated plane, in the same region.</div>
          </div>
          {cloud().map((sec, i) => (
            <div key={sec.title} className={`min-w-0 flex-1 ${i ? 'lg:max-w-[30%] lg:border-l lg:border-dashed lg:border-white/15 lg:pl-3' : ''}`}>
              <div className="mb-1.5 text-[9px] font-bold uppercase tracking-wider opacity-80">{sec.title}</div>
              <div className={`grid gap-1.5 ${i ? 'grid-cols-1 sm:grid-cols-2' : 'grid-cols-2 lg:grid-cols-4'}`}>
                {sec.tiles.map((tile) => <TileCard key={tile.name} tile={tile} compact />)}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

/* ---------- one question, end to end ---------- */

/* The path one Genie One question takes. Static copy: the page does not run a question. */
const QUERY_PATH = [
  { step: 1, title: 'Asked in the app', detail: 'Question sent with the name of the current page.' },
  { step: 2, title: 'On behalf of the user', detail: 'The app forwards the user token, so Genie One gets that user’s grants only.' },
  { step: 3, title: 'Genie One discovers', detail: 'Searches governed assets and reads the business definitions.' },
  { step: 4, title: 'Picks the metric view', detail: 'Chooses a governed metric view such as covenant_metrics over raw tables and reads its measures.' },
  { step: 5, title: 'Serverless SQL', detail: 'MEASURE() queries on the SQL warehouse, as the signed-in user.' },
  { step: 6, title: 'Cited answer', detail: 'Each figure linked to its query and table.' },
]

function RequestLifecycle() {
  return (
    <div className="glass-card p-5">
      <h2 className="flex items-center gap-2 text-base font-semibold text-white">
        <Workflow className="h-4 w-4 text-accent-400" /> Query Execution
      </h2>
      <p className="mt-1 text-xs text-slate-400">
        The path one Genie One question takes. Step numbers match the Genie One path on the board.
      </p>
      <ol className="mt-4 grid grid-cols-1 gap-2 md:grid-cols-3 xl:grid-cols-6">
        {QUERY_PATH.map((s) => (
          <li key={s.title} className="rounded-lg border border-white/10 bg-white/[0.03] p-3">
            <StepBadge n={s.step} />
            <div className="mt-2 text-xs font-semibold text-white">{s.title}</div>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-400">{s.detail}</p>
          </li>
        ))}
      </ol>
    </div>
  )
}

const CONTROLS = [
  { icon: KeyRound, title: 'User identity end to end', detail: 'Genie One runs with the signed-in user’s token. The app never uses its own grants for Genie One.' },
  { icon: ShieldCheck, title: 'Unity Catalog enforcement', detail: 'Grants, row filters and column masks apply to every Genie One query.' },
  { icon: Table2, title: 'One metric definition', detail: 'The Covenants page and Genie One read covenant_metrics, so the numbers match.' },
  { icon: Building2, title: 'Auditable', detail: 'Genie One SQL runs on the warehouse as the signed-in user and appears in query history.' },
]

function TrustControls() {
  return (
    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-4">
      {CONTROLS.map(({ icon: Icon, title, detail }) => (
        <div key={title} className="glass-card flex gap-3 p-3">
          <Icon className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-300" />
          <div>
            <div className="text-xs font-semibold text-white">{title}</div>
            <p className="mt-0.5 text-[11px] leading-relaxed text-slate-400">{detail}</p>
          </div>
        </div>
      ))}
    </div>
  )
}

export default function AgentArchitecturePanel() {
  return (
    <div className="space-y-4 animate-fade-in">
      <ResourceRow types={['genie', 'covenant-metrics', 'sql', 'pipeline', 'model-serving']} />
      <PlatformBoard />
      <RequestLifecycle />
      <TrustControls />
    </div>
  )
}
