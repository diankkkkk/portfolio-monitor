import { useState } from 'react'
import { useAppState } from '@/context/AppStateContext'
import LeftSidebar from '@/components/layout/LeftSidebar'
import Header, { viewTitles } from '@/components/layout/Header'
import ErrorBoundary from '@/components/shared/ErrorBoundary'
import ChatSidebar from '@/components/shared/ChatSidebar'
import DashboardPanel from '@/components/panels/DashboardPanel'
import CovenantsPanel from '@/components/panels/CovenantsPanel'
import CreditRiskPanel from '@/components/panels/CreditRiskPanel'
import DocumentViewerPanel from '@/components/panels/DocumentViewerPanel'
import AgentPanel from '@/components/panels/AgentPanel'
import AgentArchitecturePanel from '@/components/panels/AgentArchitecturePanel'
import PlatformPanel from '@/components/panels/PlatformPanel'
import VendorDataFeedPanel from '@/components/panels/VendorDataFeedPanel'
import SecurityMasterPanel from '@/components/panels/SecurityMasterPanel'
import ExposurePanel from '@/components/panels/ExposurePanel'
import type { ViewId } from '@/types'

/**
 * What the chat sidebar knows about each page. Genie One receives the page title and this
 * one-line description with the first question, never the screen state, so every prompt is a
 * complete question it can answer from governed data on its own.
 */
const PAGES: Record<ViewId, { about: string; prompts: string[] }> = {
  dashboard: {
    about: 'KPI scorecard, fund performance and prepared commentary by portfolio company',
    prompts: [
      'Show revenue, EBITDA and leverage by company for Q1 2026.',
      'Which five companies have the highest leverage in Q1 2026?',
      'Which companies have the lowest interest coverage in Q1 2026?',
    ],
  },
  exposure: {
    about: 'public and private credit by borrower and sponsor, concentration limits, IBOR vs administrator reconciliation breaks, and published reports rebuilt as known on a past date (gold_exposure_metrics metric view, gold_credit_exposure_as_known function)',
    prompts: [
      'Which borrowers have the largest funded exposure on the latest date?',
      'Which sponsors are over their concentration limit?',
      'How many reconciliation breaks are open, and what is their total value?',
    ],
  },
  covenants: {
    about: 'covenant compliance status, headroom and tested values against thresholds by company (covenant_metrics metric view), and a re-test of every covenant under a uniform EBITDA haircut',
    prompts: [
      'How many covenant tests and how many companies are in breach in Q1 2026?',
      'Which covenant tests have the least headroom in Q1 2026?',
      'Compare covenant breaches in Q1 2026 with Q4 2025.',
      'Which companies have additional covenant failures under the 10% EBITDA stress scenario in Q1 2026?',
    ],
  },
  'credit-risk': {
    about: 'demo model scores on generated labels',
    prompts: [
      'Which companies are in the Red risk band in Q1 2026?',
      'Show the credit risk score for each company in Q1 2026, highest first.',
      'Which companies changed risk band between Q4 2025 and Q1 2026?',
    ],
  },
  'vendor-feeds': {
    about: 'feed deliveries, golden copy prices, exceptions and challenges for the holdings three public funds report in SEC N-PORT (American High-Income Trust, Fidelity Municipal Income, American Mutual), with simulated vendor prices and ratings, S&P 500 constituents by proxy, and a position and cash reconciliation of the investment book against custody on simulated activity',
    prompts: [
      'Which feeds are in the feed catalog, and which of them are simulated?',
      'How many price exceptions are there by vendor on the latest date?',
      'How many securities are in the golden copy on the latest date, by price source?',
    ],
  },
  'security-master': {
    about: 'one record per security held by three public funds, field by field with source, logic, status and last change (portfolio_monitor.vf_gold_security_master_fields, security_master_dictionary, security_master_history), the source precedence rules and the conflicts they settled, and S&P 500 constituents by proxy against the American Mutual fund',
    prompts: [
      'How many securities are in the security master, by record status?',
      'Which security master fields have the most values that need review?',
      'Which securities were set up in the security master in the last 90 days, by fund?',
    ],
  },
  documents: {
    about: 'quarterly package viewer for financial statements, compliance certificates and management letters; Q1 2026 compliance certificates are read with ai_extract, other fields are prepared',
    prompts: [
      'How many quarterly package documents are there for Q1 2026, by document type?',
      'What are the key themes from Q1 2026 management commentary?',
      'Which covenants were tested for Redfield Industrial Services in Q1 2026?',
    ],
  },
  agent: {
    about: 'questions in plain language, answered from the Genie spaces, metric views and tables you are granted',
    prompts: [
      'How many covenant tests and how many companies are in breach in Q1 2026?',
      'Which companies have the highest credit risk score in Q1 2026?',
      'What are the key themes from Q1 2026 management commentary?',
    ],
  },
  'agent-architecture': {
    about: 'systems of record, medallion layers, metric views, on-behalf-of-user identity and the path of one Genie One question',
    prompts: [
      'How many covenant tests were in breach in Q1 2026 and across how many companies?',
      'What measures does the gold_covenant_metrics metric view define?',
      'Show breached covenant tests by company for Q1 2026.',
    ],
  },
  platform: {
    about: 'data assets by business domain and data product with certified, uncertified and retired status from Unity Catalog tags, and column masks and a row filter on client PII in gold_client_accounts, by identity',
    prompts: [
      'How many client accounts are there by client type?',
      'How many client accounts are there by strategy?',
      'How many client accounts are there by status?',
    ],
  },
}

function ActivePanel() {
  const { activeView } = useAppState()
  switch (activeView) {
    case 'dashboard':
      return <DashboardPanel />
    case 'exposure':
      return <ExposurePanel />
    case 'covenants':
      return <CovenantsPanel />
    case 'credit-risk':
      return <CreditRiskPanel />
    case 'vendor-feeds':
      return <VendorDataFeedPanel />
    case 'security-master':
      return <SecurityMasterPanel />
    case 'documents':
      return <DocumentViewerPanel />
    case 'agent':
      return <AgentPanel />
    case 'agent-architecture':
      return <AgentArchitecturePanel />
    case 'platform':
      return <PlatformPanel />
    default:
      return <DashboardPanel />
  }
}

export default function App() {
  const { activeView } = useAppState()
  const [chatOpen, setChatOpen] = useState(false)
  const page = PAGES[activeView]

  return (
    <ErrorBoundary>
      <div className="flex min-h-screen h-screen overflow-hidden bg-surface-0 text-slate-100">
        <LeftSidebar />
        <div className="flex flex-1 flex-col overflow-hidden bg-surface-0">
          <Header chatOpen={chatOpen} onToggleChat={() => setChatOpen(!chatOpen)} isAgentView={activeView === 'agent'} />
          <main className="flex-1 overflow-y-auto bg-surface-0 p-6">
            <ErrorBoundary>
              <ActivePanel />
            </ErrorBoundary>
          </main>
        </div>
        <ChatSidebar
          isOpen={chatOpen}
          onClose={() => setChatOpen(false)}
          pageContext={`${viewTitles[activeView]}: ${page.about}`}
          prompts={page.prompts}
        />
      </div>
    </ErrorBoundary>
  )
}
