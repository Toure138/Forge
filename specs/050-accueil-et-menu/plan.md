# Plan 050

Aucune dépendance nouvelle, aucun ADR : rien ne change dans l'architecture.

## Données (migration 0044, réversible)

`agent_favorites` : `(organization_id, user_id, agent_id)` en clé primaire, `created_at`. Clés étrangères en cascade vers l'appartenance et vers `configured_agents`. RLS forcé « organisation ET personne » ; `forge_app` : SELECT, INSERT, DELETE ; rien aux autres rôles.

## Serveur

- `ConfiguredAgentSummary.is_favorite`. `PUT` et `DELETE /configured-agents/{id}/favorite`, 204, `configured_agents:use`. L'assistant doit être utilisable par la personne, sinon 404 comme un inexistant. Le droit perdu : la ligne reste, la liste ne la montre plus, puisqu'elle part des assistants utilisables.
- `calculation/words.py` : la valeur écrite dans la fiche, pas sa forme comparée.

## Interface

- `lib/labels` : les noms du menu (`SCREEN_LABELS`) et de `TAB_GROUPS` ne font qu'un.
- `App.tsx` : deux `tablist`, la seconde sous le bouton « Réglages » (`aria-expanded`). `Visit.fresh` : un numéro qui remonte `ChatPanel`. La mémoire du champ (`createDraftMemory`) monte dans `OrganizationShell`.
- `AppFrame` : replié sur ordinateur, le bouton du menu de `PageHeader` et `ChatFrame` le rouvre.
- `Composer` : `attach` est un bouton de la barre, « Outils » ouvre le panneau, ce qui est choisi passe au-dessus de la barre. `useDictation` : `SpeechRecognition.available({ processLocally: true })` doit répondre `available` ; jamais d'installation.
- `Listen` sous une réponse : `speechSynthesis` avec une voix `localService` et `fr`, texte sans marques ni sources.
- Accueil : `HomeChoices` dans `ForgeConversation`, sous le titre.
- `index.html` : `interactive-widget=resizes-content`.

## Preuves au navigateur

Un script parcourt les écrans du monde fictif aux cinq largeurs, à 200 % et dans les deux thèmes ; il mesure débordement, cibles, erreurs, titres. Les mesures d'avant se prennent sur `main` (a8d0315).

## Conformité constitution

VI (`lib/api.ts` dans la même tâche), X (RLS et fuite), IX (clavier, contrastes), aucun contenu dans les journaux ni dans le stockage du navigateur.
