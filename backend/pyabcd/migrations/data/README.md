# Données de référence (export SQL) — non publiées

Dans le dépôt d'origine, ce dossier contient l'export SQL des tables de
référence (`kind`, `datas`, `indicators`, `inputs`, `metadatas`,
`currentimports`, `usergroup`) et des tables du bâtiment de démonstration,
généré par l'endpoint admin `POST /api/v1/exporttablesql` (avec
`include_ddl=true`).

**Ces fichiers ne sont pas publiés ici** : ils contiennent les méthodes de
calcul réelles. Ils ne sont de toute façon plus rejoués par `migrate` :

- la structure des tables vit dans `0001_initial.py` (`TABLES_METIER`) ;
- les méthodes de calcul de ce dépôt sont des **exemples**, amorcés par les
  migrations `0016` à `0019` (`kind_exemple_*`). L'en-tête de
  `0016_kind_exemple_administrative.py` décrit le format des tables et la
  façon d'écrire une formule pour qu'elle soit calculée par les deux moteurs
  (compilateur SQL et `ExcelCalculator`).

**Ne pas remettre un seed de données métier dans une migration.** Les données
de bâtiments entrent par l'import, où elles sont validées, tracées et
attribuées à un groupe.

## Reprendre un environnement à partir d'un export

1. Exporter depuis l'environnement de référence :
   `POST /api/v1/exporttablesql` avec `{"include_ddl": true}` (droits admin),
   qui renvoie `flyway_migrations.zip` (un fichier par table).
2. Jouer les fichiers à la main (`psql -f`), `kind` avant
   `datas`/`indicators`/`inputs`/`metadatas` (ils portent un `kind_id`). Les
   `INSERT` portent des `id` explicites : ils entrent en conflit avec des
   données déjà présentes.

## Tables volontairement exclues de l'export

| Tables | Raison |
|---|---|
| `auth_*`, `django_*` | Internes Django, créées et gérées par `migrate`. |
| `roles` | Seedée de façon idempotente par `0001_initial.py`. |
| `users`, `profil` | Propres à l'environnement (`orion_id` dépend du realm Keycloak). |
