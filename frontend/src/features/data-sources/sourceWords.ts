import type { DataAudience, DataColumnKind } from '../../lib/api'

export const AUDIENCE_LABELS: Readonly<Record<DataAudience, string>> = {
  admins: 'Administrateurs seulement',
  members: 'Tous les membres',
  chosen: 'Personnes choisies',
}
export const COLUMN_KIND_LABELS: Readonly<Record<DataColumnKind, string>> = {
  text: 'texte',
  number: 'nombre',
  date: 'date',
  boolean: 'oui ou non',
}
