.read statistiques.sql

.print DHP par arrondissement
SELECT * RENAME ("Fiches avec DHP valide" AS "Arbres avec DHP valide") FROM rapport_dhp;

.print Comparaison avec la canopée de 2019
SELECT * FROM rapport_canopee;

SELECT * FROM couverture_canopee;
