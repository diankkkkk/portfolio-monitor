import { useMemo, useState } from 'react'
import {
  AlertTriangle, Archive, BadgeCheck, Boxes, ChevronDown, ChevronRight, CircleDashed, ExternalLink,
  Filter, Lock, Search, Tag,
} from 'lucide-react'
import { useGovernanceCatalog } from '@/hooks/useDataQuery'
import { databricksLinks as links } from '@/lib/databricksLinks'
import { cn } from '@/lib/utils'
import type { CatalogAsset, CatalogColumnTag, PolicyRule } from '@/types'

/*
  Data catalog: the demo assets grouped by domain and data product, with their lifecycle status.
  Every label here is a Unity Catalog tag read from information_schema, so the page follows the
  catalog: retag an asset in Catalog Explorer and it moves on the next load. Setup:
  governance/build_catalog_metadata.py.
*/

type Status = 'certified' | 'uncertified' | 'deprecated'

const STATUS: Record<Status, { label: string; icon: typeof BadgeCheck; chip: string; meaning: string }> = {
  certified: {
    label: 'Certified', icon: BadgeCheck, chip: 'border-emerald-400/20 bg-emerald-400/10 text-emerald-400',
    meaning: 'The owning team vouches for it. Genie One gives certified assets priority.',
  },
  uncertified: {
    label: 'Uncertified', icon: CircleDashed, chip: 'border-white/10 bg-white/[0.03] text-slate-400',
    meaning: 'No certification tag. Usable, but nobody has signed it off: sources, working tables and work in progress.',
  },
  deprecated: {
    label: 'Retired', icon: Archive, chip: 'border-amber-400/20 bg-amber-400/10 text-amber-400',
    meaning: 'Tagged deprecated in Unity Catalog. Kept for reference, not for new work.',
  },
}

const KIND_LABEL: Record<string, string> = {
  MANAGED: 'Table', EXTERNAL: 'Table', MATERIALIZED_VIEW: 'Materialized view', STREAMING_TABLE: 'Streaming table',
  METRIC_VIEW: 'Metric view', VIEW: 'View', VOLUME: 'Volume', FUNCTION: 'Function', MODEL: 'Model',
}

const UNASSIGNED = 'No domain tag'
const statusOf = (a: CatalogAsset): Status => a.status ?? 'uncertified'
/** Every asset is in one schema; the layer is the name prefix: gold_x -> gold, vf_bronze_x -> vendor bronze. */
const LAYER_PREFIX: [RegExp, string][] = [
  [/^vf_(bronze|silver|gold)_/, 'vendor $1'], [/^(bronze|silver|gold|ml)_/, '$1'], [/^gov_/, 'governance'],
  [/^doc_intel_/, 'document intelligence'], [/^legacy_/, 'legacy'],
]
const layerOf = (name: string) => {
  const hit = LAYER_PREFIX.find(([re]) => re.test(name))
  return hit ? name.match(hit[0])![0].replace(hit[0], hit[1]) : name.startsWith('mask_') || name.startsWith('filter_') ? 'governance' : 'other'
}

function StatusChip({ status }: { status: Status }) {
  const { label, icon: Icon, chip } = STATUS[status]
  return (
    <span className={cn('inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-[10px] font-medium', chip)}>
      <Icon className="h-3 w-3" />{label}
    </span>
  )
}

/* ── Lifecycle summary and filter ────────────────────────────────── */

function StatusFilter({ counts, selected, onSelect }: {
  counts: Record<Status, number>; selected: Status | null; onSelect: (s: Status | null) => void
}) {
  return (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
      {(Object.keys(STATUS) as Status[]).map((s) => {
        const { label, icon: Icon, meaning } = STATUS[s]
        const on = selected === s
        return (
          <button key={s} onClick={() => onSelect(on ? null : s)} aria-pressed={on}
            className={cn('glass-card border p-4 text-left transition-colors', on ? 'border-accent-400/50 bg-accent-400/5' : 'border-white/5 hover:border-white/20')}>
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-2 text-xs font-semibold text-white"><Icon className="h-4 w-4 text-accent-400" />{label}</span>
              <span className="font-mono text-lg font-semibold text-white">{counts[s]}</span>
            </div>
            <p className="mt-2 text-[11px] leading-relaxed text-slate-400">{meaning}</p>
          </button>
        )
      })}
    </div>
  )
}

/* ── Asset tables ────────────────────────────────────────────────── */

function AssetRow({ asset, columnTags }: { asset: CatalogAsset; columnTags: CatalogColumnTag[] }) {
  return (
    <tr className="border-t border-white/5 align-top hover:bg-white/[0.02]">
      <td className="px-3 py-2">
        <a href={links.asset(asset.kind, asset.schema_name, asset.name)} target="_blank" rel="noopener noreferrer"
          className="inline-flex items-center gap-1 font-mono text-xs text-white hover:underline">
          {asset.name}<ExternalLink className="h-3 w-3 shrink-0 text-slate-500" />
        </a>
        {asset.comment && <div className="mt-0.5 line-clamp-2 max-w-xl text-[11px] leading-snug text-slate-400" title={asset.comment}>{asset.comment}</div>}
        {columnTags.length > 0 && (
          <div className="mt-1 flex flex-wrap gap-1">
            {columnTags.map((t) => (
              <span key={`${t.column_name}-${t.tag_name}`} className="inline-flex items-center gap-1 rounded border border-purple-400/20 bg-purple-400/5 px-1.5 py-0.5 font-mono text-[10px] text-purple-300">
                <Lock className="h-2.5 w-2.5" />{t.column_name}: {t.tag_name}={t.tag_value}
              </span>
            ))}
          </div>
        )}
      </td>
      <td className="whitespace-nowrap px-3 py-2 text-[11px] text-slate-300">{KIND_LABEL[asset.kind] ?? asset.kind}</td>
      <td className="whitespace-nowrap px-3 py-2 text-[11px] text-slate-400">{layerOf(asset.name)}</td>
      <td className="whitespace-nowrap px-3 py-2 text-[11px] text-slate-400">{asset.source ?? ''}</td>
      <td className="px-3 py-2 text-right"><StatusChip status={statusOf(asset)} /></td>
    </tr>
  )
}

function ProductBlock({ product, assets, columnTags, open, onToggle }: {
  product: string; assets: CatalogAsset[]; columnTags: CatalogColumnTag[]; open: boolean; onToggle: () => void
}) {
  const certified = assets.filter((a) => a.status === 'certified').length
  const retired = assets.filter((a) => a.status === 'deprecated').length
  return (
    <div className="border-t border-white/5 first:border-t-0">
      <button onClick={onToggle} aria-expanded={open} className="flex w-full items-center gap-2 px-4 py-2.5 text-left hover:bg-white/[0.02]">
        {open ? <ChevronDown className="h-3.5 w-3.5 text-accent-400" /> : <ChevronRight className="h-3.5 w-3.5 text-slate-500" />}
        <Boxes className="h-3.5 w-3.5 text-slate-400" />
        <span className="text-xs font-semibold text-white">{product}</span>
        <span className="ml-auto flex items-center gap-3 text-[11px] text-slate-400">
          <span>{assets.length} {assets.length === 1 ? 'asset' : 'assets'}</span>
          {certified > 0 && <span className="text-emerald-400">{certified} certified</span>}
          {retired > 0 && <span className="text-amber-400">{retired} retired</span>}
        </span>
      </button>
      {open && (
        <div className="overflow-x-auto px-4 pb-3">
          <table className="w-full text-left">
            <thead className="text-[10px] uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-3 py-1.5 font-medium">Asset</th>
                <th className="px-3 py-1.5 font-medium">Type</th>
                <th className="px-3 py-1.5 font-medium">Layer</th>
                <th className="px-3 py-1.5 font-medium">Source</th>
                <th className="px-3 py-1.5 text-right font-medium">Status</th>
              </tr>
            </thead>
            <tbody>
              {assets.map((a) => (
                <AssetRow key={`${a.schema_name}.${a.name}.${a.kind}`} asset={a}
                  columnTags={columnTags.filter((t) => t.schema_name === a.schema_name && t.table_name === a.name)} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

/* ── Tags that drive this page ───────────────────────────────────── */

function TagLegend({ tagKeys, rules, columnTags }: {
  tagKeys: Record<string, string>; rules: PolicyRule[]; columnTags: CatalogColumnTag[]
}) {
  const labels: [string, string][] = [
    ['domain', 'Business domain that owns the asset'],
    ['product', 'Data product the asset belongs to'],
    ['owner', 'Owning team (fictional)'],
    ['source', 'System of record, on landed assets'],
    ['status', 'certified or deprecated. No tag = uncertified'],
  ]
  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
      <div className="glass-card p-4">
        <div className="flex items-center gap-2 text-xs font-semibold text-white"><Tag className="h-4 w-4 text-accent-400" />Tags that organise this page</div>
        <table className="mt-3 w-full text-left text-[11px]">
          <tbody>
            {labels.map(([field, meaning]) => (
              <tr key={field} className="border-t border-white/5 first:border-t-0">
                <td className="py-1.5 pr-3 font-mono text-slate-300">{tagKeys[field]}</td>
                <td className="py-1.5 text-slate-400">{meaning}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-3 text-[11px] leading-relaxed text-slate-400">
          Set on tables, views, volumes, functions and models in Unity Catalog. The page reads them back, so a change in Catalog Explorer shows here on reload.
        </p>
      </div>
      <div className="glass-card p-4">
        <div className="flex items-center gap-2 text-xs font-semibold text-white"><Lock className="h-4 w-4 text-accent-400" />Functions that drive access</div>
        <table className="mt-3 w-full text-left text-[11px]">
          <thead className="text-[10px] uppercase tracking-wider text-slate-500">
            <tr><th className="pb-1 pr-3 font-medium">Function</th><th className="pb-1 pr-3 font-medium">Policy</th><th className="pb-1 text-right font-medium">Columns</th></tr>
          </thead>
          <tbody>
            {rules.map((r) => (
              <tr key={r.policy} className="border-t border-white/5">
                <td className="py-1.5 pr-3 font-mono text-purple-300">{r.tag_value}</td>
                <td className="py-1.5 pr-3 text-slate-400">
                  <span className="inline-flex items-center gap-1 text-slate-300">{r.kind === 'Row filter' ? <Filter className="h-3 w-3" /> : <Lock className="h-3 w-3" />}{r.kind}</span>
                  <div>{r.effect}</div>
                </td>
                <td className="py-1.5 text-right font-mono text-slate-300">
                  {columnTags.filter((t) => t.tag_name === r.tag_name && t.tag_value === r.tag_value).length}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-3 text-[11px] leading-relaxed text-slate-400">
          Column masks and a row filter attached to gold_client_accounts. The Access control tab shows what each identity sees.
        </p>
      </div>
    </div>
  )
}

/* ── Main ────────────────────────────────────────────────────────── */

export default function DataCatalog() {
  const { data, isLoading, error } = useGovernanceCatalog()
  const [status, setStatus] = useState<Status | null>(null)
  const [search, setSearch] = useState('')
  const [domain, setDomain] = useState<string | null>(null)
  const [closed, setClosed] = useState<Set<string>>(new Set())

  const assets = useMemo(() => data?.assets ?? [], [data])
  const counts = useMemo(() => {
    const c: Record<Status, number> = { certified: 0, uncertified: 0, deprecated: 0 }
    for (const a of assets) c[statusOf(a)] += 1
    return c
  }, [assets])

  const domains = useMemo(() => {
    const term = search.trim().toLowerCase()
    const shown = assets.filter((a) =>
      (!status || statusOf(a) === status) &&
      (!term || [a.name, a.product, a.domain, a.owner, a.source, a.comment].some((v) => v?.toLowerCase().includes(term))))
    const byDomain = new Map<string, Map<string, CatalogAsset[]>>()
    for (const a of shown) {
      const products = byDomain.get(a.domain ?? UNASSIGNED) ?? new Map<string, CatalogAsset[]>()
      products.set(a.product ?? 'No product tag', [...(products.get(a.product ?? 'No product tag') ?? []), a])
      byDomain.set(a.domain ?? UNASSIGNED, products)
    }
    // Tagged domains first, by name; untagged assets last.
    return [...byDomain.entries()].sort(([a], [b]) => Number(a === UNASSIGNED) - Number(b === UNASSIGNED) || a.localeCompare(b))
  }, [assets, status, search])

  if (isLoading) return <div className="glass-card px-4 py-10 text-center text-xs text-slate-400">Reading tags from Unity Catalog…</div>
  if (error || !data) {
    return (
      <div role="alert" className="flex items-start gap-2 rounded-md border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
        <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{error instanceof Error ? error.message : 'The catalog metadata could not be read.'}
      </div>
    )
  }

  const active = domain && domains.some(([d]) => d === domain) ? domain : domains[0]?.[0] ?? null
  const products = domains.find(([d]) => d === active)?.[1]
  const owner = products ? [...products.values()][0]?.[0]?.owner : null
  const toggle = (key: string) => setClosed((prev) => {
    const next = new Set(prev)
    if (!next.delete(key)) next.add(key)
    return next
  })

  return (
    <div className="space-y-5">
      <StatusFilter counts={counts} selected={status} onSelect={setStatus} />

      <div className="glass-card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/5 px-4 py-3">
          <div>
            <h3 className="text-sm font-semibold text-white">Domains and data products</h3>
            <div className="mt-0.5 font-mono text-[10px] text-slate-500">
              {assets.length} assets in catalog {data.catalog}, grouped by tag {data.tag_keys.domain}
            </div>
          </div>
          <label className="relative">
            <span className="sr-only">Search assets</span>
            <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
            <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search assets, products, sources"
              className="w-64 rounded border border-white/10 bg-surface-1 py-1.5 pl-7 pr-2 text-xs text-white placeholder:text-slate-500" />
          </label>
        </div>

        {domains.length === 0 ? (
          <div className="px-4 py-10 text-center text-xs text-slate-400">No asset matches this filter.</div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-[230px_1fr]">
            <nav aria-label="Domains" className="border-b border-white/5 p-2 lg:border-b-0 lg:border-r">
              {domains.map(([name, prods]) => {
                const list = [...prods.values()].flat()
                return (
                  <button key={name} onClick={() => setDomain(name)} aria-current={name === active}
                    className={cn('flex w-full items-center justify-between gap-2 rounded-md px-3 py-2 text-left text-xs transition-colors',
                      name === active ? 'bg-accent-400/10 font-semibold text-white' : 'text-slate-300 hover:bg-white/[0.03]')}>
                    <span>{name}</span>
                    <span className="flex items-center gap-2 font-mono text-[10px] text-slate-500">
                      {list.some((a) => a.status === 'certified') && <BadgeCheck className="h-3 w-3 text-emerald-400" />}
                      {list.some((a) => a.status === 'deprecated') && <Archive className="h-3 w-3 text-amber-400" />}
                      {list.length}
                    </span>
                  </button>
                )
              })}
            </nav>
            <div>
              {active && (
                <div className="border-b border-white/5 px-4 py-3">
                  <div className="text-sm font-semibold text-white">{active}</div>
                  <div className="mt-0.5 text-[11px] text-slate-400">
                    {owner ? `Owner: ${owner}. ` : ''}{products?.size ?? 0} data {products?.size === 1 ? 'product' : 'products'}.
                  </div>
                </div>
              )}
              {products && [...products.entries()].map(([product, list]) => {
                const key = `${active}/${product}`
                return (
                  <ProductBlock key={key} product={product} assets={list} columnTags={data.column_tags}
                    open={!closed.has(key)} onToggle={() => toggle(key)} />
                )
              })}
            </div>
          </div>
        )}
      </div>

      <TagLegend tagKeys={data.tag_keys} rules={data.policy_rules} columnTags={data.column_tags} />
      <p className="text-[11px] leading-relaxed text-slate-400">
        Demonstration data and fictional owning teams. The domain, product, owner and source labels are plain Unity Catalog tags in this workspace.
        In production each domain would be a Databricks domain on the Discover page, built on a governed tag whose assignment is permissioned.
      </p>
    </div>
  )
}
