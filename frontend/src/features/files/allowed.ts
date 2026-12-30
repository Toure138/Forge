import { createContext } from 'react'
import type { ActiveOrganization } from '../../lib/api'

/** Spec 036 (FR-15): may I download files made from my results, in the active organization. */
export const ResultFilesAllowed = createContext(false)

export function mayDownloadFiles(
  organization: Pick<ActiveOrganization, 'permissions' | 'result_files_enabled'>,
): boolean {
  return organization.permissions.includes('results:download') && organization.result_files_enabled
}

/** Specs 022 (FR-14) and 044 (FR-8): may I send my results to Google Docs and Sheets there. */
export const ResultExportAllowed = createContext(false)

export function mayExportResults(
  organization: Pick<ActiveOrganization, 'permissions' | 'result_export_enabled'>,
): boolean {
  return organization.permissions.includes('results:export') && organization.result_export_enabled
}
