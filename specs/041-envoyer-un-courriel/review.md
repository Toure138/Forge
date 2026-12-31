# Revue de la spec 041 : envoyer un courriel

**Verdict : prête**. Relecture du 2026-12-30 : chaque critère face à ses tests, une relecture de sécurité à part du code côté serveur, et deux parcours dans le navigateur, au clavier, avec un faux Gmail et un modèle factice. **Aucun vrai courriel n'est parti.**

Chemins : `A` = `backend/tests/api/`, `G` = `backend/tests/agents/`, `O` = `backend/tests/outgoing/`, `F` = `frontend/src/features/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `A/test_mail_sending_connection.py` (`test_authorization_flow`, `test_five_authorizations_independent`, `test_rights_and_purpose_rechecked`) ; `backend/tests/services/test_gmail_send.py` | Prouvé |
| AC-2 | `O/test_batch.py` ; `A/test_email_batches.py::test_a_mission_prepares_and_sends_nothing`, `::test_thirty_emails_and_no_more` | Prouvé |
| AC-3 | `O/test_batch.py` ; `G/test_mission_emails.py::test_an_address_comes_from_the_person_or_a_source_never_from_the_model`, `::test_one_text_gives_one_email_per_row` | Prouvé |
| AC-4 | `A/test_email_batches.py::test_what_the_person_changes_is_what_leaves` ; `F/chat/MissionEmails.test.tsx` | Prouvé |
| AC-5 | `A/test_email_batches.py::test_nothing_but_the_click_lets_them_leave`, `::test_an_agreement_is_for_what_was_shown_and_only_once`, `::test_the_emails_of_another_person_do_not_exist`, `::test_after_a_day_nobody_can_confirm` | Prouvé |
| AC-6 | `A/test_email_sending.py::test_a_double_click_and_two_tabs_send_once`, `::test_both_at_the_same_instant`, `::test_a_doubt_ends_the_batch`, `::test_a_restart_never_sends_again` | Prouvé |
| AC-7 | `A/test_email_batches.py::test_thirty_emails_and_no_more` ; `A/test_email_sending.py::test_the_limits_of_the_day`, `::test_the_same_email_a_few_days_later` | Prouvé |
| AC-8 | `A/test_email_sending.py::test_what_is_lost_on_the_way_stops_the_rest`, `::test_a_guest_sends_nothing_more` | Prouvé |
| AC-9 | `G/test_mission_emails.py::test_nothing_confidential_goes_to_an_email` ; `A/test_email_batches.py::test_a_confidential_source_prepares_nothing`, `::test_what_changed_since_is_read_again` | Prouvé |
| AC-10 | `A/test_email_batches.py::test_nothing_left_to_send_and_a_domain_that_is_allowed` ; `A/test_mail_sending_setting.py` ; matrice des permissions | Prouvé |
| AC-11 | `A/test_email_logs.py::test_a_trapped_source_sends_nothing_that_was_not_shown` | Prouvé |
| AC-12 | `A/test_email_logs.py::test_nothing_of_an_email_is_kept_nor_logged` ; `backend/tests/db/test_email_expiry.py`, isolation | Prouvé |
| AC-13 | `F/chat/MissionEmails.test.tsx` ; parcours au clavier, 360 px et grand écran sombre | Prouvé |

## Trouvé et corrigé

**Par la relecture de sécurité**

- Une personne qui perdait l'accès aux sources ne voyait plus le résultat, mais lisait encore les courriels en attente, tirés des mêmes sources. Les textes et les adresses sont maintenant cachés dans toute réponse, et le lot ne se corrige plus. `test_who_lost_a_source_reads_the_emails_no_more` échoue sans la correction.

**Par le parcours**

- L'erreur d'une correction s'affichait en bas de la carte, loin du champ : elle est dans le formulaire.
- Un message retiré laissait un trou dans la numérotation, un même motif était écrit deux fois, un défaut qui bloque avait la même couleur qu'un simple avertissement, et la barre d'avancement n'avait pas le style de Forge.

## Pas vu

- **Ni le vrai Gmail, ni la console Google** : la permission `gmail.send` et le premier envoi réel à soi-même appartiennent à l'utilisateur.
- **Aucun vrai modèle** : ni la qualité du texte à compléter, ni le choix de la colonne d'adresses.

## Écarts acceptés

- La page doit rester ouverte pendant l'envoi. Fermée plus de 10 minutes, le worker arrête la suite.
- Entre deux messages, Forge relit les droits sur les bases, pas chaque droit Drive en direct : celui-ci est relu à l'ouverture et au clic, donc au plus quelques minutes avant.
- Une personne qui quitte l'organisation pendant un envoi : rien d'autre ne part, mais le journal ne reçoit pas de ligne pour ce lot.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
