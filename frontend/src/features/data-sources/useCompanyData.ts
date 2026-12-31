import { useEffect, useState } from 'react'
import { type ActiveOrganization, listDataSources } from '../../lib/api'

/**
 * Is a table open to me (spec 052, FR-8): asked again on the way back to the chat, since an
 * administrator may have just opened one. When it is not known, nothing is offered.
 */
export function useCompanyData(
  { id, permissions }: Pick<ActiveOrganization, 'id' | 'permissions'>,
  inChat: boolean,
): boolean {
  const [known, setKnown] = useState<{ org: string; hasSome: boolean } | null>(null)
  const mayAttach = permissions.includes('attachments:add')
  useEffect(() => {
    if (!mayAttach || !inChat) return
    let isCurrent = true
    const tell = (hasSome: boolean) => isCurrent && setKnown({ org: id, hasSome })
    listDataSources(id).then(
      (sources) => tell(sources.some(({ tables }) => tables.length > 0)),
      () => tell(false),
    )
    return () => {
      isCurrent = false
    }
  }, [id, mayAttach, inChat])
  return mayAttach && known?.org === id && known.hasSome
}
