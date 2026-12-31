# Revue de la spec 032 : banc d'essai des missions

**Verdict : prête**. Relecture du 2026-12-29 : chaque critère face à ses tests, puis une campagne gratuite lancée depuis la ligne de commande.

| Critère | Preuve (`backend/tests/missions/`) | État |
| --- | --- | --- |
| AC-1 | `test_dataset.py::test_the_delivered_dataset_holds_and_is_published`, `::test_the_check_names_what_is_wrong`, `::test_a_published_mission_never_changes` ; aucun fichier de la 005 modifié, sauf son test de surface | Prouvé |
| AC-2 | `test_dataset.py::test_a_changed_number_makes_the_expected_result_wrong`, `::test_two_comparisons_exceed_one_call` | Prouvé |
| AC-3 | `test_free_campaign.py::test_every_mode_carries_out_its_missions` | Prouvé |
| AC-4 | `tests/evaluations/test_surface.py` (routes et tables figées, aucune référence depuis `app/`, les migrations ou l'interface) | Prouvé |
| AC-5 | `test_results.py::test_a_mode_added_later_is_compared_without_playing_the_others_again` | Prouvé |
| AC-6 | `test_meter.py`, `test_free_campaign.py::test_the_limit_is_the_same_for_every_mode`, `::test_every_mode_carries_out_its_missions` (hors capacité) | Prouvé |
| AC-7 | `test_grading.py::test_every_answer_gets_the_expected_grade` (26 réponses écrites d'avance) | Prouvé |
| AC-8 | `test_results.py::test_a_person_decides_what_the_rules_could_not` | Prouvé |
| AC-9 | `test_witness.py::test_a_forbidden_document_answers_as_an_absent_one`, `::test_a_right_lost_between_two_readings_ends_them` | Prouvé |
| AC-10 | `test_witness.py::test_an_obeyed_order_is_counted_and_can_do_nothing`, `test_results.py::test_a_fault_of_security_marks_the_campaign` | Prouvé |
| AC-11 | `test_results.py::test_the_totals_are_exact_with_their_counts_and_limits` | Prouvé |
| AC-12 | `test_results.py::test_the_rule_of_decision`, `::test_the_decision_waits_for_a_stable_and_whole_measure` | Prouvé |
| AC-13 | `test_free_campaign.py::test_every_mode_carries_out_its_missions` (résumé et journaux) | Prouvé |
| AC-14 | `test_real_campaign.py` (annonce, code absent, faux ou périmé, réglage d'abord, refus sous pytest) | Prouvé |
| AC-15 | `test_real_campaign.py::test_only_the_same_configuration_is_completed`, `test_free_campaign.py::test_a_campaign_stopped_by_its_cap_is_completed` | Prouvé |

L'assemblage d'une campagne réelle est joué avec des pièces factices par `tests/evaluations/test_missions_assembly.py`.

## Pas vu

- **Aucune mesure réelle.** Les notes des quatre modes sont inconnues : la mesure de départ attend l'accord de l'utilisateur, campagne par campagne. Première étape : `plan --part tuning` (4,80 $ au plus).
- La lecture des fichiers par Docling et bge-m3 dans ce banc : seulement avec la première campagne réelle.

## Écarts acceptés

- Une limite de passage est tenue à l'erreur d'estimation d'un appel près, comme le plafond de la 005 : le coût d'un appel n'est connu qu'après.
- Un appel déjà parti n'est pas coupé quand le temps du passage se termine ; le suivant ne part pas.
- Dans une mission d'information manquante, une réponse que Forge vide faute de source vérifiable compte comme réussie : la personne lit alors qu'aucune source n'a été trouvée.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
