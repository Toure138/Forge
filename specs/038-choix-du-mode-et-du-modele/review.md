# Revue de la spec 038 : Choix automatique du mode et du modèle

**Verdict : prête**. Relecture du 2026-12-30 : chaque critère face à ses tests, et un parcours au clavier dans le navigateur (360 px, puis grand écran clair et sombre) avec des modèles factices.

Chemins : `G` = `backend/tests/agents/`, `A` = `backend/tests/api/`, `M` = `backend/tests/missions/`, `F` = `frontend/src/features/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `G/test_choice_rules.py`, `G/test_choice_reader.py`, `A/test_choices.py` | Prouvé |
| AC-2 | `A/test_choices.py` ; `F/chat/AutomaticConversation.test.tsx` ; parcours | Prouvé |
| AC-3 | `G/test_choice_reader.py` | Prouvé |
| AC-4 | `A/test_mission_crew.py`, `A/test_choices.py` ; `F/models/ModelsPanel.test.tsx`, `F/chat/MissionConversation.test.tsx` | Prouvé |
| AC-5 | `G/test_mission_crew.py`, `A/test_mission_crew.py` | Prouvé |
| AC-6 | `A/test_choices.py`, `A/test_mission_crew.py` (`SECURITY`) | Prouvé |
| AC-7 | `M/test_automatic.py` | Prouvé, passages fabriqués |
| AC-8 | `M/test_requests.py` | Prouvé, réponses fabriquées |
| AC-9 | `G/test_choice_rules.py`, `G/test_choice_reader.py` | Prouvé |
| AC-10 | `A/test_choice_logs.py`, `A/test_usage.py` (`SECURITY`) ; `F/audit/auditFormat.test.ts`, `F/spending/SpendingPanel.test.tsx` | Prouvé |
| AC-11 | `F/chat/AutomaticConversation.test.tsx` ; parcours au clavier | Prouvé |

## Trouvé et corrigé

- Une Mission automatique affichait deux coûts de préparation : 1,28 $ dans la ligne du choix, puis 0,23 $ sous le champ. Le second était celui du modèle de la conversation, pas du modèle fort qui prépare. Le serveur dit maintenant lequel prépare, et l'historique s'en souvient.
- Sans le droit de lire des bases, l'écran demandait quand même leur liste.
- « Sans base, seuls vos fichiers joints seront lus » s'affichait dans « Automatique », qui ne prend aucun fichier.

## Pas vu

- **Aucun vrai modèle.** Ni la justesse des faits relevés, ni l'économie réelle. FR-11, FR-12 et FR-13 attendent trois campagnes payantes, chacune avec l'accord de l'utilisateur.
- « Automatique » n'est donc **pas** l'agent par défaut, et les trois réglages du contexte restent éteints.

## Essai réel du 2027-01-01

Le relevé des faits ne servait presque jamais : Claude Haiku 5.5 répond en 2,2 à 4,1 secondes, et il était abandonné à 2. Chaque demande attendait donc 2 secondes pour rien. L'appel demande maintenant le moins de raisonnement possible (2,1 secondes d'habitude, 2,9 au plus sur 12 appels) et la limite passe à 4 secondes. Les faux modèles des tests, immédiats, ne pouvaient pas le montrer.

Cette panne en cachait une autre. Une fois les faits reçus, « Quel est le total de mes dépenses ? » ouvrait une Mission, avec un plan à approuver, et « Quel est le total payé dans le cahier de ventes ? » cherchait le fichier au lieu de répondre. Un calcul seul reste maintenant une question (`choice-v4`), et les descriptions des faits sont plus précises. Mesure avec Claude Haiku 5.5 sur des demandes inventées : 61 bons choix sur 90 avant, 88 après ; 78 sur 80 pour vingt autres demandes, jamais vues pendant la correction. Deux autres causes ont suivi : comparer deux documents passait pour une contradiction, et une action reconnue se perdait quand son sujet était vague (« je veux un assistant pour mes ventes »). Ce n'est pas la campagne de la FR-11, qui attend toujours.

## Écarts acceptés

- « Automatique » ne prend ni fichier joint ni serveur externe : ces demandes passent par « Documents » ou « Assistant ». La 040 les réunit.
- Le choix vaut pour une conversation, pas pour chaque message. La 040 le refait à chaque message.
- Les lectures en cache de Google et d'OpenAI sont comptées au prix plein : le coût affiché est un maximum.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
