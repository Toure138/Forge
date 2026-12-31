import type { Origin } from '../../lib/api'
import { formatDate, formatDateTime } from '../../lib/format'
import { requestWords } from '../data-sources/requests'

/** The codes of data.gouv.fr that a person may not know; any other is shown as it came. */
const LICENSES: Readonly<Record<string, string>> = {
  'fr-lo': 'Licence Ouverte',
  lov1: 'Licence Ouverte 1.0',
  lov2: 'Licence Ouverte 2.0',
  'odc-odbl': 'Open Database License (ODbL)',
  'cc-by': 'Creative Commons, attribution',
  'cc-by-sa': 'Creative Commons, attribution et partage à l’identique',
  notspecified: 'non précisée',
}
export function licenseName(license: string): string {
  return Object.hasOwn(LICENSES, license) ? LICENSES[license] : license
}

export const SOURCE_NAMES = { postgresql: 'PostgreSQL', supabase: 'Supabase' } as const

export function producerLine(origin: Origin): string {
  return origin.source === 'database'
    ? `Base ${SOURCE_NAMES[origin.kind]} : ${origin.name}`
    : `Donnée publique : ${origin.publisher ?? 'producteur non précisé'}`
}

const COUNT = new Intl.NumberFormat('fr-FR')

/** Where a taken file comes from, besides its first line (specs 051 and 052): untrusted text. */
export function originLines(origin: Origin): string[] {
  if (origin.source === 'database') {
    const { table, request, rows, taken_at } = origin
    return [
      `Table : ${table}`,
      ...requestWords(request),
      `${COUNT.format(rows)} ${rows > 1 ? 'lignes' : 'ligne'}, le ${formatDateTime(taken_at)}`,
    ]
  }
  const { dataset, updated_at, license, taken_at } = origin
  return [
    dataset,
    [
      updated_at === null ? null : `Mis à jour le ${formatDate(updated_at)}`,
      `pris le ${formatDate(taken_at)}`,
    ]
      .filter((one) => one !== null)
      .join(', '),
    ...(license === null ? [] : [`Licence : ${licenseName(license)}`]),
  ]
}
