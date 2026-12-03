import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Database, History, Sparkles, Table2 } from 'lucide-react'
import type { Element, ElementContent } from 'hast'
import GenieTableChart from '@/components/shared/GenieTableChart'
import { buildChart } from '@/lib/genieTable'

/**
 * Renders Genie One answer markdown.
 *
 * Genie One wraps embedded query results in HTML comments (`<!-- begin-embedded:query_x -->`)
 * and cites sources as inline links. Comments are stripped; source links render as compact
 * citation chips instead of running into the prose. Result tables open as a chart where one fits,
 * with a toggle to the data (see lib/genieTable.ts for when a table is charted).
 */
const COMMENT = /<!--[\s\S]*?-->/g

function citation(href: string, label: string) {
  if (href.includes('#embed-query')) return { icon: Table2, text: 'Query result', title: 'Open the SQL and result in Genie One' }
  if (href.includes('/explore/data/')) {
    const name = decodeURIComponent(href.split('?')[0].split('/').pop() ?? label)
    return { icon: Database, text: name, title: label }
  }
  if (href.includes('/genie/rooms/')) return { icon: Sparkles, text: label, title: `Open the ${label} Genie space` }
  if (href.includes('/one/chat/threads/')) return { icon: History, text: 'Earlier conversation', title: label }
  return null
}

/** Long float artifacts (32.775999999999996) become 2 decimals; short values stay as Genie wrote them. */
const LONG_FLOAT = /^-?\d+\.\d{4,}$/
function cell(children: React.ReactNode): React.ReactNode {
  return typeof children === 'string' && LONG_FLOAT.test(children.trim())
    ? Number(children).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : children
}

const ACRONYMS: Record<string, string> = {
  ebitda: 'EBITDA', ltm: 'LTM', fcf: 'FCF', dscr: 'DSCR', lei: 'LEI', ev: 'EV', id: 'ID', ibor: 'IBOR', abor: 'ABOR', nav: 'NAV', moic: 'MOIC',
}

/** snake_case result headers read as words: funded_usd_m becomes "Funded ($M)". */
function header(children: React.ReactNode): React.ReactNode {
  if (typeof children !== 'string' || !/^[a-z0-9_]+$/.test(children)) return children
  const words = children.replace(/_usd_m$/, '_($M)').replace(/_x$/, '_(x)').split('_')
    .map((w) => ACRONYMS[w] ?? w).join(' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/** Plain text of a parsed markdown node. */
function textOf(node: ElementContent): string {
  if (node.type === 'text') return node.value
  return node.type === 'element' ? node.children.map(textOf).join('') : ''
}

const childElements = (node: Element, tag: string) =>
  node.children.filter((c): c is Element => c.type === 'element' && c.tagName === tag)

/** Header names and cell text of a markdown table, from react-markdown's parsed tree. */
function tableCells(node: Element | undefined): { headers: string[]; rows: string[][] } | null {
  if (!node) return null
  const head = childElements(node, 'thead')[0]
  const body = childElements(node, 'tbody')[0]
  const headRow = head && childElements(head, 'tr')[0]
  if (!headRow || !body) return null
  const headers = childElements(headRow, 'th').map((c) => textOf(c).trim())
  const rows = childElements(body, 'tr').map((tr) => childElements(tr, 'td').map((c) => textOf(c).trim()))
  return { headers, rows }
}

/** Column label shown in the chart: same wording as the table header. */
const label = (h: string) => {
  const out = header(h)
  return typeof out === 'string' ? out : h
}

const components: Components = {
  a({ href = '', children }) {
    const label = typeof children === 'string' ? children : String(children ?? '')
    const chip = citation(href, label)
    if (!chip) {
      return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>
    }
    const Icon = chip.icon
    return (
      <a href={href} target="_blank" rel="noopener noreferrer" title={chip.title} className="genie-cite">
        <Icon className="h-3 w-3 flex-shrink-0" />
        <span className="truncate">{chip.text}</span>
      </a>
    )
  },
  td({ children }) {
    return <td>{cell(children)}</td>
  },
  th({ children }) {
    return <th>{header(children)}</th>
  },
  table({ node, children }) {
    const table = <div className="genie-table"><table>{children}</table></div>
    const cells = tableCells(node)
    const spec = cells && buildChart(cells.headers, cells.rows, label)
    if (!spec) return table
    return <GenieTableChart spec={spec} table={<table>{children}</table>} />
  },
}

export default function GenieMarkdown({ content, className = 'text-sm' }: { content: string; className?: string }) {
  return (
    <div className={`agent-prose max-w-none break-words text-slate-200 ${className}`}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {content.replace(COMMENT, '')}
      </ReactMarkdown>
    </div>
  )
}
