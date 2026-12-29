# Plan technique : spec 016 — Une interface plus simple, d'un même style partout

## Résumé de l'approche

Interface seule. Le champ de message devient un composant (`Composer`) qui porte « Ajouter », les choix retenus, le modèle et « @ ». Un contexte du chat garde le texte et les fichiers quand l'agent change. Le menu lit la route existante des conversations. Les anciennes couleurs deviennent les variables communes, et un test l'impose.

## Conformité constitution

- **I (specs)** : spec 016. **VII (simplicité)** : aucune dépendance, aucun état global ; deux contextes locaux.
- **X (isolation), XI (secrets), XII (contenu non fiable)** : aucune route ni règle nouvelle ; texte React seulement ; aucun titre gardé par le navigateur.

## Contrat API

Aucun changement. Route de plus appelée au démarrage : `POST /api/conversations/list` (014), avec `conversations:manage_own`.

## Frontend

### P1. `ConversationFrame` et `Composer`

- `ConversationFrame` garde le fil, « Nouveau », le dépôt par glisser et l'annonce. Le formulaire passe dans `Composer.tsx`, toujours au même endroit de l'arbre : React garde le champ, son texte et son focus quand la conversation commence.
- Vide : les marges automatiques centrent le titre et le champ. Commencée : le fil prend la place.
- `setup` est remplacé par deux props : `add: ReactNode` (contenu de « Ajouter » propre à l'agent, jusqu'au premier message), `modelChoice: ReactNode` (la ligne du modèle). `chosen: string[]` donne les choix à montrer quand « Ajouter » est fermé. `attach` (joindre) reste après le premier message. `needsBases` ouvre « Ajouter » au départ.
- « Ajouter » : bouton `aria-expanded`, contenu dans le flux, `role="group"`, hauteur bornée qui défile. Échap le ferme et rend le focus au bouton. L'envoi du premier message le ferme.
- Champ : `<textarea rows=1>` avec `field-sizing: content` et une hauteur maximale ; Entrée envoie sauf `shiftKey` ou `nativeEvent.isComposing`.

### P2. Le changement d'agent (`chatDraft.ts`)

- `ChatDraftContext` : `{ text, files, agents, choose(key) }`, fourni par `AgentChat`. `text` et `files` sont des références : les écrire ne redessine rien. `Composer` part de `text.current` et le tient à jour ; `RagConversation` prend `files.current` une fois à son montage.
- Hors d'`AgentChat` (conversation rouverte, tests), le contexte est absent : ni « @ », ni passage.
- `mention.ts` : `mentionAt(text, caret)` rend le mot après un « @ » placé au début ou après un blanc ; `matching(agents, query)` compare sans accents ni majuscules.
- La liste suit le motif WAI-ARIA `combobox` + `listbox` (`aria-activedescendant`) : le focus reste dans le champ.

### P3. Les conversations récentes (`features/history/RecentConversations.tsx`)

- Portée dans le menu, sous les onglets, hors du `tablist`. `useRecent(orgId, version)` relit `listConversations({})` et garde 8 entrées ; une panne ne montre rien.
- `version` change quand une conversation reçoit son modèle (`ConversationFrame`, un seul endroit), ou quand `ConversationActions` a fini.
- L'ouverture passe par la garde de sortie d'`OrganizationShell` : `pending` porte aussi la conversation demandée.

### P4. Un seul style

- Correspondance, appliquée fichier par fichier : `slate-500/600/700` → `muted` ; `slate-800/900` → `ink` ; bordures `slate` → `line`, ou `edge` pour un champ ou un bouton ; `red` → `danger` ; `amber` → `warn` ; `green-700` → nouvelle variable `ok` ; `bg-white` → `page` ou `field` ; `bg-*-50` → `control` ; `action` (bouton sombre) → `bg-ink text-page` ; `text-white` → `on-brand` ou `page`.
- `theme-light`, `action` et `action-hover` disparaissent d'`index.css`, avec `RESTYLED`.
- `src/styles.test.ts` lit les sources : aucune couleur Tailwind en dur, aucun `theme-light` ; il calcule les contrastes des variables dans les deux thèmes. Exception : le voile noir des fenêtres.

## Fichiers impactés

| Fichier | Action |
|---|---|
| `features/chat/{Composer,AddPanel}.tsx`, `chatDraft.ts`, `mention.ts`, `AgentMentions.tsx` | créer |
| `features/chat/{ConversationFrame,ConversationLayout,ChatPanel,ConfiguredConversation,AnalystConversation,HistoryConversation,Attachments,BasesAndModel,ModelPicker,ToolServerPicker}.tsx` | modifier |
| `features/history/{RecentConversations.tsx,useRecent.ts}` | créer |
| `App.tsx`, `features/history/HistoryPanel.tsx`, `index.css` | modifier |
| 26 écrans aux couleurs en dur | modifier (couleurs seulement) |
| `src/styles.test.ts` | créer |

## Stratégie de test

| AC | Tests |
|---|---|
| AC-1, AC-2, AC-3 | `Composer.test.tsx`, `ChatPanel.test.tsx`, `ConfiguredConversation.test.tsx`, `AnalystConversation.test.tsx` |
| AC-4, AC-5 | `ChatPanel.test.tsx`, `mention.test.ts` |
| AC-6, AC-7 | `RecentConversations.test.tsx`, `App.test.tsx` |
| AC-8 | `styles.test.ts` |
| AC-9 | parcours au navigateur ; `styles.test.ts` (contrastes) |
| AC-10 | `git diff` sans `backend/app` ; tests de permissions existants |

## Dépendances nouvelles

Aucune.

## Risques et mitigations

- **Le champ perd son texte quand la mise en page change** : il reste au même endroit de l'arbre ; test du focus et du texte.
- **`field-sizing` absent d'un navigateur** : le champ garde une ligne et défile.
- **Une couleur mal remplacée** : parcours de chaque écran dans les deux thèmes, sur la version construite.

## ADR créés

Aucun. Onzième amendement de l'ADR-0002 : la page du document autour du passage est reportée.
