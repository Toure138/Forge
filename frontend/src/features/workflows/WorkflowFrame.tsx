import { type ReactNode, useEffect, useRef } from 'react'
import { ROUND_BUTTON } from '../agents/styles'
import { Icon } from '../layout/Icon'
import { PageHeader } from '../layout/PageHeader'

interface Props {
  /** The name of a workflow is written by a user: plain text. */
  title: string
  /** Under the title: announced when it changes. */
  status?: string
  /** The main button of the screen. */
  action?: ReactNode
  /** The title takes the focus of the button that opened the screen, gone with its own. */
  takesFocus?: boolean
  onBack: () => void
  children: ReactNode
}

/** The header of the screens of a workflow, and their single column. */
export function WorkflowFrame({
  title,
  status = '',
  action,
  takesFocus = false,
  onBack,
  children,
}: Props) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (takesFocus) heading.current?.focus()
  }, [takesFocus])

  return (
    <div className="flex h-full flex-col">
      {/* On a phone, the status goes under the title and the button. */}
      <PageHeader className="gap-y-1.5 max-split:flex-wrap">
        <button
          type="button"
          aria-label="Retour aux agents"
          onClick={onBack}
          className={ROUND_BUTTON}
        >
          <Icon name="back" />
        </button>
        <div className="min-w-0 flex-1 max-split:contents">
          <h1
            ref={heading}
            tabIndex={-1}
            className="min-w-0 truncate text-xl leading-tight font-bold outline-none max-split:flex-1"
          >
            {title}
          </h1>
          <p
            role="status"
            className="text-sm text-muted max-split:order-last max-split:basis-full split:truncate"
          >
            {status}
          </p>
        </div>
        {action}
      </PageHeader>
      {/* `relative`: a hidden text must scroll with this part, not with the page. */}
      <div className="relative min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-180 px-4 pt-6 pb-12 split:px-7">{children}</div>
      </div>
    </div>
  )
}
