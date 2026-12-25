import { useEffect, useRef, useState } from 'react'
import { getDriveLink } from '../../lib/api'
import { driveOpenUrl } from '../../lib/drive'
import { CITATION_STATUS_MESSAGES, GENERIC_ERROR, errorMessage } from '../../lib/errors'

interface Props {
  orgId: string
  kbId: string
  documentId: string
  /** Name of the file (untrusted, FR-63): React text only. */
  name: string
}

type OpenState =
  | { status: 'idle' }
  | { status: 'checking' }
  | { status: 'link'; url: URL }
  | { status: 'refused'; message: string }

/**
 * « Ouvrir dans Drive » (FR-49, P13, ADR-0007): asks the server, which checks live that I can open
 * the file; then shows the link, which the interface builds itself from a validated identifier on
 * the fixed address of Drive. The only link of the interface built from a Drive datum; anything
 * else than an identifier gives no link. A new tab, without opener nor referrer.
 */
export function OpenInDrive({ orgId, kbId, documentId, name }: Props) {
  const [state, setState] = useState<OpenState>({ status: 'idle' })
  const linkRef = useRef<HTMLAnchorElement>(null)

  // The link takes the place of the button that was used: it takes its focus too.
  useEffect(() => {
    if (state.status === 'link') linkRef.current?.focus()
  }, [state.status])

  const check = async () => {
    setState({ status: 'checking' })
    try {
      const view = await getDriveLink(orgId, kbId, documentId)
      if (view.status !== 'available') {
        setState({ status: 'refused', message: CITATION_STATUS_MESSAGES[view.status] })
        return
      }
      const url = driveOpenUrl(view.file_id)
      setState(url === null ? { status: 'refused', message: GENERIC_ERROR } : { status: 'link', url })
    } catch (error) {
      setState({ status: 'refused', message: errorMessage(error) })
    }
  }

  if (state.status === 'link') {
    return (
      <a
        ref={linkRef}
        href={state.url.href}
        target="_blank"
        rel="noopener noreferrer"
        referrerPolicy="no-referrer"
        aria-label={`Accéder à ${name} dans Drive (nouvel onglet)`}
        className="text-ink underline underline-offset-3"
      >
        Accéder au fichier (nouvel onglet)
      </a>
    )
  }
  return (
    <div className="space-y-1">
      <button
        type="button"
        disabled={state.status === 'checking'}
        onClick={() => void check()}
        aria-label={`Ouvrir ${name} dans Drive`}
        className="cursor-pointer rounded border border-edge px-2 py-1 text-sm whitespace-nowrap hover:bg-control disabled:cursor-default disabled:opacity-50"
      >
        Ouvrir dans Drive
      </button>
      {state.status === 'refused' && (
        <p role="alert" className="text-danger">
          {state.message}
        </p>
      )}
    </div>
  )
}
