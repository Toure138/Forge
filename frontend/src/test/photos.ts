import type { PhotoOffer, PhotoTable } from '../lib/api'
import { PLAN } from './analysis'

/** A photo read as a table (spec 048), for the tests of the screens. */
export const OFFER = 'GET /api/photo-readings/offer'
export const READ = 'POST /api/photo-readings'
export const OFFERED: PhotoOffer = {
  model: { ...PLAN.model, display_name: 'Claude Opus 5.5' },
  max_cost_usd: 0.28,
}

const cell = (text: string, doubtful = false) => ({ text, doubtful })
export const READ_TABLE: PhotoTable = {
  columns: ['Client', 'Montant'],
  rows: [
    [cell('Awa'), cell('12500')],
    [cell('Koffi "le grand"'), cell('7S00', true)],
    [cell('', true), cell('4000')],
  ],
  incomplete: false,
}
