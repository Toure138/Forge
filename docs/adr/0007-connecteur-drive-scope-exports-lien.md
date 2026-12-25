# ADR-0007 : Connecteur Drive : scope `drive.readonly` en mode test, exports OOXML, lien « ouvrir dans Drive », connexion personnelle

- **Statut** : accepté par l'utilisateur le 2026-12-25 (proposé le 2026-12-16 ; test live AC-74 non fait : comptes de test et fichiers fictifs seulement jusque-là)
- **Date** : 2026-12-16
- **Spec liée** : specs/006-connecteur-drive
- **Précise** : ADR-0002, section 4 (ligne « Scope Drive » : « le choix sera tranché dans la spec Drive »), D4 et D7. Ne modifie pas l'ADR-0002, accepté. Interprète la constitution X pour une donnée personnelle, sans l'amender.

## Contexte

La spec 006 branche des dossiers Google Drive sur des bases de connaissances. Chaque personne connecte son propre Drive (FR-1 à FR-9) ; l'intersection « droits de la base ET droits Drive » se calcule par un pré-filtre dans le SQL puis une vérification en direct avec le jeton de la personne qui lit (FR-37 à FR-41). Cinq points dépassent le plan de la spec et engagent la suite.

1. **Le scope Drive et le statut de l'application chez Google** (décision Q1 de la spec : `drive.readonly`, application en mode test pour le pilote). Faits vérifiés le 2026-12-16 :
   - **G1.** En statut de publication « Testing », les jetons de rafraîchissement d'une application **externe** qui demande un autre scope que nom, e-mail et profil **expirent après 7 jours**. En production, ils n'expirent pas, sauf révocation ou environ 6 mois d'inactivité. Source : <https://developers.google.com/identity/protocols/oauth2> (consulté le 2026-12-16).
   - **G2.** Une application qui demande un scope sensible ou restreint sans vérification affiche l'avertissement « application non vérifiée » et reste plafonnée à **100 utilisateurs** au total. Sources : <https://developers.google.com/identity/protocols/oauth2/production-readiness/overview> et <https://support.google.com/cloud/answer/15549945> (consultés le 2026-12-16).
   - **G3.** `files.export` limite le contenu exporté à **10 Mo**. Source : <https://developers.google.com/workspace/drive/api/reference/rest/v3/files/export> (consulté le 2026-12-16).
2. **Le format d'export des fichiers natifs.** D7 prévoyait « Sheets en CSV ». La décision Q3 de la spec demande DOCX, PPTX et XLSX : à ma connaissance (non vérifié en ligne, voir U5 du plan), un export CSV ne contient que la première feuille d'un classeur.
3. **Le lien « ouvrir dans Drive »** (décision Q9). La règle de la 004 interdit tout lien construit depuis le serveur dans l'interface (texte brut). Q9 demande un lien vers le fichier d'origine, sans copie gardée par Forge.
4. **La connexion Drive est une donnée de personne, pas d'organisation** (FR-7, FR-54). La constitution X exige `organization_id` et un RLS forcé pour toute table d'organisation ; elle ne dit rien d'une donnée qui n'appartient à aucune organisation mais qui est un secret.
5. **Le client Google.** Le projet appelle déjà Google (connexion OIDC, spec 001) avec `httpx` ; la constitution VII demande le minimum de dépendances.

## Décision

1. **Scope et mode test.** Forge demande `openid email https://www.googleapis.com/auth/drive.readonly`, `access_type=offline`, `prompt=consent`, dans un flux distinct de la connexion à Forge (même client OAuth, D2), qui garde son scope de base. L'application reste en « Testing » pendant le pilote : testeurs déclarés par l'utilisateur, 100 au plus (G2), **connexion à renouveler chaque semaine** (G1). Un jeton refusé passe la connexion « à renouveler », suspend les branchements de son titulaire, qui reprennent d'eux-mêmes au renouvellement ; le délai de suppression de 30 jours (Q2) couvre largement la semaine. L'interface annonce l'avertissement de Google et le renouvellement hebdomadaire. La vérification de l'application par Google (et l'audit de sécurité qu'exige un scope restreint) est un préalable à toute ouverture hors du pilote, au plus tard en 010.
2. **Exports OOXML, écart avec D7.** Documents → DOCX, présentations → PPTX, feuilles de calcul → **XLSX** (et non CSV), lus par le lecteur de la 004. Les commentaires et suggestions sont retirés du paquet avant la lecture, dans l'enfant de lecture. Tout export refusé, y compris au-delà de 10 Mo (G3), ou de type inattendu, rend le fichier « ignoré : export impossible », jamais une erreur interne. Les autres types natifs (formulaires, dessins, sites…) sont ignorés sans export.
3. **Exception unique au texte brut : le lien « ouvrir dans Drive ».** Le serveur ne rend qu'un identifiant de fichier, après l'intersection, validé par le motif `^[A-Za-z0-9_-]{10,128}$` (Pydantic). L'interface revalide le motif et construit elle-même `https://drive.google.com/open?id=<id>` (adresse fixe, codée dans l'interface ; non vérifiée en ligne, confirmée au test live), ouverte avec `rel="noopener noreferrer"`. Aucune autre adresse venue du serveur ou de Drive (`webViewLink`, miniatures, icônes) n'est jamais affichée ni suivie.
4. **Connexion personnelle sous RLS par utilisateur.** `drive_connections` et `drive_authorization_requests` n'ont pas d'`organization_id` ; elles ont un RLS **forcé** dont la politique pour `forge_app` est `user_id = app_current_user()`, et pour `forge_worker` la seule lecture (et le passage « à renouveler ») des connexions des titulaires d'un branchement de l'organisation en contexte. Le jeton de rafraîchissement y est chiffré par Fernet (D4), avec une clé hors de la base (`DRIVE_TOKEN_ENCRYPTION_KEY` dans `.env` en local) ; le texte chiffré lie le jeton à son utilisateur. Les jetons d'accès ne sont jamais écrits. L'introspection des tables reconnaît une troisième catégorie fermée, « personnelle », à côté de « globale » et « d'organisation », avec son test de fuite.
5. **Client Google en `httpx`, sans bibliothèque Google.** OAuth et API Drive v3 sont appelés en REST par un paquet `app/drive/`, seul (avec `app/auth/google.py`) à parler à Google ; côté worker, le transport refuse tout hôte hors d'une liste fermée de domaines Google. Les tests simulent Google et Drive par `httpx.MockTransport`.

## Alternatives considérées

| Option | Pour | Contre |
|---|---|---|
| `drive.file` (fichiers ouverts par l'application) | scope non restreint, pas d'audit | ne voit pas un dossier existant ni son contenu sans sélecteur Google fichier par fichier : contraire à FR-10 et à la synchronisation |
| `drive.metadata.readonly` + export à la demande | moins de données | ne permet pas de lire le contenu ; il faudrait `drive.readonly` de toute façon |
| Publier l'application et la faire vérifier dès la 006 | pas de renouvellement hebdomadaire, pas d'avertissement | audit de sécurité restreint coûteux et long, pour un pilote ; Q1 l'a écarté |
| Feuilles de calcul en CSV (D7 tel quel) | texte simple, pas d'archive | perd toutes les feuilles sauf la première (non vérifié), et la structure ; Q3 l'a écarté |
| Feuilles de calcul en PDF | une seule forme de lecture | tableaux coupés en pages, OCR inutile, qualité moindre |
| Lien rendu par le serveur (`webViewLink`) | lien exact fourni par Drive | adresse venue d'un tiers affichée telle quelle : contraire à la règle du texte brut |
| Pas de lien, copie téléchargeable gardée par Forge | aucune exception à la règle | garder une copie est contraire à Q9 et étend la surface de fuite |
| Connexion par (utilisateur, organisation) avec `organization_id` | constitution X appliquée à la lettre | deux autorisations Google ou des copies du même secret ; contraire à FR-7 |
| Table personnelle sans RLS (comme `sessions`), filtre dans le code | simple | une seule barrière ; un bogue suffirait à vérifier avec le jeton d'un autre (constitution XI) |
| `google-api-python-client` + `google-auth` | client officiel, découverte automatique | synchrone, `httplib2`, plusieurs dépendances, simulation de test plus lourde |
| `aiogoogle`, `Authlib` | asynchrones | dépendance de plus pour une dizaine d'appels REST ; `Authlib` déjà écarté par l'ADR-0003 |

## Conséquences

- **Plus facile** : aucune nouvelle bibliothèque (seuls `cryptography` et `tzdata`, déjà installés, deviennent directs) ; tous les tests tournent sans réseau avec le faux Google étendu et un faux Drive ; la lecture des exports réutilise la chaîne de la 004 ; une copie de la base seule ne donne aucun jeton.
- **Plus difficile** : chaque utilisateur renouvelle sa connexion Drive chaque semaine pendant le pilote, et voit l'avertissement « application non vérifiée » ; 100 testeurs au plus, déclarés à la main par l'utilisateur dans la console Google ; une troisième catégorie de tables à expliquer et à tester ; le client REST est maintenu par le projet.
- **À surveiller** :
  - les faits Google non vérifiés en ligne (scope restreint, champ `scope` et jeton de rafraîchissement de la réponse, révocation, paramètres de Drive v3, types d'export, XLSX avec toutes les feuilles, adresse `open?id=`) : chacun mène à un refus par défaut s'il est faux, **sauf un** (revue du 25 décembre 2026) : Forge suppose que voir la fiche d'un fichier veut dire pouvoir en lire le contenu. Si c'est faux, un passage pourrait être montré à une personne qui ne peut pas ouvrir le fichier : ce cas est à essayer avant tout usage avec de vrais documents. Le test live AC-74 les confirme ; un fait infirmé qui touche une décision de la spec rouvre cet ADR ;
  - la règle des 7 jours (G1) et le plafond de 100 (G2) peuvent changer chez Google : à revérifier avant la revue de la 006 et avant toute ouverture ;
  - la rotation de la clé de chiffrement (`MultiFernet`) et le passage à un service de clés : 010 ;
  - la vérification de l'application par Google avant toute ouverture externe : 010.
