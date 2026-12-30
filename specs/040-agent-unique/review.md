# Revue de la spec 040 : Un seul agent pour piloter Forge

**Verdict : prête**, sous réserve du `check.ps1` complet, fait une seule fois avant la fusion dans `main`. Relecture du 2026-12-30 : chaque critère face à ses tests, et un parcours dans le navigateur (au clavier à 360 px clair, puis en grand écran sombre) avec des modèles factices.

Chemins : `A` = `backend/tests/api/`, `G` = `backend/tests/agents/`, `F` = `frontend/src/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `A/test_forge_discussion.py` ; `F/features/chat/ForgeConversation.test.tsx` ; parcours : question, réponse directe, agent, analyse et mission dans des discussions reprises | Prouvé |
| AC-2 | suites des conversations ; `F/features/chat/ForgeHistory.test.tsx`, `HistoryConversation.test.tsx` | Prouvé |
| AC-3 | `A/test_forge_bases.py` (`SECURITY`) ; `ForgeConversation.test.tsx` ; parcours : second geste | Prouvé |
| AC-4 | `A/test_forge_actions.py` ; `ForgeConversation.test.tsx`, `F/features/agents/AgentsStart.test.tsx`, `F/App.test.tsx` ; parcours : « mars 2026 » repris, rien n'est lancé | Prouvé |
| AC-5 | `G/test_actions.py` (`SECURITY`) | Prouvé |
| AC-6 | `A/test_forge_actions.py`, par rôle ; parcours : « Ouvre le journal » refusé à un Membre | Prouvé |
| AC-7 | `A/test_forge_actions.py` | Prouvé |
| AC-8 | `A/test_forge_injection.py` (`SECURITY`) | Prouvé |
| AC-9 | `A/test_forge_actions.py` : nombre d'appels | Prouvé |
| AC-10 | `A/test_copilot_forge.py` (`SECURITY`) ; `F/extension/CopilotPanel.test.tsx` | Prouvé |
| AC-11 | `A/test_forge_logs.py` (`SECURITY`), `db/test_isolation.py` | Prouvé |
| AC-12 | tests d'écran ; parcours au clavier et à 360 px | Prouvé |

## Trouvé et corrigé pendant la relecture

- La ligne « mode · modèle » pouvait se rattacher au message suivant : le numéro de l'échange était lu trop tard.
- La page entière défilait à 360 px, et son en-tête disparaissait : le texte caché de « Détails » étirait la page. Corrigé dans `MoreAbout`, donc partout.
- Une réponse directe relue affichait « Sans source », alors qu'elle n'en promet aucune.
- Un fichier joint en premier prenait le modèle par défaut de l'organisation, et non celui que Forge donne aux questions.

## Pas vu

- **Aucun vrai modèle.** Ni la justesse des actions reconnues, ni l'écart de 2 secondes. `requests plan` prépare les 60 demandes (0,18 $ au plus) ; la campagne attend l'accord de l'utilisateur. `FORGE_HOME` reste éteint d'ici là.
- **L'extension dans un vrai Chrome** : la nouvelle carte n'a été vue que par ses tests.

## Écarts acceptés

- Les quatre écarts du plan : une action s'ouvre dans son écran, l'éditeur d'agent sans appel au modèle, les conversations du copilote à part, l'ouverture sur « Forge » après la mesure.
- La carte de l'extension copie la demande et ouvre Forge ; la personne la colle. La mettre dans l'adresse l'aurait laissée dans l'historique du navigateur.
- Un document trouvé ouvre sa base, pas le document lui-même.
- `ActionCard` est prouvée par les tests de la discussion, sans fichier de test à part.
