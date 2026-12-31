import { useEffect, useId, useState } from 'react'
import {
  type Attachment,
  type KnowledgeBaseMember,
  type KnowledgeBaseSummary,
  keepAttachment,
  listKnowledgeBaseMembers,
  listKnowledgeBases,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { BUTTON, DARK_BUTTON, FIELD } from '../agents/styles'

interface Props {
  orgId: string
  conversationId: string
  file: Attachment
  onClose: () => void
  /** The name of the base (untrusted, plain text). */
  onKept: (base: string) => void
}

/** Where this file may be put: the server decides again (`kb:write`, and the level of the base). */
const accepts = (file: Attachment) => (base: KnowledgeBaseSummary) =>
  base.my_role !== 'reader' && (file.level === 'standard' || base.level === 'confidential')

/**
 * « Garder » a file read at once (spec 047, FR-10): the base, who will read it there, then the
 * confirmation. Nothing is copied nor indexed before.
 */
export function KeepAttachment({ orgId, conversationId, file, onClose, onKept }: Props) {
  const id = useId()
  const [bases, setBases] = useState<KnowledgeBaseSummary[] | null>(null)
  const [chosen, setChosen] = useState('')
  const [members, setMembers] = useState<{ base: string; all: KnowledgeBaseMember[] } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [isKeeping, setIsKeeping] = useState(false)

  useEffect(() => {
    let active = true
    listKnowledgeBases(orgId)
      .then((all) => active && setBases(all.filter(accepts(file))))
      .catch((e: unknown) => active && setError(errorMessage(e)))
    return () => {
      active = false
    }
  }, [orgId, file])

  useEffect(() => {
    if (chosen === '') return
    let active = true
    listKnowledgeBaseMembers(orgId, chosen)
      .then((all) => active && setMembers({ base: chosen, all }))
      .catch((e: unknown) => active && setError(errorMessage(e)))
    return () => {
      active = false
    }
  }, [orgId, chosen])

  const readers = members !== null && members.base === chosen ? members.all : null
  const isReady = readers !== null && !isKeeping

  const keep = async () => {
    if (!isReady) return
    setIsKeeping(true)
    setError(null)
    try {
      await keepAttachment(orgId, chosen, conversationId, file.id)
      onKept(bases?.find((base) => base.id === chosen)?.name ?? '')
    } catch (e) {
      setError(errorMessage(e))
      setIsKeeping(false)
    }
  }

  return (
    <div
      role="dialog"
      aria-label={`Garder ${file.name}`}
      onKeyDown={(e) => {
        if (e.key !== 'Escape') return
        e.stopPropagation()
        onClose()
      }}
      className="mt-2 space-y-3"
    >
      {bases !== null && bases.length === 0 && (
        <p className="text-sm">Aucune base où déposer ce fichier.</p>
      )}
      {(bases === null || bases.length > 0) && (
        <>
          <label htmlFor={`${id}-base`} className="sr-only">
            Base
          </label>
          <select
            id={`${id}-base`}
            autoFocus
            value={chosen}
            onChange={(e) => {
              setChosen(e.target.value)
              setError(null)
            }}
            className={FIELD}
          >
            <option value="" disabled>
              Choisir une base
            </option>
            {bases?.map((base) => (
              <option key={base.id} value={base.id}>
                {base.name}
              </option>
            ))}
          </select>
        </>
      )}
      {readers !== null && (
        <p role="status" className="text-sm wrap-anywhere">
          {`Lisible par ${readers.map((member) => member.name).join(', ')}, jusqu’à sa suppression.`}
        </p>
      )}
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={onClose} className={BUTTON}>
          Annuler
        </button>
        <button
          type="button"
          aria-disabled={!isReady}
          onClick={() => void keep()}
          className={`${DARK_BUTTON} aria-disabled:cursor-default aria-disabled:bg-control aria-disabled:text-muted`}
        >
          {isKeeping ? 'Enregistrement…' : 'Garder'}
        </button>
      </div>
    </div>
  )
}
