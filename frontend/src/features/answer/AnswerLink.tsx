import { type ReactNode, useRef, useState } from 'react'
import { LinkDialog } from './LinkDialog'
import type { SafeAddress } from './safeAddress'

interface Props {
  address: SafeAddress
  /** What the person reads: compared with the address before it is opened. */
  text: string
  children: ReactNode
}

/**
 * A link of an answer (FR-8, ADR-0017): a button, which opens nothing by itself. Never an `<a>`: a
 * middle click, a drag or « open in a new tab » would go around the confirmation.
 */
export function AnswerLink({ address, text, children }: Props) {
  const [asking, setAsking] = useState(false)
  const button = useRef<HTMLButtonElement>(null)

  const close = () => {
    setAsking(false)
    button.current?.focus()
  }

  return (
    <>
      <button
        ref={button}
        type="button"
        aria-haspopup="dialog"
        onClick={() => setAsking(true)}
        // An address reads from left to right, in an Arabic text too.
        dir={text === address.address ? 'ltr' : undefined}
        className="inline max-w-full cursor-pointer text-start wrap-anywhere underline decoration-edge underline-offset-4 hover:decoration-ink"
      >
        {children}
      </button>
      {asking && <LinkDialog address={address} text={text} onClose={close} />}
    </>
  )
}
