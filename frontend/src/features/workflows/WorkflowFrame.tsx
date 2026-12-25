import { type ReactNode, useLayoutEffect, useRef } from 'react'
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
  /** Where `onBack` leads. */
  backLabel?: string
  /**
   * The right part of a large screen is kept for the source that is opened (`Citations`), as in
   * `ChatFrame`: nothing around them may then be positioned.
   */
  withSources?: boolean
  children: ReactNode
}

/** The header of the screens of a workflow, and their single column. */
export function WorkflowFrame({
  title,
  status = '',
  action,
  takesFocus = false,
  onBack,
  backLabel = 'Retour aux agents',
  withSources = false,
  children,
}: Props) {
  const heading = useRef<HTMLHeadingElement>(null)
  useLayoutEffect(() => {
    if (takesFocus) heading.current?.focus()
  }, [takesFocus])

  return (
    <div
      className={`relative isolate flex h-full flex-col [--source:0%] ${withSources ? 'split:[--source:46%]' : ''}`}
    >
      {/* On a phone, a title beside no button takes two lines; otherwise it goes under the buttons. The status is last. */}
      <PageHeader className="mr-(--source) gap-y-1.5 max-split:flex-wrap">
        <button
          type="button"
          aria-label={backLabel}
          onClick={onBack}
          className={ROUND_BUTTON}
        >
          <Icon name="back" />
        </button>
        <div className="min-w-0 flex-1 max-split:contents">
          <h1
            ref={heading}
            tabIndex={-1}
            className={`min-w-0 text-xl leading-tight font-bold outline-none max-split:line-clamp-2 max-split:wrap-anywhere split:truncate ${action ? 'max-split:order-1 max-split:basis-full' : 'max-split:flex-1'}`}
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
        {action && <div className="shrink-0 max-split:ml-auto">{action}</div>}
      </PageHeader>
      {/* `relative`: a hidden text must scroll with this part, not with the page. */}
      <div
        className={`mr-(--source) min-h-0 flex-1 overflow-y-auto ${withSources ? '' : 'relative'}`}
      >
        <div className="mx-auto max-w-180 px-4 pt-6 pb-12 split:px-7">{children}</div>
      </div>
      {withSources && (
        <div className="absolute inset-y-0 right-0 hidden w-(--source) items-center justify-center border-l border-line bg-desk p-6 text-center text-muted split:flex">
          <p>Ouvrez une source pour la lire ici.</p>
        </div>
      )}
    </div>
  )
}
