import { ApiError } from '../../lib/api'
import { isConnectionProblem } from '../../lib/drive'
import { errorMessage } from '../../lib/errors'
import { OpenMyDriveButton } from './OpenMyDriveButton'

/** A refused or failed Drive action: its own message, and direct access to « Mon Drive » when the
 * connection is the cause. */
export function DriveErrorAlert({ error }: { error: unknown }) {
  return (
    <div className="space-y-1">
      <p role="alert" className="text-sm text-red-600">
        {errorMessage(error)}
      </p>
      {error instanceof ApiError && isConnectionProblem(error.code) && <OpenMyDriveButton />}
    </div>
  )
}
