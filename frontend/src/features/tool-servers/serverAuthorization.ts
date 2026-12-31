import {
  TOOL_SERVER_AUTHORIZE_URL,
  getApplications,
  startToolServerConnection,
} from '../../lib/api'
import type { Authorization } from '../workflows/useGoogleAuthorization'

/** My agreement at the publisher of a server (spec 056, FR-3). `isGiven`: for an administrator,
 *  who also connects to a server that nobody else may use yet. */
export const serverAuthorization = (
  orgId: string,
  serverId: string,
  isGiven = async () =>
    (await getApplications(orgId)).applications.some(
      ({ server_id, state }) => server_id === serverId && state === 'ready',
    ),
): Authorization => ({
  authorizeUrl: TOOL_SERVER_AUTHORIZE_URL,
  start: () => startToolServerConnection(orgId, serverId),
  isGiven,
})
