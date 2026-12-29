# Revue de la spec 015 : versions, brouillon, essai, copie et questions suggérées

**Verdict : prête.** Relecture du 2026-12-29 : chaque critère face à ses tests, puis un parcours au navigateur.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `test_agent_drafts.py`, `test_agent_trial.py`, `test_migrations.py` (reprise en version 1), `AgentDrafts.test.tsx`, `AgentsPanel.test.tsx` | Prouvé |
| AC-2 | `test_agent_drafts.py`, `test_configured_agent_schemas.py` | Prouvé |
| AC-3 | `test_agent_drafts.py` (dont une panne au milieu : rien ne change), `AgentDrafts.test.tsx` | Prouvé |
| AC-4 | `test_agent_trial.py` (publication pendant une réponse), `test_configured_agent_runs.py` | Prouvé |
| AC-5, AC-6 | `test_agent_drafts.py`, `AgentDrafts.test.tsx` | Prouvé |
| AC-7, AC-8, AC-9 | `test_agent_trial.py` (dix causes de suppression, réponse en cours), `test_agent_versions.py`, `AgentDrafts.test.tsx` | Prouvé |
| AC-10, AC-11 | `test_agent_drafts.py`, `AgentDrafts.test.tsx` | Prouvé |
| AC-12, AC-13 | `test_configured_agent_schemas.py`, `test_configured_agent_guests.py`, `test_agent_trial.py`, `ConfiguredConversation.test.tsx`, `AgentDrafts.test.tsx` | Prouvé |
| AC-14, AC-15 | `test_agent_drafts.py`, `AgentDrafts.test.tsx` | Prouvé |
| AC-16, AC-17 | `test_configured_agent_access.py`, `test_configured_agent_guests.py`, `test_agent_drafts.py`, inventaires de routes | Prouvé |
| AC-18 | `test_isolation.py`, `test_db_roles.py`, `test_agent_versions.py` | Prouvé |
| AC-19 | `test_configured_agent_logs.py` | Prouvé |
| AC-20 | Parcours ci-dessous, `AgentDrafts.test.tsx` (annonces, focus, clavier) | Prouvé, sauf un vrai lecteur d'écran |

## Parcours au navigateur

Version construite, vrai serveur, base jetable, modèles factices. Carole, à 1 280 et 360 px, dans les deux thèmes.

- Au clavier : créer avec deux questions, enregistrer, essayer, recommencer, publier, lire une version, y revenir, abandonner, supprimer une version, dupliquer. Le partage s'est fait à la souris.
- Publication, retour à une version et suppression sont annoncés. Le focus arrive à chaque fois sur un titre ou sur le message.
- La question piégée reste du texte ; aucune requête hors de Forge, aucune erreur dans la console, aucun défilement horizontal.

## Pas vu

- Un vrai lecteur d'écran, un téléphone réel, Firefox et Safari.
- Vingt versions à l'écran : prouvé par le serveur seulement.

## Écart

- À 360 px, l'étape « Partage » passe à la ligne, comme avant cette spec.

## Clôture

**Contrôle complet du 2026-12-29 : vert** sur `828f7c1`, le code fusionné : format, ruff, mypy, scripts d'infra, 6 813 tests backend (60 sautés : essais `live`, `models` et `infra`) ; lint, typage et 1 985 tests de l'interface. Un premier passage avait montré 23 échecs backend : 22 attentes de tests en retard et la source d'un résultat scellé, que l'interface rend maintenant telle quelle ; ni fuite, ni droit en trop.
