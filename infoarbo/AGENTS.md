# InfoArbo

## Périmètre

Ces consignes s’appliquent aux changements dans `infoarbo/`.

## Repères dans le projet

- `README.md` définit les fonctionnalités attendues. Suis ses règles de
  sélection des captures et de calcul des indicateurs.
- `justfile` regroupe les commandes de capture, d’ingestion et de tracé.
- `deps.sh` regroupe l’installation des dépendances pour `just deps`,
  `just pre-graphiques` et `just pre-tests`.
- `ingest.sql` importe les captures. `schema.sql` définit les tables et
  les vues.
- `graphiques.py` trace les graphiques de la dernière capture avec Matplotlib.
- `siglenom.py` génère le classeur Excel des essences à partir des deux CSV
  et joint le classeur à un courriel via SMTP sur demande.

## Conventions de modification

- Respecte `.editorconfig`, notamment l’indentation de quatre espaces,
  l’encodage UTF-8 et les fins de ligne LF.
- Écris les requêtes pour DuckDB et conserve les noms de colonnes des CSV
  exportés, sauf si la tâche demande de les modifier.
- Dans les textes destinés au public, utilise « relevé arboricole » pour
  les données municipales et « fiches d’arbres » pour les lignes comptées.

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
- Compte chaque ligne du relevé arboricole comme une fiche. `EMP_NO` et la
  paire `(ARROND, EMP_NO)` comportent des doublons dans le CSV local.
- Pour le joyplot, utilise les classes de DHP de 5 cm de DuckDB et garde
  les mêmes échelles et le même lissage pour tous les arrondissements.
  Les mesures à partir de 150 cm contribuent à la densité. Indique leur
  nombre sous le graphique.
- Pour le suivi, sélectionne la dernière capture selon le calendrier de
  Montréal et conserve les lacunes. Au bilan annuel, rapporte la dernière
  capture de l’année et le nombre de mois où l’arrondissement est présent.

## Commandes de travail

Exécute les commandes suivantes depuis `infoarbo/`.

- `just --list` affiche les recettes disponibles.
- `just deps` installe les outils système manquants, prépare `venv/`
  et crée `data/` et `result/`. `just all` commence par cette recette.
- `just sync` télécharge les sources de `urls.txt` dans `data/`. Pour
  télécharger un seul fichier, indique le dossier et le nom du fichier.
- `just list-champs` vérifie le schéma du CSV local.
- `just basic_stat` calcule les statistiques de DHP et les rapproche de
  la canopée 2019. Passe le chemin d’un CSV pour analyser une autre capture.
- `just siglenom-cdn` produit les deux CSV des essences et `SigleNom.xlsx`
  depuis le relevé local. Vérifie la liste complète et le tri des blocs
  dans `siglenomprint` après une modification de l’export.
- `just send-siglenom adresse` joint le classeur existant à un courriel.
  Vérifie le comportement avec un serveur SMTP simulé pour les tests.
- `just snapshot` crée une observation. Pour pouvoir la rejouer, fournis
  un horodatage UTC stable comme `just snapshot 20261207T120000000000000Z`.
- `just ingest` importe les captures dans `data/infoarbo.duckdb`.
- `just ingest /chemin/verification.duckdb` importe les captures dans
  une base de vérification.
- `just pre-graphiques` installe Matplotlib et NumPy dans `venv/`.
- `just graphiques` génère les deux PNG de la dernière capture.
- `just LISSAGE_DHP=8 graphiques` règle le lissage du joyplot à 8 cm.
- `just sync data liste-arrondissements.csv` télécharge le référentiel
  des acronymes pour les exports et graphiques de suivi.
- `just suivi` exporte les indicateurs mensuels et annuels dans `result/`.
- `just suivi-graphique CDNNDG` trace le suivi mensuel de Côte-des-Neiges–Notre-Dame-de-Grâce.
  Ajoute `annuel` pour tracer le bilan annuel.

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

## Tests

- Écris des tests pytest pour chaque fonctionnalité et utilise
  `pytest.mark.parametrize` lorsque plusieurs cas vérifient le même comportement.
- Lance `just deps` pour préparer l’environnement de test.
  `just pre-tests` installe seulement ses bibliothèques Python.
- Depuis `infoarbo/`, vérifie que `just test` réussit avant de créer un commit.
