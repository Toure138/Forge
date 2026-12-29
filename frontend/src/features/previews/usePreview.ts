import { createContext, useContext, useEffect, useState } from 'react'
import { ApiError, fetchPreview } from '../../lib/api'

/** Where the images come from: the server. The demonstration page gives its own (spec 028, P12). */
export const PreviewLoader = createContext<typeof fetchPreview>(fetchPreview)

export type Preview =
  | { status: 'loading' }
  | { status: 'ready'; url: string }
  /** `isGone`: the right was taken away, or the document deleted; not a failure of the network. */
  | { status: 'refused'; code: string; isGone: boolean }

const LOADING: Preview = { status: 'loading' }

/**
 * An image made by Forge, asked again at each mount (FR-20): nothing is remembered between two of
 * them, and its bytes are forgotten when it leaves the screen (FR-22).
 */
export function usePreview(orgId: string, previewId: string): Preview {
  const load = useContext(PreviewLoader)
  const [loaded, setLoaded] = useState<{ of: string; preview: Preview } | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    let url: string | null = null
    const settle = (preview: Preview) => setLoaded({ of: previewId, preview })
    load(orgId, previewId, controller.signal).then(
      (blob) => {
        if (controller.signal.aborted) return
        url = URL.createObjectURL(blob)
        settle({ status: 'ready', url })
      },
      (error: unknown) => {
        if (controller.signal.aborted) return
        const known = error instanceof ApiError ? error : null
        const isGone = known?.status === 403 || known?.status === 404
        settle({ status: 'refused', code: known?.code ?? 'unknown', isGone })
      },
    )
    return () => {
      controller.abort()
      if (url !== null) URL.revokeObjectURL(url)
    }
  }, [load, orgId, previewId])

  return loaded?.of === previewId ? loaded.preview : LOADING
}
