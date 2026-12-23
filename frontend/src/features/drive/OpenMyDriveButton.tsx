import { useOpenMyDrive } from '../../lib/driveNavigation'

/** Direct access to « Mon Drive » (FR-43), to connect a Drive or renew its connection. */
export function OpenMyDriveButton() {
  const openMyDrive = useOpenMyDrive()
  if (openMyDrive === null) return null
  return (
    <button
      type="button"
      onClick={openMyDrive}
      className="rounded border border-edge bg-field px-2 py-1 text-sm text-ink"
    >
      Ouvrir Mon Drive
    </button>
  )
}
