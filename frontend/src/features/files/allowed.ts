import { createContext } from 'react'
import type { ActiveOrganization } from '../../lib/api'

/** Spec 036 (FR-15): may I download files made from my results, in the active organization. */
export const ResultFilesAllowed = createContext(false)

export function mayDownloadFiles(
  organization: Pick<ActiveOrganization, 'permissions' | 'result_files_enabled'>,
): boolean {
  return organization.permissions.includes('results:download') && organization.result_files_enabled
}
