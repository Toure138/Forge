import { hiddenMadeVisible } from '../answer/invisible'

/** A name inside a label: what it hides is written (« U+202E »), and it stays a text. */
const quoted = (name: string) =>
  `« ${hiddenMadeVisible(name)
    .map(({ text }) => text)
    .join('')} »`

/** « Page 3 de « Rapport visite.pdf » » or « Image « plan-étage.png » » (FR-28). */
export function sourceLabel(kind: 'page' | 'image', page: number, name: string): string {
  if (kind === 'page') return `Page ${page} de ${quoted(name)}`
  return page > 1 ? `Image ${page} de ${quoted(name)}` : `Image ${quoted(name)}`
}

/** « Image 2 sur 5 de la galerie, « plan-étage.png » ». */
export function galleryLabel(position: number, total: number, name: string | undefined): string {
  const place = `Image ${position} sur ${total} de la galerie`
  return name === undefined ? place : `${place}, ${quoted(name)}`
}
