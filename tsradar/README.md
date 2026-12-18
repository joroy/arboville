# TSRadar

## Contexte

TSRadar vise à repérer, dans les communications radio de la Ville de Montréal, les renseignements utiles aux équipes d’élagage. Le projet prévoit d’utiliser une ou deux clés USB RTL-SDR et un logiciel de réception, comme SDRTrunk ou DSDPlus, pour écouter les communications ou enregistrer des captures audio sur disque.

La première version traite des enregistrements terminés. Pour l’essayer, utilise des captures de test ou des communications que tu es autorisé à enregistrer et à traiter.

## Objectifs

- Collecter les communications radio selon des sources, des filtres et des plages horaires choisis.
- Transcrire les enregistrements et retrouver les passages pertinents avec une recherche plein texte.
- Activer ou désactiver la surveillance de mots clés selon des plages horaires et signaler les correspondances.
- Permettre le téléversement de captures autorisées vers Broadcastify Calls.

## Fonctionnalités prévues

### Capture et transcription

- **Disponible** — Importer un WAV, un MP3 ou un M4A avec une source et l’horodatage de début de la capture. Transcrire l’audio sur le processeur avec Faster Whisper ou importer une transcription UTF-8 existante. SDRTrunk peut enregistrer l’audio par alias en MP3 ou en WAV. [Enregistrement dans SDRTrunk](https://github.com/DSheirer/sdrtrunk/wiki/How-To-Guides#how-to-record-audio) · [Faster Whisper](https://github.com/SYSTRAN/faster-whisper)
- **À développer** — Importer automatiquement les fichiers terminés produits par le logiciel de réception, récupérer leur horodatage et leur source, puis appliquer les filtres de collecte et les plages horaires. Choisir et valider la configuration des clés RTL-SDR avec un jeu de captures autorisé.

### Recherche et surveillance

- **Disponible** — Rechercher les transcriptions avec SQLite FTS5, filtrer par source et par date, puis écouter l’enregistrement depuis sa fiche. [SQLite FTS5](https://www.sqlite.org/fts5.html)
- **Disponible** — Gérer des règles de surveillance et consulter les correspondances dans le journal des notifications. Une règle porte sur un mot clé ou une expression, avec une plage horaire quotidienne.
- **À développer** — Ajouter un canal de notification externe et la surveillance en continu à mesure que le récepteur termine ses enregistrements.

### Broadcastify Calls

- **À intégrer** — Valider le téléversement des captures autorisées depuis le logiciel de réception. SDRTrunk prend en charge Broadcastify Calls. Le service exige un nœud approuvé avec un identifiant de système et une clé d’API. [Configuration de Broadcastify Calls](https://support.broadcastify.com/hc/en-us/articles/18460923286683-Setup-and-Configuration-of-Broadcastify-Calls)

## Utilisation

### Installation

Depuis `tsradar/`, avec `just` et Python 3.11 ou plus récent, lance cette commande.

```sh
just deps
```

Sur Ubuntu, installe le paquet `python3-venv` si le module `venv` manque. L’installation utilise une version de SQLite avec FTS5 et télécharge les dépendances déclarées dans [pyproject.toml](pyproject.toml). `just deps` peut être relancée. Elle prépare `venv/` et installe Flask, pytest, Ruff et la commande `tsradar`.

Pour transcrire les enregistrements, lance aussi `just deps-audio`. Le modèle multilingue `base` de Faster Whisper est téléchargé à la première utilisation. Une fois le modèle disponible, la transcription s’exécute localement. Pour utiliser un modèle déjà installé, passe son chemin avec `--modele`. [Chargement des modèles Faster Whisper](https://github.com/SYSTRAN/faster-whisper#model-conversion)

### Backend

```sh
just init
just importer "/chemin/vers/capture.wav" --source "Élagage" --date "2026-12-18T09:15:00-05:00"
```

`just init` prépare `data/tsradar.sqlite3`. Les recettes d’import et d’aperçu la créent aussi au besoin. Pour utiliser une autre base, définis `TSRADAR_BASE` avant de lancer une recette ou passe `--base` avant la sous-commande de `venv/bin/tsradar`.

`just importer` utilise le français par défaut. Passe `--langue en` pour l’anglais ou `--langue auto` pour détecter la langue. Pour utiliser un fichier texte déjà préparé, ajoute `--transcription "/chemin/vers/capture.txt"`. Ce parcours fonctionne après `just deps`.

La base conserve l’audio, son empreinte SHA-256, la source, l’heure UTC et la transcription. Relancer le même import avec la même source, le même instant et le même audio renvoie l’identifiant existant. Un autre instant ou une autre source crée une nouvelle capture. Le contenu audio identique est stocké une seule fois. La base locale contient les enregistrements et les transcriptions à conserver.

### Aperçu web

```sh
just site
```

Ouvre `http://127.0.0.1:5001/` sur la machine qui héberge l’aperçu. Pour changer le port, lance par exemple `just site 8080`.

Dans **Captures**, une recherche comme `branche chene` retrouve les transcriptions qui contiennent les deux mots, quels que soient leur casse, leurs accents et leur ordre. Le filtre de dates inclut les deux jours saisis selon le calendrier de Montréal. Ouvre une fiche pour lire la transcription et écouter l’audio.

Dans **Surveillance**, ajoute un mot clé ou une expression. Une expression comme `branche cassée` exige les deux mots consécutifs. La plage utilise l’heure de Montréal, avec le début inclus et la fin exclue. Une plage de 22 h à 6 h traverse minuit, et deux heures identiques couvrent la journée entière. Les boutons **Activer** et **Désactiver** s’appliquent aux futurs imports.

Dans **Notifications**, les 50 dernières correspondances donnent accès aux captures. À l’import, une règle active produit une seule notification si l’heure de début de la capture est dans sa plage et si la transcription contient l’expression. La relance d’un import conserve les notifications déjà enregistrées.

| Méthode et route | Résultat |
|---|---|
| `GET /captures` | Recherche et filtres |
| `GET /captures/<id>` | Fiche de la capture |
| `GET /captures/<id>/audio` | Enregistrement audio |
| `GET /regles` · `POST /regles` | Consultation et ajout des règles |
| `POST /regles/<id>` | Activation ou désactivation d’une règle |
| `GET /notifications` | Journal des notifications |

### Tests

Lance `just lint` pour vérifier le code Python et les tests avec Ruff. [Documentation de Ruff](https://docs.astral.sh/ruff/linter/)

Après `just deps`, lance `just test` depuis `tsradar/`. La suite pytest utilise des fichiers audio synthétiques, une base temporaire et un moteur de transcription simulé. Elle vérifie l’import, les relances, les plages de surveillance, la recherche et les routes Flask. Après `just deps-audio`, elle vérifie aussi le décodeur audio de Faster Whisper. Tous ces tests s’exécutent hors ligne.