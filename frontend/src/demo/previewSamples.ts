import type {
  Attachment,
  CitationView,
  CitedSource,
  GalleryBlock,
  PassageAddress,
  PreviewRef,
  SourcePreview,
} from '../lib/api'

/** Made-up images (spec 028, T024): drawn here, never asked to a server. */
const SIZES: Record<string, readonly [number, number]> = {
  photo: [1600, 1067],
  plan: [1131, 1600],
  tall: [120, 1600],
  wide: [1600, 70],
  trap: [900, 900],
}

const full = (name: string): PreviewRef => {
  const [width, height] = SIZES[name] ?? [320, 240]
  return { id: name, width, height }
}

const small = (name: string): PreviewRef => {
  const { width, height } = full(name)
  const scale = 320 / Math.max(width, height)
  return {
    id: `small-${name}`,
    width: Math.max(1, Math.round(width * scale)),
    height: Math.max(1, Math.round(height * scale)),
  }
}

/** The server, played by the page. */
export async function drawPreview(_orgId: string, id: string): Promise<Blob> {
  const name = id.replace(/^small-/, '')
  const { width, height } = id === name ? full(name) : small(name)
  const drawing = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}">
<rect width="100%" height="100%" fill="#d9e4e8"/><rect y="65%" width="100%" height="35%" fill="#8fa98f"/>
<rect x="20%" y="30%" width="45%" height="45%" fill="#b5654a"/><circle cx="82%" cy="18%" r="6%" fill="#f0c75e"/></svg>`
  return new Blob([drawing], { type: 'image/svg+xml' })
}

export const TRAPPED_NAME = '<img src=x onerror=alert(1)>\u202Egnp.nalp'

const NOWHERE: PassageAddress = {
  location_kind: 'none',
  page_start: null,
  page_end: null,
  heading_path: [],
}
const onPage = (page: number): PassageAddress => ({
  location_kind: 'page',
  page_start: page,
  page_end: page,
  heading_path: [],
})

interface Case {
  name: string
  address?: PassageAddress
  text: string
  preview: SourcePreview | null
}
const image = (id: string): SourcePreview => ({
  status: 'available',
  label: 'image',
  page: 1,
  image: full(id),
})

/** What each source shows. */
const CASES: readonly Case[] = [
  { name: 'Façade nord.jpg', text: 'Fissure verticale sous la fenêtre.', preview: image('photo') },
  {
    name: 'Rapport de visite.pdf',
    address: onPage(7),
    text: 'La fissure mesure trois millimètres.',
    preview: { status: 'available', label: 'page', page: 7, image: full('plan') },
  },
  {
    name: 'Ancien rapport.pdf',
    address: onPage(2),
    text: 'Aucune fissure relevée.',
    preview: { status: 'unavailable', label: 'page', page: 2, image: null },
  },
  { name: 'Notes.docx', text: 'Prévoir une seconde visite.', preview: null },
  { name: 'Mètre ruban.png', text: '12 mètres.', preview: image('tall') },
  { name: 'Panorama.png', text: 'Rue des Lilas.', preview: image('wide') },
  { name: TRAPPED_NAME, text: 'Plan de la cour.', preview: image('trap') },
]

export const PREVIEW_SOURCES: readonly CitedSource[] = CASES.map(({ name, address }, i) => ({
  n: i + 1,
  chunk_id: `preview-chunk-${i + 1}`,
  document_id: `preview-document-${i + 1}`,
  document_name: name,
  knowledge_base_id: 'preview-base',
  knowledge_base_name: 'Chantiers',
  address: address ?? NOWHERE,
  drive_path: null,
}))

export const PREVIEW_ANSWER =
  'La façade nord porte une fissure verticale [1], large de trois millimètres [2]. ' +
  'Un rapport plus ancien ne la mentionne pas [3], et une seconde visite est prévue [4]. ' +
  'Les relevés sont joints [5][6][7].\n\nUne image écrite reste un texte : ![plan](/api/previews/photo)'

export const PREVIEW_GALLERY: GalleryBlock = {
  version: 1,
  id: 'gallery',
  kind: 'gallery',
  items: [
    { n: 1, image: small('photo') },
    { n: 5, image: small('tall') },
    { n: 6, image: small('wide') },
    { n: 7, image: small('trap') },
  ],
  more: 2,
}

export async function readPreviewSource(n: number): Promise<CitationView> {
  const source = PREVIEW_SOURCES[n - 1]
  const found = CASES[n - 1]
  if (source === undefined || found === undefined) return { status: 'access_removed', citation: null }
  return {
    status: 'available',
    citation: { ...source, text: found.text },
    preview: found.preview,
  }
}

const attached = (id: string, changes: Partial<Attachment>): Attachment => ({
  id,
  reading: 'indexed',
  expires_at: null,
  name: 'Croquis.jpg',
  media_type: 'jpeg',
  size_bytes: 1_240_000,
  level: 'standard',
  status: 'indexed',
  error_reason: null,
  page_count: 1,
  created_at: '2026-12-29T10:00:00Z',
  preview: { thumbnail: small('photo'), page: full('photo') },
  ...changes,
})

export const PREVIEW_FILES: Attachment[] = [
  attached('photo', {}),
  attached('trap', {
    name: TRAPPED_NAME,
    media_type: 'png',
    preview: { thumbnail: small('trap'), page: full('trap') },
  }),
  attached('offer', { name: 'Offre.pdf', media_type: 'pdf', page_count: 3, preview: null }),
]
