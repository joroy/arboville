# infoarbo

- Respecte `.editorconfig`, notamment l’indentation de quatre espaces,
  l’encodage UTF-8 et les fins de ligne LF.
- Écris les requêtes pour DuckDB et conserve les noms de colonnes des CSV
  exportés, sauf si la tâche demande de les modifier.
- Pour vérifier le schéma du CSV local, utilise `just list-champs`.
  Pour vérifier une requête modifiée, lance la recette correspondante.
- Suis les règles de sélection des captures et de calcul des indicateurs
  décrites dans le `README.md`.
- Pour `just ingest`, utilise `data/infoarbo.duckdb`. Dans `captures`,
  enregistre le chemin du fichier, son horodatage UTC, son SHA-256 et le
  nombre de lignes importées. Dans `inventaire`, conserve les colonnes
  municipales et rattache les lignes au contenu par son SHA-256.
- Vérifie l’empreinte et le schéma du CSV avant son import. Enregistre la
  capture et ses données dans une même transaction. Utilise le chemin de
  l’archive pour reconnaître une capture déjà importée et le SHA-256 pour
  reconnaître un contenu déjà chargé.
- Compte les lignes pour les effectifs. `EMP_NO` et la paire
  `(ARROND, EMP_NO)` comportent des doublons dans le CSV local.
- Pour valider l’ingestion, utilise une base de vérification et deux
  archives ayant le même SHA-256 et des dates différentes. Vérifie que
  deux captures sont enregistrées pour un seul jeu de lignes, qu’une
  deuxième exécution laisse les résultats identiques et qu’un fichier
  invalide ne laisse aucun import partiel.
