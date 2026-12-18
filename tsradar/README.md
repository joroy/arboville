# TSRadar

## Contexte

TSRadar vise à repérer, dans les communications radio de la Ville de Montréal, les renseignements utiles aux différents services municipaux. Le projet prévoit d’utiliser une ou deux clés USB RTL-SDR et un logiciel de réception, comme SDRTrunk ou DSDPlus, pour écouter les communications ou enregistrer des captures audio sur disque.

TSRadar traite les enregistrements terminés, sur demande ou en surveillant le dossier de SDRTrunk. Pour l’essayer, utilise des captures de test ou des communications que tu es autorisé à enregistrer et à traiter.

## Objectifs

- Collecter les communications radio selon des sources, des filtres et des plages horaires choisis.
- Transcrire les enregistrements et retrouver les passages pertinents avec une recherche plein texte.
- Activer ou désactiver la surveillance de mots clés selon des plages horaires et signaler les correspondances.
- Permettre le téléversement de captures autorisées vers Broadcastify Calls.

## Fonctionnalités prévues

### Capture et transcription

- **Disponible** — Importer un WAV, un MP3 ou un M4A avec une source et l’horodatage de début de la capture. Transcrire l’audio sur le processeur avec Faster Whisper ou importer une transcription UTF-8 existante. SDRTrunk peut enregistrer l’audio par alias en MP3 ou en WAV. [Enregistrement dans SDRTrunk](https://github.com/DSheirer/sdrtrunk/wiki/How-To-Guides#how-to-record-audio) · [Faster Whisper](https://github.com/SYSTRAN/faster-whisper)
- **Préliminaire** — Démarrer SDRTrunk dans un profil dédié et importer ses captures après un délai de stabilisation. TSRadar lit le préfixe, la destination et l’horodatage du nom de fichier, puis applique les plages de collecte.

### Recherche et surveillance

- **Disponible** — Rechercher les transcriptions avec SQLite FTS5, filtrer par source et par date, puis écouter l’enregistrement depuis sa fiche. [SQLite FTS5](https://www.sqlite.org/fts5.html)
- **Disponible** — Gérer des règles de surveillance et consulter les correspondances dans le journal des notifications. Une règle porte sur un mot clé ou une expression, avec une plage horaire quotidienne.
- **Préliminaire** — Surveiller le dossier en continu et transmettre les nouvelles notifications à un webhook HTTP facultatif, avec reprise après un échec d’envoi.

### Broadcastify Calls

- **Préliminaire** — Vérifier les identifiants d’un nœud Broadcastify Calls avec TSRadar et configurer dans SDRTrunk le téléversement direct des appels autorisés. SDRTrunk dispose des métadonnées radio requises par Broadcastify. [Configuration de Broadcastify Calls](https://support.broadcastify.com/hc/en-us/articles/18460923286683-Setup-and-Configuration-of-Broadcastify-Calls)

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

### SDRTrunk et clés RTL-SDR

Sur Linux, extrais la distribution SDRTrunk 1.1.0 adaptée à ta machine et lance-la depuis `tsradar/`. Indique le chemin de son exécutable ou ajoute son dossier `bin/` au `PATH`. [Distribution SDRTrunk 1.1.0](https://github.com/DSheirer/sdrtrunk/releases/tag/v1.1.0)

```sh
export TSRADAR_SDRTRUNK="/chemin/vers/sdrtrunk/bin/sdr-trunk"
just sdrtrunk
```

La recette utilise le profil `data/sdrtrunk/`, règle le fuseau de SDRTrunk sur UTC et conserve la liste de lecture, les réglages et les enregistrements de ce profil entre les démarrages. Le dossier d’enregistrements par défaut est `data/sdrtrunk/SDRTrunk/recordings/`. Définis `TSRADAR_PROFIL_SDRTRUNK` pour employer un autre profil dans les deux recettes `just sdrtrunk` et `just surveiller`.

1. Branche une clé RTL-SDR et vérifie sa présence dans **Tuners**. Pour en utiliser deux, branche la seconde et vérifie que les deux s’affichent avec leurs identifiants. Au besoin, installe les règles udev adaptées à tes clés. [Réglages des récepteurs SDRTrunk](https://github.com/DSheirer/sdrtrunk/wiki/Tuners)
2. Dans **Playlist Editor**, importe ou crée une liste de lecture pour les canaux autorisés. Choisis le décodeur et l’alias correspondant. Active **Auto-Start** pour les canaux à démarrer automatiquement et **Record** pour les alias à enregistrer. Le codec vocal JMBE est requis pour certains protocoles numériques. [Éditeur de listes de lecture](https://github.com/DSheirer/sdrtrunk/wiki/Playlist-Editor) · [Enregistrement par alias](https://github.com/DSheirer/sdrtrunk/wiki/How-To-Guides#how-to-record-audio)
3. Fais un essai avec un appel de test autorisé et vérifie que SDRTrunk produit un WAV ou un MP3 lisible dans **Audio Recordings**. Avec deux clés, répète l’essai dans la configuration utilisée et vérifie quel récepteur est associé aux canaux. Après ce réglage, `just sdrtrunk --sans-interface` lance le même profil en mode console.

### Collecte automatique

Installe le moteur avec `just deps-audio`, puis copie `collecte.exemple.toml` dans `data/collecte.toml` et adapte ses filtres aux noms des fichiers générés.

```sh
mkdir -p data
cp -n collecte.exemple.toml data/collecte.toml
just surveiller --une-fois
just surveiller
```

Avec `20261218_143500_Essai_Atelier_TRAFFIC__TO_7000_FROM_100.wav`, le préfixe est `Essai_Atelier_TRAFFIC` et la destination est `7000`. Chaque entrée `[[sources]]` associe un préfixe exact à un nom de source affiché et, facultativement, à une liste de destinations. Sans liste de destinations, le filtre couvre toutes les destinations du préfixe. La première entrée qui correspond au fichier et à l’heure l’emporte. Les plages quotidiennes utilisent l’heure de Montréal, avec le début inclus et la fin exclue. Deux heures identiques couvrent toute la journée.

SDRTrunk 1.1.0 inscrit dans le nom du fichier l’heure à laquelle il commence à écrire l’enregistrement après l’appel. TSRadar retient cet horodatage pour l’import automatique, les filtres et les règles de surveillance. L’import manuel permet de fournir l’heure de début exacte lorsqu’elle est connue. Pour lire les noms d’un ancien dossier créé dans un autre fuseau, indique-le avec `--fuseau`. [Nommage des fichiers SDRTrunk 1.1.0](https://github.com/DSheirer/sdrtrunk/blob/v1.1.0/src/main/java/io/github/dsheirer/record/AudioRecordingManager.java)

`just surveiller` examine le dossier toutes les trois secondes. Il attend cinq secondes depuis la dernière modification d’un fichier et reporte l’import si le fichier change pendant la lecture. Quand le récepteur écrit plus lentement, règle le délai avec `--stabilite`. `--dossier` et `--config` permettent d’indiquer un autre dossier et un autre fichier TOML. `--une-fois` effectue un passage sur les captures déjà stabilisées. Une relance réutilise les captures présentes. Les filtres de TSRadar contrôlent l’import dans SQLite. Les alias **Record** de SDRTrunk contrôlent l’écriture des fichiers audio sur disque.

### Notifications externes

Pour activer les envois, définis `TSRADAR_WEBHOOK_URL` dans l’environnement du processus `just surveiller`. Le webhook reçoit une requête HTTP POST par correspondance créée pendant la collecte. Le JSON contient `id`, `capture_id`, `source`, `capture_utc` et `expression`. L’audio et la transcription intégrale restent dans la base locale.

TSRadar valide une livraison après une réponse HTTP 2xx. Une tentative échouée est conservée dans SQLite et réessayée après une minute, y compris après un redémarrage avec la même URL. Le destinataire peut dédupliquer les reprises avec l’en-tête `Idempotency-Key`, qui conserve la même valeur à chaque tentative. Les notifications créées avant l’activation du webhook restent dans le journal local.

### Broadcastify Calls

Après l’approbation du nœud, renseigne `TSRADAR_BROADCASTIFY_SYSTEM_ID` et `TSRADAR_BROADCASTIFY_API_KEY` dans l’environnement, puis lance `just broadcastify-verifier`. Cette commande envoie uniquement le test d’identifiants prévu par l’API. [API de téléversement et vérification des identifiants](https://support.broadcastify.com/hc/en-us/articles/360049971311-Broadcastify-Calls-Ingest-Upload-API)

Dans le profil SDRTrunk, ajoute un flux **Broadcastify Call** dans **Playlist Editor > Streaming**, renseigne les mêmes identifiants et associe le flux aux seuls alias autorisés à la diffusion. Active le flux et contrôle son état dans **Streaming**. SDRTrunk envoie directement les appels associés au flux. Les plages définies dans TSRadar s’appliquent à l’import et aux notifications locales. [Configuration du flux dans SDRTrunk](https://github.com/DSheirer/sdrtrunk/wiki/How-To-Guides#how-to-set-up-broadcastify-calls)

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

Après `just deps`, lance `just test` depuis `tsradar/`. La suite pytest utilise des fichiers synthétiques, une base temporaire et un moteur de transcription simulé. Elle vérifie l’import, les relances, les plages, les routes Flask et les requêtes du webhook et de Broadcastify Calls avec des serveurs simulés. Après `just deps-audio`, elle vérifie aussi le décodeur audio de Faster Whisper. Tous ces tests s’exécutent hors ligne.