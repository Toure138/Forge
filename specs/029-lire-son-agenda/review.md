# Revue de la spec 029 : Lire l'agenda de la personne qui lance

**Verdict : prête**. Relecture du 2026-12-30 : chaque critère face à ses tests, et un parcours dans le navigateur (au clavier à 360 px clair, puis en grand écran sombre) avec un faux Google et des modèles factices.

Chemins : `A` = `backend/tests/api/`, `F` = `frontend/src/features/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `A/test_calendar_connection.py` (`SECURITY`) ; `F/drive/MyDrivePanel.test.tsx` ; parcours : autoriser, retirer | Prouvé |
| AC-2 | `test_calendar_client.py` : périodes, changement d'heure, journée entière, répétition, fuseau, annulés, refusés | Prouvé |
| AC-3 | `A/test_calendar_runs.py` ; `F/workflows/WorkflowEditor.test.tsx` | Prouvé |
| AC-4 | `A/test_calendar_runs.py` ; `F/workflows/ApprovalStep.test.tsx` ; parcours : événement privé décoché, puis remis | Prouvé |
| AC-5 | `test_event_text.py`, `test_calendar_client.py`, `A/test_calendar_runs.py` | Prouvé |
| AC-6 | `A/test_calendar_runs.py` ; `F/workflows/PersonalSources.test.tsx` ; parcours : événement supprimé après l'accord, source ouverte | Prouvé |
| AC-7 | `agents/test_calendar_injection.py` (`SECURITY`) | Prouvé |
| AC-8 | `A/test_calendar_rights.py`, `db/test_isolation.py` (`SECURITY`) | Prouvé |
| AC-9 | `A/test_calendar_rights.py`, `A/test_calendar_setting.py` ; `F/organizations/OrganizationSettings.test.tsx` | Prouvé |
| AC-10 | `A/test_calendar_logs.py` (`SECURITY`) ; tests d'écran ; parcours au clavier | Prouvé |

## Trouvé et corrigé pendant la relecture

- **Depuis la 023** : la fiche d'un workflow sur les courriels disait « Vous n'avez accès à aucune des bases » et cachait « Lancer ». La fiche connaît maintenant la source du workflow.
- **Depuis la 023** : un courriel ou un événement supprimé après l'accord disparaissait de la liste des lectures. Il y est maintenant, « non lu », sans son nom.

## Pas vu

- **Le vrai Google Agenda.** L'essai demande d'activer l'API dans la console Google et de déclarer la portée : c'est à l'utilisateur. Restent à confirmer le décalage horaire des réponses et la forme de quelques identifiants importés.
- **Aucun vrai modèle.**

## Écarts acceptés

- Pendant la lecture, l'avancement dit « 1 document lu sur 3 » pour des événements, comme pour les courriels.
- Dans le code, un événement voyage sous les noms de la 023 (plan, P8).
- Au-delà de 2 000 événements sur une période passée, les plus récents peuvent manquer.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
