# Revue de la spec 043 : le copilote agit sur la page

**Verdict : prête**. Relecture du 2026-12-30 : chaque critère face à ses tests, un parcours avec l'extension construite dans un vrai Chromium, puis une relecture de sécurité à part.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `test_copilot_actions.py`, `pageAccess.test.ts`, `useHands.test.tsx` (hors liste, coupé, autre onglet, autre page) | Prouvé |
| AC-2 | `test_hands.py`, `useHands.test.tsx` (« Forge n'est pas cru sur parole »), parcours (origines affichées) | Prouvé |
| AC-3 | `useHands.test.tsx`, `runHands.mjs`, parcours (page intacte avant l'accord, valeur corrigée envoyée) | Prouvé |
| AC-4 | `rules.test.ts`, `useHands.test.tsx`, parcours | Prouvé |
| AC-5 | `rules.test.ts`, `useHands.test.tsx` (payer, carte) | Prouvé |
| AC-6 | `runHands.mjs` (renommé, déplacé, remplacé, frappe), parcours (touche pendant le remplissage) | Prouvé |
| AC-7 | `runHands.mjs`, `useHands.test.tsx`, parcours (anciennes valeurs revenues) | Prouvé |
| AC-8 | `test_copilot_actions.py::test_refusals_before_any_model` | Prouvé |
| AC-9 | `runHands.mjs` (caché, recouvert, formulaire piégé), `test_hands.py`, parcours (modèle qui obéit à la page) | Prouvé |
| AC-10 | `manifest.test.ts`, `HandsPanel.test.tsx`, `test_copilot_actions.py::test_who_may_act`, `test_authz.py` | Prouvé, sauf la question de Chrome, simulée |
| AC-11 | `test_copilot_actions_leaks.py`, `useHands.test.tsx` | Prouvé |
| AC-12 | `HandsPanel.test.tsx` | Prouvé, sauf un vrai lecteur d'écran |

Écrans vus à 360 pixels, en clair et en sombre, sans débordement.

## Trouvé et corrigé pendant la revue

- Deux clics sur l'accord lançaient la liste deux fois.
- Une autre page donnée pendant la question de Chrome affichait la fin de l'ancienne liste.
- La confirmation taisait les champs au-delà de 60 ; elle en dit maintenant le nombre.
- Un champ nommé `elements` cachait à la confirmation ce que le formulaire envoie.
- Un envoi vers le même site sans HTTPS n'était pas signalé.
- Les numéros posés sur la page couvraient les libellés, et la zone de question prenait un tiers du panneau pendant la relecture.

## Pas vu

- La qualité des propositions avec un vrai modèle : essai de l'utilisateur, quelques centimes.
- La question de Chrome pour un site : un Chrome sans fenêtre ne la montre pas. Dans le parcours, cette seule permission était donnée d'avance.
- De vrais sites, Edge et un vrai lecteur d'écran.

## Écarts acceptés

- Une image posée devant un bouton sans recevoir les clics n'est pas détectée.
- Une page peut faire autre chose que ce que son bouton dit, ou enregistrer dès qu'un champ change sans que rien ne l'annonce. La liste de sites tenue par l'administrateur en répond.
- Une touche ou un clic dans la page pendant une confirmation arrête la suite : il faut refaire la demande.

## Clôture

**Contrôle complet du 2026-12-31 : vert** sur `cf7d26a`, le code fusionné : format, ruff, mypy, scripts d'infra, 8 678 tests du serveur (60 à la demande, non lancés) ; lint, typage et 2 448 tests de l'interface. Les passages précédents avaient montré 24 attentes de tests en retard, deux gestes d'administrateur absents de la liste que l'agent ne peut jamais recevoir (aucun ne l'utilisait), deux tests qui dépendaient de la vitesse de l'ordinateur, et un test qui choisissait au hasard entre deux demandes de la même seconde : ni fuite, ni droit en trop.
