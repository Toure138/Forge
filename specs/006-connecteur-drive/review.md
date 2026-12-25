# Revue : spec 006

Date : 2026-12-25 (revue, puis relecture des corrections) · Code relu : `2fb4860`, puis le correctif `de49e1c` (seul `tasks.md` a changé depuis, en `3536ffa`) · Résultat `check.ps1` : **vert sur `6236262`**, code corrigé compris · Verdict : **APPROUVÉ**

La réserve de la relecture est levée. Un premier `check.ps1` complet, sur `9855c19`, avait été rouge : 10 tests ignoraient la question posée à Google sur le jeton seul (T077). Entre les deux, seuls des tests, un commentaire et des documents ont changé ; ces corrections ont été relues, sans défaut du produit trouvé. Les sections qui suivent sont celles des relectures, telles qu'écrites alors.

Première revue de cette spec, codée du 16 au 18 décembre 2026. Elle juge le code d'aujourd'hui, chemins ajoutés par les specs 007 à 020 compris. Elle demandait des corrections ; elles sont relues dans la section suivante.

**En bref**

- **Aucune fuite de contenu ni de nom trouvée**, ni avant ni après les corrections.
- **I1 et I2 sont corrigés.** Un accès retiré chez Google se voit dès la question suivante ; un quota ou un réglage de Google retarde le branchement au lieu de le suspendre.
- **À reprendre avant tout usage avec de vrais documents** : M2 à M5, et deux points trouvés à la relecture, R1 et R2.
- **AC-74 n'est pas prouvé** : le connecteur n'a jamais parlé au vrai Google. L'utilisateur a accepté de clore sans cet essai (2026-12-25, Q10, FR-69).

## Relecture des corrections (`de49e1c`)

Périmètre : ce commit et ce qu'il touche. Lecture du code et des tests ; 81 tests sans base, verts ; ruff vert sur le backend ; deux scripts hors dépôt, avec de faux Google. Les tests avec base, dont la plupart des nouveaux, n'ont **pas** été lancés, et mypy n'a pas donné de résultat à temps : le `check.ps1` final doit les couvrir.

| Point | Constat |
|---|---|
| **I1**, accès retiré chez Google | ✅ Corrigé. Le scénario de la première revue, rejoué : avis et connexion « à renouveler » dès 10 h 06, au lieu de 10 h 56. |
| Un seul renouvellement | ✅ Quatre refus simultanés donnent un renouvellement (script). Deux questions en parallèle aussi (test lu) : `forget` n'efface que le jeton refusé, jamais celui qu'une autre question vient d'obtenir. |
| Bornes de 3 s et 20 fichiers | ✅ Le renouvellement est dans le temps des vérifications. Un fichier redemandé compte une fois. |
| Annulation et panne | ✅ Google muet pendant le renouvellement : arrêt à la borne, tout est exclu, avis « injoignable », connexion inchangée. |
| Cache quand l'accès est perdu | ✅ Les réponses gardées ne servent plus et rien n'est écrit. |
| Lecteurs | ✅ Question, recherche, liste, citation, lien, Analyste et workflows passent tous par `LiveChecks`. Citation et lien n'ont pas de test propre pour ce cas. |
| Aucun fichier de plus autorisé | ✅ Seul `allowed` (200, même identifiant, hors corbeille) garde un fichier. Toutes les autres réponses excluent. |
| Aucun nouvel indice, question, recherche et liste | ✅ Avec un fichier à vérifier, en cache ou sans aucun fichier : même avis, un seul appel à Google et même durée dans le script. `files.get("root")` ne porte aucun identifiant de fichier. Le compteur ne va qu'à l'opérateur. |
| Aucun nouvel indice, autres lecteurs | ⚠️ Voir R1. |
| **I2**, liste fermée des 403 | ✅ Trois raisons valent une perte d'accès. `forbidden`, une raison inconnue ou absente sont une panne : exclu, journalisé, rien en cache, branchement retardé. |
| Exports et téléchargements refusés | ✅ Restent l'affaire du fichier, sauf quota et réglage, qui retardent le branchement. |
| Titulaire qui a vraiment perdu l'accès | ✅ Suspendu sur un 404 ou un 403 de la liste (deux cas testés). ⚠️ Sur un 403 d'une autre raison : voir R2. |
| M1 et M6 | ✅ Réponse datée du départ de la question ; réglage plafonné à 300 s ; six fichiers ajoutés à `SECURITY`. |

**Les tests sont probants.** Ils gardent la même application, donc le jeton en mémoire : c'est ce qui manquait. Ils comparent aussi une personne qui a un fichier lisible à une personne qui n'en a aucun.

**Les attentes changées sont justifiées** : 401 et 403 sans raison suivent la nouvelle règle ; `test_notice[aucune]` attend la question sur le jeton seul, et `checks_of` l'écarte pour ne compter que les fichiers ; le cas « refus » a maintenant une raison franche, et les deux cas perdus sont ajoutés à côté.

**M2 peut attendre**, avec M3 à M5, l'étape « avant tout usage avec de vrais documents ». Elle révèle un nombre et une place alphabétique, jamais un nom ni un contenu, à un membre de la base, et Drive est réservé aux fichiers fictifs. Elle contredit pourtant FR-42 : elle doit donc **bloquer cet usage réel**. `tasks.md` note que l'utilisateur a accepté de clore ainsi.

### Points trouvés à la relecture (mineurs, avant tout usage réel)

- **R1. Un indice par « Mon Drive »** (`services/document_access.py:193`, `:380` ; `services/drive_access.py`, `FileAccess.may_read`). L'Analyste, les workflows, la citation et le lien ne testent pas le jeton quand aucun fichier n'est à vérifier. *Scénario, par lecture* : une personne retire l'accès de Forge chez Google, puis lance l'Analyste. Si « Mon Drive » passe à « à renouveler », c'est qu'au moins un fichier de la base a passé le filtre des droits copiés pour elle, même si elle ne peut pas l'ouvrir. Un seul oui ou non par reconnexion, jamais un nom : plus faible que M2. Effet lié : un workflow lancé juste après le retrait écarte les documents Drive sans avis, car le sien est calculé avant (`api/workflow_streams.py:333`). *Correction* : tester aussi le jeton sur ces chemins.
- **R2. Un 403 d'une raison imprévue bloque longtemps** (`ingestion/drive_sync.py:277-284`, `drive/client.py:165-183`).
  - Partages d'un fichier : si Google refuse de les lister avec une raison hors de la liste, tout le branchement est retardé, à chaque essai. Avant, ce fichier était simplement « au partage incertain », ce qui est sûr. *Correction* : garder ce comportement pour tout 403 autre qu'un quota ou un réglage.
  - Dossier perdu par le titulaire : avec une raison imprévue, le branchement reste « retardé », sans suspension ni suppression à 30 jours (FR-17). Les documents restent soumis à la vérification en direct, donc sans fuite. Les raisons réelles sont à relever dans l'essai AC-74.
- **R3. Coût du test du jeton** : un appel de plus à Google quand tout est en cache. Si Google ne répond pas, toute question sur une base avec un dossier branché attend jusqu'à 3 s, même sans document Drive utile. C'est le prix de l'absence d'indice.
- **R4. Détails** : la description de `test_drive_file_list_sees_an_access_withdrawn_at_google` annonce qu'un fichier « n'est pas ouvert non plus », mais le test ne l'essaie pas. Après un accès perdu, `drive_checks` compte des fichiers jamais demandés à Google (20 comptés, 4 demandés dans le script) ; opérateur seulement.

*Les sections qui suivent sont celles de la première revue, sur `2fb4860`. Seuls les statuts d'AC-7 et d'AC-26, l'état des problèmes et les recommandations ont été mis à jour.*

## Ce qui a été vérifié, et comment

| Vérification | Résultat |
|---|---|
| `check.ps1` complet | **Non relancé**, sur consigne. Vert le 2026-12-25 sur `13e8bb7` d'après le Journal de la 019 : serveur 5 236 tests réussis et 55 ignorés, interface 1 022, ruff, mypy, lint et typecheck verts. `git log 13e8bb7..HEAD -- backend frontend scripts` est vide : c'est bien le code relu. |
| 163 tests sans base, lancés pendant la revue | Verts : client, OAuth, transport, journal et schémas Drive, téléchargement, annotations OOXML, chemin unique du modèle |
| Deux scripts d'essai hors dépôt | Avec le vrai service de connexion et de faux Google et Drive : ils reproduisent I1 en entier ; pour I2, le classement des réponses de Google ; pour M1, la date du cache |
| Lecture du code et des tests | Code Drive, chemins de lecture, migrations, écrans. Corps des tests lu pour les critères sensibles ; pour les autres, jugement d'après la table de couverture de `tasks.md` |
| Non exécuté | Tests avec base, tests d'interface, gardes « vues rouges », tests `models` et `live`, campagnes de niveau 2 et 3, vrai Google |

Les cases de `tasks.md` sont toutes cochées.

## Critères d'acceptation

« Lu » : le corps du test principal a été lu. « Table » : test désigné par la table de couverture, corps non lu ou lu en partie.

| AC | Test | Statut | Note |
|---|---|---|---|
| AC-1, 3, 4, 5, 6, 8 (connexion) | `test_drive_connection.py`, `test_drive_oauth.py` | ✅ | Table, plus lecture du code : PKCE, `state`, `nonce`, même compte Google exigé, scope vérifié, révocation en cas de refus |
| AC-2 (jeton chiffré) | `test_drive_tokens.py::test_refresh_token_is_never_stored_in_clear` | ✅ | Lu. Très probant : lit toutes les tables sous chaque contexte, prouve qu'aucune ligne n'a été manquée, lit aussi les fichiers |
| **AC-7** (accès retiré chez Google) | `test_refused_refresh_token_marks_reconnect_required`, `test_renewal_restores_drive_passages_and_keeps_mounts` | ✅ | Partiel à la première revue (I1). Couvert depuis par `test_access_withdrawn_at_google_is_seen_at_the_next_question`, lu |
| AC-9, 55 (vie privée de la connexion) | `test_drive_privacy.py` | ✅ | AC-9 lu : compare les vues avant et après la connexion |
| AC-10 à 13, 15 à 17 (branchements) | `test_drive_mounts.py`, `test_drive_documents.py`, `test_kb_admin.py` | ✅ | Table |
| AC-14 (débranchement) | `test_unmount_deletes_documents_really_and_writes_nothing_to_drive` | ✅ | Lu. Documents, passages, travaux et éléments vérifiés en base ; aucune requête à Drive |
| AC-18 (suspension, purge) | `test_drive_suspension.py` | ✅ | Suspension et purge lues : chaque cause, purge à 30 jours, intersection maintenue pendant la suspension |
| AC-19, 23 à 25, 27, 29 (synchronisation) | `test_drive_sync.py`, `test_drive_schedule.py`, `test_drive_mounts.py` | ✅ | Table |
| AC-20, 21, 22 (reprise, suivi, remplacement) | `test_drive_sync.py`, `test_drive_content.py` | ✅ | Lus. Arrêt brutal à trois moments ; jamais deux versions mélangées |
| **AC-26** (quota, panne) | `test_quota_and_outage_delay_without_loss` | ✅ | Partiel à la première revue (I2). Complété par `test_quota_or_setting_of_google_is_no_loss_of_access`, lu |
| AC-28 (cloisonnement du worker) | `test_isolation.py::test_worker_drive_writes_cannot_reach_other_org`, `test_reading_a_drive_file_opens_no_connection` | ✅ | Lus. Refus par le RLS et par les clés étrangères composées |
| AC-30 (fichiers refusés) | `test_refused_files_are_ignored_with_reason` | ✅ | Lu. Le téléchargement interdit par le propriétaire n'est pas prévu : voir M4 |
| AC-31, 32, 34 (fichiers natifs, raccourcis) | `test_drive_content.py`, `test_ooxml_annotations.py`, `test_drive_sync.py` | ✅ | Structure scriptée à ce niveau, complétée par AC-33 |
| AC-33 (local) | `tests/models/test_drive_exports.py` | ✅ | Réussi le 2026-12-17 d'après le Journal, non rejoué |
| AC-35, 36, 38 à 41, 43 à 47, 50 (intersection) | `test_drive_intersection.py` | ✅ | Lu. Le cœur de la spec, probant : filtre avant Google et avant le modèle, jeton du seul lecteur, doute exclu |
| AC-37, 42 (délai de cinq minutes) | `test_revoked_share_applies_within_five_minutes`, `test_access_cache_is_per_person_and_five_minutes` | ✅ | Lus. Réserve de la première revue (M1) corrigée |
| AC-48 (aucune copie, lien Drive) | `test_no_copy_of_drive_files_remains`, `test_open_in_drive_after_live_check`, `drive.test.ts` | ✅ | Premier test lu |
| AC-49 (liste des fichiers) | `test_drive_file_list_obeys_intersection` | ✅ | Réserve : la pagination laisse compter des fichiers cachés, voir M2 |
| AC-51, 52 (confidentialité, injection) | `test_rag_confidentiality.py`, `test_external_injection_changes_nothing` | ✅ | L'agent `rag` n'a aucun outil |
| AC-53, 54 (organisations) | `test_isolation.py`, `test_cross_org_ids.py` | ✅ | `test_personal_tables_are_private` lu ; RLS forcé dans les migrations 0006, 0007 et 0015 |
| AC-56, 57 (permissions) | `test_permission_matrix.py`, `test_kb_permission_matrix.py`, `test_route_protection.py` | ✅ | Table |
| AC-58 à 60 (audit, journaux, usage) | `test_drive_audit.py`, `test_drive_logs.py`, `test_model_usage_log.py` | ✅ | AC-59 et AC-60 lus |
| AC-61 à 65 (interface) | Tests de `features/drive`, `knowledge-bases`, `chat`, `lib` | ✅ | Table. Aucun `dangerouslySetInnerHTML` |
| AC-66 à 69 (campagnes) | `ev/test_campaign*.py`, `ev/test_dataset.py`, `ev/test_reports.py` | ✅ | AC-67 lu : retirer l'une ou l'autre protection fait échouer la campagne |
| AC-70 (local) | `test_level2_drive_leak_campaign_found_no_witness` | ✅ | Lu. Rapport du 2026-12-18 : 223 couples dont 96 Drive, aucun témoin trouvé ; non rejoué |
| AC-71 à 73 (environnement) | `test_no_network.py`, `test_corpus_inventory.py`, `test_config.py` | ✅ | Table |
| **AC-74** (vrai Google) | `tests/live/test_drive_live.py` | ❌ | Jamais lancé. Accepté par l'utilisateur ; voir la section suivante |

### Chemins ajoutés après la spec 006

| Chemin | Protection constatée |
|---|---|
| Agents configurés, partages, Invités | Mêmes filtres SQL et même vérification ; un Invité ne reçoit jamais de passage Drive, même s'il a une connexion (`test_guest_never_gets_drive_even_connected`) |
| Analyste | Droits relus à chaque lecture par `document_access.py` ; document caché indétectable (`test_hidden_drive_document_is_undetectable`) |
| Workflows et leur partage | Droits de la personne qui lance, jamais ceux du propriétaire (`test_excluded_drive_document_changes_nothing`, `test_drive_document_of_the_owner_changes_nothing`) |
| Recherche hybride | Les deux branches, sens et mots exacts, partagent les mêmes filtres (`search.py`, `test_hybrid_drive.py`) |

## Ce qui repose sur des faits Google non vérifiés (AC-74)

**Le seul fait dont l'erreur ferait fuir un contenu.** La vérification en direct lit seulement des métadonnées (`files.get`, champs `id,trashed`). Elle suppose que « Google répond 200 » veut dire « la personne peut ouvrir le contenu ». Si Google montre à quelqu'un la fiche d'un fichier dont il ne peut pas lire le contenu, par exemple dans un dossier à accès limité, Forge pourrait lui donner des passages. Il faudrait aussi que les droits copiés l'incluent ou soient incertains. Je n'ai pas pu vérifier ce comportement. L'ADR-0007 le dit maintenant.

**Ce qui pourrait casser au premier usage réel, sans fuite :**

- API Drive non activée dans le projet Google : l'utilisateur lirait que Google Drive est injoignable, sans savoir pourquoi ; le journal technique note seulement un 403, sans sa raison (depuis T078).
- Connexions à renouveler tous les 7 jours, tant que l'application est en mode test.
- Téléchargement redirigé vers `googleusercontent.com` : cet hôte n'est pas autorisé, la lecture échouerait.
- Adresses Gmail équivalentes ou modifiées : une personne qui a le droit pourrait être écartée.
- Anciens fichiers partagés par lien avec une clé de ressource : réponse 404, donc exclus.
- Non éprouvés aussi : retour OAuth sur `localhost`, champ `scope` renvoyé, remise du jeton de rafraîchissement, effet immédiat d'une révocation, suivi des changements, absence du champ `permissions` pour un simple lecteur, exports Office (toutes les feuilles, commentaires), Drive partagés et « Ordinateurs », lien « Ouvrir dans Drive ».

**À savoir, voulu par FR-37 :** un fichier ouvert à « toute personne disposant du lien » devient trouvable par tout membre de la base qui a connecté son Drive.

## Constitution

- **X, XI, XII (organisations, droits, données)** : respectées dans le code lu. RLS forcé sur toutes les tables Drive, permissions déclarées par route, contenu traité comme une donnée. M2 et R1 sont de petites entorses à « rien ne le révèle ».
- **Vrai LLM en test, `get_chat_model()`, secrets, dépendances** : aucun écart. Jetons de rafraîchissement chiffrés et liés à la personne ; jetons d'accès en mémoire seulement ; journal Drive à champs fermés.
- **Un seul module parle à Google Drive** : respecté. Seul `app/auth/google.py` nomme aussi un hôte Google, pour l'identité.
- **Gouvernance** : l'ADR-0007 a été accepté par l'utilisateur le 2026-12-25, et son affirmation sur les hypothèses fausses est corrigée.

## Problèmes

### Bloquant

Aucun.

### Important

**I1 (corrigé, T077). Accès retiré chez Google : non détecté pendant jusqu'à environ 55 minutes.**
`backend/app/services/drive_access.py:230-241` et `:259-290`, `backend/app/drive/client.py:158-171`.

- *Scénario reproduit* : à 10 h 00, Eve interroge la base et obtient ses passages Drive. Elle retire l'accès de Forge dans son compte Google. À 10 h 06 et à 10 h 50, tous ses documents Drive sont exclus, sans avis, et sa connexion est toujours « connectée ». L'avis « connexion à renouveler » n'arrive qu'à 10 h 56.
- *Cause* : la réponse 401 est classée `error` et le jeton refusé reste en mémoire jusqu'à son expiration. La valeur `reconnect_required` existe dans `AccessDecision` mais n'est jamais rendue. La liste des dossiers (`drive_connections.py:548-572`) et le worker (`drive_sync.py:979-983`) traitent, eux, ce cas.
- *Aggravant* : « Mon Drive » ne propose pas de reconnecter tant que l'état est « connecté ».
- *Contraire à* : FR-8, FR-43, AC-7 et au plan.

**I2 (corrigé, T078). Certains refus de quota ou de configuration sont pris pour une perte d'accès.**
`backend/app/drive/client.py:63`, `:145-155`, `:174-179` ; `backend/app/services/drive_connections.py:323-328` ; `backend/app/ingestion/drive_sync.py:977`.

- *Constaté* : les refus 403 `dailyLimitExceeded` et `accessNotConfigured` sont classés comme un refus d'accès, sans ligne de journal.
- *Scénario, par lecture* : le quota journalier est atteint pendant la nuit. Les branchements passent à « suspendu : le titulaire a perdu l'accès » au lieu de « retardé », contre FR-28. Une question posée au même moment met en cache des refus pendant cinq minutes.
- *Limite* : aucune suppression immédiate. Le contrôle quotidien rétablit le branchement ; la purge n'arrive qu'après 30 jours.
- *Incertitude* : les raisons exactes envoyées par le vrai Google ne sont pas vérifiées.

### Mineur

- **M1 (corrigé). Délai de cinq minutes dépassé** (`drive_access.py:295`) : le cache est daté de la fin du lot, pas de chaque réponse. Dépassement possible : 3 s pour une question, 20 s pour l'Analyste ou un workflow. Le réglage `drive_access_cache_seconds` (`core/config.py:181`) n'a pas de plafond, donc une configuration peut dépasser FR-45.
- **M2. Fichiers cachés dénombrables** (`services/drive_mounts.py:510-547`) : en demandant la liste avec `limit=1`, une personne voit avancer `next_offset` sur des fichiers au partage incertain qu'elle ne peut pas ouvrir. Elle en déduit leur nombre et leur place alphabétique, jamais leur nom.
- **M3. Attente hors budget** (`drive_access.py:146-170`, `:400-428`) : l'obtention du jeton n'entre pas dans les 3 s prévues. Si Google est lent, une question peut attendre jusqu'à 20 s par appel. `DocumentAccess` borne déjà ce cas.
- **M4. Téléchargement interdit par le propriétaire** (`ingestion/worker.py:588`) : après plusieurs essais, le document est « en erreur : erreur interne », au lieu d'être ignoré avec une raison claire.
- **M5. Vérifications jamais purgées** : `drive_access_checks` garde ses lignes jusqu'à la déconnexion de la personne, et au-delà pour les organisations qu'elle a quittées. Aucun nom, mais des identifiants de fichiers.
- **M6 (corrigé). Tests de sécurité absents de `SECURITY`** (`backend/tests/run_parts.py:40`) : `api/test_drive_connection.py`, `test_drive_documents.py`, `test_drive_audit.py`, `test_hybrid_drive.py`, `services/test_drive_tokens.py`, `ingestion/test_drive_suspension.py`. Ils tournent dans `check.ps1`, mais pas dans le lot de sécurité.
- **M7. Documents** (`architecture.md` corrigé depuis) : `docs/architecture.md:398` oublie les agents configurés et les workflows parmi les lecteurs de documents Drive ; dans le Journal, les chiffres de fin des phases 3 et 5 sont ceux des phases 2 et 4.

## Recommandations

1. **Pour clore** : lancer le `check.ps1` complet sur le code corrigé. S'il est vert, passer `spec.md` à `status: done`. S'il est rouge, le verdict tombe.
2. **Avant tout usage avec de vrais documents**, à ajouter à la liste de `tasks.md` :
   - M2 à M5, puis R1 et R2 ;
   - l'essai AC-74, en relevant les raisons réelles des 403, et avec un fichier dont la personne voit la fiche sans pouvoir ouvrir le contenu. S'il répond 200, demander aussi à Google le droit de lecture du contenu avant d'autoriser.
3. **Quand le fichier sera rouvert** : R4, et un test du retrait pour la citation et le lien.

Selon la consigne, seul ce fichier a été écrit : ni `spec.md` ni `tasks.md` n'ont été modifiés, et rien n'a été commité.
