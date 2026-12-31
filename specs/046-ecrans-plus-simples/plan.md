# Plan 046 — Des écrans plus simples

Frontend seulement. Aucune dépendance, route, table ni ADR.

- **P1 Styles communs** : `features/agents/styles.ts` reçoit `SMALL_BUTTON`, `QUIET_DANGER`, `CONFIRM_DANGER`, `BADGE`. Les classes de boutons écrites dans chaque écran disparaissent.
- **P2 Cadre** : `PageHeader` reçoit le nom de l'écran depuis `App.tsx`. Largeur unique (`max-w-5xl`, centrée). Dans `AppFrame`, le milieu du menu défile seul.
- **P3 `layout/Views.tsx`** : les vues d'un écran (`aria-pressed`, comme Agents et Dépenses).
- **P4 Bases** : `KnowledgeBasesPanel` a deux vues ; `KnowledgeBaseView` garde ses sections montées et cache celles qui ne sont pas montrées (`hidden`), pour le garde des dépôts.
- **P5 Détails** : `<details>` natif. Les tableaux gardent leur nom accessible ; l'e-mail passe sous le nom.
- **P6 Vérification** : tests des écrans touchés, puis parcours au navigateur sur un monde fictif (`forge_test`), jamais sur `forge`.
