# Revue de la spec 017 : fichiers joints à une discussion

**Verdict : prête.** Relecture du 2026-12-29 : chaque critère face à ses tests, puis un parcours au navigateur sur le vrai serveur.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `test_attachment_rights.py` (`test_who_and_where`, serveur MCP, permission et non rôle) | Prouvé |
| AC-2 | `test_attachment_new_conversation.py`, `test_attachment_upload.py` (`test_unasked_expiry…`), `test_attachment_functions.py` | Prouvé |
| AC-3 | `test_attachment_upload.py` (`test_attach_to_configured_and_closed_conversation`) | Prouvé |
| AC-4 | `test_attachment_checks.py`, `test_attachment_ingestion.py` (`test_reading_limits`), `test_trapped_file_name`, `Attachments.test.tsx` | Prouvé |
| AC-5 | `test_duplicates_in_conversation_only` | Prouvé |
| AC-6 | `test_confidential_file_cannot_change_model`, `test_confidential_models_offered`, `test_confidential_file_rules_the_model`, `AttachmentLevel.test.tsx` | Prouvé |
| AC-7 | `test_read_before_bases`, `test_attachment_job_has_priority`, `test_list_with_states_and_volume`, `useAttachments.test.tsx` | Prouvé |
| AC-8 | `test_not_ready_notice`, `test_nothing_searchable` | Prouvé |
| AC-9 | `test_bases_and_file_cited` (graphique compris), `test_second_search_reaches_the_file` | Prouvé |
| AC-10 | `test_attachment_leaks.py`, `test_forged_reference_to_another_conversation` | Prouvé |
| AC-11 | `test_attachment_injection.py` | Prouvé |
| AC-12 | `test_attachment_citations.py`, `test_delete_one_leaves_nothing`, `test_deleted_while_read` | Prouvé |
| AC-13 | `test_deleted_file_hides_answer` ; vu au navigateur | Prouvé |
| AC-14 | `test_attachment_deletion.py` (`test_each_cause`, original retenu, base ou agent supprimé) | Prouvé |
| AC-15 | `test_others_get_not_found`, `test_admin_views_show_nothing`, `test_reading_process_of_another_organization`, `tests/db/test_isolation.py` | Prouvé |
| AC-16 | `test_guest_keeps_reading`, `HistoryConversation.test.tsx` | Prouvé |
| AC-17 | `test_attachment_logs.py` | Prouvé |
| AC-18 | `test_same_reserve`, `test_rag_without_base` | Prouvé |
| AC-19 | Tests des composants ; parcours au clavier à 1 280 et 360 px ([captures](captures/)) | Prouvé |

## Parcours au navigateur

Vrai serveur, vraie base (jetable), vrai lecteur Docling ; modèles, Google et calcul des vecteurs factices. Clavier seul, données fictives.

- Texte de 20 pages prêt **3,6 à 12,8 s** après « Joindre » quand le lecteur est chargé, 34 s au tout premier démarrage (limite : 1 minute). Le calcul des vecteurs était factice, faute de mémoire libre pour bge-m3 : la durée avec le vrai modèle **n'a pas été mesurée**.
- Défauts trouvés et corrigés, avec un test : après « Télécharger l'original », le bouton perdait le focus et « Échap » ne fermait plus la source ; « aucun modèle n'est permis pour les bases confidentielles » n'était pas annoncé ; la conversation rouverte disait « Agent : rag » et « 0 non accessibles ».

## Limites connues, sans correction

- Sans base et avec un fichier pas encore prêt, la réponse reste celle de la 004 : « Aucun document indexé dans ces bases. », sous le message qui explique que le fichier n'est pas prêt (FR-13).
- À 360 px, la liste ouverte des fichiers prend une bonne part de l'écran ; « Fichiers joints (n) » la replie.

## Clôture

**Contrôle complet du 2026-12-29 : vert** sur `828f7c1`, le code fusionné : format, ruff, mypy, scripts d'infra, 6 813 tests backend (60 sautés : essais `live`, `models` et `infra`) ; lint, typage et 1 985 tests de l'interface. Un premier passage avait montré 23 échecs backend : 22 attentes de tests en retard et la source d'un résultat scellé, que l'interface rend maintenant telle quelle ; ni fuite, ni droit en trop.
