import { useContext } from 'react'
import { CompanyDataAllowed, DriveFilesAllowed, PublicDataAllowed } from '../applications/allowed'
import type { AttachmentsOf } from './useAttachments'

/** What « Outils » offers to take into a discussion; nothing that would then be refused. */
export interface Pickers {
  onDrive?: () => void
  onPublicData?: () => void
  onCompanyData?: () => void
}

export function usePickers({ pick }: AttachmentsOf, canAdd: boolean): Pickers {
  const [publicData, companyData] = [useContext(PublicDataAllowed), useContext(CompanyDataAllowed)]
  const drive = useContext(DriveFilesAllowed)
  if (!canAdd) return {}
  return {
    ...(drive && { onDrive: () => pick({ what: 'drive' }) }),
    ...(publicData && { onPublicData: () => pick({ what: 'public' }) }),
    ...(companyData && { onCompanyData: () => pick({ what: 'company' }) }),
  }
}
