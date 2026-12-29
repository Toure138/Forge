import { type FormEvent, useRef, useState } from 'react'
import { deleteConversations, deleteConversation, renameConversation, type HistoryEntry } from '../../lib/api'
import { errorMessage } from '../../lib/errors'

type Action = 'rename' | 'delete' | 'all'
interface Props {
  orgId: string
  entry?: HistoryEntry
  count?: number
  onDone: (message: string) => Promise<void>
}

export function ConversationActions({ orgId, entry, count, onDone }: Props) {
  const [action, setAction] = useState<Action | null>(null)
  const [title, setTitle] = useState(entry?.title ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const trigger = useRef<HTMLButtonElement>(null)

  const open = (next: Action, button: HTMLButtonElement) => {
    trigger.current = button
    setTitle(entry?.title ?? '')
    setError('')
    setAction(next)
  }
  const close = (restoreFocus = true) => {
    setAction(null)
    setError('')
    if (restoreFocus) setTimeout(() => trigger.current?.focus(), 0)
  }
  const confirm = async (event: FormEvent) => {
    event.preventDefault()
    if (busy || action === null) return
    setBusy(true)
    setError('')
    try {
      if (action === 'rename' && entry) {
        await renameConversation(orgId, entry.id, title.trim())
        await onDone('Conversation renommée.')
      } else if (action === 'delete' && entry) {
        await deleteConversation(orgId, entry.id)
        await onDone('Conversation supprimée.')
      } else if (action === 'all') {
        const result = await deleteConversations(orgId)
        await onDone(result.deleted === 1 ? '1 conversation supprimée.' : `${result.deleted} conversations supprimées.`)
      }
      close(false)
    } catch (reason) {
      setError(errorMessage(reason))
    } finally {
      setBusy(false)
    }
  }

  const keepFocus = (event: React.KeyboardEvent<HTMLFormElement>) => {
    if (event.key === 'Escape' && !busy) close()
    if (event.key !== 'Tab') return
    const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLElement>('input, button:not([disabled])'))
    const first = buttons[0]
    const last = buttons[buttons.length - 1]
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault()
      last?.focus()
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault()
      first?.focus()
    }
  }

  return <>
    {entry ? <div className="mt-3 flex flex-wrap gap-3">
      <button type="button" aria-describedby={`title-${entry.id}`} className="min-h-11 underline" onClick={(event) => open('rename', event.currentTarget)}>
        Renommer
      </button>
      <button type="button" aria-describedby={`title-${entry.id}`} className="min-h-11 underline" onClick={(event) => open('delete', event.currentTarget)}>
        Supprimer
      </button>
    </div> : <button type="button" className="min-h-11 rounded-lg border border-line px-4"
      onClick={(event) => open('all', event.currentTarget)}>Tout supprimer</button>}
    {action && <div role="alertdialog" aria-modal="true" aria-labelledby="history-action-title"
      aria-describedby={action === 'rename' ? undefined : 'history-action-text'}
      className="fixed inset-0 z-50 grid place-items-center bg-black/65 p-4">
      <form onSubmit={(event) => void confirm(event)} onKeyDown={keepFocus}
        className="w-full max-w-md space-y-4 rounded-xl bg-page p-6 text-ink">
        <h2 id="history-action-title" className="text-lg font-bold">
          {action === 'rename' ? 'Renommer la conversation' : action === 'all' ? 'Tout supprimer' : 'Supprimer la conversation'}
        </h2>
        {action === 'rename' ? <>
          <label htmlFor="history-title">Nouveau titre</label>
          <input id="history-title" value={title} onChange={(event) => setTitle(event.target.value)}
            maxLength={100} className="min-h-11 w-full rounded-lg border border-line px-3" />
        </> : <p id="history-action-text">
          {action === 'all'
            ? count === 1
              ? 'Supprimer définitivement votre conversation dans cette organisation ?'
              : `Supprimer définitivement vos ${count ?? 0} conversations dans cette organisation ?`
            : 'Supprimer définitivement cette conversation ? Elle ne pourra pas être récupérée.'}
        </p>}
        {error && <p role="alert" className="text-danger">{error}</p>}
        <div className="flex flex-wrap justify-end gap-3">
          <button type="button" autoFocus onClick={() => close()} className="min-h-11 rounded-lg border border-line px-4">Annuler</button>
          <button type="submit" aria-disabled={busy}
            disabled={action === 'rename' && (title.trim().length === 0 || title.trim().length > 100)}
            className="min-h-11 rounded-lg bg-brand px-4 text-on-brand">
            {busy ? 'En cours...' : action === 'rename' ? 'Enregistrer' : 'Supprimer'}
          </button>
        </div>
      </form>
    </div>}
  </>
}
