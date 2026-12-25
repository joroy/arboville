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
- **Disponible** — Gérer des règles de surveillance et retrouver dans le **Journal** les événements radio et 311 qui y correspondent. Une règle porte sur un mot clé ou une expression, avec une plage horaire quotidienne.
- **Préliminaire** — Rapprocher une capture de la requête 311 la plus proche selon l’heure de création et un intervalle réglable.
- **Préliminaire** — Surveiller le dossier en continu et transmettre les nouvelles notifications à un webhook HTTP facultatif, avec reprise après un échec d’envoi.

### Broadcastify Calls

- **Préliminaire** — Vérifier les identifiants d’un nœud Broadcastify Calls avec TSRadar et configurer dans SDRTrunk le téléversement direct des appels autorisés. SDRTrunk dispose des métadonnées radio requises par Broadcastify. [Configuration de Broadcastify Calls](https://support.broadcastify.com/hc/en-us/articles/18460923286683-Setup-and-Configuration-of-Broadcastify-Calls)

## Utilisation

### Installation

Depuis `tsradar/`, avec `just` et Python 3.11 ou plus récent, lance cette commande.

```sh
just deps
```

Sur Ubuntu, installe le paquet `python3-venv` si le module `venv` manque. La recette appelle [deps.sh](deps.sh), qui prépare `venv/` et installe Flask, pytest, Ruff et la commande `tsradar` à partir de [pyproject.toml](pyproject.toml). Python doit disposer de SQLite avec FTS5. `just deps` peut être relancée.

Pour transcrire les enregistrements, lance aussi `just deps-audio`. Le modèle multilingue `base` de Faster Whisper est téléchargé à la première utilisation. Une fois le modèle disponible, la transcription s’exécute localement. Pour utiliser un modèle déjà installé, passe son chemin avec `--modele`. [Chargement des modèles Faster Whisper](https://github.com/SYSTRAN/faster-whisper#model-conversion)

### Backend

```sh
just init
just importer "/chemin/vers/capture.wav" --source "Élagage" --date "2026-12-18T09:15:00-05:00"
```

`just init` prépare `data/tsradar.sqlite3`. Les recettes d’import et d’aperçu la créent aussi au besoin. Pour utiliser une autre base, définis `TSRADAR_BASE` avant de lancer une recette ou passe `--base` avant la sous-commande de `venv/bin/tsradar`.

`just importer` utilise le français par défaut. Passe `--langue en` pour l’anglais ou `--langue auto` pour détecter la langue. Pour utiliser un fichier texte déjà préparé, ajoute `--transcription "/chemin/vers/capture.txt"`. Ce parcours fonctionne après `just deps`.

La base conserve l’audio, son empreinte SHA-256, la source, l’heure UTC et la transcription. Relancer le même import avec la même source, le même instant et le même audio renvoie l’identifiant existant. Un autre instant ou une autre source crée une nouvelle capture. Le contenu audio identique est stocké une seule fois. La base locale contient les enregistrements et les transcriptions à conserver.

### Sources de données

Lance `just sync` pour synchroniser les requêtes 311 de la Ville de Montréal. Le portail filtre le jeu de données sur `DDS_DATE_CREATION` avant le transfert. TSRadar conserve dans SQLite les requêtes créées depuis la date montréalaise moins un mois civil, jusqu’à aujourd’hui inclus. Une synchronisation remplace le lot précédent après lecture complète et conserve les captures existantes. Pour utiliser un CSV déjà téléchargé, lance `just sync --fichier /chemin/requetes311.csv`. TSRadar applique le même filtre en lisant le fichier ligne par ligne. [Documentation des requêtes 311](https://www.donneesquebec.ca/recherche/dataset/vmtl-requete-311) · [CSV municipal](https://donnees.montreal.ca/dataset/5866f832-676d-4b07-be6a-e99c21eb17e4/resource/2cfa0e06-9be4-49a6-b7f1-ee9f2363a872/download/requetes311.csv)

`just sync-daily` initialise la base au premier passage ou reprend les jours manqués et relit les deux derniers jours déjà couverts, pour récupérer les publications tardives. Il remplace ces journées en une transaction et retire les requêtes qui dépassent la fenêtre d’un mois. Quand la publication municipale est identique, il réutilise les données locales. Utilise `just sync` pour actualiser le mois complet et récupérer d’éventuelles corrections antérieures aux jours repris.

### Synchronisation automatique avec systemd

Depuis `tsradar/`, après `just deps`, installe la minuterie du compte utilisateur avec `just installer-sync-systemd`. Elle lance `just sync-daily` chaque jour à **6 h, heure de Montréal**, et rattrape une échéance manquée au démarrage du gestionnaire utilisateur. Relance l’installation si tu déplaces le dépôt ou modifies les unités. Pour que le gestionnaire démarre à l’amorçage même sans session ouverte, utilise `loginctl enable-linger "$USER"`. [Minuteries systemd](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html#Persistent=) · [Gestionnaire utilisateur](https://www.freedesktop.org/software/systemd/man/latest/loginctl.html#enable-linger%20%5BUSER%E2%80%A6%5D)

```sh
just list-systemd
journalctl --user -u tsradar-sync-daily.service
```

### SDRTrunk et clés RTL-SDR

Sur Linux x86_64 ou aarch64, lance ces commandes depuis `tsradar/` après `just deps`.

```sh
just deps-sdrtrunk
just sdrtrunk
```

La recette `just deps-sdrtrunk` utilise `curl`, `unzip`, `sha256sum` et `flock` pour installer SDRTrunk 1.1.0 dans `data/outils/`. Elle vérifie l’empreinte SHA-256 avant d’extraire l’archive officielle et réutilise la distribution en place à la relance. SDRTrunk utilise le Java livré dans l’archive. L’installation se fait dans le projet avec les droits du compte courant. [Archives et empreintes SDRTrunk 1.1.0](https://github.com/DSheirer/sdrtrunk/releases/tag/v1.1.0) · [Java inclus dans la distribution](https://github.com/DSheirer/sdrtrunk/wiki/Getting-Started)

`just sdrtrunk` utilise `data/outils/sdrtrunk/bin/sdr-trunk` si le lanceur y est installé. Il cherche ensuite `sdr-trunk` dans le `PATH`. Pour choisir une installation précise, passe `--lanceur "/chemin/vers/bin/sdr-trunk"` ou définis `TSRADAR_SDRTRUNK`.

La recette utilise le profil `data/sdrtrunk/`, règle le fuseau de SDRTrunk sur UTC et conserve la liste de lecture, les réglages et les enregistrements de ce profil entre les démarrages. Le dossier habituel `~/SDRTrunk/recordings/` correspond à `data/sdrtrunk/SDRTrunk/recordings/` dans ce profil. Définis `TSRADAR_PROFIL_SDRTRUNK` pour employer un autre profil dans les deux recettes `just sdrtrunk` et `just surveiller`. Si tu changes **Recordings** dans **Settings > Data > Storage**, indique aussi ce dossier à `just surveiller --dossier "/chemin/vers/recordings"`. [Réglages de stockage de SDRTrunk](https://github.com/DSheirer/sdrtrunk/wiki/Settings#storage)

1. Branche une clé RTL-SDR et vérifie sa présence dans **Tuners**. Pour en utiliser deux, branche la seconde et vérifie que les deux s’affichent avec leurs identifiants. Au besoin, installe les règles udev adaptées à tes clés. [Réglages des récepteurs SDRTrunk](https://github.com/DSheirer/sdrtrunk/wiki/Tuners)
2. Dans **Playlist Editor**, importe ou crée une liste de lecture pour les canaux autorisés. Associe la liste d’alias au canal dans **Channels** et active **Record** pour les alias à enregistrer. Pour le P25, installe JMBE depuis **Settings > Radio > Audio Codecs > Create Library**. Dans **Settings > Audio > Recording**, choisis MP3, le format par défaut, ou WAVE pour **Audio recording format**. [Installation de JMBE](https://github.com/DSheirer/sdrtrunk/wiki/How-To-Guides#how-to-install-the-jmbe-audio-library) · [Formats audio de SDRTrunk 1.1.0](https://github.com/DSheirer/sdrtrunk/blob/v1.1.0/src/main/java/io/github/dsheirer/gui/settings/record/RecordingSettingsPage.java)
3. Fais un essai avec un appel de test autorisé et vérifie que SDRTrunk produit un WAV ou un MP3 lisible dans **Audio Recordings**. Avec deux clés, répète l’essai dans la configuration utilisée et vérifie quel récepteur est associé aux canaux. Active **Auto-Start** pour les canaux à démarrer automatiquement avec `just sdrtrunk --sans-interface`.

### Collecte automatique

Installe le moteur avec `just deps-audio`, puis copie `collecte.exemple.toml` dans `data/collecte.toml` et adapte ses filtres aux noms des fichiers générés.

```sh
mkdir -p data
cp -n collecte.exemple.toml data/collecte.toml
just surveiller --une-fois
just surveiller
```

Avec `20261218_143500_Essai_Atelier_TRAFFIC__TO_7000_FROM_100.wav`, le préfixe est `Essai_Atelier_TRAFFIC` et la destination est `7000`. Chaque entrée `[[sources]]` associe un préfixe exact à un nom de source affiché et, facultativement, à un filtre de destinations. La première entrée qui correspond au fichier et à l’heure l’emporte. Les plages quotidiennes utilisent l’heure de Montréal, avec le début inclus et la fin exclue. Deux heures identiques couvrent toute la journée.

Pour les talkgroups P25, renseigne `talkgroups = [7000, 7001]` pour des identifiants précis et `plages_talkgroups = [[7003, 7006]]` pour une plage inclusive. Les deux listes peuvent se combiner. Les identifiants sont des entiers décimaux de 1 à 65 535. Le champ `destinations = ["7000"]` permet toujours de filtrer une destination textuelle exacte. Quand ces champs sont absents, le filtre s’applique à toutes les destinations du préfixe.

SDRTrunk 1.1.0 attend la fin de la transmission, puis écrit le MP3 ou le WAV directement sous son nom définitif dans `recordings/`. Le nom contient l’heure d’export, que TSRadar retient pour l’import automatique, les filtres et les règles. L’import manuel permet de fournir l’heure de début exacte lorsqu’elle est connue. Pour un dossier créé dans un autre fuseau, indique-le avec `--fuseau`. [Clôture et nommage dans SDRTrunk 1.1.0](https://github.com/DSheirer/sdrtrunk/blob/v1.1.0/src/main/java/io/github/dsheirer/record/AudioRecordingManager.java) · [Écriture du MP3 et du WAV](https://github.com/DSheirer/sdrtrunk/blob/v1.1.0/src/main/java/io/github/dsheirer/record/AudioSegmentRecorder.java)

`just surveiller` examine le dossier toutes les trois secondes. Il attend cinq secondes depuis la dernière modification d’un fichier et reporte l’import si le fichier change pendant la lecture. Quand le récepteur écrit plus lentement, règle le délai avec `--stabilite`. `--dossier` et `--config` permettent d’indiquer un autre dossier et un autre fichier TOML. `--une-fois` effectue un passage sur les captures déjà stabilisées. Une relance réutilise les captures présentes. Les filtres de TSRadar contrôlent l’import dans SQLite. Les alias **Record** de SDRTrunk contrôlent l’écriture des fichiers audio sur disque.

La surveillance lit les fichiers audio du premier niveau dont le nom correspond aux filtres. Elle ignore les fichiers temporaires `.part` et les fichiers `.iq`. Le manuel en ligne décrit aussi des options plus récentes pour l’organisation des enregistrements. Si ton édition affiche ces options, choisis **No subfolders** et garde **Record all calls** désactivé pour filtrer l’enregistrement par alias. [Réglages d’enregistrement du manuel en ligne](https://github.com/DSheirer/sdrtrunk/wiki/Settings#recording)

### Profil CDN–NDG sur le SERAM

Le fichier [collecte.cdn-ndg.toml](collecte.cdn-ndg.toml) sélectionne le talkgroup `63320` pour les annonces et la plage `63321–63325` pour les travaux publics. Il inclut les fréquences de contrôle publiées pour le site **002 Travaux Publics Simulcast**. Le profil utilise un décodeur P25 avec contrôle FDMA et modulation simulcast LSM. [Groupes de discussion du SERAM](https://www.radioreference.com/db/sid/8086) · [Site 002](https://www.radioreference.com/db/site/24313)

```sh
just playlist-sdrtrunk --config collecte.cdn-ndg.toml --sortie data/cdn-ndg.xml
just sdrtrunk
```

Dans **Playlist Editor > Playlists** de SDRTrunk 1.1.0, clique sur **Add** et choisis `data/cdn-ndg.xml`, puis **Select**. Le canal est créé avec **Auto-Start** désactivé. Dans **Channels**, sélectionne **CDN-NDG** et lance **Play** pour essayer la réception. La liste d’alias **TSRadar** active **Record** pour les six talkgroups configurés. [Listes de lecture de SDRTrunk 1.1.0](https://github.com/DSheirer/sdrtrunk/blob/v1.1.0/src/main/java/io/github/dsheirer/gui/playlist/manager/PlaylistManagerEditor.java) · [Enregistrement par alias](https://github.com/DSheirer/sdrtrunk/wiki/How-To-Guides#how-to-record-audio)

```sh
just surveiller --config collecte.cdn-ndg.toml
```

Pour personnaliser le profil, copie le TOML dans `data/` et utilise la copie avec les deux commandes. La section `[sdrtrunk]` définit les libellés du canal et les fréquences de contrôle en hertz. L’export prend les talkgroups des sources qui correspondent au préfixe d’enregistrement de ce canal et regroupe les plages contiguës ou chevauchantes. Les heures dans `[[sources]]` s’appliquent à l’import dans TSRadar. Après une modification, ferme SDRTrunk avant de régénérer un XML qu’il utilise, puis relance le récepteur et la surveillance.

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

`just site` lance l’aperçu sur `0.0.0.0:5001`. Ouvre `http://127.0.0.1:5001/` sur la machine qui héberge l’aperçu. Depuis un autre appareil du réseau local, utilise l’adresse IPv4 du serveur, par exemple `http://192.168.1.42:5001/`. Pour changer le port, lance `just site 8080`.

Le serveur redémarre automatiquement quand le code Python ou le schéma SQLite change. Les gabarits et les feuilles de style sont actualisés au prochain chargement de la page. [Rechargement de l’aperçu Flask](https://werkzeug.palletsprojects.com/en/stable/serving/#werkzeug.serving.run_simple)

Dans **Captures**, une recherche comme `branche chene` retrouve les transcriptions qui contiennent les deux mots, quels que soient leur casse, leurs accents et leur ordre. Le filtre de dates inclut les deux jours saisis selon le calendrier de Montréal. Ouvre une fiche pour lire la transcription et écouter l’audio.

La fiche propose la requête 311 dont la date de création est la plus proche de l’horodatage de la capture. TSRadar interprète les dates municipales sans décalage dans le fuseau de Montréal et compare les instants en UTC. Si deux requêtes sont à égale distance de part et d’autre de la capture, celle d’avant est proposée. Dans le menu à trois lignes de l’en-tête, ouvre les **Préférences** pour régler l’intervalle de recherche en minutes avant et après la capture. La valeur par défaut est ±15 minutes. Le navigateur conserve ce réglage. Le même menu donne accès à **À propos**, qui présente le projet, ses données et son code source.

Les **Préférences** permettent aussi de choisir un arrondissement préféré, enregistré dans le navigateur. Il devient le filtre **Arrondissement** par défaut dans le Journal. Sélectionne **Tous les arrondissements** pour revoir l’ensemble des résultats, y compris les captures radio sans arrondissement. [Arrondissements de Montréal](https://montreal.ca/arrondissements)

Dans **Surveillance**, ajoute un mot clé ou une expression. Une expression comme `branche cassée` exige les deux mots consécutifs. La plage utilise l’heure de Montréal, avec le début inclus et la fin exclue. Une plage de 22 h à 6 h traverse minuit, et deux heures identiques couvrent la journée entière.

Le crayon permet de modifier l’expression ou les heures. La poubelle ouvre la confirmation de suppression. Le triangle active la règle et les deux barres la désactivent. Ces changements s’appliquent aux futurs imports. Les notifications déjà créées conservent leur expression d’origine.

Le **Journal**, à l’adresse `/journal`, affiche par défaut les événements correspondant aux règles de surveillance quand la liste de règles contient au moins une règle. Si la liste est vide, il s’ouvre en mode 311 seul. Le sélecteur **Règle de surveillance** permet de choisir une expression. L’interrupteur **Filtres de surveillance** bascule entre les correspondances et l’ensemble des requêtes 311 synchronisées. Il règle l’affichage du Journal.

Les colonnes **Adresse** et **Code postal** reprennent la rue, les intersections et le code publiés avec la requête 311, lorsqu’ils sont disponibles. Clique sur le code postal pour le chercher dans Google Maps. [Champs des requêtes 311](https://www.donneesquebec.ca/recherche/dataset/vmtl-requete-311)

Le formulaire **Filtres par colonne** combine le type, les dates de Montréal, le libellé de l’événement, le numéro 311, l’adresse, le code postal, l’arrondissement et le statut. Il fonctionne aussi dans la vue 311 seule. Une plage de dates inclut les deux jours saisis. Pour une ligne **Fusion**, la plage utilise l’heure de la capture, affichée avec celle de la requête. Clique sur un en-tête muni de flèches pour trier le résultat, puis utilise les numéros de page ou **Page précédente** et **Page suivante** pour le parcourir.

- **311** désigne une requête affichée seule. Dans la vue filtrée, sa nature ou son sujet et son heure de création correspondent à une règle active.
- **Radio** indique qu’une règle a déclenché une notification lors de l’import de la capture. Clique sur la communication pour écouter l’enregistrement et lire la transcription.
- **Fusion** regroupe une capture et la requête 311 la plus proche qui correspond à la même règle, dans l’intervalle défini dans **Préférences**. Une requête rapprochée apparaît avec les communications associées. Sur la fiche d’une capture, le rapprochement horaire peut aussi proposer une requête indépendamment des règles.

La relance d’un import conserve les notifications déjà enregistrées. Le Journal applique les règles actives aux requêtes 311 disponibles au moment de la consultation.

Le bouton **Flux RSS** ouvre le flux des 50 notifications les plus récemment créées. Ajoute son adresse à un lecteur RSS qui peut joindre l’aperçu. Avec l’adresse par défaut, utilise `http://127.0.0.1:5001/notifications/rss` dans un lecteur sur la même machine. Chaque entrée indique la règle, la source et l’heure de la capture et donne accès à sa fiche.

L’icône de calendrier dans le pied de page ouvre **Mises à jour des données**. La page indique en heure de Montréal la dernière synchronisation réussie des requêtes 311 et l’heure de création de la requête la plus récente. La date de synchronisation avance aussi quand le portail confirme la même version. Pour la radio, la page affiche l’heure d’enregistrement de la capture la plus récente. Les totaux couvrent les données en base, avant les filtres d’affichage.

| Méthode et route | Résultat |
|---|---|
| `GET /captures` | Recherche et filtres |
| `GET /captures/<id>` | Fiche de la capture |
| `GET /captures/<id>/audio` | Enregistrement audio |
| `GET /regles` · `POST /regles` | Consultation et ajout des règles |
| `GET /regles/<id>` · `POST /regles/<id>` | Modification, activation, désactivation ou suppression d’une règle |
| `GET /journal` | Journal des événements correspondant aux règles de surveillance |
| `GET /notifications` | Redirection vers le Journal |
| `GET /notifications/rss` | Flux RSS 2.0 des notifications |
| `GET /preferences` · `POST /preferences` | Consultation et enregistrement de l’arrondissement préféré et de l’intervalle 311 |
| `GET /a-propos` | Présentation du projet, des données et du code source |
| `GET /mises-a-jour` | Dates de synchronisation et fraîcheur des données |

### Tests

Lance `just lint` pour vérifier le code Python et les tests avec Ruff. [Documentation de Ruff](https://docs.astral.sh/ruff/linter/)

Après `just deps`, lance `just test` depuis `tsradar/`. La suite pytest utilise des fichiers synthétiques, une base temporaire et un moteur de transcription simulé. Elle vérifie l’import, les relances, les plages, les routes Flask et les requêtes du webhook et de Broadcastify Calls avec des serveurs simulés. Après `just deps-audio`, elle vérifie aussi le décodeur audio de Faster Whisper. Tous ces tests s’exécutent hors ligne.