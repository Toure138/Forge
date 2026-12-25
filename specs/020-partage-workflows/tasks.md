# Tâches de la spec 020 — Partage des workflows

**État** : 25 tâches en 7 phases, écrites le 25 décembre 2026. [Spec](spec.md) · [Plan](plan.md) · [ADR-0016](../../docs/adr/0016-pause-longue-et-budget-mis-de-cote.md)

**Règles communes**

- Écrire le test nommé, le voir échouer pour la raison attendue, implémenter, lancer les tests de la partie modifiée, ruff et mypy (ou lint et typecheck). Chaque tâche laisse le dépôt vert à elle seule.
- **Attente changée** : un test existant change dans la tâche qui change la règle, et la raison est notée au Journal. Jamais assoupli en silence. Un test que cette liste ne prévoit pas et qui devient rouge : s'arrêter et comprendre avant d'y toucher.
- **Contrat** : schémas Pydantic, `api.ts` et données de test de l'interface changent dans la même tâche.
- **Garde** : mutation temporaire du code qui doit faire échouer le test. La restaurer, la vérifier par empreinte, la noter au Journal. Une fonction SQL se change dans `forge_test` seulement, puis se remet à l'identique (texte, propriétaire, droits).
- **Jamais deux `pytest` en même temps** : les tâches backend se suivent toutes. `[P]` ne concerne que des tâches d'interface, dont les fichiers ne touchent à aucune tâche en cours.
- **Inventaires** : mis à jour dans la tâche qui les casse. Un nouveau fichier de droits, de fuite, d'injection ou de journaux rejoint `SECURITY` (`backend/tests/run_parts.py`) dans la tâche qui le crée.
- **Tests** (décision de l'utilisateur du 2026-12-25) : à partir de la phase 4, seuls les fichiers de tests de chaque tâche tournent. `check.ps1` complet : une seule fois, en T024.
- **Migrations** : arrêter l'API et le worker avant de les appliquer à `forge`. Une migration déjà appliquée à `forge` ne change plus : une correction en crée une autre.
- Aucun réseau, aucun vrai modèle, aucune campagne d'évaluation. Horloge injectée partout.
- **Branche** : la phase 1 peut être fusionnée seule. De T010 à T016, le partage marche sans que toutes ses fins soient couvertes : pas de fusion avant la clôture.

Fichiers de tests, sous `backend/tests/` : **coupures** `api/test_workflow_crashes.py`, **partage** `api/test_workflow_sharing.py`, **retrait** `api/test_workflow_withdrawal.py`, **gestion** `api/test_workflow_administration.py` (nouveaux).

## Précisions apportées au plan

Trouvées en découpant. Aucune ne change le comportement décidé.

| N° | Constat | Traitement |
|---|---|---|
| R1 | FR-22 a une partie serveur et une partie écran | Deux tâches, T004 et T005. Total : 24 au lieu de 23 |
| R2 | La fiche doit afficher la portée, mais `WorkflowSummary` ne la contient pas | Champ `scope`, rempli pour le propriétaire seulement. Vide pour les autres : il révélerait que d'autres personnes sont désignées (T009) |
| R3 | `auditFormat.ts` exige un libellé par action et par permission, sinon la vérification des types échoue | Les libellés arrivent avec le contrat (T006, T007). T022 traite les détails des entrées |
| R4 | Sans `CASCADE` depuis `memberships`, une personne qui a reçu un workflow ne pourrait plus partir | Le retrait des partages reçus au départ est fait avec le partage (T010). T016 ajoute « sans propriétaire » et le retour |
| R5 | Une ligne détachée survit à la suppression jusqu'au passage du worker | Les tests qui attendent « aucune exécution » après une suppression la cherchent après ce passage (T002) |
| R6 | Attentes changées que le plan ne nommait pas | `test_person_runs.py::test_stopped_run_is_logged_once` (T001) ; `test_migrations.py::test_workflow_run_constraints`, `::test_0013_downgrade_and_upgrade`, `::test_0014_downgrade_and_upgrade` (T001, T008) ; `test_document_access.py::test_queries_of_a_workflow_filter_explicitly` (T008) ; `test_workflow_departures.py::test_leaving_ends_runs_and_keeps_workflows` (T014) ; `test_workflow_rights.py::test_unreadable_bases_and_others_workflows_answer_the_same` (T014) |
| R7 | Une personne qui a reçu un workflow dont le modèle ne lui est pas permis ne pouvait pas en choisir un autre | Route `GET /workflows/{id}/models`, ajoutée au plan avec l'accord de l'utilisateur du 2026-12-25 (T025) |

## Phase 1 — Terminer ce que la 018 a laissé

- [x] **T001** `backend` — Migration `0016`, avec ce que le code doit changer pour rester vert.
  - **Tests** — `db/test_db_roles.py::test_expire_run_ends_cut_runs` (au travail ou arrêtée, 10 minutes après l'heure limite de l'étape ; réserve comptée ; vivante intacte ; ligne détachée et finie effacée) ; `::test_end_workflow_runs_tells_no_text` (personnes gardées, organisation active seulement, budget rendu une fois, rien rendu à l'appelant pour une exécution au travail) ; `::test_expiry_role_reads_no_text` et `::test_end_member_runs_stays_in_the_active_organization` étendus ; `db/test_migrations.py::test_0016_downgrade_and_upgrade` ; `coupures::test_cut_run_ends_once[ne revient pas]` ; `services/test_person_runs.py::test_stopped_run_is_logged_once`.
  - **Fichiers** — `migrations/versions/0016_*.py`, `db/tables.py`, `services/{workflow_runs,person_runs}.py` (un arrêt garde l'heure limite, une fin l'efface, la règle des 24 heures par validation disparaît), `ingestion/workflow_expiry.py` (statut et raison rendus par la fonction).
  - **Attentes changées** — suppression d'exécutions permise à `forge_expiry` ; contraintes de l'heure limite et du workflow ; `test_0013` et `test_0014` partent de leur propre révision, car ils comparent des colonnes entières ; arrêt journalisé 6 minutes après, et non plus d'un jour.
  - **Inventaires** — `SECURITY_DEFINER_WHITELIST` (dix), `EXPIRY_*`, données de `db/conftest.py`, `SECURITY` (`api/test_workflows.py`, `api/test_workflow_crashes.py`).
  - **Garde** — marge de 10 minutes retirée ; budget rendu pour une exécution coupée ; organisation active oubliée ; colonne `answers` lisible par `forge_expiry`.
  - **Dépend de** : rien. **FR-12, FR-21. AC-20.**
- [x] **T002** `backend` — Suppression et retour de la personne.
  - **Tests** — `coupures::test_cut_run_ends_once[supprime le workflow]`, `[rouvre sa liste]`, au travail et déjà arrêtée ; `api/test_workflow_approval.py::test_deleted_workflow_gives_the_rest_back`.
  - **Fichiers** — `services/workflows.py` (workflow verrouillé, puis `app_end_workflow_runs`, puis suppression), `services/workflow_runs.py` (`before_delete` disparaît ; `expire` termine aussi les flux morts ; une ligne détachée est introuvable par les routes, visible par son flux), `services/audit.py` (entrée sans auteur), `api/workflow_streams.py` (ligne disparue : aucune entrée).
  - **Attentes changées** — `workflow.deleted` sans `run_id` ; fin d'une attente supprimée : raison `access_lost`, sans auteur ; R5. `services/test_workflow_concurrency.py` : l'ordre des mois est tenu par la fonction SQL.
  - **Garde** — exécution au travail effacée avec le workflow ; ligne détachée montrée par `GET /workflow-runs/{id}` ; entrée écrite pour une ligne disparue.
  - **Dépend de T001. FR-12, FR-21. AC-20.**
- [x] **T003** `backend` — Une seule fin, quoi qu'il arrive.
  - **Tests** — `coupures::test_cut_run_ends_once[quitte l'organisation]` ; `::test_live_run_is_never_touched` (étape longue, délai renouvelé, passages du worker) ; `services/test_workflow_concurrency.py::test_worker_and_return_end_a_cut_run_once` (vraies connexions ; flux qui se réveille trop tard compris).
  - **Fichiers** — `services/person_runs.py` (`_workflow_at_work` filtre sur le statut attendu et `finished_at`, puis contrôle le nombre de lignes).
  - **Garde** — nombre de lignes non contrôlé ; réserve non réglée par le flux tardif.
  - **Dépend de T002. FR-21. AC-20.**
- [x] **T004** `backend` — FR-22, côté serveur.
  - **Test** — `coupures::test_unreadable_approval_is_still_an_approval` : l'attente est écrite, la lecture échoue ; l'événement `approval` arrive sans liste ni texte, une seule exécution existe, et une lecture suivante montre le contenu. Liste, puis texte.
  - **Fichiers** — `api/workflow_streams.py`. Forme de l'événement inchangée, donc `api.ts` aussi.
  - **Garde** — erreur laissée après l'écriture de l'attente ; texte de l'exception au journal technique.
  - **Dépend de T003. FR-22. AC-21.**
- [x] **T005** `[P]` `frontend` — FR-22, côté écran.
  - **Test** — `WorkflowRun.test.tsx` : « flux coupé : l'exécution est relue avant toute annonce » (en attente, arrêtée, relecture impossible avec « Réessayer », jamais « Lancer à nouveau ») ; validation sans contenu montrée comme une validation.
  - **Fichiers** — `features/workflows/useWorkflowRun.ts`, `WorkflowRun.tsx` si besoin.
  - **Garde** — échec annoncé sans relecture.
  - **En parallèle de T001 à T004. FR-22. AC-21.**

**Fin de phase 1** — `.\scripts\check.ps1` complet (migration `0016`).

## Phase 2 — Contrat et droits

- [x] **T006** `backend` — Contrat : ce qui s'ajoute sans rien changer d'existant.
  - **Tests** — `test_workflow_schemas.py::test_sharing_bodies_and_the_view_of_administrators` (champs inconnus refusés ; `WorkflowAdminItem` : exactement les cinq champs prévus) ; `lib/errors.test.ts`, `auditFormat.test.ts`.
  - **Fichiers** — `schemas/workflows.py` (partage, gestion ; schémas de la 009 réutilisés), `schemas/audit.py` (cinq actions), `frontend/src/lib/{api,errors}.ts` (types, `workflow_already_shared`, message C1 pour un workflow), `auditFormat.ts` (cinq libellés).
  - **Garde** — description ajoutée à `WorkflowAdminItem`.
  - **Dépend de T004, T005. FR-2, FR-14, FR-20. AC-2, AC-14.**
- [x] **T007** `backend` — Droits et personnes désignables.
  - **Test** — `test_authz.py::test_workflow_actions` : chaque rôle, portée et propriété ; un Invité n'a rien, même désigné ; un administrateur sans partage supprime et désigne seulement.
  - **Fichiers** — `core/authz.py` (`workflows:administer`, `WorkflowAction`, `workflow_actions`), `services/people.py` (sorti de `services/configured_agents.py`, sans changement de comportement), `frontend/src/lib/api.ts`, `src/test/fixtures.ts`, `auditFormat.ts` (libellés des permissions).
  - **Inventaires** — `test_permission_matrix.py`, `AuditLogPanel.test.tsx`, permissions fermées aux Invités.
  - **Garde** — `workflows:use` oublié pour une personne désignée ; lancement donné à un administrateur sans partage.
  - **Dépend de T006. FR-1, FR-4, FR-19. AC-1.**
- [x] **T008** `backend` — Migration `0017`, avec ce que le code doit changer pour rester vert.
  - **Tests** — `db/test_isolation.py::test_new_tables_leak` (`workflows`, `workflow_knowledge_bases`, `workflow_shares`), `::test_workflow_rows_stay_in_their_organization`, `::test_runs_stay_with_their_person` (au nom d'Alice, aucune exécution d'Eve, même sur un workflow d'Alice) ; `db/test_migrations.py::test_0017_downgrade_and_upgrade` (workflows existants privés ; exécutions d'autres personnes perdues au retour).
  - **Fichiers** — `migrations/versions/0017_*.py`, `db/tables.py`, `services/workflows.py` (`revision` écrite ; liens sans propriétaire), `services/document_access.py`, `tests/factories.py` (partager un workflow, le partager avec l'organisation).
  - **Attentes changées** — `test_isolation.py::test_workflow_rows_stay_with_their_person`, remplacé par les deux tests ci-dessus ; `test_document_access.py::test_queries_of_a_workflow_filter_explicitly` : les bases branchées se filtrent par organisation, les passages toujours par personne ; tests de migration de la 018 (R6).
  - **Inventaires** — `EXPECTED_TABLES`, `APP_PRIVILEGES`, `WORKFLOW_WRITES`, `ORG_TABLES`, `WRITES`, `NEW_TABLE_ACCESS`, `TABLES_ADDED_BY_020`, données de `db/conftest.py`.
  - **Garde** — politique de `workflow_shares` retirée ; politique de `workflow_runs` élargie à l'organisation ; `CASCADE` ajouté depuis `memberships`.
  - **Dépend de T007. FR-1, FR-19. AC-1, AC-18.**
- [x] **T009** `backend` — Porte unique, liste et fiche.
  - **Tests** — `partage::test_each_person_does_only_what_the_scope_allows`, pour lister, lire et modifier (étendu en T010, T011, T014, T015) ; `partage::test_former_owner_has_no_name` (« sans propriétaire », sans l'ancien nom) ; `lib/api.test.ts` ; `AgentsPanel.test.tsx` (un workflow reçu n'est pas dans « Mes agents »).
  - **Fichiers** — `core/authz.py` (`require_workflow`), `services/workflows.py` (`authorize`, relu sous verrou avant d'écrire ; liste par `workflow_actions`), `routes/workflows.py`, `schemas/workflows.py` (`WorkflowSummary` avec R2 ; `WorkflowDetail` séparé), `api.ts`, `src/test/fixtures.ts`, `AgentsPanel.tsx` (filtre `is_owner` seulement).
  - **Attente changée** — `test_workflow_rights.py::test_every_query_names_the_person` : l'organisation est toujours nommée, la décision vient de `workflow_actions`.
  - **Inventaires** — `test_route_protection.py`, matrice des permissions, `SECURITY` (`api/test_workflow_sharing.py`).
  - **Garde** — étapes entières dans la liste ; `scope` rempli pour une personne qui a reçu ; 403 au lieu de 404 sans accès ; ancien nom rendu.
  - **Dépend de T008. FR-4, FR-5, FR-6, FR-17. AC-1, AC-3.**

**Fin de phase 2** — `.\scripts\check.ps1` complet (migration `0017`, `app/core/authz.py`).

## Phase 3 — Partager et lancer

- [x] **T010** `backend` — Partager, retirer un partage, partager avec l'organisation.
  - **Tests** — `partage::test_ineligible_people_get_one_answer` (Gina, inconnue, Dave : réponses identiques, rien n'est créé) ; `partage::test_shares_come_and_go` (déjà partagé, déjà retiré, partages nommés gardés sous un partage avec l'organisation, partages reçus retirés par un départ avec leur entrée) ; `lib/api.test.ts`.
  - **Fichiers** — `services/workflows.py` (partages, `release_person` pour les partages reçus : R4), `services/memberships.py`, `routes/workflows.py` (trois routes), `api.ts` (trois appels).
  - **Inventaires** — `ROUTES_ADDED_BY_020`, `UNSAFE_ROUTES_REVIEWED`, `test_cross_org_ids.py`, matrice.
  - **Garde** — message différent pour un Invité ; adhésion non verrouillée ; adresse au journal.
  - **Dépend de T009. FR-1, FR-2, FR-3, FR-17, FR-20. AC-1, AC-2.**
- [x] **T011** `backend` — Lancer un workflow reçu, avec ses droits et son budget.
  - **Tests** — `partage::test_unreadable_base_reaches_nothing` ; `::test_no_readable_base_refuses_the_launch` (Frank) ; `::test_launcher_pays` (budget d'Eve insuffisant, celui d'Alice suffisant : refus) ; `::test_owner_change_waits_for_the_next_launch` (consigne, écran ouvert, base débranchée) ; `::test_fingerprint_says_nothing_of_the_steps`.
  - **Fichiers** — `services/workflow_runs.py` (accès relu sous le verrou partagé du workflow, au lancement et à l'accord ; empreinte sur `revision`), `services/workflows.py` (`revision` renouvelée si les étapes changent), `routes/workflows.py` (`workflow:launch`).
  - **Garde** — bases du propriétaire utilisées ; réserve sur le compte du propriétaire ; étapes remises dans l'empreinte ; `revision` non renouvelée.
  - **Dépend de T010. FR-3, FR-7, FR-8, FR-11. AC-1, AC-5, AC-7, AC-10.**
- [x] **T012** `backend` — Fin des exécutions d'une personne qui perd l'accès.
  - **Tests** — `retrait::test_lost_access_ends_the_runs` : partage nommé retiré, fin du partage avec l'organisation, suppression par Alice ; au travail et en attente ; même réponse, budget rendu une fois, entrée au nom d'Eve et sans auteur (deux causes ajoutées en T014 et T015) ; `::test_access_by_another_way_keeps_the_run` ; `::test_sources_after_a_withdrawal_and_a_deletion`.
  - **Fichiers** — `services/workflow_runs.py` (appel d'`app_end_workflow_runs` avec les personnes gardées ; exécution finie par `access_lost` : introuvable), `services/workflows.py` (partages écrits **avant** de toucher aux exécutions).
  - **Inventaire** — `SECURITY` (`api/test_workflow_withdrawal.py`).
  - **Garde** — personnes gardées oubliées ; exécution encore lisible après un retrait ; exécution terminée avant le retrait rendue introuvable ; nombre d'exécutions rendu par la route.
  - **Dépend de T011. FR-9, FR-12, FR-13, FR-20. AC-11, AC-13.**
- [x] **T013** `backend` — Concurrence.
  - **Tests** — `services/test_workflow_concurrency.py::test_withdrawal_against_launch_and_approval`, `::test_withdrawal_against_expiry_and_departure`, `::test_everything_at_once_ends_each_run_once` étendu aux retraits et à une seconde personne. Vraies connexions, ordre observé dans PostgreSQL, délai maximal, comptes de la personne, de l'organisation et de la plateforme égaux.
  - **Fichiers** — corrections éventuelles.
  - **Garde** — accès relu hors du verrou ; verrou partagé retiré ; `CASCADE` laissé effacer les partages après les exécutions (interblocage).
  - **Dépend de T012. FR-12. AC-12.**

**Fin de phase 3** — `.\scripts\check.ps1 -Phase -Tests api/test_workflow_launch.py,api/test_workflow_runs.py,api/test_workflow_cost.py,api/test_configured_agents.py,api/test_members.py,api/test_organizations.py,api/test_audit.py,evaluations/test_surface.py,test_workflow_schemas.py,test_errors.py,agents,services`

## Phase 4 — Gérer

- [x] **T014** `backend` — Vue de gestion et suppression par un administrateur.
  - **Tests** — `gestion::test_administrators_see_five_facts_and_manage`, sauf la désignation (workflow privé, consignes absentes de toute réponse, ni lecture ni lancement) ; `::test_member_cannot_administer` (403 au journal de l'organisation ; sans accès, 404 au journal de la plateforme) ; `::test_former_orphans_have_no_owner` ; `retrait::test_lost_access_ends_the_runs[suppression par Bob]` ; `lib/api.test.ts`.
  - **Fichiers** — `services/workflows.py` (requête propre à la gestion), `routes/workflows.py` (`/administration` déclarée avant `/{id}` ; suppression par `workflow:delete`, `by_administrator`), `api.ts`.
  - **Attentes changées** — dans `test_workflow_rights.py::test_unreadable_bases_and_others_workflows_answer_the_same` et `test_workflow_departures.py::test_leaving_ends_runs_and_keeps_workflows`, les administrateurs peuvent maintenant supprimer. Lire, modifier et lancer répondent toujours 404.
  - **Inventaires** — routes, matrice, `SECURITY` (`api/test_workflow_administration.py`).
  - **Garde** — description sélectionnée par la requête de gestion ; nom d'un propriétaire parti ; suppression permise à un Membre qui a reçu le workflow.
  - **Dépend de T013. FR-6, FR-14, FR-15, FR-17, FR-20. AC-1, AC-11, AC-14, AC-16.**
- [x] **T015** `backend` — Désigner un propriétaire.
  - **Tests** — `gestion::test_new_owner_takes_over` (Eve, base « RH » non accessible et débranchable, partage pris fin, Alice sans accès) ; `::test_owner_of_fifty_can_be_designated` ; `::test_administrators_see_five_facts_and_manage` complété (Carole ; Dave, Gina et une inconnue : même refus ; Bob se désigne : entrée au journal) ; `retrait::test_lost_access_ends_the_runs[autre propriétaire]` ; un cas de désignation contre départ dans `services/test_workflow_concurrency.py` ; `lib/api.test.ts`.
  - **Fichiers** — `services/workflows.py`, `routes/workflows.py`, `api.ts`.
  - **Inventaires** — routes, `test_cross_org_ids.py`, matrice.
  - **Garde** — partage du nouveau propriétaire gardé ; exécutions de l'ancien non terminées ; limite de 50 appliquée ; `workflow.admin_access` oublié.
  - **Dépend de T014. FR-12, FR-15, FR-16, FR-20. AC-1, AC-11, AC-14, AC-15.**
- [x] **T016** `backend` — Départ du propriétaire et retour.
  - **Tests** — `api/test_workflow_departures.py::test_received_workflow_survives_its_owner` (départ, retrait, passage à Invité ; Eve approuve et relance ; un `workflow.ownerless` par workflow, privés compris) ; `::test_return_gives_back_what_nobody_took`.
  - **Fichiers** — `services/workflows.py` (`release_person` complété). Aucune modification de workflow au départ.
  - **Garde** — propriétaire vidé au départ ; exécution d'une autre personne terminée ; partages reçus rendus au retour.
  - **Dépend de T015. FR-17, FR-18, FR-20. AC-16, AC-17.**

**Fin de phase 4** — commit et push, sans série supplémentaire.

## Phase 5 — Preuves

- [x] **T017** `backend` — Confidentialité, tests complets.
  - **Tests** — `partage::test_receiver_never_gets_the_owners_texts` (mots repères ; fiche, lancement, flux, refus, panne ; seul le message de validation arrive, au moment d'y répondre) ; `::test_drive_document_of_the_owner_changes_nothing` (refus et silence de Google) ; `::test_run_of_another_person_does_not_exist` (trois états, quatre personnes, cinq actions) ; `::test_owner_sees_the_same_with_and_without_runs`. Relire que `test_each_person_does_only_what_the_scope_allows` couvre chaque route et chaque portée.
  - **Fichiers** — corrections éventuelles.
  - **Garde** — consigne dans un refus ; nom d'une base illisible ; attentes d'Eve dans la fiche d'Alice ; nom des autres personnes désignées.
  - **Dépend de T016. FR-4 à FR-9. AC-1, AC-3, AC-6, AC-8.**
- [x] **T018** `backend` — Injection et journaux, tests complets.
  - **Tests** — `api/test_workflow_injection.py::test_owner_texts_change_nothing_for_the_launcher` (consigne, nom d'étape, message ; modèle factice qui obéit) ; `api/test_workflow_logs.py::test_sharing_is_logged_without_content` (chaque fait de FR-20 avec son auteur ; mots repères absents de tous les journaux au niveau DEBUG et de toutes les tables d'audit).
  - **Fichiers** — corrections éventuelles.
  - **Garde** — nom du workflow au journal ; message pris pour un accord ; auteur du retrait mis sur l'entrée d'Eve.
  - **Dépend de T017. FR-10, FR-20. AC-9, AC-19.**

**Fin de phase 5** — commit et push, sans série supplémentaire.

## Phase 6 — Interface

- [x] **T019** `[P]` `frontend` — Partager depuis l'éditeur.
  - **Tests** — `SharingSection.test.tsx` et `WorkflowEditor.test.tsx` : « partage et retire au clavier » ; rappel « aucun droit sur les bases » ; phrase sur ce que voient les administrateurs ; confirmation générale avant un retrait ; refus C1 sans perdre l'adresse. Les tests de l'agent gardent leurs attentes.
  - **Fichiers** — `features/agents/SharingSection.tsx` (commun), `AgentForm.tsx`, `features/workflows/WorkflowEditor.tsx`, `lib/workflows.ts` (phrase commune).
  - **Garde** — retrait sans confirmation.
  - **Dépend de T010. FR-1, FR-2, FR-3, FR-9, FR-14. AC-2, AC-4.**
- [x] **T020** `frontend` — Workflows reçus et messages.
  - **Tests** — `AgentsPanel.test.tsx` (« Partagés avec moi » : fiche sans « Modifier » ni « Supprimer », sans propriétaire, aucune base accessible) ; `WorkflowLaunch.test.tsx` (message de FR-8, selon qui le lit) ; `WorkflowRun.test.tsx` (un seul message, au travail et en attente) ; `ApprovalStep.test.tsx` (« Message de l'auteur du workflow »).
  - **Fichiers** — `AgentsPanel.tsx`, `WorkflowRow.tsx`, `WorkflowLaunch.tsx`, `WorkflowRun.tsx`, `useWorkflowRun.ts`, `ApprovalStep.tsx`, `lib/errors.ts`.
  - **Garde** — « Modifier » montré à une personne qui a reçu ; raison du retrait affichée.
  - **Dépend de T018, T019. FR-5, FR-7, FR-8, FR-10, FR-12, FR-14, FR-17. AC-3, AC-5, AC-9, AC-11.**
- [x] **T021** `[P]` `frontend` — Gestion.
  - **Tests** — `AdminAgentsPanel.test.tsx` : agents et workflows dans une liste, avec leur type ; désigner, se désigner (avertissement), supprimer ; panne d'une vue sans cacher l'autre ; clavier.
  - **Fichiers** — `AdminAgentsPanel.tsx`, `useAdminAgents.ts`.
  - **Attente changée** — liste des requêtes.
  - **Garde** — suppression envoyée à la route des agents.
  - **Dépend de T015. En parallèle de T019, T020 et T022. FR-9, FR-14, FR-15. AC-14.**
- [x] **T022** `[P]` `frontend` — Journal d'audit.
  - **Tests** — `auditFormat.test.ts`, `AuditLogPanel.test.tsx` : portée, personne, raison, ancien et nouveau propriétaire, suppression par un administrateur, exécution terminée sans auteur ; tout autre détail caché ; `run_id` des anciennes suppressions toujours affiché.
  - **Fichiers** — `features/audit/auditFormat.ts`.
  - **Garde** — détail inconnu affiché.
  - **Dépend de T015. En parallèle de T019, T020 et T021. FR-20. AC-19.**

- [x] **T025** `backend` `frontend` — Choisir un autre modèle pour un workflow reçu (R7).
  - **Tests** — `partage::test_receiver_chooses_among_their_models` : modèle du workflow non permis à Eve, liste selon **ses** bases, défaut vide et non nommé, puis lancement accepté avec un autre modèle ; aucune base lisible : 409 ; workflow non partagé : 404 ; aucun nom de base ni consigne dans la réponse. `WorkflowLaunch.test.tsx` : la personne choisit un autre modèle et lance, sans lire `GET /workflows/{id}`. `lib/api.test.ts`.
  - **Fichiers** — `routes/workflows.py`, `api.ts` (`listWorkflowModels`), `useLaunch.ts`, `useUsableModels.ts`.
  - **Inventaires** — routes, `ROUTES_ADDED_BY_020`, `test_cross_org_ids.py`, matrice.
  - **Garde** — modèles calculés avec les bases du propriétaire ; modèle non permis nommé.
  - **Dépend de T018, T020. FR-5, FR-7. AC-5.**

**Fin de phase 6** — commit et push, sans série supplémentaire.

## Phase 7 — Clôture

- [x] **T023** `docs` — Documentation. `architecture.md` (routes, permissions, tables, fonctions, fins, journal ; « Limites connues » corrigées), `conventions.md` (exception provisoire retirée), `docs/backend/{base-de-donnees,agents-configures,regles,tests}.md`, `docs/frontend/{structure,regles}.md`, `docs/commandes.md` (ce que termine le worker), spec 018 (fin de l'exception de FR-35), `plan.md` (R1 à R6 et précisions des tâches). **Test** — relecture : chaque route, permission, table, fonction, action et code nouveau y figure. **Dépend de T020, T021, T022, T025. FR-19, FR-21.**
- [x] **T024** `docs` — Clôture : `.\scripts\check.ps1` complet et vert, `pnpm build`. Parcours dans un navigateur, base jetable, faux modèle et données fictives, à 1440 et 360 px, à la souris puis au clavier : partager, lancer, retirer pendant une attente, gérer, désigner, partir et revenir. Chaque test nommé ici existe, chaque garde est au Journal, chaque critère a son test. **Dépend de T023. AC-1 à AC-21.**

**Fin de phase 7** — `.\scripts\check.ps1` complet (T024), avant `/spec-verify 020`.

## Couverture des critères

| Critère | Tâches | Critère | Tâches |
|---|---|---|---|
| AC-1 | T007, T008, T009, T010, T011, T014, T015, T017 | AC-12 | T013 |
| AC-2 | T006, T010, T019 | AC-13 | T012 |
| AC-3 | T009, T017, T020 | AC-14 | T006, T014, T015, T021 |
| AC-4 | T019 | AC-15 | T015 |
| AC-5 | T011, T020, T025 | AC-16 | T014, T016 |
| AC-6 | T017 | AC-17 | T016 |
| AC-7 | T011 | AC-18 | T008 |
| AC-8 | T017 | AC-19 | T018, T022 |
| AC-9 | T018, T020 | AC-20 | T001, T002, T003 |
| AC-10 | T011 | AC-21 | T004, T005 |
| AC-11 | T012, T014, T015, T020 | | |

## Journal

Notes d'implémentation, attentes changées, gardes vues rouges, avec la date.

### T001 (2026-12-25)

- **Fait** : migration `0016`, dixième fonction protégée, un arrêt garde l'heure limite de l'étape, le worker termine les flux morts et efface les lignes détachées finies.
- **Précisions, sans effet visible** :
  - `p_deleted` ignore `p_kept` : personne ne garde une exécution d'un workflow supprimé ; `p_kept` nul vaut « personne n'est gardé » ;
  - jusqu'à `0017`, une exécution appartient au propriétaire du workflow : « personnes gardées » est prouvé avec une seule personne, le cas à plusieurs vient en T012 ;
  - le coût d'une exécution coupée compte la réserve au coût réel si elle était déjà réglée.
- **Attentes changées** :
  - celles prévues par la tâche, sauf `test_0013_downgrade_and_upgrade`, qui passe sans changement ;
  - **non prévue** : `test_db_roles.py::test_expire_run_ends_one_and_gives_back_once`. Son exécution « au travail » avait un délai dépassé de 25 heures : FR-21 la termine, à raison. Elle a maintenant un délai en cours, et prouve toujours qu'une exécution vivante n'est pas touchée.
- **Gardes vues rouges, puis restaurées** : marge de 10 minutes retirée ; budget rendu pour une exécution coupée ; organisation active oubliée ; colonne `answers` lisible par `forge_expiry`. Fonctions et droits comparés après remise (texte, propriétaire, droits).

### T002 (2026-12-25)

- **Fait** : une suppression verrouille le workflow et termine ses exécutions par `app_end_workflow_runs` ; ouvrir sa liste, une fiche ou une exécution termine les flux morts ; un flux dont la fin est déjà écrite, ou dont la ligne a disparu, rend le reste sans écrire d'entrée.
- **Précisions** :
  - « sans auteur » vaut pour toute fin `stopped` avec la raison `access_lost`, quel que soit celui qui l'écrit (suppression, flux, retour) : la règle est dans `person_runs.journal_run` ;
  - ces entrées ont le résultat « refusé » (`denied`), comme toute fin par `access_lost`. Celle d'une suppression était « erreur » en 018 ;
  - une exécution que la personne avait déjà arrêtée garde son entrée sans raison, avec son auteur si son flux l'écrit ;
  - une exécution coupée, puis supprimée avant d'être terminée, finit `stopped` et non `interrupted`.
- **Attentes changées** : celles prévues. `test_workflow_concurrency.py::test_only_one_wins[approved, then deleted]` : la ligne arrêtée reste, détachée. `test_workflow_rights.py::test_lost_right_acts_at_each_moment[workflow deleted]` (R5, raison `access_lost`). `test_months_are_taken_from_the_oldest[delete]` passe sans changement : il prouve maintenant l'ordre de la fonction SQL.
- **Test ajouté en plus** : `coupures::test_stream_that_wakes_too_late_adds_no_entry` (ligne gardée ou effacée), dont la troisième garde a besoin.
- **Gardes vues rouges, puis restaurées** : exécution au travail effacée avec le workflow ; ligne détachée montrée ; entrée écrite pour une ligne disparue ; en plus, auteur mis sur une fin par perte d'accès.

### T003 (2026-12-25)

- **Fait** : `person_runs.workflow_at_work` (sans tiret depuis T002, `workflow_runs.expire` l'appelle) filtre sur le statut attendu et l'absence de fin, puis contrôle le nombre de lignes. Avant la correction, le worker et le retour de la personne écrivaient deux entrées.
- **Précisions** : la course est jouée par paires (worker, retour, flux tardif), dans les deux ordres, au travail et déjà arrêtée. Le flux est le vrai (`_Stream`), sur une vraie connexion. Les suites « quitte l'organisation » et « exécution vivante » étaient vertes dès leur écriture, grâce à T001 et T002 : leurs propres gardes le prouvent.
- **Gardes vues rouges, puis restaurées** : nombre de lignes non contrôlé ; réserve non réglée par le flux tardif ; en plus, filtre sur le statut et la fin retiré, marge du worker retirée (exécution vivante), délai non renouvelé avant un appel, heure limite changée par un départ.

### T004 (2026-12-25)

- **Fait** : une fois l'attente écrite, l'événement `approval` part toujours. Si son contenu ne peut pas être lu, il part sans liste ni texte (`may_stop_early` faux), et la panne va au journal technique sous le nom `approval_not_shown`, avec les seuls noms de classe et l'endroit du code. Forme de l'événement inchangée.
- **Limite** : `GET /workflow-runs/{id}` répond toujours par une erreur si la lecture échoue encore. L'écran la présente comme une relecture impossible, avec « Réessayer » (T005).
- **Gardes vues rouges, puis restaurées** : erreur laissée après l'écriture de l'attente ; texte de l'exception au journal technique.

### T005 (2026-12-25)

- **Fait** : un flux coupé ou fermé sans fin ne dit plus un échec. L'écran relit l'exécution (« Vérification de l'exécution… »), puis montre la validation ou la fin. Relecture impossible : « Réessayer », jamais « Relancez ».
- **Précision** (reportée dans `plan.md`) : relue encore au travail après une coupure, l'écran dit qu'elle n'est pas terminée et propose « Réessayer », sans relecture automatique ni « Lancer à nouveau ». « Dans une autre page » ne vaut que pour une exécution ouverte depuis la liste.
- **Attente changée** : « un flux coupé ou incomplet n'est jamais une fin normale » attendait un échec immédiat ; remplacé par les tests « flux coupé (spec 020, FR-22, AC-21) ».
- **Gardes vues rouges** (restaurées, empreintes identiques) : échec annoncé sans relecture ; `agent_error` qui invite à relancer ; exécution inconnue relue ; vérification sans focus ; coupure oubliée après une relecture ratée ; toute relecture prise pour une coupure.
- **Limite gardée** : un flux coupé avant de nommer l'exécution ne peut pas être relu ; l'échec est dit, comme en 018.
- **Vérifié** : lint et types sans erreur ; suite vitest entière, 933 passés (53 fichiers). Pas de navigateur (T024).

### Fin de la phase 1 (2026-12-25)

- **`check.ps1` complet** : vert, sur tout le code de la phase. Chiffres : rest 2621 passed, 54 skipped ; forge_test 817 passed ; api 1608 passed ; frontend 933.

### T006 (2026-12-25)

- **Fait** : corps de partage, vue de gestion (exactement cinq champs), cinq actions d'audit, et leur miroir dans l'interface (types, messages, libellés). Rien d'existant ne change.
- **Précision** : les libellés des actions sont contrôlés dans `AuditLogPanel.test.tsx`, qui porte déjà cette liste, et non dans `auditFormat.test.ts`.
- **Garde vue rouge, puis restaurée** : description ajoutée à `WorkflowAdminItem`.

### T007 (2026-12-25)

- **Fait** : `workflows:administer` (Propriétaire, Admin), les quatre actions sur un workflow, et `workflow_actions`, seul endroit qui les décide. `services/people.py` reçoit la recherche verrouillée d'une personne et son refus unique ; les agents l'utilisent sans changement de comportement.
- **Précisions** : supprimer en tant que propriétaire exige aussi `workflows:use`, pour qu'un Invité encore inscrit comme propriétaire n'ait vraiment rien. La ligne « gestion » de la matrice des permissions attend sa route (T014) : chaque ligne de cette matrice est essayée par une vraie requête.
- **Attentes changées** : les listes de permissions de `test_authz.py`, `test_members.py` et `test_organizations.py` gagnent la nouvelle ; deux tests des agents nomment `people.lock_eligible` à son nouvel endroit.
- **Gardes vues rouges, puis restaurées** : `workflows:use` oublié pour une personne désignée ; lancement donné à un administrateur sans partage.

### T008 (2026-12-25)

- **Fait** : migration `0017`, dans les deux sens. `workflows`, ses bases et ses partages se lisent par organisation ; une exécution reste à sa seule personne. Aucun partage n'est encore possible par l'API.
- **Précisions** :
  - les colonnes ajoutées sont remplies par une valeur par défaut, retirée aussitôt : le RLS forcé n'est levé qu'au retour arrière ;
  - sous RLS forcé, PostgreSQL accepte une clé étrangère sans regarder les lignes. Le retour arrière remet donc ses deux clés avant de rétablir le RLS forcé ;
  - la personne d'une exécution pointe vers `users`, comme pour une conversation : l'ancienne clé le garantissait par le propriétaire du workflow ;
  - `revision` est écrite à la création. Elle sera renouvelée et lue en T011.
- **Attentes changées** :
  - `test_workflow_rows_stay_with_their_person` est remplacé par les deux tests prévus ;
  - `test_queries_of_a_workflow_filter_explicitly` : les bases branchées ne dépendent plus de la personne ;
  - `test_bases_are_read_again_each_time`, **non prévu par la liste** : même règle. Dans l'exécution d'un workflow d'une autre personne, Eve lit les documents qu'elle peut lire elle-même, et rien d'une base que seul le propriétaire lit. L'attente était « rien » ;
  - `test_0016_downgrade_and_upgrade`, **non prévu par la liste** : il comparait 0016 à la dernière migration, et compare maintenant à 0016 ;
  - `test_membership_still_used_by_a_base_cannot_be_deleted` couvre aussi les partages de workflow.
- **Gardes vues rouges, puis restaurées** : RLS de `workflow_shares` retiré ; politique de `workflow_runs` élargie à l'organisation ; `CASCADE` ajouté depuis `memberships` ; exécutions d'autres personnes gardées au retour arrière.

### T009 (2026-12-25)

- **Fait** : `require_workflow` est la porte de la lecture et de la modification, avec le droit relu sous verrou avant d'écrire. La liste montre les miens et ceux que j'ai reçus, sans aucun autre texte du propriétaire ; `scope` n'est rempli que pour lui. `WorkflowDetail` est séparé et porte les partages. « Mes agents » ne montre que les miens.
- **Précisions** :
  - la suppression et le lancement ne changent pas de porte ici : ils n'atteignent que les workflows de la personne, jusqu'à T014 et T011. Sinon, un administrateur aurait pu supprimer dès maintenant ;
  - les requêtes qui lisent les textes du propriétaire ou qui écrivent nomment toujours l'organisation **et** le propriétaire, en plus de la porte ;
  - un refus 404 à la lecture ou à la modification va maintenant au journal de la plateforme (`workflow_access_denied`), comme pour un agent ;
  - `test_route_protection.py` liste les sept routes de `/workflows` avec leur permission. La matrice ne change pas : aucune ligne nouvelle avant T010 et T014.
- **Attente changée** : `test_every_query_names_the_person` garde ses refus au nom d'Alice et ajoute Eve qui demande au nom de Globex, plus le lancement et la porte.
- **Gardes vues rouges, puis restaurées** : étapes entières dans la liste ; `scope` rempli pour une personne qui a reçu ; 403 au lieu de 404 sans accès ; ancien nom rendu ; organisation oubliée par la porte, puis par la liste ; propriétaire oublié par la lecture entière.
- **Limite** : aucun test ne prouve encore la relecture sous verrou pendant une course (T013).

### Fin de la phase 2 (2026-12-25)

- **`check.ps1` complet** : un seul échec, `test_model_schemas.py::test_audit_literals_include_knowledge_base_actions`, une liste de contrôle qui ne connaissait pas les cinq actions ajoutées en T006. Tout le reste était vert : 2 625 (et 54 sautés), 825 et 1 635 passés, frontend 940. Liste complétée, fichier relancé et vert ; aucun code du produit n'a changé depuis, donc la suite entière n'a pas été relancée.

### T010 (2026-12-25)

- **Fait** : trois routes, `PUT /workflows/{id}/sharing`, `POST /workflows/{id}/shares` et `DELETE /workflows/{id}/shares/{user_id}`, derrière `workflow:manage`. Un départ, un retrait ou un passage à Invité supprime les partages reçus, avec une entrée chacun. `api.ts` a ses trois appels.
- **Précisions** :
  - partager avec le propriétaire lui-même répond « déjà partagé », comme pour un agent. Choisir la portée déjà en place réussit et n'écrit rien ;
  - la personne désignée est verrouillée avant le workflow : son départ attend, puis retire le partage ;
  - `ReleaseReason` passe dans `services/people.py`, commun aux agents et aux workflows ;
  - la matrice des permissions gagne la ligne « Partager un de ses workflows » (trois actions).
- **Tests en plus de la liste** : `test_departure_takes_received_shares_away` et `test_share_during_departure`, pour les partages reçus et le verrou. `test_workflows_of_another_org_look_nonexistent` porte l'inventaire de `test_cross_org_ids.py`.
- **Attentes changées** : `test_guest_is_refused_and_logged` compte dix refus au lieu de sept ; la matrice compte 26 lignes et 220 cas.
- **Gardes vues rouges, puis restaurées** : message différent pour un Invité ; Invité accepté ; adhésion non verrouillée ; adresse au journal d'audit ; partages nommés effacés par la portée ; entrée écrite sans changement ; partages reçus gardés au départ ; droit non relu avant de retirer.
- **Limite** : une personne à qui l'on retire le workflow perd l'accès au workflow, mais **ses exécutions en cours ou en attente ne sont pas encore terminées**. Cela vient en T012, qui doit aussi couvrir le retrait du partage avec l'organisation. D'ici là, personne ne peut lancer un workflow reçu (T011).

### T011 (2026-12-25)

- **Fait** : une personne qui a reçu un workflow voit l'écran de lancement et le lance (`workflow:launch`), avec ses bases, ses droits Drive, les modèles permis pour ses bases et son budget. Son accès est relu sous le verrou partagé du workflow, au lancement et à l'accord. L'empreinte porte `revision`, au hasard et renouvelée quand les étapes changent, à la place des étapes.
- **Précisions** :
  - nouveau module `services/workflow_access.py`, non prévu au plan : le verrou, puis la lecture des droits, en deux requêtes. Une seule requête qui attend le verrou verrait encore les anciens partages. Il évite aussi un import croisé entre `workflows` et `workflow_runs` ;
  - à l'accord, une personne qui a encore `workflows:use` mais plus le workflow reçoit 404 avant toute écriture ;
  - les refus d'accès au lancement vont au journal de la plateforme, comme les autres refus de FR-6.
- **Attentes changées** (deux tests que la liste ne prévoyait pas, conséquence directe de P6) :
  - dans `test_workflow_rights.py`, la comparaison de deux workflows ignore l'empreinte, qui contient maintenant une valeur au hasard propre à chacun. En échange, `test_unreadable_base_reaches_nothing` vérifie qu'une base qu'Eve ne lit pas ne change pas l'empreinte d'un même workflow ;
  - `test_model_choice_recomputes_the_maximum` compare les empreintes d'un même workflow.
- **Inventaire** : `test_route_protection.py` déclare `workflow:launch` pour l'aperçu et le lancement.
- **Gardes vues rouges, puis restaurées** : bases du propriétaire utilisées ; réserve sur le compte du propriétaire ; étapes remises dans l'empreinte ; étapes à la place de `revision` ; `revision` non renouvelée ; écran ouvert encore accepté ; accès oublié à la lecture du lancement ; accès oublié sous le verrou.

### T012 (2026-12-25)

- **Fait** : retirer un partage nommé, arrêter le partage avec l'organisation ou supprimer le workflow termine les exécutions de ceux qui n'y ont plus accès. En attente : terminée aussitôt, texte effacé, reste rendu, une entrée sans auteur au nom de la personne. Au travail : arrêtée, son flux écrit la fin. L'exécution répond alors comme une exécution inexistante. Les exécutions déjà terminées restent lisibles jusqu'à la suppression.
- **Précisions** :
  - les personnes gardées sont calculées par `workflow_access.who_may_launch`, avec `workflow_actions`. Le propriétaire en fait toujours partie. Tant que le workflow est partagé avec l'organisation, rien n'est terminé ;
  - la suppression efface maintenant les partages elle-même, avant les exécutions, au lieu de le laisser à `CASCADE` ;
  - **cas trouvé en écrivant** : une personne ouvre sa liste au moment où son attente, dont l'heure est passée, lui est reprise. Sa liste aurait répondu 404. Corrigé, avec un test (`test_list_opened_while_a_run_is_taken_back`).
- **Attente changée** : `test_workflow_rights.py` donne le catalogue aux deux services de retrait, et teste la fin du partage au lieu de son début. La réponse attendue ne change pas.
- **Inventaire** : `api/test_workflow_withdrawal.py` rejoint `SECURITY`.
- **Gardes vues rouges, puis restaurées** : personnes gardées oubliées ; partage avec l'organisation encore actif oublié ; fin de ce partage sans fin des exécutions ; exécution encore lisible après un retrait ; exécution terminée avant le retrait rendue introuvable ; nombre d'exécutions rendu par la route.
- **Reste** : les deux autres causes d'AC-11 (suppression par un administrateur, autre propriétaire) viennent en T014 et T015.

### T013 (2026-12-25)

- **Fait** : sur de vraies connexions, un retrait contre un lancement, un accord, le passage en attente, le worker, le retour de la personne et son départ, dans les deux ordres. Le test d'ensemble porte sur trois personnes, avec deux retraits, un départ et deux suppressions, six fois de suite. Aucun interblocage. Les comptes de la personne, de l'organisation et de la plateforme sont égaux.
- **Correction** : aucune à part celle de la liste, notée en T012. Les tests sont donc passés dès leur écriture : ce sont les gardes qui les prouvent.
- **Test en plus de la liste** : `test_shares_are_written_before_the_runs`, pour un retrait et une suppression.
- **Gardes vues rouges, puis restaurées** : accès relu hors du verrou ; verrou partagé retiré ; partages effacés par `CASCADE` après les exécutions ; liste refusée si l'attente est reprise entre-temps.
- **Limites** :
  - laisser `CASCADE` effacer les partages casse l'ordre des verrous, ce que le test montre, mais aucun interblocage réel n'a été provoqué : tous ceux qui touchent aux partages prennent d'abord le verrou du workflow ;
  - les deux gardes du verrou sont rouges sur le lancement. **Sur l'accord, elles sont masquées** : l'accord a deux protections, le verrou du workflow et la relecture de la ligne de l'exécution (`status = 'waiting'` dans l'`UPDATE`, puis 404 si elle a été reprise). Preuve, retrait d'abord puis accord : verrou retiré, vert ; accès relu hors du verrou, vert ; ligne non relue, vert ; verrou retiré **et** ligne non relue, rouge ; accès hors du verrou **et** ligne non relue, rouge. Chacune suffit donc seule. Accord d'abord puis retrait : vert dans les cinq cas, car c'est le retrait qui attend la ligne de l'exécution, puis l'arrête. Aucun test artificiel n'a été ajouté.

### T019 (2026-12-25)

- Partage depuis l'éditeur d'un workflow enregistré. `SharingSection` devient commun ; `AgentSharing` et `WorkflowSharing` lui donnent leurs appels et leurs textes. Les tests des agents gardent leurs attentes (seul le composant rendu change de nom).
- Un retrait se confirme toujours par la même phrase générale. L'écran dit que les partages nommés restent quand le partage avec l'organisation s'arrête, et l'inverse. Une saisie non enregistrée reste intacte, et un enregistrement n'écrase pas un partage fait entre-temps.
- Avancé de T020 : la fiche dit la portée et ce que voient les administrateurs. Reste pour T020 : la phrase générale avant une suppression.
- Corrigé au passage (spec 009) : retirer une personne d'un agent encore partagé avec toute l'organisation n'annonce plus la fin de son accès (test vu rouge).
- Gardes vues rouges puis restaurées (empreintes identiques) : retrait d'une personne sans confirmation (3 tests), arrêt du partage général sans confirmation (1), enregistrement qui écrase le partage (1), retrait qui annonce à tort la fin de l'accès (1).
- Frontend : 951 tests verts, lint et types sans erreur. Vu dans un navigateur à 360 et 1440 px, au clavier et à la souris, avec une fausse API.

### T014 (2026-12-25)

- **Fait** : `GET /workflows/administration` (`workflows:administer`) montre chaque workflow de l'organisation, privés compris, avec le nom, le propriétaire, la portée et la date de création. Le type est celui de la vue. Un administrateur peut supprimer un workflow, sans pouvoir le lire, le modifier, le partager ni le lancer (404). `api.ts` a `listWorkflowsForAdministration`.
- **Précisions** :
  - un propriétaire n'a de nom, dans cette vue comme dans la liste, que s'il est encore membre avec un rôle qui a des workflows. Les deux requêtes partagent cette règle (`_with_owners`). `owner_user_id` n'est pas vidé ;
  - le test lit la requête SQL envoyée : description, étapes, modèle, bases et exécutions n'y sont pas, même pour être écartés ensuite ;
  - `workflow.deleted` porte `by_administrator`, faux pour le propriétaire, même s'il est aussi administrateur.
- **Attentes changées** :
  - prévues (R6) : dans `test_unreadable_bases_and_others_workflows_answer_the_same` et `test_leaving_ends_runs_and_keeps_workflows`, les administrateurs peuvent supprimer. Lire, modifier et lancer répondent toujours 404, ce que le second vérifie maintenant ;
  - même raison, non citée dans la liste : `test_every_query_names_the_person` ne vérifie plus qu'Alice ne peut pas supprimer. Il le vérifie toujours pour l'autre organisation ;
  - `by_administrator` s'ajoute à l'entrée attendue dans `test_workflows.py`, `test_workflow_logs.py` et `test_workflow_approval.py` (plan, « Journal »).
- **Inventaires** : routes, `ROUTES_ADDED_BY_020`, `test_cross_org_ids.py`, matrice, `SECURITY`.
- **Gardes vues rouges, puis restaurées** : description sélectionnée par la requête de gestion ; nom d'un propriétaire parti ; suppression permise à un Membre qui a reçu le workflow ; suppression sans fin des exécutions des autres.

### T015 (2026-12-25)

- **Fait** : `PUT /workflows/{id}/owner` (`workflow:assign_owner`). Même refus 422 `person_not_eligible` pour un Invité, une personne d'une autre organisation et une inconnue. Le partage nommé du nouveau propriétaire prend fin, les autres restent. L'ancien propriétaire perd ses exécutions s'il n'a plus d'accès. `api.ts` a `assignWorkflowOwner`.
- **Précisions** :
  - désigner le propriétaire actuel réussit et n'écrit rien, comme pour un agent ;
  - `from_user_id` est vide au journal quand le workflow était sans propriétaire ;
  - la limite de 50 ne s'applique qu'à la création ;
  - ordre des verrous : adhésion de la personne désignée, workflow, partages, exécutions.
- **Tests en plus de la liste** : `test_new_owner_keeps_their_runs` (les exécutions du nouveau propriétaire continuent, comme celles de l'ancien tant que l'organisation a le workflow). La désignation est aussi testée contre un retrait, et jointe au test d'ensemble.
- **Inventaires** : routes, `ROUTES_ADDED_BY_020`, `UNSAFE_ROUTES_REVIEWED`, `test_cross_org_ids.py`, matrice (27 lignes, 228 cas).
- **Gardes vues rouges, puis restaurées** : partage du nouveau propriétaire gardé ; exécutions de l'ancien non terminées ; limite de 50 appliquée ; `workflow.admin_access` oublié ; personne désignée non verrouillée ; Invité désignable.
- **Reste pour T016** : le départ d'un propriétaire n'écrit pas encore `workflow.ownerless`.

### T021 (2026-12-25)

- **Fait** : « Gestion » montre agents et workflows dans une seule liste. `useAdminAgents` lit les deux vues d'administration, chacune avec son état : une panne de l'une ne cache pas l'autre. `kind` (`rag` ou `workflow`) choisit la route de chaque action. Requête ajoutée à l'ouverture : `GET /workflows/administration`, avec `workflows:administer` seulement.
- **Changement visible, agents compris** : un élément supprimé entre-temps par quelqu'un d'autre est annoncé au-dessus de la liste, et sa fiche se ferme. Avant, l'erreur s'affichait sur la fiche de l'élément suivant.
- **Garde vue rouge, puis restaurée** : suppression envoyée à la route des agents.

### T022 (2026-12-25)

- **Fait** : le journal d'audit affiche la portée, la personne, la raison, l'ancien et le nouveau propriétaire, et la suppression par un administrateur. `run_id` des anciennes suppressions reste affiché. `workflow.ownerless` est prêt pour T016.
- **Précision** : libellés propres au workflow pour `became_owner` et `access_lost`, ce dernier couvrant aussi un retrait ou une suppression.
- **Garde vue rouge, puis restaurée** : détail inconnu affiché.

### T020 (2026-12-25)

- **Fait** : les workflows reçus sont dans « Partagés avec moi », sans « Modifier » ni « Supprimer ». La fiche et le lancement reçoivent `owner` (`is_owner`, `owner_name`), lu dans la liste. Nouvelle fin `ended_early` dans `useWorkflowRun` : `run_stopped` non demandé par la personne, ou 404 sur une exécution, avec un seul message. `StepList.tsx` est commun à la fiche et au lancement ; `accessLabel` passe dans `lib/agents.ts`.
- **Précisions** : « Lancer » disparaît aussi pour le propriétaire qui ne lit aucune base, comme pour un agent. Une validation attend dans « Agents », et non plus « Mes agents ».
- **Attentes changées** dans `WorkflowRun.test.tsx` : un 404 d'exécution et `run_stopped` donnent le message unique.
- **Gardes vues rouges, puis restaurées** : « Modifier » montré à une personne qui a reçu (1 test, renforcé après un premier essai resté vert) ; raison du retrait affichée (5).
- **Manque du plan** : une personne qui a reçu un workflow dont le modèle ne lui est pas permis ne peut pas en choisir un autre. `useLaunch.ts` lit les bases dans `GET /workflows/{id}`, réservé au propriétaire. Traité en T025 (R7).

### T016 (2026-12-25)

- **Fait** : au départ, au retrait ou au passage à Invité d'un propriétaire, `release_person` écrit un `workflow.ownerless` par workflow, privés compris, après les `workflow.unshared`. Auteur : la personne qui agit. Détails : `{"user_id": ancien propriétaire}`.
- **Précisions** :
  - aucun workflow n'est modifié : l'absence de propriétaire se déduit de l'adhésion (`_with_owners`), donc le retour rend ce que personne n'a repris ;
  - les workflows de la personne sont verrouillés avec ceux qu'elle a reçus, par identifiant ;
  - un Invité qui part ensuite n'a pas de seconde entrée.
- **Attentes changées** : l'entrée `workflow.ownerless` s'ajoute dans `test_departure_takes_received_shares_away` et dans `test_every_end_is_logged_without_content`, où Eve possédait un workflow.
- **Test vert d'emblée** : `test_return_gives_back_what_nobody_took`, car le propriétaire est déduit depuis T014. Prouvé par deux des gardes.
- **Gardes vues rouges, puis restaurées** : propriétaire vidé au départ (la base refuse aussi) ; exécution d'une autre personne terminée ; partages reçus rendus au retour.

### T017 (2026-12-25)

- **Fait** : quatre tests de confidentialité, sans défaut trouvé ni correction de l'application.
- **Relecture** de `test_each_person_does_only_what_the_scope_allows` : il ne couvrait ni la vue de gestion, ni la désignation, ni la suppression. Ajoutées pour chaque personne et chaque portée (`manages`).
- **Précision** : le modèle factice ne répète pas les consignes. Un modèle qui les recopierait dans son résultat les montrerait à la personne : limite acceptée par la spec (FR-5).
- **Gardes vues rouges, puis restaurées** : consigne dans un refus ; nom d'une base illisible ; attentes d'Eve dans la fiche du propriétaire ; nom des autres personnes désignées.

### T018 (2026-12-25)

- **Fait** : deux tests, sans défaut trouvé ni correction de l'application. Le message de validation n'est jamais envoyé au modèle.
- **Précisions** : la garde sur la fiche « d'Alice » de T017 vise Carole, propriétaire dans les tests. Dans le test du journal, une exécution d'Eve attend à chaque fin d'accès : retrait nommé, fin du partage général, désignation, suppression.
- **Gardes vues rouges, puis restaurées** : nom du workflow au journal ; message pris pour un accord ; auteur du retrait mis sur l'entrée d'Eve.

### T025, partie serveur (2026-12-25)

- **Fait** : `GET /workflows/{id}/models` (`workflow:launch`), selon les bases lisibles par la personne qui demande et avec un prix connu. `default_model_id` est vide si le modèle prévu ne lui est pas permis.
- **Précisions** :
  - la vue d'un modèle et la liste des modèles utilisables passent dans `app/api/usable_models.py`, commun aux routes des agents, des modèles et des workflows ;
  - pour une base confidentielle, `not_permitted_for_confidential` peut nommer le modèle du workflow comme tout autre modèle autorisé par l'organisation, exactement comme la route des agents, sans dire que c'est le sien.
- **Inventaires** : routes, `ROUTES_ADDED_BY_020`, `test_cross_org_ids.py`, matrice (27 lignes, 232 cas), test de portée, vue d'un administrateur.
- **Gardes vues rouges, puis restaurées** : modèles calculés avec les bases du propriétaire ; modèle non permis nommé.

### T025, partie interface (2026-12-25)

- **Fait** : `listWorkflowModels` ; `useUsableModels` accepte un workflow, sans présélection quand le défaut manque ; `useLaunch` ne lit plus `GET /workflows/{id}`. `WORKFLOW_AGENT` reste pour l'éditeur seul, dont les bases peuvent ne pas être enregistrées.
- **Corrigé au passage** : quand la liste des modèles ne se charge pas, l'écran dit l'erreur, et non plus « Aucun modèle à proposer. » (test vu rouge).
- **Attentes changées** : la requête des modèles du lancement est `GET /workflows/{id}/models`, sans identifiant de base (`WorkflowLaunch.test.tsx`, `WorkflowRun.test.tsx`, `AgentsPanel.test.tsx`).
- **Limite** : les modèles sont demandés en même temps que l'aperçu. Un workflow introuvable donne donc deux refus au journal de la plateforme, un seul à l'écran.

### T023 (2026-12-25)

- **Fait** : documentation comparée au code (routes, permissions, tables, fonctions, actions d'audit, codes). L'exception provisoire de FR-35 (spec 018) est retirée.

### T024 (2026-12-25)

- **Parcours dans un navigateur** (vrai serveur, base jetable, faux modèle) : quatre passes, 1440 et 360 px, à la souris puis au clavier, 68 vérifications sur 68 à chacune. Il a montré six défauts d'affichage, corrigés dans `4ea5458` et `b8525ed` ; les deux passes à la souris, rejouées et complétées, donnent 74 sur 74.
- **Revue** : approuvée, trois points mineurs corrigés dans `e75aa54` ([review.md](review.md)).
- **Gardes vues rouges** : les trois tests de la revue avant leur correction ; `test_deletion_against_launch` sans le verrou « use » du workflow, pour « suppression puis lancement ». L'autre ordre reste vert : la clé étrangère le protège aussi.
- **Vérification complète** : les tests de l'API sont répartis entre les trois parties (`736508c`), sans en retirer aucun. `check.ps1` complet sur le code final (`e75aa54`) : **vert**, 5 204 tests serveur (2 865 + 929 + 1 410) et 1 007 tests d'interface ; ruff, mypy, lint et types sans erreur. 54 tests ignorés, comme prévu : `live`, `models` et `infra`. La plus longue partie dure 33 min.
