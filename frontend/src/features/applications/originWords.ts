import type { PublicOrigin } from '../../lib/api'
import { formatDate } from '../../lib/format'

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

export function producerLine({ publisher }: PublicOrigin): string {
  return `Donnée publique : ${publisher ?? 'producteur non précisé'}`
}

/** Where a public file comes from besides its producer (spec 051, FR-8): untrusted, plain text. */
export function originLines({ dataset, updated_at, license, taken_at }: PublicOrigin): string[] {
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
