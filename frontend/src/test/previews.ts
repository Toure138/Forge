import { vi } from 'vitest'
import type { PreviewRef } from '../lib/api'
import type { Handler } from './fetch'

/** Images made by Forge (spec 028), for the tests of the screens. */
export const previewId = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`
export const previewRoute = (n: number) => `GET /api/previews/${previewId(n)}`
export const previewRef = (n: number, width = 800, height = 600): PreviewRef => ({
  id: previewId(n),
  width,
  height,
})
export const jpeg: Handler = () =>
  new Response(new Uint8Array([0xff, 0xd8, 0xff]), { headers: { 'Content-Type': 'image/jpeg' } })

const { createObjectURL, revokeObjectURL } = URL

/** jsdom has no object URLs: `blob:made-1`, `blob:made-2`…; `restore` puts back what was there. */
export function stubObjectUrls() {
  let made = 0
  const revoked: string[] = []
  URL.createObjectURL = vi.fn(() => `blob:made-${++made}`)
  URL.revokeObjectURL = (url) => void revoked.push(url)
  const restore = () => {
    URL.createObjectURL = createObjectURL
    URL.revokeObjectURL = revokeObjectURL
  }
  return { revoked, made: () => made, restore }
}
