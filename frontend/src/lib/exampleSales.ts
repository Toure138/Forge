/** A notebook of sales that belongs to nobody, to try before giving one's own (spec 049, FR-3). */

const SALES: readonly (readonly [daysAgo: number, item: string, count: number, price: number, status: string])[] = [
  [0, 'Riz 25 kg', 2, 14_500, 'Payé'],
  [0, 'Huile 5 L', 3, 6_000, 'Payé'],
  [1, 'Sucre 1 kg', 10, 750, 'À payer'],
  [1, 'Savon', 12, 400, 'Payé'],
  [2, 'Riz 25 kg', 1, 14_500, 'Annulé'],
  [3, 'Lait en poudre', 4, 2_500, 'Payé'],
  [4, 'Huile 5 L', 2, 6_000, 'À payer'],
  [6, 'Savon', 20, 400, 'Payé'],
  [8, 'Riz 25 kg', 3, 14_500, 'Payé'],
  [9, 'Sucre 1 kg', 15, 750, 'Payé'],
]

const day = (today: Date, ago: number): string => {
  const date = new Date(today.getFullYear(), today.getMonth(), today.getDate() - ago)
  return date.toLocaleDateString('fr-FR')
}

/** Its name says what it is, wherever it is shown. */
export function exampleSales(today = new Date()): File {
  const lines = SALES.map(([ago, item, count, price, status]) =>
    [day(today, ago), item, count, count * price, status].join(';'),
  )
  const text = ['Date;Article;Quantité;Montant (FCFA);Statut', ...lines].join('\n')
  return new File([text], 'Exemple - cahier de ventes.csv', { type: 'text/csv' })
}
