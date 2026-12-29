import { type ReactNode, useEffect, useEffectEvent } from 'react'
import type { PreviewRef } from '../../lib/api'
import { usePreview } from './usePreview'

interface Props {
  orgId: string
  image: PreviewRef
  /** Its replacement text (`previewLabel.ts`). */
  label: string
  /** The tallest it may be, as a CSS length; without it, as tall as the image. */
  maxHeight?: string
  /** Shown instead of an image that is refused. */
  refused: ReactNode
  /** The right was taken away, or the document deleted, since its number was given. */
  onGone?: () => void
}

/**
 * An image made by Forge, whole, in a place kept for it before it arrives: nothing moves (FR-28).
 * Its bytes come by `usePreview`, never by an address given to `<img>` (FR-21).
 */
export function PreviewImage({ orgId, image, label, maxHeight, refused, onGone }: Props) {
  const preview = usePreview(orgId, image.id)
  const isGone = preview.status === 'refused' && preview.isGone
  const tellGone = useEffectEvent(() => onGone?.())
  useEffect(() => {
    if (isGone) tellGone()
  }, [isGone])

  if (preview.status === 'refused') return refused
  const { width, height } = image
  const widths = [`${width}px`, '100%']
  if (maxHeight !== undefined) widths.push(`calc(${maxHeight} * ${width / height})`)
  return (
    <span
      style={{ width: `min(${widths.join(', ')})`, aspectRatio: `${width} / ${height}` }}
      className="block bg-control"
    >
      {preview.status === 'ready' && (
        <img src={preview.url} alt={label} className="block size-full" />
      )}
    </span>
  )
}
