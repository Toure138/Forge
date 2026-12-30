import type { RefObject } from 'react'
import type { WebSource } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { AnswerLink } from '../answer/AnswerLink'
import { safeAddress } from '../answer/safeAddress'
import { PassageFrame, PassagePaper } from './PassageFrame'

interface Props {
  source: WebSource
  titleRef: RefObject<HTMLParagraphElement | null>
  onBack?: () => void
  onClose?: () => void
}

/**
 * A page of the web that a result cites (spec 037, FR-11): what was read of it that day, never read
 * again. All of it is untrusted: React text only, and its address opens once confirmed.
 */
export function WebPassage({ source, titleRef, onBack, onClose }: Props) {
  const { n, site, title, address, read_at, extract } = source
  const safe = safeAddress(address)
  return (
    <PassageFrame
      n={n}
      titleRef={titleRef}
      onBack={onBack}
      onClose={onClose}
      about={
        <div className="leading-snug wrap-anywhere">
          <p className="font-semibold">{title || site}</p>
          <p className="text-sm text-muted">Web : {site}</p>
          <p className="text-sm text-muted">Page lue le {formatDateTime(read_at)}</p>
        </div>
      }
    >
      <div className="mx-auto mb-4 max-w-150 text-[0.9375rem]">
        {safe === undefined ? (
          <p className="break-all">{address}</p>
        ) : (
          <AnswerLink address={safe} text={address}>
            {address}
          </AnswerLink>
        )}
      </div>
      <PassagePaper text={extract} />
    </PassageFrame>
  )
}
