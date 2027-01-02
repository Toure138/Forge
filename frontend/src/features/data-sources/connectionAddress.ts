import type { DataSourceKind } from '../../lib/api'

export interface ConnectionAddress {
  kind: DataSourceKind
  /** « host:port », as the addresses allowed are written. */
  host: string
  database: string
  username: string
  password: string
}

/** « postgresql://user:password@host:5432/base », as every host of databases gives it, or null. */
export function connectionAddressOf(text: string): ConnectionAddress | null {
  if (!/^postgres(ql)?:\/\//i.test(text.trim())) return null
  try {
    const url = new URL(text.trim())
    const host = url.hostname.toLowerCase()
    if (host === '') return null
    return {
      kind: /\.supabase\.(co|com)$/.test(host) ? 'supabase' : 'postgresql',
      host: `${host}:${url.port === '' ? '5432' : url.port}`,
      database: decodeURIComponent(url.pathname.slice(1)),
      username: decodeURIComponent(url.username),
      password: decodeURIComponent(url.password),
    }
  } catch {
    return null
  }
}
