import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import { DRIVE_EXPORT_AUTHORIZE_URL, type ResultExportKind } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { BUTTON, DARK_BUTTON } from '../agents/styles'
import {
  type ExportChoice,
  type ExportDialogState,
  KIND_NAMES,
  type ResultContent,
  TITLE_MAX,
} from './useExport'
import { type ExportAuthorizationState, useExportAuthorization } from './useExportAuthorization'

interface Props {
  state: ExportDialogState
  content: ResultContent
  /** The title proposed: the name of the workflow and the date. */
  defaultTitle: string
  onSend: (choice: ExportChoice) => void
  /** The authorization was given in the window apart. */
  onAuthorized: () => void
  /** Annuler, Fermer or Escape: nothing is sent; the caller gives the focus back. */
  onClose: () => void
}

/** « 1 section », « 2 tableaux », « aucune source ». */
function counted(n: number, one: string, many: string, none: string): string {
  return n === 0 ? none : `${n} ${n === 1 ? one : many}`
}

/** « a, b et c ». */
function listed(parts: readonly string[]): string {
  return parts.length < 2 ? parts.join('') : `${parts.slice(0, -1).join(', ')} et ${parts.at(-1)}`
}

/** What the file will hold (FR-2): the numbers of the confirmation, never its text. */
function contentSentence(kind: ResultExportKind, content: ResultContent, withSources: boolean) {
  if (kind === 'spreadsheet') {
    const tabs = counted(content.tables, 'onglet', 'onglets', 'aucun onglet')
    return `Ce tableur contiendra ${tabs}, un par tableau. Les sources n’y figurent pas.`
  }
  const parts = [
    counted(content.sections, 'section', 'sections', 'aucune section'),
    counted(content.tables, 'tableau', 'tableaux', 'aucun tableau'),
  ]
  const hasSources = content.sources > 0
  if (hasSources && withSources) parts.push(counted(content.sources, 'source', 'sources', ''))
  const without = hasSources && !withSources ? ', sans les sources' : ''
  return `Ce document contiendra ${listed(parts)}${without}.`
}

const STATUS_OF_AUTHORIZATION: Partial<Record<ExportAuthorizationState['status'], string>> = {
  starting: 'Ouverture de la page de Google…',
  waiting:
    "Autorisez Forge dans la fenêtre de Google : l'envoi reprendra ensuite tout seul, avec ce titre.",
}

/**
 * The confirmation of one sending (spec 022, FR-2): the kind, the title (changeable, never blank),
 * what the file will hold, where it goes. Nothing leaves without « Envoyer », and one click sends
 * once. Without the authorization, « Envoyer » first opens Google's page in a window apart, said
 * before (FR-17); the sending then goes on with the same title (FR-22). After the sending, the link
 * to the file, validated; a failure says its message from the closed list, and the title stays.
 */
export function ExportDialog({
  state,
  content,
  defaultTitle,
  onSend,
  onAuthorized,
  onClose,
}: Props) {
  const headingId = useId()
  const placeId = useId()
  const titleId = useId()
  const errorId = useId()
  const heading = useRef<HTMLHeadingElement>(null)
  const link = useRef<HTMLAnchorElement>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  const [title, setTitle] = useState(defaultTitle)
  const [withSources, setWithSources] = useState(true)
  const [blankTitle, setBlankTitle] = useState(false)
  /** What the sending resumed after the authorization takes: the title as it is then. */
  const choice = useRef<ExportChoice>({ title, withSources })
  useEffect(() => {
    choice.current = { title, withSources }
  }, [title, withSources])

  const authorization = useExportAuthorization(() => {
    onAuthorized()
    onSend(choice.current)
  })
  const { kind } = state
  const sending = state.phase === 'sending'
  const authorizing =
    authorization.state.status === 'starting' || authorization.state.status === 'waiting'
  const busy = sending || authorizing
  const done = state.phase === 'done'

  useEffect(() => heading.current?.focus(), [])
  useEffect(() => {
    if (!done) return
    if (link.current !== null) link.current.focus()
    else closeButton.current?.focus()
  }, [done])

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (busy || state.phase !== 'ready') return
    if (title.trim() === '') {
      setBlankTitle(true)
      return
    }
    setBlankTitle(false)
    if (state.authorized) onSend({ title, withSources })
    else void authorization.start()
  }

  const status =
    state.phase === 'checking'
      ? 'Vérification du résultat…'
      : sending
        ? 'Envoi en cours…'
        : done
          ? `Le fichier est créé dans votre Google Drive.${state.url === null ? ' Ouvrez-le depuis votre Google Drive.' : ''}`
          : (STATUS_OF_AUTHORIZATION[authorization.state.status] ?? '')

  const failure =
    state.phase === 'ready' && state.failure !== null && !authorizing
      ? messageFor(state.failure)
      : authorization.state.status === 'failed'
        ? messageFor(authorization.state.code)
        : authorization.state.status === 'expired'
          ? "L'autorisation n'a pas été donnée à temps. Réessayez."
          : null

  return (
    <div
      role="dialog"
      aria-labelledby={headingId}
      aria-describedby={placeId}
      onKeyDown={(e) => {
        if (e.key !== 'Escape' || sending) return
        e.stopPropagation()
        onClose()
      }}
      className="space-y-3 rounded-lg border border-line bg-page p-4"
    >
      <h3 id={headingId} ref={heading} tabIndex={-1} className="font-semibold outline-none">
        Envoyer vers {KIND_NAMES[kind]}
      </h3>
      <p id={placeId} className="text-sm text-pretty text-muted">
        Le fichier sera créé dans votre Google Drive. Il ne sera visible que par vous tant que vous
        ne le partagez pas. Forge ne pourra plus le modifier ni le supprimer ensuite.
      </p>
      {state.phase !== 'checking' && !done && (
        <form noValidate onSubmit={submit} className="space-y-3">
          <div className="space-y-1">
            <label htmlFor={titleId} className="block text-sm font-medium">
              Titre du fichier
            </label>
            <input
              id={titleId}
              value={title}
              maxLength={TITLE_MAX}
              onChange={(e) => setTitle(e.target.value)}
              aria-invalid={blankTitle}
              aria-describedby={blankTitle ? errorId : undefined}
              className="w-full rounded-lg border border-edge bg-page px-3 py-2"
            />
            {blankTitle && (
              <p id={errorId} role="alert" className="text-sm text-danger">
                Donnez un titre au fichier.
              </p>
            )}
          </div>
          <p className="text-pretty">{contentSentence(kind, content, withSources)}</p>
          {kind === 'document' && content.sources > 0 && (
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={withSources}
                onChange={(e) => setWithSources(e.target.checked)}
                className="size-4"
              />
              Inclure les sources
            </label>
          )}
          {state.phase !== 'sending' && !state.authorized && (
            <p className="text-sm text-pretty">
              Avant cet envoi, Google vous demandera, dans une fenêtre à part, d'autoriser Forge à
              créer des fichiers dans votre Google Drive. Forge n'aura accès qu'aux fichiers qu'il
              crée lui-même.
            </p>
          )}
          {failure !== null && (
            <div className="space-y-2">
              <p role="alert" className="text-pretty text-danger">
                {failure}
              </p>
              {state.phase === 'ready' && !state.authorized && (
                <button
                  type="button"
                  onClick={() => void authorization.start()}
                  className={BUTTON}
                >
                  Autoriser Forge
                </button>
              )}
            </div>
          )}
          {authorization.state.status === 'waiting' && authorization.state.blocked && (
            <p className="text-sm text-pretty">
              Votre navigateur a bloqué la fenêtre.{' '}
              <a
                href={DRIVE_EXPORT_AUTHORIZE_URL}
                target="_blank"
                rel="opener"
                className="underline underline-offset-3"
              >
                Ouvrir la page de Google
              </a>
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <button type="submit" aria-disabled={busy} className={DARK_BUTTON}>
              Envoyer
            </button>
            <button
              type="button"
              aria-disabled={sending}
              onClick={() => {
                if (sending) return
                authorization.cancel()
                onClose()
              }}
              className={BUTTON}
            >
              Annuler
            </button>
          </div>
        </form>
      )}
      <p role="status" className="text-pretty empty:hidden">
        {status}
      </p>
      {done && (
        <div className="flex flex-wrap items-center gap-2">
          {state.url !== null && (
            <a
              ref={link}
              href={state.url.href}
              target="_blank"
              rel="noopener noreferrer"
              referrerPolicy="no-referrer"
              className={BUTTON}
            >
              Ouvrir dans {KIND_NAMES[kind]}
            </a>
          )}
          <button ref={closeButton} type="button" onClick={onClose} className={BUTTON}>
            Fermer
          </button>
        </div>
      )}
    </div>
  )
}
