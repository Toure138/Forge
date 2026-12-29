import { type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { PreviewRef } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { BUTTON } from '../agents/styles'
import { PreviewImage } from './PreviewImage'

interface Shown {
  orgId: string
  image: PreviewRef
  label: string
  /** The image is out of reach since its number was given; the window closes. */
  onGone?: () => void
}

/**
 * What opens the image in a window (« Agrandir »), and takes the focus back when it closes. The
 * window asks the server again: the rights may have changed (FR-20).
 */
export function EnlargeButton({
  children,
  className,
  onGone,
  ...shown
}: Shown & { children: ReactNode; className: string }) {
  const [isOpen, setIsOpen] = useState(false)
  const button = useRef<HTMLButtonElement>(null)
  const close = () => {
    setIsOpen(false)
    button.current?.focus()
  }
  return (
    <>
      <button
        ref={button}
        type="button"
        aria-label={`Agrandir : ${shown.label}`}
        onClick={() => setIsOpen(true)}
        className={className}
      >
        {children}
      </button>
      {isOpen && (
        <PreviewDialog
          {...shown}
          onClose={close}
          onGone={
            onGone &&
            (() => {
              close()
              onGone()
            })
          }
        />
      )}
    </>
  )
}

/** The image at its size; only its zone scrolls, by the keyboard too. */
function PreviewDialog({ orgId, image, label, onClose, onGone }: Shown & { onClose: () => void }) {
  const closeButton = useRef<HTMLButtonElement>(null)
  const zone = useRef<HTMLDivElement>(null)
  useEffect(() => closeButton.current?.focus(), [])

  const onKeyDown = (e: KeyboardEvent) => {
    // The screen behind has its own keys.
    e.stopPropagation()
    if (e.key === 'Escape') onClose()
    if (e.key !== 'Tab') return
    e.preventDefault()
    const isInZone = document.activeElement === zone.current
    ;(isInZone ? closeButton : zone).current?.focus()
  }

  // Out of the answer: a paragraph cannot hold it.
  return createPortal(
    <div
      className="fixed inset-0 z-40 grid place-items-center bg-black/55 p-2 split:p-6"
      // Behind the window: it keeps the focus.
      onMouseDown={(e) => e.target === e.currentTarget && e.preventDefault()}
    >
      <div
        role="dialog"
        aria-modal
        aria-label={label}
        tabIndex={-1}
        onKeyDown={onKeyDown}
        className="flex max-h-full max-w-full min-w-0 flex-col overflow-hidden rounded-lg border border-line bg-page text-base leading-normal text-ink outline-none"
      >
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-line px-3 py-2">
          <p className="line-clamp-2 min-w-0 font-semibold wrap-anywhere">{label}</p>
          <button ref={closeButton} type="button" onClick={onClose} className={BUTTON}>
            Fermer
          </button>
        </div>
        <div
          ref={zone}
          role="region"
          aria-label="Image agrandie"
          tabIndex={0}
          className="min-h-0 flex-1 overflow-auto overscroll-contain -outline-offset-2"
        >
          <div style={{ width: image.width }}>
            <PreviewImage
              orgId={orgId}
              image={image}
              label={label}
              onGone={onGone}
              refused={
                <p role="alert" className="max-w-[80vw] p-4 text-danger">
                  {messageFor('preview_not_found')}
                </p>
              }
            />
          </div>
        </div>
      </div>
    </div>,
    document.body,
  )
}
