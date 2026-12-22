# Règles, tests et accessibilité

Détail des conventions du frontend. Les règles essentielles sont dans `frontend/CLAUDE.md`.

## Règles
- `pnpm add` uniquement. Pas de routeur ni de bibliothèque de cache de requêtes : hooks et contexte suffisent (constitution VII).
- Chaque appel au backend passe par `lib/api.ts`, dont les types reflètent exactement `backend/app/schemas/`. Toute modification d'un schéma Pydantic impose la mise à jour de `api.ts` dans la même tâche. Les événements SSE sont typés par l'union `StreamEvent` et validés à la lecture.
- Les tests portent sur le comportement visible : `getByRole`, `getByLabelText`, `findByText`. Simule `fetch` avec `mockFetch` (`src/test/fetch.ts`, routes `"MÉTHODE /chemin"`) et vérifie les appels avec `callsTo`. Une requête sans route simulée fait **échouer** le test. Pour un flux SSE simulé : `new Response('event: token\ndata: {"text":"x"}\n\n')`.
- **Minuteurs** : un comportement temporel (rafraîchissement des statuts) se teste avec des minuteurs simulés, `vi.useFakeTimers()` puis `await vi.advanceTimersByTimeAsync(ms)` (voir `KnowledgeBaseView.test.tsx`) : à l'échéance exacte, arrêt quand plus rien n'est en cours, arrêt au démontage, reprise après une erreur passagère. Jamais d'attente réelle.
- **Garde vue rouge** : un test nouveau se voit d'abord échouer, au besoin par une mutation temporaire du code (sauvegardée, restaurée et vérifiée par empreinte), notée au Journal de la tâche.
- Textes visibles en français. Accessibilité clavier : onglets selon le motif WAI-ARIA (flèches, Début, Fin), formulaires avec labels, régions `role="status"` / `aria-live="polite"` pour les statuts et les résultats, focus rendu après une navigation (titre de la base à l'ouverture, bouton de la base au retour).
- Pas de `any`, pas de `!` non justifié. L'état d'une fonctionnalité vit dans un hook (`useX`), et le composant se contente de l'afficher. Les composants de gestion sont pilotés par props (`onChanged`).
- En dev, `StrictMode` double les requêtes au montage : c'est normal.
- Fins de ligne LF (règle `* text=auto eol=lf`).
- Vérifications : `pnpm lint`, `pnpm typecheck` et `pnpm test`, tous verts.
