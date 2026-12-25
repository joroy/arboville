# InfoArbo

## Contexte
InfoArbo se veut une application construite sur les données ouvertes de la ville de Montréal https://donnees.montreal.ca/ spéfiquement pour traiter le sujet et les problématiques liées à l'arboriculture.

Les données accessibles sur Montréal données ouvertes sont plutôt des snapshots instantannés et permettent difficilement de suivre l'évolution de la forêt urbaine de la ville.

* Les données et les métadonnées sont expliqués ici: https://donnees.montreal.ca/dataset/arbres
* La source de données principales provient du fichier CSV suivant: https://donnees.montreal.ca/dataset/b89fd27d-4b49-461b-8e54-fa2b34a628c4/resource/64e28fe6-ef37-437a-972d-d1d3f1f7d891/download/arbres-publics.csv
* Il semble être mis à jour ou écrasé à tous les jours mais ne comportent pas nécessairement de modifications à tous les jours


## Objectifs
* Construire des séries temporelles mensuelles pour suivre l’évolution de la forêt urbaine.
* Offrir un ensemble de modalité de visualisation des données permettant de mettre en valeur les métriques de notre choix
* S'arrimer le plus possible à l'architecture et à l'interface CKAN utilisé par Montréal Données Ouvertes
* Le projet pourrait être initialement déployé sur une instance tierce qui pourrait éventuellement être intégré dans les systèmes de la ville

## Fonctionnalités prévues

### Historique des captures

* Conserver les CSV bruts dans `data/snapshots/`. Chaque capture réussie possède un horodatage UTC et une empreinte SHA-256 dans son nom.
* Importer les captures dans une base DuckDB locale (`data/infoarbo.duckdb`). La base conserve chaque date de capture et stocke une seule fois les lignes de chaque contenu distinct.
* Permettre de relancer l’ingestion sans ajouter de doublons et de reconstruire la base à partir des archives locales.

### Indicateurs et visualisations

* **Évolution du nombre d’arbres recensés** — Compter les arbres par arrondissement dans le dernier relevé arboricole capturé chaque mois, selon le calendrier de Montréal. Afficher la date de capture et laisser une lacune pour les mois sans capture.
* **Bilan annuel** — Comparer le nombre d’arbres recensés à la dernière capture de chaque année civile et à celle de l’année précédente. Afficher les deux dates et laisser l’écart vide si une année manque.
* **Joyplot du DHP** — Comparer la distribution des diamètres à hauteur de poitrine par arrondissement pour une capture donnée. Utiliser des classes communes de 5 cm, borne supérieure exclue. Exclure les valeurs manquantes, non positives ou non finies et afficher le nombre de mesures retenues et écartées.

## Utilisation

### Installation

Sur Ubuntu, avec `just` installé, lance cette commande depuis `infoarbo/`.

```sh
just deps
```

La recette appelle [`deps.sh`](deps.sh). Le script utilise APT pour installer les paquets système manquants, dont `wget`, `python3-venv` et `libreoffice-calc` pour les PDF. Il installe les dépendances Python dans `venv/`, dont Shapely, pyproj et ijson pour l’analyse de la canopée. Si `duckdb` est absent du `PATH`, il installe le client `duckdb-cli` dans le même environnement. Il crée aussi `data/` et `result/`.

Les recettes trouvent automatiquement les exécutables de `venv/bin/`. APT demande des droits administrateur si des paquets système manquent. `just deps` peut être relancée. `just all` l’exécute avant la synchronisation et l’export des essences.

`just deps` installe aussi la commande `infoarbo`. Depuis `infoarbo/`, utilise les recettes `just snapshot`, `just publier` et `just site` ou appelle directement la commande Python.

```sh
venv/bin/infoarbo snapshot
venv/bin/infoarbo publier
venv/bin/infoarbo site --port 8080
```

### Backend
* `just sync` télécharge les sources listées dans `urls.txt` vers `data/`, dont `arbres-publics.csv`, `canopee-2019.zip` et `liste-arrondissements.csv`. Pour synchroniser seulement le GeoJSON compressé de la canopée, lance `just sync data canopee-2019.zip`. [Source municipale de canopée 2019](https://www.donneesquebec.ca/recherche/dataset/vmtl-canopee/resource/77e44cc1-56b1-4e83-871d-e3990565563f)
* Chaque jour, lance `just sync-daily`. La recette actualise les entraves, les impacts des travaux en cours et `camion_zones.geojson`. Le mode terrain lit les fichiers synchronisés lors des requêtes suivantes.
* Chaque mois, lance `just sync-monthly`. La recette archive le relevé arboricole, actualise les adresses, les bâtiments municipaux, les limites des quartiers, les acronymes des arrondissements et les géométries de canopée, puis importe les captures dans `data/infoarbo.duckdb`. Elle actualise `data/arbres-publics.csv` avec la dernière capture avant de régénérer le catalogue dans `result/publication/`.
* Pour reprendre le cycle mensuel après un échec, lance `just sync-monthly-retry`. La recette retrouve l’horodatage du cycle interrompu et réutilise son archive lorsqu’elle existe. Si l’échec a précédé la capture, elle reprend le téléchargement. En l’absence de trace d’un cycle interrompu, elle réutilise l’archive locale la plus récente. Tu peux aussi cibler une capture avec `just sync-monthly 20261207T120000000000000Z`. La publication utilise toujours la capture la plus récente.
* `just snapshot` télécharge seulement `arbres-publics.csv` et vérifie en mémoire qu’il peut être importé dans DuckDB. Le CSV doit contenir au moins une ligne de données et respecter le schéma attendu. La recette archive ensuite le fichier dans `data/snapshots/`.
* La page **Mises à jour des données** affiche pour chaque source la dernière synchronisation réussie et la date de première observation de la version courante, en heure de Montréal. **Afficher les statistiques détaillées** présente la taille, le nombre de lignes CSV, d’entités GeoJSON ou de fichiers archivés selon le format, ainsi que l’écart de ce total depuis la version précédente. Le journal local conserve les 30 dernières versions observées à partir des prochaines synchronisations. Pour le relevé du cycle mensuel, la date est enregistrée après la publication réussie. Une capture effectuée seule alimente les archives.
* Pour rejouer une capture, utilise le même horodatage UTC à chaque tentative, par exemple `just snapshot 20261207T120000000000000Z` (date, heure et neuf chiffres de fraction de seconde). Si l’archive existe déjà, la recette vérifie son empreinte et son contenu puis renvoie son chemin. La recette utilise `flock` pour éviter les doublons quand deux tentatives se chevauchent. Sans horodatage explicite, chaque exécution crée une nouvelle observation.
* `just ingest` vérifie le SHA-256 de chaque archive et importe les captures dans `data/infoarbo.duckdb`. Chaque capture et ses données sont enregistrées dans une même transaction. Pour utiliser une autre base, indique son chemin avec `just ingest /chemin/verification.duckdb`.
* Les vues `effectifs_mensuels`, `bilan_annuel` et `distributions_dhp` fournissent les données à tracer. Dans la distribution, une ligne sans bornes indique un arrondissement sans mesure retenue. Les totaux de mesures retenues et écartées sont répétés pour chaque classe d’un même arrondissement et d’une même capture.

```sh
PATH="$PATH:$PWD/venv/bin" duckdb data/infoarbo.duckdb -c "SELECT * FROM effectifs_mensuels ORDER BY mois, ARROND;"
```

### Synchronisations automatiques avec systemd

Sur Ubuntu, depuis `infoarbo/`, installe et active les minuteries pour ton compte avec `just installer-sync-systemd` après `just deps`. Relance l’installation si tu déplaces le dépôt ou modifies les unités dans `systemd/`.

`sync-daily` s’exécute tous les jours à 4 h. `sync-monthly` s’exécute le premier du mois à 5 h. Les deux horaires sont en heure de Montréal. Une minuterie rattrape une échéance manquée au prochain démarrage du gestionnaire systemd de ton compte. Pour que les synchronisations s’exécutent même sans session ouverte, active ce gestionnaire au démarrage de la machine avec `loginctl enable-linger "$USER"`. [Documentation des minuteries](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html#Persistent=) · [Documentation de loginctl](https://www.freedesktop.org/software/systemd/man/latest/loginctl.html#enable-linger%20%5BUSER%E2%80%A6%5D)

```sh
just list-systemd
journalctl --user -u infoarbo-sync@daily.service -u infoarbo-sync@monthly.service
```

Après un échec, relance `just sync-daily` pour le cycle quotidien ou `just sync-monthly-retry` pour reprendre le cycle mensuel.

### Statistiques par arrondissement

Depuis `infoarbo/`, lance `just basic_stat` pour analyser `data/arbres-publics.csv`. Tu peux aussi passer le chemin d’un autre CSV ou d’une capture à `just basic_stat fichier.csv` pour reproduire une analyse sur la même version du relevé.

Le premier tableau classe les arrondissements par DHP moyen décroissant. Il indique le nombre d’arbres dont le DHP est valide, la moyenne, la médiane et la proportion de mesures d’au moins 60 cm. Le calcul retient les DHP positifs et finis associés à un nom d’arrondissement renseigné. Chaque ligne admissible compte pour un arbre recensé.

Les DHP strictement supérieurs à 230 cm sont considérés comme aberrants pour le calcul des moyennes. Les arbres concernés contribuent aux autres indicateurs.

Le deuxième tableau rapproche ces mesures des indices de canopée 2019 par arrondissement et indique la couverture du rapprochement. Il lit les 19 valeurs publiées au tableau 1 du rapport *Scénarisation de la plantation de 500 000 nouveaux arbres sur le territoire de la Ville de Montréal*, page imprimée 6, transcrites dans `references/canopee-2019.csv`. Le GeoJSON téléchargé par `just sync` fournit les géométries de la canopée pour les analyses spatiales. Les noms sont rapprochés après normalisation des accents, de la casse et de la ponctuation. L’indice couvre la canopée des arbres publics et privés, tandis que le DHP décrit les arbres publics recensés dans le CSV choisi. [Tableau 1 du rapport](https://aapq.org/wp-content/uploads/2023/05/Scenarisation-de-la-plantation-de-500-000-nouveaux-arbres-sur-le-territoire-de-la-Ville-de-Montreal.pdf#page=14) · [Données géoréférencées de la CMM](https://observatoire.cmm.qc.ca/produits/donnees-georeferencees/#indice-canopee-metropolitain)

### Répertoires des essences par arrondissement

Depuis `infoarbo/`, lance `just sync`, puis `just siglenom`. La recette rapproche les noms du relevé `data/arbres-publics.csv` de ceux du référentiel `data/liste-arrondissements.csv`. Elle produit quatre fichiers par arrondissement couvert dans `result/siglenom/`. Les noms portent tous l’acronyme municipal, par exemple `SigleNom-PMR.xlsx` pour Le Plateau-Mont-Royal et `SigleNom-CDNNDG.xlsx` pour Côte-des-Neiges–Notre-Dame-de-Grâce.

- `siglenom-<acronyme>.csv` contient le sigle, le nom latin et le nom français de chaque entrée.
- `siglenom_with_count-<acronyme>.csv` indique le nombre d’arbres par essence et classe les essences de la plus fréquente à la moins fréquente.
- `SigleNom-<acronyme>.xlsx` regroupe la liste complète dans l’onglet `siglenom` et la version imprimable dans `siglenomprint`. La version imprimable retient jusqu’à 195 entrées parmi les plus fréquentes, réparties dans trois blocs de 65 au maximum, du plus fréquent à gauche au moins fréquent à droite. Chaque bloc est ensuite trié par nom latin. `just siglenom 70` augmente la limite à 70 entrées par bloc.
- `SigleNom-<acronyme>.pdf` contient uniquement l’onglet `siglenomprint`, exporté avec LibreOffice Calc sur une page A4 en paysage.

Les cellules de SigleNom s’affichent sur une ligne. Le classeur et le PDF abrègent les noms longs avec des points de suspension. Les deux CSV conservent les noms complets.

Pour envoyer le classeur de CDN–NDG, lance `just siglenom` afin de produire `result/siglenom/SigleNom-CDNNDG.xlsx`, puis configure `INFOARBO_SMTP_HOST` et `INFOARBO_SMTP_FROM` dans l’environnement. Si le serveur demande une connexion authentifiée, renseigne aussi `INFOARBO_SMTP_USER` et `INFOARBO_SMTP_PASSWORD`. Le port par défaut est 587 avec STARTTLS. `INFOARBO_SMTP_PORT=465` sélectionne TLS dès l’ouverture de la connexion.

```sh
just send-siglenom destinataire@example.net
```

Chaque exécution de `just send-siglenom` soumet un courriel au serveur SMTP.

### Suivi mensuel et annuel

`just sync-monthly` alimente le suivi avec les captures importées dans DuckDB. Pour actualiser seulement la base de suivi, lance `just snapshot`, puis `just ingest`. Si plusieurs captures sont importées dans le même mois civil de Montréal, la série retient la dernière. La date de capture reste disponible en UTC dans les exports.

```sh
just sync data liste-arrondissements.csv  # Télécharge le référentiel municipal
just suivi                               # Exporte les deux séries dans result/
just suivi-graphique CDNNDG              # Trace le suivi mensuel de Côte-des-Neiges–Notre-Dame-de-Grâce
just suivi-graphique CDNNDG annuel       # Trace son suivi annuel
```

`just suivi` exporte les vues `indicateurs_mensuels` et `indicateurs_annuels` dans `result/indicateurs-mensuels.csv` et `result/indicateurs-annuels.csv`. Elles contiennent, par arrondissement, le nombre d’arbres recensés, le nombre de DHP retenus, la moyenne, la médiane et la part des DHP d’au moins 60 cm. Les règles de validation du DHP et le seuil de 230 cm pour la moyenne sont les mêmes que dans `basic_stat`. Les séries utilisent le code du relevé pour suivre un arrondissement même si son libellé change.

La colonne `acronyme` des exports reprend le champ `Acronyme` de `data/liste-arrondissements.csv`. Le rapprochement se fait par nom après normalisation des accents, de la casse et de la ponctuation. L’acronyme reste vide si le nom ne correspond pas au référentiel. `just suivi-graphique` accepte les acronymes en majuscules ou en minuscules et utilise les majuscules dans les noms de fichiers, par exemple `result/suivi-mensuel-CDNNDG.png`. [Référentiel municipal des arrondissements](https://donnees.montreal.ca/dataset/arros-liste)

Les mois sans capture et les arrondissements absents d’une capture ont des valeurs vides. Le graphique laisse une interruption à ces endroits. Le bilan annuel présente l’état à la dernière capture de l’année civile, avec son mois de référence et le nombre de mois où l’arrondissement figure dans le relevé (`mois_observes`). L’année en cours et les années peu couvertes restent visibles. Les variations du nombre d’arbres recensés peuvent aussi refléter des changements de couverture ou des corrections du relevé.

La canopée de 2019 reste disponible comme référence dans `basic_stat` et le joyplot. Une série de canopée demande des mesures à plusieurs dates.

### Analyses par arrondissement, rue, secteur et quartier

`just publier` calcule ces analyses à partir des captures importées. La diversité, les cohortes et les cartes utilisent la dernière capture et indiquent sa date.

- **Diversité par arrondissement.** Les deux premières lettres de `Sigle` désignent le genre et les quatre premières désignent l’essence. Le calcul normalise la casse et ignore les préfixes qui contiennent autre chose que le nombre de lettres requis. Le tableau distingue le nombre d’arbres recensés, le nombre d’arbres classés, la richesse (nombre de préfixes distincts), la diversité effective et la part des trois catégories dominantes. La diversité effective vaut `exp(−Σ p × ln(p))`, où `p` est la proportion de chaque préfixe parmi les arbres classés au niveau considéré. Elle s’exprime comme un nombre équivalent de catégories également fréquentes. Le tableau de composition donne le rang et la part de chaque préfixe.
- **Cohortes de plantation.** Pour chaque arrondissement, les comptes à 5, 10 et 20 ans sont cumulatifs et calculés à la date locale de la capture. Le tableau indique aussi le nombre et la part des dates manquantes ainsi que les dates postérieures à la capture.
- **Arbres par rue.** La carte affiche les arbres géolocalisés sur un fond OpenStreetMap. Les filtres portent sur l’arrondissement, l’essence, la rue ou le parc, l’intervalle de DHP, l’intervalle des années de plantation et le statut d’arbre remarquable. Le seuil initial de DHP est de 60 cm. **Effacer les filtres** affiche aussi les arbres sans DHP valide. Clique sur un arbre pour voir son sigle, sa position dans le relevé et les mesures disponibles. Le tableau adjacent montre jusqu’à 20 rues parmi les résultats filtrés. Le CSV des rues agrège le relevé par arrondissement et nom de rue, y compris les arbres sans coordonnées. [OpenStreetMap et ses contributeurs](https://www.openstreetmap.org/copyright)
- **Canopée par quartier.** Les surfaces de canopée de 2019, publique et privée, sont fusionnées et découpées selon les quartiers de référence en habitation de Montréal. Le calcul divise leur aire par la superficie des polygones de quartier en EPSG:2950. Les grands arbres publics de la capture (DHP d’au moins 60 cm) sont comptés par inclusion spatiale et rapportés au km². Les quartiers sans mesure de DHP géolocalisée sont signalés comme incomplets. La carte permet de choisir les deux seuils. [Quartiers de référence de la Ville de Montréal](https://open.canada.ca/data/fr/dataset/f38c91a1-e33f-4475-a112-3b84b1c60c1e) · [Codes de projection au Québec](https://mrnf.gouv.qc.ca/wp-content/uploads/CO_codes_epsg_quebec.pdf)
- **Journal mensuel par secteur.** Les tableaux comparent la dernière capture de chaque mois civil de Montréal avec celle du mois précédent. Ils rapportent les variations du nombre d’arbres, de la richesse en essences, des grands DHP et du DHP moyen. Un export détaille les variations par préfixe d’essence dans les secteurs observés les deux mois. Les comparaisons sans secteur ou sans capture antérieure restent vides. Les variations décrivent le relevé et peuvent aussi refléter des corrections ou des changements de couverture.

`just sync data quartierreferencehabitation.geojson` télécharge les limites des quartiers. Si le portail municipal bloque le téléchargement, la copie publique suivante peut servir de source. [Copie GeoJSON des quartiers](https://www.arcgis.com/home/item.html?id=ef4208828b654e59880541f0c046d854)

```sh
curl -fL https://www.arcgis.com/sharing/rest/content/items/ef4208828b654e59880541f0c046d854/data \
    -o data/quartierreferencehabitation.geojson
```

Le premier calcul de la canopée parcourt l’archive géographique. Les publications suivantes réutilisent le résultat tant que les empreintes des deux fichiers géographiques correspondent.

### Catalogue web et intégration CKAN

Depuis `infoarbo/`, prépare les dépendances et les données, puis publie les résultats.

```sh
just deps
just sync-daily
just sync-monthly
just site
```

Si tu as déjà une capture dans `data/snapshots/`, `just publier` peut partir de cette archive. Cette recette ingère les captures dans une base temporaire, prépare la distribution du DHP et le graphique des arbres recensés, exporte les statistiques et génère les suivis mensuels et annuels pour tous les arrondissements couverts. Elle publie aussi les deux CSV, le classeur et le PDF du répertoire de chaque arrondissement, les comptages et le schéma du relevé. Les nouvelles versions sont préparées dans un dossier temporaire avant leur mise en place dans `result/publication/`. Les répertoires et les statistiques de `basic_stat` sont calculés à partir du CSV synchronisé. Les graphiques de la dernière capture sont calculés à partir des archives importées.

`just site` lance l’aperçu Flask d’**Info Arbo Montréal** sur `0.0.0.0:5000`. Ouvre `http://127.0.0.1:5000/infoarbo/` sur la machine qui héberge le serveur. Depuis une autre machine du réseau local, utilise son adresse IP, par exemple `http://192.168.1.42:5000/infoarbo/`. Pour utiliser un autre port, lance `just site 8080`.

`just site-https` lance le même aperçu en HTTPS sur `0.0.0.0:5443`. Ouvre `https://localhost:5443/infoarbo/`. Par défaut, OpenSSL crée un certificat temporaire autosigné pour `localhost` et `127.0.0.1`. Le navigateur affiche un avertissement pour ce certificat.

Pour tester la géolocalisation depuis un autre appareil, utilise un certificat reconnu par cet appareil et valide pour le nom ou l’adresse IP utilisé dans l’URL. Fournis le port, le certificat et sa clé avec `just site-https 5443 /chemin/certificat.pem /chemin/cle.pem`. [Géolocalisation dans le navigateur](https://developer.mozilla.org/fr/docs/Web/API/Geolocation/getCurrentPosition)

L’aperçu affiche la distribution du DHP, des aperçus des tableaux et les liens vers les graphiques, le classeur Excel, les fichiers municipaux et les captures horodatées. Les mêmes routes sont disponibles dans CKAN.

Au bas du catalogue, chaque arrondissement rassemble ses graphiques de suivi mensuel et annuel et ses fichiers d’essences, lorsqu’ils sont publiés.

Les aperçus des CSV affichent 20 lignes par page. La recherche parcourt toutes les colonnes et toutes les lignes du fichier et ignore les accents et la casse. Clique sur un en-tête pour trier tout le résultat filtré, puis à nouveau pour inverser l’ordre. Le tri compare les nombres par valeur et le texte sans tenir compte des accents ni de la casse. Les cellules vides viennent en dernier. La recherche et le tri sont conservés lors de la pagination.

Dans **Diversité des genres et des essences**, choisis un arrondissement pour voir la part des huit genres et des huit essences les plus fréquents parmi les arbres classés à chaque niveau. Les catégories restantes sont regroupées. Le second graphique compare les arrondissements selon la diversité effective ou le nombre de catégories distinctes, avec un classement décroissant selon l’indicateur des essences.

Dans **Mode terrain**, cherche un arbre par adresse civique ou numéro d’emplacement (`EMP_NO`). Les suggestions apparaissent pendant la saisie, par exemple avec `6960 dar` ou `1584`. Si une saisie numérique correspond aux deux, les adresses apparaissent en premier. Ajoute `#` devant le numéro pour cibler les emplacements. Choisis une suggestion au toucher, à la souris ou avec les flèches et Entrée. Plusieurs arbres peuvent partager un numéro. La page les affiche avec leur arrondissement et leurs repères pour pouvoir choisir le bon arbre. Pour l’adresse officielle choisie, la carte annote les arbres les plus proches à moins de 50 m avec les quatre premières lettres de leur sigle et leur DHP en centimètres. Le choix d’une adresse affiche les renseignements de l’arbre le plus proche et utilise l’adresse pour le trajet. Clique ou touche une étiquette pour choisir un autre arbre. Le survol ou le toucher du repère affiche le numéro d’emplacement dans une infobulle. Les deux repères du tronçon sont regroupés sous **Intersection**. La page affiche les renseignements disponibles, dont les noms français et latin, le sigle, le DHP et sa date de mesure, la plantation, le côté de rue, le parc ou le repère près de la façade, ainsi que les jours et les heures d’interdiction de stationnement inscrits au relevé. [Relevé arboricole](https://www.donneesquebec.ca/recherche/dataset/vmtl-arbres) · [Adresses ponctuelles](https://www.donneesquebec.ca/recherche/dataset/vmtl-adresses-ponctuelles)

Les suggestions d’adresse s’affichent à partir du nom de rue seul. Pour lancer directement une recherche, saisis le numéro civique et une partie du nom de rue. Essaie `5085 cote` pour trouver le 5085 chemin de la Côte-Saint-Antoine ou `5859 papnieau` pour trouver le 5859 avenue Papineau. La recherche ignore les accents, tolère certaines fautes et affiche les choix si plusieurs adresses correspondent. Le filtre **Rue ou parc** de la carte des arbres publics complète les noms présents dans le relevé cartographié.

Dans **Mode terrain**, le bouton **Mode transit** demande la géolocalisation et active le suivi sur la même carte. Pour utiliser le GPS, ouvre la page en HTTPS ou via `localhost` ou `127.0.0.1`. La position est actualisée toutes les 10 secondes par défaut lorsque l’appareil se déplace. La carte se recentre dès qu’elle reçoit une position GPS, même s’il n’y a aucun arbre à proximité, et affiche les arbres à moins de 50 m du point suivi. Choisir une destination manuellement suspend le suivi et affiche les renseignements de ce lieu. Le bouton **Suivre ma position** reprend le suivi. L’URL conserve la destination et l’état du bouton **Mode transit**.

Zoome avec la molette ou en rapprochant et en écartant deux doigts sur un écran tactile. Les commandes de zoom sont aussi disponibles sur chaque carte.

Le bouton **Mode transit** affiche le réseau filaire du ministère des Transports et de la Mobilité durable et sa légende. Le serveur utilise les limites municipales pour déterminer si la position ou la destination se trouve dans une zone interdite au transit des camions avec exception pour la livraison locale. Lorsqu’une adresse municipale est disponible à l’intérieur, le serveur en tire une au hasard et l’interface l’affiche à titre indicatif. La signalisation en vigueur a préséance. [Zones de camionnage de Montréal](https://donnees.artm.quebec/catalogue/dataset/camionnage-reglements) · [Réseau de camionnage du Québec](https://www.donneesquebec.ca/recherche/dataset/reseau-camionnage)

L’icône dans le coin supérieur droit permet d’agrandir ou de réduire la carte. Dans le mode terrain, les étiquettes d’arbres gardent leur position tant qu’elles restent dans le cadre. Les cartes des arbres publics et du mode terrain permettent de masquer les arbres avec leurs annotations. Le zoom atteint le niveau 22 en agrandissant les tuiles OpenStreetMap du niveau 19. [Zoom natif des tuiles Leaflet](https://leafletjs.com/reference.html#gridlayer-maxnativezoom)

Quand le nord est en haut, le premier clic sur **↷** tourne la carte de 55° à droite et le premier clic sur **↶** la tourne de 30° à gauche. Les clics suivants la tournent de 90° dans le sens choisi. **N** remet le nord en haut et rétablit les angles du premier clic. Sa flèche indique où se trouve le nord pendant la rotation. Les commandes sont disponibles en mode terrain et transit, sur la carte des arbres publics et sur celle de la canopée. Les étiquettes restent horizontales. Les cartes OpenStreetMap utilisent la version 0.3.0 de l’extension Leaflet distribuée avec InfoArbo. [Extension Leaflet Rotate](https://github.com/tomickigrzegorz/leaflet-rotate/tree/f6ec96cd2c32ad45874681f0121a197b56f25273)

La page **Préférences**, accessible depuis le menu à trois lignes de l’en-tête, présente d’abord l’arrondissement préféré. Celui-ci est présélectionné dans la carte générale et la vue de diversité. Les suggestions d’adresses, de numéros d’emplacement, de rues et de parcs donnent la priorité aux correspondances de cet arrondissement et proposent aussi celles du reste de la ville. Les réglages du mode terrain regroupent l’adresse de départ avec ses suggestions municipales, la période de mise à jour GPS et le nombre maximal d’arbres sur la carte, de 1 à 30 et 10 par défaut. Les préférences sont enregistrées dans le navigateur. Le même menu ouvre aussi **À propos**.

**Fond de carte** permet de choisir OpenStreetMap standard ou en niveaux de gris, OpenTopoMap pour le relief, Sentinel-2 pour l’imagerie satellite ou CyclOSM pour les aménagements cyclables. Le choix s’applique aux cartes Leaflet des arbres publics et des modes terrain et transit. Les arbres et le réseau de camionnage conservent leurs couleurs. Leaflet agrandit les tuiles au-delà de leur niveau natif maximal. Le fond Sentinel-2, au niveau 14, offre une vue d’ensemble de Montréal. [Tuiles standard d’OpenStreetMap](https://operations.osmfoundation.org/policies/tiles/) · [OpenTopoMap](https://wiki.openstreetmap.org/wiki/OpenTopoMap) · [Sentinel-2 cloudless](https://maps.eox.at/) · [CyclOSM et ses conditions d’utilisation](https://github.com/cyclosm/cyclosm-cartocss-style#tile-server)

Le champ **Cour de service comme point de départ** propose les sites par arrondissement. Ce choix s’applique à la distance routière et à l’itinéraire Google Maps. Sélectionne **Utiliser l’adresse saisie** pour reprendre l’adresse manuelle. Les cartes du mode terrain, en mode transit, des arbres publics et de la canopée affichent les sites sous le repère **CS**. Un clic affiche le nom, l’arrondissement et l’adresse. Dans les **Préférences**, la case **Afficher les cours de service** contrôle cette couche sur toutes les cartes. Elle est cochée par défaut. Dans la recherche du mode terrain ou de la carte des arbres publics, tape `cou`, `cour` ou `cours` pour choisir une cour de service comme destination ou point de repère.

Le [référentiel des cours de service](references/cours-de-service.csv) associe 27 sites des 19 arrondissements à un bâtiment représentatif de l’inventaire municipal. InfoArbo lit l’adresse dans `batiments-municipaux.csv` et la situe avec les adresses ponctuelles. Les repères de L’Île-Bizard et de Montréal-Nord sont indicatifs. Celui de Montréal-Nord correspond au point municipal voisin du 4240, rue de Charleroi. Le garage des travaux publics est répertorié au 4250. Pour actualiser uniquement cette source, lance `just sync data batiments-municipaux.csv`. [Bâtiments municipaux](https://donnees.montreal.ca/dataset/05ae679d-3fd5-4e00-ad11-19697e1e80ac/resource/1dfeb734-2b5e-47a9-ab3b-fb55e67b99f0/download/batiments-municipaux.csv) · [Dossier du garage de Montréal-Nord](https://ville.montreal.qc.ca/documents/Adi_Public/CA_Mtn/CA_Mtn_ODJ_LPP_ORDI_2024-06-03_19h00_FR.pdf#page=64)

La carte OpenStreetMap montre l’adresse de référence et les arbres à proximité. Le choix d’un arbre voisin actualise ses renseignements sur place et conserve le cadrage de la carte. L’adresse de la page permet de partager la sélection ou de la retrouver avec les boutons Précédent et Suivant. La distance routière à l’aller depuis l’adresse de départ configurée, le 6960 avenue Darlington par défaut, s’affiche automatiquement pour la destination sélectionnée. Elle utilise le réseau OpenStreetMap et le service OSRM de FOSSGIS. L’itinéraire Google Maps part de la même adresse et Street View ouvre le panorama le plus proche. Pour utiliser un autre service OSRM qui couvre Montréal, définis `INFOARBO_OSRM_URL` dans l’environnement de Flask ou de CKAN. [Routage OpenStreetMap](https://routing.openstreetmap.de/about.html) · [API OSRM](https://project-osrm.org/docs/v5.24.0/api/#route-service)

Dans **Accès au site**, le mode terrain présente les permis d’entrave en cours à 300 m ou moins de la destination connue. Lorsque les impacts sont disponibles, chaque permis indique les tronçons touchés et leurs restrictions de circulation, de stationnement, d’accès piéton ou cyclable et de transport collectif. Chaque permis affiche aussi la fin prévue et son horaire, en regroupant les jours qui ont les mêmes heures. Le numéro du permis ouvre la carte de l’entrave correspondante. [Info entraves et travaux](https://montreal.ca/services/info-entraves-et-travaux)

`just sync-monthly` reconstruit l’index SQLite interne du mode terrain à partir de la dernière capture arboricole et des adresses synchronisées. Pour actualiser uniquement les adresses de l’index, lance `just sync data adresses.csv`, puis `just publier`. `just sync-daily` actualise les travaux affichés dès la requête suivante.

Dans **Explorer la distribution**, règle les DHP minimal et maximal et le lissage gaussien avec les curseurs ou les champs numériques. Les bornes inclusives sont réglables de 0 à 100 cm et couvrent tout cet intervalle par défaut. Elles déterminent les arbres qui contribuent aux courbes, à la moyenne, à la part des DHP d’au moins 60 cm et aux déciles. Le lissage agit sur les courbes à partir des classes de 5 cm. Les déciles D1 à D9 sont calculés sur les diamètres mesurés, avec interpolation entre deux valeurs si nécessaire. Sélectionne un décile sur le graphique ou ouvre le tableau sous le graphique pour lire toutes les valeurs en centimètres. L’indice de canopée reste celui de 2019.

| Route | Résultat |
|---|---|
| `/infoarbo/` | Page du catalogue et joyplot |
| `/infoarbo/cartes` | Cartes interactives des arbres et de la canopée |
| `/infoarbo/diversite` | Composition par arrondissement et comparaison de la diversité |
| `/infoarbo/terrain` | Recherche d’arbres, d’adresses et de cours de service |
| `/infoarbo/preferences` | Préférences du navigateur et point de départ |
| `/infoarbo/mises-a-jour` | Dates de synchronisation et statistiques des versions observées |
| `/infoarbo/a-propos` | Présentation du projet, données et commit Git |
| `/infoarbo/ressources/<nom>` | Page de la ressource et aperçu si le format le permet |
| `/infoarbo/telecharger/<nom>` | Fichier à télécharger |
| `/infoarbo/image/<nom>` | Graphique PNG intégré |
| `/infoarbo/pdf/<nom>` | PDF imprimable dans le navigateur |
| `/infoarbo/catalogue.json` | Index des ressources disponibles et de leurs URL |

Pour intégrer le catalogue à une instance CKAN 2.11, installe `ckanext-infoarbo` depuis ce dossier dans l’environnement Python qui exécute CKAN.

```sh
python -m pip install /chemin/vers/arboville/infoarbo
```

Ajoute `infoarbo` à la liste `ckan.plugins` du fichier `ckan.ini`, en gardant les plugins déjà activés, puis configure les trois répertoires lisibles par le processus CKAN.

```ini
ckanext.infoarbo.result_dir = /chemin/vers/arboville/infoarbo/result/publication
ckanext.infoarbo.data_dir = /chemin/vers/arboville/infoarbo/data
ckanext.infoarbo.reference_dir = /chemin/vers/arboville/infoarbo/references
```

Redémarre CKAN et ouvre `/infoarbo/`. Les pages héritent de `page.html` du thème actif. Avec le plugin `montreal-theme` installé et activé, elles reprennent donc l’en-tête, la navigation et le pied de page du portail montréalais. Les feuilles de style d’InfoArbo s’appliquent à son catalogue. [Gabarits CKAN](https://docs.ckan.org/en/2.11/theming/templates.html) · [Extension du thème montréalais](https://github.com/keitaroinc/ckanext-montreal-theme)

L’icône de calendrier dans le pied de page ouvre **Mises à jour des données**. Le pied de page affiche aussi les huit premiers caractères du commit Git lu au démarrage. La page **À propos** affiche le hash complet. Pour une installation empaquetée de Flask ou de CKAN, fournis le hash de la version déployée dans `INFOARBO_VERSION`.

Les téléchargements sont publics sur les routes du catalogue. Ils sont limités aux résultats reconnus, aux sources municipales reconnues, à la référence de canopée et aux CSV horodatés dont le nom suit la convention de `just snapshot`. Les routes affichent les fichiers disponibles au moment de la requête. Pour vérifier une instance installée après publication, lance `just test-ckan https://ton-portail.example/`.

### Graphiques statiques

Depuis `infoarbo/`, après `just deps`, lance `just ingest`, puis `just graphiques`. La recette `just pre-graphiques` installe uniquement les bibliothèques Python nécessaires aux graphiques si DuckDB et Python avec `venv` sont déjà disponibles.

La recette produit deux PNG pour la dernière capture du relevé arboricole et `result/distribution-dhp.json`, qui contient le nombre d’arbres pour chaque valeur de DHP utilisée par le joyplot interactif. Les graphiques indiquent la date et l’heure de capture dans le fuseau de Montréal.

* **Arbres recensés par arrondissement** — `result/arbres-recenses-par-arrondissement.png` affiche le « Nombre d’arbres recensés ». Chaque ligne du CSV compte pour un arbre recensé, même si son identifiant apparaît plusieurs fois.
* **Distribution du DHP par arrondissement** — `result/distribution-dhp.png` superpose des courbes lissées à partir des classes de 5 cm de DuckDB sur un axe de 0 à 100 cm. Le dégradé représente le diamètre en centimètres, du vert pour les petits DHP au mauve pour les grands, selon la barre de couleur commune à tous les arrondissements. Un losange blanc situe le DHP moyen calculé sur les mesures positives et finies jusqu’à 230 cm inclus. Les arrondissements sont classés de haut en bas par DHP moyen décroissant, avec les moyennes indisponibles au bas du graphique. Le nombre de mesures retenues et écartées est affiché pour chacun. Les mesures des classes qui commencent à 100 cm ou plus contribuent à la densité et sont dénombrées sous le graphique. Deux colonnes reprennent les indicateurs de `just basic_stat` pour chaque arrondissement, soit la part des mesures d’au moins 60 cm dans la dernière capture et l’indice de canopée de 2019. Un tiret indique une valeur indisponible.

Le lissage gaussien est de 5 cm par défaut. Depuis `infoarbo/`, lance `just LISSAGE_DHP=8 graphiques` pour adoucir les pics ou `just LISSAGE_DHP=3 graphiques` pour mieux les distinguer.

### Tests

Depuis `infoarbo/`, lance `just test` après `just deps`. Si les outils système et DuckDB sont déjà disponibles, `just pre-tests` suffit pour installer les bibliothèques Python de la suite dans `venv/`. La suite pytest utilise des CSV de test et une base temporaire. Elle peut s’exécuter hors ligne après l’installation des dépendances.

`just deps` et `just pre-tests` installent aussi Ruff. Lance `just lint` pour vérifier le code Python et les tests. [Documentation de Ruff](https://docs.astral.sh/ruff/linter/)

`just test` exécute les tests unitaires, d’intégration et fonctionnels. Après `just deps`, lance `just pre-tests-e2e` une fois pour installer Playwright et Chromium, puis `just test-e2e`. Ces tests publient un relevé synthétique dans un dossier temporaire, démarrent un serveur Flask local et parcourent le mode terrain en format mobile et ordinateur. Les appels à la carte, au routage, à Google Maps et au service des entraves sont simulés. [Tests pytest avec Playwright](https://playwright.dev/python/docs/test-runners)

Pour valider les pages du catalogue et les téléchargements par HTTP sur une instance CKAN déjà publiée, lance `just test-ckan URL`. La même vérification HTTP peut être lancée sur l’aperçu Flask local, par exemple avec `just test-ckan http://127.0.0.1:5000`.
