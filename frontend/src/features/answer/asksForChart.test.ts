import { describe, expect, it } from 'vitest'
import { asksForChart } from './asksForChart'

describe('demande de graphique (spec 065, AC-1)', () => {
  it.each([
    'Fais un graphique de mes ventes par mois',
    'Montre-le en graphique',
    'montre moi ça sous forme de courbe',
    'Trace la courbe des ventes',
    'Je veux un camembert des dépenses',
    "Peux-tu dessiner un petit graphique avec : janvier 120, février 95 ?",
    'Un graphique des dépenses par poste',
    'Compare les loyers en histogramme',
    'FAIS MOI UN DIAGRAMME DES VENTES',
    'Show me a bar chart of the sales',
    'Et un graphique de mes dépenses',
    'Ok, maintenant un camembert par client',
    'Un histogramme plutôt',
    'Graphique ?',
    "J'ai besoin d'un graphique des ventes",
    'Mets ça dans un graphique',
  ])('« %s » en demande un', (question) => expect(asksForChart(question)).toBe(true))

  it.each([
    'Que montre le graphique de la page 3 ?',
    'Quelle est notre charte graphique ?',
    'Trouve un designer graphique à Dakar',
    'Le graphique du rapport est-il juste ?',
    'Et le graphique du rapport ?',
    'Combien ai-je vendu en mars ?',
    'Fais la liste des contrats. Le graphique viendra plus tard.',
    'Comment lire la courbe des ventes du rapport ?',
  ])('« %s » n\'en demande pas', (question) => expect(asksForChart(question)).toBe(false))
})
