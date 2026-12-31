# Plan 048

Aucune dépendance nouvelle. Décision : [ADR-0038](../../docs/adr/0038-calculer-pour-une-question.md). L'agent `rag` n'a toujours aucun outil : le modèle remplit une fiche (`Recipe`), Forge la contrôle et calcule.

## Données (migration 0042, réversible)

- `conversation_messages.calculations jsonb NOT NULL DEFAULT '[]'` : ce qui refait chaque calcul (`KeptCalculation`), jamais une ligne du fichier. CHECK : liste de 8 au plus, 200 000 octets, et vide pour une question. Droits inchangés (INSERT de la table, RLS par personne).
- `TableSource.knowledge_base_id` facultatif : absent pour un fichier joint.

## Serveur

- `services/attached_tables.py` : `AttachedOriginals`, l'accès aux originaux d'une discussion par le même filtre que ses extraits. `Calculations` ne demande plus que `original()` (protocole `Originals`).
- `calculation/process.py` : `kind="left_out"`, les lignes d'origine d'aucun résultat.
- `agents/rag/calculating.py` : fiche, consigne, deux essais ; le bloc `<calculations>` donné à la réponse ; renvois `[C1]` contrôlés par les fonctions de la 035. Le graphe gagne un nœud `calculate` entre `retrieve` et `generate`, seulement avec un tableau joint.
- Événement `final`, réponse d'`invoke` et historique : `calculations` et `doubtful_numbers`.
- `GET /conversations/{id}/messages/{mid}/calculations/{n}`, `…/rows/{row}`, `…/left-out` : `conversations:manage_own` et auteur.
- `POST /photo-readings` : `attachments:add` ; corps brut, niveau obligatoire. le processus isolé de la 047 réduit l'image à 1 568 px et la réécrit en JPEG sans métadonnées ; un appel, fiche `RecordTable` ; rien n'est gardé. `GET /photo-readings/offer?level=` : modèle et coût maximum.
- Catalogue : capacité `vision`.

## Interface

- `Calculations` et `CalculationView` reçoivent leur source (mission ou réponse). « Lignes non comptées » sous les opérations.
- `PhotoTable` : la photo, le tableau, les cases à vérifier, puis « Utiliser ce tableau ».

## Conformité constitution

II et III (modèle factice), V, VI (`lib/api.ts`), VII, X et XI (test de fuite), XII (cellules et photo délimitées, échappées), XIII (dépenses par le compte habituel).
