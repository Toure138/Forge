# Revue de la spec 045 : envois automatiques selon une règle approuvée d'avance

**Verdict : prête.** Relecture du 2026-12-31 : chaque critère face à ses tests, une relecture de sécurité à part du code côté serveur, et un parcours dans le navigateur avec un faux Gmail et un modèle factice. **Aucun vrai courriel n'est parti.**

Chemins : `R` = `backend/tests/api/test_email_rules.py`, `S` = `backend/tests/api/test_email_rule_sending.py`, `D` = `backend/tests/api/test_email_rule_rights.py`, `O` = `backend/tests/outgoing/test_rule.py`, `F` = `frontend/src/features/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `R::test_a_rule_from_the_third_batch`, `::test_two_batches_by_hand_and_one_s_own_method`, `::test_a_text_of_the_person_and_what_the_trial_refuses`, `::test_the_trial_that_is_on_the_screen_and_no_other` ; `F/chat/EmailRuleForm.test.tsx` | Prouvé |
| AC-2 | `D::test_a_rule_is_its_person_s`, `::test_a_method_that_was_received_has_no_rule` ; `backend/tests/db/test_isolation.py::test_nobody_but_its_person_moves_a_rule` | Prouvé |
| AC-3 | `O::test_an_email_that_was_touched_waits`, `::test_a_value_of_another_kind_waits_alone`, `::test_a_kind_takes_values_and_no_sentence` ; `S::test_it_leaves_without_a_click_nor_a_model`, `::test_a_value_that_says_something_waits_alone` | Prouvé |
| AC-4 | `S::test_the_day_something_is_unusual_everything_waits`, `::test_it_stops_at_the_first_trouble`, `::test_a_doubt_that_nobody_saw_suspends_the_next_time` ; `O::test_unusual_numbers_and_refusals` | Prouvé |
| AC-5 | `R::test_where_no_rule_is_allowed` ; `S::test_a_source_that_is_lost_sends_nothing`, `::test_the_number_of_the_day` ; `O::test_what_misses_what_is_forbidden_and_what_is_doubled_wait` ; tests de la 041, dont le chemin d'envoi est le même | Prouvé |
| AC-6 | `S::test_a_stop_holds_for_the_next_email` ; `F/drive/MyEmailRules.test.tsx`, `F/chat/MissionEmails.test.tsx` | Prouvé |
| AC-7 | `D::test_how_a_rule_ends`, `::test_a_rule_ends_at_its_date` ; `backend/tests/db/test_email_expiry.py::test_a_rule_ends_at_its_date` | Prouvé |
| AC-8 | `D::test_a_rule_is_its_person_s`, `::test_nothing_of_a_rule_is_kept_nor_logged` ; `F/drive/MyEmailRules.test.tsx` (réglage de l'organisation) | Prouvé |
| AC-9 | Parcours au navigateur : essai, activation, envoi et arrêt, au clavier pour les gestes de la carte ; 360 px clair et sombre, grand écran clair et sombre | Prouvé |

## Trouvé et corrigé

**Par la relecture de sécurité**

- Un « nom » acceptait une phrase courte : « Merci de payer ». Un mot écrit en minuscules, hors particules (« de », « ould », « van »…), fait maintenant attendre un clic.
- Une « référence » acceptait un nom de fichier ou une adresse IP, que certaines messageries changent en lien. Les vrais liens étaient déjà refusés.
- Une méthode changée pendant l'envoi suspendait la règle, mais ce qui n'était pas parti était perdu au lieu d'attendre un clic (FR-7).

**Par les tests et le parcours**

- Après une suspension, les lancements suivants ne disaient plus pourquoi tout attendait. La raison est maintenant dite à chaque lancement, jusqu'à ce que la personne retire la règle ou en active une autre.
- Un lot suspendu dès son premier message pouvait ne pas faire apparaître ce qui restait à confirmer.
- La limite du jour restante n'était pas montrée (FR-9).

## Pas vu

- **Ni le vrai Gmail, ni la console Google** : comme pour la 041, la permission et le premier envoi réel appartiennent à l'utilisateur.
- **Aucun vrai modèle** : le premier texte, celui des deux lots envoyés à la main, reste à juger avec un vrai modèle.

## Écarts acceptés

- Dans une écriture sans majuscules, ou avec des majuscules partout, cinq mots au plus passent encore pour un nom. Ni chiffre, ni ponctuation, ni lien n'y entrent, et le texte autour reste celui de la personne.
- Une table où tous les noms sont en minuscules ne peut pas servir à une règle : tout attend un clic.
- Qui peut modifier la table peut ajouter une adresse : elle recevra le message, dans ce que l'organisation permet et sous la limite des nombres inhabituels.
- Une autorisation retirée directement chez Google, ou un envoi abandonné en route, ne suspend la règle qu'au lancement ou au message suivant : rien ne part entre-temps.
- « Arrêter » sur la page annule le reste du lot, comme dans la 041 ; la règle, elle, reste active.
- La page doit rester ouverte pendant l'envoi, comme dans la 041. Aucun envoi à une heure prévue.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `7ad06a7`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 782 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 465 tests de l'interface. Les trois passages précédents étaient rouges, par les tests et non par le produit : une liste de routes en retard, une demande tardive d'un test de l'interface, des attentes trop courtes sur un ordinateur chargé, et des lectures ou des écritures dont l'ordre n'était pas fixé.
