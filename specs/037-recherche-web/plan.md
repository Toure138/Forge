---
spec: "037"
status: planned
created: 2026-12-30
---

# Plan 037 — Recherche web

Décision d'architecture : [ADR-0029](../../docs/adr/0029-web-sorties-montrees-pages-choisies-par-le-code.md).

## Le moteur

Prix et règles lus le 30 décembre 2026 sur les pages officielles.

| Moteur | Prix | Ce qu'il garde | Avis |
|---|---|---|---|
| **Brave Search API** | 5 $ pour 1 000 recherches ; 5 $ offerts par mois | recherches 90 jours, zéro avec le contrat Entreprise | **retenu** : index à lui, appel en POST |
| Tavily | 0,008 $ par recherche ; 1 000 offertes par mois | peut transmettre à d'autres index | plus cher, moins clair |
| Google Custom Search | — | — | s'arrête le 1er janvier 2027 |

Sources : [prix de Brave](https://api-dashboard.search.brave.com/documentation/pricing), [conditions](https://api-dashboard.search.brave.com/documentation/resources/terms-of-service), [vie privée](https://api-dashboard.search.brave.com/privacy-policy), [crédits de Tavily](https://docs.tavily.com/documentation/api-credits.md), [vie privée de Tavily](https://www.tavily.com/privacy).

Les conditions de Brave interdisent de garder ses résultats : Forge ne garde que ce qu'il a lu lui-même sur les pages. Aucun compte n'est créé ; sans `WEB_SEARCH_API_KEY`, le web est « non disponible ».

## Approche

### P1. Paquet `app/web/` : la seule porte vers le web

- `addresses.py` : adresse HTTPS, port 443, sans identifiant, sans IP littérale, 2 048 caractères au plus ; site d'une adresse ; adresses écrites dans la demande de la personne.
- `fetch.py` : `Fetcher.page(url)`. Résolution puis vérification **de toutes** les adresses (`tool_servers.network.is_public`), connexion à l'adresse vérifiée, SNI et `Host` d'origine. `GET` sans cookie ni `Referer`, agent « Forge ». Trois redirections au plus, dans le même site (avec ou sans `www.`), chacune revérifiée. `text/html` ou `text/plain` ; 2 Mo ; 15 secondes. `robots.txt` lu une fois par site : absent, permis ; injoignable, refusé.
- `page.py` : du HTML au texte avec `lxml` (déjà présent, déclaré). Sans script, style, formulaire, menu, ni texte marqué caché (`hidden`, `aria-hidden`, `display:none`, `visibility:hidden`, taille ou opacité nulle, hors de l'écran), ni caractère invisible. 60 000 caractères ; passages de 1 200 au plus.
- `engine.py` : protocole `Engine`, adaptateur Brave (POST, en-tête `X-Subscription-Token`, 10 résultats). 0,005 $ par recherche. Rend des `Link` : adresse, titre, site, date. L'extrait du moteur n'est pas gardé.
- `session.py` : `WebSession`, une par exécution. Elle seule appelle `engine` et `fetch`. Elle vérifie avant chaque appel : réglage, permission et sites **du moment**, compteurs (10 recherches, 15 pages), adresse **connue** (rendue par le moteur ici, ou écrite par la personne). Elle paie, tient les pages en mémoire et la liste de ce qui est parti.
- Les erreurs portent un mot d'une liste fermée, jamais une adresse. Le journal de `httpx` est déjà au niveau WARNING.

### P2. Deux capacités

| | `web_search` | `web_read` |
|---|---|---|
| Reçoit | rien | des liens |
| Donne | `links` | `pages` |
| Consigne | les mots exacts, 300 caractères | ce qu'on y cherche |
| Réglage | — | nombre de pages ; ou adresses de la personne, par numéro (`a1`) |
| Permission | `web:use` | `web:use` |
| Fait sortir | oui | oui |

- `read` et `write` acceptent aussi `pages`. `table` ne les accepte pas : genre à part.
- `web_read` prend les liens à tour de rôle entre les recherches, dans l'ordre du moteur, et passe au suivant si une page ne se lit pas. Les pages comptent parmi les 20 documents et les 15 pages.
- Le plan n'offre ces capacités que si le web est utilisable : clé, réglage, permission. Sinon la consigne dit, comme avant, que Forge ne cherche pas sur le web.
- Un plan peut n'avoir que du web : l'offre accepte alors zéro base.

### P3. Des pages servies comme des documents

`WebAccess` implémente `SourceAccess` : les pages viennent de la session, le reste de `DocumentAccess`. Base réservée `WEB_BASE`, niveau « public », donc étiquette `public`. `read`, `write`, la vérification des citations et des nombres ne changent pas.

Les consignes (`mission-prepare-v5`, `mission-read-v3`, `mission-write-v5`) reçoivent l'origine de chaque texte, **écrite par le code** : `<document origin="web" site=… read="2026-12-30">` ou `origin="organization" added=…`. Règle : dire d'où vient chaque fait, et en cas de contradiction montrer les deux avec leurs dates.

### P4. Ce qui sort : une seule porte, `Clearing`

Avant tout envoi, la tâche demande l'accord pour des textes exacts : les mots, ou les adresses.

1. Étiquette : la plus stricte de ce que la tâche reçoit ; pour une tâche ajoutée par une révision, aussi celle de **tous** les résultats obtenus et de toutes les bases du plan.
2. `public` : part. `private_confidential` : `SendingNotAgreed`, sans question.
3. `private_standard` : événement SSE `sending` avec le texte exact, puis attente. La colonne `missions.sending` ne reçoit que `{id, decision, words}` ; l'exécution la relit chaque seconde et l'efface. 10 minutes au plus, sans dépasser la moitié du temps restant. Refus ou silence : la tâche échoue avec la cause `no_web`, la Mission continue et le dit. Les mots peuvent être corrigés, pas les adresses.

`POST /missions/{id}/sending {sending_id, decision, words?}` : 409 `sending_not_pending` si ce n'est plus la question posée.

Les tâches web du plan passent avant ses recherches de documents : rien de privé n'est lu avant. `may_send` refuse toujours une capacité qui sortirait sans demander (`SHOWN_FIRST`).

### P5. Coût

`web_search` coûte 0,005 $ dans l'offre. L'exécution le prend sur le compte prépayé (`Meter.pay`), avant l'envoi ; rendu si le moteur refuse, gardé dans le doute. Au plus 0,05 $ par demande.

### P6. Garder et montrer

- `missions.web` (JSON) : recherches parties, sites lus, nombre de refus, et pour chaque source web citée : numéro, site, titre, adresse, date de lecture, extrait.
- Les citations du message ne contiennent que des documents : son format ne change pas. Le résultat est masqué, web compris, si un document lu n'est plus accessible.
- `MissionFinal` et `ShownPastAnswer` reçoivent `web`. Les fichiers de la 036 listent les sources web à part.

### P7. Organisation, droits, journal

- Migration **0032** : `organizations.web_enabled` (faux), `web_only_listed` (faux), `web_sites text[]` (200 au plus, sans table à part : effacée avec l'organisation, déjà protégée par ses règles) ; `missions.web`, `missions.sending` (seulement pendant l'exécution, tenu par la base) ; droits par colonne ; fiche de support.
- `web:use` : Propriétaire, Admin, Membre. `web:manage` : Propriétaire, Admin.
- `GET` et `PUT /organization/web` : `enabled`, `only_listed`, `sites`, `available`.
- `agent.run` : `web_searches`, `web_pages`, `web_agreements`, `web_refused`, coût compris dans le total. `organization.web_changed` : `enabled`, `only_listed`, `added`, `removed`. Jamais un mot, une adresse ni un site.

### P8. Écran

- Réglages : section « Web » (interrupteur, liste, « interdits » ou « seuls permis »). Une ligne dit que Brave garde les recherches 90 jours.
- Plan : « Recherche envoyée : « … » » mot pour mot ; adresses pour une page.
- Pendant : carte d'accord (texte exact, corriger, envoyer, ne pas envoyer), annoncée, au clavier.
- Résultat et historique : sources « Web » dans le même panneau, extrait, adresse ouverte après confirmation (025) ; « Envoyé sur le web », à la demande.

## Conformité à la constitution

| Principe | Réponse |
|---|---|
| III (secrets) | clé dans `.env`, `SecretStr`, jamais dans une réponse ; test avec clé témoin |
| X, XI (isolation) | sites sur la ligne de l'organisation ; colonnes de `missions` sous le RLS de la personne |
| XII (injection, sortie) | P1, P4 : adresse connue, texte montré, rien décidé par une page |

## Écarts proposés à la spec

| Point | Écart | Raison |
|---|---|---|
| FR-1 | l'extrait du moteur n'est ni gardé ni donné au modèle | conditions du moteur ; on ne cite que ce qui a été lu |
| FR-7 | l'accord vit 10 minutes, pas 24 heures | une Mission s'arrête quand la personne quitte l'écran (033) |
| FR-17, AC-12 | les recherches et les sites restent aussi avec le résultat, pour son auteur | sinon FR-9 est impossible |

## Tests par critère

| AC | Test |
|---|---|
| 1, 4, 7, 9 | `tests/agents/test_mission_web.py`, `tests/api/test_mission_web.py` |
| 2, 6 | `tests/web/test_session.py` (SECURITY) |
| 3 | `tests/web/test_fetch.py` (SECURITY) |
| 5, 8 | `tests/agents/test_mission_sending.py`, `tests/api/test_mission_sending.py` (SECURITY) |
| 8 | `tests/web/test_page.py` |
| 10, 11 | `tests/api/test_web_setting.py` (SECURITY) |
| 11, 12 | `tests/api/test_web_logs.py` (SECURITY) |
| 13 | tests des composants, parcours au clavier |

## Risques

| Risque | Réponse |
|---|---|
| Beaucoup de sites refusent les robots | la page suivante est prise ; le résultat dit ce qui manque |
| Une page écrite par script est vide | passée, comme illisible |
| Le format de Brave change | lecture tolérante, erreur fermée ; essai réel avec l'accord de l'utilisateur |
