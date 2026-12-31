import type { CalculationFailed } from '../../lib/api'

/** What is said of the calculation of an answer (spec 048, FR-5, FR-6). */
export const DOUBTFUL = 'Un nombre du texte diffère du calcul. Fiez-vous au calcul.'

const CAUSES: Record<CalculationFailed['cause'], string> = {
  table_too_large: 'le tableau est trop grand',
  no_table: "aucun tableau n'a pu être lu dans le fichier",
  not_calculable: 'les données ne le permettent pas telles quelles',
}

export function calculationFailedMessage({ cause, doubtful }: CalculationFailed): string {
  const told = `Le calcul exact n'a pas pu être fait : ${CAUSES[cause]}.`
  return doubtful ? `${told} Vérifiez les nombres de cette réponse.` : told
}
