.read statistiques.sql

COPY (SELECT * FROM rapport_dhp)
TO (getenv('INFOARBO_PUBLICATION_DEST') || '/statistiques-dhp.csv') (FORMAT CSV, HEADER);
COPY (SELECT * FROM rapport_canopee)
TO (getenv('INFOARBO_PUBLICATION_DEST') || '/dhp-et-canopee-2019.csv') (FORMAT CSV, HEADER);
COPY (SELECT * FROM couverture_canopee)
TO (getenv('INFOARBO_PUBLICATION_DEST') || '/couverture-canopee.csv') (FORMAT CSV, HEADER);

CREATE TEMP VIEW relevé AS SELECT * FROM read_csv(getenv('INFOARBO_STAT_CSV'));

CREATE TEMP TABLE comptes AS
SELECT ARROND, ARROND_NOM, count(*) AS nb_fiches
FROM relevé GROUP BY ARROND, ARROND_NOM;

COPY (SELECT * FROM comptes ORDER BY nb_fiches DESC, ARROND, ARROND_NOM)
TO (getenv('INFOARBO_PUBLICATION_DEST') || '/fiches-par-arrondissement.csv') (FORMAT CSV, HEADER);
COPY (SELECT sum(nb_fiches) AS nb_fiches FROM comptes)
TO (getenv('INFOARBO_PUBLICATION_DEST') || '/total-fiches.csv') (FORMAT CSV, HEADER);

COPY (
    SELECT ARROND, ARROND_NOM, Sigle, Essence_latin, Essence_fr, count(*) AS nb_fiches
    FROM relevé GROUP BY ALL
    ORDER BY ARROND, ARROND_NOM, nb_fiches DESC, Sigle, Essence_latin, Essence_fr
) TO (getenv('INFOARBO_PUBLICATION_DEST') || '/essences.csv') (FORMAT CSV, HEADER);
COPY (DESCRIBE relevé)
TO (getenv('INFOARBO_PUBLICATION_DEST') || '/champs.csv') (FORMAT CSV, HEADER);
