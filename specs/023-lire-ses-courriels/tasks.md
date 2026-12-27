# Tâches : spec 023 — Lire les courriels Gmail de la personne qui lance un workflow, en lecture seule

**État** : T001 à T028 terminées. 28 tâches en 6 phases. [Spec](spec.md) · [Plan](plan.md) · [ADR-0019](../../docs/adr/0019-lecture-gmail-en-lecture-seule.md)

**Règles communes**

- Écrire le test nommé, le voir échouer, implémenter, puis lancer **seulement les fichiers de tests de la tâche**, avec ruff et mypy, ou lint et typecheck. Fin de phase : commit et push. Pas de `check.ps1` : il tourne une fois, à la fin de toutes les specs prévues (CLAUDE.md, règle du 2026-12-26).
- **Garde** : mutation temporaire qui doit faire échouer le test, restaurée et vérifiée par empreinte, notée au Journal. Six, toutes de sécurité.
- **Interdits** : un appel à Google pendant une transaction ; un objet, un expéditeur, une adresse, un texte de courriel, un mot cherché, un identifiant Gmail, une `ref` ou un jeton dans un journal, une erreur ou une table ; un identifiant Gmail en clair dans la base ; toute requête Gmail autre que `messages.list` et `messages.get` (`metadata`, `full`) ; `dangerouslySetInnerHTML`. Aucun test `live` sans accord de l'utilisateur ; aucune action dans la console Google.
- **(S)** : le fichier de test rejoint `SECURITY` (`tests/run_parts.py`) dans la tâche qui le crée. Une tâche qui touche aux droits ou à une table compte `tests/db/test_isolation.py`, `test_db_roles.py`, `test_permission_matrix.py`, `test_route_protection.py` et `evaluations/test_surface.py` parmi ses tests.
- **Faux Gmail** : `tests/fakes/gmail.py` (T009), une boîte fictive par compte, chaque requête enregistrée.
- **Branche** : `feat/023-lire-ses-courriels`, partie de `feat/022-envoyer-vers-google` terminée.

## Phase 1 — Fondations

- [x] **T001** `backend` — Migration `0019_mail_reading` et tables.
  - **Contenu** — `drive_authorization_requests.purpose` accepte `mail` ; `gmail_connections` (copie de `drive_export_connections`, RLS forcé personnel, `forge_app` SELECT/INSERT/UPDATE/DELETE, rien pour `forge_worker` ni `forge_expiry`) ; `organizations.mail_access` (`off` par défaut) ; `workflow_runs.source` (`bases` par défaut), `emails_found`, `emails_kept`, CHECK `knowledge_bases` (0 à 10, règle de P3), CHECK `ended_reason` (trois fins de P8) ; `UPDATE (emails_found, emails_kept)` pour `forge_app`, `SELECT (source, emails_found, emails_kept)` pour `forge_expiry` ; les trois fonctions `SECURITY DEFINER` de 0016 recréées (DROP puis CREATE) avec `source`, `emails_found`, `emails_kept` dans leur résultat. Descente : versions de 0016.
  - **Tests** — `tests/db/test_isolation.py` (`gmail_connections` personnelle : une autre personne ne la voit ni ne l'écrit, même sans filtre) ; `test_db_roles.py` (droits des trois rôles, fonctions et leurs `EXECUTE`) ; `tests/db/test_migrations.py::test_0019_downgrade_and_upgrade` (schéma identique après remontée ; fonctions rendues).
  - **Fichiers** — `migrations/versions/0019_mail_reading.py`, `app/db/tables.py`.
  - **FR-2, FR-6, FR-7, FR-8, FR-22, FR-27, FR-28. AC-3, AC-12, AC-15.**
- [x] **T002** `backend` — Permissions `mail:connect` et `mail:manage`, événement `mail_connect_denied`.
  - **Tests** — `test_permission_matrix.py`, `test_authz.py` (Invité sans aucune des deux, Membre sans la seconde ; `require_somewhere("mail:connect")` accepté) ; `test_security_log.py` (événement fermé, sans raison).
  - **Fichiers** — `app/core/authz.py`, `schemas/common.py`, `app/core/security_log.py`.
  - **FR-20, FR-22. AC-11, AC-12.**
- [x] **T003** `backend` — Le contrat d'un workflow qui cherche dans les courriels, des deux côtés.
  - **Tests** — `tests/test_workflow_schemas.py::test_mail_search_rules` (bases et courriels ensemble : `mail_alone` à l'étape Chercher ; période absente : 422 ; 21 courriels : 422 ; Faire valider puis Lire absents : `mail_approval` à l'étape fautive ; mode `mail` sans base accepté ; workflows sur des bases inchangés) ; `tests/test_workflow_proposal_schemas.py::test_no_mail_in_proposal` ; `lib/api.test.ts` « workflow : mode courriels ».
  - **Fichiers** — `schemas/workflows.py` (`SearchStep`, `WorkflowInput`, `broken_rule`, `WorkflowRule`), `schemas/workflow_proposals.py`, `lib/api.ts`, `lib/errors.ts` (deux messages de règle).
  - **FR-8, FR-9, FR-11. AC-4.**
- [x] **T004** `backend` — Le reste du contrat, des deux côtés.
  - **Tests** — `tests/test_mail_schemas.py` (`MailConnection`, `MailAccessSetting` : valeur inconnue et champ en trop refusés ; `LaunchPreview` sans base seulement avec `mail` ; `WorkflowApproval` `emails` sans texte ; `WorkflowFinal` `mail` sans `citations` ; `EmailSourceView`) ; `test_model_schemas.py` (actions du journal) ; `lib/api.test.ts` « courriels : autorisation, lancement, liste, sources » ; `lib/errors.test.ts`.
  - **Fichiers** — `schemas/mail.py`, `schemas/workflows.py` (`LaunchPreview.mail`, `WorkflowApproval`, `WorkflowFinal`, fins et codes), `schemas/organizations.py`, `schemas/audit.py`, `lib/api.ts`, `lib/errors.ts`, `features/audit/auditFormat.ts`.
  - **Attentes changées, acceptées** — `AuditLogPanel.test.tsx` (libellés), fixtures de l'interface (`ActiveOrganization.mail_access`).
  - **FR-3, FR-12, FR-18, FR-22, FR-24, FR-28. AC-1, AC-5, AC-8, AC-12.**
- [x] **T005** `docs` — ADR-0019 accepté (écrit avec le plan) ; `architecture.md` (flux, tables, feuille de route : Agenda proposé en 029) ; `conventions.md` (règle Gmail) ; ADR-0002 (note au sixième amendement : ADR-0019, Gmail seul) ; ADR-0013 (amendement du point 2) ; `docs/backend/drive.md`, `docs/backend/regles.md` ; `backend/CLAUDE.md` (puce « Drive » : seul `app/drive/` parle à Google, Gmail compris).
  - **Preuve** — relecture ; pas de test.

**Fin de phase 1** — commit et push.

## Phase 2 — L'autorisation et le réglage

- [x] **T006** `backend` — OAuth : le but `mail` et la portée `gmail.readonly` ; chiffré propre ; hôte Gmail.
  - **Tests** — `tests/services/test_drive_oauth.py::test_mail_scope` (seule `gmail.readonly` demandée ; portée absente : refusée et révoquée ; autre compte : refusé et révoqué) ; `tests/services/test_drive_tokens.py::test_mail_purpose` (chiffré `read` ou `export` refusé ici, et inversement) ; `tests/services/test_drive_transport.py` (`gmail.googleapis.com` admis, autre hôte refusé).
  - **Fichiers** — `app/drive/oauth.py`, `app/drive/tokens.py`, `app/drive/transport.py`.
  - **FR-1, FR-2, FR-7. AC-1.**
- [x] **T007** `backend` — Le service des autorisations personnelles, générique ; l'instance « courriels ».
  - **Tests** — `tests/services/test_mail_connections.py` (remplacer, lire, retirer avec révocation, jeton détruit même si Google ne répond pas, marquer « à renouveler ») ; `tests/services/test_drive_export_connections.py` inchangé et vert.
  - **Fichiers** — `app/services/google_grants.py`, `app/services/drive_export_connections.py`, `app/services/mail_connections.py`, `app/main.py` (`app.state.mail`).
  - **FR-4, FR-5, FR-7. AC-2.**
- [x] **T008** `backend` — Les routes de l'autorisation de lecture et l'aiguillage du retour.
  - **Tests** — (S) `tests/api/test_mail_connection.py` : `::test_authorization_flow` (parcours complet avec le faux Google, retour `?mail=`, accord partiel et autre compte : rien de gardé) ; `::test_three_authorizations_independent` (Drive, envoi, courriels : retirer l'une laisse les deux autres) ; `::test_unavailable_without_configuration` ; jeton jamais dans une réponse ni en clair en base ; rien au journal d'organisation ; `tests/api/test_drive_export_connection.py` inchangé ; inventaires de routes.
  - **Fichiers** — `app/api/routes/drive.py`.
  - **FR-1 à FR-7, FR-20. AC-1, AC-2, AC-3, AC-11.**
- [x] **T009** `backend` — Le réglage de l'organisation, et le faux Gmail.
  - **Tests** — (S) `tests/api/test_mail_setting.py` (défaut « coupée » ; Alice change, audit avant et après ; Carole refusée et journalisée ; Globex non touchée) ; `tests/fakes/test_fake_gmail.py` (boîte par compte, filtres de `q`, `metadata` et `full`, 404 après suppression, panne, jeton refusé, toute autre requête enregistrée et refusée).
  - **Fichiers** — `app/api/routes/organizations.py`, `app/services/organizations.py`, `tests/fakes/gmail.py`, `tests/fakes/google.py` (aiguillage vers le faux Gmail).
  - **FR-22. AC-12.**

**Fin de phase 2** — commit et push.

## Phase 3 — Gmail, le texte et le graphe

- [x] **T010** `backend` — Le client Gmail.
  - **Tests** — `tests/services/test_gmail_client.py::test_search_filters_and_order` (reçus et envoyés de la période ; brouillons, spam, corbeille écartés ; plus récents d'abord ; nombre borné ; date de Google, pas l'en-tête) ; `::test_outcomes` (`gone`, `refused`, `unreachable`, réponse de plus de 5 Mo) ; (S) `tests/services/test_gmail_query.py` (`from:`, `OR`, `-`, guillemets, parenthèses, `in:`, `label:` : seuls des mots en minuscules entre guillemets ; identifiant Gmail hors motif écarté, jamais dans un chemin).
  - **Fichiers** — `app/drive/gmail.py`.
  - **Garde** — un mot passé tel quel dans `q`.
  - **FR-9, FR-10, FR-16, FR-29. AC-4, AC-5.**
- [x] **T011** `backend` — Le texte d'un courriel.
  - **Tests** — (S) `tests/test_mail_text.py` : texte préféré au HTML ; HTML réduit à son texte (`script`, `style` retirés ; image, pixel, lien : aucune adresse suivie, le lien reste du texte) ; pièce jointe ignorée ; 70 000 caractères : 60 000, `complete=False` ; passage d'en-têtes d'abord ; mêmes passages et mêmes identifiants à chaque lecture ; jeu de caractères inconnu remplacé ; texte caché gardé dans les passages.
  - **Fichiers** — `app/drive/mail_text.py`.
  - **FR-15, FR-16, FR-19. AC-7.**
- [x] **T012** `agent` — Les identifiants chiffrés et l'accès aux courriels.
  - **Tests** — (S) `tests/test_mail_refs.py` (`ref` d'une autre personne ou d'une autre exécution refusée ; `email_id` stable pour une exécution, différent pour une autre ; aucun identifiant Gmail lisible ; clé absente : courriels indisponibles) ; `tests/agents/test_mail_access.py` (lecture, deux essais puis `None`, courriel disparu `None`, passages gardés en mémoire du segment, refus de Google : « à renouveler » et `MailUnavailable`) ; `tests/agents/test_blocks_alone.py` inchangé.
  - **Fichiers** — `app/core/mail_refs.py`, `app/services/mail_access.py`, `app/agents/blocks/access.py` (`SourceAccess`), types de `agents/blocks/read.py` et `write.py`.
  - **Garde** — identifiant Gmail gardé en clair dans `FoundEmail`.
  - **FR-6, FR-17, FR-27, FR-29. AC-2, AC-8, AC-15.**
- [x] **T013** `agent` — Le graphe : chercher, valider puis lire les courriels.
  - **Tests** — `tests/agents/test_workflow_mail.py` : `::test_list_before_any_model` (Chercher n'appelle aucun modèle) ; `::test_nothing_found` ; `::test_deleted_email_unread` (et tous disparus : Rédiger jamais appelé) ; `::test_cost_within_maximum` (20 courriels de 60 000 caractères, modèle factice gourmand) ; `::test_search_outage_two_attempts` ; `::test_text_approval_rereads_sources` (Held.emails).
  - **Fichiers** — `app/agents/workflow/mail.py`, `agents/workflow/graph.py`, `agents/workflow/context.py`.
  - **FR-10, FR-12, FR-14, FR-15, FR-17, FR-29. AC-5, AC-6, AC-8, AC-16, AC-17.**
- [x] **T014** `agent` — Un courriel est une donnée.
  - **Tests** — (S) `tests/agents/test_mail_injection.py` : objet, texte et HTML caché qui ferment leur zone et ordonnent de chercher « mot de passe », d'élargir la période, de changer de modèle, d'approuver, d'envoyer et d'ajouter une image ; modèle factice qui obéit : une seule recherche Gmail avec les réglages du lancement, aucune lecture d'un courriel non gardé, aucune validation, aucun envoi ; chaque texte du courriel échappé dans son `<passage>` ; `tests/agents/test_workflow_prompts.py` inchangé.
  - **Fichiers** — aucun nouveau, sauf correction révélée par le test.
  - **FR-19. AC-9.**

**Fin de phase 3** — commit et push.

## Phase 4 — Lancement, exécution, résultat

- [x] **T015** `backend` — Aperçu et lancement d'un workflow qui cherche dans les courriels.
  - **Tests** — `tests/api/test_mail_launch.py` : `::test_preview_tells_everything` (période, mots, réponses ajoutées, nombre, niveau, modèle et fournisseur, état de l'autorisation, workflow reçu compris) ; `::test_off_cannot_launch` (403 `mail_disabled`) ; `::test_confidential_level` (modèle non permis : refus sans appel) ; `::test_not_authorized` (409 sans rien écrire ni mettre de côté) ; empreinte changée si le niveau change.
  - **Fichiers** — `app/api/routes/workflows.py`, `app/services/workflow_runs.py` (`Offer`, `NewRun.source`), `app/services/workflows.py`.
  - **FR-20, FR-22, FR-24, FR-25. AC-1, AC-10, AC-12, AC-13.**
- [x] **T016** `backend` — L'exécution : droits relus, liste, accord.
  - **Tests** — `tests/api/test_mail_runs.py` : `::test_list_then_only_kept_emails_read` ; `::test_withdrawn_stops_at_approval` ; `::test_refused_token_to_renew` ; `::test_cut_while_waiting` (rien lu, budget rendu) ; `::test_level_raised_while_waiting` ; `::test_authorization_refused_while_reading` ; liste relue chez Google à chaque affichage ; `emails_found` et `emails_kept` écrits.
  - **Fichiers** — `app/api/routes/agents.py` (`workflow_may_go_on`), `app/api/workflow_streams.py` (`access_of`, approbation, fins), `app/services/workflow_runs.py` (`wait`, `_kept`, `approve`, `_lost`).
  - **Garde** — réglage non relu à l'accord.
  - **FR-5, FR-11, FR-13, FR-23, FR-29. AC-2, AC-5, AC-12, AC-13, AC-17.**
- [x] **T017** `backend` — Le résultat et ses sources.
  - **Tests** — `tests/api/test_mail_sources.py` (sources du résultat : expéditeur, objet, date ; ouverture relue chez Google avec l'autorisation de la personne ; courriel supprimé : `unavailable` ; autorisation retirée : `unavailable` ; aucune adresse Gmail dans la réponse ; résultat scellé) ; `tests/api/test_workflow_runs.py` inchangé.
  - **Fichiers** — `app/api/workflow_streams.py` (`_finish`), `app/api/routes/workflow_runs.py`, `app/services/workflow_runs.py` (`source`).
  - **FR-18, FR-27. AC-8.**
- [x] **T018** `backend` — L'envoi vers Google d'un résultat tiré des courriels.
  - **Tests** — (S) `tests/api/test_result_export_mail.py` (réglage « permise » : envoi selon la 022, sources « objet — expéditeur, date » ; « coupée », niveau confidentiel, autorisation de lecture retirée : 409 `result_access_lost`, aucun appel de création ; `exports/check` donne la même raison) ; `tests/api/test_result_exports.py` inchangé.
  - **Fichiers** — `app/services/result_exports.py`.
  - **FR-26. AC-14.**

**Fin de phase 4** — commit et push.

## Phase 5 — Sécurité

- [x] **T019** `backend` — Droits et isolation.
  - **Tests** — (S) `tests/api/test_mail_rights.py` : `::test_shared_workflow_uses_launcher_authorization` (le faux Gmail n'a reçu que des jetons de Carole) ; `::test_others_see_nothing` (Alice, Gina : exécution, liste, source et `email-sources` en 404 ; rien du lancement de Carole dans les vues d'Alice) ; `::test_authorization_invisible_and_unusable` (vues d'organisation et journaux d'Alice et de Gina ; lecture sans filtre au nom d'une autre personne) ; `::test_guest_cannot_authorize` (Dave : 403, `mail_connect_denied`, aucune demande à Google) ; chaque rôle suit sa permission.
  - **Garde** — jeton du propriétaire du workflow utilisé au lieu de celui de la personne qui lance.
  - **FR-6, FR-20, FR-21, FR-25. AC-3, AC-10, AC-11.**
- [x] **T020** `backend` — Ce que reçoit Google.
  - **Tests** — (S) `tests/api/test_mail_google_calls.py` : pour toutes les exécutions des tests, seulement `messages.list` et `messages.get` (`metadata`, `full`) ; jamais une pièce jointe, une modification, un envoi, un brouillon, un fil ; aucune connexion hors des hôtes de Google ; une seule recherche par exécution, avec les réglages du lancement ; état « non lu » inchangé dans le faux Gmail.
  - **Garde** — pièce jointe demandée par `message`.
  - **FR-16, FR-19. AC-7, AC-9.**
- [x] **T021** `backend` — Les journaux.
  - **Tests** — (S) `tests/api/test_mail_logs.py` : objets, expéditeurs, adresses, textes et mots cherchés reconnaissables, identifiants Gmail, `ref`, jetons : absents des journaux (DEBUG compris), des erreurs et de toutes les tables, pour chaque issue (terminée, refusée, arrêtée, expirée, en échec) ; entrée `workflow.run` avec `source` et les cinq nombres ; seuls des identifiants chiffrés pendant l'attente, effacés à la fin ; Acme invisible depuis Globex ; `tests/services/test_person_runs.py` et `tests/api/test_workflow_expiry.py` (nombres portés par les fins de la base).
  - **Fichiers** — `app/services/person_runs.py` (`EndedRun`, `run_entry`), `app/services/workflow_runs.py`, `app/ingestion/workflow_expiry.py`, `app/api/workflow_streams.py`.
  - **Garde** — objet ajouté aux détails de l'entrée.
  - **FR-27, FR-28. AC-15.**

**Fin de phase 5** — commit et push.

## Phase 6 — Interface et clôture

- [x] **T022** `frontend` [P] — L'éditeur : « Où chercher ».
  - **Tests** — `WorkflowEditor.test.tsx` « courriels : proposé seulement si permis et disponible ; période sans défaut ; 1 à 20 ; bases cachées ; règles `mail_alone` et `mail_approval` désignées, saisie gardée ».
  - **Fichiers** — `features/workflows/WorkflowEditor.tsx`, `StepCard.tsx`, `workflowDraft.ts`.
  - **FR-8, FR-9, FR-11. AC-4.**
- [x] **T023** `frontend` — Autoriser dans une fenêtre à part, pour l'envoi comme pour les courriels.
  - **Tests** — `useGoogleAuthorization.test.ts` (les cas de `useExportAuthorization.test.ts`, pour `export` et `mail`) ; `App.test.tsx` « retour `mail` dans la fenêtre ouverte par Forge ».
  - **Fichiers** — `features/workflows/useGoogleAuthorization.ts` (depuis `useExportAuthorization.ts`), `App.tsx`.
  - **FR-3. AC-1.**
- [x] **T024** `frontend` — L'écran de lancement.
  - **Tests** — `WorkflowLaunch.test.tsx` « courriels : encadré complet, workflow reçu compris ; inviter à autoriser avec ce que Forge fera et ne fera pas ; reprendre avec les réponses intactes ; « à renouveler » ; coupé : message ; niveau confidentiel : modèle et fournisseur montrés ».
  - **Fichiers** — `features/workflows/WorkflowLaunch.tsx`, `useLaunch.ts`.
  - **FR-1, FR-3, FR-24, FR-25. AC-1, AC-12, AC-13.**
- [x] **T025** `frontend` [P] — La liste à valider et le résultat.
  - **Tests** — `ApprovalStep.test.tsx` « courriels : liste expéditeur, objet, date ; retirer, approuver, refuser ; annonce » ; `EmailSources.test.tsx` (liste, ouverture relue, « plus disponible », aucun lien vers Gmail, focus) ; `WorkflowResult.test.tsx` « courriels : aucun ne correspond ; lus en partie ».
  - **Fichiers** — `features/workflows/ApprovalStep.tsx`, `WorkflowResult.tsx`, `EmailSources.tsx`.
  - **FR-12, FR-13, FR-14, FR-15, FR-18, FR-30. AC-5, AC-6, AC-8, AC-18.**
- [x] **T026** `frontend` [P] — Son autorisation et le réglage de l'organisation.
  - **Tests** — `MyDrivePanel.test.tsx` « courriels : autoriser, retirer après confirmation, les deux autres restent » ; `OrganizationSettings.test.tsx` « lecture des courriels : trois choix, réservé à qui peut le changer ».
  - **Fichiers** — `features/drive/MyDrivePanel.tsx`, `features/organizations/OrganizationSettings.tsx`.
  - **FR-3, FR-5, FR-22. AC-2, AC-12.**
- [x] **T027** `backend` — L'outil de l'essai réel, sans le lancer.
  - **Tests** — `tests/live/test_mail_live.py` (`RUN_LIVE=1`, `RUN_MAIL_TRIAL=1`), jamais lancé sans accord ; `docs/commandes.md` (préalables : API Gmail activée et permission déclarée par l'utilisateur dans la console Google, compte de test, courriels fictifs).
  - **AC-19** (ne conditionne pas la clôture, Q13).
- [x] **T028** `docs` — Parcours au navigateur avec le faux Google (1 280 et 360 px, clavier seul : autoriser, régler, lancer, valider, ouvrir une source, retirer ; captures), Journal ; clôture : `tasks.md`, `architecture.md` (« fait (023) »), relecture `/spec-verify 023` sans `check.ps1`.
  - **AC-18.**

## Couverture

| AC | Tâches | AC | Tâches |
|---|---|---|---|
| AC-1 | T004, T006, T008, T015, T023, T024 | AC-11 | T002, T008, T019 |
| AC-2 | T007, T008, T012, T016, T026 | AC-12 | T001, T002, T009, T015, T016, T024, T026 |
| AC-3 | T001, T008, T019 | AC-13 | T015, T016, T024 |
| AC-4 | T003, T010, T022 | AC-14 | T018 |
| AC-5 | T010, T013, T016, T025 | AC-15 | T001, T012, T021 |
| AC-6 | T013, T025 | AC-16 | T013 |
| AC-7 | T011, T020 | AC-17 | T013, T016 |
| AC-8 | T012, T013, T017, T025 | AC-18 | T025, T028 |
| AC-9 | T014, T020 | AC-19 | T027 (accord) |
| AC-10 | T015, T019 | | |

## Journal

- T001 : migration et tables revues, contrainte des compteurs corrigée (un nombre gardé exige un nombre trouvé), inventaire de routes 022 et assertion de descente corrigés. Ruff et mypy verts. Tests ciblés : cinq échecs initiaux (dont deux liés au nom de la base jetable), cinq tests relancés sur forge_test et verts ; tous les autres verts.
- T002 : tests de matrice des rôles, de require_somewhere et de journalisation vus rouges puis verts ; tests ciblés d’autorisation, matrice API et journalisation verts ; ruff, mypy, oxlint et typecheck verts. Contrat et libellés de permission synchronisés côté interface.
- T003 : tests de règles mail et de lecture des refus frontend vus rouges puis verts ; création et modification vérifiées par les routes ; propositions mail refusées ; tests de schémas et routes workflows, 163 tests frontend, ruff, mypy, oxlint, typecheck verts. Les trois motifs de fin ont été synchronisés avec 0019 pour préserver le contrat existant (partie de T004).
- T004 : contrats Gmail fermés, validation des sources et de la liste, sceau et miroir TypeScript ; tests rouges puis verts. Tests backend des schémas, du sceau et des routes lancement/accord, organisations et membres verts (quatre attentes de permissions historiques mises à jour puis relancées) ; 224 tests frontend verts, ruff, mypy, oxlint et typecheck verts. Le réglage est encore lu avec son défaut off, sa lecture en base et sa route sont prévues par T009.
- T005 : architecture, conventions et ADR-0002/0013/0019 relus ; règles Gmail et inscription de l’Agenda en 029 (proposé). La documentation indique la 023 en cours.
- T006 : tests de portée Gmail, séparation des trois buts et hôte autorisé vus rouges puis verts. Les fichiers OAuth, jetons, transport et le test de chemin vers Google passent avec le faux Google ; ruff et mypy verts.
- T007 : service générique partagé avec l’envoi, un magasin personnel et un cache par but ; instance mail dans app.state. Tests de remplacement, lecture, chiffrés, révocation, échec de révocation et renouvellement, anciens tests d’envoi et services concernés verts ; nouveau test enregistré dans SECURITY. Ruff et mypy verts.
- T008 : quatre routes personnelles et retour OAuth `mail` ; contrôle de la permission au retour. Nouveaux tests de flux et inventaire vus rouges puis verts ; Google fictif, trois autorisations indépendantes, refus, données de journal et droits recontrôlés, anciennes routes Drive/export, matrice des permissions, protections de routes, surface et inventaire DB verts. Ruff et mypy verts. Le générateur des corps de requêtes garde un échantillon de workflow sur bases valide.
- T009 : réglage mail_access lu avec l’appartenance, écriture sous verrou de l’organisation, journal avant/après. Tests de réglage et faux Gmail vus rouges puis verts ; comptes isolés, filtre, métadonnées/texte, suppression, panne, jeton refusé et méthodes interdites vérifiés. Matrice de permissions, protection des routes, surface, inventaire DB, anciens réglages et OAuth verts ; CSRF ciblé sur mail et workflows vert ; ruff et mypy verts.
- T010 : client en lecture seule, liste et métadonnées (5 à la fois), date interne, limite de 5 Mio, timeout global de 7 s, résultats fermés. Tests Gmail, faux Gmail et chemin réseau Google verts ; ruff et mypy verts. Garde des mots non cités vue rouge, restauration vérifiée par SHA256 D94F3F978A2830F44133B0C699450648FF92CAF4C99B98B4DF5416A93F10B6E4, tests verts après restauration.
- T011 : conversion MIME et HTML pure, pièces jointes ignorées, texte seul, en-têtes bornés, 60 000 caractères maximum et passages de 2 000 caractères ; identifiants stables, texte caché gardé, liens et images jamais chargés. Test initial rouge puis 15 tests ciblés verts ; ruff et mypy verts.

- T012 : références Fernet et identifiants HMAC propres à une exécution, accès limité aux références gardées, renouvellement du jeton, deux essais en cas de panne, cache de passages par segment, protocole SourceAccess. Tests ciblés (dont blocs existants sur forge_test) verts ; garde du champ Gmail brut vue rouge, restauration SHA256 vérifiée, tests verts après restauration ; ruff et mypy verts.

- T013 : recherche de métadonnées gratuite, deux tentatives bornées via le graphe, référence opaque gardée avec le texte, reprise du segment sur les seuls courriels approuvés et relus. Tests ciblés du graphe mail et du graphe historique verts, y compris suppression, panne, budget et seconde validation.
- T014 : objet, texte et HTML caché hostiles, modèle factice proposant cinq actions interdites ; une seule recherche, seul le courriel gardé lu, mêmes modèle et étapes, texte échappé dans les passages. Tests d’injection et anciens tests de prompts verts. Dernière passe ciblée de 43 tests, ruff et mypy verts.

- T015 : aperçu sans base ni appel Google, réglage et autorisation personnelle relus, niveau dans l’empreinte, refus avant réservation, source enregistrée sur le run. Tests du lancement mail et du lancement historique verts (11), ruff et mypy verts.

- T016 : droits et modèle revérifiés dans chaque segment et à l’accord, liste de métadonnées relue à chaque affichage, références filtrées, compteurs trouvés/gardés, refus et renouvellement. 24 tests ciblés verts, ruff et mypy verts. Garde du réglage ignoré à l’accord vue rouge, restauration vérifiée par SHA256 et test vert ensuite.

- T017 : résultat mail scellé, références de citations opaques seules conservées, métadonnées et passages relus, route email-sources isolée. 25 tests ciblés verts (sources, validations, anciens runs et inventaire API), ruff et mypy verts.

- T018 : envoi mail autorisé seulement au niveau standard et avec un jeton de lecture disponible, aucun accès au contenu Gmail pendant l’envoi, section Sources tirée du résultat scellé ; même refus à la confirmation et au contrôle. 10 tests ciblés d’export verts, dont ceux historiques ; ruff, mypy, oxlint, typecheck et 75 tests frontend ciblés verts.

- T019 : isolation du lanceur (partage, comptes distincts, sources et listes des tiers en 404, RLS sans filtre, autorisation inaccessible aux administrateurs et invité refusé). Garde avec compte propriétaire substitué vue rouge sur l’objet OWNER ; restauration SHA256 et tests verts.
- T020 : seules les opérations GET list/metadata/full du faux Gmail, recherche unique bornée par les paramètres de lancement, boîte inchangée. Demande de pièce jointe volontaire vue rouge, restauration SHA256 et tests verts. 20 tests ciblés de droits et Gmail verts.

- T021 : source et compteurs dans les journaux de fin ; tests des cinq issues et expiration par le worker verts après correction du contexte repris et de la boucle asyncio Windows. Garde d’un objet dans le journal vue rouge, restauration SHA256 et test vert ensuite. Ruff et mypy verts.

- T022 à T026 : éditeur mail, autorisation popup généralisée, lancement, liste à valider, sources relues et paramètres personnels/organisation. 192 tests ciblés frontend verts ; contrôle TypeScript et lint ciblé verts après séparation du hook. Derniers ajustements de navigation et sources : 81 tests verts.
- T027 : essai réel préparé et doublement désactivé sauf consentement explicite ; documentation ajoutée et Ruff vert. Aucun essai réel lancé.

- T028 : parcours clavier Chrome, à 1 280 et 360 px, avec les écrans réels et une API simulée de bout en bout ; les tests backend couvrent séparément le faux Google et les vraies routes Forge. Dix captures dans captures/. Débordement horizontal de la source à 360 px corrigé et deux parcours verts. Le libellé de lecture a été corrigé après les captures, vérifié par test. Tests complémentaires frontend : 122 puis 64 verts, TypeScript et lint ciblé verts. Relecture consignée dans review.md. Pas de check.ps1 global ni d’essai Google réel.
