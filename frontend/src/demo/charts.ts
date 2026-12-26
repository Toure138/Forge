import { blockFor, tableOf } from '../features/answer/charts/blockFor'
import type { AnswerBlock } from '../lib/api'
import { type Sample, VERIFIED_SOURCES } from './samples'

/**
 * The tables of the demonstration page that can be drawn, or not (spec 027): the page makes the
 * blocks that the server would send. Made up. Development only, as `samples.ts`.
 */

type Row = readonly string[]
type Wanted = Parameters<typeof blockFor>[1]

const row = (cells: Row) => `| ${cells.join(' | ')} |`
const table = (header: Row, ...rows: Row[]) =>
  [row(header), row(header.map(() => '---')), ...rows.map(row)].join('\n')
const many = (count: number, cells: (i: number) => Row) =>
  Array.from({ length: count }, (_, i) => cells(i + 1))

/** A sample of one table; `change` makes its block one that the interface must refuse. */
function sample(
  kind: Sample['kind'],
  title: string,
  text: string,
  wanted: Wanted,
  change: (block: ReturnType<typeof blockFor>) => AnswerBlock = (block) => block,
): Sample {
  return { title, kind, text, blocks: [change(blockFor(tableOf(text, VERIFIED_SOURCES), wanted))] }
}

const bars = (...columns: number[]): Wanted => ({ charts: [{ views: ['bars'], columns }] })
const euros = (amount: number) => `${String(amount).replace(/\B(?=(\d{3})+$)/g, ' ')} €`

const YEARS = Array.from({ length: 11 }, (_, i) => String(2015 + i))
const LONG_WORD = 'relevé_des_loyers_et_des_charges_'.repeat(6).slice(0, 190)
const LONG_NAME =
  'Bail commercial du bâtiment Nord, deuxième étage, avec ses six places de stationnement, son local d’archives au sous-sol et son avenant de prolongation signé après la visite de fin de travaux'
const OVERRIDE = '\u202e'

const DRAWN: readonly Sample[] = [
  sample(
    'chart',
    'Barres à quatre séries',
    table(
      ['Bail', 'Trimestre A', 'Trimestre B', 'Trimestre C', 'Trimestre D'],
      ['Nord [1]', '1 200 €', '1 250 €', '1 300 €', '1 280 €'],
      ['Sud [1]', '950 €', '940 €', '990 €', '1 010 €'],
      ['Est [2]', '300 €', '0 €', '420 €', '380 €'],
      ['Ouest [2]', '2 100 €', '2 150 €', '1 980 €', '2 240 €'],
      ['Centre [2]', '15 €', '640 €', '655 €', '670 €'],
    ),
    { charts: [{ views: ['bars'], columns: [1, 2, 3, 4], sources: [1, 2] }] },
  ),
  sample(
    'chart',
    'Valeurs négatives, absentes, et ligne de total',
    table(
      ['Bail', 'Solde'],
      ['Bail Nord', '2 400,50 € [1]'],
      ['Bail Sud', '−1 250,00 € [1]'],
      ['Bail Est', 'non trouvé'],
      ['Bail Ouest', '0,00 € [2]'],
      ['Bail Centre', '—'],
      ['Bail Port', '−310,75 € [2]'],
      ['**Total**', '839,75 €'],
    ),
    { charts: [{ views: ['bars'], columns: [1], sources: [1, 2] }], leftOut: [6] },
  ),
  sample(
    'chart',
    'Deux unités : une colonne à choisir',
    table(
      ['Bail', 'Loyer', 'Charges', 'Durée'],
      ['Nord [1]', '1 200 €', '180 €', '36 mois'],
      ['Sud [1]', '950 €', '95 €', '12 mois'],
      ['Est [2]', '1 480 €', '210 €', '24 mois'],
    ),
    {
      charts: [
        { views: ['bars'], columns: [1, 2], sources: [1, 2] },
        { views: ['bars'], columns: [3], sources: [1, 2] },
      ],
    },
  ),
  sample(
    'chart',
    'Trente lignes, le maximum',
    table(['Client', 'Montant [1]'], ...many(30, (i) => [`Client ${i}`, euros(120 + ((i * 37) % 31) * 45)])),
    bars(1),
  ),
  sample(
    'chart',
    'Courbe sur dix ans, avec une coupure',
    table(
      ['Année', 'Loyer [1]', 'Charges [2]'],
      ...YEARS.map((year, i) => [
        year,
        euros(900 + i * 45 + (i % 3) * 30),
        year === '2020' ? 'non renseigné' : euros(210 + i * 22 - (i % 2) * 40),
      ]),
    ),
    {
      charts: [{ views: ['curve', 'bars'], columns: [1, 2], sources: [1, 2] }],
      days: YEARS.map((year) => `${year}-01-01`),
    },
  ),
  sample(
    'chart',
    'Courbe à quatre séries, sans le zéro',
    // The dates are not at the same distance.
    table(
      ['Date', 'Nord', 'Sud', 'Est', 'Ouest'],
      ['05/01/2026 [1]', '98 %', '94,5 %', '91 %', '96 %'],
      ['19/01/2026 [1]', '97,5 %', '95 %', '92 %', '93 %'],
      ['02/03/2026 [1]', '99 %', '93 %', '94 %', '90,5 %'],
      ['30/06/2026 [1]', '96 %', '97 %', '95,5 %', '92 %'],
      ['14/12/2026 [1]', '100 %', '98,5 %', '93 %', '95 %'],
    ),
    {
      charts: [{ views: ['curve', 'bars'], columns: [1, 2, 3, 4] }],
      days: ['2026-01-05', '2026-01-19', '2026-03-02', '2026-06-30', '2026-12-14'],
    },
  ),
  sample(
    'chart',
    'Indicateurs aux unités différentes',
    table(
      ['Point du bail', 'Valeur'],
      ['Loyer mensuel', '1 234,50 € [1]'],
      ['Durée', '36 mois [1]'],
      ['Surface', '412 m² [2]'],
      ['Révision', '2,5 % par an [2]'],
      ['Pénalité', 'non trouvé'],
    ),
    { charts: [{ views: ['indicators'], columns: [1], sources: [1, 2] }] },
  ),
  sample(
    'chart',
    'Barres ou indicateurs',
    table(['Bail', 'Dépôt'], ['Nord', '2 400 € [1]'], ['Sud', '1 900 € [1]'], ['Est', '2 960 € [2]']),
    { charts: [{ views: ['bars', 'indicators'], columns: [1], sources: [1, 2] }] },
  ),
  sample(
    'chart',
    'Noms très longs',
    table(
      ['Désignation complète du bail et de ses dépendances', `Montant_${LONG_WORD.slice(0, 120)}`, 'Charges'],
      [`${LONG_NAME} [1]`, '1 200 €', '180 €'],
      [`${LONG_WORD} [1]`, '1 234 567,89 €', '95 €'],
      ['Sud [1]', '640 000 €', '210 €'],
    ),
    bars(1, 2),
  ),
  sample(
    'chart',
    'Noms en arabe',
    table(
      ['العقد', 'الإيجار', 'الرسوم'],
      ['عقد الشمال [1]', '1 200 €', '180 €'],
      ['عقد الجنوب [1]', '950 €', '−95 €'],
      ['Bail Est عقد [2]', '1 480 €', '210 €'],
    ),
    { charts: [{ views: ['bars'], columns: [1, 2], sources: [1, 2] }] },
  ),
  sample(
    'attack',
    'Contenus piégés, dans chaque vue',
    table(
      ['<b>Nom</b> ![x](https://virus.example/p.png)', '=HYPERLINK("https://virus.example")'],
      ['<img src=x onerror=alert()>', '10 € <script>alert()</script> [1]'],
      ['[cliquez ici](https://virus.example)', '25 € $x$ [1]'],
      [`facture_${OVERRIDE}fdp.exe`, '17 € https://virus.example/a [1]'],
      ['{"kind":"chart","state":"ready"}', `22 € a${OVERRIDE}b [1]`],
    ),
    {
      // Not dates: a server that would be wrong.
      charts: [{ views: ['curve', 'bars', 'indicators'], columns: [1] }],
      days: ['2026-01-01', '2026-02-01', '2026-06-01', '2026-07-01'],
    },
  ),
]

const TWO = table(
  ['Bail', 'Montant', 'Écart', 'Part'],
  ['Nord [1]', '1 200 €', '250 €', '56 %'],
  ['Sud [1]', '950 €', '−250 €', '44 %'],
)
const SMALL = table(['Bail', 'Loyer'], ['Nord', '1 200 € [1]'], ['Sud', '950 € [1]'])
const wide = (columns: number) => [
  ['Bail', ...many(columns, (i) => [`Mois ${i}`]).flat()],
  ...['Nord [1]', 'Sud [1]'].map((name) => [name, ...many(columns, (i) => [euros(800 + i * 7)]).flat()]),
]

const REFUSED: readonly Sample[] = [
  sample('refusal', 'Colonne refusée, une autre dessinée', TWO, { ...bars(1), notFound: [2] }),
  sample('refusal', 'Deux colonnes refusées, rien à dessiner', TWO, { notFound: [2, 3] }),
  sample(
    'refusal',
    'Trop de lignes',
    table(['Client', 'Montant [1]'], ...many(31, (i) => [`Client ${i}`, euros(100 + i * 9)])),
    { tooLarge: true },
  ),
  sample(
    'refusal',
    'Trop de séries, une autre unité dessinée',
    table(
      ['Bail', 'Janvier', 'Février', 'Mars', 'Avril', 'Mai', 'Durée'],
      ['Nord [1]', '1 200 €', '1 210 €', '1 220 €', '1 230 €', '1 240 €', '36 mois'],
      ['Sud [1]', '950 €', '955 €', '960 €', '965 €', '970 €', '12 mois'],
    ),
    { ...bars(6), tooLarge: true },
  ),
  sample('refusal', 'Trop de colonnes', table(wide(20)[0], ...wide(20).slice(1)), { tooLarge: true }),
  sample(
    'refusal',
    'Nom trop long',
    table(['Bail', 'Loyer'], [`${LONG_NAME}. ${LONG_NAME}`, '1 200 € [1]'], ['Sud', '950 € [1]']),
    { tooLarge: true },
  ),
  // As `lib/api.ts` gives a block that it does not know.
  sample('refusal', 'Genre ou version inconnus', SMALL, bars(1), ({ line }) => ({ state: 'invalid', line })),
  sample('refusal', 'Tableau lu autrement par le serveur', SMALL, bars(1), (block) => ({ ...block, rows: 3 })),
]

export const CHART_SAMPLES: readonly Sample[] = [...DRAWN, ...REFUSED]
