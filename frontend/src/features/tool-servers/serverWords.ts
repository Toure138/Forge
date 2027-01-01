import type { RegistryServer, RegistryServerState } from '../../lib/api'

/** Spec 054 (FR-10): the six states, in the words of the screens. */
export const STATE_LABELS: Readonly<Record<RegistryServerState, string>> = {
  discovered: 'Découvert',
  verified: 'Vérifié par Forge',
  configured: 'Configuré',
  connected: 'Connecté',
  expired: 'Expiré',
  disabled: 'Désactivé',
}
export const STATE_COLORS: Readonly<Record<RegistryServerState, string>> = {
  discovered: 'text-muted',
  verified: 'text-ink',
  configured: 'text-warn',
  connected: 'text-ok',
  expired: 'text-danger',
  disabled: 'text-muted',
}

const COUNT = new Intl.NumberFormat('fr-FR')
export const count = (n: number, one: string, many: string): string =>
  `${COUNT.format(n)} ${n > 1 ? many : one}`

export function nextStep({ state, host }: Pick<RegistryServer, 'state' | 'host'>): string {
  switch (state) {
    case 'discovered':
      return `L'exploitant de Forge doit d'abord permettre ${host}.`
    case 'verified':
      return 'Tous ses outils arrivent fermés.'
    default:
      return 'Déjà dans votre organisation.'
  }
}
