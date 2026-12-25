import { type KeyboardEvent, type ReactNode, useEffect, useId, useRef } from 'react'
import { createPortal } from 'react-dom'
import { BUTTON, DARK_BUTTON } from '../agents/styles'
import { CopyButton } from '../chat/CopyButton'
import { type AddressWarning, type SafeAddress, addressWarnings } from './safeAddress'

interface Props {
  address: SafeAddress
  /** The text of the link. */
  text: string
  /** Closed, whatever the choice: the caller takes the focus back. */
  onClose: () => void
}

/**
 * The confirmation of a link of an answer, asked each time (FR-8, FR-9): the whole address and what
 * could mislead. The only `<a>` made from an answer is here; nothing is loaded before it is
 * followed, and the site learns nothing of Forge.
 */
export function LinkDialog({ address, text, onClose }: Props) {
  const introId = useId()
  const warningsId = useId()
  const box = useRef<HTMLDivElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)
  useEffect(() => cancel.current?.focus(), [])

  const warnings = addressWarnings(address, text)
  const site = address.address.indexOf('//') + 2

  const onKeyDown = (e: KeyboardEvent) => {
    // The screen behind has its own keys.
    e.stopPropagation()
    if (e.key === 'Escape') onClose()
    if (e.key !== 'Tab') return
    const stops = [...(box.current?.querySelectorAll<HTMLElement>('[tabindex="0"], button, a') ?? [])]
    const at = stops.findIndex((stop) => stop === document.activeElement)
    const next = e.shiftKey ? (at <= 0 ? stops.length - 1 : at - 1) : (at + 1) % stops.length
    e.preventDefault()
    stops[next]?.focus()
  }

  // Out of the answer: a paragraph cannot hold it.
  return createPortal(
    <div
      className="fixed inset-0 z-40 grid place-items-center bg-black/55 p-4"
      // Behind the window: it keeps the focus.
      onMouseDown={(e) => e.target === e.currentTarget && e.preventDefault()}
    >
      <div
        ref={box}
        role="alertdialog"
        aria-modal
        aria-label="Ouvrir ce lien ?"
        aria-describedby={warnings.length > 0 ? `${introId} ${warningsId}` : introId}
        tabIndex={-1}
        onKeyDown={onKeyDown}
        className="max-h-full w-full max-w-lg space-y-3 overflow-y-auto rounded-lg border border-line bg-page p-4 text-base leading-normal text-ink outline-none"
      >
        <p className="text-lg font-semibold">Ouvrir ce lien ?</p>
        <p id={introId} className="text-sm text-pretty text-muted">
          Il vient d'une réponse. Vérifiez l'adresse avant de l'ouvrir.
        </p>
        <p
          role="region"
          aria-label="Adresse entière"
          tabIndex={0}
          dir="ltr"
          className="max-h-40 overflow-y-auto rounded-md border border-line px-3 py-2 text-left text-muted break-all"
        >
          {address.address.slice(0, site)}
          <strong className="text-ink">{address.site}</strong>
          {address.address.slice(site + address.site.length)}
        </p>
        {warnings.length > 0 && (
          <ul id={warningsId} className="list-disc space-y-1 pl-5 text-sm text-warn">
            {warnings.map((warning) => (
              <li key={warning}>{warningText(warning, address)}</li>
            ))}
          </ul>
        )}
        <div className="flex flex-wrap items-start gap-2 pt-1">
          <button ref={cancel} type="button" onClick={onClose} className={BUTTON}>
            Annuler
          </button>
          <CopyButton text={address.address} label="Copier l'adresse" />
          <a
            href={address.address}
            target="_blank"
            rel="noopener noreferrer"
            referrerPolicy="no-referrer"
            onClick={onClose}
            className={`${DARK_BUTTON} relative`}
          >
            <span>
              Ouvrir <span className="sr-only">dans un nouvel onglet</span>
            </span>
          </a>
        </div>
      </div>
    </div>,
    document.body,
  )
}

function warningText(warning: AddressWarning, { hostname }: SafeAddress): ReactNode {
  switch (warning) {
    case 'other-address':
      return 'Le texte du lien ressemble à une autre adresse que celle-ci.'
    case 'ambiguous-name':
      return (
        <>
          Le nom du site contient des caractères qui peuvent en imiter d'autres. Sans ambiguïté, il
          s'écrit <strong className="break-all">{hostname}</strong>
        </>
      )
    case 'extra-information':
      return "L'adresse contient des informations après le nom de la page. Elles seraient transmises au site."
    case 'not-encrypted':
      return "La connexion à ce site n'est pas chiffrée."
  }
}
