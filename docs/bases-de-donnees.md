# Brancher une base PostgreSQL ou Supabase

Forge lit une base sans jamais y écrire (spec 052, [ADR-0041](adr/0041-lire-une-base-sans-sql-libre.md)). Il faut trois gestes.

## 1. L'exploitant permet l'adresse

Dans `.env`, puis redémarrer l'API :

```
DATA_SOURCE_HOSTS=["db.exemple.com:5432"]
DATA_SOURCE_PRIVATE_HOSTS=["localhost:5432"]
```

La seconde liste est pour une adresse privée ou la machine elle-même. La liaison est chiffrée et le certificat vérifié ; seule la machine elle-même en est dispensée. `DRIVE_TOKEN_ENCRYPTION_KEY` doit exister : elle sert à chiffrer le mot de passe.

## 2. L'administrateur de la base crée un rôle

À exécuter dans la base, avec un compte qui en a le droit. Remplacer le mot de passe et les noms.

```sql
CREATE ROLE forge_lecture LOGIN PASSWORD '…'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA public TO forge_lecture;
GRANT SELECT ON public.ventes TO forge_lecture;
```

Forge refuse un rôle qui peut écrire dans une table ou qui a un privilège d'administration. Une vue est souvent le meilleur choix : elle ne montre que les colonnes utiles.

### Des lignes selon la personne

Forge transmet l'adresse de la personne qui lit, dans `forge.user_email` :

```sql
ALTER TABLE public.ventes ENABLE ROW LEVEL SECURITY;
CREATE POLICY forge_ses_ventes ON public.ventes FOR SELECT TO forge_lecture
  USING (vendeur_email = current_setting('forge.user_email', true));
```

Une vue applique les droits de son propriétaire, sauf avec `WITH (security_invoker = true)` (PostgreSQL 15 et suivants). L'écran « Bases de données » dit quelles tables la base filtre.

### Supabase

- Même rôle, créé dans l'éditeur SQL du projet. Ne jamais donner `postgres`, ni une clé `service_role`.
- Adresse : celle du « Session pooler » (port 5432), dont l'utilisateur s'écrit `forge_lecture.<référence du projet>`, ou l'adresse directe.
- Certificat : à télécharger dans les réglages de la base du projet, puis à coller dans le formulaire.
- Les règles écrites avec `auth.jwt() ->> 'email'` fonctionnent si elles visent `forge_lecture` et si ce rôle a `USAGE` sur le schéma `auth`. Celles qui utilisent `auth.uid()` ne montrent rien : Forge ne connaît pas cet identifiant.
- Le serveur MCP de Supabase agit avec les droits du développeur. Sa documentation demande de ne pas le donner aux utilisateurs finaux : Forge ne l'utilise pas.

## 3. L'administrateur de l'organisation branche la base

« Réglages », « Bases de données », « Ajouter une base ». L'adresse donnée par le fournisseur (`postgresql://…`) se colle telle quelle dans le premier champ : Forge en remplit l'hôte, le port, la base, l'utilisateur et le mot de passe. Forge s'y connecte avant d'enregistrer. Ensuite, choisir les tables, leurs colonnes, et à qui elles sont ouvertes.

## Ce que Forge refuse

| Message | Cause |
|---|---|
| Adresse non permise | Absente des deux listes, ou privée sans être dans la seconde |
| Certificat refusé | Autorité inconnue : coller le certificat du serveur |
| Ce rôle peut écrire | Un droit d'écriture, même sur une seule table. `REVOKE` le retire |
| Ce rôle a trop de droits | Superutilisateur, `BYPASSRLS`, création de rôles ou de bases, ou membre d'un tel rôle |
| Trop de lignes | Plus de 20 000 : filtrer, ou résumer |
