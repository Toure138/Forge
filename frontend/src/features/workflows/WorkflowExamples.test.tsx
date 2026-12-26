import { render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { WorkflowExamples } from './WorkflowExamples'
import { EXAMPLES } from './examples'

function show() {
  render(
    <WorkflowExamples onDescribe={vi.fn()} onBlank={vi.fn()} onChoose={vi.fn()} onBack={vi.fn()} />,
  )
}
const itemsOf = (example: string, list: string) =>
  within(
    within(screen.getByRole('article', { name: example })).getByRole('list', { name: list }),
  )
    .getAllByRole('listitem')
    .map((item) => item.textContent)

describe('écran de choix (spec 019)', () => {
  it('montre cinq exemples, leurs questions et leurs étapes payantes (AC-1)', () => {
    show()
    expect(screen.getAllByRole('article')).toHaveLength(5)
    expect(itemsOf('Comparer des contrats', 'Étapes')).toEqual([
      '1.Demander : Que voulez-vous comparer ?',
      '2.Chercher : Trouver les contrats',
      '3.Faire valider : Vérifier la liste',
      '4.Lire : Lire chaque contrat Payant',
      '5.Rédiger : Tableau des différences Payant',
    ])
    expect(itemsOf('Rédiger une fiche pratique', 'Questions au lancement')).toEqual([
      'Quelle tâche faut-il expliquer ?',
      'Pour qui est cette fiche ? (facultative)',
    ])

    for (const { name, description, suited_base, steps } of EXAMPLES) {
      const example = screen.getByRole('article', { name })
      expect(example).toHaveTextContent(description)
      expect(example).toHaveTextContent(`Base qui convient : ${suited_base}`)
      const shown = itemsOf(name, 'Étapes')
      expect(shown.map((step) => step.endsWith('Payant'))).toEqual(
        steps.map(({ block }) => block === 'read' || block === 'write'),
      )
      steps.forEach((step, i) => expect(shown[i]).toContain(step.name))
      const questions = steps.flatMap((step) => (step.block === 'ask' ? step.questions : []))
      if (questions.length === 0) expect(example).toHaveTextContent('Aucune question au lancement.')
      for (const { text } of questions) expect(example).toHaveTextContent(text)
    }
    expect(document.body).toHaveTextContent(
      "Choisir un exemple est gratuit et n'enregistre rien. Une étape payante utilise un modèle d'IA : le coût maximal s'affichera avant le lancement.",
    )
    expect(document.body).not.toHaveTextContent(/[$€]/)
  })

  it('décrire vient en premier ; aucun bouton ne modifie un exemple (AC-11 ; 021, AC-1)', () => {
    show()
    const buttons = screen.getAllByRole('button')
    const names = [
      'Retour aux agents',
      'Décrire votre besoin',
      'Partir de zéro',
      'Utiliser cet exemple : Comparer des contrats',
      'Utiliser cet exemple : Résumer les nouveautés',
      'Utiliser cet exemple : Préparer une réponse à un client',
      'Utiliser cet exemple : Rédiger une fiche pratique',
      'Utiliser cet exemple : Préparer une réunion',
    ]
    expect(buttons).toHaveLength(names.length)
    names.forEach((name, i) => expect(buttons[i]).toHaveAccessibleName(name))
    expect(document.querySelector('input, textarea, select, a[href]')).toBeNull()
  })
})
