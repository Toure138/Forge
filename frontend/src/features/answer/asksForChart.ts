const DRAWING =
  '(?:graphiques?|graphes?|diagrammes?|histogrammes?|courbes?|camemberts?|(?:bar |line |pie )?(?:charts?|graphs?))'
const TO_DRAW =
  '(?:(?:re)?fai[st]|(?:re)?faites|(?:re)?faire|fasse|mets|mettez|mettre|sors|sortir|prépare[rz]?|faut|besoin|montre[rz]?|affiche[rz]?|trace[rz]?|dessine[rz]?|cr[ée]{1,2}[erz]*|génère[rz]?|générer|donne[rz]?|présente[rz]?|illustre[rz]?|veux|voudrais|aimerais|ajoute[rz]?|make|draw|show|plot|create|give|want)'

/**
 * Whether a question asks for a chart (spec 065, FR-1, FR-5): a fixed rule, no model. Speaking of
 * one that exists (« que montre le graphique de la page 3 ? ») is not asking for one.
 */
const ASKS = new RegExp(
  [
    // « en graphique », « sous forme de courbe », « as a bar chart ».
    `(?<!\\p{L})(?:en|sous (?:la )?forme (?:de|d['’]une?)|as an?|in an?)\\s+(?:un |une |petits? )?${DRAWING}(?!\\p{L})`,
    // « fais-moi un graphique », « trace la courbe », with no end of sentence between them.
    `(?<!\\p{L})${TO_DRAW}(?!\\p{L})[^.?!;\\n]{0,60}?(?<!\\p{L})(?:une?|des|la|les?|an?|the)\\s+(?:\\p{L}+\\s+)?${DRAWING}(?!\\p{L})`,
    // « un graphique de mes ventes, s'il te plaît », « et un graphique des dépenses », « un camembert plutôt ».
    `^\\s*(?:(?:et|ok|oui|alors|donc|maintenant|puis|aussi|plutôt|and|now|then)[\\s,]+){0,3}(?:une?|an?)?\\s*${DRAWING}(?:\\s+(?:de|des|du|d['’]|avec|pour|par|plutôt|aussi|svp|stp|s['’]il|of|for|with|by|please)(?!\\p{L})|[\\s.!?]*$)`,
  ].join('|'),
  'iu',
)

/** The document has its own: « que montre le graphique », « montre-t-il », « dans le graphique ». */
const SPEAKS = new RegExp(
  `(?:que|quoi|qu['’]est-ce que|what(?: does)?|comment)(?!\\p{L})[^.?!\\n]{0,30}(?:montre|dit|lire|show|say)[^.?!\\n]{0,10}(?:le|la|les|ce|cette|ces|the|this)\\s+${DRAWING}`,
  'iu',
)

export const asksForChart = (question: string) => ASKS.test(question) && !SPEAKS.test(question)
