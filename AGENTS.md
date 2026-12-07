# Conventions du dépôt

- Avant de modifier un projet, lis son `AGENTS.md`.
- Limite les changements aux projets concernés par la demande.
- Reprends le style du fichier modifié et garde le diff centré sur la tâche.
- Ajoute les commandes réutilisables au `justfile` du projet concerné.
- Pour valider un changement, exécute la recette pertinente depuis le
  dossier du projet. Consulte `just --list` pour voir les recettes disponibles.
- Indique les vérifications effectuées et les éventuels blocages.
