import { ExternalLink } from 'lucide-react'
import { databricksLinks as links } from '@/lib/databricksLinks'
import { formatUsdMillions } from '@/lib/utils'
import type { CompanyProfile } from '@/types'

/**
 * What the company does and who is behind it, shown above the KPI trends of an expanded scorecard row.
 * Every field comes from gold.portfolio_companies, the same table Genie One reads for business questions.
 */
export default function CompanyProfileCard({ profile }: { profile: CompanyProfile }) {
  const facts: [string, string | null][] = [
    ['Sector', [profile.sector, profile.sub_sector].filter(Boolean).join(' · ') || null],
    ['Sponsor', profile.sponsor_name],
    ['Legal entity', profile.legal_name],
    ['LEI', profile.lei],
    ['Country', profile.country],
    ['Fund', profile.fund_name],
    ['Entry', profile.entry_date ? `${profile.entry_date}${profile.years_held != null ? ` (${profile.years_held} years held)` : ''}` : null],
    ['Entry EV', profile.entry_ev != null ? formatUsdMillions(profile.entry_ev) : null],
    ['Equity invested', profile.equity_invested != null ? formatUsdMillions(profile.equity_invested) : null],
    ['Deal source', profile.deal_source],
    ['Deal team lead', profile.deal_team_lead],
    ['Headcount', profile.latest_headcount != null ? Number(profile.latest_headcount).toLocaleString('en-US') : null],
  ]
  return (
    <div className="ml-3 mt-3 rounded-r-xl border-l-2 border-accent-400/50 bg-surface-2/30 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-3xl text-sm text-slate-200">{profile.description ?? 'No business description on file.'}</p>
        <a href={links.table('gold', 'portfolio_companies')} target="_blank" rel="noopener noreferrer"
          className="inline-flex items-center gap-1 text-[11px] text-accent-400 hover:underline">
          portfolio_companies <ExternalLink className="h-3 w-3" />
        </a>
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-3 md:grid-cols-4 xl:grid-cols-6">
        {facts.filter(([, value]) => value).map(([label, value]) => (
          <div key={label}>
            <dt className="text-[10px] font-medium uppercase tracking-wider text-slate-400">{label}</dt>
            <dd className="mt-0.5 break-words text-xs text-white">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}
