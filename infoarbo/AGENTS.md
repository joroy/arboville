# InfoArbo

## Périmètre

Ces consignes s’appliquent aux changements dans `infoarbo/`.

## Repères dans le projet

- `README.md` définit les fonctionnalités attendues. Suis ses règles de
  sélection des captures et de calcul des indicateurs.
- `justfile` regroupe les commandes de capture et d’ingestion.
- `ingest.sql` importe les captures. `schema.sql` définit les tables et
  les vues.

## Conventions de modification

- Respecte `.editorconfig`, notamment l’indentation de quatre espaces,
  l’encodage UTF-8 et les fins de ligne LF.
- Écris les requêtes pour DuckDB et conserve les noms de colonnes des CSV
  exportés, sauf si la tâche demande de les modifier.

## Contraintes à préserver

- Dans `captures`, enregistre le chemin du fichier, son horodatage UTC,
  son SHA-256 et le nombre de lignes importées. Dans `inventaire`,
  conserve les colonnes municipales et rattache les lignes au contenu par
  son SHA-256.
- Vérifie l’empreinte et le schéma du CSV avant son import. Enregistre la
  capture et ses données dans une même transaction. Utilise le chemin de
  l’archive pour reconnaître une capture déjà importée et le SHA-256 pour
  reconnaître un contenu déjà chargé.
- Compte les lignes pour les effectifs. `EMP_NO` et la paire
  `(ARROND, EMP_NO)` comportent des doublons dans le CSV local.

## Commandes de travail

Exécute les commandes suivantes depuis `infoarbo/`.

- `just --list` affiche les recettes disponibles.
- `just list-champs` vérifie le schéma du CSV local.
- `just ingest` importe les captures dans `data/infoarbo.duckdb`.
- `just ingest /chemin/verification.duckdb` importe les captures dans
  une base de vérification.

## Validation

- Après une modification SQL, exécute la recette correspondante et
  vérifie ses résultats.
- Après une modification de l’ingestion, utilise une base de
  vérification et deux archives de dates différentes ayant le même
  SHA-256. Vérifie que deux captures sont enregistrées pour un seul jeu
  de lignes.
- Relance l’ingestion et vérifie que les résultats restent identiques.
  Vérifie aussi qu’une archive invalide ne laisse aucun import partiel.

## Tests

- Pour chaque fonctionnalités écrit une suite de tests correspondantes
- Tous les tests doivent passer lors du commit d'une modification
- Depuis `infoarbo/`, lance `just test` avant de créer un commit.
