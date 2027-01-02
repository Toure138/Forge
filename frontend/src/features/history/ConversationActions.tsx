import { type FormEvent, useRef, useState } from 'react'
import { deleteConversations, deleteConversation, renameConversation, type HistoryEntry } from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { MENU_CHOICE, PopMenu } from '../agents/PopMenu'
import { BUTTON, FIELD, MAIN_BUTTON, QUIET_DANGER } from '../agents/styles'
import { Icon } from '../layout/Icon'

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
  const trigger = useRef<HTMLElement>(null)

  /** The focus is on what asked: « Tout supprimer », or the menu, which has just closed. */
  const open = (next: Action) => {
    trigger.current = document.activeElement as HTMLElement | null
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
    {entry ? (
      <PopMenu
        button={<Icon name="more" className="size-4.5" />}
        buttonLabel={`Actions sur « ${entry.title} »`}
        buttonClass="grid size-9 cursor-pointer place-items-center rounded-full hover:bg-control-hover pointer-coarse:size-11"
        label="Que voulez-vous faire ?"
      >
        {(choose) => (
          <>
            <button type="button" onClick={choose(() => open('rename'))} className={MENU_CHOICE}>
              Renommer
            </button>
            <button type="button" onClick={choose(() => open('delete'))} className={`${MENU_CHOICE} text-danger`}>
              Supprimer
            </button>
          </>
        )}
      </PopMenu>
    ) : (
      <button type="button" className={QUIET_DANGER} onClick={() => open('all')}>
        Tout supprimer
      </button>
    )}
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
          <input id="history-title" autoFocus onFocus={(event) => event.target.select()} value={title} onChange={(event) => setTitle(event.target.value)}
            maxLength={100} className={FIELD} />
        </> : <p id="history-action-text">
          {action === 'all'
            ? count === 1
              ? 'Supprimer définitivement votre conversation dans cette organisation ?'
              : `Supprimer définitivement vos ${count ?? 0} conversations dans cette organisation ?`
            : 'Supprimer définitivement cette conversation ? Elle ne pourra pas être récupérée.'}
        </p>}
        {error && <p role="alert" className="text-danger">{error}</p>}
        <div className="flex flex-wrap justify-end gap-3">
          <button type="button" autoFocus={action !== 'rename'} onClick={() => close()} className={BUTTON}>Annuler</button>
          <button type="submit" aria-disabled={busy}
            disabled={action === 'rename' && (title.trim().length === 0 || title.trim().length > 100)}
            className={MAIN_BUTTON}>
            {busy ? 'En cours...' : action === 'rename' ? 'Enregistrer' : 'Supprimer'}
          </button>
        </div>
      </form>
    </div>}
  </>
}
