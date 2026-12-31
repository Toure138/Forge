# Revue de la spec 039 : Enregistrer une mission réussie comme méthode

**Verdict : prête**. Relecture du 2026-12-30 : chaque critère face à ses tests, et un parcours au clavier dans le navigateur (360 px clair pour l'auteur, grand écran sombre pour qui reçoit) avec des modèles factices.

Chemins : `G` = `backend/tests/agents/`, `A` = `backend/tests/api/`, `S` = `backend/tests/services/`, `F` = `frontend/src/features/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `G/test_mission_executed.py`, `A/test_methods.py` | Prouvé |
| AC-2 | `G/test_method_variables.py`, `A/test_methods.py` ; `F/methods/MethodEditor.test.tsx` ; parcours | Prouvé |
| AC-3 | `S/test_method_texts.py`, `A/test_methods.py` | Prouvé |
| AC-4 | `S/test_method_plan.py`, `A/test_methods.py` | Prouvé |
| AC-5 | `A/test_method_launch.py` ; parcours : aucun appel de préparation au second lancement | Prouvé |
| AC-6 | `A/test_method_rights.py` (`SECURITY`), `A/test_method_launch.py` ; `F/methods/MethodLaunch.test.tsx` | Prouvé |
| AC-7 | `A/test_method_launch.py` | Prouvé |
| AC-8 | `A/test_method_rights.py`, `A/test_methods.py`, `db/test_isolation.py`, suites de la 020 | Prouvé |
| AC-9 | `A/test_method_logs.py` (`SECURITY`) | Prouvé |
| AC-10 | `F/methods/MethodEditor.test.tsx`, `F/methods/MethodLaunch.test.tsx` ; parcours au clavier | Prouvé |

## Trouvé et corrigé

- **Mots envoyés cachés à qui les envoie.** Une méthode reçue cachait toutes ses consignes, donc aussi les mots d'une recherche web, qui partent du compte de la personne. Ils sont montrés avant l'accord ; le propriétaire est prévenu au moment de partager.
- Un refus précis du serveur (la règle non respectée) était remplacé par un message général.
- « Vous n'avez pas accès à 1 des 1 bases » : la phrase d'une base unique est à part.

## Pas vu

- **Aucun vrai modèle** : ni la qualité des questions proposées, ni celle d'une méthode relancée. Le banc a un mode `replayed`, à lancer avec l'accord de l'utilisateur.

## Écarts acceptés

- Les cinq écarts du plan : base manquante, consignes cachées, montant de la demande gardé, mots d'une recherche web montrés, repli sur le plan approuvé.
- Le nettoyage ne reconnaît que des formes. Un nom de personne ou un détail raconté en toutes lettres reste, d'où la relecture confirmée.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
