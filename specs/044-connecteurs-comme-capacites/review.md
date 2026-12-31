# Revue de la spec 044 : Gmail, Agenda, Google Docs et outils externes dans l'agent unique

**Verdict : prête**. Relecture du 2026-12-30 : chaque critère face à ses tests, une relecture de sécurité à part du code côté serveur, et un parcours au clavier dans le navigateur avec un faux Google, un faux serveur MCP et un modèle factice.

Chemins : `G` = `backend/tests/agents/`, `A` = `backend/tests/api/`, `F` = `frontend/src/features/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `A/test_mission_services.py::test_each_condition_of_today_still_holds`, `::test_a_condition_lost_while_it_waits_stops_the_use` ; `G/test_mission_services_plan.py` | Prouvé ; les tests des 022, 023, 024 et 029 seront rejoués par le `check.ps1` final |
| AC-2 | `A/test_mission_services.py::test_a_mission_on_the_mail` ; `G/test_mission_services_plan.py::test_nothing_that_was_read_changes_what_is_looked_for` | Prouvé |
| AC-3 | `G/test_mission_exits.py` (toutes les paires), `G/test_mission_tools.py` ; `G/test_mission_services_plan.py::test_a_wrong_use_of_a_service_is_refused` ; parcours : le serveur n'a reçu que les deux appels gardés | Prouvé |
| AC-4 | `A/test_mission_services.py::test_twenty_actions_are_agreed_to_at_once`, `::test_without_the_agreement_the_rest_is_done` | Prouvé |
| AC-5 | `A/test_mission_exports.py` | Prouvé |
| AC-6 | `A/test_mission_services_injection.py` | Prouvé |
| AC-7 | `G/test_mission_tools.py::test_a_table_is_calculated_never_read`, `A/test_mission_sources.py` ; `F/chat/MissionServices.test.tsx` | Prouvé |
| AC-8 | `A/test_method_services.py` | Prouvé |
| AC-9 | `A/test_mission_services_logs.py`, `A/test_mission_sources.py::test_the_source_of_a_mission_is_its_authors` | Prouvé |
| AC-10 | `F/chat/MissionServices.test.tsx` ; parcours au clavier, 360 px et grand écran sombre | Prouvé |

## Trouvé et corrigé

**Par la relecture de sécurité**

- Une base devenue confidentielle pendant que l'accord attendait laissait partir ce qui en venait : seul l'accès était relu, pas le niveau. La recherche web (037) avait le même défaut. Le niveau est maintenant relu après chaque accord ; `test_a_base_that_becomes_confidential_while_it_waits` échoue sans la correction.
- Un paramètre pouvait contenir des caractères sans dessin, invisibles pour la personne qui l'approuve. Ils s'affichent maintenant par leur numéro (`U+200B`), aussi dans la confirmation de la 024. Les mots d'une recherche web les perdent dès le plan.

**Par le parcours**

- Un courriel cité trois fois apparaissait trois fois dans les sources : une ligne par courriel ou événement.
- La carte d'accord disait deux fois la même chose, dans son titre et dans la légende de la liste.

## Pas vu

- **Ni le vrai Google, ni un vrai serveur MCP dans une Mission** : mis de côté par l'utilisateur.
- **Aucun vrai modèle** : ni la qualité des mots, des périodes et des paramètres qu'il écrit.

## Écarts acceptés

- La personne doit rester devant sa mission : sans réponse sous 10 minutes, elle finit sans ces données (Q5).
- Si une base du plan change de niveau pendant la mission, tout envoi écrit après une lecture privée est refusé, même s'il ne vient pas de cette base. C'est rare, et le doute refuse.
- Quand un plan demande un service fermé, le refus dit « Le plan demandait une action que Forge ne sait pas faire ».
- Un calcul fait sur un tableau d'outil ne se rouvre pas une fois la page fermée (Q9).

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
