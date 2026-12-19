# Conventions du dépôt

## Périmètre

Ces consignes s’appliquent à l’ensemble du dépôt.

- Avant de modifier un projet, lis son `AGENTS.md`.
- Limite les changements aux projets concernés par la demande.

## Conventions de modification

- Reprends le style du fichier modifié et garde le diff centré sur la tâche.
- Pour les libellés destinés au public, reprends le vocabulaire du
  `README.md` du projet concerné.
- Rends idempotentes les opérations qui doivent pouvoir être relancées.
  Rejouer la même opération doit laisser le même résultat sans créer de
  doublon. Distingue une relance d’une action qui crée volontairement un
  nouveau résultat.

## Conventions de programmation
- Préconise une approche Restful pour les routes/urls de l'application

## Tests
- Les tests doivent être écrit avec pytest, utiliser paramétrisations avec pytest.mark.parametrize si possible
