import { useOpenMyDrive } from '../../lib/driveNavigation'
import { SMALL_BUTTON } from '../agents/styles'

/** Direct access to « Mon Drive » (FR-43), to connect a Drive or renew its connection. */
export function OpenMyDriveButton() {
  const openMyDrive = useOpenMyDrive()
  if (openMyDrive === null) return null
  return (
    <button
      type="button"
      onClick={openMyDrive}
      className={SMALL_BUTTON}
    >
      Ouvrir Mon Drive
    </button>
  )
}
