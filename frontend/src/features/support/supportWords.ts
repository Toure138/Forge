/** The words of the support access (spec 031), shared by its three screens and the audit log. */
import type { SupportEndReason, SupportHours, SupportRequest, SupportSheetPart } from '../../lib/api'
import { formatDateTime } from '../../lib/format'

export const HOURS: readonly SupportHours[] = [1, 24, 72]

export function hoursLabel(hours: SupportHours): string {
  return hours === 1 ? '1 heure' : `${hours} heures`
}

export const SHEET_PART_LABELS: Readonly<Record<SupportSheetPart, string>> = {
  organization: 'Organisation',
  settings: 'Réglages',
  documents: 'Documents',
  drive: 'Drive',
  errors: 'Erreurs',
  spending: 'Dépense',
}

export const SUPPORT_END_LABELS: Readonly<Record<SupportEndReason, string>> = {
  stopped: 'arrêté',
  expired: 'durée écoulée',
  unanswered: 'sans réponse',
  became_member: "l'opérateur est devenu membre",
  organization_suspended: 'organisation en cours de suppression',
  operator_removed: "l'opérateur n'est plus désigné",
}

export function statusLabel({ status, expires_at, end_reason }: SupportRequest): string {
  switch (status) {
    case 'pending':
      return 'En attente'
    case 'open':
      return `Ouvert jusqu'au ${formatDateTime(expires_at)}`
    case 'refused':
      return 'Refusé'
    case 'ended':
      return end_reason === null ? 'Terminé' : `Terminé : ${SUPPORT_END_LABELS[end_reason]}`
  }
}
