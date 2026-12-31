import { useContext } from 'react'
import { CompanyDataAllowed, PublicDataAllowed } from '../applications/allowed'
import type { AttachmentsOf } from './useAttachments'

/** What « Outils » offers to take into a discussion; nothing that would then be refused. */
export interface Pickers {
  onPublicData?: () => void
  onCompanyData?: () => void
}

export function usePickers({ pick }: AttachmentsOf, canAdd: boolean): Pickers {
  const [publicData, companyData] = [useContext(PublicDataAllowed), useContext(CompanyDataAllowed)]
  if (!canAdd) return {}
  return {
    ...(publicData && { onPublicData: () => pick({ what: 'public' }) }),
    ...(companyData && { onCompanyData: () => pick({ what: 'company' }) }),
  }
}
