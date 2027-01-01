# Revue de la spec 061 : un assistant calcule sur les tableaux de sa base, et se présente

**Verdict : terminée : `check.ps1` complet et vert le 2027-01-01.** Relecture du 2027-01-01.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `test_base_calculations.py` : 41 lignes, 40 comptées, lignes ouvertes | Prouvé avec un faux modèle |
| AC-2 | `test_a_total_that_cannot_be_made_is_said` | Prouvé : avertissement affiché, consigne de ne donner aucun total |
| AC-3 | `test_texts_alone_cost_nothing_more` | Prouvé |
| AC-4 | `test_base_calculation_rights.py` : base perdue, fichier changé, collègue, autre organisation, autre base, fichier Drive caché | Prouvé |
| AC-5, AC-6 | `test_about_agent.py` | Prouvé avec un faux modèle |

## Essai réel du 2027-01-01

Claude Haiku 5.5, données inventées, 41 lignes dont une annulée : total exact (40 780 pour 40 versements, 40 clients), calcul ouvert, présentation sans révéler ses consignes, « préavis d'un agent commercial » toujours compris (`tests/live/test_base_calculation_live.py`).

Trois phrases fausses, corrigées : « aucune ligne n'a été écartée », alors que la question écartait la ligne annulée ; « je ne peux pas vérifier ce total » ; « sur les 5 lignes », celles de l'extrait, pour un calcul sur 40. Le modèle reçoit maintenant le nombre de lignes de chaque opération, et les lignes illisibles seulement s'il y en a. Une consigne seule n'avait pas suffi.

## Vérification complète du 2027-01-01

La première était rouge. Les contrôles des campagnes d'évaluation ignoraient l'appel qui choisit un calcul, et le téléchargement d'un tableur Drive : celui-ci n'est admis que pour qui peut ouvrir le fichier à l'instant, avec son compte (`test_a_sheet_is_downloaded_only_by_who_may_open_it`). L'annonce et le plafond des campagnes comptent ces appels.

Corrigés au passage : le coût maximal affiché oubliait le calcul d'une seconde recherche ; un tableau illisible privait une question ordinaire de sa seconde recherche.

## Second essai réel du 2027-01-01

Dans une fenêtre, les conversations étaient justes, mais une mission comptait un versement annulé dans le « total payé » (130 780 au lieu de 40 780), et le disait complet. La consigne qui écarte ces lignes n'existait que pour les conversations : elle vaut aussi pour les missions, sauf si la demande veut toutes les lignes. Dix-neuf missions rejouées ensuite avec Claude Haiku 5.5 : dix-neuf totaux justes.

Une mission juste se disait parfois incomplète : son plan s'imposait une vérification (« égal à la somme de tous les versements »), ou l'avis doutait d'un nombre déjà contrôlé. Les deux consignes sont corrigées. Après cela, deux résumés sur sept se disaient encore incomplets : l'erreur reste du côté prudent.

## Tous les écrans, en vrai, le 2027-01-01

Une fenêtre visible, Claude Haiku 5.5, des données inventées, la vraie lecture des fichiers ; la recherche par le sens était simulée. Les défauts trouvés, corrigés :

- une remarque donnait une fausse raison d'écarter une ligne (« non marquée Payé ») ;
- 3 955 lignes lisibles d'un fichier public étaient dites illisibles : le zéro de « 0,2447… » comptait parmi les 15 chiffres ;
- une mission juste se disait incomplète quand elle écrivait un petit calcul (« 80 000 × 12 = 960 000 »). Une opération juste, écrite en entier, entre deux nombres des documents, est maintenant admise ;
- une question claire seule était parfois rattachée au sujet d'avant, et rendait 0. Après correction de la consigne : 100 reformulations justes sur 100 ;
- le journal d'activité nommait des agents internes ;
- un nombre (« 61 800 ») pouvait être coupé entre deux lignes ;
- après « Bonjour », Forge reniait ses totaux précédents, pourtant justes ; et il doutait d'un calcul quand la ligne n'était pas dans l'extrait qu'il voyait ;
- le choix automatique du mode n'aboutissait presque jamais : voir la revue de la spec 038 ;
- « 6 mois » était dit faux quand le contrat écrivait « six mois » ;
- le plan d'une comparaison de deux contrats ajoutait trois étapes inutiles (un tableau et deux calculs) pour une multiplication que la rédaction écrit elle-même : trois tâches au lieu de six ;
- une mission corrigée par Forge se disait incomplète, sans raison, et ses documents « lus en partie » : les sources du premier texte, redonné pour la correction, effaçaient la lecture entière (`test_a_text_taken_up_does_not_say_how_a_document_was_read`) ;
- une question qui demande deux choses (« le total, et qui n'a pas payé ? ») ne recevait qu'un des deux calculs. Chaque résultat demandé, trois au plus, a maintenant son calcul, cité et ouvrable (`test_two_things_asked_give_two_results`) ;
- **une vente annulée était parfois comptée** quand aucune ligne annulée n'apparaissait dans les cinq premières : 45 choix justes sur 84, puis 78 sur 84 après correction de la consigne. Les autres cas demandaient aussi les impayés, et gardaient toutes les lignes dans le total ;
- un fichier joint attendait « Standard » ou « Confidentiel » sans le dire, et « Envoyer » restait gris. Trois mots le disent ;
- sur téléphone, « Propriétaire » était coupé dans la liste des membres ;
- « fais-en un assistant » repartait de zéro. Quand la phrase renvoie à ce qui précède, la demande d'avant et ses bases sont reprises, jamais la réponse (`test_make_one_of_what_was_just_asked`) ;
- pendant la création d'un assistant, la base de la discussion d'avant s'affichait sans raison, et les choix étaient mal alignés ;
- la personne qui gère une base ne pouvait ni la renommer ni la supprimer depuis son écran, alors que la spec 004 (FR-3) l'exige ;
- le journal nommait encore l'agent interne « guide » ;
- « le coût sur un an du contrat Alpha » faisait un calcul sur un tableau de dépenses sans rapport, et rendait 0. Un calcul n'est plus fait quand les tableaux ne contiennent pas ce qui est demandé : 119 choix justes sur 120, et 113 sur 120 quand l'exemple ne montre aucune ligne annulée ;
- « fais-en un assistant » partait parfois en « Mission », et « fais-en un document Word » en question. Une demande d'assistant ouvre toujours la création ; une demande de fichier, même floue, va à « Mission » : 60 sur 60 (règles `choice-v5`).

## Limites connues

- Reconnaître un calcul ou une question sur l'assistant dépend du modèle.
- Un Google Sheets d'une base n'a pas de test propre ici : son ouverture est celle des Missions (`DocumentAccess`), déjà testée.
- Une question sans calcul, posée à une base qui contient un tableau trouvé, coûte un petit appel de plus.
- La présentation vaut pour les assistants configurés, pas pour « Documents » ni « Forge ». Relue dans l'historique, elle porte la mention « Sans source ».
