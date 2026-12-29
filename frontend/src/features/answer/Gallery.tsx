import { type KeyboardEvent, useRef, useState } from 'react'
import type { CitedSource, GivenBlock } from '../../lib/api'
import type { CitationMarkers } from '../chat/AnswerText'
import { PreviewImage } from '../previews/PreviewImage'
import { galleryLabel } from '../previews/previewLabel'
import { isTheGallery } from './answerBlocks'

interface Props extends Pick<CitationMarkers, 'openNumber'> {
  orgId: string
  blocks: readonly GivenBlock[]
  /** The verified sources of the answer: the names of the images are there. */
  sources: readonly CitedSource[]
  onCite: NonNullable<CitationMarkers['onCite']>
}

/**
 * The images that a verified answer cites (spec 028, FR-13, FR-14): each opens its source. Made by
 * the server alone; what an answer writes never makes one (FR-17). One stop for « Tab », then the
 * arrows.
 */
export function Gallery({ orgId, blocks, sources, openNumber, onCite }: Props) {
  const [stop, setStop] = useState(0)
  const list = useRef<HTMLUListElement>(null)
  const gallery = blocks.find(isTheGallery)
  if (gallery === undefined) return null
  const { items, more } = gallery

  const onKeyDown = (e: KeyboardEvent) => {
    const to = {
      ArrowRight: stop + 1,
      ArrowDown: stop + 1,
      ArrowLeft: stop - 1,
      ArrowUp: stop - 1,
      Home: 0,
      End: items.length - 1,
    }[e.key]
    if (to === undefined) return
    e.preventDefault()
    const next = Math.min(Math.max(to, 0), items.length - 1)
    setStop(next)
    list.current?.querySelectorAll('button')[next]?.focus()
  }

  return (
    <div className="mt-4">
      <ul
        ref={list}
        role="list"
        aria-label="Images citées"
        onKeyDown={onKeyDown}
        className="flex flex-wrap gap-2"
      >
        {items.map(({ n, image }, i) => {
          const name = sources.find((source) => source.n === n)?.document_name
          const label = galleryLabel(i + 1, items.length, name)
          return (
            <li key={image.id}>
              <button
                type="button"
                aria-label={`${label}. Ouvrir la source ${n}`}
                tabIndex={i === stop ? 0 : -1}
                onFocus={() => setStop(i)}
                onClick={(e) => onCite(n, e.currentTarget)}
                className={`flex w-33 cursor-pointer flex-col gap-1 rounded-lg border p-1.5 text-sm hover:bg-control ${
                  n === openNumber ? 'border-brand' : 'border-line'
                }`}
              >
                <span className="grid h-24 w-full place-items-center overflow-hidden">
                  <PreviewImage
                    orgId={orgId}
                    image={image}
                    label={label}
                    maxHeight="6rem"
                    refused={<span className="text-muted">Indisponible</span>}
                  />
                </span>
                <span className="text-muted">Source {n}</span>
              </button>
            </li>
          )
        })}
      </ul>
      {more > 0 && (
        <p className="mt-2 text-sm text-muted">
          {more === 1 ? '1 autre image dans les sources' : `${more} autres images dans les sources`}
        </p>
      )}
    </div>
  )
}
