# InfoArbo

## Périmètre

Ces consignes s’appliquent aux changements dans `infoarbo/`.

## Repères dans le projet

- `README.md` définit les fonctionnalités attendues. Suis ses règles de
  sélection des captures et de calcul des indicateurs.
- `justfile` regroupe les commandes de capture, d’ingestion et de tracé.
- `ckanext/infoarbo/cli.py` expose les commandes `infoarbo snapshot`,
  `infoarbo sync`, `infoarbo publier` et `infoarbo site`. Leurs recettes
  `just` transmettent les chemins et paramètres. `operations.py` gère la
  capture, la synchronisation et la publication.
- `deps.sh` regroupe l’installation des dépendances pour `just deps`,
  `just pre-graphiques`, `just pre-tests` et `just pre-tests-e2e`.
- `ingest.sql` importe les captures. `schema.sql` définit les tables et
  les vues.
- `graphiques.py` trace les graphiques de la dernière capture avec Matplotlib.
- `siglenom.py` génère les répertoires des essences par arrondissement et
  joint le classeur de CDN–NDG à un courriel via SMTP sur demande.
- `ckanext/infoarbo/` contient le plugin CKAN, ses routes Flask, ses
  gabarits et l’aperçu local. `statistiques.sql` définit les indicateurs
  communs à `basic_stat` et aux exports du catalogue.
- `analyses.sql` exporte la diversité, les cohortes, les comptes par rue
  et les variations mensuelles. `cartographie.py` prépare les données des
  cartes et calcule le recouvrement des quartiers par la canopée. La carte
  des arbres utilise Leaflet 1.9.4 et affiche l’attribution OpenStreetMap.
- `terrain.py` prépare l’index de recherche à partir de la dernière
  capture et des adresses municipales. La vue de terrain lit les
  entraves et leurs impacts depuis les CSV synchronisés. Elle affiche
  la distance routière estimée par OSRM.

## Conventions de modification

- Respecte `.editorconfig`, notamment l’indentation de quatre espaces,
  l’encodage UTF-8 et les fins de ligne LF.
- Vérifie les changements Python avec Ruff en lançant `just lint` depuis
  `infoarbo/`.
- Écris les requêtes pour DuckDB et conserve les noms de colonnes des CSV
  exportés, sauf si la tâche demande de les modifier.
- Dans les textes destinés au public, utilise « relevé arboricole » pour
  les données municipales et « arbre » ou « arbre recensé » pour les
  dénombrements. Utilise « ligne » pour décrire la structure d’un CSV.

## Contraintes à préserver

- Dans `captures`, enregistre le chemin du fichier, son horodatage UTC,
  son SHA-256 et le nombre de lignes importées. Dans `inventaire`,
  conserve les colonnes municipales et rattache les lignes au contenu par
  son SHA-256.
- Vérifie l’empreinte et le schéma du CSV avant son import. Enregistre la
  capture et ses données dans une même transaction. Utilise le chemin de
  l’archive pour reconnaître une capture déjà importée et le SHA-256 pour
  reconnaître un contenu déjà chargé.
- Une relance de `just snapshot` avec le même horodatage explicite doit
  renvoyer la même archive après validation. Sans horodatage explicite,
  chaque invocation représente une nouvelle observation.
- Enregistre le suivi des synchronisations réussies dans `data/.mises-a-jour/`.
  Une nouvelle vérification d’un contenu identique actualise sa date sans
  ajouter de version. Pour le relevé mensuel, consigne la version après
  la publication réussie. Distingue la variation du nombre de lignes des
  ajouts et suppressions d’arbres.
- Compte un arbre recensé par ligne du relevé arboricole. `EMP_NO` et la
  paire `(ARROND, EMP_NO)` comportent des doublons dans le CSV local.
- Pour le joyplot, utilise les classes de DHP de 5 cm de DuckDB et garde
  les mêmes échelles et le même lissage pour tous les arrondissements.
  Limite l’axe et les contrôles du DHP à 100 cm. Dans le PNG de référence,
  les mesures des classes qui commencent à 100 cm ou plus contribuent à
  la densité. Indique leur nombre sous le graphique. Dans la vue interactive,
  les deux bornes sont inclusives et les déciles se calculent sur les mesures
  retenues avant le lissage.
- Pour le suivi, sélectionne la dernière capture selon le calendrier de
  Montréal et conserve les lacunes. Au bilan annuel, rapporte la dernière
  capture de l’année et le nombre de mois où l’arrondissement est présent.
- Pour la diversité, utilise les deux premières lettres normalisées de
  `Sigle` pour le genre et les quatre premières pour l’essence. Publie
  les dénominateurs par niveau et la diversité effective de Shannon.
- Pour le journal, compare uniquement des mois consécutifs et des
  secteurs observés aux deux dates. Pour la canopée, calcule les aires
  en EPSG:2950 et conserve la distinction entre l’année de la canopée et
  la date du relevé.
- Dans les aperçus CSV, applique la recherche et le tri à tout le fichier
  avant la pagination. Place les valeurs vides à la fin dans les deux sens.
- En mode terrain, affiche les correspondances distinctes d’un numéro
  d’emplacement et la date de capture. Distingue la coordonnée d’un arbre
  de celle d’une adresse et conserve l’adresse choisie pendant la sélection
  d’un arbre voisin. Garde l’index SQLite hors du catalogue public.
- Pour le mode terrain, affiche l’attribution OpenStreetMap sur la carte.
  Annote sur la carte les arbres les plus proches à moins de 50 m selon
  la limite choisie dans les préférences. La valeur par défaut est de dix arbres.
  Chaque étiquette affiche les quatre premières lettres du sigle et le DHP
  et permet de sélectionner l’arbre. Le repère affiche le numéro
  d’emplacement dans son infobulle. Calcule la distance
  pour la destination sélectionnée et respecte la limite du
  routeur public. Utilise l’identifiant d’adresse municipal pour le lien
  des entraves, et l’identifiant de demande pour joindre les impacts aux permis.
- Pour `POST /infoarbo/terrain/position`, trouve le point de référence le plus
  proche dans l’index SQLite à 300 m ou moins et privilégie l’adresse en cas d’égalité.
  Garde les coordonnées transmises par le navigateur hors des URL.
- Le bouton « Mode transit » du mode terrain active par défaut le suivi GPS
  et le réseau filaire. Utilise les polygones officiels des zones de camionnage
  côté serveur. Une adresse indicative doit se trouver à l’intérieur de la zone détectée.
  Distingue une position hors des zones cartographiées des données indisponibles.
  Affiche le réseau filaire du MTMD par le service WMS `aq_camion` avec sa
  légende. Applique le rayon et la limite du mode terrain aux arbres voisins du GPS.
  Conserve la recherche et le choix parmi plusieurs résultats dans l’URL. Garde
  les coordonnées GPS hors de l’URL. Les préférences et la page « À propos » se trouvent dans le menu de l’en-tête.
- Sur les cartes Leaflet, conserve le cadrage lors de l’agrandissement
  et masque ensemble les arbres, leurs annotations et leurs traits.
  Applique le fond choisi dans les préférences avec l’attribution de la source.
  Prends en charge le zoom à la molette et par pincement sur les cartes.
  Garde les étiquettes déjà placées dans le cadre et rétablis leur affichage
  au retour dans la page.
- Depuis le nord, tourne les cartes de 55° à droite ou de 30° à gauche.
  Applique ensuite des pas de 90° jusqu’au retour au nord et garde les
  étiquettes horizontales.
  Dans Leaflet, place le réseau de camionnage dans le panneau des tuiles
  et dessine les arbres de la carte générale en coordonnées écran.
- Identifie les cours de service par `buildingid` dans `references/cours-de-service.csv`.
  Utilise l’adresse du bâtiment synchronisé et les adresses ponctuelles pour
  placer les repères. Présente les coordonnées de secours comme indicatives.
  Garde la couche des cours de service indépendante de celle des arbres.
  Contrôle son affichage sur toutes les cartes depuis les préférences et
  conserve l’adresse de départ manuelle quand une cour est choisie. Propose
  aussi les cours dans la recherche du mode terrain et de la carte des arbres publics.
- Dans les suggestions et la recherche d’adresses, privilégie les préfixes
  exacts avant les correspondances approximatives. Lors d’une recherche civique,
  conserve le numéro saisi et affiche les résultats ambigus pour que l’utilisateur
  puisse choisir. Dans les suggestions, classe d’abord les correspondances de
  l’arrondissement préféré. Déduis celui d’une adresse municipale à partir de
  ses coordonnées et des limites des quartiers. Le filtre « Rue ou parc »
  propose les noms figurant dans la carte des arbres publics.

## Commandes de travail

Exécute les commandes suivantes depuis `infoarbo/`.

- `just --list` affiche les recettes disponibles.
- `just deps` installe les outils système manquants, prépare `venv/`
  et crée `data/` et `result/`. `just all` commence par cette recette.
- `just lint` exécute Ruff sur le code Python et les tests. `just deps`
  et `just pre-tests` installent Ruff dans `venv/`.
- `just sync` télécharge les sources de `urls.txt` dans `data/`. Pour
  télécharger un seul fichier, indique le dossier et le nom du fichier.
- `just sync-daily` actualise les entraves, leurs impacts et les zones de camionnage.
  Ajoute les futures sources quotidiennes à `urls.txt` et aux dépendances de
  cette recette.
- `just sync-monthly` archive le relevé, synchronise les autres sources,
  actualise `data/infoarbo.duckdb` et `data/arbres-publics.csv`, puis publie
  le catalogue. Le CSV courant et le catalogue utilisent la dernière capture.
- `just sync-monthly-retry` reprend le cycle interrompu en lisant son horodatage.
  En l’absence de trace de reprise, utilise l’archive locale la plus récente.
- `just installer-sync-systemd` installe et active les minuteries utilisateur
  définies dans `systemd/`. Vérifie les unités et les horaires avec `systemd-analyze`.
- `just list-systemd` affiche les prochaines synchronisations planifiées pour le compte actif.
- `just list-champs` vérifie le schéma du CSV local.
- `just basic_stat` calcule les statistiques de DHP et les rapproche de
  la canopée 2019. Passe le chemin d’un CSV pour analyser une autre capture.
- `just siglenom` produit les deux CSV, le classeur et le PDF par
  arrondissement dans `result/siglenom/`, avec un suffixe pour chaque
  acronyme municipal. Après une modification de
  l’export, vérifie la liste complète, le tri des blocs, et le PDF d’une
  page A4 paysage composé uniquement de l’onglet `siglenomprint`. Garde
  les noms complets dans les CSV et abrège les noms longs dans le classeur
  et le PDF pour conserver une ligne par essence.
- `just send-siglenom adresse` joint le classeur
  `result/siglenom/SigleNom-CDNNDG.xlsx` produit par `just siglenom` à un courriel.
  Vérifie le comportement avec un serveur SMTP simulé pour les tests.
- `just snapshot` crée une observation. Pour pouvoir la rejouer, fournis
  un horodatage UTC stable comme `just snapshot 20261207T120000000000000Z`.
- `just ingest` importe les captures dans `data/infoarbo.duckdb`.
- `just ingest /chemin/verification.duckdb` importe les captures dans
  une base de vérification.
- `just pre-graphiques` installe Matplotlib et NumPy dans `venv/`.
- `just graphiques` génère les deux PNG et les données JSON du joyplot
  interactif pour la dernière capture.
- `just LISSAGE_DHP=8 graphiques` règle le lissage du joyplot à 8 cm.
- `just sync data liste-arrondissements.csv` télécharge le référentiel
  des acronymes pour les exports et graphiques de suivi.
- `just suivi` exporte les indicateurs mensuels et annuels dans `result/`.
- `just suivi-graphique CDNNDG` trace le suivi mensuel de Côte-des-Neiges–Notre-Dame-de-Grâce.
  Ajoute `annuel` pour tracer le bilan annuel.
- `just publier` prépare les résultats du catalogue dans `result/publication/`.
- `just sync data quartierreferencehabitation.geojson` télécharge les limites
  des quartiers pour le rapprochement avec la canopée de 2019.
- `just sync data adresses.csv` actualise les adresses du prochain `just publier`.
- `just sync data batiments-municipaux.csv` actualise les adresses des cours
  de service. Le cycle mensuel synchronise aussi cette source.
- `just site` lance l’aperçu Flask à `/infoarbo/` et écoute sur `0.0.0.0:5000`.
- `just site-https` lance l’aperçu HTTPS sur `0.0.0.0:5443` avec un certificat
  temporaire OpenSSL. Passe le port, le certificat et sa clé pour utiliser tes
  propres fichiers PEM.
- `just test-ckan URL` vérifie par HTTP les pages et téléchargements d’un
  catalogue publié via CKAN ou l’aperçu Flask.

## Validation

- Après une modification SQL, exécute la recette correspondante et
  vérifie ses résultats.
- Après une modification de la capture, vérifie que deux relances avec
  le même horodatage produisent une seule archive, y compris en parallèle.
- Après une modification de l’ingestion, utilise une base de
  vérification et deux archives de dates différentes ayant le même
  SHA-256. Vérifie que deux captures sont enregistrées pour un seul jeu
  de lignes.
- Relance l’ingestion et vérifie que les résultats restent identiques.
  Vérifie aussi qu’une archive invalide ne laisse aucun import partiel.
- Après une modification de la visualisation, lance `just graphiques`
  et vérifie les PNG. Pour un changement du lissage, compare les rendus
  à 5 et à 8 cm.
- Après un changement de publication ou de routes, vérifie le catalogue
  et ses téléchargements avec `just publier` et `just test`.

## Tests

- Écris des tests pytest pour chaque fonctionnalité et utilise
  `pytest.mark.parametrize` lorsque plusieurs cas vérifient le même comportement.
- Lance `just deps` pour préparer l’environnement de test.
  `just pre-tests` installe seulement ses bibliothèques Python.
- Après un changement du parcours de terrain, lance aussi `just test-e2e`.
  `just pre-tests-e2e` installe Playwright et Chromium. Utilise des données
  synthétiques et intercepte les services externes dans les tests navigateur.
- Depuis `infoarbo/`, vérifie que `just test` réussit avant de créer un commit.
