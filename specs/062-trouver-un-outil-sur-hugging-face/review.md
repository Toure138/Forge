# Revue de la spec 062 : trouver un outil sur Hugging Face

**Verdict : terminée : `check.ps1` complet et vert le 2027-01-01.** Relecture du 2027-01-01.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `tests/api/test_tool_discovery.py`, `DiscoveryCatalogue.test.tsx` | Prouvé |
| AC-2, AC-3 | `tests/registry/test_discovery.py` | Prouvé |
| AC-4, AC-5 | `tests/api/test_tool_discovery.py` (`SECURITY`), `tests/api/test_route_protection.py` | Prouvé |
| AC-6 | `DiscoveryCatalogue.test.tsx` | Prouvé |

## Essai réel du 2027-01-01

« traduire un texte », depuis l'écran, avec des données inventées : vingt résultats au plus, en rapport avec la demande. Aucun outil trouvé n'a été branché ni appelé.

## Limites connues

- Les descriptions sont celles des éditeurs, souvent en anglais.
- N'importe qui publie sur Hugging Face : un outil trouvé n'est pas un outil sûr. D'où l'hôte permis par l'exploitant, puis les outils ouverts un par un.
- Un outil peut s'endormir après la recherche ; l'essai du serveur (054) le dit.
