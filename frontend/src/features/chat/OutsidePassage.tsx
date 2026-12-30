import type { RefObject } from 'react'
import type { ToolSource } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { PERSONAL_SOURCES, personalTitle } from '../../lib/personalSources'
import { PassageFrame, PassagePaper } from './PassageFrame'
import type { OpenedPersonal } from './useCitationViewer'

interface Frame {
  titleRef: RefObject<HTMLParagraphElement | null>
  onBack?: () => void
  onClose?: () => void
}

/** What an external tool answered (spec 044, FR-12), kept with the result. Untrusted: plain text. */
export function ToolPassage({ source, ...frame }: Frame & { source: ToolSource }) {
  const { n, server, tool, called_at, extract, cut } = source
  return (
    <PassageFrame
      {...frame}
      n={n}
      about={
        <div className="leading-snug wrap-anywhere">
          <p className="font-semibold">{server}</p>
          <p className="text-sm text-muted">Outil externe : {tool}</p>
          <p className="text-sm text-muted">Appelé le {formatDateTime(called_at)}</p>
        </div>
      }
    >
      <PassagePaper text={extract} />
      {cut && <p className="mx-auto mt-3 max-w-150 text-sm text-warn">Réponse coupée</p>}
    </PassageFrame>
  )
}

/** An email or an event, read again at Google at each opening (spec 044, FR-14). */
export function PersonalPassage({ opened, ...frame }: Frame & { opened: OpenedPersonal }) {
  const { n, item, found } = opened
  const { title, detail } = personalTitle(item, found)
  return (
    <PassageFrame
      {...frame}
      n={n}
      about={
        <div className="leading-snug wrap-anywhere">
          <p className="font-semibold">{title}</p>
          {detail !== '' && <p className="text-sm text-muted">{detail}</p>}
        </div>
      }
    >
      {found == null ? (
        <p role="status" className="px-2">
          {found === undefined ? 'Lecture…' : PERSONAL_SOURCES[item.source].gone}
        </p>
      ) : (
        <PassagePaper text={found.text} />
      )}
    </PassageFrame>
  )
}
