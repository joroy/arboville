BEGIN TRANSACTION;

SET VARIABLE schema_valide = (
    SELECT CASE WHEN (
        SELECT list(column_name ORDER BY column_name)
        FROM (DESCRIBE SELECT * FROM read_csv(getvariable('archive'),
                                             header = true, delim = ',', all_varchar = true))
    ) IS DISTINCT FROM (
        SELECT list(column_name ORDER BY column_name)
        FROM duckdb_columns()
        WHERE database_name = current_database() AND schema_name = current_schema()
          AND table_name = 'inventaire' AND column_name <> 'sha256'
    ) THEN error('Schéma CSV inattendu : ' || getvariable('archive')) ELSE true END
);

INSERT INTO inventaire BY NAME
SELECT getvariable('checksum') AS sha256, source.*
FROM read_csv(getvariable('archive'), header = true, delim = ',', all_varchar = true) AS source
WHERE NOT EXISTS (SELECT 1 FROM captures WHERE sha256 = getvariable('checksum'));

INSERT INTO captures
SELECT getvariable('archive'),
       strptime(left(getvariable('capture_utc'), 21) || '+0000', '%Y%m%dT%H%M%S%f%z'),
       getvariable('checksum'), nb_lignes
FROM (
    SELECT count(*) AS nb_lignes
    FROM inventaire
    WHERE sha256 = getvariable('checksum')
)
WHERE NOT EXISTS (SELECT 1 FROM captures WHERE chemin = getvariable('archive'));

COMMIT;
