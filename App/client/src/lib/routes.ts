import type { ViewId } from '@/types'

const VIEWS: ViewId[] = ['dashboard', 'exposure', 'covenants', 'credit-risk', 'vendor-feeds', 'security-master', 'documents', 'agent', 'agent-architecture', 'platform']

export function getViewPath(view: ViewId): string {
  return view === 'dashboard' ? '/' : `/${view}`
}

export function getViewFromPath(pathname: string): ViewId {
  const raw = pathname.replace(/^\/+|\/+$/g, '').split('/')[0]
  const OLD_BOOKMARKS: Record<string, ViewId> = { supervisor: 'agent-architecture', positions: 'vendor-feeds', quant: 'covenants' }
  const segment = (OLD_BOOKMARKS[raw] ?? raw) as ViewId
  return VIEWS.includes(segment) ? segment : 'dashboard'
}
