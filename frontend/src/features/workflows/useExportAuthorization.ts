import { useGoogleAuthorization } from './useGoogleAuthorization'

export type { GoogleAuthorizationState as ExportAuthorizationState } from './useGoogleAuthorization'

export function useExportAuthorization(onAuthorized: () => void) {
  return useGoogleAuthorization('export', onAuthorized)
}
