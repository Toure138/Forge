import type { DriveNotice } from '../../lib/api'
import { isConnectionProblem } from '../../lib/drive'
import { DRIVE_NOTICE_MESSAGES } from '../../lib/errors'
import { OpenMyDriveButton } from './OpenMyDriveButton'

/**
 * FR-43: why the Drive documents are not used for me, whatever the question, with direct access to
 * « Mon Drive » when connecting solves it. Nothing else is ever said of them (FR-42).
 */
export function DriveNoticeBanner({ notice }: { notice: DriveNotice }) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <p role="status" className="text-amber-700">
        {DRIVE_NOTICE_MESSAGES[notice]}
      </p>
      {isConnectionProblem(notice) && <OpenMyDriveButton />}
    </div>
  )
}
