import { messageFor } from '../lib/errors'
import type { Refusal } from './pageAccess'

const REFUSALS: Readonly<Record<Exclude<Refusal, 'copilot_site_forbidden'>, string>> = {
  browser_page: 'Cette page ne peut pas être lue.',
  local_file: "Un fichier de l'ordinateur ne peut pas être lu.",
  not_secure: "Cette page n'utilise pas HTTPS.",
  password: 'Cette page demande un mot de passe.',
  card: 'Cette page demande une carte bancaire.',
  changed: 'La page a changé.',
  empty: "Cette page n'a presque pas de texte.",
}

/** Why a page was not read (FR-8); nothing of it left. */
export function refusalMessage(refusal: Refusal): string {
  return refusal === 'copilot_site_forbidden' ? messageFor(refusal) : REFUSALS[refusal]
}
