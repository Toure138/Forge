import { createContext } from 'react'
import type { ActiveOrganization } from '../../lib/api'

/** Spec 051 (FR-10): may I take a public file into a discussion, in the active organization. */
export const PublicDataAllowed = createContext(false)

/** Spec 052 (FR-8): is a database of the organization open to me. */
export const CompanyDataAllowed = createContext(false)

/** Spec 053 (FR-1): may I take a file of my Drive into a discussion, once connected. */
export const DriveFilesAllowed = createContext(false)

export function mayUsePublicData(
  organization: Pick<ActiveOrganization, 'permissions' | 'public_data'>,
): boolean {
  return organization.permissions.includes('attachments:add') && organization.public_data
}
