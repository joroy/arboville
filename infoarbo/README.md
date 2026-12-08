# InfoArbo

## Contexte
InfoArbo se veut une application construite sur les données ouvertes de la ville de Montréal https://donnees.montreal.ca/ spéfiquement pour traiter le sujet et les problématiques liées à l'arboriculture.

Les données accessibles sur Montréal données ouvertes sont plutôt des snapshots instantannés et permettent difficilement de suivre l'évolution de la forêt urbaine de la ville.

* Les données et les métadonnées sont expliqués ici: https://donnees.montreal.ca/dataset/arbres
* La source de données principales provient du fichier CSV suivant: https://donnees.montreal.ca/dataset/b89fd27d-4b49-461b-8e54-fa2b34a628c4/resource/64e28fe6-ef37-437a-972d-d1d3f1f7d891/download/arbres-publics.csv
* Il semble être mis à jour ou écrasé à tous les jours mais ne comportent pas nécessairement de modifications à tous les jours


## Objectifs
* Constuire et ensemble de séries temporelles de données permettant de suivre l'évolution de la forêt urbaine selon une temporalité à définir. La temporalité initiale sera mensuelle mais pourrait être changé, par exemple à la semaine, dans le futur
* Offrir un ensemble de modalité de visualisation des données permettant de mettre en valeur les métriques de notre choix
* S'arrimer le plus possible à l'architecture et à l'interface CKAN utilisé par Montréal Données Ouvertes
* Le projet pourrait être initialement déployé sur une instance tierce qui pourrait éventuellement être intégré dans les systèmes de la ville

## Fonctionnalités prévues

### Historique des captures

* Conserver les CSV bruts dans `data/snapshots/`. Chaque capture réussie possède un horodatage UTC et une empreinte SHA-256 dans son nom.
* Importer les captures dans une base DuckDB locale (`data/infoarbo.duckdb`). La base conserve chaque date de capture et stocke une seule fois les lignes de chaque contenu distinct.
* Permettre de relancer l’ingestion sans ajouter de doublons et de reconstruire la base à partir des archives locales.

### Indicateurs et visualisations

* **Évolution des effectifs** — Compter les lignes de l’inventaire par arrondissement dans la dernière capture valide de chaque mois, selon le calendrier de Montréal. Afficher la date de capture et laisser une lacune pour les mois sans capture. La même règle pourra servir pour une vue hebdomadaire.
* **Bilan annuel** — Comparer les effectifs de la dernière capture de chaque année civile à ceux de la dernière capture de l’année précédente. Afficher les deux dates et laisser l’écart vide si une année manque.
* **Joyplot du DHP** — Comparer la distribution des diamètres à hauteur de poitrine par arrondissement pour une capture donnée. Utiliser des classes communes de 5 cm, borne supérieure exclue. Exclure les valeurs manquantes, non positives ou non finies et afficher le nombre de mesures retenues et écartées.

## Utilisation
### Backend
* `just snapshot` télécharge et valide le CSV municipal, puis l’archive dans `data/snapshots/`.
* `just ingest` importe les captures locales dans `data/infoarbo.duckdb`. Pour utiliser une autre base, indique son chemin avec `just ingest /chemin/verification.duckdb`.
* Les vues `effectifs_mensuels`, `bilan_annuel` et `distributions_dhp` fournissent les données à tracer. Dans la distribution, une ligne sans bornes indique un arrondissement sans mesure retenue. Les totaux de mesures retenues et écartées sont répétés pour chaque classe d’un même arrondissement et d’une même capture.

```sh
duckdb data/infoarbo.duckdb -c "SELECT * FROM effectifs_mensuels ORDER BY mois, ARROND;"
```

### Frontend
* L’interface prévue pourra lire des exports CSV ou JSON issus des requêtes DuckDB pour tracer les graphiques.

### Graphiques statiques

Depuis `infoarbo/`, lance `just pre-graphiques` une première fois pour installer Matplotlib dans `venv/`. Cette recette requiert la prise en charge de `venv` et de `pip` par Python 3. Ensuite, lance `just ingest`, puis `just graphiques`.

La recette produit deux PNG pour la dernière capture. Le joyplot estime une densité à partir des classes de 5 cm de DuckDB. Le lissage gaussien est de 5 cm par défaut. Lance `just LISSAGE_DHP=8 graphiques` pour des courbes plus lisses, ou choisis une valeur plus petite pour faire ressortir les pics. La même largeur de lissage est appliquée à tous les arrondissements. Les mesures à partir de 150 cm contribuent au calcul et leur nombre est indiqué sous le graphique.

* `result/distribution-dhp.png`
* `result/effectifs-par-arrondissement.png`

### Tests

Depuis `infoarbo/`, lance `just test` avec Python 3, Matplotlib et DuckDB installés. La suite utilise des CSV de test et une base temporaire. Elle peut s’exécuter hors ligne.
