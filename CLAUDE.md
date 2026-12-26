# Forge — instructions pour Claude

Plateforme de développement d'agents IA : **backend** Python (FastAPI + LangGraph + deepagents) et **frontend** React (Vite + TypeScript + Tailwind).

L'utilisateur pilote, Claude exécute. On travaille en **Spec-Driven Development (SDD)** : aucune fonctionnalité n'est codée sans une spec validée.

## Documents de référence (à lire avant toute modification non triviale)

- [docs/constitution.md](docs/constitution.md) : principes non négociables. En cas de conflit, ils l'emportent.
- [docs/architecture.md](docs/architecture.md) : vue d'ensemble et flux de données.
- [docs/adr/](docs/adr/) : décisions d'architecture déjà prises. Ne pas les remettre en cause sans un nouvel ADR.
- [specs/](specs/) : une spec par fonctionnalité (`NNN-slug/spec.md`, `plan.md`, `tasks.md`).
- [backend/CLAUDE.md](backend/CLAUDE.md) et [frontend/CLAUDE.md](frontend/CLAUDE.md) : conventions par couche, avec leurs détails dans [docs/backend/](docs/backend/) et [docs/frontend/](docs/frontend/).

## Workflow SDD

| Étape | Commande | Produit | Sous-agent | Statut après |
|---|---|---|---|---|
| 1. Spécifier | `/spec-new <idée>` | `specs/NNN-slug/spec.md` | `spec-writer` | `draft` |
| 2. Planifier | `/spec-plan NNN` | `plan.md` (+ ADR si besoin) | `architect` | `planned` |
| 3. Découper | `/spec-tasks NNN` | `tasks.md` | `architect` | `ready` |
| 4. Implémenter | `/spec-implement NNN [T00x\|phase\|all]` | code + tests, cases cochées | `backend-engineer`, `agent-engineer`, `frontend-engineer` | `in-progress` |
| 5. Vérifier | `/spec-verify NNN` | `review.md` | `reviewer` | `done` ou retour en 4 |
| Suivi | `/spec-status` | tableau d'avancement | — | — |

Règles de passage :

1. **Porte de validation humaine entre chaque étape.** À la fin d'une étape, résume ce qui a été produit, liste les questions ouvertes, puis **arrête-toi**. Ne passe à l'étape suivante que sur instruction explicite de l'utilisateur. **Suspendue par l'utilisateur le 2026-12-26** pour les specs prévues (022, 023, 024, 014, 017, 028, 015) : l'agent prend sa propre recommandation pour chaque question, l'écrit dans la spec avec sa raison, et enchaîne sans s'arrêter. Les accords de la section « Accords de l'utilisateur » restent exigés : ce qui en dépend est mis de côté et listé à la fin, sans bloquer le reste.
2. La spec décrit le **quoi et le pourquoi**, jamais le comment. Le comment va dans `plan.md`.
3. Toute ambiguïté devient un marqueur `[À CLARIFIER: question]` dans la spec. On ne devine pas. Une spec qui contient encore des marqueurs ne peut pas passer en `planned`.
4. Si l'implémentation révèle que la spec ou le plan est faux, **arrête-toi** et propose la mise à jour du document. Ne dérive pas en silence.
5. Le statut est porté par le frontmatter de `spec.md` (`status:`). Mets-le à jour à chaque étape.

**Taille et rythme** (décision de l'utilisateur du 2026-12-17) :

- **Petites specs** : 25 à 30 tâches au maximum. Au-delà, propose un découpage en plusieurs specs avant d'écrire `tasks.md`.
- **Tests proportionnés** : hors sécurité, un test par critère d'acceptation, plus les cas d'erreur importants ; pas de variantes qui ne prouvent rien de nouveau. Restent **complets** : permissions, fuites entre organisations et entre bases, RLS et droits des rôles Postgres, secrets et journaux, injection.
- **Questions groupées** : pose toutes les questions d'une spec et de son plan au début, en une seule fois, chacune avec une recommandation. Avant de faire valider un plan, vérifie qu'il est applicable (droits de chaque rôle Postgres, listes fermées, statuts) pour ne pas s'arrêter pendant l'implémentation.

**Changement rapide (hors SDD)** : un correctif de bug évident, une faute de frappe, un renommage, ou une modification de moins de 30 lignes sans changement de comportement visible. Fais-le directement, avec un test si c'est un bug. En cas de doute, demande s'il faut une spec.

## Commandes

```powershell
.\scripts\dev.ps1                 # base Docker, migrations, API :8000, interface :5173, service d'embeddings, worker
.\scripts\check.ps1               # TOUTES les vérifications (exige Docker ; une seule fois, quand toutes les specs prévues sont finies)
.\scripts\db-reset.ps1            # détruit la base locale : seulement à la demande de l'utilisateur
```

Backend : `uv` seulement (`uv add`, `uv run`). Frontend : `pnpm` seulement. Tout le reste (worker, rattrapages, modèles locaux, tests `infra`, `models` et `live`, évaluations, LangGraph Studio) est dans [docs/commandes.md](docs/commandes.md).

## Définition de « terminé »

Une tâche est terminée seulement si :

- ses fichiers de tests passent, avec ruff et mypy, ou lint et typecheck (voir « Quand tester quoi ») ;
- chaque critère d'acceptation couvert a au moins un test qui le prouve ;
- la case est cochée dans `tasks.md` ;
- la doc impactée est à jour (`architecture.md`, ADR, CLAUDE.md de la couche).

Ne déclare jamais une tâche terminée sans avoir lancé les vérifications. Si l'une échoue, dis-le avec la sortie.

**Quand tester quoi** (décision de l'utilisateur du 2026-12-26, qui remplace celle du 2026-12-25) :

| Moment | Ce qu'on lance |
|---|---|
| Pendant une tâche | seulement les fichiers de tests de cette tâche, ruff et mypy (ou lint et typecheck) |
| Fin de phase | rien de plus : commit et push sur la branche de la spec |
| Fin de spec | rien de plus : la relecture (`/spec-verify`), sans `check.ps1` |
| Quand toutes les specs prévues sont finies (022, 023, 024, 014, 017, 028, 015) | **une seule fois**, `check.ps1` complet, puis la fusion de tout dans `main` |

- Les specs s'enchaînent sur des branches qui se suivent : chacune part de la précédente. Aucune fusion dans `main` avant ce `check.ps1` final. Il ne se relance que s'il est rouge, ou si du code a changé depuis. Jamais de fusion dans `main` sans un `check.ps1` complet et vert sur le code fusionné.
- Une tâche qui touche aux droits, à une table ou à une migration compte ses tests de droits et de fuite (`tests/db/test_isolation.py`, inventaires de routes) parmi ses fichiers de tests.
- Un sous-agent ne lance ni `check.ps1`, ni `run_parts`, ni la suite entière. Les gardes à voir rouges sont celles que la tâche nomme, pas davantage.
- Les tests n'utilisent que des données fictives, dans `forge_test` ou une base jetable. Jamais la base `forge`, qui contient les vraies données : les tests vident les tables.
- Tout nouveau fichier de tests de droits, de fuite, d'injection ou de journaux rejoint `SECURITY` (`backend/tests/run_parts.py`).

## Conventions transverses

Le détail est dans [docs/conventions.md](docs/conventions.md) : lis la partie concernée avant de toucher aux modèles, aux bases de connaissances, à Drive, à la recherche ou aux évaluations.

- **Langue** : specs, docs et échanges en français. Code, identifiants, commentaires et messages de commit en anglais.
- **Commits** : Conventional Commits avec la référence de la spec, par exemple `feat(agents): add web search tool [spec-003]`. Un commit par tâche ou par phase. Ne commite que sur demande de l'utilisateur.
- **Branches** : `feat/NNN-slug` par spec.
- **Contrat API** : les schémas Pydantic (`backend/app/schemas/`) font foi. Toute modification impose celle de `frontend/src/lib/api.ts` dans la même tâche, et inversement.
- **Secrets** : uniquement dans `.env`, non versionné. Ajoute toute nouvelle variable à `.env.example`. Claude ne modifie jamais `.env`.
- **Multi-organisations** : toute route déclare une permission, jamais un test de rôle ; toute table d'organisation porte `organization_id` avec RLS forcé dans la même migration ; une ressource d'une autre organisation répond comme une ressource inexistante.
- **Filtrage avant le modèle** : les droits sur les bases se filtrent dans la requête SQL. L'agent `rag` n'a aucun outil, et tout texte de document est une donnée, jamais une instruction.
- **Aucun contenu dans les journaux** : ni nom de document, ni passage, ni question, ni réponse. L'interface affiche du texte React, jamais du HTML.
- **LLM** : un modèle se construit toujours par `app.core.llm.get_chat_model(entry, settings)`. Une entrée du catalogue n'est jamais supprimée (`retired=True`). Avec Claude Opus 5.5, jamais de `temperature`, `budget_tokens`, `thinking: disabled` ni de `tool_choice` forcé.
- **Drive** : seul `backend/app/drive/` parle à Google Drive. Un document exige les droits sur la base **et** ceux, vérifiés en direct, de la personne qui lit ; le doute exclut, et rien ne le révèle.

## Accords de l'utilisateur (jamais d'initiative de l'agent)

- **Évaluations de niveau 2 et 3** : jamais lancées par `pytest`, `check.ps1` ni par l'agent seul. `plan` affiche l'annonce et un code. **L'agent ne fournit jamais lui-même ce code** : il montre l'annonce entière et attend que l'utilisateur le transmette dans son propre message, campagne par campagne. Une clé configurée ne vaut jamais accord. Plafond de 5 $ par campagne, sauf plafond fixé par l'utilisateur ; au moins 4 Gio libres et aucun modèle Ollama chargé pendant une indexation réelle ; base `forge_eval`, jamais `forge`.
- **Tests `live` et `models`** : seulement avec l'accord de l'utilisateur pour ce lancement.
- **Téléchargement de modèles** : jamais sans accord.
- **Google** : aucune action dans la console Google, ni sur les comptes. Aucun test Drive réel sans accord.
