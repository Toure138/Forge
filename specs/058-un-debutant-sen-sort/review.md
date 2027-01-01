# Revue de la spec 058 : un débutant s'en sort

**Verdict : prête.** `check.ps1` complet vert le 2027-01-01 sur 25ae7cd, qui contient aussi la spec 057 : 9354 tests du backend, 2590 de l'interface. Relecture du 2027-01-01.

`B` = `backend/tests/`, `F` = `frontend/src/features/`.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `B/api/test_mission_plan.py`, `B/api/test_mission_rights.py` | Prouvé |
| AC-2 | `B/agents/test_mission_prompts.py` | Prouvé |
| AC-3 | `B/agents/test_mission_plan.py`, `B/api/test_mission_plan.py` | Prouvé |
| AC-4 | `F/chat/TryAgain.test.tsx`, `ChatPanel.test.tsx`, `ForgeConversation.test.tsx`, `MissionConversation.test.tsx` | Prouvé |
| AC-5 | `F/chat/ExternalCall.test.tsx` | Prouvé |
| AC-6 | `F/chat/NamedApplication.test.tsx`, parcours « cle » de la démonstration | Prouvé |
| AC-7 | Tests des écrans, du journal et des messages d'erreur | Prouvé |
| AC-8 | `B/agents/test_choice_rules.py`, `B/api/test_choices.py` | Prouvé |
| AC-9 | `F/tool-servers/ToolServersPanel.test.tsx`, parcours « cle » | Prouvé |
| AC-10 | `B/api/test_agent_guides.py`, `F/chat/AssistantGuide.test.tsx` | Prouvé |
| AC-11 | `F/agents/AgentDrafts.test.tsx` | Prouvé |
| AC-12 | `B/agents/test_mission_plan.py`, mission réelle menée jusqu'au résultat | Prouvé |
| AC-13 | Essai réel, sans test automatique : la réponse dépend du modèle | Constaté une fois |

## Parcours rejoués

Application réelle, services fictifs, téléphone et ordinateur : les 12 parcours réussissent. « cle » va désormais de la clé collée jusqu'à la réponse tirée de Notion, en passant par l'accord demandé. Une première visite de débutant (salutation, mauvais fichier, assistants, fichiers, historique) a révélé FR-8 et FR-9, ajoutées en cours de route.

## Revue de tous les modules

À la demande de l'utilisateur, le 2027-01-01 : chaque écran ouvert et chaque bouton pressé une fois, sur téléphone et sur ordinateur, pour un propriétaire, un membre et un invité ; puis les actions de bout en bout (bases et documents, Documents, Analyste, Mission, méthode, assistant créé, partagé et supprimé, workflow, historique, membres et invitation, organisation créée puis supprimée, modèles, dépenses, fichiers de six formats, photo, coupure du réseau, cloisonnement). Aucune panne du serveur ni de l'interface ; FR-10 et FR-11 viennent de là et du journal réel.

## Questions réelles

Avec l'accord de l'utilisateur, le 2027-01-01, Claude Haiku 5.5 seul, environ 0,03 $ en tout : Forge, Documents (sujet présent, sujet absent, tableau), Analyste, Mission, création d'un assistant. Deux défauts, corrigés puis rejoués : la description des outils internes (FR-13) et le plan rejeté pour sa forme (FR-12). La mission « Fais le résumé de ce rapport » aboutit en 45 secondes, le document étant lu en entier.

## Limites connues

- Documents a répondu une fois « service indisponible », l'ordinateur étant saturé ; la même question a réussi ensuite.
- Un tableau demandé à Documents pouvait revenir en liste. Corrigé ensuite (`table-rule-v2` : le tableau devient la règle, rappelée à la fin de la demande) ; non rejoué avec un vrai modèle.
- Un parcours joué par l'agent ne remplace pas l'essai d'une vraie personne débutante.
- Un serveur qui n'annonce aucun outil en lecture seule n'a pas de proposition : la liste des outils s'ouvre, comme avant.
- Sans faits ni document, une demande qui visait un document sans le joindre reçoit une réponse directe.
- Le journal montre encore le nom technique d'un outil (`notion-search`).
