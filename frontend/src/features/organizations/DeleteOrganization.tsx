import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import {
  type ActiveOrganization,
  type DeletionPreview,
  previewOrganizationDeletion,
  scheduleOrganizationDeletion,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { formatDate } from '../../lib/format'
import { BUTTON, DANGER_BUTTON, FIELD } from '../agents/styles'

interface Props {
  organization: ActiveOrganization
  /** The organization is suspended from now on: the parent reloads the organizations. */
  onScheduled: () => void
}

const count = (n: number, one: string, many = `${one}s`) => `${n} ${n < 2 ? one : many}`

/** Spec 030 (FR-1 to FR-3): an Owner asks for the deletion, after its date and three numbers. */
export function DeleteOrganization({ organization, onScheduled }: Props) {
  const [preview, setPreview] = useState<DeletionPreview | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const opener = useRef<HTMLButtonElement>(null)

  const onOpen = async () => {
    if (loading) return
    setLoading(true)
    setError(null)
    try {
      setPreview(await previewOrganizationDeletion(organization.id))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }

  return (
    <section className="space-y-2">
      <h3 className="font-semibold">Supprimer l'organisation</h3>
      <button
        ref={opener}
        type="button"
        hidden={preview !== null}
        aria-disabled={loading}
        onClick={() => void onOpen()}
        className="rounded-lg border border-danger px-4 py-2 text-danger"
      >
        Supprimer l'organisation
      </button>
      {loading && (
        <p role="status" className="text-sm text-muted">
          Chargement…
        </p>
      )}
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      {preview !== null && (
        <Confirmation
          organization={organization}
          preview={preview}
          onScheduled={onScheduled}
          onClose={() => {
            setPreview(null)
            // Shown again by this very change: focused once it is.
            requestAnimationFrame(() => opener.current?.focus())
          }}
        />
      )}
    </section>
  )
}

function Confirmation({
  organization,
  preview,
  onScheduled,
  onClose,
}: {
  organization: ActiveOrganization
  preview: DeletionPreview
  onScheduled: () => void
  onClose: () => void
}) {
  const [name, setName] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const field = useRef<HTMLInputElement>(null)
  const textId = useId()
  const fieldId = useId()
  useEffect(() => field.current?.focus(), [])

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (name !== organization.name || submitting) return
    setSubmitting(true)
    setError(null)
    try {
      await scheduleOrganizationDeletion(organization.id, name)
      onScheduled()
    } catch (err) {
      setError(errorMessage(err))
      setSubmitting(false)
    }
  }

  return (
    <form
      role="alertdialog"
      aria-label={`Supprimer « ${organization.name} » ?`}
      aria-describedby={textId}
      noValidate
      onSubmit={(e) => void onSubmit(e)}
      onKeyDown={(e) => {
        if (e.key !== 'Escape' || submitting) return
        e.stopPropagation()
        onClose()
      }}
      className="space-y-3.5 rounded-lg border border-warn bg-page p-4"
    >
      <p className="font-semibold wrap-anywhere">
        Supprimer «&nbsp;{organization.name}&nbsp;»&nbsp;?
      </p>
      <div id={textId} className="space-y-1 text-sm text-pretty text-muted">
        <p>
          {count(preview.members, 'membre')}, {count(preview.knowledge_bases, 'base')},{' '}
          {count(preview.documents, 'document')}
        </p>
        <p>
          L'accès est coupé tout de suite pour tout le monde. Tout sera effacé le{' '}
          {formatDate(preview.due_at)}. Vous pouvez annuler jusque-là.
        </p>
      </div>
      <div>
        <label htmlFor={fieldId} className="mb-1.5 block text-sm font-medium">
          Nom de l'organisation
        </label>
        <input
          ref={field}
          id={fieldId}
          value={name}
          autoComplete="off"
          spellCheck={false}
          onChange={(e) => setName(e.target.value)}
          className={FIELD}
        />
      </div>
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={name !== organization.name} className={DANGER_BUTTON}>
          Supprimer l'organisation
        </button>
        <button type="button" onClick={onClose} className={BUTTON}>
          Annuler
        </button>
      </div>
    </form>
  )
}
