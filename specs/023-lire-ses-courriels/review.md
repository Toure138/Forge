# Relecture de la spec 023 — Lire les courriels Gmail

**Verdict : implémentation terminée, vérifications ciblées vertes.** Le contrôle global reste différé à la fin de la série de specs, selon la consigne du projet. Les essais Gmail réels restent volontaires et n'ont pas été lancés.

## Critères d'acceptation

| Critère | Vérification |
|---|---|
| AC-1 | test_mail_connection, test_mail_launch, useGoogleAuthorization et WorkflowLaunch : accord personnel en lecture seule, compte et permissions contrôlés, réponses gardées. |
| AC-2 | test_mail_connection et test_mail_runs : trois accords indépendants, retrait, refus au moment de la validation, renouvellement demandé. |
| AC-3 | test_mail_rights et test_mail_refs : isolation RLS, refus des tiers, références opaques, service indisponible sans configuration. |
| AC-4 | Tests de schéma/éditeur, test_gmail_query ; période, limite 20, validation obligatoire, mots échappés. |
| AC-5 | test_gmail_client, test_workflow_mail et test_mail_runs : métadonnées d'abord, ordre et filtres, seuls les courriels approuvés lus. |
| AC-6 | test_workflow_mail et WorkflowResult : recherche vide, aucun appel au modèle, message. |
| AC-7 | test_mail_text, test_mail_google_calls : réduction MIME/HTML, borne et absence de téléchargement ; aucune modification de boîte. |
| AC-8 | test_workflow_mail, test_mail_sources et EmailSources : disparition, lecture des sources à chaque ouverture et message de retrait. |
| AC-9 | test_mail_injection : contenu piégé isolé, modèle sans outil, recherche unique. |
| AC-10 | test_mail_rights : lanceur seul, tiers en 404 et garde de mutation du compte propriétaire. |
| AC-11 | test_mail_connection, test_mail_rights, matrice des permissions. |
| AC-12 | test_mail_setting et test_mail_runs : réglage, audit, retrait du budget et isolation. |
| AC-13 | test_mail_launch et test_mail_runs : niveau confidentiel, refus sans modèle, modèle annoncé à l'écran. |
| AC-14 | test_result_export_mail : export standard, refus après coupure ou retrait, sans création Google. |
| AC-15 | test_mail_logs : cinq issues, RLS, journaux DEBUG, expiration worker, garde d'une fuite d'objet. |
| AC-16 | test_workflow_mail et tests de maximum historique : 20 courriels, borne de coût. |
| AC-17 | test_workflow_mail et test_mail_runs : deux tentatives réseau et refus du jeton pendant la lecture. |
| AC-18 | Tests des composants et observation Chrome au clavier à 1 280 et 360 px (voir captures/). |
| AC-19 | Test réel préparé, non exécuté ; accord explicite et compte de test requis. |

## Vérification au navigateur

Les composants Forge ont été montés dans une page temporaire, avec des réponses d'API fictives. Les deux parcours ont utilisé Tab, les flèches, Espace et Entrée : réglage, autorisation simulée, lancement, sélection, ouverture de source, retrait. Aucun débordement horizontal après le correctif mobile. Dix captures ont été produites. Le libellé de lecture « Courriels » et le focus après retrait ont été affinés ensuite et vérifiés par tests.

Cette vérification visuelle est complémentaire aux tests d'intégration backend qui utilisent le faux Google, les routes réelles et forge_test. Elle ne constitue pas un essai du vrai Google ni un parcours navigateur relié directement à la base de test.

Les compteurs de lecture effectivement connus sont journalisés ; une interruption dont la lecture n'est pas connue garde des valeurs nulles, comme les usages inconnus de la spec 018. Les mots configurés restent dans la définition et son instantané, jamais dans les journaux de recherche.

## Suite

La spec 024 peut commencer. La fusion des branches et check.ps1 restent différés jusqu'à la fin des specs prévues.

## Clôture

**Contrôle complet du 2026-12-29 : vert** sur `828f7c1`, le code fusionné : format, ruff, mypy, scripts d'infra, 6 813 tests backend (60 sautés : essais `live`, `models` et `infra`) ; lint, typage et 1 985 tests de l'interface. Un premier passage avait montré 23 échecs backend : 22 attentes de tests en retard et la source d'un résultat scellé, que l'interface rend maintenant telle quelle ; ni fuite, ni droit en trop.
