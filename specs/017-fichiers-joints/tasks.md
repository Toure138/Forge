# Tâches : spec 017 — Fichiers joints à une discussion, privés, supprimés avec elle, cités comme les autres documents

**État** : terminée (24/24 tâches), revue faite, `check.ps1` complet en fin de série. 24 tâches en 7 phases. [Spec](spec.md) · [Plan](plan.md) · [ADR-0022](../../docs/adr/0022-fichiers-joints-documents-de-conversation.md)

**Règles communes**

- Écrire le test nommé, le voir échouer, implémenter, puis lancer **seulement les fichiers de tests de la tâche**, avec ruff et mypy, ou lint et typecheck. Fin de phase : commit et push. Pas de `check.ps1` : il tourne une fois, à la fin de toutes les specs prévues (CLAUDE.md, règle du 2026-12-26).
- **Garde** : mutation temporaire qui doit faire échouer le test, restaurée et vérifiée par empreinte, notée au Journal. Six, toutes de sécurité.
- **Interdits** : un nom de fichier joint, un passage, un texte lu, une question ou une réponse dans un journal, une erreur ou une trace ; une entrée d'audit pour un dépôt, un refus de contrôle, une lecture, une suppression ou une expiration de fichier joint ; un identifiant ou un nombre de fichiers joints dans le journal d'usage ; une lecture de fichier joint hors de sa conversation ; un appel à un vrai modèle ou au vrai Google ; une lecture de la base `forge` ; `dangerouslySetInnerHTML`. L'agent ne modifie jamais `.env`.
- **(S)** : le fichier de test rejoint `SECURITY` (`tests/run_parts.py`) dans la tâche qui le crée. Une tâche qui touche aux droits ou à une table compte `tests/db/test_isolation.py`, `test_db_roles.py`, `test_permission_matrix.py`, `test_route_protection.py` et `evaluations/test_surface.py` parmi ses tests.
- **Données** : Acme, Globex, Carole (Membre), Dave (Invité), Alice (Admin), Gina (Membre de Globex), base « Contrats », agent « Juridique », fichier « Offre Globex.pdf » (spec, exemples) ; modèles, lecteur et vecteurs factices, faux serveur MCP (024), horloge factice.
- **Branche** : `feat/017-fichiers-joints`, partie de `feat/014-historique-des-conversations` terminée. Migration `0022_conversation_attachments`.

## Phase 1 — Fondations

- [x] **T001** `backend` — Migration `0022_conversation_attachments` : colonnes, contraintes, clés et politiques.
  - **Contenu** — Plan P1 : `documents` (`knowledge_base_id` facultatif, `conversation_id`, `attachment_level`, CHECK, clé vers `conversations` en cascade, `uq_documents_attachment`, index uniques partiels par conversation, index du volume) ; `chunks` (`knowledge_base_id` facultatif, `conversation_id`, `user_id`, CHECK, `fk_chunks_attachments`, index) ; `ALTER POLICY app_org_isolation` sur `documents` et `chunks` ; `conversations.unasked_until` et `UPDATE (unasked_until)` pour `forge_app` ; `ingestion_jobs.for_attachment`. Descente : fichiers joints supprimés, tout rétabli, `FORCE` intact.
  - **Tests** — `tests/db/test_isolation.py` (Globex ne lit rien d'Acme, même sans filtre ; Alice et une autre personne d'Acme ne lisent, n'insèrent ni ne suppriment aucun document ni passage de fichier joint de Carole ; un fichier joint dans la conversation d'une autre personne, ou un passage d'un autre auteur, est refusé ; une ligne de base reste lisible comme avant) ; `test_db_roles.py` (droits de colonne de `forge_app` sur `conversations`) ; `tests/db/test_migrations.py::test_0022_attachments_and_downgrade`.
  - **Fichiers** — `migrations/versions/0022_conversation_attachments.py`, `app/db/tables.py`.
  - **Garde** — politique de `documents` rendue à l'organisation seule.
  - **FR-4, FR-8, FR-21, FR-24, FR-25. AC-5, AC-12, AC-15.**
- [x] **T002** `backend` — Les trois fonctions : réservation, expiration, plafond.
  - **Contenu** — `app_claim_ingestion_job` redéfinie (fichiers joints d'abord, plan P6) ; `app_expire_conversations(timestamptz, timestamptz, integer)` redéfinie (P9) et `SELECT (unasked_until)` pour `forge_expiry` ; `app_organization_attachment_bytes()` (`forge_expiry`, `EXECUTE` `forge_app`, politique et droits de colonne de `forge_expiry` sur `documents`) ; liste blanche des fonctions `SECURITY DEFINER`.
  - **Tests** — (S) `tests/db/test_attachment_functions.py` (réservation : fichier joint avant 500 documents, puis documents, puis contexte ; expiration : `unasked_until <= now` supprimé dans toutes les organisations, rendu un nombre, rien d'autre ; plafond : somme de l'organisation active seule, Globex exclu, sans contexte : 0 ; `forge_expiry` ne lit ni nom ni SHA-256) ; `test_db_roles.py` ; `test_migrations.py` (descente).
  - **Fichiers** — `migrations/versions/0022_conversation_attachments.py`.
  - **Garde** — `app_organization_attachment_bytes` sans le filtre de l'organisation active.
  - **FR-4, FR-7, FR-11. AC-2, AC-4, AC-7, AC-15.**
- [x] **T003** `backend` [P] — Permission et limites.
  - **Tests** — `test_permission_matrix.py`, `test_authz.py` (`attachments:add` : Propriétaire, Admin, Membre ; pas Invité) ; `tests/test_config.py::test_attachment_limits` (valeurs par défaut ; une limite au-dessus de celle de la 004 refusée sans la valeur).
  - **Fichiers** — `app/core/authz.py`, `schemas/common.py`, `app/core/config.py`, `.env.example` (lignes commentées).
  - **FR-2, FR-7. AC-1, AC-4.**
- [x] **T004** `backend` — Le contrat, des deux côtés.
  - **Tests** — `tests/test_attachment_schemas.py` (`Attachment`, `AttachmentList`, `AttachmentAdded` ; niveau fermé ; `CitedSource` : `attachment` vrai ⇔ base vide, et alors sans nom de base ; code `notice` `attachments_not_ready` ; codes d'erreur nouveaux) ; `lib/api.test.ts` « fichiers joints : déposer, lister, supprimer, original » ; `lib/sse.test.ts` « fichiers pas prêts » ; `lib/errors.test.ts`.
  - **Fichiers** — `schemas/attachments.py`, `schemas/search.py`, `schemas/agents.py`, `schemas/errors.py`, `lib/api.ts`, `lib/sse.ts`, `lib/errors.ts`.
  - **FR-12, FR-13, FR-17. AC-8, AC-9.**

**Fin de phase 1** — commit et push.

## Phase 2 — Déposer, lister, supprimer

- [x] **T005** `backend` — Les contrôles d'un fichier joint.
  - **Tests** — (S) `tests/api/test_attachment_checks.py` : programme renommé en PDF, binaire nommé en texte, 21 Mo (413 avant le corps), onzième fichier, volume personnel dépassé (message avec la place et la limite), plafond de l'organisation atteint par les fichiers d'une autre personne : refus, aucun fichier en staging ni dans les originaux, aucune ligne ; niveau absent : 422 ; nom avec `../` et une balise : gardé tel quel, original nommé par son identifiant ; aucune entrée d'audit.
  - **Fichiers** — `app/services/attachments.py` (en-têtes, corps, contrôles, place), `app/services/documents.py` (`read_upload_headers` paramétrée, `used_storage`).
  - **FR-6, FR-7, FR-9. AC-4, AC-6.**
- [x] **T006** `backend` — Joindre à une conversation existante.
  - **Tests** — `tests/api/test_attachment_upload.py` : `::test_attach_to_rag_and_configured` (201, `pending`, travail `for_attachment`, `unasked_until` repoussé seulement sans question) ; `::test_closed_conversation_refused` (modèle retiré par Alice, agent supprimé : rien conservé) ; `::test_duplicates_in_conversation_only` (même nom, même contenu : nom du fichier existant ; autre conversation et « Contrats » : accepté, sans les mentionner) ; `::test_level_and_confidential_model` (sans niveau ; confidentiel sur un modèle non permis : refusé avant le corps, modèle inchangé, aucun modèle appelé) ; inventaires de routes.
  - **Fichiers** — `app/services/attachments.py` (transaction de dépôt), `app/api/routes/attachments.py`, `app/main.py`.
  - **FR-5, FR-6, FR-8, FR-9, FR-19. AC-3, AC-5, AC-6.**
- [x] **T007** `backend` — Joindre à une nouvelle conversation.
  - **Tests** — `tests/api/test_attachment_new_conversation.py` : `::test_rag_without_base` (conversation créée avec son modèle, sans appel ni réserve, titre vide, `unasked_until` à 24 h) ; `::test_rag_without_base_or_file_refused` (premier message sans base : refus d'aujourd'hui) ; `::test_configured_agent` (bases de l'agent) ; `::test_confidential_models_offered` (`confidential_attachment=true` : seuls les modèles permis) ; refus du fichier : aucune conversation créée.
  - **Fichiers** — `app/services/attachments.py`, `app/api/routes/agents.py` (route et modèles de `rag`), `app/api/routes/configured_agents.py`, `app/services/conversations.py` (`create` sans question).
  - **FR-3, FR-19. AC-2, AC-6.**
- [x] **T008** `backend` — Lister, télécharger, supprimer.
  - **Tests** — `tests/api/test_attachment_routes.py` : liste (ordre, états, raison, volume personnel) ; original toujours `attachment`, `nosniff`, `no-store` ; original détruit pour contenu dangereux : 404 ; suppression : 204, ligne, passages et original partis, volume rendu, fichier retenu laissé au balayage.
  - **Fichiers** — `app/services/attachments.py`, `app/api/routes/attachments.py`.
  - **FR-12, FR-18, FR-20, FR-22. AC-7, AC-12.**

**Fin de phase 2** — commit et push.

## Phase 3 — Lire

- [x] **T009** `backend` — Le worker lit les fichiers joints.
  - **Tests** — (S) `tests/ingestion/test_attachment_ingestion.py` : `::test_read_before_bases` (500 documents en attente ; le fichier lu d'abord ; aucun fournisseur de modèle appelé) ; `::test_reading_limits` (DOCX trop décompressé : « contenu dangereux », original détruit, aucune entrée d'audit ; 201 pages : `too_long` ; lecture factice de plus de 10 minutes : `timeout`) ; `::test_passages_carry_their_conversation` ; `::test_deleted_while_read` (rien écrit, original effacé, ne réapparaît pas).
  - **Fichiers** — `app/ingestion/jobs.py` (`start`, `write_result`, `fail`), `app/ingestion/worker.py` (limites).
  - **FR-6, FR-10, FR-11, FR-20, FR-27. AC-4, AC-7, AC-12.**
- [x] **T010** `backend` — Supprimer avec la conversation, et après 24 heures sans question.
  - **Tests** — (S) `tests/api/test_attachment_deletion.py` : `::test_delete_one_leaves_nothing` (lecture sans filtre de toutes les tables d'Acme : ni phrase témoin, ni passage, ni vecteur ; disque vide) ; `::test_each_cause` (suppression de la conversation, « Tout supprimer », expiration à 366 jours, départ de Carole : tous ses fichiers partis au même moment ; original retenu : illisible, puis effacé par `sweep_orphans` ; Alice supprime « Contrats » ou « Juridique » : fichiers gardés) ; (S) `tests/ingestion/test_unasked_expiry.py` (24 h sans question : conversation et fichiers supprimés ; question reçue : gardée ; dépôt à 20 h : échéance repoussée ; première question : `unasked_until` effacé et titre écrit).
  - **Fichiers** — `app/services/conversations.py` (`delete_one`, `delete_all`, `append_exchange`), `app/ingestion/conversation_expiry.py`.
  - **FR-4, FR-21, FR-22, FR-23. AC-2, AC-12, AC-14.**

**Fin de phase 3** — commit et push.

## Phase 4 — Chercher et citer

- [x] **T011** `backend` — Une seule recherche, filtrée sur la conversation.
  - **Tests** — (S) `tests/services/test_search_attachments.py` : bases et fichier dans un même classement ; fichier `pending` ou `error` jamais trouvé ; autre conversation de Carole, conversation de Dave, Globex : rien ; `still_citable` refuse un passage d'une autre conversation ; `passages_by_id`, `list_documents`, `read_document`, recherche directe : jamais un passage de fichier joint.
  - **Fichiers** — `app/services/search.py`, `app/services/drive_access.py` (`passages_in`).
  - **Garde** — recherche sans le filtre de la conversation.
  - **FR-14, FR-15, FR-17. AC-9, AC-10.**
- [x] **T012** `backend` — Le flux de `rag` et des agents configurés.
  - **Tests** — `tests/api/test_rag_attachments.py` : `::test_bases_and_file_cited` (`rag` sur « Contrats » et « Juridique » : passages des deux dans la zone délimitée ; seconde recherche de la 008 sur le fichier ; tableau chiffré du fichier : graphique) ; `::test_not_ready_notice` (« 1 fichier joint », même message pour deux questions) ; `::test_nothing_searchable` (sans base, seul fichier en erreur : réponse de la 004, aucun appel) ; `::test_confidential_file_rules_the_model` (fichier confidentiel : conversation confidentielle ; modèle plus permis : fichiers confidentiels retirés de la recherche) ; `::test_same_reserve` (même réserve avec et sans fichier, aucun appel de plus, dépôt et lecture non comptés).
  - **Fichiers** — `app/api/routes/agents.py` (`_conversation_scope`, `_prepare_configured`, `_start_rag`, `_rag_context`, `_scope_for_model`, `notice`, `_rag_usage`), `app/services/model_gateway.py`.
  - **FR-13, FR-14, FR-16, FR-19, FR-29. AC-8, AC-9, AC-18.**
- [x] **T013** `backend` — Citations, sources et masquage.
  - **Tests** — `tests/api/test_attachment_citations.py` : `::test_open_and_download` (Carole : passage, « Fichier joint », original) ; `::test_deleted_file_shows_document_deleted` (sans texte) ; `::test_deleted_file_hides_answer` (relecture : message de masquage de la 014 ; message suivant : réponse non donnée au modèle factice) ; `::test_reference_without_base_stored` (référence à base vide, aucune autre clé).
  - **Fichiers** — `app/services/conversations.py` (`open_citation`, `_attachment_passage_now`), `app/services/answer_access.py`, `app/services/shown_sources.py`, `app/agents/rag/citations.py`.
  - **Garde** — `open_citation` d'un fichier joint sans le contrôle de la conversation.
  - **FR-17, FR-18, FR-20. AC-9, AC-12, AC-13.**

**Fin de phase 4** — commit et push.

## Phase 5 — Sécurité

- [x] **T014** `backend` — Droits et isolation.
  - **Tests** — (S) `tests/api/test_attachment_rights.py` : `::test_who_and_where` (assistant, assistant avec un serveur de la 024, Analyste, `rag`, « Juridique », chaque rôle : seuls `rag` et « Juridique », pour Carole et Alice ; rien conservé ; faux serveur MCP sans requête ; refus de Dave journalisé sans nom ; aucun test de nom de rôle) ; `::test_others_get_not_found` (joindre, lister, ouvrir une source, télécharger, supprimer par Alice, Dave, Gina : 404 identique, rien modifié) ; `::test_admin_views_show_nothing` (bases, documents, membres, audit, dépense : ni nom, ni nombre, ni taille, ni date ; volume des bases inchangé) ; `::test_guest_keeps_reading` (Carole passée Invitée : relit, ouvre, télécharge, ne joint plus ; repassée Membre : joint).
  - **FR-1, FR-2, FR-24, FR-25, FR-26. AC-1, AC-15, AC-16.**
- [x] **T015** `backend` — Aucune fuite hors de la conversation.
  - **Tests** — (S) `tests/api/test_attachment_leaks.py` : phrase témoin du fichier de Carole cherchée par une autre conversation de Carole, une conversation de Dave avec « Juridique », une recherche directe sur « Contrats », l'Analyste et un workflow : jamais trouvée ni donnée à un modèle factice ; citation forgée visant le fichier depuis une autre conversation : retirée ; processus de lecture sous Globex : rien.
  - **FR-15, FR-25. AC-10, AC-15.**
- [x] **T016** `backend` [P] — Un fichier piégé reste une donnée.
  - **Tests** — (S) `tests/api/test_attachment_injection.py` : fichier de l'exemple 5 et modèle factice qui obéit : recherche sur « Contrats » et le fichier seulement, modèle et bases inchangés, réponse affichée selon la 025 (adresse recopiée en texte, aucune image chargée) ; nom de fichier piégé : donnée délimitée.
  - **FR-16. AC-11.**
- [x] **T017** `backend` [P] — Les journaux.
  - **Tests** — (S) `tests/api/test_attachment_logs.py` : noms, textes, questions et réponses reconnaissables, pour chaque action de la spec, réussie ou en échec (refus de chaque contrôle, contenu dangereux, délai, suppression, expiration, départ) : absents des journaux (DEBUG et journal des requêtes compris), des messages d'erreur et des traces ; journal d'audit d'Acme sans entrée de fichier joint ; usage d'une question sans identifiant ni nombre de fichiers joints.
  - **Garde** — `document_ids` du journal d'usage sans le tri des fichiers joints.
  - **FR-27, FR-28. AC-17.**

**Fin de phase 5** — commit et push.

## Phase 6 — Interface

- [x] **T018** `frontend` — Les fichiers d'une conversation.
  - **Tests** — `useAttachments.test.tsx` (liste, relue toutes les 3 s tant qu'un fichier est en attente ou en cours, puis plus ; dépôt un par un ; suppression) ; `Attachments.test.tsx` (nom en texte, taille, niveau, états « En attente », « En cours », « Prêt », « Erreur : … » ; volume et limite ; « Supprimer » avec la confirmation de FR-20, « Annuler » par défaut ; annonces d'état, de refus et de fin de suppression ; refus traduits avec `purpose: 'attachment'`, pour qu'un doublon nomme le fichier de la discussion et jamais une base).
  - **Fichiers** — `features/chat/useAttachments.ts`, `Attachments.tsx`, `ConversationLayout.tsx`.
  - **FR-12, FR-20, FR-30. AC-7, AC-12, AC-19.**
- [x] **T019** `frontend` [P] — Choisir les fichiers et leur niveau.
  - **Tests** — `AttachmentLevel.test.tsx` (« Standard » ou « Confidentiel », aucun choisi, envoi impossible sans choix, phrase de FR-9) ; `Attachments.test.tsx` « choisir, glisser-déposer, deux fichiers, refus avec son message, volume personnel plein » ; clavier seul.
  - **Fichiers** — `features/chat/AttachmentLevel.tsx`, `Attachments.tsx`.
  - **FR-6, FR-7, FR-9, FR-30. AC-4, AC-6, AC-19.**
- [x] **T020** `frontend` — Nouvelle conversation et message.
  - **Tests** — `ChatPanel.test.tsx` « `rag` sans base avec un fichier ; modèles du confidentiel ; premier dépôt donne la conversation ; refus confidentiel : « Nouvelle conversation » » ; `ConfiguredConversation.test.tsx` « joindre à Juridique » ; `useChat.test.tsx` « fichiers pas prêts : message avec le nombre » ; Invité : pas de bouton.
  - **Fichiers** — `features/chat/ChatPanel.tsx`, `ConfiguredConversation.tsx`, `KnowledgeBasePicker.tsx`, `useChat.ts`, `useUsableModels.ts`.
  - **FR-1, FR-3, FR-13, FR-19, FR-26. AC-1, AC-2, AC-6, AC-8, AC-16.**
- [x] **T021** `frontend` [P] — Les sources d'un fichier joint.
  - **Tests** — `Sources.test.tsx`, `groupSources.test.ts` « Fichier joint à la place de la base, groupé par fichier » ; `Passage.test.tsx` « Télécharger l'original vers le fichier joint ; document supprimé sans texte » ; `ConversationResume.test.tsx` « conversation rouverte : fichiers listés, dépôt fermé si close ».
  - **Fichiers** — `features/chat/Sources.tsx`, `Passage.tsx`, `groupSources.ts`, `ConversationResume.tsx`.
  - **FR-17, FR-18, FR-21. AC-9, AC-12, AC-19.**

**Fin de phase 6** — commit et push.

## Phase 7 — Documentation et clôture

- [x] **T022** `docs` — ADR-0022 accepté (écrit avec le plan) ; `architecture.md` (routes, colonnes, politiques, fonctions, protocole SSE, worker, feuille de route) ; `conventions.md` (règle : une lecture de `documents` ou `chunks` hors d'une base doit dire pourquoi elle peut voir les fichiers joints de la personne ; fichiers joints jamais dans un journal d'administration) ; ADR-0002 (note sous le quatrième amendement), ADR-0003 (liste fermée), ADR-0005 (décisions 1 à 3), ADR-0021 (point 3) ; `docs/backend/base-de-donnees.md` ; `docs/frontend/bases-de-connaissances.md` ; `docs/commandes.md` (limites des fichiers joints, le worker doit tourner) ; `backend/CLAUDE.md` et `frontend/CLAUDE.md` (puces « Fichiers joints »).
  - **Preuve** — relecture ; pas de test.
- [x] **T023** `docs` — Parcours au navigateur avec les faux modèles et le vrai lecteur local (1 280 et 360 px, clavier seul : joindre deux fichiers, choisir les niveaux, suivre l'état, poser une question avant et après « prêt », ouvrir une source, télécharger l'original, supprimer, supprimer la conversation ; temps de lecture d'un texte de 20 pages ; captures), Journal.
  - **AC-19.**
- [x] **T024** `docs` — Clôture : `tasks.md`, `architecture.md` (« fait (017) »), relecture `/spec-verify 017` sans `check.ps1`.

## Couverture

| AC | Tâches | AC | Tâches |
|---|---|---|---|
| AC-1 | T003, T014, T020 | AC-11 | T016 |
| AC-2 | T002, T007, T010, T020 | AC-12 | T001, T008, T009, T010, T013, T018, T021 |
| AC-3 | T006 | AC-13 | T013 |
| AC-4 | T002, T003, T005, T009, T019 | AC-14 | T010 |
| AC-5 | T001, T006 | AC-15 | T001, T002, T014, T015 |
| AC-6 | T005, T006, T007, T019, T020 | AC-16 | T014, T020 |
| AC-7 | T002, T008, T009, T018 | AC-17 | T017 |
| AC-8 | T004, T012, T020 | AC-18 | T012 |
| AC-9 | T004, T011, T012, T013, T021 | AC-19 | T018, T019, T021, T023 |
| AC-10 | T011, T015 | | |

## Journal

- T023 et T024 : parcours au clavier à 1 280 et 360 px sur le vrai serveur (base jetable, vrai lecteur, faux modèles, faux calcul des vecteurs) : tout passe, résultats et limites dans [review.md](review.md). Trois défauts corrigés avec leur test (`Passage`, `ModelPicker`, `HistoryConversation`).

- T018 à T021 : le panneau est au-dessus du champ de message (`ConversationFrame`), la zone de dépôt est toute la discussion. `useChat.begin` donne la conversation créée par le premier fichier ; `useAttachments` ne lit la liste que si la conversation peut avoir des fichiers (premier dépôt, ou conversation rouverte). Tant qu'un fichier choisi n'est ni joint ni retiré, « Envoyer » est fermé : la question partirait sans lui. L'original d'un fichier joint s'offre aussi sans `knowledge_bases:use` (Invité, AC-16). `ConversationResume` du plan est `HistoryConversation` (014) : ses tests y sont.

- T014 à T017 : quatre fichiers de tests de sécurité, tous dans `SECURITY` avec `test_attachment_citations.py` et `test_rag_attachments.py`. Journal technique `forge.attachments` ajouté (plan P10) : ajout, refus avec son code, suppression. **Gardes vues rouges** : `document_ids` sans le tri des fichiers joints (deux tests de `test_attachment_logs.py`) ; clé `fk_chunks_attachments` retirée (`test_attachment_deletion.py`, passages restés) ; restaurées, empreintes vérifiées.

- T013 : une référence de fichier joint garde une base vide ; l'ouverture et la relecture exigent la conversation de la réponse, la personne et un fichier prêt. **Garde vue rouge** : sans le contrôle de la conversation dans `_attachment_passage_now`, `test_forged_reference_to_another_conversation` échoue ; contrôle restauré. `test_rag_agent.py` attendait des sources sans la clé `attachment` depuis T004 : mis à jour.

- T012 : `conversations.files_of` (nombre, fichiers pas prêts, confidentialité) est lu avec les bases, pour `rag`, les agents configurés, le dépôt et l'en-tête d'une conversation rouverte. `_scope_for_model` remplace `_bases_for_model`. Le journal d'usage compte tous les passages, sans identifiant de fichier joint.

- T011 : `_citable_chunks` réunit les bases et les fichiers de la conversation (`AttachedTo`) ; sans elle, aucune recherche ne voit un fichier joint. `standard_only` retire les fichiers confidentiels (pour T012). **Garde vue rouge** : sans le filtre de la conversation, `test_bases_and_file_in_one_ranking` et `test_only_ready_files` échouent ; filtre restauré, tout vert.

- T010 : les originaux partent juste après le commit ; après une expiration ou un départ, au balayage. Les conversations sans question sont cherchées **toutes les heures** (chaque jour depuis la 014) : le délai d'une heure de FR-4 l'exige. La première question donne le titre. Deux tests de la 004 (`test_conversation_persistence.py`) étaient rouges depuis la 014 et T004 : mis à jour selon ces specs (une réponse qui cite un document supprimé n'est plus donnée au modèle).

- T009 : le worker lit un fichier joint avant les bases, avec 200 pages et 10 minutes au plus ; ses passages portent la conversation et la personne ; un contenu dangereux n'entre pas dans le journal d'audit.

- T008 : liste, original (toujours un téléchargement) et suppression, avec `conversations:manage_own`. Un original refusé pour contenu dangereux n'est jamais rendu, même si sa destruction a pris du retard.

- T007 : le premier fichier crée la conversation (`rag` avec 0 à 10 bases, agent configuré), sans appel ni réserve, avec `unasked_until` à 24 h ; un fichier refusé ne crée rien. `GET …/models` accepte `confidential_attachment` : donné (vrai ou faux), aucune base n'est exigée. **Garde trouvée rouge** : `test_single_model_path.py` (décision unique du modèle), par `conversation_reading` depuis la 014 et par `attachments` depuis T006. Corrigé par la structure : les droits et la conversation sont dans `app/api/attachment_targets.py`, et la décision reste dans `routes/agents.py` (`attachment_model`, `model_chooser`), donnée aux services.

- Relecture de T005 et T006 (2026-12-29) : un doublon nomme maintenant le fichier deja joint, pour le nom comme pour le contenu, sans parler de base (FR-8, AC-5 ; `messageFor` avec `purpose: 'attachment'`, a utiliser en T018). Tests ajoutes, vus rouges avant le correctif des doublons : meme fichier present dans « Contrats » ou dans une autre conversation accepte ; apres un refus (modele retire, agent supprime, confidentiel), disque, documents et travaux inchanges ; modele de la conversation inchange. `test_attachment_upload.py` rejoint `SECURITY`. `ruff format` applique a tout le backend (27 fichiers des specs 014, 017, 023 et 024). Trois inventaires de `test_migrations.py` (index de `chunks` et de `documents`, colonnes de `conversations`) etaient rouges depuis les migrations 0020 a 0022 : mis a jour.

- T005 et T006 : tests rouges vus pour les controles avant implementation ; depot verifie par la route des conversations existantes, taille et type reels, niveau, volume personnel et organisationnel, doublons limites a la conversation, original par identifiant, file d'ingestion prioritaire et echeance sans question repoussee. RAG et agent configure, refus de modele retire ou non permis pour le confidentiel, agent supprime, autre auteur et absence d'audit de depot verifies. Tests cibles, regression des documents, protections de routes, surface et controle de types verts sur forge_test.

- T002 : trois tests rouges vus avant implementation. Priorite des fichiers joints, expiration des conversations sans question et total organisationnel ; isolation entre organisations et auteurs, droits de forge_expiry bornes aux colonnes du quota, signature du worker et descente de migration verifiees. Garde des deux filtres (fonction et RLS) sur forge_test : total inter-organisations detecte, fonction et politique restaurees, test vert (SHA-256 ccc8073e4d6dbc051e275451bf3ce87738fe8fbab9f1159c635ae7976c5a5e54). Tests cibles, permissions, Ruff et mypy verts. Le groupe db inclut deja les tests de fonctions de conversation et de fichiers joints ; suppression de l'entree redondante dans SECURITY.

- T001 : migration et tables de fichiers joints, RLS personnel, cascade et retour 0021 verifies sur forge_test. Test rouge avant migration ; garde RLS documents affaiblie dans forge_test, fuite detectee, politique restauree et test vert (SHA-256 migration 3627407463a0ea0696a230a2e9c30cf1037f7ae415ebb66a123265dadf7c2f26). Suites de securite vertes apres correction de l'inventaire des six routes d'historique ; comparaison SQLAlchemy, Ruff et mypy verts.

- T004 : test rouge vu avant implementation. Contrats des fichiers joints, volume, citation sans base, refus et notification SSE ; appels frontend de depot, liste, suppression et telechargement. 44 tests de schemas, 32 tests d'integration sur forge_test et 193 tests frontend verts ; Ruff, mypy, lint et typecheck verts. Routes serveur et integration UI dans les taches suivantes.

- T003 : tests rouges vus pour la permission et les valeurs manquantes ; `attachments:add` accorde aux roles Propriétaire, Admin et Membre, refuse a Invite et expose dans l'organisation active. Cinq limites ajoutees, positives et bornees par celles des documents de base ; exemples d'environnement commentes. Tests de droits et de configuration cibles verts sur forge_test ; Ruff et mypy des modules applicatifs verts.
