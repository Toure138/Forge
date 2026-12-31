import { type ReactNode, useState } from 'react'
import { leaveOrganization } from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { ConfirmBox } from '../agents/ConfirmBox'
import { QUIET_DANGER } from '../agents/styles'

interface Props {
  organization: { id: string; name: string }
  onLeft: () => void
  /** What leaving does, when it must be said. */
  children?: ReactNode
}

/** « Quitter l'organisation », then its confirmation. */
export function LeaveOrganization({ organization, onLeft, children }: Props) {
  const [confirming, setConfirming] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const onConfirm = async () => {
    setError(null)
    setSubmitting(true)
    try {
      await leaveOrganization(organization.id)
      onLeft()
    } catch (err) {
      setError(errorMessage(err))
      setConfirming(false)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="space-y-2">
      <button
        type="button"
        hidden={confirming}
        onClick={() => setConfirming(true)}
        className={QUIET_DANGER}
      >
        Quitter l'organisation
      </button>
      {confirming && (
        <ConfirmBox
          title={`Quitter « ${organization.name} » ?`}
          confirmLabel="Confirmer le départ"
          cancelLabel="Annuler"
          busy={submitting}
          onConfirm={() => void onConfirm()}
          onCancel={() => setConfirming(false)}
        >
          {children}
        </ConfirmBox>
      )}
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  )
}
