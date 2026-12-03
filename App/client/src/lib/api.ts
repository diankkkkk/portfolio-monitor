async function fetchJson<T>(url: string): Promise<T> {
  const res = await fetch(url)
  const payload = await res.json()
  if (!res.ok) throw new Error(payload.error ?? payload.detail ?? `Request failed (${res.status})`)
  return payload as T
}

export function getDocuments<T = any[]>(quarter?: string): Promise<T> {
  return fetchJson(`/api/portfolio/documents${quarter ? `?quarter=${encodeURIComponent(quarter)}` : ''}`)
}

export function getDocumentExtractions<T = any[]>(docId: string): Promise<T> {
  return fetchJson(`/api/portfolio/documents/extractions?doc_id=${encodeURIComponent(docId)}`)
}

export function getDocumentFileUrl(docId: string, quarter: string): string {
  return `/api/portfolio/documents/file?${new URLSearchParams({ doc_id: docId, quarter })}`
}
