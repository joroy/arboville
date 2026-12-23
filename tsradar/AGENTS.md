# TSRadar

## Périmètre

Ces consignes s’appliquent aux changements dans `tsradar/`.

## Repères dans le projet

- `README.md` décrit les objectifs, les fonctionnalités disponibles et les
  parcours d’utilisation.
- `justfile` regroupe les opérations. `pyproject.toml` déclare les dépendances
  et la commande `tsradar`.
- `deps.sh` installe les dépendances Python et vérifie l’empreinte SHA-256
  de la distribution SDRTrunk avant de l’extraire dans `data/outils/`.
- `tsradar/cli.py` expose l’initialisation, l’import et l’aperçu local.
  `captures.py` lit et transcrit un enregistrement.
- `tsradar/base.py` gère SQLite, la recherche et les règles de surveillance.
  `schema.sql` définit les tables et l’index.
- `sdrtrunk.py` lance le profil SDRTrunk. `surveillance.py` filtre et importe
  ses enregistrements selon les sources du fichier TOML.
- `configuration.py` valide les destinations et les plages de talkgroups.
  `playlist.py` exporte la liste de lecture P25 à partir du même TOML.
- `diffusion.py` livre les notifications par webhook et vérifie les identifiants
  Broadcastify Calls. Le flux audio vers Broadcastify est géré par SDRTrunk.
- `tsradar/web.py` expose les routes Flask. Les textes affichés reprennent
  le vocabulaire du `README.md`. `journal.py` rapproche les événements radio
  et 311 par règle et par heure. Le flux RSS identifie chaque notification
  radio par son identifiant propre.
- `requetes311.py` synchronise les requêtes 311 et rapproche leur date de
  création de l’horodatage des captures. Applique le filtre de dates dans
  la requête au portail et publie chaque lot complet dans une transaction.

## Conventions de modification

- Respecte `.editorconfig`, notamment l’indentation de quatre espaces,
  l’encodage UTF-8 et les fins de ligne LF.
- Vérifie les changements Python avec Ruff en lançant `just lint` depuis
  `tsradar/`.
- Fais transiter les chemins et paramètres par la CLI. Les recettes `just`
  transmettent les arguments avec `"$@"`.
- Une capture est identifiée par sa source, son horodatage UTC et le SHA-256
  de son audio. Une relance conserve l’identifiant et la transcription.
  Deux observations distinctes peuvent partager le même audio.
- Enregistre la capture, son index et ses notifications dans une même
  transaction. Évalue les règles actives à l’import selon l’heure de capture
  à Montréal. Conserve une seule notification par capture et par règle.
- À l’import automatique, utilise l’heure inscrite par SDRTrunk dans le nom
  du fichier. Associe une clé d’idempotence stable aux reprises d’envoi.
- Garde les données locales dans `data/`. Les recettes de test utilisent des
  captures synthétiques.

## Commandes de travail

Exécute les recettes depuis `tsradar/`.

- `just --list` affiche les recettes.
- `just deps` prépare `venv/` et installe le projet, pytest et Ruff.
- `just deps-audio` ajoute le moteur local de transcription.
- `just deps-sdrtrunk` installe SDRTrunk et son Java dans `data/outils/`.
- `just init` initialise la base locale et peut être relancée.
- `just sync` actualise le dernier mois de requêtes 311. Pour utiliser un CSV
  local, indique son chemin avec `just sync --fichier`.
- `just sync-daily` rattrape les jours manqués et relit les deux derniers
  jours déjà couverts. `just installer-sync-systemd` installe la minuterie
  utilisateur et `just list-systemd` affiche les prochaines échéances.
- `just importer` importe un enregistrement terminé. Consulte
  `just importer --help` pour les paramètres.
- `just sdrtrunk` lance SDRTrunk dans son profil TSRadar.
- `just playlist-sdrtrunk` génère une liste de lecture P25 pour les talkgroups
  configurés. Le profil CDN–NDG est dans `collecte.cdn-ndg.toml`.
- `just surveiller` importe les enregistrements stabilisés selon les filtres.
- `just broadcastify-verifier` vérifie les identifiants d’un nœud sans audio.
- `just site` démarre l’aperçu sur toutes les interfaces IPv4, au port 5001,
  avec rechargement du code Python, du schéma SQLite et des gabarits.
- `just lint` exécute Ruff sur le code Python et les tests.
- `just test` exécute la suite pytest hors ligne.

## Tests

- Utilise `pytest.mark.parametrize` pour plusieurs cas d’un même comportement.
- Vérifie les relances, la recherche, les bornes des plages horaires et les
  routes concernées après une modification de ces parcours.
- Simule le moteur audio dans les tests. Garde la base, les enregistrements
  et tout téléchargement de modèle hors de la suite courante.
- Vérifie le script d’installation avec ShellCheck et les unités avec
  `systemd-analyze`.